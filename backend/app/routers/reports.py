"""Report and content moderation endpoints."""

from datetime import datetime, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Report, User, Post, Comment, CommunityMember, ModAction
from app.schemas import ReportCreate, ReportResponse, ModActionCreate, ModActionResponse
from app.auth import get_current_user

router = APIRouter(prefix="/api", tags=["reports", "moderation"])

STAFF_ROLES = ("admin", "moderator")

# Each action sets one field on its target.
POST_ACTIONS = {
    "remove_post": ("is_deleted", True),
    "lock_post": ("is_locked", True),
    "unlock_post": ("is_locked", False),
    "pin_post": ("is_pinned", True),
}
COMMENT_ACTIONS = {
    "remove_comment": ("is_deleted", True),
    "lock_comment": ("is_locked", True),
}
USER_ACTIONS = {
    "ban_user": ("status", "banned"),
    "unban_user": ("status", "active"),
}


async def _require_moderator(db: AsyncSession, user: User, community_id: UUID | None) -> None:
    """Allow site staff, or the owner and moderators of this community."""
    if user.role in STAFF_ROLES:
        return
    if community_id:
        role = await db.scalar(
            select(CommunityMember.role).where(
                CommunityMember.user_id == user.id,
                CommunityMember.community_id == community_id,
            )
        )
        if role in ("owner", "moderator"):
            return
    raise HTTPException(status_code=403, detail="Not authorized")


async def _find(db: AsyncSession, model: type, target_id: UUID | None):
    target = await db.get(model, target_id) if target_id else None
    if target is None:
        raise HTTPException(status_code=404, detail=f"{model.__name__} not found")
    return target


# ── Reports ────────────────────────────────────────────────

@router.post("/reports", response_model=ReportResponse, status_code=status.HTTP_201_CREATED)
async def create_report(
    payload: ReportCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Submit a report for a post, comment, or user."""
    if not payload.post_id and not payload.comment_id and not payload.reported_user:
        raise HTTPException(status_code=400, detail="Must report a post, comment, or user")

    # Validate targets exist
    if payload.post_id:
        result = await db.execute(select(Post).where(Post.id == payload.post_id))
        if not result.scalar_one_or_none():
            raise HTTPException(status_code=404, detail="Post not found")

    if payload.comment_id:
        result = await db.execute(select(Comment).where(Comment.id == payload.comment_id))
        if not result.scalar_one_or_none():
            raise HTTPException(status_code=404, detail="Comment not found")

    report = Report(
        reporter_id=current_user.id,
        post_id=payload.post_id,
        comment_id=payload.comment_id,
        reported_user=payload.reported_user,
        reason=payload.reason,
        description=payload.description,
    )
    db.add(report)
    await db.flush()
    return ReportResponse.model_validate(report)


@router.get("/reports", response_model=list[ReportResponse])
async def list_reports(
    community_id: UUID | None = None,
    status_filter: str = "pending",
    limit: int = 50,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List reports (mod-only). Optionally filter by community."""
    await _require_moderator(db, current_user, community_id)

    query = select(Report).where(Report.status == status_filter)
    if community_id:
        # A reported comment belongs to the community of its post.
        query = (
            query.outerjoin(Comment, Report.comment_id == Comment.id)
            .join(Post, Post.id == func.coalesce(Comment.post_id, Report.post_id))
            .where(Post.community_id == community_id)
        )
    query = query.order_by(Report.created_at.desc()).limit(limit)

    result = await db.execute(query)
    reports = result.scalars().all()
    return [ReportResponse.model_validate(r) for r in reports]


@router.put("/reports/{report_id}/resolve")
async def resolve_report(
    report_id: UUID,
    action: Literal["resolved", "dismissed"] = "dismissed",
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Resolve a report (mod-only)."""
    report = await _find(db, Report, report_id)
    post_id = report.post_id
    if report.comment_id:
        post_id = (await _find(db, Comment, report.comment_id)).post_id
    community_id = (await _find(db, Post, post_id)).community_id if post_id else None
    await _require_moderator(db, current_user, community_id)

    report.status = action
    report.reviewed_by = current_user.id
    report.reviewed_at = datetime.now(timezone.utc)
    await db.flush()
    return {"message": f"Report {action}"}


# ── Mod Actions ────────────────────────────────────────────

@router.post("/mod/actions", response_model=ModActionResponse, status_code=status.HTTP_201_CREATED)
async def create_mod_action(
    payload: ModActionCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Perform a moderation action and record it in the audit log.

    Community moderators act inside their own community. Bans cover the whole
    site, so only site staff can use them.
    """
    action = payload.action_type
    community_id = None
    if action in POST_ACTIONS:
        target = await _find(db, Post, payload.target_post)
        community_id = target.community_id
        field, value = POST_ACTIONS[action]
    elif action in COMMENT_ACTIONS:
        target = await _find(db, Comment, payload.target_comment)
        community_id = (await _find(db, Post, target.post_id)).community_id
        field, value = COMMENT_ACTIONS[action]
    else:
        target = await _find(db, User, payload.target_user)
        field, value = USER_ACTIONS[action]

    await _require_moderator(db, current_user, community_id)
    if action == "ban_user" and target.role in STAFF_ROLES:
        raise HTTPException(status_code=403, detail="Staff accounts cannot be banned")

    setattr(target, field, value)
    if action == "remove_comment":
        target.content = "[removed by moderator]"

    mod_action = ModAction(
        moderator_id=current_user.id,
        community_id=community_id,
        action_type=payload.action_type,
        target_post=payload.target_post,
        target_comment=payload.target_comment,
        target_user=payload.target_user,
        reason=payload.reason,
    )
    db.add(mod_action)
    await db.flush()
    return ModActionResponse.model_validate(mod_action)


@router.get("/mod/actions", response_model=list[ModActionResponse])
async def list_mod_actions(
    community_id: UUID | None = None,
    limit: int = 50,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List the moderation audit log (mod-only)."""
    await _require_moderator(db, current_user, community_id)

    query = select(ModAction)
    if community_id:
        query = query.where(ModAction.community_id == community_id)
    query = query.order_by(ModAction.created_at.desc()).limit(limit)

    result = await db.execute(query)
    actions = result.scalars().all()
    return [ModActionResponse.model_validate(a) for a in actions]

"""Report and content moderation endpoints."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.database import get_db
from app.models import Report, User, Post, Comment, Community, CommunityMember, ModAction
from app.schemas import (
    ModActionCreate, ModActionResponse, ReportCreate, ReportedItem, ReportResponse,
)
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


async def _moderated_communities(db: AsyncSession, user: User) -> list[UUID] | None:
    """The communities this user owns or moderates. None means all of them (site staff)."""
    if user.role in STAFF_ROLES:
        return None
    result = await db.scalars(
        select(CommunityMember.community_id).where(
            CommunityMember.user_id == user.id,
            CommunityMember.role.in_(("owner", "moderator")),
        )
    )
    return list(result)


async def _require_moderator(db: AsyncSession, user: User, community_id: UUID | None) -> None:
    """Allow moderators of this community. With no community, allow only site staff."""
    allowed = await _moderated_communities(db, user)
    if allowed is not None and community_id not in allowed:
        raise HTTPException(status_code=403, detail="Not authorized")


async def _communities_to_list(
    db: AsyncSession, user: User, community_id: UUID | None
) -> list[UUID] | None:
    """The community asked for, or every one the user moderates. None means no limit."""
    if community_id:
        await _require_moderator(db, user, community_id)
        return [community_id]
    allowed = await _moderated_communities(db, user)
    if allowed == []:
        raise HTTPException(status_code=403, detail="You don't moderate any communities")
    return allowed


async def _find(db: AsyncSession, model: type, target_id: UUID | None):
    target = await db.get(model, target_id) if target_id else None
    if target is None:
        raise HTTPException(status_code=404, detail=f"{model.__name__} not found")
    return target


async def _close_reports(
    db: AsyncSession,
    user: User,
    outcome: str,
    post_id: UUID | None = None,
    comment_id: UUID | None = None,
    reported_user: UUID | None = None,
) -> int:
    """Close every open report about the same post, comment or user. Returns how many."""
    result = await db.execute(
        update(Report)
        .filter_by(
            status="pending", post_id=post_id, comment_id=comment_id, reported_user=reported_user
        )
        .values(status=outcome, reviewed_by=user.id, reviewed_at=func.now())
    )
    return result.rowcount


# ── Reports ────────────────────────────────────────────────

@router.post("/reports", response_model=ReportResponse, status_code=status.HTTP_201_CREATED)
async def create_report(
    payload: ReportCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Report one post, comment, or user."""
    target = {
        "post_id": payload.post_id,
        "comment_id": payload.comment_id,
        "reported_user": payload.reported_user,
    }
    if sum(value is not None for value in target.values()) != 1:
        raise HTTPException(status_code=400, detail="Report one post, comment, or user")
    if payload.post_id:
        await _find(db, Post, payload.post_id)
    elif payload.comment_id:
        await _find(db, Comment, payload.comment_id)
    else:
        await _find(db, User, payload.reported_user)

    # The queue puts the most reported content first, so one person counts once.
    duplicate = select(Report.id).filter_by(
        reporter_id=current_user.id, status="pending", **target
    )
    if await db.scalar(duplicate):
        raise HTTPException(status_code=409, detail="You already reported this")

    report = Report(
        reporter_id=current_user.id,
        reason=payload.reason,
        description=payload.description,
        **target,
    )
    db.add(report)
    await db.flush()
    return ReportResponse.model_validate(report)


@router.get("/reports", response_model=list[ReportedItem])
async def list_reports(
    community_id: UUID | None = None,
    status_filter: str = "pending",
    limit: int = 50,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """The review queue (mod-only): what was reported, most reported first.

    Reports about the same thing are grouped. Without a community, it covers
    every community the user moderates.
    """
    communities = await _communities_to_list(db, current_user, community_id)

    # A reported comment belongs to the community of its post.
    query = (
        select(
            func.array_agg(Report.id).label("report_ids"),
            func.array_agg(Report.reason).label("reasons"),
            func.array_agg(Report.description).label("notes"),
            func.min(Report.created_at).label("first_reported_at"),
            Post.id.label("post_id"),
            Comment.id.label("comment_id"),
            Community.name.label("community_name"),
            Post.title.label("post_title"),
            func.coalesce(Comment.content, Post.body).label("content"),
            func.coalesce(Post.is_locked, False).label("is_locked"),
            User.id.label("author_id"),
            User.username.label("author_username"),
        )
        .select_from(Report)
        .outerjoin(Comment, Comment.id == Report.comment_id)
        .outerjoin(Post, Post.id == func.coalesce(Comment.post_id, Report.post_id))
        .outerjoin(Community, Community.id == Post.community_id)
        .join(User, User.id == func.coalesce(Comment.user_id, Post.user_id, Report.reported_user))
        .where(
            Report.status == status_filter,
            # Content its author already deleted needs no review.
            func.coalesce(Post.is_deleted, False) == False,
            func.coalesce(Comment.is_deleted, False) == False,
        )
        .group_by(Post.id, Comment.id, Community.id, User.id)
        .order_by(func.count().desc(), func.min(Report.created_at))
        .limit(limit)
    )
    if communities is not None:
        query = query.where(Post.community_id.in_(communities))

    result = await db.execute(query)
    return [
        ReportedItem(
            **{**row, "notes": [note for note in row["notes"] if note]},
            report_id=row["report_ids"][0],
            report_count=len(row["report_ids"]),
        )
        for row in result.mappings()
    ]


@router.put("/reports/{report_id}/resolve")
async def resolve_report(
    report_id: UUID,
    action: Literal["resolved", "dismissed"] = "dismissed",
    reason: str = "",
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Keep what was reported, and close every report about it (mod-only)."""
    report = await _find(db, Report, report_id)
    post_id = report.post_id
    if report.comment_id:
        post_id = (await _find(db, Comment, report.comment_id)).post_id
    community_id = (await _find(db, Post, post_id)).community_id if post_id else None
    await _require_moderator(db, current_user, community_id)

    closed = await _close_reports(
        db,
        current_user,
        action,
        post_id=report.post_id,
        comment_id=report.comment_id,
        reported_user=report.reported_user,
    )
    if closed:  # another moderator may have decided first
        kind = "comment" if report.comment_id else "post" if report.post_id else "user"
        db.add(
            ModAction(
                moderator_id=current_user.id,
                community_id=community_id,
                action_type=f"keep_{kind}",
                target_post=report.post_id,
                target_comment=report.comment_id,
                target_user=report.reported_user,
                reason=reason,
            )
        )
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
        logged, reported = {"target_post": target.id}, {"post_id": target.id}
    elif action in COMMENT_ACTIONS:
        target = await _find(db, Comment, payload.target_comment)
        community_id = (await _find(db, Post, target.post_id)).community_id
        field, value = COMMENT_ACTIONS[action]
        logged, reported = {"target_comment": target.id}, {"comment_id": target.id}
    else:
        target = await _find(db, User, payload.target_user)
        field, value = USER_ACTIONS[action]
        logged, reported = {"target_user": target.id}, {"reported_user": target.id}

    await _require_moderator(db, current_user, community_id)
    if action == "ban_user" and target.role in STAFF_ROLES:
        raise HTTPException(status_code=403, detail="Staff accounts cannot be banned")

    setattr(target, field, value)
    if action == "remove_comment":
        target.content = "[removed by moderator]"
    if action in ("remove_post", "remove_comment", "ban_user"):
        await _close_reports(db, current_user, "resolved", **reported)

    mod_action = ModAction(
        moderator_id=current_user.id,
        community_id=community_id,
        action_type=action,
        reason=payload.reason,
        **logged,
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
    """The audit log (mod-only), newest first.

    Without a community, it covers every community the user moderates.
    """
    communities = await _communities_to_list(db, current_user, community_id)

    moderator, target = aliased(User), aliased(User)
    query = (
        select(
            ModAction,
            moderator.username.label("moderator_username"),
            target.username.label("target_username"),
            Community.name.label("community_name"),
            Post.title.label("post_title"),
        )
        .join(moderator, moderator.id == ModAction.moderator_id)
        .outerjoin(Community, Community.id == ModAction.community_id)
        .outerjoin(Comment, Comment.id == ModAction.target_comment)
        .outerjoin(Post, Post.id == func.coalesce(ModAction.target_post, Comment.post_id))
        .outerjoin(
            target,
            target.id == func.coalesce(ModAction.target_user, Comment.user_id, Post.user_id),
        )
        .order_by(ModAction.created_at.desc())
        .limit(limit)
    )
    if communities is not None:
        query = query.where(ModAction.community_id.in_(communities))

    entries = []
    for row in (await db.execute(query)).mappings():
        names = dict(row)
        action = names.pop("ModAction")
        entries.append(ModActionResponse.model_validate(action).model_copy(update=names))
    return entries

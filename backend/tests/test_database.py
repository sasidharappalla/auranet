"""Tests against a real Postgres loaded with init.sql.

Run with TEST_DATABASE_URL=postgresql+asyncpg://user:password@host/database
"""

import asyncio
import os
import uuid

import httpx
import pytest
from sqlalchemy import text

from app.database import engine
from app.main import app

pytestmark = pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL is not set"
)


def run(scenario) -> None:
    async def wrapper() -> None:
        transport = httpx.ASGITransport(app=app)
        try:
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                await scenario(client)
        finally:
            await engine.dispose()

    asyncio.run(wrapper())


async def register(client: httpx.AsyncClient) -> dict[str, str]:
    name = f"test_{uuid.uuid4().hex[:12]}"
    body = {"username": name, "email": f"{name}@example.com", "password": uuid.uuid4().hex}
    response = await client.post("/api/users/register", json=body)
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


async def create_community(client: httpx.AsyncClient, headers: dict[str, str]) -> str:
    body = {"name": f"test_{uuid.uuid4().hex[:12]}"}
    response = await client.post("/api/communities/", json=body, headers=headers)
    assert response.status_code == 201
    return response.json()["id"]


async def create_post(
    client: httpx.AsyncClient, headers: dict[str, str], community: str | None = None
) -> str:
    if community is None:
        community = (await client.get("/api/communities/")).json()[0]["id"]
    form = {"title": f"Post {uuid.uuid4().hex}", "community_id": community}
    response = await client.post("/api/posts/", data=form, headers=headers)
    assert response.status_code == 201
    return response.json()["id"]


def test_simultaneous_votes_are_all_counted() -> None:
    async def scenario(client: httpx.AsyncClient) -> None:
        voters = [await register(client) for _ in range(12)]
        post_id = await create_post(client, voters[0])
        # Everyone votes at once, and the first user double-clicks.
        responses = await asyncio.gather(
            *[
                client.post(f"/api/posts/{post_id}/vote/", json={"vote_direction": 1}, headers=h)
                for h in [*voters, voters[0]]
            ]
        )
        assert [r.status_code for r in responses] == [200] * 13

        post = (await client.get(f"/api/posts/{post_id}")).json()
        assert (post["score"], post["upvotes"]) == (12, 12)

    run(scenario)


def test_hot_feed_ranks_and_counts() -> None:
    async def scenario(client: httpx.AsyncClient) -> None:
        voters = [await register(client) for _ in range(3)]
        quiet = await create_post(client, voters[0])
        popular = await create_post(client, voters[0])
        for headers in voters:
            await client.post(
                f"/api/posts/{popular}/vote/", json={"vote_direction": 1}, headers=headers
            )
        await client.post(
            f"/api/posts/{popular}/comments/", json={"content": "Hi"}, headers=voters[1]
        )

        feed = (await client.get("/api/posts/hot?limit=1000")).json()
        ids = [post["id"] for post in feed]
        assert ids.index(popular) < ids.index(quiet)
        entry = feed[ids.index(popular)]
        assert (entry["upvotes"], entry["downvotes"], entry["comment_count"]) == (3, 0, 1)

        newest = (await client.get("/api/posts/new")).json()
        assert [post["id"] for post in newest[:2]] == [popular, quiet]

        found = (await client.get(f"/api/search/?q={entry['title']}&type=posts")).json()["posts"]
        assert [(post["id"], post["upvotes"]) for post in found] == [(popular, 3)]

    run(scenario)


def test_comments_are_nested_under_their_parents() -> None:
    async def scenario(client: httpx.AsyncClient) -> None:
        headers = await register(client)
        post_id = await create_post(client, headers)
        url = f"/api/posts/{post_id}/comments/"

        async def comment(content: str, parent: str | None = None) -> str:
            body = {"content": content, "parent_comment_id": parent}
            return (await client.post(url, json=body, headers=headers)).json()["id"]

        first = await comment("first")
        reply = await comment("reply", first)
        await comment("reply to reply", reply)
        await comment("second")

        tree = (await client.get(url)).json()
        assert [c["content"] for c in tree] == ["first", "second"]
        assert tree[0]["replies"][0]["content"] == "reply"
        assert tree[0]["replies"][0]["replies"][0]["content"] == "reply to reply"
        assert tree[1]["replies"] == []

    run(scenario)


async def moderate(
    client: httpx.AsyncClient, headers: dict[str, str], action: str, **target: str
) -> int:
    body = {"action_type": action, **target}
    return (await client.post("/api/mod/actions", json=body, headers=headers)).status_code


def test_only_moderators_of_the_community_can_moderate() -> None:
    async def scenario(client: httpx.AsyncClient) -> None:
        owner, author, other_owner = [await register(client) for _ in range(3)]
        community = await create_community(client, owner)
        await create_community(client, other_owner)
        post = await create_post(client, author, community)
        author_id = (await client.get("/api/users/me", headers=author)).json()["id"]
        comments = f"/api/posts/{post}/comments/"
        log = f"/api/mod/actions?community_id={community}"

        # The author and the owner of another community get nowhere.
        for outsider in (author, other_owner):
            for action in ("remove_post", "lock_post", "unlock_post", "pin_post"):
                assert await moderate(client, outsider, action, target_post=post) == 403
            assert await moderate(client, outsider, "ban_user", target_user=author_id) == 403
            assert (await client.get(log, headers=outsider)).status_code == 403
        assert (await client.get(f"/api/posts/{post}")).json()["is_locked"] is False

        # The owner can lock, unlock and remove, and each action is logged.
        assert await moderate(client, owner, "lock_post", target_post=post) == 201
        reply = {"content": "Hi"}
        assert (await client.post(comments, json=reply, headers=author)).status_code == 403
        assert await moderate(client, owner, "unlock_post", target_post=post) == 201
        assert (await client.post(comments, json=reply, headers=author)).status_code == 201
        assert await moderate(client, owner, "remove_post", target_post=post) == 201
        assert (await client.get(f"/api/posts/{post}")).status_code == 404
        assert (await client.post(comments, json=reply, headers=author)).status_code == 404
        vote = client.post(f"/api/posts/{post}/vote/", json={"vote_direction": 1}, headers=author)
        assert (await vote).status_code == 404
        actions = [a["action_type"] for a in (await client.get(log, headers=owner)).json()]
        assert actions == ["remove_post", "unlock_post", "lock_post"]

        # Bans cover the whole site, so a community owner can't use them.
        assert await moderate(client, owner, "ban_user", target_user=author_id) == 403

        # A missing target or unknown action is refused, not logged as done.
        missing = str(uuid.uuid4())
        assert await moderate(client, owner, "remove_post", target_post=missing) == 404
        assert await moderate(client, owner, "explode_post", target_post=post) == 422

    run(scenario)


def test_reports_reach_the_moderators_of_the_community() -> None:
    async def scenario(client: httpx.AsyncClient) -> None:
        owner, author, reader = [await register(client) for _ in range(3)]
        community = await create_community(client, owner)
        post = await create_post(client, author, community)
        comment = (
            await client.post(
                f"/api/posts/{post}/comments/", json={"content": "Spam"}, headers=author
            )
        ).json()["id"]
        for target in ({"post_id": post}, {"comment_id": comment}):
            body = {"reason": "spam", **target}
            assert (await client.post("/api/reports", json=body, headers=reader)).status_code == 201

        queue = f"/api/reports?community_id={community}"
        assert (await client.get(queue, headers=reader)).status_code == 403
        reports = (await client.get(queue, headers=owner)).json()
        assert {(r["post_id"], r["comment_id"]) for r in reports} == {(post, None), (None, comment)}

        for report in reports:
            url = f"/api/reports/{report['id']}/resolve?action=resolved"
            assert (await client.put(url, headers=reader)).status_code == 403
            assert (await client.put(url, headers=owner)).status_code == 200
        assert (await client.get(queue, headers=owner)).json() == []

    run(scenario)


def test_banned_users_are_locked_out() -> None:
    async def scenario(client: httpx.AsyncClient) -> None:
        admin, user = [await register(client) for _ in range(2)]
        admin_id, user_id = [
            (await client.get("/api/users/me", headers=h)).json()["id"] for h in (admin, user)
        ]
        async with engine.begin() as connection:
            await connection.execute(
                text("UPDATE users SET role = 'admin' WHERE id = :id"), {"id": admin_id}
            )

        assert await moderate(client, admin, "ban_user", target_user=user_id) == 201
        # A login token from before the ban stops working too.
        assert (await client.get("/api/users/me", headers=user)).status_code == 403
        assert await moderate(client, admin, "unban_user", target_user=user_id) == 201
        assert (await client.get("/api/users/me", headers=user)).status_code == 200
        assert await moderate(client, admin, "ban_user", target_user=admin_id) == 403

    run(scenario)


def test_banned_users_cannot_log_in() -> None:
    async def scenario(client: httpx.AsyncClient) -> None:
        name = f"test_{uuid.uuid4().hex[:12]}"
        login = {"username": name, "password": uuid.uuid4().hex}
        body = {**login, "email": f"{name}@example.com"}
        assert (await client.post("/api/users/register", json=body)).status_code == 201
        assert (await client.post("/api/users/login", json=login)).status_code == 200
        async with engine.begin() as connection:
            await connection.execute(
                text("UPDATE users SET status = 'banned' WHERE username = :name"), {"name": name}
            )
        assert (await client.post("/api/users/login", json=login)).status_code == 403

    run(scenario)

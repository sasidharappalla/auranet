"""Tests against a real Postgres loaded with init.sql.

Run with TEST_DATABASE_URL=postgresql+asyncpg://user:password@host/database
"""

import asyncio
import os
import uuid

import httpx
import pytest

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


async def create_post(client: httpx.AsyncClient, headers: dict[str, str]) -> str:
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

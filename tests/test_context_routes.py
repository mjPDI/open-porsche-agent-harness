"""Tests for context routes — groups, search, and item updates."""

from __future__ import annotations

import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from src.store import MessageStore


@pytest_asyncio.fixture
async def store():
    """In-memory store for testing."""
    s = MessageStore(":memory:")
    await s.init()
    yield s
    await s.close()


@pytest_asyncio.fixture
async def client(store: MessageStore):
    """Async HTTP client wired to a FastAPI app with the test store."""
    from fastapi import FastAPI

    from src.context_routes import context_router

    app = FastAPI()
    app.include_router(context_router, prefix="/harness-api-v1")
    app.state.store = store

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

BASE = "/harness-api-v1/context"


async def _create_group(client: AsyncClient, name: str = "My Group", **kwargs) -> dict:
    """Helper to create a context group via the API."""
    resp = await client.post(
        f"{BASE}/groups",
        json={"name": name, **kwargs},
    )
    assert resp.status_code == 201
    return resp.json()


async def _create_item(
    client: AsyncClient,
    kind: str = "text",
    label: str = "Note",
    content: str = "Some content",
    **kwargs,
) -> dict:
    """Helper to create a context item via the API."""
    resp = await client.post(
        BASE,
        json={"kind": kind, "label": label, "content": content, **kwargs},
    )
    assert resp.status_code == 201
    return resp.json()


# ---------------------------------------------------------------------------
# Group CRUD
# ---------------------------------------------------------------------------


class TestGroupCreate:
    """POST /context/groups creates a group and returns 201."""

    async def test_create_returns_201(self, client: AsyncClient) -> None:
        """Creating a group returns 201 with the new group data."""
        resp = await client.post(
            f"{BASE}/groups",
            json={"name": "Sprint 42", "description": "Sprint 42 context"},
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["name"] == "Sprint 42"
        assert data["description"] == "Sprint 42 context"
        assert data["id"] is not None
        assert data["item_count"] == 0
        assert data["created_at"] is not None
        assert data["updated_at"] is not None

    async def test_create_without_description(self, client: AsyncClient) -> None:
        """Creating a group without a description defaults to None."""
        data = await _create_group(client, name="Bare Group")
        assert data["description"] is None


class TestGroupList:
    """GET /context/groups lists groups with item counts."""

    async def test_list_groups(self, client: AsyncClient) -> None:
        """Listing groups returns all created groups."""
        await _create_group(client, name="Alpha")
        await _create_group(client, name="Beta")

        resp = await client.get(f"{BASE}/groups")
        assert resp.status_code == 200
        names = {g["name"] for g in resp.json()["groups"]}
        assert "Alpha" in names
        assert "Beta" in names

    async def test_list_includes_item_counts(self, client: AsyncClient) -> None:
        """Group listing includes accurate item counts."""
        grp = await _create_group(client, name="Counted")
        await _create_item(client, label="A", group_id=grp["id"])
        await _create_item(client, label="B", group_id=grp["id"])

        resp = await client.get(f"{BASE}/groups")
        groups = resp.json()["groups"]
        counted = [g for g in groups if g["name"] == "Counted"][0]
        assert counted["item_count"] == 2


class TestGroupGet:
    """GET /context/groups/{id} returns group detail with items."""

    async def test_get_group_detail(self, client: AsyncClient) -> None:
        """Getting a group returns its metadata and item list."""
        grp = await _create_group(client, name="Detail Test")
        item = await _create_item(client, label="In Group", group_id=grp["id"])

        resp = await client.get(f"{BASE}/groups/{grp['id']}")
        assert resp.status_code == 200
        data = resp.json()
        assert data["name"] == "Detail Test"
        assert len(data["items"]) == 1
        assert data["items"][0]["id"] == item["id"]

    async def test_get_nonexistent_returns_404(self, client: AsyncClient) -> None:
        """Getting a nonexistent group returns 404."""
        resp = await client.get(f"{BASE}/groups/does-not-exist")
        assert resp.status_code == 404


class TestGroupUpdate:
    """PUT /context/groups/{id} updates group metadata."""

    async def test_update_name(self, client: AsyncClient) -> None:
        """Updating a group's name succeeds."""
        grp = await _create_group(client, name="Old Name")
        resp = await client.put(
            f"{BASE}/groups/{grp['id']}",
            json={"name": "New Name"},
        )
        assert resp.status_code == 200
        assert resp.json()["name"] == "New Name"

    async def test_update_nonexistent_returns_404(self, client: AsyncClient) -> None:
        """Updating a nonexistent group returns 404."""
        resp = await client.put(
            f"{BASE}/groups/nope",
            json={"name": "Whatever"},
        )
        assert resp.status_code == 404


class TestGroupDelete:
    """DELETE /context/groups/{id} deletes a group and returns 204."""

    async def test_delete_returns_204(self, client: AsyncClient) -> None:
        """Deleting an existing group returns 204."""
        grp = await _create_group(client, name="To Delete")
        resp = await client.delete(f"{BASE}/groups/{grp['id']}")
        assert resp.status_code == 204

        # Verify it's gone
        resp = await client.get(f"{BASE}/groups/{grp['id']}")
        assert resp.status_code == 404

    async def test_delete_nonexistent_returns_404(self, client: AsyncClient) -> None:
        """Deleting a nonexistent group returns 404."""
        resp = await client.delete(f"{BASE}/groups/nope")
        assert resp.status_code == 404


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------


class TestContextSearch:
    """GET /context/search returns matching results."""

    async def _seed(self, client: AsyncClient) -> None:
        """Seed items for search tests."""
        await _create_item(
            client,
            kind="transcript",
            label="Standup 2026-06-10",
            content="Alice discussed the API migration.",
        )
        await _create_item(
            client,
            kind="jira_ticket",
            label="VPPA-42",
            content="As a user I want to reset my password.",
        )
        await _create_item(
            client,
            kind="text",
            label="Quick Note",
            content="Remember to update the deployment guide.",
        )

    async def test_search_by_keyword(self, client: AsyncClient) -> None:
        """Searching by keyword returns matching items."""
        await self._seed(client)
        resp = await client.get(f"{BASE}/search", params={"q": "API migration"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] >= 1
        labels = [r["label"] for r in data["results"]]
        assert "Standup 2026-06-10" in labels

    async def test_search_filter_by_kind(self, client: AsyncClient) -> None:
        """Searching with a kind filter narrows results."""
        await self._seed(client)
        resp = await client.get(f"{BASE}/search", params={"kind": "jira_ticket"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 1
        assert data["results"][0]["label"] == "VPPA-42"

    async def test_search_no_filters_returns_all(self, client: AsyncClient) -> None:
        """Searching with no filters returns all items."""
        await self._seed(client)
        resp = await client.get(f"{BASE}/search")
        assert resp.status_code == 200
        assert resp.json()["total"] == 3

    async def test_search_respects_limit(self, client: AsyncClient) -> None:
        """Search respects the limit parameter."""
        await self._seed(client)
        resp = await client.get(f"{BASE}/search", params={"limit": 1})
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["results"]) == 1
        # total should still reflect all matches
        assert data["total"] == 3

    async def test_search_result_has_snippet(self, client: AsyncClient) -> None:
        """Each search result includes a content snippet."""
        await self._seed(client)
        resp = await client.get(f"{BASE}/search", params={"q": "password"})
        assert resp.status_code == 200
        results = resp.json()["results"]
        assert len(results) >= 1
        assert "snippet" in results[0]
        assert len(results[0]["snippet"]) <= 200


# ---------------------------------------------------------------------------
# Update item
# ---------------------------------------------------------------------------


class TestUpdateItem:
    """PUT /context/{id} updates an item's label and/or group."""

    async def test_update_label(self, client: AsyncClient) -> None:
        """Updating an item's label succeeds."""
        item = await _create_item(client, label="Original")
        resp = await client.put(
            f"{BASE}/{item['id']}",
            json={"label": "Renamed"},
        )
        assert resp.status_code == 200
        assert resp.json()["label"] == "Renamed"

    async def test_update_group_id(self, client: AsyncClient) -> None:
        """Updating an item's group_id moves it to the target group."""
        grp = await _create_group(client, name="Target Group")
        item = await _create_item(client, label="Movable")
        resp = await client.put(
            f"{BASE}/{item['id']}",
            json={"group_id": grp["id"]},
        )
        assert resp.status_code == 200
        assert resp.json()["group_id"] == grp["id"]

    async def test_update_group_id_to_null(self, client: AsyncClient) -> None:
        """Sending group_id=null moves the item to Uncategorized."""
        grp = await _create_group(client, name="Source Group")
        item = await _create_item(client, label="Will Ungroup", group_id=grp["id"])
        assert item["group_id"] == grp["id"]

        resp = await client.put(
            f"{BASE}/{item['id']}",
            json={"group_id": None},
        )
        assert resp.status_code == 200
        assert resp.json()["group_id"] is None

    async def test_update_nonexistent_returns_404(self, client: AsyncClient) -> None:
        """Updating a nonexistent item returns 404."""
        resp = await client.put(
            f"{BASE}/does-not-exist",
            json={"label": "Nope"},
        )
        assert resp.status_code == 404


# ---------------------------------------------------------------------------
# Kind validation
# ---------------------------------------------------------------------------


class TestKindValidation:
    """POST /context validates the kind field against allowed values."""

    async def test_valid_kind_succeeds(self, client: AsyncClient) -> None:
        """Creating an item with a valid kind succeeds."""
        for kind in (
            "transcript",
            "jira_ticket",
            "confluence_page",
            "text",
            "skill_output",
        ):
            resp = await client.post(
                BASE,
                json={"kind": kind, "label": f"Test {kind}", "content": "x"},
            )
            assert resp.status_code == 201, f"kind={kind} should succeed"

    async def test_invalid_kind_returns_422(self, client: AsyncClient) -> None:
        """Creating an item with an invalid kind returns 422 validation error."""
        resp = await client.post(
            BASE,
            json={"kind": "invalid_kind", "label": "Bad", "content": "x"},
        )
        assert resp.status_code == 422


# ---------------------------------------------------------------------------
# Create with group
# ---------------------------------------------------------------------------


class TestCreateWithGroup:
    """POST /context with group_id creates the item in the specified group."""

    async def test_create_item_in_group(self, client: AsyncClient) -> None:
        """Creating an item with a group_id assigns it to that group."""
        grp = await _create_group(client, name="Assigned Group")
        item = await _create_item(
            client,
            label="Grouped Item",
            group_id=grp["id"],
        )
        assert item["group_id"] == grp["id"]

        # Verify via GET
        resp = await client.get(f"{BASE}/{item['id']}")
        assert resp.status_code == 200
        assert resp.json()["group_id"] == grp["id"]

    async def test_create_item_without_group(self, client: AsyncClient) -> None:
        """Creating an item without group_id leaves it uncategorized."""
        item = await _create_item(client, label="No Group")
        assert item["group_id"] is None


# ---------------------------------------------------------------------------
# List with group_id filter
# ---------------------------------------------------------------------------


class TestListContextItems:
    """GET /context?group_id= filters items to the specified group."""

    async def test_filter_by_group_id(self, client, store):
        """GET /context?group_id= filters items to the specified group."""
        group = await store.create_context_group("g1", "My Group")
        await store.create_context_item(
            item_id="in-group",
            kind="text",
            label="In Group",
            content="yes",
            group_id="g1",
        )
        await store.create_context_item(
            item_id="no-group", kind="text", label="No Group", content="no"
        )
        resp = await client.get("/harness-api-v1/context", params={"group_id": "g1"})
        assert resp.status_code == 200
        items = resp.json()["items"]
        assert len(items) == 1
        assert items[0]["id"] == "in-group"

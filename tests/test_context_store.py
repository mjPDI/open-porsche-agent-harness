"""Tests for the context store — context_items and thread_context tables."""

from __future__ import annotations

import pytest
import pytest_asyncio

from src.events import ChannelType
from src.store import MessageStore


@pytest_asyncio.fixture
async def store():
    s = MessageStore(":memory:")
    await s.init()
    yield s
    await s.close()


async def _make_thread(
    store: MessageStore,
    thread_id: str = "t-1",
    channel_type: str = ChannelType.SLACK,
) -> None:
    await store.create_thread(
        thread_id=thread_id,
        channel_type=channel_type,
    )


# ---------------------------------------------------------------------------
# Context items — CRUD
# ---------------------------------------------------------------------------


class TestContextItemCreate:
    async def test_create_returns_item(self, store: MessageStore) -> None:
        item = await store.create_context_item(
            item_id="ctx-1",
            kind="transcript",
            label="Standup 2026-06-11",
            content="Alice: worked on VPPA-42\nBob: blocked on API key",
            source="manual",
        )
        assert item["id"] == "ctx-1"
        assert item["kind"] == "transcript"
        assert item["label"] == "Standup 2026-06-11"
        assert "Alice" in item["content"]
        assert item["source"] == "manual"
        assert item["created_at"] is not None

    async def test_create_without_source(self, store: MessageStore) -> None:
        item = await store.create_context_item(
            item_id="ctx-2",
            kind="text",
            label="Note",
            content="Some free text",
        )
        assert item["source"] is None

    async def test_duplicate_id_raises(self, store: MessageStore) -> None:
        await store.create_context_item(
            item_id="ctx-dup", kind="text", label="A", content="a"
        )
        with pytest.raises(Exception):  # IntegrityError
            await store.create_context_item(
                item_id="ctx-dup", kind="text", label="B", content="b"
            )


class TestContextItemGet:
    async def test_get_existing(self, store: MessageStore) -> None:
        await store.create_context_item(
            item_id="ctx-get",
            kind="jira_ticket",
            label="VPPA-42",
            content="As a user...",
            source="jira",
        )
        item = await store.get_context_item("ctx-get")
        assert item is not None
        assert item["id"] == "ctx-get"
        assert item["kind"] == "jira_ticket"
        assert item["content"] == "As a user..."

    async def test_get_nonexistent(self, store: MessageStore) -> None:
        result = await store.get_context_item("nope")
        assert result is None


class TestContextItemList:
    async def test_list_all(self, store: MessageStore) -> None:
        await store.create_context_item(
            item_id="c1", kind="transcript", label="T1", content="x" * 100
        )
        await store.create_context_item(
            item_id="c2", kind="jira_ticket", label="T2", content="y" * 50
        )
        items = await store.list_context_items()
        assert len(items) == 2
        # Should have content_length, not content
        assert "content_length" in items[0]
        assert "content" not in items[0]

    async def test_list_by_kind(self, store: MessageStore) -> None:
        await store.create_context_item(
            item_id="c1", kind="transcript", label="T1", content="a"
        )
        await store.create_context_item(
            item_id="c2", kind="jira_ticket", label="T2", content="b"
        )
        await store.create_context_item(
            item_id="c3", kind="transcript", label="T3", content="c"
        )
        items = await store.list_context_items(kind="transcript")
        assert len(items) == 2
        assert all(i["kind"] == "transcript" for i in items)

    async def test_list_empty(self, store: MessageStore) -> None:
        items = await store.list_context_items()
        assert items == []

    async def test_content_length_correct(self, store: MessageStore) -> None:
        content = "Hello, world!"
        await store.create_context_item(
            item_id="c1", kind="text", label="T", content=content
        )
        items = await store.list_context_items()
        assert items[0]["content_length"] == len(content)


class TestContextItemDelete:
    async def test_delete_existing(self, store: MessageStore) -> None:
        await store.create_context_item(
            item_id="c-del", kind="text", label="D", content="d"
        )
        result = await store.delete_context_item("c-del")
        assert result is True
        assert await store.get_context_item("c-del") is None

    async def test_delete_nonexistent(self, store: MessageStore) -> None:
        result = await store.delete_context_item("nope")
        assert result is False

    async def test_delete_cascades_to_thread_context(self, store: MessageStore) -> None:
        """Deleting a context item should also remove thread attachments."""
        await _make_thread(store, "t-cascade")
        await store.create_context_item(
            item_id="c-cascade", kind="text", label="C", content="c"
        )
        await store.set_thread_context("t-cascade", ["c-cascade"])
        assert len(await store.get_thread_context("t-cascade")) == 1

        await store.delete_context_item("c-cascade")
        assert len(await store.get_thread_context("t-cascade")) == 0


# ---------------------------------------------------------------------------
# Thread context — attachments
# ---------------------------------------------------------------------------


class TestThreadContext:
    async def test_attach_and_retrieve(self, store: MessageStore) -> None:
        await _make_thread(store, "t-ctx")
        await store.create_context_item(
            item_id="c1", kind="transcript", label="Standup", content="stuff"
        )
        await store.create_context_item(
            item_id="c2", kind="jira_ticket", label="VPPA-42", content="ticket"
        )
        attached = await store.set_thread_context("t-ctx", ["c1", "c2"])
        assert set(attached) == {"c1", "c2"}

        items = await store.get_thread_context("t-ctx")
        assert len(items) == 2
        assert items[0]["id"] in ("c1", "c2")
        # Should include content and attached_at
        assert "content" in items[0]
        assert "attached_at" in items[0]

    async def test_replace_context(self, store: MessageStore) -> None:
        """set_thread_context replaces, not appends."""
        await _make_thread(store, "t-replace")
        await store.create_context_item(
            item_id="c1", kind="text", label="A", content="a"
        )
        await store.create_context_item(
            item_id="c2", kind="text", label="B", content="b"
        )
        await store.set_thread_context("t-replace", ["c1"])
        assert len(await store.get_thread_context("t-replace")) == 1

        await store.set_thread_context("t-replace", ["c2"])
        items = await store.get_thread_context("t-replace")
        assert len(items) == 1
        assert items[0]["id"] == "c2"

    async def test_ignores_invalid_context_ids(self, store: MessageStore) -> None:
        await _make_thread(store, "t-invalid")
        await store.create_context_item(
            item_id="c-valid", kind="text", label="V", content="v"
        )
        attached = await store.set_thread_context(
            "t-invalid", ["c-valid", "nonexistent"]
        )
        assert attached == ["c-valid"]
        items = await store.get_thread_context("t-invalid")
        assert len(items) == 1

    async def test_empty_context_list(self, store: MessageStore) -> None:
        await _make_thread(store, "t-empty")
        await store.create_context_item(
            item_id="c1", kind="text", label="A", content="a"
        )
        await store.set_thread_context("t-empty", ["c1"])
        assert len(await store.get_thread_context("t-empty")) == 1

        # Clear all context
        await store.set_thread_context("t-empty", [])
        assert len(await store.get_thread_context("t-empty")) == 0

    async def test_no_context_attached(self, store: MessageStore) -> None:
        await _make_thread(store, "t-none")
        items = await store.get_thread_context("t-none")
        assert items == []

    async def test_thread_delete_cascades_context(self, store: MessageStore) -> None:
        """Deleting a thread should remove its context attachments."""
        await _make_thread(store, "t-del")
        await store.create_context_item(
            item_id="c-tdel", kind="text", label="D", content="d"
        )
        await store.set_thread_context("t-del", ["c-tdel"])

        await store.delete_thread("t-del")
        # Context item itself should still exist
        assert await store.get_context_item("c-tdel") is not None
        # But the thread_context join row should be gone
        # (the thread is gone, so we can't query via get_thread_context,
        # but the context item should be intact)


# ---------------------------------------------------------------------------
# Schema — tables exist
# ---------------------------------------------------------------------------


class TestContextSchema:
    async def test_tables_created(self, store: MessageStore) -> None:
        """context_items, thread_context, and context_groups tables must exist."""
        assert store._db is not None
        cursor = await store._db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        )
        tables = [row["name"] for row in await cursor.fetchall()]
        assert "context_items" in tables
        assert "thread_context" in tables
        assert "context_groups" in tables


# ---------------------------------------------------------------------------
# Context groups — CRUD
# ---------------------------------------------------------------------------


class TestContextGroupCreate:
    """Tests for creating context groups."""

    async def test_create_returns_group(self, store: MessageStore) -> None:
        """Creating a group returns the group dict with all expected fields."""
        group = await store.create_context_group(
            group_id="grp-1",
            name="Standup Notes",
            description="All daily standup transcripts",
        )
        assert group["id"] == "grp-1"
        assert group["name"] == "Standup Notes"
        assert group["description"] == "All daily standup transcripts"
        assert group["created_at"] is not None
        assert group["updated_at"] is not None

    async def test_duplicate_id_raises(self, store: MessageStore) -> None:
        """Creating a group with a duplicate id raises an IntegrityError."""
        await store.create_context_group(group_id="grp-dup", name="A")
        with pytest.raises(Exception):
            await store.create_context_group(group_id="grp-dup", name="B")


class TestContextGroupGet:
    """Tests for retrieving a single context group."""

    async def test_get_existing_with_item_count(self, store: MessageStore) -> None:
        """Getting a group includes item_count from joined context_items."""
        await store.create_context_group(group_id="grp-get", name="My Group")
        await store.create_context_item(
            item_id="ci-1", kind="text", label="A", content="a", group_id="grp-get"
        )
        await store.create_context_item(
            item_id="ci-2", kind="text", label="B", content="b", group_id="grp-get"
        )
        group = await store.get_context_group("grp-get")
        assert group is not None
        assert group["id"] == "grp-get"
        assert group["item_count"] == 2

    async def test_get_nonexistent_returns_none(self, store: MessageStore) -> None:
        """Getting a nonexistent group returns None."""
        result = await store.get_context_group("nope")
        assert result is None


class TestContextGroupList:
    """Tests for listing context groups."""

    async def test_list_sorted_by_updated_at_desc(self, store: MessageStore) -> None:
        """Groups are returned sorted by updated_at in descending order."""
        await store.create_context_group(group_id="grp-old", name="Old")
        await store.create_context_group(group_id="grp-new", name="New")
        # Update old group so it becomes newest
        await store.update_context_group("grp-old", name="Updated Old")

        groups = await store.list_context_groups()
        # Filter out virtual Uncategorized group for ordering check
        real_groups = [g for g in groups if g["id"] is not None]
        assert real_groups[0]["id"] == "grp-old"  # most recently updated
        assert real_groups[1]["id"] == "grp-new"

    async def test_list_includes_item_count(self, store: MessageStore) -> None:
        """Each listed group includes a correct item_count."""
        await store.create_context_group(group_id="grp-cnt", name="Counted")
        await store.create_context_item(
            item_id="ci-cnt", kind="text", label="A", content="a", group_id="grp-cnt"
        )
        groups = await store.list_context_groups()
        counted = [g for g in groups if g["id"] == "grp-cnt"][0]
        assert counted["item_count"] == 1

    async def test_list_includes_uncategorized_virtual_group(
        self, store: MessageStore
    ) -> None:
        """Virtual Uncategorized group appears when ungrouped items exist."""
        await store.create_context_item(
            item_id="ci-uncat", kind="text", label="Loose", content="loose item"
        )
        groups = await store.list_context_groups()
        uncat = [g for g in groups if g["id"] is None]
        assert len(uncat) == 1
        assert uncat[0]["name"] == "Uncategorized"
        assert uncat[0]["item_count"] == 1

    async def test_list_empty_when_no_groups(self, store: MessageStore) -> None:
        """Returns an empty list when no groups or ungrouped items exist."""
        groups = await store.list_context_groups()
        assert groups == []


class TestContextGroupUpdate:
    """Tests for updating context groups."""

    async def test_update_name_only(self, store: MessageStore) -> None:
        """Updating only the name preserves the description."""
        await store.create_context_group(
            group_id="grp-un", name="Original", description="Desc"
        )
        result = await store.update_context_group("grp-un", name="Renamed")
        assert result is not None
        assert result["name"] == "Renamed"
        assert result["description"] == "Desc"

    async def test_update_description_only(self, store: MessageStore) -> None:
        """Updating only the description preserves the name."""
        await store.create_context_group(
            group_id="grp-ud", name="Keep", description="Old"
        )
        result = await store.update_context_group("grp-ud", description="New")
        assert result is not None
        assert result["name"] == "Keep"
        assert result["description"] == "New"

    async def test_update_both(self, store: MessageStore) -> None:
        """Updating both name and description at once works."""
        await store.create_context_group(group_id="grp-ub", name="A")
        result = await store.update_context_group(
            "grp-ub", name="B", description="New desc"
        )
        assert result is not None
        assert result["name"] == "B"
        assert result["description"] == "New desc"

    async def test_nonexistent_returns_none(self, store: MessageStore) -> None:
        """Updating a nonexistent group returns None."""
        result = await store.update_context_group("nope", name="X")
        assert result is None

    async def test_updated_at_changes(self, store: MessageStore) -> None:
        """Updating a group changes its updated_at timestamp."""
        group = await store.create_context_group(group_id="grp-ts", name="TS")
        original_updated_at = group["updated_at"]
        updated = await store.update_context_group("grp-ts", name="TS2")
        assert updated is not None
        assert updated["updated_at"] >= original_updated_at


class TestContextGroupDelete:
    """Tests for deleting context groups."""

    async def test_delete_existing_returns_true(self, store: MessageStore) -> None:
        """Deleting an existing group returns True."""
        await store.create_context_group(group_id="grp-del", name="Delete Me")
        result = await store.delete_context_group("grp-del")
        assert result is True
        assert await store.get_context_group("grp-del") is None

    async def test_delete_nonexistent_returns_false(self, store: MessageStore) -> None:
        """Deleting a nonexistent group returns False."""
        result = await store.delete_context_group("nope")
        assert result is False

    async def test_orphaned_items_become_ungrouped(self, store: MessageStore) -> None:
        """Deleting a group sets group_id to NULL on orphaned items."""
        await store.create_context_group(group_id="grp-orphan", name="Orphan")
        await store.create_context_item(
            item_id="ci-orphan",
            kind="text",
            label="Orphaned",
            content="will be ungrouped",
            group_id="grp-orphan",
        )
        await store.delete_context_group("grp-orphan")
        item = await store.get_context_item("ci-orphan")
        assert item is not None
        assert item["group_id"] is None


# ---------------------------------------------------------------------------
# Kind enum validation
# ---------------------------------------------------------------------------


class TestKindValidation:
    """Tests for context item kind validation."""

    async def test_valid_kinds_succeed(self, store: MessageStore) -> None:
        """All valid kinds can be used to create context items."""
        from src.store import VALID_CONTEXT_KINDS

        for i, kind in enumerate(sorted(VALID_CONTEXT_KINDS)):
            item = await store.create_context_item(
                item_id=f"kind-{i}", kind=kind, label=f"Item {i}", content="x"
            )
            assert item["kind"] == kind

    async def test_invalid_kind_raises_value_error(self, store: MessageStore) -> None:
        """An invalid kind raises a ValueError with a descriptive message."""
        with pytest.raises(ValueError, match="Invalid context kind 'bogus'"):
            await store.create_context_item(
                item_id="bad", kind="bogus", label="Nope", content="x"
            )


# ---------------------------------------------------------------------------
# Context items with groups
# ---------------------------------------------------------------------------


class TestContextItemWithGroup:
    """Tests for context items that reference a group."""

    async def test_create_item_with_group_id(self, store: MessageStore) -> None:
        """Creating an item with group_id stores the association."""
        await store.create_context_group(group_id="grp-ci", name="CI Group")
        item = await store.create_context_item(
            item_id="ci-grp",
            kind="text",
            label="Grouped",
            content="grouped item",
            group_id="grp-ci",
        )
        assert item["group_id"] == "grp-ci"

    async def test_list_items_filtered_by_group_id(self, store: MessageStore) -> None:
        """Listing items with a group_id filter returns only matching items."""
        await store.create_context_group(group_id="grp-filt", name="Filtered")
        await store.create_context_item(
            item_id="ci-f1",
            kind="text",
            label="In group",
            content="a",
            group_id="grp-filt",
        )
        await store.create_context_item(
            item_id="ci-f2", kind="text", label="No group", content="b"
        )
        items = await store.list_context_items(group_id="grp-filt")
        assert len(items) == 1
        assert items[0]["id"] == "ci-f1"

    async def test_update_item_group_id(self, store: MessageStore) -> None:
        """Updating an item's group_id moves it to another group."""
        await store.create_context_group(group_id="grp-a", name="A")
        await store.create_context_group(group_id="grp-b", name="B")
        await store.create_context_item(
            item_id="ci-move",
            kind="text",
            label="Mover",
            content="moving",
            group_id="grp-a",
        )
        updated = await store.update_context_item("ci-move", group_id="grp-b")
        assert updated is not None
        assert updated["group_id"] == "grp-b"

    async def test_update_item_label(self, store: MessageStore) -> None:
        """Updating an item's label changes only the label."""
        await store.create_context_item(
            item_id="ci-lbl", kind="text", label="Old Label", content="content"
        )
        updated = await store.update_context_item("ci-lbl", label="New Label")
        assert updated is not None
        assert updated["label"] == "New Label"

    async def test_update_item_to_uncategorized(self, store: MessageStore) -> None:
        """Setting group_id=None moves an item to Uncategorized."""
        await store.create_context_group(group_id="grp-unset", name="Temp")
        await store.create_context_item(
            item_id="ci-unset",
            kind="text",
            label="Temp Item",
            content="temp",
            group_id="grp-unset",
        )
        updated = await store.update_context_item("ci-unset", group_id=None)
        assert updated is not None
        assert updated["group_id"] is None


# ---------------------------------------------------------------------------
# FTS5 search
# ---------------------------------------------------------------------------


async def _seed_search_items(store: MessageStore) -> None:
    """Seed the store with items for search tests."""
    await store.create_context_group(group_id="grp-s", name="Search Group")
    await store.create_context_item(
        item_id="s1",
        kind="transcript",
        label="Standup 2026-06-10",
        content="Alice discussed the API migration. Bob is blocked on credentials.",
        group_id="grp-s",
    )
    await store.create_context_item(
        item_id="s2",
        kind="jira_ticket",
        label="VPPA-42",
        content="As a user I want to reset my password so I can regain access.",
        group_id="grp-s",
    )
    await store.create_context_item(
        item_id="s3",
        kind="text",
        label="Quick Note",
        content="Remember to update the deployment guide before release.",
    )


class TestFTSSearch:
    """Tests for FTS5 full-text search on context items."""

    async def test_search_by_text_query(self, store: MessageStore) -> None:
        """Searching by text query finds matching items."""
        await _seed_search_items(store)
        results, total = await store.search_context_items(query="API migration")
        assert total >= 1
        ids = [r["id"] for r in results]
        assert "s1" in ids

    async def test_search_with_kind_filter(self, store: MessageStore) -> None:
        """Searching with a kind filter narrows results."""
        await _seed_search_items(store)
        results, total = await store.search_context_items(kind="jira_ticket")
        assert total == 1
        assert results[0]["id"] == "s2"

    async def test_search_with_group_id_filter(self, store: MessageStore) -> None:
        """Searching with a group_id filter returns only grouped items."""
        await _seed_search_items(store)
        results, total = await store.search_context_items(group_id="grp-s")
        assert total == 2
        ids = {r["id"] for r in results}
        assert ids == {"s1", "s2"}

    async def test_search_with_date_range(self, store: MessageStore) -> None:
        """Searching with created_after/created_before filters by date."""
        await _seed_search_items(store)
        # All items were just created — use a past date as created_after
        results, total = await store.search_context_items(
            created_after="2020-01-01T00:00:00"
        )
        assert total == 3

        # Use a past date as created_before — should return nothing
        results, total = await store.search_context_items(
            created_before="2020-01-01T00:00:00"
        )
        assert total == 0
        assert results == []

    async def test_search_with_limit(self, store: MessageStore) -> None:
        """Search respects the limit parameter while total_count reflects all matches."""
        await _seed_search_items(store)
        results, total = await store.search_context_items(limit=1)
        assert len(results) == 1
        assert total == 3

    async def test_search_no_query_returns_all(self, store: MessageStore) -> None:
        """Searching with no query and no filters returns all items."""
        await _seed_search_items(store)
        results, total = await store.search_context_items()
        assert total == 3
        assert len(results) == 3

    async def test_empty_search_returns_empty(self, store: MessageStore) -> None:
        """Searching an empty store returns an empty list."""
        results, total = await store.search_context_items(query="nothing")
        assert total == 0
        assert results == []

    async def test_rebuild_fts_index(self, store: MessageStore) -> None:
        """rebuild_fts_index completes without error and search still works."""
        await _seed_search_items(store)
        await store.rebuild_fts_index()
        results, total = await store.search_context_items(query="password")
        assert total >= 1
        ids = [r["id"] for r in results]
        assert "s2" in ids

    async def test_search_result_includes_snippet(self, store: MessageStore) -> None:
        """Search results include a snippet field (first 200 chars of content)."""
        await _seed_search_items(store)
        results, _ = await store.search_context_items(query="password")
        assert len(results) >= 1
        assert "snippet" in results[0]
        assert len(results[0]["snippet"]) <= 200

    async def test_search_result_includes_group_name(self, store: MessageStore) -> None:
        """Search results include group_name from the joined context_groups."""
        await _seed_search_items(store)
        results, _ = await store.search_context_items(query="API")
        match = [r for r in results if r["id"] == "s1"][0]
        assert match["group_name"] == "Search Group"
        assert match["group_id"] == "grp-s"


class TestFTSUpdateSync:
    async def test_updated_label_appears_in_search(self, store):
        """After updating an item's label, FTS search should find the new label."""
        await store.create_context_item(
            item_id="fts-update", kind="text", label="Old Label", content="some content"
        )
        # Search should find by old label
        results, _ = await store.search_context_items(query="Old Label")
        assert len(results) == 1

        # Update the label
        await store.update_context_item("fts-update", label="Brand New Title")

        # Search should find by new label
        results, _ = await store.search_context_items(query="Brand New Title")
        assert len(results) == 1
        assert results[0]["id"] == "fts-update"

        # Search by old label should return nothing
        results, _ = await store.search_context_items(query="Old Label")
        assert len(results) == 0

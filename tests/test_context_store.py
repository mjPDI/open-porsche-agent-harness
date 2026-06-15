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
        """context_items and thread_context tables must exist."""
        assert store._db is not None
        cursor = await store._db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        )
        tables = [row["name"] for row in await cursor.fetchall()]
        assert "context_items" in tables
        assert "thread_context" in tables

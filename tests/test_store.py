from __future__ import annotations

import json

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


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _make_thread(
    store: MessageStore,
    thread_id: str = "t-1",
    channel_type: str = ChannelType.SLACK,
    channel_ref: str | None = "C12345",
    metadata: dict | None = None,
) -> None:
    await store.create_thread(
        thread_id=thread_id,
        channel_type=channel_type,
        channel_ref=channel_ref,
        metadata=metadata,
    )


# ---------------------------------------------------------------------------
# Init
# ---------------------------------------------------------------------------


class TestInit:
    async def test_creates_tables(self, store: MessageStore) -> None:
        """Tables 'threads' and 'messages' must exist after init."""
        assert store._db is not None
        cursor = await store._db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        )
        tables = [row["name"] for row in await cursor.fetchall()]
        assert "threads" in tables
        assert "messages" in tables

    async def test_wal_mode_enabled(self, store: MessageStore) -> None:
        """init() issues PRAGMA journal_mode=WAL.

        In-memory databases always report 'memory' because WAL requires a
        file, but the pragma is still executed without error.
        """
        assert store._db is not None
        cursor = await store._db.execute("PRAGMA journal_mode")
        row = await cursor.fetchone()
        # :memory: databases cannot use WAL; SQLite silently keeps 'memory'
        assert row is not None
        assert row[0] == "memory"

    async def test_foreign_keys_enabled(self, store: MessageStore) -> None:
        assert store._db is not None
        cursor = await store._db.execute("PRAGMA foreign_keys")
        row = await cursor.fetchone()
        assert row is not None
        assert row[0] == 1


# ---------------------------------------------------------------------------
# create_thread
# ---------------------------------------------------------------------------


class TestCreateThread:
    async def test_basic_create(self, store: MessageStore) -> None:
        await _make_thread(store, thread_id="t-1", metadata={"source": "test"})
        thread = await store.get_thread("t-1")

        assert thread is not None
        assert thread["id"] == "t-1"
        assert thread["channel_type"] == ChannelType.SLACK
        assert thread["channel_ref"] == "C12345"
        assert thread["state"] == "active"
        assert thread["metadata"] == {"source": "test"}
        assert thread["created_at"] is not None

    async def test_create_without_optional_fields(self, store: MessageStore) -> None:
        await store.create_thread(thread_id="t-2", channel_type=ChannelType.HTTP_API)
        thread = await store.get_thread("t-2")

        assert thread is not None
        assert thread["channel_ref"] is None
        assert thread["metadata"] is None

    async def test_duplicate_thread_id_raises(self, store: MessageStore) -> None:
        await _make_thread(store, thread_id="dup-1")
        with pytest.raises(Exception):
            await _make_thread(store, thread_id="dup-1")


# ---------------------------------------------------------------------------
# Messages
# ---------------------------------------------------------------------------


class TestMessages:
    async def test_add_message(self, store: MessageStore) -> None:
        await _make_thread(store)
        await store.add_message("t-1", role="user", content="Hello")

        history = await store.get_history("t-1")
        assert len(history) == 1
        assert history[0] == {"role": "user", "content": "Hello"}

    async def test_add_message_with_event_fields(self, store: MessageStore) -> None:
        await _make_thread(store)
        await store.add_message(
            "t-1",
            role="assistant",
            content="Reply",
            event_type="message",
            event_id="evt-42",
        )
        history = await store.get_history("t-1")
        assert len(history) == 1
        # get_history only returns role + content
        assert history[0] == {"role": "assistant", "content": "Reply"}

    async def test_get_history_returns_insertion_order(
        self, store: MessageStore
    ) -> None:
        await _make_thread(store)
        await store.add_message("t-1", role="user", content="first")
        await store.add_message("t-1", role="assistant", content="second")
        await store.add_message("t-1", role="user", content="third")

        history = await store.get_history("t-1")
        assert len(history) == 3
        assert history[0]["content"] == "first"
        assert history[1]["content"] == "second"
        assert history[2]["content"] == "third"
        assert [m["role"] for m in history] == ["user", "assistant", "user"]

    async def test_get_history_empty_for_nonexistent_thread(
        self, store: MessageStore
    ) -> None:
        result = await store.get_history("does-not-exist")
        assert result == []

    async def test_get_history_empty_for_thread_with_no_messages(
        self, store: MessageStore
    ) -> None:
        await _make_thread(store)
        result = await store.get_history("t-1")
        assert result == []

    async def test_tool_call_metadata_persisted(self, store: MessageStore) -> None:
        """tool_calls and tool_call_id survive a round-trip through the store."""
        await _make_thread(store)
        tool_calls_json = json.dumps(
            [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "search", "arguments": "{}"},
                }
            ]
        )
        await store.add_message(
            "t-1",
            role="assistant",
            content="Let me search.",
            tool_calls=tool_calls_json,
        )
        await store.add_message(
            "t-1",
            role="tool",
            content="result here",
            tool_call_id="call_1",
        )

        history = await store.get_history("t-1")
        assert len(history) == 2
        assert history[0]["tool_calls"] == json.loads(tool_calls_json)
        assert history[1]["tool_call_id"] == "call_1"

    async def test_legacy_tool_messages_without_tool_call_id_dropped(
        self, store: MessageStore
    ) -> None:
        """Pre-migration tool messages (NULL tool_call_id) are silently dropped."""
        await _make_thread(store)
        await store.add_message("t-1", role="user", content="search for X")
        await store.add_message("t-1", role="assistant", content="Sure, searching...")
        # Simulate a legacy tool message written before the v3 migration
        await store.add_message("t-1", role="tool", content="results here")
        await store.add_message("t-1", role="assistant", content="Found it!")

        history = await store.get_history("t-1")
        roles = [m["role"] for m in history]
        assert "tool" not in roles, "Legacy tool messages should be dropped"
        assert len(history) == 3  # user, assistant, assistant


# ---------------------------------------------------------------------------
# get_thread
# ---------------------------------------------------------------------------


class TestGetThread:
    async def test_returns_full_dict(self, store: MessageStore) -> None:
        await _make_thread(
            store,
            thread_id="t-100",
            channel_type=ChannelType.OPENAI_COMPAT,
            channel_ref="ref-xyz",
            metadata={"model": "gpt-4"},
        )
        thread = await store.get_thread("t-100")
        assert thread is not None
        assert set(thread.keys()) == {
            "id",
            "channel_type",
            "channel_ref",
            "state",
            "metadata",
            "created_at",
        }
        assert thread["id"] == "t-100"
        assert thread["channel_type"] == ChannelType.OPENAI_COMPAT
        assert thread["channel_ref"] == "ref-xyz"
        assert thread["metadata"] == {"model": "gpt-4"}

    async def test_returns_none_for_missing_thread(self, store: MessageStore) -> None:
        assert await store.get_thread("nope") is None


# ---------------------------------------------------------------------------
# list_threads
# ---------------------------------------------------------------------------


class TestListThreads:
    async def test_lists_all_threads(self, store: MessageStore) -> None:
        await _make_thread(store, thread_id="a", channel_type=ChannelType.SLACK)
        await _make_thread(store, thread_id="b", channel_type=ChannelType.HTTP_API)
        await _make_thread(store, thread_id="c", channel_type=ChannelType.OPENAI_COMPAT)

        threads = await store.list_threads()
        assert len(threads) == 3
        ids = {t["id"] for t in threads}
        assert ids == {"a", "b", "c"}

    async def test_filter_by_channel_type(self, store: MessageStore) -> None:
        await _make_thread(store, thread_id="s1", channel_type=ChannelType.SLACK)
        await _make_thread(store, thread_id="s2", channel_type=ChannelType.SLACK)
        await _make_thread(store, thread_id="h1", channel_type=ChannelType.HTTP_API)

        slack_threads = await store.list_threads(channel_type=ChannelType.SLACK)
        assert len(slack_threads) == 2
        assert all(t["channel_type"] == ChannelType.SLACK for t in slack_threads)

        http_threads = await store.list_threads(channel_type=ChannelType.HTTP_API)
        assert len(http_threads) == 1
        assert http_threads[0]["id"] == "h1"

    async def test_filter_returns_empty_for_unused_channel(
        self, store: MessageStore
    ) -> None:
        await _make_thread(store, thread_id="x", channel_type=ChannelType.SLACK)
        result = await store.list_threads(channel_type=ChannelType.OPENAI_COMPAT)
        assert result == []

    async def test_list_threads_ordered_by_created_at(
        self, store: MessageStore
    ) -> None:
        # Insertion order == created_at order since timestamps are generated sequentially
        await _make_thread(store, thread_id="first", channel_type=ChannelType.SLACK)
        await _make_thread(store, thread_id="second", channel_type=ChannelType.SLACK)
        await _make_thread(store, thread_id="third", channel_type=ChannelType.SLACK)

        threads = await store.list_threads()
        assert [t["id"] for t in threads] == ["first", "second", "third"]


# ---------------------------------------------------------------------------
# update_thread_metadata
# ---------------------------------------------------------------------------


class TestUpdateThreadMetadata:
    async def test_sets_metadata(self, store: MessageStore) -> None:
        await _make_thread(store, thread_id="m-1", metadata=None)
        await store.update_thread_metadata("m-1", {"key": "value"})

        thread = await store.get_thread("m-1")
        assert thread is not None
        assert thread["metadata"] == {"key": "value"}

    async def test_replaces_existing_metadata(self, store: MessageStore) -> None:
        await _make_thread(store, thread_id="m-2", metadata={"old": True})
        await store.update_thread_metadata("m-2", {"new": True})

        thread = await store.get_thread("m-2")
        assert thread is not None
        # update_thread_metadata replaces the full JSON blob
        assert thread["metadata"] == {"new": True}
        assert "old" not in thread["metadata"]

    async def test_merge_by_caller(self, store: MessageStore) -> None:
        """Callers can merge by reading, updating the dict, then writing back."""
        await _make_thread(store, thread_id="m-3", metadata={"a": 1})

        existing = await store.get_thread("m-3")
        assert existing is not None
        merged = {**(existing["metadata"] or {}), "b": 2}
        await store.update_thread_metadata("m-3", merged)

        thread = await store.get_thread("m-3")
        assert thread is not None
        assert thread["metadata"] == {"a": 1, "b": 2}


# ---------------------------------------------------------------------------
# Channel types
# ---------------------------------------------------------------------------


class TestChannelTypes:
    @pytest.mark.parametrize(
        "channel_type",
        [ChannelType.SLACK, ChannelType.OPENAI_COMPAT, ChannelType.HTTP_API],
    )
    async def test_roundtrip_channel_type(
        self, store: MessageStore, channel_type: ChannelType
    ) -> None:
        tid = f"ct-{channel_type}"
        await store.create_thread(thread_id=tid, channel_type=channel_type)
        thread = await store.get_thread(tid)
        assert thread is not None
        assert thread["channel_type"] == channel_type

    @pytest.mark.parametrize(
        "channel_type",
        [ChannelType.SLACK, ChannelType.OPENAI_COMPAT, ChannelType.HTTP_API],
    )
    async def test_list_filter_per_channel_type(
        self, store: MessageStore, channel_type: ChannelType
    ) -> None:
        # Create one thread per channel type, then filter
        for ct in ChannelType:
            await store.create_thread(thread_id=f"f-{ct}", channel_type=ct)

        filtered = await store.list_threads(channel_type=channel_type)
        assert len(filtered) == 1
        assert filtered[0]["channel_type"] == channel_type

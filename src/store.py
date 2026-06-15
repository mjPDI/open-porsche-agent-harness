"""
SQLite-backed message and thread persistence.

Uses aiosqlite for async access with WAL mode for concurrent reads.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import aiosqlite
import structlog

log = structlog.get_logger()

# Schema design: `threads` owns the channel identity (type + external ref)
# and acts as the parent.  `messages` is an append-only log keyed by
# auto-increment id, ordered within each thread for history replay.
_SCHEMA = """\
CREATE TABLE IF NOT EXISTS threads (
    id TEXT PRIMARY KEY,
    channel_type TEXT NOT NULL,
    channel_ref TEXT,
    state TEXT NOT NULL DEFAULT 'active',
    metadata JSON,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id TEXT NOT NULL REFERENCES threads(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    content TEXT,
    event_type TEXT,
    event_id TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_messages_thread ON messages(thread_id, id);
CREATE INDEX IF NOT EXISTS idx_threads_channel ON threads(channel_type);

CREATE TABLE IF NOT EXISTS context_items (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    label TEXT NOT NULL,
    content TEXT NOT NULL,
    source TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS thread_context (
    thread_id TEXT NOT NULL REFERENCES threads(id) ON DELETE CASCADE,
    context_id TEXT NOT NULL REFERENCES context_items(id) ON DELETE CASCADE,
    attached_at TEXT NOT NULL,
    PRIMARY KEY (thread_id, context_id)
);

CREATE INDEX IF NOT EXISTS idx_context_items_kind ON context_items(kind);
CREATE INDEX IF NOT EXISTS idx_thread_context_thread ON thread_context(thread_id);
"""


class MessageStore:
    """Async SQLite store for conversation threads and messages."""

    def __init__(self, db_path: str = "data/harness.db") -> None:
        # Pass db_path=":memory:" in tests to avoid touching the filesystem.
        self._db_path = db_path
        self._db: aiosqlite.Connection | None = None

    async def init(self) -> None:
        """Open the database, enable WAL mode and foreign keys, and create tables.

        WAL mode allows concurrent readers while a single writer commits,
        which matters when drain tasks persist messages while the HTTP API
        reads thread state.
        """
        if self._db_path != ":memory:":
            Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)

        self._db = await aiosqlite.connect(self._db_path)
        self._db.row_factory = aiosqlite.Row

        await self._db.execute("PRAGMA journal_mode=WAL")
        await self._db.execute("PRAGMA foreign_keys=ON")
        await self._db.executescript(_SCHEMA)
        await self._db.commit()

        log.info("store_initialized", db_path=self._db_path)

    async def close(self) -> None:
        """Close the database connection."""
        if self._db is not None:
            await self._db.close()
            self._db = None

    async def create_thread(
        self,
        thread_id: str,
        channel_type: str,
        channel_ref: str | None = None,
        metadata: dict | None = None,
    ) -> None:
        """Insert a new conversation thread.

        Raises ``IntegrityError`` if ``thread_id`` already exists (PK constraint).
        """
        assert self._db is not None
        created_at = datetime.now(timezone.utc).isoformat()
        await self._db.execute(
            "INSERT INTO threads (id, channel_type, channel_ref, metadata, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                thread_id,
                channel_type,
                channel_ref,
                json.dumps(metadata) if metadata else None,
                created_at,
            ),
        )
        await self._db.commit()

    async def add_message(
        self,
        thread_id: str,
        role: str,
        content: str,
        event_type: str | None = None,
        event_id: str | None = None,
    ) -> None:
        """Append a message to a thread.

        Called from Thread.add_message as a write-behind persistence layer.
        """
        assert self._db is not None
        created_at = datetime.now(timezone.utc).isoformat()
        await self._db.execute(
            "INSERT INTO messages (thread_id, role, content, event_type, event_id, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (thread_id, role, content, event_type, event_id, created_at),
        )
        await self._db.commit()

    async def get_history(self, thread_id: str) -> list[dict]:
        """Return the message history for a thread as ``[{role, content}, ...]``.

        Returns the same shape as ``thread.history``, but WITHOUT tool_call
        metadata (tool_calls, tool_call_id) — those live only in-memory.
        """
        assert self._db is not None
        cursor = await self._db.execute(
            "SELECT role, content FROM messages WHERE thread_id = ? ORDER BY id",
            (thread_id,),
        )
        rows = await cursor.fetchall()
        return [{"role": row["role"], "content": row["content"]} for row in rows]

    async def get_thread(self, thread_id: str) -> dict | None:
        """Return thread metadata or ``None`` if not found."""
        assert self._db is not None
        cursor = await self._db.execute(
            "SELECT id, channel_type, channel_ref, state, metadata, created_at "
            "FROM threads WHERE id = ?",
            (thread_id,),
        )
        row = await cursor.fetchone()
        if row is None:
            return None
        return {
            "id": row["id"],
            "channel_type": row["channel_type"],
            "channel_ref": row["channel_ref"],
            "state": row["state"],
            "metadata": json.loads(row["metadata"]) if row["metadata"] else None,
            "created_at": row["created_at"],
        }

    async def list_threads(self, channel_type: str | None = None) -> list[dict]:
        """List threads, optionally filtered by channel type.

        Used by SlackAdapter (and similar) to rebuild channel→thread
        mappings on restart.
        """
        assert self._db is not None
        if channel_type is not None:
            cursor = await self._db.execute(
                "SELECT id, channel_type, channel_ref, state, metadata, created_at "
                "FROM threads WHERE channel_type = ? ORDER BY created_at",
                (channel_type,),
            )
        else:
            cursor = await self._db.execute(
                "SELECT id, channel_type, channel_ref, state, metadata, created_at "
                "FROM threads ORDER BY created_at",
            )
        rows = await cursor.fetchall()
        return [
            {
                "id": row["id"],
                "channel_type": row["channel_type"],
                "channel_ref": row["channel_ref"],
                "state": row["state"],
                "metadata": json.loads(row["metadata"]) if row["metadata"] else None,
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    async def delete_thread(self, thread_id: str) -> None:
        """Delete a thread and all its messages from the store."""
        assert self._db is not None
        await self._db.execute("DELETE FROM messages WHERE thread_id = ?", (thread_id,))
        await self._db.execute("DELETE FROM threads WHERE id = ?", (thread_id,))
        await self._db.commit()

    async def update_thread_servers(
        self, thread_id: str, mcp_servers: list[str]
    ) -> None:
        """Update the MCP server list for a thread.

        Reads existing metadata, merges in the mcp_servers key, and writes back.
        """
        assert self._db is not None
        cursor = await self._db.execute(
            "SELECT metadata FROM threads WHERE id = ?", (thread_id,)
        )
        row = await cursor.fetchone()
        if row is None:
            return
        existing = json.loads(row["metadata"]) if row["metadata"] else {}
        existing["mcp_servers"] = mcp_servers
        await self._db.execute(
            "UPDATE threads SET metadata = ? WHERE id = ?",
            (json.dumps(existing), thread_id),
        )
        await self._db.commit()

    async def get_message_count(self, thread_id: str) -> int:
        """Return the number of messages for a thread."""
        assert self._db is not None
        cursor = await self._db.execute(
            "SELECT COUNT(*) AS cnt FROM messages WHERE thread_id = ?",
            (thread_id,),
        )
        row = await cursor.fetchone()
        return row["cnt"] if row else 0

    async def get_all_message_counts(self) -> dict[str, int]:
        """Return message counts for all threads in a single query."""
        assert self._db is not None
        cursor = await self._db.execute(
            "SELECT thread_id, COUNT(*) AS cnt FROM messages GROUP BY thread_id",
        )
        rows = await cursor.fetchall()
        return {row["thread_id"]: row["cnt"] for row in rows}

    async def update_thread_metadata(self, thread_id: str, metadata: dict) -> None:
        """Replace the metadata JSON for a thread.

        This is a full REPLACE, not a merge — caller must read-merge-write
        if partial updates are needed.
        """
        assert self._db is not None
        await self._db.execute(
            "UPDATE threads SET metadata = ? WHERE id = ?",
            (json.dumps(metadata), thread_id),
        )
        await self._db.commit()

    # --- Context items ---

    async def create_context_item(
        self,
        item_id: str,
        kind: str,
        label: str,
        content: str,
        source: str | None = None,
    ) -> dict:
        """Create a new context item. Returns the created item as a dict."""
        assert self._db is not None
        created_at = datetime.now(timezone.utc).isoformat()
        await self._db.execute(
            "INSERT INTO context_items (id, kind, label, content, source, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (item_id, kind, label, content, source, created_at),
        )
        await self._db.commit()
        return {
            "id": item_id,
            "kind": kind,
            "label": label,
            "content": content,
            "source": source,
            "created_at": created_at,
        }

    async def get_context_item(self, item_id: str) -> dict | None:
        """Return a context item or None if not found."""
        assert self._db is not None
        cursor = await self._db.execute(
            "SELECT id, kind, label, content, source, created_at "
            "FROM context_items WHERE id = ?",
            (item_id,),
        )
        row = await cursor.fetchone()
        if row is None:
            return None
        return {
            "id": row["id"],
            "kind": row["kind"],
            "label": row["label"],
            "content": row["content"],
            "source": row["source"],
            "created_at": row["created_at"],
        }

    async def list_context_items(self, kind: str | None = None) -> list[dict]:
        """List context items, optionally filtered by kind.

        Returns items without the full content field for list views.
        """
        assert self._db is not None
        if kind is not None:
            cursor = await self._db.execute(
                "SELECT id, kind, label, LENGTH(content) as content_length, source, created_at "
                "FROM context_items WHERE kind = ? ORDER BY created_at DESC",
                (kind,),
            )
        else:
            cursor = await self._db.execute(
                "SELECT id, kind, label, LENGTH(content) as content_length, source, created_at "
                "FROM context_items ORDER BY created_at DESC",
            )
        rows = await cursor.fetchall()
        return [
            {
                "id": row["id"],
                "kind": row["kind"],
                "label": row["label"],
                "content_length": row["content_length"],
                "source": row["source"],
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    async def delete_context_item(self, item_id: str) -> bool:
        """Delete a context item and its thread attachments. Returns True if found."""
        assert self._db is not None
        # Delete from join table first (FK cascade would also handle this)
        await self._db.execute(
            "DELETE FROM thread_context WHERE context_id = ?", (item_id,)
        )
        cursor = await self._db.execute(
            "DELETE FROM context_items WHERE id = ?", (item_id,)
        )
        await self._db.commit()
        return cursor.rowcount > 0

    # --- Thread context attachments ---

    async def get_thread_context(self, thread_id: str) -> list[dict]:
        """Return context items attached to a thread (full content included)."""
        assert self._db is not None
        cursor = await self._db.execute(
            "SELECT ci.id, ci.kind, ci.label, ci.content, ci.source, ci.created_at, "
            "tc.attached_at "
            "FROM thread_context tc "
            "JOIN context_items ci ON tc.context_id = ci.id "
            "WHERE tc.thread_id = ? ORDER BY tc.attached_at",
            (thread_id,),
        )
        rows = await cursor.fetchall()
        return [
            {
                "id": row["id"],
                "kind": row["kind"],
                "label": row["label"],
                "content": row["content"],
                "source": row["source"],
                "created_at": row["created_at"],
                "attached_at": row["attached_at"],
            }
            for row in rows
        ]

    async def set_thread_context(
        self, thread_id: str, context_ids: list[str]
    ) -> list[str]:
        """Replace the context items attached to a thread.

        Returns the list of valid context_ids that were actually attached
        (ignores IDs that don't exist in context_items).
        """
        assert self._db is not None
        attached_at = datetime.now(timezone.utc).isoformat()

        # Remove existing attachments
        await self._db.execute(
            "DELETE FROM thread_context WHERE thread_id = ?", (thread_id,)
        )

        # Validate context_ids exist and insert
        attached: list[str] = []
        for cid in context_ids:
            cursor = await self._db.execute(
                "SELECT id FROM context_items WHERE id = ?", (cid,)
            )
            if await cursor.fetchone():
                await self._db.execute(
                    "INSERT INTO thread_context (thread_id, context_id, attached_at) "
                    "VALUES (?, ?, ?)",
                    (thread_id, cid, attached_at),
                )
                attached.append(cid)

        await self._db.commit()
        return attached

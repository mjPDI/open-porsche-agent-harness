"""
SQLite-backed message and thread persistence.

Uses aiosqlite for async access with WAL mode for concurrent reads.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import aiosqlite
import structlog

log = structlog.get_logger()

# Sentinel value for distinguishing 'not provided' from 'explicitly set to None'
# in update methods. Used by update_context_item to allow setting group_id=None
# (move to Uncategorized) vs not changing it at all.
_UNSET = object()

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
    created_at TEXT NOT NULL,
    context_ids TEXT DEFAULT NULL
);

CREATE INDEX IF NOT EXISTS idx_messages_thread ON messages(thread_id, id);
CREATE INDEX IF NOT EXISTS idx_threads_channel ON threads(channel_type);

CREATE TABLE IF NOT EXISTS context_groups (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS context_items (
    id TEXT PRIMARY KEY,
    group_id TEXT REFERENCES context_groups(id) ON DELETE SET NULL,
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

CREATE VIRTUAL TABLE IF NOT EXISTS context_items_fts USING fts5(
    label,
    content,
    kind,
    content='context_items',
    content_rowid='rowid'
);

CREATE TABLE IF NOT EXISTS skill_runs (
    id TEXT PRIMARY KEY,
    thread_id TEXT NOT NULL,
    skill TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'started',
    stages TEXT,
    started_at TEXT NOT NULL,
    completed_at TEXT,
    cancelled_at TEXT,
    feedback TEXT,
    FOREIGN KEY (thread_id) REFERENCES threads(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_skill_runs_thread ON skill_runs(thread_id);
"""

# Valid context item kinds. Validated in create_context_item() and
# enforced via Pydantic Literal in the API layer.
VALID_CONTEXT_KINDS: set[str] = {
    "transcript",
    "jira_ticket",
    "confluence_page",
    "text",
    "skill_output",
}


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
        await self._migrate()
        await self._db.commit()

        log.info("store_initialized", db_path=self._db_path)

    async def _migrate(self) -> None:
        """Run forward-only schema migrations for existing databases.

        Each migration is idempotent — safe to run on both fresh and
        pre-existing databases.  SQLite's ALTER TABLE ADD COLUMN raises
        OperationalError if the column already exists, so we catch and skip.
        """
        assert self._db is not None
        import sqlite3

        # v2: add group_id column to context_items (added in context store v2)
        try:
            await self._db.execute(
                "ALTER TABLE context_items ADD COLUMN group_id TEXT "
                "REFERENCES context_groups(id) ON DELETE SET NULL"
            )
            log.info("migration_applied", migration="add_context_items_group_id")
        except sqlite3.OperationalError:
            pass  # column already exists — fresh install or already migrated

        # v3: persist tool_call metadata so reloaded threads send valid history
        for col, col_type in [("tool_calls", "JSON"), ("tool_call_id", "TEXT")]:
            try:
                await self._db.execute(
                    f"ALTER TABLE messages ADD COLUMN {col} {col_type}"
                )
                log.info("migration_applied", migration=f"add_messages_{col}")
            except sqlite3.OperationalError:
                pass  # column already exists

        # v4: per-message context_ids (JSON array of context item IDs)
        try:
            await self._db.execute(
                "ALTER TABLE messages ADD COLUMN context_ids TEXT DEFAULT NULL"
            )
            log.info("migration_applied", migration="add_messages_context_ids")
        except sqlite3.OperationalError:
            pass  # column already exists

        # v5: feedback column on skill_runs (terminal review feedback)
        try:
            await self._db.execute("ALTER TABLE skill_runs ADD COLUMN feedback TEXT")
            log.info("migration_applied", migration="add_skill_runs_feedback")
        except sqlite3.OperationalError:
            pass  # column already exists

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
        tool_calls: str | None = None,
        tool_call_id: str | None = None,
        context_ids: list[str] | None = None,
    ) -> None:
        """Append a message to a thread.

        Called from Thread.add_message as a write-behind persistence layer.
        """
        assert self._db is not None
        created_at = datetime.now(timezone.utc).isoformat()
        ctx_json = json.dumps(context_ids) if context_ids else None
        await self._db.execute(
            "INSERT INTO messages (thread_id, role, content, event_type, event_id, "
            "tool_calls, tool_call_id, created_at, context_ids) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                thread_id,
                role,
                content,
                event_type,
                event_id,
                tool_calls,
                tool_call_id,
                created_at,
                ctx_json,
            ),
        )
        await self._db.commit()

    async def get_history(self, thread_id: str) -> list[dict]:
        """Return the message history for a thread as ``[{role, content}, ...]``.

        Includes ``tool_calls`` on assistant messages and ``tool_call_id`` on
        tool messages when present, so reloaded threads produce valid LLM
        history.

        When a message has ``context_ids``, the resolved context metadata
        (id, kind, label) is returned under a ``context`` key for UI
        annotations.

        Legacy rows written before the v3 migration have NULL tool metadata.
        Tool-role messages without a ``tool_call_id`` are invalid for the
        LLM API and are silently dropped to avoid 400/500 errors.
        """
        assert self._db is not None
        cursor = await self._db.execute(
            "SELECT role, content, tool_calls, tool_call_id, context_ids "
            "FROM messages WHERE thread_id = ? ORDER BY id",
            (thread_id,),
        )
        rows = await cursor.fetchall()
        history: list[dict] = []
        for row in rows:
            # Drop legacy tool messages that lack a tool_call_id — they are
            # invalid for the chat completions API and would cause 400/500s.
            if row["role"] == "tool" and not row["tool_call_id"]:
                continue

            msg: dict[str, Any] = {"role": row["role"], "content": row["content"]}
            if row["tool_calls"]:
                msg["tool_calls"] = json.loads(row["tool_calls"])
            if row["tool_call_id"]:
                msg["tool_call_id"] = row["tool_call_id"]
            if row["context_ids"]:
                try:
                    ids = json.loads(row["context_ids"])
                    context_meta = []
                    for cid in ids:
                        item = await self.get_context_item(cid)
                        if item:
                            context_meta.append(
                                {
                                    "id": item["id"],
                                    "kind": item["kind"],
                                    "label": item["label"],
                                }
                            )
                    if context_meta:
                        msg["context"] = context_meta
                except (json.JSONDecodeError, TypeError):
                    pass
            history.append(msg)
        return history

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

    # --- Context groups ---

    async def create_context_group(
        self, group_id: str, name: str, description: str | None = None
    ) -> dict:
        """Create a new context group. Returns the created group as a dict."""
        assert self._db is not None
        now = datetime.now(timezone.utc).isoformat()
        await self._db.execute(
            "INSERT INTO context_groups (id, name, description, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (group_id, name, description, now, now),
        )
        await self._db.commit()
        return {
            "id": group_id,
            "name": name,
            "description": description,
            "created_at": now,
            "updated_at": now,
        }

    async def get_context_group(self, group_id: str) -> dict | None:
        """Return a context group with its item count, or None if not found."""
        assert self._db is not None
        cursor = await self._db.execute(
            "SELECT cg.id, cg.name, cg.description, cg.created_at, cg.updated_at, "
            "COUNT(ci.id) AS item_count "
            "FROM context_groups cg "
            "LEFT JOIN context_items ci ON ci.group_id = cg.id "
            "WHERE cg.id = ? "
            "GROUP BY cg.id",
            (group_id,),
        )
        row = await cursor.fetchone()
        if row is None:
            return None
        return {
            "id": row["id"],
            "name": row["name"],
            "description": row["description"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "item_count": row["item_count"],
        }

    async def list_context_groups(self) -> list[dict]:
        """List all context groups sorted by updated_at DESC.

        Each group includes an item_count field. Also includes a virtual
        'Uncategorized' group (id=None) for items with no group_id, but
        only when ungrouped items exist.
        """
        assert self._db is not None
        cursor = await self._db.execute(
            "SELECT cg.id, cg.name, cg.description, cg.created_at, cg.updated_at, "
            "COUNT(ci.id) AS item_count "
            "FROM context_groups cg "
            "LEFT JOIN context_items ci ON ci.group_id = cg.id "
            "GROUP BY cg.id "
            "ORDER BY cg.updated_at DESC",
        )
        rows = await cursor.fetchall()
        groups = [
            {
                "id": row["id"],
                "name": row["name"],
                "description": row["description"],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
                "item_count": row["item_count"],
            }
            for row in rows
        ]

        # Check for ungrouped items and add virtual Uncategorized group
        cursor = await self._db.execute(
            "SELECT COUNT(*) AS cnt FROM context_items WHERE group_id IS NULL"
        )
        row = await cursor.fetchone()
        if row and row["cnt"] > 0:
            groups.append(
                {
                    "id": None,
                    "name": "Uncategorized",
                    "description": None,
                    "created_at": None,
                    "updated_at": None,
                    "item_count": row["cnt"],
                }
            )

        return groups

    async def update_context_group(
        self,
        group_id: str,
        name: str | None = None,
        description: str | None = None,
    ) -> dict | None:
        """Update a context group's name and/or description. Returns updated group or None if not found.

        Uses a sentinel pattern: only fields that are explicitly passed get updated.
        """
        assert self._db is not None

        # Check the group exists first
        existing = await self.get_context_group(group_id)
        if existing is None:
            return None

        updates: list[str] = []
        params: list[str] = []
        if name is not None:
            updates.append("name = ?")
            params.append(name)
        if description is not None:
            updates.append("description = ?")
            params.append(description)

        now = datetime.now(timezone.utc).isoformat()
        updates.append("updated_at = ?")
        params.append(now)
        params.append(group_id)

        await self._db.execute(
            f"UPDATE context_groups SET {', '.join(updates)} WHERE id = ?",
            params,
        )
        await self._db.commit()
        return await self.get_context_group(group_id)

    async def delete_context_group(self, group_id: str) -> bool:
        """Delete a context group. Orphaned items get group_id = NULL (Uncategorized).

        Returns True if the group existed and was deleted.
        """
        assert self._db is not None
        # ON DELETE SET NULL handles orphaned items via FK constraint
        cursor = await self._db.execute(
            "DELETE FROM context_groups WHERE id = ?", (group_id,)
        )
        await self._db.commit()
        return cursor.rowcount > 0

    # --- Context items ---

    async def create_context_item(
        self,
        item_id: str,
        kind: str,
        label: str,
        content: str,
        source: str | None = None,
        group_id: str | None = None,
    ) -> dict:
        """Create a new context item. Returns the created item as a dict."""
        assert self._db is not None
        if kind not in VALID_CONTEXT_KINDS:
            raise ValueError(
                f"Invalid context kind '{kind}'. Must be one of: {sorted(VALID_CONTEXT_KINDS)}"
            )
        created_at = datetime.now(timezone.utc).isoformat()
        await self._db.execute(
            "INSERT INTO context_items (id, group_id, kind, label, content, source, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (item_id, group_id, kind, label, content, source, created_at),
        )
        # Sync FTS index
        await self._db.execute(
            "INSERT INTO context_items_fts(rowid, label, content, kind) "
            "SELECT rowid, label, content, kind FROM context_items WHERE id = ?",
            (item_id,),
        )
        await self._db.commit()
        return {
            "id": item_id,
            "group_id": group_id,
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
            "SELECT id, group_id, kind, label, content, source, created_at "
            "FROM context_items WHERE id = ?",
            (item_id,),
        )
        row = await cursor.fetchone()
        if row is None:
            return None
        return {
            "id": row["id"],
            "group_id": row["group_id"],
            "kind": row["kind"],
            "label": row["label"],
            "content": row["content"],
            "source": row["source"],
            "created_at": row["created_at"],
        }

    async def list_context_items(
        self, kind: str | None = None, group_id: object = _UNSET
    ) -> list[dict]:
        """List context items, optionally filtered by kind and/or group_id.

        Returns items without the full content field for list views.
        Includes group_id and group_name via LEFT JOIN to context_groups.
        Pass group_id=None to filter for ungrouped items only.
        """
        assert self._db is not None
        base = (
            "SELECT ci.id, ci.group_id, ci.kind, ci.label, "
            "LENGTH(ci.content) as content_length, ci.source, ci.created_at, "
            "cg.name AS group_name "
            "FROM context_items ci "
            "LEFT JOIN context_groups cg ON ci.group_id = cg.id"
        )
        where_clauses: list[str] = []
        params: list = []

        if kind is not None:
            where_clauses.append("ci.kind = ?")
            params.append(kind)
        if group_id is not _UNSET:
            if group_id is None:
                where_clauses.append("ci.group_id IS NULL")
            else:
                where_clauses.append("ci.group_id = ?")
                params.append(group_id)

        query = base
        if where_clauses:
            query += " WHERE " + " AND ".join(where_clauses)
        query += " ORDER BY ci.created_at DESC"

        cursor = await self._db.execute(query, params)
        rows = await cursor.fetchall()
        return [
            {
                "id": row["id"],
                "group_id": row["group_id"],
                "kind": row["kind"],
                "label": row["label"],
                "content_length": row["content_length"],
                "source": row["source"],
                "created_at": row["created_at"],
                "group_name": row["group_name"],
            }
            for row in rows
        ]

    async def update_context_item(
        self,
        item_id: str,
        label: str | None = None,
        group_id: object = _UNSET,
    ) -> dict | None:
        """Update a context item's label and/or group assignment.

        Uses a sentinel value (_UNSET) to distinguish 'not provided' from
        'explicitly set to None' (which means move to Uncategorized).
        Returns the updated item or None if not found.
        """
        assert self._db is not None

        existing = await self.get_context_item(item_id)
        if existing is None:
            return None

        updates: list[str] = []
        params: list = []
        if label is not None:
            updates.append("label = ?")
            params.append(label)
        if group_id is not _UNSET:
            updates.append("group_id = ?")
            params.append(group_id)

        if updates:
            # Remove old FTS entry before updating the row
            await self._db.execute(
                "INSERT INTO context_items_fts(context_items_fts, rowid, label, content, kind) "
                "SELECT 'delete', rowid, label, content, kind FROM context_items WHERE id = ?",
                (item_id,),
            )
            params.append(item_id)
            await self._db.execute(
                f"UPDATE context_items SET {', '.join(updates)} WHERE id = ?",
                params,
            )
            # Re-insert updated FTS entry
            await self._db.execute(
                "INSERT INTO context_items_fts(rowid, label, content, kind) "
                "SELECT rowid, label, content, kind FROM context_items WHERE id = ?",
                (item_id,),
            )
            await self._db.commit()

        return await self.get_context_item(item_id)

    async def delete_context_item(self, item_id: str) -> bool:
        """Delete a context item and its thread attachments. Returns True if found."""
        assert self._db is not None
        # Delete from join table first (FK cascade would also handle this)
        await self._db.execute(
            "DELETE FROM thread_context WHERE context_id = ?", (item_id,)
        )
        # Remove from FTS index before deleting the row
        await self._db.execute(
            "INSERT INTO context_items_fts(context_items_fts, rowid, label, content, kind) "
            "SELECT 'delete', rowid, label, content, kind FROM context_items WHERE id = ?",
            (item_id,),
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

    # --- Full-text search ---

    async def rebuild_fts_index(self) -> None:
        """Full FTS5 rebuild from the content table.

        Called by the background sync daemon as a safety net.
        """
        assert self._db is not None
        await self._db.execute(
            "INSERT INTO context_items_fts(context_items_fts) VALUES('rebuild')"
        )
        await self._db.commit()

    async def search_context_items(
        self,
        query: str | None = None,
        kind: str | None = None,
        group_id: str | None = None,
        created_after: str | None = None,
        created_before: str | None = None,
        limit: int = 10,
    ) -> tuple[list[dict], int]:
        """Search context items using FTS5 full-text search and structured filters.

        Combines free-text search (across label, content, kind) with optional
        filters on kind, group_id, and date range. Returns (results, total_count)
        where each result includes: id, kind, label, group_id, group_name,
        content_length, snippet (first 200 chars), created_at.

        When query is None, returns items matching the structured filters only.
        """
        assert self._db is not None

        where_clauses: list[str] = []
        params: list = []

        if query is not None:
            base = (
                "SELECT ci.id, ci.kind, ci.label, ci.group_id, "
                "LENGTH(ci.content) AS content_length, "
                "SUBSTR(ci.content, 1, 200) AS snippet, "
                "ci.created_at, cg.name AS group_name "
                "FROM context_items_fts fts "
                "JOIN context_items ci ON ci.rowid = fts.rowid "
                "LEFT JOIN context_groups cg ON ci.group_id = cg.id"
            )
            count_base = (
                "SELECT COUNT(*) AS cnt "
                "FROM context_items_fts fts "
                "JOIN context_items ci ON ci.rowid = fts.rowid "
                "LEFT JOIN context_groups cg ON ci.group_id = cg.id"
            )
            where_clauses.append("context_items_fts MATCH ?")
            params.append(query)
        else:
            base = (
                "SELECT ci.id, ci.kind, ci.label, ci.group_id, "
                "LENGTH(ci.content) AS content_length, "
                "SUBSTR(ci.content, 1, 200) AS snippet, "
                "ci.created_at, cg.name AS group_name "
                "FROM context_items ci "
                "LEFT JOIN context_groups cg ON ci.group_id = cg.id"
            )
            count_base = (
                "SELECT COUNT(*) AS cnt "
                "FROM context_items ci "
                "LEFT JOIN context_groups cg ON ci.group_id = cg.id"
            )

        if kind is not None:
            where_clauses.append("ci.kind = ?")
            params.append(kind)
        if group_id is not None:
            where_clauses.append("ci.group_id = ?")
            params.append(group_id)
        if created_after is not None:
            where_clauses.append("ci.created_at > ?")
            params.append(created_after)
        if created_before is not None:
            where_clauses.append("ci.created_at < ?")
            params.append(created_before)

        where_sql = ""
        if where_clauses:
            where_sql = " WHERE " + " AND ".join(where_clauses)

        # Get total count (pre-LIMIT)
        cursor = await self._db.execute(count_base + where_sql, params)
        count_row = await cursor.fetchone()
        total_count = count_row["cnt"] if count_row else 0

        # Get paginated results
        result_query = base + where_sql + " ORDER BY ci.created_at DESC LIMIT ?"
        cursor = await self._db.execute(result_query, params + [limit])
        rows = await cursor.fetchall()

        results = [
            {
                "id": row["id"],
                "kind": row["kind"],
                "label": row["label"],
                "group_id": row["group_id"],
                "group_name": row["group_name"],
                "content_length": row["content_length"],
                "snippet": row["snippet"],
                "created_at": row["created_at"],
            }
            for row in rows
        ]

        return results, total_count

    # ------------------------------------------------------------------
    # Skill Runs
    # ------------------------------------------------------------------

    async def create_skill_run(
        self, run_id: str, thread_id: str, skill: str, started_at: str, stages: str
    ) -> None:
        """Create a new skill run record when a skill is activated."""
        assert self._db is not None
        await self._db.execute(
            "INSERT INTO skill_runs (id, thread_id, skill, status, stages, started_at) "
            "VALUES (?, ?, ?, 'started', ?, ?)",
            (run_id, thread_id, skill, stages, started_at),
        )
        await self._db.commit()

    async def complete_skill_run(
        self,
        run_id: str,
        completed_at: str,
        stages: str,
        *,
        status: str = "completed",
        feedback: str | None = None,
    ) -> None:
        """Mark a skill run as completed with final stage state."""
        assert self._db is not None
        await self._db.execute(
            "UPDATE skill_runs SET status = ?, completed_at = ?, stages = ?, feedback = ? "
            "WHERE id = ?",
            (status, completed_at, stages, feedback, run_id),
        )
        await self._db.commit()

    async def cancel_skill_run(
        self, run_id: str, cancelled_at: str, stages: str
    ) -> None:
        """Mark a skill run as cancelled with current stage state."""
        assert self._db is not None
        await self._db.execute(
            "UPDATE skill_runs SET status = 'cancelled', cancelled_at = ?, stages = ? "
            "WHERE id = ?",
            (cancelled_at, stages, run_id),
        )
        await self._db.commit()

    async def get_skill_runs(
        self, thread_id: str, limit: int | None = None
    ) -> list[dict]:
        """Get skill runs for a thread, newest first."""
        assert self._db is not None
        query = (
            "SELECT id, thread_id, skill, status, stages, started_at, "
            "completed_at, cancelled_at, feedback FROM skill_runs "
            "WHERE thread_id = ? ORDER BY started_at DESC"
        )
        params: list[Any] = [thread_id]
        if limit is not None:
            query += " LIMIT ?"
            params.append(limit)
        cursor = await self._db.execute(query, params)
        rows = await cursor.fetchall()
        results = []
        for row in rows:
            stages_raw = row["stages"]
            try:
                stages_parsed = json.loads(stages_raw) if stages_raw else []
            except (json.JSONDecodeError, TypeError):
                stages_parsed = []
            results.append(
                {
                    "id": row["id"],
                    "thread_id": row["thread_id"],
                    "skill": row["skill"],
                    "status": row["status"],
                    "stages": stages_parsed,
                    "started_at": row["started_at"],
                    "completed_at": row["completed_at"],
                    "cancelled_at": row["cancelled_at"],
                    "feedback": row["feedback"],
                }
            )
        return results

    async def get_skill_run(self, run_id: str) -> dict | None:
        """Get a single skill run by ID."""
        assert self._db is not None
        cursor = await self._db.execute(
            "SELECT id, thread_id, skill, status, stages, started_at, "
            "completed_at, cancelled_at, feedback FROM skill_runs WHERE id = ?",
            (run_id,),
        )
        row = await cursor.fetchone()
        if row is None:
            return None
        stages_raw = row["stages"]
        try:
            stages_parsed = json.loads(stages_raw) if stages_raw else []
        except (json.JSONDecodeError, TypeError):
            stages_parsed = []
        return {
            "id": row["id"],
            "thread_id": row["thread_id"],
            "skill": row["skill"],
            "status": row["status"],
            "stages": stages_parsed,
            "started_at": row["started_at"],
            "completed_at": row["completed_at"],
            "cancelled_at": row["cancelled_at"],
            "feedback": row.get("feedback"),
        }

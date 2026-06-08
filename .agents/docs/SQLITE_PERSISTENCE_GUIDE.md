# Developer Guide: SQLite Message Persistence

**Status:** ✅ Implemented — committed on `feature/sqlite-persistence`  
**Prerequisite reading:** `SESSION_HANDOFF.md`, `TECHNICAL_STATUS.md`

---

## Overview

This guide walks through adding SQLite-backed persistence to the agent harness. The goal is to:

- Survive server restarts without losing thread history
- Lock threads to a specific communication channel
- Give the Slack adapter enough context to reconnect conversations after restart
- Provide a backing store for future context window management

The implementation touches `thread.py`, `main.py`, the Slack adapter, the completions endpoint, and the test fixtures.

---

## Step 1 — Add `aiosqlite` as a dependency

```bash
uv add aiosqlite
```

Verify it appears in `pyproject.toml` under `[project.dependencies]`.

---

## Step 2 — Add DB path to config

In `src/config.py`, add a `StorageConfig` dataclass and wire it into `ServiceConfig` and `load_config()`.

```python
@dataclass
class StorageConfig:
    db_path: str = "data/harness.db"
```

Add a `storage:` section to `config.yml`:

```yaml
storage:
  db_path: data/harness.db
```

The `data/` directory should be gitignored. Add `data/` to `.gitignore`.

---

## Step 3 — Create `src/store.py`

This is the only file that touches SQLite directly. Everything else goes through this class.

### Schema

```sql
CREATE TABLE IF NOT EXISTS threads (
    id TEXT PRIMARY KEY,
    channel_type TEXT NOT NULL,   -- 'slack', 'openai_compat', 'http_api'
    channel_ref TEXT,             -- channel-specific identifier (see Step 6)
    state TEXT NOT NULL DEFAULT 'active',
    metadata JSON,                -- arbitrary channel metadata (e.g. slack_thread_ts)
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id TEXT NOT NULL REFERENCES threads(id) ON DELETE CASCADE,
    role TEXT NOT NULL,           -- user, assistant, system, tool
    content TEXT,
    event_type TEXT,              -- message, cron_result, system_alert, etc.
    event_id TEXT,                -- links back to the originating Event.id
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_messages_thread ON messages(thread_id, id);
CREATE INDEX IF NOT EXISTS idx_threads_channel ON threads(channel_type);
```

### `MessageStore` interface

The class should expose:

```python
class MessageStore:
    async def init(self) -> None:
        """Create tables if they don't exist. Enable WAL mode."""

    async def close(self) -> None:
        """Close the database connection."""

    async def create_thread(
        self,
        thread_id: str,
        channel_type: str,
        channel_ref: str | None = None,
        metadata: dict | None = None,
    ) -> None:
        """Insert a new thread row."""

    async def add_message(
        self,
        thread_id: str,
        role: str,
        content: str,
        event_type: str | None = None,
        event_id: str | None = None,
    ) -> None:
        """Append a message to a thread."""

    async def get_history(self, thread_id: str) -> list[dict]:
        """Return all messages for a thread as {role, content} dicts."""

    async def get_thread(self, thread_id: str) -> dict | None:
        """Return a thread row, or None if not found."""

    async def list_threads(self, channel_type: str | None = None) -> list[dict]:
        """List threads, optionally filtered by channel_type."""

    async def update_thread_metadata(self, thread_id: str, metadata: dict) -> None:
        """Merge new metadata into the thread's existing metadata."""
```

Enable WAL mode in `init()`:

```python
await conn.execute("PRAGMA journal_mode=WAL")
```

For tests, accept `:memory:` as the path to use an in-memory database.

---

## Step 4 — Define channel type constants

In `src/events.py` (or a new `src/channels.py`), define a `ChannelType` enum:

```python
class ChannelType(StrEnum):
    SLACK = auto()
    OPENAI_COMPAT = auto()
    HTTP_API = auto()
```

This prevents magic strings from spreading through the codebase.

---

## Step 5 — Update `Thread` and `ThreadManager` in `src/thread.py`

### `Thread` dataclass

Add a reference to the store and a channel type:

```python
@dataclass
class Thread:
    id: str
    history: list[dict] = field(default_factory=list)
    metadata: dict = field(default_factory=dict)
    channel_type: str = ChannelType.HTTP_API      # new
    channel_ref: str | None = None                # new
    store: MessageStore | None = None             # new
    _queue: asyncio.Queue = field(default_factory=asyncio.Queue)
    _task: asyncio.Task | None = None
    state: State = State.ACTIVE
```

Add an `add_message()` method to `Thread`:

```python
async def add_message(self, role: str, content: str, event_type: str | None = None, event_id: str | None = None) -> None:
    """Append to in-memory history and persist to SQLite."""
    self.history.append({"role": role, "content": content})
    if self.store:
        await self.store.add_message(
            thread_id=self.id,
            role=role,
            content=content,
            event_type=event_type,
            event_id=event_id,
        )
```

### `ThreadManager.__init__`

Accept a `store: MessageStore | None = None` parameter and store it on `self`.

### `ThreadManager._create_thread`

Accept `channel_type` and `channel_ref` parameters. Write the thread to the store before starting the drain task:

```python
if self.store:
    await self.store.create_thread(
        thread_id=thread.id,
        channel_type=channel_type,
        channel_ref=channel_ref,
    )
```

### `ThreadManager.push_event`

Pass `channel_type` and `channel_ref` through to `_create_thread` when creating a new thread. Existing threads don't need this — they're already stamped.

### Channel validation

In `push_event`, when pushing to an existing thread, optionally validate that the source channel matches:

```python
existing = self._threads.get(thread_id)
if existing and source_channel and existing.channel_type != source_channel:
    raise ValueError(f"Thread {thread_id} belongs to {existing.channel_type}, not {source_channel}")
```

Make this a warning for now, not a hard error, until the channel wiring is complete.

---

## Step 6 — Define `channel_ref` for each adapter

`channel_ref` is how the adapter identifies the external conversation. It must be unique enough to reconstruct the mapping on restart.

| Channel | `channel_type` | `channel_ref` format |
|---------|---------------|----------------------|
| Slack | `slack` | `{channel_id}:{thread_ts}` e.g. `C0123ABC:1234567890.123456` |
| OpenAI compat | `openai_compat` | session token from request header, or `None` for stateless |
| HTTP API | `http_api` | `None` (caller manages thread IDs externally) |

For Slack, the `channel_ref` is already available in `_on_message()` as `f"{channel}:{thread_ts}"`.

---

## Step 7 — Update `src/communication_channels/slack_adapter.py`

### On new thread creation

Pass `channel_type=ChannelType.SLACK` and `channel_ref=f"{channel}:{thread_ts}"` when calling `push_event`.

### On startup recovery (`start()`)

After connecting, query the store for all Slack threads and rebuild the bidirectional mapping:

```python
if self._thread_manager.store:
    slack_threads = await self._thread_manager.store.list_threads(channel_type=ChannelType.SLACK)
    for row in slack_threads:
        if row["channel_ref"]:
            channel, thread_ts = row["channel_ref"].split(":", 1)
            slack_key = (channel, thread_ts)
            self._slack_to_thread[slack_key] = row["id"]
            self._thread_to_slack[row["id"]] = slack_key
```

This means after a restart, if someone replies in an existing Slack thread, the bot will continue the same conversation instead of starting a new one.

---

## Step 8 — Update `src/openai_compat.py`

### Session continuity

Standard OpenAI clients don't send a `thread_id`. To support multi-turn, the completions endpoint should:

1. Return the `thread_id` in a response header: `X-Thread-ID: <thread_id>`
2. Accept it back as a request header: `X-Thread-ID: <thread_id>`
3. Fall back to the request body `thread_id` field for clients that support it

```python
thread_id_from_header = request.headers.get("x-thread-id")
thread_id = body.thread_id or thread_id_from_header
```

Pass `channel_type=ChannelType.OPENAI_COMPAT` when creating new threads here.

---

## Step 9 — Wire the store into `src/main.py`

In the lifespan:

```python
from .store import MessageStore

store = MessageStore(config.storage.db_path)
await store.init()

app.state.thread_manager = ThreadManager(
    model=model,
    api_base=api_base,
    adapter=adapter,
    store=store,
)
```

On shutdown:

```python
await store.close()
```

---

## Step 10 — Update `src/agent_runloop.py`

Replace direct `thread.history.append()` calls with `await thread.add_message()`. Search for every `.append(` on `thread.history` and update them. There are roughly 4–5 call sites in `run_event`.

---

## Step 11 — Update the test fixtures

In `tests/integration/conftest.py`, the `client` fixture boots the app via `SKIP_COPILOT_API=1`. The store should use `:memory:` in tests.

The cleanest approach: add a `SQLITE_DB_PATH` environment variable override in `load_config()`, and set it to `:memory:` in the test environment.

```python
# In conftest.py
import os
os.environ["SQLITE_DB_PATH"] = ":memory:"
```

Or set it as a monkeypatch in the `client` fixture. Either way, no test should write to `data/harness.db`.

---

## Step 12 — Update existing unit tests

Any test that constructs a `Thread` directly (e.g. `tests/test_drain_queue.py`, `tests/test_thread_state.py`) passes `store=None`. This is the safe default — `add_message()` skips persistence when `store` is None, so existing tests require no changes to their assertions.

---

## Open questions to resolve before shipping

1. **Tool call messages** — store `role=tool` entries in `messages`? Recommended: yes, for full replay fidelity.
2. **Thread state persistence** — store `State` (ACTIVE, AWAITING_APPROVAL, etc.) in the `threads` table and restore it on startup? Start without this — history restoration is enough for now.
3. **Hard channel enforcement** — should cross-channel `push_event` raise or warn? Start with warn, harden later.
4. **DB location in Docker** — when Docker Compose is added, the `data/` directory needs to be a named volume. Keep this in mind when choosing the default path.
5. **Completions session UX** — does the UI you choose (open-webui, etc.) support custom response headers? If not, the `X-Thread-ID` approach won't help and every request will start a new thread.

---

## Checklist

- [ ] `uv add aiosqlite`
- [ ] `StorageConfig` in `config.py` + `config.yml` + `.gitignore`
- [ ] `src/store.py` — `MessageStore` class with schema
- [ ] `ChannelType` enum in `src/events.py`
- [ ] `Thread.add_message()` method
- [ ] `ThreadManager` accepts `store`, `channel_type`, `channel_ref`
- [ ] Slack adapter passes channel info on create, rebuilds mappings on start
- [ ] Completions endpoint passes channel info, adds `X-Thread-ID` header
- [ ] `main.py` lifespan creates and closes the store
- [ ] `agent_runloop.py` uses `thread.add_message()` instead of `history.append()`
- [ ] Test fixtures use `:memory:` DB
- [ ] All 144 tests still pass

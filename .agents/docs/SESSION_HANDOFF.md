# Session Handoff — Lazy Loading, Channel Dispatch & MCP Prep

**Date:** 2026-06-08
**Branch:** `feature/mcp-registry` (branched from `develop`)
**Tests:** 207 passing, 0 failures
**Previous session branch:** `feature/sqlite-persistence` (merged to develop)

---

## What was done this session

### 1. Channel-aware adapter dispatch

- Added `channel_type` to `ChannelAdapter` base class — adapters now declare which channel they own.
- `SlackAdapter` sets `channel_type = ChannelType.SLACK`.
- New `_adapter_for(thread, adapter)` helper in `src/thread.py` — returns adapter only when `thread.channel_type` matches.
- All `adapter.send()` calls in `_drain_queue` go through this filter.
- **Fixed:** open-webui (OPENAI_COMPAT) threads no longer trigger Slack adapter send attempts.

### 2. Lazy thread loading (replaced bulk restore)

- **Removed** `restore_threads()` from `ThreadManager` and from `main.py` lifespan.
- **Added** `_load_thread(thread_id)` — loads a single thread from SQLite on demand, hydrates history, starts drain task.
- `push_event()` tries `_load_thread()` before raising `KeyError`.
- `get_history()` is now **async** — checks in-memory first, falls back to `store.get_history()` for cold threads.
- **Result:** startup is instant regardless of how many threads exist in SQLite. Threads load only when accessed.

### 3. Delete purges SQLite

- Added `MessageStore.delete_thread()` — deletes messages and thread row.
- `DELETE /threads/{id}` endpoint now calls `store.delete_thread()` in addition to clearing memory.
- **Fixed:** deleted threads no longer resurrect via lazy loading.

### 4. OpenAI-compat lazy load fix

- `chat_completions` endpoint now uses `try/except KeyError` instead of `thread_id in manager._threads`.
- `X-Thread-ID` continuity works across server restarts (thread loads from SQLite on first access).

### 5. Route hardening

- `approve` and `reject` endpoints use `try/except KeyError` from `push_event` instead of pre-checking `_threads` dict.
- `get_history` endpoint falls back to store, only 404s when thread doesn't exist anywhere.

### 6. Stale data cleanup

- Purged 120 stale threads and 357 messages from `data/harness.db`.

### 7. Test updates (207 tests)

- `TestRestoreThreads` → `TestLazyLoading` — tests lazy load via `push_event` and API access.
- `TestFullRestart` — updated for lazy loading (no restored-count assertions).
- `test_thread_survives_in_store_after_delete` → `test_thread_deleted_from_store_after_delete`.
- `FakeAdapter` sets `channel_type = ChannelType.HTTP_API`.

---

## Key decisions from this session

1. **Lazy > eager for thread loading** — bulk restore loaded every thread ever created into memory on startup (120+ coroutines). Lazy loading means only active threads consume resources.

2. **Channel type on the adapter, not just the thread** — `_adapter_for()` compares `thread.channel_type == adapter.channel_type`. This is a simple gate now; multi-adapter dispatch can be added later if needed.

3. **Delete = hard delete from SQLite** — with lazy loading, soft delete would require filtering everywhere. Hard delete is simpler and correct. Audit logging can be added separately if needed.

4. **`get_history()` is async** — breaking change from prior session, but necessary since it may hit SQLite. All callers updated.

---

## Cumulative architecture

### Source files (15 modules)

| File | Purpose |
|------|---------|
| `src/main.py` | Lifespan: copilot-api subprocess, store, ThreadManager, Slack adapter |
| `src/thread.py` | Thread, `_drain_queue`, `_adapter_for`, `_load_thread`, ThreadManager |
| `src/store.py` | MessageStore (aiosqlite, WAL, threads + messages tables) |
| `src/agent_runloop.py` | `run_event` invocation loop, approval logic |
| `src/openai_compat.py` | `/v1/chat/completions` and `/v1/models` endpoints |
| `src/routes.py` | HTTP API: threads, messages, cron, approve/reject, webhooks |
| `src/events.py` | Event, EventType, ChannelType enums |
| `src/config.py` | YAML config + env var overrides |
| `src/tools.py` | Static tool registry, system tool execution |
| `src/prompts.py` | System prompt loading per event type |
| `src/logger.py` | Structlog setup, file rotation |
| `src/communication_channels/base.py` | Abstract ChannelAdapter (channel_type, respond_to) |
| `src/communication_channels/slack_adapter.py` | Slack Socket Mode adapter |

### Test files (22 files, 207 tests)

| Category | Files | Tests |
|----------|-------|-------|
| Unit tests | 8 files | ~80 |
| Integration tests | 10 files | ~127 |

---

## What's NOT built yet

### Next up: MCP Registry & Connection Manager
- Dynamic tool discovery via MCP protocol
- Currently only static tools exist in `src/tools.py`
- Need: registry, connection lifecycle, tool schema fetching

### After MCP
- Event subscription model (threads subscribe to named event sources)
- Slack markdown formatting
- Web chat UI (React)
- Workflow model & state machine
- Context window management (3-layer)
- Task registry with composable stages
- Jira MCP server (inaugural use case)
- System prompt engineering
- Docker Compose
- Admin TUI

---

## How to work with this codebase

```bash
# Install
uv sync

# Run tests (207 tests)
SKIP_COPILOT_API=1 uv run pytest -v

# Run server with copilot-api
source .env && uv run uvicorn src.main:app --host 127.0.0.1 --port 8000

# Run server without copilot-api
SKIP_COPILOT_API=1 uv run uvicorn src.main:app --reload

# Test with open-webui
docker run -d -p 3000:8080 \
  -e OPENAI_API_BASE_URL=http://host.docker.internal:8000/v1 \
  -e OPENAI_API_KEY=unused \
  ghcr.io/open-webui/open-webui:main

# Export OpenAPI spec
uv run python scripts/export_openapi.py
```

### Conventions
- `from __future__ import annotations` at top of every module
- `structlog.get_logger()` for logging
- Dataclasses for data, Pydantic only in routes
- `StrEnum` with `auto()` for enums
- Type hints everywhere, concise docstrings
- Tests: pytest + pytest-asyncio, `asyncio_mode = "auto"`, class-based for integration tests
- Integration tests go through the HTTP API with `litellm.acompletion` as the only mock boundary
- `SQLITE_DB_PATH=:memory:` in tests, file-backed in production
- `SKIP_COPILOT_API=1` skips copilot-api subprocess (used in tests)

# Session Handoff — SQLite Persistence, Copilot Proxy Fixes & OpenAI-Compatible API

**Date:** 2026-06-08
**Branch:** `feature/sqlite-persistence`
**Tests:** 207 passing, 0 failures
**Previous session branch:** `feature/phase-1b-channel-adapters-approval` (merged to develop)

---

## What was done this session

### 1. Copilot-api proxy wiring fixes

- **Fixed double `/v1/v1/messages` URL** — litellm was routing through the Anthropic provider when the model name was `claude-opus-4-20250514`. Added `openai/` prefix when `api_base` is set so litellm uses the OpenAI-compatible path.
- **Fixed model name mismatch** — renamed default from `claude-opus-4-20250514` to copilot-api's actual model IDs.
- **Added model auto-selection at startup** — fetches `/v1/models` from copilot-api, picks best from preference list (opus 4.6 > sonnet 4.6), saves reference doc to `.agents/docs/COPILOT_MODELS.md`.
- **Proven working:** full round-trip HTTP → ThreadManager → copilot-api → Claude Opus 4.6 → response.

### 2. Slack adapter wired into lifespan

- Wired `SlackAdapter` into `main.py`: starts when `SLACK_BOT_TOKEN` and `SLACK_APP_TOKEN` env vars are present.
- Added `cron_result` and `system_alert` to `channel.respond_to` config so adapter sends responses for those event types.
- Dampened noisy Slack SDK loggers (set to WARNING) in `logger.py`.
- **Proven working:** Slack message → Socket Mode → agent → Slack thread reply. Also: HTTP cron event → existing Slack thread → agent response posted.

### 3. OpenAI-compatible completions endpoint

- New `/v1/chat/completions` endpoint bridges async thread queue to synchronous request/response for standard chat UIs.
- New `/v1/models` endpoint for UI model discovery.
- Multi-turn support via `X-Thread-ID` response/request header.
- Registered in `main.py` alongside existing routers.

### 4. SQLite persistence — full implementation

- **`src/store.py`** — New `MessageStore` class with aiosqlite, WAL mode, two tables (`threads`, `messages`).
- **`src/events.py`** — `ChannelType` enum (`SLACK`, `OPENAI_COMPAT`, `HTTP_API`) added for channel-locking.
- **`src/config.py`** — `StorageConfig` added with `SQLITE_DB_PATH` env var override.
- **`src/thread.py`** — `Thread` dataclass gains `channel_type`, `channel_ref`, `_store` fields. `Thread.add_message()` writes to both memory and SQLite.
- **`src/thread.py`** — `ThreadManager` accepts store, persists thread creation, passes store to threads.
- **`src/agent_runloop.py`** — All 5 `history.append` sites updated to persist to SQLite.
- All `push_event` call sites pass `channel_type`.
- Slack adapter passes `ChannelType.SLACK` + `channel_ref`, rebuilds mappings from store on restart.
- `openai_compat` passes `ChannelType.OPENAI_COMPAT`.
- `routes.py` passes `ChannelType.HTTP_API`.

### 5. Thread restoration on startup

- `ThreadManager.restore_threads()` loads all threads from SQLite, rebuilds `Thread` objects with history, starts fresh drain tasks.
- Called in `main.py` lifespan after `ThreadManager` init, before Slack adapter starts.
- Conversations survive server restarts.

### 6. API contract

- FastAPI app metadata updated (title, version 0.2.0, description).
- OpenAPI 3.1.0 spec exported to `docs/openapi.json`.
- Export script: `scripts/export_openapi.py`.

### 7. Code documentation

- Insightful docstrings added to every function and data structure across all 12 `src/` files.

### 8. Test expansion (144 → 207 tests)

| File | Tests | What |
|------|-------|------|
| `tests/test_store.py` | 26 | Store CRUD, channel types, metadata, WAL, `:memory:` |
| `tests/integration/test_api_contract.py` | 16 | Every endpoint, response shapes, error cases |
| `tests/integration/test_persistence.py` | 16 | SQLite writes, channel tagging, ordering, multi-turn completions, `restore_threads()` method |
| `tests/integration/test_restart.py` | 5 | True restart: file-backed SQLite, two app lifecycles, thread survival, post-restart messaging |

---

## Key decisions from this session

1. **copilot-api model names ≠ litellm model names** — copilot-api uses `claude-opus-4.6`, not `claude-opus-4-20250514`. The `openai/` prefix is added at call time in `agent_runloop.py` so litellm routes through the OpenAI-compatible path.

2. **Model auto-selection, not hardcoding** — the harness fetches available models from copilot-api at startup and picks the best from a preference list. Falls back to config default.

3. **Threads are channel-locked** — every thread has a `channel_type` stamped at creation. A Slack thread and a completions thread are separate conversations even if they discuss the same topic.

4. **SQLite is write-behind, memory is source of truth at runtime** — `Thread.add_message()` appends to in-memory history AND writes to SQLite. Tool-call messages keep the full dict (with `tool_calls`, `tool_call_id`) in memory but only store text content in SQLite. Restored threads get simplified history — enough for conversational context.

5. **Two layers of restart testing** — `TestRestoreThreads` tests the method in isolation (same process, `:memory:` DB). `TestFullRestart` tests the real lifecycle (file-backed DB, two lifespan cycles). Both are needed.

6. **`SQLITE_DB_PATH=:memory:` for tests** — set in the client fixture so no test writes to disk.

---

## What's NOT built yet

### Immediate
- **Event subscription model** — threads subscribe to named event sources (e.g. "nightly-build"). When a webhook arrives, it routes to all subscribed threads.
- **Slack markdown formatting** — agent responses should be formatted for Slack rendering.
- **Web chat UI** — currently using open-webui for testing. A custom React app is planned.

### Bigger gaps (Phase 1 plan)
- MCP Registry & Connection Manager (only static tools exist)
- Workflow model & state machine
- Context window management (3-layer)
- Task registry with composable stages
- Jira MCP server for the inaugural use case
- System prompt engineering for summarization + ticket drafting
- Docker Compose
- Admin TUI

---

## How to work with this codebase

```bash
# Install
uv sync

# Run tests (207 tests, logs auto-cleaned)
SKIP_COPILOT_API=1 uv run pytest -v

# Run server with copilot-api proxy
source .env && uv run uvicorn src.main:app --host 127.0.0.1 --port 8000

# Run server without copilot-api (no LLM calls)
SKIP_COPILOT_API=1 uv run uvicorn src.main:app --reload

# Test with open-webui
docker run -d -p 3000:8080 \
  -e OPENAI_API_BASE_URL=http://host.docker.internal:8000/v1 \
  -e OPENAI_API_KEY=unused \
  ghcr.io/open-webui/open-webui:main

# Export OpenAPI spec
uv run python scripts/export_openapi.py

# Test manually
curl -s -X POST http://localhost:8000/threads \
  -H "Content-Type: application/json" \
  -d '{"content": "Hello!"}'

# Send a cron event to an existing thread
curl -s -X POST http://localhost:8000/threads/{thread_id}/cron \
  -H "Content-Type: application/json" \
  -d '{"job_name": "nightly-build", "status": "success", "output": "312 tests passed"}'

# Chat via OpenAI-compatible endpoint
curl -s -X POST http://localhost:8000/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"messages": [{"role": "user", "content": "Hello!"}]}'
```

### Key files to read first
- `src/main.py` — lifespan (copilot-api, store, ThreadManager, Slack adapter startup order)
- `src/thread.py` — Thread, `_drain_queue`, `_handle_approval`, ThreadManager, `restore_threads`
- `src/store.py` — MessageStore, SQLite schema
- `src/agent_runloop.py` — `run_event` invocation loop, approval logic
- `src/openai_compat.py` — `/v1/chat/completions` bridge
- `src/communication_channels/slack_adapter.py` — full Slack adapter
- `docs/openapi.json` — API contract
- `tests/integration/test_restart.py` — true restart survival tests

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

# Open Porsche Agent Harness — Technical Status & Use Cases

**Date:** 2026-06-08

---

## What It Is

Open Porsche is an on-prem autonomous workflow orchestration platform powered by LLM agents. It runs on a laptop with VPN access, exposes a FastAPI service, and processes events through persistent conversation threads backed by SQLite. The agent is always available — it reacts to messages, cron results, errors, system alerts, and approval decisions without waiting for human input. Communication channels include REST API, OpenAI-compatible chat API, and Slack (Socket Mode).

---

## Current Architecture

```mermaid
graph TD
    A[FastAPI App]:::accent0 --> B[Routes /threads]:::accent1
    A --> C[Lifespan Manager]:::accent2
    A --> O[/v1/chat/completions]:::accent3
    C --> D[ThreadManager]:::accent4
    C --> E[copilot-api subprocess]:::accent5
    C --> S[MessageStore SQLite]:::accent6
    C --> SL[SlackAdapter Socket Mode]:::accent7
    D --> F[Thread + _drain_queue]:::accent0
    F --> G[run_event invocation loop]:::accent1
    G --> H[LiteLLM + openai/ prefix]:::accent2
    G --> I[Static Tools]:::accent3
    F --> S
    SL --> D
    B --> D
    O --> D
```

### Components Built

| Component | File | What It Does |
|-----------|------|-------------|
| **Event System** | `src/events.py` | 5 event types: `MESSAGE`, `CRON_RESULT`, `ERROR`, `SYSTEM_ALERT`, `APPROVAL`. Plus `ChannelType` enum (`SLACK`, `OPENAI_COMPAT`, `HTTP_API`) for channel-locking. |
| **Thread Management** | `src/thread.py` | `Thread` dataclass with history, metadata, `channel_type`, `channel_ref`, `_store`. `ThreadManager` manages lifecycle, routing, creation, and restoration. `_drain_queue` processes events sequentially with an approval state machine. |
| **Agent Runloop** | `src/agent_runloop.py` | Invocation loop with soft/hard limits (20/25 steps). Approval levels (`none`, `notify`, `require`). Persists all messages to SQLite via `Thread.add_message`. |
| **API Routes** | `src/routes.py` | REST endpoints under `/threads` — CRUD, events, approval, history. Webhook ingress under `/hooks/{source}`. All routes pass `ChannelType.HTTP_API`. |
| **OpenAI-Compatible API** | `src/openai_compat.py` | `/v1/chat/completions` and `/v1/models`. Synchronous bridge over the async thread queue. Multi-turn via `X-Thread-ID` header. `ChannelType.OPENAI_COMPAT`. |
| **Config** | `src/config.py` | YAML + env var overrides. `LoggingConfig`, `ModelConfig`, `ChannelConfig`, `ApprovalConfig`, `CopilotConfig`, `StorageConfig`. |
| **Logging** | `src/logger.py` | Structured logging via structlog with rotation and retention. Slack SDK loggers dampened to WARNING. |
| **Tools** | `src/tools.py` | Static tool definitions. Dynamic tools will come via MCP. |
| **Prompts** | `src/prompts.py` | System prompts per event type. |
| **Server** | `src/main.py` | FastAPI app with lifespan handler. Boots ThreadManager, MessageStore, SlackAdapter, optionally spawns copilot-api subprocess. |
| **Copilot API Proxy** | `copilot-api/` | Node.js subprocess providing OpenAI-compatible endpoint. Model auto-selection from available list (preference: opus 4.6 > sonnet 4.6). Models doc auto-generated at startup. |

### Persistence

| Component | File | What It Does |
|-----------|------|-------------|
| **SQLite Store** | `src/store.py` | `MessageStore` with aiosqlite, WAL mode. Threads table (id, channel_type, channel_ref, state, metadata). Messages table (append-only log). Full CRUD. |
| **Thread Restoration** | `src/thread.py` | `ThreadManager.restore_threads()` loads all threads from SQLite on startup. Rebuilds `Thread` objects with history, starts drain tasks. |
| **Channel-Locking** | `src/events.py` / `src/thread.py` | Threads are stamped with their origin channel type. Prevents cross-channel confusion. |

### Communication Channels

| Component | File | What It Does |
|-----------|------|-------------|
| **Slack Adapter** | `src/communication_channels/slack_adapter.py` | Socket Mode inbound via slack_bolt, WebClient outbound. Bidirectional thread mapping (slack_key ↔ internal thread_id). Rebuilds mappings from SQLite on restart. |
| **Channel Adapter Base** | `src/communication_channels/base.py` | Abstract base class for adapters. `respond_to` controls which event types trigger outbound messages. |

### Infrastructure

| Component | Details |
|-----------|---------|
| **API Contract** | OpenAPI 3.1.0 spec auto-generated from FastAPI. Export script at `scripts/export_openapi.py`. Spec at `docs/openapi.json`. |

---

## Test Coverage

**207 tests** across unit and integration suites.

### Unit Tests

| Test File | What It Covers |
|-----------|---------------|
| `tests/test_events.py` | Event creation, serialization, type discrimination |
| `tests/test_config.py` | Config loading, defaults, env overrides, validation |
| `tests/test_logger.py` | Log setup, rotation config |
| `tests/test_tools.py` | Registration, lookup, execution, LiteLLM format |
| `tests/test_prompts.py` | Prompt formatting per event type |
| `tests/test_drain_queue.py` | FIFO ordering, sequential processing, exception resilience, cancellation, status logging |
| `tests/test_agent_runloop.py` | `run_event` with mocked LLM — completion, tool calls, interruption, errors |
| `tests/test_store.py` | SQLite store CRUD, WAL mode, thread/message persistence |
| `tests/test_thread_state.py` | Thread state transitions, metadata, channel-locking |
| `tests/test_channel_adapter.py` | Adapter base class, respond_to filtering |

### Integration Tests

| Test File | What It Covers |
|-----------|---------------|
| `tests/integration/test_threads.py` | Full HTTP lifecycle — create/delete threads, event types, history |
| `tests/integration/test_approval.py` | Approval workflow — notify, require, approve/reject flows |
| `tests/integration/test_adapter_webhook.py` | Webhook ingress via `/hooks/{source}` |
| `tests/integration/test_e2e_workflow.py` | End-to-end event processing through the full stack |
| `tests/integration/test_queue_contention.py` | Concurrent queue access, ordering guarantees |
| `tests/integration/test_edge_cases.py` | Boundary conditions, malformed inputs |
| `tests/integration/test_api_contract.py` | OpenAPI spec conformance |
| `tests/integration/test_persistence.py` | SQLite persistence across operations |
| `tests/integration/test_restart.py` | File-backed SQLite with two app lifecycles — thread restoration after restart |

---

## What's Not Built Yet

| Planned | Status |
|---------|--------|
| MCP Registry & Connection Manager | Not started — only static tools exist |
| Workflow model & state machine | Not started — only raw threads |
| Context window management (3-layer) | Not started |
| Task registry with composable stages | Not started |
| Jira MCP server | Not started |
| System prompt engineering for summarization + ticket drafting | Not started |
| Docker Compose | Not started |
| Admin TUI | Not started |
| Web chat UI | Not started — using open-webui for testing currently |
| Event subscription model (threads subscribe to named event sources) | Not started |
| Slack markdown formatting in responses | Not started |

---

## Potential Use Cases

### Near-Term (works with current foundation + incremental additions)

**1. Meeting Notes → Jira Tickets** *(inaugural use case)*
The OneDrive transcriber produces a transcript → webhook triggers an event → agent summarizes → posts to Slack → suggests Jira tickets → human approves → agent creates tickets. Requires: Jira MCP server, system prompts for summarization/drafting.

**2. On-Call Alert Triage**
PagerDuty/OpsGenie webhook → agent reads alert context → queries runbooks (via MCP) → suggests remediation → posts to incident Slack channel → escalates if unresolved. Requires: alerting webhook, runbook MCP server.

**3. PR Review Assistant**
GitLab/GitHub webhook on PR open → agent reads diff (via MCP) → posts review comments → flags security/style issues → waits for author response in thread. Requires: Git MCP server.

**4. Daily Standup Digest**
Cron trigger at 9 AM → agent pulls yesterday's Jira updates, Git commits, and Slack activity → synthesizes a digest → posts to team channel. Requires: cron trigger, Jira/Git/Slack MCP servers.

### Medium-Term (requires Phase 2 features)

**5. Autonomous Dev Agent**
Human assigns a Jira ticket → supervisor agent breaks it into subtasks → spawns worker agents for implementation, tests, docs → supervisor reviews and submits PR. Requires: supervisor/worker architecture, context window management, approval gates.

**6. Knowledge Base Maintenance**
Agent monitors Confluence/Notion for stale docs → cross-references with code changes → suggests updates or flags contradictions → human approves edits. Requires: polling daemon, Confluence MCP server, semantic search.

**7. Cross-Team Workflow Orchestration**
Multiple workflows coordinating — e.g., a release manager agent monitors feature-branch agents, aggregates status, and triggers deployment when all are green. Requires: workflow templates, inter-workflow messaging, web UI.

---

## Running the Project

```bash
# Install
uv sync

# Run tests (207 tests)
SKIP_COPILOT_API=1 uv run pytest -v

# Start with copilot-api
source .env && uv run uvicorn src.main:app --host 127.0.0.1 --port 8000

# Start without copilot-api (no LLM calls)  
SKIP_COPILOT_API=1 uv run uvicorn src.main:app --reload

# Export OpenAPI spec
uv run python scripts/export_openapi.py

# Test chat UI (requires Docker)
docker run -d -p 3000:8080 \
  -e OPENAI_API_BASE_URL=http://host.docker.internal:8000/v1 \
  -e OPENAI_API_KEY=unused \
  ghcr.io/open-webui/open-webui:main
```

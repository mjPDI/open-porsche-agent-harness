# Open Porsche Agent Harness — Technical Status & Use Cases

**Date:** 2026-05-28
**Source:** Knowledge graph (518 nodes, 1039 edges, 20 communities) + project plan

---

## What It Is

Open Porsche is an on-prem autonomous workflow orchestration platform powered by LLM agents. It runs on a laptop with VPN access, exposes a FastAPI service, and processes events through persistent conversation threads. The agent is always available — it reacts to messages, cron results, errors, and system alerts without waiting for human input.

---

## Current Architecture

The system is organized around 6 core modules, reflected as distinct communities in the knowledge graph:

```mermaid
graph TD
    A[FastAPI App]:::accent0 --> B[Routes /threads]:::accent1
    A --> C[Lifespan Manager]:::accent2
    C --> D[ThreadManager]:::accent3
    C --> E[copilot-api Node.js subprocess]:::accent4
    D --> F[Thread + _drain_queue]:::accent5
    F --> G[run_event invocation loop]:::accent6
    G --> H[LiteLLM]:::accent7
    G --> I[Static Tools]:::accent1
    B --> D
```

### Components Built

| Component | File | What It Does |
|-----------|------|-------------|
| **Event System** | `src/events.py` | 4 event types: `MessageEvent`, `CronResultEvent`, `ErrorEvent`, `SystemAlertEvent`. Each carries typed data and a unique ID. |
| **Thread Management** | `src/thread.py` | `Thread` dataclass (id, history, async queue) + `ThreadManager` (lifecycle, routing). `_drain_queue` processes events sequentially per thread. |
| **Agent Runloop** | `src/agent_runloop.py` | Invocation loop with soft/hard limits (20/25 steps). Calls LiteLLM, executes tool calls, returns `RunResult` with status (COMPLETED, INTERRUPTED, ERROR). |
| **API Routes** | `src/routes.py` | REST endpoints under `/threads` — create threads, send messages, push cron/error/alert events, get history, list/delete threads. |
| **Config** | `src/config.py` | YAML-based config with `ServiceConfig`, `LoggingConfig`, `ModelConfig`. Env var overrides supported. |
| **Logging** | `src/logger.py` | Structured logging via structlog. Rotation, retention, console output configurable. |
| **Tools** | `src/tools.py` | Static tool definitions with `ToolDefinition` dataclass. Registration, lookup, LiteLLM format conversion, execution. |
| **Prompts** | `src/prompts.py` | System prompts per event type + `format_event_as_system_instruction()` to convert events to LLM-readable text. |
| **Server** | `src/main.py` | FastAPI app with lifespan handler. Boots ThreadManager, optionally spawns copilot-api subprocess. |
| **Copilot API Proxy** | `copilot-api/` | Node.js/TypeScript service providing OpenAI-compatible and Anthropic-compatible endpoints, auth, state management. |

### Cross-Community Bridges (High Betweenness)

The graph identifies these as the most critical connective tissue:

1. **`ThreadManager`** — bridges Server Lifecycle ↔ Runloop ↔ Test Fakes
2. **`RunStatus`** — bridges Invocation Loop ↔ Event Types ↔ Thread Drain
3. **`setup_logging()`** — bridges Config ↔ Server Lifecycle

These are the nodes where a breaking change would ripple across the most subsystems.

### God Nodes (Most Connected)

| Node | Edges | Interpretation |
|------|-------|---------------|
| `MessageEvent()` | 26 | Most exercised event type — primary interaction path |
| `FakeFunction` / `FakeToolCall` | 21 each | Test infrastructure is heavily coupled to tool abstractions |
| `LoggingConfig` | 18 | Touched by many config tests |
| `run_event()` | 16 | Core of the agent loop |
| `_drain_queue()` | 14 | Heart of the thread processing model |

---

## Test Coverage

| Test File | Community | What It Covers |
|-----------|-----------|---------------|
| `tests/test_agent_runloop.py` | Invocation Loop | `run_event` with mocked LLM — completion, tool calls, interruption, errors |
| `tests/test_config.py` | Config & Logging | Config loading, defaults, env overrides, validation |
| `tests/test_events.py` | Event Types | Event creation, serialization, type discrimination |
| `tests/test_tools.py` | Static Tools | Registration, lookup, execution, LiteLLM format |
| `tests/test_prompts.py` | Event Types | Prompt formatting per event type |
| `tests/test_logger.py` | Config & Logging | Log setup, rotation config |
| `tests/test_drain_queue.py` | Thread Drain | FIFO ordering, sequential processing, exception resilience, cancellation, status logging |
| `tests/integration/test_threads.py` | Integration | Full HTTP lifecycle — create/delete threads, event types, error resilience, history |

### Knowledge Gaps (from graph)

- **142 isolated nodes** with ≤1 connection — mostly docstrings and internal helpers that aren't cross-referenced. Not necessarily untested, but structurally disconnected.
- `copilot-api/` internals (42+ nodes in Communities 11–14) are extracted but not connected to the Python harness in the graph — the integration is purely via subprocess.

---

## What's Not Built Yet

Comparing the graph to the Phase 1 plan, these are the major gaps:

| Planned | Status |
|---------|--------|
| Redis message queue | Not started — using in-memory `asyncio.Queue` |
| SQLite persistence | Not started — threads are ephemeral |
| MCP Registry & Connection Manager | Not started — only static tools exist |
| Workflow model & state machine | Not started — only raw threads |
| Webhook ingress (`/hooks/{source}`) | Not started |
| Slack communication channel | Not started |
| Service accounts & credentials | Not started |
| Context window management (3-layer) | Not started |
| Task registry with composable stages | Not started |
| Approval workflow | Not started |
| Docker Compose | Not started |
| Admin TUI | Not started |

The current system is a **minimal agent loop**: HTTP in → queue → LLM → response. The persistence, workflow, and integration layers are all ahead.

---

## Potential Use Cases

Based on the architecture plan and what's built:

### Near-Term (works with current foundation + incremental additions)

**1. Meeting Notes → Jira Tickets** *(inaugural use case)*
The OneDrive transcriber produces a transcript → webhook triggers an event → agent summarizes → posts to Slack → suggests Jira tickets → human approves → agent creates tickets. Requires: Slack channel adapter, Jira MCP server, webhook ingress.

**2. On-Call Alert Triage**
PagerDuty/OpsGenie webhook → agent reads alert context → queries runbooks (via MCP) → suggests remediation → posts to incident Slack channel → escalates if unresolved. Requires: alerting webhook, runbook MCP server.

**3. PR Review Assistant**
GitLab/GitHub webhook on PR open → agent reads diff (via MCP) → posts review comments → flags security/style issues → waits for author response in thread. Requires: Git MCP server, communication channel.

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
# Run tests
uv run pytest -v

# Start the server (skip copilot-api if not built)
SKIP_COPILOT_API=1 uv run uvicorn src.main:app --reload

# Update the knowledge graph after code changes
PYTHON=$(cat graphify-out/.graphify_python) && $PYTHON -m graphify update
```

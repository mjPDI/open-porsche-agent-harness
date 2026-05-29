# Phase 1B: Slack Integration, Channel Adapters & Approval Flow

**Date:** 2026-05-29
**Status:** Planning complete, ready to build
**Depends on:** Current foundation (threads, events, agent runloop, routes, config)

---

## Overview

Wire the agent harness to Slack so it can receive messages and post responses, with a configurable approval gate that pauses execution of sensitive actions until a human approves.

Three features, built in order:

1. **Channel adapter abstraction + Slack implementation** — inbound and outbound messaging
2. **Webhook ingress** — so external systems (e.g., transcriber daemon) can push events
3. **Approval flow** — configurable per-action gates with timeout

---

## 1. Channel Adapters

### Architecture

```
src/communication_channels/
├── __init__.py
├── base.py            # ChannelAdapter ABC
└── slack_adapter.py   # SlackAdapter
```

### `ChannelAdapter` (Abstract Base Class)

Defines the interface every adapter must implement. Cannot be instantiated directly.

```python
class ChannelAdapter(ABC):
    respond_to: set[EventType]  # which event types trigger outbound messages

    async def start(self, thread_manager: ThreadManager) -> None
    async def stop(self) -> None
    async def send(self, thread_id: str, content: str) -> None
```

- `start()` — open connection, register inbound handler with ThreadManager
- `stop()` — close connection
- `send()` — post a message to the external channel mapped to the given thread

### `SlackAdapter`

Handles both inbound and outbound:

- **Inbound:** Slack Socket Mode listener receives messages. Maps `slack_thread_ts + channel` to internal `thread_id`. Creates a new `Thread` object (not a new Slack thread) if no mapping exists. Pushes `MessageEvent` to `ThreadManager.push_event()`.
- **Outbound:** After `_drain_queue` gets a result, calls `adapter.send()` which looks up the Slack thread_ts and channel from `Thread.metadata` and posts a reply.

### Integration with ThreadManager

`ThreadManager.__init__` gains an optional `adapter: ChannelAdapter | None` parameter. The adapter is passed through to `_drain_queue`.

### Integration with `_drain_queue`

After `run_event` returns:

| Status | Behavior |
|--------|----------|
| COMPLETED, event type in `adapter.respond_to` | `adapter.send(thread.id, result.content)` |
| COMPLETED, event type NOT in `adapter.respond_to` | Log only, no outbound message |
| INTERRUPTED | `adapter.send()` with a short message: "Processing was interrupted — the agent hit its step limit." |
| ERROR | `adapter.send()` with a dynamically generated user-friendly error summary (LLM call on the error content, not the raw stacktrace) |
| Exception in `run_event` | Same as ERROR |

### Thread changes

```python
@dataclass
class Thread:
    id: str
    history: list[dict[str, Any]]
    metadata: dict[str, Any] = field(default_factory=dict)  # NEW — external context
    state: ThreadState = ThreadState.ACTIVE                  # NEW — ACTIVE | AWAITING_APPROVAL
    pending_approval: list[dict] | None = None               # NEW — held tool calls
    _queue: asyncio.Queue[Event]
    _task: asyncio.Task | None
```

`metadata` stores adapter-specific context. For Slack:
```python
{"slack_channel": "C123ABC", "slack_thread_ts": "1234567890.123456"}
```

### Config

```yaml
channel:
  adapter: slack          # or "teams", "webchat" in the future
  respond_to:
    - message             # configurable per deployment
  slack:
    app_token: ${SLACK_APP_TOKEN}
    bot_token: ${SLACK_BOT_TOKEN}

```

---

## 2. Webhook Ingress

A simple endpoint for external systems to push events:

```
POST /hooks/{source}
```

The transcriber daemon POSTs here when a transcription completes. The route creates a `CronResultEvent` with the transcript content and pushes it to the appropriate thread (or creates a new one).

This is separate from the `/threads` routes — webhooks are external system triggers, not conversational messages.

---

## 3. Approval Flow

### Principle

Approval is a **system guardrail**, not agent discretion. The agent never decides whether to ask for approval — the config declares which actions require it.

### Approval levels (per action)

```yaml
approval:
  default: none
  timeout_seconds: 180    # auto-reject after 3 minutes
  actions:
    create_jira_ticket: require
    delete_jira_ticket: require
    send_slack_message: none
    update_confluence_page: notify
```

| Level | Behavior |
|-------|----------|
| `none` | Execute immediately |
| `notify` | Execute, then post to channel what was done |
| `require` | Pause thread, post proposed action to channel, wait for human approval |

### Interception point

In `run_event` (agent_runloop.py), where tool calls are currently executed:

```python
# Current:
tool_results = await asyncio.gather(
    *[execute_system_tool_call(tc) for tc in assistant_msg.tool_calls]
)
```

This becomes: check each tool call against the approval config. If ANY tool call in the batch is `require`, hold the ENTIRE batch. Do not execute some and hold others — this prevents inconsistent state.

When held, `run_event` returns a new status: `AWAITING_APPROVAL` with the pending tool calls attached to the `RunResult`.

### Thread state machine

```
ACTIVE ←→ AWAITING_APPROVAL
```

`_drain_queue` transitions the thread to `AWAITING_APPROVAL` when `run_event` returns that status.

### Approval resolution

`_drain_queue` handles approval when the thread is in `AWAITING_APPROVAL`:

| Incoming event | Action |
|----------------|--------|
| `ApprovalEvent(approved=True)` | Execute pending tool calls, state → ACTIVE |
| `ApprovalEvent(approved=False)` | Discard pending, notify via adapter, state → ACTIVE |
| `MessageEvent` with content `"yes"` (case-insensitive, exact) | Same as `ApprovalEvent(approved=True)` |
| `MessageEvent` with ANY other content | Discard pending, state → ACTIVE, process message as a new `run_event` turn (agent sees full history including its proposals + the user's response) |

The approval check does NOT go through the agent loop. No LLM call, no tokens. It's pure control flow in `_drain_queue`.

### Timeout

If no approval/rejection arrives within `timeout_seconds` (default 180):
- Auto-reject: discard pending tool calls
- Notify via adapter: "Approval timed out — no action was taken."
- State → ACTIVE

### New event type

```python
class ApprovalEvent:
    approved: bool  # True = approve, False = explicit reject
```

Added to `EventType` enum as `APPROVAL`.

### New API routes

```
POST /threads/{thread_id}/approve    → pushes ApprovalEvent(approved=True)
POST /threads/{thread_id}/reject     → pushes ApprovalEvent(approved=False)
```

These endpoints exist for any client — Slack buttons, web UI, CLI, etc. They are distinct from the message endpoint.

### New RunStatus

```python
class RunStatus(StrEnum):
    COMPLETED = auto()
    INTERRUPTED = auto()
    ERROR = auto()
    AWAITING_APPROVAL = auto()  # NEW
```

---

## Updated route table

```
GET  /                               → health check
POST /threads                        → create thread with message
POST /threads/{id}/message           → send message to thread
POST /threads/{id}/cron              → push cron result
POST /threads/{id}/error             → push error event
POST /threads/{id}/alert             → push system alert
POST /threads/{id}/approve           → approve pending action (NEW)
POST /threads/{id}/reject            → reject pending action (NEW)
GET  /threads/{id}/history           → get conversation history
GET  /threads                        → list threads
DELETE /threads/{id}                 → delete thread
POST /hooks/{source}                 → webhook ingress (NEW)
```

---

## First use case flow: Meeting Notes → Jira Tickets

```
1. Transcriber daemon finishes → POST /hooks/transcriber (CronResultEvent)
2. ThreadManager creates thread, _drain_queue picks up event
3. run_event: agent reads transcript, generates summary + ticket drafts
4. Agent calls create_jira_ticket tool (x3)
5. run_event checks approval config → require → returns AWAITING_APPROVAL
6. _drain_queue: state → AWAITING_APPROVAL, adapter posts drafts to Slack
7. Human replies "yes" → SlackAdapter pushes MessageEvent("yes")
   OR human clicks Approve → client calls POST /threads/{id}/approve
8. _drain_queue: match approval → execute held tool calls → Jira tickets created
9. adapter.send() posts confirmation to Slack
10. State → ACTIVE, thread idle, waiting for next event
```

Alternative: human replies "only create the first two" →
- Pending calls discarded
- Message processed as new run_event turn
- Agent sees history (proposals + rejection + instructions)
- Agent proposes revised set → AWAITING_APPROVAL again

---

## Known constraints (acceptable for now)

- **No persistence** — threads, state, and pending approvals are in-memory. Server restart loses everything. Fixed when SQLite/Redis are added.
- **No partial approval** — entire tool call batch is approved or rejected. Human can reject and re-request with instructions.
- **Approval text matching is strict** — only exact "yes" (case-insensitive) counts as approval via message. Everything else is rejection + new turn.
- **Single adapter** — one channel adapter per deployment. Multiple adapters (Slack + Teams) is a future concern.

---

## Build order

1. `src/communication_channels/base.py` — ChannelAdapter ABC
2. `src/communication_channels/slack_adapter.py` — SlackAdapter
3. Thread changes — `metadata`, `state`, `pending_approval` fields
4. `_drain_queue` changes — adapter integration, approval routing, timeout
5. `ApprovalEvent` + `EventType.APPROVAL`
6. Approval interception in `run_event`
7. New routes — `/approve`, `/reject`, `/hooks/{source}`
8. Config changes — `channel` and `approval` sections
9. Tests for each layer

---

## Integration tests

These tests run against the full FastAPI app with litellm mocked (same pattern as `tests/integration/test_threads.py`). They codify the Phase 1B contract and should be written before or alongside each feature.

### Channel adapter integration

| Test | What it verifies |
|------|------------------|
| `test_adapter_receives_outbound_on_completed_message` | When a `MessageEvent` completes, `adapter.send()` is called with the thread ID and response content |
| `test_adapter_silent_on_completed_cron` | When a `CronResultEvent` completes and `message` is the only entry in `respond_to`, `adapter.send()` is NOT called |
| `test_adapter_sends_on_interrupted` | When `run_event` returns INTERRUPTED, adapter sends the interruption notice |
| `test_adapter_sends_on_error` | When `run_event` returns ERROR, adapter sends a user-friendly error message |
| `test_adapter_sends_on_exception` | When `run_event` raises an exception, adapter sends an error message |
| `test_no_adapter_still_works` | When `ThreadManager` has no adapter (`adapter=None`), everything works as before — no outbound calls, no crashes |

### Thread metadata

| Test | What it verifies |
|------|------------------|
| `test_thread_metadata_defaults_empty` | New threads have `metadata = {}` |
| `test_thread_metadata_preserved_across_events` | Metadata set on a thread persists through multiple event processing cycles |

### Approval flow — routes

| Test | What it verifies |
|------|------------------|
| `test_approve_endpoint_returns_200` | `POST /threads/{id}/approve` returns 200 for a valid thread |
| `test_reject_endpoint_returns_200` | `POST /threads/{id}/reject` returns 200 for a valid thread |
| `test_approve_nonexistent_thread_404` | `POST /threads/fake/approve` returns 404 |
| `test_reject_nonexistent_thread_404` | `POST /threads/fake/reject` returns 404 |

### Approval flow — behavior

| Test | What it verifies |
|------|------------------|
| `test_require_action_pauses_thread` | When `run_event` returns tool calls that match a `require` action, thread state transitions to `AWAITING_APPROVAL` and tool calls are NOT executed |
| `test_approve_executes_pending_calls` | After approval (via API), held tool calls are executed and thread returns to ACTIVE |
| `test_reject_discards_pending_calls` | After rejection (via API), held tool calls are discarded and thread returns to ACTIVE |
| `test_message_yes_approves` | A `MessageEvent` with content `"yes"` (case-insensitive) while AWAITING_APPROVAL triggers execution of pending calls |
| `test_message_yes_case_insensitive` | `"YES"`, `"Yes"`, `"yEs"` all count as approval |
| `test_message_other_rejects_and_starts_new_turn` | A `MessageEvent` with any content other than `"yes"` discards pending calls and processes the message as a new `run_event` turn |
| `test_approval_timeout_auto_rejects` | If no approval arrives within `timeout_seconds`, pending calls are discarded and adapter is notified |
| `test_mixed_approval_levels_holds_entire_batch` | If a batch of tool calls contains one `require` and one `none`, the entire batch is held |
| `test_none_action_executes_immediately` | Tool calls matching a `none` action execute without pausing |
| `test_notify_action_executes_and_notifies` | Tool calls matching a `notify` action execute immediately and adapter posts what was done |

### Approval flow — thread state

| Test | What it verifies |
|------|------------------|
| `test_thread_state_active_by_default` | New threads start in `ACTIVE` state |
| `test_thread_state_transitions_to_awaiting` | Thread state changes to `AWAITING_APPROVAL` when approval is required |
| `test_thread_state_returns_to_active_after_approve` | State goes back to `ACTIVE` after approval |
| `test_thread_state_returns_to_active_after_reject` | State goes back to `ACTIVE` after rejection |
| `test_thread_state_returns_to_active_after_timeout` | State goes back to `ACTIVE` after timeout |

### Webhook ingress

| Test | What it verifies |
|------|------------------|
| `test_webhook_creates_thread_and_processes` | `POST /hooks/transcriber` with a payload creates a new thread and processes a `CronResultEvent` |
| `test_webhook_unknown_source_accepted` | `POST /hooks/unknown-thing` still works — source is just metadata |
| `test_webhook_response_includes_thread_id` | Webhook response contains the thread ID so the caller can track it |

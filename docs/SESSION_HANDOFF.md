# Session Handoff — 2026-06-17 (Per-Message Context + Context Browser Complete)

**Branch:** `feature/slash-commands-workflow-sse`  
**Parent branch:** `develop` (merged from `feature/context-store`)  
**Status:** 136 UI tests, 294 backend unit tests passing, 0 TypeScript errors

---

## What was done this session

### 1. Per-message context attachment (full stack)

Replaced the broken thread-level context injection (which dumped raw markdown as a user chat bubble on every invocation) with per-message context tagging.

| Layer | What changed |
|-------|-------------|
| **Backend: events.py** | `MessageEvent` accepts optional `context_ids: list[str]` |
| **Backend: routes.py** | `MessageBody` accepts optional `context_ids`, passes to event |
| **Backend: store.py** | `messages` table gains `context_ids TEXT` column (JSON array); `add_message` stores them; `get_history` resolves IDs → `{id, kind, label}` metadata |
| **Backend: thread.py** | `add_message` forwards `context_ids` to store + includes in SSE `user_message` event; `_drain_queue` uses per-event `context_ids` instead of thread-level injection |
| **Backend: agent_runloop.py** | `pre_user_content` is now ephemeral — injected into LLM messages array but NOT persisted or emitted to SSE |
| **Frontend: types.ts** | `DisplayMessage` + `ThreadMessage` gain optional `context` field |
| **Frontend: client.ts** | `sendMessage` accepts `context_ids` |
| **Frontend: hooks.ts** | `useSendMessage` typed for `context_ids` |
| **Frontend: useThreadStream.ts** | SSE `user_message` handler forwards `context` metadata |
| **Frontend: ContextAttachModal** | New modal overlay (browse groups, FTS5 search, create new, checkboxes) |
| **Frontend: MessageInput** | `📎` button opens modal, context pills below textarea, passes IDs on send |
| **Frontend: ChatHistory** | Context annotations above user bubbles (muted pills, not bubbles) |
| **Frontend: ThreadDetailPage** | Removed `ContextPanel` from sidebar, wired `contextIds` through `onSend` |

### 2. Context Browser page (Steps 8–10 from prior handoff)

| What | Files |
|------|-------|
| Two-panel Context Browser | `web/src/pages/ContextPage.tsx` + `.css` + `.test.tsx` |
| Sidebar nav update | `web/src/components/Sidebar.tsx` — "Context" item |
| Route | `web/src/App.tsx` — `/context` → `ContextPage` |
| API layer | `types.ts`, `client.ts`, `hooks.ts` — group CRUD, search, update item |
| Mock factories | `web/src/test/mocks.ts` — groups + search |

### 3. Bug fixes

- **`GET /context` returned only ungrouped items** — route was passing `group_id=None` to store (which means "filter for NULL"), now only passes when query param is present; added `__none__` sentinel for explicit ungrouped filter
- **Uncategorized group 404'd** — frontend now uses `useContextItems({ group_id: null })` instead of calling the group detail endpoint
- **Add Item didn't assign group** — was using `source` field; fixed to pass `group_id`

---

## What to do next: Slash Commands + SSE Workflow Events

### Overview

Replace the sidebar skill activation dropdown with inline slash commands in the message input. The agent drives skill progression through SSE events, updating a real-time workflow timeline in the sidebar.

### Design principles

1. **Activating a skill = sending a message that references it.** The user types `/standup-summarizer summarize today's standup` — both the message content AND the skill activation travel as one action.
2. **The message text itself becomes context.** When a slash command is detected, the user's text (minus the `/skill-name` prefix) is treated as the initial instruction to the skill. Combined with any `📎` attachments.
3. **The agent controls workflow progression.** SSE events are emitted as the agent moves through stages. The frontend renders these in real-time — no polling.
4. **The sidebar workflow panel is the single source of workflow truth.** It replaces both the old `SkillActivator` (dropdown) and the polling-based `WorkflowPanel`.

---

### Implementation plan

```
1.  Slash command detection + typeahead     → MessageInput.tsx
2.  Backend: POST /threads/{id}/message     → detect slash prefix, activate skill
3.  Backend: SSE workflow events            → thread.py, skills.py
4.  Frontend: SSE workflow listener         → useThreadStream.ts
5.  Frontend: WorkflowTimeline component    → replaces SkillActivator + WorkflowPanel
6.  Frontend: inline chat annotations       → ChatHistory.tsx
7.  Tests                                   → all layers
```

---

### Step 1: Slash command detection + typeahead

**File:** `web/src/components/MessageInput.tsx`

When the user types `/` as the first character:
- Show a dropdown above the textarea listing available skills (filtered by what follows `/`)
- Each entry shows: skill name + one-line description
- Arrow keys navigate, Enter selects, Escape dismisses
- Selecting inserts `/skill-name ` (with trailing space) into the textarea — user can continue typing their instruction
- Skills list comes from `useSkills()` hook (already available)

On submit when content starts with `/`:
- Parse: `/skill-name rest of the message`
- Call a new `onActivateSkill(skillName, message, contextIds)` prop instead of `onSend`
- The `📎` context attachment works identically — context pills + IDs pass through

**MessageInput props become:**
```ts
interface MessageInputProps {
  onSend: (content: string, contextIds?: string[]) => void;
  onActivateSkill: (skill: string, message: string, contextIds?: string[]) => void;
  disabled?: boolean;
  isPending?: boolean;
  skills?: SkillSummary[];  // for typeahead
}
```

---

### Step 2: Backend — unified message endpoint handles skill activation

**File:** `src/routes.py`

Update `POST /threads/{id}/message` to detect slash commands server-side:

```python
class MessageBody(BaseModel):
    content: str
    context_ids: list[str] | None = None

@router.post("/{thread_id}/message")
async def send_message(thread_id, body, request):
    # Detect slash command
    if body.content.startswith("/"):
        parts = body.content.split(" ", 1)
        skill_name = parts[0][1:]  # strip the "/"
        user_message = parts[1] if len(parts) > 1 else ""
        
        # Activate skill
        thread = await _get_thread_or_404(request, thread_id)
        skill_loader = request.app.state.skill_loader
        await activate_skill(thread, skill_name, skill_loader)
        
        # Push event with the user's message + context
        event = MessageEvent(
            user_message or f"Skill activated: {skill_name}",
            context_ids=body.context_ids,
        )
        await manager.push_event(event, thread_id=thread_id, ...)
    else:
        # Normal message flow (unchanged)
        event = MessageEvent(body.content, context_ids=body.context_ids)
        await manager.push_event(event, thread_id=thread_id, ...)
```

This means the frontend doesn't need a separate `activateSkill` API call. It's all through `sendMessage`. The separate `POST /threads/{id}/skill` endpoint remains for programmatic use but the UI never calls it.

---

### Step 3: Backend — SSE workflow events

**Files:** `src/thread.py`, `src/skills.py`

Add `thread.emit()` calls at each workflow transition point:

| Where | Event | Payload |
|-------|-------|---------|
| `activate_skill()` (skills.py L587) | `skill_activated` | `{ skill, initial_stage, stages: [happy_path] }` |
| `_drain_queue` after stage status → "at_gate" (thread.py L313-314) | `gate_reached` | `{ stage, index, gate: { prompt, options } }` |
| `_drain_queue` after stage status → "completed" (thread.py L316-317) | `stage_completed` | `{ stage, index, summary }` |
| `advance_stage()` (skills.py L367-374) | `stage_advanced` | `{ from_stage, to_stage, index }` |
| `advance_stage()` when next="done" (skills.py L352-362) | `skill_completed` | `{ skill, stages_completed }` |
| `deactivate_skill_on_thread` (routes.py L606) | `skill_cancelled` | `{ skill }` |

**Problem:** `activate_skill()` and `advance_stage()` in skills.py don't have access to `thread.emit()` directly (they receive `thread: Any`). But `thread` IS the Thread dataclass which has `emit()`. So it works — just call `await thread.emit(...)` directly in those functions (make them async or add emit calls in the calling code in `_drain_queue`/`routes.py`).

Note: `activate_skill()` is already async. `advance_stage()` is already async. Both receive the thread object. We just need to add emit calls.

---

### Step 4: Frontend — SSE workflow listener

**File:** `web/src/api/useThreadStream.ts`

Add state for workflow:
```ts
const [workflowState, setWorkflowState] = useState<WorkflowSSEState | null>(null);
```

Listen to the new events:
```ts
es.addEventListener("skill_activated", (e) => { ... });
es.addEventListener("stage_completed", (e) => { ... });
es.addEventListener("gate_reached", (e) => { ... });
es.addEventListener("stage_advanced", (e) => { ... });
es.addEventListener("skill_completed", (e) => { ... });
es.addEventListener("skill_cancelled", (e) => { ... });
```

Return `workflowState` from the hook so `ThreadDetailPage` can pass it to the new WorkflowTimeline component.

**This replaces `useWorkflow` polling entirely.** The `GET /threads/{id}/workflow` endpoint remains for initial page load (seed the state, like history), but live updates come from SSE.

---

### Step 5: Frontend — WorkflowTimeline component

**File:** `web/src/components/WorkflowTimeline.tsx` (new, replaces `SkillActivator` + `WorkflowPanel`)

A vertical timeline that lives in the sidebar:

```
┌─ WorkflowTimeline ──────────────────────┐
│  ⚡ standup-summarizer          [Cancel] │
├─────────────────────────────────────────┤
│  ● summarize                            │
│  │  ✓ Completed — "Meeting summary..."  │
│  │                                      │
│  ● publish                     RUNNING  │
│  │  ◌ Agent is working...               │
│  │                                      │
│  ○ done                        PENDING  │
└─────────────────────────────────────────┘
```

When a gate is reached:
```
│  ● summarize                  AT GATE   │
│  │  Gate: Does this look correct?       │
│  │  [✅ Looks good] [✏️ Modify] [❌]    │
```

Gates render inline in the timeline (same as current WorkflowPanel), but now driven by SSE `gate_reached` events instead of polling.

---

### Step 6: Frontend — inline chat annotations

**File:** `web/src/components/ChatHistory.tsx`

Render workflow events in the chat stream as subtle status lines (like the tool activity indicator, but for workflow):

```
  ┌─ workflow annotation ─────────────────────────┐
  │  ⚡ standup-summarizer activated               │
  └───────────────────────────────────────────────┘
```

```
  ┌─ workflow annotation ─────────────────────────┐
  │  ✓ summarize completed                        │
  └───────────────────────────────────────────────┘
```

These are separate from the thinking/tool indicators. They use the same SSE events from step 4.

---

### Step 7: Context on skill activation

The `stages.yaml` `context:` declarations specify which *kinds* of context items a skill needs:

```yaml
context:
  - transcript
stages:
  summarize:
    context:
      - transcript
```

When the user types `/standup-summarizer`, the typeahead could show a hint: "Needs: transcript". If the user hasn't attached any transcript context, we could:
- Show a warning: "This skill expects a transcript. Attach one with 📎"
- Or auto-open the modal pre-filtered to `kind=transcript`

This is a nice-to-have polish. The core flow works without it — the user can always `📎` whatever they want.

---

## API endpoints — current state

### New/modified this session

| Endpoint | Change |
|----------|--------|
| `POST /harness-api-v1/threads/{id}/message` | Now accepts `context_ids: list[str]` in body |
| `GET /harness-api-v1/threads/{id}/history` | Returns `context: [{id, kind, label}]` on messages |
| `GET /harness-api-v1/context` | Fixed: no longer filters by NULL group when no param given; `__none__` for explicit ungrouped |
| SSE `user_message` event | Now includes `context` metadata when present |

### Endpoints to modify next session

| Endpoint | Planned change |
|----------|---------------|
| `POST /harness-api-v1/threads/{id}/message` | Detect `/skill-name` prefix → activate skill + send message in one call |
| SSE stream | Add `skill_activated`, `stage_completed`, `gate_reached`, `stage_advanced`, `skill_completed`, `skill_cancelled` events |

### Endpoints to deprecate (not delete)

| Endpoint | Why |
|----------|-----|
| `POST /threads/{id}/skill` | Replaced by slash command in message endpoint (keep for API consumers) |
| `PUT /threads/{id}/context` | Thread-level context replaced by per-message (keep for backward compat) |
| `GET /threads/{id}/workflow` (polling) | Replaced by SSE events (keep for initial page load seeding) |

---

## File map (current state)

### Web UI — new/modified files this session

| File | Purpose |
|------|---------|
| `web/src/components/ContextAttachModal.tsx` | Modal overlay for browsing/searching/selecting context items |
| `web/src/components/ContextAttachModal.css` | Styles |
| `web/src/components/ContextAttachModal.test.tsx` | 10 tests |
| `web/src/components/MessageInput.tsx` | Now has 📎 button, context pills, passes context_ids |
| `web/src/components/ChatHistory.tsx` | Renders context annotations above user bubbles |
| `web/src/pages/ContextPage.tsx` + `.css` + `.test.tsx` | Two-panel context browser |
| `web/src/pages/ThreadDetailPage.tsx` | Removed ContextPanel, wired context through onSend |
| `web/src/api/useThreadStream.ts` | SSE user_message includes context |

### Backend — modified files this session

| File | Purpose |
|------|---------|
| `src/events.py` | `MessageEvent` accepts `context_ids` |
| `src/routes.py` | `MessageBody` accepts `context_ids` |
| `src/store.py` | `context_ids` column, history returns metadata |
| `src/thread.py` | Per-message context injection, SSE emit with metadata |
| `src/agent_runloop.py` | Ephemeral `pre_user_content` (not persisted) |

### Files to create next session

| File | Purpose |
|------|---------|
| `web/src/components/WorkflowTimeline.tsx` | Replaces SkillActivator + WorkflowPanel, SSE-driven |
| `web/src/components/SlashCommandMenu.tsx` | Typeahead dropdown for `/` commands |

### Files to delete/deprecate next session

| File | Action |
|------|--------|
| `web/src/components/SkillActivator.tsx` | Remove from ThreadDetailPage (file can stay) |
| `web/src/components/WorkflowPanel.tsx` | Replace with WorkflowTimeline |

---

## Running the project

```bash
# One-command dev startup
./dev.sh

# Or manually:
cd web && npm run build
uv run uvicorn src.main:app --reload --reload-dir src

# UI at http://localhost:8000/
# API at http://localhost:8000/harness-api-v1/

# Tests
cd web && npx vitest run              # 136 UI tests
SKIP_COPILOT_API=1 python -m pytest tests/ -x -q --ignore=tests/integration  # 294 unit tests
```

---

## Key design decisions for next session

1. **Slash commands are the ONLY way to activate a skill from the UI.** The old dropdown goes away. `/skill-name your message here` is the UX.

2. **The user's message text is context for the skill.** When you type `/standup-summarizer summarize today's blockers`, "summarize today's blockers" is both the user message shown in chat AND the input the agent receives alongside the skill instructions.

3. **Backend detects slash commands in `send_message`.** No separate activation endpoint needed from the UI. One API call handles everything.

4. **SSE events drive the workflow panel.** No more 2-second polling. The agent emits events as it progresses. The frontend listens and updates instantly.

5. **WorkflowTimeline is the unified sidebar component.** Shows when a skill is active, renders the stage timeline with gates inline, and includes the cancel button. When no skill is active, it's hidden.

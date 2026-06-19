# Session Handoff — 2026-06-18 (Graph-Based Workflow Model)

**Parent session:** 2026-06-18 (Slash Commands + SSE Workflow + Skill Runs)
**Status:** 119 UI tests, 330 backend unit tests passing, 0 TypeScript errors

---

## What was done this session

### 1. Graph-based workflow model (full rewrite of skills engine)

The entire workflow system was rebuilt around an explicit directed graph model. Skills are now defined with `graph.yml` files containing nodes (machine steps) and edges (user transitions).

**The model:**
- The **graph** is the program
- The **harness** is the interpreter
- The **agent** is a worker (executes directives at machine nodes)
- The **user** is the decision-maker (picks edges to traverse)
- The **timeline** is the execution trace

| Layer | What changed |
|-------|-------------|
| **`agent_skills/standup-summarizer/graph.yml`** | New: 2-node graph (`summarize → publish → done`) |
| **`agent_skills/ticket-updater/graph.yml`** | New: 1-node graph (`update → done`) |
| **`src/skills.py`** | Complete rewrite: `SkillGraph`, `GraphNode`, `GraphEdge`, `TraversalEntry`, `WorkflowState` with `node`/`traversal`; new functions: `mark_node_complete`, `traverse_edge`, `complete_skill`, `_compute_happy_path` |
| **`src/tools.py`** | `update_workflow` simplified to only `status="completed"` + optional `summary`; delegates to `mark_node_complete` |
| **`src/thread.py`** | `_drain_queue` post-run block removed — workflow state solely managed by tool |
| **`src/agent_runloop.py`** | `skill_loader` added to `run_event` params and `tool_context` |
| **`src/routes.py`** | New response models, `POST /advance` replaces gate logic, `complete_skill` accepts `{approved, feedback}` |
| **`src/store.py`** | `skill_runs` table gets `feedback` column; `complete_skill_run` accepts `status` + `feedback` |

### 2. Node statuses and lifecycle

| Status | Meaning | Who transitions |
|--------|---------|-----------------|
| `in_progress` | Agent is actively working | Set on activation / edge traversal |
| `in_review` | Agent done, user deciding | Agent calls `update_workflow(status="completed")` |
| `completed` | User approved, edge traversed | User picks an edge option |

### 3. Frontend rewrite for graph model

| File | Change |
|------|--------|
| **`web/src/api/types.ts`** | `EdgeOption`, `TraversalEntry` replace old gate/stage types; `WorkflowSSEState` and `WorkflowResponse` use graph model |
| **`web/src/api/useThreadStream.ts`** | New SSE handlers: `skill_activated`, `node_completed`, `gate_reached`, `node_advanced`, `terminal_review`, `skill_completed`, `skill_cancelled` |
| **`web/src/api/client.ts`** | `submitGate` → `POST /advance`; `completeSkill` accepts `{approved, feedback}` |
| **`web/src/api/hooks.ts`** | `useCompleteSkill` passes through `{approved, feedback}` |
| **`web/src/components/WorkflowTimeline.tsx`** | Renders traversal trace, edge options at `in_review`, terminal review with Yes/No + feedback |
| **`web/src/pages/ThreadDetailPage.tsx`** | Wired to new props (`onEdgeSelect`, `onComplete` with body) |
| **`web/src/components/SkillActivator.tsx`** | Updated to use `current_node` instead of `stage` |

### 4. Terminal review gate

Every skill ends with a system-generated terminal review:
- "Did this workflow complete with the results you wanted?"
- ✅ Yes, looks good → `complete_skill(approved=true)`
- ✗ No, something was wrong → textarea for feedback → `complete_skill(approved=false, feedback="...")`
- Feedback persisted on `skill_runs.feedback` column

### 5. Bug fixes

| Bug | Fix |
|-----|-----|
| **`is_terminal` set prematurely** | `_build_workflow_response` now checks `is_final_node AND node in_review` — not just topology |
| **`workflow.traversal.length` crash** | Added optional chaining for old threads without `traversal` field |
| **React 19: refs during render** | Moved `itemsMapRef` population from `.map()` render to `useEffect` |
| **React 19: setState in effect** | Replaced `useEffect` modal reset with "adjust state during render" pattern |
| **Unused type imports** | Cleaned up `useThreadStream.ts` imports |
| **`except` syntax** | Fixed bare `except X, Y:` → `except (X, Y):` in store.py and routes.py |

### 6. Deleted legacy components

| File | Reason |
|------|--------|
| `web/src/components/GatePanel.tsx` | Superseded by WorkflowTimeline |
| `web/src/components/WorkflowPanel.tsx` | Superseded by WorkflowTimeline |
| `web/src/components/GatePanel.test.tsx` | Referenced deleted types |
| `web/src/components/WorkflowPanel.test.tsx` | Referenced deleted types |

### 7. Architecture doc updated

`docs/ARCHITECTURE.md` rewritten to reflect the graph model, skill engine, web UI architecture, SSE events, current state table, and updated design principles.

---

## What to do next: Agent Selector Input (Inline Options Tool)

### Problem statement

When the agent presents numbered options in its response (e.g., "Would you like me to: 1. Add progress comments, 2. Flag blockers, 3. Update status"), the user currently has to type a response in the chat input. This is a poor UX — the agent should be able to trigger a **selector input** that replaces the normal message input with clickable options + an optional context field.

### Proposed feature: `present_options` tool

A new built-in tool the agent can call to present interactive options to the user. When called, the frontend replaces the normal `MessageInput` textarea with a selector UI.

#### Tool schema

```python
{
    "name": "present_options",
    "description": "Present a set of options to the user for selection. The UI will show clickable buttons/checkboxes. Use this when you need the user to choose from specific actions.",
    "parameters": {
        "type": "object",
        "properties": {
            "prompt": {
                "type": "string",
                "description": "Question or instruction shown above the options"
            },
            "options": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "label": {"type": "string"},
                        "value": {"type": "string"},
                        "description": {"type": "string"}
                    },
                    "required": ["label", "value"]
                }
            },
            "multi_select": {
                "type": "boolean",
                "description": "If true, user can select multiple options. Default false.",
                "default": false
            },
            "allow_context": {
                "type": "boolean",
                "description": "If true, show an optional text field for additional context. Default true.",
                "default": true
            }
        },
        "required": ["prompt", "options"]
    }
}
```

#### How it works

1. **Agent calls `present_options`** during its run (e.g., after analyzing a transcript and identifying possible actions)
2. **Tool handler** emits an SSE event (`options_presented`) with the prompt, options, and config
3. **Frontend** replaces the normal `MessageInput` with a `SelectorInput` component:
   - Shows the prompt text
   - Renders options as buttons (single-select) or checkboxes (multi-select)
   - Shows an optional textarea for "Additional context"
   - Has a "Submit" button
4. **User picks option(s)** and optionally adds context, clicks Submit
5. **Frontend** sends a normal message: `POST /threads/{id}/message` with a structured content like `"Selected: [option values]. Context: ..."`
6. **Agent receives** the selection as a normal user message on the next run and proceeds with the chosen action(s)
7. **`MessageInput` restores** to its normal textarea state after submission

#### SSE event

```json
{
    "type": "options_presented",
    "data": {
        "prompt": "Which tickets should I update?",
        "options": [
            {"label": "Add progress comments to VPPA-116", "value": "comment_vppa116"},
            {"label": "Flag blockers on VPPA-126", "value": "flag_vppa126"},
            {"label": "Update status on all", "value": "update_all"}
        ],
        "multi_select": true,
        "allow_context": true
    }
}
```

#### Frontend components

| Component | Purpose |
|-----------|---------|
| `SelectorInput.tsx` | Replaces `MessageInput` when options are active; buttons/checkboxes + context textarea + submit |
| `SelectorInput.css` | Styling for the selector UI |
| `useThreadStream.ts` | Handle `options_presented` SSE event → set active options state |
| `ThreadDetailPage.tsx` | Conditionally render `SelectorInput` vs `MessageInput` based on active options |

#### Backend changes

| File | Change |
|------|--------|
| `src/tools.py` | New `present_options` tool definition + handler |
| `src/tools.py` | Handler emits `options_presented` SSE, returns confirmation to agent |
| `src/agent_runloop.py` | No changes needed — tool already has thread in context |

#### Design principles

1. **The selector is non-blocking** — the user can dismiss it and type freely if they prefer
2. **The agent doesn't wait** — `present_options` returns immediately to the agent (it can continue generating text after calling the tool)
3. **Selection becomes a user message** — no special message type needed; the agent reads it as natural text on the next invocation
4. **Options can be presented alongside chat** — the agent's text response in chat explains the options, the selector provides the interaction

#### Open questions

- Should multi-select require at least one selection, or allow zero?
- Should the selector persist across page reloads (store in workflow state)?
- Should there be a "Skip" or "Dismiss" action that sends no selection?
- Should the tool call pause the agent's response (like approval) or let it continue?

---

## API endpoints — current state

### New this session

| Endpoint | Purpose |
|----------|---------|
| `POST /threads/{id}/advance` | Traverse an edge from current node (replaces old `/gate`) |
| `POST /threads/{id}/gate` | Legacy alias → redirects to `advance_workflow` |

### Modified this session

| Endpoint | Change |
|----------|--------|
| `POST /threads/{id}/skill/complete` | Now accepts `{approved: bool, feedback?: string}` body |
| `GET /threads/{id}/workflow` | Response rebuilt: `current_node`, `happy_path`, `traversal`, `edges`, `is_terminal` |
| `DELETE /threads/{id}/skill` | Uses `state.traversal` instead of old `stage_history` |

---

## File map (current state)

### Skill definitions

| File | Purpose |
|------|---------|
| `agent_skills/standup-summarizer/graph.yml` | 2-node graph: summarize → publish → done |
| `agent_skills/ticket-updater/graph.yml` | 1-node graph: update → done |
| `agent_skills/*/stages.yaml` | Legacy format (workflow-orchestrator still uses this) |

### Backend — core files

| File | Purpose |
|------|---------|
| `src/skills.py` | Graph engine: `SkillGraph`, `SkillLoader`, `WorkflowState`, `TraversalEntry`, `activate_skill`, `mark_node_complete`, `traverse_edge`, `complete_skill`, `build_skill_prompt` |
| `src/tools.py` | Static tools: `search_context`, `attach_context`, `update_workflow` (simplified: status="completed" only) |
| `src/thread.py` | `Thread`, `_drain_queue` (no post-run workflow logic — agent owns state via tool) |
| `src/agent_runloop.py` | LLM loop with `skill_loader` in tool context |
| `src/routes.py` | REST API: `/advance`, `/skill/complete`, `/workflow` with graph-aware response |
| `src/store.py` | SQLite: `skill_runs` with `feedback` column |

### Frontend — core files

| File | Purpose |
|------|---------|
| `web/src/api/types.ts` | `TraversalEntry`, `EdgeOption`, `WorkflowSSEState`, `WorkflowResponse`, `SkillRun` |
| `web/src/api/useThreadStream.ts` | SSE handlers for graph events: `node_completed`, `gate_reached`, `node_advanced`, `terminal_review` |
| `web/src/api/client.ts` | `submitGate` → `/advance`; `completeSkill({approved, feedback})` |
| `web/src/components/WorkflowTimeline.tsx` | Traversal timeline, edge buttons, terminal review with feedback |
| `web/src/components/WorkflowTimeline.css` | Status dots for `in_progress`/`in_review`, terminal review section, secondary buttons |
| `web/src/pages/ThreadDetailPage.tsx` | Wires `onEdgeSelect`, `onComplete(body)`, `edgeSubmitting` |

### Tests

| File | Tests |
|------|-------|
| `tests/test_skills.py` | 72 tests — graph model, traversal, state helpers, prompt builder |
| `tests/test_tools.py` | 29 tests — simplified update_workflow handler |
| `tests/test_slash_commands.py` | 16 tests — regex, activation, SSE events |
| `tests/test_drain_queue.py` | Updated for `skill_loader` param |
| `web/src/` | 119 UI tests across 13 files |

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
cd web && npx vitest run              # 119 UI tests
SKIP_COPILOT_API=1 python -m pytest tests/ -x -q --ignore=tests/integration  # 330 unit tests
```

---

## Key design decisions made this session

1. **Graph is the program** — `graph.yml` defines nodes (machine steps) and edges (user transitions). No more `stages.yaml` dicts with gates bolted onto machine stages.

2. **Single-authority state** — Only the agent marks nodes complete (via tool). Only the user traverses edges. No dual-path conflicts.

3. **Revision through chat** — When the user isn't satisfied, they chat with the agent while the graph stays on the current node. No "revise" pseudo-nodes.

4. **Terminal review on every skill** — User always confirms the result before the skill is marked done. Feedback persisted.

5. **`is_terminal` is state-dependent** — Only true when the final node is in `in_review` state, not based on topology alone.

6. **Cancel is structural** — Always available via button, not a graph edge.

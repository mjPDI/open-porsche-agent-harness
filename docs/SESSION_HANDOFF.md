# Session Handoff — 2026-06-18 (Slash Commands + SSE Workflow + Skill Runs)

**Parent session:** 2026-06-17 (Per-Message Context + Context Browser Complete)
**Status:** 136 UI tests, 316 backend unit tests passing, 0 TypeScript errors

---

## What was done this session

### 1. Slash command detection + typeahead (full stack)

| Layer | What changed |
|-------|-------------|
| **Frontend: SlashCommandMenu.tsx** | New typeahead dropdown: filters skills by name/description, keyboard nav (↑↓ Enter Esc), mouse select |
| **Frontend: MessageInput.tsx** | `findSlashToken()` detects `/` anywhere in message (at pos 0 or after whitespace), shows menu while no space follows; `skills` prop for typeahead data |
| **Frontend: MessageInput.css** | `.message-input-textarea-wrapper` for relative positioning of menu |
| **Backend: routes.py** | `_SLASH_RE` regex finds `/skill-name` tokens anywhere in message; validates against `skill_loader.get_skill()`; strips token and sends remaining text as user message |
| **Backend: routes.py** | `send_message` activates skill inline — no separate API call from UI |

### 2. SSE workflow events (full stack)

| Layer | What changed |
|-------|-------------|
| **Backend: skills.py** | `activate_skill()` emits `skill_activated` SSE with skill name, initial stage, happy-path stages |
| **Backend: skills.py** | `advance_stage()` emits `stage_advanced` or `skill_completed`/`skill_cancelled`; distinguishes cancel vs complete via gate label keywords |
| **Backend: thread.py** | `_drain_queue` emits `gate_reached` or `stage_completed` after agent run finishes |
| **Frontend: useThreadStream.ts** | Listens to 7 new SSE events: `skill_activated`, `stage_completed`, `gate_reached`, `stage_advanced`, `stage_updated`, `skill_completed`, `skill_cancelled` |
| **Frontend: types.ts** | `WorkflowSSEState`, `WorkflowPanelState`, `SkillRun`, `SkillRunStatus` types |

### 3. WorkflowTimeline component (replaces SkillActivator + WorkflowPanel)

| What | Details |
|------|---------|
| **Active workflow** | Vertical timeline with dots (✓ completed, ● running, ◌ at_gate, ○ pending), gate buttons inline, cancel button in header |
| **Completion** | When all stages completed, cancel button hidden, green "✓ Complete Skill" button shown |
| **Recent runs** | Collapsed accordions below active timeline; expand to see full stage history |
| **Cancelled runs** | Shown with reduced opacity + strikethrough on skill name |

### 4. `update_workflow` built-in tool

| What | Details |
|------|---------|
| **New tool in tools.py** | Agent can call `update_workflow({stage, status, summary, gate})` to update the timeline in real-time during its run |
| **Tool context** | `agent_runloop.py` now includes `thread` object in tool context dict |
| **Skill prompt** | `build_skill_prompt()` tells the agent about the tool and lists all stage names |

### 5. Skill run persistence

| Layer | What changed |
|-------|-------------|
| **Backend: store.py** | New `skill_runs` table with `id`, `thread_id`, `skill`, `status`, `stages` (JSON), `started_at`, `completed_at`, `cancelled_at` |
| **Backend: skills.py** | `activate_skill()` generates `run_id` (uuid4), creates `skill_runs` record; `WorkflowState` carries `run_id` |
| **Backend: routes.py** | `POST /threads/{id}/skill/complete` — user confirms completion; `GET /threads/{id}/skill-runs` — full history |
| **Backend: routes.py** | `deactivate_skill_on_thread` and `respond_to_gate` persist cancelled/completed runs |
| **Frontend: client.ts** | `completeSkill()`, `getSkillRuns()` API functions |
| **Frontend: hooks.ts** | `useCompleteSkill()`, `useSkillRuns()` hooks |

### 6. Bug fixes

| Bug | Fix |
|-----|-----|
| **Ephemeral prefix broke tool_use→tool_result ordering** | `agent_runloop.py` now only injects ephemeral prefix on step 0; finds last *user* message index instead of blindly inserting at -1 |
| **`_build_workflow_response` missed branch stages** | Now uses `stage_history` (actual execution path) as source of truth, appends remaining happy-path stages as pending |
| **`delete_thread` 404'd for persisted threads** | Now checks store if thread not in memory |
| **Gate matching too strict** | `advance_stage` now does case-insensitive substring matching (e.g. "cancel" matches "❌ Cancel") |

### 7. Polling eliminated

All `refetchInterval` polling removed from `useStatus`, `useThreads`, `useWorkflow`. Everything is SSE-driven or fetched once on mount.

### 8. Skill cancellation notifies the agent

Both cancel paths (Cancel button + gate cancel option) now:
- Persist the run as cancelled
- Emit `skill_cancelled` SSE
- Inject a `[SYSTEM]` message into conversation history
- Push a synthetic event so the agent acknowledges in chat

---

## What to do next: Skill Stage Ordering + Agent Overreach Fix

### Problem statement

The agent is using `update_workflow` to invent its own stages during execution. For single-shot skills (no `stages.yaml`), it creates stages like "Parse Input", "Fetch Open Tickets", etc. that aren't defined anywhere. For multi-stage skills, it calls `update_workflow` on every sub-step of its work, making the timeline show internal agent progress rather than the actual skill stages.

**Result:** The "Complete Skill" button appears too early (when the agent thinks all *its* steps are done, not when the user has confirmed the final skill stage), and the gate options stop rendering in the sidebar because the agent's `update_workflow` calls override the stage status.

### Root causes

1. **`update_workflow` is too permissive.** The agent can create arbitrary stages and mark them completed. There's no validation that the stage exists in `stages.yaml`.

2. **No concept of ordered skill steps.** The YAML defines stages as a dict (unordered). There's no indexed ordering, so you can't say "we're on step 3 of 5" or "the final step is step 5."

3. **Completion is based on all-stages-completed.** `isReadyForCompletion()` checks if every stage in the array has `status === "completed"`. But the agent can inflate the array with invented stages and mark them all completed.

4. **Single-shot skills have no stage structure.** Skills like `ticket-updater` (no `stages.yaml`) have workflow steps in prose only. The agent shouldn't be creating timeline stages for these.

### Proposed fix

#### Step 1: Parse stages.yaml into an ordered array

In `skills.py`, when loading a skill:

```python
@dataclass
class StageDefinition:
    index: int       # 0-based position in execution order
    name: str
    directive: str
    gate: list[dict]
    is_final: bool   # True if this is the last stage in the happy path

class SkillDefinition:
    ...
    ordered_stages: list[StageDefinition] | None  # None for single-shot
```

Use `derive_happy_path()` to determine order. Each stage gets an index. `is_final` is True for the last one.

#### Step 2: Restrict `update_workflow` to defined stages

The tool handler should:
- **Multi-stage skills:** Only accept `stage` values that exist in `stages.yaml`. Reject invented stages.
- **Single-shot skills:** Disable the tool entirely (don't offer it to the LLM) or only allow `status` and `summary` updates, not new stages.
- **Gate presentation:** The tool should NOT be used to present gates. Gates come from the backend's `_drain_queue` → `gate_reached` flow after the agent completes its run. Remove the `gate` parameter from the tool.

#### Step 3: Completion = user confirmed the final defined stage

The "Complete Skill" button should appear only when:
1. The skill has defined stages (multi-stage)
2. The current stage is the final stage in the ordered list
3. The final stage's status is `completed` or `at_gate` with no further stages

For single-shot skills (no stages.yaml), completion happens when the agent's run finishes and the user is satisfied.

#### Step 4: Gate rendering in sidebar vs chat

Gates should render as clickable buttons in the WorkflowTimeline sidebar panel. The agent's text output in chat can reference the gate ("Please choose an option above"), but the actual interaction happens in the sidebar. Currently the `gate_reached` SSE event drives this correctly — the fix is to ensure the agent doesn't override the gate state with `update_workflow` calls.

#### Step 5: Stage directive should NOT mention `update_workflow`

Remove the instruction in `build_skill_prompt()` that tells the agent to use `update_workflow`. The backend handles stage transitions automatically:
- `_drain_queue` detects gate/completion after each run
- `advance_stage` moves between stages on gate response
- The agent just follows its directive and stops when told to

### Files to modify

| File | Change |
|------|--------|
| `src/skills.py` | Add `StageDefinition` dataclass; populate `ordered_stages` in `SkillLoader._load_all`; add `get_final_stage()` helper |
| `src/skills.py` | `build_skill_prompt()` — remove `update_workflow` tool instructions from stage directive |
| `src/tools.py` | `update_workflow` handler — validate `stage` against skill's `ordered_stages`; reject for single-shot skills; remove `gate` parameter |
| `src/thread.py` | `_drain_queue` — use `ordered_stages` to determine if skill is truly complete after final stage |
| `web/src/components/WorkflowTimeline.tsx` | `isReadyForCompletion()` — check against the skill's defined final stage, not just "all green" |
| `web/src/api/types.ts` | Add `total_stages` and `is_final_stage` to `WorkflowSSEState` or workflow response |
| `web/src/api/useThreadStream.ts` | Handle the new ordering data in SSE events |

### Design principles for next session

1. **The YAML is the source of truth for stages.** The agent follows directives, the backend manages transitions. The agent should NOT create, rename, or reorder stages.

2. **Gates are backend-driven.** After the agent completes a run, `_drain_queue` checks if the current stage has a gate and emits `gate_reached`. The agent doesn't present gates via tool calls.

3. **Completion requires user confirmation of the final defined stage.** Not "all stages look green." The system knows which stage is final from the ordered array.

4. **Single-shot skills don't get a timeline.** Skills without `stages.yaml` run as a simple agent invocation. No sidebar timeline, no invented stages. The chat is the interface.

5. **`update_workflow` becomes optional and constrained.** It can update `summary` on the current stage for display purposes, but cannot change `stage` or `status`. Those are backend-controlled.

---

## API endpoints — current state

### New this session

| Endpoint | Purpose |
|----------|---------|
| `POST /threads/{id}/skill/complete` | User confirms skill completion; persists run, emits SSE |
| `GET /threads/{id}/skill-runs` | Full skill run history for a thread |

### Modified this session

| Endpoint | Change |
|----------|--------|
| `POST /threads/{id}/message` | Detects `/skill-name` anywhere in message via regex; validates against skill loader |
| `POST /threads/{id}/gate` | Handles `cancelled` return from `advance_stage`; persists cancelled run; notifies agent |
| `GET /threads/{id}/workflow` | Response includes `recent_runs` (last 4 completed/cancelled runs) |
| `DELETE /threads/{id}/skill` | Persists cancelled run; injects system message; triggers agent acknowledgement |
| `DELETE /threads/{id}` | Now checks persistent store if thread not in memory |

---

## File map (current state)

### Web UI — new/modified files this session

| File | Purpose |
|------|---------|
| `web/src/components/SlashCommandMenu.tsx` + `.css` | Typeahead dropdown for `/` commands |
| `web/src/components/WorkflowTimeline.tsx` + `.css` | SSE-driven timeline with stages, gates, complete button, accordion history |
| `web/src/components/MessageInput.tsx` + `.css` | Slash command detection with cursor-aware `findSlashToken()` |
| `web/src/api/useThreadStream.ts` | `WorkflowPanelState` with active + recentRuns; 7 SSE event handlers |
| `web/src/api/types.ts` | `WorkflowSSEState`, `WorkflowPanelState`, `SkillRun`, `SkillRunStatus`, `SkillCompletedResponse` |
| `web/src/api/client.ts` | `completeSkill()`, `getSkillRuns()` |
| `web/src/api/hooks.ts` | `useCompleteSkill()`, `useSkillRuns()`; all polling removed |
| `web/src/pages/ThreadDetailPage.tsx` | Wired to WorkflowTimeline + completeSkill; uses `workflowPanel` from SSE |

### Backend — modified files this session

| File | Purpose |
|------|---------|
| `src/routes.py` | Slash command regex; skill/complete endpoint; gate cancel handling; skill run persistence; delete thread fix |
| `src/skills.py` | `run_id` on WorkflowState; SSE emits in activate/advance; cancel vs complete detection; fuzzy gate matching; ordered stage list in prompt |
| `src/thread.py` | `_drain_queue` SSE emits for gate_reached/stage_completed |
| `src/tools.py` | `update_workflow` built-in tool; `_update_workflow_handler` |
| `src/agent_runloop.py` | Ephemeral prefix fix (step 0 only); thread in tool context |
| `src/store.py` | `skill_runs` table; CRUD methods |

### Tests — new this session

| File | Tests |
|------|-------|
| `tests/test_slash_commands.py` | 16 tests — regex matching, activation, route integration |
| `tests/test_tools.py` | 6 new tests — `update_workflow` handler (gate, advance, complete, errors) |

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
SKIP_COPILOT_API=1 python -m pytest tests/ -x -q --ignore=tests/integration  # 316 unit tests
```

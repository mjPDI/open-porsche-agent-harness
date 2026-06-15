# Session Handoff — 2026-06-11 (Web UI)

**Branch:** `feature/web-ui`  
**Parent branch:** `feature/workflow-stage-machine` (331 Python tests)  
**Status:** 95 UI tests passing, 96 Python unit tests passing, 0 TypeScript errors, 0 build warnings

---

## What was done this session

### 1. React web UI scaffolded under `/web`

Vite + React + TypeScript app served directly from the FastAPI harness at `/ui/`. No endpoint collisions — the UI is mounted last so API routes at `/threads`, `/skills`, `/status`, `/mcp`, `/hooks`, `/v1/chat` all work unchanged.

**Stack:** Vite 8, React 19, TypeScript 6, React Router 7, TanStack Query 5, react-markdown + remark-gfm, Porsche Design System (components-react v3.35.0 for the provider — most rendering uses plain HTML for jsdom testability).

**49 source files**, 12 test files, 95 test cases.

### 2. Pages built

| Page | Route | What it does |
|------|-------|-------------|
| Dashboard | `/ui/` | System status, uptime, model, thread count, MCP server health, Slack connectivity |
| Thread List | `/ui/threads` | Table of all threads, create/delete, navigate to detail |
| Thread Detail | `/ui/threads/:id` | Chat history + message input (left), sidebar with skill activator + workflow panel + MCP servers (right) |
| Skills Browser | `/ui/skills` | List all skills with parsed descriptions + keyword pills, expand for full rendered markdown instructions |
| MCP Inspector | `/ui/mcp` | Server list with connection status, expand for tool schemas |

### 3. Sidebar components on Thread Detail

| Component | What it does |
|-----------|-------------|
| **SkillActivator** | Dropdown to activate a skill on the thread, or shows active skill + cancel button |
| **WorkflowPanel** | Stage progress stepper with status badges, inline gate action panels |
| **GatePanel** | Gate prompt + option buttons + optional textarea for `requires_input` options |
| **ThreadServersPanel** | Checkbox list to attach/detach MCP servers to the thread |

### 4. Markdown rendering

Chat messages (assistant/system) and skill instructions render through `react-markdown` with GFM support (tables, task lists, strikethrough). Code blocks, blockquotes, tables, headings, lists all styled with dark mode support.

### 5. Backend fixes during UI integration

| Fix | File | Impact |
|-----|------|--------|
| Frontmatter stripped from skill instructions | `src/skill_routes.py` | `GET /skills/{name}` was returning raw YAML frontmatter as part of instructions — now returns clean markdown body only |
| Web UI static file serving | `src/web_routes.py` (new) | Serves `web/dist/` at `/ui/` with SPA fallback for client-side routing |
| `.gitignore` updated | `.gitignore` | Added `web/node_modules/` and `web/dist/` |

### 6. Bugs found and fixed during integration

| Bug | Impact |
|-----|--------|
| Frontend types didn't match API responses | `POST /threads` returns `{ thread_id }` not `{ id }` — UI was navigating to `/threads/undefined` |
| `GET /threads/{id}` has no `history` field | Messages come from separate `GET /threads/{id}/history` — UI now uses `useHistory()` hook |
| Thread list assumed `last_activity`, `active_skill` fields | These don't exist on the API — now derives skill from `metadata.skill`, uses `created_at` for time |
| PDS Web Components render in shadow DOM | `screen.getByText()` fails in jsdom — switched critical rendering to plain HTML elements for testability |

---

## API endpoints (complete, as consumed by UI)

### Thread lifecycle

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/threads` | `POST` | Create thread (body: `{ content, skill? }`) → `{ thread_id }` |
| `/threads` | `GET` | List threads → `{ threads: [ThreadInfo, ...] }` |
| `/threads/{id}` | `GET` | Thread metadata → `ThreadInfo` |
| `/threads/{id}` | `DELETE` | Delete thread → `{ thread_id }` |
| `/threads/{id}/message` | `POST` | Send message → `{ thread_id }` |
| `/threads/{id}/history` | `GET` | Message history → `ThreadMessage[]` |

### Workflow (skill stage machine)

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/threads/{id}/skill` | `POST` | Activate skill → `WorkflowResponse` |
| `/threads/{id}/skill` | `DELETE` | Cancel skill → `{ thread_id, cancelled }` |
| `/threads/{id}/workflow` | `GET` | Current state → `WorkflowResponse` |
| `/threads/{id}/gate` | `POST` | Submit gate response → `WorkflowResponse` |

### Thread MCP servers

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/threads/{id}/servers` | `GET` | List attached servers → `{ thread_id, servers: string[] }` |
| `/threads/{id}/servers` | `PUT` | Set attached servers → `{ thread_id, servers: string[] }` |

### Skills, MCP, Status

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/skills` | `GET` | List skills → `{ skills: [SkillSummary, ...] }` |
| `/skills/{name}` | `GET` | Skill detail (instructions, stages) |
| `/mcp/servers` | `GET` | List MCP servers with status |
| `/mcp/servers/{name}/tools` | `GET` | Tools for a server |
| `/status` | `GET` | System health |

---

## What to do next: Context Store

### Problem

Skills need structured context to be useful. Right now, activating `ticket-updater` sends the LLM the skill instructions + whatever chat history exists (usually just "Skill activated: ticket-updater"). There's no way to say "here's the transcript to work with" or "here are the tickets I care about."

### Design: Global context catalog with thread attachment (Option 2)

A **context item** is a typed, named chunk of content stored globally and referenceable by threads.

**Schema:**

```sql
CREATE TABLE context_items (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,        -- 'transcript', 'jira_ticket', 'confluence_page', 'text', 'skill_output'
    label TEXT NOT NULL,       -- human-readable: "Standup 2026-06-11", "VPPA-42"
    content TEXT NOT NULL,     -- the actual text
    source TEXT,               -- where it came from (file path, URL, 'manual')
    created_at TEXT NOT NULL
);

CREATE TABLE thread_context (
    thread_id TEXT NOT NULL REFERENCES threads(id),
    context_id TEXT NOT NULL REFERENCES context_items(id),
    attached_at TEXT NOT NULL,
    PRIMARY KEY (thread_id, context_id)
);
```

**API endpoints to build:**

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/context` | `GET` | List all context items (paginated, filterable by kind) |
| `/context` | `POST` | Create item (body: `{ kind, label, content, source? }`) |
| `/context/{id}` | `GET` | Read item |
| `/context/{id}` | `DELETE` | Delete item |
| `/threads/{id}/context` | `GET` | List context attached to a thread |
| `/threads/{id}/context` | `PUT` | Set context items for a thread (body: `{ context_ids: string[] }`) |

**Drain queue integration** (`src/thread.py` L199–220):

When `build_skill_prompt()` runs, also fetch attached context items for the thread and prepend them to the LLM call. Proposed injection point — after `system_prompt_override` is built, append a `## Attached Context` section with each item's label, kind, and content.

```python
# Pseudocode for the injection
if thread.context_ids:
    items = await store.get_context_items(thread.context_ids)
    context_block = "\n\n## Attached Context\n\n"
    for item in items:
        context_block += f"### {item.label} ({item.kind})\n\n{item.content}\n\n---\n\n"
    if pre_user_content:
        pre_user_content = context_block + pre_user_content
    else:
        pre_user_content = context_block
```

**Transcriber integration:**

When the OneDrive transcriber daemon finishes a transcript, it should `POST /context` to create a context item with `kind: "transcript"` before (or instead of) posting to `/hooks/transcriber`. This catalogs the transcript for reuse across any thread/skill.

### UI: Context Panel in thread detail sidebar

Add between SkillActivator and WorkflowPanel:

```
┌─────────────────────────┐
│ Activate Skill          │
│ [standup-summarizer ▾]  │
├─────────────────────────┤
│ Context (2 items)       │
│                         │
│ 📄 Standup 2026-06-11   │
│    transcript · 2.1 KB  │
│                         │
│ 🎫 VPPA-42              │
│    jira_ticket · 1.4 KB │
│                         │
│ [+ Add Context]         │
│   Paste text            │
│   Upload file           │
│   From catalog          │
├─────────────────────────┤
│ Workflow                │
│ ● summarize  ✓         │
│ ● publish    ◉ at_gate │
│ ○ done       pending   │
├─────────────────────────┤
│ MCP Servers             │
│ ☑ atlassian  ● 12 tools│
└─────────────────────────┘
```

**Frontend files to create:**

| File | Purpose |
|------|---------|
| `web/src/api/types.ts` | Add `ContextItem`, `ThreadContextResponse` types |
| `web/src/api/client.ts` | Add `getContextItems`, `createContextItem`, `deleteContextItem`, `getThreadContext`, `setThreadContext` |
| `web/src/api/hooks.ts` | Add `useContextItems`, `useCreateContext`, `useThreadContext`, `useSetThreadContext` |
| `web/src/components/ContextPanel.tsx` | Sidebar panel: list attached items, add/remove, "From catalog" picker |
| `web/src/components/ContextPanel.test.tsx` | Tests for the panel |
| `web/src/pages/ThreadDetailPage.tsx` | Wire ContextPanel into the sidebar |

### Implementation order

1. **SQLite schema** — `context_items` + `thread_context` tables in `src/store.py`
2. **API routes** — new `src/context_routes.py`, mount in `main.py`
3. **Drain queue injection** — `src/thread.py` prepends attached context to LLM calls
4. **Frontend** — types, client, hooks, ContextPanel component, wire into sidebar
5. **Tests** — Python unit + integration tests for store/routes/injection, UI component tests
6. **Transcriber hook** — update transcriber daemon to `POST /context` on completion

### Phase 2 (deferred)

- Context item search / full-text indexing
- Auto-attach context based on skill requirements (skill metadata declares what `kind` of context it needs)
- Context size management (truncation, summarization for large items)
- File upload endpoint (`POST /context/upload` with multipart)
- Skill output → context item pipeline (output of one skill auto-catalogs for the next)

---

## File map (current state)

### Web UI

| Area | Key files |
|------|-----------|
| **Vite config** | `web/vite.config.ts` (base `/ui/`, proxy `/api/*` → `:8000`) |
| **Entry** | `web/src/main.tsx` (PDS provider + QueryClient + BrowserRouter) |
| **API layer** | `web/src/api/types.ts`, `client.ts`, `hooks.ts` |
| **Pages** | `web/src/pages/DashboardPage.tsx`, `ThreadListPage.tsx`, `ThreadDetailPage.tsx`, `SkillsPage.tsx`, `MCPPage.tsx` |
| **Components** | `web/src/components/Sidebar.tsx`, `ChatHistory.tsx`, `MessageInput.tsx`, `WorkflowPanel.tsx`, `GatePanel.tsx`, `StatusBadge.tsx`, `ThreadServersPanel.tsx`, `SkillActivator.tsx`, `Markdown.tsx` |
| **Test infra** | `web/src/test/setup.ts`, `test-utils.tsx`, `mocks.ts` |
| **Tests (12 files)** | `web/src/api/client.test.ts`, `App.test.tsx`, `StatusBadge.test.tsx`, `ChatHistory.test.tsx`, `WorkflowPanel.test.tsx`, `GatePanel.test.tsx`, `MessageInput.test.tsx`, `ThreadServersPanel.test.tsx`, `SkillActivator.test.tsx`, `DashboardPage.test.tsx`, `ThreadListPage.test.tsx`, `SkillsPage.test.tsx` |

### Backend (changed this session)

| Area | Key files |
|------|-----------|
| **Web UI serving** | `src/web_routes.py` (new — serves SPA at `/ui/`) |
| **Skill routes** | `src/skill_routes.py` (frontmatter stripping fix) |
| **FastAPI app** | `src/main.py` (added `mount_web_ui` import + call) |
| **MCP thread routes** | `src/mcp_routes.py` (GET/PUT `/threads/{id}/servers` — already existed) |

### Backend (unchanged, reference)

| Area | Key files |
|------|-----------|
| **Stage machine** | `src/skills.py` |
| **Workflow routes** | `src/routes.py` (L425–619) |
| **Drain queue** | `src/thread.py` (L138–260) — **context injection goes here** |
| **Agent runloop** | `src/agent_runloop.py` |
| **SQLite store** | `src/store.py` — **new tables go here** |
| **Stage configs** | `.agents/skills/*/stages.yaml` |

---

## Running the project

```bash
# Dev mode (hot reload UI + API proxy)
cd web && npm run dev          # UI at http://localhost:5173/ui/
# In another terminal:
uv run uvicorn src.main:app    # API at http://localhost:8000

# Production mode (UI built + served from FastAPI)
cd web && npm run build        # builds to web/dist/
uv run uvicorn src.main:app    # UI at http://localhost:8000/ui/

# Tests
cd web && npx vitest run       # 95 UI tests
SKIP_COPILOT_API=1 python -m pytest tests/ -x -q  # 331+ Python tests
```

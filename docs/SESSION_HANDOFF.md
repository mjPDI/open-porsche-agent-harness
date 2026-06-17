# Session Handoff — 2026-06-16 (Context Store v2 Backend Complete)

**Branch:** `feature/context-store`  
**Parent branch:** `feature/web-ui` (109 UI tests, 350+ Python tests)  
**Status:** 423 tests passing (279 unit + 144 integration), 0 TypeScript errors, 0 build warnings

---

## What was done this session

### 1. Context Store v2 — backend (Steps 1–7 complete)

**Commit:** `919d9da` — `feat: context store v2 — groups, FTS5 search, kind enum, built-in tools`

All backend work for Context Store v2 is done:

| Step | What | Files |
|------|------|-------|
| 1 | Context groups schema + CRUD | `src/store.py` — `context_groups` table, `group_id` FK on `context_items`, 5 store methods, `_UNSET` sentinel, `_migrate()` for existing DBs |
| 2 | Kind enum enforcement | `src/store.py` — `VALID_CONTEXT_KINDS` set, `src/context_routes.py` — `Literal` on `CreateContextBody.kind` |
| 3 | FTS5 virtual table + sync | `src/store.py` — FTS5 table, inline sync on create/update/delete, `rebuild_fts_index()`, `search_context_items()`. `src/main.py` — `_fts_sync_loop` daemon (configurable via `storage.fts_rebuild_interval`, default 300s, env `FTS_REBUILD_INTERVAL`) |
| 4 | Group API routes | `src/context_routes.py` — 5 endpoints on `/context/groups` |
| 5 | Search endpoint | `src/context_routes.py` — `GET /context/search?q=&kind=&group_id=&after=&before=&limit=` |
| 6 | Update item endpoint | `src/context_routes.py` — `PUT /context/{item_id}` (label + group_id) |
| 7 | Built-in tools | `src/tools.py` — `search_context` + `attach_context` with `needs_context=True`, `src/agent_runloop.py` — `context` dict plumbing, `src/thread.py` — `store=store` threaded to `run_event()` |

### 2. Integration test fix

Updated all integration tests to use `/harness-api-v1` prefix (was broken since `02fe02d`):
- `tests/integration/conftest.py` — `base_url` includes prefix
- `tests/integration/test_api_contract.py` — stale `test_root` → `test_status`, `/v1/*` uses absolute URL
- `tests/integration/test_persistence.py` — `/v1/*` uses absolute URL
- `tests/integration/test_restart.py` — inline clients updated + `/v1/*` absolute
- `tests/integration/test_threads.py` — stale `test_root` → `test_status`

---

## What to do next: Frontend (Steps 8–10)

### Overview

Build the Context Browser page, update the sidebar ContextPanel for groups, and add navigation.

### Implementation order

```
8.  Context Browser page              → web/src/pages/ContextPage.tsx + CSS
9.  Sidebar ContextPanel updates      → web/src/components/ContextPanel.tsx
10. Nav update                         → web/src/components/Sidebar.tsx, web/src/App.tsx
11. Tests for all UI changes           → web/src/pages/ContextPage.test.tsx, etc.
```

---

## Step 8: Context Browser page

### Route: `/context`

### Layout: Two-panel

**Left panel (280px):**
- Search bar at top — filters across group names, item labels, and content (FTS5)
- Group list sorted by most recently updated (newest item `created_at`). Uncategorized always last.
- Each group shows name + item count badge
- Selected group is highlighted
- `[+ New Group]` button at bottom — inline form: name (required) + description (optional)

**Right panel (flex):**
- Header: group name (editable inline), description (editable, optional), `[+ Add Item]`, `[Edit]`, `[Delete]` actions
- Item list sorted newest-first within group
- Each item row: kind icon + label (bold), kind + formatted size + relative date
- Click item to expand inline (accordion) — shows full content as rendered markdown
- Expanded item has `[Move to ▾]` dropdown + `[Delete]` button
- Only one item expanded at a time

**States:**
- Empty (no groups): centered prompt — "Create your first group to organize context for your workflows." + `[+ Create Group]` button
- No group selected: "Select a group to view its context items."
- Group selected: full detail view
- Search active: flat results in right panel with group names as subtitles, groups filtered in left panel

**Uncategorized virtual group:**
- Always exists when ungrouped items exist. Not shown if empty.
- Cannot be renamed or deleted
- Receives orphaned items when a group is deleted

### Kind enum in UI

The `[+ Add Item]` form uses a dropdown locked to:

| Value | Display |
|-------|---------|
| `transcript` | Transcript |
| `jira_ticket` | Jira Ticket |
| `confluence_page` | Confluence Page |
| `text` | Text |
| `skill_output` | Skill Output |

### Files to create

| File | Purpose |
|------|---------|
| `web/src/pages/ContextPage.tsx` | Two-panel layout, group list, group detail |
| `web/src/pages/ContextPage.css` | Styling |
| `web/src/pages/ContextPage.test.tsx` | Tests |

### Files to update

| File | Change |
|------|--------|
| `web/src/api/types.ts` | Add `ContextGroupSummary`, `ContextGroupDetail`, `SearchResult`, `SearchResponse` |
| `web/src/api/client.ts` | Add group CRUD + search API functions |
| `web/src/api/hooks.ts` | Add group + search React Query hooks |
| `web/src/test/mocks.ts` | Add mock factories for groups + search |
| `web/src/App.tsx` | Add `/context` route |
| `web/src/components/Sidebar.tsx` | Add "Context" nav item between "Threads" and "Skills" |

---

## Step 9: Sidebar ContextPanel updates

Update `web/src/components/ContextPanel.tsx`:

- Attached items visually grouped under their group name (light subheading)
- Items without a group show under "Uncategorized"
- `[×]` remove button stays per-item (detaches from thread, doesn't delete)
- "From catalog" picker shows items grouped by group
- "Paste text" form gets an optional group picker dropdown (defaults to Uncategorized)
- No group management from the sidebar

---

## Step 10: Nav update

In `web/src/components/Sidebar.tsx`, add to `navItems` between "Threads" and "Skills":
```ts
{ to: '/context', label: 'Context', icon: 'list' as const },
```

In `web/src/App.tsx`, add route:
```tsx
<Route path="/context" element={<ContextPage />} />
```

---

## API endpoints — complete

### Context catalog

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/harness-api-v1/context` | `GET` | List all items (filterable by kind, group_id) |
| `/harness-api-v1/context` | `POST` | Create item |
| `/harness-api-v1/context/{id}` | `GET` | Read item |
| `/harness-api-v1/context/{id}` | `PUT` | Update item (label, group) |
| `/harness-api-v1/context/{id}` | `DELETE` | Delete item |
| `/harness-api-v1/context/search` | `GET` | FTS5 search with structured filters |
| `/harness-api-v1/context/groups` | `GET` | List groups |
| `/harness-api-v1/context/groups` | `POST` | Create group |
| `/harness-api-v1/context/groups/{id}` | `GET` | Group detail with items |
| `/harness-api-v1/context/groups/{id}` | `PUT` | Update group |
| `/harness-api-v1/context/groups/{id}` | `DELETE` | Delete group |

### Thread context (unchanged)

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/harness-api-v1/threads/{id}/context` | `GET` | List context attached to thread |
| `/harness-api-v1/threads/{id}/context` | `PUT` | Set context for thread |

### Thread lifecycle (unchanged)

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/harness-api-v1/threads` | `POST` | Create thread |
| `/harness-api-v1/threads` | `GET` | List threads |
| `/harness-api-v1/threads/{id}` | `GET` | Thread detail |
| `/harness-api-v1/threads/{id}` | `DELETE` | Delete thread |
| `/harness-api-v1/threads/{id}/message` | `POST` | Send message |
| `/harness-api-v1/threads/{id}/history` | `GET` | Message history |

### Workflow (unchanged)

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/harness-api-v1/threads/{id}/skill` | `POST` | Activate skill |
| `/harness-api-v1/threads/{id}/skill` | `DELETE` | Cancel skill |
| `/harness-api-v1/threads/{id}/workflow` | `GET` | Workflow state |
| `/harness-api-v1/threads/{id}/gate` | `POST` | Submit gate response |

### Other (unchanged)

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/harness-api-v1/skills` | `GET` | List skills |
| `/harness-api-v1/skills/{name}` | `GET` | Skill detail |
| `/harness-api-v1/mcp/servers` | `GET` | MCP server list |
| `/harness-api-v1/mcp/servers/{name}/tools` | `GET` | Server tools |
| `/harness-api-v1/status` | `GET` | System health |
| `/harness-api-v1/threads/{id}/servers` | `GET` | Thread MCP servers |
| `/harness-api-v1/threads/{id}/servers` | `PUT` | Set thread MCP servers |
| `/v1/chat/completions` | `POST` | OpenAI-compat (root level) |

---

## Frontend patterns (for context)

### API layer pattern

```ts
// types.ts — TypeScript interfaces matching Pydantic models
export interface ContextGroupSummary { ... }

// client.ts — thin fetch wrappers using apiBase()
export async function getContextGroups(): Promise<GroupListResponse> {
  return request<GroupListResponse>("/context/groups");
}

// hooks.ts — React Query hooks using the client functions
export function useContextGroups() {
  return useQuery({ queryKey: ["context-groups"], queryFn: api.getContextGroups });
}
```

### Component patterns

- **Porsche Design System (PDS):** `PHeading`, `PDivider`, `PIcon`, `PButton`, etc. from `@porsche-design-system/components-react`
- **Router:** `react-router-dom` with `NavLink` for sidebar, `useParams` in detail pages
- **State:** React Query for server state, local `useState` for UI state
- **Tests:** vitest + `@testing-library/react`, MSW not used — tests mock at the hook/fetch level

### Sidebar nav

```ts
const navItems = [
  { to: '/', label: 'Dashboard', icon: 'home' as const },
  { to: '/threads', label: 'Threads', icon: 'chat' as const },
  // INSERT HERE: { to: '/context', label: 'Context', icon: 'list' as const },
  { to: '/skills', label: 'Skills', icon: 'configurate' as const },
  { to: '/mcp', label: 'MCP Inspector', icon: 'wrench' as const },
];
```

---

## File map (current state)

### Web UI

| Area | Key files |
|------|-----------|
| **Vite config** | `web/vite.config.ts` (base `/`, proxy `/harness-api-v1` → `:8000`) |
| **Entry** | `web/src/main.tsx` (PDS provider + QueryClient + BrowserRouter at `/`) |
| **API layer** | `web/src/api/types.ts`, `client.ts`, `hooks.ts` |
| **Pages** | `web/src/pages/DashboardPage.tsx`, `ThreadListPage.tsx`, `ThreadDetailPage.tsx`, `SkillsPage.tsx`, `MCPPage.tsx` |
| **Components** | `web/src/components/Sidebar.tsx`, `ChatHistory.tsx`, `MessageInput.tsx`, `WorkflowPanel.tsx`, `GatePanel.tsx`, `StatusBadge.tsx`, `ThreadServersPanel.tsx`, `SkillActivator.tsx`, `ContextPanel.tsx`, `Markdown.tsx` |
| **Test infra** | `web/src/test/setup.ts`, `test-utils.tsx` (providers at `/`), `mocks.ts` |
| **Tests (13 files)** | `client.test.ts`, `App.test.tsx`, `StatusBadge.test.tsx`, `ChatHistory.test.tsx`, `WorkflowPanel.test.tsx`, `GatePanel.test.tsx`, `MessageInput.test.tsx`, `ThreadServersPanel.test.tsx`, `SkillActivator.test.tsx`, `DashboardPage.test.tsx`, `ThreadListPage.test.tsx`, `SkillsPage.test.tsx`, `ContextPanel.test.tsx` |

### Backend

| Area | Key files |
|------|-----------|
| **FastAPI app** | `src/main.py` (routers under `/harness-api-v1`, SPA at `/`, FTS sync daemon) |
| **Web UI serving** | `src/web_routes.py` (SPA at `/`, guards API paths) |
| **SQLite store** | `src/store.py` (threads, messages, context_items, context_groups, thread_context, FTS5) |
| **Context routes** | `src/context_routes.py` (CRUD + groups + search + thread attachment) |
| **Thread routes** | `src/routes.py` (threads, workflow, gates, skills) |
| **Skill routes** | `src/skill_routes.py` (skill discovery) |
| **MCP routes** | `src/mcp_routes.py` (server + tool listing) |
| **Status routes** | `src/status_routes.py` |
| **Agent runloop** | `src/agent_runloop.py` (date injection, tool execution, context plumbing) |
| **Tools** | `src/tools.py` (search_context, attach_context, needs_context flag) |
| **Drain queue** | `src/thread.py` (context injection into pre_user_content, store→run_event) |
| **Stage machine** | `src/skills.py` |
| **Prompts** | `src/prompts.py` (system prompts by event type) |
| **Config** | `src/config.py` (StorageConfig.fts_rebuild_interval) |

---

## Running the project

```bash
# One-command dev startup (builds UI + starts harness)
./dev.sh

# Or manually:
cd web && npm run build
uv run uvicorn src.main:app --reload --reload-dir src

# UI at http://localhost:8000/
# API at http://localhost:8000/harness-api-v1/

# Tests
cd web && npx vitest run              # 109 UI tests
SKIP_COPILOT_API=1 python -m pytest tests/ -x -q  # 423 tests (279 unit + 144 integration)
```

---

## Phase 3 (deferred)

- Context item search / full-text indexing with **LLM semantic reranking** (FTS5 pre-filters, LLM reranks top candidates)
- Context size management (truncation, summarization for large items)
- File upload endpoint (`POST /context/upload` with multipart)
- Skill output → context item pipeline (output of one skill auto-catalogs as `skill_output` for downstream skills)
- Transcriber daemon integration (separate repo — would `POST /harness-api-v1/context` on transcript completion)

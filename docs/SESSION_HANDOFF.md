# Session Handoff — 2026-06-15 (Context Store)

**Branch:** `feature/context-store`  
**Parent branch:** `feature/web-ui` (109 UI tests, 350+ Python tests)  
**Status:** 109 UI tests passing, 51 targeted Python tests verified, 0 TypeScript errors, 0 build warnings

---

## What was done this session

### 1. Context Store — flat item system (built on `feature/web-ui`)

Global context items with thread attachment, already committed to the parent branch:

- `context_items` + `thread_context` SQLite tables in `src/store.py`
- `/context` CRUD + `/threads/{id}/context` GET/PUT routes in `src/context_routes.py`
- `ContextPanel` sidebar component with paste form + catalog picker
- Drain queue injects attached context into `pre_user_content` for LLM calls
- 14 UI tests for ContextPanel, 19 Python tests for context store

### 2. API prefix migration

**Commit:** `02fe02d` — `refactor: move API to /harness-api-v1, serve UI at root /`

- All API routers mount under `/harness-api-v1` prefix
- OpenAI-compat `/v1/*` stays at root level for client compatibility
- Web UI serves from `/` instead of `/ui/`
- SPA fallback guards against API path interception
- Frontend `apiBase()` always prefixes `/harness-api-v1`
- Vite `base` changed to `/`, `BrowserRouter` basename removed
- Added `./dev.sh` — builds web UI and starts uvicorn with `--reload`

### 3. Current date injection

**Commit:** `c957f2f` — `feat: inject current UTC date into every system prompt`

Prepends `Current date: YYYY-MM-DD (UTC)` to all system prompts in `run_event()`. Enables the agent to resolve relative dates ("today", "this week") into ISO date filters for `search_context`.

---

## What to do next: Context Store v2

### Overview

Evolve the flat context item list into a **grouped, searchable catalog** with a dedicated browser page and built-in agent tools. Three workstreams:

1. **Backend** — context groups, FTS5 search, kind enum, search endpoint, built-in tools
2. **Frontend** — Context Browser page, sidebar updates
3. **Tests** — Python + UI tests for all new functionality

### Implementation order

```
1. Context groups schema + store methods          → src/store.py
2. Kind enum enforcement                          → src/store.py, src/context_routes.py
3. FTS5 virtual table + sync daemon               → src/store.py, src/main.py
4. Group API routes                               → src/context_routes.py
5. Search endpoint (GET /context/search)          → src/context_routes.py
6. Update item endpoint (PUT /context/{id})       → src/context_routes.py
7. Built-in tools (search_context, attach_context)→ src/tools.py, src/agent_runloop.py
8. Context Browser page                           → web/src/pages/ContextPage.tsx
9. Sidebar ContextPanel updates for groups        → web/src/components/ContextPanel.tsx
10. Nav update (add Context link)                 → web/src/components/Sidebar.tsx, App.tsx
11. Tests for all of the above
```

---

## Step 1: Context groups — schema + store

Add a `context_groups` table and a `group_id` FK on `context_items`.

**Schema additions** (add to `_SCHEMA` in `src/store.py`):

```sql
CREATE TABLE IF NOT EXISTS context_groups (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- Add group_id column to context_items (nullable — ungrouped = Uncategorized)
-- NOTE: SQLite doesn't support ALTER TABLE ADD COLUMN with FK constraints.
-- Use CREATE TABLE IF NOT EXISTS with the new column for fresh installs.
-- For migration from existing schema, the column will need to be added separately.
```

Since we're pre-release, the simplest approach is to **redefine the `context_items` table** in `_SCHEMA` with the `group_id` column:

```sql
CREATE TABLE IF NOT EXISTS context_items (
    id TEXT PRIMARY KEY,
    group_id TEXT REFERENCES context_groups(id) ON DELETE SET NULL,
    kind TEXT NOT NULL,
    label TEXT NOT NULL,
    content TEXT NOT NULL,
    source TEXT,
    created_at TEXT NOT NULL
);
```

**New store methods:**

```python
# --- Context groups ---

async def create_context_group(self, group_id, name, description=None) -> dict
async def get_context_group(self, group_id) -> dict | None
async def list_context_groups(self) -> list[dict]
    # Returns groups sorted by updated_at DESC
    # Each group includes item_count
    # "Uncategorized" is a virtual group (items with group_id IS NULL)
async def update_context_group(self, group_id, name=None, description=None) -> dict | None
async def delete_context_group(self, group_id) -> bool
    # Sets group_id = NULL on orphaned items (moves to Uncategorized)
```

**Updated store methods:**

```python
async def create_context_item(self, ..., group_id=None) -> dict
    # Add group_id parameter
async def update_context_item(self, item_id, label=None, group_id=...) -> dict | None
    # New method — update label and/or move to a different group
    # Use a sentinel value to distinguish "not provided" from "set to None"
async def list_context_items(self, kind=None, group_id=None) -> list[dict]
    # Add group_id filter, include group_id and group_name in results
```

---

## Step 2: Kind enum enforcement

**Enforced kinds** (5 values):

| Value | Description |
|-------|-------------|
| `transcript` | Meeting transcripts |
| `jira_ticket` | Jira ticket content |
| `confluence_page` | Confluence page content |
| `text` | Free-form text / notes |
| `skill_output` | Output from a previous skill run |

**Where to enforce:**

- `src/store.py` — define `VALID_CONTEXT_KINDS` as a `set`. Validate in `create_context_item()`, raise `ValueError` for invalid kinds.
- `src/context_routes.py` — use `Literal["transcript", "jira_ticket", "confluence_page", "text", "skill_output"]` in `CreateContextBody.kind` for Pydantic validation.
- `web/src/components/ContextPanel.tsx` — already has `KIND_OPTIONS` list; keep in sync.

---

## Step 3: FTS5 virtual table + sync daemon

**FTS5 table** (add to `_SCHEMA`):

```sql
CREATE VIRTUAL TABLE IF NOT EXISTS context_items_fts USING fts5(
    label,
    content,
    kind,
    content='context_items',
    content_rowid='rowid'
);
```

**Note:** SQLite FTS5 external content tables require explicit sync. Two mechanisms:

1. **Inline sync** — `create_context_item()` and `delete_context_item()` also insert/delete from the FTS table. Keeps results immediately consistent.
2. **Background rebuild** — safety net coroutine that runs `INSERT INTO context_items_fts(context_items_fts) VALUES('rebuild')` every 30 seconds.

**New store methods:**

```python
async def rebuild_fts_index(self) -> None
    """Full FTS5 rebuild from the content table."""

async def search_context_items(
    self,
    query: str | None = None,
    kind: str | None = None,
    group_id: str | None = None,
    created_after: str | None = None,
    created_before: str | None = None,
    limit: int = 10,
) -> tuple[list[dict], int]:
    """Search context items with FTS5 + structured filters.
    
    Returns (results, total_count).
    Each result includes: id, kind, label, group_id, group_name,
    content_length, snippet (first 200 chars), created_at.
    """
```

**Background daemon** (add to `src/main.py` lifespan):

```python
async def _fts_sync_loop(store, interval=30):
    while True:
        await asyncio.sleep(interval)
        try:
            await store.rebuild_fts_index()
        except Exception:
            logger.warning("fts_rebuild_failed", exc_info=True)

# In lifespan, after store.init():
fts_task = asyncio.create_task(_fts_sync_loop(store))
# In shutdown:
fts_task.cancel()
```

---

## Step 4: Group API routes

Add to `src/context_routes.py`:

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/harness-api-v1/context/groups` | `GET` | List groups with item counts, sorted by updated_at DESC |
| `/harness-api-v1/context/groups` | `POST` | Create group (body: `{ name, description? }`) |
| `/harness-api-v1/context/groups/{id}` | `GET` | Group detail with full item list |
| `/harness-api-v1/context/groups/{id}` | `PUT` | Update group name/description |
| `/harness-api-v1/context/groups/{id}` | `DELETE` | Delete group (items become ungrouped) |

**Response models:**

```python
class ContextGroupSummary(BaseModel):
    id: str
    name: str
    description: str | None
    item_count: int
    created_at: str
    updated_at: str

class ContextGroupDetail(BaseModel):
    id: str
    name: str
    description: str | None
    items: list[ContextItemSummary]
    created_at: str
    updated_at: str
```

---

## Step 5: Search endpoint

```
GET /harness-api-v1/context/search?q=&kind=&group_id=&after=&before=&limit=
```

**Response:**

```python
class SearchResult(BaseModel):
    id: str
    kind: str
    label: str
    group_name: str | None
    content_length: int
    snippet: str  # first 200 chars of content
    created_at: str

class SearchResponse(BaseModel):
    results: list[SearchResult]
    total: int
```

Calls `store.search_context_items()` under the hood.

---

## Step 6: Update item endpoint

```
PUT /harness-api-v1/context/{item_id}
```

**Body:**

```python
class UpdateContextBody(BaseModel):
    label: str | None = None
    group_id: str | None = None  # move to group, or null for Uncategorized
```

Used by the Context Browser to rename items and move them between groups.

---

## Step 7: Built-in tools — search_context + attach_context

### Tool definitions

Register in `STATIC_TOOLS` in `src/tools.py`.

**`search_context`:**

```python
ToolDefinition(
    name="search_context",
    description="Search the context catalog for relevant items. Use structured filters (kind, group, date range) for reliable results. Use the query parameter for keyword search across labels and content. Returns summaries with snippets — use attach_context to attach relevant items to the current thread.",
    parameters={
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Full-text search query across item labels and content."},
            "kind": {"type": "string", "enum": ["transcript", "jira_ticket", "confluence_page", "text", "skill_output"], "description": "Filter by item kind."},
            "group": {"type": "string", "description": "Filter by group name (exact match)."},
            "created_after": {"type": "string", "description": "ISO 8601 date. Only return items created on or after this date."},
            "created_before": {"type": "string", "description": "ISO 8601 date. Only return items created before this date."},
            "limit": {"type": "integer", "description": "Maximum results. Default 10.", "default": 10},
        },
    },
    handler=_search_context_handler,
)
```

**`attach_context`:**

```python
ToolDefinition(
    name="attach_context",
    description="Attach context items to the current thread. Attached items are included in the LLM prompt for subsequent messages. Use search_context first to find relevant item IDs.",
    parameters={
        "type": "object",
        "properties": {
            "context_ids": {"type": "array", "items": {"type": "string"}, "description": "List of context item IDs to attach."},
            "replace": {"type": "boolean", "description": "If true, replaces all existing attachments. If false (default), adds to existing.", "default": False},
        },
        "required": ["context_ids"],
    },
    handler=_attach_context_handler,
)
```

### ⚠️ Design gap: tool handler context

**Problem:** `execute_system_tool_call()` calls `tool_def.handler(**args)` where `args` are only the LLM-provided parameters. The handlers for `search_context` and `attach_context` need access to `store` (for DB queries) and `thread.id` (for attach).

**Current call chain:**
```
run_event()
  → _execute_tool_call(tool_call, mcp_registry)
    → execute_system_tool_call(tool_call)
      → tool_def.handler(**args)  ← only LLM args, no store/thread
```

**Recommended solution:** Add an optional `context` dict to `execute_system_tool_call` and `_execute_tool_call`:

```python
async def _execute_tool_call(
    tool_call: Any,
    mcp_registry: Any = None,
    context: dict[str, Any] | None = None,  # NEW
) -> dict[str, Any]:
    ...
    return await execute_system_tool_call(tool_call, context=context)

async def execute_system_tool_call(
    tool_call: Any,
    context: dict[str, Any] | None = None,  # NEW
) -> dict[str, Any]:
    ...
    # Inject context into handler kwargs for tools that need it
    if context:
        args["_context"] = context
    result = tool_def.handler(**args)
```

In `run_event()`, build the context dict:

```python
tool_context = {"store": store, "thread_id": thread.id} if store else None
tool_results = await asyncio.gather(
    *[_execute_tool_call(tc, mcp_registry, context=tool_context)
      for tc in assistant_msg.tool_calls]
)
```

**Note:** `run_event()` currently doesn't receive `store`. It will need a new `store` parameter, threaded from `_drain_queue` which already has it.

The tool handlers then extract what they need:

```python
async def _search_context_handler(*, _context=None, query=None, kind=None, ...):
    store = _context["store"]
    results, total = await store.search_context_items(query=query, kind=kind, ...)
    return json.dumps({"results": results, "total": total})

async def _attach_context_handler(*, _context=None, context_ids, replace=False):
    store = _context["store"]
    thread_id = _context["thread_id"]
    if not replace:
        existing = await store.get_thread_context(thread_id)
        existing_ids = [item["id"] for item in existing]
        context_ids = list(set(existing_ids + context_ids))
    attached = await store.set_thread_context(thread_id, context_ids)
    return json.dumps({"thread_id": thread_id, "attached": attached, "total_attached": len(attached)})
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

**Files to create:**

| File | Purpose |
|------|---------|
| `web/src/pages/ContextPage.tsx` | Two-panel layout, group list, group detail |
| `web/src/pages/ContextPage.css` | Styling |
| `web/src/pages/ContextPage.test.tsx` | Tests |
| `web/src/api/types.ts` | Add `ContextGroupSummary`, `ContextGroupDetail`, `SearchResult` types |
| `web/src/api/client.ts` | Add group CRUD + search API functions |
| `web/src/api/hooks.ts` | Add group + search React Query hooks |
| `web/src/test/mocks.ts` | Add mock factories for groups |

**Files to update:**

| File | Change |
|------|--------|
| `web/src/App.tsx` | Add `/context` route |
| `web/src/components/Sidebar.tsx` | Add "Context" nav item between "Threads" and "Skills" |

### Kind enum in UI

The `[+ Add Item]` form uses a dropdown locked to:

| Value | Display |
|-------|---------|
| `transcript` | Transcript |
| `jira_ticket` | Jira Ticket |
| `confluence_page` | Confluence Page |
| `text` | Text |
| `skill_output` | Skill Output |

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

## API endpoints — complete after this work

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

### Thread lifecycle (unchanged, now under prefix)

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/harness-api-v1/threads` | `POST` | Create thread |
| `/harness-api-v1/threads` | `GET` | List threads |
| `/harness-api-v1/threads/{id}` | `GET` | Thread detail |
| `/harness-api-v1/threads/{id}` | `DELETE` | Delete thread |
| `/harness-api-v1/threads/{id}/message` | `POST` | Send message |
| `/harness-api-v1/threads/{id}/history` | `GET` | Message history |

### Workflow (unchanged, now under prefix)

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/harness-api-v1/threads/{id}/skill` | `POST` | Activate skill |
| `/harness-api-v1/threads/{id}/skill` | `DELETE` | Cancel skill |
| `/harness-api-v1/threads/{id}/workflow` | `GET` | Workflow state |
| `/harness-api-v1/threads/{id}/gate` | `POST` | Submit gate response |

### Other (unchanged, now under prefix)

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
| **FastAPI app** | `src/main.py` (routers under `/harness-api-v1`, SPA at `/`) |
| **Web UI serving** | `src/web_routes.py` (SPA at `/`, guards API paths) |
| **SQLite store** | `src/store.py` (threads, messages, context_items, thread_context) |
| **Context routes** | `src/context_routes.py` (CRUD + thread attachment) |
| **Thread routes** | `src/routes.py` (threads, workflow, gates, skills) |
| **Skill routes** | `src/skill_routes.py` (skill discovery) |
| **MCP routes** | `src/mcp_routes.py` (server + tool listing) |
| **Status routes** | `src/status_routes.py` |
| **Agent runloop** | `src/agent_runloop.py` (date injection, tool execution) |
| **Tools** | `src/tools.py` (static tool registry — search_context/attach_context go here) |
| **Drain queue** | `src/thread.py` (context injection into pre_user_content) |
| **Stage machine** | `src/skills.py` |
| **Prompts** | `src/prompts.py` (system prompts by event type) |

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
SKIP_COPILOT_API=1 python -m pytest tests/ -x -q  # 350+ Python tests
```

---

## Phase 3 (deferred)

- Context item search / full-text indexing with **LLM semantic reranking** (FTS5 pre-filters, LLM reranks top candidates)
- Context size management (truncation, summarization for large items)
- File upload endpoint (`POST /context/upload` with multipart)
- Skill output → context item pipeline (output of one skill auto-catalogs as `skill_output` for downstream skills)
- Transcriber daemon integration (separate repo — would `POST /harness-api-v1/context` on transcript completion)

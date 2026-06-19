# Open Porsche — Architecture

**Last updated:** 2026-06-18

---

## System Overview

Open Porsche is a two-component system: a **transcriber daemon** that watches for meeting recordings and produces transcripts, and an **agent harness** that receives those transcripts, reasons about them using LLM-powered skills, and takes action through external tools (Jira, Confluence, Slack).

```mermaid
graph TD
    subgraph Transcriber Daemon
        OD[OneDrive Watcher]:::accent0
        WH[Whisper Transcriber]:::accent1
        TR[Transcript .txt files]:::accent2
    end

    subgraph Agent Harness
        API[FastAPI Server]:::accent3
        TM[ThreadManager]:::accent4
        RL[Agent Runloop]:::accent5
        LLM[LiteLLM / Copilot API]:::accent6
        ST[SQLite Store]:::accent7
        SK[Skill Graph Engine]:::accent0
    end

    subgraph Communication Channels
        SL[Slack Socket Mode]:::accent1
        OAPI[OpenAI-Compatible API]:::accent2
        HTTP[REST API + Web UI]:::accent3
    end

    subgraph External Tools via MCP
        JIRA[Jira]:::accent4
        CONF[Confluence]:::accent5
        GH[GitHub / GitLab]:::accent6
    end

    OD -->|watches folder| WH
    WH -->|writes| TR
    TR -->|POST /hooks/transcriber| API

    SL --> TM
    OAPI --> TM
    HTTP --> TM

    API --> TM
    TM --> RL
    RL --> LLM
    RL --> SK
    TM --> ST

    RL -->|MCP calls| JIRA
    RL -->|MCP calls| CONF
    RL -->|MCP calls| GH
```

---

## Component Breakdown

### 1. OneDrive Transcriber (separate repo)

A macOS daemon that runs independently from the harness.

```mermaid
flowchart LR
    A[OneDrive Folder]:::accent0 -->|watchdog| B[File Watcher]:::accent1
    B -->|brctl download| C[Downloader]:::accent2
    C -->|whisper| D[Transcriber]:::accent3
    D --> E[.txt / .json / .srt]:::accent4
    E -->|HTTP POST| F[Agent Harness]:::accent5
```

| Component | File | Purpose |
|-----------|------|---------|
| Watcher | `src/onedrive_transcriber/watcher.py` | Monitors OneDrive folder for new recordings |
| Downloader | `src/onedrive_transcriber/downloader.py` | Triggers cloud-to-local download via `brctl` |
| Transcriber | `src/onedrive_transcriber/transcriber.py` | Runs Whisper (local, no API key) with optional speaker diarization |
| CLI | `src/onedrive_transcriber/cli.py` | Entry point: `uv run onedrive-transcriber watch` |
| Config | `src/onedrive_transcriber/config.py` | YAML + env var config (watch path, model, output formats) |

**Output:** Transcript files in `transcriptions/` directory. When a transcription completes, the daemon POSTs to the agent harness webhook.

---

### 2. Agent Harness (this repo)

The core platform. A persistent FastAPI service that manages conversation threads, routes events through an LLM invocation loop, and bridges to communication channels and external tools.

```mermaid
flowchart TD
    subgraph Ingress
        W[Webhooks /hooks/source]:::accent0
        S[Slack Socket Mode]:::accent1
        O[OpenAI API /v1/chat]:::accent2
        R[REST /threads + Web UI]:::accent3
    end

    subgraph Core
        TM[ThreadManager]:::accent4
        T[Thread + drain queue]:::accent5
        RL[run_event loop]:::accent6
    end

    subgraph LLM Layer
        LP[LiteLLM]:::accent7
        CP[copilot-api proxy]:::accent0
    end

    subgraph Persistence
        DB[(SQLite WAL)]:::accent1
        MS[MessageStore]:::accent2
    end

    subgraph Tools
        ST[Static Tools]:::accent3
        MCP[MCP Registry]:::accent4
        AT[Atlassian MCP]:::accent5
    end

    subgraph Skill Engine
        SG[Skill Graph]:::accent6
        WF[Workflow State]:::accent7
        SSE[SSE Events]:::accent0
    end

    W --> TM
    S --> TM
    O --> TM
    R --> TM

    TM --> T
    T -->|sequential drain| RL
    RL --> LP
    LP --> CP

    T --> MS
    MS --> DB

    RL --> ST
    RL --> MCP
    MCP --> AT

    RL --> SG
    SG --> WF
    WF --> SSE
```

#### Core Components

| Component | File | Purpose |
|-----------|------|---------|
| **FastAPI App** | `src/main.py` | Lifespan manager, boots all dependencies, mounts routers |
| **Thread Manager** | `src/thread.py` | Thread lifecycle, routing, creation, restoration from SQLite |
| **Agent Runloop** | `src/agent_runloop.py` | LLM invocation loop with soft/hard limits (20/25 steps), approval gates |
| **Event System** | `src/events.py` | 5 event types: MESSAGE, CRON_RESULT, ERROR, SYSTEM_ALERT, APPROVAL |
| **Routes** | `src/routes.py` | REST CRUD for threads, workflow endpoints, webhook ingress |
| **OpenAI Compat** | `src/openai_compat.py` | `/v1/chat/completions` bridge for chat UIs (Open WebUI, etc.) |
| **MCP Registry** | `src/mcp_registry.py` | Manages MCP server connections, tool discovery, call routing |
| **SQLite Store** | `src/store.py` | Append-only message log, thread persistence, skill runs, context catalog, WAL mode |
| **Config** | `src/config.py` | YAML + env var overrides, validated via Pydantic |
| **Prompts** | `src/prompts.py` | System prompts per event type |
| **Slack Adapter** | `src/communication_channels/slack_adapter.py` | Socket Mode inbound, WebClient outbound |

---

### 3. Skill Graph System

Skills are declarative instruction sets with explicit graph definitions. The harness interprets the graph, the agent executes machine nodes, and the user makes decisions at edge transitions.

```mermaid
flowchart TD
    subgraph Skill Definition
        MD[SKILL.md - instructions]:::accent0
        GY[graph.yml - nodes + edges]:::accent1
    end

    subgraph Graph Engine
        SL[SkillLoader]:::accent2
        SG[SkillGraph model]:::accent3
        HP[Happy Path computation]:::accent4
    end

    subgraph Workflow Runtime
        WS[WorkflowState]:::accent5
        TE[Traversal entries]:::accent6
        MN[mark_node_complete]:::accent7
        TV[traverse_edge]:::accent0
    end

    subgraph UI
        TL[WorkflowTimeline]:::accent1
        TR2[Terminal Review]:::accent2
        SSE[SSE Events]:::accent3
    end

    MD --> SL
    GY --> SL
    SL --> SG
    SG --> HP

    SG --> WS
    WS --> TE
    MN --> WS
    TV --> WS

    WS --> SSE
    SSE --> TL
    SSE --> TR2
```

#### The Graph Model

The graph is the program. The harness is the interpreter. The agent is a worker. The user is the decision-maker.

```mermaid
flowchart TD
    subgraph graph.yml
        N1[Node: machine step]:::accent0
        N2[Node: machine step]:::accent1
        E1[Edge: labeled transition]:::accent2
        DONE((done)):::accent3
    end

    subgraph Execution
        IP[in_progress - agent working]:::accent4
        IR[in_review - user deciding]:::accent5
        C[completed - edge traversed]:::accent6
    end

    N1 -->|agent marks complete| IP
    IP -->|system presents edges| IR
    IR -->|user picks edge| E1
    E1 -->|graph advances| N2
    N2 -->|agent marks complete| IP
    IR -->|user chats for revision| IP
    E1 -->|to done| DONE
    DONE -->|terminal review| C
```

#### Lifecycle of a Skill Run

```mermaid
sequenceDiagram
    participant U as User
    participant H as Harness
    participant A as Agent
    participant UI as Timeline UI

    U->>H: /standup-summarizer
    H->>H: Load graph.yml, create SkillRun
    H->>UI: skill_activated SSE
    H->>A: Inject node directive
    A->>A: Execute summarize work
    A->>H: update_workflow(status=completed)
    H->>UI: node_completed + gate_reached SSE
    UI->>U: Show edge options
    U->>H: Pick edge: Approve
    H->>H: traverse_edge -> publish node
    H->>UI: node_advanced SSE
    H->>A: Inject publish directive
    A->>A: Execute publish work
    A->>H: update_workflow(status=completed)
    H->>UI: terminal_review SSE
    UI->>U: Show completion gate
    U->>H: Yes, looks good
    H->>H: complete_skill(approved=true)
    H->>UI: skill_completed SSE
```

#### Node Statuses

| Status | Meaning | Visual |
|--------|---------|--------|
| `pending` | Not yet reached in traversal | ○ hollow dot |
| `in_progress` | Agent is actively working | ● spinner |
| `in_review` | Agent done, user deciding | ◌ gate options visible |
| `completed` | User approved, edge traversed | ✓ checkmark |

#### Graph YAML Structure

```yaml
# graph.yml — defines the skill as a directed graph
initial: summarize

nodes:
  summarize:
    directive: |
      Do the work described here...
      Call update_workflow(status="completed") when done.

  publish:
    directive: |
      Do the next step...
      Call update_workflow(status="completed") when done.

edges:
  - from: summarize
    to: publish
    label: "Approve — publish to Confluence"

  - from: publish
    to: done
```

- **Nodes** = machine steps (agent executes the directive)
- **Edges** = labeled transitions (user picks after agent completes)
- **`done`** = terminal sentinel (triggers completion review)
- **Revision** = user chats with agent while staying on current node (no graph movement)
- **Cancel** = persistent UI button (not a graph edge), always available

#### Skills Inventory

| Skill | Graph | Purpose |
|-------|-------|---------|
| **standup-summarizer** | ✅ 2 nodes | Summarize transcript → publish to Confluence |
| **ticket-updater** | ✅ 1 node | Update Jira tickets from user instructions |
| **workflow-orchestrator** | 📋 stages.yaml | Full pipeline: transcript → summary → tickets → briefs → ADR |
| **confluence-transcript-publisher** | — | Match transcript against Jira tickets |
| **ticket-context-bundler** | — | Assemble work brief for a ticket |
| **guidelines-resolver** | — | Fetch team guidelines from Confluence |
| **adr-checker** | — | Check if ADR needed |
| **adr-drafter** | — | Draft new ADR |
| **jira-user-story-template-creator** | — | Create Jira stories from template |
| **template-resolver** | — | Find ticket templates |
| **confluence-sync** | — | Sync labeled Confluence pages to local markdown |

#### Skill File Structure

```
agent_skills/
├── standup-summarizer/
│   ├── SKILL.md          # Full instructions, guardrails
│   ├── graph.yml         # Node/edge graph definition
│   └── stages.yaml       # Legacy (being migrated)
├── ticket-updater/
│   ├── SKILL.md
│   └── graph.yml
├── workflow-orchestrator/
│   ├── SKILL.md
│   └── stages.yaml       # Complex multi-stage (migration planned)
└── ... (11 skills total)
```

---

## Event Flow

```mermaid
sequenceDiagram
    participant T as Transcriber
    participant H as Harness API
    participant TM as ThreadManager
    participant Q as Thread Queue
    participant RL as Runloop
    participant LLM as LLM
    participant MCP as MCP Tools

    T->>H: POST /hooks/transcriber (transcript payload)
    H->>TM: push_event(CronResultEvent)
    TM->>Q: enqueue event
    Q->>RL: drain_queue picks up event
    RL->>LLM: messages + system prompt + tools
    LLM-->>RL: tool_call (search Jira)
    RL->>MCP: call_tool("atlassian__searchJiraIssues", ...)
    MCP-->>RL: results
    RL->>LLM: messages + tool result
    LLM-->>RL: text response (summary + proposals)
    RL->>TM: RunResult(COMPLETED)
    TM->>H: response via Slack/API
```

---

## Web UI Architecture

The harness includes a React-based web UI served from the same FastAPI process.

```mermaid
flowchart TD
    subgraph Web UI - React + Vite
        TP[ThreadDetailPage]:::accent0
        CH[ChatHistory]:::accent1
        MI[MessageInput + SlashCommands]:::accent2
        WT[WorkflowTimeline]:::accent3
        CT[ContextBrowser]:::accent4
    end

    subgraph API Layer
        HC[client.ts - fetch wrapper]:::accent5
        HK[hooks.ts - React Query]:::accent6
        SS[useThreadStream - SSE]:::accent7
    end

    subgraph SSE Events
        SA[skill_activated]:::accent0
        NC[node_completed]:::accent1
        GR[gate_reached]:::accent2
        NA[node_advanced]:::accent3
        TR2[terminal_review]:::accent4
        SC[skill_completed]:::accent5
    end

    TP --> CH
    TP --> MI
    TP --> WT
    TP --> CT

    CH --> SS
    WT --> SS
    MI --> HC

    SS --> SA
    SS --> NC
    SS --> GR
    SS --> NA
    SS --> TR2
    SS --> SC
```

### Key UI Patterns

- **SSE-driven** — All workflow state updates arrive via Server-Sent Events. No polling.
- **Slash commands** — Type `/skill-name` in the message input to activate a skill with typeahead.
- **Workflow Timeline** — Sidebar component showing the traversal trace with edge options at review checkpoints.
- **Terminal Review** — Completion gate: "Did this complete with the results you wanted?" Yes / No + feedback.
- **Context Browser** — Per-message context attachment from the context catalog.

---

## Inaugural Use Case: Meeting → Jira Tickets

This is the primary integration path between the two repos:

```mermaid
flowchart TD
    A[Teams Meeting Recorded]:::accent0 --> B[OneDrive syncs .mp4]:::accent1
    B --> C[Transcriber watches folder]:::accent2
    C --> D[Whisper transcribes locally]:::accent3
    D --> E[Transcript .txt written]:::accent4
    E --> F[POST to harness /hooks/transcriber]:::accent5
    F --> G[Skill router classifies intent]:::accent6

    G --> H{Standup or Full Meeting?}:::accent7

    H -->|Standup| I[standup-summarizer]:::accent0
    I --> J[Summary posted to Slack]:::accent1
    J --> K[ticket-updater for blockers]:::accent2

    H -->|Full Meeting| L[workflow-orchestrator]:::accent3
    L --> M[Node 1: Summarize + Review]:::accent4
    M --> N[Node 2: Publish to Confluence]:::accent5
    N --> O[Node 3: Match to Jira Tickets]:::accent6
    O --> P[Node 4: Assemble Work Briefs]:::accent7
    P --> Q[Node 5: ADR Check]:::accent0
    Q --> R[Terminal Review]:::accent1
    R --> S[Done]:::accent2
```

---

## Communication Channels

```mermaid
flowchart LR
    subgraph Inbound
        S1[Slack message]:::accent0
        S2[Webhook POST]:::accent1
        S3[REST API call]:::accent2
        S4[OpenAI chat UI]:::accent3
        S5[Web UI]:::accent4
    end

    subgraph Channel Adapter
        SA[SlackAdapter]:::accent5
        HA[HTTP routes]:::accent6
        OA[OpenAI compat]:::accent7
    end

    subgraph ThreadManager
        TM[Thread Registry]:::accent0
    end

    S1 --> SA --> TM
    S2 --> HA --> TM
    S3 --> HA --> TM
    S4 --> OA --> TM
    S5 --> HA --> TM
```

Each thread is **channel-locked** — stamped with its origin channel type (`SLACK`, `HTTP_API`, `OPENAI_COMPAT`) to prevent cross-channel confusion.

---

## MCP Tool Integration

```mermaid
flowchart TD
    RL[Agent Runloop]:::accent0 --> TC{Tool Call?}:::accent1

    TC -->|name has __| MCP[MCP Registry]:::accent2
    TC -->|update_workflow| WF[Workflow Handler]:::accent3
    TC -->|search/attach_context| CTX[Context Handler]:::accent4
    TC -->|plain name| ST[Static Tools]:::accent5

    MCP --> PARSE[Parse server__tool]:::accent6
    PARSE --> CALL[call_tool on server]:::accent7
    CALL --> AT[Atlassian MCP]:::accent0
    CALL --> GH[GitHub MCP]:::accent1
    CALL --> OTHER[... other MCP]:::accent2

    AT --> JIRA[Jira API]:::accent3
    AT --> CONF[Confluence API]:::accent4
```

### Static Tools (built-in)

| Tool | Purpose |
|------|---------|
| `search_context` | Search the context catalog (FTS5) |
| `attach_context` | Attach context items to current thread |
| `update_workflow` | Signal node completion (status="completed" only) |

---

## Persistence Layer

```mermaid
erDiagram
    THREADS {
        text id PK
        text channel_type
        text channel_ref
        text state
        text metadata
    }
    MESSAGES {
        integer id PK
        text thread_id FK
        text role
        text content
        text timestamp
    }
    SKILL_RUNS {
        text id PK
        text thread_id FK
        text skill
        text status
        text stages
        text started_at
        text completed_at
        text feedback
    }
    CONTEXT_ITEMS {
        text id PK
        text label
        text kind
        text content
        text group_id FK
    }
    THREADS ||--o{ MESSAGES : contains
    THREADS ||--o{ SKILL_RUNS : has
```

- **SQLite** with WAL mode for concurrent reads
- **Append-only** message log
- **Thread restoration** on restart — `ThreadManager.restore_threads()` rebuilds from SQLite
- **Skill run history** — persists traversal, status, feedback for completed/cancelled runs
- **Context catalog** — FTS5-indexed items with groups, attached per-thread

---

## Approval Flow

```mermaid
stateDiagram-v2
    [*] --> Processing
    Processing --> Completed: text response
    Processing --> AwaitingApproval: tool needs approval
    AwaitingApproval --> Processing: approved
    AwaitingApproval --> Completed: rejected
    Processing --> Interrupted: hard limit hit
    Processing --> Error: exception
```

Three approval levels per tool:
- `none` — auto-execute
- `notify` — execute and inform user
- `require` — pause and wait for explicit approval

---

## Current State

| Area | Status | Notes |
|------|--------|-------|
| Core agent loop | ✅ Built | Thread management, event system, runloop |
| SQLite persistence | ✅ Built | Threads, messages, skill runs, context catalog |
| Slack adapter | ✅ Built | Socket Mode, bidirectional thread mapping |
| OpenAI-compatible API | ✅ Built | `/v1/chat/completions` stateless + opt-in threaded mode |
| Webhook ingress | ✅ Built | `POST /hooks/{source}` |
| MCP Registry | ✅ Built | Dynamic tool discovery, call routing |
| Atlassian MCP | ✅ Configured | Jira + Confluence via `mcp-atlassian` |
| Skills (11 total) | ✅ Loaded | 2 with graph.yml, rest legacy stages.yaml or single-shot |
| Copilot API proxy | ✅ Built | Node.js subprocess, model auto-selection |
| Skill graph engine | ✅ Built | `graph.yml` parsing, `SkillGraph`, `mark_node_complete`, `traverse_edge` |
| Workflow API | ✅ Built | GET /workflow, POST /advance, POST /skill/complete, DELETE /skill |
| SSE events | ✅ Built | 7 workflow events, streaming assistant deltas, tool status |
| Web UI | ✅ Built | React + Vite, ChatHistory, WorkflowTimeline, SlashCommands, ContextBrowser |
| Slash commands | ✅ Built | `/skill-name` detection + typeahead in message input |
| Context catalog | ✅ Built | FTS5 search, groups, per-message attachment, agent tools |
| Per-message context | ✅ Built | Context items attached to messages, injected ephemerally |
| Terminal review | ✅ Built | Yes/No + feedback on skill completion |
| 449 tests | ✅ Passing | 330 backend + 119 UI, 0 TypeScript errors |
| Graph migration | 🚧 In progress | 2/11 skills migrated to graph.yml |
| Implicit skill routing | 🚧 Phase 2 | Classify chat messages → auto-activate skills |
| Transcriber → harness hook | 🚧 Not started | Transcriber needs to POST to harness on completion |

---

## Deployment Topology (On-Prem)

```mermaid
graph TD
    subgraph Laptop with VPN
        subgraph Always Running
            TR[OneDrive Transcriber Daemon]:::accent0
            HA[Agent Harness FastAPI :8000]:::accent1
            CP[copilot-api proxy :4141]:::accent2
        end

        subgraph On Demand
            MCP1[Atlassian MCP stdio]:::accent3
        end

        subgraph Storage
            DB[(SQLite harness.db)]:::accent4
            LOGS[Structured logs]:::accent5
        end
    end

    subgraph Cloud Services
        SLACK[Slack API]:::accent6
        JIRA[Jira Cloud]:::accent7
        CONFLUENCE[Confluence Cloud]:::accent0
        OD[OneDrive]:::accent1
    end

    TR --> OD
    TR -->|webhook| HA
    HA --> CP
    HA --> MCP1
    MCP1 --> JIRA
    MCP1 --> CONFLUENCE
    HA --> SLACK
    HA --> DB
    HA --> LOGS
```

---

## Key Design Decisions

1. **Skills are graph-based, not code** — Portable YAML graphs + Markdown instructions, not Python modules. The graph defines the program; the harness interprets it; the agent is a worker at each node.

2. **The harness is the interpreter** — The graph is the program. The agent executes directives at machine nodes. The user makes decisions at edges. The timeline is the execution trace.

3. **Single-authority workflow state** — Only the agent can mark a node complete (via `update_workflow` tool). Only the user can traverse edges. The backend never auto-advances or auto-completes. This eliminates the dual-authority bugs of the previous model.

4. **MCP for all external tools** — No custom adapter classes. Every integration is an MCP server, making tools pluggable without code changes.

5. **Channel-locked threads** — Threads are stamped with their origin channel. Prevents a Slack conversation from accidentally being continued via the REST API.

6. **Two-tier invocation limits** — Soft limit (20 steps) nudges the agent to wrap up; hard limit (25 steps) is an unconditional kill switch. Prevents runaway loops.

7. **SSE-driven UI** — All workflow state changes propagate via Server-Sent Events. No polling. The frontend is always in sync with backend state.

8. **Terminal review on every skill** — Skills don't just auto-complete. The user always confirms the result, with an option to leave feedback that's persisted for review.

9. **Revision through chat, not graph edges** — When the user isn't satisfied, they chat with the agent while the graph stays put. No special "revise" nodes polluting the graph structure.

10. **Transcriber is a separate tool** — Runs independently, communicates via webhook. Keeps the harness focused on orchestration, not media processing.

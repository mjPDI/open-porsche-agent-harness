# Open Porsche — Architecture

**Last updated:** 2026-06-11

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
        SK[Skill Router]:::accent0
    end

    subgraph Communication Channels
        SL[Slack Socket Mode]:::accent1
        OAPI[OpenAI-Compatible API]:::accent2
        HTTP[REST API /threads]:::accent3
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
        R[REST /threads]:::accent3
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
```

#### Core Components

| Component | File | Purpose |
|-----------|------|---------|
| **FastAPI App** | `src/main.py` | Lifespan manager, boots all dependencies, mounts routers |
| **Thread Manager** | `src/thread.py` | Thread lifecycle, routing, creation, restoration from SQLite |
| **Agent Runloop** | `src/agent_runloop.py` | LLM invocation loop with soft/hard limits (20/25 steps), approval gates |
| **Event System** | `src/events.py` | 5 event types: MESSAGE, CRON_RESULT, ERROR, SYSTEM_ALERT, APPROVAL |
| **Routes** | `src/routes.py` | REST CRUD for threads + webhook ingress |
| **OpenAI Compat** | `src/openai_compat.py` | `/v1/chat/completions` bridge for chat UIs (Open WebUI, etc.) |
| **MCP Registry** | `src/mcp_registry.py` | Manages MCP server connections, tool discovery, call routing |
| **SQLite Store** | `src/store.py` | Append-only message log, thread persistence, WAL mode |
| **Config** | `src/config.py` | YAML + env var overrides, validated via Pydantic |
| **Prompts** | `src/prompts.py` | System prompts per event type |
| **Slack Adapter** | `src/communication_channels/slack_adapter.py` | Socket Mode inbound, WebClient outbound |

---

### 3. Skill System

Skills are declarative instruction sets (Markdown files) that define domain-specific agent behaviors. They are **not code** — they are structured prompts that the agent follows when handling specific types of work.

```mermaid
flowchart TD
    MSG[Incoming Message]:::accent0 --> ROUTE{Skill Router}:::accent1
    ROUTE -->|standup detected| SS[standup-summarizer]:::accent2
    ROUTE -->|ticket update| TU[ticket-updater]:::accent3
    ROUTE -->|full meeting| WO[workflow-orchestrator]:::accent4
    ROUTE -->|general question| QA[general-qa]:::accent5

    WO --> SS2[standup-summarizer]:::accent2
    WO --> CTP[confluence-transcript-publisher]:::accent6
    WO --> TCB[ticket-context-bundler]:::accent7
    WO --> GR[guidelines-resolver]:::accent0
    WO --> AC[adr-checker]:::accent1
    WO --> AD[adr-drafter]:::accent2
```

#### Skills Inventory

| Skill | Purpose | Triggers |
|-------|---------|----------|
| **workflow-orchestrator** | Full end-to-end pipeline: transcript → summary → Jira updates → work briefs | "process transcript", "run workflow" |
| **standup-summarizer** | Summarize standup transcript, publish to Confluence | "summarize standup", "publish standup" |
| **confluence-transcript-publisher** | Match transcript against Jira tickets, propose description updates | Orchestrator stage 3 |
| **ticket-updater** | Update Jira tickets from standup progress/blockers (no ticket ID required) | "blocked on X", "finished Y", "in progress" |
| **ticket-context-bundler** | Assemble full work brief for a ticket (Jira + Confluence + transcript) | Orchestrator stage 4, "start working on VPPA-123" |
| **guidelines-resolver** | Fetch applicable team guidelines from Confluence page tree | Before any work begins |
| **adr-checker** | Check if existing ADRs govern a decision, flag if new ADR needed | API changes, new services, tech selection |
| **adr-drafter** | Draft new ADR or amend existing, publish to Confluence after approval | When adr-checker flags "new ADR required" |
| **jira-user-story-template-creator** | Create Jira stories using PMT Confluence template | "create a story for X" |
| **template-resolver** | Find and retrieve ticket templates from Confluence | "find template for X" |
| **confluence-sync** | Sync labeled Confluence pages to local markdown | "sync confluence", "update docs" |

#### Skill File Structure

```
.agents/skills/
├── workflow-orchestrator/
│   ├── SKILL.md          # Full instructions, gates, guardrails
│   └── stages.yaml       # Stage definitions with gates and transitions
├── standup-summarizer/
│   ├── SKILL.md
│   └── stages.yaml
├── ticket-updater/
│   └── SKILL.md
├── adr-checker/
│   └── SKILL.md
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
    L --> M[Gate 1: Review Summary]:::accent4
    M --> N[Publish to Confluence]:::accent5
    N --> O[Match to Jira Tickets]:::accent6
    O --> P[Gate 2: Approve Updates]:::accent7
    P --> Q[Assemble Work Briefs]:::accent0
    Q --> R[Gate 3: Review Brief]:::accent1
    R --> S[ADR Check]:::accent2
    S --> T[Gate 4: ADR Gate if needed]:::accent3
    T --> U[Ready for Work]:::accent4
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
    end

    subgraph Channel Adapter
        SA[SlackAdapter]:::accent4
        HA[HTTP routes]:::accent5
        OA[OpenAI compat]:::accent6
    end

    subgraph ThreadManager
        TM[Thread Registry]:::accent7
    end

    S1 --> SA --> TM
    S2 --> HA --> TM
    S3 --> HA --> TM
    S4 --> OA --> TM
```

Each thread is **channel-locked** — stamped with its origin channel type (`SLACK`, `HTTP_API`, `OPENAI_COMPAT`) to prevent cross-channel confusion.

---

## MCP Tool Integration

```mermaid
flowchart TD
    RL[Agent Runloop]:::accent0 --> TC{Tool Call?}:::accent1

    TC -->|name has __| MCP[MCP Registry]:::accent2
    TC -->|plain name| ST[Static Tools]:::accent3

    MCP --> PARSE[Parse server__tool]:::accent4
    PARSE --> CALL[call_tool on server]:::accent5
    CALL --> AT[Atlassian MCP]:::accent6
    CALL --> GH[GitHub MCP]:::accent7
    CALL --> OTHER[... other MCP]:::accent0

    AT --> JIRA[Jira API]:::accent1
    AT --> CONF[Confluence API]:::accent2
```

Tool names use `server__tool` convention (double underscore). The runloop parses this to route to the correct MCP server.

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
    THREADS ||--o{ MESSAGES : contains
```

- **SQLite** with WAL mode for concurrent reads
- **Append-only** message log
- **Thread restoration** on restart — `ThreadManager.restore_threads()` rebuilds from SQLite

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

## Current State vs. Plan

| Area | Status | Notes |
|------|--------|-------|
| Core agent loop | ✅ Built | Thread management, event system, runloop |
| SQLite persistence | ✅ Built | Threads + messages, WAL mode, restoration |
| Slack adapter | ✅ Built | Socket Mode, bidirectional thread mapping |
| OpenAI-compatible API | ✅ Built | `/v1/chat/completions` stateless + opt-in threaded mode |
| Webhook ingress | ✅ Built | `POST /hooks/{source}` |
| MCP Registry | ✅ Built | Dynamic tool discovery, call routing |
| Atlassian MCP | ✅ Configured | Jira + Confluence via `mcp-atlassian` |
| Skills (11 total) | ✅ Imported | From onedrive-transcriber repo |
| Copilot API proxy | ✅ Built | Node.js subprocess, model auto-selection |
| Workflow stage machine | ✅ Built | `src/skills.py` — SkillLoader, stage state, advance_stage, build_skill_prompt |
| Workflow API | ✅ Built | GET /workflow, POST /gate, POST/DELETE /skill |
| Skill-aware drain queue | ✅ Built | `_drain_queue` injects skill prompts, updates stage status |
| 331 tests | ✅ Passing | Unit + integration + E2E, 0 warnings |
| Streaming responses | ⏳ Deferred | `stream` field accepted but not implemented; tackle after UI |
| Implicit skill routing | 🚧 Phase 2 | Classify chat messages → auto-activate skills |
| WebSocket push | 🚧 Phase 2 | Real-time stage updates (currently polling) |
| Web UI | 🚧 Next | React + Vite + Tailwind under `/web` |
| Transcriber → harness hook | 🚧 Not started | Transcriber needs to POST to harness on completion |
| Context window management | 🚧 Not started | 3-layer system planned |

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

1. **Skills are declarative, not code** — Portable Markdown instructions, not Python modules. Same skills work across different harness implementations (on-prem, server, Zed agent).

2. **MCP for all external tools** — No custom adapter classes. Every integration is an MCP server, making tools pluggable without code changes.

3. **Channel-locked threads** — Threads are stamped with their origin channel. Prevents a Slack conversation from accidentally being continued via the REST API.

4. **Two-tier invocation limits** — Soft limit (20 steps) nudges the agent to wrap up; hard limit (25 steps) is an unconditional kill switch. Prevents runaway loops.

5. **Approval as a first-class event type** — Not bolted on. Approval is an event type in the same system as messages, errors, and alerts.

6. **Transcriber is a separate tool** — Runs independently, communicates via webhook. Keeps the harness focused on orchestration, not media processing.

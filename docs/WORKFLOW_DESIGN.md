# Workflow Stage Machine — Design Document

**Date:** 2026-06-10

---

## User Journey

A workflow's lifecycle from the user's perspective — trigger through completion.

```mermaid
journey
    title User Journey: Meeting Transcript to Work Brief
    section Trigger
      Transcriber finishes: 3: System
      Webhook hits harness: 3: System
      Thread created: 3: System
    section Summarize
      Agent produces summary: 4: Agent
      User reviews summary: 5: User
      User approves or edits: 5: User
    section Publish
      Agent pushes to Confluence: 4: Agent
      User sees confirmation: 5: User
    section Match Tickets
      Agent proposes Jira updates: 4: Agent
      User reviews each ticket: 5: User
      User approves/skips each: 5: User
    section Work Briefs
      Agent assembles briefs: 4: Agent
      User reviews brief: 5: User
    section ADR Check
      Agent checks for ADRs: 4: Agent
      User decides on ADR: 5: User
      Workflow complete: 5: User, Agent
```

---

## Workflow State Model

A thread transitions between idle, active skill execution, and failure states.

```mermaid
stateDiagram-v2
    [*] --> Idle: thread created

    Idle --> SkillActive: skill activated (webhook or user)

    state SkillActive {
        [*] --> Running
        Running --> AtGate: stage produces gate
        AtGate --> Running: user responds, next stage starts
        AtGate --> AtGate: user edits, same stage re-runs
        Running --> [*]: final stage completes
    }

    SkillActive --> Idle: workflow completes or cancelled
    SkillActive --> Failed: unrecoverable error

    Failed --> Idle: user clears error
```

---

## UI Components — Thread Detail View

What the React UI renders for a thread with an active workflow.

```mermaid
flowchart TD
    subgraph Thread Detail View
        TH[Thread Header]:::accent0
        WP[Workflow Progress Panel]:::accent1
        GP[Gate Panel - action required]:::accent2
        CH[Chat History]:::accent3
    end

    subgraph Workflow Progress Panel
        S1[Stage: summarize]:::accent4
        G1[Gate 1: review]:::accent5
        S2[Stage: publish]:::accent6
        S3[Stage: match_tickets]:::accent7
        G2[Gate 2: approve updates]:::accent0
        S4[Stage: work_briefs]:::accent1
        G3[Gate 3: review brief]:::accent2
        S5[Stage: adr_gate]:::accent3
    end

    WP --> S1
    S1 --> G1
    G1 --> S2
    S2 --> S3
    S3 --> G2
    G2 --> S4
    S4 --> G3
    G3 --> S5
```

---

## Skill Variance

The UI must handle any number of stages and gate configurations. These are all valid workflows:

### standup-summarizer: 3 stages, loops allowed

```mermaid
flowchart LR
    A1[summarize]:::accent0
    A2[revise]:::accent1
    A3[publish]:::accent2
    A1 --> A2
    A2 --> A2
    A2 --> A3
    A1 --> A3
```

### workflow-orchestrator: 10 stages, linear with revise branches

```mermaid
flowchart LR
    B1[summarize]:::accent0
    B2[revise_summary]:::accent1
    B3[publish]:::accent2
    B4[match_tickets]:::accent3
    B5[revise_tickets]:::accent4
    B6[work_briefs]:::accent5
    B7[revise_briefs]:::accent6
    B8[adr_gate]:::accent7
    B1 --> B2
    B1 --> B3
    B2 --> B3
    B3 --> B4
    B4 --> B5
    B4 --> B6
    B5 --> B6
    B6 --> B7
    B6 --> B8
    B7 --> B8
```

### ticket-updater: single-shot, no stages

```mermaid
flowchart LR
    C1[single-shot skill]:::accent0
```

### UI rendering rules

| Scenario | What the UI shows |
|----------|------------------|
| Has stages + at a gate | Progress bar + gate buttons |
| Has stages + running | Progress bar with spinner on current stage |
| No stages (single-shot) | Skill name + "running" or "completed" |
| No active skill | Chat only, no workflow panel |

---

## API Design

### Endpoints

```mermaid
flowchart LR
    subgraph Read Endpoints
        GW[GET /threads/id/workflow]:::accent0
        GT[GET /threads/id]:::accent1
        GH[GET /threads/id/history]:::accent2
        GS[GET /skills/name]:::accent3
    end

    subgraph Write Endpoints
        PM[POST /threads/id/message]:::accent4
        PA[POST /hooks/source]:::accent5
        PG[POST /threads/id/gate]:::accent6
    end

    subgraph UI Components
        TP[Thread Progress]:::accent7
        GP2[Gate Action Panel]:::accent0
        CV[Chat View]:::accent1
    end

    GW --> TP
    GT --> TP
    GH --> CV
    GS --> TP
    PM --> CV
    PG --> GP2
```

### `GET /threads/{id}/workflow` — Active workflow

```json
{
  "active": true,
  "skill": "workflow-orchestrator",
  "stage": "match_tickets",
  "stage_index": 3,
  "started_at": "2026-06-10T20:27:59Z",

  "stages": [
    {
      "name": "summarize",
      "status": "completed",
      "started_at": "2026-06-10T20:28:00Z",
      "completed_at": "2026-06-10T20:28:05Z",
      "summary": "Summarized standup. 3 tickets referenced.",
      "gate": null
    },
    {
      "name": "publish",
      "status": "completed",
      "started_at": "2026-06-10T20:28:10Z",
      "completed_at": "2026-06-10T20:28:15Z",
      "summary": "Published to Confluence: Standup — 2026-06-10",
      "gate": null
    },
    {
      "name": "match_tickets",
      "status": "at_gate",
      "started_at": "2026-06-10T20:28:20Z",
      "completed_at": null,
      "summary": "Matched 3 tickets. Proposed updates for VPPA-42, VPPA-38, VPPA-51.",
      "gate": {
        "prompt": "Review the proposed ticket updates above.",
        "options": [
          {"label": "✅ Apply updates", "value": "apply", "next": "work_briefs", "requires_input": false},
          {"label": "✏️ Apply with modifications", "value": "modify", "next": "revise_tickets", "requires_input": true},
          {"label": "⏭️ Skip", "value": "skip", "next": "adr_gate", "requires_input": false}
        ]
      }
    },
    {
      "name": "work_briefs",
      "status": "pending",
      "started_at": null,
      "completed_at": null,
      "summary": null,
      "gate": null
    },
    {
      "name": "adr_gate",
      "status": "pending",
      "started_at": null,
      "completed_at": null,
      "summary": null,
      "gate": null
    }
  ]
}
```

### `GET /threads/{id}/workflow` — No active workflow

```json
{
  "active": false,
  "skill": null,
  "stage": null,
  "stage_index": null,
  "started_at": null,
  "stages": []
}
```

### `POST /threads/{id}/gate` — Gate response (structured)

Button click (no free text):

```json
{
  "option": "apply"
}
```

With free-text feedback (for "modify" options):

```json
{
  "option": "modify",
  "message": "Change the acceptance criteria on VPPA-42 to include performance testing"
}
```

### Gate option schema

Each gate option in the API response:

```json
{
  "label": "✏️ Apply with modifications",
  "value": "modify",
  "next": "revise_tickets",
  "requires_input": true
}
```

| Field | Purpose |
|-------|---------|
| `label` | Display text for the button (from stages.yaml) |
| `value` | Machine-readable key sent in POST /gate |
| `next` | The stage this transitions to (for UI to preview) |
| `requires_input` | If true, UI shows a text field alongside the button |

---

## Backend Components

```mermaid
flowchart TD
    subgraph New: src/skills.py
        SL[SkillLoader]:::accent0
        SS[StageState]:::accent1
        SA[StageAdvancer]:::accent2
        PB[PromptBuilder]:::accent3
    end

    subgraph New Endpoints
        GWR[GET /threads/id/workflow]:::accent4
        PGR[POST /threads/id/gate]:::accent5
    end

    subgraph Existing: Modified
        DQ[_drain_queue]:::accent6
        TM[Thread.metadata]:::accent7
        ST[MessageStore]:::accent0
    end

    subgraph Existing: Unchanged
        RE[run_event]:::accent1
        MCP[MCPRegistry]:::accent2
        EV[Event System]:::accent3
    end

    DQ -->|checks| SS
    DQ -->|if active skill| PB
    PB -->|reads| SL
    PB -->|injects directive| RE
    SA -->|advances| SS
    SS -->|persisted in| TM
    TM -->|saved to| ST
    GWR -->|reads| SS
    GWR -->|reads| SL
    PGR -->|calls| SA
    SA -->|triggers next| DQ
```

### src/skills.py — Four responsibilities

| Component | What it does |
|-----------|-------------|
| **SkillLoader** | Reads SKILL.md and stages.yaml from `.agents/skills/`. Caches on first access. |
| **StageState** | Reads/writes the workflow state in `thread.metadata`. Schema: `{skill, stage, started_at, stage_history: [{name, status, started_at, completed_at, summary}]}` |
| **StageAdvancer** | Given a gate response (option value + optional message), looks up the `next` stage from stages.yaml, records the completion in stage_history, advances `thread.metadata.stage`, persists to SQLite. |
| **PromptBuilder** | Builds the LLM prompt for the current stage: loads the skill's SKILL.md as system prompt, injects the stage's `directive` from stages.yaml, includes `last_output_summary` and `{user_message}` substitution. |

### Metadata schema

```json
{
  "skill": "workflow-orchestrator",
  "stage": "match_tickets",
  "workflow_started_at": "2026-06-10T20:27:59Z",
  "stage_history": [
    {
      "name": "summarize",
      "status": "completed",
      "started_at": "2026-06-10T20:28:00Z",
      "completed_at": "2026-06-10T20:28:05Z",
      "summary": "Summarized standup. 3 tickets referenced."
    },
    {
      "name": "publish",
      "status": "completed",
      "started_at": "2026-06-10T20:28:10Z",
      "completed_at": "2026-06-10T20:28:15Z",
      "summary": "Published to Confluence: Standup — 2026-06-10"
    }
  ],
  "mcp_servers": ["atlassian"]
}
```

---

## Data Flow: Full Lifecycle

```mermaid
sequenceDiagram
    participant T as Transcriber
    participant API as Harness API
    participant DQ as _drain_queue
    participant SK as skills.py
    participant RL as run_event
    participant LLM as LLM
    participant DB as SQLite
    participant UI as React UI

    T->>API: POST /hooks/transcriber {skill: "workflow-orchestrator"}
    API->>DQ: create thread, enqueue event

    Note over DQ,SK: Stage: summarize
    DQ->>SK: load skill + stage directive
    SK->>DQ: system_prompt + directive
    DQ->>RL: run_event (enriched prompt)
    RL->>LLM: messages + tools
    LLM-->>RL: summary text
    RL-->>DQ: RunResult(COMPLETED)
    DQ->>SK: save stage_history, set gate
    DQ->>DB: update thread.metadata

    UI->>API: GET /threads/{id}/workflow
    API-->>UI: {stage: "summarize", status: "at_gate", gate: {...}}

    UI->>API: POST /threads/{id}/gate {option: "approve"}
    API->>SK: advance_stage("summarize" to "publish")
    SK->>DB: update metadata
    SK->>DQ: enqueue internal event for next stage

    Note over DQ,SK: Stage: publish
    DQ->>SK: load next stage directive
    DQ->>RL: run_event
    RL->>LLM: messages + MCP tools
    LLM-->>RL: tool_call(confluence.createPage)
    RL-->>DQ: RunResult(COMPLETED)
    DQ->>SK: save stage_history, advance
    DQ->>DB: update metadata

    Note over UI: UI polls for update
    UI->>API: GET /threads/{id}/workflow
    API-->>UI: {stage: "match_tickets", status: "at_gate", ...}
```

---

## Dual Input Path: UI Buttons vs Slack Chat

Gate responses come from two sources — both work, different mechanisms.

```mermaid
flowchart TD
    subgraph React UI
        BTN[Button click]:::accent0
        TXT[Text field if requires_input]:::accent1
        BTN --> PG[POST /threads/id/gate]:::accent2
        TXT --> PG
    end

    subgraph Slack
        MSG[Free text message]:::accent3
        MSG --> SA[SlackAdapter._on_message]:::accent4
        SA --> PE[push_event MessageEvent]:::accent5
    end

    subgraph Backend
        PG --> ADV[StageAdvancer.advance]:::accent6
        PE --> DQ[_drain_queue]:::accent7
        DQ --> CLS[GPT-4o-mini gate classifier]:::accent0
        CLS --> ADV
    end

    ADV --> NEXT[Next stage runs]:::accent1
```

---

## Implementation Plan

```mermaid
gantt
    title Workflow Stage Machine — Implementation
    dateFormat YYYY-MM-DD
    axisFormat %b %d

    section Design
    API response shapes              :done, d1, 2026-06-10, 1d
    Architecture diagrams            :done, d2, 2026-06-10, 1d
    Skill activation paths           :done, d3, 2026-06-10, 1d

    section Backend: Core
    src/skills.py - SkillLoader      :b1, 2026-06-11, 1d
    src/skills.py - StageState       :b2, after b1, 1d
    src/skills.py - PromptBuilder    :b3, after b1, 1d
    src/skills.py - StageAdvancer    :b4, after b2, 1d
    Thread.metadata schema           :b5, after b2, 1d

    section Backend: Integration
    _drain_queue stage awareness     :b6, after b3, 2d
    POST /threads/id/gate endpoint   :b7, after b4, 1d
    GET /threads/id/workflow endpoint :b8, after b5, 1d
    POST /threads/id/skill endpoint  :b12, after b5, 1d
    DELETE /threads/id/skill endpoint:b13, after b12, 1d
    Webhook skill activation         :b14, after b12, 1d

    section Backend: Tests
    Unit tests for skills.py         :b9, after b4, 2d
    Integration tests for gate flow  :b10, after b7, 2d
    Skill activation tests           :b15, after b14, 1d
    E2E: full orchestrator run       :b11, after b15, 1d

    section Frontend: React
    Project scaffold Vite + Tailwind :f1, after b8, 1d
    Status dashboard                 :f2, after f1, 1d
    Thread list + detail             :f3, after f1, 2d
    Workflow progress panel          :f4, after f3, 2d
    Gate action panel                :f5, after f4, 1d
    Chat view                        :f6, after f3, 2d
    Skills browser + activation      :f7, after f2, 2d
    MCP inspector                    :f8, after f2, 1d

    section Phase 2
    Implicit skill router            :p1, after f7, 3d
    WebSocket push for stage updates :p2, after f4, 2d
```

---

## Skill Activation Paths

Skills can be activated from multiple entry points — not just webhooks.

```mermaid
flowchart TD
    subgraph Explicit Activation
        WH[Webhook POST /hooks/source]:::accent0
        UI_BTN[UI: Start Skill button]:::accent1
        API[POST /threads/id/skill]:::accent2
    end

    subgraph Implicit Activation
        CHAT[User types 'summarize the standup']:::accent3
        SLACK[Slack message]:::accent4
    end

    WH -->|skill in payload| NEW[New thread + skill active]:::accent5
    UI_BTN --> API
    API -->|skill on existing thread| ACT[Activate skill on thread]:::accent6

    CHAT --> DQ[_drain_queue]:::accent7
    SLACK --> DQ
    DQ --> SR{Skill Router}:::accent0
    SR -->|match found| ACT
    SR -->|no match| GEN[Generic response]:::accent1

    NEW --> RUN[Stage machine starts]:::accent2
    ACT --> RUN
```

### Path 1: Webhook trigger (new thread)

The transcriber (or any external system) POSTs to `/hooks/{source}`. The payload includes a `skill` field. A new thread is created with the skill already active at its initial stage.

```json
POST /hooks/transcriber
{
  "payload": "transcript content...",
  "metadata": {"skill": "workflow-orchestrator"}
}
```

The hooks endpoint reads `metadata.skill`, sets it in `thread.metadata`, and the drain queue picks it up with the skill already active.

### Path 2: UI button (existing or new thread)

The React UI shows a "Start Skill" action. User selects a skill from the list. The UI calls:

```
POST /threads/{id}/skill
{"skill": "standup-summarizer"}
```

Or to create a new thread with a skill:

```
POST /threads
{"content": "process this", "skill": "standup-summarizer"}
```

The backend activates the skill on the thread: sets metadata, loads stages.yaml, starts at the initial stage, and enqueues an internal event to kick off the first stage.

### Path 3: Chat-based activation (implicit)

User types "summarize the standup" in the chat view or Slack. The drain queue runs a lightweight skill router before calling `run_event`:

1. Check if thread already has an active skill → if yes, this is a gate response or in-skill message
2. If no active skill → run classifier against available skill descriptions
3. If classifier matches a skill with high confidence → activate it
4. If no match → proceed as generic conversation

The classifier is similar to the ea-bot's `router.py` — a fast LLM call (GPT-4o-mini equivalent) that scores the message against skill descriptions. This is the implicit path and is Phase 2 — the explicit paths (webhook + UI button) come first.

### Path 4: Activate on a thread with existing history

When a skill is activated on a thread that already has conversation history, the skill's first stage should have access to that history as context. The prompt builder includes prior conversation when building the stage directive. This means a user can chat about a topic, then say "ok, run the orchestrator on this" and the skill sees the prior discussion.

### API additions for skill activation

| Endpoint | Purpose |
|----------|----------|
| `POST /threads/{id}/skill` | Activate a skill on an existing thread |
| `POST /threads` (extended) | Accept optional `skill` field to start a thread with a skill active |
| `DELETE /threads/{id}/skill` | Cancel/deactivate the active skill on a thread |

### `POST /threads/{id}/skill` request

```json
{"skill": "standup-summarizer"}
```

Response: the thread detail with updated workflow state.

### `DELETE /threads/{id}/skill` — Cancel workflow

Clears skill state from metadata, returns thread to idle. Stage history is preserved for reference but the skill is no longer active.

---

## Design Decisions

| Decision | Choice | Rationale |
|----------|--------|-----------|
| Gate input: structured endpoint vs chat message | Both — `POST /gate` for UI, message classifier for Slack | UI gets reliable buttons; Slack keeps natural language |
| Stage list source | `stages.yaml` merged with runtime metadata | Skill defines the graph; runtime fills in status/timestamps |
| Polling vs push for UI | Polling `GET /workflow` on interval | Stages change on human timescales; WebSocket is Phase 2 |
| Stage history storage | `thread.metadata` in SQLite JSON | No schema migration; survives restarts; already persisted |
| Free-text signal | `requires_input: true` on gate options | UI knows when to show text field without guessing |
| Single-shot skills | `active: true, stages: []` | Same API shape, UI just hides progress bar |

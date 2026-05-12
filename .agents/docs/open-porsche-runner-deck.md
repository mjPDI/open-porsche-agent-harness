---
marp: true
theme: default
paginate: true
backgroundColor: #fff
color: #333
style: |
  section {
    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
    font-size: 22px;
    padding: 40px 50px;
  }
  section.lead h1 {
    font-size: 2.2em;
    color: #d5001c;
  }
  section.lead h2 {
    font-size: 1.3em;
    color: #666;
    font-weight: 400;
  }
  section h1 {
    color: #d5001c;
    font-size: 1.4em;
    margin-bottom: 0.3em;
  }
  section h2 {
    color: #333;
    border-bottom: 2px solid #d5001c;
    padding-bottom: 4px;
    font-size: 1.2em;
  }
  table {
    font-size: 0.75em;
  }
  code {
    background: #f4f4f4;
    color: #d5001c;
  }
  pre {
    font-size: 0.68em;
    line-height: 1.2;
    margin: 0.4em 0;
  }
  pre code {
    color: #333;
  }
  blockquote {
    border-left: 4px solid #d5001c;
    color: #555;
    font-size: 0.85em;
    margin: 0.4em 0;
  }
  ul, ol {
    font-size: 0.9em;
    margin: 0.3em 0;
  }
  em {
    color: #888;
  }
  section.small-text {
    font-size: 18px;
  }
  p {
    margin: 0.4em 0;
  }
---

<!-- _class: lead -->

# Open Porsche Agentic Harness

## One agent. Many skills. Always on.

Porsche Digital — Architecture & Strategy

---

> Agent = Model + Harness. Harness engineering is how we build systems around models to turn them into work engines. The model contains the intelligence and the harness makes that intelligence useful. We define what a harness is and derive the core components today’s and tomorrow’s agents need.

*— [The Anatomy of an Agent Harness](https://www.langchain.com/blog/the-anatomy-of-an-agent-harness), LangChain*

---

# Agenda

1. **The Problem** — Why we need this
2. **Three Products** — Skills Repo, On-Prem Harness, Server Harness
3. **The Agent Model** — Agent + Tasks + Conversations
4. **Architecture** — Hub-and-spoke design
5. **Communication Layer** — Configurable messaging infrastructure
6. **Conversation Model** — Memory, context, compartmentalization
7. **Interaction Patterns** — Human-driven and agent-driven (and blended)
8. **First Use Case** — Meeting transcription → Jira tickets
9. **Development Phases** — What we build and when
10. **Decisions & Next Steps**

---

# The Problem

**We're a small team spending a lot of time juggling context.**

- Action items from meetings live in people's heads until forgotten
- Jira tickets are created manually sometimes days after decisions
- Context is scattered across Slack, Confluence, in-office whiteboards, etc
- Developers context-switch between coding, reviewing, triaging, and documenting
- PO's context-switch between bespoke tasks and projects

**What if an agent could handle the operational overhead?**

> An always-on, autonomous agent that watches, summarizes, creates tickets, writes code, and reports back — enabling an IC to focus on higher level tasks, and MGMT to have clearer insights on day-to-day operations.

---

# Three Products

We identified **three distinct products** that compose the platform:

| Product | What it is | Key property |
|---|---|---|
| **Skills Repo** | Declarative skill definitions — prompts, tool requirements, behavior rules | Portable & shareable |
| **On-Prem Agent Harness** | Runtime on a laptop with VPN access — executes skills, connects to messaging, maintains memory | Always-on, local |
| **Server Runtime Harness** | Cloud-hosted version — same skill consumption, different deployment | Scalable, shared |

> Skills are separate from harnesses. A skill defined once runs on any harness that satisfies its requirements.

*We are focused on the **on-prem harness first**. The server harness abstraction will come after learnings from on-prem.*

---

# Skills Repo — Portable Agent Behaviors

A skill is a **declarative package** — no runtime code, no platform dependencies. The skills repo is a **separate Git repo** consumable by anyone in the org.

```
skills/
├── developer/
│   ├── autonomous-dev/   (skill.yaml + system-prompt.md)
│   └── code-review/
├── developer-manager/
│   ├── meeting-to-jira/  (skill.yaml + system-prompt.md + examples/)
│   └── standup-summary/
├── architect/
└── program-planner/
```

Top-level directories organized by **job function**. This abstraction will be defined further.

---

# Skills Repo — The Contract

```
┌──────────────────────────────────┐
│          Skill Definition        │
│                                  │
│  "I need these tools"            │
│  "Here's my system prompt"       │
│  "Trigger me on these events"    │
│  "I require these capabilities"  │
└───────────────┬──────────────────┘
                │  skill.yaml interface
┌───────────────┴──────────────────┐
│         Any Agent Harness        │
│                                  │
│  ✓ Tool implementations         │
│  ✓ LLM access                   │
│  ✓ Memory layer                 │
│  ✓ Communication channel        │
│  ✓ Execution environment        │
└──────────────────────────────────┘
```

Same skill → different harnesses → same behavior.

---

# The Agent Model

The agent is not a pipeline executor, but rather a **persistent entity one interacts with**.

| Concept | What it is |
|---|---|
| **Agent** | Always-on entity with memory, tools, and skills. The hub. |
| **Conversations** | Any thread of chat — a DM, a channel thread, a group chat. Can be about anything. |
| **Tasks** | Discrete work the agent is doing. May be triggered by a conversation, a hook, or a cron job. |
| **Skills** | What the agent knows how to do (from the skills repo). Shapes how it approaches a task. |

**A conversation can:**
- Create a task — "summarize this meeting and make tickets"
- Check on a task — "how's PROJ-1234 going?"
- Steer a task — "actually, skip the tests for now"
- Be about nothing — just a chat, no task involved

---

<!-- _class: small-text -->

# The Agent — Hub and Spoke Architecture

The agent is a **persistent, always-on entity** which sits at the center of everything in the system.

```
          Team Messaging          Admin Interface
          (Slack / Teams)          (TUI / local web)
          configurable             always available
                │                        │
                ├────────────────────────┤
                │                        │
 Hooks ─────────┤   ┌────────────────┐   │
  (transcriber, │   │                │   │
   webhooks)    └──▶│   THE AGENT    │◀──┘
                    │                │
 Cron / ───────────▶│  Conversational│◀────── Memory
 Timers             │  Manages tasks │       (SQLite)
                    │  Uses skills   │
                    └─┬───┬───┬───┬──┘
                      │   │   │   │
                      ▼   ▼   ▼   ▼
                   Jira GitLab Confluence ...
                      (tools via MCP)
```

The agent **activates when new messages arrive** in its queue — from humans, hooks, or cron.

---

# Communication — Two Paths Into the Agent

The agent has **two distinct communication layers**:

| | Team Messaging | Admin Interface |
|---|---|---|
| **Purpose** | Team conversations, task requests, notifications | System diagnostics, debugging, maintenance |
| **Platforms** | Slack (MVP), Teams, etc. | TUI or local web — built-in |
| **Availability** | Requires external setup, can go down | Always available, no external dependencies |
| **Configurable** | Yes — swappable adapter | Ships with the harness |

> Team messaging is configured per deployment. The admin interface works out of the box — even if Slack is down or not set up yet.

---

# Communication — Platform Abstraction

```
               ┌──────────────────┐
               │   Agent Core     │
               │  - Skill loader  │
               │  - Memory layer  │
               │  - Tool router   │
               └─────────┬────────┘
                         │
            InboundMessage / OutboundMessage
           ┌────────────┼────────────┐
           │            │            │
  Team Messaging    Team Messaging   Admin Interface
  ┌──────────┐  ┌─────────┐  ┌───────────┐
  │  Slack   │  │  Teams  │  │ Admin TUI │
  │ Adapter  │  │ Adapter │  │  Adapter  │
  └──────────┘  └─────────┘  └───────────┘
```

All adapters implement the same interface. Team messaging adapters are **swappable**. The admin adapter is **built-in** and always available.

---

# Conversation Model — Thread-Based Isolation

Slack's threading model provides natural **compartmentalization**:

```
Thread A (#dev-agents):
  User: "@dev.pdi summarize this meeting" [attaches file]
  Bot:  ✅ Created PROJ-1234, PROJ-1235
  → context: only meeting/jira content

Thread B (DM with Marcus):
  User: "@dev.pdi implement PROJ-1234"
  Bot:  ✅ Created MR !89
  → context: only PROJ-1234 implementation

Thread C (#architecture):
  User: "@dev.pdi what do you think of this approach?"
  → context: only this architecture discussion
```

Each thread = isolated context. No cross-contamination.
Key: `(channel_id, thread_ts)` → unique conversation.

---

# Conversation Model — Memory Layers

| Layer | Scope | Example |
|---|---|---|
| **Conversation** | Single thread | "User asked to summarize 3 msgs ago" |
| **User** | Per person, persistent | "Marcus prefers bullet points" |
| **Organization** | Shared, curated | "Team uses PROJ- prefix for Jira" |
| **Skill** | Per skill, persistent | "Meeting skill usually creates Bug tickets" |

**Assembled at runtime:** Context = skill prompt + org memory + user memory + conversation history

**Context Management** — three layers to avoid overflow:
1. **Active Context** — sliding window, always in LLM prompt
2. **Session History** — persisted to SQLite, survives restarts
3. **Auto-Summarization** — at ~70% token capacity, compress older messages

---

# Interaction Patterns

These aren't separate modes — they **blend naturally**, but across appropriate boundaries.

| | Human-Driven | Agent-Driven |
|---|---|---|
| **Who leads?** | Human leads, agent assists | Agent leads, human reviews |
| **Interaction** | Active chat — questions & short actions | Code review style |
| **Examples** | Planning from notes, creating ticket drafts | Implementing a Jira ticket |

A human-driven conversation can **produce work for an agent-driven task**:

> "Summarize this meeting" → "Create those tickets" → "Draft a task spec for PROJ-1234"
> Then, in a **separate conversation**: "@dev.pdi implement PROJ-1234"

---

<!-- _class: small-text -->

# Task Registry

The harness tracks all agent work in a **persistent task registry** (SQLite). This is internal to the harness and is seperate from Jira.

The agent **defines its own stages** using composable building blocks:

```
Available building blocks:
  research │ plan │ implement │ test │ validate │ review_prep │ iterate │ document │ deliver

Agent composes per-task:
  Bug fix:     research → implement → test → review_prep
  New feature: research → plan → implement → test → validate → review_prep
  Spike:       research → document → deliver
```

Each stage transition is logged with structured context. The agent plans the work, the harness tracks the state.

---

# Context Compaction

The harness **automatically triggers compaction** when active context approaches the model's token window.

```
1. Token counting   — track cumulative tokens in active context
2. Threshold hit     — ~70-80% of model's context limit
3. Compaction fires  — oldest messages summarized by LLM
4. Result            — system prompt + summary + recent messages + task state
```

After compaction, active context looks like:

```
[System prompt]                        (fixed)
[Compacted summary of older context]   (compressed by LLM)
[Recent messages]                      (full detail)
[Current task stage log, if any]       (structured state)
```

The model's context limit is a platform config value. Compaction is invisible to the user — the agent just keeps working. Tasks, conversations, and restarts all survive because state is persisted.

---

<!-- _class: small-text -->

# First Use Case — Meeting → Jira Tickets

For the **on-prem headless agent**. Proves the architecture end-to-end.

```
┌─────────────────┐    ┌─────────────────┐    ┌───────────────┐
│ Teams Meeting   │    │ OneDrive Trans- │    │ Open Porsche  │
│ Recording (.mp4)│───▶│ criber Daemon   │───▶│ Agent Harness │
│ in watched dir  │    │ (auto-transcribe)│    │ (hook trigger)│
└─────────────────┘    └─────────────────┘    └──────┬────────┘
                                                     │
                       ┌─────────────────────────────┘
                       ▼
              ┌─────────────────┐
              │ LLM Summarize   │
              │ + Extract Actions│
              └────────┬────────┘
                       ▼
              ┌─────────────────┐     ┌──────────────┐
              │ Post summary to │────▶│ Human reviews │
              │ Slack channel   │     │ & approves    │
              └─────────────────┘     │ ticket drafts │
                                      └──────┬───────┘
                                             ▼
                                      ┌──────────────┐
                                      │ Agent creates │
                                      │ Jira tickets  │
                                      └──────────────┘
```

---

<!-- _class: small-text -->

# First Use Case — User Experience

```
Bot in #team-standup (auto-triggered by transcriber daemon):
  📋 Standup Summary (auto-transcribed):
  • Discussed Q3 roadmap priorities
  • Marcus to investigate Grafana alerting gaps
  • Sarah to draft ADR for caching strategy

  🎫 Suggested Jira Tickets (reply to approve):
  • PROJ-1234: Investigate Grafana alerting gaps (@marcus)
  • PROJ-1235: Draft ADR for caching strategy (@sarah)

User: "Looks good, create them."

Bot: ✅ Created PROJ-1234 and PROJ-1235.

User: "Draft a task spec for PROJ-1234."

Bot: 📋 Drafted. Scope, acceptance criteria, and context attached to the ticket.
```

---

<!-- _class: small-text -->

# Autonomous Development

The agent picks up a Jira ticket and implements the feature *(agent-driven task)*:

```
User (DM):
  "@dev.pdi pick up PROJ-1234 and implement it"

Bot:
  📋 Reading PROJ-1234: "Investigate Grafana alerting gaps"
  🔍 Cloning repo, creating branch feature/PROJ-1234...

Bot:
  🔨 Analyzing existing alerting config...
  Found 3 gaps in dashboard coverage.

Bot:
  ✅ Implementation complete:
  • Added 3 new alert rules
  • Updated grafana/dashboards/infra.json
  • All tests passing

  🔀 Created MR !89 on GitLab (https://cicd.skyway.porsche.com/team/repo/-/merge_requests/89)
  📋 Updated PROJ-1234 → In Review
```

> Same harness, same communication channel, different skill. Agent needs **human approval before merging**.

---

# How the Agent Activates

The agent runs a **message queue loop** which wakes the agent up when there's something new to do.

| Event Source | Example |
|---|---|
| **Human message** | "@agent summarize this meeting" |
| **Hook / trigger** | Transcriber daemon completed a new file |
| **Cron schedule** | "Every morning at 9am, post a standup summary" |
| **Task completion** | A sub-agent finished implementing a feature |

The agent processes each event: reasons about it, decides what to do, acts (using tools), and responds (via the messaging platform). Then it waits for the next event.

**Sub-agents (Phase 2):** For complex tasks, the agent can spawn focused sub-agents — each with scoped tools and isolated context. They report back when done. Phase 1 is single-threaded.

---

# Supervisor / Worker Architecture *(Phase 2)*

```
┌──────────────────────────────────────────┐
│         Supervisor Agent                 │
│  "Code Review Agent for Team Alpha"      │
│                                          │
│  ┌───────────┐  ┌───────────┐            │
│  │ Worker 1  │  │ Worker 2  │            │
│  │Review MR87│  │Triage #420│   ...      │
│  │Scoped tool│  │Scoped tool│            │
│  │Own context│  │Own context│            │
│  └─────┬─────┘  └─────┬─────┘            │
│        └──results──────┘                 │
│               │                          │
│        Supervisor integrates             │
│        and decides next steps            │
└──────────────────────────────────────────┘
```

Workers execute autonomously and report back.
Users can ask: *"What are you working on?"*

*Phase 1 is single-threaded — the agent processes its queue sequentially. Sub-agents come in Phase 2 when longer tasks need concurrency.*

---

# OneDrive Transcriber Daemon

We developed a **Teams meeting transcriber daemon** that runs on the same machine.

- Watches a local directory for new Teams meeting recordings
- Auto-transcribes using Whisper
- Fires a hook into the Open Porsche harness to trigger downstream agentic tasks

**Today:** Lives in a separate repo (`onedrive-transcriber`).
**Future:** May become part of the platform.

> This daemon is the entry point for the meeting-to-Jira use case. It turns passive recordings into actionable events without any human intervention.

---

# Technology Stack

*On-prem harness stack — the server harness stack may differ.*

| Layer | Technology | Rationale |
|---|---|---|
| **Language** | Python 3.14 | Existing codebase, ML ecosystem |
| **API** | FastAPI | Async-native, auto-generated docs |
| **Queue** | SQLite-backed queue | Polling-based, zero-infra, single machine |
| **Database** | SQLite | Zero-config, on-prem friendly |
| **LLM** | LiteLLM | Claude, GPT-4, Ollama — unified interface |
| **Tools** | MCP | Standard protocol, community servers |
| **Comms** | Configurable adapter | Slack Socket Mode for MVP |
| **Transcription** | Whisper | Local, on-device |
| **Admin Web UI** | React + Vite + Tailwind | Phase 2 |

---

# Development Phases

**Phase 1: Foundation** *(now)*
Agent loop, Slack integration, MCP tools, LLM reasoning, memory.
`make install && make start` — a single-threaded agent you can talk to.

**Phase 2+:** *(loosely defined — shaped by Phase 1 learnings)*
Sub-agent concurrency, web UI, additional adapters, cron engine, templates, hardening.

> **Immediate focus:** On-prem harness + Slack adapter + meeting-to-jira skill.
> Phase 2 priorities will emerge from real usage.

---

# Phase 1 — What We Ship

| Component | Description |
|---|---|
| Slack Socket Mode bot | DMs, channel @mentions, group chats |
| Conversation router | `(channel, thread_ts)` → isolated context |
| Conversation memory | SQLite — persists across restarts |
| Skill loader | Reads skill definitions from disk |
| MCP integration | Jira, GitLab, and other tool servers |
| OneDrive transcriber | Separate daemon, hooks into harness |
| Agent message loop | Queue → reason → act → respond → wait |
| Meeting-to-Jira skill | First end-to-end task |

**Outcome:** A working agent in Slack. Multiple users, threads, persistent memory, real tools.

---

# Decisions Made

| Question | Decision |
|---|---|
| **Skills repo structure** | Separate Git repo. Top-level dirs by job function (`developer/`, `architect/`, etc.) |
| **LLM selection** | Configurable via platform config. MVP starts with a single model. |
| **Approval boundaries** | Agent needs human approval before merging code. Repo platforms have control gates. |
| **Cross-conversation memory** | Auto-learn is configurable — works for some models, not others. |
| **Multi-team isolation** | Each harness instance has its own credentials provided to it. |

---

<!-- _class: lead -->

# Next Steps

1. **Slack App setup** — Create or reuse app, enable Socket Mode
2. **Build Phase 1** — Harness skeleton, Slack adapter, memory
3. **Wire meeting-to-jira** — First skill, end-to-end
4. **Demo to team** — Prove the architecture live

---

<!-- _class: lead -->

# Open Porsche

**One agent. Many skills. Always on.**

Porsche Digital

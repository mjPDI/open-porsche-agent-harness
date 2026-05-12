# Open Porsche Agentic Harness — Project Plan

> An on-prem autonomous workflow orchestration platform powered by LLM agents. Users define workflows with specific tools, prompts, and integrations — the agents execute them continuously until stopped. Built to run on a laptop with PD office VPN access, managed through a web UI, and communicated with through configurable messaging platforms (Slack, Teams, or any supported channel). On-prem first; server-hosted runtime to follow.

> **Terminology note:** This plan uses "workflow" in many places as the primary abstraction. We are evolving toward an **agent-centric model** where the core abstractions are: **Agent** (the persistent, always-on entity), **Tasks** (discrete units of work the agent performs), **Conversations** (threads of chat between humans and the agent), and **Skills** (declarative behavior definitions). A "workflow" in this document generally maps to a "task" in the new model. The agent is always available for conversation — it doesn't need a running "workflow" to be talked to.

---

## Table of Contents

1. [Vision & Goals](#vision--goals)
2. [Core Concepts](#core-concepts)
3. [Task Registry](#task-registry)
4. [Architecture Overview](#architecture-overview)
5. [Workflow Lifecycle](#workflow-lifecycle)
6. [Interaction Patterns](#interaction-patterns)
7. [Workflow Templates](#workflow-templates)
8. [MCP Integration Layer](#mcp-integration-layer)
9. [Custom MCP Servers](#custom-mcp-servers)
10. [Service Accounts & Credentials](#service-accounts--credentials)
11. [Agent Runtime](#agent-runtime)
12. [Communication Channels](#communication-channels)
13. [Message Queue & Event Flow](#message-queue--event-flow)
14. [Event Routing](#event-routing)
15. [Error Handling & Resilience](#error-handling--resilience)
16. [Web UI](#web-ui)
17. [Webhook & Polling Ingress](#webhook--polling-ingress)
18. [Technology Stack](#technology-stack)
19. [Project Structure](#project-structure)
20. [Configuration & Secrets](#configuration--secrets)
21. [Setup & Install Experience](#setup--install-experience)
22. [Observability & Monitoring](#observability--monitoring)
23. [Security Considerations](#security-considerations)
24. [Development Phases](#development-phases)
25. [Open Questions](#open-questions)

---

## Vision & Goals

**What we're building:** A platform where users create autonomous AI workflows through a web UI. Each workflow is an LLM-powered agent with a defined set of tools (via MCP servers), a system prompt, and communication channel bindings. Workflows run continuously and autonomously — processing events, taking actions, spawning sub-agents for complex tasks — until a human explicitly stops them.

**What makes this different from a chatbot:**

- Workflows are **persistent and autonomous** — they don't wait for human input to act.
- Workflows are **event-driven** — they react to webhooks, polled API changes, cron triggers, and user messages.
- Workflows use a **supervisor/worker model** — the workflow agent can spawn child agents for specific tasks and monitor their progress.
- Users **correspond** with running workflows through communication channels (Slack, Teams) — they don't drive the workflow, they observe and steer it.

**Design principles:**

- **Easy to set up** — Clone, configure, run. Docker or systemd.
- **Easy to extend** — Adding a new integration means pointing at an MCP server and attaching credentials. No code changes.
- **Easy to monitor** — Every event, decision, and action is logged and visible through the web UI.
- **Controllable** — Users can observe, instruct, pause, and stop workflows through the UI or communication channels.
- **Safe by default** — Configurable approval gates, rate limits, and action boundaries prevent runaway behavior.

**Phasing:** We're building the on-prem version first — a laptop deployment (with PD office VPN access) managed via web UI and Slack. A server-hosted runtime will follow after learnings from on-prem usage. This plan focuses on the on-prem harness unless otherwise noted.

> **Note:** A Teams meeting transcriber daemon exists as a separate tool (the OneDrive transcriber). It runs on the same machine, watches a OneDrive-synced directory, and auto-transcribes meeting recordings. Today it's a separate project but may become part of the Open Porsche platform later.

**First Use Case: Standup Meeting → Jira Tickets**

This is the inaugural workflow for the on-prem headless agent:

1. The OneDrive transcriber daemon auto-transcribes a standup meeting recording
2. The daemon triggers a hook/event in the Open Porsche harness
3. The agent processes the transcript and sends a summary to a configured Slack channel
4. The agent suggests Jira ticket drafts
5. A human reviews and approves the drafts
6. The agent creates the tickets in Jira
7. The agent returns to idle, waiting for the next event
8. Later, a human may request (via a different Slack thread) that the agent pick up a dev ticket — transitioning from a human-driven conversation to an agent-driven coding workflow

---

## Core Concepts

### Agent-Centric Model

The central design principle is that the **agent is always available**. It's not a pipeline executor that runs predefined steps — it's a persistent conversational entity that:

- **Responds to human messages** at any time, in any thread
- **Manages tasks** — discrete units of work triggered by conversations, hooks, or cron schedules
- **Activates on new events** in its message queue — then reasons, acts, and waits for the next event
- **Remembers context** across conversations and tasks

A conversation can create a task ("summarize this meeting"), check on a task ("how's PROJ-1234?"), steer a task ("skip the tests"), or be entirely open-ended ("what do you think about this approach?"). Tasks and conversations are loosely coupled — any conversation can reference any task.

### Workflow

The central abstraction. A workflow is a persistent, autonomous process that defines:

- **System prompt** — What the agent is, what it should do, its boundaries and persona.
- **MCP connections** — Which MCP servers (tools) the workflow has access to, and with which service accounts.
- **Tool surface** — Which specific tools from each MCP server are exposed to the agent (not necessarily all of them).
- **Communication channel** — Where the agent sends updates and where users can correspond with it.
- **Triggers** — What events cause the agent to wake up and act (webhooks, poll results, cron schedules, user messages).
- **Approval policy** — Which actions are auto-approved, which notify, and which require explicit human approval.

A workflow has a lifecycle: `draft → running → paused → stopped`. While running, it continuously processes events from its message queue.

### MCP Server

An [Model Context Protocol](https://modelcontextprotocol.io/) server that exposes tools for interacting with a third-party service. We don't build custom adapter classes — we use MCP servers (community or custom-built) and connect to them as clients.

Examples:
- `@modelcontextprotocol/server-github` — GitHub tools (create issues, comment on PRs, etc.)
- `@modelcontextprotocol/server-gitlab` — GitLab tools
- A custom Jira MCP server
- A custom Slack MCP server (for communication)
- A custom Confluence MCP server

MCP servers are registered in the platform's **MCP Registry** and can be attached to any workflow.

### Service Account

Credentials for authenticating with a third-party service. Service accounts are:

- **First-class entities** — stored securely, managed through the UI.
- **Attachable per MCP connection** — a workflow's GitHub MCP connection uses Team A's GitHub token, while its Jira MCP connection uses a shared Jira service account.
- **Reusable** — multiple workflows can share the same service account, or each can have its own.
- **Team-scoped** — teams can manage their own service accounts without affecting others.

### Agent Session

A running instance of an LLM agent within a workflow. The workflow's primary agent is the **supervisor**. It can spawn **worker agents** (child sessions) for specific tasks. Each agent session has:

- Its own conversation history / context window
- Access to the workflow's MCP tools (or a subset for workers)
- A queue for receiving messages (events, user messages, worker results)

### Communication Channel

An abstracted messaging interface bound to a workflow. The agent posts updates, asks for approvals, and receives user instructions through this channel. Implementations include Slack channels, Teams channels, or potentially a built-in web chat in the UI.

---

## Task Registry

The harness tracks all agent work in a **persistent task registry** stored in the database. This is internal to the harness — separate from Jira or any external project management tool. The task registry enables the agent to manage complex, multi-step work across context window limits, agent restarts, and conversation boundaries.

### Composable Building Block Stages

The agent defines its own stage plan for each task using composable building blocks:

| Building Block | Purpose |
|---------------|--------|
| `research` | Gather context, read tickets, explore code |
| `plan` | Define approach, break down work |
| `implement` | Write code, make changes |
| `test` | Run tests, verify behavior |
| `validate` | Check against acceptance criteria |
| `review_prep` | Prepare merge request, update tickets |
| `iterate` | Revise based on feedback |
| `document` | Write docs, update READMEs |
| `deliver` | Final handoff, close tickets |

The agent looks at a task and composes a sequence of stages from these building blocks. Different tasks get different stage plans:

- **Bug fix:** `research → implement → test → review_prep`
- **New feature:** `research → plan → implement → test → validate → review_prep`
- **Spike:** `research → document → deliver`

### Stage Transitions & Structured Context

Each stage transition is logged with structured context:

- Timestamp of the transition
- Summary of what happened in the completed stage
- Any artifacts produced (MR links, ticket updates, etc.)

This structured stage log serves multiple purposes:

- **Surviving context limits** — When context compaction fires, the stage log provides a reliable skeleton of what the agent has accomplished so far
- **Surviving restarts** — If the agent crashes mid-task, it can resume from the last completed stage with full context
- **Surviving conversation boundaries** — A task's state persists independently of any conversation

### Relationship to External Tools

The task registry is **not a replacement for Jira**. Jira tracks project work visible to the team. The task registry is a harness-internal mechanism for tracking the agent's execution state as it works on tasks — whether those tasks originated from Jira tickets, human requests, or automated triggers.

---

## Architecture Overview

```text
                         Slack / Teams / CLI
                        (conversations — always open)
                                  │
              Hooks ──────────────┤
           (transcriber,          │
            webhooks)    ┌────────┴─────────┐
                         │                  │
           Cron / ──────▶│    THE AGENT     │◀────── Memory
           Timers        │                  │       (SQLite)
                         │  Conversational  │
                         │  Manages tasks   │
                         │  Uses skills     │
                         └──┬───┬───┬───┬───┘
                            │   │   │   │
                            ▼   ▼   ▼   ▼
                         Jira GitLab Confluence ...
                            (tools via MCP)

    The agent activates when new messages arrive in its queue —
    from humans, hooks, or cron. It reasons, acts, and waits.
```

---

## Workflow Lifecycle

### 1. Creation (via Web UI)

A user opens the web UI and creates a workflow by configuring:

1. **Name & description** — "Code Review Agent for Team Alpha"
2. **System prompt** — Written from scratch or selected from a saved prompt library
3. **MCP connections** — Select from the MCP registry, attach a service account to each, and choose which tools to expose
4. **Communication channel** — Bind to a Slack channel, Teams channel, or the built-in web chat
5. **Triggers** — Which webhook events, poll targets, or cron schedules should feed this workflow
6. **Model selection** — Which LLM to use (Claude, GPT-4o, local via Ollama, etc.)
7. **Approval policy** — Per-tool or per-action-type: `auto`, `notify`, or `approve`

The workflow is saved in `draft` state.

### 2. Starting

When the user clicks "Start," the Workflow Runtime Engine:

1. Validates all MCP connections and service account credentials
2. Starts (or connects to) the required MCP server processes
3. Creates the workflow's message queue streams in Redis
4. Registers any webhook routes or poller jobs
5. Initializes the supervisor agent session with the system prompt and tool definitions
6. Transitions the workflow to `running` state
7. The supervisor agent posts an initial message to the communication channel: "Workflow started. I'm watching for events."

### 3. Running

The supervisor agent enters its main loop:

```
while workflow.state == RUNNING:
    message = await queue.read(timeout=heartbeat_interval)

    if message is None:
        # Heartbeat — check on workers, post status if needed
        await check_workers()
        continue

    match message.type:
        case "event":
            # Webhook, poll result, or cron trigger
            decision = await llm.reason(context, message, tools)
            await execute(decision)

        case "user_message":
            # Correspondence from the communication channel
            response = await llm.respond(context, message, tools)
            await comms.send(response)

        case "worker_result":
            # A sub-agent finished its task
            await llm.integrate_result(context, message)

        case "control":
            # Pause, stop, reconfigure
            await handle_control(message)
```

### 4. Spawning Workers

When the supervisor decides a task needs focused execution (e.g., "review this merge request"), it spawns a worker agent:

1. Creates a child agent session with a scoped prompt and a subset of tools
2. The worker gets its own queue for receiving intermediate events
3. The worker executes its task autonomously
4. On completion, the worker posts its result to the supervisor's queue
5. The supervisor integrates the result and decides next steps

The user can ask the supervisor "what are your workers doing?" and get a real-time status report.

### 5. Pausing & Stopping

- **Pause** — The supervisor stops processing new events (queue accumulates) but keeps MCP connections alive. Workers are paused.
- **Stop** — The supervisor gracefully shuts down: finishes in-flight work, disconnects MCP servers, posts a final message to the communication channel.

---

## Interaction Patterns

Open Porsche supports two interaction patterns that **blend naturally** — they aren't separate modes, but they operate across **appropriate boundaries**. A human-driven conversation can produce work for an agent-driven task, but the implementation happens in a separate conversation. The pattern is determined by the skill's system prompt and approval policy, but humans can shift the dynamic at any time.

### Human-Driven Workflows

A human actively chats with the agent, asking questions and requesting actions. The human leads; the agent assists.

**Examples:**
- Planning work from meeting notes
- Creating Jira tickets from a transcript
- Discussing architecture decisions
- Asking the agent to look up context or summarize information

**Behavior:** The agent responds to queries, retrieves context, and performs short actions on request. It does not take autonomous initiative — it waits for the human to drive the conversation.

### Agent-Driven Workflows

The agent works mostly autonomously after receiving a task. The agent leads; the human reviews.

**Examples:**
- Implementing a Jira ticket (coding)
- Running a code review on a merge request
- Automated issue triage
- Processing a meeting transcript into structured output

**Behavior:** The agent should not need hand-holding. It reads the ticket, writes code, runs tests, and creates merge requests. Human interaction happens via code review or approval gates — similar to reviewing another developer's work. The agent operates independently until it hits an approval boundary or completes the task.

### Mode Is Not Fixed

The mode is a property of the interaction pattern, not a hard configuration — though a skill's system prompt and approval policy will naturally bias toward one mode.

A human-driven conversation can **produce work** for an agent-driven task:

> "Summarize this meeting" → "Create those tickets" → "Draft a task spec for PROJ-1234"
> Then, in a **separate conversation**: `@dev.pdi implement PROJ-1234`

You wouldn't ask the agent to implement a ticket in the same conversation where you're summarizing a meeting. The human-driven conversation identifies the work; the agent-driven task executes it in its own context.

---

## Workflow Templates

A workflow template is a saved, reusable workflow configuration that captures the *what* but not the *who* or *where*. Templates enable one-click deployment of pre-built agent configurations and sharing between runner instances.

### What a Template Captures

```
WorkflowTemplate:
    id: str
    name: str                        # e.g., "Code Review Agent"
    description: str                 # What this workflow does, when to use it
    tags: list[str]                  # e.g., ["code-review", "github", "engineering"]
    version: int                     # Auto-incremented on save
    system_prompt: str               # The full system prompt text
    model_recommendation: str        # e.g., "anthropic/claude-sonnet-4-20250514"
    mcp_servers: list[TemplateMCPConfig]
    approval_policies: dict          # Per-tool or per-MCP-server policies
    suggested_triggers: list[dict]   # What event types this template expects
    usage_notes: str                 # Guidance for the user setting it up
    created_at: datetime
    updated_at: datetime
```

```
TemplateMCPConfig:
    mcp_server_id: str               # Which MCP server from the registry
    surfaced_tools: list[str] | None # Which tools to expose
    required: bool                   # Must this MCP be connected, or is it optional?
    notes: str                       # e.g., "Needs a GitHub token with repo scope"
```

### What a Template Does NOT Capture

- **Service account assignments** — Credentials are environment-specific. The user assigns accounts when instantiating.
- **Communication channel bindings** — Team-specific. Selected at instantiation.
- **Specific project IDs, repo names, filter values** — These are filled in per-instance.
- **Runtime state** — Templates are definitions, not running workflows.

### Template Lifecycle

| Action | Description |
|--------|-------------|
| **Create from scratch** | User fills in a template form in the Web UI |
| **Save from running workflow** | "Save as template" strips environment-specific bits from an existing workflow |
| **Instantiate** | User picks a template, fills in the blanks (accounts, channel, filters), and starts |
| **Export** | Serialize to YAML file for sharing or version control |
| **Import** | Load a YAML template file into the registry |
| **Version history** | Each save creates a new version; previous versions are retained and can be rolled back |

### Instantiating a Template

The Workflow Builder has two entry points: "blank workflow" and "from template." When instantiating from a template:

1. Select template (and optionally a specific version)
2. Review the system prompt — optionally customize
3. For each MCP connection: assign a service account (template tells you what credentials are needed)
4. Bind a communication channel
5. Configure triggers with specific project/repo IDs and filters
6. Review approval policies — optionally adjust
7. Start the workflow

### Example Templates

| Template | MCP Servers | Suggested Triggers |
|----------|------------|-------------------|
| **Code Review Agent** | GitHub, Slack | `pull_request.opened`, `pull_request.synchronize` |
| **Issue Triage Agent** | Jira, Slack | `issue.created`, `issue.updated` |
| **Incident Responder** | PagerDuty, Slack, GitHub | `incident.triggered`, `incident.acknowledged` |
| **Documentation Updater** | GitHub, Confluence | `pull_request.merged` (on specific paths) |
| **Daily Standup Summarizer** | Jira, Slack | Cron: `0 9 * * 1-5` |

---

## MCP Integration Layer

### MCP Registry

The platform maintains a registry of available MCP servers. Each entry defines:

```
MCPServerDefinition:
    id: str                          # e.g., "github"
    name: str                        # e.g., "GitHub"
    description: str                 # Human-readable description of what this server provides
    transport: "stdio" | "sse"       # How to connect
    command: str                     # For stdio: command to spawn the process
    args: list[str]                  # For stdio: command arguments
    url: str                         # For SSE: server URL
    env_mappings: dict[str, str]     # Maps service account fields to env vars
                                     # e.g., {"token": "GITHUB_TOKEN"}
    required_account_fields: list    # What credentials this server needs
                                     # e.g., ["token", "base_url"]
    health_check_interval: int       # Seconds between health pings (default: 30)
    restart_policy: RestartPolicy    # auto | manual | disabled
    max_restart_attempts: int        # Max auto-restarts before marking unhealthy (default: 3)
```

### Adding a New MCP Server

To add a new integration, a user (or admin):

1. Registers the MCP server in the registry (via UI or config file)
2. Creates a service account with the required credentials
3. Attaches both to a workflow
4. Browses the discovered tools with their descriptions and selects which to surface

No code changes. No adapter classes. No rebuilds.

### Tool Discovery & Surfacing

When an MCP server is attached to a workflow, the platform calls `tools/list` to discover all available tools. Each tool comes with:

- **Name** — The tool identifier (e.g., `create_issue`)
- **Description** — Human-readable explanation of what the tool does, surfaced in the UI so users can make informed decisions about which tools to enable
- **Input schema** — The parameters the tool accepts (JSON Schema)

The user can then:

- **Surface all tools** — The agent can use everything the MCP server offers.
- **Surface specific tools** — Only expose `create_issue`, `list_issues`, and `add_comment` from Jira, for example.
- **Unsurface tools** — Hide tools that are dangerous or irrelevant for this workflow.

This is stored per workflow-MCP connection, not globally. Different workflows can expose different tool subsets from the same MCP server.

### Per-Workflow MCP Instances

**Each workflow gets its own MCP server processes.** This is the right default for several reasons:

- **Credential isolation** — Workflow A's GitHub token never touches Workflow B's MCP process environment
- **Crash isolation** — If one workflow's MCP server crashes, other workflows are unaffected
- **State isolation** — Some MCP servers maintain internal state (connections, caches). Per-workflow instances prevent cross-contamination between workflows
- **Clean lifecycle** — When a workflow stops, its MCP servers stop. No orphaned processes

For SSE/remote MCP servers, connections are inherently per-workflow (different auth tokens per connection).

**Resource considerations:** If 10 workflows each use GitHub + Jira + Slack MCP servers, that's 30 processes. For Node-based MCP servers (`npx`), each carries ~50-100MB overhead. Mitigations:

- Track resource usage per workflow (process count, memory)
- Configurable max MCP connections per workflow (default: 5)
- System-wide max MCP processes (default: 50)
- Future optimization: shared MCP instances with request-level credential injection (non-trivial, not how MCP works today, but worth exploring)

### MCP Connection Lifecycle

```
MCPConnection:
    id: str
    workflow_id: str
    mcp_server_id: str               # References the registry
    service_account_id: str           # Credentials to inject
    surfaced_tools: list[str] | None  # None = all tools, list = specific tools
    status: "connected" | "disconnected" | "error" | "restarting"
    pid: int | None                  # OS process ID (stdio transport)
    restart_count: int               # How many times auto-restarted
    last_health_check: datetime
    error_message: str | None        # Last error, if status == "error"
```

**Startup sequence** (when a workflow starts):

1. Look up the MCP server definition from the registry
2. Look up the service account credentials (decrypt from database)
3. For `stdio` transport: spawn the MCP server process with credentials injected as environment variables
4. For `sse` transport: connect to the remote server with credentials in headers/params
5. Call `tools/list` to discover available tools with descriptions
6. Filter to the surfaced tools
7. Provide the filtered tool definitions (with descriptions) to the agent's LLM context

**Health monitoring:**

1. Periodic heartbeat (call `tools/list` or `ping` at `health_check_interval`)
2. If a heartbeat fails, mark status as `error`
3. If `restart_policy` is `auto`, attempt restart (up to `max_restart_attempts`)
4. After max restarts, mark as `unhealthy` and notify the user via the communication channel
5. The user can manually restart from the UI at any time

**Manual controls (via Web UI):**

- **Restart** — Kill the MCP server process and respawn it. Useful if the process gets into a bad state.
- **Stop** — Disconnect this specific MCP connection without stopping the whole workflow. The agent loses access to those tools.
- **Start** — Reconnect a previously stopped MCP connection.
- **Refresh tools** — Re-call `tools/list` and update the tool surface (useful if the MCP server was updated).

---

## Custom MCP Servers

Some integrations require custom MCP servers because community servers don't fit our specific needs (bidirectional correspondence, interactive approvals, tight runtime integration). All custom servers follow the MCP specification — they are standard MCP servers that happen to be built and shipped as part of this project.

### Servers We Need to Build

| Server | Why Custom? | Key Tools |
|--------|------------|-----------|
| `runner-slack-comms` | Existing Slack MCP servers don't handle Socket Mode, interactive approval buttons, thread-aware correspondence, or rich block formatting for agent workflows | `send_message`, `send_rich_blocks`, `send_approval_request`, `read_messages`, `get_thread`, `react_to_message`, `list_channels` |
| `runner-teams-comms` | No mature Teams MCP server exists; we need Adaptive Card support for approvals and Bot Framework integration | `send_message`, `send_adaptive_card`, `send_approval_request`, `read_messages`, `get_thread`, `list_channels` |

### What About Memory Tools?

The agent's memory tools (`search_history`, `remember`, `recall`, `get_recent_actions`, `get_summary`) are **built-in system tools**, not MCP tools. Rationale:

- They're tightly coupled to the runtime's internal state (SQLite, context manager)
- Routing them through MCP (stdio IPC) adds latency for no benefit
- They need direct access to the workflow's database tables and context state

However, they use the **same tool definition schema** as MCP tools. The LLM sees a unified tool list — it doesn't know or care whether a tool is built-in or comes from an MCP server. The runtime handles routing transparently:

```
Agent requests tool call: "search_history"
  → Runtime checks: is this a built-in tool? Yes → execute directly
  → Runtime checks: is this an MCP tool? No → skip

Agent requests tool call: "create_issue"
  → Runtime checks: is this a built-in tool? No → skip
  → Runtime checks: is this an MCP tool? Yes → route to Jira MCP connection
```

### Communication Channel vs. MCP Tools for Messaging

These are related but distinct:

**Communication Channel** (core system concept):
- The real-time bidirectional link between a workflow and its users
- Inbound user messages are pushed to the workflow's message queue immediately
- Handles the "correspondence" model: ongoing conversation with the workflow
- Handles special interactions: approval buttons with callbacks, rich status cards
- Tightly integrated with the runtime — not just another tool

**MCP tools for Slack/Teams** (integration tools):
- For interacting with messaging platforms *beyond* the bound communication channel
- Post to other channels, search message history, create channels, manage pins
- Standard MCP tool calls — same as GitHub or Jira tools

**These coexist.** A workflow can have:
- A Slack communication channel bound to `#eng-agent` (for correspondence)
- A `runner-slack-comms` MCP connection (for broader Slack interaction — posting to `#incidents`, reading `#general`, etc.)

### Custom MCP Server Development

Custom MCP servers live in the `mcp-servers/` directory and follow a standard structure:

```
mcp-servers/
├── runner-slack-comms/
│   ├── pyproject.toml
│   ├── src/
│   │   └── runner_slack_comms/
│   │       ├── __init__.py
│   │       ├── server.py          # MCP server implementation
│   │       └── tools.py           # Tool definitions
│   └── README.md
├── runner-teams-comms/
│   ├── pyproject.toml
│   ├── src/
│   │   └── runner_teams_comms/
│   │       ├── __init__.py
│   │       ├── server.py
│   │       └── tools.py
│   └── README.md
└── README.md                      # Guide to building custom MCP servers
```

Each custom server is a standalone Python package that can be installed and run independently. They're registered in the MCP Registry like any other server, just with a local command instead of `npx`.

---

## Service Accounts & Credentials

### Data Model

```
ServiceAccount:
    id: str
    name: str                        # e.g., "Team Alpha GitHub Bot"
    provider: str                    # e.g., "github", "jira", "slack"
    credentials: dict[str, str]      # Encrypted at rest
                                     # e.g., {"token": "ghp_...", "base_url": "https://github.com"}
    team_id: str | None              # Optional team ownership
    created_at: datetime
    updated_at: datetime
```

### Multi-Team Usage

- A team creates service accounts for their own integrations
- Service accounts can be **team-scoped** (only that team's workflows can use them) or **shared** (any workflow can use them)
- A workflow can use service accounts from different teams/sources for different MCP connections:
  - GitHub MCP → Team A's GitHub token
  - Jira MCP → Shared Jira service account
  - Slack MCP → Organization-wide Slack bot token

### Credential Storage

- Credentials are encrypted at rest in the database using a master key
- The master key is provided via environment variable (`RUNNER_MASTER_KEY`)
- Credentials are only decrypted when injected into MCP server processes
- Credentials are never logged or exposed through the API

---

## Agent Runtime

### LLM Integration

- **LiteLLM** for provider-agnostic model calls
- Supported providers: OpenAI, Anthropic, Google, local models via Ollama
- Model is configurable per workflow — different workflows can use different models
- Supports function/tool calling for structured MCP tool invocation

### Supervisor Agent

Each workflow has exactly one supervisor agent. The supervisor:

- Processes all inbound events from the workflow's queue
- Decides which events require action and what action to take
- Spawns worker agents for complex or long-running tasks
- Monitors worker progress and integrates results
- Communicates with users through the bound communication channel
- Maintains a running context of the workflow's history and state
- Can be corresponded with at any time by users via the communication channel

### Worker Agents

Worker agents are spawned by the supervisor for focused tasks. They:

- Receive a scoped system prompt (e.g., "You are reviewing MR #42. Here is the diff...")
- Have access to a subset of the workflow's MCP tools
- Execute autonomously until the task is complete or they need help
- Report results back to the supervisor via the message queue
- Can be killed by the supervisor or the user at any time
- Are **ephemeral** — they exist for a task and then terminate
- Have a configurable **timeout** — if not completed in N minutes, the supervisor is notified

### Agent Hierarchy & Depth Limits

The supervisor/worker model forms a tree. To prevent runaway agent spawning, the tree depth is strictly limited:

```
Depth 0: Supervisor (always running, one per workflow)
  └─ Depth 1: Worker agents (spawned by supervisor)
       └─ Depth 2: Sub-workers (optional, spawned by workers, disabled by default)
```

**Configuration:**

```
AgentHierarchyConfig:
    max_depth: int                   # Default: 2 (supervisor + workers only)
    max_concurrent_workers: int      # Per supervisor, default: 5
    max_total_sessions: int          # Per workflow (all depths), default: 10
    worker_timeout_minutes: int      # Default: 30
    worker_heartbeat_seconds: int    # Default: 60
```

**Enforcement rules:**

- Every agent session carries a `depth` field set at creation
- When an agent tries to spawn a child: `current_depth + 1 <= max_depth`, otherwise the request is rejected
- If at max depth, the agent receives a clear message: "You cannot delegate further. Complete this task directly or report back to your parent."
- If `max_concurrent_workers` is reached, new spawn requests are queued until a worker completes
- If `max_total_sessions` is reached, spawn requests are rejected entirely

**Worker lifecycle:**

1. Supervisor decides to delegate a task
2. Runtime creates a worker session with a scoped prompt, tool subset, and depth = parent + 1
3. Worker receives its task via its dedicated queue
4. Worker executes, posting periodic heartbeats
5. Worker completes and posts its result to the supervisor's results queue
6. Worker session is terminated and resources freed
7. If a worker exceeds its timeout, the supervisor is notified and can: extend the timeout, kill the worker, or let it continue with a warning

### Context Window Management

Long-running workflows require careful context management. A workflow might run for days or weeks — the context window is finite, but the conversation must persist.

**Three-layer memory architecture:**

```
┌─────────────────────────────────────────────────┐
│  Layer 1: Active Context (LLM context window)   │
│  ┌───────────────────────────────────────────┐  │
│  │ System prompt (fixed)                     │  │
│  │ Compacted summary of older context        │  │
│  │ Recent messages/events (full detail)      │  │
│  │ Current task stage log (structured state) │  │
│  │ Retrieved historical context (on-demand)  │  │
│  └───────────────────────────────────────────┘  │
├─────────────────────────────────────────────────┤
│  Layer 2: Session History (database, searchable)│
│  ┌───────────────────────────────────────────┐  │
│  │ Every message, event, action, decision    │  │
│  │ Indexed by time, type, content            │  │
│  │ Searchable by keyword and semantic query  │  │
│  │ Full conversation transcript              │  │
│  └───────────────────────────────────────────┘  │
├─────────────────────────────────────────────────┤
│  Layer 3: Summaries (compressed checkpoints)    │
│  ┌───────────────────────────────────────────┐  │
│  │ Auto-generated summaries at breakpoints   │  │
│  │ Segment summaries (per task, per day)     │  │
│  │ Hierarchical: hourly → daily → weekly     │  │
│  │ Used to reconstruct context efficiently   │  │
│  └───────────────────────────────────────────┘  │
└─────────────────────────────────────────────────┘
```

**Context Compaction**

The harness monitors the cumulative token count in the active context. When it hits ~70–80% of the model's configured context window limit, a **compaction event fires automatically**:

1. **Token counting** — The harness tracks cumulative tokens in the active context after each message
2. **Threshold hit** — When the count reaches ~70–80% of the model's context limit (a platform config value)
3. **Compaction fires** — The system takes the oldest messages, sends them to the LLM with a summarization prompt, and replaces them with the compressed summary
4. **Result** — Active context becomes: system prompt (fixed) + compacted summary (compressed) + recent messages (full detail) + current task stage log if applicable (structured state from the task registry)

Compaction is invisible to the user — the agent just keeps working. Stage logs from the task registry help produce good compacted summaries by providing structured context about what the agent was doing, but they don't drive compaction — the token threshold does.

**Additional summarization triggers:**

- **Task completion** — When a worker finishes a task, summarize the task and its outcome
- **Time-based** — At natural breakpoints (end of day, shift change), generate a period summary
- **Manual** — User can request "summarize what's happened so far"

**Agent memory tools** (available to the supervisor):

| Tool | Purpose |
|------|---------|
| `search_history(query, time_range)` | Search past messages by keyword or semantic similarity |
| `get_recent_actions(n)` | Retrieve the last N actions taken |
| `get_event_context(event_id)` | Get full context around a specific past event |
| `remember(key, value)` | Explicitly store a key piece of information for later |
| `recall(key)` | Retrieve a previously stored memory |
| `get_summary(time_range)` | Get a compressed summary of a time period |

The agent can **actively manage its own memory** — it's not just passively losing context, it's deciding what's important to retain and what to compress. This is critical for multi-day workflows where the agent needs to maintain coherence without consuming unlimited tokens.

**Context reconstruction:**

When the agent encounters something that references past events (e.g., a user asks "what happened with that PR from yesterday?"), the agent can:

1. Search Layer 2 (session history) for relevant messages
2. Pull the relevant segment summary from Layer 3
3. Inject the retrieved context into Layer 1 (active context) for the current reasoning turn
4. After the turn, the injected context is marked as ephemeral and evicted on the next summarization cycle

### Approval Workflow

Actions are categorized by approval policy:

| Policy | Behavior |
|--------|----------|
| `auto` | Execute immediately. Log the action. |
| `notify` | Execute immediately. Notify the user via communication channel. |
| `approve` | Send an approval request to the user via communication channel. Block until approved or rejected. |

Approval policies can be set:
- Per workflow (default for all actions)
- Per MCP server (all Jira actions require approval)
- Per tool (only `delete_issue` requires approval, `list_issues` is auto)

---

## Communication Channels

The agent has **two distinct communication paths** — they serve different purposes and have different availability guarantees.

### Two Paths Into the Agent

| | Team Messaging | Admin Interface |
|---|---|---|
| **Purpose** | Team conversations, task requests, notifications | System diagnostics, debugging, queue inspection, maintenance |
| **Platforms** | Slack (MVP), Teams, etc. | TUI or local web — built-in |
| **Availability** | Requires external setup, can go down | Always available, no external dependencies |
| **Configurable** | Yes — swappable adapter per deployment | Ships with the harness |

**Team Messaging** (Slack, Teams, etc.) is configurable infrastructure — the choice of messaging platform is a deployment decision. For the on-prem MVP, Slack (Socket Mode) is the default. Adapters are swappable: other teams may configure Teams or another supported platform.

**Admin Interface** (TUI / local web) is built-in and always available. It works even if Slack is down or unconfigured. It is **not** a messaging platform adapter — it's a separate, always-available path for on-machine system diagnostics, debugging, queue inspection, and maintenance.

### Abstraction Layer

All communication adapters (team messaging and admin) implement the same interface:

```
CommunicationChannel(ABC):
    async def send_message(workflow_id, text, attachments) -> None
    async def send_approval_request(workflow_id, action, options) -> str
    async def listen(workflow_id) -> AsyncIterator[UserMessage]
    async def send_rich_message(workflow_id, blocks/cards) -> None
```

Team messaging adapters are **swappable**. The admin adapter is **built-in** and always available.

### Implementations

| Channel | Transport | Notes |
|---------|-----------|-------|
| **Slack** (MVP default) | Socket Mode (outbound only) | Supports rich blocks, interactive buttons for approvals, threads. No inbound infra required. |
| **Teams** | Bot Framework | Supports Adaptive Cards, approval buttons |
| **Admin TUI** | Local terminal | Built-in, no external dependencies, always available |
| **Admin Web** | Local HTTP | Built-in, no external dependencies, Phase 2 |

### Skill Routing

Messages arrive at the agent through different paths, and skills are resolved differently depending on the source:

- **Structured events** (from hooks, daemons, or the `POST /api/queue/enqueue` endpoint) specify the target skill explicitly in the event payload. The harness routes directly.
- **Human messages** (from Slack or other team messaging) are unstructured. The agent's base system prompt knows about all available skills, and the LLM decides which skill to engage based on the message content.

Two paths: **explicit** (API events specify the skill) and **implicit** (human chat, LLM decides).

### Communication as MCP

Where possible, communication capabilities can also be exposed as MCP tools, allowing the agent to interact with messaging platforms through the same MCP interface used for everything else. This is especially useful for:

- Posting to channels the agent isn't directly bound to
- Reading message history from channels
- Creating new channels or threads

For the primary workflow communication channel (the one the user corresponds through), we use the direct abstraction layer for reliability and real-time performance. MCP-based communication is for secondary/auxiliary messaging needs.

### Correspondence Model

The communication channel is **bidirectional**:

- **Agent → User**: Status updates, completion notifications, approval requests, error reports, daily summaries
- **User → Agent**: Instructions ("pause the code review"), questions ("what are you working on?"), context ("ignore that last PR, it's a draft"), approvals/rejections

Messages from the user are enqueued on the agent's message queue and processed in its main loop.

---

## Message Queue & Event Flow

### Why Local Redis

The message queue uses **local Redis**, managed as a child process by the harness. Redis is spawned on startup if not already running, stores data locally, and stops with the harness.

- **Pub/sub** — Native publish/subscribe for real-time event distribution
- **Consumer groups** — Redis Streams with consumer groups for reliable, multi-consumer event processing
- **At-least-once delivery** — `XACK`-based acknowledgment ensures no events are silently lost
- **Crash recovery** — Persistent streams with pending entry lists (PEL) allow recovery of unacknowledged events after a restart
- **Upgrade path** — The `QueueBackend` abstraction allows swapping to a managed Redis instance or another broker for server deployments

### Queue Abstraction

The queue is wrapped behind a thin `QueueBackend` interface — just enough for testing and backend swaps:

```
QueueBackend(ABC):
    async def publish(stream: str, event: dict) -> str
    async def consume(stream: str, consumer_group: str, consumer: str, timeout: float) -> dict | None
    async def acknowledge(stream: str, consumer_group: str, message_id: str) -> None
    async def poll(stream: str) -> AsyncIterator[dict]
    async def health_check() -> bool
```

Default implementation: `RedisQueueBackend` — uses Redis Streams with consumer groups. Events are appended with `XADD`, consumed with `XREADGROUP`, and acknowledged with `XACK`. Unacknowledged events are re-delivered on restart via the pending entry list.

Test implementation: `FakeRedisQueueBackend` — uses `fakeredis` for deterministic, in-process testing with full Redis semantics. No external Redis process needed.

Alternative test implementation: `InMemoryQueueBackend` — simple dict-based queue for lightweight unit tests where Redis semantics aren't needed.

### Queue Topology

```
Redis Streams:
    system:webhooks                   # Raw webhook payloads from ingress
    system:polls                      # Raw poll results from poller daemon

    workflow:{id}:events              # Routed events for this workflow
    workflow:{id}:comms               # User messages from communication channel
    workflow:{id}:workers:{agent_id}  # Messages for a specific worker agent
    workflow:{id}:results             # Worker completion results
    workflow:{id}:actions             # Action log (for observability)

Pub/Sub Channels:
    ui:workflow:{id}                  # Real-time updates pushed to Web UI
    ui:system                         # System-wide status updates
```

### Event Flow

```text
1. INGRESS
   Webhook arrives at /hooks/github (or event triggered by external daemon)
   → Verified, parsed, wrapped in AgentEvent
   → Published to system:webhooks stream

2. ROUTING
   Event Router consumes from system:webhooks
   → Matches event to subscribed workflows (by source, project, event type)
   → Publishes to each matching workflow:{id}:events stream

3. PROCESSING
   Workflow supervisor consumes from workflow:{id}:events
   → LLM reasons about the event
   → Decides on action(s)
   → Executes via MCP tools
   → Logs to workflow:{id}:actions
   → Optionally notifies via communication channel

4. SUB-AGENT DELEGATION
   Supervisor spawns a worker
   → Worker consumes from workflow:{id}:workers:{agent_id}
   → Executes task
   → Publishes result to workflow:{id}:results
   → Supervisor reads result and integrates
```

### Event Schema

```
AgentEvent:
    id: str                          # UUID
    source: str                      # "github", "gitlab", "jira", "cron", "user", "system"
    event_type: str                  # "pull_request.opened", "issue.commented", "poll.changed"
    workflow_id: str | None          # Set after routing
    payload: dict                    # Raw event data
    metadata: dict                   # Headers, timestamps, routing info
    created_at: datetime
```

---

## Event Routing

When a webhook arrives at `/hooks/github`, it could be relevant to multiple workflows. The event router determines which workflows receive each event.

### Subscription Model

Each workflow defines event subscriptions as part of its configuration:

```
WorkflowSubscription:
    source: str                      # "github", "gitlab", "jira"
    event_types: list[str] | None    # None = all events from this source
                                     # or specific: ["pull_request.opened", "issues.commented"]
    filters: dict                    # Source-specific filters
                                     # e.g., {"repository": "org/repo", "labels": ["bug"]}
```

### Routing Logic

The event router maintains an in-memory index keyed by `(source, event_type)` → list of subscribing workflows. This index is rebuilt when workflows start or stop.

```
Event arrives at /hooks/github (type: pull_request.opened)
  1. Router looks up index: ("github", "pull_request.opened") → [workflow_A, workflow_C]
  2. For each matched workflow, evaluate filters:
     - workflow_A filter: {"repository": "org/frontend"} → match? Yes
     - workflow_C filter: {"repository": "org/backend"} → match? No
  3. Publish event to workflow_A's event stream
  4. Log: "Event routed to 1 workflow(s), filtered out 1"
```

### Fan-Out

A single event can match multiple workflows. This is by design — a GitHub PR might trigger both a code review workflow and a documentation workflow. Each workflow gets its own copy of the event on its own stream.

### Subscription Management

- Subscriptions are configured in the Workflow Builder UI (or via API)
- Templates include "suggested triggers" that pre-fill subscriptions
- Subscriptions can be added/removed while a workflow is running (hot reconfiguration)
- The event router index is rebuilt on any subscription change

---

## Error Handling & Resilience

An autonomous system must handle failures gracefully. Every external dependency can fail, and the system should degrade predictably rather than crash.

### LLM Failures

| Failure | Response |
|---------|----------|
| Rate limit (429) | Retry with exponential backoff, respect `Retry-After` header |
| Timeout | Retry once, then fall back to `fallback_model` |
| Model outage | Switch to `fallback_model`, notify user via comms |
| All models down | Pause the workflow, continue queuing events, alert user. Resume when models recover. |
| Malformed response | Retry with a corrective nudge ("please respond with a valid tool call"), max 2 retries |

### MCP Server Failures

| Failure | Response |
|---------|----------|
| Process crash | Auto-restart with backoff (per `restart_policy` config). Max attempts before marking unhealthy. |
| Tool call timeout | Configurable per-tool timeout. Return error to agent. Agent decides: retry, skip, or ask user. |
| Tool returns error | Agent sees the error message and reasons about it (retry? alternative approach? escalate?) |
| Tool hangs indefinitely | Hard kill after 2× the configured timeout. Restart the MCP server process. |

### Event Flood

| Scenario | Response |
|----------|----------|
| Webhook spike | Redis stream absorbs it — events accumulate, the agent processes at its own pace |
| Duplicate events | Deduplication: if same `(source, event_type, payload_hash)` arrives within N seconds, drop the duplicate |
| Queue depth exceeds threshold | Notify user via comms. Optionally auto-pause low-priority workflows to free capacity. |

### System Restart / Crash Recovery

The whole machine could reboot (power outage, kernel update, hardware failure). The system must recover gracefully:

1. **Redis persistence** — Queued events are stored in persistent Redis streams. Unacknowledged events are recovered via the pending entry list (PEL). No lost work across restarts.
2. **Workflow state in SQLite** — The runtime knows which workflows had `state == running` before the crash.
3. **On startup:** Scan for workflows with `state == running`, restart them automatically.
4. **Context recovery:** Load the latest Layer 3 summary + recent Layer 2 history into the agent's active context. The agent resumes with awareness of what happened before the crash.
5. **MCP servers** are re-spawned as part of workflow restart.
6. **In-flight work** — Worker agents that were mid-task are considered failed. The supervisor is notified and can re-delegate.

### Workflow Confusion / Loops

| Symptom | Detection | Response |
|---------|-----------|----------|
| Same tool call repeated 3+ times with identical args | Repetition detector in runtime | Inject a system message: "You appear to be repeating the same action. Please reassess." |
| N failed actions in M minutes | Circuit breaker | Pause the workflow, alert user via comms |
| Agent ignoring events (queue growing but no actions) | Queue depth monitoring | Alert user, suggest checking the system prompt |
| Infinite delegation (supervisor keeps spawning workers) | Worker spawn rate monitor | Enforce `max_concurrent_workers` limit, alert if sustained spawn rate |

### Tool Call Routing & Error Wrapping

When the agent makes a tool call, the runtime routes it and wraps errors cleanly:

```
Agent calls tool: "create_issue" with args: {...}
  1. Runtime identifies: this is an MCP tool on the Jira connection
  2. Runtime checks: is the Jira MCP connection healthy? If not → return error to agent
  3. Runtime checks: does approval policy allow this? If "approve" → send approval request, block
  4. Runtime forwards call to Jira MCP server with timeout
  5. Success → return result to agent
  6. Error → wrap in clean error message, return to agent
  7. Timeout → kill the call, return timeout error, optionally restart MCP server
```

The agent never sees raw stack traces or MCP protocol errors. It sees structured error messages it can reason about.

---

## Web UI

### Purpose

The Web UI is the primary interface for creating, managing, and monitoring workflows. It is **not** where users interact with agents day-to-day (that's the communication channel) — it's the control plane.

### Key Screens

1. **Dashboard** — Overview of all workflows: status, event counts, recent actions, health
2. **Workflow Builder** — Create/edit a workflow:
   - System prompt editor (with saved prompt library)
   - MCP server selector (from registry) with tool surfacing controls
   - Service account assignment per MCP connection
   - Communication channel binding
   - Trigger configuration (webhooks, pollers, cron)
   - Approval policy configuration
   - Model selection
3. **Workflow Detail** — Live view of a running workflow:
   - Real-time event stream (via WebSocket)
   - Action log with full context (what the agent decided and why)
   - Worker status (active sub-agents, their tasks, progress)
   - Built-in web chat for corresponding with the agent
   - Controls: pause, resume, stop, reconfigure
4. **MCP Registry** — Manage available MCP servers:
   - Add/remove/edit MCP server definitions
   - Test connectivity
   - Browse available tools per server
5. **Service Accounts** — Manage credentials:
   - Create/edit/delete service accounts
   - View which workflows use each account
   - Test credential validity
6. **Prompt Library** — Save and manage reusable system prompts:
   - Create/edit/delete prompts
   - Tag and categorize
   - Version history
7. **Event Log** — Global event log with filtering:
   - Filter by source, workflow, event type, time range
   - View full event payloads
   - Trace an event through routing → processing → action

### Technology

- **Frontend**: React with TypeScript
- **State management**: TBD (React Query for server state, Zustand or similar for UI state)
- **Real-time**: WebSocket connection to FastAPI for live updates
- **Styling**: Tailwind CSS or a component library (Shadcn/ui)
- **API communication**: REST endpoints + WebSocket for real-time

---

## Webhook & Polling Ingress

> **Note on inbound webhooks:** The on-prem MVP uses Slack Socket Mode for communication, which is outbound-only and requires no inbound infrastructure. Webhook ingress for GitHub/GitLab/Jira will be addressed in a later phase. Options include: office network reverse proxy, VPN-accessible endpoint, or polling-based alternatives. For the MVP, polling and cron triggers are the primary event sources.

### Webhook Server

Part of the main FastAPI application. Dynamic route registration based on active workflow configurations. (Webhook ingress is TBD for on-prem — see note above.)

```
POST /hooks/{source}                  # e.g., /hooks/github, /hooks/gitlab
POST /hooks/{source}/{identifier}     # e.g., /hooks/github/team-alpha
```

Each webhook route:

1. Verifies the request signature/secret (per source configuration)
2. Parses the payload into an `AgentEvent`
3. Publishes to the `system_webhooks` queue
4. Returns 200 immediately (processing is async)

### Polling Daemon

For APIs that don't support webhooks, or as a reliability fallback:

- **Configurable per workflow** — "Poll this Jira JQL every 60 seconds"
- **State tracking** — Stores last-seen state in SQLite, only emits events for actual changes (diffing)
- **Managed by APScheduler** — Cron-like scheduling, persistent job store
- **Publishes to** `system_polls` queue — Same routing logic as webhooks

### Cron Triggers

Scheduled events that fire on a cron expression:

- "Every day at 9am, trigger a daily summary"
- "Every hour, check for stale PRs"
- Implemented as APScheduler jobs that publish events to the workflow's queue

### Agent Task Endpoint

External systems (daemons, hooks, automation) trigger the agent by calling a dedicated endpoint to enqueue a task on the agent's message queue:

```
POST /api/queue/enqueue
```

This endpoint accepts a structured event message specifying:

- **Skill** — which skill the agent should engage (e.g., `meeting-to-jira`, `code-review`)
- **Prompt** — the initial instruction or context for the task
- **Payload** — any data the skill needs (e.g., a transcript, a ticket ID, a diff)

This is how the OneDrive transcriber daemon, webhooks, and other external systems trigger agent work. Human messages from Slack come through the messaging adapter, not this endpoint.

---

## Technology Stack

> **Note:** This tech stack is specifically for the on-prem harness (laptop deployment). The server-hosted runtime harness may use different technologies (e.g., Redis or PostgreSQL for queuing, container orchestration, etc.).

| Layer | Choice | Rationale |
|-------|--------|-----------|
| **Language** | Python 3.14 | LLM ecosystem, async support, MCP SDK availability |
| **Web framework** | FastAPI | Async, WebSocket support, auto-generated OpenAPI docs |
| **LLM abstraction** | LiteLLM | Provider-agnostic (OpenAI, Anthropic, Ollama, etc.) |
| **MCP client** | `mcp` (Python SDK) | Official MCP client library |
| **Message queue** | Local Redis | Pub/sub, consumer groups, persistent streams — managed as a local subprocess |
| **Database** | SQLite (via aiosqlite) | Zero-config for single-node; migrate to Postgres if needed |
| **Scheduler** | APScheduler 4.x | Async-native, persistent job store, cron expressions |
| **HTTP client** | httpx | Async, HTTP/2, timeout handling |
| **Config** | YAML + Pydantic | Human-readable config, validated at startup |
| **Secrets** | Env vars + encrypted DB storage | Service account creds encrypted at rest |
| **Logging** | structlog | Structured JSON logs, easy to parse and query |
| **Frontend** | React + TypeScript | Component-based, WebSocket support, rich ecosystem |
| **Frontend styling** | Tailwind CSS | Utility-first, rapid UI development |
| **Process manager** | systemd or Docker | Restart on failure, log capture |
| **Dependency mgmt** | uv | Fast, reliable Python package management |

> **Storage Abstraction:** SQLite is used for persistent storage on-prem (task registry, conversation history, memory layers, config). The storage layer will be abstracted behind an interface so the server harness can use Postgres or another database. The planned approach is **SQLAlchemy Core** (not the full ORM) — portable query generation across SQLite and Postgres without ORM ceremony. **Alembic** will handle schema migrations.

---

## Project Structure

```
open-porsche-runner/
├── docs/
│   ├── PLAN.md                        # This document
│   ├── SETUP.md                       # Setup & deployment guide
│   └── MCP_GUIDE.md                   # How to register and use MCP servers
│
├── src/
│   └── runner/
│       ├── __init__.py
│       ├── main.py                    # Entry point — boots all services
│       ├── config.py                  # Pydantic config models, YAML loader
│       │
│       ├── api/
│       │   ├── __init__.py
│       │   ├── app.py                 # FastAPI application factory
│       │   ├── routes/
│       │   │   ├── __init__.py
│       │   │   ├── workflows.py       # CRUD for workflows
│       │   │   ├── accounts.py        # CRUD for service accounts
│       │   │   ├── mcp_registry.py    # CRUD for MCP server definitions
│       │   │   ├── prompts.py         # CRUD for prompt library
│       │   │   ├── hooks.py           # Webhook ingress endpoints
│       │   │   ├── health.py          # Health & status endpoints
│       │   │   └── events.py          # Event log queries
│       │   ├── websocket.py           # WebSocket handlers for real-time UI
│       │   └── middleware.py          # Logging, auth, error handling
│       │
│       ├── core/
│       │   ├── __init__.py
│       │   ├── workflow.py            # Workflow model, state machine
│       │   ├── events.py              # AgentEvent schema
│       │   ├── agent.py               # Agent session (supervisor + worker)
│       │   ├── approvals.py           # Approval workflow manager
│       │   └── memory.py             # Context management, compression
│       │
│       ├── runtime/
│       │   ├── __init__.py
│       │   ├── engine.py              # Workflow Runtime Engine
│       │   ├── supervisor.py          # Supervisor agent loop
│       │   ├── worker.py              # Worker agent loop
│       │   ├── router.py              # Event router (system queues → workflow queues)
│       │   └── scheduler.py           # APScheduler setup, poller management
│       │
│       ├── mcp/
│       │   ├── __init__.py
│       │   ├── registry.py            # MCP server registry
│       │   ├── connection.py          # MCP client connection manager
│       │   └── tools.py               # Tool surfacing, filtering, discovery
│       │
│       ├── comms/
│       │   ├── __init__.py
│       │   ├── base.py                # CommunicationChannel ABC
│       │   ├── slack.py               # Slack implementation
│       │   ├── teams.py               # Teams implementation
│       │   └── webchat.py             # Built-in web chat (WebSocket)
│       │
│       ├── accounts/
│       │   ├── __init__.py
│       │   ├── models.py              # ServiceAccount model
│       │   ├── encryption.py          # Credential encryption/decryption
│       │   └── manager.py             # Account CRUD, validation
│       │
│       ├── queue/
│       │   ├── __init__.py
│       │   ├── backend.py             # QueueBackend ABC + RedisQueueBackend
│       │   └── notifications.py       # WebSocket notification helpers
│       │
│       └── db/
│           ├── __init__.py
│           ├── database.py            # SQLite/async DB setup
│           ├── models.py              # SQLAlchemy or raw models
│           └── migrations.py          # Schema migrations
│
├── ui/
│   ├── package.json
│   ├── tsconfig.json
│   ├── src/
│   │   ├── App.tsx
│   │   ├── main.tsx
│   │   ├── components/
│   │   │   ├── Dashboard.tsx
│   │   │   ├── WorkflowBuilder.tsx
│   │   │   ├── WorkflowDetail.tsx
│   │   │   ├── MCPRegistry.tsx
│   │   │   ├── ServiceAccounts.tsx
│   │   │   ├── PromptLibrary.tsx
│   │   │   ├── EventLog.tsx
│   │   │   └── WebChat.tsx
│   │   ├── hooks/
│   │   │   ├── useWebSocket.ts
│   │   │   └── useWorkflow.ts
│   │   └── api/
│   │       └── client.ts
│   └── public/
│
├── config/
│   ├── config.example.yaml            # Example configuration
│   └── prompts/
│       ├── code-reviewer.md           # Example: code review agent prompt
│       ├── triage-agent.md            # Example: issue triage agent prompt
│       └── ops-agent.md              # Example: ops/monitoring agent prompt
│
├── mcp-servers/
│   └── README.md                      # Custom MCP server development guide
│
├── tests/
│   ├── conftest.py
│   ├── test_runtime/
│   │   ├── test_engine.py
│   │   ├── test_supervisor.py
│   │   └── test_router.py
│   ├── test_mcp/
│   │   ├── test_registry.py
│   │   └── test_connection.py
│   ├── test_api/
│   │   ├── test_workflows.py
│   │   └── test_hooks.py
│   └── test_comms/
│       └── test_slack.py
│
├── mcp-servers/
│   ├── runner-slack-comms/
│   │   ├── pyproject.toml
│   │   └── src/runner_slack_comms/
│   │       ├── __init__.py
│   │       ├── server.py
│   │       └── tools.py
│   ├── runner-teams-comms/
│   │   ├── pyproject.toml
│   │   └── src/runner_teams_comms/
│   │       ├── __init__.py
│   │       ├── server.py
│   │       └── tools.py
│   └── README.md                      # Guide to building custom MCP servers
│
├── scripts/
│   ├── install-service.sh             # systemd service installer
│   └── check-prerequisites.sh         # Docker/dependency checker for make install
│
├── Makefile                           # install, start, stop, dev, logs, status
├── Dockerfile
├── docker-compose.yml                 # App container
├── pyproject.toml
├── .env.example
├── .gitignore
└── README.md
```

---

## Configuration & Secrets

### System Configuration (`config/config.yaml`)

```yaml
# Runtime settings
runtime:
  default_model: "anthropic/claude-sonnet-4-20250514"
  fallback_model: "openai/gpt-4o"
  max_concurrent_workflows: 10
  max_workers_per_workflow: 5
  heartbeat_interval_seconds: 30

# API server
server:
  host: "0.0.0.0"
  port: 8420

# Database
database:
  url: "sqlite+aiosqlite:///data/runner.db"

# Scheduler
scheduler:
  timezone: "America/Chicago"

# Logging
logging:
  level: "INFO"
  format: "json"                   # json | console
  file: "logs/runner.log"          # null for stdout only

# MCP Registry (can also be managed via UI)
mcp_registry:
  - id: "github"
    name: "GitHub"
    transport: "stdio"
    command: "npx"
    args: ["-y", "@modelcontextprotocol/server-github"]
    env_mappings:
      token: "GITHUB_PERSONAL_ACCESS_TOKEN"
    required_account_fields: ["token"]

  - id: "gitlab"
    name: "GitLab"
    transport: "stdio"
    command: "npx"
    args: ["-y", "@modelcontextprotocol/server-gitlab"]
    env_mappings:
      token: "GITLAB_PERSONAL_ACCESS_TOKEN"
      base_url: "GITLAB_API_URL"
    required_account_fields: ["token", "base_url"]

  - id: "slack"
    name: "Slack"
    transport: "stdio"
    command: "npx"
    args: ["-y", "@anthropic/slack-mcp-server"]
    env_mappings:
      bot_token: "SLACK_BOT_TOKEN"
      team_id: "SLACK_TEAM_ID"
    required_account_fields: ["bot_token", "team_id"]
```

### Secrets (`.env`)

```bash
# Encryption key for service account credentials at rest
RUNNER_MASTER_KEY=...

# LLM Providers
OPENAI_API_KEY=sk-...
ANTHROPIC_API_KEY=sk-ant-...

# (Service account credentials are stored encrypted in the database,
#  NOT in this file. Only infrastructure secrets go here.)
```

---

## Setup & Install Experience

### Target Environment

A laptop with PD office VPN access that may have nothing pre-installed beyond macOS. The install process must require minimal prerequisites and guide the user clearly through everything else. (This setup section is specific to the on-prem harness.)

### Prerequisites

| Dependency | Required For | Auto-installed? |
|-----------|-------------|------------------|
| **Docker + Docker Compose** | Production mode (primary path) | No — print install instructions for detected OS, exit if missing |
| **Python 3.14** | Development mode only | No — not needed for Docker mode |
| **Node.js** | Local MCP servers outside Docker | No — not needed for Docker mode |

**Docker mode is the primary path.** It requires only Docker. Everything else (Python, Node, Redis, MCP servers) lives inside containers. Redis runs as a managed subprocess within the harness container — no separate Redis setup needed.

### `make install`

```bash
# 1. Check Docker         → missing? Print install URL for detected OS. Exit 1.
# 2. Check Docker Compose → missing? Print install URL. Exit 1.
# 3. Copy .env.example → .env (if doesn't already exist)
# 4. Prompt: "Enter your Anthropic API key (or press enter to skip):"
# 5. Prompt: "Enter your OpenAI API key (or press enter to skip):"
# 6. Auto-generate RUNNER_MASTER_KEY (random 32-byte base64 key)
# 7. Copy config/config.example.yaml → config/config.yaml (if doesn't exist)
# 8. docker compose build
# 9. Print: "Setup complete. Run 'make start' to begin."
```

### `make start`

```bash
# 1. docker compose up -d
# 2. Wait for health check to pass (poll /health, timeout after 30s)
# 3. Print: "✓ Open Porsche is live at http://localhost:8420"
# 4. Print: "Communication: Slack Socket Mode (outbound only, no inbound infra needed)"
```

### `make dev` (for contributors)

```bash
# 1. Check Python 3.14 and uv → install uv if missing
# 2. uv sync (install Python dependencies)
# 3. npm install (in ui/ directory)
# 4. Start FastAPI with hot reload (uvicorn --reload)
# 5. Start Vite dev server (npm run dev)
# 6. Print: "Dev server at http://localhost:8420 (API) + http://localhost:5173 (UI)"
```

### Other Make Targets

```bash
make stop      # docker compose down
make restart   # docker compose restart runner
make logs      # docker compose logs -f runner
make status    # curl http://localhost:8420/status | jq
make test      # uv run pytest (uses FakeRedisQueueBackend, no external deps)
```

---

## Observability & Monitoring

### Structured Logging

Every event, decision, and action is logged as structured JSON via `structlog`:

```json
{
  "timestamp": "2025-01-15T14:30:00Z",
  "level": "info",
  "event": "workflow.action_executed",
  "workflow_id": "wf_abc123",
  "workflow_name": "Code Review Agent",
  "agent_type": "supervisor",
  "source_event": "github.pull_request.opened",
  "action": "mcp.github.create_pull_request_review",
  "duration_ms": 1250,
  "llm_model": "claude-sonnet-4-20250514",
  "tokens_used": 2400,
  "approval_policy": "notify"
}
```

### Health & Status Endpoints

| Endpoint | Purpose |
|----------|---------|
| `GET /health` | Basic liveness check |
| `GET /status` | Detailed: workflow states, queue depths, MCP connections, uptime |
| `GET /api/events?workflow_id=...&limit=50` | Event log with filtering |
| `GET /api/workflows/{id}/actions` | Action log for a specific workflow |
| `WebSocket /ws/workflow/{id}` | Real-time event stream for UI |

### Monitoring Strategy

1. **Logs** — Structured JSON to stdout + optional file, captured by systemd/Docker
2. **Health checks** — External monitor (or cron) hits `/health`
3. **Workflow heartbeats** — Each supervisor posts periodic status to its communication channel
4. **Daily digests** — Configurable daily summary: "Today I processed N events, took M actions, encountered K errors"
5. **Alert on anomalies** — If a workflow hasn't processed events for N hours, or if error rate spikes, notify via communication channel

---

## Security Considerations

- **Credential encryption** — Service account credentials encrypted at rest with `RUNNER_MASTER_KEY`. Decrypted only when injected into MCP server processes.
- **Webhook verification** — Every webhook source has its own signature/secret verification.
- **MCP process isolation** — Each MCP server runs as a separate process with only its own credentials in the environment.
- **LLM prompt safety** — External input (webhook payloads, user messages) is sanitized before inclusion in LLM prompts. Tool calling is structured, not free-form.
- **Approval gates** — Destructive actions require human approval. Configurable per tool.
- **Rate limiting** — Configurable caps on actions per time window, per workflow and globally.
- **Network access** — Web UI and API are accessible on the local/office network only. Restrict access as appropriate for your environment.
- **Audit trail** — Every event, decision, and action is logged with full context. Immutable action log.
- **No credential exposure** — Credentials never appear in logs, API responses, or the Web UI.

---

## Development Phases

### Phase 1: Foundation

> **Goal:** A single-threaded agent loop with Slack integration, MCP tools, LLM reasoning, memory, and a task registry. `make install && make start` just works.

- [ ] Project scaffolding (`pyproject.toml`, directory structure, config loading)
- [ ] `Makefile` with `install`, `start`, `stop`, `dev`, `logs`, `status` targets
- [ ] `check-prerequisites.sh` (Docker check, guided install instructions, exit if missing)
- [ ] Local Redis setup (managed as a child process by the harness)
- [ ] `QueueBackend` abstraction + `RedisQueueBackend` + `FakeRedisQueueBackend` for tests
- [ ] Redis stream operations (publish, consume via consumer groups, XACK acknowledgment)
- [ ] SQLite database setup with async access (via SQLAlchemy Core + aiosqlite)
- [ ] Alembic migration framework
- [ ] `AgentEvent` schema and event routing
- [ ] Event router with subscription index (`source + event_type` → workflow list, filter evaluation)
- [ ] MCP Registry (load from config, manage server definitions, surface tool descriptions)
- [ ] MCP Connection Manager (spawn per-workflow stdio servers, inject credentials, list tools)
- [ ] MCP health monitoring (periodic heartbeat, auto-restart on crash with backoff, max retry limit)
- [ ] Tool discovery and surfacing/filtering logic (with descriptions)
- [ ] Built-in system tools (memory tools: `search_history`, `remember`, `recall`, `get_recent_actions`)
- [ ] Unified tool routing: built-in tools vs. MCP tools, transparent to the LLM
- [ ] Service Account model with encryption at rest
- [ ] Agent session with LiteLLM integration and MCP tool calling
- [ ] LLM error handling (retry with backoff, fallback model, pause on total failure)
- [ ] Single-threaded agent loop (consume from queue, reason, act)
- [ ] Task registry with composable building block stages
- [ ] Three-layer context window management:
  - [ ] Layer 1: Active context with sliding window and rolling summary
  - [ ] Layer 2: Session history persistence to database
  - [ ] Layer 3: Context compaction at token threshold (~70–80% capacity)
- [ ] Workflow model and state machine (`draft → running → paused → stopped`)
- [ ] Workflow Runtime Engine (start/stop workflows, manage lifecycle, crash recovery on restart)
- [ ] Webhook ingress (`POST /hooks/{source}`) with deduplication
- [ ] Agent task endpoint (`POST /api/queue/enqueue`) for external system integration
- [ ] Communication channel abstraction + Slack implementation (bidirectional correspondence)
- [ ] Admin interface (TUI) — built-in, always available, no external dependencies
- [ ] Skill routing: explicit (API events) and implicit (human chat, LLM decides)
- [ ] `runner-slack-comms` custom MCP server (send_message, send_rich_blocks, read_messages, react)
- [ ] Structured logging with structlog
- [ ] Health check endpoint
- [ ] FastAPI app with workflow CRUD API routes
- [ ] Docker Compose (app + Redis containers)
- [ ] Dockerfile with Python + Node.js (for npx-based MCP servers)
- [ ] Basic README and setup docs

### Phase 2+: Candidate Items

> **Loosely defined — shaped by Phase 1 learnings.** Phase 2 priorities will emerge from real usage. The items below are candidates, not commitments.

**Concurrency & Architecture:**

- [ ] Supervisor / worker agent architecture (sub-agent concurrency)
- [ ] Agent hierarchy enforcement (max depth, max concurrent workers, max total sessions)
- [ ] Worker timeout and lifecycle management
- [ ] Supervisor → worker spawning, monitoring, and result integration

**Web UI:**

- [ ] React project scaffolding (Vite + TypeScript + Tailwind)
- [ ] Dashboard screen (workflow list, status overview)
- [ ] Workflow Builder screen (prompt, MCP selection, tool surfacing, triggers, event subscriptions)
- [ ] Workflow Detail screen (live event stream, action log, controls)
- [ ] MCP Registry management screen
- [ ] Service Accounts management screen
- [ ] WebSocket integration for real-time updates
- [ ] Web Chat component (built-in communication channel via WebSocket)
- [ ] Prompt Library (save, tag, version system prompts)

**Additional Adapters & Integrations:**

- [ ] `runner-teams-comms` custom MCP server
- [ ] Teams communication channel implementation
- [ ] Additional messaging platform adapters

**Scheduling & Automation:**

- [ ] Poller daemon with state diffing
- [ ] APScheduler integration for cron triggers and poller scheduling
- [ ] Cron engine for scheduled agent tasks

**Templates & Configuration:**

- [ ] Workflow Templates: save from running workflow, create from scratch, export/import YAML
- [ ] Bundled starter templates (Code Review Agent, Issue Triage Agent, Daily Standup Summarizer)
- [ ] Hot reconfiguration: add/remove event subscriptions on a running workflow

**Hardening & Operations:**

- [ ] Context reconstruction (search + inject historical context on demand)
- [ ] Semantic search over session history (embedding-based)
- [ ] Graceful shutdown (drain queues, finish in-flight work, stop MCP servers cleanly)
- [ ] Rate limiting per workflow and globally
- [ ] Prometheus metrics endpoint
- [ ] Integration test suite with mocked MCP servers and `FakeRedisQueueBackend`
- [ ] Cost tracking (LLM token usage per workflow, per agent session)
- [ ] systemd service installer
- [ ] Comprehensive deployment documentation

---

## Open Questions

### Decided

1. **Skills repo** → DECIDED: Separate Git repo, organized by job function at top level (`developer/`, `developer-manager/`, `architect/`, `program-planner/`, etc.).

2. **LLM selection** → DECIDED: Configurable via platform config. On-prem MVP starts with a single model (Anthropic Claude). Model switching and fallback will come later.

3. **Approval boundaries** → DECIDED: Human approval required before merging code. Repository platforms (GitHub, GitLab) provide native control gates (branch protection, required reviews) that enforce this.

4. **Cross-conversation memory** → DECIDED: Auto-learn is configurable per deployment. Works well for some models, not others. Default off for MVP; enable per-skill when validated.

5. **Multi-team isolation** → DECIDED: The harness has its own credentials, provided to it at setup. Each deployment is single-tenant. Multi-team isolation is a server-runtime concern.

6. **Cost management** → DECIDED: Track token usage from the start (log every LLM call with token counts). Cost budgets and alerting come in a later phase.

### Still Open

7. **MCP connection pooling** — Some (not all) MCP servers could support shared instances with request-level credential injection. Worth exploring as a resource optimization for high-workflow-count deployments, but non-trivial and server-dependent. Park for now.

8. **Workflow-to-workflow communication** — Can one workflow trigger or send data to another? e.g., a triage workflow routes an issue to a specialized code review workflow. Interesting but not needed yet. The event routing system could support this naturally — a workflow could publish events that other workflows subscribe to.

9. **Semantic search for memory** — Should Layer 2 session history support embedding-based semantic search in addition to keyword search? More accurate recall but requires an embedding model and vector storage. Could be Phase 4.

10. **OneDrive transcriber integration** — Currently a separate project. Should it become an MCP server, a built-in daemon, or stay separate? Depends on learnings from the first use case.

---

*Last updated: 2025-07-15*
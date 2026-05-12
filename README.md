# Open Porsche

**Open Porsche Agentic Harness** — An on-prem autonomous workflow orchestration platform powered by LLM agents.

## What is this?

Open Porsche is a platform that hosts a persistent, always-on AI agent. You talk to it through Slack (or other messaging platforms). It manages tasks, responds to events, and uses tools like Jira, GitLab, and Whisper to get work done. Sometimes you ask it to do things. Sometimes it acts on its own — triggered by hooks, cron schedules, or other events. It remembers context across conversations and tasks.

**The agent is always available.** You can chat with it about anything — ask it to create Jira tickets, check on a task it's working on, or just discuss architecture. Tasks and conversations are loosely coupled: any conversation can create, check on, or steer any task.

## Three Products

| Product | What | Status |
|---|---|---|
| **Skills Repo** | Declarative skill definitions — portable across harnesses, organized by job function | Planned (separate repo) |
| **On-Prem Agent Harness** | Runtime on a laptop with VPN access — this project | **Active development** |
| **Server Runtime Harness** | Cloud-hosted version — same skills, different deployment | Future (after on-prem learnings) |

## First Use Case: Meeting Notes → Jira Tickets

1. The [OneDrive Transcriber](./onedrive-transcriber/) daemon auto-transcribes a standup meeting recording
2. A hook triggers the Open Porsche harness
3. The agent summarizes the meeting and posts to a Slack channel
4. The agent suggests Jira ticket drafts
5. A human approves → the agent creates the tickets
6. The agent returns to idle, waiting for the next event

## Interaction Patterns

These blend naturally — a conversation can shift between patterns at any time.

- **Human-Driven** — Human leads, agent assists. Chat about meeting notes, planning, ticket creation.
- **Agent-Driven** — Agent leads, human reviews. Autonomous coding from a Jira ticket, code review style.

## Tech Stack (On-Prem)

| Layer | Technology |
|---|---|
| Language | Python 3.14 |
| API | FastAPI |
| Queue | SQLite-backed (polling) |
| Database | SQLite |
| LLM | LiteLLM (provider-agnostic) |
| Tools | MCP (Model Context Protocol) |
| Communication | Slack Socket Mode (MVP) — configurable |

## Project Structure

```
.
├── .agents/docs/
│   ├── PLAN.md                    # Full project plan
│   └── open-porsche-runner-deck.md # Marp slide deck
├── onedrive-transcriber/          # Teams meeting transcriber daemon (separate tool)
└── README.md                      # This file
```

## Documentation

- **[Project Plan](.agents/docs/PLAN.md)** — Full architecture, design decisions, and development phases
- **[Slide Deck](.agents/docs/open-porsche-runner-deck.html)** — Presentation for team discussions (open in browser)

## Status

🏗️ **Ideation & planning phase.** We're finalizing architecture and building the Phase 1 foundation: Slack bot, conversation model, skill loader, and the meeting-to-jira workflow.

## License

Internal — Porsche Digital

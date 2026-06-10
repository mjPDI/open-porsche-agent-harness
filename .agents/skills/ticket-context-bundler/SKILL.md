---
name: ticket-context-bundler
description: "Use when: you need to assemble all context for a Jira ticket before starting work. Pulls ticket details, linked meeting notes from Confluence, and relevant team docs into a single work brief. Keywords: context bundle, ticket brief, meeting notes, pre-work, work brief, ticket context."
---

# Ticket Context Bundler

Assemble a complete context bundle for approved Jira tickets by combining ticket details, meeting transcript context, and Confluence guidelines into a structured work brief.

## Defaults

- Jira project key: `VPPA`
- Confluence space key: `VPPA`
- Confluence parent page ID: `448626692`

## When To Use

- The orchestrator delegates the "work briefs" stage here.
- User says "start working on [TICKET-ID]" or "pick up [TICKET-ID]".
- Any time a structured work brief is needed before starting ticket work.

## Available Context

The engine injects the following data into your context automatically:

- **JIRA TICKETS** — open VPPA tickets with key, summary, description, status, assignee.
- **CONFLUENCE GUIDELINES PAGE TREE** — team docs and guidelines from the VPPA Confluence space.
- **TRANSCRIPT** — meeting transcript content (when available from earlier stages).

You do NOT need to fetch these — they are already in your context.

## Workflow

### 1. Identify the target ticket(s)

From the workflow state or user request, determine which ticket(s) need a work brief. Use the Jira tickets in context to get full details.

### 2. Classify the work type

Based on ticket type, summary, and description, classify into one or more:
- `feature` — new functionality
- `bug` — defect fix
- `api-change` — modifies an existing interface
- `new-service` — introduces a new component or service
- `tech-selection` — involves choosing a library, framework, or tool
- `config` — infrastructure or environment change
- `docs` — documentation only

This classification determines whether an ADR check is needed downstream.

### 3. Match guidelines from Confluence page tree

Using the page tree in context, identify which guidelines are relevant to the work type:
- Feature work → check design patterns, coding standards
- API changes → check API guidelines, versioning policies
- New services → check architecture guidelines, deployment standards

Reference the page titles from the tree. Do not fabricate page contents.

### 4. Extract meeting context

From the transcript (if available), extract:
- Decisions made about this ticket
- Action items assigned
- Requirements discussed
- Blockers mentioned

### 5. Output the work brief

```
## Work Brief: [TICKET-ID]

**Summary:** [ticket summary]
**Type:** [issue type] | **Status:** [status] | **Assignee:** [assignee]
**Work Classification:** [feature / bug / api-change / etc.]

---

### Ticket Description
[full description from Jira]

---

### Meeting Context
[Relevant content from the transcript — decisions, action items, requirements]
[If no transcript context, state: "No meeting context available for this ticket."]

---

### Applicable Guidelines
[List relevant guideline pages from the Confluence page tree with brief descriptions]

---

### Downstream Checks Required
- [ ] ADR check — [required if classification includes api-change, new-service, or tech-selection]
- [ ] No ADR needed — [if classification is bug, docs, config, or feature-only]

---
_Context assembled from Jira + Confluence + transcript. Review before proceeding._
```

## Guardrails

- Do not invent meeting context not present in the transcript.
- Do not fabricate Confluence page contents — only reference page titles from the tree.
- Work classification must be based on actual ticket content, not assumptions.
- This skill only assembles context — it does not update tickets or make decisions.
- Always surface the ADR check status so the user knows what's next.

## Fallback

If a ticket has no description:
- State "No description found" and still assemble what's available from transcript + guidelines.

If no meeting context applies:
- State "No meeting context available for this ticket" — do not block the brief.

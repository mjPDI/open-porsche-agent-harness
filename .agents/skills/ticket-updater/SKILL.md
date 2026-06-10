---
name: ticket-updater
description: "Use when: you want to update a Jira ticket based on standup, progress notes, or blocker mentions from a meeting transcript or direct input. Does not require a ticket ID — will infer the ticket from context. Keywords: standup, blocker, progress update, add comment, update ticket, blocked on, finished, in progress, status update, daily update."
---

# Ticket Updater

Given a standup transcript or a direct statement about work progress, identify the relevant Jira ticket(s), determine what needs to be updated, and apply the changes after user confirmation.

No ticket ID required — the skill will infer the match from context.

## Defaults

- Jira site: `https://porsche-vehicle.atlassian.net`
- Cloud ID: `7acb2e2a-5c92-41cb-8a1d-3e00fc691dd4`
- Project key: `VPPA`
- Default assignee filter: `712020:646f493e-eff0-49cf-9f73-c9418ff00628`

## When To Use

- User mentions a blocker, progress update, or status change in conversation or transcript
- User says "I'm blocked on X", "I finished Y", "waiting on Z"
- Standup transcript comes in and needs to be reflected in Jira
- User wants to log a comment or update a field without running the full workflow
- Direct input: "update my ticket about the API work, I'm blocked on ADR approval"

## When NOT To Use

- New requirements or acceptance criteria changes → use `workflow-orchestrator`
- Full meeting with multiple tickets and new user stories → use `workflow-orchestrator`
- First time populating a ticket description → use `confluence-transcript-publisher`

## Required Tools

- `mcp_my-mcp-server2_searchJiraIssuesUsingJql` to fetch open tickets for matching
- `mcp_my-mcp-server2_getJiraIssue` to read full ticket details for confirmation
- `mcp_my-mcp-server2_editJiraIssue` to update fields (only after user approval)
- `mcp_my-mcp-server2_addComment` to add progress notes as comments (only after user approval)
- `read_file` if input is a transcript file rather than direct input

## Update Types

The skill handles these update types:

| What you say | Update type | Jira field / action |
|---|---|---|
| "I'm blocked on X" | Blocker | Add comment + flag blocker in notes |
| "Waiting on X" | Dependency blocker | Add comment with dependency noted |
| "Finished X" / "Done with X" | Progress | Status transition + comment |
| "In progress on X" | Status update | Status transition to In Progress |
| "Made progress on X" | Progress note | Add comment |
| "X is resolved" / "unblocked" | Blocker resolved | Add comment clearing blocker |
| "Need to discuss X" | Flag for discussion | Add comment + flag |

---

## Workflow

### 1. Parse the input

Accept either:
- A direct statement from the user in conversation
- A standup `.txt` transcript from `transcriptions/` folder

Extract all update signals:
- Blocker mentions: "blocked", "waiting on", "can't proceed", "depends on"
- Progress mentions: "finished", "done", "completed", "in progress", "working on", "started"
- Resolution mentions: "unblocked", "resolved", "approved", "merged"
- People or teams mentioned as dependencies
- Specific technical terms (ADR, PR, review, deployment, etc.)

### 2. Fetch open tickets for matching

- Query: `project = VPPA AND status != Done AND assignee = [default assignee] ORDER BY updated DESC`
- Retrieve: `key`, `summary`, `description`, `status`, `labels`, `components`
- Build a match index from ticket summaries and descriptions

### 3. Match update signals to tickets

For each extracted update signal, score tickets by relevance:

**Strong match signals (use these first):**
- Ticket summary contains the same technical term mentioned (e.g. "ADR", "API", specific feature name)
- Ticket is currently `In Progress` and user mentions progress on that topic
- Ticket has a blocker comment already and user mentions resolution

**Weaker match signals (use as tiebreakers):**
- Ticket labels or components match the topic
- Ticket was recently updated (active work)
- Epic or parent ticket matches the topic

**Confidence levels:**
- `High` — one ticket clearly matches, strong signal overlap
- `Medium` — 2-3 possible tickets, need user to confirm which one
- `Low` — no clear match, ask user directly

### 4. Present matches for confirmation

For each update signal, present the proposed match:

```
## Proposed Ticket Update

**You said:** "blocked on ADR approval"
**Update type:** Blocker

**Matched ticket:** VPPA-42 — [ticket summary]
**Confidence:** High / Medium / Low
**Why I matched this:** [ticket is In Progress, summary mentions ADR work]

**Proposed update:**
> 🚧 Blocker: Waiting on ADR approval before proceeding.
> — [today's date], standup

1. ✅ Yes, update VPPA-42 with this
2. 🔄 Different ticket — [user specifies which one]
3. ✏️  Update the wording
4. ⏭️  Skip this one
```

- Present each update signal individually — do not batch
- For `Medium` or `Low` confidence, show the top 2-3 candidate tickets and ask user to pick
- Never apply an update without explicit confirmation on that specific update

### 5. Apply approved updates

**For blocker / progress comments:**
- Use `addComment` with a structured comment:
```
🚧 **Blocker:** [blocker description]
📅 Date: [today's date]
📝 Source: [standup / direct input]
```

**For progress notes:**
```
✅ **Progress:** [what was completed or updated]
📅 Date: [today's date]
📝 Source: [standup / direct input]
```

**For status transitions:**
- Use `editJiraIssue` to update the `status` field
- Only transition to statuses that are valid for the current status
- If transition is invalid, add a comment instead and flag it to the user

**For blocker resolution:**
```
✅ **Blocker resolved:** [what was resolved]
📅 Date: [today's date]
```

### 6. Confirm what was updated

After all approved updates are applied:

```
## Update Summary

✅ VPPA-42 — Blocker comment added
✅ VPPA-38 — Status updated to In Progress
⏭️  VPPA-51 — Skipped by user

Done. [N] tickets updated.
```

---

## Guardrails

- Never update a ticket without explicit per-update user confirmation
- Never guess on a `Low` confidence match — always ask the user to identify the ticket
- Do not transition ticket status unless the user explicitly confirms the status change
- Do not modify ticket description or acceptance criteria — use `workflow-orchestrator` for that
- Comments are additive only — never edit or delete existing comments
- Always include the date and source in every comment for traceability
- If input mentions another person's work (not the default assignee), flag it — do not update other people's tickets without user explicitly confirming

## Fallback

If no tickets match an update signal:
- Report: "I couldn't find a ticket matching '[what you said]' — which ticket did you mean?"
- Do not skip silently

If `addComment` or `editJiraIssue` fails:
- Return the error and present the full comment text so the user can add it manually

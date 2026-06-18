---
name: workflow-orchestrator
description: "Use when: you want to run the full end-to-end workflow from a meeting transcript through to a ready-to-review work brief. Coordinates all other skills in sequence with human approval gates at each stage. Keywords: full workflow, orchestrate, start workflow, run workflow, process transcript, end to end, pipeline."
---

# Workflow Orchestrator

Run the full meeting-to-work-brief pipeline in sequence. Each stage has a human approval gate — the workflow stops and waits at every gate before proceeding. Nothing is pushed, updated, or executed without explicit user confirmation.

## Execution Mode

This skill runs in **single-stage mode** — each invocation executes ONLY the current stage, outputs the result, and stops at the next gate. It does NOT run multiple stages in one pass.

- Check the `workflow_state` in the context to determine which stage to execute
- If no state exists, start at Route Detection
- Execute ONLY that one stage, produce its output, then present the gate options and STOP
- The user's next message will advance the workflow

---

## Route Detection — Run This First

Before starting any pipeline, classify the transcript or input type:

**Standup / progress update** — route to `ticket-updater` instead of full pipeline:
- Short transcript (standup, daily sync)
- Input contains: "blocked", "waiting on", "finished", "in progress", "made progress", "unblocked"
- No new requirements, acceptance criteria, or user stories present
- User directly says "update my ticket" or "log a blocker"

**Full meeting** — run the full pipeline below:
- Longer meeting with requirements discussion
- New features, acceptance criteria, or decisions being made
- Multiple tickets being scoped or planned
- User says "process the transcript" or "run the workflow"

**Unsure — ask the user:**
```
Is this a standup/progress update or a full meeting with new requirements?

1. 📋 Standup / progress update — just update ticket statuses and blockers
2. 📝 Full meeting — process for new requirements and work briefs
```

---

## Skills Coordinated (in order)

1. `confluence-transcript-publisher` — reads and summarizes the transcript
2. *(Gate 1 — transcript review)*
3. Confluence push — publishes approved transcript to team space
4. `confluence-transcript-publisher` — matches transcript to Jira tickets, proposes description updates
5. *(Gate 2 — ticket update review)*
6. `ticket-context-bundler` — assembles full context bundle per approved ticket
7. `guidelines-resolver` — pulls applicable guidelines from guidelines space
8. `adr-checker` — checks for existing ADRs or flags missing ones
9. *(Gate 3 — work brief review)*
10. *(Gate 4 — ADR gate, if triggered)*

---

## Workflow

### Stage 1 — Read and summarize transcript

- Find the latest `.txt` file in `transcriptions/`
- Read the full content
- Produce a structured summary:

```
## Transcript Summary

**File:** [filename]
**Date:** [date if detectable from content]
**Duration / approximate length:** [word count or time markers]

### Key Topics Discussed
- [Topic 1]
- [Topic 2]

### Decisions Made
- [Decision 1]
- [Decision 2]

### Action Items
- [Action item] — [owner if mentioned]

### Tickets Referenced
- [TICKET-ID or topic] — [brief context]

### Quality Notes
- [Flag any sections that were unclear, cut off, or hard to parse]
```

---

### ⛔ GATE 1 — Transcript Review

**Stop here. Present the summary to the user and ask:**

```
Does this transcript look correct?

1. ✅ Looks good — proceed to Confluence push
2. ✏️  I want to modify something — [user describes what to change]
3. 🔁 Re-run transcription — transcript needs to be regenerated
4. ❌ Cancel — stop the workflow
```

- Do not proceed until the user selects option 1
- If option 2: apply the requested modifications to the summary and re-present at Gate 1
- If option 3: stop and instruct the user to re-run the transcription skill, then restart this workflow
- If option 4: stop completely

---

### Stage 2 — Push transcript to Confluence

- Only runs after Gate 1 approval
- Publish the approved transcript summary to the team space in Confluence
- Use the meeting date and topic as the page title
- Confirm the page URL to the user before continuing

---

### Stage 3 — Match transcript to Jira tickets

- Run the ticket-matching logic from `confluence-transcript-publisher`
- Query open VPPA tickets
- For each ticket with relevant transcript content, show the proposed description update in diff format
- Group by: updates to unfilled templates / updates to already-populated descriptions

---

### ⛔ GATE 2 — Ticket Update Review

**Stop here. For each proposed ticket update, ask:**

```
[TICKET-ID] — [summary]

Current description: [current]
Proposed update: [proposed diff]

1. ✅ Apply this update
2. ✏️  Apply with modifications — [user describes changes]
3. ⏭️  Skip this ticket
```

- Process each ticket individually — do not batch approve without showing each one
- Only call `editJiraIssue` for tickets the user explicitly approves
- After all tickets are processed, confirm how many were updated

---

### Stage 4 — Assemble work briefs

- For each ticket that was updated or approved at Gate 2, run `ticket-context-bundler`
- This pulls: full ticket details, meeting context from Confluence, linked team docs
- Then run `guidelines-resolver` — fetch page tree from guidelines space, select and read relevant pages
- Then run `adr-checker` — check for existing ADRs relevant to the ticket's work classification
- Compile everything into a work brief per ticket

---

### ⛔ GATE 3 — Work Brief Review

**Stop here. Present the full work brief and ask:**

```
## Work Brief Ready: [TICKET-ID]

[full brief from ticket-context-bundler]
[guidelines summary from guidelines-resolver]
[ADR check result from adr-checker]

Is this brief correct and complete before work begins?

1. ✅ Brief looks good — bot can start work
2. ✏️  Something is missing or wrong — [user describes]
3. ⏭️  Skip this ticket for now
```

- Do not allow the bot to start work until option 1 is selected
- If option 2: address the gap (re-run a skill, add context manually) and re-present the brief

---

### ⛔ GATE 4 — ADR Gate (conditional)

**This gate activates automatically if `adr-checker` returns "New ADR required" or "ADR needs update"**

**Stop here before any work on the ticket. Present:**

```
⚠️  ADR Required for [TICKET-ID]

[adr-checker output — decision area, what's missing or needs updating]

1. ✅ Draft the ADR now — run adr-drafter
2. ⏭️  Proceed without ADR — I accept the risk (requires explicit confirmation)
3. ❌ Block this ticket — do not start work
```

- If option 1: run `adr-drafter`, present the draft for approval, publish to Confluence, then return to Gate 3
- If option 2: log that the user acknowledged the missing ADR and proceed — include a note in the work brief
- If option 3: mark the ticket as blocked and move to the next one

---

## Guardrails

- **Never skip a gate** — every gate is a hard stop regardless of how confident the agent is
- **Never batch approve** — each ticket and each brief must be reviewed individually
- **Never start work** without Gate 3 clearance
- **Never push to Confluence** without Gate 1 clearance
- **Never update Jira** without Gate 2 clearance
- If the user is unresponsive or unclear, default to stopping — do not interpret silence as approval
- Always show the user which stage the workflow is currently in

## State Tracking

At each stage, display the current workflow status:

```
Workflow Status
───────────────────────────────
[✅] Stage 1 — Transcript read
[✅] Gate 1  — Transcript approved
[✅] Stage 2 — Pushed to Confluence
[✅] Stage 3 — Jira tickets matched
[⏳] Gate 2  — Awaiting ticket review (3 of 5 reviewed)
[ ]  Stage 4 — Work briefs
[ ]  Gate 3  — Work brief review
[ ]  Gate 4  — ADR check (if needed)
───────────────────────────────
```

## Fallback

If any skill fails mid-workflow:
- Report which stage failed and why
- Offer to retry that stage or skip it
- Never silently continue past a failed stage
- Preserve all work completed up to the failure point

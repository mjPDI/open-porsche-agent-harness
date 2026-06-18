---
name: confluence-transcript-publisher
description: "Use when: you need to match a meeting transcript against Jira tickets and propose description updates. Keywords: transcript analysis, meeting notes, Jira description update, ticket template, VPPA board, match tickets."
---

# Transcript-to-Jira Ticket Matcher

Analyze meeting transcripts against open Kanban tickets and propose updates to ticket descriptions using the user story template.

## Defaults

- Jira project key: `VPPA`
- Transcript folder: `transcriptions/`

## When To Use

- User wants to match transcript content against Jira tickets.
- User wants to fill in user story template placeholders from meeting discussion.
- The orchestrator delegates the "match tickets" stage here.

## Available Context

The engine injects the following data into your context automatically:

- **TRANSCRIPT** — the latest `.txt` transcript content (with filename).
- **JIRA TICKETS** — open VPPA tickets with key, summary, description, status, assignee.

You do NOT need to fetch these — they are already in your context.

## Workflow

### 1. Analyze transcript for ticket relevance

Parse the transcript into key topics, decisions, action items, and status updates. For each open ticket in context, assess whether the transcript provides content to fill or update the template fields:

- **Title:** infer from the ticket summary and transcript discussion
- **As a / I want to / So that:** derive the user story from transcript context
- **Acceptance Criteria:** extract concrete criteria from decisions, requirements, or goals
- **Priority / Story Points:** only fill if explicitly discussed
- **Dependencies:** note any mentioned blockers or dependent tickets
- **Notes:** include relevant transcript context (meeting name, date, key discussion points)
- **Definition of Done:** derive from acceptance criteria or explicit statements

### 2. Detect new tickets needed

Identify action items or new work that do NOT match any existing open ticket:
- Phrases like "we need a ticket for...", "new story:", "action item:"
- Discussed work with a clear owner but no existing ticket

For each new ticket, propose:
- **Summary:** concise title from the discussion
- **Issue type:** Task, Story, or Bug
- **Description:** pre-filled user story template

### 3. Present proposed updates

For each ticket with relevant content, show:
- The ticket key and summary
- What from the transcript applies
- The **proposed updated description** (diff format if possible)
- Whether it's filling placeholders or updating existing content

### 4. Output action blocks for approved updates

After user approval, output action blocks:

```update_ticket
{"key": "VPPA-123", "description": "the full updated description in markdown"}
```

For new tickets, output:

```proposed_tickets
[{"summary": "title", "type": "Task|Story|Bug", "description": "pre-filled template"}]
```

## Description Template Reference

Tickets use this template structure. Replace only `[bracketed placeholders]` with transcript-derived content:

```
**Title:** [Short, descriptive title of the user story]

**As a** [type of user or role],
**I want to** [goal or feature],
**So that** [benefit or reason].

**Acceptance Criteria:**

1. [First criterion]
2. [Second criterion]
3. [Third criterion, and so on]

**Additional Information:**

* **Priority:** [High/Medium/Low]
* **Story Points:** [Estimated effort]
* **Attachments:** [Any relevant files, mockups, or links]
* **Dependencies:** [Any other stories, tasks, or external factors]
* **Notes:** [Any extra notes or context]

**Definition of Done:**

* [What needs to be true for this story to be considered done]
```

## Guardrails

- Do not invent facts not present in the transcript.
- Only fill template fields where the transcript provides clear information.
- Leave placeholders intact if insufficient context — do not guess.
- For populated descriptions, only update fields where transcript adds meaningful new info.
- Preserve existing filled-in content — append or refine, never overwrite accurate data.
- Include transcript source (meeting name and date) in the Notes field.

## Fallback

If no tickets match the transcript content:
1. Report that no matches were found.
2. Still check for new ticket proposals from action items.

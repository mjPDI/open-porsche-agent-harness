---
name: jira-user-story-template-creator
description: "Use when: you need to create a Jira user story that follows the PMT User Story Template from Confluence page 168722637. Keywords: user story template, PMT template, Jira story, acceptance criteria, happy path."
---

# Jira User Story Template Creator

Create Jira user stories using the PMT Confluence User Story Template.

## Template Source

- Confluence space key: `PMT`
- Template page ID: `168722637`
- Template URL: `https://porsche-vehicle.atlassian.net/wiki/spaces/PMT/pages/168722637/User+Story+Template`

## Defaults

- Jira project key: `VPPA`

## When To Use

- User asks to create a Jira story from a standardized template.
- User asks for story content that must match PMT conventions.
- The orchestrator proposes new tickets and user approves creation.
- You need to ensure Description includes user goal, benefit, happy path, acceptance criteria, out-of-scope, and analysis.

## Available Context

The engine injects the following data into your context automatically:

- **JIRA TICKETS** — open VPPA tickets (for reference to avoid duplicates).
- **TRANSCRIPT** — meeting content (when creating stories from meeting discussion).

You do NOT need to fetch these — they are already in your context.

## Workflow

1. Gather story inputs from user (or infer from transcript context).
   - Title
   - As a / I want / So that
   - Happy path: Given / When / Then
   - Acceptance criteria list (minimum 3 if user can provide)
   - Out of scope items
   - Analysis notes

2. Build description from PMT template using the exact section layout below.

3. Present the proposed ticket to the user for approval:
   - Show the summary (title)
   - Show the full description
   - Ask user to confirm or modify before creation

4. Output a `proposed_tickets` action block for the engine to create:

```proposed_tickets
[{"summary": "ticket title", "type": "Story", "description": "full template description in markdown"}]
```

5. After user approves, the engine creates the ticket and reports back the key and URL.

## Output Template (Description Body)

```
## Mandatory Custom Fields

SW Component | <value>

Issue Type | <Change request or New Implementation>

## Description Field

As a <type of user>

I want <goal or action>

So that <benefit or reason>

**Happy path**

Given <initial state or precondition>

When <user performs main action>

Then <expected result>

**Acceptance Criteria:**

- [ ] AC 1: <criterion>
- [ ] AC 2: <criterion>
- [ ] AC 3: <criterion>

**Out of scope:**

- <OoS item>

**Analysis:**

<feasibility, impact, dependencies, and related context>
```

## Guardrails

- Do not invent requirements or acceptance criteria not provided by the user.
- If information is missing, ask for it explicitly before outputting the proposed_tickets block.
- Preserve the section order from the PMT template.
- Keep acceptance criteria testable and specific.
- Check existing JIRA TICKETS in context to avoid creating duplicates.

## Fallback

If the user provides incomplete information:
1. Ask for the missing fields explicitly.
2. Do not output a proposed_tickets block until minimum fields are filled (title, user story, at least 1 acceptance criterion).

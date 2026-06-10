---
name: adr-drafter
description: "Use when: a new architectural decision needs to be documented, or an existing ADR needs to be updated. Drafts a new ADR using ticket context, guidelines, and meeting notes, then waits for user approval before publishing to Confluence. Keywords: ADR, draft ADR, architecture decision record, new ADR, update ADR, document decision."
---

# ADR Drafter

Draft a new Architecture Decision Record (ADR) or amend an existing one, using context from the current ticket, relevant guidelines, and any meeting notes. Always requires user approval before publishing to Confluence.

## Defaults

<!-- - Confluence team space key: `[YOUR_TEAM_SPACE_KEY]`
- ADR parent page title: `[YOUR_ADR_SECTION_TITLE]`
- ADR naming convention: `ADR-[next number]: [short title]`
- ADR status on creation: `Proposed` -->

## When To Use

- `adr-checker` determines no ADR exists for a decision and blocks work
- `adr-checker` determines an existing ADR needs updating due to changed context
- User explicitly asks to draft or update an ADR

## Required Tools

- `mcp_confluence_getChildPages` to determine next ADR number
- `mcp_confluence_getPage` to read existing ADR if amending
- `mcp_confluence_createPage` to publish new ADR (only after user approval)
- `mcp_confluence_updatePage` to amend existing ADR (only after user approval)

## Workflow

### 1. Gather inputs
Collect from the current session context:
- Ticket details (from `ticket-context-bundler`)
- Work classification and decision area (from `adr-checker`)
- Relevant guidelines (from `guidelines-resolver`)
- Meeting notes context (from `ticket-context-bundler`)
- If amending: full text of the existing ADR

### 2. Determine next ADR number (new ADRs only)
- Fetch child pages under ADR parent page
- Find the highest existing ADR number
- Increment by 1 for the new ADR

### 3. Draft the ADR

Use this template:

```markdown
# ADR-[number]: [Short descriptive title]

**Date:** [today's date]
**Status:** Proposed
**Ticket:** [TICKET-ID] — [ticket summary]
**Deciders:** [list names/roles if known from meeting context, otherwise leave blank for user to fill]

---

## Context

[Describe the situation and forces at play. Why does this decision need to be made now?
Reference the ticket, any meeting discussions, and any constraints from guidelines.]

## Decision

[State the decision clearly and directly. "We will use X" not "We are considering X".]

## Rationale

[Explain why this decision was made. What criteria were used?
Reference any guidelines that informed this decision.]

## Alternatives Considered

### [Alternative 1]
- **Description:** [what it is]
- **Rejected because:** [specific reason]

### [Alternative 2]
- **Description:** [what it is]
- **Rejected because:** [specific reason]

## Consequences

**Positive:**
- [Benefit 1]
- [Benefit 2]

**Negative / Trade-offs:**
- [Trade-off 1]
- [Trade-off 2]

**Risks:**
- [Risk 1 and mitigation]

## Compliance

[List any guidelines from the guidelines space this ADR aligns with or references.]

## Review Date

[Set a review date if this decision is time-sensitive or technology may change — otherwise "None"]
```

### 4. For amendments to existing ADRs
- Preserve the original ADR content
- Add an `## Amendment — [date]` section at the bottom
- Document: what changed, why the original context no longer applies, what the updated decision is
- Change status from `Accepted` to `Amended`
- Do not delete or rewrite the original decision — the history must be preserved

### 5. Present draft to user
- Show the full draft ADR
- Highlight any sections left blank that need user input (deciders, alternatives if not inferable)
- Ask for approval, modifications, or rejection before publishing

### 6. Publish only after explicit approval
- On approval: create or update the Confluence page under the ADR parent
- Report the URL of the published ADR
- Confirm work on the originating ticket can now proceed

## Guardrails

- Never publish an ADR without explicit user approval
- Do not invent alternatives that weren't discussed — if you can't identify real alternatives, leave placeholders and flag them
- Status must always be `Proposed` on creation — never `Accepted` (that's a human decision)
- Preserve existing ADR content when amending — append, never overwrite
- The ADR must reference the originating ticket for traceability
- If key information is missing (context, rationale), flag the gaps rather than filling them with assumptions

## Fallback

If Confluence publish fails:
- Return the full ADR markdown to the user so they can publish manually
- Do not block ticket work indefinitely — note that ADR needs manual publishing and allow user to decide whether to proceed

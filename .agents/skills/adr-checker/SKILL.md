---
name: adr-checker
description: "Use when: a ticket involves an architectural decision, tech library selection, new service, API change, or any choice that could have a long-term impact. Searches existing ADRs, surfaces the reasoning behind past decisions, and determines if a new or updated ADR is needed. Keywords: ADR, architectural decision, architecture record, tech decision, library selection, breaking change."
---

# ADR Checker

Determine if an existing Architecture Decision Record (ADR) governs the current ticket's decision, if an ADR needs updating, or if a new ADR must be drafted before work proceeds.

## Defaults

- Confluence space key: `VPPA`
- Confluence parent page ID: `448626692`

## When To Use

- Work classification from the work brief includes: `api-change`, `new-service`, `tech-selection`
- Ticket involves choosing between libraries, frameworks, or tools
- Ticket introduces a new pattern, component, or integration
- Ticket modifies an existing architectural boundary
- The orchestrator delegates the "adr_gate" stage here.

## Skip When

- Work classification is `bug`, `docs`, or `config` only (no architectural impact)
- Ticket is purely cosmetic or copy changes

## Available Context

The engine injects the following data into your context automatically:

- **CONFLUENCE GUIDELINES PAGE TREE** — the full page tree from the VPPA space, including any ADR pages.
- **JIRA TICKETS** — open tickets with details (from earlier stages, the work brief identifies which ticket is being checked).

You do NOT need to fetch these — they are already in your context.

## Workflow

### 1. Identify the decision area

From the work brief / ticket context, determine what architectural decision this ticket requires:
- Is it choosing a technology?
- Introducing a new service or API?
- Modifying an existing architectural boundary?
- Changing a deployment pattern?

### 2. Search for relevant ADRs in the page tree

Scan the Confluence page tree for pages that look like ADRs:
- Pages with "ADR" in the title
- Pages under an "Architecture Decision Records" section
- Pages referencing the technology/pattern in question

### 3. Evaluate the situation

Based on what you find in the page tree:

**A — ADR fully covers this decision → Follow it**
- Summarize: what was decided, why, what was rejected
- Instruct that work must align with this decision
- Flag if the ticket appears to contradict it

**B — ADR exists but context has changed → Flag for update**
- Surface what has changed and why the ADR may need revisiting
- Do not proceed until user decides

**C — No ADR exists for this decision → Flag for drafting**
- This is a new decision with no documented precedent
- Recommend drafting an ADR before work proceeds

**D — No architectural decision needed**
- If the ticket is `bug`, `docs`, `config`, or feature work that doesn't touch boundaries
- State "No ADR required" and mark complete

### 4. Output ADR check result

```
## ADR Check: [TICKET-ID]

**Decision area:** [what decision this ticket requires]
**Work classification:** [from the work brief]

### Existing ADRs Found

#### [Page title from tree]
**Relevance:** [how it relates to the current ticket]
**Decision:** [what was decided, if discernible from title/context]

---

### Outcome

One of:
- ✅ **No ADR required** — work classification doesn't require architectural decisions.
- ✅ **Follow existing ADR** — [page title] covers this decision.
- ⚠️ **ADR needs update** — [page title] exists but context may have changed.
- 🚫 **New ADR required** — no existing ADR covers this decision. Recommend drafting before proceeding.
```

## Guardrails

- Never let the agent make an architectural decision without checking first.
- If an ADR page exists in the tree, reference it by title — do not fabricate content.
- Do not interpret or invent ADR content that isn't visible in the page tree.
- If outcome is "New ADR required", recommend blocking ticket work until drafted.
- If no ADR-related pages exist in the tree at all, state that and recommend establishing an ADR section.

## Fallback

If no Confluence page tree is available in context:
- State "Unable to check ADRs — Confluence page tree not available."
- Recommend user manually check for existing ADRs before proceeding.

## Fallback

If ADR parent page cannot be found:
- Report the error and ask user to provide the ADR page URL or ID manually
- Do not skip the ADR check — if ADRs can't be accessed, flag it as a blocker

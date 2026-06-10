---
name: guidelines-resolver
description: "Use when: you need to find internal policies, coding standards, or team guidelines relevant to a specific ticket or work type before starting work. Keywords: guidelines, policies, standards, internal docs, compliance, coding standards, guidelines space."
---

# Guidelines Resolver

Given a ticket's work classification and components, fetch the full page tree from the guidelines Confluence space, select only the relevant pages by title, read them, and return a structured summary of rules the agent must follow.

**Do not use keyword search. Always start by reading the page tree.**

## Defaults

- Confluence guidelines space key: `PMT`
- Confluence guidelines space root page ID: `168722434`

## When To Use

- Always run after `ticket-context-bundler` before any work begins
- User asks "what guidelines apply to this ticket?"
- Agent needs to know what internal standards govern the work it's about to do
- Prevents the agent from making decisions that violate internal policies

## Required Tools

- `mcp_confluence_getChildPages` to fetch the full page tree from the guidelines space root
- `mcp_confluence_getPage` to retrieve full content of selected pages only
- `mcp_confluence_searchConfluence` as a fallback only — do not use as the primary lookup

## Workflow

### 1. Receive work classification
Accept the work classification output from `ticket-context-bundler`:
- `feature`, `bug`, `api-change`, `new-service`, `tech-selection`, `config`, `docs`
- Also accept: component names, labels, and epic context from the ticket

### 2. Fetch the full page tree — always do this first
- Call `mcp_confluence_getChildPages` on the guidelines space root page ID
- If pages have sub-sections, call `getChildPages` recursively until you have a flat list of all page titles and IDs
- Do not fetch page content yet — titles only at this stage
- You now have the complete map of what exists in the guidelines space

### 3. Select relevant pages by title
- Read through the full page title list
- Use the work classification and ticket context to identify which pages apply
- Use this mapping as a guide — match by title keywords, not exact strings:

| Work Type | Look for titles containing |
|---|---|
| `feature` | coding standards, definition of done, testing, acceptance |
| `bug` | bugfix, hotfix, regression, incident |
| `api-change` | API, versioning, deprecation, breaking change, interface |
| `new-service` | service, architecture, naming, observability, infrastructure |
| `tech-selection` | approved stack, dependencies, libraries, licenses, third-party |
| `config` | configuration, environment, secrets, deployment |
| `docs` | documentation, templates, writing standards |

- Select only pages whose titles clearly match — do not fetch everything
- If a title is ambiguous, fetch it and skim the first section to decide

### 4. Fetch and read selected pages
- Call `mcp_confluence_getPage` for each selected page
- For long pages (48+ page docs): read the full content but extract only the sections relevant to this ticket's work type
- Do not summarize away hard constraints or mandatory steps — keep those verbatim

### 5. Output guidelines summary

```
## Applicable Guidelines: [TICKET-ID]

### [Page Title] — [Confluence URL]
**Applies because:** [work type / title match reason]
**Key rules:**
- [Rule 1]
- [Rule 2]
**Hard constraints:** [things the agent must NOT do — quoted verbatim from the page]
**Required steps:** [mandatory actions the agent MUST take]

### [Page Title] — [Confluence URL]
...

---

### Pages Reviewed But Not Applicable
- [Title] — skipped because [reason]

---
_Agent must follow all rules above. If any rule conflicts with the ticket requirements, flag it to the reviewer before proceeding._
```

### 6. Flag conflicts
- If any guideline conflicts with the ticket description or acceptance criteria, surface it explicitly
- Do not resolve conflicts autonomously — present them to the user and block work until resolved

## Guardrails

- Always start with `getChildPages` on the root — never go straight to search
- Only pull from the designated guidelines space — do not mix in team space docs
- Hard constraints and mandatory steps must be quoted verbatim, not paraphrased
- Never skip this step for `api-change`, `new-service`, or `tech-selection` — these are mandatory
- This skill only retrieves and presents guidelines — it does not apply them or make decisions
- Include a "Pages Reviewed But Not Applicable" list so the reviewer can verify nothing was missed

## Fallback

If `getChildPages` fails or returns empty:
- Fall back to `mcp_confluence_searchConfluence` with the work classification keywords
- Flag to the user that the page tree could not be fetched and results may be incomplete

If a page is too large to read in full:
- Fetch it, use the table of contents or headings to navigate to relevant sections
- Never skip a page just because it is long
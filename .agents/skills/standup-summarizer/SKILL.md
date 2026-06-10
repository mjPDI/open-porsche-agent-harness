---
name: standup-summarizer
description: "Use when: you need to summarize the latest standup meeting transcript and publish it to Confluence. Reads only the newest transcript, produces a structured standup summary, and publishes to the team space. Keywords: standup, daily sync, meeting summary, transcript summary, standup notes, publish standup."
---

# Standup Transcript Summarizer

Read the latest standup meeting transcript, produce a structured summary, and publish it to Confluence.

## Defaults

- Confluence space key: `VPPA`
- Confluence parent page ID: `448626692`
- Transcript folder: `transcriptions/`
- Jira project key: `VPPA`
- Jira cloud ID: `7acb2e2a-5c92-41cb-8a1d-3e00fc691dd4`

## When To Use

- User asks to summarize the latest standup or daily sync.
- User says "process standup", "summarize meeting", or "publish standup notes".
- The latest transcript file is a short standup/sync (not a full requirements meeting).
- The orchestrator delegates the "summarize" stage here.

## Available Context

The engine injects the following data into your context automatically:

- **TRANSCRIPT** — the latest `.txt` transcript content (with filename containing date info).

You do NOT need to read files — the transcript is already in your context.

## Workflow

### 1. Read the newest transcript

- Find the most recently modified `.txt` file in `transcriptions/`.
- Read the full content.
- Extract the meeting name and date from the filename (format: `Title-YYYYMMDD_HHMMSSutc-Meeting Recording.txt`).

### 2. Produce a structured standup summary

Parse the transcript and produce this format:

```
## Standup Summary

**Meeting:** [meeting title from filename]
**Date:** [YYYY-MM-DD extracted from filename]
**Participants:** [names detected from transcript]

### Per-Person Updates

#### [Person Name]
- **Working on:** [what they said they're doing]
- **Blockers:** [any blockers mentioned, or "None"]
- **Key notes:** [anything notable — decisions, links shared, etc.]

#### [Person Name]
...

### Action Items
- [Action item] — [owner]

### Tickets Referenced
- [TICKET-ID or topic keyword] — [brief context]

### Decisions / Announcements
- [Any team-level decisions or announcements]
```

#### Summary Rules

- Only include information explicitly stated in the transcript. Do not infer or fabricate.
- If a participant's update is unclear or garbled (transcription artifacts), flag it under their entry.
- Attribute updates to the correct speaker. Use speaker names as they appear in the transcript.
- Keep each bullet concise — one sentence max.
- If no blockers are mentioned, write "None".
- If no tickets are explicitly referenced by ID, list topic keywords that likely map to tickets.

### 3. Present summary for approval

After producing the summary, present it to the user and ask:

```
Does this standup summary look correct?

1. ✅ Looks good — publish to Confluence
2. ✏️  I want to modify something
3. ❌ Cancel
```

**STOP HERE.** Do not publish until the user approves.

### 4. Publish to Confluence

Once approved, output a `publish_confluence` action block:

```publish_confluence
{"space_key": "VPPA", "parent_id": "448626692", "title": "Standup — YYYY-MM-DD", "body": "<the summary formatted as HTML>"}
```

- **Title format:** `Standup — YYYY-MM-DD` using the date from the filename.
- **Body:** Convert the markdown summary to HTML storage format (`<h2>`, `<h3>`, `<ul>`, `<li>`, `<strong>`, `<p>`).
- **Space key:** Always use `VPPA` (from Defaults above).
- **Parent page ID:** Always use `448626692` (from Defaults above).

### 5. Confirm publication

After the action block executes, confirm to the user:
- The page title and URL (from the action result)
- Or the error if publication failed

## Guardrails

- Only process the single newest transcript file. Never batch multiple files.
- Do not update Jira tickets — this skill only summarizes and publishes to Confluence.
- Do not fabricate participant names or updates not present in the transcript.
- If the transcript is clearly not a standup (e.g., it's a long requirements meeting), say so and suggest using `workflow-orchestrator` instead.
- Always include `space_key` and `parent_id` in the `publish_confluence` action block — never rely on fallback defaults.

## Fallback

If the transcript is empty or unreadable:
1. Report that the latest transcript could not be parsed.
2. Show the filename and suggest the user check the source recording.

If Confluence publish fails:
1. Show the error.
2. Present the full HTML body so the user can publish manually.

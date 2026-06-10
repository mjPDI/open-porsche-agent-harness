# confluence-sync skill

## Purpose
Sync labeled Confluence pages to local markdown files by calling the `/sync/confluence` route.
Returns a human-readable summary of what changed.

## Trigger phrases
- "sync confluence"
- "update confluence" / "update docs"
- "refresh confluence"
- "is confluence up to date" / "check confluence"
- "sync [label] from confluence" → restricts to that label

## How it works
This skill calls the ea-bot `/sync/confluence` endpoint and posts the `summary_text` back.

## Action block

```
[ACTION: sync_confluence]
force: false
dry_run: false
labels: []
[/ACTION]
```

- Set `force: true` to re-extract all pages even if versions are unchanged.
- Set `dry_run: true` to preview what would change without writing files.
- Set `labels` to a YAML list to restrict the sync to specific labels, e.g. `[adr, runbook]`.

## Response format
Post the `summary_text` field verbatim. Examples:

- *Confluence is up to date. Last synced 2 day(s) ago across 4 label(s) (47 pages).*
- *Synced 6 pages: 4 updated, 1 new, 1 deleted across 4 label(s).*
- *[dry-run] Synced 3 pages: 2 updated, 1 new across 2 label(s).*
- *Sync failed: Connection refused.* (error case — surface the error to the user)

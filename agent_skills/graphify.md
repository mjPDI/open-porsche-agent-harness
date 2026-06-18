# Graphify — Codebase Knowledge Graph

This project has a pre-built knowledge graph in `graphify-out/graph.json`. Use it to answer questions about the codebase structure, relationships, and architecture.

## Quick Start

Before using any command, resolve the Python interpreter:

```bash
PYTHON=$(cat graphify-out/.graphify_python 2>/dev/null || echo python3)
```

## Commands

### Query the graph (BFS by default)

```bash
$PYTHON -m graphify query "your question here"
# DFS traversal (trace a specific path):
$PYTHON -m graphify query "your question" --dfs
# Cap answer length:
$PYTHON -m graphify query "your question" --budget 1500
```

### Explain a node

```bash
$PYTHON -m graphify explain "NodeName"
```

### Shortest path between two concepts

```bash
$PYTHON -m graphify path "ConceptA" "ConceptB"
```

### Graph stats

```bash
$PYTHON -m graphify stats
```

## Key Files

| File | Purpose |
|------|---------|
| `graphify-out/graph.json` | Full knowledge graph (nodes, edges, communities) |
| `graphify-out/GRAPH_REPORT.md` | Human-readable summary and audit trail |
| `graphify-out/graph.html` | Interactive visualization |

## When to Use

- **Any question about codebase structure, architecture, or relationships** → `query`
- **"What is X?" or "How does X work?"** → `explain`
- **"How are X and Y connected?"** → `path`
- **Need an overview** → read `graphify-out/GRAPH_REPORT.md`

## Rebuilding

```bash
# Incremental update (only changed files):
$PYTHON -m graphify update
# Full rebuild:
# Use /graphify from the project root (see ~/.claude/skills/graphify/SKILL.md)
```

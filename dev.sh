#!/usr/bin/env bash
set -euo pipefail

# Dev startup script — builds the web UI and starts the FastAPI harness.
# UI is served at http://localhost:8000/ui/
# API is at http://localhost:8000/

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

echo "==> Building web UI..."
(cd web && npm run build)

echo ""
echo "==> Starting harness..."
echo "    UI:  http://localhost:8000/"
echo "    API: http://localhost:8000/harness-api-v1/"
echo ""

exec uv run uvicorn src.main:app --reload --reload-dir src

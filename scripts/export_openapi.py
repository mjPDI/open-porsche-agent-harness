"""Export the OpenAPI spec to docs/openapi.json.

Usage:
    uv run python scripts/export_openapi.py
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

# Ensure tests/CI can run this without copilot-api or Slack
os.environ.setdefault("SKIP_COPILOT_API", "1")
os.environ.setdefault("SQLITE_DB_PATH", ":memory:")

# Add project root to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.main import app


def main() -> None:
    spec = app.openapi()
    out = Path(__file__).resolve().parent.parent / "docs" / "openapi.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(spec, indent=2) + "\n")
    print(f"OpenAPI spec written to {out}")


if __name__ == "__main__":
    main()

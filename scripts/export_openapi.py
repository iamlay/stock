"""Export StockLab FastAPI OpenAPI schema for iOS contract code generation."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
API_DIR = ROOT / "apps" / "api"
for entry in (str(ROOT), str(API_DIR)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from app.main import app


def main() -> int:
    parser = argparse.ArgumentParser(description="Export FastAPI OpenAPI JSON schema")
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "docs" / "openapi-v1.json",
        help="Destination path for OpenAPI JSON file",
    )
    args = parser.parse_args()

    schema = app.openapi()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(schema, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    path_count = len(schema.get("paths", {}))
    print(f"Exported OpenAPI {schema.get('openapi')} ({path_count} paths) -> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

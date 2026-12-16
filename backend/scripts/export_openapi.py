"""Export FastAPI OpenAPI JSON schema for frontend type generation."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from app.main import create_app


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--out", default=None, help="Optional file path to write UTF-8 JSON without BOM"
    )
    args = parser.parse_args()
    app = create_app()
    payload = json.dumps(app.openapi(), indent=2)
    if args.out:
        Path(args.out).write_text(payload + "\n", encoding="utf-8")
    else:
        print(payload)


if __name__ == "__main__":
    main()

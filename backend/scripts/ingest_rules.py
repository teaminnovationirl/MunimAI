"""CLI script to ingest a rules corpus manifest and chunks into PostgreSQL."""

from __future__ import annotations

import argparse
from pathlib import Path

from app.core.config import PROJECT_ROOT, get_settings
from app.core.logging import configure_logging, get_logger
from app.db.session import get_session_factory
from app.rag.ingest import ingest_manifest

logger = get_logger(__name__)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Ingest rules corpus into rules_docs & rules_chunks"
    )
    parser.add_argument(
        "--manifest",
        default="tests/fixtures/rules_corpus/manifest.yaml",
        help="Path to manifest.yaml (relative to repo root or backend/)",
    )
    parser.add_argument("--force", action="store_true", help="Re-chunk unchanged files too")
    args = parser.parse_args()

    settings = get_settings()
    configure_logging(settings.log_level)

    cand = Path(args.manifest)
    if not cand.is_file():
        cand = PROJECT_ROOT / "backend" / args.manifest
    if not cand.is_file():
        cand = PROJECT_ROOT / args.manifest
    if not cand.is_file():
        raise FileNotFoundError(f"Manifest not found: {args.manifest}")

    session_factory = get_session_factory(settings.database_url)
    with session_factory() as db:
        res = ingest_manifest(db, cand, force=args.force)
        db.commit()
    logger.info("rules_corpus_ingested", manifest=str(cand), **res)


if __name__ == "__main__":
    main()

"""CLI script to download official Tatoeba exports and build the local FTS5 index.

Usage:
    python scripts/import_tatoeba.py
    python scripts/import_tatoeba.py --no-eng --min-popularity 2
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.tatoeba_service import (
    build_tatoeba_index_from_files,
    download_tatoeba_exports,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Download & index offline Tatoeba corpus (SQLite FTS5).")
    parser.add_argument("--force-download", action="store_true", help="Re-download bz2 archives even if cached.")
    parser.add_argument("--no-eng", action="store_true", help="Skip English fallback translations.")
    parser.add_argument("--min-popularity", type=int, default=1, help="Minimum link count (default: 1).")
    args = parser.parse_args()

    def log(msg: str) -> None:
        print(f"[tatoeba] {msg}", flush=True)

    paths = download_tatoeba_exports(
        include_eng=not args.no_eng,
        force=args.force_download,
        progress_cb=log,
    )
    status = build_tatoeba_index_from_files(
        deu_path=paths["deu"],
        ukr_path=paths.get("ukr"),
        eng_path=paths.get("eng"),
        links_path=paths.get("links"),
        min_popularity=args.min_popularity,
        progress_cb=log,
    )
    log(
        f"READY: {status['total_sentences']} sentences "
        f"(<= B1: {status['b1_or_lower']}, UK: {status['with_uk']}, EN: {status['with_en']}, "
        f"size: {status['db_size_mb']} MB)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

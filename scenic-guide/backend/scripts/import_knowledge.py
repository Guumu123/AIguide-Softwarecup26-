from __future__ import annotations

import argparse
import sys
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from app.services.store import store  # noqa: E402


SUPPORTED = {".txt", ".md", ".csv", ".docx", ".xlsx"}


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Import景区资料 into the local knowledge index."
    )
    parser.add_argument(
        "--source",
        default=str(BACKEND_ROOT.parents[1] / "知识库" / "示范景区公开资料包"),
    )
    parser.add_argument("--doc-type", default="景区资料")
    parser.add_argument(
        "--include-data-tables",
        action="store_true",
        help="Also index analytics workbooks; skipped by default to keep retrieval focused.",
    )
    args = parser.parse_args()
    source = Path(args.source)
    if not source.is_dir():
        raise SystemExit(f"source directory not found: {source}")

    imported = 0
    skipped = 0
    for path in sorted(source.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in SUPPORTED:
            continue
        if "行为分析" in path.name and not args.include_data_tables:
            print(f"SKIP {path.name} (analytics workbook)")
            continue
        if store.find_document_by_filename(path.name):
            skipped += 1
            print(f"SKIP {path.name} (already indexed)")
            continue
        document = store.add_document(
            filename=path.name,
            doc_type=args.doc_type,
            mime_type="application/octet-stream",
            content=path.read_bytes(),
        )
        imported += 1
        print(
            f"OK   {path.name} status={document['status']} "
            f"chunks={document['chunk_count']}"
        )
    print(f"imported={imported} skipped={skipped}")


if __name__ == "__main__":
    main()

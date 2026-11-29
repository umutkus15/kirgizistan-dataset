#!/usr/bin/env python
"""Ham veri ve işlenmiş çıktı sayaçlarını raporlar.

Kullanım:
    python scripts/report_stats.py
    python scripts/report_stats.py --json
"""

from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.lib.config import project_path, setup_console  # noqa: E402
from scripts.lib.manifest import Manifest  # noqa: E402


def collect() -> dict:
    manifest = Manifest()
    entries = manifest.entries()

    by_domain: collections.Counter[str] = collections.Counter()
    by_doctype: collections.Counter[str] = collections.Counter()
    by_ext: collections.Counter[str] = collections.Counter()
    total_bytes = 0
    for entry in entries:
        domain = "stat.gov.kg"
        url = entry.url.lower()
        if "cbd.minjust.gov.kg" in url:
            domain = "cbd.minjust.gov.kg"
        elif "mkk.gov.kg" in url:
            domain = "mkk.gov.kg"
        by_domain[domain] += 1
        by_doctype[entry.doc_type] += 1
        by_ext[entry.ext or "(yok)"] += 1
        total_bytes += entry.bytes

    raw_dir = project_path("data/raw")
    raw_files = (
        [p for p in raw_dir.rglob("*") if p.is_file() and p.name != "_manifest.jsonl"]
        if raw_dir.exists()
        else []
    )

    corpus_root = project_path("data/corpus_md")
    corpus: dict[str, int] = {}
    if corpus_root.exists():
        for sub in ("admin_units", "legal", "agency", "stat"):
            folder = corpus_root / sub
            if folder.exists():
                corpus[sub] = sum(1 for _ in folder.rglob("*.md"))

    jsonl = project_path("data/processed/kirgizistan_raw.jsonl")
    records = 0
    record_types: collections.Counter[str] = collections.Counter()
    if jsonl.exists():
        with jsonl.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                records += 1
                try:
                    record_types[json.loads(line).get("doc_type", "?")] += 1
                except json.JSONDecodeError:
                    pass

    return {
        "manifest_entries": len(entries),
        "raw_files_on_disk": len(raw_files),
        "raw_bytes": total_bytes,
        "by_domain": dict(by_domain.most_common()),
        "by_doc_type": dict(by_doctype.most_common()),
        "by_extension": dict(by_ext.most_common()),
        "jsonl_records": records,
        "jsonl_doc_types": dict(record_types.most_common()),
        "corpus_md": corpus,
        "corpus_md_total": sum(corpus.values()),
    }


def main(argv: list[str] | None = None) -> int:
    setup_console()
    parser = argparse.ArgumentParser(description="Kırgızistan veri seti — sayaç raporu")
    parser.add_argument("--json", action="store_true", help="JSON olarak yazdır")
    args = parser.parse_args(argv)

    stats = collect()
    if args.json:
        print(json.dumps(stats, ensure_ascii=False, indent=2))
        return 0

    print(f"Manifest kaydı        : {stats['manifest_entries']}")
    print(f"Diskteki ham dosya    : {stats['raw_files_on_disk']}")
    print(f"Ham veri boyutu       : {stats['raw_bytes'] / 1024 / 1024:.1f} MB")
    print()
    print("Alan adına göre:")
    for key, value in stats["by_domain"].items():
        print(f"  {key:24s} {value}")
    print()
    print("Ham doc_type'a göre:")
    for key, value in stats["by_doc_type"].items():
        print(f"  {key:24s} {value}")
    print()
    print("Uzantıya göre:")
    for key, value in stats["by_extension"].items():
        print(f"  {key:10s} {value}")
    print()
    print(f"JSONL kayıt           : {stats['jsonl_records']}")
    for key, value in stats["jsonl_doc_types"].items():
        print(f"  {key:24s} {value}")
    print()
    print(f"Markdown korpusu      : {stats['corpus_md_total']}")
    for key, value in stats["corpus_md"].items():
        print(f"  {key:12s} {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

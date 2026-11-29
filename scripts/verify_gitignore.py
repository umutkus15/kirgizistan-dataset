#!/usr/bin/env python
""".gitignore kurallarını git olmadan doğrular.

Bu ortamda `git` kurulu değil; bu betik .gitignore semantiğini (son eşleşme
kazanır, `!` ile geri alma, dizin kalıpları, çıplak `*` kalıpları) kullanılan
kurallar kümesi için uygular ve **hangi dosyaların commit'e gireceğini** listeler.

Kullanım:
    python scripts/verify_gitignore.py
    python scripts/verify_gitignore.py --list
"""

from __future__ import annotations

import argparse
import fnmatch
import posixpath
import sys
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
GITIGNORE = PROJECT_ROOT / ".gitignore"

SKIP_DIRS = {".venv", "__pycache__", ".pytest_cache", ".git", "node_modules"}

# Sözleşme: bu yollar MUTLAKA ignore edilmeli
MUST_IGNORE = [
    "data/raw/_manifest.jsonl",
    "data/raw/docx/cbd/4-837.docx",
    "data/corpus_md/legal/4-837.md",
    "data/processed/kirgizistan_raw.jsonl",
    "data/processed/kirgizistan_qa_master.jsonl",
    "data/processed/train.jsonl",
    "data/processed/validation.jsonl",
    "data/processed/test.jsonl",
    "graphify-out/graph.json",
    "graphify-out/graph.html",
    "graphify-out/.graphify_extract.json",
    "logs/fetch_cbd.log",
    ".venv/Scripts/python.exe",
]

# Sözleşme: bu yollar MUTLAKA commit'e girmeli
MUST_TRACK = [
    "README.md",
    "HUGGINGFACE_README.md",
    "requirements.txt",
    "pytest.ini",
    ".gitignore",
    ".gitattributes",
    "config/sources.yaml",
    "schemas/record.py",
    "scripts/fetch_raw.py",
    "scripts/parse_to_jsonl.py",
    "scripts/build_graph.py",
    "scripts/graph_to_qa.py",
    "scripts/build_master_qa.py",
    "scripts/graph_summary.py",
    "scripts/report_stats.py",
    "scripts/verify_gitignore.py",
    "scripts/lib/http.py",
    "scripts/lib/gazetteer.py",
    "scripts/lib/soate.py",
    "scripts/lib/doc.py",
    "scripts/lib/corpus.py",
    "scripts/lib/entity_index.py",
    "scripts/lib/adapters/stat_kg.py",
    "tests/test_schema.py",
    "tests/test_gazetteer.py",
    "tests/test_adapters.py",
    "tests/test_soate.py",
    "tests/test_doc.py",
    "tests/test_build_graph.py",
    "tests/test_graph_qa.py",
    "tests/test_master_qa.py",
    "tests/fixtures/sample.pdf",
    "data/processed/qa_stats.json",
    "data/processed/qa_split_stats.json",
    "graphify-out/GRAPH_SUMMARY.md",
    # Yeniden üretim girdisi: master set bu dosyadan sıfırdan kurulabilmeli
    "data/external/evren_veriseti.jsonl",
]


@dataclass(frozen=True)
class Rule:
    pattern: str
    negate: bool
    dir_only: bool
    has_slash: bool


def load_rules(path: Path) -> list[Rule]:
    rules: list[Rule] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.rstrip()
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        negate = line.startswith("!")
        if negate:
            line = line[1:]
        line = line.strip()
        if not line:
            continue
        dir_only = line.endswith("/")
        if dir_only:
            line = line.rstrip("/")
        rules.append(
            Rule(pattern=line, negate=negate, dir_only=dir_only, has_slash="/" in line)
        )
    return rules


def matches(rule: Rule, rel: str) -> bool:
    """Git semantiğinin kullandığımız alt kümesi."""
    pattern = rule.pattern

    # Dizin kalıbı: kendisi ve tüm alt yolları
    if rule.dir_only or not rule.has_slash and not any(c in pattern for c in "*?["):
        if rel == pattern or rel.startswith(pattern + "/"):
            return True
        # çıplak ad → herhangi bir seviyede dizin
        if not rule.has_slash and f"/{pattern}/" in f"/{rel}/":
            return True
        if not rule.has_slash and rule.dir_only and f"/{pattern}/" in f"/{rel}/":
            return True
        return False

    if rule.has_slash:
        # Yol kalıbı: tam eşleşme veya glob
        if fnmatch.fnmatch(rel, pattern):
            return True
        # `data/processed/*.jsonl` alt dizinlerde de eşleşsin
        return fnmatch.fnmatch(posixpath.basename(rel), pattern) and rel.startswith(
            pattern.rsplit("/", 1)[0] + "/"
        )

    # Çıplak glob (`*.pyc`, `*.log`) → her seviyede dosya adı
    return fnmatch.fnmatch(posixpath.basename(rel), pattern)


def is_ignored(rel: str, rules: list[Rule]) -> bool:
    ignored = False
    for rule in rules:
        if matches(rule, rel):
            ignored = not rule.negate
    return ignored


def walk_project() -> list[str]:
    paths: list[str] = []
    for path in PROJECT_ROOT.rglob("*"):
        rel = path.relative_to(PROJECT_ROOT).as_posix()
        if any(part in SKIP_DIRS for part in rel.split("/")[:-1]):
            continue
        if path.is_file():
            paths.append(rel)
    return sorted(paths)


def human_size(num: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if num < 1024 or unit == "GB":
            return f"{num:.1f} {unit}" if unit != "B" else f"{num} B"
        num /= 1024
    return f"{num:.1f} GB"


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass

    parser = argparse.ArgumentParser(description=".gitignore sözleşmesini doğrula")
    parser.add_argument("--list", action="store_true", help="Commit'e girecek dosyaları listele")
    args = parser.parse_args(argv)

    rules = load_rules(GITIGNORE)
    failures: list[str] = []

    # 1) Zorunlu ignore
    for rel in MUST_IGNORE:
        if not is_ignored(rel, rules):
            failures.append(f"IGNORE EDİLMELİ ama değil: {rel}")

    # 2) Zorunlu takip
    for rel in MUST_TRACK:
        if is_ignored(rel, rules):
            failures.append(f"COMMIT'E GİRMELİ ama ignore: {rel}")

    # 3) Gerçek ağaç üzerinde tarama
    files = walk_project()
    tracked = [rel for rel in files if not is_ignored(rel, rules)]
    ignored = [rel for rel in files if is_ignored(rel, rules)]

    tracked_bytes = sum(
        (PROJECT_ROOT / rel).stat().st_size
        for rel in tracked
        if (PROJECT_ROOT / rel).exists()
    )
    ignored_bytes = sum(
        (PROJECT_ROOT / rel).stat().st_size
        for rel in ignored
        if (PROJECT_ROOT / rel).exists()
    )

    # 4) Commit'e giren büyük ikili/veri dosyası kalmamalı.
    #    Bilinçli istisnalar: test fixture'ları ve küçük yeniden-üretim girdileri.
    small_data_exceptions = {
        "data/external/evren_veriseti.jsonl",  # 95 KB, master setin girdisi
    }
    offenders: list[str] = []
    for rel in tracked:
        size = (PROJECT_ROOT / rel).stat().st_size
        if rel in small_data_exceptions:
            if size > 1_000_000:  # istisna da olsa 1 MB'ı geçmesin
                offenders.append(rel)
            continue
        if rel.startswith("tests/fixtures/"):
            continue
        is_data = rel.endswith(
            (".jsonl", ".docx", ".xlsx", ".xls", ".pdf", ".zip", ".doc")
        )
        if size > 2_000_000 or is_data:
            offenders.append(rel)

    print(f"Kural sayısı        : {len(rules)}")
    print(f"Taranan dosya       : {len(files)}")
    print(f"Commit'e girecek    : {len(tracked)} dosya, {human_size(tracked_bytes)}")
    print(f"Ignore edilecek     : {len(ignored)} dosya, {human_size(ignored_bytes)}")

    if args.list:
        print("\nCommit'e girecek dosyalar:")
        for rel in tracked:
            print(f"  {rel}")

    print("\nSözleşme kontrolleri:")
    print(f"  zorunlu ignore ({len(MUST_IGNORE)}) : "
          f"{'TAMAM' if not any('IGNORE EDİLMELİ' in f for f in failures) else 'HATA'}")
    print(f"  zorunlu takip  ({len(MUST_TRACK)}) : "
          f"{'TAMAM' if not any('COMMIT' in f for f in failures) else 'HATA'}")

    if offenders:
        failures.extend(f"Büyük/veri dosyası commit'e giriyor: {rel}" for rel in offenders)

    if failures:
        print("\nHATALAR:")
        for failure in failures:
            print(f"  - {failure}")
        return 1

    print("\nSonuç: .gitignore sözleşmesi TAMAM.")
    print("  GitHub'a yalnızca kod, testler ve özet raporlar gider;")
    print("  ham veri, korpus ve veri setleri Hugging Face'e aittir.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

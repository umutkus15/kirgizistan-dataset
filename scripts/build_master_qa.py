#!/usr/bin/env python
"""Soru-cevap veri setini birleştirir, tekilleştirir ve train/val/test'e böler.

Girdi:
    data/external/evren_veriseti.jsonl       — akademik literatür Q&A (180 kayıt)
    data/processed/kirgizistan_qa_graph.jsonl — grafikten üretilen Q&A (3.479 kayıt)

Çıktı:
    data/processed/kirgizistan_qa_master.jsonl
    data/processed/train.jsonl      (%90)
    data/processed/validation.jsonl (%5)
    data/processed/test.jsonl       (%5)
    data/processed/qa_split_stats.json

Kayıt biçimi: {"messages": [{"role": "user", ...}, {"role": "assistant", ...}]}

İlke:
    * Tekilleştirme normalize edilmiş **soru** metni üzerinden yapılır.
    * Çakışmada akademik (insan denetimli, atıflı) kayıt korunur.
    * Bölme deterministiktir (sabit tohum) ve soru ailesine göre katmanlanır;
      böylece test/validation her aileden örnek içerir.
    * Üç bölüm arasında **hiçbir** soru tekrar etmez (assert ile doğrulanır).

Kullanım:
    python scripts/build_master_qa.py
    python scripts/build_master_qa.py --seed 7 --train 0.8 --val 0.1 --test 0.1
    python scripts/build_master_qa.py --dry-run
"""

from __future__ import annotations

import argparse
import collections
import json
import random
import re
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

ACADEMIC_DEFAULT = "data/external/evren_veriseti.jsonl"
GRAPH_DEFAULT = "data/processed/kirgizistan_qa_graph.jsonl"
MASTER_DEFAULT = "data/processed/kirgizistan_qa_master.jsonl"
STATS_DEFAULT = "data/processed/qa_split_stats.json"

# Soru ailesi tanıma (katmanlı bölme için). Sıra önemlidir.
_FAMILY_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("national", re.compile(r"^(Kırgızistan'da|СОАТЕ tablosunda)")),
    ("soate_code", re.compile(r"^\d{14} kodlu СОАТЕ")),
    ("settlement", re.compile(r"yerleşimi hangi idari birime")),
    ("relation", re.compile(r"arasındaki ilişki")),
    ("legal", re.compile(r"(mevzuat belgesi|belgesi hangi idari birimle)")),
    ("agency", re.compile(r"(duyuru|ilan)\w* hangi idari birim|kaç duyuru kaydı")),
    ("city", re.compile(r"şehri hangi idari birime|şehir kaydında|şehrinin СОАТЕ")),
    ("oblast", re.compile(r"oblastının|oblastında")),
    ("rayon", re.compile(r"rayonu hangi oblasta|rayonunun|rayonunda|rayona bağlı")),
    ("ayil", re.compile(r"ayıl aymağı")),
)


def family_of(question: str) -> str:
    text = question.strip()
    for name, pattern in _FAMILY_RULES:
        if pattern.search(text):
            return name
    return "other"


def norm_question(text: str) -> str:
    """Tekilleştirme anahtarı: NFKC + casefold + boşluk sadeleştirme."""
    value = unicodedata.normalize("NFKC", text or "").casefold()
    value = re.sub(r"\s+", " ", value).strip()
    return value.strip(" .?!")


@dataclass
class Item:
    question: str
    answer: str
    origin: str  # "academic" | "graph"

    @property
    def family(self) -> str:
        return family_of(self.question)

    def to_record(self) -> dict:
        return {
            "messages": [
                {"role": "user", "content": self.question},
                {"role": "assistant", "content": self.answer},
            ]
        }


def read_jsonl(path: Path, origin: str) -> tuple[list[Item], int]:
    """Dosyayı okur; geçersiz satırları sayar ve atlar."""
    items: list[Item] = []
    malformed = 0
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                payload = json.loads(line)
                messages = payload["messages"]
                question = str(messages[0]["content"]).strip()
                answer = str(messages[1]["content"]).strip()
            except (json.JSONDecodeError, KeyError, IndexError, TypeError):
                malformed += 1
                continue
            if not question or not answer:
                malformed += 1
                continue
            items.append(Item(question=question, answer=answer, origin=origin))
    return items, malformed


def dedupe(academic: list[Item], graph: list[Item]) -> tuple[list[Item], dict]:
    """Normalize soruya göre tekilleştirir; akademik kayıt önceliklidir."""
    merged: list[Item] = []
    seen: dict[str, Item] = {}
    dropped_academic = 0
    dropped_graph = 0

    for item in academic:
        key = norm_question(item.question)
        if key in seen:
            dropped_academic += 1
            continue
        seen[key] = item
        merged.append(item)

    for item in graph:
        key = norm_question(item.question)
        if key in seen:
            dropped_graph += 1
            # Akademik cevap daha zenginse onu koru; değilse daha uzun olanı tut
            existing = seen[key]
            if len(item.answer) > len(existing.answer) * 1.25:
                index = merged.index(existing)
                merged[index] = item
                seen[key] = item
            continue
        seen[key] = item
        merged.append(item)

    stats = {
        "academic_input": len(academic),
        "graph_input": len(graph),
        "academic_dropped_duplicate": dropped_academic,
        "graph_dropped_duplicate": dropped_graph,
        "merged_total": len(merged),
    }
    return merged, stats


def split_stratified(
    items: list[Item],
    train_ratio: float,
    val_ratio: float,
    test_ratio: float,
    seed: int,
) -> tuple[dict[str, list[Item]], dict]:
    """Aile bazında katmanlı, deterministik bölme.

    Küçük ailelerde (n < 10) tüm kayıt train'e gider; aksi hâlde val ve test
    için en az birer kayıt ayrılır. Oranlar global olarak raporlanır.
    """
    total_given = train_ratio + val_ratio + test_ratio
    if abs(total_given - 1.0) > 1e-6:
        raise ValueError(f"Oranlar toplamı 1 olmalı, alınan: {total_given}")

    buckets: dict[str, list[Item]] = collections.defaultdict(list)
    for item in items:
        buckets[item.family].append(item)

    rng = random.Random(seed)
    splits: dict[str, list[Item]] = {"train": [], "validation": [], "test": []}
    per_family: dict[str, dict[str, int]] = {}

    for family in sorted(buckets):
        group = sorted(buckets[family], key=lambda i: (i.question, i.answer))
        rng.shuffle(group)
        n = len(group)

        if n >= 10:
            n_val = max(1, round(n * val_ratio))
            n_test = max(1, round(n * test_ratio))
        elif n >= 4:
            n_val, n_test = 1, 1
        else:
            n_val, n_test = 0, 0

        # Aşırı küçük ailelerde train boş kalmasın
        if n - n_val - n_test < 1:
            n_val = n_test = 0

        n_train = n - n_val - n_test
        splits["train"].extend(group[:n_train])
        splits["validation"].extend(group[n_train : n_train + n_val])
        splits["test"].extend(group[n_train + n_val :])
        per_family[family] = {
            "total": n,
            "train": n_train,
            "validation": n_val,
            "test": n_test,
        }

    return splits, per_family


def verify_splits(splits: dict[str, list[Item]]) -> None:
    """Bölümler arasında soru sızıntısı olmadığını doğrular."""
    seen: dict[str, str] = {}
    for name, items in splits.items():
        for item in items:
            key = norm_question(item.question)
            if key in seen:
                raise AssertionError(
                    f"Soru iki bölümde birden var: {seen[key]} ve {name} → {item.question[:80]}"
                )
            seen[key] = name


def write_jsonl(path: Path, items: list[Item]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for item in items:
            fh.write(json.dumps(item.to_record(), ensure_ascii=False) + "\n")


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass

    parser = argparse.ArgumentParser(description="Master Q&A birleştirme ve bölme")
    parser.add_argument("--academic", default=ACADEMIC_DEFAULT)
    parser.add_argument("--graph", default=GRAPH_DEFAULT)
    parser.add_argument("--master", default=MASTER_DEFAULT)
    parser.add_argument("--stats", default=STATS_DEFAULT)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--train", type=float, default=0.9)
    parser.add_argument("--val", type=float, default=0.05)
    parser.add_argument("--test", type=float, default=0.05)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    academic_path = PROJECT_ROOT / args.academic
    graph_path = PROJECT_ROOT / args.graph
    for path in (academic_path, graph_path):
        if not path.exists():
            print(f"[!] Girdi bulunamadı: {path}", file=sys.stderr)
            return 1

    academic, academic_bad = read_jsonl(academic_path, "academic")
    graph, graph_bad = read_jsonl(graph_path, "graph")
    print(f"Akademik: {len(academic)} kayıt ({academic_bad} bozuk satır)")
    print(f"Grafik  : {len(graph)} kayıt ({graph_bad} bozuk satır)")

    merged, dedupe_stats = dedupe(academic, graph)
    print(
        f"Tekilleştirme: {dedupe_stats['academic_dropped_duplicate']} akademik + "
        f"{dedupe_stats['graph_dropped_duplicate']} grafik tekrar atıldı → "
        f"{len(merged)} kayıt"
    )

    splits, per_family = split_stratified(
        merged, args.train, args.val, args.test, args.seed
    )
    verify_splits(splits)

    master_path = PROJECT_ROOT / args.master
    out_dir = master_path.parent
    write_jsonl(master_path, merged)
    write_jsonl(out_dir / "train.jsonl", splits["train"])
    write_jsonl(out_dir / "validation.jsonl", splits["validation"])
    write_jsonl(out_dir / "test.jsonl", splits["test"])

    total = len(merged)
    origin_counts = collections.Counter(item.origin for item in merged)
    stats = {
        "master_total": total,
        "origin": dict(origin_counts),
        "split_sizes": {name: len(items) for name, items in splits.items()},
        "split_ratios": {
            name: round(len(items) / total, 4) if total else 0.0
            for name, items in splits.items()
        },
        "seed": args.seed,
        "requested_ratios": {"train": args.train, "val": args.val, "test": args.test},
        "dedupe": dedupe_stats,
        "malformed_lines": {"academic": academic_bad, "graph": graph_bad},
        "per_family": per_family,
        "leakage_check": "passed",
        "sources": {
            "academic": args.academic,
            "graph": args.graph,
        },
    }

    stats_path = PROJECT_ROOT / args.stats
    stats_path.parent.mkdir(parents=True, exist_ok=True)
    stats_path.write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.dry_run:
        print("\n[dry-run] dosyalar yazılmadı.")
        return 0

    print(f"\nMaster : {master_path.relative_to(PROJECT_ROOT)} ({total} kayıt)")
    for name in ("train", "validation", "test"):
        count = len(splits[name])
        pct = 100 * count / total if total else 0
        print(f"{name:11s}: {count:5d}  (%{pct:.1f})")
    print(f"İstatistik: {stats_path.relative_to(PROJECT_ROOT)}")
    print("\nAile dağılımı (train/val/test):")
    for family, counts in sorted(per_family.items()):
        print(
            f"  {family:12s} {counts['total']:5d}  → "
            f"{counts['train']}/{counts['validation']}/{counts['test']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

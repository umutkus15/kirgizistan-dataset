#!/usr/bin/env python
"""graphify-out/graph.json için özet metrik raporu.

Kategoriler arası bağlantıları (idari birim ↔ mevzuat ↔ duyuru/istatistik)
ve en çok bağlanan düğümleri hesaplar.

Kullanım:
    python scripts/graph_summary.py
    python scripts/graph_summary.py --json
"""

from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

CATEGORIES = ("admin_units", "legal", "agency", "stat", "theme")

CATEGORY_LABELS = {
    "admin_units": "idari birim",
    "legal": "mevzuat",
    "agency": "duyuru",
    "stat": "istatistik",
    "theme": "tema hub",
    "other": "diğer",
}


def category_of(path: str) -> str:
    """Düğümün korpus kategorisi.

    graph.json düğümlerinde `source_file` yok; yol bilgisi `id` içinde
    alt çizgiyle kodlanmış (`..._data_corpus_md_agency_2023_08_x_md`).
    Her iki ayırıcıyı da desteklemek gerekir.
    """
    # source_file göreli olabilir ("agency/2023/08/x.md") → başına "/" ekle
    lowered = "/" + path.replace("\\", "/").lstrip("/")
    for name in CATEGORIES:
        if f"/{name}/" in lowered or f"_{name}_" in lowered:
            return name
    if "/corpus_md/" in lowered or "corpus_md_" in lowered:
        return "theme"  # kök seviyesindeki tema hub'ları
    # kök seviyesinde tek dosya (alt dizin yok) → tema hub'ı
    if "/" not in lowered.strip("/"):
        return "theme"
    return "other"


def _write_markdown(result: dict, path: Path) -> None:
    lines = [
        "# Bilgi Grafiği Özeti — Kırgızistan Yerel Yönetimleri",
        "",
        f"- Düğüm: **{result['nodes']:,}**",
        f"- Kenar: **{result['edges']:,}**",
        f"- Topluluk: **{result['communities']}**",
        "",
        "## Kategori dağılımı",
        "",
        "| Kategori | Düğüm |",
        "|---|---:|",
    ]
    for name, count in result["by_category"].items():
        lines.append(f"| {name} | {count} |")
    lines += ["", "## Kategoriler arası kenarlar", "", "| Bağlantı | Kenar |", "|---|---:|"]
    for name, count in result["cross_category_edges"].items():
        lines.append(f"| {name} | {count} |")
    lines += ["", "## En çok bağlanan düğümler", "", "| Derece | Düğüm | Kategori |", "|---:|---|---|"]
    for hub in result["top_hubs"]:
        title = hub["title"].replace("|", "/")
        lines.append(f"| {hub['degree']} | {title} | {hub['category']} |")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nMarkdown özet yazıldı: {path}")


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass

    parser = argparse.ArgumentParser(description="Grafik özeti")
    parser.add_argument("--graph", default="graphify-out/graph.json")
    parser.add_argument("--top", type=int, default=12)
    parser.add_argument("--json", action="store_true")
    parser.add_argument(
        "--md",
        default=None,
        help="Markdown raporu da bu dosyaya yaz (ör. graphify-out/GRAPH_SUMMARY.md)",
    )
    args = parser.parse_args(argv)

    data = json.loads((PROJECT_ROOT / args.graph).read_text(encoding="utf-8"))
    nodes = data.get("nodes", [])
    links = data.get("links", data.get("edges", []))

    by_id = {n["id"]: n for n in nodes}
    degree: collections.Counter[str] = collections.Counter()
    for edge in links:
        degree[edge["source"]] += 1
        degree[edge["target"]] += 1

    node_cat = {
        n["id"]: category_of(n.get("source_file", "") or n.get("id", "")) for n in nodes
    }

    cat_counts = collections.Counter(node_cat.values())
    cross: collections.Counter[tuple[str, str]] = collections.Counter()
    for edge in links:
        source_cat = node_cat.get(edge["source"], "other")
        target_cat = node_cat.get(edge["target"], "other")
        if source_cat == target_cat:
            continue
        pair = tuple(sorted((source_cat, target_cat)))
        cross[pair] += 1

    def display(node_id: str) -> str:
        node = by_id.get(node_id, {})
        fm = node.get("frontmatter") or {}
        return str(fm.get("title") or node.get("label") or node_id)

    hubs = []
    for node_id, score in degree.most_common(args.top):
        node = by_id.get(node_id, {})
        fm = node.get("frontmatter") or {}
        hubs.append(
            {
                "title": display(node_id),
                "degree": score,
                "category": CATEGORY_LABELS.get(node_cat[node_id], "diğer"),
                "doc_type": fm.get("doc_type"),
                "oblast": fm.get("region_oblast"),
                "rayon": fm.get("district_rayon"),
            }
        )

    result = {
        "nodes": len(nodes),
        "edges": len(links),
        "communities": len({n.get("community") for n in nodes if n.get("community") is not None}),
        "by_category": {CATEGORY_LABELS.get(k, k): v for k, v in cat_counts.most_common()},
        "cross_category_edges": {
            f"{CATEGORY_LABELS.get(a, a)} ↔ {CATEGORY_LABELS.get(b, b)}": v
            for (a, b), v in cross.most_common()
        },
        "top_hubs": hubs,
    }

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if args.md:
            _write_markdown(result, PROJECT_ROOT / args.md)
        return 0

    print(f"Düğüm: {result['nodes']:,}   Kenar: {result['edges']:,}   "
          f"Topluluk: {result['communities']}")
    print("\nKategori dağılımı:")
    for name, count in result["by_category"].items():
        print(f"  {name:14s} {count:5d}")
    print("\nKategoriler arası kenarlar:")
    for name, count in result["cross_category_edges"].items():
        print(f"  {name:38s} {count:5d}")
    print(f"\nEn çok bağlanan düğümler (top {args.top}):")
    for hub in hubs:
        extra = " / ".join(x for x in (hub["oblast"], hub["rayon"]) if x)
        suffix = f"  [{extra}]" if extra else ""
        print(f"  {hub['degree']:5d}  {hub['title'][:62]:62s} ({hub['category']}){suffix}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

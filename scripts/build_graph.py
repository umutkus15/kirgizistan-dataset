#!/usr/bin/env python
"""data/corpus_md üzerinde graphify bilgi grafiği kurar.

graphify'ın yerleşik `extract_markdown` çıkarıcısı kullanılır: YAML front-matter,
başlıklar ve `[[wiki-link]]` bağlantıları **LLM'siz, deterministik** olarak
düğüm/kenara dönüşür. Wiki-link hedefleri dosya adlarıyla eşleştirilir; böylece
oblast → rayon → ayıl ökmötü hiyerarşisi ve birim ↔ mevzuat ↔ duyuru bağları
gerçek hub düğümleri üzerinden kurulur.

Kullanım:
    python scripts/build_graph.py
    python scripts/build_graph.py --no-viz
"""

from __future__ import annotations

import argparse
import collections
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

WIKILINK = re.compile(r"\[\[([^\]|#]+?)(?:\|[^\]]*)?\]\]")
SLUG_STRIP = re.compile(r"[^\w\u0400-\u04FF.-]+", re.UNICODE)


def _bridge_graphify() -> None:
    """graphify sistem Python'unda kurulu; venv'de olmayabilir.

    Sistem site-packages'i sys.path'in sonuna eklenir: venv paketleri
    (pydantic, openpyxl ...) önceliğini korur, yalnızca eksik olanlar
    (graphify, networkx) sistemden gelir.
    """
    import importlib.util

    if importlib.util.find_spec("graphify") is not None:
        return
    candidate = Path(sys.base_prefix) / "Lib" / "site-packages"
    if candidate.exists() and str(candidate) not in sys.path:
        sys.path.append(str(candidate))


_bridge_graphify()

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def project_path(relative: str) -> Path:
    return (PROJECT_ROOT / relative).resolve()


def setup_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass


SLUG_MAX_LENGTH = 80  # scripts/lib/manifest.py slugify ile aynı


def slug(text: str) -> str:
    """`scripts/lib/manifest.py::slugify` ile birebir aynı kural (casefold hariç).

    Dosya adları o kuralla üretildiği için eşleştirme de aynı kuralla yapılmalı:
    aksi hâlde 80 karakterden uzun etiketler ve nokta/boşluk farkları kaçar.
    """
    value = (text or "").strip()
    value = re.sub(r"\s+", "-", value)
    value = SLUG_STRIP.sub("", value)
    value = re.sub(r"-{2,}", "-", value).strip("-._")
    value = value[:SLUG_MAX_LENGTH].strip("-._")
    return value.casefold()


def node_id_for_file(path: Path, root: Path) -> str:
    """graphify'ın `extract_markdown` id kuralı — birebir aynı fonksiyon.

    extract_markdown düğüm id'sini **mutlak yoldan** `graphify.ids.normalize_id`
    ile üretir (`C:\\a\\b.md` → `c_a_b_md`). Kendi normalizasyonumuzu yazmak
    yerine aynı fonksiyonu çağırmak, sürüm değişse bile eşleşmeyi garanti eder;
    kural farkı kenarları sessizce koparır.
    """
    try:
        from graphify.ids import normalize_id
    except Exception:  # graphify yoksa eşdeğer yerel uygulama
        return _fallback_id(path.resolve().as_posix())
    return normalize_id(path.resolve().as_posix())


def _fallback_id(value: str) -> str:
    """`graphify.ids.normalize_id` eşdeğeri (graphify yoksa)."""
    import unicodedata

    cur = value
    for _ in range(6):
        nxt = unicodedata.normalize("NFKC", cur.casefold())
        if nxt == cur:
            break
        cur = nxt
    cur = re.sub(r"[^\w]+", "_", cur)
    cur = re.sub(r"_+", "_", cur)
    return cur.strip("_")


def collect_markdown(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*.md") if p.is_file())


FRONT_RAYON = re.compile(r"^district_rayon:\s*(.+)$", re.MULTILINE)
FRONT_OBLAST = re.compile(r"^region_oblast:\s*(.+)$", re.MULTILINE)


def _front_value(path: Path, pattern: re.Pattern) -> str:
    try:
        head = path.read_text(encoding="utf-8", errors="replace")[:2000]
    except OSError:
        return ""
    match = pattern.search(head)
    if not match:
        return ""
    return match.group(1).strip().strip("'\"").strip()


def page_context(path: Path) -> tuple[str, str]:
    """Sayfanın (oblast, rayon) bağlamı — belirsiz wiki-link'leri çözmek için.

    Önce front-matter'a, yoksa SOATE dizin düzenine bakılır
    (`admin_units/<oblast>/<rayon>/<birim>.md`).
    """
    rayon = _front_value(path, FRONT_RAYON)
    oblast = _front_value(path, FRONT_OBLAST)
    if rayon and rayon.lower() not in ("null", "none"):
        return oblast.casefold(), rayon.casefold()

    parts = [p.casefold() for p in path.parts]
    from scripts.lib.gazetteer import RAYONS

    for part in reversed(parts[:-1]):
        if part in RAYONS:
            return oblast.casefold(), RAYONS[part][1].casefold()
    return oblast.casefold(), ""


def build_hub_index(files: list[Path], root: Path) -> dict[str, list[tuple[str, str, str]]]:
    """Dosya adı slug'ı → [(node_id, oblast, rayon)] (belirsizlik için bağlam)."""
    index: dict[str, list[tuple[str, str, str]]] = defaultdict(list)
    for path in files:
        oblast, rayon = page_context(path)
        index[slug(path.stem)].append((node_id_for_file(path, root), oblast, rayon))
    return index


def _unit_index():
    """SOATE birim indeksi (serbest metin ad → kanonik ad); tembel tekil."""
    global _UNIT_INDEX
    if _UNIT_INDEX is None:
        try:
            from scripts.lib.entity_index import default_index

            _UNIT_INDEX = default_index()
        except Exception:
            from scripts.lib.entity_index import UnitIndex

            _UNIT_INDEX = UnitIndex()
    return _UNIT_INDEX


_UNIT_INDEX = None


def resolve_link(
    label: str,
    hubs: dict[str, list[tuple[str, str, str]]],
    oblast: str,
    rayon: str,
) -> tuple[str | None, str]:
    """wiki-link etiketini düğüme çözer; (node_id, durum) döndürür.

    Durum: `ok` | `ambiguous` | `missing`. Belirsizlikte tahmin yapılmaz;
    yalnızca kaynak sayfanın rayon/oblast bağlamı tek adaya indirirse çözülür.
    Dosya adıyla eşleşmezse SOATE indeksi üzerinden kanonik ada çevrilir
    («Аламүдүн (айыл өкмөтү)» → «Аламүдүн айылдык аймагы»).
    """
    candidates = hubs.get(slug(label), [])
    if not candidates:
        canonical = _unit_index().resolve(label, rayon or None)
        if canonical:
            candidates = hubs.get(slug(canonical), [])
    if not candidates:
        return None, "missing"
    if len(candidates) == 1:
        return candidates[0][0], "ok"

    if rayon:
        scoped = [c for c in candidates if c[2] == rayon]
        if len(scoped) == 1:
            return scoped[0][0], "ok"
        if scoped:
            return None, "ambiguous"
    if oblast:
        scoped = [c for c in candidates if c[1] == oblast and not c[2]]
        if len(scoped) == 1:
            return scoped[0][0], "ok"
    return None, "ambiguous"


def extract_corpus(root: Path, limit: int | None = None) -> tuple[dict, dict]:
    """Tüm markdown'ları çıkarır; wiki-link'leri çözüp rapor döndürür.

    `limit` yalnızca smoke-test içindir: ilk N dosyayı işler.
    """
    from graphify.extract import extract_markdown

    files = collect_markdown(root)
    if limit:
        files = files[:limit]
    hubs = build_hub_index(files, root)

    nodes: list[dict] = []
    edges: list[dict] = []
    seen_nodes: set[str] = set()

    stats = {
        "files": len(files),
        "wikilinks_total": 0,
        "wikilinks_resolved": 0,
        "wikilinks_ambiguous": 0,
        "wikilinks_missing": 0,
        "missing_labels": defaultdict(int),
    }

    for path in files:
        try:
            result = extract_markdown(path)
        except Exception as exc:  # tek dosya grafiği düşürmesin
            print(f"  [!] {path.name}: {exc}", file=sys.stderr)
            continue

        # Belge içi başlık düğümleri ilişki grafiğini parçalıyor:
        # yalnızca sayfa (ve varsa kavram) düğümlerini tut.
        kept_ids = {
            node["id"]
            for node in result.get("nodes", [])
            if node.get("node_kind") != "heading"
        }

        for node in result.get("nodes", []):
            if node["id"] not in kept_ids:
                continue
            if node["id"] not in seen_nodes:
                seen_nodes.add(node["id"])
                nodes.append(node)

        # extract_markdown'ın yol tabanlı references kenarlarını at;
        # hedefleri wiki-link etiketlerinden biz çözeriz.
        for edge in result.get("edges", []):
            if edge.get("relation") == "references":
                continue
            if edge.get("source") in kept_ids and edge.get("target") in kept_ids:
                edges.append(edge)

        source_id = node_id_for_file(path, root)
        text = path.read_text(encoding="utf-8", errors="replace")
        oblast, rayon = page_context(path)
        seen_targets: set[str] = set()
        for label in WIKILINK.findall(text):
            label = label.strip()
            if not label:
                continue
            stats["wikilinks_total"] += 1
            target, status = resolve_link(label, hubs, oblast, rayon)
            if status == "missing":
                stats["wikilinks_missing"] += 1
                stats["missing_labels"][label] += 1
                continue
            if status == "ambiguous":
                stats["wikilinks_ambiguous"] += 1
                stats["missing_labels"][label] += 1
                continue
            if target == source_id or target in seen_targets:
                continue
            seen_targets.add(target)
            stats["wikilinks_resolved"] += 1
            edges.append(
                {
                    "source": source_id,
                    "target": target,
                    "relation": "references",
                    "confidence": "EXTRACTED",
                    "confidence_score": 1.0,
                    "source_file": path.relative_to(root).as_posix(),
                    "source_location": "İlişkili Birimler",
                }
            )

    stats["missing_labels"] = dict(
        sorted(stats["missing_labels"].items(), key=lambda kv: -kv[1])[:15]
    )
    return {"nodes": nodes, "edges": edges}, stats


def community_labels(
    communities: dict[int, list[str]],
    nodes_by_id: dict[str, dict],
) -> dict[int, str]:
    """Toplulukları deterministik adlandırır: «kategori · oblast».

    LLM'e ihtiyaç yok; her topluluğun düğümlerinde en sık görülen kategori ve
    oblast kullanılır. Böylece rapor «Community 7» yerine anlamlı ad taşır.
    """
    from scripts.graph_summary import CATEGORY_LABELS, category_of

    labels: dict[int, str] = {}
    for cid, members in communities.items():
        categories: collections.Counter[str] = collections.Counter()
        oblasts: collections.Counter[str] = collections.Counter()
        doc_types: collections.Counter[str] = collections.Counter()
        for node_id in members:
            node = nodes_by_id.get(node_id, {})
            fm = node.get("frontmatter") or {}
            categories[category_of(node.get("source_file") or node_id)] += 1
            if fm.get("region_oblast"):
                oblasts[str(fm["region_oblast"])] += 1
            if fm.get("doc_type"):
                doc_types[str(fm["doc_type"])] += 1
        if not categories:
            labels[cid] = f"Community {cid}"
            continue
        category = categories.most_common(1)[0][0]
        parts = [CATEGORY_LABELS.get(category, category)]
        if oblasts:
            parts.append(oblasts.most_common(1)[0][0])
        elif doc_types:
            parts.append(doc_types.most_common(1)[0][0])
        labels[cid] = " · ".join(parts)
    return labels


def main(argv: list[str] | None = None) -> int:
    setup_console()
    parser = argparse.ArgumentParser(description="Graphify grafiği kur")
    parser.add_argument("--corpus", default="data/corpus_md")
    parser.add_argument("--out", default="graphify-out")
    parser.add_argument("--no-viz", action="store_true")
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Smoke-test: yalnızca ilk N markdown dosyasını işle",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Yalnızca çıkarım yap ve oranları raporla; grafiği kurma/yazma",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Düğüm sayısı azalsa da graph.json'u yaz (başlık filtresi sonrası gerekir)",
    )
    args = parser.parse_args(argv)

    from graphify.analyze import god_nodes, suggest_questions, surprising_connections
    from graphify.build import build_from_json
    from graphify.cluster import cluster, score_all
    from graphify.export import to_json
    from graphify.report import generate

    corpus = project_path(args.corpus)
    out = project_path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    print(f"==> {corpus} taranıyor...", flush=True)
    extraction, stats = extract_corpus(corpus, limit=args.limit)
    print(
        f"    {stats['files']} dosya | {len(extraction['nodes'])} düğüm | "
        f"{len(extraction['edges'])} kenar"
    )
    print(
        f"    wiki-link: {stats['wikilinks_total']} toplam, "
        f"{stats['wikilinks_resolved']} çözüldü, "
        f"{stats['wikilinks_ambiguous']} belirsiz, "
        f"{stats['wikilinks_missing']} hedefsiz"
    )
    if stats["missing_labels"]:
        print("    çözülemeyen etiketler:")
        for label, count in stats["missing_labels"].items():
            print(f"      {count:4d}  {label}")

    if args.dry_run:
        total = stats["wikilinks_total"] or 1
        print(
            f"\n[dry-run] çözüm oranı: "
            f"%{100 * stats['wikilinks_resolved'] / total:.1f}"
        )
        return 0

    (out / ".graphify_extract.json").write_text(
        json.dumps(extraction, ensure_ascii=False), encoding="utf-8"
    )

    print("==> grafik kuruluyor...", flush=True)
    graph = build_from_json(extraction, root=str(corpus), directed=False)
    if graph.number_of_nodes() == 0:
        print("[!] Grafik boş — çıkarım başarısız.", file=sys.stderr)
        return 1

    communities = cluster(graph)
    cohesion = score_all(graph, communities)
    gods = god_nodes(graph)
    surprises = surprising_connections(graph, communities)
    labels = community_labels(communities, {n["id"]: n for n in extraction["nodes"]})
    questions = suggest_questions(graph, communities, labels)

    wrote = to_json(
        graph, communities, str(out / "graph.json"), force=args.force, community_labels=labels
    )
    if not wrote:
        print("[!] graph.json yazılmadı (shrink guard).", file=sys.stderr)
        return 1

    report = generate(
        graph,
        communities,
        cohesion,
        labels,
        gods,
        surprises,
        {"total_files": stats["files"], "total_words": 0},
        {"input": 0, "output": 0},
        str(corpus),
        suggested_questions=questions,
    )
    (out / "GRAPH_REPORT.md").write_text(report, encoding="utf-8")

    (out / ".graphify_analysis.json").write_text(
        json.dumps(
            {
                "communities": {str(k): v for k, v in communities.items()},
                "cohesion": {str(k): v for k, v in cohesion.items()},
                "gods": gods,
                "surprises": surprises,
                "questions": questions,
                "wikilinks": {k: v for k, v in stats.items() if k != "missing_labels"},
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    if not args.no_viz:
        print("==> graph.html üretiliyor...", flush=True)
        import subprocess

        subprocess.run(
            ["graphify", "cluster-only", str(corpus), "--graph", str(out / "graph.json")],
            check=False,
        )

    print(
        f"\nGrafik: {graph.number_of_nodes()} düğüm, {graph.number_of_edges()} kenar, "
        f"{len(communities)} topluluk"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

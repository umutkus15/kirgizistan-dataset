"""graphify grafik inşası testleri (düğüm kimliği + wiki-link çözümü)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from scripts.build_graph import (
    extract_corpus,
    node_id_for_file,
    slug,
)

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("graphify") is None, reason="graphify kurulu değil"
)


def test_node_id_matches_graphify_absolute_path_rule(tmp_path: Path):
    """extract_markdown id'yi mutlak yoldan üretir; bizim fonksiyon aynı olmalı."""
    from graphify.extract import extract_markdown

    path = tmp_path / "admin_units" / "issyk-kul" / "Ак-Суу-району.md"
    path.parent.mkdir(parents=True)
    path.write_text("---\nregion_oblast: Ысык-Көл областы\n---\n\n# Ак-Суу району\n", encoding="utf-8")

    page_id = next(
        n["id"] for n in extract_markdown(path)["nodes"] if n.get("node_kind") != "heading"
    )
    assert node_id_for_file(path, tmp_path) == page_id


def test_slug_matches_corpus_filename_rule():
    """Dosya adları manifest.slugify ile üretildi; slug() onunla eşleşmeli."""
    from scripts.lib.manifest import slugify

    for value in (
        "Ысык-Көл областы",
        "Каракол айылдык аймагы",
        "Кербен",
        "Ысык-Көл областы ".strip(),
    ):
        assert slug(value) == slugify(value).casefold()

    long_label = "Чоң-Алай " * 20
    assert len(slug(long_label)) <= 80


def test_extract_corpus_resolves_wikilinks(tmp_path: Path):
    """Oblast hub'ına giden [[wiki-link]] gerçek bir kenar üretmeli."""
    hub = tmp_path / "entities"
    hub.mkdir()
    (hub / "Ысык-Көл-областы.md").write_text(
        "---\nentity_type: oblast\n---\n\n# Ысык-Көл областы\n\nHub.\n",
        encoding="utf-8",
    )
    page = tmp_path / "agency"
    page.mkdir()
    (page / "duyuru.md").write_text(
        "---\ndoc_type: announcement\n---\n\n# Duyuru\n\n"
        "## İlişkili Birimler\n\n- [[Ысык-Көл областы]]\n",
        encoding="utf-8",
    )

    extraction, stats = extract_corpus(tmp_path)

    hub_id = node_id_for_file(hub / "Ысык-Көл-областы.md", tmp_path)
    page_id = node_id_for_file(page / "duyuru.md", tmp_path)

    assert stats["wikilinks_total"] == 1
    assert stats["wikilinks_resolved"] == 1
    assert stats["wikilinks_missing"] == 0

    refs = [e for e in extraction["edges"] if e["relation"] == "references"]
    assert len(refs) == 1
    assert refs[0]["source"] == page_id
    assert refs[0]["target"] == hub_id


def test_extract_corpus_ignores_unresolvable_links(tmp_path: Path):
    """Hedefi olmayan wiki-link kenar üretmez, sessizce yutulmaz (sayılır)."""
    (tmp_path / "page.md").write_text(
        "---\nx: 1\n---\n\n# Sayfa\n\n- [[Olmayan Birim]]\n", encoding="utf-8"
    )
    extraction, stats = extract_corpus(tmp_path)
    assert stats["wikilinks_missing"] == 1
    assert not [e for e in extraction["edges"] if e["relation"] == "references"]


def test_extract_corpus_drops_heading_nodes(tmp_path: Path):
    """Başlık düğümleri grafiği parçalamasın."""
    (tmp_path / "p.md").write_text(
        "---\nx: 1\n---\n\n# Başlık\n\n## Alt\n\nMetin\n", encoding="utf-8"
    )
    extraction, _ = extract_corpus(tmp_path)
    assert extraction["nodes"]
    assert all(n.get("node_kind") != "heading" for n in extraction["nodes"])

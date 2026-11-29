"""graph_to_qa üreteci testleri — sentetik grafik + gerçek veri smoke-testi."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.graph_to_qa import (
    GraphIndex,
    build_qa,
    finish,
    to_record,
    tidy_answer,
    tr_number,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
REAL_GRAPH = PROJECT_ROOT / "graphify-out" / "graph.json"
REAL_CORPUS = PROJECT_ROOT / "data" / "corpus_md"


# --------------------------------------------------------------- yardımcılar
def node(
    node_id: str,
    *,
    title: str,
    source_file: str = "",
    source_url: str = "https://example.kg/x",
    **frontmatter,
) -> dict:
    return {
        "id": node_id,
        "label": title,
        "source_file": source_file,
        "frontmatter": {"title": title, "source_url": source_url, **frontmatter},
    }


def ref(source: str, target: str) -> dict:
    return {"source": source, "target": target, "relation": "references"}


def build_synthetic(tmp_path: Path) -> tuple[Path, Path]:
    """Oblast → rayon → ayıl/şehir + mevzuat + duyuru içeren küçük grafik."""
    oblast = node(
        "oblast_1",
        title="Чүй областы",
        soate_kind="oblast",
        soate_code="41708000000000",
        admin_center_kg="Бишкек ш.",
        corpus_category="admin_units",
        region_oblast="Чүй областы",
    )
    rayon = node(
        "rayon_1",
        title="Аламүдүн району",
        soate_kind="rayon",
        soate_code="41708203000000",
        admin_center_kg="Аламүдүн а.",
        corpus_category="admin_units",
        region_oblast="Чүй областы",
        district_rayon="Аламүдүн району",
    )
    ayil = node(
        "ayil_1",
        title="Аламүдүн айылдык аймагы (Аламүдүн району)",
        source_file="admin_units/chuy/alamudun/ayil-1.md",
        soate_kind="ayil",
        soate_code="41708203805000",
        admin_center_kg="Аламүдүн а.",
        corpus_category="admin_units",
        region_oblast="Чүй областы",
        district_rayon="Аламүдүн району",
        administrative_unit="Аламүдүн айылдык аймагы",
    )
    ayil2 = node(
        "ayil_2",
        title="Таш-Мойнок айылдык аймагы (Аламүдүн району)",
        source_file="admin_units/chuy/alamudun/ayil-2.md",
        soate_kind="ayil",
        soate_code="41708203810000",
        corpus_category="admin_units",
        region_oblast="Чүй областы",
        district_rayon="Аламүдүн району",
    )
    city = node(
        "city_1",
        title="Кант (Ысык-Ата району)",
        soate_kind="city",
        soate_code="41708219000010",
        corpus_category="admin_units",
        region_oblast="Чүй областы",
        district_rayon="Ысык-Ата району",
    )
    legal = node(
        "legal_1",
        title="Аламүдүн айылдык кеңешинин бюджети жөнүндө токтом",
        source_url="https://cbd.minjust.gov.kg/api/v1/GetDocument?DocumentCode=10-1",
        corpus_category="legal",
        doc_type="govt_act",
        document_code="10-1",
        date_adopted="2023-11-13T00:00:00",
        status="Действует",
        ref_type="Постановление",
    )
    agency = node(
        "agency_1",
        title="Аламүдүн айыл өкмөтүндө жаңы мектеп ачылды",
        corpus_category="agency",
        doc_type="announcement",
        scraped_at="2026-11-29T09:00:00",
    )
    vacancy = node(
        "agency_2",
        title="Аламүдүн айыл өкмөтү бош кызмат ордуна сынак жарыялайт",
        corpus_category="agency",
        doc_type="vacancy_announcement",
        scraped_at="2026-11-28T09:00:00",
    )
    # Aynı genel başlık, iki farklı birim → birleştirilmeli
    generic_a = node(
        "agency_3",
        title="Кадрлар резерви",
        corpus_category="agency",
        doc_type="vacancy_announcement",
        scraped_at="2026-11-27T09:00:00",
    )
    generic_b = node(
        "agency_4",
        title="Кадрлар резерви",
        corpus_category="agency",
        doc_type="vacancy_announcement",
        scraped_at="2026-11-26T09:00:00",
    )
    # Çok kısa başlık → soru üretilmemeli
    junk = node(
        "agency_junk",
        title="Окуялар",
        corpus_category="agency",
        doc_type="announcement",
        scraped_at="2026-11-25T09:00:00",
    )

    nodes = [oblast, rayon, ayil, ayil2, city, legal, agency, vacancy, generic_a, generic_b, junk]
    links = [
        ref("ayil_1", "rayon_1"),
        ref("ayil_1", "oblast_1"),
        ref("ayil_2", "rayon_1"),
        ref("ayil_2", "oblast_1"),
        ref("rayon_1", "oblast_1"),
        ref("city_1", "rayon_1"),
        ref("city_1", "oblast_1"),
        ref("legal_1", "rayon_1"),
        ref("agency_1", "ayil_1"),
        ref("agency_2", "ayil_1"),
        ref("agency_3", "ayil_1"),
        ref("agency_4", "ayil_2"),
        ref("agency_junk", "ayil_1"),
    ]

    graph_path = tmp_path / "graph.json"
    graph_path.write_text(
        json.dumps({"nodes": nodes, "links": links}, ensure_ascii=False), encoding="utf-8"
    )

    corpus = tmp_path / "corpus_md"
    (corpus / "admin_units" / "chuy" / "alamudun").mkdir(parents=True)
    (corpus / "admin_units" / "chuy" / "alamudun" / "ayil-1.md").write_text(
        "---\nx: 1\n---\n\n# A\n\nYerleşimler (2): Аламүдүн, Орто-Сай\n", encoding="utf-8"
    )
    (corpus / "admin_units" / "chuy" / "alamudun" / "ayil-2.md").write_text(
        "---\nx: 1\n---\n\n# B\n\nYerleşimler (2): Таш-Мойнок, Орто-Сай\n", encoding="utf-8"
    )
    return graph_path, corpus


# ------------------------------------------------------------------- biçim
def test_tr_number():
    assert tr_number(1234) == "1.234"
    assert tr_number(7) == "7"


def test_tidy_answer_removes_double_punctuation():
    assert tidy_answer("İdari merkez: Каракол ш..") == "İdari merkez: Каракол ш."
    assert tidy_answer("Örnek: тизме….") == "Örnek: тизме…"
    assert tidy_answer("Durum: Действует.") == "Durum: Действует."


def test_finish_keeps_single_terminal():
    assert finish("abc") == "abc."
    assert finish("abc.") == "abc."
    assert finish("abc…") == "abc…"


# ---------------------------------------------------------------- içerik
def test_hierarchy_questions(tmp_path: Path):
    graph_path, corpus = build_synthetic(tmp_path)
    index = GraphIndex(graph_path, corpus)
    qa, _ = build_qa(index)
    questions = {q.question: q.answer for q in qa}

    assert questions["«Чүй областы» oblastında kaç rayon var, hangileri?"] == (
        "1 rayon: Аламүдүн району."
    )
    assert questions["«Аламүдүн району» rayonu hangi oblasta bağlıdır?"] == "Чүй областы."
    assert (
        questions["«Аламүдүн айылдык аймагы (Аламүдүн району)» ayıl aymağı hangi idari birime bağlıdır?"]
        == "Аламүдүн району, Чүй областы."
    )
    assert questions["41708203000000 kodlu СОАТЕ birimi nedir?"].startswith(
        "«Аламүдүн району» — rayon"
    )


def test_settlement_reverse_lookup_is_unique_only(tmp_path: Path):
    graph_path, corpus = build_synthetic(tmp_path)
    index = GraphIndex(graph_path, corpus)
    qa, _ = build_qa(index)
    settlements = {q.question: q.answer for q in qa if q.category == "settlement"}

    assert "«Аламүдүн» yerleşimi hangi idari birime bağlıdır?" in settlements
    # «Орто-Сай» iki ayrı ayıl aymağında geçiyor → tahmin edilmemeli
    assert "«Орто-Сай» yerleşimi hangi idari birime bağlıdır?" not in settlements
    # cevap soyadını tekrar etmemeli
    assert settlements["«Аламүдүн» yerleşimi hangi idari birime bağlıdır?"] == (
        "«Аламүдүн айылдык аймагы» ayıl aymağı (Аламүдүн району, Чүй областы)."
    )


def test_legal_and_agency_links(tmp_path: Path):
    graph_path, corpus = build_synthetic(tmp_path)
    qa, _ = build_qa(GraphIndex(graph_path, corpus))
    by_cat = {}
    for item in qa:
        by_cat.setdefault(item.category, []).append(item)

    legal_doc = by_cat["legal_doc"][0]
    assert "Аламүдүн району" in legal_doc.answer
    assert "belge kodu 10-1" in legal_doc.answer
    assert "kabul tarihi 2023-11-13" in legal_doc.answer

    legal_unit = by_cat["legal_unit"][0]
    assert "1 belge" in legal_unit.answer

    agency_answers = " ".join(q.answer for q in by_cat["agency_doc"])
    assert "Аламүдүн айылдык аймагы" in agency_answers
    assert any("ilanı hangi idari birim" in q.question for q in by_cat["agency_doc"])


def test_generic_short_titles_skipped(tmp_path: Path):
    graph_path, corpus = build_synthetic(tmp_path)
    qa, _ = build_qa(GraphIndex(graph_path, corpus))
    assert not any("Окуялар" in q.question for q in qa)


def test_same_title_different_units_merged(tmp_path: Path):
    graph_path, corpus = build_synthetic(tmp_path)
    qa, stats = build_qa(GraphIndex(graph_path, corpus))
    merged = [q for q in qa if "Aynı soruya ilişkin" in q.answer]
    assert len(merged) == 1
    assert "Кадрлар резерви" in merged[0].question
    assert "Аламүдүн айылдык аймагы" in merged[0].answer
    assert "Таш-Мойнок айылдык аймагы" in merged[0].answer
    assert stats["merged_multi_answer_questions"] == 1


def test_no_duplicate_questions(tmp_path: Path):
    graph_path, corpus = build_synthetic(tmp_path)
    qa, _ = build_qa(GraphIndex(graph_path, corpus))
    questions = [q.question.casefold() for q in qa]
    assert len(questions) == len(set(questions))


def test_record_format(tmp_path: Path):
    graph_path, corpus = build_synthetic(tmp_path)
    qa, _ = build_qa(GraphIndex(graph_path, corpus))
    record = to_record(qa[0], with_citations=True)
    assert set(record) == {"messages"}
    assert [m["role"] for m in record["messages"]] == ["user", "assistant"]
    assert record["messages"][0]["content"] == qa[0].question
    assert record["messages"][1]["content"].startswith(qa[0].answer)
    assert "Kaynak:" in record["messages"][1]["content"]

    plain = to_record(qa[0], with_citations=False)
    assert "Kaynak:" not in plain["messages"][1]["content"]


# ------------------------------------------------------------- gerçek veri
@pytest.mark.skipif(not REAL_GRAPH.exists(), reason="graph.json yok")
def test_real_graph_smoke():
    index = GraphIndex(REAL_GRAPH, REAL_CORPUS)
    qa, stats = build_qa(index)

    assert stats["total"] > 3000
    assert stats["unique_questions"] == stats["total"]
    assert all(q.answer.strip() for q in qa)

    categories = stats["by_category"]
    for expected in ("national", "oblast", "rayon", "ayil", "settlement", "soate_code"):
        assert categories.get(expected, 0) > 0

    # Ayrıştırıcı sayıları grafikle tutarlı olmalı (uydurma yok)
    assert categories["soate_code"] == len(index.by_code)
    unique_settlements = len(
        {name for names in index.settlements.values() for name in names}
    )
    assert categories["settlement"] <= unique_settlements

    for item in qa[:200]:
        assert "Kaynak" not in item.answer  # kaynak ekleme to_record aşamasında
        assert item.answer[-1] in ".!?…"

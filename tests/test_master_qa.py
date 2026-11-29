"""build_master_qa: tekilleştirme, katmanlı bölme ve sızıntı testleri."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.build_master_qa import (
    Item,
    dedupe,
    family_of,
    norm_question,
    read_jsonl,
    split_stratified,
    verify_splits,
    write_jsonl,
)


def item(question: str, answer: str = "cevap", origin: str = "graph") -> Item:
    return Item(question=question, answer=answer, origin=origin)


# ------------------------------------------------------------- normalizasyon
def test_norm_question_is_case_and_space_insensitive():
    assert norm_question("  Ак-Суу   РАЙОНУ nedir? ") == norm_question("ак-суу району nedir")
    assert norm_question("Soru.") == norm_question("soru")


def test_family_detection():
    assert family_of("41708203000000 kodlu СОАТЕ birimi nedir?") == "soate_code"
    assert family_of("«X» yerleşimi hangi idari birime bağlıdır?") == "settlement"
    assert family_of("«X» rayonu hangi oblasta bağlıdır?") == "rayon"
    assert family_of("«X» oblastının idari merkezi neresi?") == "oblast"
    assert family_of("«X» ayıl aymağında hangi yerleşimler bulunuyor?") == "ayil"
    assert family_of("«X» belgesi hangi idari birimle ilişkilidir?") == "legal"
    assert family_of("«X» duyurusu hangi idari birimle ilişkilidir?") == "agency"
    assert family_of("Уу ile Төө arasındaki ilişki nedir?") == "relation"


# ---------------------------------------------------------------- okuma
def test_read_jsonl_skips_malformed(tmp_path: Path):
    path = tmp_path / "a.jsonl"
    path.write_text(
        '{"messages":[{"role":"user","content":"S1"},{"role":"assistant","content":"C1"}]}\n'
        "bozuk satır\n"
        '{"messages":[]}\n'
        "\n"
        '{"messages":[{"role":"user","content":"S2"},{"role":"assistant","content":"C2"}]}\n',
        encoding="utf-8",
    )
    items, malformed = read_jsonl(path, "academic")
    assert [i.question for i in items] == ["S1", "S2"]
    assert malformed == 2


# ----------------------------------------------------------- tekilleştirme
def test_dedupe_prefers_academic_record():
    academic = [item("Aynı Soru?", "akademik cevap", "academic")]
    graph = [item("aynı  soru?", "grafik cevap", "graph")]
    merged, stats = dedupe(academic, graph)

    assert len(merged) == 1
    assert merged[0].origin == "academic"
    assert merged[0].answer == "akademik cevap"
    assert stats["graph_dropped_duplicate"] == 1
    assert stats["academic_dropped_duplicate"] == 0


def test_dedupe_keeps_longer_graph_answer_when_much_richer():
    academic = [item("Soru?", "kısa", "academic")]
    graph = [item("Soru?", "ç" * 100, "graph")]
    merged, _ = dedupe(academic, graph)

    assert len(merged) == 1
    assert merged[0].origin == "graph"  # %25'ten fazla uzunsa grafik korunur


def test_dedupe_keeps_distinct_questions():
    merged, _ = dedupe([item("S1")], [item("S2"), item("S3")])
    assert len(merged) == 3


# ------------------------------------------------------------------ bölme
def _make_items(n_per_family: int = 40) -> list[Item]:
    items: list[Item] = []
    for f in range(4):
        for i in range(n_per_family):
            items.append(item(f"«Birim {f}-{i}» yerleşimi hangi idari birime bağlıdır?"))
    for i in range(5):  # küçük aile
        items.append(item(f"{41700000000000 + i} kodlu СОАТЕ birimi nedir?"))
    return items


def test_split_ratios_and_no_leakage():
    items = _make_items()
    splits, per_family = split_stratified(items, 0.9, 0.05, 0.05, seed=42)
    verify_splits(splits)

    total = sum(len(v) for v in splits.values())
    assert total == len(items)
    assert abs(len(splits["train"]) / total - 0.90) < 0.02
    assert abs(len(splits["validation"]) / total - 0.05) < 0.02
    assert abs(len(splits["test"]) / total - 0.05) < 0.02

    # katmanlama: her büyük ailede val ve test dolu
    assert per_family["settlement"]["validation"] >= 1
    assert per_family["settlement"]["test"] >= 1
    # küçük aile (5 kayıt) train'e düşer
    assert per_family["soate_code"]["total"] == 5


def test_split_is_deterministic():
    items = _make_items()
    a, _ = split_stratified(items, 0.9, 0.05, 0.05, seed=42)
    b, _ = split_stratified(items, 0.9, 0.05, 0.05, seed=42)
    assert [i.question for i in a["test"]] == [i.question for i in b["test"]]

    c, _ = split_stratified(items, 0.9, 0.05, 0.05, seed=7)
    assert [i.question for i in c["test"]] != [i.question for i in a["test"]]


def test_split_rejects_bad_ratios():
    with pytest.raises(ValueError):
        split_stratified(_make_items(4), 0.8, 0.05, 0.05, seed=1)


def test_verify_splits_detects_leakage():
    splits = {
        "train": [item("Aynı soru?")],
        "validation": [item("aynı  SORU?")],
        "test": [],
    }
    with pytest.raises(AssertionError):
        verify_splits(splits)


# ------------------------------------------------------------------ yazma
def test_write_jsonl_format(tmp_path: Path):
    path = tmp_path / "out.jsonl"
    write_jsonl(path, [item("S?", "C!")])
    payload = json.loads(path.read_text(encoding="utf-8").strip())

    assert set(payload) == {"messages"}
    assert payload["messages"][0] == {"role": "user", "content": "S?"}
    assert payload["messages"][1] == {"role": "assistant", "content": "C!"}

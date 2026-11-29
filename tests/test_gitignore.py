""".gitignore sözleşmesi testleri (git kurulu olmadan)."""

from __future__ import annotations

from pathlib import Path

from scripts.verify_gitignore import (
    MUST_IGNORE,
    MUST_TRACK,
    is_ignored,
    load_rules,
    matches,
    Rule,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def rules():
    return load_rules(PROJECT_ROOT / ".gitignore")


# ---------------------------------------------------------------- eşleştirme
def test_dir_pattern_matches_children():
    rule = Rule(pattern="data/raw", negate=False, dir_only=True, has_slash=True)
    assert matches(rule, "data/raw/_manifest.jsonl")
    assert matches(rule, "data/raw")


def test_bare_glob_matches_any_depth():
    rule = Rule(pattern="*.log", negate=False, dir_only=False, has_slash=False)
    assert matches(rule, "logs/fetch_cbd.log")
    assert matches(rule, "a/b/c.log")
    assert not matches(rule, "a/b/c.json")


def test_negation_wins_on_last_match():
    ruleset = [
        Rule(pattern="data/external/*.jsonl", negate=False, dir_only=False, has_slash=True),
        Rule(pattern="data/external/evren_veriseti.jsonl", negate=True, dir_only=False, has_slash=True),
    ]
    assert is_ignored("data/external/other.jsonl", ruleset)
    assert not is_ignored("data/external/evren_veriseti.jsonl", ruleset)


def test_graph_summary_exception():
    ruleset = rules()
    assert is_ignored("graphify-out/graph.json", ruleset)
    assert is_ignored("graphify-out/graph.html", ruleset)
    assert not is_ignored("graphify-out/GRAPH_SUMMARY.md", ruleset)


# ------------------------------------------------------------ yeniden üretim
def test_academic_input_is_tracked_for_reproducibility():
    """Master set bu dosyadan sıfırdan üretilebilmeli → commit'e girmeli."""
    ruleset = rules()
    rel = "data/external/evren_veriseti.jsonl"
    assert rel in MUST_TRACK
    assert rel not in MUST_IGNORE
    assert not is_ignored(rel, ruleset)


def test_academic_input_is_small_enough_to_track():
    path = PROJECT_ROOT / "data/external/evren_veriseti.jsonl"
    if not path.exists():
        import pytest

        pytest.skip("akademik girdi yok")
    assert path.stat().st_size < 1_000_000  # 1 MB altı


def test_other_external_jsonl_still_ignored():
    ruleset = rules()
    assert is_ignored("data/external/baska_bir_set.jsonl", ruleset)


def test_dist_upload_folder_ignored():
    """Yükleme paketi türetilmiş çıktıdır; GitHub'a girmez."""
    ruleset = rules()
    assert is_ignored("dist/huggingface/train.jsonl", ruleset)
    assert is_ignored("dist/huggingface/README.md", ruleset)


def test_large_data_still_ignored():
    ruleset = rules()
    for rel in (
        "data/raw/_manifest.jsonl",
        "data/corpus_md/legal/4-837.md",
        "data/processed/kirgizistan_qa_master.jsonl",
        "data/processed/train.jsonl",
    ):
        assert is_ignored(rel, ruleset)


def test_code_and_reports_tracked():
    ruleset = rules()
    for rel in (
        "scripts/build_master_qa.py",
        "scripts/verify_gitignore.py",
        "schemas/record.py",
        "tests/test_master_qa.py",
        "config/sources.yaml",
        "README.md",
        "HUGGINGFACE_README.md",
        ".gitattributes",
    ):
        assert not is_ignored(rel, ruleset)


def test_gitattributes_marks_pdf_binary():
    """PDF'e satır sonu dönüşümü uygulanırsa xref ofsetleri bozulur."""
    attrs = (PROJECT_ROOT / ".gitattributes").read_text(encoding="utf-8")
    assert "*.pdf" in attrs and "binary" in attrs
    # test fixture'ı gerçekten ikili muamele görmeli
    import subprocess

    try:
        result = subprocess.run(
            ["git", "check-attr", "binary", "tests/fixtures/sample.pdf"],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (FileNotFoundError, subprocess.SubprocessError):
        import pytest

        pytest.skip("git kurulu değil")
    if result.returncode != 0:
        import pytest

        pytest.skip("git deposu değil")
    assert "binary: set" in result.stdout

"""Manifest, parse ve corpus üretimi entegrasyon testleri."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import yaml

from schemas.record import DocType
from scripts.lib.corpus import write_markdown
from scripts.lib.manifest import Manifest, ManifestEntry, slugify, url_stem
from scripts.parse_to_jsonl import (
    build_record,
    collect_entries,
    enrich_from_metadata,
    normalize_doc_type,
)


def _entry(path: Path, **overrides) -> ManifestEntry:
    payload = {
        "url": "https://mkk.gov.kg/ru/aksy-kerben/27/",
        "path": str(path),
        "sha256": "0" * 64,
        "bytes": path.stat().st_size if path.exists() else 0,
        "fetched_at": "2026-11-28T09:00:00+00:00",
        "doc_type": "announcement",
        "language": "ru",
        "title": "Аксы районунун Кербен шаарынын мэриясы",
        "ext": path.suffix,
        "extra": {"wp_id": 101, "date": "2026-11-27T09:29:35"},
    }
    payload.update(overrides)
    return ManifestEntry(**payload)


# ------------------------------------------------------------------- manifest
def test_slugify_keeps_cyrillic_and_strips_symbols():
    assert slugify("Аксы районунун / Кербен?") == "Аксы-районунун-Кербен"
    assert slugify("") == "doc"
    assert url_stem("https://x.kg/wp-content/uploads/2026/11/План-кырг.pdf") == "План-кырг"
    assert url_stem("https://www.stat.gov.kg/ru/klassifikatory/") == "klassifikatory"


def test_manifest_roundtrip(tmp_path: Path):
    manifest_path = tmp_path / "_manifest.jsonl"
    destination = tmp_path / "raw" / "json" / "mkk" / "posts-1.json"
    manifest = Manifest(manifest_path)

    entry = manifest.save(
        url="https://mkk.gov.kg/x",
        content=b'{"a":1}',
        destination=destination,
        doc_type="announcement",
        language="kg",
        title="Test",
        extra={"wp_id": 1},
    )
    assert entry.sha256 and entry.bytes == 7
    assert destination.exists()

    reloaded = Manifest(manifest_path)
    assert "https://mkk.gov.kg/x" in reloaded
    assert reloaded.get("https://mkk.gov.kg/x").extra["wp_id"] == 1
    assert len(reloaded) == 1

    # dosya silinirse resume indeksinden düşer
    destination.unlink()
    assert "https://mkk.gov.kg/x" not in Manifest(manifest_path)


# ---------------------------------------------------------------- doc_type map
def test_normalize_doc_type_from_ref_type(tmp_path: Path):
    f = tmp_path / "4-837.docx"
    f.write_bytes(b"PK")
    entry = _entry(
        f,
        doc_type="law_document",
        ext=".docx",
        extra={"ref_type": "Постановление"},
    )
    assert normalize_doc_type(entry) is DocType.GOVT_ACT

    entry.extra = {"ref_type": "Закон"}
    assert normalize_doc_type(entry) is DocType.LAW

    entry.extra = {}
    assert normalize_doc_type(entry) is DocType.REGULATION


# --------------------------------------------------------------------- parse
def test_build_record_extracts_refs_and_language(tmp_path: Path):
    html = tmp_path / "page.html"
    html.write_text(
        "<html><body><h1>Аксы районунун Кербен шаарынын мэриясы</h1>"
        "<p>Жергиликтүү кеңештин жыйыны болуп өттү.</p></body></html>",
        encoding="utf-8",
    )
    entry = _entry(html, ext=".html", language="kg", url="https://mkk.gov.kg/aksy-kerben/27/")
    record = build_record(entry, max_chars=10_000)

    assert record is not None
    assert record.doc_type is DocType.ANNOUNCEMENT
    assert record.region_oblast == "Жалал-Абад областы"
    assert record.district_rayon == "Аксы району"
    assert record.administrative_unit and "Кербен" in record.administrative_unit
    assert record.language.value == "kg"
    assert "Жергиликтүү кеңештин" in record.content_raw


def test_build_record_skips_binary(tmp_path: Path):
    archive = tmp_path / "data.zip"
    archive.write_bytes(b"PK\x03\x04")
    entry = _entry(archive, ext=".zip", doc_type="stat_table")
    assert build_record(entry, max_chars=1000) is None


def test_build_record_truncates_content(tmp_path: Path):
    page = tmp_path / "long.html"
    page.write_text("<html><body><p>" + "сөз " * 500 + "</p></body></html>", encoding="utf-8")
    record = build_record(_entry(page, ext=".html"), max_chars=50)
    assert record is not None and len(record.content_raw) <= 50


def test_soate_table_detected_and_national(tmp_path: Path):
    """klassifikatory sayfasındaki СОАТЕ XLSX'i soate_classifier olarak sınıflanmalı."""
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "СОАТЕ"
    ws.append(["Код", "Наименование", "Аталышы"])
    ws.append(["41700000000000", "Кыргызская Республика", "Кыргыз Республикасы"])
    ws.append(["41702000000000", "Иссык-Кульская область", "Ысык-Көл облусу"])
    path = tmp_path / "a286bc6b-aea0-4c16-aebe-9a972cd33ba5.xlsx"
    wb.save(path)

    entry = _entry(
        path,
        ext=".xlsx",
        doc_type="stat_table",
        title="Государственный классификатор (СОАТЕ)",
        extra={},
    )
    record = build_record(entry, max_chars=100_000)
    assert record is not None
    assert record.doc_type is DocType.SOATE_CLASSIFIER
    assert record.region_oblast is None  # ulusal belge, tek bölgeye atanmaz
    assert record.district_rayon is None
    assert "СОАТЕ" in record.title.upper()


def test_uuid_title_replaced_for_soate(tmp_path: Path):
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "СОАТЕ"
    ws.append(["СОАТЕ", "Код", "Наименование"])
    ws.append(["", "41700000000000", "Кыргызская Республика"])
    path = tmp_path / "d2f3e4a5-b6c7-4d8e-9f00-112233445566.xlsx"
    wb.save(path)

    entry = _entry(
        path,
        ext=".xlsx",
        doc_type="stat_table",
        title="d2f3e4a5-b6c7-4d8e-9f00-112233445566.xlsx",
        extra={},
    )
    record = build_record(entry, max_chars=100_000)
    assert record is not None
    assert "СОАТЕ" in record.title


def test_national_law_does_not_take_region_from_body(tmp_path: Path):
    page = tmp_path / "law.html"
    page.write_text(
        "<html><body><h1>Закон КР «О местном самоуправлении»</h1>"
        "<p>Настоящий Закон регулирует отношения в городе Бишкек и Ошской области.</p>"
        "</body></html>",
        encoding="utf-8",
    )
    entry = _entry(page, ext=".html", doc_type="law", language="ru")
    record = build_record(entry, max_chars=10_000)
    assert record is not None
    assert record.doc_type is DocType.LAW
    # Gövdede bölge adı geçse de ulusal mevzuata bölge atanmaz
    assert record.region_oblast is None


def test_enrich_from_metadata_tolerates_string_status(tmp_path: Path):
    """Gerçek API'de status düz metin olabilir; parse çökmemeli."""
    docx_path = tmp_path / "1-4.docx"
    docx_path.write_bytes(b"PK")
    json_path = tmp_path / "1-4.json"
    json_path.write_text(
        json.dumps(
            {
                "documentCode": "1-4",
                "refTypeId": "Закон",
                "status": "Изменения",
                "dateAdopted": "1978-04-20T00:00:00",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    docx_entry = _entry(docx_path, ext=".docx", doc_type="law_document", extra={"document_code": "1-4"})
    meta_entry = _entry(json_path, ext=".json", doc_type="law", extra={"document_code": "1-4"})

    enriched = enrich_from_metadata([meta_entry, docx_entry])
    target = next(e for e in enriched if e.ext == ".docx")
    assert target.extra["ref_type"] == "Закон"
    assert target.extra["status"] == "Изменения"
    assert normalize_doc_type(target) is DocType.LAW


def test_enrich_from_metadata_merges_ref_type(tmp_path: Path):
    docx_path = tmp_path / "4-837.docx"
    docx_path.write_bytes(b"PK")
    json_path = tmp_path / "4-837.json"
    json_path.write_text(
        json.dumps(
            {
                "documentCode": "4-837",
                "refTypeId": {"nameRus": "Закон"},
                "status": {"nameRus": "Действует"},
                "dateAdopted": "1991-04-19T00:00:00",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    docx_entry = _entry(
        docx_path,
        ext=".docx",
        doc_type="law_document",
        extra={"document_code": "4-837"},
    )
    meta_entry = _entry(json_path, ext=".json", doc_type="law", extra={"document_code": "4-837"})

    enriched = enrich_from_metadata([meta_entry, docx_entry])
    target = next(e for e in enriched if e.ext == ".docx")
    assert target.extra["ref_type"] == "Закон"
    assert normalize_doc_type(target) is DocType.LAW


# -------------------------------------------------------------------- corpus
def test_write_markdown_front_matter_and_structure(tmp_path: Path):
    html = tmp_path / "page.html"
    html.write_text(
        "<html><body><h1>Чоң-Алай айыл өкмөтү</h1><p>Бюджет талкууланды.</p></body></html>",
        encoding="utf-8",
    )
    entry = _entry(
        html,
        ext=".html",
        url="https://mkk.gov.kg/ky/osh-chong-alay/25/",
        doc_type="announcement",
    )
    record = build_record(entry, max_chars=10_000)
    assert record is not None

    corpus_root = tmp_path / "corpus"
    path = write_markdown(record, entry, corpus_root, set())

    assert path.exists()
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n")
    front = yaml.safe_load(text.split("---\n")[1])
    assert front["doc_type"] == "announcement"
    assert front["region_oblast"] == "Ош областы"
    assert front["corpus_category"] == "agency"
    assert front["source_url"] == "https://mkk.gov.kg/ky/osh-chong-alay/25/"
    assert "## İlişkili Birimler" in text
    assert "[[Ош областы]]" in text
    assert front["raw_path"].endswith("page.html")


def test_write_markdown_legal_goes_under_legal(tmp_path: Path):
    docx_path = tmp_path / "law.docx"
    docx_path.write_bytes(b"PK")
    entry = _entry(
        docx_path,
        url="https://cbd.minjust.gov.kg/api/v1/GetFile?refId=42",
        doc_type="law",
        ext=".docx",
        title="Закон КР «О местном самоуправлении»",
        extra={"document_code": "4-837", "ref_type": "Закон"},
    )
    # docx ikili içerik; metin çıkarımı boş döner → doğrudan kayıt kur
    from schemas.record import KirgizistanRecord, Language, SourceDomain

    record = KirgizistanRecord(
        source_domain=SourceDomain.CBD,
        source_url=entry.url,
        doc_type=DocType.LAW,
        language=Language.RU,
        title=entry.title,
        content_raw="Жергиликтүү өз алдынча башкаруу жөнүндө мыйзам",
        scraped_at=datetime(2026, 11, 28, tzinfo=timezone.utc),
    )
    path = write_markdown(record, entry, tmp_path / "corpus", set())
    assert path.parent.name == "legal"
    assert path.name == "4-837.md"


# --------------------------------------------------------- collect_entries
def test_collect_entries_skips_cbd_metadata_when_docx_exists(tmp_path: Path):
    docx_path = tmp_path / "4-837.docx"
    docx_path.write_bytes(b"PK")
    json_path = tmp_path / "4-837.json"
    json_path.write_text(json.dumps({"documentCode": "4-837"}), encoding="utf-8")

    docx_entry = _entry(
        docx_path,
        url="https://cbd.minjust.gov.kg/api/v1/GetFile?refId=42",
        doc_type="law",
        ext=".docx",
        extra={"document_code": "4-837"},
    )
    meta_entry = _entry(
        json_path,
        url="https://cbd.minjust.gov.kg/api/v1/GetDocument?DocumentCode=4-837",
        doc_type="law",
        ext=".json",
        extra={"document_code": "4-837"},
    )

    class _FakeManifest:
        def entries(self):
            return [meta_entry, docx_entry]

    kept = collect_entries(_FakeManifest().entries())
    assert [e.ext for e in kept] == [".docx"]

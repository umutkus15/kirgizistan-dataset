"""Metin çıkarma testleri (HTML, XLSX, DOCX, JSON)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.lib.extract import (
    cbd_metadata_to_record,
    docx_to_text,
    extract_text,
    html_title,
    html_to_text,
    mkk_item_to_record,
    xlsx_to_markdown,
)

MKK_HTML = """
<html><head><title>Башкы бет</title></head><body>
<nav>MENU</nav>
<h1>Аксы районунун Кербен шаарынын мэриясы</h1>
<article><p>Жергиликтүү кеңештин жыйыны болду.</p>
<script>var x=1;</script>
<ul><li>Биринчи</li><li>Экинчи</li></ul></article>
<footer>copyright</footer></body></html>
"""


def test_html_to_text_drops_boilerplate():
    text = html_to_text(MKK_HTML)
    assert "MENU" not in text and "copyright" not in text and "var x=1" not in text
    assert "Жергиликтүү кеңештин жыйыны" in text
    assert "Биринчи" in text


def test_html_title_prefers_h1():
    assert html_title(MKK_HTML) == "Аксы районунун Кербен шаарынын мэриясы"


def test_xlsx_to_markdown(tmp_path: Path):
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "Nüfus"
    ws.append(["Bölge", "2025", "2026"])
    ws.append(["Ош областы", 1400000, 1410000])
    ws.append([None, None, None])
    ws.append(["Баткен областы", 560000, 565000])
    path = tmp_path / "table.xlsx"
    wb.save(path)

    md = xlsx_to_markdown(path)
    assert "### Sayfa: Nüfus" in md
    assert "| Bölge | 2025 | 2026 |" in md
    assert "Ош областы" in md
    assert "Баткен областы" in md


def test_docx_to_text_including_tables(tmp_path: Path):
    import docx

    document = docx.Document()
    document.add_paragraph("Кыргыз Республикасынын Мыйзамы")
    table = document.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "Берене"
    table.rows[0].cells[1].text = "Мааниси"
    path = tmp_path / "law.docx"
    document.save(path)

    text = docx_to_text(path)
    assert "Мыйзамы" in text
    assert "Берене | Мааниси" in text


def test_mkk_item_to_record():
    payload = {
        "title": {"rendered": "Жаңы <b>долбоор</b>"},
        "content": {"rendered": "<p>Айыл өкмөтүндө жыйын</p>"},
        "link": "https://mkk.gov.kg/x/",
        "date": "2026-11-25T10:00:00",
    }
    title, text = mkk_item_to_record(payload)
    assert title == "Жаңы долбоор"
    assert "Айыл өкмөтүндө жыйын" in text
    assert "Kaynak: https://mkk.gov.kg/x/" in text


def test_cbd_metadata_to_record():
    payload = {
        "documentCode": "4-837",
        "nameRus": "Закон КР «О местном самоуправлении»",
        "dateAdopted": "1991-04-19T00:00:00",
        "number": "437-XII",
        "refTypeId": {"nameRus": "Закон"},
        "authoritiesId": {"nameRus": "Жогорку Кенеш КР"},
        "status": {"nameRus": "Действует"},
        "klassificator": [{"code": "010.000", "nameRus": "ГОСУДАРСТВЕННОЕ УСТРОЙСТВО"}],
        "kluchSlov": [{"nameRus": "местное самоуправление"}],
    }
    title, text = cbd_metadata_to_record(payload)
    assert title.startswith("Закон КР")
    assert "Belge kodu: 4-837" in text
    assert "Sınıflandırma: 010.000" in text


def test_extract_text_json_dispatch(tmp_path: Path):
    path = tmp_path / "posts-1.json"
    path.write_text(
        json.dumps(
            {
                "title": {"rendered": "Duyuru"},
                "content": {"rendered": "<p>Metin</p>"},
                "link": "https://mkk.gov.kg/a/",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    title, text = extract_text(path, "mkk.gov.kg")
    assert title == "Duyuru"
    assert "Metin" in text


def test_extract_text_unsupported_returns_empty(tmp_path: Path):
    path = tmp_path / "archive.zip"
    path.write_bytes(b"PK\x03\x04")
    title, text = extract_text(path, "stat.gov.kg")
    assert text == ""


def test_pdf_roundtrip_if_sample_available():
    pytest.importorskip("pdfplumber")
    sample = Path(__file__).parent / "fixtures" / "sample.pdf"
    if not sample.exists():
        pytest.skip("sample.pdf fixture yok")
    from scripts.lib.extract import pdf_to_text

    text = pdf_to_text(sample)
    assert "SOATE GK 003-2025" in text
    assert "41702205805000" in text
    assert "Karakol ayyl aymagy" in text

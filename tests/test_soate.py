"""SOATE tablosu ayrıştırma ve birim→kayıt dönüşümü testleri."""

from __future__ import annotations

from pathlib import Path

import pytest

from schemas.record import DocType, KirgizistanRecord, Language
from scripts.lib.manifest import ManifestEntry
from scripts.lib.soate import (
    SoateRow,
    SoateUnit,
    build_units,
    classify_code,
    looks_like_soate,
    read_rows,
    soate_units_from_xlsx,
)
from scripts.parse_to_jsonl import expand_entry

REAL_SAMPLE = (
    Path(__file__).resolve().parents[1]
    / "data"
    / "raw"
    / "xlsx"
    / "stat"
    / "a286bc6b-aea0-4c16-aebe-9a972cd33ba5.xlsx"
)


# ------------------------------------------------------------------ kod sınıfı
@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("41700000000000", "country"),
        ("41702000000000", "oblast"),
        ("41702200000000", "aggregate"),  # Районы X области
        ("41702205000000", "rayon"),
        ("41702205800000", "aggregate"),  # Айылные аймаки X района
        ("41702205805000", "ayil"),
        ("41702205805010", "ayil"),  # yerleşim, birim ön ekiyle birleşir
        ("41702215600000", "aggregate"),  # Города районного значения
        ("41702215600010", "rayon_city"),
        ("41708400000000", "aggregate"),  # Города областного значения
        ("41708400000010", "oblast_city"),
        ("41711000000000", "oblast"),  # г.Бишкек
        ("41711201000000", "rayon"),  # Ленинский район
        ("41721000000000", "oblast"),  # г.Ош
        ("abc", None),
    ],
)
def test_classify_code(code: str, expected: str | None):
    assert classify_code(code) == expected


# ------------------------------------------------------------------ sentetik
def _rows() -> list[SoateRow]:
    return [
        SoateRow("41700000000000", "Кыргызская Республика", "Кыргыз Республикасы"),
        SoateRow("41702000000000", "Иссык-Кульская область", "Ысык-Көл облусу", "г.Каракол", "Каракол ш."),
        SoateRow("41702200000000", "Районы Иссык-Кульской области", "Ысык-Көл облусунун райондору"),
        SoateRow("41702205000000", "Ак-Сууйский район", "Ак-Суу району", "с.Ак-Суу", "Ак-Суу а."),
        SoateRow("41702215000000", "Иссык-Кульский район", "Ысык-Көл району", "с.Чолпон", "Чолпон а."),
        SoateRow("41702205800000", "Айылные аймаки Ак-Суйского района", "Ак-Суу районунун айылдык аймактары"),
        SoateRow("41702205805000", "Айылный аймак Каракол", "Каракол айылдык аймагы", "с.Каракол", "Каракол а."),
        SoateRow("41702205805010", "Каракол", "Каракол"),
        SoateRow("41702205805020", "Чолпон", "Чолпон"),
        SoateRow("41702215600000", "Города районного значения Иссык-Кульского района", "Ысык-Көл районунун райондук маанидеги шаарлары"),
        SoateRow("41702215600010", "Чолпон-Ата", "Чолпон-Ата"),
        SoateRow("41708000000000", "Чуйская область", "Чүй облусу", "г.Бишкек", "Бишкек ш."),
        SoateRow("41708400000000", "Города областного значения Чуйской области", "Чүй облусунун облустук маанидеги шаарлары"),
        SoateRow("41708400000010", "Токмок", "Токмок"),
        SoateRow("41711000000000", "г.Бишкек", "Бишкек ш."),
        SoateRow("41711200000000", "Районы г.Бишкек", "Бишкек ш. райондору"),
        SoateRow("41711201000000", "Ленинский район", "Ленин району"),
    ]


def test_build_units_hierarchy():
    units = build_units(_rows())
    by_code = {u.code: u for u in units}

    # özet/ülke satırları birim üretmez
    assert "41700000000000" not in by_code
    assert "41702205800000" not in by_code
    assert "41708400000000" not in by_code
    assert "41711200000000" not in by_code

    ayil = by_code["41702205805000"]
    assert ayil.kind == "ayil"
    assert ayil.oblast_name == "Ысык-Көл областы"
    assert ayil.rayon_name == "Ак-Суу району"
    assert ayil.settlements == ["Каракол", "Чолпон"]
    assert ayil.title == "Каракол айылдык аймагы (Ак-Суу району)"
    assert ayil.level == 3

    rayon = by_code["41702205000000"]
    assert rayon.kind == "rayon"
    assert rayon.level == 2
    assert "Каракол айылдык аймагы" in rayon.children

    city = by_code["41702215600010"]
    assert city.kind == "city"
    assert city.rayon_name == "Ысык-Көл району"
    assert city.level == 3

    oblast_city = by_code["41708400000010"]
    assert oblast_city.kind == "city"
    assert oblast_city.rayon_name is None
    assert oblast_city.level == 2

    bishkek = by_code["41711000000000"]
    assert bishkek.oblast_name == "Бишкек шаары"
    assert bishkek.level == 1

    lenin = by_code["41711201000000"]
    assert lenin.kind == "rayon"
    assert lenin.oblast_name == "Бишкек шаары"


def test_orphan_settlement_attached_to_rayon():
    """Üst ayıl aymağı tabloda yoksa yerleşim birim sanılmamalı."""
    rows = [
        SoateRow("41702000000000", "Иссык-Кульская область", "Ысык-Көл облусу"),
        SoateRow("41702205000000", "Ак-Сууйский район", "Ак-Суу району"),
        SoateRow("41702205826030", "Жаңгакты", "Жаңгакты"),
    ]
    units = build_units(rows)
    assert [u.code for u in units] == ["41702000000000", "41702205000000"]
    rayon = next(u for u in units if u.kind == "rayon")
    assert rayon.settlements == ["Жаңгакты"]


def test_to_text_contains_bilingual_names():
    unit = SoateUnit(
        code="41702205805000",
        kind="ayil",
        name_kg="Каракол айылдык аймагы",
        name_ru="Айылный аймак Каракол",
        center_kg="Каракол а.",
        center_ru="с.Каракол",
        oblast_code="41702",
        rayon_code="41702205000000",
        oblast_row_name_ru="Иссык-Кульская область",
        rayon_row_name_kg="Ак-Суу району",
        rayon_row_name_ru="Ак-Сууйский район",
        settlements=["Каракол", "Чолпон"],
    )
    text = unit.to_text()
    assert "СОАТЕ kodu: 41702205805000" in text
    assert "Ad (RU): Айылный аймак Каракол" in text
    assert "Yerleşimler (2): Каракол, Чолпон" in text


# ------------------------------------------------------------- gerçek tablo
@pytest.mark.skipif(not REAL_SAMPLE.exists(), reason="gerçek SOATE xlsx yok")
def test_real_soate_table_counts():
    units = soate_units_from_xlsx(REAL_SAMPLE)
    kinds: dict[str, int] = {}
    for unit in units:
        kinds[unit.kind] = kinds.get(unit.kind, 0) + 1

    assert kinds["oblast"] == 9  # 7 oblast + Бишкек + Ош
    assert kinds["rayon"] == 44
    assert kinds["ayil"] == 230
    assert kinds["city"] == 30
    assert len(units) == 313
    assert sum(len(u.settlements) for u in units) == 1832

    # her ayıl/şehir birimi bir üst rayon ya da oblast taşır
    assert all(u.oblast_name for u in units)


@pytest.mark.skipif(not REAL_SAMPLE.exists(), reason="gerçek SOATE xlsx yok")
def test_real_table_reads_korean_typo_row():
    rows = read_rows(REAL_SAMPLE)
    assert any(r.name_ru == "Айыльный аймак Папан" for r in rows)


# ------------------------------------------------------------ pipeline bağı
def _write_xlsx(path: Path, rows: list[SoateRow]) -> None:
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "СОАТЕ"
    sheet.append(
        ["Код", "Наименование", "Административный центр айылного аймака", "", "Код", "Аталышы", "Айыл аймактын административдик борбору"]
    )
    for row in rows:
        sheet.append(
            [row.code, row.name_ru, row.center_ru, None, row.code, row.name_kg, row.center_kg]
        )
    workbook.save(path)


def _entry(path: Path) -> ManifestEntry:
    return ManifestEntry(
        url="https://www.stat.gov.kg/media/files/soate.xlsx",
        path=str(path),
        sha256="0" * 64,
        bytes=path.stat().st_size,
        fetched_at="2026-11-28T09:00:00+00:00",
        doc_type="stat_table",
        language="ru",
        title="Государственный классификатор (СОАТЕ)",
        ext=".xlsx",
        extra={},
    )


def test_looks_like_soate_synthetic(tmp_path: Path):
    path = tmp_path / "table.xlsx"
    _write_xlsx(path, _rows())
    assert looks_like_soate(path)


def test_expand_entry_splits_soate_into_units(tmp_path: Path):
    path = tmp_path / "soate.xlsx"
    _write_xlsx(path, _rows())
    entry = _entry(path)

    pairs = expand_entry(entry, max_chars=100_000)
    assert len(pairs) == 9  # 3 oblast + 3 rayon + 1 ayıl + 2 şehir

    records = [record for record, _ in pairs]
    assert all(isinstance(r, KirgizistanRecord) for r in records)
    assert {r.doc_type for r in records} == {DocType.SOATE_CLASSIFIER}
    assert {r.language for r in records} == {Language.KG}
    assert len({str(r.source_url) for r in records}) == 9  # fragment ile tekil

    ayil = next(r for r in records if r.administrative_unit == "Каракол айылдык аймагы")
    assert ayil.region_oblast == "Ысык-Көл областы"
    assert ayil.district_rayon == "Ак-Суу району"
    assert str(ayil.source_url).endswith("#41702205805000")
    assert "СОАТЕ kodu: 41702205805000" in ayil.content_raw

    rayon = next(r for r in records if r.district_rayon == "Ак-Суу району" and r.administrative_unit is None)
    assert rayon.title == "Ак-Суу району"

    entries = [entry for _, entry in pairs]
    assert all(e.extra["soate_code"] for e in entries)
    ayil_entry = next(e for e in entries if e.extra["soate_code"] == "41702205805000")
    assert ayil_entry.extra["soate_kind"] == "ayil"
    assert ayil_entry.extra["settlement_count"] == 2


def test_xls_and_zip_support(tmp_path: Path):
    """Üretimde .xls ve .zip dosyaları vardı; ikisi de ayrıştırılmalı."""
    import zipfile

    from openpyxl import Workbook

    xlsx_path = tmp_path / "member.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Регион"
    sheet.append(["Область", "2025"])
    sheet.append(["Баткенская область", 560000])
    workbook.save(xlsx_path)

    archive_path = tmp_path / "data.zip"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.write(xlsx_path, "Годовые данные/member.xlsx")
        archive.writestr("readme.txt", "yok sayılmalı")

    from scripts.lib.extract import zip_members

    members = zip_members(archive_path)
    assert len(members) == 1
    name, content = members[0]
    assert name == "Годовые данные/member.xlsx"
    assert "Баткенская область" in content


def test_zip_slip_members_are_contained(tmp_path: Path):
    """Zip Slip: '../' içeren üye adları geçici dizin dışına yazmamalı."""
    import zipfile

    archive_path = tmp_path / "evil.zip"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("../../evil.xlsx", b"not a real xlsx")

    from scripts.lib.extract import zip_members

    assert zip_members(archive_path) == []


def test_expand_entry_splits_zip_members(tmp_path: Path):
    """ZIP her tablo üyesi için ayrı kayıt üretmeli (tek dev kayıt değil)."""
    import zipfile

    from openpyxl import Workbook

    source = tmp_path / "t.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["Баткенская область", 1])
    workbook.save(source)

    archive_path = tmp_path / "tables.zip"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.write(source, "2019 ВВТ регион.xlsx")
        archive.write(source, "2020 ВВТ регион.xlsx")

    entry = ManifestEntry(
        url="https://www.stat.gov.kg/media/files/x.zip",
        path=str(archive_path),
        sha256="0" * 64,
        bytes=archive_path.stat().st_size,
        fetched_at="2026-11-28T09:00:00+00:00",
        doc_type="stat_table",
        language="ru",
        title="Внешняя торговля",
        ext=".zip",
        extra={},
    )
    pairs = expand_entry(entry, max_chars=100_000)
    assert len(pairs) == 2
    records = [r for r, _ in pairs]
    assert all(r.doc_type is DocType.STAT_TABLE for r in records)
    assert {r.title for r in records} == {"2019 ВВТ регион", "2020 ВВТ регион"}
    assert all(str(r.source_url).startswith("https://www.stat.gov.kg/media/files/x.zip#") for r in records)
    assert all(e.extra["zip_member"] for _, e in pairs)


def test_expand_entry_keeps_non_soate_single(tmp_path: Path):
    page = tmp_path / "page.html"
    page.write_text(
        "<html><body><h1>Классификаторы</h1><p>Методика</p></body></html>", encoding="utf-8"
    )
    entry = ManifestEntry(
        url="https://www.stat.gov.kg/ru/klassifikatory/",
        path=str(page),
        sha256="0" * 64,
        bytes=page.stat().st_size,
        fetched_at="2026-11-28T09:00:00+00:00",
        doc_type="stat_page",
        language="ru",
        title="Классификаторы",
        ext=".html",
        extra={},
    )
    pairs = expand_entry(entry, max_chars=10_000)
    assert len(pairs) == 1

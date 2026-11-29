"""Gazetteer ve dil tespiti testleri (gerçek kaynak metinleriyle)."""

from __future__ import annotations

from scripts.lib.gazetteer import (
    detect_language,
    extract_refs,
    find_oblast,
    find_rayon,
    find_unit,
    oblast_slug,
)


def test_oblast_russian_variants():
    assert find_oblast("Чуйская область, Сокулукский район") == "chuy"
    assert find_oblast("Иссык-Кульская область") == "issyk-kul"
    assert find_oblast("Джалал-Абадская область") == "jalal-abad"


def test_oblast_kyrgyz_variants():
    assert find_oblast("Ош облусунун Чоң-Алай району") == "osh"
    assert find_oblast("Ысык-Көл областы") == "issyk-kul"


def test_rayon_lookup_ru_kg():
    assert find_rayon("Сокулукский район") == "sokuluk"
    assert find_rayon("Чоң-Алай районунун") == "chong-alay"
    assert find_rayon("Ноокатский район") == "nookat"


def test_refs_from_mkk_mayor_title():
    refs = extract_refs(title="Аксы  районунун  Кербен  шаарынын  мэриясы")
    assert refs.district_rayon == "Аксы району"
    assert refs.region_oblast == "Жалал-Абад областы"
    assert refs.administrative_unit and "Кербен" in refs.administrative_unit


def test_refs_from_ayil_okmotu():
    refs = extract_refs(title="Чоң-Алай айыл өкмөтү")
    assert refs.district_rayon == "Чоң-Алай району"
    assert refs.region_oblast == "Ош областы"
    assert "айыл өкмөтү" in (refs.administrative_unit or "")


def test_unit_capture_russian():
    unit = find_unit("Сельская управа Кара-Суу")
    assert unit is not None and "Кара-Суу" in unit


def test_detect_language_by_url_prefix():
    assert detect_language("", "https://mkk.gov.kg/ru/post") == "ru"
    assert detect_language("", "https://stat.gov.kg/kg/klassifikatory/") == "kg"


def test_detect_language_by_text():
    kg_text = "Жергиликтүү өз алдынча башкаруу органдары жана айыл өкмөттөрү үчүн"
    ru_text = "О местном государственном управлении и местном самоуправлении в Кыргызской Республике"
    assert detect_language(kg_text) == "kg"
    assert detect_language(ru_text) == "ru"


def test_oblast_slug_roundtrip():
    assert oblast_slug("Ош областы") == "osh"
    assert oblast_slug(None) is None
    assert oblast_slug("Bilinmeyen") is None

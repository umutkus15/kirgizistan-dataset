"""Şema doğrulama testleri."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from schemas.record import DocType, KirgizistanRecord, Language, SourceDomain


def _base(**overrides):
    payload = {
        "source_domain": "mkk.gov.kg",
        "source_url": "https://mkk.gov.kg/foo/",
        "doc_type": "announcement",
        "language": "kg",
        "title": "  Test   başlık ",
        "content_raw": "  çok   boşluklu\n\nmetin ",
        "scraped_at": datetime(2026, 11, 28, tzinfo=timezone.utc),
    }
    payload.update(overrides)
    return payload


def test_stat_kg_alias_normalized():
    record = KirgizistanRecord(**_base(source_domain="stat.kg"))
    assert record.source_domain is SourceDomain.STAT
    assert record.source_domain.value == "stat.gov.kg"


def test_whitespace_collapsed():
    record = KirgizistanRecord(**_base())
    assert record.title == "Test başlık"
    assert record.content_raw == "çok boşluklu\n\nmetin"


def test_content_newlines_preserved():
    record = KirgizistanRecord(
        **_base(content_raw="Satır 1\nSatır 2\n\n\n\nSatır 3   \n")
    )
    assert record.content_raw == "Satır 1\nSatır 2\n\nSatır 3"


def test_blank_optional_fields_become_none():
    record = KirgizistanRecord(**_base(region_oblast="  ", district_rayon=""))
    assert record.region_oblast is None
    assert record.district_rayon is None


def test_empty_title_rejected():
    with pytest.raises(ValidationError):
        KirgizistanRecord(**_base(title="   "))


def test_naive_datetime_rejected():
    with pytest.raises(ValidationError):
        KirgizistanRecord(**_base(scraped_at=datetime(2026, 11, 28)))


def test_jsonl_roundtrip():
    record = KirgizistanRecord(**_base(doc_type="law", language="ru"))
    line = record.model_dump_json()
    restored = KirgizistanRecord.model_validate_json(line)
    assert restored == record
    assert '"doc_type":"law"' in line


def test_all_doc_types_accepted():
    for doc_type in DocType:
        record = KirgizistanRecord(**_base(doc_type=doc_type.value))
        assert record.doc_type is doc_type


def test_language_enum():
    assert Language("kg") is Language.KG
    with pytest.raises(ValueError):
        Language("en")

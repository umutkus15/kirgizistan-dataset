"""Veri setinin tek doğruluk kaynağı olan Pydantic şeması."""

from __future__ import annotations

import re
from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import AwareDatetime, BaseModel, Field, HttpUrl, field_validator


class SourceDomain(str, Enum):
    STAT = "stat.gov.kg"
    CBD = "cbd.minjust.gov.kg"
    MKK = "mkk.gov.kg"


class DocType(str, Enum):
    SOATE_CLASSIFIER = "soate_classifier"
    STAT_TABLE = "stat_table"
    STAT_PAGE = "stat_page"
    LAW = "law"
    REGULATION = "regulation"
    GOVT_ACT = "govt_act"
    ANNOUNCEMENT = "announcement"
    VACANCY_ANNOUNCEMENT = "vacancy_announcement"
    AGENCY_PAGE = "agency_page"


class Language(str, Enum):
    KG = "kg"
    RU = "ru"


# stat.kg -> stat.gov.kg (TLS sertifikası geçersiz, kanonik alan adı farklı)
_DOMAIN_ALIASES = {
    "stat.kg": SourceDomain.STAT,
    "www.stat.kg": SourceDomain.STAT,
    "stat.gov.kg": SourceDomain.STAT,
    "www.stat.gov.kg": SourceDomain.STAT,
    "cbd.minjust.gov.kg": SourceDomain.CBD,
    "www.cbd.minjust.gov.kg": SourceDomain.CBD,
    "mkk.gov.kg": SourceDomain.MKK,
    "www.mkk.gov.kg": SourceDomain.MKK,
}


class KirgizistanRecord(BaseModel):
    """data/processed/kirgizistan_raw.jsonl içindeki tek satır."""

    source_domain: SourceDomain
    source_url: HttpUrl
    doc_type: DocType
    language: Language
    region_oblast: Optional[str] = None
    district_rayon: Optional[str] = None
    administrative_unit: Optional[str] = None
    title: str = Field(min_length=1)
    content_raw: str
    scraped_at: AwareDatetime

    @field_validator("source_domain", mode="before")
    @classmethod
    def _normalize_domain(cls, value: object) -> object:
        if isinstance(value, str):
            key = value.strip().lower()
            if key in _DOMAIN_ALIASES:
                return _DOMAIN_ALIASES[key]
        return value

    @field_validator("title", mode="before")
    @classmethod
    def _normalize_title(cls, value: object) -> object:
        if isinstance(value, str):
            return " ".join(value.split())
        return value

    @field_validator("content_raw", mode="before")
    @classmethod
    def _normalize_content(cls, value: object) -> object:
        """Satır sonlarını korur, yatay boşluğu sadeleştirir."""
        if not isinstance(value, str):
            return value
        text = value.replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " ")
        text = re.sub(r"[ \t\f\v]+", " ", text)
        text = re.sub(r" *\n *", "\n", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()

    @field_validator("region_oblast", "district_rayon", "administrative_unit")
    @classmethod
    def _blank_to_none(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        value = value.strip()
        return value or None


def record_to_jsonl(record: KirgizistanRecord) -> str:
    """AwareDatetime'i ISO-8601 olarak koruyan tekil JSONL satırı."""
    return record.model_dump_json(exclude_none=False)


__all__ = [
    "KirgizistanRecord",
    "SourceDomain",
    "DocType",
    "Language",
    "record_to_jsonl",
    "datetime",
]

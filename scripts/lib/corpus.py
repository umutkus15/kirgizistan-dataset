"""Graphify uyumlu Markdown korpusu üretimi.

Her kayıt `data/corpus_md/` altında YAML front-matter'lı tek bir `.md` dosyasına
yazılır. Dosyalar arasında gazetteer tabanlı `[[wiki-link]]`'ler kurulur; böylece
graphify çalıştırıldığında idari birim ↔ mevzuat ↔ duyuru kenarları çıkar.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from .gazetteer import OBLASTS, RAYONS, oblast_slug
from .manifest import ManifestEntry, slugify
from schemas.record import KirgizistanRecord

_MAX_BODY_CHARS = 200_000


def _front_matter(data: dict[str, Any]) -> str:
    dumped = yaml.safe_dump(
        data, allow_unicode=True, sort_keys=False, default_flow_style=False
    ).strip()
    return f"---\n{dumped}\n---\n"


def _category(record: KirgizistanRecord, entry: ManifestEntry) -> str:
    doc_type = record.doc_type.value
    if doc_type == "soate_classifier" or (
        doc_type == "stat_table" and record.region_oblast
    ):
        return "admin_units"
    if doc_type in ("law", "govt_act", "regulation"):
        return "legal"
    if doc_type in ("announcement", "vacancy_announcement", "agency_page"):
        return "agency"
    return "stat"


def _relative_dir(record: KirgizistanRecord, category: str, entry: ManifestEntry) -> Path:
    if category == "admin_units":
        if not record.region_oblast:
            # SOATE gibi ulusal belgeler tek bir bölgeye ait değildir
            return Path("admin_units") / "_national"
        oblast = oblast_slug(record.region_oblast) or "unknown-oblast"
        rayon = None
        if record.district_rayon:
            for slug, (_o, name, _aliases) in RAYONS.items():
                if name == record.district_rayon:
                    rayon = slug
                    break
            if rayon is None:
                # SOATE'de yeni ad (ör. Айтматов району) gazetteer'da yok
                rayon = slugify(record.district_rayon, fallback="unknown-rayon")
        return Path("admin_units") / oblast / (rayon or "_oblast-level")
    if category == "agency":
        date = str(entry.extra.get("date") or entry.fetched_at or "")
        year = date[:4] if re.match(r"\d{4}", date) else "undated"
        month = date[5:7] if re.match(r"\d{4}-\d{2}", date) else "00"
        return Path("agency") / year / month
    if category == "legal":
        return Path("legal")
    return Path("stat")


def _stem(record: KirgizistanRecord, entry: ManifestEntry) -> str:
    candidates = [
        entry.extra.get("document_code"),
        entry.extra.get("wp_id"),
        # SOATE hub sayfaları: dosya adı = wiki-link etiketi (oblast/rayon/birim adı)
        record.administrative_unit if record.doc_type.value == "soate_classifier" else None,
        record.title if record.doc_type.value == "soate_classifier" else None,
        record.administrative_unit,
        record.title,
        entry.extra.get("soate_code"),
        Path(entry.path).stem,
    ]
    for candidate in candidates:
        if candidate:
            slug = slugify(str(candidate), fallback="doc", max_length=70)
            if slug:
                return slug
    return "doc"


def _related_links(record: KirgizistanRecord, category: str) -> list[str]:
    links: list[str] = []
    if record.region_oblast:
        links.append(f"[[{record.region_oblast}]]")
    if record.district_rayon:
        links.append(f"[[{record.district_rayon}]]")
    if record.administrative_unit:
        links.append(f"[[{record.administrative_unit}]]")
    if category == "admin_units":
        # Ulusal SOATE belgeleri bölgeye bağlı değildir; yine de tema hub'ına bağlanır
        links.append("[[Kırgızistan İdari Yapılanması]]")
    if category == "legal":
        links.append("[[Yerel Yönetim Mevzuatı]]")
    if category == "agency":
        links.append("[[MKK Yerel Yönetimler Ajansı]]")
    if category == "stat":
        # Ulusal istatistik tabloları; bölge bilgisi çoğunlukla yok
        links.append("[[Kırgızistan İdari Yapılanması]]")
    return list(dict.fromkeys(links))


THEME_HUBS: dict[str, dict[str, object]] = {
    "Kırgızistan İdari Yapılanması": {
        "topic": "administrative_structure",
        "source": "stat.gov.kg — СОАТЕ (ГК 003-2025)",
        "body": (
            "Kırgızistan Cumhuriyeti'nin idari-bölgesel yapılanması. SOATE "
            "sınıflandırıcısına göre 7 oblast, 2 cumhuriyet statülü şehir "
            "(Бишкек, Ош), 44 rayon, 230 ayıl aymağı ve 30 şehir."
        ),
    },
    "Yerel Yönetim Mevzuatı": {
        "topic": "local_government_law",
        "source": "cbd.minjust.gov.kg — Merkezî Hukuki Bilgi Bankası",
        "body": (
            "Yerel öz yönetim ve yerel devlet idaresine ilişkin yasa, karar ve "
            "tüzükler. Anayasa, «Жергиликтүү мамлекеттик администрация жана "
            "жергиликтүү өз алдынча башкаруу органдары жөнүндө» yasası, "
            "«КР администрациялык-аймактык түзүлүшү тууралуу» yasası ve "
            "bunlara dayanan ikincil düzenlemeler."
        ),
    },
    "MKK Yerel Yönetimler Ajansı": {
        "topic": "agency_announcements",
        "source": "mkk.gov.kg — GAGSMSU",
        "body": (
            "Devlet Hizmeti ve Yerel Öz Yönetim İşleri Devlet Ajansı (GAGSMSU) "
            "duyuruları, yarışmaları, metodik kılavuzları ve raporları."
        ),
    },
}


def write_theme_hubs(corpus_root: Path) -> list[Path]:
    """Graphify'ın wiki-link hub'larını üretir (mevzuat / ajans / idari yapı)."""
    written: list[Path] = []
    for name, spec in THEME_HUBS.items():
        meta = {
            "entity_type": "theme",
            "topic": spec["topic"],
            "source": spec["source"],
            "language": "ru",
            "title": name,
        }
        document = (
            _front_matter(meta)
            + f"\n# {name}\n\n{spec['body']}\n"
            + "\n## Kapsam\n\n"
            + f"- Kaynak: {spec['source']}\n"
        )
        path = corpus_root / f"{name.replace(' ', '-')}.md"
        path.write_text(document, encoding="utf-8")
        written.append(path)
    return written


def write_markdown(
    record: KirgizistanRecord,
    entry: ManifestEntry,
    corpus_root: Path,
    used_paths: set[Path],
) -> Path:
    category = _category(record, entry)
    directory = corpus_root / _relative_dir(record, category, entry)
    directory.mkdir(parents=True, exist_ok=True)

    stem = _stem(record, entry)
    path = directory / f"{stem}.md"
    counter = 2
    while path in used_paths:
        path = directory / f"{stem}-{counter}.md"
        counter += 1
    used_paths.add(path)

    meta: dict[str, Any] = {
        "source_domain": record.source_domain.value,
        "source_url": str(record.source_url),
        "doc_type": record.doc_type.value,
        "language": record.language.value,
        "region_oblast": record.region_oblast,
        "district_rayon": record.district_rayon,
        "administrative_unit": record.administrative_unit,
        "title": record.title,
        "scraped_at": record.scraped_at.isoformat(),
        "corpus_category": category,
        "raw_path": entry.path,
    }
    for key in (
        "document_code",
        "edition_id",
        "wp_id",
        "status",
        "date_adopted",
        "ref_type",
        "soate_code",
        "soate_kind",
        "soate_level",
        "name_kg",
        "name_ru",
        "admin_center_kg",
        "admin_center_ru",
    ):
        value = entry.extra.get(key)
        if value:
            meta[key] = value

    body = record.content_raw[:_MAX_BODY_CHARS]
    related = _related_links(record, category)
    related_block = ""
    if related:
        related_block = "\n## İlişkili Birimler\n\n" + "\n".join(f"- {link}" for link in related) + "\n"

    document = (
        _front_matter(meta)
        + f"\n# {record.title}\n\n"
        + body
        + related_block
        + f"\n## Kaynak\n\n- URL: {record.source_url}\n- Ham dosya: `{entry.path}`\n"
    )
    path.write_text(document, encoding="utf-8")
    return path


def corpus_root_dirs(root: Path) -> list[str]:
    return sorted(p.name for p in root.iterdir() if p.is_dir()) if root.exists() else []


__all__ = ["write_markdown", "write_theme_hubs", "corpus_root_dirs", "OBLASTS", "ManifestEntry"]

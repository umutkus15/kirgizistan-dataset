#!/usr/bin/env python
"""Aşama 2: ham dosyaları JSONL + Markdown korpusuna dönüştürme.

Kullanım:
    python scripts/parse_to_jsonl.py
    python scripts/parse_to_jsonl.py --dry-run --limit 10

Çıktı:
    data/processed/kirgizistan_raw.jsonl
    data/corpus_md/{admin_units,legal,agency,stat}/**.md
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from schemas.record import (  # noqa: E402
    DocType,
    KirgizistanRecord,
    Language,
    SourceDomain,
)
from scripts.lib.config import load_config, project_path, setup_console  # noqa: E402
from scripts.lib.corpus import write_markdown, write_theme_hubs  # noqa: E402
from scripts.lib.extract import extract_text  # noqa: E402
from scripts.lib.gazetteer import (  # noqa: E402
    AdminRefs,
    detect_language,
    extract_refs,
)
from scripts.lib.http import field_name  # noqa: E402
from scripts.lib.manifest import Manifest, ManifestEntry  # noqa: E402
from scripts.lib.soate import (  # noqa: E402
    SoateUnit,
    looks_like_soate,
    soate_units_from_xlsx,
)

_DOCTYPE_ALIASES = {
    "stat_page": DocType.STAT_PAGE,
    "stat_table": DocType.STAT_TABLE,
    "soate_classifier": DocType.SOATE_CLASSIFIER,
    "law": DocType.LAW,
    "govt_act": DocType.GOVT_ACT,
    "regulation": DocType.REGULATION,
    "announcement": DocType.ANNOUNCEMENT,
    "vacancy_announcement": DocType.VACANCY_ANNOUNCEMENT,
    "agency_page": DocType.AGENCY_PAGE,
    "law_document": DocType.REGULATION,  # docx gövdesi; refType ile düzeltilir
}

_REF_TYPE_TO_DOCTYPE = (
    ("закон", DocType.LAW),
    ("кодекс", DocType.LAW),
    ("постановлен", DocType.GOVT_ACT),
    ("указ", DocType.GOVT_ACT),
    ("распоряжен", DocType.GOVT_ACT),
    ("регламент", DocType.REGULATION),
    ("положен", DocType.REGULATION),
    ("правил", DocType.REGULATION),
)

# Ulusal/bölge-üstü belgeler: gövde metninden oblast/rayon çıkarımı yanıltıcı olur
_NATIONAL_DOC_TYPES = {
    DocType.SOATE_CLASSIFIER,
    DocType.LAW,
    DocType.GOVT_ACT,
    DocType.REGULATION,
    DocType.STAT_TABLE,
    DocType.STAT_PAGE,
}

# Başlık yerine geçmeyecek otomatik adlar (dosya kökü, UUID, WP kimliği)
_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)


def normalize_doc_type(entry: ManifestEntry) -> DocType:
    doc_type = _DOCTYPE_ALIASES.get(entry.doc_type, DocType.AGENCY_PAGE)
    if entry.doc_type == "law_document":
        ref_type = str(entry.extra.get("ref_type") or "").lower()
        for marker, mapped in _REF_TYPE_TO_DOCTYPE:
            if marker in ref_type:
                return mapped
    return doc_type


def _resolve_title(entry: ManifestEntry, extracted: str, path: Path) -> str:
    """Çıkarılan ad dosya kökü/UUID ise manifest'teki insan okunur başlığa düşer."""
    candidate = " ".join((extracted or "").split())
    stem = candidate.rsplit(".", 1)[0] if candidate.lower().endswith((".xlsx", ".xls")) else candidate
    if not candidate or _UUID_RE.match(candidate) or _UUID_RE.match(stem):
        return entry.title
    if candidate.lower() in (path.stem.lower(), path.name.lower()):
        return entry.title
    if len(candidate) <= 3:
        return entry.title
    return candidate


def _looks_generic(title: str) -> bool:
    stem = title.rsplit(".", 1)[0]
    return bool(
        _UUID_RE.match(title)
        or _UUID_RE.match(stem)
        or title.lower().endswith((".xlsx", ".xls", ".pdf", ".bin"))
        or title.lower() in ("index", "doc")
    )


def enrich_from_metadata(entries: list[ManifestEntry]) -> list[ManifestEntry]:
    """CBD metadata JSON'larından tür/durum bilgisini .docx kayıtlarına taşır.

    `collect_entries` metadata JSON'unu atar; ama `refTypeId` yalnızca orada
    bulunur. Bu yüzden atılmadan önce .docx kayıtlarına kopyalanır.
    """
    import json as _json
    from dataclasses import replace

    meta_by_code: dict[str, dict[str, object]] = {}
    for entry in entries:
        code = entry.extra.get("document_code")
        if entry.ext == ".json" and code:
            try:
                payload = _json.loads(entry.absolute_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            meta_by_code[str(code)] = {
                "ref_type": field_name(payload.get("refTypeId"))
                or entry.extra.get("ref_type"),
                "status": field_name(payload.get("status"))
                or entry.extra.get("status"),
                "date_adopted": payload.get("dateAdopted")
                or entry.extra.get("date_adopted"),
            }

    enriched: list[ManifestEntry] = []
    for entry in entries:
        code = entry.extra.get("document_code")
        if entry.ext == ".docx" and code and str(code) in meta_by_code:
            extra = {**entry.extra, **{k: v for k, v in meta_by_code[str(code)].items() if v}}
            entry = replace(entry, extra=extra)
        enriched.append(entry)
    return enriched


_UNIT_INDEX = None


def unit_index():
    """SOATE birim indeksi (tembel tekil yükleme)."""
    global _UNIT_INDEX
    if _UNIT_INDEX is None:
        from scripts.lib.entity_index import default_index

        _UNIT_INDEX = default_index()
        if len(_UNIT_INDEX):
            print(f"  [i] SOATE birim indeksi: {len(_UNIT_INDEX)} ad", file=sys.stderr)
    return _UNIT_INDEX


def _canonical_unit(name: str | None, rayon: str | None) -> str | None:
    """Serbest metin birim adını SOATE kanonik adına çevirir."""
    if not name:
        return None
    index = unit_index()
    if not len(index):
        return name
    return index.resolve(name, rayon) or name


def build_record(
    entry: ManifestEntry,
    max_chars: int,
    soate_markers: tuple[str, ...] = ("соате", "soate"),
) -> KirgizistanRecord | None:
    path = entry.absolute_path
    if not path.exists():
        return None
    domain = domain_of(entry)
    extracted_title, text = extract_text(path, domain)
    title = _resolve_title(entry, extracted_title, path)

    if not text and entry.ext in (".xls", ".zip", ".bin"):
        print(f"  [~] metin çıkarılamadı ({entry.ext}): {entry.path}", file=sys.stderr)
        return None
    if not text.strip():
        return None

    text = text[:max_chars]
    language = Language(detect_language(text[:4000], entry.url))
    doc_type = normalize_doc_type(entry)

    # Bazı istatistik tabloları aslında SOATE'nin kendisidir (СОАТЕ sayfası)
    if doc_type is DocType.STAT_TABLE:
        head = text[:4000].lower()
        if any(marker in head for marker in soate_markers):
            doc_type = DocType.SOATE_CLASSIFIER

    if doc_type is DocType.SOATE_CLASSIFIER:
        refs = AdminRefs(None, None, None)
        if _looks_generic(title):
            title = (
                "СОАТЕ — Государственный классификатор системы обозначений объектов "
                "административно-территориальных единиц"
            )
    elif doc_type in _NATIONAL_DOC_TYPES:
        # Ulusal mevzuat/tablolar: yalnızca başlıktan bölge çıkar
        refs = extract_refs(title=title)
    else:
        refs = extract_refs(title=title, text=text, url=entry.url)

    return KirgizistanRecord(
        source_domain=SourceDomain(domain),
        source_url=entry.url,
        doc_type=doc_type,
        language=language,
        region_oblast=refs.region_oblast,
        district_rayon=refs.district_rayon,
        administrative_unit=_canonical_unit(refs.administrative_unit, refs.district_rayon),
        title=title or path.stem,
        content_raw=text,
        scraped_at=entry.fetched_at,
    )


def soate_unit_record(unit: SoateUnit, entry: ManifestEntry) -> KirgizistanRecord:
    """Tek bir SOATE birimini şema kaydına çevirir.

    `source_url` manifest URL'sine `#<soate kodu>` kırıntısı eklenerek birim
    bazında tekilleştirilir; böylece kaynak izlenebilirliği korunur.
    """
    is_unit = unit.kind in ("ayil", "city")
    return KirgizistanRecord(
        source_domain=SourceDomain.STAT,
        source_url=f"{entry.url}#{unit.code}",
        doc_type=DocType.SOATE_CLASSIFIER,
        language=Language.KG,
        region_oblast=unit.oblast_name,
        district_rayon=unit.rayon_name,
        administrative_unit=unit.name_kg if is_unit else None,
        title=unit.title,
        content_raw=unit.to_text()[:20000],
        scraped_at=entry.fetched_at,
    )


def soate_unit_extra(unit: SoateUnit) -> dict[str, object]:
    return {
        "soate_code": unit.code,
        "soate_kind": unit.kind,
        "soate_level": unit.level,
        "name_kg": unit.name_kg,
        "name_ru": unit.name_ru,
        "admin_center_kg": unit.center_kg,
        "admin_center_ru": unit.center_ru,
        "oblast_code": unit.oblast_code,
        "rayon_code": unit.rayon_code,
        "settlement_count": len(unit.settlements),
    }


def zip_member_records(entry: ManifestEntry, max_chars: int) -> list[tuple[KirgizistanRecord, ManifestEntry]]:
    """ZIP arşivini her tablo üyesi için ayrı kayda açar."""
    from dataclasses import replace

    from scripts.lib.extract import zip_members

    path = entry.absolute_path
    members = zip_members(path)
    if not members:
        return []

    pairs: list[tuple[KirgizistanRecord, ManifestEntry]] = []
    for name, content in members:
        title = Path(name).stem
        text = content[:max_chars]
        # Üye adları çoğunlukla yıl + konu; bölge adı varsa başlıktan yakalanır
        refs = extract_refs(title=title)
        record = KirgizistanRecord(
            source_domain=SourceDomain.STAT,
            source_url=f"{entry.url}#{Path(name).name}",
            doc_type=DocType.STAT_TABLE,
            language=Language(detect_language(text[:4000], entry.url)),
            region_oblast=refs.region_oblast,
            district_rayon=refs.district_rayon,
            administrative_unit=refs.administrative_unit,
            title=title,
            content_raw=text,
            scraped_at=entry.fetched_at,
        )
        member_entry = replace(entry, extra={**entry.extra, "zip_member": name})
        pairs.append((record, member_entry))
    return pairs


def expand_entry(
    entry: ManifestEntry,
    max_chars: int,
    soate_markers: tuple[str, ...] = ("соате", "soate"),
) -> list[tuple[KirgizistanRecord, ManifestEntry]]:
    """Bir ham dosyayı bir veya birden çok (kayıt, manifest) çiftine açar.

    SOATE XLSX tablosu birim başına, ZIP arşivleri tablo üyesi başına ayrı
    kayda bölünür; diğer dosyalar tek kayıt üretir.
    """
    from dataclasses import replace

    path = entry.absolute_path
    if not path.exists():
        return []

    if entry.ext == ".zip":
        zip_pairs = zip_member_records(entry, max_chars)
        if zip_pairs:
            return zip_pairs

    if entry.ext in (".xlsx", ".xlsm") and entry.doc_type in ("stat_table", "soate_classifier"):
        if looks_like_soate(path, soate_markers):
            units = soate_units_from_xlsx(path)
            if units:
                pairs: list[tuple[KirgizistanRecord, ManifestEntry]] = []
                for unit in units:
                    record = soate_unit_record(unit, entry)
                    unit_entry = replace(entry, extra={**entry.extra, **soate_unit_extra(unit)})
                    pairs.append((record, unit_entry))
                return pairs

    record = build_record(entry, max_chars, soate_markers)
    return [(record, entry)] if record is not None else []


def domain_of(entry: ManifestEntry) -> str:
    """Manifest URL'sinden kaynak alan adını çıkarır."""
    url = entry.url.lower()
    if "cbd.minjust.gov.kg" in url:
        return "cbd.minjust.gov.kg"
    if "mkk.gov.kg" in url:
        return "mkk.gov.kg"
    return "stat.gov.kg"


def collect_entries(entries: list[ManifestEntry]) -> list[ManifestEntry]:
    """CBD'de tam metni (docx) olan belgelerin metadata JSON'unu atlar."""
    docx_codes = {
        entry.extra.get("document_code")
        for entry in entries
        if entry.ext == ".docx" and entry.extra.get("document_code")
    }
    kept: list[ManifestEntry] = []
    seen_urls: set[str] = set()
    for entry in entries:
        if entry.url in seen_urls:
            continue
        code = entry.extra.get("document_code")
        if entry.ext == ".json" and code and code in docx_codes:
            continue
        seen_urls.add(entry.url)
        kept.append(entry)
    return kept


def _clear_generated_corpus(corpus_root: Path) -> None:
    """Önceki koşulardan kalan türetilmiş Markdown dosyalarını siler.

    corpus_md tamamen üretilen bir dizindir; elle düzenlenmemelidir.
    """
    import shutil

    for name in ("admin_units", "legal", "agency", "stat"):
        target = corpus_root / name
        if target.exists():
            shutil.rmtree(target)
    for path in corpus_root.glob("*.md"):
        path.unlink()


def run(limit: int | None, dry_run: bool, max_chars: int, clean: bool = True) -> int:
    config = load_config()
    soate_markers = tuple(
        str(m).lower() for m in config.get("stat", {}).get("soate_markers", ["соате", "soate"])
    )
    manifest = Manifest()
    entries = enrich_from_metadata(manifest.entries())
    entries = collect_entries(entries)
    if limit:
        entries = entries[:limit]

    out_path = project_path("data/processed/kirgizistan_raw.jsonl")
    corpus_root = project_path("data/corpus_md")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    corpus_root.mkdir(parents=True, exist_ok=True)
    if clean and not dry_run:
        _clear_generated_corpus(corpus_root)

    stats = {"records": 0, "skipped": 0, "md": 0, "errors": 0}
    used_paths: set[Path] = set()
    records: list[KirgizistanRecord] = []

    for entry in entries:
        try:
            pairs = expand_entry(entry, max_chars, soate_markers)
        except Exception as exc:  # tek dosya hatası tüm koşuyu durdurmasın
            stats["errors"] += 1
            print(f"  [-] {entry.path}: {exc}", file=sys.stderr)
            continue
        if not pairs:
            stats["skipped"] += 1
            continue
        for record, record_entry in pairs:
            records.append(record)
            stats["records"] += 1
            if not dry_run:
                md_path = write_markdown(record, record_entry, corpus_root, used_paths)
                stats["md"] += 1
                print(
                    f"  [+] {record.doc_type.value:20s} "
                    f"{md_path.relative_to(project_path('.'))}"
                )

    if not dry_run:
        with out_path.open("w", encoding="utf-8") as fh:
            for record in records:
                fh.write(record.model_dump_json() + "\n")
        hubs = write_theme_hubs(corpus_root)
        print(f"  [+] tema hub'ları: {len(hubs)}")

    print(
        f"\nÖzet: {stats['records']} kayıt, {stats['md']} Markdown, "
        f"{stats['skipped']} atlandı, {stats['errors']} hata"
    )
    if dry_run:
        print("(dry-run: dosyalar yazılmadı)")
    return 0 if stats["errors"] == 0 else 1


def main(argv: list[str] | None = None) -> int:
    setup_console()
    parser = argparse.ArgumentParser(description="Kırgızistan veri seti — parse aşaması")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--no-clean",
        dest="clean",
        action="store_false",
        help="corpus_md altındaki önceki çıktıları silme (varsayılan: temizle)",
    )
    parser.add_argument(
        "--max-content-chars",
        type=int,
        default=None,
        help="content_raw için azami karakter (varsayılan: config limits)",
    )
    args = parser.parse_args(argv)

    config = load_config()
    max_chars = args.max_content_chars or int(
        config.get("limits", {}).get("max_content_chars", 400_000)
    )
    return run(args.limit, args.dry_run, max_chars, args.clean)


if __name__ == "__main__":
    raise SystemExit(main())

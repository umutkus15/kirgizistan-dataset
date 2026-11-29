"""SOATE birim adları için kanonik ad indeksi.

Duyurularda birim adları serbest metin olarak geçer
(«Кербен шаарынын мэриясы», «Чоң-Алай айыл өкмөтү»), SOATE'de ise yalın ad
yer alır («Кербен», «Чоң-Алай айылдык аймагы»). Bu modül iki gösterimi
eşleştirmek için normalize edilmiş bir indeks kurar; böylece
`administrative_unit` alanı ve wiki-link'ler aynı hub düğümüne bağlanır.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

# Birim adından sonra gelen tür/idari ekler (Kırgızca ve Rusça)
_SUFFIXES = (
    "шаарынын мэриясы",
    "шаардык мэрия",
    "шаарынын",
    "шаардык",
    "айыл өкмөтү",
    "айылдык аймагы",
    "айыл аймагы",
    "айылдык округ",
    "айыл өкмөт",
    "мэриясы",
    "мэрия",
    "сельская управа",
    "сельский округ",
    "сельская администрация",
    "городская мэрия",
)

_STRIP_CHARS = re.compile(r"[^\w\u0400-\u04FF.\- ]+", re.UNICODE)


def normalize_unit_name(name: str) -> str:
    """«Кербен шаарынын (мэрия)» → «кербен»."""
    value = (name or "").casefold()
    value = re.sub(r"\([^)]*\)", " ", value)  # parantezli tür eki
    value = _STRIP_CHARS.sub(" ", value)
    value = re.sub(r"\s+", " ", value).strip()

    changed = True
    while changed:
        changed = False
        for suffix in _SUFFIXES:
            if value.endswith(" " + suffix) or value == suffix:
                value = value[: -len(suffix)].strip()
                changed = True
        # «мэрия» tek başına sonek
        if value.endswith(" мэрия"):
            value = value[:-6].strip()
            changed = True
    return value.strip(" -.")


class UnitIndex:
    """normalize edilmiş ad → kanonik SOATE adı (rayon bağlamıyla)."""

    def __init__(self) -> None:
        self._exact: dict[str, str] = {}
        self._by_key: dict[str, set[str]] = {}
        self._rayon_of: dict[str, str] = {}

    def add(self, canonical: str, rayon: str = "") -> None:
        if not canonical:
            return
        self._exact.setdefault(canonical.casefold().strip(), canonical)
        if rayon:
            self._rayon_of[canonical] = rayon.casefold().strip()
        for candidate in (canonical, _strip_region_suffix(canonical)):
            key = normalize_unit_name(candidate)
            if key:
                self._by_key.setdefault(key, set()).add(canonical)

    def resolve(self, name: str, rayon: str | None = None) -> Optional[str]:
        """Kanonik adı döndürür; belirsiz eşleşmede tahmin yapmaz.

        Sıra: tam ad eşleşmesi → rayon bağlamıyla normalize eşleşme →
        tek adaylı normalize eşleşme.
        """
        if not name:
            return None

        exact = self._exact.get(name.casefold().strip())
        if exact:
            return exact

        candidates = self._by_key.get(normalize_unit_name(name), set())
        if rayon:
            rayon_key = rayon.casefold().strip()
            scoped = {
                item for item in candidates if self._rayon_of.get(item) == rayon_key
            }
            if len(scoped) == 1:
                return next(iter(scoped))
            if scoped:
                return None
        if len(candidates) == 1:
            return next(iter(candidates))
        return None

    def __len__(self) -> int:
        return len(self._exact)


def _strip_region_suffix(name: str) -> str:
    """«Каракол айылдык аймагы (Ак-Суу району)» → «Каракол айылдык аймагы»."""
    return re.sub(r"\s*\([^)]*\)\s*$", "", name)


def build_from_soate(xlsx_path: Path) -> UnitIndex:
    from .soate import soate_units_from_xlsx

    index = UnitIndex()
    for unit in soate_units_from_xlsx(xlsx_path):
        if unit.kind in ("ayil", "city"):
            rayon = unit.rayon_row_name_kg or unit.rayon_row_name_ru or ""
            index.add(unit.name_kg, rayon)
    return index


def default_index() -> UnitIndex:
    """data/raw altındaki SOATE tablosunu bulup indeksi kurar; yoksa boş."""
    from .config import project_path

    raw = project_path("data/raw/xlsx/stat")
    if not raw.exists():
        return UnitIndex()
    for path in sorted(raw.glob("*.xlsx")):
        try:
            from .soate import looks_like_soate

            if looks_like_soate(path):
                return build_from_soate(path)
        except Exception:
            continue
    return UnitIndex()


__all__ = [
    "UnitIndex",
    "build_from_soate",
    "default_index",
    "normalize_unit_name",
]

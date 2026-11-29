"""SOATE (ГК 003) tablosunun satır satır ayrıştırılması.

Kod şeması 14 hane ve 5+3+3+3 olarak okunur::

    417 02 | 205 | 805 | 010
    └─┬─┘   └─┬─┘ └─┬─┘ └─┬─┘
      │       │     │     └─ yerleşim sırası (000 = birimin kendisi)
      │       │     └─────── grup (000 rayon, 600 şehir, 800 ayıl aymağı)
      │       └───────────── rayon alt kodu
      └───────────────────── ülke + oblast

Böylece her satır, etiket metnine bakmadan deterministik olarak
sınıflandırılabilir; etiketler yalnızca doğrulama ve ad üretimi için kullanılır.

Bir idari birim, kodun ilk 11 hanesiyle tanımlanır; son 3 hane `000` ise satır
birimin kendisidir, aksi hâlde o birime bağlı bir yerleşimdir.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional

from .gazetteer import OBLASTS

# SOATE oblast kodu -> gazetteer slug
SOATE_OBLAST_CODES: dict[str, str] = {
    "41702": "issyk-kul",
    "41703": "jalal-abad",
    "41704": "naryn",
    "41705": "batken",
    "41706": "osh",
    "41707": "talas",
    "41708": "chuy",
    "41711": "bishkek",
    "41721": "osh-city",
}

_LEVEL_LABELS = {
    "oblast": "область",
    "rayon": "район",
    "ayil": "айыл аймагы",
    "city": "шаар",
}


@dataclass(frozen=True)
class SoateRow:
    code: str
    name_ru: str
    name_kg: str
    center_ru: str = ""
    center_kg: str = ""

    @property
    def display_kg(self) -> str:
        return self.name_kg or self.name_ru

    @property
    def display_ru(self) -> str:
        return self.name_ru or self.name_kg


@dataclass
class SoateUnit:
    code: str
    kind: str  # oblast | rayon | ayil | city
    name_kg: str
    name_ru: str
    center_kg: str = ""
    center_ru: str = ""
    oblast_code: str = ""
    rayon_code: str = ""
    # üst satırların adları (gazetteer eşleşmezse yedek)
    oblast_row_name_ru: str = ""
    rayon_row_name_kg: str = ""
    rayon_row_name_ru: str = ""
    settlements: list[str] = field(default_factory=list)
    children: list[str] = field(default_factory=list)

    # ------------------------------------------------------------ properties
    @property
    def oblast_name(self) -> Optional[str]:
        slug = SOATE_OBLAST_CODES.get(self.oblast_code)
        return OBLASTS[slug]["name"] if slug else None

    @property
    def rayon_name(self) -> Optional[str]:
        if not self.rayon_code:
            return None
        return self.rayon_row_name_kg or self.rayon_row_name_ru or None

    @property
    def title(self) -> str:
        if self.kind == "oblast":
            # Kanonik oblast adı (gazetteer) — wiki-link hedefleriyle aynı olmalı
            return self.oblast_name or self.name_kg
        if self.kind == "rayon":
            return self.name_kg
        parent = self.rayon_name or self.oblast_name
        return f"{self.name_kg} ({parent})" if parent else self.name_kg

    @property
    def level(self) -> int:
        if self.kind == "oblast":
            return 1
        if self.kind == "rayon":
            return 2
        return 3 if self.rayon_code else 2

    def to_text(self) -> str:
        """JSONL `content_raw` ve Markdown gövdesi için yapılandırılmış metin."""
        lines = [
            f"СОАТЕ kodu: {self.code}",
            f"Düzey: {_LEVEL_LABELS[self.kind]}",
        ]
        if self.oblast_name:
            lines.append(f"Oblast: {self.oblast_name} ({self.oblast_row_name_ru})")
        if self.rayon_name:
            lines.append(f"Rayon: {self.rayon_name} ({self.rayon_row_name_ru})")
        lines.append(f"Ad (KG): {self.name_kg}")
        if self.name_ru and self.name_ru != self.name_kg:
            lines.append(f"Ad (RU): {self.name_ru}")
        if self.center_kg:
            lines.append(f"İdari merkez (KG): {self.center_kg}")
        if self.center_ru and self.center_ru != self.center_kg:
            lines.append(f"İdari merkez (RU): {self.center_ru}")
        if self.children:
            lines.append(
                f"Alt birimler ({len(self.children)}): " + ", ".join(self.children)
            )
        if self.settlements:
            lines.append(
                f"Yerleşimler ({len(self.settlements)}): " + ", ".join(self.settlements)
            )
        return "\n".join(lines)


# --------------------------------------------------------------- kod okuma
def _slice(code: str) -> tuple[str, int, int, int]:
    return code[:5], int(code[5:8]), int(code[8:11]), int(code[11:14])


def classify_code(code: str) -> Optional[str]:
    """Koddan satır türü. Grup/özet satırları `aggregate` döner (kayıt üretilmez).

    Dönen değerler: country, oblast, aggregate, rayon, ayil, oblast_city,
    rayon_city, settlement.
    """
    if not re.fullmatch(r"\d{14}", code):
        return None
    oblast, a, b, c = _slice(code)
    if oblast == "41700" and a == b == c == 0:
        return "country"
    if a == 0 and b == 0 and c == 0:
        return "oblast"
    if a == 200 and b == 0 and c == 0:  # "Районы X области"
        return "aggregate"
    if a >= 400 and b == 0:  # "Города областного значения" + şehirleri
        return "aggregate" if c == 0 else "oblast_city"
    if b == 0 and 200 <= a <= 299:  # rayon (a = 2xx)
        return "rayon" if c == 0 else "settlement"
    if 200 <= b <= 599:  # rayon (b = 2xx)
        return "rayon" if c == 0 else "settlement"
    if b == 600 and c == 0:  # "Города районного значения" özeti
        return "aggregate"
    if 600 <= b <= 699:  # şehir + şehir içi yerleşimler
        return "rayon_city"
    if b == 800 and c == 0:  # "Айылные аймаки X района" özeti
        return "aggregate"
    if 800 <= b <= 899:  # ayıl aymağı + yerleşimleri
        return "ayil"
    return None


def _clean(value: object) -> str:
    if value is None:
        return ""
    text = str(value).replace("\u00a0", " ")
    return re.sub(r"\s+", " ", text).strip()


def read_rows(path: Path) -> list[SoateRow]:
    from openpyxl import load_workbook

    workbook = load_workbook(filename=str(path), read_only=True, data_only=True)
    try:
        sheet = None
        for candidate in workbook.worksheets:
            title = candidate.title.upper()
            if "СОАТЕ" in title or "SOATE" in title:
                sheet = candidate
                break
        sheet = sheet or workbook.worksheets[0]

        rows: list[SoateRow] = []
        for row in sheet.iter_rows(min_row=2, values_only=True):
            code = _clean(row[0]) if len(row) > 0 else ""
            if not re.fullmatch(r"\d{14}", code):
                continue
            rows.append(
                SoateRow(
                    code=code,
                    name_ru=_clean(row[1]) if len(row) > 1 else "",
                    name_kg=_clean(row[5]) if len(row) > 5 else "",
                    center_ru=_clean(row[2]) if len(row) > 2 else "",
                    center_kg=_clean(row[6]) if len(row) > 6 else "",
                )
            )
        return rows
    finally:
        workbook.close()


def looks_like_soate(path: Path, markers: Iterable[str] = ("соате", "soate")) -> bool:
    """Dosya SOATE tablosu mu? (tam ayrıştırmadan hızlı ön kontrol)"""
    lowered = [m.lower() for m in markers]
    try:
        from openpyxl import load_workbook

        workbook = load_workbook(filename=str(path), read_only=True, data_only=True)
    except Exception:
        return False
    try:
        sheet = workbook.worksheets[0]
        for row in sheet.iter_rows(min_row=1, max_row=4, values_only=True):
            cells = [_clean(c) for c in row]
            joined = " ".join(cells).lower()
            if any(marker in joined for marker in lowered):
                return True
            if cells and re.fullmatch(r"\d{14}", cells[0]):
                return True
        return False
    finally:
        workbook.close()


# --------------------------------------------------------------- hiyerarşi
def build_units(rows: list[SoateRow]) -> list[SoateUnit]:
    by_code = {row.code: row for row in rows}
    units: list[SoateUnit] = []
    by_prefix: dict[str, SoateUnit] = {}
    unit_by_code: dict[str, SoateUnit] = {}

    for row in rows:
        kind = classify_code(row.code)
        if kind in (None, "country", "aggregate"):
            continue

        # Aynı 11 haneli ön ek → bu satır mevcut birimin yerleşimidir
        prefix = row.code[:11]
        if prefix in by_prefix:
            if row.display_kg and row.display_kg not in by_prefix[prefix].settlements:
                by_prefix[prefix].settlements.append(row.display_kg)
            continue

        oblast, a, _b, c = _slice(row.code)
        raw_kind = kind
        resolved = {
            "oblast": "oblast",
            "rayon": "rayon",
            "ayil": "ayil",
            "oblast_city": "city",
            "rayon_city": "city",
            "settlement": "ayil",  # rayon altındaki doğrudan yerleşim
        }.get(kind, "ayil")

        # Ayıl aymağı satırları `000` ile biter. `c != 0` ise bu bir yerleşimdir;
        # üst birimi tabloda yoksa (nadir eksik kayıt) birim sanılmamalı.
        if resolved == "ayil" and c != 0:
            rayon_code = f"{oblast}{a:03d}{'0' * 6}" if a else ""
            parent = unit_by_code.get(rayon_code) if rayon_code else None
            if parent is None:
                continue
            if row.display_kg and row.display_kg not in parent.settlements:
                parent.settlements.append(row.display_kg)
            continue

        unit = SoateUnit(
            code=row.code,
            kind=resolved,
            name_kg=row.display_kg,
            name_ru=row.display_ru,
            center_kg=row.center_kg,
            center_ru=row.center_ru,
            oblast_code=oblast,
        )

        if resolved == "rayon":
            unit.rayon_code = row.code
            unit.rayon_row_name_kg = row.display_kg
            unit.rayon_row_name_ru = row.display_ru
        elif resolved in ("ayil", "city") and raw_kind in ("ayil", "rayon_city", "settlement") and a:
            rayon_code = f"{oblast}{a:03d}{'0' * 6}"  # 5+3+6 = 14 hane
            if rayon_code in by_code and classify_code(rayon_code) == "rayon":
                unit.rayon_code = rayon_code
                rayon_row = by_code[rayon_code]
                unit.rayon_row_name_kg = rayon_row.display_kg
                unit.rayon_row_name_ru = rayon_row.display_ru

        oblast_row = by_code.get(f"{oblast}000000000")
        unit.oblast_row_name_ru = oblast_row.display_ru if oblast_row else ""

        units.append(unit)
        by_prefix[prefix] = unit
        unit_by_code[unit.code] = unit

    for unit in units:
        if unit.kind == "oblast":
            unit.children = [
                u.name_kg
                for u in units
                if u.kind == "rayon" and u.oblast_code == unit.code[:5]
            ]
        elif unit.kind == "rayon":
            unit.children = [
                u.name_kg
                for u in units
                if u.kind in ("ayil", "city") and u.rayon_code == unit.code
            ]
    return units


def soate_units_from_xlsx(path: Path) -> list[SoateUnit]:
    return build_units(read_rows(path))


__all__ = [
    "SOATE_OBLAST_CODES",
    "SoateRow",
    "SoateUnit",
    "build_units",
    "classify_code",
    "looks_like_soate",
    "read_rows",
    "soate_units_from_xlsx",
]

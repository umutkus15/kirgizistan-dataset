#!/usr/bin/env python
"""Grafikten deterministik (LLM'siz) Türkçe soru-cevap çiftleri üretir.

Girdi:
    graphify-out/graph.json   — düğümler (front-matter) ve wiki-link kenarları
    data/corpus_md/           — ayıl aymağı yerleşim listeleri (Markdown gövdesi)

Çıktı:
    data/processed/kirgizistan_qa_graph.jsonl
    her satır: {"messages": [{"role": "user", ...}, {"role": "assistant", ...}]}

İlke: **sıfır halüsinasyon**. Her cevap yalnızca grafik alanlarından ve
Markdown gövdesindeki `Yerleşimler (N): ...` satırından türetilir. Bir alan
yoksa o soru üretilmez; belirsiz eşleşmede tahmin yapılmaz.

Kullanım:
    python scripts/graph_to_qa.py
    python scripts/graph_to_qa.py --out data/processed/qa.jsonl --no-citations
"""

from __future__ import annotations

import argparse
import collections
import html
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Iterator

PROJECT_ROOT = Path(__file__).resolve().parents[1]

SETTLEMENT_RE = re.compile(r"^Yerleşimler \((\d+)\):\s*(.+)$", re.MULTILINE)

KIND_TR = {
    "oblast": "oblast",
    "rayon": "rayon",
    "ayil": "ayıl aymağı",
    "city": "şehir",
}

CATEGORY_TR = {
    "admin_units": "idari birim",
    "legal": "mevzuat",
    "agency": "duyuru",
    "stat": "istatistik",
    "theme": "tema",
}

# Duyuru başlığı olarak anlamsız kalan gezinme/başlık metinleri
MIN_AGENCY_TITLE = 12
GENERIC_AGENCY_TITLES = frozenset(
    {
        "окуялар",
        "жаңылыктар",
        "новости",
        "события",
        "башкы бет",
        "главная",
        "маалымат",
        "информация",
    }
)


@dataclass
class Qa:
    category: str
    question: str
    answer: str
    sources: list[str] = field(default_factory=list)


def tr_number(value: int) -> str:
    """1234 → '1.234' (Türkçe binlik ayırıcı)."""
    return f"{value:,}".replace(",", ".")


def clean(text: object) -> str:
    """HTML varlıklarını ve fazla boşluğu temizler; None → ''."""
    if text is None:
        return ""
    value = html.unescape(str(text))
    return " ".join(value.split())


def short(text: str, limit: int = 110) -> str:
    text = clean(text)
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0]
    return cut.rstrip(",.;:") + "…"


def finish(text: str) -> str:
    """Cümlenin tek bir noktalama ile bitmesini sağlar («ш..» / «….» olmaz)."""
    text = text.rstrip()
    if not text:
        return text
    return text if text[-1] in ".!?…" else text + "."


_CONSECUTIVE_DOT = re.compile(r"\.{2,}")
_REPEAT_PUNCT = re.compile(r"([.!?…])\s*\1+")


def tidy_answer(text: str) -> str:
    """Yapıştırmadan doğan noktalama kusurlarını temizler.

    «Каракол ш..» → «Каракол ш.» · «….» → «…» · «!!» → «!»
    URL'lerde ardışık nokta bulunmadığı için güvenlidir.
    """
    text = text.replace("….", "…")
    text = _CONSECUTIVE_DOT.sub(".", text)
    text = _REPEAT_PUNCT.sub(r"\1", text)
    return text.strip()


def join_tr(items: list[str], limit: int | None = None) -> str:
    if limit is not None and len(items) > limit:
        shown = items[:limit]
        return ", ".join(shown) + f" … (toplam {tr_number(len(items))})"
    return ", ".join(items)


class GraphIndex:
    """graph.json + corpus_md üzerinde salt-okunur indeks."""

    def __init__(self, graph_path: Path, corpus_root: Path) -> None:
        data = json.loads(graph_path.read_text(encoding="utf-8"))
        self.nodes: dict[str, dict] = {n["id"]: n for n in data.get("nodes", [])}
        self.links: list[dict] = data.get("links", data.get("edges", []))
        self.corpus_root = corpus_root

        self.by_code: dict[str, str] = {}
        self.soate: dict[str, dict] = {}
        for node_id, node in self.nodes.items():
            fm = node.get("frontmatter") or {}
            if fm.get("soate_kind"):
                self.soate[node_id] = node
                code = fm.get("soate_code")
                if code:
                    self.by_code[str(code)] = node_id

        # Hiyerarşi: wiki-link kenarları (ayil/city → rayon/oblast, rayon → oblast)
        self.parent_rayon: dict[str, str] = {}
        self.parent_oblast: dict[str, str] = {}
        self.children: dict[str, list[str]] = collections.defaultdict(list)
        for link in self.links:
            source, target = link.get("source"), link.get("target")
            if source not in self.soate or target not in self.soate:
                continue
            s_kind = self.soate[source]["frontmatter"].get("soate_kind")
            t_kind = self.soate[target]["frontmatter"].get("soate_kind")
            if t_kind == "rayon" and s_kind in ("ayil", "city"):
                self.parent_rayon[source] = target
            elif t_kind == "oblast":
                if s_kind == "rayon":
                    self.parent_oblast[source] = target
                elif s_kind in ("ayil", "city"):
                    self.parent_oblast[source] = target
            if t_kind in ("rayon", "oblast") and s_kind in ("ayil", "city", "rayon"):
                if source not in self.children[target]:
                    self.children[target].append(source)

        # Mevzuat / duyuru → idari birim bağları
        self.legal_by_unit: dict[str, list[str]] = collections.defaultdict(list)
        self.agency_by_unit: dict[str, list[str]] = collections.defaultdict(list)
        self.units_of_legal: dict[str, list[str]] = collections.defaultdict(list)
        self.units_of_agency: dict[str, list[str]] = collections.defaultdict(list)
        for link in self.links:
            source, target = link.get("source"), link.get("target")
            if target not in self.soate or source not in self.nodes:
                continue
            category = (self.nodes[source].get("frontmatter") or {}).get("corpus_category")
            if category == "legal":
                self.legal_by_unit[target].append(source)
                self.units_of_legal[source].append(target)
            elif category == "agency":
                self.agency_by_unit[target].append(source)
                self.units_of_agency[source].append(target)

        self.settlements: dict[str, list[str]] = {}
        self._load_settlements()

    # ------------------------------------------------------------------ util
    def fm(self, node_id: str) -> dict:
        return self.nodes.get(node_id, {}).get("frontmatter") or {}

    def title(self, node_id: str) -> str:
        return clean(self.fm(node_id).get("title")) or node_id

    def kind(self, node_id: str) -> str:
        return str(self.fm(node_id).get("soate_kind") or "")

    def is_city_oblast(self, node_id: str) -> bool:
        return self.kind(node_id) == "oblast" and self.title(node_id).endswith("шаары")

    def kind_tr(self, node_id: str) -> str:
        if self.is_city_oblast(node_id):
            return "cumhuriyet statülü şehir"
        return KIND_TR.get(self.kind(node_id), "birim")

    def _load_settlements(self) -> None:
        for node_id in self.soate:
            fm = self.fm(node_id)
            if fm.get("soate_kind") not in ("ayil", "city"):
                continue
            rel = self.nodes[node_id].get("source_file")
            if not rel:
                continue
            path = self.corpus_root / rel
            if not path.exists():
                continue
            match = SETTLEMENT_RE.search(path.read_text(encoding="utf-8", errors="replace"))
            if not match:
                continue
            names = [clean(n) for n in match.group(2).split(",")]
            names = [n for n in names if n]
            if names:
                self.settlements[node_id] = names

    def sorted_ids(self, kind: str) -> list[str]:
        ids = [i for i in self.soate if self.kind(i) == kind]
        return sorted(ids, key=lambda i: str(self.fm(i).get("soate_code") or i))

    def source_of(self, node_id: str) -> str:
        return clean(self.fm(node_id).get("source_url"))

    def lineage(self, node_id: str) -> str:
        """«Ак-Суу району, Ысык-Көл областы» biçiminde üst zincir."""
        parts: list[str] = []
        rayon = self.parent_rayon.get(node_id)
        oblast = self.parent_oblast.get(node_id)
        if rayon:
            parts.append(self.title(rayon))
        if oblast:
            parts.append(self.title(oblast))
        return ", ".join(parts)


# ---------------------------------------------------------------- üreticiler
def qa_national(index: GraphIndex) -> Iterator[Qa]:
    oblasts = index.sorted_ids("oblast")
    real_oblasts = [i for i in oblasts if not index.is_city_oblast(i)]
    city_oblasts = [i for i in oblasts if index.is_city_oblast(i)]
    rayons = index.sorted_ids("rayon")
    ayils = index.sorted_ids("ayil")
    cities = index.sorted_ids("city")
    settlement_total = sum(len(v) for v in index.settlements.values())
    source = "stat.gov.kg — СОАТЕ (ГК 003-2025)"

    yield Qa(
        "national",
        "Kırgızistan'da СОАТЕ sınıflandırmasına göre kaç oblast var?",
        f"{tr_number(len(real_oblasts))} oblast bulunmaktadır: "
        f"{join_tr([index.title(i) for i in real_oblasts])}.",
        [source],
    )
    yield Qa(
        "national",
        "Kırgızistan'da cumhuriyet statüsünde kaç şehir var?",
        f"{tr_number(len(city_oblasts))} şehir: "
        f"{join_tr([index.title(i) for i in city_oblasts])}.",
        [source],
    )
    yield Qa(
        "national",
        "СОАТЕ'ye göre ülke genelinde toplam kaç rayon var?",
        f"{tr_number(len(rayons))} rayon kayıtlıdır.",
        [source],
    )
    yield Qa(
        "national",
        "СОАТЕ'ye göre ülke genelinde toplam kaç ayıl aymağı var?",
        f"{tr_number(len(ayils))} ayıl aymağı kayıtlıdır.",
        [source],
    )
    yield Qa(
        "national",
        "СОАТЕ'de kaç şehir kaydı var ve bunlar nasıl dağılır?",
        f"Toplam {tr_number(len(cities))} şehir kaydı vardır: "
        f"{tr_number(sum(1 for i in cities if i in index.parent_rayon))} tanesi rayon altı, "
        f"{tr_number(sum(1 for i in cities if i not in index.parent_rayon))} tanesi oblast altı.",
        [source],
    )
    if settlement_total:
        yield Qa(
            "national",
            "СОАТЕ tablosunda toplam kaç yerleşim adı kayıtlı?",
            f"{tr_number(settlement_total)} yerleşim adı, "
            f"{tr_number(len(index.settlements))} ayıl aymağı/şehir kaydı altında listelenmiştir.",
            [source],
        )


def qa_oblasts(index: GraphIndex) -> Iterator[Qa]:
    for oblast_id in index.sorted_ids("oblast"):
        name = index.title(oblast_id)
        fm = index.fm(oblast_id)
        source = index.source_of(oblast_id)
        children = index.children.get(oblast_id, [])
        rayons = [c for c in children if index.kind(c) == "rayon"]
        ayils = [c for c in children if index.kind(c) == "ayil"]
        cities = [c for c in children if index.kind(c) == "city"]
        center = clean(fm.get("admin_center_kg") or fm.get("admin_center_ru"))

        if index.is_city_oblast(oblast_id):
            yield Qa(
                "oblast",
                f"«{name}» hangi düzeyde bir idari birimdir?",
                f"«{name}» cumhuriyet statülü bir şehirdir; СОАТЕ'de oblast düzeyinde "
                f"kayıtlıdır (kod {fm.get('soate_code')}).",
                [source],
            )
            if rayons:
                yield Qa(
                    "oblast",
                    f"«{name}» şehrinde kaç rayon var, hangileri?",
                    f"{tr_number(len(rayons))} rayon: "
                    f"{join_tr([index.title(r) for r in sorted(rayons)])}.",
                    [source],
                )
            continue

        if center:
            yield Qa(
                "oblast",
                f"«{name}» oblastının idari merkezi neresi?",
                f"İdari merkez: {center}.",
                [source],
            )
        if rayons:
            yield Qa(
                "oblast",
                f"«{name}» oblastında kaç rayon var, hangileri?",
                f"{tr_number(len(rayons))} rayon: "
                f"{join_tr([index.title(r) for r in sorted(rayons)])}.",
                [source],
            )
        yield Qa(
            "oblast",
            f"«{name}» oblastında kaç ayıl aymağı ve kaç şehir kaydı var?",
            f"{tr_number(len(ayils))} ayıl aymağı, {tr_number(len(cities))} şehir kaydı.",
            [source],
        )


def qa_rayons(index: GraphIndex) -> Iterator[Qa]:
    for rayon_id in index.sorted_ids("rayon"):
        name = index.title(rayon_id)
        fm = index.fm(rayon_id)
        source = index.source_of(rayon_id)
        center = clean(fm.get("admin_center_kg") or fm.get("admin_center_ru"))
        children = index.children.get(rayon_id, [])
        ayils = sorted(c for c in children if index.kind(c) == "ayil")
        cities = sorted(c for c in children if index.kind(c) == "city")
        oblast = index.parent_oblast.get(rayon_id)

        yield Qa(
            "rayon",
            f"«{name}» rayonu hangi oblasta bağlıdır?",
            f"{index.title(oblast)}." if oblast else "Oblast bağı kayıtta tanımlı değil.",
            [source],
        )
        if center:
            yield Qa(
                "rayon",
                f"«{name}» rayonunun idari merkezi neresi?",
                f"İdari merkez: {center}.",
                [source],
            )
        if ayils:
            yield Qa(
                "rayon",
                f"«{name}» rayonunda kaç ayıl aymağı var, hangileri?",
                f"{tr_number(len(ayils))} ayıl aymağı: "
                f"{join_tr([index.title(a) for a in ayils], limit=20)}.",
                [source],
            )
        else:
            yield Qa(
                "rayon",
                f"«{name}» rayonunda kaç ayıl aymağı var?",
                "СОАТЕ kaydında bu rayona bağlı ayıl aymağı listelenmemiştir.",
                [source],
            )
        if cities:
            yield Qa(
                "rayon",
                f"«{name}» rayonuna bağlı şehirler hangileri?",
                f"{tr_number(len(cities))} şehir: "
                f"{join_tr([index.title(c) for c in cities])}.",
                [source],
            )


def qa_ayils(index: GraphIndex) -> Iterator[Qa]:
    for ayil_id in index.sorted_ids("ayil"):
        name = index.title(ayil_id)
        fm = index.fm(ayil_id)
        source = index.source_of(ayil_id)
        center = clean(fm.get("admin_center_kg") or fm.get("admin_center_ru"))
        rayons = index.parent_rayon.get(ayil_id)
        oblast = index.parent_oblast.get(ayil_id)
        settlements = index.settlements.get(ayil_id, [])

        parent_bits = index.lineage(ayil_id)
        yield Qa(
            "ayil",
            f"«{name}» ayıl aymağı hangi idari birime bağlıdır?",
            f"{parent_bits}." if parent_bits else "Üst birim kayıtta tanımlı değil.",
            [source],
        )
        if center:
            yield Qa(
                "ayil",
                f"«{name}» ayıl aymağının idari merkezi neresi?",
                f"İdari merkez: {center}.",
                [source],
            )
        if settlements:
            yield Qa(
                "ayil",
                f"«{name}» ayıl aymağında hangi yerleşimler bulunuyor?",
                f"{tr_number(len(settlements))} yerleşim: "
                f"{join_tr(settlements, limit=25)}.",
                [source],
            )
        code = fm.get("soate_code")
        if code:
            yield Qa(
                "ayil",
                f"«{name}» ayıl aymağının СОАТЕ kodu nedir?",
                f"СОАТЕ kodu: {code}.",
                [source],
            )
        _ = rayons, oblast


def qa_cities(index: GraphIndex) -> Iterator[Qa]:
    for city_id in index.sorted_ids("city"):
        name = index.title(city_id)
        fm = index.fm(city_id)
        source = index.source_of(city_id)
        center = clean(fm.get("admin_center_kg") or fm.get("admin_center_ru"))
        parent_bits = index.lineage(city_id)
        level = "rayon altı" if city_id in index.parent_rayon else "oblast altı"

        yield Qa(
            "city",
            f"«{name}» şehri hangi idari birime bağlıdır?",
            f"{parent_bits} ({level} şehir)." if parent_bits else f"{level} şehir.",
            [source],
        )
        if center:
            yield Qa(
                "city",
                f"«{name}» şehrinin СОАТЕ kaydındaki merkezi neresi?",
                f"Kayıtlı merkez: {center}.",
                [source],
            )
        settlements = index.settlements.get(city_id, [])
        if settlements:
            yield Qa(
                "city",
                f"«{name}» şehir kaydında hangi yerleşimler listeleniyor?",
                f"{tr_number(len(settlements))} yerleşim: "
                f"{join_tr(settlements, limit=25)}.",
                [source],
            )


def qa_settlements(index: GraphIndex) -> Iterator[Qa]:
    """Yerleşim → ayıl aymağı ters araması (yalnızca ülke genelinde tekil adlar)."""
    owners: dict[str, list[str]] = collections.defaultdict(list)
    for unit_id, names in index.settlements.items():
        for name in names:
            owners[name].append(unit_id)

    for name in sorted(owners):
        unit_ids = owners[name]
        if len(unit_ids) != 1:
            continue  # aynı ad birden çok birimde: tahmin etme
        unit_id = unit_ids[0]
        lineage = index.lineage(unit_id)
        # Başlık zaten rayonu parantez içinde taşıyabilir; tekrarı önle
        base = re.sub(r"\s*\([^)]*\)\s*$", "", index.title(unit_id))
        detail = f"«{base}» {index.kind_tr(unit_id)}"
        if lineage:
            detail += f" ({lineage})"
        yield Qa(
            "settlement",
            f"«{name}» yerleşimi hangi idari birime bağlıdır?",
            f"{detail}.",
            [index.source_of(unit_id)],
        )


def qa_soate_codes(index: GraphIndex) -> Iterator[Qa]:
    for code in sorted(index.by_code):
        node_id = index.by_code[code]
        fm = index.fm(node_id)
        name = index.title(node_id)
        kind_tr = index.kind_tr(node_id)
        bits = [f"«{name}» — {kind_tr}"]
        lineage = index.lineage(node_id)
        if lineage:
            bits.append(f"üst birim: {lineage}")
        center = clean(fm.get("admin_center_kg") or fm.get("admin_center_ru"))
        if center:
            bits.append(f"merkez: {center}")
        yield Qa(
            "soate_code",
            f"{code} kodlu СОАТЕ birimi nedir?",
            "; ".join(bits) + ".",
            [index.source_of(node_id)],
        )


def qa_legal(index: GraphIndex) -> Iterator[Qa]:
    # 1) Birim → belgeler
    for unit_id in sorted(index.legal_by_unit, key=lambda i: str(index.fm(i).get("soate_code") or i)):
        docs = index.legal_by_unit[unit_id]
        # tekilleştir, tarihe göre sırala (yeniden eskiye)
        unique = sorted(set(docs), key=lambda d: str(index.fm(d).get("date_adopted") or ""), reverse=True)
        titles = [short(index.title(d), 95) for d in unique]
        ref_types = collections.Counter(clean(index.fm(d).get("ref_type")) for d in unique)
        type_summary = ", ".join(
            f"{name or 'tür belirtilmemiş'}: {tr_number(count)}"
            for name, count in ref_types.most_common()
        )
        yield Qa(
            "legal_unit",
            f"«{index.title(unit_id)}» birimine bağlı kaç mevzuat belgesi var?",
            f"{tr_number(len(unique))} belge ({type_summary}). "
            f"Örnekler: {join_tr(titles, limit=5)}.",
            [index.source_of(unit_id)],
        )

    # 2) Belge → birim
    for doc_id in sorted(index.units_of_legal):
        fm = index.fm(doc_id)
        units = sorted(set(index.units_of_legal[doc_id]))
        unit_titles = [index.title(u) for u in units]
        doc_title = short(index.title(doc_id), 120)
        meta_bits = []
        if fm.get("document_code"):
            meta_bits.append(f"belge kodu {clean(fm.get('document_code'))}")
        if fm.get("date_adopted"):
            meta_bits.append(f"kabul tarihi {clean(fm.get('date_adopted'))[:10]}")
        if fm.get("status"):
            meta_bits.append(f"durum: {clean(fm.get('status'))}")
        meta = f" ({'; '.join(meta_bits)})" if meta_bits else ""
        yield Qa(
            "legal_doc",
            f"«{doc_title}» belgesi hangi idari birimle ilişkilidir?",
            f"{join_tr(unit_titles)}{meta}.",
            [index.source_of(doc_id)],
        )


def qa_agency(index: GraphIndex) -> Iterator[Qa]:
    # 1) Birim → duyurular
    for unit_id in sorted(index.agency_by_unit, key=lambda i: str(index.fm(i).get("soate_code") or i)):
        docs = sorted(set(index.agency_by_unit[unit_id]))
        vacancies = [d for d in docs if index.fm(d).get("doc_type") == "vacancy_announcement"]
        dated = sorted(docs, key=lambda d: str(index.fm(d).get("date_adopted") or index.fm(d).get("scraped_at") or ""), reverse=True)
        titles = [short(index.title(d), 90) for d in dated]
        answer = f"Toplam {tr_number(len(docs))} duyuru kaydı var"
        if vacancies:
            answer += f"; bunların {tr_number(len(vacancies))} tanesi iş ilanı"
        answer += f". Örnekler: {join_tr(titles, limit=4)}."
        yield Qa(
            "agency_unit",
            f"«{index.title(unit_id)}» birimine ait kaç duyuru kaydı var?",
            answer,
            [index.source_of(unit_id)],
        )

    # 2) Duyuru → birim
    for doc_id in sorted(index.units_of_agency):
        fm = index.fm(doc_id)
        units = sorted(set(index.units_of_agency[doc_id]))
        unit_titles = [index.title(u) for u in units]
        raw_title = clean(index.title(doc_id))
        # Çok kısa/genel başlıklar («Окуялар», «Жаңылыктар») anlamlı soru üretmez
        if len(raw_title) < MIN_AGENCY_TITLE or raw_title.casefold() in GENERIC_AGENCY_TITLES:
            continue
        doc_title = short(raw_title, 120)
        is_vacancy = fm.get("doc_type") == "vacancy_announcement"
        date = clean(fm.get("scraped_at"))[:10]
        date_bit = f" (kayıt tarihi {date})" if date else ""
        if is_vacancy:
            yield Qa(
                "agency_doc",
                f"«{doc_title}» ilanı hangi idari birim içindir?",
                f"{join_tr(unit_titles)}{date_bit}.",
                [index.source_of(doc_id)],
            )
        else:
            yield Qa(
                "agency_doc",
                f"«{doc_title}» duyurusu hangi idari birimle ilişkilidir?",
                f"{join_tr(unit_titles)}{date_bit}.",
                [index.source_of(doc_id)],
            )


GENERATORS = (
    qa_national,
    qa_oblasts,
    qa_rayons,
    qa_ayils,
    qa_cities,
    qa_settlements,
    qa_soate_codes,
    qa_legal,
    qa_agency,
)


def build_qa(index: GraphIndex, with_citations: bool = True) -> tuple[list[Qa], dict]:
    """Üretir, tekilleştirir ve aynı soruya düşen farklı cevapları birleştirir.

    Aynı soru metnine farklı cevaplar düşebilir: örneğin «Кадрлар резерви» gibi
    genel başlıklı duyurular birden çok birime bağlıdır. Sessizce birini seçmek
    yanlış cevap üretir; bu yüzden böyle durumlar tek kayıtta birleştirilir ve
    cevap tüm varyantları açıkça listeler.
    """
    buckets: dict[str, list[Qa]] = {}
    order: list[str] = []
    stats: collections.Counter[str] = collections.Counter()

    for generator in GENERATORS:
        for qa in generator(index):
            key = qa.question.strip().casefold()
            if key not in buckets:
                buckets[key] = []
                order.append(key)
            buckets[key].append(qa)
            stats[qa.category] += 1

    output: list[Qa] = []
    merged = 0
    for key in order:
        items = buckets[key]
        distinct_answers: list[str] = []
        sources: list[str] = []
        for item in items:
            if item.answer not in distinct_answers:
                distinct_answers.append(item.answer)
            for source in item.sources:
                if source and source not in sources:
                    sources.append(source)

        base = items[0]
        if len(distinct_answers) == 1:
            answer = distinct_answers[0]
        else:
            merged += 1
            head = (
                f"Aynı soruya ilişkin {tr_number(len(distinct_answers))} farklı kayıt var:\n"
            )
            body = "\n".join(
                f"{i}. {text}" for i, text in enumerate(distinct_answers[:5], start=1)
            )
            if len(distinct_answers) > 5:
                body += f"\n… (toplam {tr_number(len(distinct_answers))} kayıt)"
            answer = head + body

        output.append(
            Qa(
                category=base.category,
                question=base.question,
                answer=finish(tidy_answer(answer)),
                sources=sources,
            )
        )

    record_stats = {
        "total": len(output),
        "by_category": dict(collections.Counter(q.category for q in output).most_common()),
        "merged_multi_answer_questions": merged,
        "with_citations": with_citations,
        "generated_before_dedup": sum(stats.values()),
        "unique_questions": len(output),
    }
    return output, record_stats


def to_record(qa: Qa, with_citations: bool) -> dict:
    answer = qa.answer
    if with_citations:
        sources = [s for s in dict.fromkeys(qa.sources) if s]
        if sources:
            cited = ", ".join(sources[:3])
            answer = f"{answer}\n\nKaynak: {cited}"
    return {
        "messages": [
            {"role": "user", "content": qa.question},
            {"role": "assistant", "content": answer},
        ]
    }


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass

    parser = argparse.ArgumentParser(description="Grafikten deterministik QA üret")
    parser.add_argument("--graph", default="graphify-out/graph.json")
    parser.add_argument("--corpus", default="data/corpus_md")
    parser.add_argument("--out", default="data/processed/kirgizistan_qa_graph.jsonl")
    parser.add_argument("--no-citations", action="store_true", help="Cevaba kaynak satırı ekleme")
    parser.add_argument("--stats", default=None, help="İstatistikleri bu JSON dosyasına yaz")
    args = parser.parse_args(argv)

    graph_path = PROJECT_ROOT / args.graph
    corpus_root = PROJECT_ROOT / args.corpus
    if not graph_path.exists():
        print(f"[!] Grafik bulunamadı: {graph_path}", file=sys.stderr)
        return 1

    index = GraphIndex(graph_path, corpus_root)
    qa_list, stats = build_qa(index, with_citations=not args.no_citations)

    out_path = PROJECT_ROOT / args.out
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as fh:
        for qa in qa_list:
            fh.write(json.dumps(to_record(qa, not args.no_citations), ensure_ascii=False) + "\n")

    print(f"Yazıldı: {out_path.relative_to(PROJECT_ROOT)}")
    print(f"Toplam QA çifti: {tr_number(stats['total'])}")
    print("\nKategoriye göre:")
    for name, count in stats["by_category"].items():
        print(f"  {name:14s} {tr_number(count):>7}")
    print(
        f"\nBirleştirilen çok cevaplı soru: "
        f"{tr_number(stats['merged_multi_answer_questions'])}"
    )
    print(f"Tekilleştirme öncesi üretilen: {tr_number(stats['generated_before_dedup'])}")

    if args.stats:
        stats_path = PROJECT_ROOT / args.stats
        stats_path.parent.mkdir(parents=True, exist_ok=True)
        stats_path.write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"İstatistik: {stats_path.relative_to(PROJECT_ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

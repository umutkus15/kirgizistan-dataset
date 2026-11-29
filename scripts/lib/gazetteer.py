"""İdari birim ad sözlüğü (gazetteer) ve dil tespiti.

Kırgızistan'ın 7 oblastı + 2 cumhuriyet statülü şehri, rayonları ve
"ayıl okmötü / айыл өкмөтү" gibi yerel yönetim birimlerini RU/KG yazım
varyantlarıyla eşleştirir.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from urllib.parse import urlparse

# oblast slug -> (resmî ad, RU aliases, KG aliases)
OBLASTS: dict[str, dict[str, list[str]]] = {
    "chuy": {
        "name": "Чүй областы",
        "ru": ["чуйская область", "чуйская обл", "чуйской области", "чуйский"],
        "kg": ["чүй областы", "чүй облусу", "чүй"],
    },
    "talas": {
        "name": "Талас областы",
        "ru": ["таласская область", "таласской области", "таласский"],
        "kg": ["талас областы", "талас облусу", "талас"],
    },
    "naryn": {
        "name": "Нарын областы",
        "ru": ["нарынская область", "нарынской области", "нарынский"],
        "kg": ["нарын областы", "нарын облусу", "нарын"],
    },
    "issyk-kul": {
        "name": "Ысык-Көл областы",
        "ru": ["иссык-кульская область", "иссык-кульской области", "иссык-кульский"],
        "kg": ["ысык-көл областы", "ысык-көл облусу", "ысык-көл"],
    },
    "jalal-abad": {
        "name": "Жалал-Абад областы",
        "ru": ["джалал-абадская область", "джалал-абадской области", "джалал-абадский"],
        "kg": ["жалал-абад областы", "жалал-абад облусу", "жалал-абад"],
    },
    "osh": {
        "name": "Ош областы",
        "ru": ["ошская область", "ошской области", "ошский"],
        "kg": ["ош областы", "ош облусу"],
    },
    "batken": {
        "name": "Баткен областы",
        "ru": ["баткенская область", "баткенской области", "баткенский"],
        "kg": ["баткен областы", "баткен облусу", "баткен"],
    },
    "bishkek": {
        "name": "Бишкек шаары",
        "ru": ["г. бишкек", "город бишкек", "бишкек"],
        "kg": ["бишкек шаары", "бишкек"],
    },
    "osh-city": {
        "name": "Ош шаары",
        "ru": ["г. ош", "город ош"],
        "kg": ["ош шаары"],
    },
}

# rayon slug -> (oblast slug, resmî ad, aliases)
RAYONS: dict[str, tuple[str, str, list[str]]] = {
    # Чүй
    "alamudun": ("chuy", "Аламүдүн району", ["аламудунский", "аламүдүн", "аламудун"]),
    "chuy-rayon": ("chuy", "Чүй району", ["чуйский район", "чүй району"]),
    "jayyl": ("chuy", "Жайыл району", ["жайылский", "жайыл"]),
    "kemin": ("chuy", "Кемин району", ["кеминский", "кемин"]),
    "moskovsky": ("chuy", "Москва району", ["московский район", "москва району"]),
    "panfilov": ("chuy", "Панфилов району", ["панфиловский", "панфилов"]),
    "sokuluk": ("chuy", "Сокулук району", ["сокулукский", "сокулук"]),
    "ysyk-ata": ("chuy", "Ысык-Ата району", ["иссык-атинский", "ысык-ата"]),
    # Талас
    "bakay-ata": ("talas", "Бакай-Ата району", ["бакай-атинский", "бакай-ата"]),
    "kara-buura": ("talas", "Кара-Буура району", ["кара-бууринский", "кара-буура"]),
    "manas": ("talas", "Манас району", ["манасский", "манас району"]),
    "talas-rayon": ("talas", "Талас району", ["таласский район", "талас району"]),
    # Нарын
    "ak-talaa": ("naryn", "Ак-Талаа району", ["ак-талинский", "ак-талаа"]),
    "at-bashy": ("naryn", "Ат-Башы району", ["ат-башинский", "ат-башы"]),
    "jumgal": ("naryn", "Жумгал району", ["жумгальский", "жумгал"]),
    "kochkor": ("naryn", "Кочкор району", ["кочкорский", "кочкор"]),
    "naryn-rayon": ("naryn", "Нарын району", ["нарынский район", "нарын району"]),
    # Ысык-Көл
    "ak-suu": ("issyk-kul", "Ак-Суу району", ["ак-сууский", "ак-суу"]),
    "issyk-kul-rayon": (
        "issyk-kul",
        "Ысык-Көл району",
        ["иссык-кульский район", "ысык-көл району"],
    ),
    "jeti-oguz": ("issyk-kul", "Жети-Өгүз району", ["джети-огузский", "жети-өгүз"]),
    "ton": ("issyk-kul", "Тоң району", ["тонский", "тоң району"]),
    "tup": ("issyk-kul", "Түп району", ["тыпский", "түп району"]),
    # Жалал-Абад
    "aksy": ("jalal-abad", "Аксы району", ["аксыский", "аксы"]),
    "ala-buka": ("jalal-abad", "Ала-Бука району", ["ала-букинский", "ала-бука"]),
    "bazar-korgon": (
        "jalal-abad",
        "Базар-Коргон району",
        ["базар-коргонский", "базар-коргон"],
    ),
    "chatkal": ("jalal-abad", "Чаткал району", ["чаткальский", "чаткал"]),
    "nooken": ("jalal-abad", "Ноокен району", ["ноокенский", "ноокен"]),
    "suzak": ("jalal-abad", "Сузак району", ["сузакский", "сузак"]),
    "toguz-toro": ("jalal-abad", "Тогуз-Торо району", ["тогуз-тороский", "тогуз-торо"]),
    "toktogul": ("jalal-abad", "Токтогул району", ["токтогульский", "токтогул"]),
    # Талас — Кара-Буура 2024'te Айтматов adını aldı
    "aytmatov": ("talas", "Айтматов району", ["айтматовский", "айтматов", "кара-бууринский"]),
    # Ош
    "alay": ("osh", "Алай району", ["алайский", "алай району"]),
    "aravan": ("osh", "Араван району", ["араванский", "араван"]),
    "chong-alay": ("osh", "Чоң-Алай району", ["чон-алайский", "чоң-алай"]),
    "kara-kulja": ("osh", "Кара-Кулжа району", ["кара-кулжинский", "кара-кулжа"]),
    "kara-suu": ("osh", "Кара-Суу району", ["кара-сууский", "кара-суу"]),
    "nookat": ("osh", "Ноокат району", ["ноокатский", "ноокат"]),
    "ozgon": ("osh", "Өзгөн району", ["узгенский", "өзгөн", "узген"]),
    # Баткен
    "batken-rayon": ("batken", "Баткен району", ["баткенский район", "баткен району"]),
    "kadamjay": ("batken", "Кадамжай району", ["кадамжайский", "кадамжай"]),
    "leylek": ("batken", "Лейлек району", ["лейлекский", "лейлек"]),
    # Бишкек (şehir içi rayonlar)
    "lenin": ("bishkek", "Ленин району", ["ленинский", "ленин"]),
    "oktyabr": ("bishkek", "Октябрь району", ["октябрьский", "октябрь"]),
    "pervomay": ("bishkek", "Биринчи Май району", ["первомайский", "биринчи май"]),
    "sverdlov": ("bishkek", "Свердлов району", ["свердловский", "свердлов"]),
}

# Yerel yönetim birimi kalıpları: yakalanan ad + tür
_UNIT_PATTERNS = [
    re.compile(
        r"([\w\-\.\u0400-\u04FF]+(?:\s+[\w\-\.\u0400-\u04FF]+){0,3})\s+"
        r"(айыл\s+өкмөтү|айылдык\s+округ|айыл\s+аймагы)",
        re.IGNORECASE,
    ),
    re.compile(
        r"([\w\-\.\u0400-\u04FF]+(?:\s+[\w\-\.\u0400-\u04FF]+){0,3})\s+"
        r"(сельск(?:ая|ий|ого)\s+(?:управа|округ|администрация)|аильн(?:ый|ого)\s+округ)",
        re.IGNORECASE,
    ),
    re.compile(
        r"([\w\-\.\u0400-\u04FF]+(?:\s+[\w\-\.\u0400-\u04FF]+){0,3})\s+"
        r"(шаардык\s+мэрия|мэрия|городская\s+мэрия)",
        re.IGNORECASE,
    ),
    # Rusça sonek formu: "Сельская управа Кара-Суу"
    re.compile(
        r"(сельск(?:ая|ий|ого)\s+(?:управа|округ|администрация)|аильн(?:ый|ого)\s+округ)"
        r"\s+([\w\-\.\u0400-\u04FF]+(?:\s+[\w\-\.\u0400-\u04FF]+){0,3})",
        re.IGNORECASE,
    ),
]

_UNIT_KEYWORD = re.compile(
    r"айыл\s+өкмөтү|айылдык\s+округ|айыл\s+аймагы|сельск|аильн|мэрия",
    re.IGNORECASE,
)

# Grubun *tamamen* tür sözcüğü olup olmadığını belirler. Alt-dize eşleşmesi
# («Ак-Татыр айыл аймагынын» içindeki «айыл аймагы») ad/tür gruplarını
# yer değiştirdiği için tam eşleşme şart.
_UNIT_KEYWORD_FULL = re.compile(
    r"^(?:айыл\s+өкмөтү|айылдык\s+округ|айыл\s+аймагы"
    r"|сельск\w*\s+(?:управа|округ|администрация)|аильн\w*\s+округ"
    r"|шаардык\s+мэрия|мэрия|городская\s+мэрия)$",
    re.IGNORECASE,
)

# Birim adından önce gelen idari kapsam sözcükleri (ör. "Аксы районунун")
_SCOPE_TOKEN = re.compile(r"(район|облус|област|шаар|айыл|округ)", re.IGNORECASE)

# Başlık/duyuru kalıplarından sızan önek sözcükleri
_HEAD_NOISE = frozenset(
    {
        "кулактандыруу",
        "жарыя",
        "билдирүү",
        "маалымат",
        "объявление",
        "информация",
        "сообщение",
    }
)

# Adın sonuna yapışan tamlayan/tür sözcükleri:
# «Алай айыл аймагынын айыл өкмөтү» → ad «Алай», kalanı ek
_TAIL_NOISE = frozenset(
    {
        "аймагынын",
        "аймагы",
        "айыл",
        "шаарынын",
        "шаардын",
        "облусунун",
        "областынын",
        "районунун",
        "өкмөтү",
        "өкмөтүнүн",
        "өкмөт",
        "мэриясы",
        "мэриясынын",
        "мэрия",
        "кеңеши",
        "кенеши",
        "кеңешинин",
        "акимияты",
        "акимиятынын",
        "башчысы",
        "кулактандыруу",
    }
)


def _clean_unit_name(raw: str) -> str:
    """Ad adayından tamlayan/tür sözcüklerini ve kapsam önekini temizler."""
    tokens = [t for t in re.split(r"\s+", raw.strip(" ,.;:-")) if t]
    # Baştaki duyuru/başlık gürültüsü: «Кулактандыруу Барскоон» → «Барскоон»
    while len(tokens) > 1 and tokens[0].casefold() in _HEAD_NOISE:
        tokens.pop(0)
    while tokens and tokens[-1].casefold() in _TAIL_NOISE:
        tokens.pop()
    if not tokens:
        return ""
    # «Аксы районунун Кербен шаарынын» → «Кербен шаарынын» → «Кербен»
    scope_index = None
    for index, token in enumerate(tokens[:-1]):
        if _SCOPE_TOKEN.search(token):
            scope_index = index
    if scope_index is not None:
        tokens = tokens[scope_index + 1 :]
    while tokens and tokens[-1].casefold() in _TAIL_NOISE:
        tokens.pop()
    return " ".join(tokens).strip(" ,.;:-")

# Kırgızca'ya özgü harfler; RU metinde nadiren geçer
_KG_CHARS = set("өүңӊ")
_KG_WORDS = ("жана", "боюнча", "менен", "үчүн", "болуп", "эмес", "керек", "айыл")
_RU_WORDS = ("и", "по", "для", "что", "как", "или", "при", "сельский")


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "").lower()
    return re.sub(r"\s+", " ", text).strip()


def detect_language(text: str = "", url: str = "") -> str:
    """`kg` veya `ru` döndürür; URL öneki en güçlü sinyaldir."""
    path = urlparse(url).path.lower() if url else ""
    if path.startswith("/kg/") or "/kg/" in path:
        return "kg"
    if path.startswith("/ru/") or "/ru/" in path:
        return "ru"

    sample = normalize(text[:4000])
    if not sample:
        return "ru"
    kg_score = sum(ch in _KG_CHARS for ch in sample)
    kg_score += sum(sample.count(f" {w} ") for w in _KG_WORDS)
    ru_score = sum(sample.count(f" {w} ") for w in _RU_WORDS)
    return "kg" if kg_score > ru_score * 1.2 + 1 else "ru"


def find_oblast(text: str) -> str | None:
    haystack = normalize(text)
    best: tuple[int, str] | None = None
    for slug, info in OBLASTS.items():
        for alias in info["ru"] + info["kg"]:
            pos = haystack.find(normalize(alias))
            if pos >= 0 and (best is None or pos < best[0]):
                best = (pos, slug)
    return best[1] if best else None


def find_rayon(text: str) -> str | None:
    haystack = normalize(text)
    best: tuple[int, str] | None = None
    for slug, (_oblast, _name, aliases) in RAYONS.items():
        for alias in aliases:
            pos = haystack.find(normalize(alias))
            if pos >= 0 and (best is None or pos < best[0]):
                best = (pos, slug)
    return best[1] if best else None


def rayon_oblast(rayon_slug: str) -> str | None:
    entry = RAYONS.get(rayon_slug)
    return entry[0] if entry else None


def find_unit(text: str) -> str | None:
    """'Кербен шаарынын мэриясы', 'Ак-Суу айыл өкмөтү' gibi birim adını çıkarır."""
    for pattern in _UNIT_PATTERNS:
        match = pattern.search(text or "")
        if not match:
            continue
        groups = [g for g in match.groups() if g]
        if len(groups) != 2:
            continue
        # Hangi grup tür anahtar kelimesi, hangisi ad? (tam eşleşme şart)
        if _UNIT_KEYWORD_FULL.match(groups[0].strip()):
            keyword, name = groups[0], groups[1]
        elif _UNIT_KEYWORD_FULL.match(groups[1].strip()):
            keyword, name = groups[1], groups[0]
        else:
            continue
        name = re.sub(r"\s+", " ", name).strip(" ,.;:-")
        keyword = re.sub(r"\s+", " ", keyword).strip()
        if not name or len(name) <= 2:
            continue
        # «Алай айыл аймагынын айыл өкмөтү» → ad «Алай», kalanı tamlayan eki
        name = _clean_unit_name(name)
        if not name or len(name) <= 2:
            continue
        return f"{name} ({keyword})"
    return None


@dataclass(frozen=True)
class AdminRefs:
    region_oblast: str | None
    district_rayon: str | None
    administrative_unit: str | None


def extract_refs(*, title: str = "", text: str = "", url: str = "") -> AdminRefs:
    """Başlık > metin sırasıyla oblast/rayon, metinden birim adı çıkarır."""
    rayon = find_rayon(title) or find_rayon(text[:3000])
    oblast = find_oblast(title) or (rayon_oblast(rayon) if rayon else None)
    if oblast is None:
        oblast = find_oblast(text[:3000])
    unit = find_unit(title) or find_unit(text[:3000])
    return AdminRefs(
        region_oblast=OBLASTS[oblast]["name"] if oblast else None,
        district_rayon=RAYONS[rayon][1] if rayon else None,
        administrative_unit=unit,
    )


def oblast_slug(oblast_name: str | None) -> str | None:
    if not oblast_name:
        return None
    for slug, info in OBLASTS.items():
        if info["name"] == oblast_name:
            return slug
    return None


__all__ = [
    "OBLASTS",
    "RAYONS",
    "AdminRefs",
    "detect_language",
    "extract_refs",
    "find_oblast",
    "find_rayon",
    "find_unit",
    "normalize",
    "oblast_slug",
    "rayon_oblast",
]

"""Language profiles, tokenization and a cheap language guess for short UI strings."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

WORD_RE = re.compile(r"[^\W\d_]+(?:['ʻʼ‘’][^\W\d_]+)*")
CYRILLIC = re.compile(r"[Ѐ-ӿ]")
LATIN = re.compile(r"[A-Za-z]")

# Letters Kazakh has and Russian does not. Қ and Ғ are shared with Uzbek Cyrillic.
KK_LETTERS = set("әғқңөұүһіӘҒҚҢӨҰҮҺІ")
KK_ONLY = set("әңөұүһіӘҢӨҰҮҺІ")
UZ_CYR_ONLY = set("ўҳЎҲ")
UZ_LATIN_MARK = re.compile(r"[og][ʻʼ‘’']", re.I)

# The game runs in cp1251, so on kz servers Kazakh letters get typed as these look-alikes.
CP1251_TO_KK = {
    "ќ": "қ", "ґ": "ғ", "ѕ": "ң", "є": "ә", "ј": "ө", "ў": "ұ", "ї": "ү",
    "Ќ": "Қ", "Ґ": "Ғ", "Ѕ": "Ң", "Є": "Ә", "Ј": "Ө", "Ў": "Ұ", "Ї": "Ү",
}

# Latin letters that look like Cyrillic ones, for words that mix the two scripts.
LATIN_TO_CYR = {
    "a": "а", "c": "с", "e": "е", "i": "і", "o": "о", "p": "р", "x": "х", "y": "у", "k": "к",
    "A": "А", "B": "В", "C": "С", "E": "Е", "H": "Н", "I": "І", "K": "К", "M": "М", "O": "О",
    "P": "Р", "T": "Т", "X": "Х", "Y": "У",
}


@dataclass(frozen=True)
class LangProfile:
    code: str
    stopwords: frozenset[str]
    # CLDR plural categories; locales where a noun after a numeral stays singular do fine
    # without plural forms at all.
    plural: frozenset[str]
    numeral_singular: bool = False


PROFILES = {
    "kk": LangProfile(
        "kk",
        frozenset(
            "және мен бен пен үшін бұл сіз сіздің сізге сізді жоқ бар емес немесе ол оның осы "
            "барлық қазір кейін дейін арқылы туралы бірақ егер ғана әлі болып болады қажет керек "
            "мүмкін жаңа бір не қалай тағы әр".split()
        ),
        frozenset({"one", "other"}),
        numeral_singular=True,
    ),
    "ru": LangProfile(
        "ru",
        frozenset(
            "и в на не что для с по от это вы ваш ваша ваши вас вам к из за или как уже есть нет "
            "будет можно нельзя если чтобы при до после все всех его её их у о об так только "
            "также ещё еще был была было были свой свою этот эта эти который которая которые "
            "вашего вашей пожалуйста".split()
        ),
        frozenset({"one", "few", "many", "other"}),
    ),
    "uz": LangProfile(
        "uz",
        frozenset(
            "va uchun bilan bu siz sizning yoki emas bor yo'q yoʻq ham kerak mumkin hamma "
            "ва учун билан бу сиз сизнинг ёки эмас бор йўқ ҳам керак мумкин барча".split()
        ),
        frozenset({"one", "other"}),
        numeral_singular=True,
    ),
    "en": LangProfile(
        "en",
        frozenset(
            "the and to of you your is are for with in on not this be can will a an or it from "
            "at by have has please all no yes".split()
        ),
        frozenset({"one", "other"}),
    ),
}

for _code in ("ky", "tt", "tr", "az", "ja", "zh", "ko"):
    PROFILES.setdefault(_code, LangProfile(_code, frozenset(), frozenset({"other"}), True))

RU_MORPH = re.compile(
    r"(?:ться|тся|ать|ять|ить|еть|уть|ость|ение|ание|ный|ной|ний|ого|его|ому|ему|ых|ая|яя|ое|ые)$"
)


def profile(code: str) -> LangProfile:
    return PROFILES.get(code) or LangProfile(code, frozenset(), frozenset({"one", "other"}))


def words(text: str) -> list[str]:
    return [w.lower() for w in WORD_RE.findall(text)]


def is_mixed_script(word: str) -> bool:
    return bool(CYRILLIC.search(word)) and bool(LATIN.search(word))


def has_kk_letters(text: str) -> bool:
    return any(c in KK_LETTERS for c in text)


def scores(text: str) -> Counter:
    ws = words(text)
    sc: Counter = Counter()
    for w in ws:
        for code in ("kk", "ru", "uz", "en"):
            # One-letter words («a», «i», «в») are shared by too many languages to count.
            if len(w) > 1 and w in PROFILES[code].stopwords:
                sc[code] += 1
        if any(c in KK_ONLY for c in w):
            sc["kk"] += 2
        if any(c in UZ_CYR_ONLY for c in w):
            sc["uz"] += 2
        if LATIN.search(w) and UZ_LATIN_MARK.search(w):
            sc["uz"] += 1
        if CYRILLIC.search(w) and RU_MORPH.search(w) and not any(c in KK_LETTERS for c in w):
            sc["ru"] += 0.5
    return sc


def detect(text: str) -> str | None:
    """Best-guess language of a short string, or None when the evidence is thin."""
    sc = scores(text)
    if not sc:
        return None
    (best, top), *rest = sc.most_common(2) + [(None, 0)]
    second = rest[0][1]
    if not (top >= 1 and top > second):
        return None
    ws = words(text)
    latin = sum(1 for w in ws if LATIN.search(w) and not CYRILLIC.search(w)) / len(ws)
    # «КЛАКСОН No» is not English, «SHADOWS ЖИНАҒЫ» is not Uzbek: the script has to agree.
    if best == "en" and latin <= 0.5 or best in ("ru", "kk") and latin > 0.5:
        return None
    if best == "uz" and latin >= 0.5 and not any(UZ_LATIN_MARK.search(w) or w in PROFILES["uz"].stopwords for w in ws):
        return None
    return best


def vocab(texts) -> Counter:
    c: Counter = Counter()
    for t in texts:
        c.update(words(t))
    return c

"""Kazakh Cyrillic → Latin by the 2021 alphabet, and a check that Latin strings still fit.

Letters follow the draft Presidential Decree «Қазақ тілі әліпбиін кириллицадан латын графикасына
көшірудің кейбір мәселелері туралы» put up for public discussion on 21.04.2021
(https://legalacts.egov.kz/npa/view?id=8243312), and the table shown at the National Commission
on 28.01.2021 (https://primeminister.kz/assets/media/slayd2_3.jpg in the release
https://primeminister.kz/ru/news/a-mamin-provel-zasedanie-nackomissii-po-perevodu-alfavita-kazahskogo-yazyka-na-latinskuyu-grafiku-280497).
The two agree except for Ң: Ŋ ŋ in January, Ñ ñ in the April decree, which is used here. Seen on
2026-10-30. The decree is still unsigned and spelling rules are not approved; a 2023 ministry
draft wants I ı for Ы, so the table may change.

The decree gives no letters to Ё Ц Ч Щ Ъ Ь Э Ю Я, which occur only in Russian loans, and leaves
C, X, W to foreign words quoted as is. They are spelled here with alphabet letters by sound, as in
the 2021 column of the comparison on https://en.wikipedia.org/wiki/Kazakh_alphabets: Ц ts,
Ч tş, Щ ştş, Э e, Ё Ю Я io iu ia (Й is i), Ъ and Ь dropped.
"""

from __future__ import annotations

import re

from . import icu
from .lang import CYRILLIC

# Lower case; И and Й share İ i, І is the dotless I ı, Х and Һ share H h.
LOWER = {
    "а": "a", "ә": "ä", "б": "b", "в": "v", "г": "g", "ғ": "ğ", "д": "d", "е": "e", "ж": "j",
    "з": "z", "и": "i", "й": "i", "к": "k", "қ": "q", "л": "l", "м": "m", "н": "n", "ң": "ñ",
    "о": "o", "ө": "ö", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ұ": "ū", "ү": "ü",
    "ф": "f", "х": "h", "һ": "h", "ш": "ş", "ы": "y", "і": "ı",
    "ё": "io", "ц": "ts", "ч": "tş", "щ": "ştş", "ъ": "", "ь": "", "э": "e", "ю": "iu", "я": "ia",
}

# str.upper() would turn i into I and ı into I, but here i pairs with İ and ı with I.
_DOTS = str.maketrans({"i": "İ", "ı": "I"})


def _upper(latin: str) -> str:
    return latin.translate(_DOTS).upper()


# Upper case as in a capitalised word; an all-caps word gets every letter upper (see _caps).
UPPER = {cyr.upper(): _upper(lat[:1]) + lat[1:] for cyr, lat in LOWER.items()}
TABLE = {**LOWER, **UPPER}

_IOTATED = set("ёюяЁЮЯ")
_TAG = re.compile(r"(</?[A-Za-z][\w:.-]*(?:\s[^<>]*)?/?>)")
_BRACED = re.compile(r"\{[^{}]*\}")


def _caps(s: str, i: int) -> bool:
    """Whether the capital at s[i] is part of an all-caps word: «ЮЛИЯ» → İULİA, «Юлия» → İulia."""
    for j in (i + 1, i - 1):
        if 0 <= j < len(s) and s[j].isalpha():
            return s[j].isupper()
    letters = [c for c in s if c.isalpha()]
    return len(letters) > 1 and all(c.isupper() for c in letters)


def _letters(s: str) -> str:
    out: list[str] = []
    for i, c in enumerate(s):
        lat = LOWER.get(c.lower())
        if lat is None:
            out.append(c)
            continue
        if c in _IOTATED and i and s[i - 1] in "иИ":
            # The i already carries the glide: «Әлия» is Älia, not Äliia (like ıa after ı in the
            # 2018 spelling rules).
            lat = lat[1:]
        if c.isupper():
            lat = _upper(lat) if len(lat) > 1 and _caps(s, i) else _upper(lat[:1]) + lat[1:]
        out.append(lat)
    return "".join(out)


def _text(s: str) -> str:
    """Message text with markup tags kept as they are."""
    return "".join(p if k % 2 else _letters(p) for k, p in enumerate(_TAG.split(s)))


def _pieces(s: str) -> list[tuple[bool, str]]:
    """(is_text, chunk) pairs that join back to `s`, so that ICU syntax is never touched."""
    out: list[tuple[bool, str]] = []
    try:
        icu.parse(s)
    except icu.IcuError:
        pos = 0
        for m in _BRACED.finditer(s):
            out += [(True, s[pos : m.start()]), (False, m.group())]
            pos = m.end()
        return out + [(True, s[pos:])]
    _message(s, 0, out, top=True)
    return out


def _message(s: str, i: int, out: list, top: bool) -> int:
    start = i
    while i < len(s) and (top or s[i] != "}"):
        if s[i] == "{":
            out.append((True, s[start:i]))
            i = _arg(s, i, out)
            start = i
        else:
            i += 1
    out.append((True, s[start:i]))
    return i


def _arg(s: str, i: int, out: list) -> int:
    # icu.parse has accepted `s`, so every scan below ends on a brace.
    j = i + 1
    while s[j] not in "{}":
        j += 1
    out.append((False, s[i : j + 1]))  # «{name}» or «{count, plural, one{»
    while s[j] == "{":
        j = _message(s, j + 1, out, top=False)
        k = j + 1
        while s[k] not in "{}":
            k += 1
        out.append((False, s[j : k + 1]))  # «} other{» or the closing «}}»
        j = k
    return j + 1


def to_latin(text: str) -> str:
    """Kazakh Cyrillic → Latin; ICU syntax, {placeholders}, tags and non-Cyrillic text stay as is."""
    if not CYRILLIC.search(text):
        return text
    return "".join(_text(chunk) if is_text else chunk for is_text, chunk in _pieces(text))


def transliterate_arb_messages(messages: dict[str, str]) -> dict[str, str]:
    """Same keys in the same order; `@` metadata and non-string values are copied unchanged."""
    return {
        k: to_latin(v) if isinstance(v, str) and not k.startswith("@") else v
        for k, v in messages.items()
    }


def _shown(text: str) -> str:
    """Text a user sees: the `other` branch of choices, without placeholders and tags."""
    try:
        text = icu.plain_text(icu.parse(text))
    except icu.IcuError:
        pass
    return _TAG.sub("", _BRACED.sub("", text)).strip()


def length_report(source: dict[str, str], latin: dict[str, str], ratio: float = 1.15) -> list[dict]:
    """Keys whose Latin text is more than `ratio` times longer than the Cyrillic, longest first.

    Ё Ц Ч Щ Ю Я turn into two or three letters, so labels full of loanwords can overflow buttons.
    """
    rows = []
    for key, src in source.items():
        lat = latin.get(key)
        if key.startswith("@") or not isinstance(src, str) or not isinstance(lat, str):
            continue
        a, b = len(_shown(src)), len(_shown(lat))
        if a and b > a * ratio:
            rows.append({
                "key": key, "source": src, "latin": lat,
                "source_len": a, "latin_len": b, "ratio": round(b / a, 2),
            })
    rows.sort(key=lambda r: -r["ratio"])
    return rows

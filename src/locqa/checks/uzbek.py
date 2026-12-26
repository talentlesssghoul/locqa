"""Uzbek (Latin script) checks: Cyrillic left in a Latin file, and the oʻ/gʻ apostrophe the file
did not settle on."""

from __future__ import annotations

import re
from collections import Counter

from .. import icu, lang
from ..i18n import msg
from ..model import Context, Issue
from . import check

# oʻ and gʻ take a turned comma; files use whichever look-alike the translators' keyboards gave.
_TURNED = "ʻ‘’'`´"
_OG = re.compile(r"([oOgG])([" + re.escape(_TURNED) + r"])")
LATIN_LOCALES = {"uz", "en", "tr", "az", "es", "pt", "de", "fr", "it", "id"}


def _house_mark(ctx: Context) -> str | None:
    marks = Counter(m.group(2) for t in ctx.tgt.values() for m in _OG.finditer(t.raw))
    return marks.most_common(1)[0][0] if marks else None


@check("uzbek_apostrophe")
def apostrophe(ctx: Context):
    if ctx.target.lang != "uz":
        return
    house = _house_mark(ctx)
    if not house:
        return
    for key, s, t in ctx.pairs:
        odd = sorted({m.group(2) for m in _OG.finditer(t.raw) if m.group(2) != house})
        if not odd:
            continue
        fixed = _OG.sub(lambda m: m.group(1) + house, t.raw)
        shown = ", ".join(f"U+{ord(c):04X} «{c}»" for c in odd)
        yield Issue(key, "orthography", "low", s.raw, t.raw,
                    msg("apostrophe", shown=shown, house=house, code=ord(house)),
                    suggestion=fixed, confidence=0.8)


_CYR_TO_UZ = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo", "ж": "j", "з": "z", "и": "i",
    "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t",
    "у": "u", "ф": "f", "х": "x", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sh", "ъ": "", "ы": "i", "ь": "",
    "э": "e", "ю": "yu", "я": "ya", "ў": "o‘", "қ": "q", "ғ": "g‘", "ҳ": "h",
}


def _to_latin(word: str, mark: str) -> str:
    out = []
    for c in word:
        lat = _CYR_TO_UZ.get(c.lower())
        if lat is None:
            out.append(c)
            continue
        lat = lat.replace("‘", mark)
        out.append(lat.upper() if c.isupper() and (len(lat) == 1 or word.isupper()) else
                   lat[:1].upper() + lat[1:] if c.isupper() else lat)
    return "".join(out)


@check("cyrillic_in_latin")
def cyrillic_in_latin(ctx: Context):
    """Russian or Cyrillic text left in a file whose language is written in Latin."""
    if ctx.target.lang not in LATIN_LOCALES:
        return
    for key, s, t in ctx.pairs:
        ws = lang.words(icu.strip_placeholders(t.text))
        cyr = [w for w in ws if lang.CYRILLIC.search(w)]
        if not cyr:
            continue
        # «daqiqа» is one Latin word with a stray Cyrillic letter, not a Russian line.
        pure = [w for w in cyr if not lang.LATIN.search(w)]
        whole = len(pure) >= 0.6 * len(ws)
        same = t.raw.strip() == s.raw.strip()
        if same:
            continue  # same_as_source covers it
        ev = (msg("cyrillic") if whole else msg("cyrillic_inside",
            words=', '.join(cyr[:3])))
        suggestion = None
        if not whole:
            # Mixed words («Arenaдан», «IVЕNTI» with a Cyrillic Е): spell the Cyrillic part in Latin.
            mark = _house_mark(ctx) or "ʻ"
            suggestion = t.raw
            for w in sorted({w for w in lang.WORD_RE.findall(t.raw) if lang.CYRILLIC.search(w)}, key=len, reverse=True):
                suggestion = suggestion.replace(w, _to_latin(w, mark))
        yield Issue(key, "wrong_language" if whole else "orthography", "high" if whole else "medium",
                    s.raw, t.raw, msg("expected_latin", reason=ev, locale=ctx.target.lang),
                    suggestion=suggestion, confidence=0.85 if whole else 0.75)

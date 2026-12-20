"""Glossary CSV: ru, kk, en, comment, and an optional `avoid` column with known wrong variants.

Several accepted variants go in one cell separated by `|`; the Russian cell may list synonyms
separated by `/` and a note in brackets. Matching is by word prefix, which
is crude but survives Russian inflection and Kazakh affixes on short game terms.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from pathlib import Path

from .lang import words

_RU_ENDINGS = sorted(
    "ями ами ого ему ому ыми ими иях ах ях ов ев ей ой ий ый ая яя ое ее ые ие ом ем ам ям "
    "ию ия ии ью а я о е ы и у ю ь й".split(),
    key=len,
    reverse=True,
)
_KK_VOWELS = set("аәеёиоөұүыіэюя")


@dataclass
class GlossaryEntry:
    ru: str
    kk: list[str]
    en: str = ""
    comment: str = ""
    avoid: list[str] = field(default_factory=list)

    @property
    def ru_stems(self) -> list[str]:
        return self.ru_variants()[0]

    def ru_variants(self) -> list[list[str]]:
        """«купить / покупка», «деталь (тюнинга)»: each variant before a slash, without the note in brackets."""
        alts = [re.sub(r"\([^)]*\)", " ", a) for a in self.ru.split("/")]
        return [st for st in ([ru_stem(w) for w in words(a)] for a in alts) if st] or [[]]

    def in_source(self, src_words: list[str]) -> bool:
        return any(_ru_contains(src_words, st) for st in self.ru_variants())

    def target_stems(self) -> list[list[str]]:
        return [[kk_stem(w) for w in words(v)] for v in self.kk]

    def avoid_stems(self) -> list[list[str]]:
        return [[kk_stem(w) for w in words(v)] for v in self.avoid]


def ru_stem(word: str) -> str:
    w = word.lower()
    for end in _RU_ENDINGS:
        if w.endswith(end) and len(w) - len(end) >= 3:
            return w[: -len(end)]
    return w


def kk_stem(word: str) -> str:
    w = word.lower()
    return w[:-1] if len(w) > 4 and w[-1] in _KK_VOWELS else w


def contains_stems(text_words: list[str], stems: list[str], voicing: bool = False) -> bool:
    """True when every stem starts some word of the text, in order.

    With `voicing` a Kazakh stem also matches the form where its final п, қ, к turned voiced
    before an affix: «сыйлық» is in «сыйлығыңыз», «топ» is in «тобына».
    """
    i = 0
    for stem in stems:
        while i < len(text_words) and not _starts(text_words[i], stem, voicing):
            i += 1
        if i == len(text_words):
            return False
        i += 1
    return bool(stems)


def _ru_contains(text_words: list[str], stems: list[str]) -> bool:
    """Like contains_stems for the Russian side, but a short stem must be the word's own stem:
    «цен» is in «цены», not in «ценные»; «авт» is in «авто», not in «автоматически»."""
    i = 0
    for stem in stems:
        while i < len(text_words) and not (
                text_words[i].lower().startswith(stem) and (len(stem) >= 4 or ru_stem(text_words[i]) == stem)):
            i += 1
        if i == len(text_words):
            return False
        i += 1
    return bool(stems)


_VOICED = {"п": "б", "қ": "ғ", "к": "г"}


def _starts(word: str, stem: str, voicing: bool) -> bool:
    if word.startswith(stem):
        return True
    return voicing and stem[-1:] in _VOICED and word.startswith(stem[:-1] + _VOICED[stem[-1]])


def _split(cell: str | None) -> list[str]:
    return [p.strip() for p in re.split(r"\|", cell or "") if p.strip()]


def load(path: str | Path) -> list[GlossaryEntry]:
    entries = []
    with Path(path).open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            row = {(k or "").strip().lower(): (v or "") for k, v in row.items()}
            if not row.get("ru", "").strip() or not row.get("kk", "").strip():
                continue
            entries.append(
                GlossaryEntry(
                    ru=row["ru"].strip(),
                    kk=_split(row["kk"]),
                    en=row.get("en", "").strip(),
                    comment=row.get("comment", "").strip(),
                    avoid=_split(row.get("avoid")),
                )
            )
    return entries

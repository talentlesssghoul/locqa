"""Terminology the file already settled on, mined from co-occurrence of source and target words.

For every frequent Russian stem we look for the Kazakh word prefix that shows up in nearly all
the same strings («задан» → «тапсырма» in 176 of 178). The result seeds the glossary and tells
reviewers which wording the rest of the game uses.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass

from . import glossary, lang
from .model import Context


@dataclass
class Term:
    ru_stem: str
    kk_prefix: str
    keys: int  # strings whose source has the Russian stem
    together: int  # of those, strings whose target has the Kazakh prefix
    deviations: list[str]  # keys with the Russian stem and without the Kazakh one

    @property
    def coverage(self) -> float:
        return self.together / self.keys


def mine_terms(ctx: Context, min_keys: int = 4, min_coverage: float = 0.8) -> list[Term]:
    stop = lang.PROFILES["ru"].stopwords
    src: dict[str, set[str]] = {}
    tgt: dict[str, set[str]] = {}
    for key, s, t in ctx.pairs:
        if t.raw.strip() == s.raw.strip():
            continue
        src[key] = {
            glossary.ru_stem(w) for w in lang.words(s.text)
            if len(w) >= 4 and w not in stop and lang.CYRILLIC.search(w)
        }
        tgt[key] = {w[:n] for w in lang.words(t.text) for n in range(4, len(w) + 1)}
    df_src = Counter(x for v in src.values() for x in v)
    df_tgt = Counter(x for v in tgt.values() for x in v)
    co: dict[str, Counter] = defaultdict(Counter)
    for key, stems in src.items():
        for r in stems:
            if df_src[r] >= min_keys:
                co[r].update(tgt[key])
    terms = []
    for r, c in co.items():
        if not c:
            continue
        p, n = max(c.items(), key=lambda pc: (2 * pc[1] / (df_src[r] + df_tgt[pc[0]]), len(pc[0])))
        dice = 2 * n / (df_src[r] + df_tgt[p])
        if n / df_src[r] >= min_coverage and dice >= 0.6:
            dev = [k for k, stems in src.items() if r in stems and p not in tgt[k]]
            terms.append(Term(r, p, df_src[r], n, dev))
    terms.sort(key=lambda t: -t.keys)
    return terms

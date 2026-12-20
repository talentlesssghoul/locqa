"""Kazakh-specific checks: affixes glued to placeholders and letters typed with Russian look-alikes."""

from __future__ import annotations

import re
from itertools import combinations

from .. import icu, lang
from ..model import Context, Issue
from . import check

# Case, possessive, plural and ordinal affixes whose form follows the last sound of the stem.
AFFIXES = sorted(
    {
        "ға", "ге", "қа", "ке", "а", "е", "на", "не", "я",
        "да", "де", "та", "те", "нда", "нде",
        "дан", "ден", "тан", "тен", "нан", "нен",
        "ның", "нің", "дың", "дің", "тың", "тің",
        "ны", "ні", "ды", "ді", "ты", "ті", "н",
        "мен", "бен", "пен",
        "лар", "лер", "дар", "дер", "тар", "тер",
        "сы", "сі", "ы", "і", "ым", "ім", "м",
        "шы", "ші", "ншы", "нші", "ша", "ше",
        "дай", "дей", "тай", "тей", "лық", "лік", "дық", "дік", "тық", "тік",
    },
    key=len,
    reverse=True,
)
_GLUED = re.compile(r"\{([A-Za-z_]\w*)\}([-‐‑'’ʼ]?)([^\W\d_]+)")
_NUMERIC_NAMES = re.compile(
    r"count|amount|num|number|^n$|price|sum|value|level|day|hour|min|sec|time|qty|quantity|total|percent",
    re.I,
)


def _is_affix_chain(tail: str, depth: int = 0) -> bool:
    if not tail:
        return depth > 0
    if depth == 3:
        return False
    return any(tail.startswith(a) and _is_affix_chain(tail[len(a):], depth + 1) for a in AFFIXES)


@check("suffix_harmony")
def suffix_harmony(ctx: Context):
    if ctx.target.lang != "kk":
        return
    for key, s, t in ctx.pairs:
        for m in _GLUED.finditer(t.raw):
            name, tail = m.group(1), m.group(3).lower()
            if not _is_affix_chain(tail):
                continue
            ptype = ctx.source.placeholder_type(key, name) or ""
            numeric = ptype in ("int", "num", "double") or bool(_NUMERIC_NAMES.search(name))
            what = "числа" if numeric else "подставленного слова"
            yield Issue(
                key, "suffix_harmony", "medium" if numeric else "high", s.raw, t.raw,
                f"после {{{name}}} жёстко стоит «-{tail}», а форма аффикса зависит от последнего "
                f"звука {what}; переформулировать без аффикса или склонять в коде",
                confidence=0.75 if numeric else 0.85,
            )
            break


# The question particle follows the vowels of the word before it: «келе ме», «бар ма».
_PARTICLE = re.compile(r"([^\W\d_]+)[ \u00a0]+(ма|ме|ба|бе|па|пе)(?![^\W\d_])", re.I)
_BACK, _FRONT = set("аоұы"), set("әеіөүэ")


def particle_mismatches(text: str) -> list[str]:
    """«келеді ма» → ["«келеді ма»: после «келеді» нужно «ме»"]."""
    out = []
    for m in _PARTICLE.finditer(text):
        word, particle = m.group(1), m.group(2)
        vowels = [c for c in word.lower() if c in _BACK | _FRONT]
        if not vowels:
            continue
        front = vowels[-1] in _FRONT
        if (particle[1:].lower() == "е") != front:
            want = particle[0] + ("е" if front else "а")
            want = want.upper() if particle.isupper() else want
            out.append(f"«{m.group(0)}»: после «{word}» нужно «{want}»")
    return out


@check("question_particle")
def question_particle(ctx: Context):
    if ctx.target.lang != "kk":
        return
    for key, s, t in ctx.pairs:
        bad = particle_mismatches(t.text)
        if bad:
            yield Issue(key, "orthography", "medium", s.raw, t.raw,
                        "сингармонизм вопросительной частицы: " + "; ".join(bad), confidence=0.8)


# Russian letters that stand in for Kazakh ones when typed on a Russian layout.
_RU_FOR_KK = {"к": "қ", "г": "ғ", "н": "ң", "а": "ә", "о": "ө", "у": "ұү", "и": "і", "х": "һ"}


def _fix_case(original: str, replacement: str) -> str:
    return "".join(r.upper() if o.isupper() else r for o, r in zip(original, replacement))


def _replace_word(text: str, word: str, new: str) -> str:
    pattern = re.compile(r"(?<![^\W\d_])" + re.escape(word) + r"(?![^\W\d_])", re.I)
    return pattern.sub(lambda m: _fix_case(m.group(0), new), text)


def _variants(word: str, max_subs: int = 2):
    spots = [i for i, c in enumerate(word) if c in _RU_FOR_KK]
    for n in range(1, min(max_subs, len(spots)) + 1):
        for pos in combinations(spots, n):
            options = [""]
            for i, c in enumerate(word):
                if i in pos:
                    options = [o + r for o in options for r in _RU_FOR_KK[c]]
                else:
                    options = [o + c for o in options]
            yield from options


_BACK, _FRONT = set("аоұы"), set("әөүіе")
_LOAN_LETTERS = set("вфцчщъьэёюя")


def _harmonic(word: str) -> bool:
    """Native Kazakh words keep to back (а о ұ ы) or front (ә ө ү і е) vowels, and back words
    take қ/ғ rather than к/г. Russian loans break this, so callers only ask about words that
    already carry a Kazakh letter."""
    vowels = {c for c in word if c in _BACK or c in _FRONT}
    if vowels & _BACK and vowels & _FRONT:
        return False
    return not (vowels and vowels <= _BACK and ("к" in word or "г" in word))


def _prefix_counts(ctx: Context) -> dict[str, int]:
    cached = getattr(ctx, "_kk_prefixes", None)
    if cached is None:
        cached = {}
        for w, n in ctx.target_vocab.items():
            for k in range(4, min(len(w), 8) + 1):
                cached[w[:k]] = cached.get(w[:k], 0) + n
        ctx._kk_prefixes = cached
    return cached


def _harmony_fix(word: str, prefixes: dict[str, int]) -> str | None:
    """«коріп» → «көріп»: a disharmonic Kazakh word whose harmonic variant starts like many
    words in the same file."""
    if _harmonic(word) or _LOAN_LETTERS & set(word) or not lang.has_kk_letters(word):
        return None
    best, best_support = None, 0
    for v in _variants(word):
        if not _harmonic(v):
            continue
        last = max(i for i, (a, b) in enumerate(zip(word, v)) if a != b)
        k = min(len(v), max(4, last + 2))
        support, own = prefixes.get(v[:k], 0), prefixes.get(word[:k], 0)
        if support >= 3 and own <= 1 and support > best_support:
            best, best_support = v, support
    return best


@check("orthography")
def orthography(ctx: Context):
    is_kk = ctx.target.lang == "kk"
    vocab = ctx.target_vocab
    for key, s, t in ctx.pairs:
        text = t.raw
        fixed = text
        notes = []
        exact = False  # a script mix-up is certain; a corpus guess is not
        mixed = [w for w in lang.WORD_RE.findall(icu.strip_placeholders(t.text)) if lang.is_mixed_script(w)]
        for w in dict.fromkeys(mixed):
            repl = "".join(lang.LATIN_TO_CYR.get(c, c) for c in w)
            if not lang.LATIN.search(repl):
                fixed = fixed.replace(w, repl)
                notes.append(f"в «{w}» латинские буквы вместо кириллицы")
                exact = True
        if is_kk and any(c in lang.CP1251_TO_KK for c in text) and lang.detect(t.text) != "uz":
            bad = sorted({c for c in text if c in lang.CP1251_TO_KK})
            fixed = "".join(lang.CP1251_TO_KK.get(c, c) for c in fixed)
            notes.append("символы cp1251 вместо казахских букв: " + " ".join(bad))
            exact = True
        if is_kk:
            prefixes = _prefix_counts(ctx)
            for w in dict.fromkeys(lang.words(icu.strip_placeholders(t.text))):
                if len(w) < 4 or vocab[w] > 2 or w in ctx.source_vocab or lang.is_mixed_script(w):
                    continue
                best = max(_variants(w), key=lambda v: vocab[v], default=None)
                if best and vocab[best] >= 3 and vocab[best] >= 3 * vocab[w]:
                    fixed = _replace_word(fixed, w, best)
                    notes.append(f"«{w}» встречается {vocab[w]} раз, «{best}» — {vocab[best]}")
                elif fix := _harmony_fix(w, prefixes):
                    fixed = _replace_word(fixed, w, fix)
                    notes.append(f"в «{w}» нарушен сингармонизм, а слова на «{fix[:4]}…» в файле есть")
        if notes:
            yield Issue(key, "orthography", "high" if exact else "medium", s.raw, t.raw,
                        "; ".join(notes), suggestion=fixed if fixed != text else None,
                        confidence=0.9 if exact else 0.7)

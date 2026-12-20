"""Terminology: the glossary, and one source phrase translated in different ways across keys."""

from __future__ import annotations

from collections import Counter, defaultdict

from .. import glossary, icu, lang
from ..model import Context, Issue
from . import check
from .text import norm


_CONVENTION = 5  # lines with the same variant before it counts as the file's convention


def _variant_counts(ctx: Context) -> list[Counter]:
    """How often the file itself uses each variant (decided and avoided) of every glossary term."""
    counts = [Counter() for _ in ctx.glossary]
    for _, s, t in ctx.pairs:
        src_words = lang.words(icu.strip_placeholders(s.text))
        tgt_words = lang.words(icu.strip_placeholders(t.text))
        for n, e in enumerate(ctx.glossary):
            if e.avoid and e.in_source(src_words):
                for v, st in zip(e.kk + e.avoid, e.target_stems() + e.avoid_stems()):
                    if glossary.contains_stems(tgt_words, st, voicing=True):
                        counts[n][v] += 1
    return counts


@check("glossary")
def glossary_violation(ctx: Context):
    counts = _variant_counts(ctx)
    for key, s, t in ctx.pairs:
        src_words = lang.words(icu.strip_placeholders(s.text))
        tgt_words = lang.words(icu.strip_placeholders(t.text))
        for n, e in enumerate(ctx.glossary):
            if not e.in_source(src_words):
                continue
            if any(glossary.contains_stems(tgt_words, st, voicing=True) for st in e.target_stems()):
                continue
            avoided = [v for v, st in zip(e.avoid, e.avoid_stems()) if glossary.contains_stems(tgt_words, st, voicing=True)]
            c = counts[n]
            # The file's own convention (its most common variant, used again and again) replaced by
            # the native speaker's choice is a preference. A one-off variant is an error («Жай» for
            # «Молния»), and so is translating a name kept as is (Горячая штучка).
            preference = bool(avoided and e.kk[0].lower() != e.ru.lower() and c[avoided[0]] >= _CONVENTION
                              and c[avoided[0]] == max(c.values()) and c[avoided[0]] > sum(c[k] for k in e.kk))
            expected = " / ".join(e.kk)
            if avoided:
                ev = f"«{e.ru}» по глоссарию «{expected}», а в переводе «{avoided[0]}»"
                sev, conf = "high", 0.9
            else:
                # The term may be rephrased or dropped for good reason; only a known wrong variant
                # is a finding, a missing term is a hint for the reviewer.
                ev = f"«{e.ru}» по глоссарию «{expected}», в переводе этого термина нет"
                sev, conf = "low", 0.45
            if preference:
                ev += (f"; «{avoided[0]}» — самый частый вариант в файле ({c[avoided[0]]} строк), "
                       "замена — выбор носителя, а не исправление ошибки")
                sev = "low"
            if e.comment:
                ev += f" ({e.comment})"
            issue = Issue(key, "glossary_violation", sev, s.raw, t.raw, ev, confidence=conf)
            if preference:
                issue.section = "term_preferences"
            yield issue
            break


@check("inconsistent_term")
def inconsistent_term(ctx: Context):
    """Same short source string, different translations: flag the minority variants."""
    groups: dict[str, list[str]] = defaultdict(list)
    for key, s, t in ctx.pairs:
        src = norm(icu.strip_placeholders(s.text))
        if src and len(src.split()) <= 4 and lang.WORD_RE.search(src):
            groups[src].append(key)
    for src, keys in groups.items():
        if len(keys) < 2:
            continue
        variants = Counter(norm(ctx.tgt[k].text) for k in keys)
        if len(variants) < 2:
            continue
        (major, n_major), (_, n_second) = variants.most_common(2)
        if n_major == n_second:
            continue  # no majority to align to; the LLM pass looks at these
        sample = next(ctx.tgt[k].raw for k in keys if norm(ctx.tgt[k].text) == major)
        for k in keys:
            t = ctx.tgt[k]
            if norm(t.text) == major:
                continue
            suggestion = _match_case(sample, t.raw) if "{" not in sample else None
            # Different screens legitimately word the same label differently («Сүйінші!» and
            # «Құттықтаймыз!»), so on its own this is a hint for the reviewer, not a finding.
            yield Issue(
                k, "inconsistent_term", "low", ctx.src[k].raw, t.raw,
                f"«{src}» в {n_major} ключах переведено как «{major}», здесь иначе",
                suggestion=suggestion,
                confidence=0.45,
            )


@check("borrowed_translation")
def borrowed_translation(ctx: Context):
    """A translation copied from an unrelated key: «Брак» → «Заңға бағынушылық» (from «Законопослушность»)."""
    by_target: dict[str, list[str]] = defaultdict(list)
    for key, s, t in ctx.pairs:
        by_target[norm(t.text)].append(key)
    en = ctx.ref("en")
    for key, s, t in ctx.pairs:
        nt = norm(t.text)
        if len(nt) < 12 or nt == norm(s.text):
            continue
        stems = {glossary.ru_stem(w) for w in lang.words(s.text)}
        for other in by_target[nt]:
            if other == key:
                continue
            os = ctx.src[other]
            if norm(os.text) == norm(s.text) or stems & {glossary.ru_stem(w) for w in lang.words(os.text)}:
                break  # same or related source: a consistent translation, not a borrowed one
            if en and norm(en.messages.get(key, "")) == norm(en.messages.get(other, "-")):
                break  # synonyms in Russian, same meaning in English
        else:
            others = [o for o in by_target[nt] if o != key]
            if others:
                o = others[0]
                # Which of the two keys got the wrong text is a call for a human or the LLM pass.
                yield Issue(key, "machine_translation_suspect", "low", s.raw, t.raw,
                            f"перевод совпадает с переводом ключа {o} («{ctx.src[o].raw}»), "
                            "хотя исходники о разном",
                            confidence=0.45)


def _match_case(sample: str, current: str) -> str:
    out = sample.strip()
    if current[:1].isupper():
        out = out[:1].upper() + out[1:]
    elif current[:1].islower():
        out = out[:1].lower() + out[1:]
    return out

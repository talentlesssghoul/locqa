"""Checks on the translated text: copies of the source, wrong language, overflowing UI strings."""

from __future__ import annotations

import re

from .. import icu, lang
from ..model import Context, Issue
from . import check

BRANDS = {
    "grand mobile", "grand coins", "vip", "ok", "discord", "telegram", "vk", "youtube", "google",
    "apple", "id", "pin", "gps", "sms", "faq", "rp", "dm", "gc",
}
_PUNCT = re.compile(r"^[\W_]+|[\W_]+$")
_URL = re.compile(r"^\s*(?:https?://|www\.)", re.I)


def norm(text: str) -> str:
    return _PUNCT.sub("", " ".join(text.lower().split()))


def _glossary_same(ctx: Context) -> set[str]:
    return {norm(e.ru) for e in ctx.glossary if any(norm(k) == norm(e.ru) for k in e.kk)}


def _known_in_target(ctx: Context, word: str) -> bool:
    """The word appears in real translations, as is or inflected: фракция → фракцияға."""
    vocab = ctx.translated_vocab
    return word in vocab or any(w.startswith(word) for w in vocab)


@check("same_as_source")
def same_as_source(ctx: Context):
    allowed = BRANDS | _glossary_same(ctx)
    for key, s, t in ctx.pairs:
        if t.raw.strip() != s.raw.strip():
            continue
        text = icu.strip_placeholders(s.text)
        cased = [w for w in lang.WORD_RE.findall(text) if lang.CYRILLIC.search(w)]
        ws = [w.lower() for w in cased]
        if not ws or norm(text) in allowed or sum(map(len, ws)) <= 3:
            continue  # numbers, punctuation, Latin brand names, «с», «км»
        ru_hits = [w for w in ws if w in lang.PROFILES["ru"].stopwords or lang.RU_MORPH.search(w)]
        unknown = [w for w in ws if not _known_in_target(ctx, w)]
        names = all(w[:1].isupper() and not w.isupper() for w in cased)
        if len(ws) == 1 and not ru_hits:
            if unknown:
                yield Issue(key, "same_as_source", "low", s.raw, t.raw,
                            f"слово «{ws[0]}» совпадает с русским; может быть заимствованием",
                            confidence=0.45)
            continue
        if ru_hits and unknown:
            sev, conf = "high", 0.9
        elif unknown and not names:
            sev, conf = "medium", 0.7
        elif ru_hits:
            sev, conf = "medium", 0.6
        else:
            sev, conf = "low", 0.4  # every word is used in other translations: loanwords, names
        ev = "строка дословно совпадает с русской"
        details = []
        if ru_hits:
            details.append("русские слова: " + ", ".join(dict.fromkeys(ru_hits[:3])))
        if unknown:
            details.append("в других переводах не встречаются: " + ", ".join(dict.fromkeys(unknown[:3])))
        if details:
            ev += f" ({'; '.join(details)})"
        yield Issue(key, "same_as_source", sev, s.raw, t.raw, ev, confidence=conf)


@check("wrong_language")
def wrong_language(ctx: Context):
    me = ctx.target.lang
    for key, s, t in ctx.pairs:
        if t.raw.strip() == s.raw.strip():
            continue  # same_as_source covers it
        text = icu.strip_placeholders(t.text)
        ws = lang.words(text)
        if not ws or _URL.match(text):
            continue  # links point to per-language help pages
        guess = lang.detect(text)
        # A string in the target's own script matching another file is weak evidence: «Neon» is
        # fine Uzbek, and an Uzbek line equal to the Kazakh file means the Kazakh file is wrong.
        own_script = bool(lang.CYRILLIC.search(text)) == (me in CYRILLIC_LOCALES)
        for ref in ctx.refs:
            other = ref.messages.get(key)
            if other is None or norm(other) != norm(t.raw) or ref.lang == me:
                continue
            if own_script:
                if not (guess == ref.lang and len(ws) >= 2):
                    continue
            # «Надето» → «Equipped»: one foreign word copied from another file is still foreign,
            # unless the source has it too (brand and event names).
            copied = lang.CYRILLIC.search(s.text) and not set(ws) & set(lang.words(s.text))
            if guess == ref.lang or len(ws) >= 3 or copied:
                yield Issue(key, "wrong_language", "high", s.raw, t.raw,
                            f"перевод совпадает со строкой из {ref.path.name if ref.path else ref.lang}",
                            confidence=0.95)
                break
        else:
            latin_lang = _latin_in_cyrillic(me, s.text, text)
            if latin_lang:
                # «SUMMER RUSH», «CARBALL LEAGUE»: event logos are often kept in English on purpose.
                logo = latin_lang == "язык не распознан" and text.isupper()
                yield Issue(key, "wrong_language", "low" if logo else "high" if len(ws) >= 3 else "medium",
                            s.raw, t.raw,
                            f"строка целиком латиницей, хотя {me} пишется кириллицей; {latin_lang}"
                            + ("; возможно, название события оставлено намеренно" if logo else ""),
                            confidence=0.45 if logo else 0.85 if len(ws) >= 3 else 0.7)
                continue
            if guess not in ("ru", "uz", "en") or guess == me:
                continue
            # Uzbek Cyrillic shares Қ and Ғ with Kazakh, so Kazakh letters only rule out ru/en.
            if guess != "uz" and (lang.has_kk_letters(text) or len(ws) < 2):
                continue
            names = {"ru": "русский", "uz": "узбекский", "en": "английский"}
            yield Issue(key, "wrong_language", "high" if len(ws) >= 3 else "medium",
                        s.raw, t.raw, f"текст похож на {names[guess]}",
                        confidence=0.8 if len(ws) >= 3 else 0.65)


CYRILLIC_LOCALES = {"kk", "ru", "uk", "be", "ky", "tg", "mn", "bg", "sr", "mk", "tt", "ba"}
_ROMANCE = set("para de do da o os as que não com um uma por el la los las y es en del se no".split())
_UZ_LATIN = re.compile(r"[og][ʻʼ‘’']|x|q|(?:lar|ni|ning|ga|dagi|si|lik|liq|chi)\b", re.I)


def _latin_in_cyrillic(me: str, source: str, text: str) -> str | None:
    """«Avtorizatsiya xatosi» or «Para excluir o perfil do jogo» in a Kazakh file."""
    if me not in CYRILLIC_LOCALES:
        return None
    ws = lang.words(text)
    latin = [w for w in ws if lang.LATIN.search(w) and not lang.CYRILLIC.search(w)]
    if len(latin) < 2 or len(latin) < 0.8 * len(ws):
        return None
    src_words = set(lang.words(source))
    if not lang.CYRILLIC.search(source) or all(w in src_words for w in latin):
        return None  # the source itself is Latin: brand names, «Premium Pass»
    if sum(w in _ROMANCE for w in latin) >= 2:
        return "похоже на португальский или испанский"
    if sum(bool(_UZ_LATIN.search(w)) for w in latin) >= max(1, len(latin) // 2):
        return "похоже на узбекский"
    if any(w in lang.PROFILES["en"].stopwords for w in latin):
        return "похоже на английский"
    return "язык не распознан"


_UI_TOKENS = {
    "button", "btn", "tab", "title", "label", "header", "caption", "action", "ok", "cancel",
    "confirm", "menu", "chip", "badge", "toast", "tooltip", "hint", "nav", "cta", "appbar",
}
_UI_DESC = re.compile(r"кнопк|button|вкладк|\btab\b|заголов|title|label|меню|menu", re.I)
_KEY_TOKENS = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+")


def ui_kind(ctx: Context, key: str) -> str | None:
    tokens = {t.lower() for t in _KEY_TOKENS.findall(key)}
    hit = tokens & _UI_TOKENS
    if hit:
        return "ключ похож на " + ("кнопку" if hit & {"button", "btn", "cta", "ok", "cancel", "confirm"}
                                   else "вкладку" if "tab" in hit else "заголовок или подпись")
    if _UI_DESC.search(ctx.source.description(key)):
        return "в описании ключа элемент интерфейса"
    return None


_TOKEN = re.compile(r"\S+")
_FRAGMENT = re.compile(r"(?:Prefix|Suffix|Start|End|Part\d*|Title\d+|\d)$")


def _is_short(s_text: str, t_text: str) -> bool:
    ls, lt = icu.visible_length(s_text), icu.visible_length(t_text)
    return 0 < ls <= 30 and len(s_text.split()) <= 3 and lt >= ls * 2


def padding_tails(ctx: Context, min_count: int = 3) -> set[str]:
    """Word sequences tacked onto the end of many short strings: «… режимін қосу және жалғастыру».

    A legitimate translation of a one-word label does not end with the same 4–6 words as two
    other unrelated labels, so a tail that repeats across short strings is filler.
    """
    counts: dict[str, int] = {}
    for _, s, t in ctx.pairs:
        if not _is_short(s.text, t.text):
            continue
        ws = t.text.lower().split()
        for n in range(3, 7):
            if len(ws) > n:
                tail = " ".join(ws[-n:])
                counts[tail] = counts.get(tail, 0) + 1
    # Four words or more repeating at the end of two unrelated short labels is already telling.
    return {tail for tail, c in counts.items() if c >= (2 if len(tail.split()) >= 4 else min_count)}


# Placeholders, ICU arguments, markup and links keep their case; only the words around them change.
_KEEP = re.compile(r"\{[^{}]*\}|<[^<>]*>|%\w|https?://\S+")
_CYR = re.compile(r"[А-Яа-яЁёӘәҒғҚқҢңӨөҰұҮүҺһІі]")
_WORD = re.compile(r"[^\W\d_]+")


def _shape(text: str) -> str | None:
    letters = [c for c in _KEEP.sub(" ", text) if c.isalpha()]
    if len(letters) < 2:
        return None
    if all(c.isupper() for c in letters):
        return "upper"
    first = _WORD.search(_KEEP.sub(" ", text)).group(0)
    if len(first) > 1 and first.isupper():
        return None  # «НАГРАДЫ за»: a capitalised word and a lowercase tail, no single style to copy
    return "cap" if letters[0].isupper() else "lower"


def _outside(raw: str, fn) -> str:
    out, pos = [], 0
    for m in _KEEP.finditer(raw):
        out += [fn(raw[pos:m.start()]), m.group(0)]
        pos = m.end()
    return "".join(out + [fn(raw[pos:])])


def _set_first(raw: str, upper: bool) -> str | None:
    kept = [range(m.start(), m.end()) for m in _KEEP.finditer(raw)]
    for i, c in enumerate(raw):
        if c.isdigit() or any(i in r for r in kept):
            return None  # «{price} бағасына», «10 түрлі»: the word after it does not start the sentence
        if c.isalpha():
            if not _CYR.match(c):
                return None  # a Latin brand starts the line: its case is its own
            if not upper and any(q in raw[:i] for q in "«“„\""):
                return None  # «Фейк» in quotes is a name
            return raw[:i] + (c.upper() if upper else c.lower()) + raw[i + 1:]
    return None


def _first_word(text: str) -> str:
    m = _WORD.search(_KEEP.sub(" ", text))
    return m.group(0) if m else ""


def _line_case(src: str, tgt: str, proper: set[str], starts: bool = True, new_sentence: bool = False) -> str | None:
    """`starts`: the Russian line begins a sentence; a wrapped line may only lose a capital, not gain
    one. `new_sentence`: the translation's previous line ended a sentence, so this one keeps or gets
    a capital whatever the Russian line does."""
    ss, ts = _shape(src), _shape(tgt)
    if new_sentence and ss != "upper":
        return _set_first(tgt, True) if ts == "lower" else None
    if not ss or not ts or ss == ts or not _CYR.search(tgt) or not _CYR.match(_first_word(src)[:1] or "x"):
        return None
    if ss == "upper":
        return _outside(tgt, str.upper)
    if ts == "upper":
        # Only the translation is in capitals. Lowering it is safe when the source has no capital
        # inside (a name would need one) and the caps are not an abbreviation.
        if sum(c.isalpha() for c in tgt) < 4 or any(w[:1].isupper() and _CYR.match(w) for w in _WORD.findall(_KEEP.sub(" ", src))[1:]):
            return None
        low = _outside(tgt, lambda x: "".join(c.lower() if _CYR.match(c) else c for c in x))
        return _set_first(low, ss == "cap") or low
    if ss == "lower" and _first_word(tgt).lower() in proper:
        return None  # «Сіз», a name: capital on purpose
    if ss == "cap" and not starts:
        return None
    return _set_first(tgt, ss == "cap")


def follow_case(src: str, tgt: str, proper: set[str] | frozenset[str] = frozenset()) -> str | None:
    """The translation with the case of the Russian source: ALL CAPS, a capital or a small first
    letter, line by line when both have the same lines. None when nothing changes or it is unsafe."""
    if not src or not tgt or re.search(r"\{\s*\w+\s*,\s*(?:plural|select)", tgt):
        return None
    if src.count("\n") and src.count("\n") == tgt.count("\n"):
        lines, out, prev, prev_t = src.split("\n"), [], "", ""
        for s, t in zip(lines, tgt.split("\n")):
            # The translation's own sentence ends too: after «аяқтаңыз.» the next line starts a sentence
            # even where the Russian line breaks mid-sentence («баллом выше 4,5. Награда»).
            ends = bool(prev_t.strip()) and prev_t.rstrip()[-1] in ".!?…"
            fixed_line = _line_case(s, t, proper, starts=not prev.strip() or prev.rstrip()[-1] in ".!?…:", new_sentence=ends)
            out.append(fixed_line or t)
            prev, prev_t = s, t
        fixed = "\n".join(out)
    else:
        fixed = _line_case(src, tgt, proper) or tgt
    return fixed if fixed != tgt else None


def proper_words(texts) -> set[str]:
    """Words written with a capital inside a sentence somewhere in the file: names, «Сіз»."""
    out = set()
    for text in texts:
        for line in _KEEP.sub(" ", text).split("\n"):
            words = line.split()
            for prev, w in zip(words, words[1:]):
                core = _WORD.search(w)
                if core and core.group(0)[:1].isupper() and not core.group(0).isupper() and not prev.endswith((".", "!", "?", ":", "—", "-")):
                    out.add(core.group(0).lower())
    return out


@check("case_mismatch")
def case_mismatch(ctx: Context):
    """The Russian source is the reference: a label in capitals stays in capitals, a lowercase
    continuation stays lowercase. English case is not consulted."""
    proper = proper_words(t.raw for t in ctx.tgt.values())
    for key, s, t in ctx.pairs:
        if not t.raw.strip() or norm(t.raw) == norm(s.raw):
            continue
        fixed = follow_case(s.raw, t.raw, proper)
        if fixed:
            what = {"upper": "заглавными", "cap": "с заглавной", "lower": "со строчной"}[_shape(s.raw.split("\n")[0]) or "cap"]
            yield Issue(key, "case_mismatch", "low", s.raw, t.raw,
                        f"регистр не как в русском исходнике (там {what}); ориентир — русский", suggestion=fixed,
                        confidence=0.7)


@check("length_overflow")
def length_overflow(ctx: Context):
    en = ctx.ref("en")
    tails = padding_tails(ctx)
    for key, s, t in ctx.pairs:
        ls, lt = icu.visible_length(s.text), icu.visible_length(t.text)
        if ls == 0:
            continue
        if tails and _is_short(s.text, t.text):
            tokens = list(_TOKEN.finditer(t.raw))
            ws = [m.group(0).lower() for m in tokens]
            n = next((n for n in range(min(6, len(ws) - 1), 2, -1) if " ".join(ws[-n:]) in tails), 0)
            if n:
                tail = t.raw[tokens[-n].start():]
                yield Issue(key, "length_overflow", "high", s.raw, t.raw,
                            f"{lt} {_chars(lt)} против {ls} в исходнике: в конце приписка «{tail}», "
                            "такая же есть ещё в нескольких коротких строках",
                            suggestion=t.raw[: tokens[-n].start()].rstrip(), confidence=0.9)
                continue
        kind = ui_kind(ctx, key)
        if _FRAGMENT.search(key):
            continue  # pieces of one sentence: the target language may move words between them
        if kind and ls <= 30 and lt >= ls * 2 and lt - ls >= 10:
            sev, conf = "medium", 0.65
        elif kind and ls <= 30 and lt > max(ls * 1.5, ls + 6):
            sev, conf = "low", 0.45  # often just how Kazakh says it: «Внимание» → «Назар аударыңыз»
        elif ls <= 12 and lt >= max(ls * 2.5, ls + 12):
            sev, conf, kind = "medium", 0.6, "короткая строка интерфейса"
        else:
            continue
        ev = f"{lt} {_chars(lt)} против {ls} в исходнике, {kind}"
        if en and key in en.messages:
            le = icu.visible_length(icu.plain_text(icu.parse(en.messages[key]))) if _parses(en.messages[key]) else 0
            if le and lt <= le * 1.2:
                conf -= 0.15  # the English string is just as long, so the widget may fit it
                ev += f"; английский тоже {le}"
        yield Issue(key, "length_overflow", sev, s.raw, t.raw, ev, confidence=conf)


def _chars(n: int) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return "символ"
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return "символа"
    return "символов"


def _parses(raw: str) -> bool:
    try:
        icu.parse(raw)
        return True
    except icu.IcuError:
        return False

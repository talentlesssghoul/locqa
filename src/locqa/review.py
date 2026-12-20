"""The review page: one self-contained HTML file where a native speaker goes through proposed fixes.

Each key becomes one card: the source, the English line, the current translation, why it was
flagged and a proposed fix the reviewer can accept, edit or turn down. Decisions stay in the
browser and download as decisions.json, which `locqa apply` writes into the ARB and
`locqa check --decisions` uses to drop false positives from the report.
"""

from __future__ import annotations

import difflib
import json
import random
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from . import glossary, icu, lang
from .checks.kazakh import _RU_FOR_KK, particle_mismatches
from .checks.text import follow_case, padding_tails, proper_words
from .model import Context

# Order of the queue: what needs judgement first, quick mechanical fixes after.
_SEMANTIC = {"machine_translation_suspect", "untranslated", "same_as_source", "wrong_language"}
_TERMS = {"inconsistent_term", "glossary_violation"}
_MECHANICAL = {"placeholder_mismatch", "orthography", "plural_mismatch"}


_VOTES = re.compile(r"отметили (\d+) из (\d+)")


def _votes(fs: list[dict]) -> tuple[int, int | None]:
    """How many independent passes flagged the key and how many read it; a rule finding counts as a sure vote."""
    best, readers = 1, None
    for f in fs:
        if "[внешняя проверка" not in f["evidence"] and "[LLM" not in f["evidence"]:
            return 9, None
        m = _VOTES.search(f["evidence"])
        if m and int(m.group(1)) >= best:
            best, readers = int(m.group(1)), int(m.group(2))
        elif readers is None and (m := re.search(r"из (\d+) независимых", f["evidence"])):
            readers = int(m.group(1))
    return best, readers


def _priority(exact: bool, votes: int, disagreement: bool) -> int:
    """The reviewer's time goes where it buys most: sure fixes first, judgement calls last."""
    if exact:
        return 0
    if disagreement:
        return 3
    if votes >= 3:
        return 1
    if votes == 2:
        return 2
    return 4


_GROUP_MIN = 3
_TOKEN = re.compile(r"\S+")
_EDGE = re.compile(r"^[^\w{}]+|[^\w{}]+$")


def _words(text: str) -> list[str]:
    return [w for w in (_EDGE.sub("", t.lower()) for t in _TOKEN.findall(text)) if w]


def _changes(before: str, after: str) -> list[tuple[list[str], list[str]]]:
    x, y = _words(before), _words(after)
    ops = difflib.SequenceMatcher(None, x, y, autojunk=False).get_opcodes()
    return [(x[i1:i2], y[j1:j2]) for tag, i1, i2, j1, j2 in ops if tag != "equal"]


def fix_signature(before: str | None, after: str | None) -> str | None:
    """What a fix does, written so that the same fix in other strings reads the same.

    «сыйақыны» → «сыйлықты» and «Сыйақы» → «Сыйлық» are both «сыйақ→сыйлы»: words are cut to five
    letters, so affixes do not split a group. A change of one or two letters inside a word keeps
    the letters themselves: «i→і», «→{ →}» for lost placeholder braces.
    """
    if before is None or after is None or before == after:
        return None
    if before.lower() == after.lower():
        return "регистр"
    changes = _changes(before, after)
    if not changes:
        return "пунктуация"
    return " · ".join(_piece(old, new) for old, new in changes)


def _piece(old: list[str], new: list[str]) -> str:
    if len(old) == len(new) == 1:
        sm = difflib.SequenceMatcher(None, old[0], new[0])
        ops = [(old[0][i1:i2], new[0][j1:j2]) for tag, i1, i2, j1, j2 in sm.get_opcodes() if tag != "equal"]
        if sum(max(len(a), len(b)) for a, b in ops) <= 2:
            return " ".join(f"{a}→{b}" for a, b in ops)
    return " ".join(w[:5] for w in old) + "→" + " ".join(w[:5] for w in new)


def _describe(before: str, after: str) -> str:
    parts = []
    for old, new in _changes(before, after):
        o, n = " ".join(old), " ".join(new)
        parts.append(f"убрать «{o}»" if not n else f"добавить «{n}»" if not o else f"«{o}» → «{n}»")
    return "; ".join(parts)


def _group_label(signature: str, members: list[dict]) -> str:
    if signature == "регистр":
        return "Только заглавные и строчные буквы"
    if signature == "пунктуация":
        return "Только знаки препинания"
    pairs = [piece.split("→") for part in signature.split(" · ") for piece in part.split(" ")]
    if all(len(p) == 2 and len(p[0]) <= 2 and len(p[1]) <= 2 for p in pairs):
        if "{" in signature:
            return "Вернуть фигурные скобки у плейсхолдера"
        return "Замена букв внутри слов: " + ", ".join(f"«{a}» → «{b}»" for a, b in pairs)
    seen = Counter(_describe(m["kk"], m["suggestions"][0]) for m in members)
    text, n = seen.most_common(1)[0]
    if n == 1:
        return "Похожие замены: " + signature.replace("→", " → ")
    return text + (" и такие же в других формах" if len(seen) > 1 else "")


# A piece of a sentence that the next key continues: «Открыть кейс за» + «{price}».
_PIECE_KEY = re.compile(r"(?:Prefix|Suffix|Part\d*|Start|End)$")
_RU_OPEN_END = {"за", "в", "во", "на", "с", "со", "к", "ко", "по", "до", "от", "из", "у", "о", "об",
                "через", "для", "при", "без", "и", "или", "не"}


def is_fragment(key: str, source: str | None) -> bool:
    if not source:
        return False
    words = lang.words(source)
    return bool(_PIECE_KEY.search(key) or source != source.strip() or len(source.strip()) <= 3
                or (words and words[-1] in _RU_OPEN_END))


def _neighbours(ctx: Context, key: str, keys: list[str], width: int = 2) -> list[dict]:
    i = keys.index(key)
    out = []
    for k in keys[max(0, i - width): i + width + 1]:
        t = ctx.tgt.get(k)
        out.append({"key": k, "ru": ctx.src[k].raw, "kk": t.raw if t is not None else None, "self": k == key})
    return out


def glossary_conflicts(ctx: Context, source: str | None, fix: str) -> list[str]:
    """Words in a proposed fix that the glossary says to avoid: a fix must not undo a term decision."""
    if not ctx.glossary or not source:
        return []
    src_words = lang.words(icu.strip_placeholders(source))
    fix_words = lang.words(icu.strip_placeholders(fix))
    out = []
    for e in ctx.glossary:
        if not e.in_source(src_words):
            continue
        if any(glossary.contains_stems(fix_words, st, voicing=True) for st in e.target_stems()):
            continue
        avoided = [v for v, st in zip(e.avoid, e.avoid_stems()) if glossary.contains_stems(fix_words, st, voicing=True)]
        if avoided:
            out.append(f"в правке «{avoided[0]}», а по глоссарию «{e.ru}» → «{' / '.join(e.kk)}»")
    return out


def load_decided(path: str | Path) -> dict[str, dict]:
    """The reviewer's decisions so far, from decisions.json the page exports or the server writes."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    out = {}
    for d in data.get("decisions", []):
        if d.get("action") == "skip":
            continue
        out[d["key"]] = {"action": "false" if d["action"] == "false_positive" else d["action"],
                         "value": d.get("value"), "note": d.get("note"), "at": d.get("at"),
                         "control": bool(d.get("control")), "issue_types": d.get("issue_types") or []}
    return out


def decision_lint(ctx: Context, source: str | None, original: str | None, value: str,
                  proper: set[str] | None = None) -> list[str]:
    """What a decided fix breaks: a later glossary decision, a typo a rule can see."""
    out = glossary_conflicts(ctx, source, value)
    if source and follow_case(source, value, proper if proper is not None else set()):
        out.append("регистр не как в русском исходнике")
    if "  " in value and "  " not in (original or ""):
        out.append("двойной пробел")
    for edge, name in ((lambda t: t[:len(t) - len(t.lstrip())], "в начале"), (lambda t: t[len(t.rstrip()):], "в конце")):
        # A fragment's leading or trailing line break is layout: the code glues the next piece to it.
        if source and original is not None and edge(value) != edge(source) and edge(value) != edge(original):
            out.append(f"{name} строки пропал или появился перенос либо пробел, которого нет в исходнике")
    if source and sorted(_PLACEHOLDER.findall(value)) != sorted(_PLACEHOLDER.findall(source)):
        out.append("плейсхолдеры не совпадают с исходником")
    out += particle_mismatches(value)
    return out


# Glossary rows the native speaker decided: «Решение носителя …» in the comment.
_DECIDED = "Решение носителя"
_PLACEHOLDER = re.compile(r"\{[A-Za-z_]\w*\}")


def _flat(text: str) -> str:
    return " ".join(text.split())


def mechanical_kind(ctx: Context, source: str | None, before: str | None, after: str | None,
                    tails: set[str] | None = None, proper: set[str] | None = None) -> str | None:
    """A fix a rule can vouch for, so the native speaker's time goes to meaning instead.

    Lost placeholder braces, Latin or cp1251 letters inside a Kazakh word, Russian letters where
    the file itself spells the word with Kazakh ones, a filler tail repeated across short labels,
    and a one-word swap that applies a term the native speaker decided in the glossary.
    """
    if not source or before is None or not after or before == after:
        return None
    if follow_case(source, before, proper if proper is not None else set()) == after:
        return "регистр как в русском"
    ph = lambda t: sorted(_PLACEHOLDER.findall(t))
    if ph(after) == ph(source) != ph(before):
        unbraced = lambda t: _flat(t.replace("{", "").replace("}", ""))
        if unbraced(after) == unbraced(before) or _flat(_PLACEHOLDER.sub("", after)) == _flat(_PLACEHOLDER.sub("", before)):
            return "скобки плейсхолдера"
    if ph(after) != ph(before):
        return None
    if tails is not None and before.startswith(after.rstrip()):
        removed = " ".join(before[len(after.rstrip()):].lower().split())
        if len(removed.split()) >= 3 and removed in tails:
            return "приписка в конце"
    a, b = _TOKEN.findall(before), _TOKEN.findall(after)
    if len(a) != len(b):
        return None
    diff = [(x, y) for x, y in zip(a, b) if x != y]
    if not diff:
        return None
    vocab = ctx.translated_vocab
    if all(len(x) == len(y) for x, y in diff):
        pairs = [(c, d) for x, y in diff for c, d in zip(x, y) if c != d]
        if all(lang.LATIN_TO_CYR.get(c) == d or lang.CP1251_TO_KK.get(c) == d for c, d in pairs):
            return "латиница или cp1251 в слове"
        if all(d in _RU_FOR_KK.get(c.lower(), "") or d.lower() in _RU_FOR_KK.get(c.lower(), "") for c, d in pairs):
            if all(vocab.get(_EDGE.sub("", y.lower()), 0) >= 2 and vocab.get(_EDGE.sub("", y.lower()), 0) > vocab.get(_EDGE.sub("", x.lower()), 0)
                   for x, y in diff):
                return "русская буква вместо казахской"
    if len(diff) != 1:
        return None
    x, y = diff[0]
    core_x, core_y = _EDGE.sub("", x), _EDGE.sub("", y)
    if x.replace(core_x, "", 1) != y.replace(core_y, "", 1) or not core_x or not core_y:
        return None  # punctuation around the word changed too
    if core_x.isupper() != core_y.isupper() or core_x[:1].isupper() != core_y[:1].isupper():
        return None  # so did the case
    src_words = lang.words(icu.strip_placeholders(source))
    for e in ctx.glossary:
        if _DECIDED not in e.comment or not e.in_source(src_words):
            continue
        decided = [glossary.kk_stem(w) for w in lang.words(e.kk[0])]
        if (len(decided) == 1 and glossary.contains_stems([core_y.lower()], decided, voicing=True)
                and not glossary.contains_stems([core_x.lower()], decided, voicing=True)
                and vocab.get(core_y.lower(), 0) >= 1):
            return f"термин по решению носителя: «{e.ru}» → «{e.kk[0]}»"
    return None


def decided_swap(ctx: Context, source: str | None, before: str | None, after: str | None) -> bool:
    """The fix only swaps words for the terms the native speaker decided in the glossary."""
    if not source or not before or not after or before == after:
        return False
    a, b = _TOKEN.findall(before), _TOKEN.findall(after)
    if len(a) != len(b):
        return False
    src_words = lang.words(icu.strip_placeholders(source))
    decided = [[glossary.kk_stem(w) for w in lang.words(e.kk[0])] for e in ctx.glossary
               if _DECIDED in e.comment and e.in_source(src_words)]
    for x, y in zip(a, b):
        if x == y:
            continue
        cx, cy = _EDGE.sub("", x), _EDGE.sub("", y)
        if x.replace(cx, "", 1) != y.replace(cy, "", 1) or cx.isupper() != cy.isupper():
            return False
        if not any(len(st) == 1 and glossary.contains_stems([cy.lower()], st, voicing=True) for st in decided):
            return False
    return True


def sure_reason(ctx: Context, it: dict) -> str | None:
    """Why a fix is all but certain, judged by what the native speaker accepted so far: mechanical
    fixes (98% accepted as is), three or more passes plus the second model agreeing on a single fix
    (94% as is, the rest reworded, none turned down), a swap to a term the native speaker decided."""
    if it.get("control") or not it["suggestions"] or it.get("lint") or it["kk"] is None:
        return None
    if it.get("auto"):
        return "механика: " + it["auto"]["reason"]
    if decided_swap(ctx, it["ru"], it["kk"], it["suggestions"][0]):
        return "термин по вашему решению"
    votes = it.get("votes") or 0
    if (3 <= votes < 9 and it.get("agreement") == "agree" and len(set(it["suggestions"])) == 1
            and not it.get("fragment")):
        return f"отметили {votes} из {it.get('readers') or votes} проходов, вторая модель согласна"
    return None


def control_sample(ctx: Context, findings: list[dict], size: int, seed: int = 42,
                   exclude: set[str] | frozenset[str] = frozenset()) -> list[str]:
    """Random keys nobody flagged: what the reviewer finds there estimates what the check misses."""
    flagged = {f["key"] for f in findings} | set(exclude)
    pool = sorted(k for k, _, t in ctx.pairs if k not in flagged and len(t.raw.strip()) > 1)
    return random.Random(seed).sample(pool, min(size, len(pool)))


def _bare(ctx: Context, key: str, types: list[str], findings: list[dict], priority: int) -> dict:
    t = ctx.tgt.get(key)
    en = ctx.ref("en")
    return {"key": key, "section": ctx.source.sections.get(key, ""), "ru": ctx.src[key].raw,
            "en": en.messages.get(key) if en else None, "kk": t.raw if t is not None else None,
            "severity": "medium", "types": types, "findings": findings, "suggestions": [],
            "crosscheck": None, "priority": priority, "votes": None, "readers": None, "agreement": None,
            "exact": False, "fragment": False, "context": [], "lint": []}


def build_items(ctx: Context, findings: list[dict], crosscheck: dict[str, dict] | None = None,
                control: list[str] | None = None, auto: bool = False,
                decided: dict[str, dict] | None = None, recheck: dict[str, dict] | None = None) -> list[dict]:
    """Cards for the review page.

    With `auto`, mechanical fixes are listed for the reviewer to confirm in one pass, so the cards
    keep only what needs a native speaker. `decided` are the reviewer's decisions so far: their keys
    stay on the page even when a finding left the report, a string identical to a decided one gets
    the same fix, and a decided fix that a rule or a later glossary decision objects to is marked
    for a second look, as are the keys in `recheck` ({key: {"reason", "proposal"}}).
    """
    decided = decided or {}
    recheck = recheck or {}
    control = list(dict.fromkeys([k for k, d in decided.items() if d["control"]] + list(control or [])))
    crosscheck = crosscheck or {}
    tails = padding_tails(ctx) if auto else None
    proper = proper_words(t.raw for t in ctx.tgt.values())
    sections = ctx.source.sections
    en = ctx.ref("en")
    keys = list(ctx.source.messages)
    order = {k: n for n, k in enumerate(keys)}
    by_key: dict[str, list[dict]] = {}
    for f in findings:
        by_key.setdefault(f["key"], []).append(f)

    items = []
    for key, fs in by_key.items():
        types = {f["issue_type"] for f in fs}
        severity = min((f["severity"] for f in fs), key=["high", "medium", "low"].index)
        suggestions = []
        mechanical_only = types <= _MECHANICAL | {"length_overflow", "glossary_violation"}

        def rank(f: dict) -> int:
            ev = f["evidence"]
            if "глоссарий]" in ev:
                return 0  # the last pass: the earlier fix with glossary terms applied on top
            if "[внешняя проверка" in ev:
                return 1
            return -1 if mechanical_only else 2  # a rule fix covers one problem, a reviewer's covers all

        for f in sorted(fs, key=rank):
            s = f.get("suggestion")
            if s is not None and s not in suggestions:
                suggestions.append(s)
        cc = crosscheck.get(key)
        if cc and cc.get("alternative") and cc["alternative"] not in suggestions:
            suggestions.append(cc["alternative"])
        if key in ctx.src:
            # Whoever proposed the fix, its case follows the Russian source.
            suggestions = list(dict.fromkeys(follow_case(ctx.src[key].raw, x, proper) or x for x in suggestions))
            # A fix that undoes a term the native speaker decided never comes first.
            suggestions.sort(key=lambda x: bool(glossary_conflicts(ctx, ctx.src[key].raw, x)))
        disagreement = bool(cc and cc.get("verdict") == "disagree")
        exact = bool(types <= _MECHANICAL | {"length_overflow"} and suggestions
                     and all("[" not in f["evidence"] for f in fs))
        votes, readers = _votes(fs)
        target = ctx.tgt.get(key)
        source = ctx.src[key].raw if key in ctx.src else None
        fragment = is_fragment(key, source)
        items.append({
            "key": key,
            "section": sections.get(key, ""),
            "ru": ctx.src[key].raw if key in ctx.src else None,
            "en": en.messages.get(key) if en else None,
            "kk": target.raw if target is not None else None,
            "severity": severity,
            "types": sorted(types),
            "findings": [{"type": f["issue_type"], "evidence": f["evidence"], "confidence": f["confidence"]} for f in fs],
            "suggestions": suggestions,
            "crosscheck": cc,
            "priority": 8 if fragment and not exact else _priority(exact, votes, disagreement),
            "votes": votes,
            "readers": readers,
            "agreement": cc.get("verdict") if cc else None,
            "exact": exact,
            "fragment": fragment,
            "context": _neighbours(ctx, key, keys) if fragment and key in ctx.src else [],
            "lint": glossary_conflicts(ctx, source, suggestions[0]) if suggestions else [],
        })
        if auto and suggestions and not items[-1]["lint"]:
            kind = mechanical_kind(ctx, source, items[-1]["kk"], suggestions[0], tails, proper)
            if kind:
                items[-1]["auto"] = {"value": suggestions[0], "reason": kind}
    items = [it for it in items if it["key"] not in control]  # a control stays blind, and decided ones stay controls
    present = {it["key"] for it in items} | set(control)
    for key, d in decided.items():
        if key not in present and key in ctx.src:
            # The finding left the report (a later glossary decision, say); the decision stays on the page.
            items.append(_bare(ctx, key, d["issue_types"] or ["inconsistent_term"],
                               [{"type": "inconsistent_term", "evidence": "после обновления глоссария правило "
                                 "эту строку больше не отмечает; ваше решение сохранено", "confidence": 0.5}], 7))
    # A string identical to one the reviewer fixed gets the same fix instead of a new judgement.
    fixed: dict[tuple[str, str], tuple[str, str]] = {}
    for key, d in decided.items():
        if d["action"] in ("accept", "edit") and d.get("value") and key in ctx.src and key in ctx.tgt:
            fixed.setdefault((ctx.src[key].raw, ctx.tgt[key].raw), (key, d["value"]))
    by_item = {it["key"]: it for it in items}
    for key, s, t in ctx.pairs:
        hit = fixed.get((s.raw, t.raw))
        if key in decided or key in control or not hit:
            continue
        twin, value = hit
        it = by_item.get(key)
        if it is None:
            it = _bare(ctx, key, ["inconsistent_term"], [], 0)
            items.append(it)
        it["findings"].insert(0, {"type": "inconsistent_term", "confidence": 0.9,
                                  "evidence": f"та же строка, что {twin}: там вы исправили на «{value}»"})
        own = it["suggestions"]
        it["suggestions"] = [value] + [x for x in own if x != value]
        it["same_as"], it["priority"] = twin, 0
        it["lint"] = glossary_conflicts(ctx, s.raw, value)
        it.pop("auto", None)
        # Another fix proposed for this very key means the context may differ: a card, not a list line.
        if auto and not it["lint"] and (not own or own[0] == value):
            it["auto"] = {"value": value, "reason": f"как в {twin}"}
    for key in control:
        items.append({
            "key": key, "section": sections.get(key, ""), "ru": ctx.src[key].raw,
            "en": en.messages.get(key) if en else None, "kk": ctx.tgt[key].raw,
            "severity": "low", "types": ["control"], "findings": [], "suggestions": [],
            "crosscheck": None, "priority": 9, "agreement": None, "exact": False, "control": True,
        })
    for it in items:
        # A question of ours (`recheck`) may ask about a string nobody decided yet, too.
        d = decided.get(it["key"]) or {}
        if not d and it["key"] not in recheck:
            continue
        reasons = []
        if d.get("action") in ("accept", "edit") and d.get("value"):
            reasons = decision_lint(ctx, it["ru"], it["kk"], d["value"], proper)
            cased = follow_case(it["ru"], d["value"], proper) if it["ru"] else None
            if cased:
                it["proposal"] = cased
        manual = recheck.get(it["key"])
        if manual and manual.get("since") and (d.get("at") or "") > manual["since"]:
            manual = None  # answered after the question was asked
        if manual:
            reasons.append(manual["reason"])
            if manual.get("proposal") is not None:
                it["proposal"] = (follow_case(it["ru"], manual["proposal"], proper) if it["ru"] else None) or manual["proposal"]
        if reasons:
            it["recheck"] = reasons
    # The same fix in many strings is decided once, from one table, instead of card by card.
    members: dict[str, list[dict]] = {}
    for it in items:
        if not it.get("control") and it["suggestions"] and it["kk"] is not None:
            sig = fix_signature(it["kk"], it["suggestions"][0])
            if sig:
                members.setdefault(sig, []).append(it)
    for sig, group in members.items():
        if len(group) >= _GROUP_MIN:
            label = _group_label(sig, group)
            for it in group:
                it["group"], it["group_label"] = sig, label
    for it in items:
        reason = sure_reason(ctx, it)
        if reason:
            it["sure"] = reason
    items.sort(key=lambda i: (i["priority"], order.get(i["key"], 1 << 30)))
    return items


def write_html(items: list[dict], path: str | Path, title: str, storage_id: str) -> None:
    data = json.dumps(items, ensure_ascii=False).replace("</", "<\\/")
    html = (_TEMPLATE.replace("__TITLE__", title)
            .replace("__STORAGE__", json.dumps(storage_id))
            .replace("__BUILT__", json.dumps(datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")))
            .replace("__DATA__", data))
    Path(path).write_text(html, encoding="utf-8")


_TEMPLATE = r"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__</title>
<style>
:root{--bg:#f7f6f2;--fg:#1d1d1b;--muted:#6b6a65;--line:#e2dfd5;--card:#fff;--accent:#0f6e56;--accent-fg:#fff;--high:#b42318;--medium:#b54708;--low:#4b5563;--add:#d8f3e3;--del:#fde2df;--warn:#b54708;--ok:#0f6e56}
@media (prefers-color-scheme:dark){:root{--bg:#141412;--fg:#ecebe6;--muted:#a3a29b;--line:#2f2e2a;--card:#1d1c1a;--accent:#3ccb9f;--accent-fg:#06281e;--high:#f97066;--medium:#fdb022;--low:#9ca3af;--add:#123d2b;--del:#4a1d1a;--warn:#fdb022;--ok:#3ccb9f}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}
header{position:sticky;top:0;z-index:2;background:var(--bg);border-bottom:1px solid var(--line);padding:10px 16px}
.bar{max-width:980px;margin:0 auto;display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.bar h1{font-size:17px;margin:0 12px 0 0}.grow{flex:1}
.progress{height:6px;background:var(--line);border-radius:3px;overflow:hidden;max-width:980px;margin:8px auto 0}.progress i{display:block;height:100%;background:var(--accent)}
button,select,input[type=text]{font:inherit;font-size:14px;border:1px solid var(--line);background:var(--card);color:var(--fg);border-radius:8px;padding:6px 10px}
button{cursor:pointer}button.primary{background:var(--accent);color:var(--accent-fg);border-color:var(--accent);font-weight:600}
button:disabled{opacity:.4;cursor:default}kbd{font:12px ui-monospace,Menlo,monospace;border:1px solid var(--line);border-bottom-width:2px;border-radius:4px;padding:0 4px;color:var(--muted)}
main{max-width:980px;margin:0 auto;padding:16px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:18px 20px}
.meta{display:flex;flex-wrap:wrap;gap:8px;align-items:baseline;color:var(--muted);font-size:13px}
.sev{font-weight:700;text-transform:uppercase;font-size:12px}.sev.high{color:var(--high)}.sev.medium{color:var(--medium)}.sev.low{color:var(--low)}
.chip{border:1px solid var(--line);border-radius:999px;padding:1px 8px;font-size:12px}.key{font:13px ui-monospace,Menlo,monospace;color:var(--fg)}
.row{display:grid;grid-template-columns:120px 1fr;gap:4px 14px;margin-top:12px}.row dt{color:var(--muted);font-size:13px;padding-top:3px}.row dd{margin:0;white-space:pre-wrap;overflow-wrap:anywhere}
.src{font-size:18px}.diff ins{background:var(--add);text-decoration:none;border-radius:3px}.diff del{background:var(--del);border-radius:3px}
.why{margin:12px 0 0;padding:10px 12px;border-radius:10px;background:var(--bg);font-size:14px}.why div+div{margin-top:4px}
textarea{width:100%;min-height:76px;font:18px/1.45 inherit;font-family:inherit;padding:10px 12px;border:2px solid var(--line);border-radius:10px;background:var(--card);color:var(--fg);resize:vertical}
textarea:focus{outline:none;border-color:var(--accent)}
.checks{display:flex;flex-wrap:wrap;gap:10px;font-size:13px;margin-top:6px}.checks .bad{color:var(--warn)}.checks .good{color:var(--ok)}
.alts{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}.alts button{font-size:13px;white-space:pre-wrap;text-align:left}
.actions{display:flex;flex-wrap:wrap;gap:8px;margin-top:14px}.done{font-size:13px;color:var(--muted);margin-top:10px}
input.note{width:100%;margin-top:8px}
table{width:100%;border-collapse:collapse;font-size:14px;background:var(--card);border-radius:12px;overflow:hidden;table-layout:fixed}
td,th{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left;vertical-align:top;overflow-wrap:anywhere}
th:nth-child(1){width:26%}th:nth-child(4){width:16%}tr.pick{cursor:pointer}tr.pick:hover{background:var(--bg)}
.st-accept,.st-edit{color:var(--ok)}.st-reject,.st-false{color:var(--high)}.st-skip{color:var(--muted)}
.hide{display:none}.quick{margin-top:4px;white-space:nowrap}.quick button{padding:2px 10px}
.warn{color:var(--warn)}.muted{color:var(--muted);font-size:13px}.hint{color:var(--muted);font-size:14px;margin:0 0 12px}
details.group{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:12px 14px;margin-bottom:10px}
details.group summary{cursor:pointer}details.group table{margin-top:10px}
table.gt th:nth-child(1),table.gt td:nth-child(1){width:34px}table.gt th:nth-child(3){width:22%}table.gt .key{font-size:12px;color:var(--muted)}.ctx .self{font-weight:600}
@media (max-width:640px){.row{grid-template-columns:1fr}.row dt{padding-top:8px}}
</style></head><body>
<header><div class="bar"><h1>Проверка правок</h1>
<span id="count"></span><span class="grow"></span>
<select id="filter"><option value="recheck">Проверить утром</option><option value="sure">Почти наверняка верно</option><option value="groups">Группы одинаковых правок</option><option value="auto">Механика: подтвердить списком</option><option value="pending">Не проверенные</option><option value="all">Все</option><option value="exact">Точные правки правил</option><option value="agree">Модели согласны</option><option value="disagree">Модели расходятся</option><option value="control">Контрольная выборка</option><option value="done">Проверенные</option></select>
<button id="toggle">Список</button>
<input type="text" id="reviewer" placeholder="Ваше имя" size="12">
<button id="export" class="primary">Скачать decisions.json</button><span id="saved" style="font-size:13px;color:var(--muted)"></span>
<label><input type="file" id="import" accept=".json" class="hide"><span role="button" tabindex="0" style="cursor:pointer;font-size:14px;text-decoration:underline">Загрузить</span></label>
</div><div class="progress"><i id="bar"></i></div></header>
<main><section id="groupview" class="hide"></section><section id="cardview"></section><section id="listview" class="hide"></section></main>
<script>
const ITEMS = __DATA__;
const STORE = "locqa-review:" + __STORAGE__;
const BUILT = __BUILT__;  // a decision made after the page was built answers its recheck
let decisions = {};
try { decisions = JSON.parse(localStorage.getItem(STORE) || "{}"); } catch (e) {}
try { document.getElementById("reviewer").value = localStorage.getItem("locqa-reviewer") || ""; } catch (e) {}
let pos = 0;
const $ = s => document.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const TYPE = {control:"контрольная выборка",untranslated:"нет перевода",same_as_source:"как в исходнике",placeholder_mismatch:"плейсхолдеры",plural_mismatch:"плюралы",glossary_violation:"глоссарий",length_overflow:"длина",machine_translation_suspect:"смысл / машинный перевод",inconsistent_term:"разнобой терминов",suffix_harmony:"аффикс после плейсхолдера",orthography:"орфография",wrong_language:"чужой язык",case_mismatch:"регистр"};
const ACT = {ok:"ошибок нет",error:"есть ошибка",accept:"ок",edit:"ок, со своей правкой",reject:"не ок, оставлено как было",false:"ошибки нет",skip:"пропущено"};
let SERVER = false, pending = null, LIST = false;
const OPEN = new Set();
const isDone = key => !!(decisions[key] && decisions[key].action !== "skip");
const actLabel = d => d.auto ? "принято автоматически" : ACT[d.action];
const needsRecheck = it => !!(it.recheck && (!decisions[it.key] || (decisions[it.key].ts || "") < BUILT));
const mechPending = it => !!(it.auto && (!isDone(it.key) || (decisions[it.key] && decisions[it.key].auto)));
function buildExport(){
  const reviewer = $("#reviewer").value.trim();
  return {reviewer, exported_at: new Date().toISOString(), decisions: ITEMS.filter(it => decisions[it.key]).map(it => {
    const d = decisions[it.key];
    return {key: it.key, action: d.action === "false" ? "false_positive" : d.action, value: d.value, original: it.kk,
            issue_types: it.control ? ["missed_in_control_sample"] : it.types, control: !!it.control,
            reviewed_by_human: d.action !== "skip" && !d.auto, reviewer: d.auto ? "locqa" : reviewer || null, note: d.note || null, at: d.ts}; })};
}
function save(){
  try { localStorage.setItem(STORE, JSON.stringify(decisions)); } catch (e) {}
  if (!SERVER) return;
  clearTimeout(pending);
  pending = setTimeout(() => fetch("/state", {method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({state: {reviewer: $("#reviewer").value.trim(), decisions}, export: buildExport()})})
    .then(r => { $("#saved").textContent = r.ok ? "сохранено на диск" : "не сохранено!"; })
    .catch(() => { $("#saved").textContent = "сервер недоступен, решения только в браузере"; }), 300);
}
async function loadServer(){
  try {
    const r = await fetch("/state", {cache: "no-store"});
    if (!r.ok) return;
    const st = await r.json();
    SERVER = true;
    for (const [k, d] of Object.entries(st.decisions || {})) {
      const mine = decisions[k];
      if (!mine || (d.ts || "") >= (mine.ts || "")) decisions[k] = d;
    }
    if (st.reviewer && !$("#reviewer").value) $("#reviewer").value = st.reviewer;
    $("#saved").textContent = "решения сохраняются на диск";
    save(); render();
  } catch (e) { render(); /* opened as a file: browser storage only */ }
}
function visible(){
  const f = $("#filter").value;
  return ITEMS.map((it, i) => i).filter(i => {
    const it = ITEMS[i], done = isDone(it.key);
    if (f === "all") return true;
    if (f === "done") return done;
    if (f === "control") return it.control;
    if (f === "recheck") return needsRecheck(it);
    if (f === "auto") return mechPending(it);
    if (f === "sure") return !!it.sure && !isDone(it.key);
    if (it.group) return false;  // decided from the group table
    if (f === "pending") return !done;
    if (f === "exact") return it.exact;
    if (f === "agree") return it.agreement === "agree" && !done;
    if (f === "disagree") return it.agreement && it.agreement !== "agree" && !done;
    return true; });
}
function placeholders(s){ return (String(s ?? "").match(/\{[A-Za-z_]\w*\}/g) || []).sort().join(" "); }
function tags(s){ return (String(s ?? "").match(/<\/?[a-z]+>/g) || []).sort().join(" "); }
function words(s){ return String(s ?? "").split(/(\s+)/); }
function diff(a, b){
  const x = words(a), y = words(b), n = x.length, m = y.length;
  const L = Array.from({length: n + 1}, () => new Int16Array(m + 1));
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) L[i][j] = x[i] === y[j] ? L[i+1][j+1] + 1 : Math.max(L[i+1][j], L[i][j+1]);
  let i = 0, j = 0, out = "";
  while (i < n && j < m) {
    if (x[i] === y[j]) { out += esc(x[i]); i++; j++; }
    else if (L[i+1][j] >= L[i][j+1]) { out += "<del>" + esc(x[i]) + "</del>"; i++; }
    else { out += "<ins>" + esc(y[j]) + "</ins>"; j++; }
  }
  while (i < n) out += "<del>" + esc(x[i++]) + "</del>";
  while (j < m) out += "<ins>" + esc(y[j++]) + "</ins>";
  return out;
}
function liveChecks(it, value){
  const out = [];
  const okPh = placeholders(value) === placeholders(it.ru);
  out.push(`<span class="${okPh ? "good" : "bad"}">${okPh ? "✓" : "✗"} плейсхолдеры</span>`);
  if (tags(it.ru)) { const ok = tags(value) === tags(it.ru); out.push(`<span class="${ok ? "good" : "bad"}">${ok ? "✓" : "✗"} теги</span>`); }
  const ls = String(it.ru ?? "").length, lt = value.length;
  const long = ls <= 30 && lt > Math.max(ls * 1.5, ls + 6);
  out.push(`<span class="${long ? "bad" : "good"}">${lt} симв. / в исходнике ${ls}</span>`);
  if (/[A-Za-z]/.test(value) && /[А-Яа-яӘәҒғҚқҢңӨөҰұҮүҺһІі]/.test(value) && /[А-Яа-я][A-Za-z]|[A-Za-z][А-Яа-я]/.test(value)) out.push('<span class="bad">латиница внутри слова</span>');
  if (/[ќґѕєјўї]/i.test(value)) out.push('<span class="bad">символы cp1251</span>');
  return out.join("");
}
function render(){
  const done = ITEMS.filter(it => isDone(it.key)).length, auto = ITEMS.filter(it => decisions[it.key] && decisions[it.key].auto).length;
  $("#count").textContent = `${done} из ${ITEMS.length} решено` + (auto ? `, из них ${auto} автоматически` : "");
  [["recheck", "Проверить утром", ITEMS.filter(needsRecheck).length], ["sure", "Почти наверняка верно", ITEMS.filter(it => it.sure && !isDone(it.key)).length],
   ["auto", "Механика: подтвердить списком", ITEMS.filter(mechPending).length]]
    .forEach(([v, label, n]) => { $(`#filter option[value=${v}]`).textContent = `${label} (${n})`; });
  $("#bar").style.width = (100 * done / Math.max(ITEMS.length, 1)) + "%";
  const groups = $("#filter").value === "groups";
  $("#groupview").classList.toggle("hide", !groups);
  $("#cardview").classList.toggle("hide", groups || LIST);
  $("#listview").classList.toggle("hide", groups || !LIST);
  $("#toggle").disabled = groups;
  if (groups) return renderGroups();
  const vis = visible();
  if (LIST) renderList(vis); else renderCard(vis);
}
function groupList(){
  const by = new Map();
  ITEMS.forEach((it, i) => { if (it.group) { if (!by.has(it.group)) by.set(it.group, []); by.get(it.group).push(i); } });
  return [...by.entries()].map(([sig, idx]) => ({sig, idx, label: ITEMS[idx[0]].group_label, left: idx.filter(i => !isDone(ITEMS[i].key)).length}))
    .sort((a, b) => (b.left > 0) - (a.left > 0) || b.idx.length - a.idx.length);
}
function renderGroups(){
  const gs = groupList(), box = $("#groupview");
  if (!gs.length) { box.innerHTML = '<div class="card">Одинаковых правок не нашлось.</div>'; return; }
  if (!OPEN.size) { const first = gs.find(g => g.left); if (first) OPEN.add(first.sig); }
  const left = gs.reduce((n, g) => n + g.left, 0);
  box.innerHTML = `<p class="hint">Одна и та же правка в разных строках. Просмотрите таблицу, снимите галочки с исключений и решите группу разом: каждая строка попадёт в decisions.json как проверенная вами, с пометкой «группой». Осталось ${left} строк в ${gs.filter(g => g.left).length} группах; остальное в «Не проверенных».</p>` +
    gs.map((g, n) => `<details class="group" data-sig="${esc(g.sig)}" ${OPEN.has(g.sig) ? "open" : ""}><summary><b>${esc(g.label)}</b> <span class="muted">${g.idx.length} строк${g.left ? `, осталось ${g.left}` : ", всё решено"}</span></summary>
      <table class="gt"><tr><th></th><th>Было → станет</th><th>Решение</th></tr>
      ${g.idx.map(i => { const it = ITEMS[i], d = decisions[it.key], lint = (it.lint || []).length;
        return `<tr><td>${isDone(it.key) ? "" : `<input type="checkbox" data-i="${i}" ${lint ? "" : "checked"}>`}</td>
          <td><div class="diff">${diff(it.kk, (d && d.value) ?? it.suggestions[0])}</div><a href="#" class="key" data-open="${i}">${esc(it.key)}</a>${lint ? `<div class="warn">⚠ ${esc(it.lint.join("; "))}</div>` : ""}</td>
          <td class="st-${d ? d.action : ""}">${d ? esc(actLabel(d)) : ""}</td></tr>`; }).join("")}</table>
      ${g.left ? `<div class="actions"><button class="primary" data-act="accept" data-n="${n}">Принять отмеченные</button><button data-act="false" data-n="${n}">Не ошибка: отмеченные</button><button data-act="none" data-n="${n}">Снять все галочки</button></div>` : ""}
    </details>`).join("");
  box.querySelectorAll("details").forEach(el => el.addEventListener("toggle", () => { el.open ? OPEN.add(el.dataset.sig) : OPEN.delete(el.dataset.sig); }));
  box.querySelectorAll("[data-open]").forEach(a => a.onclick = e => { e.preventDefault(); pos = +a.dataset.open; $("#filter").value = "all"; LIST = false; render(); window.scrollTo(0, 0); });
  box.querySelectorAll("[data-act]").forEach(b => b.onclick = () => {
    const g = gs[+b.dataset.n], el = b.closest("details");
    const marked = [...el.querySelectorAll("input[type=checkbox]:checked")].map(c => +c.dataset.i);
    if (b.dataset.act === "none") { el.querySelectorAll("input[type=checkbox]").forEach(c => c.checked = false); return; }
    if (!marked.length) return;
    const accept = b.dataset.act === "accept";
    if (!confirm(`${accept ? "Принять" : "Отметить как «не ошибка»"} ${marked.length} строк?`)) return;
    const ts = new Date().toISOString();
    marked.forEach(i => { const it = ITEMS[i]; decisions[it.key] = {action: accept ? "accept" : "false", value: accept ? it.suggestions[0] : null, note: "группой: " + g.label, ts}; });
    save(); render(); });
}
function renderCard(vis){
  const box = $("#cardview");
  if (!vis.length) { box.innerHTML = '<div class="card">В этом фильтре ничего не осталось. Скачайте decisions.json.</div>'; return; }
  if (!vis.includes(pos)) pos = vis[0];
  const it = ITEMS[pos], d = decisions[it.key] || {};
  const value = d.value ?? (it.suggestions[0] ?? it.kk ?? "");
  const cc = it.crosscheck;
  box.innerHTML = `<article class="card">
    <div class="meta"><span>${vis.indexOf(pos) + 1} / ${vis.length}</span><span class="sev ${it.severity}">${it.severity}</span>
      ${it.types.map(t => `<span class="chip">${esc(TYPE[t] || t)}</span>`).join("")}
      <span class="key">${esc(it.key)}</span>${it.section ? `<span>экран: ${esc(it.section)}</span>` : ""}
      ${it.control ? "" : `<span class="chip">${it.votes >= 9 ? "нашли правила" : `отметили ${it.votes} из ${it.readers || 4} проходов`}</span>`}
      ${it.group ? `<span class="chip">группа: ${esc(it.group_label)}</span>` : ""}${it.fragment ? '<span class="chip">кусок фразы</span>' : ""}
      ${it.same_as ? `<span class="chip">как в ${esc(it.same_as)}</span>` : ""}${it.auto && !isDone(it.key) ? `<span class="chip">механика: ${esc(it.auto.reason)}</span>` : ""}</div>
    <dl class="row">
      <dt>Русский</dt><dd class="src">${esc(it.ru)}</dd>
      ${it.en ? `<dt>English</dt><dd>${esc(it.en)}</dd>` : ""}
      <dt>Сейчас</dt><dd class="src">${it.kk === null ? "<i>перевода нет</i>" : esc(it.kk)}</dd>
      <dt>Изменения</dt><dd class="src diff" id="diff"></dd>
    </dl>
    ${it.control ? `<div class="why">Случайная строка, где проверка ничего не нашла. Если ошибки нет, нажмите «Ошибок нет». Если есть, исправьте строку в поле и сохраните (<kbd>Ctrl</kbd>+<kbd>Enter</kbd>) или нажмите «Есть ошибка».</div>` : ""}
    <div class="why${it.control ? " hide" : ""}">${it.findings.map(f => `<div><b>${esc(TYPE[f.type] || f.type)}</b> · ${esc(f.evidence)}</div>`).join("")}
      ${cc ? `<div><b>Вторая модель</b> · ${cc.verdict === "agree" ? "согласна" : cc.verdict === "disagree" ? "не согласна" : "не уверена"}${cc.comment ? ": " + esc(cc.comment) : ""}</div>` : ""}</div>
    ${needsRecheck(it) ? `<div class="why warn"><b>Проверьте ещё раз.</b>${it.recheck.map(r => `<div>⚠ ${esc(r)}</div>`).join("")}
      ${it.proposal != null ? `<div style="margin-top:6px">Предлагаю: <b>${esc(it.proposal)}</b> <button id="propose">Подставить в поле</button></div>` : ""}</div>` : ""}
    ${(it.lint || []).length ? `<div class="why warn">⚠ Правка противоречит глоссарию: ${esc(it.lint.join("; "))}</div>` : ""}
    ${(it.context || []).length ? `<div class="why ctx"><b>Кусок фразы.</b> Продолжение подставляет код: число, таймер или другой ключ. Рядом в файле:${it.context.map(c => `<div class="${c.self ? "self" : ""}"><span class="key">${esc(c.key)}</span> · ${esc(c.ru)} → ${c.kk === null ? "<i>нет</i>" : esc(c.kk)}</div>`).join("")}</div>` : ""}
    <div style="margin-top:14px"><textarea id="value" spellcheck="false">${esc(value)}</textarea>
      <div class="checks" id="checks"></div>
      ${it.suggestions.length > 1 ? `<div class="alts">${it.suggestions.map((s, n) => `<button data-alt="${n}">${esc(s)}</button>`).join("")}</div>` : ""}
      <input type="text" class="note" id="note" placeholder="Комментарий: что не так (необязательно)" value="${esc(d.note || "")}"></div>
    <div class="actions">
      ${it.control ? `<button class="primary" id="ok">Ошибок нет <kbd>Enter</kbd></button>
      <button id="err">Есть ошибка <kbd>N</kbd></button>` : `<button class="primary" id="accept">Ок <kbd>Enter</kbd></button>
      <button id="keep">Не ок, оставить как было <kbd>N</kbd></button>
      <button id="false" title="Находка ложная: в строке ошибки нет">Ошибки нет <kbd>X</kbd></button>`}
      <button id="skip">Пропустить <kbd>→</kbd></button>
      <button id="back">Назад <kbd>←</kbd></button>
    </div>
    ${d.action ? `<div class="done">Решение: ${esc(actLabel(d))}${d.auto ? ` (${esc(d.note)}). Нажмите «Принять», чтобы отметить правку как проверенную вами.` : ""}</div>` : ""}
    <div class="done">В поле правки: <kbd>Ctrl</kbd>+<kbd>Enter</kbd> сохраняет, <kbd>Esc</kbd> выходит из поля.</div>
  </article>`;
  const ta = $("#value");
  const upd = () => { $("#checks").innerHTML = liveChecks(it, ta.value); $("#diff").innerHTML = it.kk === null ? esc(ta.value) : diff(it.kk, ta.value); };
  ta.addEventListener("input", upd); upd();
  box.querySelectorAll("[data-alt]").forEach(b => b.onclick = () => { ta.value = it.suggestions[+b.dataset.alt]; upd(); });
  if ($("#propose")) $("#propose").onclick = () => { ta.value = it.proposal; upd(); ta.focus(); };
  if (it.control) { $("#ok").onclick = () => decide("accept"); $("#err").onclick = () => decide("reject"); }
  else { $("#accept").onclick = () => decide("accept"); $("#keep").onclick = () => decide("reject"); $("#false").onclick = () => decide("false"); }
  $("#skip").onclick = () => decide("skip");
  $("#back").onclick = () => move(-1);
  ta.addEventListener("keydown", e => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); decide("accept"); }
    if (e.key === "Escape") ta.blur();
  });
}
function decide(action){
  const it = ITEMS[pos];
  const value = $("#value") ? $("#value").value : null;
  const proposed = it.suggestions[0] ?? null;
  let act = action;
  if (it.control) {
    // Control sample: unchanged means fine, an edit is a missed error with its fix.
    act = action === "skip" ? "skip" : (value !== null && value !== it.kk) ? "edit" : action === "accept" ? "ok" : "error";
  } else if (action === "accept") {
    if (value === null || value === it.kk) act = "reject";
    else if (value !== proposed) act = "edit";
  }
  decisions[it.key] = {action: act, value: (act === "accept" || act === "edit") ? value : null,
                       note: $("#note") ? $("#note").value : "", ts: new Date().toISOString()};
  save(); move(1);
}
function move(step){
  const vis = visible();
  const all = ITEMS.map((_, i) => i);
  const idx = all.indexOf(pos) + step;
  const next = step > 0 ? all.slice(idx).find(i => vis.includes(i)) : all.slice(0, Math.max(idx + 1, 0)).reverse().find(i => vis.includes(i));
  if (next !== undefined) pos = next;
  render(); window.scrollTo(0, 0);
}
function renderList(vis){
  const exactPending = vis.filter(i => ITEMS[i].exact && !(decisions[ITEMS[i].key] && decisions[ITEMS[i].key].action !== "skip"));
  const autoShown = $("#filter").value === "auto" ? vis : [];
  const proposed = $("#filter").value === "recheck" ? vis.filter(i => ITEMS[i].proposal != null) : [];
  const sureShown = $("#filter").value === "sure" ? vis : [];
  $("#listview").innerHTML = `${sureShown.length ? `<p><button class="primary" id="takeSure">Принять все показанные: ${sureShown.length}</button> <span style="color:var(--muted);font-size:13px">Правки, в которых инструмент почти уверен: механика, ваши решения по терминам и правки, где сошлись 3–4 прохода и вторая модель. Такие правки вы до сих пор принимали в 94–98% случаев. Пробегите глазами колонку «Правка»; сомнительную откройте и решите отдельно, она уйдёт из списка.</span></p>` : ""}${proposed.length ? `<p><button class="primary" id="takeProposals">Взять мои предложения: ${proposed.length}</button> <span style="color:var(--muted);font-size:13px">В колонке «Правка» — что изменится в вашем решении. Неверное откройте и решите отдельно.</span></p>` : ""}${autoShown.length ? `<p><button class="primary" id="confirmAuto">Я просмотрел эти правки: принять как проверенные мной (${autoShown.length})</button> <span style="color:var(--muted);font-size:13px">Механические правки: скобки плейсхолдеров, буквы, приписки, термины по вашим решениям и строки, такие же как уже решённые вами. Пока вы их не подтвердили, они никуда не записаны. Неверную откройте и решите отдельно, она уйдёт из списка.</span></p>` : ""}${$("#filter").value === "exact" ? `<p><button class="primary" id="bulk" ${exactPending.length ? "" : "disabled"}>Принять все показанные непроверенные (${exactPending.length})</button> <span style="color:var(--muted);font-size:13px">Точные правки правил: скобки плейсхолдеров, латиница и cp1251 в словах, приписки в конце. Просмотрите список перед нажатием.</span></p>` : ""}
    <table><tr><th>Ключ</th><th>Сейчас</th><th>Правка</th><th>Решение</th></tr>
    ${vis.map(i => { const it = ITEMS[i], d = decisions[it.key];
      const fix = proposed.length && it.proposal != null ? it.proposal : (d && d.value) ?? ((autoShown.length || sureShown.length) && it.auto ? it.auto.value : it.suggestions[0]) ?? it.kk;
      const base = proposed.length && d && d.value != null ? d.value : it.kk;
      return `<tr class="pick" data-i="${i}"><td class="key">${esc(it.key)}<br><span class="chip">${esc(sureShown.length ? it.sure : autoShown.length && it.auto ? it.auto.reason : proposed.length ? (it.recheck || []).join("; ") : (it.types.map(t => TYPE[t] || t)).join(", "))}</span></td><td>${esc(base)}</td><td class="diff">${base === null ? esc(fix) : diff(base, fix)}</td><td class="st-${d ? d.action : ""}">${d ? esc(actLabel(d)) : ""}${it.suggestions.length ? `<div class="quick"><button data-q="accept" data-i="${i}" title="Принять правку">✓</button> <button data-q="false" data-i="${i}" title="Не ошибка">✗</button></div>` : ""}</td></tr>`; }).join("")}</table>`;
  $("#listview").querySelectorAll("[data-q]").forEach(b => b.onclick = e => {
    e.stopPropagation();
    const it = ITEMS[+b.dataset.i], f = $("#filter").value, prev = decisions[it.key] || {};
    const value = f === "recheck" && it.proposal != null ? it.proposal : f === "auto" && it.auto ? it.auto.value : it.suggestions[0];
    decisions[it.key] = b.dataset.q === "accept"
      ? {action: value === it.suggestions[0] ? "accept" : "edit", value, note: prev.note || "", ts: new Date().toISOString()}
      : {action: "false", value: null, note: "", ts: new Date().toISOString()};
    save(); render(); });
  $("#listview").querySelectorAll("tr.pick").forEach(tr => tr.onclick = () => { pos = +tr.dataset.i; toggle(false); });
  const ts = $("#takeSure");
  if (ts) ts.onclick = () => {
    if (!confirm(`Принять ${sureShown.length} правок как проверенные вами?`)) return;
    const at = new Date().toISOString();
    sureShown.forEach(i => { const it = ITEMS[i], value = it.auto ? it.auto.value : it.suggestions[0];
      decisions[it.key] = {action: "accept", value, note: "принято списком: " + it.sure, ts: at}; });
    save(); render(); };
  const tp = $("#takeProposals");
  if (tp) tp.onclick = () => {
    if (!confirm(`Заменить ${proposed.length} решений на мои предложения?`)) return;
    const ts = new Date().toISOString();
    proposed.forEach(i => { const it = ITEMS[i], d = decisions[it.key] || {};
      decisions[it.key] = {action: it.proposal === it.kk ? "false" : it.proposal === it.suggestions[0] ? "accept" : "edit",
        value: it.proposal === it.kk ? null : it.proposal, note: [d.note, "предложение принято списком"].filter(Boolean).join("; "), ts}; });
    save(); render(); };
  const ca = $("#confirmAuto");
  if (ca) ca.onclick = () => {
    if (!confirm(`Отметить ${autoShown.length} правок как проверенные вами?`)) return;
    const ts = new Date().toISOString();
    autoShown.forEach(i => { const it = ITEMS[i]; decisions[it.key] = {action: "accept", value: it.auto.value, note: "просмотрено списком: " + it.auto.reason, ts}; });
    save(); render(); };
  const bulk = $("#bulk");
  if (bulk) bulk.onclick = () => {
    if (!confirm(`Принять ${exactPending.length} точных правок как проверенные вами?`)) return;
    exactPending.forEach(i => { const it = ITEMS[i]; decisions[it.key] = {action: "accept", value: it.suggestions[0], note: "пакетно, точная правка правила", ts: new Date().toISOString()}; });
    save(); render(); };
}
function toggle(list){ LIST = list; $("#toggle").textContent = list ? "Карточки" : "Список"; render(); }
$("#toggle").onclick = () => toggle(!LIST);
$("#filter").onchange = () => render();
$("#reviewer").onchange = e => { try { localStorage.setItem("locqa-reviewer", e.target.value); } catch (err) {} save(); };
$("#export").onclick = () => {
  if (!$("#reviewer").value.trim()) { alert("Впишите имя проверяющего: оно попадёт в отметку о проверке."); $("#reviewer").focus(); return; }
  const out = buildExport();
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([JSON.stringify(out, null, 2)], {type: "application/json"}));
  a.download = "decisions.json"; a.click();
};
$("#import").onchange = async e => {
  const f = e.target.files[0]; if (!f) return;
  try { const data = JSON.parse(await f.text());
    (data.decisions || []).forEach(d => { decisions[d.key] = {action: d.action === "false_positive" ? "false" : d.action, value: d.value, note: d.note || "", ts: d.at,
      auto: d.reviewed_by_human === false && d.action !== "skip"}; });
    if (data.reviewer) $("#reviewer").value = data.reviewer;
    save(); render(); } catch (err) { alert("Не удалось прочитать файл: " + err); }
};
document.addEventListener("keydown", e => {
  if (e.target.tagName === "TEXTAREA" || e.target.tagName === "INPUT" || $("#cardview").classList.contains("hide")) return;
  if (e.key === "Enter") { e.preventDefault(); decide("accept"); }
  else if (e.key === "n" || e.key === "т") decide("reject");
  else if ((e.key === "x" || e.key === "ч") && !ITEMS[pos].control) decide("false");
  else if (e.key === "ArrowRight") decide("skip");
  else if (e.key === "ArrowLeft") move(-1);
  else if (e.key === "e" || e.key === "у") { e.preventDefault(); $("#value").focus(); }
});
if (!ITEMS.some(needsRecheck)) $("#filter").value = "groups";
render();
loadServer();
</script></body></html>
"""

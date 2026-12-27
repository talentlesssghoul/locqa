"""Checks that do not depend on the language: missing keys, placeholders, ICU plurals."""

from __future__ import annotations

import re

from .. import icu
from ..i18n import msg
from ..model import Context, Issue, is_message_key
from . import check

_SPLIT_KEY = re.compile(r"(?:Prefix|Suffix|Part\d*|\d+)$")


@check("untranslated")
def untranslated(ctx: Context):
    for key, s in ctx.src.items():
        if not is_message_key(key):
            continue
        t = ctx.tgt.get(key)
        if t is None:
            in_refs = [r.lang for r in ctx.refs if key in r.messages]
            ev = msg("missing_key")
            if in_refs:
                ev += msg("present_in", locales=', '.join(in_refs))
            yield Issue(key, "untranslated", "high", s.raw, None, ev,
                        confidence=1.0 if in_refs or not ctx.refs else 0.85)
        elif not t.raw.strip() and s.raw.strip():
            # A sentence split over several keys may leave one piece empty when the target
            # language puts the words in another order: «Игру в » → «» + «… ойынға».
            empty_refs = [r.lang for r in ctx.refs if key in r.messages and not r.messages[key].strip()]
            if _SPLIT_KEY.search(key) or empty_refs or len(s.raw.strip()) <= 2:
                ev = msg("empty_fragment")
                if empty_refs:
                    ev += msg("also_empty", locales=', '.join(empty_refs))
                yield Issue(key, "untranslated", "low", s.raw, t.raw, ev, confidence=0.35)
            else:
                yield Issue(key, "untranslated", "high", s.raw, t.raw, msg("empty_value"), confidence=0.95)


@check("placeholders")
def placeholders(ctx: Context):
    for key, s, t in ctx.pairs:
        if s.nodes is None:
            continue
        has_choice = bool(icu.choice_args(s.nodes))
        if t.nodes is None:
            # A broken plural is reported by the plural check.
            if not has_choice:
                yield Issue(key, "placeholder_mismatch", "high", s.raw, t.raw,
                            msg("invalid_icu", error=t.error), confidence=0.95)
            continue
        want, got = icu.placeholders(s.nodes), icu.placeholders(t.nodes)
        if want == got:
            if has_choice:
                losses = list(icu.branch_losses(s.nodes, t.nodes))
                if losses:
                    yield Issue(key, "placeholder_mismatch", "high", s.raw, t.raw,
                                " · ".join(losses), confidence=0.95)
            continue
        missing, extra = sorted(want - got), sorted(got - want)
        parts = []
        if missing:
            parts.append(msg("missing") + ", ".join("{" + m + "}" for m in missing))
        if extra:
            parts.append(msg("extra") + ", ".join("{" + e + "}" for e in extra))
        suggestion = None
        if len(missing) == 1 and len(extra) == 1:
            suggestion = t.raw.replace("{" + extra[0] + "}", "{" + missing[0] + "}")
            suggestion = suggestion.replace("{" + extra[0] + ",", "{" + missing[0] + ",")
        elif missing and not extra:
            suggestion = _restore_braces(s.raw, t.raw, missing)
        yield Issue(key, "placeholder_mismatch", "high", s.raw, t.raw,
                    msg("placeholder_diff") + "; ".join(parts),
                    suggestion=suggestion, confidence=0.95)


def _restore_braces(source: str, target: str, missing: list[str]) -> str | None:
    """Put lost placeholders back: «price бағасына» → «{price} бағасына», «ҰПАЙ» → «{points} ҰПАЙ»."""
    out = target
    for name in missing:
        bare = re.compile(r"(?<![\w{])" + re.escape(name) + r"(?![\w}])")
        if bare.search(out):
            out = bare.sub("{" + name + "}", out, count=1)
        elif source.strip().startswith("{" + name + "}"):
            out = "{" + name + "} " + out.lstrip()
        elif source.strip().endswith("{" + name + "}"):
            out = out.rstrip() + " {" + name + "}"
        else:
            return None
    return out


@check("plurals")
def plurals(ctx: Context):
    for key, s, t in ctx.pairs:
        if s.nodes is None:
            continue
        want = icu.choice_args(s.nodes)
        if t.nodes is None:
            if want or "plural" in t.raw or "select" in t.raw:
                yield Issue(key, "plural_mismatch", "high", s.raw, t.raw,
                            msg("broken_choice", error=t.error), confidence=0.95)
            continue
        got = icu.choice_args(t.nodes)
        for arg in icu.choices(t.nodes):
            name = arg.name
            error = icu.choice_error(arg)
            if error:
                yield Issue(key, "plural_mismatch", "high", s.raw, t.raw, error,
                            confidence=0.95 if "other" not in arg.options else 0.9)
            elif name in want and arg.kind != want[name].kind:
                yield Issue(key, "plural_mismatch", "high", s.raw, t.raw,
                            msg("wrong_kind", name=name, source=want[name].kind, target=arg.kind),
                            confidence=0.9)
        for name, arg in want.items():
            if name in got:
                continue
            if arg.kind == "plural" and ctx.lang.numeral_singular and name in icu.placeholders(t.nodes):
                # Kazakh and Uzbek keep the noun singular after a numeral: one form is enough.
                continue
            yield Issue(key, "plural_mismatch", "medium", s.raw, t.raw,
                        msg("lost_choice", name=name, kind=arg.kind),
                        confidence=0.75)


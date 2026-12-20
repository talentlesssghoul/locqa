"""Check registry. Each check takes the Context and yields Issues; run_checks merges them."""

from __future__ import annotations

from collections.abc import Callable, Iterable

from ..model import SEVERITIES, Context, Issue

Check = Callable[[Context], Iterable[Issue]]
CHECKS: dict[str, Check] = {}


def check(name: str):
    def register(fn: Check) -> Check:
        CHECKS[name] = fn
        return fn

    return register


# When a key has the root-cause finding on the left, findings of the types on the right are noise
# that would only lower precision.
SUPPRESSES = {
    "untranslated": {"*"},
    "same_as_source": {
        "wrong_language", "orthography", "length_overflow", "glossary_violation",
        "inconsistent_term", "machine_translation_suspect", "case_mismatch",
    },
    "wrong_language": {
        "orthography", "length_overflow", "glossary_violation", "machine_translation_suspect", "case_mismatch",
    },
}


def run_checks(ctx: Context, only: set[str] | None = None) -> list[Issue]:
    found: dict[tuple[str, str], Issue] = {}
    for name, fn in CHECKS.items():
        if only and name not in only:
            continue
        for issue in fn(ctx):
            k = (issue.key, issue.issue_type)
            if k not in found or issue.confidence > found[k].confidence:
                found[k] = issue

    by_key: dict[str, set[str]] = {}
    for key, t in found:
        by_key.setdefault(key, set()).add(t)

    def suppressed(issue: Issue) -> bool:
        for root in by_key[issue.key]:
            hidden = SUPPRESSES.get(root, set())
            if root != issue.issue_type and ("*" in hidden or issue.issue_type in hidden):
                return True
        return False

    order = {k: i for i, k in enumerate(ctx.source.messages)}
    issues = [i for i in found.values() if not suppressed(i)]
    issues.sort(key=lambda i: (SEVERITIES.index(i.severity), -i.confidence, order.get(i.key, 1 << 30)))
    return issues


from . import kazakh, structure, terms, text, uzbek  # noqa: E402,F401  (registers the checks)

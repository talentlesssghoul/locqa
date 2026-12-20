"""Votes of independent full passes over the same strings.

Reviewers that each read every string make each other's silence meaningful. When several passes
flag a key the problem is likely real; when only one does and the others read the string and
said nothing, it stays a hint for the native speaker. When passes agree on a key but one of them
names a different problem type, the lone type is dropped below the threshold: the error is the
same, an extra type would only blur the report. Rule findings keep their confidence.

A partial pass, such as a third opinion on disputed findings, read only some keys; it votes and
counts as a reader on those keys alone. With many readers two votes are not enough: a key rises
only when at least a third of the passes that read it flagged it.
"""

from __future__ import annotations

from .model import Issue


def vote(issues: list[Issue], partial: dict[str, set[str]] | None = None) -> list[Issue]:
    partial = partial or {}
    by_key: dict[str, set[str]] = {}
    for i in issues:
        by_key.setdefault(i.key, set()).update(i.passes)
    passes = set().union(*by_key.values(), partial) if by_key else set(partial)
    if len(passes) < 2:
        return issues
    full = len(passes - set(partial))
    best_type_votes: dict[str, int] = {}
    for i in issues:
        if i.origin != "rules":
            best_type_votes[i.key] = max(best_type_votes.get(i.key, 0), len(i.passes))
    for i in issues:
        if i.origin == "rules":
            continue
        n = full + sum(i.key in keys for keys in partial.values())
        key_votes, type_votes = len(by_key[i.key]), len(i.passes)
        if key_votes >= 2 and type_votes == 1 and best_type_votes[i.key] >= 2:
            i.confidence = round(max(0.3, i.confidence - 0.3), 2)
            i.evidence += f" · остальные проходы назвали эту ошибку другим типом"
        elif key_votes >= 2 and key_votes * 3 >= n:
            i.confidence = round(min(0.98, i.confidence + (0.15 if key_votes >= 3 else 0.1)), 2)
            i.evidence += f" · отметили {key_votes} из {n} независимых проходов"
        elif key_votes >= 2:
            # Two of eight is the same quarter of the readers as one of four.
            i.confidence = round(max(0.3, i.confidence - 0.2), 2)
            i.evidence += f" · отметили {key_votes} из {n} независимых проходов, остальные промолчали"
        else:
            i.confidence = round(max(0.3, i.confidence - 0.2), 2)
            i.evidence += f" · из {n} независимых проходов отметил только один"
    return issues

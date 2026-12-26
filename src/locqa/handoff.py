"""Hand-off to a language model or a human translator, and back.

`export` writes the strings in chunks of JSONL with everything a reviewer needs: the screen
section, the English line, what the rules already found and the file's own terminology.
Whoever reviews them (an LLM agent, an agency, a native speaker) answers with findings in the
same JSONL shape as report.json, and `load_findings` brings them back into the report.
"""

from __future__ import annotations

import json
from pathlib import Path

from .align import mine_terms
from .i18n import msg
from .model import ISSUE_TYPES, SEVERITIES, Context, Issue, is_message_key


def rows_for_review(ctx: Context, issues: list[Issue]) -> list[dict]:
    """Every source string with what a reviewer needs to judge its translation."""
    sections = ctx.source.sections
    en = ctx.ref("en")
    by_key: dict[str, list[Issue]] = {}
    for i in issues:
        by_key.setdefault(i.key, []).append(i)

    rows = []
    for key, s in ctx.src.items():
        if not is_message_key(key):
            continue
        t = ctx.tgt.get(key)
        row = {
            "key": key,
            "section": sections.get(key, ""),
            "ru": s.raw,
            "kk": t.raw if t is not None else None,
            "en": en.messages.get(key) if en else None,
        }
        if key in by_key:
            row["rule_findings"] = [
                {"issue_type": i.issue_type, "evidence": i.evidence, "suggestion": i.suggestion}
                for i in by_key[key]
            ]
        rows.append(row)
    return rows


def export(ctx: Context, issues: list[Issue], out_dir: str | Path, chunk_size: int = 600) -> list[Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    rows = rows_for_review(ctx, issues)
    paths = []
    for n, start in enumerate(range(0, len(rows), chunk_size), 1):
        p = out / f"chunk_{n:02d}.jsonl"
        with p.open("w", encoding="utf-8") as f:
            for row in rows[start : start + chunk_size]:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        paths.append(p)

    with (out / "terms.tsv").open("w", encoding="utf-8") as f:
        f.write("ru_stem\tkk_prefix\tstrings\tconsistent\tdeviating_keys\n")
        for t in mine_terms(ctx):
            f.write(f"{t.ru_stem}\t{t.kk_prefix}\t{t.keys}\t{t.together}\t{','.join(t.deviations)}\n")
    return paths


def load_findings(paths: list[str | Path], ctx: Context, origin: str) -> list[Issue]:
    """Findings from outside the rules. Keys and types are validated; the strings come from the files."""
    issues = []
    for path in paths:
        for line_no, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            d = json.loads(line)
            key, kind = d.get("key"), d.get("issue_type")
            if d.get("ok") is True and key in ctx.src:
                continue  # read and found fine: see covered_keys
            if key not in ctx.src or kind not in ISSUE_TYPES:
                raise ValueError(msg("invalid_finding", path=path, line=line_no, key=key, kind=kind))
            sev = d.get("severity") if d.get("severity") in SEVERITIES else "medium"
            t = ctx.tgt.get(key)
            issues.append(Issue(
                key, kind, sev, ctx.src[key].raw, t.raw if t is not None else None,
                f"{d.get('evidence', '').strip()} [{origin}]".strip(),
                suggestion=d.get("suggestion") or None,
                confidence=float(d.get("confidence", 0.7)),
                origin=origin, passes=set() if "глоссарий" in origin else {origin},
            ))
    return issues


def covered_keys(path: str | Path) -> set[str] | None:
    """Keys a partial reviewer read, when its file marks the clean ones with {"key": …, "ok": true}.

    A full pass reads every string and lists only problems. A reviewer that saw a sample, such as a
    third opinion on disputed findings, says which strings it read, so its silence counts only there.
    """
    keys, partial = set(), False
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            d = json.loads(line)
            keys.add(d.get("key"))
            partial |= d.get("ok") is True
    return keys if partial else None

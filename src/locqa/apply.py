"""Write reviewed fixes back into an ARB file without reformatting it.

Real ARB files are hand-formatted, repeat keys and carry `@@comment` markers, so a JSON
round-trip would rewrite the whole file. Instead each changed value is replaced on its own
line, missing keys are inserted next to their neighbours from the source file, and every changed
key gets `"@key": {"x-locqa": {...}}` with the review mark. The diff shows only real changes.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import icu
from .arb import Arb
from .i18n import msg

_TAG = re.compile(r"</?[A-Za-z][\w-]*>")

_VALUE_LINE = r'^(?P<indent>\s*)"{key}"(?P<sep>\s*:\s*)(?P<value>"(?:[^"\\]|\\.)*")(?P<comma>\s*,?)(?P<rest>\s*)$'


@dataclass
class Change:
    key: str
    value: str
    original: str | None
    issue_types: list[str] = field(default_factory=list)
    reviewed_by_human: bool = False
    reviewer: str | None = None
    note: str | None = None

    def meta(self) -> dict:
        m = {"reviewed_by_human": self.reviewed_by_human, "original": self.original,
             "issue_types": self.issue_types}
        if self.reviewer:
            m["reviewer"] = self.reviewer
        if self.note:
            m["note"] = self.note
        return m


def load_decisions(path: str | Path) -> list[Change]:
    """decisions.json from the review page: accepted and edited fixes become changes."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    reviewer = data.get("reviewer")
    changes = []
    for d in data.get("decisions", []):
        if d.get("action") not in ("accept", "edit") or d.get("value") is None:
            continue
        changes.append(Change(
            key=d["key"], value=d["value"], original=d.get("original"),
            issue_types=list(d.get("issue_types", [])),
            reviewed_by_human=d.get("reviewed_by_human") is True,
            reviewer=d.get("reviewer") or reviewer, note=d.get("note") or None,
        ))
    return changes


def _meta_block(ch: Change) -> dict:
    # The flag the studio asked for, under a name anyone can find, and the details next to it.
    return {"x-human-verified": ch.reviewed_by_human, "x-locqa": ch.meta()}


def _dumps(value) -> str:
    return json.dumps(value, ensure_ascii=False)


def _ensure_comma(line: str) -> str:
    body = line.rstrip("\n").rstrip()
    return line if body.endswith((",", "{", "[")) else body + ",\n"


def _closing_root(lines: list[str], i: int) -> bool:
    """True when the next non-blank line after i closes the root object."""
    for line in lines[i + 1:]:
        if line.strip():
            return line.strip() == "}"
    return True


def _block_end(lines: list[str], i: int) -> int:
    """Index of the last line of a value that starts on line i (multi-line metadata objects)."""
    depth = 0
    for j in range(i, len(lines)):
        depth += lines[j].count("{") - lines[j].count("}")
        if depth <= 0 and j >= i:
            return j
    return i


def _insert_after(lines: list[str], i: int, new: list[str]) -> None:
    lines[i] = _ensure_comma(lines[i])
    if _closing_root(lines, i):
        new = new[:-1] + [new[-1].rstrip().rstrip(",") + "\n"]
    lines[i + 1:i + 1] = new


def apply_changes(target_path: str | Path, source: Arb, changes: list[Change]) -> str:
    text = Path(target_path).read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    present = set(Arb.load(target_path).data)
    source_order = list(source.messages)

    for ch in changes:
        pattern = re.compile(_VALUE_LINE.format(key=re.escape(ch.key)))
        hits = [(n, match) for n, line in enumerate(lines)
                if (match := pattern.match(line.rstrip("\r\n"))) is not None]
        meta_line = f'"@{ch.key}": {_dumps(_meta_block(ch))},\n'
        if hits:
            for n, m in hits:
                lines[n] = f'{m["indent"]}"{ch.key}"{m["sep"]}{_dumps(ch.value)}{m["comma"]}{m["rest"]}\n'
            last, original = hits[-1]
            _attach_meta(lines, ch, last, original["indent"], meta_line, "@" + ch.key in present)
        else:
            anchor = _anchor(lines, source_order, ch.key, present)
            line = lines[anchor]
            indent = line[:len(line) - len(line.lstrip())]
            _insert_after(lines, max(anchor, 0), [
                f'{indent}"{ch.key}": {_dumps(ch.value)},\n',
                indent + meta_line,
            ])
            present.update({ch.key, "@" + ch.key})
    return "".join(lines)


def _attach_meta(lines: list[str], ch: Change, at: int, indent: str, meta_line: str, has_meta: bool) -> None:
    if has_meta:
        open_re = re.compile(r'^\s*"@' + re.escape(ch.key) + r'"\s*:\s*\{')
        for n, line in enumerate(lines):
            if open_re.match(line):
                head, tail = line.split("{", 1)
                entry = ", ".join(f"{_dumps(k)}: {_dumps(v)}" for k, v in _meta_block(ch).items())
                sep = "" if tail.strip().startswith("}") else ", "
                lines[n] = f"{head}{{{entry}{sep}{tail}"
                return
    _insert_after(lines, at, [indent + meta_line])


def _anchor(lines: list[str], source_order: list[str], key: str, present: set[str]) -> int:
    """Line after which a missing key goes: right after its nearest earlier neighbour in the source."""
    idx = source_order.index(key) if key in source_order else len(source_order)
    for prev in reversed(source_order[:idx]):
        if prev not in present:
            continue
        pattern = re.compile(_VALUE_LINE.format(key=re.escape(prev)))
        hits = [n for n, line in enumerate(lines) if pattern.match(line.rstrip("\r\n"))]
        if hits:
            n = hits[-1]
            meta_re = re.compile(r'^\s*"@' + re.escape(prev) + r'"\s*:')
            for j in range(n + 1, min(n + 3, len(lines))):
                if meta_re.match(lines[j]):
                    return _block_end(lines, j)
            return n
    return 0


def preflight(source: Arb, target: Arb, changes: list[Change]) -> list[str]:
    """Reasons not to write anything: stale decisions, broken ICU, lost placeholders or tags."""
    problems = []
    seen = set()
    for ch in changes:
        if ch.key in seen:
            problems.append(msg("duplicate_decision", key=ch.key))
        seen.add(ch.key)
        current = target.messages.get(ch.key)
        if current != ch.original and not (current is None and ch.original in (None, "")):
            problems.append(msg("stale_decision", key=ch.key))
        if "x-locqa" in target.meta(ch.key):
            problems.append(msg("already_applied", key=ch.key))
        if ch.key not in source.messages:
            problems.append(msg("source_key_missing", key=ch.key))
            continue
        try:
            src_nodes = icu.parse(source.messages[ch.key])
            tgt_nodes = icu.parse(ch.value)
        except icu.IcuError as e:
            problems.append(msg("invalid_edit", key=ch.key, error=e))
            continue
        want, got = icu.placeholders(src_nodes), icu.placeholders(tgt_nodes)
        for choice in icu.choices(tgt_nodes):
            if error := icu.choice_error(choice):
                problems.append(msg("invalid_edit", key=ch.key, error=error))
        if want != got:
            problems.append(msg("invalid_placeholders", key=ch.key, actual=sorted(got), expected=sorted(want)))
        else:
            for detail in icu.branch_losses(src_nodes, tgt_nodes):
                problems.append(msg("invalid_branch", key=ch.key, detail=detail))
        if sorted(_TAG.findall(source.messages[ch.key])) != sorted(_TAG.findall(ch.value)):
            problems.append(msg("invalid_tags", key=ch.key))
    return problems


def verify(original: Arb, fixed_text: str, changes: list[Change]) -> list[str]:
    """Problems with the written file; empty when every change landed and nothing else moved."""
    problems = []
    try:
        raw = json.loads(fixed_text, object_pairs_hook=lambda p: p)
    except json.JSONDecodeError as e:
        return [msg("invalid_json", error=e)]
    fixed = dict(raw)
    want = {c.key: c.value for c in changes}
    for key, value in want.items():
        if fixed.get(key) != value:
            problems.append(msg("not_written", key=key))
        meta = fixed.get("@" + key)
        meta = dict(meta) if isinstance(meta, list) else meta
        if not (isinstance(meta, dict) and "x-locqa" in meta):
            problems.append(msg("missing_stamp", key=key))
    for key, value in original.messages.items():
        if key not in want and fixed.get(key) != value:
            problems.append(msg("no_decision", key=key))
    return problems

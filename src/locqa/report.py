"""report.json for machines and a self-contained report.html for people."""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone
from html import escape
from pathlib import Path

from . import __version__
from .i18n import current_language, msg
from .model import ISSUE_TYPES, SEVERITIES, Context, Issue


def build(ctx: Context, issues: list[Issue], min_confidence: float) -> dict:
    prefs = [i for i in issues if i.section == "term_preferences"]
    issues = [i for i in issues if i.section != "term_preferences"]
    return {
        "tool": "locqa",
        "version": __version__,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": ctx.source.path.name if ctx.source.path else None,
        "target": ctx.target.path.name if ctx.target.path else None,
        "target_locale": ctx.target.locale,
        "min_confidence": min_confidence,
        "summary": {
            "source_keys": len(ctx.source.messages),
            "target_keys": len(ctx.target.messages),
            "findings": len(issues),
            "by_type": dict(Counter(i.to_dict()["issue_type"] for i in issues).most_common()),
            "by_severity": {s: sum(1 for i in issues if i.severity == s) for s in SEVERITIES},
            "term_preferences": len(prefs),
        },
        "findings": [i.to_dict() for i in issues],
        # The translation used the file's own most common variant of a term and the native speaker
        # chose another: the fix goes into the ARB, but it is a preference, not an error.
        "term_preferences": [i.to_dict() for i in prefs],
        # Repeated keys are not a translation issue type, but the studio wants them reported:
        # Flutter shows the last value and the earlier copies silently go nowhere.
        "duplicate_keys": [
            {"key": k, "count": len(vs), "used_value": vs[-1], "other_values": [v for v in dict.fromkeys(vs[:-1]) if v != vs[-1]]}
            for k, vs in ctx.target.duplicates.items()
        ],
    }


def write_json(report: dict, path: str | Path) -> None:
    with Path(path).open("w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
        f.write("\n")


def _type_name(kind: str) -> str:
    return msg("type_" + kind) if kind in ISSUE_TYPES else kind


_CSS = """
:root{color-scheme:light dark;--page:#f6f7f9;--card:#fff;--ink:#182338;--muted:#546177;--edge:#dbe1ea;
--high:#bb3449;--medium:#9b5300;--low:#34629b;--accent:#006b5b;--mark:#e6f7f0;--chip:#eef1f6}
@media(prefers-color-scheme:dark){:root{--page:#111723;--card:#192234;--ink:#f1f5fc;--muted:#b1bed3;
--edge:#36435c;--high:#ff8f98;--medium:#ffc265;--low:#93beff;--accent:#6ed9c6;--mark:#183b38;--chip:#243149}}
*{box-sizing:border-box}body{margin:0;background:var(--page);color:var(--ink);font:15px/1.5 system-ui,sans-serif}
main{max-width:1000px;margin:auto;padding:32px 22px 64px;overflow-wrap:anywhere}
header,.head,.bar{display:flex;flex-wrap:wrap;align-items:center;gap:8px}
.brand{background:var(--ink);color:var(--card);padding:3px 10px 5px;border-radius:7px;font-size:18px;font-weight:750}
h1{font-size:clamp(18px,3vw,26px);letter-spacing:-.035em}h1,p{margin:0}h2{margin:28px 0 6px;font-size:18px}
.sub,.count,dt,.conf{color:var(--muted);font-size:13px}.sub{margin:8px 0 18px}
.stats{display:grid;grid-template-columns:repeat(5,1fr);gap:8px;margin-bottom:18px}
.stat,.item,.empty{background:var(--card);border:1px solid var(--edge);border-radius:12px}
.stat{padding:10px 14px;font-size:13px;color:var(--muted)}.stat b{color:var(--ink);font-size:24px;display:block}
.bar{margin-bottom:10px}.high,.high b{color:var(--high)}.medium,.medium b{color:var(--medium)}.low,.low b{color:var(--low)}
button,input{font:inherit;color:inherit;background:var(--card);border:1px solid var(--edge);padding:7px 11px;border-radius:8px}
button{font-size:13px;cursor:pointer}button[aria-pressed=true]{background:var(--chip);border-color:var(--muted)}
button[aria-pressed=false]{color:var(--muted);text-decoration:line-through}
button:hover{border-color:var(--accent)}:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
input{flex:1;min-width:150px;max-width:100%}.count{font-variant-numeric:tabular-nums}
.item,.empty{margin:14px 0;padding:16px 18px}.head{border-bottom:1px solid var(--edge);padding-bottom:12px}
.key{font:600 15px/1.4 ui-monospace,monospace}.sev{font-size:11px;font-weight:750;letter-spacing:.06em;text-transform:uppercase}
.tag{background:var(--chip);font-size:12px;padding:3px 8px;border-radius:6px}.conf{margin-left:auto}
dl{display:grid;grid-template-columns:110px minmax(0,1fr);gap:8px 12px;margin:14px 0 0}
dt{padding:3px 0}dd{padding:3px 8px;margin:0;white-space:pre-wrap}dd.sugg,.empty.ok{color:var(--accent);background:var(--mark)}
dd.sugg{border-radius:5px;font-weight:550}table{width:100%;text-align:left;table-layout:fixed;border-collapse:collapse}
td,th{border-bottom:1px solid var(--edge);padding:8px 4px;font-size:14px}
@media(max-width:620px){main{padding:16px 12px 36px}.stat{padding:8px;font-size:12px}.stats{grid-template-columns:repeat(6,1fr)}
.stat{grid-column:span 2}.stat:nth-child(-n+2){grid-column:span 3}.stat b{font-size:20px}.item{padding:12px}
dl{grid-template-columns:1fr;gap:0}dd{padding:2px 0}dt:not(:first-child){margin-top:8px}.conf{margin-left:0}
input{flex-basis:100%}.head .key{order:-1;flex-basis:100%}.sub{font-size:12px}}
"""

_JS = """
const items = document.querySelectorAll('#findings article');
const search = document.querySelector('#q');
const buttons = document.querySelectorAll('button[data-filter]');
function apply() {
  const query = search.value.trim().toLowerCase();
  const excluded = [...buttons].filter(b => b.getAttribute('aria-pressed') === 'false');
  let count = 0;
  for (const item of items) {
    item.hidden = excluded.some(b => item.dataset[b.dataset.filter] === b.value) ||
      !item.textContent.toLowerCase().includes(query);
    if (!item.hidden) count++;
  }
  document.querySelector('#n').textContent = count;
  document.querySelector('#empty').hidden = count !== 0;
}
for (const button of buttons) button.onclick = () => {
  button.setAttribute('aria-pressed', button.getAttribute('aria-pressed') !== 'true');
  apply();
};
search.oninput = apply;
document.querySelector('#reset').onclick = () => {
  for (const b of buttons) b.setAttribute('aria-pressed', 'true');
  search.value = '';
  apply();
  search.focus();
};
"""


def _duplicates_html(dups: list[dict]) -> str:
    if not dups:
        return ""
    count = sum(bool(d["other_values"]) for d in dups)
    headings = "".join(f'<th scope="col">{msg(k)}</th>' for k in ("key", "occurrences", "used", "unused"))
    rows = "".join(
        f'<tr><td class="key">{escape(d["key"])}</td><td>{d["count"]}</td><td>{escape(d["used_value"])}</td>'
        f'<td>{"<br>".join(escape(v) for v in d["other_values"]) or "—"}</td></tr>'
        for d in sorted(dups, key=lambda d: not d["other_values"])
    )
    return (
        f'<h2>{msg("duplicates")} · {len(dups)}</h2><p class="sub">{msg("dup_note", count=count)}</p>'
        f'<table><thead><tr>{headings}</tr></thead><tbody>{rows}</tbody></table>'
    )


def _preferences_html(prefs: list[dict], row) -> str:
    if not prefs:
        return ""
    return (
        f'<h2>{msg("preferences")} · {len(prefs)}</h2><p class="sub">{msg("preference_note")}</p>'
        + "".join(row(f) for f in prefs)
    )


def write_html(report: dict, path: str | Path) -> None:
    s = report["summary"]
    findings = report["findings"]
    types = [t for t in ISSUE_TYPES if t in s["by_type"]]

    def row(f: dict) -> str:
        fields = [
            ("source", f["source"], ""), ("target", f["target"], ""),
            ("why", f["evidence"], "ev"), ("suggestion", f["suggestion"], "sugg"),
        ]
        dl = "".join(
            f'<dt>{msg(label)}</dt><dd class="{cls}" dir="auto">{escape(str(v)) if v else msg("empty")}</dd>'
            for label, v, cls in fields if v is not None
        )
        severity, kind = escape(f["severity"]), escape(f["issue_type"])
        status = f'<span class="tag">{msg(f["status"])}</span>' if f.get("status") in ("new", "known") else ""
        reviewed = " · " + msg("human") if f["reviewed_by_human"] else ""
        return (
            f'<article class="item" data-type="{kind}" data-sev="{severity}">'
            f'<div class="head"><span class="sev {severity}">{severity}</span>'
            f'<span class="tag">{escape(_type_name(f["issue_type"]))}</span>'
            f'<span class="key">{escape(f["key"])}</span>{status}'
            f'<span class="conf">{msg("confidence")} {f["confidence"]:.2f}{reviewed}</span></div>'
            f'<dl>{dl}</dl></article>'
        )

    stats = "".join(
        f'<div class="stat {cls}"><b>{value}</b>{label}</div>'
        for label, value, cls in [
            (msg("keys"), s["source_keys"], ""), (msg("findings"), len(findings), ""),
            *((v, s["by_severity"][v], v) for v in SEVERITIES),
        ]
    )
    title = msg("title", target=report["target"], source=report["source"])
    controls = ""
    if findings:
        buttons = "".join(
            f'<button data-filter="{kind}" value="{value}" aria-pressed="true">{label}</button>'
            for kind, value, label in [
                *(("sev", v, v) for v in SEVERITIES if s["by_severity"][v]),
                *(("type", t, f"{_type_name(t)} · {s['by_type'][t]}") for t in types),
            ]
        )
        controls = (
            f'<div class="bar" role="group" aria-label="{msg("tools")}">{buttons}</div>'
            f'<div class="bar"><input id="q" type="search" aria-label="{msg("search")}" placeholder="{msg("search")}">'
            f'<button id="reset">{msg("reset")}</button>'
            f'<span class="count" role="status" aria-live="polite">{msg("visible")} <b id="n">{len(findings)}</b> / {len(findings)}</span></div>'
            f'<p class="empty" id="empty" hidden>{msg("no_hits")}</p>'
        )
    else:
        controls = f'<p class="empty ok">{msg("clean")}</p>'
    generated = datetime.fromisoformat(report["generated_at"]).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M")
    html = (
        f'<!doctype html><html lang="{current_language()}"><head><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width,initial-scale=1"><title>locqa · {escape(title)}</title>'
        f'<style>{_CSS}</style></head><body><main><header><span class="brand">locqa</span><h1>{escape(title)}</h1></header>'
        f'<p class="sub">{msg("locale")} {escape(report["target_locale"])} · {msg("threshold")} '
        f'{report["min_confidence"]} · {generated} UTC · locqa {escape(report["version"])}</p>'
        f'<div class="stats">{stats}</div>{controls}<section id="findings">'
        + "".join(row(f) for f in findings)
        + '</section>'
        + _preferences_html(report.get("term_preferences", []), row)
        + _duplicates_html(report.get("duplicate_keys", []))
        + '</main>' + (f"<script>{_JS}</script>" if findings else "") + "</body></html>"
    )
    Path(path).write_text(html, encoding="utf-8")


def write_markdown(report: dict, path: str | Path, limit: int = 30) -> None:
    """A short summary for a pull request: counts, then the new problems first."""
    findings = report["findings"]
    new = [f for f in findings if f.get("status") != "known"]
    known = len(findings) - len(new)
    lines = [f"### locqa · {report['target']}", ""]
    head = msg("new_count" if any("status" in f for f in findings) else "total_count", count=len(new))
    if known:
        head += msg("known_count", count=known)
    sev = report["summary"]["by_severity"]
    lines += [head + f" (high {sev['high']}, medium {sev['medium']}, low {sev['low']}).", ""]
    if new:
        labels = ("key", "type", "severity", "why", "suggestion")
        lines += ["| " + " | ".join(msg(k) for k in labels) + " |", "|---|---|---|---|---|"]
        for f in new[:limit]:
            cells = [f"`{f['key']}`", _type_name(f["issue_type"]), f["severity"],
                     f["evidence"], f["suggestion"] or ""]
            lines.append("| " + " | ".join(str(c).replace("|", "\\|").replace("\n", " ") for c in cells) + " |")
        if len(new) > limit:
            lines.append("\n" + msg("remaining", count=len(new) - limit))
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")

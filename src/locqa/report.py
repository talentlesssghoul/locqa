"""report.json for machines and a self-contained report.html for people."""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone
from html import escape
from pathlib import Path

from . import __version__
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


_TYPE_RU = {
    "untranslated": "нет перевода",
    "same_as_source": "как в исходнике",
    "placeholder_mismatch": "плейсхолдеры",
    "plural_mismatch": "плюралы",
    "glossary_violation": "глоссарий",
    "length_overflow": "длина",
    "machine_translation_suspect": "машинный перевод",
    "inconsistent_term": "разнобой терминов",
    "suffix_harmony": "аффикс после плейсхолдера",
    "orthography": "орфография",
    "wrong_language": "чужой язык",
    "case_mismatch": "регистр",
}

_CSS = """
:root{--bg:#fbfaf7;--fg:#1d1d1b;--muted:#6b6a65;--line:#e4e1d8;--card:#fff;--high:#b42318;--medium:#b54708;--low:#4b5563;--accent:#0f6e56;--mark:#fff3c4}
@media (prefers-color-scheme:dark){:root{--bg:#161614;--fg:#ecebe6;--muted:#a3a29b;--line:#2f2e2a;--card:#1f1e1b;--high:#f97066;--medium:#fdb022;--low:#9ca3af;--accent:#3ccb9f;--mark:#4a3f12}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}
main{max-width:1200px;margin:0 auto;padding:24px 16px 64px}h1{font-size:22px;margin:0 0 4px}.sub{color:var(--muted);margin:0 0 20px}
.stats{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:16px}.stat{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:8px 12px}
.stat b{font-size:20px;display:block}.bar{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:8px 0}
button.f{border:1px solid var(--line);background:var(--card);color:var(--fg);border-radius:999px;padding:3px 10px;font:inherit;font-size:13px;cursor:pointer}
button.f[aria-pressed=false]{opacity:.45}input[type=search]{flex:1;min-width:200px;padding:6px 10px;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--fg);font:inherit}
.item{background:var(--card);border:1px solid var(--line);border-left:4px solid var(--low);border-radius:10px;padding:12px 14px;margin:10px 0}
.item.high{border-left-color:var(--high)}.item.medium{border-left-color:var(--medium)}
.head{display:flex;flex-wrap:wrap;gap:8px;align-items:baseline}.key{font-family:ui-monospace,Menlo,monospace;font-size:13px}
.tag{font-size:12px;padding:1px 8px;border-radius:999px;border:1px solid var(--line);color:var(--muted)}.sev{font-weight:600;font-size:12px;text-transform:uppercase}
.sev.high{color:var(--high)}.sev.medium{color:var(--medium)}.sev.low{color:var(--low)}.conf{margin-left:auto;color:var(--muted);font-size:12px}
dl{display:grid;grid-template-columns:110px 1fr;gap:4px 12px;margin:8px 0 0}dt{color:var(--muted);font-size:13px}dd{margin:0;overflow-wrap:anywhere}
dd.sugg{background:var(--mark);border-radius:4px;padding:0 4px}.ev{color:var(--muted)}
@media (max-width:600px){dl{grid-template-columns:1fr}dt{margin-top:6px}}
"""

_JS = """
const items=[...document.querySelectorAll('.item')],q=document.getElementById('q');
const on={type:new Set(),sev:new Set()};
document.querySelectorAll('button.f').forEach(b=>{on[b.dataset.k].add(b.dataset.v);b.onclick=()=>{
const s=on[b.dataset.k];s.has(b.dataset.v)?s.delete(b.dataset.v):s.add(b.dataset.v);b.setAttribute('aria-pressed',s.has(b.dataset.v));apply()}});
function apply(){const t=q.value.toLowerCase();let n=0;items.forEach(i=>{const ok=on.type.has(i.dataset.type)&&on.sev.has(i.dataset.sev)&&(!t||i.textContent.toLowerCase().includes(t));i.hidden=!ok;n+=ok});document.getElementById('n').textContent=n}
q.oninput=apply;apply();
"""


def _duplicates_html(dups: list[dict]) -> str:
    if not dups:
        return ""
    differing = [d for d in dups if d["other_values"]]
    rows = "".join(
        f'<tr><td class="key">{escape(d["key"])}</td><td>{d["count"]}</td><td>{escape(d["used_value"])}</td>'
        f'<td>{"<br>".join(escape(v) for v in d["other_values"]) or "—"}</td></tr>'
        for d in sorted(dups, key=lambda d: not d["other_values"])
    )
    return (
        f'<h2 style="font-size:18px;margin:32px 0 6px">Повторяющиеся ключи: {len(dups)}</h2>'
        f'<p class="sub">У {len(differing)} из них значения разные. Flutter показывает последнее значение, '
        "остальные копии не используются и только путают переводчиков.</p>"
        '<table style="width:100%;border-collapse:collapse;font-size:14px"><tr><th align=left>Ключ</th><th align=left>Раз</th>'
        f"<th align=left>В игре видно</th><th align=left>Не используется</th></tr>{rows}</table>"
    )


def _preferences_html(prefs: list[dict], row) -> str:
    if not prefs:
        return ""
    return (
        f'<h2 style="font-size:18px;margin:32px 0 6px">Предпочтения носителя по терминам: {len(prefs)}</h2>'
        '<p class="sub">Здесь перевод использует самый частый в файле вариант термина, а носитель выбрал другой. '
        "Это не ошибка перевода: правка внесена в исправленный ARB, в счёт находок не идёт.</p>"
        + "".join(row(f) for f in prefs)
    )


def write_html(report: dict, path: str | Path) -> None:
    s = report["summary"]
    findings = report["findings"]
    types = [t for t in ISSUE_TYPES if t in s["by_type"]]

    def row(f: dict) -> str:
        fields = [("Исходник", f["source"], ""), ("Перевод", f["target"], ""),
                  ("Почему", f["evidence"], "ev"), ("Предложение", f["suggestion"], "sugg")]
        dl = "".join(
            f'<dt>{label}</dt><dd class="{cls}">{escape(str(v)) if v else "<i>(пусто)</i>"}</dd>'
            for label, v, cls in fields if v is not None
        )
        return (
            f'<article class="item {f["severity"]}" data-type="{f["issue_type"]}" data-sev="{f["severity"]}">'
            f'<div class="head"><span class="sev {f["severity"]}">{f["severity"]}</span>'
            f'<span class="tag">{escape(_TYPE_RU.get(f["issue_type"], f["issue_type"]))}</span>'
            f'<span class="key">{escape(f["key"])}</span>'
            f'<span class="conf">уверенность {f["confidence"]:.2f}'
            f'{" · проверено человеком" if f["reviewed_by_human"] else ""}</span></div>'
            f"<dl>{dl}</dl></article>"
        )

    stats = "".join(
        f'<div class="stat"><b>{v}</b>{label}</div>'
        for label, v in [("ключей в исходнике", s["source_keys"]), ("находок", s["findings"]),
                         ("high", s["by_severity"]["high"]), ("medium", s["by_severity"]["medium"]),
                         ("low", s["by_severity"]["low"])]
    )
    type_btns = "".join(
        f'<button class="f" data-k="type" data-v="{t}" aria-pressed="true">'
        f'{escape(_TYPE_RU.get(t, t))} · {s["by_type"][t]}</button>' for t in types
    )
    sev_btns = "".join(
        f'<button class="f" data-k="sev" data-v="{v}" aria-pressed="true">{v}</button>' for v in SEVERITIES
    )
    title = f"locqa: {report['target']} против {report['source']}"
    html = (
        f'<!doctype html><html lang="ru"><head><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width,initial-scale=1"><title>{escape(title)}</title>'
        f"<style>{_CSS}</style></head><body><main><h1>{escape(title)}</h1>"
        f'<p class="sub">Локаль {escape(report["target_locale"])} · порог уверенности '
        f'{report["min_confidence"]} · {escape(report["generated_at"])} · locqa {escape(report["version"])}</p>'
        f'<div class="stats">{stats}</div><div class="bar">{sev_btns}</div><div class="bar">{type_btns}</div>'
        f'<div class="bar"><input id="q" type="search" placeholder="Поиск по ключу и тексту">'
        f'<span>показано <b id="n">{len(findings)}</b></span></div>'
        + "".join(row(f) for f in findings)
        + _preferences_html(report.get("term_preferences", []), row)
        + _duplicates_html(report.get("duplicate_keys", []))
        + f"</main><script>{_JS}</script></body></html>"
    )
    Path(path).write_text(html, encoding="utf-8")


def write_markdown(report: dict, path: str | Path, limit: int = 30) -> None:
    """A short summary for a pull request: counts, then the new problems first."""
    s = report["summary"]
    findings = report["findings"]
    new = [f for f in findings if f.get("status") != "known"]
    known = len(findings) - len(new)
    lines = [f"### locqa: {report['target']}", ""]
    head = f"**{len(new)}** новых находок" if any("status" in f for f in findings) else f"**{len(findings)}** находок"
    if known:
        head += f", {known} известных из baseline"
    sev = s["by_severity"]
    lines += [head + f" (high {sev['high']}, medium {sev['medium']}, low {sev['low']}).", ""]
    if new:
        lines += ["| Ключ | Тип | Серьёзность | Почему | Предложение |", "|---|---|---|---|---|"]
        for f in new[:limit]:
            cells = [f"`{f['key']}`", _TYPE_RU.get(f["issue_type"], f["issue_type"]), f["severity"],
                     f["evidence"], f["suggestion"] or ""]
            lines.append("| " + " | ".join(str(c).replace("|", "\\|").replace("\n", " ") for c in cells) + " |")
        if len(new) > limit:
            lines.append(f"\n…и ещё {len(new) - limit}. Полный отчёт в артефакте `locqa-report`.")
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")

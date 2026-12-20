"""Command line: locqa check --source intl_ru.arb --target intl_kk.arb --glossary glossary.csv --out report.json"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from . import __version__, glossary, handoff, report
from . import apply as apply_mod
from . import review as review_mod
from .arb import Arb
from .checks import CHECKS, run_checks
from .model import SEVERITIES, Context, Issue


def _auto_refs(source: Path, target: Path) -> list[Path]:
    """Other ARB files next to the target: their text tells a misplaced Uzbek or English line."""
    skip = {source.resolve(), target.resolve()}
    return sorted(p for p in target.parent.glob("*.arb") if p.resolve() not in skip)


def _context(args: argparse.Namespace) -> tuple[Context, list[Path]]:
    source, target = Path(args.source), Path(args.target)
    ref_paths = [Path(p) for p in args.ref] if args.ref else ([] if args.no_auto_refs else _auto_refs(source, target))
    tgt = Arb.load(target)
    refs = [(p, Arb.load(p)) for p in ref_paths]
    if not args.ref:
        # Another file of the target language (intl_kk_fixed.arb next to intl_kk.arb) is not a reference.
        refs = [(p, r) for p, r in refs if r.locale != tgt.locale]
    ref_paths = [p for p, _ in refs]
    ctx = Context(
        source=Arb.load(source),
        target=tgt,
        refs=[r for _, r in refs],
        glossary=glossary.load(args.glossary) if args.glossary else [],
    )
    return ctx, ref_paths


def cmd_check(args: argparse.Namespace) -> int:
    ctx, ref_paths = _context(args)
    only = set(args.only.split(",")) if args.only else None
    if only and only - set(CHECKS):
        raise ValueError(f"неизвестные проверки в --only: {', '.join(sorted(only - set(CHECKS)))}")
    issues = run_checks(ctx, only)
    llm_stats = None
    if args.llm:
        from . import llm
        provider = llm.PROVIDERS[args.llm](model=args.llm_model if args.llm_model != "default" else
                                           ("sonnet" if args.llm == "claude" else None), exe=args.llm_exe)
        if not provider.available():
            raise ValueError(f"не найден {provider.exe}: установите {args.llm} или укажите --llm-exe")
        print(f"Смысловая проверка через {args.llm}" + (f" ({provider.model})" if provider.model else "")
              + f", пакеты по {args.llm_batch} строк, {args.llm_workers} параллельно:", file=sys.stderr)
        # The model sees rule findings at the default threshold whatever --min-confidence says, so
        # the batches and therefore the cache stay the same when only the report threshold changes.
        found, stats = llm.semantic_review(
            ctx, [i for i in issues if i.confidence >= 0.5], provider,
            batch_size=args.llm_batch, workers=args.llm_workers, cache_dir=args.llm_cache,
            max_cost_usd=args.llm_max_cost)
        issues = merge(issues, found)
        llm_stats = stats.to_dict()
        print(f"LLM: {len(found)} находок, ${stats.cost_usd:.2f} "
              f"(${llm_stats['cost_per_1000_strings_usd']:.2f} за 1000 строк), "
              f"из кэша {stats.cached_batches} из {stats.batches} пакетов"
              + (f", ошибок {stats.failed_batches}" if stats.failed_batches else ""), file=sys.stderr)
    partial: dict[str, set[str]] = {}
    if args.extra:
        for path in _extra_files(args.extra):
            origin = _origin(Path(path))
            issues = merge(issues, handoff.load_findings([path], ctx, origin=origin))
            covered = handoff.covered_keys(path)
            if covered is not None:
                partial[origin] = covered
    if args.ensemble:
        from . import ensemble
        issues = ensemble.vote(issues, partial)
    issues = [i for i in issues if i.confidence >= args.min_confidence]
    if args.decisions:
        issues = apply_review(issues, args.decisions)
    if args.baseline:
        known = {(f["key"], f["issue_type"], f["target"])
                 for f in json.loads(Path(args.baseline).read_text(encoding="utf-8"))["findings"]}
        for i in issues:
            i.status = "known" if (i.key, i.to_dict()["issue_type"], i.target) in known else "new"

    data = report.build(ctx, issues, args.min_confidence)
    if llm_stats:
        data["llm"] = llm_stats
    out = Path(args.out)
    report.write_json(data, out)
    if args.summary_md:
        report.write_markdown(data, args.summary_md)
    html = None if args.no_html else Path(args.html or out.with_suffix(".html"))
    if html:
        report.write_html(data, html)

    sev = data["summary"]["by_severity"]
    refs = ", ".join(p.name for p in ref_paths) or "нет"
    print(
        f"{data['summary']['findings']} находок (high {sev['high']}, medium {sev['medium']}, low {sev['low']})"
        + (f", предпочтений носителя по терминам {data['summary']['term_preferences']}" if data['summary']['term_preferences'] else "")
        + "; "
        f"сравнение также с: {refs}\n→ {out}" + (f", {html}" if html else ""),
        file=sys.stderr,
    )
    if args.fail_on != "never":
        worst = SEVERITIES[: SEVERITIES.index(args.fail_on) + 1]
        # With a baseline only new problems fail the build: old debt is visible but does not block.
        if any(i.severity in worst and i.status != "known" for i in issues):
            return 1
    return 0


def _extra_files(paths: list[str]) -> list[str]:
    """A folder stands for its *.jsonl in name order: a saved set of passes replays in sequence."""
    out = []
    for p in map(Path, paths):
        out += [str(f) for f in sorted(p.glob("*.jsonl"))] if p.is_dir() else [str(p)]
    return out


def _origin(path: Path) -> str:
    """One label per independent pass: all chunks of one export are one pass."""
    name = re.sub(r"^\d+_", "", path.name.removesuffix(".jsonl").removesuffix(".result"))  # 03_argon → argon
    if "glossary" in name:
        return "внешняя проверка: глоссарий"
    if name.startswith("chunk_"):
        return "внешняя проверка: пакеты export"
    return f"внешняя проверка: {name}"


def merge(rules: list[Issue], extra: list[Issue]) -> list[Issue]:
    """Outside findings join the rule findings; on the same key and type the rule keeps its
    evidence and takes the outside suggestion when it had none, or always from the glossary pass."""
    by_kt = {(i.key, i.issue_type): i for i in rules}
    out = list(rules)
    for e in extra:
        r = by_kt.get((e.key, e.issue_type))
        if r is None:
            out.append(e)
            by_kt[(e.key, e.issue_type)] = e
            continue
        r.passes |= e.passes
        if r.origin == "rules" and r.confidence < 0.5 <= e.confidence:
            # The rule only had a hint («термина нет»); the reviewer's finding says what is wrong.
            r.evidence, r.severity = e.evidence, e.severity
        if e.suggestion and (r.suggestion is None or "глоссарий" in e.origin):
            # The glossary pass comes last: its fix applies the native speaker's term decisions.
            r.suggestion = e.suggestion
            r.evidence = f"{r.evidence}; {e.evidence}"  # what the fix changes and who proposed it
        if e.confidence < 0.5 and not e.suggestion:
            # The outside reviewer looked and says it is not an error (school «пән» is right there).
            r.confidence = min(r.confidence, e.confidence)
            r.evidence = f"{r.evidence}; {e.evidence}"
        elif e.confidence > r.confidence:
            # A rule's weak hunch confirmed by a reviewer («Необходим Premium Pass» left as is).
            r.confidence = e.confidence
            r.severity = min(r.severity, e.severity, key=SEVERITIES.index)
            r.evidence = f"{r.evidence}; {e.evidence}"
    order = {i.key: n for n, i in enumerate(rules)}
    out.sort(key=lambda i: (SEVERITIES.index(i.severity), -i.confidence, order.get(i.key, 1 << 30)))
    return out


def apply_review(issues: list[Issue], decisions_path: str) -> list[Issue]:
    """A native speaker's verdicts: «не ошибка» removes the finding, any other verdict marks it reviewed."""
    data = json.loads(Path(decisions_path).read_text(encoding="utf-8"))
    verdict = {d["key"]: d["action"] for d in data.get("decisions", []) if d.get("action") != "skip"}
    kept = []
    for i in issues:
        v = verdict.get(i.key)
        if v == "false_positive":
            continue
        if v:
            i.reviewed_by_human = True
        kept.append(i)
    return kept


def cmd_review(args: argparse.Namespace) -> int:
    ctx, _ = _context(args)
    data = json.loads(Path(args.report).read_text(encoding="utf-8"))
    data["findings"] = data["findings"] + data.get("term_preferences", [])  # the native speaker reviews both
    crosscheck = {}
    for path in args.crosscheck or []:
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            if line.strip():
                d = json.loads(line)
                crosscheck[d["key"]] = d
    decided = review_mod.load_decided(args.decisions) if args.decisions else {}
    recheck = json.loads(Path(args.recheck).read_text(encoding="utf-8")) if args.recheck else {}
    kept = sum(d["control"] for d in decided.values())
    control = (review_mod.control_sample(ctx, data["findings"], max(args.control - kept, 0), exclude=set(decided))
               if args.control else [])
    items = review_mod.build_items(ctx, data["findings"], crosscheck, control, auto=args.auto_accept,
                                   decided=decided, recheck=recheck)
    storage = ctx.target.path.name  # stable, so decisions survive a regenerated page
    review_mod.write_html(items, args.out, f"Проверка правок: {ctx.target.path.name}", storage)
    print(f"{len(items)} ключей на проверку → {args.out}", file=sys.stderr)
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    from .review_server import serve
    serve(Path(args.html), Path(args.state_dir), port=args.port)
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    ctx, _ = _context(args)
    issues = [i for i in run_checks(ctx) if i.confidence >= args.min_confidence]
    paths = handoff.export(ctx, issues, args.out_dir, args.chunk_size)
    print(f"{len(paths)} пакетов по {args.chunk_size} строк и terms.tsv → {args.out_dir}", file=sys.stderr)
    return 0


def cmd_apply(args: argparse.Namespace) -> int:
    source, target = Arb.load(args.source), Arb.load(args.target)
    changes = apply_mod.load_decisions(args.decisions)
    problems = apply_mod.preflight(source, target, changes)
    if not problems:
        text = apply_mod.apply_changes(args.target, source, changes)
        problems = apply_mod.verify(target, text, changes)
    if problems:
        print("locqa: исправленный файл не записан:\n  " + "\n  ".join(problems[:20]), file=sys.stderr)
        return 1
    Path(args.out).write_text(text, encoding="utf-8")
    reviewed = sum(c.reviewed_by_human for c in changes)
    print(f"{len(changes)} строк изменено, из них проверено человеком {reviewed} → {args.out}", file=sys.stderr)
    return 0


def cmd_flutter_check(args: argparse.Namespace) -> int:
    from . import flutter
    res = flutter.check(Arb.load(args.source), Arb.load(args.target), keep=Path(args.keep) if args.keep else None)
    if res.renamed_keys:
        names = ", ".join(f"{k} → {v}" for k, v in res.renamed_keys.items())
        print(f"Имена ключей, которые gen-l10n не принимает (для проверки переименованы): {names}", file=sys.stderr)
    print(res.output or "(gen-l10n ничего не вывел)", file=sys.stderr)
    print("flutter gen-l10n: " + ("собирается" if res.ok else "ОШИБКА"), file=sys.stderr)
    return 0 if res.ok else 1


def cmd_translit(args: argparse.Namespace) -> int:
    from . import translit
    arb = Arb.load(args.target)
    latin = translit.transliterate_arb_messages(arb.messages)
    out = {"@@locale": args.locale}
    for k, v in arb.data.items():
        if k == "@@locale":
            continue
        out[k] = latin.get(k, v)
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    long = translit.length_report(arb.messages, latin, ratio=args.ratio)
    if args.report:
        Path(args.report).write_text(json.dumps(long, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{len(latin)} строк в латинице → {args.out}; заметно длиннее кириллицы: {len(long)}"
          + (f" → {args.report}" if args.report else ""), file=sys.stderr)
    return 0


def _add_inputs(c: argparse.ArgumentParser) -> None:
    c.add_argument("--source", required=True, help="исходный ARB (например, intl_ru.arb)")
    c.add_argument("--target", required=True, help="проверяемый ARB (например, intl_kk.arb)")
    c.add_argument("--glossary", help="glossary.csv: ru, kk, en, comment[, avoid]")
    c.add_argument("--ref", action="append", help="другие языковые ARB для сравнения; по умолчанию все *.arb рядом с целевым")
    c.add_argument("--no-auto-refs", action="store_true", help="не подхватывать соседние ARB")
    c.add_argument("--min-confidence", type=float, default=0.5, help="порог уверенности для отчёта (0.5)")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="locqa", description="Проверка качества локализации в ARB-файлах")
    p.add_argument("--version", action="version", version=f"locqa {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    c = sub.add_parser("check", help="найти проблемы перевода и записать отчёт")
    _add_inputs(c)
    c.add_argument("--extra", action="append",
                   help="JSONL с находками внешней проверки (LLM, переводчик) или папка с такими файлами "
                        "(читаются по порядку имён); формат как в report.json. "
                        "Если проверяющий читал только часть строк, чистые отмечаются строкой "
                        "{\"key\": …, \"ok\": true}: тогда его молчание учитывается только на них")
    c.add_argument("--llm", choices=["claude", "codex", "anthropic"],
                   help="смысловая проверка: claude — установленный Claude Code (claude -p), codex — Codex, "
                        "anthropic — Claude API со своим ключом ANTHROPIC_API_KEY (pip install \"locqa[api]\")")
    c.add_argument("--llm-model", default="default",
                   help="модель для --llm (для claude по умолчанию sonnet, для anthropic — claude-opus-5-5)")
    c.add_argument("--llm-batch", type=int, default=150, help="строк в одном запросе (150)")
    c.add_argument("--llm-workers", type=int, default=4, help="запросов параллельно (4)")
    c.add_argument("--llm-cache", default=".locqa-cache", help="кэш ответов: повторный запуск бесплатен и даёт тот же отчёт")
    c.add_argument("--llm-max-cost", type=float, help="остановиться, когда потрачено столько долларов")
    c.add_argument("--llm-exe", help=argparse.SUPPRESS)
    c.add_argument("--ensemble", action="store_true",
                   help="если строки прошли две независимые смысловые проверки (--extra и --llm): совпавшие находки "
                        "получают больше уверенности, одиночные меньше")
    c.add_argument("--decisions", help="decisions.json носителя: убрать «не ошибка», отметить проверенные")
    c.add_argument("--baseline", help="прошлый report.json: его находки помечаются known и не валят CI")
    c.add_argument("--summary-md", help="краткая сводка в Markdown, например в $GITHUB_STEP_SUMMARY")
    c.add_argument("--out", default="report.json", help="куда записать JSON-отчёт")
    c.add_argument("--html", help="куда записать HTML-отчёт (по умолчанию рядом с JSON)")
    c.add_argument("--no-html", action="store_true", help="не писать HTML-отчёт")
    c.add_argument("--only", help="только эти проверки через запятую: " + ", ".join(CHECKS))
    c.add_argument("--fail-on", choices=[*SEVERITIES, "never"], default="never",
                   help="код выхода 1, если есть находки этой серьёзности или выше (для CI)")
    c.set_defaults(func=cmd_check)

    e = sub.add_parser("export", help="выгрузить строки с контекстом для LLM или переводчика")
    _add_inputs(e)
    e.add_argument("--out-dir", required=True, help="папка для пакетов chunk_NN.jsonl и terms.tsv")
    e.add_argument("--chunk-size", type=int, default=600, help="строк в пакете (600)")
    e.set_defaults(func=cmd_export)

    r = sub.add_parser("review", help="страница проверки правок для носителя языка")
    _add_inputs(r)
    r.add_argument("--report", required=True, help="report.json от locqa check")
    r.add_argument("--crosscheck", action="append", help="JSONL второй модели: key, verdict, alternative, comment")
    r.add_argument("--control", type=int, default=0,
                   help="добавить N случайных строк без находок: по ним оценивается доля пропусков")
    r.add_argument("--out", default="review.html", help="куда записать страницу")
    r.add_argument("--auto-accept", action="store_true",
                   help="механические правки (скобки плейсхолдеров, латиница и cp1251 в словах, приписки, термины "
                        "по решениям носителя в глоссарии, строки как уже решённые) собрать в список, который "
                        "носитель подтверждает разом")
    r.add_argument("--decisions", help="decisions.json с решениями, принятыми до пересборки страницы: их ключи и "
                                       "контрольные строки сохраняются, такие же строки получают ту же правку, а "
                                       "правки, которым противоречит правило или новое решение в глоссарии, "
                                       "попадают в «Проверить утром»")
    r.add_argument("--recheck", help="JSON {ключ: {reason, proposal}}: свои вопросы к уже принятым решениям")
    r.set_defaults(func=cmd_review)

    sv = sub.add_parser("serve", help="открыть страницу проверки с сохранением решений на диск")
    sv.add_argument("--html", default="review.html", help="страница от locqa review (перечитывается при каждом запросе)")
    sv.add_argument("--state-dir", required=True, help="папка для review_state.json, decisions.json и журнала")
    sv.add_argument("--port", type=int, default=8765)
    sv.set_defaults(func=cmd_serve)

    tl = sub.add_parser("translit", help="казахский ARB в латиницу по алфавиту 2021 года и проверка длины")
    tl.add_argument("--target", required=True, help="казахский ARB на кириллице")
    tl.add_argument("--out", required=True, help="куда записать ARB на латинице")
    tl.add_argument("--locale", default="kk_Latn", help="@@locale нового файла (kk_Latn)")
    tl.add_argument("--report", help="JSON со строками, которые в латинице стали заметно длиннее")
    tl.add_argument("--ratio", type=float, default=1.15, help="порог удлинения (1.15)")
    tl.set_defaults(func=cmd_translit)

    fc = sub.add_parser("flutter-check", help="собрать пару ARB настоящим flutter gen-l10n")
    fc.add_argument("--source", required=True, help="шаблонный ARB (template-arb-file)")
    fc.add_argument("--target", required=True, help="проверяемый ARB")
    fc.add_argument("--keep", help="собрать проект в этой папке и оставить: там можно самому запустить flutter gen-l10n")
    fc.set_defaults(func=cmd_flutter_check)

    a = sub.add_parser("apply", help="записать принятые правки в ARB, не трогая остальное")
    a.add_argument("--source", required=True, help="исходный ARB: по нему вставляются недостающие ключи")
    a.add_argument("--target", required=True, help="ARB, который исправляем")
    a.add_argument("--decisions", required=True, help="decisions.json со страницы проверки")
    a.add_argument("--out", required=True, help="куда записать исправленный ARB")
    a.set_defaults(func=cmd_apply)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (OSError, ValueError) as e:
        print(f"locqa: {e}", file=sys.stderr)
        return 2

"""Language of the user interface. ARB locales and reviewed text are independent."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar

_language = ContextVar("locqa_language", default="ru")


@contextmanager
def language(code: str):
    """Limit changes to one invocation, including when argparse exits early."""
    if code not in ("ru", "en"):
        raise ValueError(f"Unsupported report language {code!r}")
    token = _language.set(code)
    try:
        yield
    finally:
        _language.reset(token)


def current_language() -> str:
    return _language.get()


def msg(key: str, /, **values: object) -> str:
    ru, en = MESSAGES[key]
    template = en if current_language() == "en" else ru
    return template.format(**values) if values else template


# Only trusted templates go here. Values from ARB files are never parsed as format strings.
MESSAGES = {
    "missing_key": ("ключа нет в целевом файле", "Key missing from the target file"),
    "present_in": (", а в {locales} он есть", ", present in {locales}"),
    "empty_fragment": (
        "перевод пустой; ключ похож на часть фразы, порядок слов мог это оправдать",
        "This translation is empty. Word order may explain a missing phrase fragment",
    ),
    "also_empty": (" ({locales} тоже пустой)", " (also empty in {locales})"),
    "empty_value": ("перевод пустой", "Empty translation"),
    "invalid_icu": ("строка не разбирается как ICU: {error}", "Cannot parse the ICU message. {error}"),
    "missing": ("нет ", "missing "),
    "extra": ("лишние ", "unexpected "),
    "placeholder_diff": ("плейсхолдеры не совпадают с исходником: ", "Placeholder mismatch · "),
    "branch_missing": ("В ветке {path} нет {names}", "Missing {names} in branch {path}"),
    "duplicate_selector": (
        "Форма «{selector}» повторяется в «{name}»",
        "Duplicate selector “{selector}” in “{name}”",
    ),
    "missing_type": ("Не указан тип аргумента «{name}»", "Missing argument type for “{name}”"),
    "broken_choice": ("ICU-форма сломана: {error}", "Invalid ICU choice. {error}"),
    "unknown_forms": ("в «{name}» неизвестные формы: {forms}", "Unknown selectors for “{name}” ({forms})"),
    "missing_other": (
        "в «{name}, {kind}» нет обязательной формы other",
        "“{name}, {kind}” needs an “other” branch",
    ),
    "wrong_kind": (
        "«{name}» в исходнике {source}, в переводе {target}",
        "“{name}” uses {source} in the source and {target} in the translation",
    ),
    "lost_choice": (
        "в исходнике «{name}, {kind}», в переводе форм нет",
        "The translation lost the branches for “{name}, {kind}”",
    ),
    "unexpected_close": ("лишняя «}}» в позиции {pos}", "Unexpected “}}” at position {pos}"),
    "unclosed_brace": ("не закрыта «{»", "Unclosed “{”"),
    "unclosed_placeholder": ("не закрыт плейсхолдер в позиции {pos}", "Unclosed placeholder at position {pos}"),
    "bad_name": ("плохое имя плейсхолдера «{name}»", "Invalid placeholder name “{name}”"),
    "unclosed_argument": ("не закрыт аргумент «{name}»", "Unclosed argument “{name}”"),
    "missing_open": (
        "после «{selector}» в «{name}» ожидалась «{{»",
        "Expected “{{” after “{selector}” in “{name}”",
    ),
    "number": ("числа", "number"),
    "word": ("подставленного слова", "substituted word"),
    "suffix": (
        "после {{{name}}} жёстко стоит «-{tail}», а форма аффикса зависит от последнего звука {what}; переформулировать без аффикса или склонять в коде",
        "The fixed suffix “-{tail}” after {{{name}}} depends on the final sound of the {what}. Rephrase or choose the suffix in code",
    ),
    "particle": (
        "«{phrase}»: после «{word}» нужно «{particle}»",
        "“{phrase}” needs “{particle}” after “{word}”",
    ),
    "harmony": ("сингармонизм вопросительной частицы: ", "Check vowel harmony in the question particle. "),
    "mixed_script": (
        "в «{word}» латинские буквы вместо кириллицы",
        "“{word}” mixes Latin and Cyrillic letters",
    ),
    "encoding": (
        "символы cp1251 вместо казахских букв: ",
        "Windows-1251 characters in place of Kazakh letters. ",
    ),
    "variant_frequency": (
        "«{word}» встречается {count} раз, «{alternative}» — {frequency}",
        "Word counts for “{word}” and “{alternative}” are {count} and {frequency}",
    ),
    "variant_harmony": (
        "в «{word}» нарушен сингармонизм, а слова на «{prefix}…» в файле есть",
        "“{word}” breaks vowel harmony. Compare other words starting with “{prefix}…”",
    ),
    "wrong_term": (
        "«{word}» по глоссарию «{expected}», а в переводе «{found}»",
        "The glossary translates “{word}” as “{expected}”. Found “{found}”",
    ),
    "missing_term": (
        "«{word}» по глоссарию «{expected}», в переводе этого термина нет",
        "The glossary translates “{word}” as “{expected}”. This term is missing",
    ),
    "preferred_term": (
        "; «{variant}» — самый частый вариант в файле ({count} строк), замена — выбор носителя, а не исправление ошибки",
        ". “{variant}” is the most common form ({count} strings). The native reviewer prefers a different term",
    ),
    "inconsistent": (
        "«{word}» в {count} ключах переведено как «{usual}», здесь иначе",
        "“{word}” appears as “{usual}” in {count} keys. Check this variant",
    ),
    "borrowed": (
        "перевод совпадает с переводом ключа {key} («{source}»), хотя исходники о разном",
        "Same translation as {key} (“{source}”) despite different source meanings",
    ),
    "apostrophe": (
        "в oʻ/gʻ стоит {shown}, а во всём файле «{house}» (U+{code:04X})",
        "oʻ/gʻ uses {shown}. This file usually uses “{house}” (U+{code:04X})",
    ),
    "cyrillic": ("строка написана кириллицей", "This line uses Cyrillic"),
    "cyrillic_inside": ("кириллица внутри латинского текста: {words}", "Cyrillic inside Latin text ({words})"),
    "expected_latin": (
        "{reason}, а {locale} пишется латиницей",
        "{reason}. Expected Latin script for {locale}",
    ),
    "loanword": (
        "слово «{word}» совпадает с русским; может быть заимствованием",
        "“{word}” matches the Russian source. It may be a loanword",
    ),
    "matching_source": ("строка дословно совпадает с русской", "Exact match with the Russian source"),
    "russian_words": ("русские слова: ", "Russian words include "),
    "unseen_words": ("в других переводах не встречаются: ", "Absent from other translations in this file — "),
    "matching_reference": (
        "перевод совпадает со строкой из {reference}",
        "Translation matches the string in {reference}",
    ),
    "latin_script": (
        "строка целиком латиницей, хотя {locale} пишется кириллицей; {guess}",
        "The whole line uses Latin script. Expected Cyrillic for {locale}. {guess}",
    ),
    "intentional_logo": (
        "; возможно, название события оставлено намеренно",
        ". The event name may be intentional",
    ),
    "russian": ("русский", "Russian"),
    "uzbek": ("узбекский", "Uzbek"),
    "english": ("английский", "English"),
    "likely_language": ("текст похож на {language}", "The text looks like {language}"),
    "romance": ("похоже на португальский или испанский", "Possibly Portuguese or Spanish"),
    "maybe_uzbek": ("похоже на узбекский", "Possibly Uzbek"),
    "maybe_english": ("похоже на английский", "Possibly English"),
    "undetected": ("язык не распознан", "Language unknown"),
    "key_hint": ("ключ похож на ", "the key suggests "),
    "button": ("кнопку", "a button"),
    "tab": ("вкладку", "a tab"),
    "heading": ("заголовок или подпись", "a heading or caption"),
    "ui_element": ("в описании ключа элемент интерфейса", "the description mentions a UI element"),
    "upper": ("заглавными", "all caps"),
    "capitalized": ("с заглавной", "an initial capital"),
    "lower": ("со строчной", "an initial lowercase letter"),
    "case": (
        "регистр не как в русском исходнике (там {style}); ориентир — русский",
        "Capitalization differs from the Russian source ({style})",
    ),
    "padding": (
        "{length} {chars} против {source} в исходнике: в конце приписка «{tail}», такая же есть ещё в нескольких коротких строках",
        "{length} {chars} versus {source} in the source. The same ending “{tail}” appears in other short strings",
    ),
    "short_ui": ("короткая строка интерфейса", "short UI string"),
    "longer": (
        "{length} {chars} против {source} в исходнике, {kind}",
        "{length} {chars} versus {source} in the source, {kind}",
    ),
    "english_length": ("; английский тоже {length}", ". The English version also has {length} characters"),
    "duplicate_decision": ("{key}: два решения на один ключ", "{key} has two decisions"),
    "stale_decision": (
        "{key}: перевод изменился после проверки, решение устарело",
        "{key} changed after review. Please review it again",
    ),
    "already_applied": ("{key}: правка уже применена к этому файлу", "{key} already contains this change"),
    "source_key_missing": ("{key}: ключа нет в исходнике", "{key} is missing from the source"),
    "invalid_edit": ("{key}: правка не разбирается как ICU: {error}", "{key} has invalid ICU syntax. {error}"),
    "invalid_placeholders": (
        "{key}: в правке плейсхолдеры {actual} вместо {expected}",
        "{key} contains {actual} instead of {expected}",
    ),
    "invalid_branch": ("{key} · {detail}", "{key} · {detail}"),
    "invalid_tags": (
        "{key}: в правке не совпадают теги разметки с исходником",
        "Markup tags in {key} differ from the source",
    ),
    "invalid_json": ("файл не разбирается как JSON: {error}", "Invalid JSON. {error}"),
    "not_written": ("{key}: значение не записалось", "{key} was not written"),
    "missing_stamp": ("{key}: нет отметки x-locqa", "{key} has no x-locqa marker"),
    "no_decision": ("{key}: изменился без решения", "{key} changed without a review decision"),
    "invalid_finding": (
        "{path}:{line}: неизвестный ключ или тип: {key!r}, {kind!r}",
        "{path}:{line} unknown key or issue type ({key!r}, {kind!r})",
    ),
    "missing_flutter": ("flutter не найден в PATH", "Cannot find flutter on PATH"),
    "serving": (
        "Страница проверки: http://{host}:{port}/  решения пишутся в {directory}",
        "Review at http://{host}:{port}/  Decisions go to {directory}",
    ),
    "unknown_checks": ("неизвестные проверки в --only: {checks}", "Unknown checks in --only ({checks})"),
    "missing_executable": (
        "не найден {exe}: установите {provider} или укажите --llm-exe",
        "Cannot find {exe}. Install {provider} or set --llm-exe",
    ),
    "model": ("Смысловая проверка через {provider}", "Semantic review with {provider}"),
    "batch_info": (
        ", пакеты по {batch} строк, {workers} параллельно:",
        ", {batch} strings per batch, {workers} workers",
    ),
    "model_summary": (
        "LLM: {count} находок, ${cost:.2f} (${per_thousand:.2f} за 1000 строк), из кэша {cached} из {batches} пакетов",
        "LLM found {count} issues for ${cost:.2f} (${per_thousand:.2f} per 1,000 strings), {cached} of {batches} batches cached",
    ),
    "failed_batches": (", ошибок {count}", ", {count} failures"),
    "none": ("нет", "none"),
    "summary": (
        "{count} находок (high {high}, medium {medium}, low {low})",
        "Findings {count} (high {high}, medium {medium}, low {low})",
    ),
    "preference_count": (", предпочтений носителя по терминам {count}", ", {count} terminology preferences"),
    "references": ("; сравнение также с: {refs}\n→ {output}", ". Reference files · {refs}\n→ {output}"),
    "review_ready": ("{count} ключей на проверку → {path}", "Keys for review · {count} → {path}"),
    "export_ready": (
        "{count} пакетов по {size} строк и terms.tsv → {path}",
        "Exported {count} batches of up to {size} strings and terms.tsv → {path}",
    ),
    "apply_error": (
        "locqa: исправленный файл не записан:\n  ",
        "locqa could not write the corrected file.\n  ",
    ),
    "applied": (
        "{count} строк изменено, из них проверено человеком {reviewed} → {path}",
        "Changed {count} strings, {reviewed} reviewed by a human → {path}",
    ),
    "flutter_names": (
        "Имена ключей, которые gen-l10n не принимает (для проверки переименованы): {names}",
        "Keys renamed for the gen-l10n check ({names})",
    ),
    "flutter_no_output": ("(gen-l10n ничего не вывел)", "(gen-l10n produced no output)"),
    "success": ("собирается", "passed"),
    "failed": ("ОШИБКА", "failed"),
    "translit_summary": (
        "{count} строк в латинице → {path}; заметно длиннее кириллицы: {longer}",
        "Transliterated {count} strings → {path}. Significantly longer than the Cyrillic text — {longer}",
    ),
    "source_help": ("исходный ARB (например, intl_ru.arb)", "Source ARB file, e.g. intl_en.arb"),
    "target_help": ("проверяемый ARB (например, intl_kk.arb)", "Translation to check, e.g. intl_de.arb"),
    "ref_help": (
        "другие языковые ARB для сравнения; по умолчанию все *.arb рядом с целевым",
        "Reference ARB files. Defaults to other *.arb files next to the target",
    ),
    "no_ref_help": ("не подхватывать соседние ARB", "Ignore neighboring ARB files"),
    "min_confidence_help": ("порог уверенности для отчёта (0.5)", "Minimum confidence for the report (0.5)"),
    "description": ("Проверка качества локализации в ARB-файлах", "Check Flutter ARB translations"),
    "check_help": ("найти проблемы перевода и записать отчёт", "Find translation issues and write a report"),
    "extra_help": (
        "JSONL с находками внешней проверки (LLM, переводчик) или папка с такими файлами (читаются по порядку имён); формат как в report.json. Если проверяющий читал только часть строк, чистые отмечаются строкой {\"key\": …, \"ok\": true}: тогда его молчание учитывается только на них",
        "JSONL findings from a reviewer or a directory of JSONL files sorted by name. Mark reviewed clean strings with {\"key\": …, \"ok\": true} for partial passes",
    ),
    "llm_help": (
        "смысловая проверка: claude — установленный Claude Code (claude -p), codex — Codex, anthropic — Claude API со своим ключом ANTHROPIC_API_KEY (pip install \"locqa[api]\")",
        "Optional semantic review via a local Claude Code or Codex CLI, or the Anthropic API (requires locqa[api] and ANTHROPIC_API_KEY)",
    ),
    "model_help": (
        "модель для --llm (для claude по умолчанию sonnet, для anthropic — claude-opus-5-5)",
        "Override the model selected by --llm",
    ),
    "batch_help": ("строк в одном запросе (150)", "Strings per request (150)"),
    "workers_help": ("запросов параллельно (4)", "Concurrent requests (4)"),
    "cache_help": (
        "кэш ответов: повторный запуск бесплатен и даёт тот же отчёт",
        "Cache directory for model replies",
    ),
    "cost_help": ("остановиться, когда потрачено столько долларов", "Stop after reaching this cost in USD"),
    "ensemble_help": (
        "если строки прошли две независимые смысловые проверки (--extra и --llm): совпавшие находки получают больше уверенности, одиночные меньше",
        "Adjust confidence based on agreement between independent review passes",
    ),
    "decisions_help": (
        "decisions.json носителя: убрать «не ошибка», отметить проверенные",
        "Apply human decisions from decisions.json and hide dismissed findings",
    ),
    "baseline_help": (
        "прошлый report.json: его находки помечаются known и не валят CI",
        "Mark issues from this previous report as known and exclude them from CI failures",
    ),
    "markdown_help": (
        "краткая сводка в Markdown, например в $GITHUB_STEP_SUMMARY",
        "Write a Markdown summary, e.g. for $GITHUB_STEP_SUMMARY",
    ),
    "output_help": ("куда записать JSON-отчёт", "JSON report path"),
    "html_help": (
        "куда записать HTML-отчёт (по умолчанию рядом с JSON)",
        "HTML report path (defaults to the JSON file with an .html extension)",
    ),
    "no_html_help": ("не писать HTML-отчёт", "Skip the HTML report"),
    "only_help": ("только эти проверки через запятую: ", "Comma-separated checks from this list — "),
    "fail_help": (
        "код выхода 1, если есть находки этой серьёзности или выше (для CI)",
        "Exit with code 1 if a new finding meets or exceeds this severity",
    ),
    "export_help": (
        "выгрузить строки с контекстом для LLM или переводчика",
        "Export strings and context for a translator or model",
    ),
    "dir_help": ("папка для пакетов chunk_NN.jsonl и terms.tsv", "Directory for chunk_NN.jsonl and terms.tsv"),
    "chunk_help": ("строк в пакете (600)", "Strings per chunk (600)"),
    "review_help": (
        "страница проверки правок для носителя языка",
        "Build the Russian-language review page for a native speaker",
    ),
    "report_help": ("report.json от locqa check", "JSON report from locqa check"),
    "crosscheck_help": (
        "JSONL второй модели: key, verdict, alternative, comment",
        "Second review in JSONL with key, verdict, alternative and comment",
    ),
    "control_help": (
        "добавить N случайных строк без находок: по ним оценивается доля пропусков",
        "Add a sample of N strings without findings to estimate missed issues",
    ),
    "review_page_help": ("куда записать страницу", "Output page path"),
    "accept_help": (
        "механические правки (скобки плейсхолдеров, латиница и cp1251 в словах, приписки, термины по решениям носителя в глоссарии, строки как уже решённые) собрать в список, который носитель подтверждает разом",
        "Group mechanical fixes for batch approval by a native speaker",
    ),
    "review_state_help": (
        "decisions.json с решениями, принятыми до пересборки страницы: их ключи и контрольные строки сохраняются, такие же строки получают ту же правку, а правки, которым противоречит правило или новое решение в глоссарии, попадают в «Проверить утром»",
        "Keep earlier decisions and control strings from decisions.json when rebuilding the page",
    ),
    "recheck_help": (
        "JSON {ключ: {reason, proposal}}: свои вопросы к уже принятым решениям",
        "JSON mapping reviewed keys to a reason and a proposal for another review",
    ),
    "serve_help": (
        "открыть страницу проверки с сохранением решений на диск",
        "Open the review page and save decisions to disk",
    ),
    "serve_html_help": (
        "страница от locqa review (перечитывается при каждом запросе)",
        "HTML from locqa review, read again on each request",
    ),
    "state_dir_help": (
        "папка для review_state.json, decisions.json и журнала",
        "Directory for review_state.json, decisions.json and the log",
    ),
    "translit_help": (
        "казахский ARB в латиницу по алфавиту 2021 года и проверка длины",
        "Convert Kazakh ARB to the 2021 Latin alphabet and compare lengths",
    ),
    "cyrillic_help": ("казахский ARB на кириллице", "Kazakh ARB in Cyrillic"),
    "latin_help": ("куда записать ARB на латинице", "Output path for the Latin-script file"),
    "locale_help": ("@@locale нового файла (kk_Latn)", "New @@locale (kk_Latn)"),
    "length_help": (
        "JSON со строками, которые в латинице стали заметно длиннее",
        "Write a JSON report of strings that grew substantially",
    ),
    "ratio_help": ("порог удлинения (1.15)", "Length ratio threshold (1.15)"),
    "flutter_help": (
        "собрать пару ARB настоящим flutter gen-l10n",
        "Run flutter gen-l10n on a pair of ARB files",
    ),
    "template_help": ("шаблонный ARB (template-arb-file)", "Template ARB (template-arb-file)"),
    "flutter_target_help": ("проверяемый ARB", "Target ARB"),
    "keep_help": (
        "собрать проект в этой папке и оставить: там можно самому запустить flutter gen-l10n",
        "Keep the project in this directory to rerun flutter gen-l10n",
    ),
    "apply_help": (
        "записать принятые правки в ARB, не трогая остальное",
        "Apply approved changes to an ARB file",
    ),
    "apply_source_help": (
        "исходный ARB: по нему вставляются недостающие ключи",
        "Source ARB for inserting missing keys",
    ),
    "apply_target_help": ("ARB, который исправляем", "Target ARB to update"),
    "apply_decisions_help": ("decisions.json со страницы проверки", "decisions.json from the review page"),
    "fixed_help": ("куда записать исправленный ARB", "Output path for the corrected ARB"),
    "language_help": (
        "язык справки и отчётов (LOCQA_LANG, по умолчанию ru)",
        "Help and report language (LOCQA_LANG, default ru)",
    ),
    "type_untranslated": ("нет перевода", "Missing translation"),
    "type_same_as_source": ("как в исходнике", "Same as source"),
    "type_placeholder_mismatch": ("плейсхолдеры", "Placeholders"),
    "type_plural_mismatch": ("плюралы", "Plural and select"),
    "type_glossary_violation": ("глоссарий", "Glossary"),
    "type_length_overflow": ("длина", "Length"),
    "type_machine_translation_suspect": ("машинный перевод", "Possible mistranslation"),
    "type_inconsistent_term": ("разнобой терминов", "Inconsistent term"),
    "type_suffix_harmony": ("аффикс после плейсхолдера", "Suffix harmony"),
    "type_orthography": ("орфография", "Spelling"),
    "type_wrong_language": ("чужой язык", "Wrong language"),
    "type_case_mismatch": ("регистр", "Letter case"),
    "duplicates": ("Повторяющиеся ключи", "Duplicate keys"),
    "dup_note": (
        "Значения различаются у {count} ключей. Flutter использует последнее значение каждого ключа.",
        "{count} keys have conflicting values. Flutter uses the last value for each key.",
    ),
    "key": ("Ключ", "Key"),
    "occurrences": ("Раз", "Count"),
    "used": ("В приложении", "Shown in the app"),
    "unused": ("Не используется", "Unused"),
    "preferences": ("Термины по выбору носителя", "Terminology preferences"),
    "preference_note": (
        "Носитель выбрал другой вариант частого термина. В число ошибок эти правки не входят.",
        "A native reviewer preferred a different term. These suggestions are excluded from the finding count.",
    ),
    "source": ("Исходник", "Source"),
    "target": ("Перевод", "Translation"),
    "why": ("Почему", "Evidence"),
    "suggestion": ("Предложение", "Suggestion"),
    "empty": ("(пусто)", "(empty)"),
    "confidence": ("уверенность", "confidence"),
    "human": ("проверено человеком", "reviewed by a human"),
    "keys": ("Ключи исходника", "Source keys"),
    "findings": ("Находки", "Findings"),
    "title": ("{target} и {source}", "{target} vs {source}"),
    "locale": ("Локаль", "Locale"),
    "threshold": ("Порог уверенности", "Minimum confidence"),
    "search": ("Поиск по ключу и тексту", "Search keys and text"),
    "visible": ("Показано", "Showing"),
    "reset": ("Сбросить фильтры", "Reset filters"),
    "no_hits": ("По этим фильтрам ничего не найдено.", "No matches. Try a different filter."),
    "clean": ("При этом пороге замечаний нет.", "No findings at this threshold."),
    "type": ("Тип", "Type"),
    "severity": ("Серьёзность", "Severity"),
    "new_count": ("**{count}** новых находок", "New findings **{count}**"),
    "total_count": ("**{count}** находок", "Findings **{count}**"),
    "known_count": (", {count} известных из baseline", ", known from baseline {count}"),
    "remaining": (
        "…и ещё {count}. Полный отчёт в артефакте `locqa-report`.",
        "{count} more. See the `locqa-report` artifact for the full report.",
    ),
    "new": ("новая", "new"),
    "known": ("из baseline", "known"),
    "tools": ("Фильтры", "Filters"),
    "model_error": ("пакет {number}: {error}", "Batch {number} · {error}"),
    "batch_error": ("  пакет {number}/{total}: ошибка: {error}", "  Batch {number}/{total} failed · {error}"),
    "batch_done": ("  пакет {number}/{total}: {count} находок", "  Batch {number}/{total} · findings {count}"),
    "cached": (" (из кэша)", " (cached)"),
}

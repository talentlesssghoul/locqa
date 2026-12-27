# locqa

**Catch a missing placeholder before every player gets called “name”.**

locqa checks Flutter ARB translations offline. Compare any two locales, with extra checks for Kazakh and Uzbek. Python 3.10+ and the standard library are enough to run the rules.

[Русский](README.ru.md) · [Read the walkthrough](examples/greeting/README.md) · [CI example](#add-it-to-ci)

## See a real failure

```sh
git clone https://github.com/talentlesssghoul/locqa.git
cd locqa
PYTHONPATH=src python3 examples/greeting/replay.py
```

The demo checks three invented strings and writes reports to a new `greeting-reports/` directory. Open `before.html` to try the filters. No Flutter install, API key or server required.

| Check | CI exit code | Findings | What Mira sees |
| --- | --- | --- | --- |
| Braces missing | 1 | 1 | name, deine Belohnung! |
| Same file, known issue | 0 | 1 | name, deine Belohnung! |
| Braces restored | 0 | 0 | Mira, deine Belohnung! |

[![A real English locqa report. The reward is missing {name} and the suggested translation restores the braces.](examples/greeting/preview.png)](examples/greeting/README.md)

## Check your own files

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
locqa check --lang en --source examples/greeting/intl_en.arb \
  --target examples/greeting/intl_de.arb --out report.json --fail-on high
```

This example deliberately exits with code 1. The report still gets written. Substitute your two files to check a real translation. Add `--summary-md summary.md` for a pull request summary.

Use `--lang en` before or after the command, or set `LOCQA_LANG=en` for the session. The flag takes precedence. Russian remains the default. The language applies to help, built-in rule explanations, HTML reports and Markdown summaries. ARB values, supplied reviewer comments and suggestions keep their original text. The native-speaker review page and model instructions remain in Russian.

## What it checks

| Issue type | What it means |
| --- | --- |
| `placeholder_mismatch` | A `{placeholder}` is missing, renamed or lost its braces |
| `plural_mismatch` | A broken or incomplete `plural` or `select` |
| `untranslated`, `same_as_source` | An empty string or one copied from the source |
| `wrong_language` | The string matches another language's file or uses the wrong script |
| `length_overflow` | Text much longer than the source where the key looks like a button, tab or title |
| `glossary_violation`, `inconsistent_term` | A known wrong term, or a term translated differently elsewhere in the file |
| `suffix_harmony` | A Kazakh ending glued to a placeholder, as in `{name}-ға`, which is wrong for many names |
| `orthography` | Mixed alphabets inside a word, wrong Kazakh letters, letter case that differs from the source |
| `machine_translation_suspect` | Wrong meaning. Needs the optional model review or a human |

## A missing name in just one branch

These two messages have the same set of placeholders. Only guests lose their name.

```text
{role, select, staff{Hi {name}} other{Welcome {name}}}
{role, select, staff{Сәлем, {name}} other{Қош келдіңіз, name}}
```

`locqa check --lang en` reports `Missing {name} in branch role=other`. The check pairs explicit matching selectors, follows nested choices and accepts a placeholder moved outside the choice. When a variable controls several choices at the same level, locqa checks each for invalid forms but skips ambiguous branch pairing. The same safeguards run before `locqa apply` writes changes.

## Add it to CI

```yaml
- uses: talentlesssghoul/locqa@v1
  with:
    source: lib/l10n/intl_en.arb
    target: lib/l10n/intl_kk.arb
    baseline: l10n/locqa-baseline-kk.json
    fail-on: high
```

`baseline` is optional. Pass an earlier `report.json` to fail only on new findings at the selected severity. See the [full workflow](examples/github-workflow.yml).

The existing `v1` tag predates the language option. For English output, pin the action to a reviewed commit containing the `language` input from [action.yml](action.yml) and set `language: en` in `with`.

## Optional model review

Rules cannot judge meaning. Add `--llm claude` or `--llm codex` to use a command-line agent you already have, or install `.[api]` and use `--llm anthropic` with your own key. This sends your strings to that provider and can cost money. `--llm-max-cost 5` stops the run at five dollars where the provider reports a price. Codex does not.

A fluent speaker should still make the final call. `locqa review` builds a page for that, and `locqa apply` writes the accepted edits back to the ARB file.

## Kazakh endings in Dart

The [`dart/`](dart/) package picks the right ending for a player name, so `Арман` becomes `Арманға` and `Серік` becomes `Серікке`.

## Found a string it missed?

Open an [issue](https://github.com/talentlesssghoul/locqa/issues) with two invented ARB strings, the language pair and the result you expected. Please leave private strings and client names out.

Run the tests with `pip install -e ".[dev]"` and `python -m pytest -q`. MIT license.

Built by [Talentless Studio](https://talentless.studio/).

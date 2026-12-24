# locqa

**Your game should greet Аян. One translation greets every player as "name".**

Lose the braces around `{name}` and `flutter gen-l10n` still builds: without them the word is ordinary text. locqa reads your ARB files and catches this before release. It works on any pair of ARB files and has extra rules for Kazakh and Uzbek.

[Документация на русском](README.ru.md)

## Try it

Python 3.10 or newer. The rules run offline and need no API key.

```bash
git clone https://github.com/talentlesssghoul/locqa.git && cd locqa
python3 -m venv .venv && source .venv/bin/activate
pip install -e .

mkdir demo && cd demo
echo '{"reward": "{name}, your reward!", "coins": "Coins: {count}"}' > en.arb
echo '{"reward": "name, deine Belohnung!", "coins": "Münzen: {count}"}' > de.arb
locqa check --source en.arb --target de.arb --out report.json --fail-on high
```

The command exits with code 1 and writes `report.json` and `report.html`. The finding looks like this, with some fields left out:

```json
{
  "key": "reward",
  "issue_type": "placeholder_mismatch",
  "severity": "high",
  "suggestion": "{name}, deine Belohnung!"
}
```

Put the braces back, run it again and the exit code is 0.

**Current limitation.** Command help, explanations and the HTML report are in Russian. Issue types, severities and JSON field names are in English.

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

## Add it to CI

```yaml
- uses: talentlesssghoul/locqa@v1
  with:
    source: lib/l10n/intl_en.arb
    target: lib/l10n/intl_kk.arb
    baseline: l10n/locqa-baseline-kk.json
    fail-on: high
```

`baseline` is optional. Pass an earlier `report.json` and the build fails only on new problems. See the [full workflow](examples/github-workflow.yml).

## Optional model review

Rules cannot judge meaning. Add `--llm claude` or `--llm codex` to use a command-line agent you already have, or install `.[api]` and use `--llm anthropic` with your own key. This sends your strings to that provider and can cost money. `--llm-max-cost 5` stops the run at five dollars where the provider reports a price. Codex does not.

A fluent speaker should still make the final call. `locqa review` builds a page for that, and `locqa apply` writes the accepted edits back to the ARB file.

## Kazakh endings in Dart

The [`dart/`](dart/) package picks the right ending for a player name, so `Арман` becomes `Арманға` and `Серік` becomes `Серікке`.

## Found a string it missed?

Open an [issue](https://github.com/talentlesssghoul/locqa/issues) with two invented ARB strings, the language pair and the result you expected. Please leave private strings and client names out.

Run the tests with `pip install -e ".[dev]"` and `python -m pytest -q`. MIT license.

Built by [Talentless Studio](https://talentless.studio/).

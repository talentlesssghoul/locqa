"""User-interface choices should never change a translation or a release decision."""

import ast
import json
from pathlib import Path
from string import Formatter

import pytest

from locqa import i18n
from locqa.cli import main
from locqa.model import ISSUE_TYPES

FIX = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    monkeypatch.delenv("LOCQA_LANG", raising=False)


def pair(directory):
    source, target = directory / "intl_en.arb", directory / "intl_de.arb"
    source.write_text('{"greet":"Hello {name}!", "ok":"Coins: {n}"}', encoding="utf-8")
    target.write_text('{"greet":"Hallo name!", "ok":"Münzen: {n}"}', encoding="utf-8")
    return ["--source", str(source), "--target", str(target), "--no-auto-refs", "--fail-on", "high"]


def test_localized_output_and_cross_language_baseline(tmp_path, capsys):
    args = pair(tmp_path)
    en, ru = tmp_path / "en.json", tmp_path / "ru.json"
    md = tmp_path / "summary.md"
    assert main(["check", "--lang", "en", *args, "--out", str(en), "--summary-md", str(md)]) == 1
    assert "Findings 1" in capsys.readouterr().err
    report = json.loads(en.read_text(encoding="utf-8"))
    [issue] = report["findings"]
    assert issue["issue_type"] == "placeholder_mismatch"
    assert "missing {name}" in issue["evidence"]
    assert issue["suggestion"] == "Hallo {name}!"
    html = en.with_suffix(".html").read_text(encoding="utf-8")
    assert '<html lang="en">' in html and "Placeholders" in html and "Search keys" in html
    assert "Evidence" in md.read_text(encoding="utf-8")
    assert main(["check", *args, "--out", str(ru), "--baseline", str(en)]) == 0
    assert "находок" in capsys.readouterr().err
    [previous] = json.loads(ru.read_text(encoding="utf-8"))["findings"]
    assert previous["status"] == "known" and "нет {name}" in previous["evidence"]
    assert '<html lang="ru">' in ru.with_suffix(".html").read_text(encoding="utf-8")
    assert i18n.current_language() == "ru"


@pytest.mark.parametrize("command", ["", "check", "export", "review", "serve", "apply", "translit", "flutter-check"])
def test_help_and_restoration(command, capsys):
    args = [command] if command else []
    with pytest.raises(SystemExit) as exit_info:
        main(["--lang", "en", *args, "--help"])
    assert exit_info.value.code == 0
    assert "Help and report language" in capsys.readouterr().out
    assert i18n.current_language() == "ru"


def test_cli_overrides_environment_and_rejects_unknown_language(tmp_path, monkeypatch, capsys):
    args = ["check", *pair(tmp_path), "--out", str(tmp_path / "r.json"), "--no-html"]
    monkeypatch.setenv("LOCQA_LANG", "en")
    assert main(args) == 1
    assert "Findings 1" in capsys.readouterr().err
    assert main(["--lang=ru", *args]) == 1
    assert "находок" in capsys.readouterr().err
    assert main([*args, "--only", "missing-check"]) == 2
    assert "Unknown checks" in capsys.readouterr().err
    with pytest.raises(SystemExit) as error:
        main([*args, "--lang", "de"])
    assert error.value.code == 2
    monkeypatch.setenv("LOCQA_LANG", "invalid")
    with pytest.raises(SystemExit):
        main(args)
    assert main([*args, "--lang", "en"]) == 1


@pytest.mark.parametrize("target", ["kk", "uz", "en"])
def test_changing_the_label_language_preserves_rule_results(tmp_path, target):
    outputs = []
    for language in ("ru", "en"):
        path = tmp_path / f"{language}.json"
        main([
            "check", "--lang", language, "--source", str(FIX / "intl_ru.arb"),
            "--target", str(FIX / f"intl_{target}.arb"), "--glossary", str(FIX / "glossary.csv"),
            "--min-confidence", "0", "--out", str(path),
        ])
        data = json.loads(path.read_text(encoding="utf-8"))
        del data["generated_at"]
        for item in data["findings"] + data.get("term_preferences", []):
            assert item.pop("evidence")
        outputs.append(data)
    assert outputs[0] == outputs[1]


def test_clean_report_and_duplicate_values_are_separate(tmp_path):
    args = pair(tmp_path)
    (tmp_path / "intl_de.arb").write_text(
        '{"greet":"<old>", "greet":"Hallo {name}!", "ok":"Münzen: {n}"}', encoding="utf-8"
    )
    assert main(["check", "--lang", "en", *args, "--out", str(tmp_path / "r.json")]) == 0
    html = (tmp_path / "r.html").read_text(encoding="utf-8")
    assert "Duplicate keys" in html and "No findings" in html
    assert "&lt;old&gt;" in html and "<old>" not in html
    assert "<script>" not in html


def test_templates_match_call_sites_and_formatter_arguments():
    # A typo in a rarely used branch should fail a test before a user opens that report.
    for kind in ISSUE_TYPES:
        assert "type_" + kind in i18n.MESSAGES
    for path in Path(i18n.__file__).parent.rglob("*.py"):
        root = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(root):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name) or node.func.id != "msg":
                continue
            if not isinstance(node.args[0], ast.Constant):
                continue
            name = node.args[0].value
            for template in i18n.MESSAGES[name]:
                assert template
                if node.keywords and all(k.arg for k in node.keywords):
                    fields = {key for _, key, _, _ in Formatter().parse(template) if key}
                    assert fields == {k.arg for k in node.keywords}, name

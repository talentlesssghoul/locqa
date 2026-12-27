"""A valid fallback elsewhere in the message must not hide a broken choice."""

import json

import pytest

from locqa import icu
from locqa.arb import Arb
from locqa.checks import run_checks
from locqa.cli import main
from locqa.i18n import language
from locqa.model import Context


def check(source, target):
    ctx = Context(Arb(None, [("ticket", source)], "en"), Arb(None, [("ticket", target)], "kk"))
    with language("en"):
        return run_checks(ctx, only={"plurals", "placeholders"})


@pytest.mark.parametrize("kind, selector", [("select", "member"), ("plural", "one"), ("plural", "=1")])
def test_duplicate_selector_must_not_overwrite_the_first_branch(kind, selector):
    text = "{n, " + kind + ", " + selector + "{First} " + selector + "{Second} other{OK}}"
    with language("en"), pytest.raises(icu.IcuError, match="Duplicate selector") as err:
        icu.parse(text)
    assert selector in str(err.value)


def test_empty_other_is_not_a_missing_other():
    nodes = icu.parse("A{n, plural, one{one} other{}}B")
    assert icu.plain_text(nodes) == "AB"
    assert icu.plain_text(icu.parse("{n, plural, one{only}}")) == "only"


@pytest.mark.parametrize("broken", ["{name, }", "{name, , other{value}}"])
def test_empty_argument_type_is_rejected(broken):
    [issue] = check("Hello {name}", broken)
    assert issue.issue_type == "placeholder_mismatch"
    assert "Missing argument type" in issue.evidence


def test_a_later_choice_does_not_mask_a_missing_other():
    src = "{role, select, staff{{n, plural, one{one} other{many}}} other{{n, plural, other{many}}}}"
    tgt = "{role, select, staff{{n, plural, one{бір}}} other{{n, plural, other{көп}}}}"
    [issue] = check(src, tgt)
    assert issue.issue_type == "plural_mismatch"
    assert "other" in issue.evidence and "n, plural" in issue.evidence


SOURCE = "{role, select, staff{Hi {name}} other{Welcome {name}}}"
BROKEN = "{role, select, staff{Сәлем, {name}} other{Қош келдіңіз, name}}"


def test_branch_specific_loss_in_report_and_exit_status(tmp_path):
    source = tmp_path / "intl_en.arb"
    target = tmp_path / "intl_kk.arb"
    out = tmp_path / "report.json"
    source.write_text(json.dumps({"hello": SOURCE}), encoding="utf-8")
    target.write_text(json.dumps({"hello": BROKEN}), encoding="utf-8")
    args = ["check", "--source", str(source), "--target", str(target), "--no-auto-refs",
            "--only", "placeholders", "--out", str(out), "--fail-on", "high"]
    for locale in ("en", "ru"):
        assert main([*args, "--lang", locale]) == 1
        [finding] = json.loads(out.read_text(encoding="utf-8"))["findings"]
        assert finding["issue_type"] == "placeholder_mismatch"
        assert "role=other" in finding["evidence"] and "{name}" in finding["evidence"]
        assert not finding.get("suggestion")  # do not blindly rewrite every branch
    target.write_text(json.dumps({"hello": BROKEN.replace(", name", ", {name}")}), encoding="utf-8")
    assert main(args) == 0


def test_nested_choice_includes_the_full_path():
    src = "{n, plural, one{" + SOURCE + "} other{{name}}}"
    tgt = "{n, plural, one{" + BROKEN + "} other{{name}}}"
    [issue] = check(src, tgt)
    assert "n=one / role=other" in issue.evidence


def test_shared_argument_may_move_outside_a_choice():
    assert not check(SOURCE, "{name}, {role, select, staff{сәлем} other{қош келдіңіз}}")
    assert not check(SOURCE, "{role, select, staff{{name}} other{қош келдіңіз}} {name}")


def test_plural_categories_can_differ_and_count_can_move():
    src = "{n, plural, one{one item} other{{n} items}}"
    assert not check(src, "{n, plural, other{зат}}")
    assert not check(src, "{n} зат")


def test_repeated_choice_is_not_paired_by_order():
    a = "{role, select, staff{{name}} other{A}}"
    b = "{role, select, staff{B} other{{name}}}"
    assert not check(a + b, b + a)


@pytest.mark.parametrize("value", [BROKEN, "{role, select, staff{Сәлем, {name}}}"])
def test_apply_rejects_a_broken_branch_before_writing(tmp_path, value):
    source, target, decisions, out = [tmp_path / name for name in
                                     ("intl_en.arb", "intl_kk.arb", "decisions.json", "out.arb")]
    source.write_text(json.dumps({"ticket": SOURCE}), encoding="utf-8")
    target.write_text(json.dumps({"ticket": SOURCE}), encoding="utf-8")
    change = {"key": "ticket", "original": SOURCE, "action": "edit", "value": value}
    decisions.write_text(json.dumps({"decisions": [change]}), encoding="utf-8")
    assert main(["apply", "--source", str(source), "--target", str(target),
                 "--decisions", str(decisions), "--out", str(out)]) == 1
    assert not out.exists()

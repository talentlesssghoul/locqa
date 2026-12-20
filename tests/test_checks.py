import json
from pathlib import Path

import pytest

from locqa import glossary
from locqa.arb import Arb
from locqa.checks import run_checks
from locqa.cli import main
from locqa.model import Context

FIX = Path(__file__).parent / "fixtures"

EXPECTED = {
    ("garage_rent_button", "length_overflow"),
    ("family_leave_text", "glossary_violation"),
    ("faction_list_title", "glossary_violation"),
    ("gift_taken_text", "orthography"),
    ("items_count", "plural_mismatch"),
    ("coins_count", "plural_mismatch"),
    ("balance_text", "placeholder_mismatch"),
    ("error_connection", "same_as_source"),
    ("car_sell_confirm", "wrong_language"),
    ("message_to_player", "suffix_harmony"),
    ("mute_text", "orthography"),
    ("chat_cp1251_text", "orthography"),
    ("daily_reward", "untranslated"),
    ("auth_error", "wrong_language"),
    ("ad_watch_text", "orthography"),
    ("accessories_type_other", "length_overflow"),
    ("predictions_win", "length_overflow"),
}
CLEAN = {
    "menu_settings_title", "shop_buy_button", "family_invite_text", "faction_join_text",
    "faction_title", "faction_menu_title", "welcome_message", "gift_received", "daily_gift_title",
    "gift_box_title", "gift_open_text", "cars_count", "server_name", "business_income",
    "house_buy_success", "quest_complete", "job_taxi_title", "phone_contacts", "level_reached",
    "look_button", "look_hint", "look_visible", "look_view", "event_logo",
}


@pytest.fixture(scope="module")
def issues():
    ctx = Context(
        source=Arb.load(FIX / "intl_ru.arb"),
        target=Arb.load(FIX / "intl_kk.arb"),
        refs=[Arb.load(FIX / "intl_uz.arb"), Arb.load(FIX / "intl_en.arb")],
        glossary=glossary.load(FIX / "glossary.csv"),
    )
    return [i for i in run_checks(ctx) if i.confidence >= 0.5]


def test_finds_every_planted_error(issues):
    found = {(i.key, i.issue_type) for i in issues}
    assert EXPECTED - found == set()


def test_clean_keys_stay_clean(issues):
    noisy = sorted((i.key, i.issue_type, i.evidence) for i in issues if i.key in CLEAN)
    assert noisy == []


def test_every_finding_explains_itself(issues):
    for i in issues:
        assert i.evidence and i.severity in ("high", "medium", "low") and 0 < i.confidence <= 1


@pytest.mark.parametrize(
    "key, suggestion",
    [
        ("balance_text", "Баланс: {amount} Grand Coins"),
        ("mute_text", "Сіз {minutes} минутқа мут алдыңыз"),
        ("chat_cp1251_text", "Чатта жаңа хабарлама"),
        ("gift_taken_text", "Сыйлық алынды"),
        ("ad_watch_text", "Жарнаманы көріп, бензин алыңыз"),
        ("accessories_type_other", "Басқа"),
    ],
)
def test_suggestions(issues, key, suggestion):
    assert suggestion in {i.suggestion for i in issues if i.key == key}


def test_cli_writes_reports(tmp_path):
    out = tmp_path / "report.json"
    code = main([
        "check", "--source", str(FIX / "intl_ru.arb"), "--target", str(FIX / "intl_kk.arb"),
        "--glossary", str(FIX / "glossary.csv"), "--out", str(out),
    ])
    assert code == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["summary"]["findings"] == len(report["findings"]) > 0
    first = report["findings"][0]
    assert list(first) == [
        "key", "issue_type", "severity", "source", "target", "evidence", "suggestion",
        "confidence", "reviewed_by_human",
    ]
    assert (tmp_path / "report.html").read_text(encoding="utf-8").startswith("<!doctype html>")


def test_cli_fail_on_for_ci(tmp_path):
    args = ["check", "--source", str(FIX / "intl_ru.arb"), "--target", str(FIX / "intl_kk.arb"),
            "--out", str(tmp_path / "r.json"), "--no-html", "--fail-on", "high"]
    assert main(args) == 1


def test_baseline_fails_only_on_new_problems(tmp_path):
    base = ["check", "--source", str(FIX / "intl_ru.arb"), "--target", str(FIX / "intl_kk.arb"), "--no-html"]
    assert main(base + ["--out", str(tmp_path / "base.json")]) == 0
    md = tmp_path / "summary.md"
    code = main(base + ["--out", str(tmp_path / "now.json"), "--baseline", str(tmp_path / "base.json"),
                        "--fail-on", "high", "--summary-md", str(md)])
    assert code == 0  # nothing new since the snapshot
    now = json.loads((tmp_path / "now.json").read_text(encoding="utf-8"))
    assert {f["status"] for f in now["findings"]} == {"known"}
    assert md.read_text(encoding="utf-8").startswith("### locqa")


def test_unknown_check_name_is_an_error(tmp_path):
    code = main(["check", "--source", str(FIX / "intl_ru.arb"), "--target", str(FIX / "intl_kk.arb"),
                 "--out", str(tmp_path / "r.json"), "--only", "placeholderz"])
    assert code == 2


def test_duplicate_keys_are_reported_outside_findings(tmp_path):
    out = tmp_path / "r.json"
    assert main(["check", "--source", str(FIX / "intl_ru.arb"), "--target", str(FIX / "intl_kk.arb"),
                 "--out", str(out)]) == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    dup = {d["key"]: d for d in report["duplicate_keys"]}
    assert dup["menu_settings_title"]["used_value"] == "Баптаулар"
    assert dup["menu_settings_title"]["other_values"] == ["Параметрлер"]
    assert all(f["issue_type"] != "duplicate_key" for f in report["findings"])
    assert "Повторяющиеся ключи" in (tmp_path / "r.html").read_text(encoding="utf-8")


def test_glossary_stem_matches_voiced_form():
    from locqa.glossary import contains_stems
    assert contains_stems(["сіздің", "сыйлығыңыз"], ["сыйлық"], voicing=True)
    assert contains_stems(["тобына", "кіру"], ["топ"], voicing=True)
    assert not contains_stems(["сыйлығыңыз"], ["сыйлық"])  # Russian stems stay literal


def test_file_convention_replaced_by_a_decision_is_a_preference(tmp_path):
    import json as _json
    from locqa import report
    from locqa.checks import run_checks
    ru = {"@@locale": "ru", "c": "Награда за бой", "d": "Награды", **{f"a{n}": "Награда" for n in range(5)}}
    kk = {"@@locale": "kk", "c": "Шайқас үшін марапат", "d": "Сыйақылар", **{f"a{n}": "Сыйлық" for n in range(5)}}
    (tmp_path / "ru.arb").write_text(_json.dumps(ru, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "kk.arb").write_text(_json.dumps(kk, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "g.csv").write_text("ru,kk,en,comment,avoid\nнаграда,марапат,reward,,сыйлық|сыйақы\n", encoding="utf-8")
    ctx = Context(source=Arb.load(tmp_path / "ru.arb"), target=Arb.load(tmp_path / "kk.arb"),
                  glossary=glossary.load(tmp_path / "g.csv"))
    data = report.build(ctx, run_checks(ctx, only={"glossary"}), 0.5)
    assert {f["key"] for f in data["term_preferences"]} == {f"a{n}" for n in range(5)}  # the file's own choice
    assert {f["key"] for f in data["findings"]} == {"d"}  # «сыйақы» is a stray variant: an error


def test_case_is_reported_as_orthography():
    from locqa.model import Issue
    assert Issue("k", "case_mismatch", "low", "МИР", "Әлем", "регистр").to_dict()["issue_type"] == "orthography"


def test_glossary_row_with_synonyms_and_a_note():
    e = glossary.GlossaryEntry("купить / покупка (донат)", ["сатып алу"])
    assert e.in_source(["Покупка", "кейса"]) and e.in_source(["Купить"])
    assert not e.in_source(["донат"])
    assert glossary.GlossaryEntry("цена", ["баға"]).in_source(["цены"])
    assert not glossary.GlossaryEntry("цена", ["баға"]).in_source(["ценные", "призы"])


def test_same_language_file_next_to_the_target_is_not_a_reference(tmp_path):
    import argparse
    import json as _json
    from locqa.cli import _context
    for name, loc in [("ru", "ru"), ("kk", "kk"), ("kk_fixed", "kk"), ("uz", "uz")]:
        (tmp_path / f"{name}.arb").write_text(_json.dumps({"@@locale": loc, "a": "x"}), encoding="utf-8")
    args = argparse.Namespace(source=str(tmp_path / "ru.arb"), target=str(tmp_path / "kk.arb"),
                              ref=None, no_auto_refs=False, glossary=None)
    _, refs = _context(args)
    assert [p.name for p in refs] == ["uz.arb"]

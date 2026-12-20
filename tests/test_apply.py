import json
from pathlib import Path

from locqa.arb import Arb
from locqa.cli import main

FIX = Path(__file__).parent / "fixtures"


def test_apply_changes_only_what_was_decided(tmp_path):
    target = tmp_path / "intl_kk.arb"
    original = (FIX / "intl_kk.arb").read_text(encoding="utf-8")
    # A hand-formatted file with a repeated section marker and the last key without a comma.
    original = original.replace('"@@locale": "kk",', '"@@locale": "kk",\n\n  "@@comment": "COMMON",', 1)
    target.write_text(original, encoding="utf-8")
    decisions = tmp_path / "decisions.json"
    decisions.write_text(json.dumps({"reviewer": "native", "decisions": [
        {"key": "garage_rent_button", "action": "edit", "value": "Жалға алу", "reviewed_by_human": True,
         "original": "Жалға алу үшін осы жерді басыңыз", "issue_types": ["length_overflow"]},
        {"key": "daily_reward", "action": "accept", "value": "Күнделікті сыйақы", "reviewed_by_human": True,
         "original": None, "issue_types": ["untranslated"]},
        {"key": "look_view", "action": "accept", "value": "Бүйірден көрініс!", "reviewed_by_human": True,
         "original": "Бүйірден көрініс", "issue_types": ["orthography"]},
        {"key": "balance_text", "action": "reject", "value": "Баланс: {amount} Grand Coins"},
    ]}, ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "intl_kk_fixed.arb"
    assert main(["apply", "--source", str(FIX / "intl_ru.arb"), "--target", str(target),
                 "--decisions", str(decisions), "--out", str(out)]) == 0

    fixed = Arb.load(out)
    assert fixed.messages["garage_rent_button"] == "Жалға алу"
    assert fixed.messages["daily_reward"] == "Күнделікті сыйақы"
    assert fixed.messages["balance_text"] == "Баланс: {sum} Grand Coins"  # rejected stays as is
    assert fixed.meta("garage_rent_button")["x-human-verified"] is True
    mark = fixed.meta("garage_rent_button")["x-locqa"]
    assert mark["reviewed_by_human"] is True and mark["original"] == "Жалға алу үшін осы жерді басыңыз"
    assert "x-locqa" in fixed.meta("daily_reward") and "x-locqa" in fixed.meta("look_view")
    assert [k for k, _ in fixed.pairs].count("@@comment") == 1

    # Only the changed lines and the new metadata lines differ.
    before, after = original.splitlines(), out.read_text(encoding="utf-8").splitlines()
    removed = [line for line in before if line not in after]
    assert sorted(line.split('"')[1] for line in removed) == ["garage_rent_button", "look_view"]


def _run(tmp_path, decisions):
    d = tmp_path / "decisions.json"
    d.write_text(json.dumps({"reviewer": "native", "decisions": decisions}, ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "out.arb"
    code = main(["apply", "--source", str(FIX / "intl_ru.arb"), "--target", str(FIX / "intl_kk.arb"),
                 "--decisions", str(d), "--out", str(out)])
    return code, out


def test_apply_refuses_stale_decision(tmp_path):
    code, out = _run(tmp_path, [{"key": "shop_buy_button", "action": "accept", "value": "Сатып алу!",
                                 "original": "Купить сейчас", "reviewed_by_human": True}])
    assert code == 1 and not out.exists()


def test_apply_refuses_lost_placeholder(tmp_path):
    code, out = _run(tmp_path, [{"key": "welcome_message", "action": "edit", "value": "Қош келдіңіз, name!",
                                 "original": "Қош келдіңіз, {name}!", "reviewed_by_human": True}])
    assert code == 1 and not out.exists()


def test_unreviewed_change_is_marked_as_such(tmp_path):
    code, out = _run(tmp_path, [{"key": "shop_buy_button", "action": "accept", "value": "Сатып алу!",
                                 "original": "Сатып алу"}])
    assert code == 0
    assert Arb.load(out).meta("shop_buy_button")["x-locqa"]["reviewed_by_human"] is False

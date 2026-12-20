from pathlib import Path

from locqa import glossary
from locqa.arb import Arb
from locqa.model import Context
from locqa.checks.kazakh import particle_mismatches
from locqa.checks.text import follow_case
from locqa.review import (build_items, decided_swap, decision_lint, fix_signature, glossary_conflicts, is_fragment,
                          mechanical_kind, sure_reason)

FIX = Path(__file__).parent / "fixtures"


def test_same_fix_in_other_forms_shares_a_signature():
    a = fix_signature("Сіз шынымен\nсыйақыны сатып алғыңыз келе ме", "Сіз шынымен\nсыйлықты сатып алғыңыз келе ме?")
    b = fix_signature("Чек сыйақылары", "Чек сыйлықтары")
    assert a == b == "сыйақ→сыйлы"
    assert fix_signature("blueprintTitle үшін", "{blueprintTitle} үшін") == fix_signature("price бағасы", "{price} бағасы")
    assert fix_signature("дүкен", "Дүкен") == "регистр"
    assert fix_signature("Неон түсі туралы толық ақпарат алу үшін", "Неон түсі") == "турал толық ақпар алу үшін→"


def test_sentence_pieces_are_fragments():
    assert is_fragment("for_word", "за")
    assert is_fragment("carnival_end_after", "Акция Закончится через")
    assert is_fragment("bingoHeistConfirmPurchasePrefix", "Вы действительно хотите купить")
    assert not is_fragment("shop_buy_button", "Купить")


def _ctx():
    return Context(source=Arb.load(FIX / "intl_ru.arb"), target=Arb.load(FIX / "intl_kk.arb"),
                   glossary=glossary.load(FIX / "glossary.csv"))


def test_review_groups_the_same_fix():
    ctx = _ctx()
    keys = [k for k, _, t in ctx.pairs if t.raw[-1:].isalpha() and "{" not in t.raw and k != "garage_rent_button"][:3]
    findings = [{"key": k, "issue_type": "orthography", "severity": "low", "evidence": "точка",
                 "suggestion": ctx.tgt[k].raw + ".", "confidence": 0.6} for k in keys]
    findings.append({"key": "garage_rent_button", "issue_type": "length_overflow", "severity": "high",
                     "evidence": "длина", "suggestion": "Жалға алу", "confidence": 0.9})
    items = {i["key"]: i for i in build_items(ctx, findings)}
    assert {items[k]["group"] for k in keys} == {"пунктуация"}
    assert "group" not in items["garage_rent_button"]


def test_fix_against_the_glossary_is_flagged():
    ctx = _ctx()
    entry = next(e for e in ctx.glossary if e.avoid)
    fix = f"{entry.avoid[0]} бар"
    assert glossary_conflicts(ctx, entry.ru, fix)
    assert not glossary_conflicts(ctx, entry.ru, f"{entry.kk[0]} бар")


def test_mechanical_fixes_are_recognized():
    ctx = _ctx()
    ctx.glossary = [glossary.GlossaryEntry("семья", ["отбасы"], comment="Решение носителя: только «отбасы»", avoid=["жанұя"])]
    mk = lambda src, a, b: mechanical_kind(ctx, src, a, b, tails={"режимін қосу және жалғастыру"})
    assert mk("Купить за {price}", "price бағасына", "{price} бағасына") == "скобки плейсхолдера"
    assert mk("Раздел", "бөлімiне", "бөліміне") == "латиница или cp1251 в слове"
    assert mk("Победа", "Жеңіс режимін қосу және жалғастыру", "Жеңіс") == "приписка в конце"
    assert mk("Пригласить в семью", "Жанұяға шақыру", "Отбасына шақыру").startswith("термин по решению носителя")
    assert mk("Пригласить в семью!", "Жанұяға шақыру!", "Отбасына шақыру") is None  # the «!» went too
    assert mk("Пригласить в семью", "Жанұяға шақыру", "ОТБАСЫНА шақыру") is None  # and here the case
    assert mk("Пригласить в семью", "Жанұяға шақыру", "Отбасымызға кіру") is None


def test_auto_accept_marks_mechanical_cards():
    ctx = _ctx()
    f = {"key": "gift_taken_text", "issue_type": "orthography", "severity": "high", "evidence": "к вместо қ",
         "suggestion": "Сыйлық алынды", "confidence": 0.9}
    assert "auto" not in build_items(ctx, [f])[0]
    assert build_items(ctx, [f], auto=True)[0]["auto"] == {"value": "Сыйлық алынды", "reason": "русская буква вместо казахской"}


def _decision(value, action="accept", control=False, types=("glossary_violation",)):
    return {"action": action, "value": value, "note": None, "at": None, "control": control, "issue_types": list(types)}


def test_decided_fix_spreads_to_the_same_string():
    ctx = _ctx()
    items = {i["key"]: i for i in build_items(ctx, [], decided={"faction_title": _decision("Фракциялар")}, auto=True)}
    twin = items["faction_menu_title"]
    assert twin["suggestions"][0] == "Фракциялар" and twin["same_as"] == "faction_title"
    assert twin["auto"] == {"value": "Фракциялар", "reason": "как в faction_title"}
    assert "faction_title" in items  # the decided key stays on the page without a finding
    own = {"key": "faction_menu_title", "issue_type": "orthography", "severity": "low", "evidence": "x",
           "suggestion": "Фракциясы", "confidence": 0.6}
    twin = {i["key"]: i for i in build_items(ctx, [own], decided={"faction_title": _decision("Фракциялар")}, auto=True)}["faction_menu_title"]
    assert twin["suggestions"] == ["Фракциялар", "Фракциясы"] and "auto" not in twin  # its own fix differs: a card


def test_question_particle_follows_the_word():
    assert particle_mismatches("СІЗ ЗАТТЫ САТЫП АЛҒЫҢЫЗ КЕЛЕДІ МА") == ["«КЕЛЕДІ МА»: после «КЕЛЕДІ» нужно «МЕ»"]
    assert particle_mismatches("Сатып алғыңыз келе ме?") == []
    assert particle_mismatches("Бар ма?") == []


def test_decided_fix_with_a_typo_is_rechecked():
    ctx = _ctx()
    assert decision_lint(ctx, "Подарок получен", "Сыйлық алынды", "Сыйлық  алынды") == ["двойной пробел"]
    assert "плейсхолдеры не совпадают с исходником" in decision_lint(ctx, "Купить за {price}", "", "Сатып алу")
    decided = {"gift_taken_text": _decision("Сыйлық  алынды"), "faction_title": _decision(None, action="reject")}
    recheck = {"faction_title": {"reason": "вопрос", "proposal": "Фракция"}}
    items = {i["key"]: i for i in build_items(ctx, [], decided=decided, recheck=recheck)}
    assert items["gift_taken_text"]["recheck"] == ["двойной пробел"]
    assert items["faction_title"]["recheck"] == ["вопрос"] and items["faction_title"]["proposal"] == "Фракция"
    assert "recheck" not in items.get("faction_menu_title", {})


def test_decided_controls_stay_controls():
    ctx = _ctx()
    f = {"key": "gift_taken_text", "issue_type": "orthography", "severity": "high", "evidence": "к вместо қ",
         "suggestion": "Сыйлық алынды", "confidence": 0.9}
    items = build_items(ctx, [f], decided={"gift_taken_text": _decision(None, action="ok", control=True)})
    assert [(i["key"], bool(i.get("control"))) for i in items] == [("gift_taken_text", True)]


def test_case_follows_the_russian_source():
    assert follow_case("ВЫБРАТЬ СТАВКУ", "ставканы таңдау") == "СТАВКАНЫ ТАҢДАУ"
    assert follow_case("Полное описание", "ТОЛЫҚ СИПАТТАМА") == "Толық сипаттама"
    assert follow_case("Магазин", "дүкен") == "Дүкен"
    assert follow_case("войти в гараж", "Гаражға кіру") == "гаражға кіру"
    assert follow_case("Находите\nавтомобили", "Көліктерді\nТабыңыз") == "Көліктерді\nтабыңыз"
    assert follow_case("Купить за {price}", "{price} бағасына сатып алу") is None  # the placeholder starts it
    assert follow_case("сейчас", "Сіз", {"сіз"}) is None  # a capital the file uses on purpose
    assert follow_case("Купить за GC", "GC АРҚЫЛЫ САТЫП АЛУ") == "GC арқылы сатып алу"
    assert follow_case("Мои Награды", "МЕНІҢ СЫЙЛЫҚТАРЫМ") is None  # capitals inside: maybe a name
    assert follow_case("НАГРАДЫ за", "СЫЙЛЫҚТАР") is None
    assert follow_case("фейк” - ноль", "«Фейк» — нөл") is None
    # the translation ended a sentence on the line before: a capital, whatever the Russian line does
    assert follow_case("баллом выше 4,5. Награда\nбудет выдана", "бағамен аяқтаңыз.\nсыйлық беріледі") == "бағамен аяқтаңыз.\nСыйлық беріледі"
    assert follow_case("СТАРТ {count, plural, one{# день} other{# дней}}", "{count, plural, other{# күн}} бастау") is None


def test_suggestions_take_the_source_case():
    ctx = _ctx()
    f = {"key": "accessories_type_other", "issue_type": "length_overflow", "severity": "low", "evidence": "приписка",
         "suggestion": "Басқа", "confidence": 0.9}
    item = build_items(ctx, [f], auto=True)[0]
    assert item["suggestions"][0] == "БАСҚА"


def test_near_certain_fixes():
    ctx = _ctx()
    ctx.glossary = [glossary.GlossaryEntry("награда", ["марапат"], comment="Решение носителя 31.10", avoid=["сыйлық"])]
    assert decided_swap(ctx, "Ваши награды", "Сіздің сыйлықтарыңыз", "Сіздің марапаттарыңыз")
    assert not decided_swap(ctx, "Ваши награды", "Сіздің сыйлықтарыңыз", "Марапаттарыңыз")  # more than a swap
    base = {"control": False, "lint": [], "kk": "x", "ru": "y", "fragment": False, "agreement": "agree"}
    assert sure_reason(ctx, {**base, "suggestions": ["z"], "votes": 4, "readers": 4}).startswith("отметили 4 из 4")
    assert sure_reason(ctx, {**base, "suggestions": ["z"], "votes": 1, "readers": 4}) is None
    assert sure_reason(ctx, {**base, "suggestions": ["z", "w"], "votes": 4, "readers": 4}) is None


def test_question_about_an_undecided_string():
    ctx = _ctx()
    f = {"key": "gift_taken_text", "issue_type": "orthography", "severity": "high", "evidence": "x",
         "suggestion": "Сыйлық алынды", "confidence": 0.9}
    item = build_items(ctx, [f], recheck={"gift_taken_text": {"reason": "новый термин", "proposal": "Марапат алынды"}})[0]
    assert item["recheck"] == ["новый термин"] and item["proposal"] == "Марапат алынды"


def test_lost_line_break_at_the_edge():
    ctx = _ctx()
    assert decision_lint(ctx, "Открывает доступ к\nнаградам\n", "Марапаттарға\nқолжетімділік ашады\n",
                         "Марапаттарға\nқолжетімділік ашады") == ["в конце строки пропал или появился перенос либо пробел, которого нет в исходнике"]
    assert decision_lint(ctx, "Развал -", "Еңкею - ", "Еңкеюі - ") == []  # the translation's own trailing space

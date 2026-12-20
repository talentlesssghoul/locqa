import pytest

from locqa import icu


def test_simple_placeholders():
    assert icu.placeholders(icu.parse("Привет, {name}! У вас {count} монет")) == {"name", "count"}


def test_plural_tree():
    nodes = icu.parse("{count, plural, =0{Нет} one{{count} монета} other{{count} монеты у {name}}}")
    arg = icu.choice_args(nodes)["count"]
    assert arg.kind == "plural" and set(arg.options) == {"=0", "one", "other"}
    assert icu.placeholders(nodes) == {"count", "name"}
    assert icu.plain_text(nodes) == "{count} монеты у {name}"


def test_select_and_number_args():
    nodes = icu.parse("{sex, select, male{Он} female{Она} other{Они}} получил {n, number}")
    assert icu.choice_args(nodes)["sex"].kind == "select"
    assert icu.placeholders(nodes) == {"sex", "n"}


@pytest.mark.parametrize("bad", ["{name", "name}", "{count, plural, one{x}", "{}", "{a b}", "{count, plural, one x}"])
def test_broken_messages(bad):
    with pytest.raises(icu.IcuError):
        icu.parse(bad)


def test_visible_length():
    assert icu.visible_length("Жалға алу") == 9
    assert icu.visible_length("{name}-ға") == 8

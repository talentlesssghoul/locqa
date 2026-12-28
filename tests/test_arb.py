import json

import pytest

from locqa.arb import Arb, locale_from_name


@pytest.mark.parametrize(
    "name, locale",
    [
        ("app_en.arb", "en"),
        ("app_pt_BR.arb", "pt_BR"),
        ("app_pt_br.arb", "pt_br"),
        ("app_fil_PH.arb", "fil_PH"),
        ("app_zh_Hant.arb", "zh_Hant"),
        ("app_zh_hant.arb", "zh_hant"),
        ("app_zh_Hant_TW.arb", "zh_Hant_TW"),
        ("app_es_419.arb", "es_419"),
        ("my_app_kk.arb", "kk"),
        ("my_app_pt_BR.arb", "pt_BR"),
        ("strings.arb", None),
    ],
)
def test_locale_from_name(name, locale):
    assert locale_from_name(name) == locale


def test_language_survives_a_prefix_with_underscores(tmp_path):
    path = tmp_path / "my_app_kk.arb"
    path.write_text(json.dumps({"hi": "Сәлем"}), encoding="utf-8")
    assert Arb.load(path).lang == "kk"

import unicodedata

import pytest

from locqa import icu
from locqa.lang import CYRILLIC
from locqa.translit import length_report, to_latin, transliterate_arb_messages

# The 31 letters of the draft decree of 21.04.2021, with their Cyrillic counterparts.
ALPHABET = [
    ("А", "а", "A", "a"), ("Ә", "ә", "Ä", "ä"), ("Б", "б", "B", "b"), ("Д", "д", "D", "d"),
    ("Е", "е", "E", "e"), ("Ф", "ф", "F", "f"), ("Г", "г", "G", "g"), ("Ғ", "ғ", "Ğ", "ğ"),
    ("Х", "х", "H", "h"), ("Һ", "һ", "H", "h"), ("И", "и", "İ", "i"), ("Й", "й", "İ", "i"),
    ("І", "і", "I", "ı"), ("Ж", "ж", "J", "j"), ("К", "к", "K", "k"), ("Л", "л", "L", "l"),
    ("М", "м", "M", "m"), ("Н", "н", "N", "n"), ("Ң", "ң", "Ñ", "ñ"), ("О", "о", "O", "o"),
    ("Ө", "ө", "Ö", "ö"), ("П", "п", "P", "p"), ("Қ", "қ", "Q", "q"), ("Р", "р", "R", "r"),
    ("С", "с", "S", "s"), ("Ш", "ш", "Ş", "ş"), ("Т", "т", "T", "t"), ("У", "у", "U", "u"),
    ("Ұ", "ұ", "Ū", "ū"), ("Ү", "ү", "Ü", "ü"), ("В", "в", "V", "v"), ("Ы", "ы", "Y", "y"),
    ("З", "з", "Z", "z"),
]

# Letters outside the alphabet: capitalised, all-caps and lower case.
LOANS = [
    ("Ё", "ё", "İo", "İO", "io"), ("Ц", "ц", "Ts", "TS", "ts"), ("Ч", "ч", "Tş", "TŞ", "tş"),
    ("Щ", "щ", "Ştş", "ŞTŞ", "ştş"), ("Э", "э", "E", "E", "e"), ("Ю", "ю", "İu", "İU", "iu"),
    ("Я", "я", "İa", "İA", "ia"), ("Ъ", "ъ", "", "", ""), ("Ь", "ь", "", "", ""),
]


@pytest.mark.parametrize("cyr_up, cyr_low, lat_up, lat_low", ALPHABET)
def test_alphabet_letter(cyr_up, cyr_low, lat_up, lat_low):
    assert to_latin(cyr_up) == lat_up
    assert to_latin(cyr_low) == lat_low


def test_alphabet_has_31_letters():
    assert len({row[2] for row in ALPHABET}) == 31
    assert len({row[3] for row in ALPHABET}) == 31


def test_special_letters_are_the_right_code_points():
    out = to_latin("Әә Ғғ Ңң Өө Шш Ұұ Үү Ии Іі")
    assert unicodedata.is_normalized("NFC", out)
    # Turkish-style dotted/dotless I and S with cedilla, not the Romanian comma below.
    assert [hex(ord(c)) for c in to_latin("И і Ш ш")[::2]] == ["0x130", "0x131", "0x15e", "0x15f"]


@pytest.mark.parametrize("cyr_up, cyr_low, title, caps, low", LOANS)
def test_loan_letter(cyr_up, cyr_low, title, caps, low):
    assert to_latin(cyr_low) == low
    assert to_latin(cyr_up) == title
    assert to_latin(cyr_up + "Ә") == caps + "Ä"
    assert to_latin(cyr_up + "ә") == title + "ä"


def test_nothing_cyrillic_left():
    letters = "".join(r[0] + r[1] for r in ALPHABET) + "".join(r[0] + r[1] for r in LOANS)
    assert not CYRILLIC.search(to_latin(letters))


@pytest.mark.parametrize("cyr, lat", [
    ("Қазақстан", "Qazaqstan"),
    ("Әлия", "Älia"),
    ("Өскемен", "Öskemen"),
    ("Құрылыс", "Qūrylys"),
    ("Ұлттық", "Ūlttyq"),
    ("Шығыс", "Şyğys"),
    ("Ғылым", "Ğylym"),
    ("Ия", "İa"),
    ("Тоғыз", "Toğyz"),
    ("Іле", "Ile"),
    ("Түркістан", "Türkıstan"),
    ("Жаңаөзен", "Jañaözen"),
    ("Һәм", "Häm"),
    ("Хабар", "Habar"),
    ("ВАЛЮТА", "VALİUTA"),
    ("Наталья", "Natalia"),
    ("объявление", "obiavlenie"),
    ("химия", "himia"),
    ("аю", "aiu"),
])
def test_words(cyr, lat):
    assert to_latin(cyr) == lat


def test_udhr_sample_of_the_april_2021_alphabet():
    cyr = "Барлық адамдар тумысынан азат және қадір-қасиеті мен құқықтары тең болып дүниеге келеді."
    lat = "Barlyq adamdar tumysynan azat jäne qadır-qasietı men qūqyqtary teñ bolyp düniege keledı."
    assert to_latin(cyr) == lat


@pytest.mark.parametrize("cyr, lat", [
    ("ЮЛИЯ", "İULİA"),
    ("Юлия", "İulia"),
    ("ЦЕНТР", "TSENTR"),
    ("Центр", "Tsentr"),
    ("ЧЕМПИОН", "TŞEMPİON"),
    ("ЩИТ", "ŞTŞİT"),
    ("ЯНВАРЬ", "İANVAR"),
    ("ІЛЕ ӨҢІРІ", "ILE ÖÑIRI"),
    ("Я ЖӘНЕ СЕН", "İA JÄNE SEN"),
    ("Я и ты", "İa i ty"),
    ("Ия", "İa"),
    ("ИЯ", "İA"),
])
def test_capitalisation(cyr, lat):
    assert to_latin(cyr) == lat


@pytest.mark.parametrize("cyr, lat", [
    ("Сәлем, {name}!", "Sälem, {name}!"),
    ("{name}-ға жіберілді", "{name}-ğa jıberıldı"),
    ("<g id=\"1\">Тіркелу</g> аяқталды", "<g id=\"1\">Tırkelu</g> aiaqtaldy"),
    ("<b>Жаңа</b> хабар<br/>", "<b>Jaña</b> habar<br/>"),
    ("Баға: 1 500 ₸ (ҚҚС-пен), 12%", "Bağa: 1 500 ₸ (QQS-pen), 12%"),
    ("Kaspi Gold арқылы төлеу", "Kaspi Gold arqyly töleu"),
    ("Google Play", "Google Play"),
    ("{amount} ₸ төлеу — {date, date}", "{amount} ₸ töleu — {date, date}"),
])
def test_placeholders_tags_and_latin_kept(cyr, lat):
    assert to_latin(cyr) == lat


def test_icu_plural_stays_valid():
    src = "{count, plural, =0{Хабар жоқ} one{{count} жаңа хабар} other{{count} жаңа хабар, {name}}}"
    out = to_latin(src)
    assert out == "{count, plural, =0{Habar joq} one{{count} jaña habar} other{{count} jaña habar, {name}}}"
    before, after = icu.parse(src), icu.parse(out)
    assert icu.placeholders(after) == icu.placeholders(before) == {"count", "name"}
    assert set(icu.choice_args(after)["count"].options) == {"=0", "one", "other"}


def test_icu_select_keys_untouched():
    # Select keys are matched against values from Dart code, so they stay in Cyrillic.
    assert to_latin("{g, select, ер{Ол келді} other{Олар келді}}") == "{g, select, ер{Ol keldı} other{Olar keldı}}"


def test_broken_icu_still_keeps_placeholders():
    assert to_latin("Сәлем, {name}! }") == "Sälem, {name}! }"


def test_transliterate_arb_messages():
    msgs = {"@@locale": "kk", "title": "Қазақстан", "@title": {"description": "Заголовок"}, "btn": "Чат"}
    out = transliterate_arb_messages(msgs)
    assert list(out) == list(msgs)
    assert out == {"@@locale": "kk", "title": "Qazaqstan", "@title": {"description": "Заголовок"}, "btn": "Tşat"}


def test_length_report():
    src = {
        "native": "Қазақстан",
        "chat": "Чат",
        "brush": "{n, plural, one{{n} щётка} other{{n} щётка}}",
        "long_name": "{userName} шығып кетті",
        "missing": "Жоқ",
    }
    lat = transliterate_arb_messages(src)
    del lat["missing"]
    rows = length_report(src, lat)
    assert [r["key"] for r in rows] == ["brush", "chat"]
    brush = rows[0]
    assert (brush["source_len"], brush["latin_len"], brush["ratio"]) == (5, 8, 1.6)
    assert length_report(src, lat, ratio=1.5) == [brush]

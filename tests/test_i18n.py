"""Interface texts: every key in every language, with the same placeholders."""

from string import Formatter

import pytest

from i18n import TEXT, WEATHER_CODES, lang_from_telegram, t, weather_desc

LANGS = ("ua", "en", "ru")


def placeholders(template: str) -> set[str]:
    return {name for _, name, _, _ in Formatter().parse(template) if name}


@pytest.mark.parametrize("key", sorted(TEXT))
def test_every_key_is_translated_with_the_same_placeholders(key):
    translations = TEXT[key]
    assert set(translations) == set(LANGS), f"{key} is missing a language"
    expected = placeholders(translations["en"])
    for lang in LANGS:
        assert translations[lang].strip(), f"{key}/{lang} is empty"
        assert placeholders(translations[lang]) == expected, f"{key}/{lang} placeholders differ"


def test_weather_codes_cover_the_same_codes_in_every_language():
    assert set(WEATHER_CODES["ua"]) == set(WEATHER_CODES["en"]) == set(WEATHER_CODES["ru"])


@pytest.mark.parametrize(
    ("telegram_code", "expected"),
    [("uk", "ua"), ("uk-UA", "ua"), ("ru", "ru"), ("en-US", "en"), ("de", "en"), (None, "en"), ("", "en")],
)
def test_new_users_get_their_telegram_language(telegram_code, expected):
    assert lang_from_telegram(telegram_code) == expected


def test_unknown_language_falls_back_to_ukrainian():
    assert t("menu_tasks", "xx") == TEXT["menu_tasks"]["ua"]
    assert weather_desc(0, "xx") == WEATHER_CODES["ua"][0]


def test_unknown_weather_code_shows_a_dash():
    assert weather_desc(12345, "en") == "—"

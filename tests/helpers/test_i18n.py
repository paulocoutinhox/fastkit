import pytest

from helpers.errors.error_helper import ErrorHelper
from helpers.i18n_helper import I18nHelper, catalogs, current_locale


def test_every_supported_catalog_holds_the_same_keys():
    reference = set(catalogs["en"])

    for language, catalog in catalogs.items():
        assert set(catalog) == reference, f"the {language} catalog drifted"


@pytest.mark.parametrize("header,expected", [("pt-BR,pt;q=0.9", "pt"), ("en-US", "en"), ("fr", "en"), (None, "en"), ("", "en"), (",;", "en"), ("pt", "pt"), ("pt;q=0, es", "es"), ("en;q=0.1, pt;q=0.9", "pt"), ("es;q=nan, pt", "pt"), ("es;q=2, pt;q=0.5", "pt"), ("pt;Q=0.5, es;q=0.5", "pt")])
def test_resolve_locale(header, expected):
    assert I18nHelper.resolve_locale(header) == expected


def test_translate_answers_in_the_current_locale():
    token = current_locale.set("pt")

    try:
        assert I18nHelper.translate("error.not-found") == "O registro solicitado não foi encontrado."
    finally:
        current_locale.reset(token)


def test_translate_accepts_an_explicit_locale():
    assert I18nHelper.translate("error.not-found", "en") == "The requested record was not found."


def test_translate_interpolates_parameters():
    assert "3" in I18nHelper.translate("validation.string-too-short", "en", min_length=3)


def test_a_blank_field_is_told_it_is_blank_and_not_a_length():
    """Asking for at least one character is asking for something rather than nothing, and "at least 1 characters" says neither well."""
    blank = ErrorHelper.validation_message({"type": "string_too_short", "ctx": {"min_length": 1}})
    short = ErrorHelper.validation_message({"type": "string_too_short", "ctx": {"min_length": 3}})

    assert blank == I18nHelper.translate("validation.blank", "en")
    assert "3" in short and blank != short


def test_a_key_no_catalogue_carries_fails_where_it_was_written_instead_of_showing_its_name():
    """Answering the key or the English line hid a message nobody wrote behind a screen that looked finished."""
    with pytest.raises(KeyError):
        I18nHelper.translate("error.does-not-exist", "en")


async def test_a_field_a_form_emptied_to_nothing_is_told_it_is_required(client, admin_headers):
    """Both front ends send an emptied field as nothing, and a nothing refused is told what it lacks rather than that it is invalid."""
    answer = await client.post("/api/products", json={"name": None, "slug": "handbook", "price": "9.90", "currency": "USD"}, headers=admin_headers)

    assert answer.status_code == 422
    assert answer.json()["errors"]["name"] == I18nHelper.translate("validation.required", "en")


async def test_a_field_the_payload_may_never_carry_is_told_it_is_not_accepted_even_when_it_holds_nothing(client, member_headers):
    """A client sending a forbidden field as nothing would otherwise be told to fill the field the server rejects."""
    answer = await client.put("/api/account/me", json={"role": None}, headers=member_headers)

    assert answer.status_code == 422
    assert answer.json()["errors"]["role"] == I18nHelper.translate("validation.unknown-field", "en")

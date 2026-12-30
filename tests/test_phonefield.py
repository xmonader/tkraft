"""PhoneField: the E.164 value, choosing the country, "+" numbers, the trunk zero, errors and the table."""

from __future__ import annotations

import tkinter as tk
from typing import Any

import pytest

from tkraft import theme
from tkraft.phonefield import PhoneField, countries, e164, split_number


def show(root: tk.Tk, **options: Any) -> PhoneField:
    root.deiconify()
    root.geometry("500x300+0+0")
    phone = PhoneField(root, **options)
    phone.pack(fill="x", padx=10, pady=10)
    root.update()
    phone.number_box.entry.focus_force()
    root.update()
    return phone


def typed(phone: PhoneField, text: str) -> None:
    phone.number_box.entry.delete(0, "end")
    phone.number_box.entry.insert(0, text)
    phone.update()


def leave(phone: PhoneField) -> None:
    phone.country_box.entry.focus_force()
    phone.update()


def test_the_table_is_sound() -> None:
    codes = {code for code, _name in countries.values()}
    assert len(countries) > 230 and all(code.isdigit() and 1 <= len(code) <= 3 for code in codes)
    assert not [(a, b) for a in codes for b in codes if a != b and b.startswith(a)]  # a number splits one way only
    assert all(len(iso) == 2 and iso.isupper() and name for iso, (_code, name) in countries.items())
    assert countries["EG"] == ("20", "Egypt") and countries["US"][0] == "1" and countries["GB"][0] == "44"


@pytest.mark.parametrize(("text", "country", "expected"), [
    ("010 0123-4567", "EG", "+201001234567"),
    ("(415) 555.0100", "US", "+14155550100"),
    ("+44 (0)20 7946 0000", "", "+442079460000"),
    ("06 6988 1234", "IT", "+390669881234"),  # Italy keeps the zero
])
def test_e164(text: str, country: str, expected: str) -> None:
    assert e164(text, country) == expected


@pytest.mark.parametrize(("text", "country", "message"), [
    ("123", "US", "short"), ("1" * 15, "US", "long"), ("1" * 500, "US", "long"), ("12a4567", "US", "digits"),
    ("5551234567", "", "country"), ("+999 1234567", "", "calling code"), ("++44 2079", "", "not a number"),
])
def test_e164_refuses(text: str, country: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        e164(text, country)


def test_split_keeps_the_country_that_shares_the_code() -> None:
    assert split_number("+1 415 555 0100", "CA") == ("CA", "4155550100")
    assert split_number("+1 415 555 0100") == ("US", "4155550100")
    assert split_number("+35312345678", "CA") == ("IE", "12345678")


def test_typing_gives_the_value_and_tells(tk_root: tk.Tk) -> None:
    phone = show(tk_root, country="eg")
    told: list[Any] = []
    phone.on_change = told.append
    assert phone.value is None and phone.country == "EG" and phone.country_box.text == "EG +20"
    typed(phone, "010 0123")
    typed(phone, "010 0123 4567")
    assert phone.value == "+201001234567" and told[-1] == "+201001234567"
    typed(phone, "")
    assert phone.value is None and told[-1] is None


def test_changing_the_country_changes_the_value(tk_root: tk.Tk) -> None:
    phone = show(tk_root, country="EG")
    typed(phone, "555123456")
    told: list[Any] = []
    phone.on_change = told.append
    phone.country_box.entry.focus_force()
    tk_root.update()
    phone.country_box.entry.delete(0, "end")
    phone.country_box.entry.insert(0, "france")
    tk_root.update()
    phone.country_box.entry.event_generate("<Return>")
    tk_root.update()
    assert phone.country == "FR" and phone.value == "+33555123456" and told == ["+33555123456"]


def test_a_plus_number_picks_its_country_and_shows_the_rest_after_leaving(tk_root: tk.Tk) -> None:
    phone = show(tk_root, country="EG")
    typed(phone, "+44 20 7946 0000")
    assert phone.country == "GB" and phone.value == "+442079460000"
    leave(phone)
    assert phone.text == "2079460000" and phone.value == "+442079460000" and phone.error == ""


def test_an_error_shows_when_the_box_is_left_and_clears_when_put_right(tk_root: tk.Tk) -> None:
    phone = show(tk_root, country="US")
    typed(phone, "12")
    assert phone.error == "" and phone.value is None  # not while typing
    leave(phone)
    assert "short" in phone.error and phone.number_box.invalid
    typed(phone, "4155550100")
    assert phone.error == "" and not phone.number_box.invalid and phone.value == "+14155550100"


def test_setting_the_value(tk_root: tk.Tk) -> None:
    phone = show(tk_root, value="+201001234567")
    assert phone.country == "EG" and phone.text == "1001234567" and phone.value == "+201001234567"
    phone.value = None
    assert phone.value is None and phone.text == "" and phone.country == "EG"
    phone.country = "CA"
    phone.value = "+14155550100"
    assert phone.country == "CA"
    for bad in ("0100123", "+999999999", "+1", 5):
        with pytest.raises(ValueError):
            phone.value = bad
    assert phone.value == "+14155550100"  # a refused value changes nothing


@pytest.mark.parametrize("country", ["XX", "Egypt", 20])
def test_bad_country(tk_root: tk.Tk, country: Any) -> None:
    with pytest.raises(ValueError, match="country"):
        PhoneField(tk_root, country=country)


def test_disabled_and_readonly(tk_root: tk.Tk) -> None:
    phone = show(tk_root, value="+201001234567", state="disabled")
    for part in (phone.country_box, phone.number_box):
        assert part.state == "disabled" and str(part.entry.cget("state")) == "disabled"
    phone.configure(state="readonly")
    assert phone.number_box.state == "readonly" and phone.state == "readonly"
    phone.set_enabled(False)
    assert phone.country_box.state == "disabled"


@pytest.mark.parametrize("style", ["modern", "win95"])
def test_destroys_cleanly(tk_root: tk.Tk, style: str, monkeypatch: pytest.MonkeyPatch) -> None:
    errors: list[Any] = []
    monkeypatch.setattr(tk.Tk, "report_callback_exception", lambda *args: errors.append(args))
    look = theme.attach(tk_root, {"style": style})
    phone = show(tk_root, value="+201001234567")
    phone.country_box.open_list()
    look.set_mode("dark")
    tk_root.update()
    phone.destroy()
    tk_root.update()
    assert errors == []


@pytest.mark.parametrize("text, country, number", [
    # libphonenumber 9.0.46 (example numbers) and Wikipedia: Gabon keeps its 0, Ascension and Tristan have their codes
    ("01 44 12 34", "GA", "+24101441234"),
    ("+247 40123", "", "+24740123"),
    # trunk prefixes other than a single 0
    ("06 20 123 4567", "HU", "+36201234567"),
    ("8 (912) 345-67-89", "RU", "+79123456789"),
    ("8 771 000 9998", "KZ", "+77710009998"),
    ("80 29 491 19 11", "BY", "+375294911911"),
    ("1 (415) 555-0123", "US", "+14155550123"),
    ("800 555 35 35", "RU", "+78005553535"),
])
def test_numbers_that_keep_a_zero_or_have_another_trunk_prefix(text: str, country: str, number: str) -> None:
    assert e164(text, country) == number


def test_the_codes_that_were_missing() -> None:
    assert countries["AC"][0] == "247" and countries["TA"][0] == "290"


@pytest.mark.parametrize("typed, iso", [("de", "DE"), ("ch", "CH"), ("+32", "BE")])
def test_enter_chooses_the_country_whose_code_was_typed_in_full(tk_root: tk.Tk, typed: str, iso: str) -> None:
    field = show(tk_root)
    box = field.country_box
    box.entry.focus_force()
    tk_root.update()
    box.entry.insert(0, typed)
    tk_root.update()
    box.entry.event_generate("<Return>")
    tk_root.update()
    assert field.country == iso

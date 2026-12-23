"""The sign-up wizard example: a step that is wrong is not left, Back loses nothing, and the result is a file."""

import hashlib
import json
import runpy
import tkinter as tk
from pathlib import Path
from typing import Any

import pytest

from tkraft import dialogs, toggles

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "signup.py"


@pytest.fixture
def errors(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    found: list[Any] = []
    monkeypatch.setattr(tk.Tk, "report_callback_exception", lambda _root, _kind, error, _trace: found.append(error))
    return found


@pytest.fixture
def start(tk_root: tk.Tk) -> Any:
    def make(path: Path) -> Any:
        wizard = runpy.run_path(str(EXAMPLE), run_name="example")["Signup"](tk_root, path)
        tk_root.geometry("720x660+0+0")
        tk_root.deiconify()
        tk_root.update()
        return wizard

    return make


def messages(wizard: Any, step: int) -> list[str]:
    """The complaints that stand under the fields of a step."""
    return [rule.shown for rule in wizard.forms[step].fields if rule.shown]


def reason(wizard: Any) -> str:
    return str(wizard.reason.cget("text"))


def fill_account(wizard: Any) -> None:
    wizard.name.value, wizard.email.value = "  Ada   Lovelace ", "ada@example.org"
    wizard.password.value = wizard.again.value = "engine1843"


def to_summary(wizard: Any) -> None:
    fill_account(wizard)
    wizard.next_button.invoke()
    wizard.language.value = "English"
    wizard.next_button.invoke()
    wizard.root.update()
    assert wizard.step == 2


def test_the_whole_way_ends_in_a_file_without_the_password_in_it(start: Any, tmp_path: Path, errors: list[Any]) -> None:
    path = tmp_path / "accounts" / "account.json"
    wizard = start(path)
    assert wizard.step == wizard.stepper.value == 0 and str(wizard.back_button.cget("state")) == "disabled"
    fill_account(wizard)
    wizard.next_button.invoke()
    assert wizard.step == wizard.stepper.value == 1 and wizard.pages[1].winfo_manager() == "pack" and wizard.pages[0].winfo_manager() == ""
    next(w for w in wizard.pages[1].winfo_children() if isinstance(w, toggles.Radio) and w.option == "team").choose()
    wizard.language.value = "Dutch"
    wizard.summary_time.value = "7:30"
    wizard.newsletter.toggle()
    wizard.next_button.invoke()
    wizard.root.update()
    expected = {"name": "Ada Lovelace", "email": "ada@example.org", "plan": "Team", "language": "Dutch", "summary_at": "07:30",
                "colour": "#2563eb", "newsletter": False, "public": False}
    assert wizard.step == 2 and wizard.summary.value == expected and wizard.next_button.text == "Create account"

    wizard.next_button.invoke()
    assert reason(wizard) == "Accept the terms of use to create the account." and wizard.step == 2 and not path.exists()
    wizard.terms.toggle()
    assert reason(wizard) == "", "the reason goes when it no longer holds"
    wizard.next_button.invoke()
    wizard.root.update()
    assert wizard.step == 3 and wizard.stepper.value == 4 and str(path) in wizard.result.text and wizard.bar.winfo_manager() == ""
    written = json.loads(path.read_text(encoding="utf-8"))
    secret = written.pop("password")
    assert {key: written[key] for key in expected} == expected and "created" in written
    assert "engine1843" not in path.read_text(encoding="utf-8")
    again = hashlib.pbkdf2_hmac("sha256", b"engine1843", bytes.fromhex(secret["salt"]), secret["rounds"]).hex()
    assert secret["hash"] == again and secret["method"] == "pbkdf2_sha256", "the password can be checked later, not read"
    assert errors == []


def test_next_is_refused_with_reasons_and_the_fields_are_checked_while_typing(start: Any, tmp_path: Path, errors: list[Any]) -> None:
    wizard = start(tmp_path / "account.json")
    assert messages(wizard, 0) == [], "nothing is wrong before anything was typed"
    wizard.email.value = "ada@"
    assert messages(wizard, 0) == ["An email address looks like name@example.org."] and wizard.email.invalid, "a field is checked while it is typed in"
    wizard.email.value = ""
    wizard.next_button.invoke()
    assert wizard.step == 0 and reason(wizard) == "Correct the 4 marked fields first."
    assert messages(wizard, 0) == ["Tell us your name.", "An email address looks like name@example.org.", "Choose a password.", "Type the password a second time."]
    assert wizard.name.invalid and wizard.root.focus_get() is wizard.name.entry

    wizard.name.value = "Ada"
    wizard.email.value = "ada@example"
    wizard.password.value = "short1"
    assert messages(wizard, 0) == ["An email address looks like name@example.org.", "Use at least 8 characters, this has 6.", "Type the password a second time."]
    wizard.email.value = "ada@example.org"
    wizard.password.value = "longenough"
    assert messages(wizard, 0) == ["Use letters and at least one digit.", "Type the password a second time."]
    wizard.password.value = "longenough1"
    wizard.again.value = "longenough"
    assert messages(wizard, 0) == ["The two passwords are not the same."]
    wizard.next_button.invoke()
    assert wizard.step == 0 and reason(wizard) == "Correct the marked field first."
    wizard.again.value = "longenough1"
    assert messages(wizard, 0) == [] and not wizard.again.invalid
    wizard.password.value = "longenough2"
    assert messages(wizard, 0) == ["The two passwords are not the same."], "a new password is compared with the repeat that is there"
    wizard.again.value = "longenough2"
    wizard.next_button.invoke()
    assert wizard.step == 1 and reason(wizard) == ""

    wizard.next_button.invoke()
    assert wizard.step == 1 and reason(wizard) == "Correct the marked field first." and messages(wizard, 1) == ["Choose a language from the list."]
    with pytest.raises(ValueError):
        wizard.language.value = "Klingon"
    wizard.language.value = "French"
    wizard.next_button.invoke()
    assert wizard.step == 2
    assert errors == []


def test_back_and_a_click_on_a_finished_step_keep_what_was_typed(start: Any, tmp_path: Path, errors: list[Any]) -> None:
    wizard = start(tmp_path / "account.json")
    to_summary(wizard)
    wizard.public.toggle()
    wizard.back_button.invoke()
    assert wizard.step == 1 and wizard.language.value == "English" and wizard.public.value is True
    wizard.back_button.invoke()
    assert wizard.step == 0 and (wizard.name.value, wizard.email.value, wizard.password.value, wizard.again.value) == (
        "  Ada   Lovelace ", "ada@example.org", "engine1843", "engine1843")
    wizard.next_button.invoke()
    wizard.next_button.invoke()
    wizard.root.update()
    assert wizard.step == 2 and wizard.summary.value["public"] is True

    wizard.stepper.event_generate("<ButtonPress-1>", x=20, y=wizard.stepper.winfo_height() // 2)
    wizard.stepper.event_generate("<ButtonRelease-1>", x=20, y=wizard.stepper.winfo_height() // 2)
    wizard.root.update()
    assert wizard.step == 0 and wizard.stepper.value == 0 and wizard.name.value == "  Ada   Lovelace "
    wizard.email.value = "ada@analytical.example"
    wizard.next_button.invoke()
    wizard.next_button.invoke()
    wizard.root.update()
    assert wizard.summary.value["email"] == "ada@analytical.example", "the summary shows what is in the fields now"
    assert errors == []


def test_an_account_that_is_there_is_replaced_only_after_a_yes(start: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, errors: list[Any]) -> None:
    path = tmp_path / "account.json"
    path.write_text('{"name": "Grace Hopper"}', encoding="utf-8")
    answers = iter([False, True])
    asked: list[str] = []
    monkeypatch.setattr(dialogs, "confirm", lambda _root, title, *_text, **_options: bool(asked.append(title)) or next(answers))
    wizard = start(path)
    to_summary(wizard)
    wizard.terms.toggle()
    wizard.next_button.invoke()
    assert wizard.step == 2 and json.loads(path.read_text(encoding="utf-8")) == {"name": "Grace Hopper"}
    wizard.next_button.invoke()
    assert wizard.step == 3 and json.loads(path.read_text(encoding="utf-8"))["name"] == "Ada Lovelace"
    assert asked == ["Replace the account that is there?"] * 2 and [item.name for item in tmp_path.iterdir()] == ["account.json"]
    assert errors == []


def test_a_file_that_cannot_be_written_is_said_and_the_wizard_stays(start: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, errors: list[Any]) -> None:
    monkeypatch.setattr(dialogs, "confirm", lambda *_text, **_options: True)
    (tmp_path / "taken").write_text("a file where a folder is needed", encoding="utf-8")
    wizard = start(tmp_path / "taken" / "account.json")
    to_summary(wizard)
    wizard.terms.toggle()
    wizard.next_button.invoke()
    assert wizard.step == 2 and reason(wizard).startswith("The account could not be written:") and wizard.bar.winfo_manager() == "pack"
    folder = tmp_path / "account.json"
    folder.mkdir()
    wizard.path = folder  # a folder stands where the file belongs: the new file is written and cannot take its place
    wizard.next_button.invoke()
    assert reason(wizard).startswith("The account could not be written:") and [item.name for item in tmp_path.iterdir() if item.name.endswith(".new")] == []
    assert errors == []


def test_signing_up_someone_else_starts_with_empty_fields_and_no_complaints(start: Any, tmp_path: Path, errors: list[Any]) -> None:
    wizard = start(tmp_path / "account.json")
    to_summary(wizard)
    wizard.terms.toggle()
    wizard.next_button.invoke()
    wizard.root.update()
    wizard.result.button.invoke()
    wizard.root.update()
    assert wizard.step == 0 and wizard.stepper.value == 0 and wizard.bar.winfo_manager() == "pack"
    assert (wizard.name.value, wizard.email.value, wizard.password.value, wizard.again.value, wizard.terms.value) == ("", "", "", "", False)
    assert messages(wizard, 0) == [] and not wizard.name.invalid
    wizard.next_button.invoke()
    assert wizard.step == 0 and len(messages(wizard, 0)) == 4
    assert errors == []

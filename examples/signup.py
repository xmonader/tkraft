"""A sign-up wizard in four steps: navigation.Stepper, live checks with validate, fields, pickers, toggles, buttons.Switch and a propgrid summary."""

from __future__ import annotations

import contextlib
import datetime
import hashlib
import json
import os
import secrets
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import tkinter as tk
from tkinter import ttk

from tkraft import (
    buttons,
    cards,
    dialogs,
    fields,
    look,
    navigation,
    pickers,
    press,
    propgrid,
    settings,
    theme,
    toggles,
    validate,
)

STEPS = ("Account", "Preferences", "Summary", "Done")
PLANS = {"free": ("Free", "One project, for trying things out."), "team": ("Team", "Up to 20 people and shared projects."),
         "company": ("Company", "No limits, and an invoice every month.")}
LANGUAGES = ("Arabic", "Dutch", "English", "French", "German", "Japanese", "Portuguese", "Spanish")
EMAIL = r"[^@\s]+@[^@\s]+\.[^@\s.]+"
ROUNDS = 200_000  # of PBKDF2: a password is never written down, only what it hashes to


def password_problem(text: str) -> str | None:
    """Why ``text`` is too weak for a password, or None."""
    if len(text) < 8:
        return f"Use at least 8 characters, this has {len(text)}."
    return None if any(c.isdigit() for c in text) and any(c.isalpha() for c in text) else "Use letters and at least one digit."


class Signup:
    """The window. The pages are made once and shown in turn, so going back finds everything as it was typed."""

    def __init__(self, root: tk.Tk, path: Path) -> None:
        self.root, self.path = root, path
        root.title("TKraft sign-up")
        gap = self.gap = look.px(root, 8)
        self.stepper = navigation.Stepper(root, STEPS, interactive=True)
        self.stepper.pack(fill="x", padx=3 * gap, pady=(2 * gap, gap))
        self.stepper.on_select = lambda step: self.show(step) if self.step < 3 else None  # a click on a finished step goes back to it

        bar = self.bar = ttk.Frame(root)
        self.next_button = press.Button(bar, "Next", self.next, kind="accent", icon="arrow_right", icon_side="right")
        self.next_button.pack(side="right")
        self.back_button = press.Button(bar, "Back", lambda: self.show(self.step - 1), icon="arrow_left")
        self.back_button.pack(side="right", padx=gap)
        self.reason = ttk.Label(bar)
        self.reason.pack(side="left")
        theme.attach(root).bind(self.reason, foreground="danger")  # the colour follows light and dark

        # The pages stand on the window itself: validate writes its messages on the colour of the window.
        holder = self.holder = ttk.Frame(root)
        holder.pack(fill="both", expand=True, padx=3 * gap)
        self.pages = [ttk.Frame(holder) for _step in STEPS]
        self.forms = [validate.Validator(page) for page in self.pages[:2]]  # the rules of the first two steps
        self.account_page(self.pages[0])
        self.preferences_page(self.pages[1], self.forms[1])
        self.summary_page(self.pages[2])
        self.result = cards.EmptyState(self.pages[3], "check", "Your account is ready", action="Sign up someone else", command=self.start_over)
        self.result.pack(expand=True)
        self.step = 0
        self.show(0)

    def field(self, page: tk.Misc, caption: str, entry: Any) -> Any:
        """A caption and a field under it, with room below for the message of a rule that fails."""
        ttk.Label(page, text=caption).pack(anchor="w", pady=(0, self.gap // 2))
        entry.pack(fill="x", pady=(0, 3 * self.gap))
        return entry

    def account_page(self, page: ttk.Frame) -> None:
        self.name = self.field(page, "Full name", fields.LabeledEntry(page, icon="user", placeholder="Ada Lovelace"))
        self.email = self.field(page, "Email", fields.LabeledEntry(page, icon="mail", placeholder="ada@example.org"))
        self.password = self.field(page, "Password", fields.LabeledEntry(page, icon="lock", show="\u2022", clear_button=False))
        self.again = self.field(page, "Password, once more", fields.LabeledEntry(page, icon="lock", show="\u2022", clear_button=False))
        self.password.on_validate = password_problem
        self.again.on_validate = lambda text: None if text == self.password.value else "The two passwords are not the same."
        self.password.watch(self.password_changed)
        self.account_rules()

    def account_rules(self) -> None:
        """Rules that are checked at every key. Adding them again replaces them, messages and all, by rules nobody has broken yet."""
        form = self.forms[0]
        form.add(self.name, required=True, message="Tell us your name.", trigger="key")
        form.add(self.email, required=True, pattern=EMAIL, message="An email address looks like name@example.org.", trigger="key")
        form.add(self.password, required=True, message="Choose a password.", trigger="key")
        form.add(self.again, required=True, message="Type the password a second time.", trigger="key")

    def password_changed(self) -> None:
        """A new password can make a repeat that was right wrong: check the repeat again once it has been looked at."""
        repeat = self.forms[0].field(self.again)
        if repeat is not None and repeat.touched:
            repeat.validate()

    def preferences_page(self, page: ttk.Frame, form: validate.Validator) -> None:
        ttk.Label(page, text="Plan").pack(anchor="w")
        self.plan = tk.StringVar(page, "free")
        for key, (title, text) in PLANS.items():
            toggles.Radio(page, title, key, self.plan, description=text).pack(anchor="w", pady=(self.gap // 2, 0))
        row = ttk.Frame(page)
        row.pack(fill="x", pady=(2 * self.gap, 0))
        row.columnconfigure((0, 1, 2), weight=1, uniform="pickers")
        makers = (("Language", lambda cell: pickers.AutoCombobox(cell, LANGUAGES, placeholder="Type to search")),
                  ("Daily summary at", lambda cell: pickers.TimeField(cell, value=datetime.time(9, 0), step=15)),
                  ("Colour of your profile", lambda cell: pickers.ColorField(cell, value="#2563eb")))
        made = []
        for column, (caption, make) in enumerate(makers):
            cell = ttk.Frame(row)
            cell.grid(row=0, column=column, sticky="new", padx=(0, 0 if column == 2 else 2 * self.gap))
            made.append(self.field(cell, caption, make(cell)))
        self.language, self.summary_time, self.colour = made
        form.add(self.language, required=True, message="Choose a language from the list.")
        form.add(self.summary_time, required=True, message="Give a time, such as 9:00.")
        form.add(self.colour, required=True, message="Give a colour, such as #2563eb.")
        self.newsletter = buttons.Switch(page, checked=True, text="Send me the newsletter, once a month")
        self.newsletter.pack(anchor="w", pady=(0, self.gap))
        self.public = buttons.Switch(page, text="Show my profile to people outside my team")
        self.public.pack(anchor="w")

    def summary_page(self, page: ttk.Frame) -> None:
        ttk.Label(page, text="Check what you entered. Back takes you to a step to change it.").pack(anchor="w", pady=(0, self.gap))
        self.terms = toggles.Checkbox(page, "I accept the terms of use", description="The account is written to a file on this computer.")
        self.terms.pack(side="bottom", anchor="w", pady=(2 * self.gap, 0))
        self.terms.on_change = lambda _accepted: self.refuse("")
        self.summary = propgrid.PropertyGrid(page, label_width=180)
        self.summary.pack(fill="both", expand=True)

    # -- moving between the steps -------------------------------------------------------------

    def show(self, step: int) -> None:
        self.step = step
        for page in self.pages:
            page.pack_forget()
        self.pages[step].pack(fill="both", expand=True, pady=self.gap)
        self.stepper.value = len(STEPS) if step == 3 else step  # at the end every step has its tick
        if step == 2:
            row = propgrid.Field
            self.summary.load(self.answers(), [row(name, kind, label, category, readonly=True) for name, kind, label, category in (
                ("name", "text", "Full name", "Account"), ("email", "text", "Email", "Account"), ("plan", "text", "Plan", "Preferences"),
                ("language", "text", "Language", "Preferences"), ("summary_at", "text", "Daily summary at", "Preferences"),
                ("colour", "colour", "Colour of your profile", "Preferences"), ("newsletter", "bool", "Newsletter", "Preferences"),
                ("public", "bool", "Public profile", "Preferences"))])
        self.next_button.text = "Create account" if step == 2 else "Next"
        self.back_button.configure(state="normal" if step else "disabled")
        if step == 3:
            self.bar.pack_forget()
        else:
            self.bar.pack(side="bottom", fill="x", padx=3 * self.gap, pady=2 * self.gap, before=self.holder)
        self.refuse("")

    def refuse(self, reason: str) -> None:
        self.reason.configure(text=reason)

    def next(self) -> None:
        if self.step < 2:
            form = self.forms[self.step]
            if not form.validate_all():  # shows the message of every rule that fails and goes to the first one
                wrong = len(form.errors())
                self.refuse("Correct the marked field first." if wrong == 1 else f"Correct the {wrong} marked fields first.")
                return
            self.show(self.step + 1)
        elif not self.terms.value:
            self.refuse("Accept the terms of use to create the account.")
        elif not self.path.exists() or dialogs.confirm(self.root, "Replace the account that is there?", f"{self.path} holds an account already.",
                                                       ok="Replace", danger=True):
            self.create()

    def answers(self) -> dict[str, Any]:
        return {"name": " ".join(self.name.value.split()), "email": self.email.value.strip(), "plan": PLANS[self.plan.get()][0],
                "language": self.language.value, "summary_at": self.summary_time.value.strftime("%H:%M"), "colour": self.colour.value,
                "newsletter": self.newsletter.value, "public": self.public.value}

    def create(self) -> None:
        salt = secrets.token_bytes(16)
        digest = hashlib.pbkdf2_hmac("sha256", self.password.value.encode("utf-8"), salt, ROUNDS)
        account = {**self.answers(), "created": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                   "password": {"method": "pbkdf2_sha256", "rounds": ROUNDS, "salt": salt.hex(), "hash": digest.hex()}}
        fresh = self.path.with_name(self.path.name + ".new")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fresh.write_text(json.dumps(account, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            os.replace(fresh, self.path)  # the whole file or the old one, never half of it
        except OSError as error:
            with contextlib.suppress(OSError):  # half a file with the hash of a password is not left lying about
                fresh.unlink()
            self.refuse(f"The account could not be written: {error}")
            return
        self.result.text = f"{account['name']}, your account was written to {self.path}"
        self.show(3)

    def start_over(self) -> None:
        for entry in (self.name, self.email, self.password, self.again):
            entry.value = ""
        self.terms.value = False
        self.account_rules()  # an empty form that nobody has touched shows no complaints
        self.show(0)


def main() -> None:
    root = tk.Tk()
    kit = theme.attach(root, {"mode": "system"})
    root.geometry(kit.size(720, 660))
    root.signup = Signup(root, Path(settings.config_root()) / "tkraft-signup" / "account.json")  # type: ignore[attr-defined]  # for scripts that drive the window
    root.mainloop()


if __name__ == "__main__":
    main()

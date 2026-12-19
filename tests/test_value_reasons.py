"""A control stays disabled while any reason (validation, an expression) still blocks it."""

from __future__ import annotations

import tkinter as tk

from tkraft import value as values


def test_two_reasons_must_both_clear_before_the_control_is_enabled(tk_root: tk.Tk) -> None:
    button = tk.Button(tk_root)
    values.set_enabled(button, False, "validation")
    values.set_enabled(button, True, "expression")
    assert not values.is_enabled(button)
    values.set_enabled(button, False, "expression")
    values.set_enabled(button, True, "validation")
    assert not values.is_enabled(button)
    values.set_enabled(button, True, "expression")
    assert values.is_enabled(button)


def test_a_plain_call_still_acts_directly(tk_root: tk.Tk) -> None:
    button = tk.Button(tk_root)
    values.set_enabled(button, False)
    assert not values.is_enabled(button)
    values.set_enabled(button, True)
    assert values.is_enabled(button)

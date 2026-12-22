"""Notifications fall back to a toast, and a tray without pystray stays unavailable."""

from __future__ import annotations

import tkinter as tk

from tkraft.toast import Toast
from tkraft.tray import Notifier, TrayIcon


def test_notifier_falls_back_to_the_linked_toast(tk_root: tk.Tk, monkeypatch) -> None:
    monkeypatch.setattr("tkraft.tray.shutil.which", lambda _name: None)
    notice = Toast(tk_root)
    notifier = Notifier(tk_root, app_name="Demo")
    notifier.toast = notice
    seen: list[str] = []
    notifier.notified = lambda _n, backend: seen.append(backend)
    assert notifier.notify("Saved", "report.pdf") == "toast"
    tk_root.update()
    assert seen == ["toast"] and notice.history


def test_tray_icon_reports_when_pystray_is_missing(tk_root: tk.Tk, monkeypatch) -> None:
    monkeypatch.setattr(TrayIcon, "_module", lambda self: (_ for _ in ()).throw(ImportError("pystray")))
    tray = TrayIcon(tk_root, title="Demo")
    reasons: list[str] = []
    tray.unavailable = lambda _tray, reason: reasons.append(reason)
    assert tray.available is False
    assert tray.show() is False
    assert reasons and "pystray" in reasons[0]

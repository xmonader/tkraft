"""The preview, the print dialog and sending jobs. Every job goes to programs of our own: no printer is ever used."""

from __future__ import annotations

import os
import stat
import subprocess
import sys
import time
import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from tkraft import dialogs, imaging, printing, theme
from tkraft.chart import Chart
from tkraft.grid import DataGrid
from tkraft.markdown import MarkdownView
from tkraft.print_layout import BoxOp, Document, ImageOp, PathOp, TextOp
from tkraft.printing import (
    PrintDialog,
    PrintError,
    PrintPreview,
    canvas_ops,
    parse_pages,
    print_document,
    print_widget,
    widget_document,
)

LISTING = "printer Attic disabled since Mon -\\n\\treason unknown\\nprinter Office is idle.  enabled since Mon\\nsystem default destination: Office\\n"


@pytest.fixture(autouse=True)
def programs(tmp_path: Path, monkeypatch) -> Callable[..., Path]:
    """Our own lp and lpstat, alone on PATH, so that a test can never reach a real printer."""
    folder = tmp_path / "bin"
    folder.mkdir()
    monkeypatch.setenv("PATH", str(folder))
    monkeypatch.setattr(sys, "platform", "linux")

    def write(name: str, body: str) -> Path:
        path = folder / name
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
        return folder

    write("lpstat", f"case \"$1\" in -e) printf 'Office\\nLobby\\n';; *) printf '{LISTING}';; esac")
    write("lp", f"for a in \"$@\"; do printf '%s\\n' \"$a\"; last=\"$a\"; done > {tmp_path}/args\n/bin/cp \"$last\" {tmp_path}/sent.pdf\n"
                "echo 'request id is Office-7 (1 file(s))'")
    return write


def arguments(tmp_path: Path) -> list[str]:
    return (tmp_path / "args").read_text().splitlines()


def paged(count: int, **options: Any) -> Document:
    document = Document(title="Report", **options)
    for number in range(1, count + 1):
        document.paragraph(f"This is page {number}")
        if number < count:
            document.page_break()
    return document


def pump(root: tk.Misc, until: Callable[[], Any], seconds: float = 20) -> None:
    end = time.monotonic() + seconds
    while not until():
        assert time.monotonic() < end, "it did not happen in time"
        root.update()
        time.sleep(0.002)
    root.update()


def preview(root: tk.Tk, document: Document, **options: Any) -> PrintPreview:
    window = PrintPreview(root, document, **options)
    pump(root, lambda: window.layout is not None and window.pages.drawn)
    return window


def key(root: tk.Tk, widget: tk.Misc, name: str) -> None:
    widget.focus_force()
    root.update()
    widget.event_generate(name)
    root.update()


def in_dialog(root: tk.Tk, kind: type, act: Callable[[Any], None]) -> None:
    """Do something in the modal window once it is open."""
    def find(widget: tk.Misc) -> Any:
        return next((found for child in widget.winfo_children() for found in [child if isinstance(child, kind) else find(child)] if found), None)

    def look_again() -> None:
        window = find(root)
        if window is None or not window.winfo_viewable():
            root.after(10, look_again)
        else:
            act(window)

    root.after(10, look_again)


# -- the printing system -----------------------------------------------------------------------------------------


def test_the_printers_are_listed_with_the_default_first() -> None:
    printers = printing.list_printers()
    assert [(printer.name, printer.status, printer.default) for printer in printers] == [
        ("Office", "Ready", True), ("Attic", "Disabled", False), ("Lobby", "Ready", False)]


def test_no_printers_is_an_empty_list_and_a_failure_is_an_error(programs) -> None:
    programs("lpstat", "echo 'lpstat: No destinations added.' >&2; exit 1")
    assert printing.list_printers() == []
    programs("lpstat", "echo 'lpstat: Unable to connect to server' >&2; exit 1")
    with pytest.raises(PrintError, match="Unable to connect"):
        printing.list_printers()


def test_a_job_is_sent_with_its_options(tmp_path: Path) -> None:
    job = print_document(paged(4), "Office", copies=3, pages="2-3", duplex="long")
    assert (job.printer, job.id, job.pages, job.copies) == ("Office", "Office-7", 2, 3)
    *options, path = arguments(tmp_path)
    assert options == ["-d", "Office", "-n", "3", "-t", "Report", "-o", "media=A4", "-o", "sides=two-sided-long-edge"]
    data = (tmp_path / "sent.pdf").read_bytes()
    assert data.startswith(b"%PDF-") and b"/Count 2" in data
    assert not os.path.exists(path)  # the file for the printer does not stay


def test_the_default_printer_and_an_odd_title_and_paper(tmp_path: Path) -> None:
    document = paged(1, paper=(300, 200))
    document.title = "$(touch hacked); -x\n'\""
    assert print_document(document).printer == "Office"
    assert arguments(tmp_path)[:6] == ["-n", "1", "-t", "$(touch hacked); -x '\"", "-o", "media=Custom.200x300"]


@pytest.mark.parametrize(("body", "message"), [
    ("echo 'lp: Error - no default destination available.' >&2; exit 1", "no default printer"),
    ("echo 'lp: Error - The printer or class does not exist.' >&2; exit 1", "The printer or class does not exist"),
    ("exit 3", "code 3"),
])
def test_a_job_that_is_refused(programs, body: str, message: str) -> None:
    programs("lp", body)
    with pytest.raises(PrintError, match=message):
        print_document(paged(1))


def test_a_missing_program_and_one_that_hangs(programs, monkeypatch) -> None:
    folder = programs("lp", "exit 0")
    (folder / "lp").unlink()
    with pytest.raises(PrintError, match="'lp' is missing"):
        print_document(paged(1))

    def hang(command: list[str], **options: Any) -> None:
        raise subprocess.TimeoutExpired(command, options["timeout"])

    monkeypatch.setattr(subprocess, "run", hang)
    with pytest.raises(PrintError, match="did not answer"):
        print_document(paged(1))


@pytest.mark.parametrize(("options", "name"), [({"copies": 0}, "copies"), ({"copies": True}, "copies"), ({"pages": "9"}, "pages"), ({"duplex": "both"}, "duplex"),
                                               ({"printer": "-o"}, "printer"), ({"printer": "a b"}, "printer")])
def test_bad_arguments_send_nothing(tmp_path: Path, options: dict[str, Any], name: str) -> None:
    with pytest.raises(ValueError, match=name):
        print_document(paged(2), **options)
    assert not (tmp_path / "args").exists()


def test_page_ranges() -> None:
    assert parse_pages("", 3) == [1, 2, 3]
    assert parse_pages("1-3,5", 9) == [1, 2, 3, 5]
    assert parse_pages(" 5 , 2 - 3, 2", 5) == [5, 2, 3]
    assert parse_pages("-2,4-", 5) == [1, 2, 4, 5]
    for text in ("0", "6", "3-2", "a", "1,,2", "-", "1 2", "1-9", ","):
        with pytest.raises(ValueError, match="pages"):
            parse_pages(text, 5)


def test_windows_uses_the_print_verb_and_says_what_it_cannot_do(monkeypatch, tmp_path: Path) -> None:
    started = []
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(printing.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(os, "startfile", lambda path, verb: started.append((Path(path).read_bytes(), verb)), raising=False)
    old = tmp_path / "tkraft-print" / "old.pdf"
    old.parent.mkdir()
    old.write_bytes(b"")
    os.utime(old, (0, 0))
    assert [printer.default for printer in printing.list_printers()] == [True]
    print_document(paged(3), copies=2, pages="1-2")
    assert started[0][1] == "print" and b"/Count 4" in started[0][0] and not old.exists()
    for options in ({"printer": "Office"}, {"duplex": True}):
        with pytest.raises(PrintError, match="default printer"):
            print_document(paged(1), **options)

    def refuse(_path: str, _verb: str) -> None:
        raise OSError("no association")

    monkeypatch.setattr(os, "startfile", refuse, raising=False)
    with pytest.raises(PrintError, match="no installed program"):
        print_document(paged(1))


# -- the preview -------------------------------------------------------------------------------------------------


def test_only_the_pages_in_view_are_drawn(tk_root: tk.Tk, monkeypatch) -> None:
    drawn: list[int] = []
    real = printing._Pages._draw_page
    monkeypatch.setattr(printing._Pages, "_draw_page", lambda self, index: (drawn.append(index), real(self, index))[1])
    window = preview(tk_root, paged(800), zoom=1.0)
    assert len(window.pages.drawn) <= 3 and len(drawn) < 40
    drawn.clear()
    window.page = 500
    tk_root.update()
    assert 499 in window.pages.drawn and len(window.pages.drawn) <= 3 and len(drawn) < 30
    assert window.pages.find_withtag("page499") and not window.pages.find_withtag("page0")
    assert 499 in window.small.drawn


def test_words_stand_where_they_do_in_the_pdf(tk_root: tk.Tk) -> None:
    document = Document(footer="").heading("A heading").paragraph("Some words that are long enough to go over the end of the line. " * 4)
    window = preview(tk_root, document, zoom=2.0)
    pages, scale = window.pages, window.pages.scale_now
    shown = [(pages.itemcget(item, "text"), *pages.coords(item)) for item in pages.find_withtag("page0") if pages.type(item) == "text"]
    wanted = []
    for op in document.layout().pages[0]:
        if isinstance(op, TextOp):
            at = 0
            for word in op.text.split(" "):
                if word:
                    wanted.append((word, pages.left() + (op.x + op.font.width(op.text[:at], op.size)) * scale))
                at += len(word) + 1
    assert [word for word, _x, _y in shown] == [word for word, _x in wanted]
    assert all(abs(x - right) < 0.6 for (_word, x, _y), (_same, right) in zip(shown, wanted))


def test_keys_turn_pages_and_zoom(tk_root: tk.Tk) -> None:
    window = preview(tk_root, paged(6), zoom=1.0)
    key(tk_root, window.pages, "<Control-Next>")
    assert window.page == 2
    key(tk_root, window.pages, "<Control-Next>")
    key(tk_root, window.pages, "<Control-Prior>")
    assert window.page == 2
    key(tk_root, window.pages, "<End>")
    assert window.page == 6 and window.pages.yview()[1] == pytest.approx(1)
    key(tk_root, window.pages, "<Home>")
    assert window.page == 1
    before = window.pages.canvasy(0)
    key(tk_root, window.pages, "<Down>")
    assert window.pages.canvasy(0) > before
    key(tk_root, window.pages, "<Control-plus>")
    assert window.zoom == 1.25
    key(tk_root, window.pages, "<Control-Key-1>")
    assert window.zoom == "page" and window.pages.page_size[1] <= window.pages.winfo_height()
    key(tk_root, window.pages, "<Control-Key-0>")
    assert window.zoom == 1.0
    key(tk_root, window.small, "<Down>")
    assert window.page == 2
    key(tk_root, window.pages, "<Escape>")
    assert not window.winfo_exists()


def test_every_page_can_be_the_current_one(tk_root: tk.Tk) -> None:
    window = preview(tk_root, paged(5), zoom=0.25)  # several pages are in view, and the last cannot be at the top
    for number in (1, 2, 3, 4, 5, 4):
        window.page = number
        tk_root.update()
        assert window.page == number and window._page_text.get() == str(number)


def test_the_wheel_with_control_zooms_at_the_pointer(tk_root: tk.Tk) -> None:
    window = preview(tk_root, paged(3), zoom=1.0)
    pages = window.pages
    window.page = 2
    tk_root.update()
    x, y = 200, 300

    def under() -> tuple[float, float]:
        return (pages.canvasx(x) - pages.left()) / pages.page_size[0], (pages.canvasy(y) - pages.top(1)) / pages.page_size[1]

    before = under()
    pages.event_generate("<Control-Button-4>", x=x, y=y)
    tk_root.update()
    assert window.zoom == 1.25
    assert under() == pytest.approx(before, abs=0.01)
    pages.event_generate("<Control-Button-5>", x=x, y=y)
    assert window.zoom == 1.0


def test_fit_width_follows_the_window(tk_root: tk.Tk) -> None:
    window = preview(tk_root, paged(2))
    wide = window.pages.page_size[0]
    window.geometry("600x500")
    pump(tk_root, lambda: window.pages.page_size[0] < wide)
    assert window.pages.page_size[0] <= window.pages.winfo_width()
    assert window.toolbar.hidden and window.print_button.winfo_ismapped()  # what has no room is in the menu, Print stays


def test_typing_a_page_number(tk_root: tk.Tk) -> None:
    window = preview(tk_root, paged(9), zoom=1.0)
    for text, page in (("7", 7), ("99", 9), ("x", 9), ("", 9)):
        window.page_box.focus_force()
        tk_root.update()
        window._page_text.set(text)
        window.page_box.event_generate("<Return>")
        tk_root.update()
        assert window.page == page and window._page_text.get() == str(page)


@pytest.mark.parametrize(("options", "name"), [({"zoom": 0}, "zoom"), ({"zoom": "wide"}, "zoom"), ({"zoom": True}, "zoom"), ({"document": "text"}, "document")])
def test_bad_arguments_open_no_window(tk_root: tk.Tk, options: dict[str, Any], name: str) -> None:
    with pytest.raises(ValueError, match=name):
        PrintPreview(tk_root, **{"document": paged(1), **options})
    assert not tk_root.winfo_children()


def test_page_setup_lays_out_again(tk_root: tk.Tk) -> None:
    document = paged(2)
    window = preview(tk_root, document)

    def act(dialog: Any) -> None:
        assert [variable.get() for variable in dialog.margins] == ["20"] * 4
        dialog.margins[0].set("400")
        assert dialog.ok.instate(["disabled"]) and "no room" in dialog.message.cget("text")
        dialog.margins[0].set("x")
        assert "Left" in dialog.message.cget("text")
        dialog.accept()  # does nothing while a value is wrong
        dialog.margins[0].set("12,5")
        dialog.way.set("landscape")
        dialog.paper_box.current(2)
        dialog.ok.invoke()

    in_dialog(tk_root, printing._SetupWindow, act)
    assert window.page_setup() is True
    assert document.paper == "A5" and document.landscape and document.margins[0] == pytest.approx(35.43, abs=0.01) and document.margins[1] == 56.7
    pump(tk_root, lambda: window.layout.width == document.page_size[0])
    in_dialog(tk_root, printing._SetupWindow, lambda dialog: dialog.ok.invoke())
    assert window.page_setup() is False  # nothing was changed


def test_saving(tk_root: tk.Tk, tmp_path: Path, monkeypatch) -> None:
    window = preview(tk_root, paged(2))
    asked = {}
    monkeypatch.setattr(printing.filedialog, "asksaveasfilename", lambda **options: asked.update(options) or str(tmp_path / "out.pdf"))
    key(tk_root, window.pages, "<Control-s>")
    pump(tk_root, lambda: "Saved" in window.status.cget("text"))
    assert asked["initialfile"] == "Report.pdf" and b"/Count 2" in (tmp_path / "out.pdf").read_bytes()
    shown = []
    monkeypatch.setattr(dialogs, "alert", lambda _master, message, detail="", **_options: shown.append((message, detail)))
    window.save(str(tmp_path / "no" / "out.pdf"))
    pump(tk_root, lambda: shown)
    assert "not saved" in shown[0][0] and "No such file" in shown[0][1]


def test_closing_while_the_pages_are_prepared(tk_root: tk.Tk) -> None:
    errors = []
    tk_root.report_callback_exception = lambda *error: errors.append(error)
    PrintPreview(tk_root, paged(3000)).destroy()
    window = PrintPreview(tk_root, paged(3))
    window.update_idletasks()
    window.destroy()
    end = time.monotonic() + 0.3
    while time.monotonic() < end:
        tk_root.update()
    assert not errors


def test_a_document_that_cannot_be_laid_out_says_why(tk_root: tk.Tk) -> None:
    document = paged(1)
    document.footer = ("only", "two")
    window = PrintPreview(tk_root, document)
    pump(tk_root, lambda: "footer" in window._note)
    assert not window.print_button.enabled


def test_the_theme_changes_while_it_is_open(tk_root: tk.Tk) -> None:
    look = theme.attach(tk_root)
    look.set_mode("light")
    window = preview(tk_root, paged(2))
    before = str(window.pages.cget("background"))
    look.set_mode("dark")
    pump(tk_root, lambda: str(window.pages.cget("background")) != before)
    paper = window.pages.find_withtag("paper")
    assert paper and window.pages.itemcget(paper[0], "fill") == "#ffffff"  # paper stays white


def test_a_picture_without_pillow(tk_root: tk.Tk, monkeypatch) -> None:
    photo = tk.PhotoImage(master=tk_root, width=8, height=4)
    photo.put("#ff0000", to=(0, 0, 8, 4))
    document = Document(footer="").image(photo, width=60)

    def missing() -> None:
        raise imaging.MissingPillow("no Pillow")

    monkeypatch.setattr(imaging, "pillow", missing)
    window = preview(tk_root, document, zoom=1.0)
    picture = next(item for item in window.pages.find_withtag("page0") if window.pages.type(item) == "image")
    box = window.pages.bbox(picture)
    assert (box[2] - box[0], box[3] - box[1]) == (80, 40)


# -- the print dialog ----------------------------------------------------------------------------------------------


def test_the_dialog_sends_what_was_chosen(tk_root: tk.Tk, tmp_path: Path) -> None:
    def act(dialog: Any) -> None:
        pump(tk_root, lambda: dialog.printers)
        assert dialog.printer.get() == "Office  (default)"
        dialog.printer_box.current(2)
        dialog.copies.value = 2
        dialog.pages_box.focus_force()
        tk_root.update()
        assert dialog.which.get() == "some" and dialog.ok.instate(["disabled"])  # no pages yet
        dialog.pages.set("7")
        assert "outside" in dialog.message.cget("text")
        dialog.pages.set("2-3")
        dialog.duplex_box.current(2)
        dialog.event_generate("<Return>")

    in_dialog(tk_root, printing._PrintWindow, act)
    job = PrintDialog(tk_root, paged(4)).execute()
    assert job is not None and (job.printer, job.pages, job.copies) == ("Lobby", 2, 2)
    assert arguments(tmp_path)[:4] == ["-d", "Lobby", "-n", "2"] and "sides=two-sided-short-edge" in arguments(tmp_path)


def test_a_failure_stays_in_the_dialog(tk_root: tk.Tk, programs) -> None:
    programs("lp", "echo 'lp: Error - out of cheese' >&2; exit 1")
    seen = []

    def act(dialog: Any) -> None:
        pump(tk_root, lambda: dialog.printers)
        dialog.ok.invoke()
        assert dialog.ok.instate(["disabled"])  # not twice
        pump(tk_root, lambda: "cheese" in dialog.message.cget("text"))
        seen.append(dialog.ok.instate(["!disabled"]))
        dialog.event_generate("<Escape>")

    in_dialog(tk_root, printing._PrintWindow, act)
    assert PrintDialog(tk_root, paged(1)).execute() is None
    assert seen == [True]


def test_without_a_printer_the_document_can_be_saved(tk_root: tk.Tk, programs, tmp_path: Path, monkeypatch) -> None:
    programs("lpstat", "exit 0")
    monkeypatch.setattr(printing.filedialog, "asksaveasfilename", lambda **_options: str(tmp_path / "out.pdf"))

    def act(dialog: Any) -> None:
        pump(tk_root, lambda: "No printer" in dialog.message.cget("text"))
        assert dialog.ok.instate(["disabled"])
        dialog.save_button.invoke()
        pump(tk_root, lambda: "Saved" in dialog.message.cget("text"))
        dialog.dismiss()

    in_dialog(tk_root, printing._PrintWindow, act)
    assert PrintDialog(tk_root, paged(1)).execute() is None
    assert (tmp_path / "out.pdf").exists()


def test_the_dialog_is_closed_while_it_looks_for_printers(tk_root: tk.Tk, programs) -> None:
    programs("lpstat", "/bin/sleep 0.2")
    in_dialog(tk_root, printing._PrintWindow, lambda dialog: dialog.dismiss())
    assert PrintDialog(tk_root, paged(1)).execute() is None
    errors = []
    tk_root.report_callback_exception = lambda *error: errors.append(error)
    end = time.monotonic() + 0.5
    while time.monotonic() < end:
        tk_root.update()
    assert not errors


# -- printing a widget -----------------------------------------------------------------------------------------------


def test_a_chart_is_printed_as_lines_in_the_light_colours(tk_root: tk.Tk) -> None:
    look = theme.attach(tk_root)
    look.set_mode("dark")
    tk_root.deiconify()
    chart = Chart(tk_root, title="Sales", y_label="Units", width=400, height=300)
    chart.pack()
    chart.set_data(["a", "b", "c"], {"North": [1, 5, 2], "South": [2, 3, 4]})
    pump(tk_root, lambda: chart.winfo_width() > 100 and chart.find_all())
    before = look.colour("text")
    page = widget_document(chart).layout().pages[0]
    title = next(op for op in page if isinstance(op, TextOp) and op.text.startswith("Sales"))
    assert title.colour == look.palette("light")["text"] != before
    assert sum(isinstance(op, PathOp) and len(op.points) == 3 for op in page) == 2  # both series
    assert any(isinstance(op, TextOp) and op.angle == 90 for op in page)
    assert chart.master is tk_root and chart._override is None
    assert before in {chart.itemcget(item, "fill") for item in chart.find_all() if chart.type(item) == "text"}  # the screen is dark again


def test_a_canvas_becomes_a_drawing(tk_root: tk.Tk) -> None:
    tk_root.deiconify()
    canvas = tk.Canvas(tk_root, width=200, height=100, background="white", highlightthickness=0)
    canvas.pack()
    canvas.create_rectangle(10, 10, 50, 30, fill="red", outline="")
    canvas.create_oval(60, 10, 80, 30, outline="blue", width=2)
    canvas.create_arc(100, 10, 120, 30, start=0, extent=90, fill="green")
    canvas.create_text(100, 60, text="one\ntwo", anchor="n", font=("Helvetica", -12))
    canvas.create_line(0, 0, 5, 5, state="hidden")
    photo = tk.PhotoImage(master=tk_root, width=4, height=4)
    canvas.create_image(150, 50, image=photo)
    canvas.create_image(180, 50, image=photo)
    tk_root.update()
    ops, width, height = canvas_ops(canvas)
    assert (width, height) == (200, 100)
    box, oval, wedge, one, two, first, second = ops
    assert isinstance(box, BoxOp) and (box.x, box.y, box.width, box.height, box.fill, box.outline) == (10, 10, 40, 20, "#ff0000", "")
    assert isinstance(oval, PathOp) and oval.closed and oval.outline == "#0000ff"
    assert isinstance(wedge, PathOp) and wedge.points[-1] == (110, 20) and wedge.points[0] == (120, 20)
    assert one.text == "one" and one.x + one.width / 2 == pytest.approx(100) and one.y < two.y
    assert isinstance(first, ImageOp) and first.image is second.image and (first.x, first.y) == (148, 48)


def test_widgets_with_text_are_printed_whole(tk_root: tk.Tk) -> None:
    grid = DataGrid(tk_root, columns=[{"key": "name", "heading": "Name"}, {"key": "n", "type": "int"}], rows=[{"name": f"row{n}", "n": n} for n in range(100)],
                    footer=[{"key": "n", "function": "sum", "label": "All"}])
    grid.sort("n", descending=True)
    pages = widget_document(grid, "Rows").layout().pages
    shown = [op.text for page in pages for op in page if isinstance(op, TextOp)]
    assert shown[:4] == ["Rows", "Name", "n", "row99"] and "row0" in shown and "All 4950" in shown
    text = tk.Text(tk_root)
    text.insert("1.0", "line\n" * 200)
    assert len(widget_document(text).layout().pages) > 2
    view = MarkdownView(tk_root, "# Head\n\n**bold**")
    assert [op.font.bold for op in widget_document(view).layout().pages[0] if isinstance(op, TextOp)][:2] == [True, True]


def test_what_cannot_be_printed_says_so(tk_root: tk.Tk, monkeypatch) -> None:
    with pytest.raises(PrintError, match="not on the screen|Pillow"):
        widget_document(tk.Frame(tk_root))
    with pytest.raises(PrintError, match="no size"):
        widget_document(tk.Canvas(tk.Frame(tk_root)))
    monkeypatch.setitem(sys.modules, "PIL", None)
    with pytest.raises(PrintError, match="Pillow"):
        widget_document(tk.Frame(tk_root))


def test_print_widget_opens_a_preview(tk_root: tk.Tk) -> None:
    text = tk.Text(tk_root)
    text.insert("1.0", "hello")
    window = print_widget(text, "Notes")
    pump(tk_root, lambda: window.layout is not None)
    assert window.document.title == "Notes" and window.title() == "Notes (print preview)"


def test_the_gaps_of_a_printed_donut_are_white_on_a_dark_window(tk_root: tk.Tk) -> None:
    tk_root.configure(background="#202020")
    tk_root.deiconify()
    chart = Chart(tk_root, kind="donut", width=300, height=300)
    chart.pack()
    chart.set_data(["a", "b"], {"North": [1, 5]})
    pump(tk_root, lambda: chart.winfo_width() > 100 and chart.find_all())
    shapes = [op for op in widget_document(chart).layout().pages[0] if isinstance(op, PathOp)]
    assert len(shapes) == 3 and {op.outline for op in shapes} == {"#ffffff"}

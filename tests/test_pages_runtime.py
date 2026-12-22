"""Stacked pages, the wizard and closable document tabs, driven with real Tk events."""

import tkinter as tk
from tkinter import ttk

import pytest

from tkraft import cards, panes, scroll, theme
from tkraft.pages import DocumentTabs, PageStack, Wizard


@pytest.fixture
def window(tk_root: tk.Tk) -> tk.Tk:
    tk_root.deiconify()
    tk_root.geometry("500x400+0+0")
    tk_root.update()
    return tk_root


def settle(root: tk.Misc, rounds: int = 8) -> None:
    for _ in range(rounds):
        root.update_idletasks()
        root.update()


def make(window: tk.Tk, kind=PageStack, count: int = 3, **options):
    holder = kind(window, **options)
    holder.place(x=0, y=0, width=400, height=300)
    pages = []
    for number in range(count):
        page = tk.Frame(holder)
        tk.Label(page, text=f"page {number}").pack()
        holder.add(page, f"Page {number}")
        pages.append(page)
    settle(window)
    return holder, pages


def test_only_the_current_page_is_visible_and_there_are_no_tabs(window: tk.Tk) -> None:
    stack, pages = make(window)
    assert [page.winfo_ismapped() for page in pages] == [True, False, False]
    assert (pages[0].winfo_width(), pages[0].winfo_height()) == (400, 300)
    stack.show(2)
    settle(window)
    assert [page.winfo_ismapped() for page in pages] == [False, False, True]
    assert stack.index() == 2


def test_next_back_and_the_changed_event(window: tk.Tk) -> None:
    stack, pages = make(window)
    seen = []
    stack.on_changed = lambda _stack, index: seen.append(index)
    assert stack.next() and stack.next() and not stack.next()
    assert stack.back() and stack.back() and not stack.back()
    assert seen == [1, 2, 1, 0]


def test_removing_the_current_page_shows_a_neighbour_and_a_foreign_page_is_refused(window: tk.Tk) -> None:
    stack, pages = make(window)
    stack.show(1)
    stack.remove(pages[1])
    assert stack.current is pages[2]
    with pytest.raises(ValueError, match="stack as its master"):
        stack.add(tk.Frame(window))
    with pytest.raises(ValueError, match="already a page"):
        stack.add(pages[0])


def test_move_changes_the_order_used_by_next(window: tk.Tk) -> None:
    stack, pages = make(window)
    stack.move(pages[2], 1)
    stack.next()
    assert stack.current is pages[2]


def click(button: tk.Button) -> None:
    button.invoke()


def test_the_wizard_steps_forward_and_back_and_finishes_on_the_last_page(window: tk.Tk) -> None:
    wizard, pages = make(window, Wizard)
    done = []
    wizard.on_finish = lambda _wizard: done.append(True)
    assert str(wizard.back_button.cget("state")) == "disabled"
    assert str(wizard.finish_button.cget("state")) == "disabled"
    assert wizard.step.cget("text") == "Step 1 of 3: Page 0"
    click(wizard.next_button)
    click(wizard.next_button)
    settle(window)
    assert wizard.index() == 2
    assert str(wizard.next_button.cget("state")) == "disabled"
    assert str(wizard.finish_button.cget("state")) == "normal"
    wizard._moved_at -= 1  # a second after Next
    click(wizard.finish_button)
    assert done == [True]
    click(wizard.back_button)
    assert wizard.index() == 1 and not wizard.finish()


def test_a_check_that_fails_blocks_next_and_shows_its_message(window: tk.Tk) -> None:
    wizard, pages = make(window, Wizard)
    pages[0].on_check = lambda: "Enter a name first"
    click(wizard.next_button)
    assert wizard.index() == 0
    assert wizard.message.cget("text") == "Enter a name first"
    pages[0].on_check = lambda: False
    click(wizard.next_button)
    assert wizard.index() == 0 and wizard.message.cget("text") == ""
    pages[0].on_check = lambda: True
    click(wizard.next_button)
    assert wizard.index() == 1


def test_the_check_of_the_last_page_blocks_finish(window: tk.Tk) -> None:
    wizard, pages = make(window, Wizard, count=2)
    done = []
    wizard.on_finish = lambda _wizard: done.append(True)
    wizard.next()
    pages[1].on_check = lambda: "Not yet"
    click(wizard.finish_button)
    assert done == [] and wizard.message.cget("text") == "Not yet"
    pages[1].on_check = lambda: None
    click(wizard.finish_button)
    assert done == [True]


def test_moving_back_clears_the_message_without_running_the_check(window: tk.Tk) -> None:
    wizard, pages = make(window, Wizard)
    wizard.next()
    pages[1].on_check = lambda: "No"
    click(wizard.next_button)
    assert wizard.message.cget("text") == "No"
    click(wizard.back_button)
    assert wizard.index() == 0 and wizard.message.cget("text") == ""


def tabs(window: tk.Tk, count: int = 3, width: int = 400):
    docs = DocumentTabs(window)
    docs.place(x=0, y=0, width=width, height=300)
    pages = []
    for number in range(count):
        page = tk.Frame(docs)
        docs.add(page, f"Doc {number}")
        pages.append(page)
    settle(window)
    return docs, pages


def tab_of(docs: DocumentTabs, page: tk.Widget) -> tk.Frame:
    return docs._tabs[page]


def test_a_new_document_becomes_current_and_its_tab_is_shown(window: tk.Tk) -> None:
    docs, pages = tabs(window)
    assert docs.current is pages[2] and pages[2].winfo_ismapped() and not pages[0].winfo_ismapped()
    assert [docs.text(page) for page in docs.pages] == ["Doc 0", "Doc 1", "Doc 2"]
    assert all(tab_of(docs, page).winfo_ismapped() for page in pages)


def test_the_close_button_closes_the_document_and_selects_a_neighbour(window: tk.Tk) -> None:
    docs, pages = tabs(window)
    docs.select(pages[1])
    tab_of(docs, pages[1]).close_button.event_generate("<Button-1>", x=2, y=2)
    settle(window)
    assert docs.pages == [pages[0], pages[2]]
    assert docs.current is pages[2] and not pages[1].winfo_exists()


def test_middle_click_closes_a_tab(window: tk.Tk) -> None:
    docs, pages = tabs(window)
    tab_of(docs, pages[0]).label.event_generate("<Button-2>", x=3, y=3)
    settle(window)
    assert docs.pages == [pages[1], pages[2]]


def test_the_close_event_can_refuse(window: tk.Tk) -> None:
    docs, pages = tabs(window)
    asked = []
    docs.on_close = lambda page: asked.append(page) or False
    assert docs.close(pages[0]) is False
    assert docs.pages == pages and asked == [pages[0]] and pages[0].winfo_exists()
    docs.on_close = lambda page: True
    assert docs.close(pages[0]) is True and docs.pages == pages[1:]


def test_a_tab_without_a_close_button_has_none(window: tk.Tk) -> None:
    docs = DocumentTabs(window)
    docs.place(x=0, y=0, width=400, height=300)
    page = tk.Frame(docs)
    docs.add(page, "Pinned", closable=False)
    assert not hasattr(tab_of(docs, page), "close_button")


def test_dragging_a_tab_past_its_neighbour_reorders_the_documents(window: tk.Tk) -> None:
    docs, pages = tabs(window)
    first = tab_of(docs, pages[0])
    start_x = first.winfo_rootx() + 5
    y = first.winfo_rooty() + 5
    label = first.label
    label.event_generate("<ButtonPress-1>", x=3, y=3, rootx=start_x, rooty=y)
    third = tab_of(docs, pages[2])
    target = third.winfo_rootx() + third.winfo_width() - 3
    label.event_generate("<B1-Motion>", x=target - first.winfo_rootx(), y=3, rootx=target, rooty=y)
    settle(window)
    label.event_generate("<ButtonRelease-1>", x=3, y=3)
    assert docs.pages[-1] is pages[0]
    assert docs.pages == [pages[1], pages[2], pages[0]]


def test_too_many_tabs_overflow_into_arrows_and_the_selected_tab_stays_reachable(window: tk.Tk) -> None:
    docs, pages = tabs(window, count=14, width=260)
    assert docs.right.winfo_ismapped() and docs.left.winfo_ismapped()
    assert docs.hidden_tabs()
    assert tab_of(docs, pages[-1]).winfo_ismapped()
    docs.select(pages[0])
    settle(window)
    assert tab_of(docs, pages[0]).winfo_ismapped()
    docs.right.event_generate("<Button-1>", x=2, y=2)
    settle(window)
    assert not tab_of(docs, pages[0]).winfo_ismapped()


def test_a_few_tabs_show_no_arrows(window: tk.Tk) -> None:
    docs, _ = tabs(window)
    assert not docs.left.winfo_ismapped() and not docs.right.winfo_ismapped()


class Editor(tk.Frame):
    def __init__(self, master, name="untitled"):
        super().__init__(master)
        self.name = name
        tk.Label(self, text=name).pack()


def test_open_document_adds_a_page_made_by_a_frame_class_at_run_time(window: tk.Tk) -> None:
    docs, _ = tabs(window, count=1)
    page = docs.open_document(Editor, "notes.txt", name="notes")
    settle(window)
    assert isinstance(page, Editor) and page.name == "notes" and docs.current is page
    assert docs.text(page) == "notes.txt" and page.winfo_ismapped()


def test_closing_the_last_document_reports_no_current_page(window: tk.Tk) -> None:
    docs, pages = tabs(window, count=1)
    seen = []
    docs.on_changed = lambda _docs, page: seen.append(page)
    docs.close(pages[0])
    assert docs.current is None and seen == [None]


def test_a_narrow_wizard_keeps_all_three_buttons_whole(window: tk.Tk) -> None:
    wizard = Wizard(window)
    wizard.place(x=0, y=0, width=250, height=200)
    for number in range(3):
        wizard.add(tk.Frame(wizard), f"A long step title {number}")
    settle(window)
    seen = set()
    for number in range(3):
        wizard.show(number)
        settle(window)
        shown = [button for button in (wizard.back_button, wizard.next_button, wizard.finish_button) if button.winfo_ismapped()]
        assert len(shown) == 2 and wizard.back_button in shown
        for button in shown:
            assert button.winfo_width() >= button.winfo_reqwidth(), button.cget("text")
            seen.add(button)
    assert len(seen) == 3


def test_finish_takes_the_place_of_next_on_the_last_page(window: tk.Tk) -> None:
    wizard, _ = make(window, Wizard, count=2)
    assert wizard.next_button.winfo_ismapped() and not wizard.finish_button.winfo_ismapped()
    wizard.next_button.focus_force()
    window.update()
    click(wizard.next_button)
    settle(window)
    assert wizard.finish_button.winfo_ismapped() and not wizard.next_button.winfo_ismapped()
    assert window.focus_get() is wizard.finish_button, "the keyboard stays on the main button"


def test_the_row_of_steps_follows_the_pages_and_leads_back(window: tk.Tk) -> None:
    wizard, _ = make(window, Wizard)
    assert wizard.stepper.winfo_ismapped() and wizard.stepper.steps == ["Page 0", "Page 1", "Page 2"]
    wizard.show(2)
    settle(window)
    assert wizard.stepper.value == 2
    left, right = wizard.stepper._spots[0]
    wizard.stepper.event_generate("<ButtonRelease-1>", x=(left + right) // 2, y=10)
    settle(window)
    assert wizard.index() == 0 and wizard.stepper.value == 0
    left, right = wizard.stepper._spots[2]
    wizard.stepper.event_generate("<ButtonRelease-1>", x=(left + right) // 2, y=10)
    assert wizard.index() == 0, "a step ahead is reached through the checks only"
    wizard.place(width=100)
    settle(window)
    assert not wizard.stepper.winfo_ismapped()


def step_text(wizard: Wizard) -> str:
    return wizard.step.cget("text") if wizard.step.winfo_ismapped() else ""


@pytest.mark.parametrize("width", [120, 180, 250, 320, 480])
def test_the_step_label_is_never_cut_in_the_middle_of_its_text(window: tk.Tk, width: int) -> None:
    wizard = Wizard(window)
    wizard.place(x=0, y=0, width=width, height=200)
    for number in range(3):
        wizard.add(tk.Frame(wizard), f"Account {number}")
    settle(window)
    shown = step_text(wizard)
    if shown:
        assert wizard.step.winfo_width() >= wizard.step.winfo_reqwidth(), (width, shown)
        assert shown in {"Step 1 of 3: Account 0", "Step 1 of 3", "1/3"}
    if width >= 250:
        for button in (wizard.back_button, wizard.next_button):
            assert button.winfo_width() >= button.winfo_reqwidth()


def test_the_step_label_gets_shorter_as_room_shrinks_and_returns_when_it_grows(window: tk.Tk) -> None:
    wizard = Wizard(window)
    wizard.place(x=0, y=0, width=600, height=200)
    for number in range(3):
        wizard.add(tk.Frame(wizard), f"Account {number}")
    settle(window)
    assert step_text(wizard) == "Step 1 of 3: Account 0"
    wizard.place(x=0, y=0, width=250, height=200)
    settle(window)
    assert step_text(wizard) in {"Step 1 of 3", "1/3", ""}
    assert step_text(wizard) != "Step 1 of 3: Account 0"
    wizard.place(x=0, y=0, width=600, height=200)
    settle(window)
    assert step_text(wizard) == "Step 1 of 3: Account 0"


def test_the_menu_of_a_full_strip_lists_every_document(window: tk.Tk) -> None:
    docs, pages = tabs(window, count=14, width=260)
    docs.more.event_generate("<Button-1>", x=2, y=2)
    settle(window)
    assert docs.menu.is_open and [item.text for item in docs.menu.items] == [docs.text(page) for page in docs.pages]
    assert [item.on for item in docs.menu.items] == [False] * 13 + [True]
    docs.menu.move(1)
    docs.menu._levels[0][1].event_generate("<Return>")
    settle(window)
    assert docs.current is pages[0] and tab_of(docs, pages[0]).winfo_ismapped() and not docs.menu.is_open


def test_the_cross_shows_on_the_selected_tab_and_under_the_pointer(window: tk.Tk) -> None:
    docs, pages = tabs(window)

    def cross(page: tk.Widget) -> set:
        picture = tab_of(docs, page).pictures[-1]
        return {picture.get(x, x) for x in range(picture.width())}

    assert len(cross(pages[2])) > 1 and len(cross(pages[0])) == 1
    tab_of(docs, pages[0]).event_generate("<Enter>")
    assert len(cross(pages[0])) > 1
    tab_of(docs, pages[0]).event_generate("<Leave>", x=20, y=-3)
    assert len(cross(pages[0])) == 1


def test_a_long_title_is_cut_and_kept(window: tk.Tk) -> None:
    docs, pages = tabs(window, count=1)
    docs.set_text(pages[0], "a very long name of a document " * 5)
    settle(window)
    assert docs._label_of(pages[0]).cget("text").endswith("\u2026") and docs.text(pages[0]) == "a very long name of a document " * 5
    assert tab_of(docs, pages[0]).winfo_width() < 300


def filled(part: tk.Misc) -> list[tk.Misc]:
    """What a program puts in a page: classic and ttk widgets, and a label with a colour of its own."""
    plain = tk.Label(part, text="classic")
    row = ttk.Frame(part)
    modern = ttk.Label(row, text="ttk")
    own = tk.Label(part, text="own", background="#123456")
    for widget in (plain, row, modern, own):
        widget.pack()
    return [part, plain, row, modern]


def background(widget: tk.Misc) -> str:
    if isinstance(widget, ttk.Widget):
        return str(ttk.Style(widget).lookup(str(widget.cget("style")) or widget.winfo_class(), "background"))
    return str(widget.cget("background"))


@pytest.mark.parametrize("kind", ["stack", "wizard", "tabs", "accordion", "alone", "scroll"])
def test_a_container_and_its_content_have_the_colour_of_the_card(window: tk.Tk, kind: str) -> None:
    attached = theme.attach(window, {"mode": "light"})
    card = cards.Card(window, "Card")
    card.pack(fill="both", expand=True)
    for ground, role in ((card.body, "surface"), (ttk.Frame(window), "window")):
        if role == "window":
            ground.pack(fill="both", expand=True)
        if kind in ("stack", "wizard", "tabs"):
            holder = {"stack": PageStack, "wizard": Wizard, "tabs": DocumentTabs}[kind](ground, height=150)
            page = tk.Frame(holder)
            widgets = [holder, *filled(page)]
            holder.add(page, "Page")
        elif kind == "accordion":
            holder = panes.Accordion(ground)
            panel = panes.Collapsible(holder, "Panel")
            panel.pack(fill="x")
            widgets = [holder, panel, panel.title, *filled(panel.body)]
        elif kind == "alone":
            holder = panes.Collapsible(ground, "Panel")
            widgets = [holder, *filled(holder.body)]
        else:
            holder = scroll.ScrollFrame(ground, height=150)
            widgets = [holder, holder.canvas, *filled(holder.body)]
        holder.pack(fill="both", expand=True)
        for mode in ("light", "dark", "light"):
            attached.set_mode(mode)
            settle(window)
            assert {background(widget) for widget in widgets} == {attached.colour(role)}, (role, mode)
        own = [child for child in widgets[-3].master.winfo_children() if background(child) == "#123456"]
        assert len(own) == 1, "a colour the program chose stays"


def test_a_background_given_to_a_container_stays_and_reaches_its_content(window: tk.Tk) -> None:
    attached = theme.attach(window, {"mode": "light"})
    card = cards.Card(window)
    card.pack(fill="both", expand=True)
    created, changed = PageStack(card.body, background="#ffeeaa", height=60), panes.Collapsible(card.body, "Panel")
    page = tk.Frame(created)
    created.add(page)
    changed.configure(background="#ffeeaa")
    for holder in (created, changed):
        holder.pack(fill="x")
    settle(window)
    attached.set_mode("dark")
    settle(window)
    assert {background(widget) for widget in (created, page, changed, changed.body)} == {"#ffeeaa"}

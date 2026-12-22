# Project state

## Current State
- Done: production packaging, widget theme polish, safety checks, examples, CI, verify; full review of every module with about 100 reproduced defects fixed, each with a regression test (2026-12-22)
- Done: modern look and about 25 new components on the branch `modern-look` (2026-12-22)
- Done: two independent reviews, of the new components and of the restyled ones against commit 7972cb4; 25 defects fixed (`tests/test_modern_fixes.py`, `tests/test_restyle_fixes.py`)
- Done on `desktop-widgets` (from `modern-look`, neither is merged or pushed): window parts, docking, agenda, popover and tour, image viewer, carousel, colour and font dialogs, grid freezing, grouping and export, code editor, rich text, PDF and printing, 14 chart kinds, gallery pages, `examples/workbench.py` (2026-12-22)
- Next, 1: fix the 19 open defects below, each with a failing test first
- Next, 2: finish the reviews of grid and code editor, of rich text, printing and agenda, and of charts and the workbench; they were stopped before they reported
- Next, 3: website in `site/`. The pictures are taken (`scripts/site_shots.py`); the page and the GitHub Pages workflow are not written. Idea: open in Tk's own grey (#d9d9d9) with a divider that wipes `orders-plain` to `orders-light`, then a browser of the gallery pictures with short code samples that a test runs. The repository has no remote: publishing needs its address
- Next, 4: README, CHANGELOG, docs/design.md, docs/gallery.png and scripts/verify.py for the new parts; then `make lint`, `make verify` and a package build; then remove the worktrees in `.claude/worktrees` and their `worktree-agent-*` branches
- Not checked: Windows, macOS, a real high-density display, screen readers, a real printer
- Blocked: none

## Open defects (reproduced by a review on 2026-12-22, none fixed)
1. imageview: a focused ImageView swallows Ctrl+F, Ctrl+R and Alt+F; its letter keys must ignore Control, Alt and Command
2. popover: in a floating dock panel it closes after a list or dialog inside it is used (`look_again`)
3. popover: floating its panel while it is open leaves an entry in the old window's list, and a drawer there cannot be dismissed (`_stop_listening`)
4. window: menu shortcuts do nothing in a floating panel that never had the keyboard while docked (`_claim`)
5. docking: Alt+F4 closes a floating panel made with `closable=False`
6. popover: it does not follow or notice its owner scrolling away or hiding
7. carousel: `controls=False` leaves the keyboard in a hidden slide (`_keep_keyboard`)
8. docking: `hide()` during a drag leaves the drag and its label stuck (`_change_mode`)
9. window: Ctrl+Shift+Tab never fires on X11, which calls the key `ISO_Left_Tab`
10. window: `AppWindow.full_screen` goes stale when the window manager changes the state
11. window: a shortcut whose command raises also reaches the text widget
12. imageview: `on_zoom` stays silent when the zoom is set while a file loads
13. imageview: destroying the view from `on_load` raises for a PhotoImage
14. carousel: a slide function that calls `next()` or sets `items` breaks it
15. carousel: a 9000x6000 JPEG blocks the window for 492 ms each time its slide comes round
16. popover: it stays on screen when another program takes the keyboard
17. choosers: FontDialog replaces the requested font name, and accepts OK on an empty list
18. choosers: a colour number padded with zeros passes the range check and raises TclError
19. window: an empty MenuBar narrower than 12 pixels raises IndexError (`_layout`)

## Key Decisions
- Keep private `_tkrad_*` attribute names; rebrand user-visible strings and `TKRAFT_SCALE` with the old env as an alias (2026-12-19)
- Bind expressions use an AST whitelist and empty builtins (2026-12-19)
- `make test` runs each test file in its own process and virtual display, large files in parts of 20 tests, on half of the processors, 180 s each (2026-12-22)

## Architecture Notes
- `paint` computes smooth shapes as PNG images and caches them; `skin` builds the ttk styles from them. Rules: `docs/design.md`
- Keep a font in use (`theme.hold_font`): Tk reopens an unused font for every measurement, 50 ms each
- `theme.attach` styles ttk; drawn controls read `look.colours`
- Delayed work goes through `look.later` (the job belongs to the root): Tk still runs a job of a destroyed widget and reports an error
- Variable traces go through `look.trace`, theme changes through `look.follow`: both end with the widget, or it is never freed
- `look.StateOption` gives a Frame based control its `state` option
- In a sorted or filtered grid a row number is a view position; `grid.view.source_index()` gives the model row
- `make verify` imports every module and builds a themed window

# Project state

## Current State
- Done: production packaging, widget theme polish, safety checks, examples, CI, verify; full review of every module with about 100 reproduced defects fixed, each with a regression test (2026-12-22)
- Done: modern look and about 25 new components on the branch `modern-look` (2026-12-22)
- Done: two independent reviews, of the new components and of the restyled ones against commit 7972cb4; 25 defects fixed (`tests/test_modern_fixes.py`, `tests/test_restyle_fixes.py`)
- Done on `desktop-widgets` (from `modern-look`, neither is merged or pushed): window parts, docking, agenda, popover and tour, image viewer, carousel, colour and font dialogs, grid freezing, grouping and export, code editor, rich text, PDF and printing, 14 chart kinds, gallery pages, `examples/workbench.py` (2026-12-22)
- Done: four independent reviews of the new parts; about 75 defects fixed, each with a failing test first (`tests/test_*_review.py`, `tests/test_workbench.py`, `tests/test_shared_fixes.py`) (2026-12-23)
- Done: the website in `site/` with real pictures (`scripts/site_shots.py`), samples that a test runs (`tests/test_site.py`) and `.github/workflows/pages.yml`
- Done: 13 more example programs and `examples/launcher.py`, each with `tests/test_example_<name>.py`; the README lists them (2026-12-23)
- Open, found while writing the examples (not fixed): a `validate` message on a card has the window colour behind it; `records.bind_field` posts a TKraft text field on every key; a record set ignores column rules on `post`; `net` and `dnd` report a handler's error wrongly under a `Toplevel`; `TcpServer.start` raises on a host that is not ASCII; `MarkdownView` leaves the colour of a selection without focus to Tk; `actions.Action.link_tool` names a class that does not exist
- Asked for, not started: Windows 95 and BeOS looks (a `style` in the theme: palette, radius, shadow, bevel)
- Next: publish. The repository has no remote: it needs a GitHub address, a push, and Pages set to "GitHub Actions"
- Later: Windows and macOS, both untested. Not checked either: a real high-density display (only a scale of 2 on a virtual one), screen readers, a real printer
- Known limits: Markdown cannot hold list levels that skip a step; a JPEG cut off inside its pixels is accepted for a PDF; an index set by a program in the middle of an emoji breaks it; Enter takes 0.9 s in a document of 100,000 lines with 33,000 closed folds; dashed lines print solid
- Blocked: none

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

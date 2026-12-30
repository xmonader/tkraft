# Project state

## Current State
- Done: production packaging, widget theme polish, safety checks, examples, CI, verify; full review of every module with about 100 reproduced defects fixed, each with a regression test (2026-12-22)
- Done: modern look and about 25 new components on the branch `modern-look` (2026-12-22)
- Done: two independent reviews, of the new components and of the restyled ones against commit 7972cb4; 25 defects fixed (`tests/test_modern_fixes.py`, `tests/test_restyle_fixes.py`)
- Done on `desktop-widgets` (from `modern-look`, neither is merged or pushed): window parts, docking, agenda, popover and tour, image viewer, carousel, colour and font dialogs, grid freezing, grouping and export, code editor, rich text, PDF and printing, 14 chart kinds, gallery pages, `examples/workbench.py` (2026-12-22)
- Done: four independent reviews of the new parts; about 75 defects fixed, each with a failing test first (`tests/test_*_review.py`, `tests/test_workbench.py`, `tests/test_shared_fixes.py`) (2026-12-23)
- Done: the website has 225 pages (2026-12-26): one file each in `site/pages`, put together by `scripts/build_site.py` (`make site`) with one header, menu and search. The reference lists at the end of the component pages are the only place that names a component; the list of all and the search come from them. Pictures by `scripts/site_shots.py`, tests in `tests/test_site.py`, published by `.github/workflows/pages.yml`
- Done: guide (`site/pages/guide.html`) and a reference page for each of the 196 components: `scripts/api.py` reads names, types and defaults from the source, `site/reference/<module>.toml` holds the texts, guides and samples. A new option or method without a description fails `tests/test_site.py`
- Done: 13 more example programs and `examples/launcher.py`, each with `tests/test_example_<name>.py`; the README lists them (2026-12-23)
- Done: the seven defects the examples turned up, and an eighth in the theme (`tests/test_examples_found.py`) (2026-12-23)
- Done: the styles `win95` and `beos` next to `modern` (`theme.attach(root, {"style": ...})`, `theme.set_style`); every showcase page was looked at in both; tests in `tests/test_styles*.py`; rules in `docs/design.md` under "Styles" (2026-12-23)
- Done: `beos` redrawn after Haiku's own drawing code: colours, bevels, shaded faces, grey panels, scroll bars with arrows (2026-12-24)
- Done: 18 new modules: entries, daterange, layouts, bars, spin, sysdialogs, hexview, diffview, treemap, gantt, listview, treetable, mdi, rebar, ribbon, sheet (with sheet_formula), scene, nodes; and document tabs that tear off (`pages`). All of them, and the `beos` redraw, were reviewed independently and the defects fixed, except those under Known limits (2026-12-24)
- Done: the website shows the new modules; all pictures retaken (2026-12-24)
- Done: what qtplus had and tkraft lacked (2026-12-26): sorting by several columns, `filterbuilder`, `selectionbar`, text search in the trees and `ListView` (`textsearch`), `busyoverlay`, folding panes, high contrast (`theme.set_contrast`), `duration`, `growingtext`, `progressbutton`, `lineargauge`, `yearheatmap`, day markers, Gantt fit, arithmetic, bases and units in `NumberEntry`, recent searches, `make bench`. Three independent reviews; the defects were fixed with a failing test first. Left out on purpose: bit flag dropdown, colour wheel, appointment card, sticky header panel, colour scale bar
- Done on `more-widgets` (not merged into `master`, not pushed): the database fixes, `dbfields`, and about 40 components that other toolkits have and tkraft lacked (list in `CHANGELOG.md`); each group was reviewed independently and the defects fixed; five new showcase pages (2026-12-30)
- Left out on purpose: 3D, video, audio. Still missing: DataGrid with pictures, buttons and merged cells in its cells, bands of headings and detail rows (`ttk.Treeview` cannot do them; it needs a grid drawn on a canvas), a web view, a PDF viewer, spell checking, a terminal, other databases than SQLite, paging, taskbar progress, screen readers
- Open: the website has no pictures of the new components; after a conflict a person can only cancel and type again; DBGrid shows booleans as 1 and 0; a danger question that is remembered runs without asking; rich text table cells do not wrap; without Pillow the image editor has no text tool
- Open in high contrast: charts, print preview and docking drop guides were not looked at
- Open in the classic styles: ttk Combobox and Spinbox have plain arrows; `ProgressRing`, gauges, avatars and badges are unchanged; `CheckedList` boxes are filled; chart hover bands are soft tints; no picture at a display scale other than 1
- Published: a push to `master` runs the tests and publishes the website at https://xmonader.github.io/tkraft/ (`.github/workflows/pages.yml`)
- Later: Windows and macOS, both untested. Not checked either: a real high-density display (only a scale of 2 on a virtual one), screen readers, a real printer
- Known limits: one point added to a chart of 100,000 points takes 33 ms; a filter holds at most 50 conditions, since building the rows takes 0.8 s; `DataGrid.on_sort` gets only the first sorted column; window shortcuts still reach a widget under a `BusyOverlay`; in a sheet, thousands of totals that run rightwards to one last column end in `#VALUE!` (8,000 columns); torn-off tabs dock again only in the same main window and need a `tk.Frame`; classic arrow buttons do not stretch on a very wide scroll bar; Markdown cannot hold list levels that skip a step; a JPEG cut off inside its pixels is accepted for a PDF; an index set by a program in the middle of an emoji breaks it; Enter takes 0.9 s in a document of 100,000 lines with 33,000 closed folds; dashed lines print solid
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

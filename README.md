# TKraft

Modern components for Tkinter, built with the standard library only: smooth rounded shapes, one visual style, light and dark.

![The gallery in light and dark](docs/gallery.png)

## Install

```bash
python3 -m pip install -e ".[dev]"
```

Optional extras: `images` (Pillow, for JPEG and WebP) and `tray` (pystray and Pillow).

## Use

```python
import tkinter as tk
from tkraft import buttons, cards, pickers, press, theme

root = tk.Tk()
theme.attach(root, {"mode": "system"})
card = cards.Card(root, title="Reminder")
card.pack(fill="both", expand=True)
buttons.Switch(card.body, text="Every week").pack(anchor="w", pady=6)
pickers.DateField(card.body).pack(anchor="w", pady=6)
press.Button(card.body, "Save", kind="accent", icon="check").pack(anchor="w", pady=6)
root.mainloop()
```

`theme.attach` gives the standard ttk widgets the same look and lets everything follow light and dark mode. Styles such as `Accent.TButton` and `Card.TFrame` are listed in `skin`; the rules behind the look are in [docs/design.md](docs/design.md). `TKRAFT_SCALE` (or the older `TKRAD_SCALE`) overrides the display scale.

## Modules

- Foundation: `theme`, `skin` (ttk styles), `paint` (smooth shapes), `look`, `ctl`, `tooltip`, `icons`, `imaging`
- Actions: `press` (Button, IconButton), `buttons` (Switch, SplitButton, ButtonGroup, LinkLabel)
- Input: `toggles` (Checkbox, Radio), `slider` (Slider, NumberStepper), `sliders` (RangeSlider, Dial, Rating), `fields`, `search`, `filedrop`, `input`
- Pickers: `pickers` (dates, times, colours, long lists), `lookup`
- Cards: `cards` (Card, StatCard, EmptyState, Timeline)
- Status: `feedback` (ProgressBar, ProgressRing, Alert, Chip, Skeleton, Sparkline), `indicators`, `toast`
- Navigation: `navigation` (Sidebar, Toolbar, Stepper, Pagination, Drawer, CommandPalette, PopupMenu)
- Windows: `window` (AppWindow, MenuBar, StatusBar, SplashScreen), `docking` (DockArea), `popover` (Popover, Tour), `choosers` (ColorDialog, FontDialog)
- Data views: `grid` (with frozen columns, groups, totals and CSV), `agenda` (a calendar of events), `tree`, `tiles`, `duallist`, `propgrid`, `table`, `records`, `model`, `bind`, `value`, `validate`, `cells`
- Containers: `pages`, `panes`, `scroll`
- Display: `shapes`, `chart` (14 kinds, zoom, SVG), `markdown`, `imageview`, `carousel`
- Editors: `codeview` (CodeEditor), `richtext` (RichTextEditor), `rich_format` (Markdown and HTML)
- Paper: `print_layout` (Document), `printing` (PrintPreview, PrintDialog), `pdf`
- Dialogs and runtime: `dialogs`, `runtime`, `thread`, `tasks`, `asyncs`, `cursor`
- Services: `actions`, `undo`, `find`, `settings`, `errors`, `events`, `logging`, `schedule`, `i18n`, `help`, `tray`, `net`, `dnd`

Expression bindings in `bind` accept names, attributes, comparisons and boolean operators. Calls, imports and private names are refused.

`net` speaks plain TCP and UDP on the host you choose. There is no encryption and no login.

## Examples

```bash
python3 examples/showcase.py               # every component; try: showcase.py dark charts
python3 examples/workbench.py              # a small Python editor
python3 examples/before_after.py           # a ttk program; add "plain" to see it without TKraft
python3 examples/contacts.py
python3 examples/responsive.py
```

## Website

The page in `site/` is static. `python3 scripts/site_shots.py` takes its pictures again, and `.github/workflows/pages.yml` publishes it when `main` or `master` changes, once GitHub Pages is set to "GitHub Actions" in the settings of the repository.

## Test

```bash
make test
make lint
make verify
```

`make test` runs the test files in parallel; `make test TESTS=tests/test_grid_runtime.py` runs one. `make test` and `make verify` run on a virtual display when `xvfb-run` is installed, and on yours otherwise.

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

There are three styles: the modern one above, and `win95` and `beos` for programs that want the look of those desktops. Choose one with `theme.attach(root, {"style": "win95"})`, change it while the program runs with `theme.set_style("beos")`, and see them all with `python3 examples/showcase.py win95`.

`theme.attach` gives the standard ttk widgets the same look and lets everything follow light and dark mode. Styles such as `Accent.TButton` and `Card.TFrame` are listed in `skin`; the rules behind the look are in [docs/design.md](docs/design.md). `TKRAFT_SCALE` (or the older `TKRAD_SCALE`) overrides the display scale.

## Modules

- Foundation: `theme`, `skin` (ttk styles), `paint` (smooth shapes), `look`, `ctl`, `tooltip`, `icons`, `imaging`
- Actions: `press` (Button, IconButton), `buttons` (Switch, SplitButton, ButtonGroup, LinkLabel), `progressbutton` (ProgressButton)
- Input: `toggles` (Checkbox, Radio), `slider` (Slider, NumberStepper), `sliders` (RangeSlider, Dial, Rating), `fields`, `search`, `filedrop`, `input`, `entries` (PasswordEntry, IpEntry), `spin` (DomainSpinner, ScrollBar), `duration` (DurationField), `growingtext` (GrowingText), `codeinput` (CodeInput), `phonefield` (PhoneField), `calcfield` (Calculator, CalcField), `signaturepad` (SignaturePad)
- Pickers: `pickers` (dates, times, colours, long lists), `lookup`, `daterange` (DateRangeField, DateTimeField), `treecombo` (TreeCombo), `gridcombo` (GridCombo), `fontcombo` (FontCombo), `emojipicker` (EmojiPicker)
- Cards: `cards` (Card, StatCard, EmptyState, Timeline)
- Status: `feedback` (ProgressBar, ProgressRing, Alert, Chip, Skeleton, Sparkline), `indicators`, `lineargauge` (LinearGauge), `busyoverlay` (BusyOverlay), `toast`, `notifications` (NotificationCentre)
- Navigation: `navigation` (Sidebar, Toolbar, Stepper, Pagination, Drawer, CommandPalette, PopupMenu)
- Windows: `window` (AppWindow, MenuBar, StatusBar, SplashScreen), `docking` (DockArea), `mdi` (MdiArea), `rebar` (CoolBar), `ribbon` (Ribbon), `popover` (Popover, Tour), `choosers` (ColorDialog, FontDialog)
- Data views: `grid` (with frozen columns, sorting by several columns, groups, totals and CSV), `filterbuilder` (FilterBuilder), `selectionbar` (SelectionBar), `agenda` (a calendar of events), `tree`, `treetable` (TreeTable), `sheet` (Sheet, a spreadsheet with formulas), `listview` (ListView), `tiles`, `duallist`, `propgrid`, `repeater` (Repeater, rows made of any widgets), `columnbrowser` (ColumnBrowser), `filebrowser` (FileBrowser), `kanban` (KanbanBoard), `orgchart` (OrgChart), `pivot` (PivotTable) and `pivot_data`, `workbook` (Workbook, sheets with tabs), `xlsx` (Excel files), `recurrence` (Rule, repeating events), `table`, `records`, `model`, `bind`, `value`, `validate`, `cells`
- Database: `runtime` (DataSource over SQLite, with foreign keys, master and detail, and a check for rows changed elsewhere; DBGrid, DBNavigator), `dbfields` (DbForm and an editor for each kind of column)
- Containers: `pages` (Wizard, DocumentTabs with tabs that tear off), `panes`, `scroll`, `layouts` (FlowPanel, UniformGrid, FormLayout, anchor), `aspectframe` (AspectFrame), `bars` (InfoBar, HeaderBar, Revealer, Flyout)
- Display: `shapes`, `chart` (17 kinds, zoom, SVG), `sunburst` (Sunburst), `sankey` (Sankey), `svgview` (SvgView), `animation` (AnimatedImage), `barcode` (Barcode, also QR), `mapview` (MapView), `markdown`, `imageview`, `carousel`, `treemap` (TreeMap), `gantt` (Gantt), `yearheatmap` (YearHeatmap), `scene` (SceneView, movable shapes)
- Editors: `codeview` (CodeEditor), `richtext` (RichTextEditor), `rich_format` (Markdown and HTML), `hexview` (HexEditor), `diffview` (DiffViewer), `nodes` (NodeEditor), `imageeditor` (ImageEditor), `chat` (ChatView)
- Paper: `print_layout` (Document), `reports` (Report, bands with totals), `printing` (PrintPreview, PrintDialog), `pdf`
- Dialogs and runtime: `dialogs`, `sysdialogs` (SaveDialog, AboutDialog, PageSetupDialog), `preferences` (PreferencesDialog), `shortcutsheet` (ShortcutSheet), `runtime`, `thread`, `tasks`, `asyncs`, `cursor`
- Services: `actions`, `undo`, `undopanel` (UndoPanel), `find`, `settings`, `errors`, `events`, `logging`, `schedule`, `i18n`, `help`, `tray`, `net`, `dnd`

Expression bindings in `bind` accept names, attributes, comparisons and boolean operators. Calls, imports and private names are refused.

`net` speaks plain TCP and UDP on the host you choose. There is no encryption and no login.

## Examples

`examples/` holds 23 programs, each small enough to read in one sitting and each driven by a test. Start with the launcher: it lists them, shows the source of the chosen one and runs it.

```bash
python3 examples/launcher.py
```

| Program | What it is | Shows |
|---|---|---|
| `showcase.py` | Every component on its own page; try `showcase.py dark charts` | the whole library |
| `before_after.py` | An ordinary ttk program; add `plain` to see it without TKraft | `theme` |
| `workbench.py` | A small Python editor that runs the file you edit | `codeview`, `docking`, `window`, `printing` |
| `contacts.py` | A contact list with a slide-in form | `grid`, `search`, `navigation.Drawer`, `toast` |
| `expenses.py` | An expense tracker grouped by category, with a chart and CSV export | `grid` groups and totals, `chart`, `validate` |
| `orders.py` | Customers and their orders as master and detail | `records`, `table`, `lookup`, `panes` |
| `planner.py` | A calendar by day, week and month | `agenda`, `pickers`, `navigation.Drawer` |
| `notes.py` | Notes in rich text, kept as Markdown files | `richtext`, `rich_format`, `window`, `dialogs` |
| `invoice.py` | An invoice with a print preview and a PDF | `print_layout`, `printing`, `pdf`, editable `grid` |
| `reader.py` | A Markdown reader with a file tree, an outline and find | `markdown`, `tree`, `find` |
| `photos.py` | A picture browser with zoom and a slide show | `tiles`, `imageview`, `carousel`, `imaging` |
| `monitor.py` | A live dashboard of the machine it runs on | `cards.StatCard`, `feedback`, `chart`, `schedule`, `tasks` |
| `sketch.py` | A drawing program with undo, JSON files and SVG export | `actions`, `undo`, `choosers`, `window` |
| `chat.py` | A chat room over the local network | `net`, `toast`, `indicators` |
| `todo.py` | A task list with undo, drag to reorder and a command palette | `undo`, `actions`, `dnd`, `settings` |
| `timer.py` | A focus timer that stays right after the computer slept | `schedule`, `feedback.ProgressRing`, `slider` |
| `signup.py` | A wizard in four steps that checks each field as you type | `navigation.Stepper`, `validate`, `propgrid` |
| `responsive.py` | Background work with progress and cancel | `tasks`, `logging` |
| `regex_tester.py` | Test a regular expression with flags on sample text, with every match in a table | `codeview`, `grid`, `toggles`, `panes` |
| `sqlite_studio.py` | Browse a SQLite database, edit its tables and run SQL queries | `runtime`, `dbfields`, `codeview`, `tree`, `grid` |
| `habit_heatmap.py` | Habits as a year heatmap, with streaks and days to mark | `yearheatmap`, `cards`, `buttons` |
| `hex_viewer.py` | A read-only hex viewer with text and byte search | `hexview`, `toggles`, `buttons`, `window` |
| `json_tree_viewer.py` | Edit JSON beside its tree, with errors marked in the editor | `codeview`, `tree`, `panes` |

The programs that keep data write it under your configuration folder (`~/.config` on Linux), never into the repository.

## Website

The website has a guide and a reference page for each of the 238 components. The pages are in `site/pages`, one file each. Names, types and defaults in the reference are read from the source, and the descriptions are in `site/reference/<module>.toml`; `python3 scripts/api.py <module>` lists what is not described yet or no longer exists. `make site` puts them together with the shared header, menu and search in `build/site`, where `index.html` opens in a browser. `python3 scripts/site_shots.py` takes the pictures again. `.github/workflows/pages.yml` builds and publishes the website when `main` or `master` changes, once GitHub Pages is set to "GitHub Actions" in the settings of the repository.

## Test

```bash
make test
make lint
make verify
make bench
```

`make test` runs the test files in parallel; `make test TESTS=tests/test_grid_runtime.py` runs one. `make test` and `make verify` run on a virtual display when `xvfb-run` is installed, and on yours otherwise.

`make bench` times the grid, the chart and the code editor with large data and prints a table. `make bench BENCH_ARGS="--only grid --json times.json"` runs one of them and saves the numbers.

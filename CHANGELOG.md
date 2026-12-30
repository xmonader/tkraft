# Changelog

## Unreleased

- Database: DataSource takes dates, times and booleans by the declared type of a column, enforces foreign keys, refuses to overwrite or delete a row that changed elsewhere (`DataConflictError`, `post(overwrite=True)`), and follows a master with `follows` and `link`. DBGrid redraws only the rows that changed.
- New database editors: DbText, DbNumber, DbDate, DbCheck, DbMemo, DbImage, DbLookup, and DbForm, which makes a form from the columns of a table.
- New data components: PivotTable, Workbook, KanbanBoard, OrgChart, Repeater, ColumnBrowser, FileBrowser, and `xlsx` to read and write Excel files. DataGrid has `to_xlsx`.
- New fields: TreeCombo, GridCombo, FontCombo, CodeInput, PhoneField, EmojiPicker, Calculator, CalcField and SignaturePad.
- New display components: Barcode (with QR codes), AnimatedImage, SvgView, MapView, ImageEditor, Sunburst and Sankey. Chart has the kinds funnel, waterfall and boxplot.
- New: Report for printed reports in bands with totals, PreferencesDialog, NotificationCentre, ChatView, UndoPanel, ShortcutSheet and AspectFrame.
- Agenda shows repeating events (`recurrence.Rule`) and people or rooms side by side. Sheet merges cells. RichTextEditor has tables, which are printed as tables.
- Message dialogs can offer "Do not show this again" (`remember` and `settings`).
- Behaviour that changed: a delete or insert that breaks a foreign key now fails, a date column refuses plain numbers, and `DataSource.post()` returns False when nothing differs.
- New components: FilterBuilder, SelectionBar, BusyOverlay, DurationField, GrowingText, ProgressButton, LinearGauge and YearHeatmap.
- DataGrid sorts by several columns: Shift+click a further heading, or set `sort_columns`.
- DataTree, TreeTable and ListView find text, highlight it, step through the matches and can show the matches only.
- High contrast on a light and a dark ground: `theme.attach(root, {"contrast": "high"})` or `set_contrast("high")`.
- Panes fold away from their splitter with `add_pane(..., collapsible=True)`, and `save_state` keeps the layout.
- NumberEntry can work out arithmetic, show whole numbers in base 16 or 2, and convert units. SearchBox can offer recent searches.
- MonthCalendar marks days with dots. Gantt fits its time axis to all tasks and moves by days.
- `make bench` times the grid, the chart and the code editor.
- Fixed: a node held at the edge of a NodeEditor could stop the program on a slow display.
- Fixed: Settings with a relative folder saved to another place once the program changed its directory.

## 0.1.0

First packaged release of the Tkinter component library.

- Custom controls, pickers, data views, dialogs and runtime helpers on the standard library.
- A new look: smooth rounded shapes, one set of sizes and colours, and the same style for plain ttk widgets. The rules are in `docs/design.md`.
- New components: Button, IconButton, Checkbox, Radio, Slider, NumberStepper, TimeField, ColorField, FileDrop, MessageDialog (with `alert` and `confirm`), Card, StatCard, EmptyState, Timeline, ProgressBar, ProgressRing, Alert, Chip, Skeleton, Sparkline, Sidebar, Toolbar, Stepper, Pagination, Drawer, CommandPalette and PopupMenu.
- Main windows: AppWindow with a menu bar, toolbar and status bar, SplashScreen, and DockArea for panels that dock, share tabs, fold away or float.
- Popover, Tour, ColorDialog, FontDialog, ImageView and Carousel.
- Agenda, a calendar with day, week, month and list views.
- DataGrid freezes and hides columns, groups rows with subtotals, shows totals and exports CSV.
- CodeEditor completes words, folds blocks and marks problems. RichTextEditor edits formatted text and reads and writes Markdown and HTML.
- Document lays out reports for PDF files, a print preview and printers.
- Chart has 14 kinds, zoom, a second axis, live data and SVG files.
- Drawn controls have the right default size on high-density displays.
- The showcase is a gallery with a page per topic, a command palette and a switch for the dark theme.
- Theme-aware drawing, including dark mode, for tabs, wizards, tooltips, fields and image boxes. Attaching a theme also paints the root window and the classic widgets made before it.
- Expression bindings accept only a checked subset of Python, and database paths cannot leave the application folder.

Behaviour to know when moving from a pre-release copy:

- The colours changed, and dark mode writes dark text on accent and danger buttons. New theme tokens: `hover` and `accent_soft`.
- `NumberEntry` and `ShortcutEntry` are frames; the Tk entry is their `entry`. `DualList` draws its own rows: use `rows`, `chosen` and `current` where you used the two `Listbox` widgets.
- A failed `Validator` rule also gives the field a red outline.
- `PropertyGrid` asks for the height of its rows, up to about ten.
- `Separator` asks for its thickness only. Give it `fill`, `sticky` or a size.
- `DocumentTabs` takes the keyboard focus: Left and Right switch, Delete closes. Middle-click no longer closes a tab without a close button.
- `Ctrl+Shift+letter` no longer runs an action bound to `Ctrl+letter`.
- A comma in a typed number only separates thousands: `1,234.5` is read and `3,50` is refused. CSV columns with values like `00501` stay text.
- `RangeSlider` and `Dial` always reach their maximum, also when the steps do not land on it.
- `ShortcutEntry` writes a digit as `<Control-Key-1>`; the old `<Control-1>` was a mouse button to Tk.
- A query that returns two columns of one name numbers the second one (`id`, `id_2`).
- Sockets of `net` close with the window that owns them.
- `MemoryTable.save()` stores the pending edit first. Autosave waits until the edit is posted or cancelled.
- Leaving a cell editor without changing the value no longer calls `on_edit`.
- Posted work runs in order, one item after the other. Later items run inside an earlier one only while that one has a modal window open.
- A `DataGrid` prints its visible columns only; `Document.from_model(grid, columns=...)` prints others.
- `column_layout()` holds only the widths that somebody chose.
- `header_height` of `Collapsible` is in design pixels.
- Components made before `theme.attach` take its colours, but keep the sizes they were made with.

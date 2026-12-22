# TKraft

Reusable custom components for Tkinter, built with the standard library only.

## Install

```bash
python3 -m pip install -e ".[dev]"
```

Optional extras: `images` (Pillow, for JPEG and WebP) and `tray` (pystray and Pillow).

## Use

```python
import tkinter as tk
from tkraft import buttons, sliders, pickers, theme

root = tk.Tk()
theme.attach(root, {"mode": "system"})
buttons.Switch(root, text="Wi-Fi").pack()
sliders.Rating(root).pack()
pickers.DateField(root).pack()
root.mainloop()
```

`theme.attach` paints ttk widgets and lets the drawn controls follow light and dark mode. `TKRAFT_SCALE` (or the older `TKRAD_SCALE`) overrides the display scale.

## Modules

- Foundation: `theme`, `look`, `ctl`, `tooltip`, `icons`, `imaging`
- Controls: `buttons`, `sliders`, `search`, `indicators`, `fields`, `input`
- Pickers: `pickers`, `lookup`
- Data views: `grid`, `tree`, `tiles`, `duallist`, `propgrid`, `table`, `records`, `model`, `bind`, `value`, `validate`, `cells`
- Containers: `pages`, `panes`, `scroll`
- Display: `shapes`, `chart`, `markdown`, `codeview`, `toast`
- Dialogs and runtime: `dialogs`, `runtime`, `thread`, `tasks`, `asyncs`, `cursor`
- Services: `actions`, `undo`, `find`, `settings`, `errors`, `events`, `logging`, `schedule`, `i18n`, `help`, `tray`, `net`, `dnd`

Expression bindings in `bind` accept names, attributes, comparisons and boolean operators. Calls, imports and private names are refused.

`net` speaks plain TCP and UDP on the host you choose. There is no encryption and no login.

## Examples

```bash
python3 examples/showcase.py
python3 examples/contacts.py
python3 examples/responsive.py
```

## Test

```bash
make test
make lint
make verify
```

`make test` runs the test files in parallel; `make test TESTS=tests/test_grid_runtime.py` runs one. `make test` and `make verify` run on a virtual display when `xvfb-run` is installed, and on yours otherwise.

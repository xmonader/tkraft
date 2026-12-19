# TKraft

Reusable custom components for Tkinter, built with the standard library only.

```python
import tkinter as tk
from tkraft import buttons, sliders, pickers

root = tk.Tk()
buttons.Switch(root, text="Wi-Fi").pack()
sliders.Rating(root).pack()
pickers.DateField(root).pack()
root.mainloop()
```

## Modules

- Foundation: `theme`, `look`, `ctl`, `tooltip`, `icons`, `imaging`, `chrome`-free
- Controls: `buttons`, `sliders`, `search`, `indicators`, `fields`, `input`
- Pickers: `pickers`, `lookup`
- Data views: `grid`, `tree`, `tiles`, `duallist`, `propgrid`, `table`, `records`, `model`, `bind`, `value`, `validate`, `cells`
- Containers: `pages`, `panes`, `scroll`
- Display: `shapes`, `chart`, `markdown`, `codeview`, `toast`
- Dialogs and runtime: `dialogs`, `runtime`, `thread`, `tasks`, `asyncs`, `cursor`
- Services: `actions`, `undo`, `find`, `settings`, `errors`, `events`, `logging`, `schedule`, `i18n`, `help`, `tray`, `net`, `dnd`

Run the test suite with `make test` (uses `xvfb-run` when available).

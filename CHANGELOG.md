# Changelog

## 0.1.0

First packaged release of the Tkinter component library.

- Custom controls, pickers, data views, dialogs and runtime helpers on the standard library.
- Theme-aware drawing, including dark mode, for tabs, wizards, tooltips, fields and image boxes. Attaching a theme also paints the root window and the classic widgets made before it.
- Expression bindings accept only a checked subset of Python, and database paths cannot leave the application folder.

Behaviour to know when moving from a pre-release copy:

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

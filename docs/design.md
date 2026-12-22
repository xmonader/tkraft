# How TKraft components look and behave

Rules for every widget in `src/tkraft`. The reference implementations are `buttons.py`, `sliders.py` and
`indicators.py` (drawn controls), `search.py` (controls built around an entry) and `skin.py` (ttk styles).

## Drawing

- Every curve and slanted line comes from `paint`, which returns smooth images. `create_oval`, `create_arc`
  and `create_polygon` have jagged edges on X11 and Windows. Straight horizontal and vertical lines, plain
  rectangles and text are drawn with the canvas.
- A drawn control extends `ctl.Control` and uses `round_rect`, `disc`, `ring`, `chevron` and `stamp` (which
  shows an image and holds on to it). Tk blanks an image as soon as Python drops the last reference.
- A control built from an entry and buttons is a `tk.Frame` with a `look.Backing` behind its children. The
  outline comes from `look.field_edge`.
- Plain containers use the ttk styles of `skin`: `Card.TFrame`, `Panel.TFrame`, `Surface.TFrame`,
  `Title.TLabel`, `Muted.TLabel`, `Caption.TLabel`, `Accent.TButton`, `Soft.TButton`, `Ghost.TButton`,
  `Danger.TButton`. ttk ignores the padding of a frame style, so give the frame a `padding`.
- Redraw cost matters: a shape of the same size and colours is cached, a new one takes 2 to 10 ms. Do not put a
  changing float in a shape's size when a rounded one looks the same.

## Sizes, in design pixels (`self.px(...)` or `look.px(widget, ...)`)

| What | Size |
|---|---|
| Height of buttons, fields and segments | 34 |
| Corner radius of controls, menus and list pop-ups | 8 |
| Corner radius of cards, dialogs and toasts | 12 |
| Corner radius of chips and selected rows | 6 |
| Outline | 1, focused 2 |
| Space inside a field, left and right | 10 |
| Space between related controls, between groups | 8, 16 |
| Row height in lists and tables | 32 |
| Icon beside text | 16 |

## Colours (`look.colours(widget)`)

- `window` is the page, `surface` a card or field on it, `surface_alt` a recessed or disabled area, `hover` a row
  or button under the pointer.
- `accent` marks the main action, the selection and the focus. One accent button per group.
- A selected row or item is `accent_soft` with normal text; `accent` with `accent_text` is for buttons and
  chosen toggles.
- Secondary text is `text_muted`. `border` is for outlines and rules only.
- Never write a colour into a widget except white on an avatar colour. Text on `accent` and `danger` is `accent_text`, which is
  white in light mode and dark in dark mode.

## States

Every interactive component shows normal, hover, pressed, focused and disabled, in light and dark. It changes
at once when the theme does (`look.follow`), and works without an attached theme.

## Behaviour

- Everything the mouse can do, the keyboard can do. Tab reaches the control once; arrows move inside it.
- `value`, `on_change`, `watch`, `state`, `configure` and `cget` as in `look.Watchable` and `ctl.Control`. Setting the
  value from code follows the neighbouring controls.
- Bad arguments raise `ValueError` that names the argument and the value.
- A view with an outline of its own takes `outlined=False` for use inside a panel that already has one.
- `default_size` of a drawn control is in design pixels; `ctl.Control` scales it. A `width` or `height` given by the caller is in screen pixels.
- Delayed work goes through `look.later`, variable traces through `look.trace`, so that nothing outlives the widget.

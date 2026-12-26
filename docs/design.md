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

## High contrast

`theme.attach(root, {"contrast": "high"})` or `set_contrast("high")`. It is separate from `mode`, which still says light or
dark, and like the mode it rests in the classic styles. The shape is `paint.HIGH_CONTRAST`: the modern one with
`contrast` set.

- Text reads at 7 to 1 on every ground, disabled text, lines and marks at 3 to 1.
- A program's `accent`, `danger`, `success` and `warning` are darkened or lightened until they reach 7 to 1. Its other
  overrides of built-in tokens are not used; tokens of its own are kept as given.
- The focus line is three pixels (`look.focus_width`). A chosen row is filled with the accent and takes `accent_text`
  (`look.solid`, `look.chosen`), so a control asks `look.solid(self)`, not `self.classic`, before it picks the ink.
- A fixed colour goes through `look.legible`, the empty part of a track or rating through `look.faint`.

## States

Every interactive component shows normal, hover, pressed, focused and disabled, in light and dark. It changes
at once when the theme does (`look.follow`), and works without an attached theme.

## Styles (`theme.attach(root, {"style": ...})`, `theme.set_style`)

There are three: `modern` (the default), `win95` and `beos`. A style is a palette and a `paint.Shape`. The two classic
ones have one appearance, so `mode` rests while one of them is shown and counts again in `modern`.

In a classic style `paint.box` and `Control.round_rect` change what they draw, so a control needs no code of its own for most of it:

- Corners are cut back: square in `win95`, three design pixels in `beos`. A circle stays a circle.
- A shadow is left out. Its room stays, so nothing moves.
- A box that says what it is gets an edge of two tones. Say it with `relief`:
  `raised` for what is pressed or dragged (a button, a handle, a tab), `sunken` for what is typed in or looked into
  (a field, a list, the track of a bar), `group` for a card, `pressed` for a button while it is held down. The modern style ignores `relief`,
  so it is always safe to pass.
- With a `relief`, an outline is a plain line around the two tones. Give one only when it says something (focus, the main
  button, a wrong value): a field at rest has none.

What a control decides itself, with `self.classic` (or `paint.shape_of(widget).classic`):

- Colours that mean "this stands out" in the modern style. A raised thing has the face `palette["window"]` whatever its kind;
  the kind shows in the text (`danger`, `accent`) or in a dark line around it. `press._Push.face` is the model.
- A mark on white: a chosen check box is a white box with a dark tick, not a filled one.
- `surface` is the colour of a field, a list or a page (white in both classic styles), `window` the grey everything stands on.
  A panel that holds controls (a card, a popover, the body of a drawer or of a docked panel) takes `look.ground(widget, palette)`:
  white in `win95`, grey in `beos`, as on Haiku. For `theme.bind` the token is `ground`.

Shared decisions, so that every component makes the same one:

- A button part of a drawn control: `press.classic_button`. A toggle that stays down, or a chosen segment, lies in on `surface_alt`.
- A chosen row: `look.chosen(widget, palette, focused)`, the accent with its text while the view has the keyboard and grey
  while it has not; in `beos` one grey with black text. Colours that a style sets by role (`focus`, `mark`, `bar`) come from `look.style_colour`.
  A row under the pointer: `look.lit`. The chosen entry of a menu: `overlay.chosen(widget, palette, menu=True)`.
- A title: `overlay.title_colours` (a navy bar in `win95`, a yellow tab in `beos`). A dialog leaves its title to the desktop.
- A panel the library fills itself (menu, toast, command palette) is `overlay.panel`, the grey of the window. A panel that holds
  the program's content (a popover, the body of a drawer) is `look.ground`.
- A tool tip is `look.TIP` with a dark line.
- The colours of a kind (`danger`, `success`, `warning`) are for marks and for text; they read on the grey of the window.
- `look.Backing.relief` and `Sheet.paint(fill, border, relief)` say what a shared box is; `FieldIcon(raised=True)` is the button that opens a field's panel.

`beos` follows the default look of Haiku: its colours, its tints (`paint.tint`) and faces that are shaded (`Shape.shades`).
Both classic styles have scroll bars with arrow buttons (`skin._classic_bar`).

Every component must read well in all three styles. `python3 examples/showcase.py win95` (or `beos`) shows them.

## Behaviour

- Everything the mouse can do, the keyboard can do. Tab reaches the control once; arrows move inside it.
- `value`, `on_change`, `watch`, `state`, `configure` and `cget` as in `look.Watchable` and `ctl.Control`. Setting the
  value from code follows the neighbouring controls.
- Bad arguments raise `ValueError` that names the argument and the value.
- A view with an outline of its own takes `outlined=False` for use inside a panel that already has one.
- `default_size` of a drawn control is in design pixels; `ctl.Control` scales it. A `width` or `height` given by the caller is in screen pixels.
- Delayed work goes through `look.later`, variable traces through `look.trace`, so that nothing outlives the widget.

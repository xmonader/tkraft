# Project state

## Current State
- Done: production packaging, widget theme polish, safety checks, examples, CI, verify; full review of every module with about 100 reproduced defects fixed, each with a regression test (2026-12-22)
- Done: modern look and about 25 new components on the branch `modern-look` (2026-12-22)
- Done: two independent reviews, of the new components and of the restyled ones against commit 7972cb4; 25 defects fixed (`tests/test_modern_fixes.py`, `tests/test_restyle_fixes.py`)
- Next: merge `modern-look`
- Not checked: Windows, macOS, high-density displays; four light chart colours have a contrast under 3:1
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

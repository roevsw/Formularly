## Calculator

The calculator uses the shared shortcut registry, so every command appears in
the shortcut overlay (`F1` or `?`) and on its button as a key hint.

| Keys | Action |
|---|---|
| `Enter` | Evaluate the expression and add it to history. |
| `Esc` | Clear the entry. |
| `↑` / `↓` | Recall the previous / next history expression. |
| `Ctrl/Cmd+Shift+D` | Toggle exact and decimal result form. |
| `Ctrl/Cmd+Shift+G` | Cycle angle mode: degrees, radians, gradians. |
| `Ctrl/Cmd+Shift+C` | Copy the current result. |
| `Alt+Enter` | Insert the expression or result at the editor caret. |
| `Ctrl/Cmd+Shift+M` | Memory add. |
| `Ctrl/Cmd+Shift+R` | Memory recall. |
| `Ctrl/Cmd+Shift+L` | Memory clear. |
| `Ctrl/Cmd+Shift+A` | Insert the previous answer (`Ans`). |
| `F1`, `?` | Open the searchable shortcut overlay. |
| `Ctrl/Cmd+/` | Open the command palette. |

### Scientific keypad

- `Alt+1` … `Alt+6` switch keypad sections: Basic, Functions, Calculus,
  Constants, Memory and Modes. The active section takes priority when a
  shortcut appears in more than one section.
- Every key shows its shortcut in the tooltip and exposes it through
  `aria-keyshortcuts`; the always-visible mode bar adds `Alt+Shift+G`
  (angle), `Alt+Shift+X` (exact/decimal), `Alt+Shift+O` (number format),
  `Alt+Shift+P` (precision), `Alt+Shift+B` (base) and `Alt+Shift+M`
  (memory recall).
- Templates such as fractions, roots and function calls place the caret in
  the first slot, so typing continues inside the new structure.

### Symbolic commands

The calculator evaluates these commands offline from the entry, the keypad or
the editor's calculate bridge:

| Command | Meaning |
|---|---|
| `partfrac(expr, x)` | Partial fraction decomposition of a rational expression. Aliases: `apart`, `partial_fraction`, `partial_fractions`, `partialfraction`, `partialfractions`, `partfractions`. The variable may be omitted when the expression has only one. |
| `simplify(expr)`, `expand(expr)`, `factor(expr)` | Rewrite an expression. |
| `solve(eq, x)` | Solve an equation or system. |
| `diff(expr, x)`, `integrate(expr, x, a, b)`, `limit(expr, x, a)`, `series(expr, x, a, n)` | Calculus commands. |

`partfrac(1/(x^2-1), x)` returns `1/2/(x - 1) - 1/2/(x + 1)` in the
calculator's exact form and `\frac{1}{2 \left(x - 1\right)} - \frac{1}{2 \left(x + 1\right)}`
as LaTeX. The Calculus keypad tab includes a **Partial fractions** key
(`Alt+Shift+9`), and the Help dialog lists the commands.

### Typing and focus

- When focus is outside a text field, printable characters go into the
  calculator entry, so the calculator can be driven without the mouse.
- On the keypad, `Tab` enters and leaves the keypad once; arrow keys move
  between keys (grid-aware: `Home` / `End` move within a row), and `Enter` or
  `Space` presses the focused key.
- Buttons, tabs and list options keep their native `Enter`, `Space` and arrow
  key behaviour; calculator shortcuts do not steal those keys.
- While typing in the entry, only shortcuts that are safe in text fields run
  (`Enter`, `Esc`, arrows and modifier shortcuts). Plain letters and symbols
  type normally.

### Shortcut overlay

- `↑` / `↓`, `Home` / `End`, `PageUp` / `PageDown` move through the list.
- `Enter` runs the selected command; `Esc` closes and returns focus to where
  it was opened.
- Typing filters by command name, description, group or shortcut; the result
  count is announced through a polite live region.
- `Tab` and `Shift+Tab` stay inside the dialog while it is open.

### Screen-reader support

- Results are announced politely (`role="status"`); errors assertively
  (`role="alert"`) with the real message.
- Rendered results and history entries expose spoken descriptions such as
  "1 over 2", "x squared minus 5 x plus 6 equals 0" or "2 H 2 plus O 2 yields
  2 H 2 O" via `aria-label`, `<title>` and `<desc>`.
- Every shortcut row is rendered with text labels and visible `<kbd>` key
  caps; buttons carry `aria-keyshortcuts` and a visible key hint.
- High-contrast and forced-colors modes keep focus rings, borders and the
  selected option clearly distinguished; reduced motion disables transitions.

# Keyboard shortcuts & editing gestures

## Canvas editing

| Keys | Action |
|---|---|
| Printable characters | Insert at caret (auto role classification: variable italic, number upright, operator/relation spacing). |
| `^` / `Ctrl+H` | Start superscript on the previous atom (or empty script container). |
| `_` / `Ctrl+L` | Start subscript on the previous atom. |
| `Ctrl+J` | Sub + superscript. |
| `Enter` | Start a new line below the current one inside the same equation; `↑`/`↓` and the mouse move between lines. |
| `Tab` / `Shift+Tab` | Next / previous editable slot, matrix cell, pile row or equation container; leaves the editor at the last/first container so focus continues in normal order. |
| `←` / `→` | Move across container boundaries (bubbles into parent/end at root). |
| `↑` / `↓` | Move to the nearest caret on the line above/below using layout hit geometry. |
| `Home` / `End` | Start / end of current slot. |
| `Backspace` / `Delete` | Delete previous/next atom; at slot boundary structural deletion removes/moves out of the owning template. |
| `Escape` | Leave the canvas. |
| Click | Place caret at the nearest boundary inside the deepest containing template slot/cell/row. |
| `Ctrl+C` / `Ctrl+X` / `Ctrl+V` | Copy/cut/paste LaTeX + JSON + MathML; smart paste detects JSON, MathML, LaTeX, chemistry and plain text. |
| `Ctrl+Z` / `Ctrl+Y` / `Ctrl+Shift+Z` | Undo / redo. |

## Menu bar

The menu bar at the top of the window follows the classic equation-editor layout: **File**, **Edit**, **View**, **Format**, **Style**, **Size**, **Preferences** and **Help**, with Formularly's own Export, Share, Plugins, Theme and workspace tools still on the toolbar. Menus open with a click or with the arrow keys; `Esc` closes a menu, `←`/`→` move between menus, `↑`/`↓` move between commands and `Enter` runs the highlighted command. Check marks show the current state of View toggles and list the open documents.

File commands keep the current file name and path, show unsaved changes next to the title and save to the app's `.eqe` format. **Save As…** uses the desktop save dialog when the window provides one, the browser's File System Access save dialog where available, and otherwise downloads the file with a message saying where it went. **Print…** prints the equation through the browser or desktop print dialog.

## Application shortcuts

| Keys | Action |
|---|---|
| `Ctrl+S` | Save the current document (asks for a name when it is untitled). |
| `Ctrl+O` | Open `.eqe`, `.tex`, `.json`, `.mml`, `.eqp`, image (OCR). |
| `Ctrl+N` | New equation document. |
| `Ctrl+F4` | Close the current document; unsaved changes ask to save first. |
| `Ctrl+P` | Print the equation. |
| `Alt+F4` | Exit Formularly (desktop window) or ask the browser to close the window. |
| `Cmd+W` / `Cmd+Q` | In Formularly's own window on macOS: close the document (and the window with its last document) / quit. Both ask to save unsaved changes, and so does the red close button. |
| `Cmd+M` | Minimize the window on macOS. |
| `Ctrl+Z` / `Ctrl+Y` / `Ctrl+Shift+Z` | Undo / redo. |
| `Ctrl+X` / `Ctrl+C` / `Ctrl+V` | Cut / copy / paste the selected equation or the whole equation. |
| `Ctrl+A` | Select all of the equation. |
| `Ctrl+Shift+M` | Open the Math Input Panel for typed or handwritten maths. |
| `Ctrl+F` | Insert fraction template. |
| `Ctrl+R` | Insert square-root template. |
| `Ctrl+B` / `Ctrl+I` | Toggle bold (vector) / italic (variable) role on the previous character. |
| `Ctrl+Shift+E` | Focus and select the Live LaTeX box. |
| `Ctrl+Shift+Y` | Show All: mark explicit spaces and alignment marks. |
| `Ctrl+Shift+N` | Show Nesting: show the nested slot boxes. |
| `Ctrl+Shift+L` / `Ctrl+Shift+J` / `Ctrl+Shift+R` | Align the lines of a multi-line equation left / centre / right (or the pile/matrix at the cursor). |
| `Ctrl+;` / `Ctrl+:` | Smaller / Larger: decrease or increase the size of the selection or equation. |
| `Ctrl+Alt+K` | Show or hide Symbol Palettes. |
| `Ctrl+Alt+T` | Show or hide Template Palettes. |
| `Ctrl+Alt+F` | Show or hide the Small Bar. |
| `Ctrl+Alt+L` | Show or hide the Large Tabbed Bar. |
| `Ctrl+Alt+S` | Show or hide the Small Tabbed Bar. |
| `Ctrl+Alt+B` | Show or hide the Toolbar. |
| `Ctrl+Alt+R` | Show or hide the Ruler. |
| `Esc` | Close open modal. |
| `Tab` / `Shift+Tab` in modal | Trap focus inside dialog. |

## Presentation mode

Open **Present steps** in Solve & Steps after a solve, or press `Alt+P`. The
overlay shows the problem first and reveals one step at a time; the answer is
the last slide.

| Keys | Action |
|---|---|
| `→`, `↓`, `Space`, `Enter`, `PageDown` | Reveal the next step (or the answer). |
| `←`, `↑`, `PageUp`, `Backspace` | Hide the last revealed step. |
| `Home` / `End` | Restart from the problem / reveal all steps. |
| `P` | Play or pause automatic advance. |
| `A` | Show or hide the notes. |
| `F` | Toggle full screen. |
| `Esc` | Exit the presentation and return focus to where it was opened. |
| `Tab` / `Shift+Tab` | Move between the overlay controls; focus stays inside the dialog. |

While typing in the notes box, letters go into the note and only `Esc` and
`Tab` keep their presentation meaning. Notes are stored per problem in
`localStorage` under `eqe.present.annotations`. The reduced-motion preference
disables the progress and button transitions.

## Parity notes

The editor implements classic template insertion and TeX-style typing (`^`, `_`, smart fractions/roots via shortcuts).

### Customising shortcuts

Open **Shortcuts** in the inspector (or **Preferences → Keyboard shortcuts**) and choose **Change** on a command, then press the new combination. `Esc` cancels; **Reset** restores one command and **Restore all defaults** clears every change. A combination already used by another command is refused with the name of the command that owns it, and edits are saved in the browser profile so they survive reloads. The primary modifier is stored as `Mod`, so a binding follows the user between Windows/Linux (`Ctrl`) and macOS (`Cmd`).

The table above lists the default bindings; every command in the application shortcut registry (the application and editor commands listed here) can be changed this way.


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

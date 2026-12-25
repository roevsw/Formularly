# Release notes: preferences and tools

This revision brings full equation preferences and placement controls to
Formularly, makes every saved value change the drawing, adds the Insert Symbol
dialog, and lets the zoom reach 800 %. Formularly's own settings stay where
they were. Every item below was checked on Linux by the JavaScript and Rust
suites, and on Windows 11 with the installed program and Microsoft 365 Word
and PowerPoint; macOS was not run for this revision.

## Equation preferences

- **Define Spacing** holds all thirty spacing values and the
  placement values for integral limits, limit columns, scripts, root indexes,
  labels, fractions and fences. Every one of the values now changes the
  drawing in the editor, in the exported SVG, PNG, EMF and WMF pictures, and in
  the embedded engine. Values entered in an `.eqp` file take effect.
- **Define Sizes** drives scripts, scripts of scripts, limits, root indexes,
  arrow and brace labels, big operators and symbols with seven
  factory sizes (Full 12 pt, Subscript/Superscript 58 %, Sub-Subscript 42 %,
  Symbol 150 %, Sub-Symbol 100 %, User 1 75 %, User 2 150 %). The Full size
  also sets the physical drawing size in points.
- **Define Styles** offers Simple and Advanced views, a font list taken from
  the installed fonts, and Bold and Italic boxes for each style.
- **Fence Alignment** offers three placements (fence centred on the
  axis, fence covers the contents, fence and contents centred on the axis) and
  Formularly's top and bottom choices. New pointed fences and new other fences
  take their own defaults, and Ctrl+Shift+A cycles the fence at the cursor.
- **Cut and Copy Preferences** offers the equation object, a translation
  (MathML or TeX from a translator list, with the translator name and the
  embedded equation data as options), or a translation formatted for an
  application or website, beside Formularly's plain-text, object and picture
  choices.
- Every equation-preference dialog has **Use for new equations**, **Factory
  settings** and **Apply**, and the values are saved to and loaded from `.eqp`
  files with the new `[Placement]` and `[Language]` sections.

## Placement and hand adjustments

- Integral limits follow the selected placement and the spacing values; inline
  and display integrals have their own values.
- Ctrl+click selects any part of an equation (a limit, a script, a fraction
  part, an accent or bar, a matrix cell), and Ctrl+arrow moves it one screen
  pixel at the current zoom; Shift halves the step. Format → Reset Nudge puts
  it back.
- Selecting a template and Ctrl+clicking another template on the toolbar
  replaces it and moves the typed contents into the matching boxes: integrals
  and other large operators, fractions, fences, matrices, radicals, scripts,
  arrows, accents and bars.

## Other tools

- **Insert Symbol** shows each symbol's Unicode code, block and description,
  lets you view by font, assign and remove a shortcut in the dialog, and keeps
  the dialog open after **Insert** until **Close**.
- **Zoom** adds 400 % (Ctrl+4) and 800 % (Ctrl+8); **Other…** accepts 25 % to
  800 % and explains a refused value.
- The bundled Physics Pack registers without a notice; "Plugin loaded" shows
  once when the user loads a plugin.
- The interface is English only. Workspace Preferences states this as a static
  note and offers no language selector.

## Not in this revision

The settings planned for Workspace Preferences (toolbar size, caret
thickness, empty-slot thickness, ruler units, editor colours, status-bar codes,
keyboard TeX entry, replaying instructional messages), Web and GIF Preferences
(dpi, background, smooth edges, paste variables), Object Editing Preferences
(the ask-about-saving choice and warm start), the extra Save As file types and
automatic numbering, the Edit Color Menu ordering controls, the Functions
Recognized extensions, and the full Customize Keyboard coverage of symbols,
templates and one-shot modifiers are not in this revision. The existing
Functions Recognized and Customize Keyboard dialogs work as before; see
[LIMITATIONS.md](LIMITATIONS.md).

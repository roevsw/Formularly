# Preferences and tools

This guide describes the preference dialogs and related tools in Formularly.
Equation preferences belong to each equation; application preferences belong
to the program and every open window. Formularly's own settings stay beside
the classic equation-editor settings. A choice is stored when you apply it.

The labels and options listed here are also in
[SETTINGS-GLOSSARY.md](SETTINGS-GLOSSARY.md). Keyboard shortcuts are in
[KEYBOARD.md](KEYBOARD.md), and typography is in [TYPOGRAPHY.md](TYPOGRAPHY.md).

## Equation preferences

Equation preferences hold eleven styles, seven sizes and the spacing rules.
Each dialog has **Use for new equations** (ticked: this equation and new ones;
unticked: this equation only), **Factory settings** and **Apply**. They are
saved to and loaded from `.eqp` files.

### Define Spacing

Define Spacing lists sixty-one values in eleven groups:

- **Lines and matrices**: Line spacing, Matrix row spacing, Matrix column
  spacing, Limit line spacing.
- **Integral limits, display** and **Integral limits, inline**: Upper limit gap
  from the hook, Upper limit height, Lower limit gap under the sign, Lower
  limit sideways position, Space before the integrand.
- **Sums, products and set operators**: Limit gap above the sign, Limit gap
  below the sign, Gap to a limit beside the sign, Space before the operand,
  Minimum limit height above, Minimum limit depth below.
- **Scripts and limits**: Superscript height, Subscript depth,
  Sub/superscript gap, Limit height, Limit depth, Gap between a script and its
  base, Minimum superscript height, Minimum subscript depth, Gap between a
  subscript and a superscript, Gap before a left script.
- **Fractions**: Numerator height, Denominator depth, Fraction bar overhang,
  Fraction bar thickness, Sub-fraction bar thickness, Fraction gap, Fraction
  bar gap, Piece fraction gap, Fraction side padding.
- **Radicals and root indexes**: Radical gap above, Radical gap at the side,
  Radical width, Radical stroke thickness, Root index gap, Root index height.
- **Fences**: Fence overhang, Horizontal fence gap, Fence gap, Fence padding,
  Fence gap around a matrix.
- **Labels and accents**: Accent gap, Prime height, Label gap, Arrow label gap.
- **Spacing around symbols**: Operator spacing, Non-operator spacing,
  Character spacing adjustment, Minimum gap.
- **Lines and boxes**: Box stroke thickness, Strike-through thickness, Matrix
  line thickness.

Each value has a plain name, a unit and a short explanation. Percentage values
scale the normal spacing; placement distances are in em. Every value changes
the drawing in the editor and in exported SVG, PNG, EMF and WMF pictures, and
values loaded from a `.eqp` file take effect.

### Define Sizes

Define Sizes sets the seven sizes: Full (12 pt), Subscript/Superscript
(58 %), Sub-Subscript/Superscript (42 %), Symbol (150 %), Sub-Symbol (100 %),
User 1 (75 %), User 2 (150 %), plus the Smaller / Larger step (1 pt). Scripts
and limits follow the script sizes, root indexes and labels the script-script
size, big operators the Symbol size, and the Full size sets the physical
picture size.

### Define Styles

Define Styles has two views: **Simple** (Primary font and Greek and math fonts)
and **Advanced** (each of the eleven styles has its own font and **Bold** and
**Italic** boxes). Fonts are chosen from the fonts installed on the computer.
The keyboard language for the Text style and the maths styles can be linked in
the dialog.

### Fence Alignment

Fence Alignment offers **Fence centred on the axis**, **Fence covers the
contents**, **Fence and contents centred on the axis**, **Top of the fence at
the line** and **Bottom of the fence on the baseline**. Default for new
templates can be set for pointed fences (angle brackets and braces) and other
fences separately. **Ctrl+Shift+A** cycles the fence at the cursor.

### Cut and Copy Preferences

Cut and Copy Preferences offers three modes: **Equation object**,
**Translation** (MathML or TeX from the translator list, with **Include
translator name** and **Include the equation data so it pastes back as an
editable equation**), and **Translation for an application or website**.
Formularly's own copy choices stay: **Plain-text format**, **Copy Formularly's
editable equation object for Word and PowerPoint** and **Copy a picture of the
equation for other applications**.

## Preferences menu dialogs

- **Web and GIF Preferences** keeps Formularly's settings: **PNG resolution (×
  device pixels)**, **Transparent PNG background**, **Embed the STIX font in
  SVG files** and **HTML fragment for saved pictures**.
- **Functions Recognized** edits the **Recognised functions** list: the names
  set upright while typing. **Factory list** restores the default names, and
  **Also recognise these names in the current equation** applies the list to
  the equation at hand.
- **Workspace Preferences** holds Formularly's own settings: **Theme** (Light,
  Dark), **Math font** (STIX Two Math, Latin Modern Math), **Equation size
  (px)**, **Keep automatic equation history**, **Live preview in the output
  inspector**, **Restore the last draft when Formularly opens**, **High
  contrast** and **Reduce motion**. **User interface language** is a static
  note: Formularly ships one complete interface, English (United States) —
  English, and does not offer a language selector.
- **Object Editing Preferences** holds Formularly's object settings: **Open
  equations in** (Panel beside the document, Separate window), **New equation
  display** (Display, Inline), **Default font size (pt)**, **Default colour**,
  **Confirm before converting to a Word equation**, **Show revision details of
  an equation object** and **Save a draft while editing**.
- **Customize Keyboard** opens the shortcut editor, which lists the
  application commands, lets you assign new keys and reset them.

The workspace appearance settings (toolbar size, caret thickness,
empty-slot thickness, ruler units, editor colours, status-bar codes and
keyboard TeX entry), the Web and GIF dpi, background, smooth-edges and
paste-variable settings, the extra Save As file types and automatic numbering,
the Edit Color Menu ordering controls, and the full Customize Keyboard coverage
of symbols, templates and one-shot modifiers are not in this revision; see
[LIMITATIONS.md](LIMITATIONS.md).

## Insert Symbol

**Edit → Insert Symbol…** opens the symbol browser. It shows the selected
symbol's **Unicode** code, font position, block and description. You can view
symbols by **Font**, **Style** or **Description**, search for a name, LaTeX or
code, assign or remove a shortcut in the dialog (**Current keys**, **Assign**,
**Remove**), and press **Insert** as often as you like: the dialog stays open
until **Close**. Assigned shortcuts are remembered across sessions.

## Zoom

**View → Zoom** offers **Zoom In**, **Zoom Out**, **Reset to 100%**, **100%**
(Ctrl+1), **150%**, **200%** (Ctrl+2), **300%**, **400%** (Ctrl+4), **800%**
(Ctrl+8) and **Other…**. Other… accepts a **Zoom percentage** from 25 % to 800 %
and shows a message for an empty, non-numeric or out-of-range value. Zoom
changes the editing view only, never the equation's stored size.

## Plugin notice

The bundled Physics Pack loads without a notice. The "Plugin loaded" message
appears once when you load a plugin yourself from the Plugins dialog or
through a plugin URL.

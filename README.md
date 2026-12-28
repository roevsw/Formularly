<img src="app/assets/icons/icon-192.png" width="96" alt="Formularly logo">

# Formularly

**A free, open-source WYSIWYG mathematical and chemical equation editor for Microsoft Word and PowerPoint, with live LaTeX and an MCP server.**

Formularly is an MIT-licensed, cross-platform equation editor built to exceed the classic desktop equation editors in every measurable way: a custom TeX-inspired layout engine, full Unicode math & chemistry notation, Formularly's own equation objects in Word and PowerPoint, live LaTeX, symbolic solving with steps, graphing, handwriting recognition, accessibility, an MCP server, and a plugin system.

> **Version 0.4.1.0** brings full equation preferences to Formularly and closes the open points of the 0.4.0.1 check. Format → Define Spacing now holds all sixty-one spacing and placement values and every one changes the drawing in the editor and in exported pictures; Size → Define drives scripts, limits, labels, big operators and symbols with seven sizes; Style → Define offers Simple and Advanced views with the installed fonts and Bold/Italic boxes; Format → Fence Alignment offers three placements, two new-fence defaults and Ctrl+Shift+A; Preferences → Cut and Copy Preferences chooses what Copy puts on the clipboard. Ctrl+click selects any part to nudge it one screen pixel per press and Ctrl+clicking another toolbar template replaces a selected template while keeping its contents. Edit → Insert Symbol is rebuilt with codes, views and shortcut keys, View → Zoom reaches 800 %, stacked lines keep their full height, the local API checks that every request comes from Formularly's own page, and `scripts/build_data.py` reproduces the published data byte for byte. The application-preference additions not yet present and the points that remain open are listed in [docs/LIMITATIONS.md](docs/LIMITATIONS.md); installation on each system is in [docs/INSTALL.md](docs/INSTALL.md). Checked on Windows 11 with the real installer and Microsoft 365 Word and PowerPoint: double-click editing, repeated Update and copy and paste work in both; an inline equation keeps its full sizes after Update, and Tab goes from an integral's body to its lower limit, its upper limit and then out of the template.

## See it work

Every recording below is the real program, recorded on Windows 11.

**Edit an equation in Word — and update it as often as you like.** Double-click a Formularly equation in Word, change it in Formularly's own window and press Update: Word shows the new equation at once. Keep editing and press Update again; the window stays open until you close it.

![Editing a Formularly equation from Word and updating it twice](docs/media/word.webp)

**The same in PowerPoint.** The equation keeps the size you gave it on the slide.

![Editing a Formularly equation from PowerPoint and updating it twice](docs/media/powerpoint.webp)

**The toolbar.** Every template button opens a picture menu of its choices — fences, sums, integrals with every placement of limits, fractions, roots, matrices and more — and inserts nothing until you pick one. Limits and scripts are filled in place, at classic book sizes.

![The template menus and an integral with limits](docs/media/toolbar.webp)

**One app, several workspaces.** The equation editor, the scientific calculator (exact results, complex numbers, symbolic maths), the chemistry calculator and Solve & Steps share one window and one maths engine.

![Switching between editor, calculator, chemistry and Solve & Steps](docs/media/modes.webp)

**Light, dark and high contrast.** The theme and high contrast switch apply to the whole window; high contrast works with both themes.

![Light, dark and both high-contrast looks](docs/media/themes.webp)

**Detachable, resizable windows.** Any tool — editor, calculator, chemistry, Solve & Steps, graph, handwriting, library, periodic table, history — opens in its own window. Each window resizes freely and has its own Theme and High contrast buttons, so the calculator can be dark while the main window stays light.

![Detaching the calculator, resizing it and giving it its own theme](docs/media/windows.webp)

**Chemistry.** Type a reaction and Formularly balances it, checks atoms and charge, names the products and typesets the result for the editor.

![Balancing iron and oxygen to iron(III) oxide](docs/media/chemistry.webp)

**Periodic table.** All 118 elements with search, category filters and a detail panel; names fit their cells, and a chosen element is let go by a filter that leaves it out, by Escape or by a click on empty space.

![Searching and filtering the periodic table](docs/media/periodic.webp)

**Book-quality typesetting.** Formularly's own layout engine and the STIX Two Math font.

![Typeset equations from physics, analysis and chemistry](docs/media/equations.webp)

**Works with AI assistants and other MCP clients.** Formularly includes an MCP server with 43 tools — solving, simplifying, calculus with steps, LaTeX and MathML conversion, chemical balancing, unit conversion, graphing and rendering — that run offline on your computer. Point any MCP client at `formularly mcp --stdio`; see [MCP server](#mcp-server) below.

## Runs on

| System | Status in 0.4.1.0 |
|---|---|
| Windows 10/11 (x64) | Installed from the MSI and checked by hand on Windows 11, including Microsoft 365 Word and PowerPoint: double-click editing and repeated Update in both, copy and paste of equations into Word, detachable windows. |
| Linux (x86_64) | Built and tested on Linux by the automated suites for 0.4.1.0; the app window uses WebKitGTK. Word and PowerPoint for the web use the Office add-ins. |
| macOS 12+ (Apple Silicon M-series and Intel) | The app bundle and the Office for Mac hooks are built and covered by automated checks, but have not yet been run on a real Mac. |

## Coming next

- **Phone and tablet apps.**
- **A fully stand-alone app** that does not rely on a browser engine (today's window uses the system's web view: WebView2, WKWebView or WebKitGTK).
- **Full add-in integration with Word and PowerPoint**, so Formularly works from inside both programs.

## Highlights

- **Native application, one maths engine:** the `formularly` binary (Rust) serves the web app and add-ins, writes and reads Word, PowerPoint and OpenDocument files, draws equation pictures, runs the MCP server and embeds the JavaScript engine (`app/js/core`) through QuickJS for parsing, layout, rendering, calculator maths, symbolic work and chemistry.
- **Formularly's own equations in Word & PowerPoint:** every equation is a Formularly object — an embedded `Formularly.Equation` OLE compound file and a Formularly-drawn picture (outline SVG and a deterministic high-DPI PNG, with EMF/WMF vector output for Office) carrying the lossless JSON AST, metadata and revision. Word and PowerPoint draw the sharp picture and never open their own equation editor; double-clicking or choosing Open activates Formularly (panel beside the document or separate window, a persisted setting) through the registered OLE class / `formularly://` handler and the local opening service. Inline equations carry `w:position` baseline alignment, scale with the surrounding text and keep the sizes of a display equation, so they keep their size after Update; display equations are centred in numbered paragraphs with `SEQ`/`REF` bookmarks. Legacy 0.1/0.2 OMML documents convert automatically on open, an optional **Convert to Word equation** command emits clean OMML, and batch renumber/format/convert/reconcile services keep numbering and cross-references working. Characters typed or selected in the editor (or any equation card) can be copied and pasted into Word or PowerPoint as a live Formularly object with its vector picture and data; other programs receive the vector picture (EMF/WMF), and LaTeX travels with it as Formularly's own clipboard format. Preferences → Cut and Copy Preferences switches Copy to MathML or TeX text for a chosen translator. After an edit, Update writes the new data and picture into the container's storage and sends the standard `IDataObject`/`IViewObject`/`IOleObject` notifications so the document shows the change at once.
- **Equation preferences:** Format → Define Spacing holds thirty spacing values plus thirty-one placement values (integral limits, sum and product limits, scripts, root indexes, labels, fractions, fences), each shown with a picture of what it measures; Size → Define sets seven sizes (scripts 58 %, scripts of scripts 42 %); Style → Define, Format → Fence Alignment and Preferences → Cut and Copy Preferences complete the set. Every value changes the editor and the pictures Formularly draws (SVG, PNG, EMF, WMF), and is saved in `.eqp` preference files. Ctrl+click selects any part — a limit, a script, a fraction part, an accent, a matrix cell — and Ctrl+arrow nudges it one screen pixel per press; Format → Reset Nudge puts it back.
- **Complete math notation:** 141 template/embellishment entries across 12 palettes, 3,357 searchable Unicode symbols covering 15 Unicode maths blocks, all 8+ mathematical roles/font styles, flexible limits on any symbol, extensible arrows/braces/fences, matrices with partition lines, aligned equations, cases, boxes and strikes.
- **Full chemistry:** formulas with nested groups, subscripts, charges, isotopes, hydrate dots and state symbols; reactions with arrows and conditions; exact atom + charge balancing (including redox); product prediction with explicit "cannot predict" results; orbital diagrams, Lewis dots, electron configurations and SMILES structural drawings.
- **Scientific maths calculator:** a dedicated Calculator workspace with a natural-display entry that reuses the editor's layout engine (fractions, roots, powers, integrals, matrices), exact BigInt rationals (`0.1 + 0.2 = 0.3`, `1/3 + 1/6 = 1/2`), complex numbers, number bases and bitwise operations, statistics and distributions, matrices and vectors, calculus, equation solving with steps, limits, series and partial fractions, units and CODATA physical constants, user variables/functions, `Ans` memory, history tape, and angle/precision/format modes — all working offline in the browser and in the native application.
- **Chemistry calculator:** reaction balancing and product prediction (combustion, synthesis, decomposition, single and double replacement with activity/solubility rules, neutralisation, common redox and coordination chemistry, explicit "cannot predict" and "no reaction"), **Balance equation** that predicts products for reactant-only input, net ionic equations that keep solids, gases and water molecular (including heated carbonates), balanced electrochemistry cell reactions, oxidation states and redox analysis, molar mass and percent composition, empirical/molecular formulas, stoichiometry and limiting reagents, solutions and dilutions, gas laws, acids/bases/buffers, single-reaction ICE and coupled multi-equilibrium solving, thermochemistry, electrochemistry, kinetics, nomenclature, VSEPR geometry, an interactive periodic table, and a nine-section chemistry workspace with typeset results.
- **Editor ↔ calculator integration:** a Calculate button and shortcut send the current equation or selection to the calculator; Insert into editor returns expressions, results and "expression = result" as real equation AST (fractions stay fractions); copy/paste and drag-and-drop work in both directions; chemistry reactions round-trip as `\\ce{…}`; Word and PowerPoint task panes add "Calculate selected equation".
- **WYSIWYG + LaTeX + MathML + OMML:** bidirectional live LaTeX, MathML 3 and OMML translators, 43 export formats/translators (LaTeX, AMS-LaTeX, MathML variants, OMML, PPTX math, SVG, HTML, Gmail/Google Docs, Moodle, WebAssign, Texvc, RTF, etc.), plus JSON `.eqe`.
- **MCP server:** JSON-RPC 2.0 over stdio and HTTP with **43 tools**: the 26 maths, conversion, document and rendering tools (solve, simplify, expand, factor, differentiate, integrate with steps, limit, series, check, suggest next step, LaTeX↔AST/MathML/OpenMath, natural language, handwriting/OCR, chemical balancing, graphing, unit conversion, matrix operations, rendering, symbol search, validation, normalisation) plus the 17 calculator/chemistry tools (`calculate`, `base_convert`, `physical_constants`, `molar_mass`, `percent_composition`, `empirical_formula`, `predict_products`, `stoichiometry`, `ph`, `gas_law`, `oxidation_states`, `solution`, `net_ionic_equation`, `electrochemistry`, `element_info`, `thermochemistry`, `equilibrium`).
- **Innovation:** live LaTeX preview, handwriting canvas (offline recognizer), voice input, searchable equation library (813 equations), automatic history, symbol search, equation graphing (explicit/implicit/parametric/polar), custom template builder, plugins, collaboration rooms, screen-reader descriptions, dark/high-contrast/reduced-motion modes, PWA + native desktop window.
- **Performance:** median layout+SVG render in Node tests is well under 16 ms (typically 0.3–3 ms for common equations); the embedded QuickJS context runs the same layout and renderer in-process.
- **Equation services:** local revision library with ETags/leases/search (`/api/library`), clipboard/drag interchange (CF_HTML, RTF, SVG/PNG metadata, custom MIME), document-level renumber/format/convert/fallback services, streaming OOXML patcher, defensive intake limits, a local service that answers only Formularly's own page and local tools that identify themselves (a web page from another site cannot use it), semantic diff/3-way merge, MathML/accessibility descriptions, UnicodeMath/LaTeX codecs and a user-supplied TDL translator interpreter.
- **Editor workspace:** CRDT collaboration with presence and room permissions, permission-sandboxed URL plugins, classroom presentation mode, remappable shortcuts, range formatting and automatic line breaking, typeset calculator history, 2D caret positions in the editor and natural-display entry, unit/dimension checking, an improved phrase parser and an accessibility audit across themes, panels and dialogs.

## Install and start

Choose the package for your system, or build from source. The detailed walkthrough — per-user install folders, certificates, the Word/PowerPoint add-ins and uninstall steps — is in [docs/INSTALL.md](docs/INSTALL.md).

| System | Install | Start |
|---|---|---|
| Windows 10/11 | Run the standard MSI `Formularly-<version>-win-x64.msi` (machine-wide under `%ProgramFiles%\Formularly`, OLE class under `HKLM\Software\Classes`, Installed apps entry), or from a checkout run `scripts\windows\install.cmd` for a per-user install or `scripts\windows\install-machine.cmd` for a machine-wide script install | `formularly.exe` from the Start-menu or desktop shortcut (or the install folder) |
| macOS 12+ (Apple Silicon and Intel) | Unzip the macOS archive and double-click `Formularly.command`, or build the `.app` with `packaging/macos/build_app.sh` | `Formularly.command` or the app bundle |
| Linux x86_64 | `packaging/linux/install.sh` (per-user), or install the `.deb`, or run the AppImage | `formularly serve --open` or the desktop entry |
| From source | `cargo build --release` (Node 20+ only to rebuild the embedded JavaScript bundle) | `target/release/formularly serve --open` |

The binary is `formularly` (`formularly.exe` on Windows). With no arguments it starts the local server and opens the editor; every subcommand is also available on its own:

```bash
# Run the web app and API on http://127.0.0.1:8000
formularly serve

# HTTPS for the Office add-ins, with MCP over HTTP on a second port
formularly serve --https --port 8443 --mcp-port 8765

# MCP server on stdio (newline or Content-Length framed JSON-RPC)
formularly mcp --stdio

# Export an editable Word document with a Formularly equation (own equation by default)
formularly export --format docx --title "Quadratic formula" \
  --latex 'x = \frac{-b \pm \sqrt{b^2-4ac}}{2a}' --out quadratic.docx

# Export PowerPoint, ODF, SVG, PNG or LaTeX from LaTeX or an existing equation document
formularly export --format pptx --input equations.tex --out slides.pptx
formularly export --format odt  --latex 'E = mc^2' --out mass-energy.odt
formularly export --format png  --latex '\int_0^1 x^2\,dx = \frac{1}{3}' --out integral.png
formularly export --format latex --input quadratic.docx --out quadratic.tex

# Convert legacy Word equations to Formularly equations and back
formularly convert to-own legacy.docx
formularly convert to-word legacy.docx

# Inspect and validate documents
formularly inspect quadratic.docx
formularly validate quadratic.docx

# Self-test, Office add-ins, sample documents and opening from a link
formularly selftest
formularly office doctor
formularly office cert ensure
formularly examples --out examples/
formularly open quadratic-formula.eqe
```

`formularly --version` prints `Formularly 0.4.1.0`. The full subcommand list is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#command-line); `formularly --help` and `formularly <command> --help` print the options for the build you have.

### Build from source

```bash
# 1. Refresh the embedded JavaScript engine bundle (Node 20+; not needed at runtime).
node scripts/build_js_bundle.mjs

# 2. Build the native workspace. This produces target/release/formularly.
cargo build --release

# 3. Run the checks.
cargo test --workspace
node scripts/build_js_bundle.mjs --check
node --test tests/js/*.test.mjs
node tests/acceptance/bin/run-acceptance.mjs --adapter tests/acceptance/js/formularly-adapter.mjs
```

The rendered bundle is checked in at `native/crates/formularly-js/src/engine_bundle.js`, so a plain `cargo build` works without Node; `node scripts/build_js_bundle.mjs --check` fails if the bundle is older than the JavaScript sources. Rust and Node are the only build tools; the embedded engine uses QuickJS through `rquickjs` and the picture pipeline uses `resvg`/`tiny-skia`.

## A tour of the app

| Area | What it does |
|---|---|
| **Template palette** (left) | 12 categories of templates with live mini previews; plus a custom "My templates" category and plugin packs. Hidden at start to give the editor room; View → Template Palettes (Ctrl+Alt+T) shows it, and the toolbar menus offer every template. |
| **Toolbar** (top of the editor) | The template row opens a picture menu on every button — integrals for every sign with no limits, lower limit only, limits beside the sign or above/below; scripts after and before the base; fences; fractions and roots; sums; over/under bars and arrows; products and set operators; matrices and vectors — and inserts nothing until a choice is picked. The symbol row opens grouped symbol menus (relations, spaces, embellishments, operators, arrows, logic, sets, miscellaneous, Greek); the small-symbol bar inserts in one click; the tabbed bar offers Algebra, Derivs, Statistics, Matrices, Sets, Trig, Geometry and two user tabs you fill with your own expressions. |
| **Menu bar** | File (New, Open, Close, Save, Save As with a real dialog, Print, Exit), Edit (Undo/Redo, Cut/Copy/Paste, Clear, Insert Symbol, Math Input Panel, Select All), View (Zoom, Show All, Show Nesting, the palette/bar/toolbar/ruler toggles, View in Wolfram Alpha, open documents), Format (the alignment commands, Color, Line Spacing, Matrix, Fence Alignment, Inline Equation, Reset Nudge, Define Spacing), Style, Size (Full to User 2, Other, Smaller, Larger, Reset, Define), Preferences (Cut and Copy, Web and GIF, Functions Recognized, Workspace, Customize Keyboard, Object Editing, Equation Preferences) and Help — with shortcuts, in the main window and in the equation editor's focus window. |
| **Several lines** | Enter starts a new line with its own box below the current one; lines align left, centre, right, at `=`, at `.`, and top/centre/bottom; arrow keys and the mouse move between lines; lines save, open, export and go into Word and PowerPoint as one equation. |
| **Focus windows** | Any tool detaches into its own resizable window showing only that tool, with its own Theme and High contrast buttons that affect that window only; the full app stays. |
| **Symbol palette** (left) | Hidden at start like the template palette; View → Symbol Palettes (Ctrl+Alt+K) shows it. Search 3,357 symbols by name, LaTeX command, Unicode codepoint or tag; filter by Greek, operators, arrows, sets, calculus, geometry, chemistry, letterlike, music, spaces. |
| **WYSIWYG canvas** | Click any atom/slot to place the caret; type directly; `^`/`_` create scripts on the previous atom; `Enter` starts another line; `Tab` moves between slots (an integral or sum: body, lower limit, upper limit, then out; a root: radicand, then index); selecting a template and Ctrl+clicking another toolbar template replaces it and keeps what was typed; templates insert empty editing slots; placeholders guide navigation. Text arriving from the system's text-insertion events (voice typing, emoji panel, on-screen keyboards) lands at the caret like typed keys. |
| **Live LaTeX** | Two-way sync with the visual equation; parse warnings are shown inline; examples dialog. |
| **Calculator** | Natural-display entry, grouped keypad, exact/decimal results, DEG/RAD/GRAD, complex mode, precision and number format, history tape, variables/Ans, offline symbolic CAS (`simplify(...)`, `expand(...)`, `factor(...)`, `partfrac(...)`/`apart(...)` for partial fractions, `limit(...)`, `series(...)`), unit conversion (`5 km to m`, `5 km in m`, `convert(5 km, m)`), periodic table, and insert-into-editor in one click. |
| **Periodic table** | Dedicated workspace tab with all 118 elements, 18-column layout, search and category filters, property detail panel, keyboard navigation and click-to-insert into the calculator or editor. |
| **Chemistry** | Nine-section chemistry workspace: reaction prediction and balancing, net ionic equations, molar mass and composition, stoichiometry, solutions, acids/bases/buffers, gas laws, oxidation states, electrochemistry and structure tools (formula, orbital, Lewis, SMILES), with typeset results and editor round-trip. |
| **Solve & Steps** | Offline symbolic tools in the embedded engine: solve (single/system), simplify, expand, factor, differentiate, integrate, limit, series, check, suggest next step, matrix operations, unit conversion. Answers and every step render as typeset maths; parse errors report the real reason. |
| **Presentation** | Full-screen walkthrough of the last solve: reveal the problem, each step and the answer one at a time, auto-play, per-step notes saved in the browser, keyboard control, full-screen mode and a clean projected layout. |
| **Graph** | Explicit, implicit, polar and parametric plotting to SVG with roots/extrema/asymptote/intersection/integral metadata. |
| **Handwriting** | Draw with mouse/touch/stylus; offline recognizer; insert result. Optional external providers through MCP. |
| **Voice input** | Voice dialog in every browser: Web Speech API dictation in Chromium/Safari; typed spoken-phrase parsing everywhere (works offline); recorded or chosen audio transcribed through the local service when a provider or local speech engine is configured. |
| **Library** | Searchable 813-equation database across algebra, calculus, linear algebra, geometry/trig, physics, probability/statistics, ODEs, discrete math and chemistry. |
| **History** | Auto-saved searchable equation history with reuse/delete. |
| **Inspector** (right) | 43-format preview/copy/download, accessibility description & read-aloud, high contrast/reduced motion, quick exports (MathML, OMML, PNG, DOCX, PPTX, print/PDF). |
| **Modals** | Export, Preferences (theme, size, font, EQP presets/import/export, keyboard shortcuts), Plugins, Share/collaboration, Help, Office setup guide and shortcuts. |
| **Preferences and tools** | Define Spacing, Define Sizes, Define Styles, Fence Alignment and Cut and Copy Preferences work in the editor and in pictures; Insert Symbol shows each symbol's Unicode code, font position and description and assigns shortcut keys; Zoom to 400% and 800% (the editor scrolls instead of wrapping); the existing Web and GIF, Functions Recognized, Workspace, Object Editing and Customize Keyboard dialogs keep Formularly's settings. See [Preferences and tools](docs/PREFERENCES.md) and the [settings glossary](docs/SETTINGS-GLOSSARY.md). |

More screenshots: [the 0.4.0.0 screenshots folder](docs/screenshots/0.4.0.0/README.md) (every toolbar menu, every menu-bar menu, several lines with each alignment, each focus window in light, dark, high contrast and resized), [light theme](docs/screenshots/editor-light.png), [dark theme](docs/screenshots/editor-dark.png), [calculator (light)](docs/screenshots/calculator-light.png), [calculator (dark)](docs/screenshots/calculator-dark.png), [chemistry workspace](docs/screenshots/chemistry.png), [chemistry calculator](docs/screenshots/chemistry-calculator.png), [periodic table](docs/screenshots/periodic-table.png), [solve](docs/screenshots/solve.png), [graph](docs/screenshots/graph.png), [export](docs/screenshots/export.png).

## Word & PowerPoint integration

### How own equations are stored

```
.docx / .pptx package
├── word/document.xml  or  ppt/slides/slideN.xml
│   ├── w:object with v:shape + v:imagedata        ← embedded Formularly object (EMF/WMF vector picture)
│   │   └── o:OLEObject ProgID="Formularly.Equation" r:id=…
│   └── w:rPr/w:position (inline baseline, half-points)
├── word/embeddings/eqe_<id>.bin                   ← OLE compound file (CFB v3/v4)
│   └── "Formularly Equation" stream: JSON AST + metadata + revision + hashes
├── word/media/eqe_<id>.svg | .png                 ← Formularly-drawn picture (payload embedded)
├── customXml/item1.xml + itemProps1.xml           ← canonical equation record (0.2 stores read too)
└── ppt/ shapes + tags + media                     ← picture shape/group with FEQ_ID/FEQ_REV tags
```

* Formularly draws every own equation from its own layout engine as outline SVG plus a deterministic high-DPI PNG and EMF/WMF vectors; the picture alone recovers the equation (SVG `<metadata>`, PNG `iTXt`/`tEXt` chunks, EMF/WMF comment record with baseline and payload), so copy/paste between documents and applications keeps it a Formularly equation.
* The embedded object uses ProgID `Formularly.Equation` and CLSID `{14209B92-0A1B-571E-AF61-84383679BB38}`; Word/PowerPoint's own equation editors are never involved and no OMML is written for own objects.
* Inline objects are lowered by the exact descent (`w:position = -round(depth_pt × 2)` half-points) and scale with the surrounding text; display equations sit in centred tab-stopped paragraphs, numbered with `SEQ` fields and bookmarked for `REF` cross-references.
* Batch document services in Rust (`formularly inspect|validate|convert`, `formularly office …`, and the renumber/format/fallback/reconcile/xref functions of `formularly-ooxml`) scan, renumber, format, convert, regenerate fallbacks, reconcile saves and validate packages.
* Documents written by Formularly 0.1/0.2 (OMML) are converted on open; the optional **Convert to Word equation** command (`formularly convert to-word`) emits clean validated OMML when a native Word equation is explicitly wanted.

### Opening Formularly from a document

| Host | Behaviour |
|---|---|
| Word / PowerPoint desktop (Windows) | The registered `Formularly.Equation` class (`LocalServer32` `formularly.exe /Embedding`, `&Open` verb) and `formularly://` / `.eqe` handlers route double-click or Open to the running Formularly instance, which loads the equation by signed one-time token in the panel or a separate window according to the saved setting. Running `formularly open <file>` or following a `formularly://` link does the same by hand. |
| Word / PowerPoint for Mac (Apple Silicon and Intel) | Office for Mac does not host third-party OLE servers. The generated Word template and PowerPoint add-in handle a double-click on a Formularly equation picture through `WindowBeforeDoubleClick` edit sessions against the local `/api/automation/*` and `/api/ole/sessions` endpoints and update the picture and metadata in place; the clipboard writes `org.formularly.equation` with PNG/SVG payload carriers to `NSPasteboard`, and the generated Office hooks include the Paste Equation command. The sources are in `integrations/word-automation/generated/` and `packaging/macos/install-office.sh`; they are covered by syntax, source and endpoint tests but have not been run in Word or PowerPoint for Mac (see [docs/LIMITATIONS.md](docs/LIMITATIONS.md)). |
| Word / PowerPoint for the web | The Office.js add-in calls the local service; the token travels in the URL fragment and is consumed once by the app. On Word for the web Insert and Update use a 300 dpi PNG picture with its payload (`/api/export/png`), alt text and a document custom XML part; on PowerPoint for the web the slide's equation frame carries `FEQ_*` tags and presentation metadata where PowerPointApi 1.7 is available. A browser host cannot start an external program from a double-click, so the add-in pane is the edit entry point. Real web Office sessions are not verified here (see [docs/WORD-POWERPOINT.md](docs/WORD-POWERPOINT.md)). |
| Linux | `formularly://` links and `.eqe` files use the installed `.desktop` handlers; Word/PowerPoint for the web works the same as above. |

Registration artifacts for every platform are written by the installers and by `formularly office` (`formularly office doctor` checks an installation; `packaging/linux/install.sh` and `packaging/macos/build_app.sh` install the desktop entries and bundles). The full pre-flight, per-host checklists and results tables are in [docs/TEST-PLAN-WORD-POWERPOINT.md](docs/TEST-PLAN-WORD-POWERPOINT.md) and [docs/REAL-HOST-TEST-PLAN.md](docs/REAL-HOST-TEST-PLAN.md).

### Office.js add-ins and other hosts

* `office/word-addin/` and `office/powerpoint-addin/` contain the manifests and task panes (insert/update own objects, Calculate card, open-in-Formularly helpers). They are tested against a mock host and in Chromium preview mode; they have **not yet been run inside real Word or PowerPoint** — use the test plan above on a machine with Microsoft 365.
* **Google Docs:** Apps Script add-on in [integrations/google-docs/](integrations/google-docs/) (renders via `/api/export/png`, stores LaTeX in document properties and image tags). **LibreOffice:** UNO extension + `.oxt` in `integrations/libreoffice/`. **VSTO/COM:** C# source in `integrations/vsto/`. Generated **VBA/VSTO/macOS** Word automation sources are in `integrations/word-automation/generated/`.
* **Desktop app:** installable PWA, the native application window (`formularly` launched without a server command opens Formularly's own window through the `formularly-window` host), focus windows that detach a tool into its own resizable native window (`formularly-desktop --focus TOOL`, also reachable from the editor), and the platform installers under `packaging/` and `scripts/windows/`.

## MCP server

The `formularly` binary ships a JSON-RPC 2.0 MCP server over stdio (newline or Content-Length framed) and HTTP (POST `/mcp`, GET `/health`, GET `/tools`). All 43 tools run offline inside the application — the maths and chemistry run in the embedded JavaScript engine and Rust code, with no network access.

Core tools: `solve_equation`, `simplify_expression`, `expand_expression`, `factor_expression`, `differentiate`, `integrate`, `latex_to_equation`, `equation_to_latex`, `natural_language_to_equation`, `equation_to_natural_language`, `handwriting_to_equation`, `check_equation`, `balance_chemical_equation`, `suggest_next_step`, `graph_equation`, `convert_units`, `matrix_operations`, `limit`, `series`, `render_equation`, `search_symbols`, `ocr_equation`, `validate_equation`, `normalize_equation`, `convert_equation_format`, `list_handwriting_providers`.

Calculator & chemistry tools: `calculate`, `base_convert`, `physical_constants`, `molar_mass`, `percent_composition`, `empirical_formula`, `predict_products`, `stoichiometry`, `ph`, `gas_law`, `oxidation_states`, `solution`, `net_ionic_equation`, `electrochemistry`, `element_info`, `thermochemistry`, `equilibrium`.

```bash
formularly mcp --stdio                              # MCP stdio
formularly mcp --http --port 8765                   # MCP over HTTP
formularly mcp --list-tools                         # print the 43 tool schemas
formularly mcp --call solve_equation '{"equation":"x^2-5x+6=0"}'
```

Example MCP client configuration:

```json
{
  "mcpServers": {
    "formularly": {
      "command": "formularly",
      "args": ["mcp", "--stdio"]
    }
  }
}
```

On Windows use the full path to `formularly.exe` or the installed shim `formularly.cmd`. `formularly serve --mcp-port 8765` exposes the same MCP HTTP endpoint alongside the app. See [docs/MCP.md](docs/MCP.md) for tool schemas, examples and response shapes.

## Project layout

```
native/                 Cargo workspace (edition 2021, version 0.4.1)
  crates/formularly-core     shared types, PRODUCT_VERSION 0.4.1.0, MathEngine trait
  crates/formularly-js       QuickJS (rquickjs) host for the bundled app/js/core engine
  crates/formularly-picture  SVG→PNG (resvg/tiny-skia), EMF/WMF vector writers, picture metadata
  crates/formularly-ooxml    OPC/ZIP reader+writer, DOCX/PPTX/ODT, own equations, OMML conversion
  crates/formularly-ole      CFB compound files, Formularly.Equation streams, Windows OLE server
  crates/formularly-server   HTTP API, static files, cache headers, TLS, opening/handoff tokens
  crates/formularly-mcp      MCP JSON-RPC server (stdio + HTTP) and the 43-tool runtime
  crates/formularly-cli      the `formularly` binary (serve, export, convert, mcp, open, office, …)
  crates/formularly-desktop  native window shell (focus windows, single instance, links)
  crates/formularly-window   native window host: WebView2/WKWebView/WebKitGTK window, native dialogs, print, multiple windows
  crates/formularly-window-ipc  window record, control protocol and launch helpers shared by the shell and host
  crates/formularly-uninstall-ca  MSI deferred custom action DLL that removes Formularly's local data on uninstall
app/                    Installable web app (zero-build ES modules) + bundled fonts/data
  js/core/              AST, LaTeX/MathML/OMML, chemistry, layout, renderer, translators,
                        handwriting, voice, natural language, units, graph, preferences,
                        equation objects, pictures, metrics, accessibility, diff/merge,
                        gradient/atomic-weight data, clipboard, TDL, plugins sandbox, collab,
                        calculator engine and CAS (calculator/*, cas/*, solver/*)
  js/ui/                WYSIWYG editor, calculator panel + 128-key keypad, chemistry panel,
                        periodic table/element picker, presentation mode, object panel,
                        shortcut settings, open-incoming hook, toolbar, menu bar
                        and Format/Style/Size/Preferences menus, focus windows, native window bridge
  data/                 symbols, templates, equations, periodic table, atomic weights, fonts
app/assets/fonts/       STIX Two Math (OFL), Latin Modern Math (GUST)
app/assets/icons/       application icons (PWA, desktop, add-ins)
office/                 Word & PowerPoint Office.js add-ins + shared helpers
integrations/           Google Docs, LibreOffice, VSTO, generated Word automation sources
desktop/                Native window notes, PWA manifest and the Node development launcher
packaging/              Linux (.deb/AppImage/desktop), macOS (.app/notarize), Windows installers, icons
scripts/                JS bundle build, CI helpers, packaging and release scripts
data/presets/           12 EQP presets
examples/               Sample .docx, .pptx, .eqe, .tex (Formularly's own equations)
tests/                  JavaScript engine tests, acceptance packs, Rust crate tests, browser E2E
docs/                   Architecture, formats, testing, storage, installation, limitations
equation_editor/        Reference Python implementation kept for development parity checks only;
                        it is not part of the shipped application
```

Formularly never writes into the installation folder; writable files go to the per-user locations listed in [docs/STORAGE.md](docs/STORAGE.md).

## Quality & verification

Measured on Windows 11 for 0.4.1.0 with the macOS fixes of 28 December 2026, with Rust 1.100.1 (MSVC) and Node 26.15.1 (details, and the earlier numbers, in [docs/TESTING.md](docs/TESTING.md)):

* `node --test tests/js/*.test.mjs` — 1,990 tests, 1,987 passed, 0 failed, 3 skipped.
* `python -m unittest discover -s tests -p 'test_*.py'` — 1,452 tests, 1,450 passed, 147 skipped on Windows (two PowerShell checks need scripts allowed, which Windows blocks by default); object suites 1,402 passed, 0 failed, 35 skipped.
* Calculator acceptance — `node scripts/ci/run_acceptance.mjs` passes. Chemistry acceptance — `python tests/chemistry_acceptance/scripts/run_acceptance.py --strict`: conformance 175/175 JavaScript, 165/165 Python selections, 177/177 distinct cases, 0 pending.
* Embedded engine — `node scripts/build_js_bundle.mjs --check` confirms the QuickJS bundle in `native/crates/formularly-js/src/engine_bundle.js` matches `app/js/core`.
* Rust workspace — `cargo test --workspace` runs the 12 crate suites (core, js, picture, ooxml, ole, server, cli, mcp, desktop, window, window-ipc, uninstall-ca): 1,125 passed, 0 failed, 1 ignored.
* Word/PowerPoint fixtures 1,810 checks passed; native server smoke 32 checks; 26 browser end-to-end scripts; Windows package and script tests 163 passed (two checks of `scripts/windows/check-target.sh` fail on Windows, see [docs/TESTING.md](docs/TESTING.md)).
* Real programs: the MSI installed, upgraded with Formularly running and uninstalled; Word and PowerPoint opened from File Explorer for double-click editing and repeated Update; copy and paste of equations into Word; the installed window, its menu bar and the detached windows used by hand.

Formularly 0.4.1.0 was built and run on a Mac (Apple M1 Max, macOS 14.0) on 27 December 2026; the macOS fixes that followed, and the faults still open from that test, are listed in [docs/LIMITATIONS.md](docs/LIMITATIONS.md). Word and PowerPoint for Mac and for the web have not yet been run on real hosts; follow [docs/TEST-PLAN-WORD-POWERPOINT.md](docs/TEST-PLAN-WORD-POWERPOINT.md) for host verification. See [docs/FEATURE-MATRIX.md](docs/FEATURE-MATRIX.md) for feature status, [docs/LIMITATIONS.md](docs/LIMITATIONS.md) for remaining boundaries and [docs/TESTING.md](docs/TESTING.md) for every command and exact result.

## License

MIT — see [LICENSE](LICENSE). Third-party components and font licenses are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

# Calculating the selected equation in Word and PowerPoint

Both Formularly add-ins now include a **Calculate** card in the task pane and a
**Calculate Selected Equation** ribbon button. It reads the equation or reaction at
the cursor, calculates it, typesets the result and steps, and writes the result
back into the document as native Office math.

## Using it

### Word

1. Open the task pane from **Equations → Insert Equation**, **Edit Equation** or
   **Calculate Selected Equation**.
2. Place the cursor in an equation (a Formularly content control or a native Word
   equation) or select a line of maths / a reaction, then choose
   **Calculate selected equation**. The ribbon button opens the pane with
   `?action=calculate` and runs the calculation immediately.
3. Alternatively type an equation, expression or reaction in the box and choose
   **Calculate input** (or press Ctrl+Enter).
4. Pick an action or leave **Auto detect**:
   - equations (`x^2 - 5x + 6 = 0`) → solve
   - expressions (`x^2 + 2x + 1`) → simplify
   - `d/dx (...)` → differentiate, `\int_{a}^{b} ...` → integrate
   - arithmetic with numbers only → evaluated locally with exact rationals
   - reactions with both sides (`CH4 + O2 -> CO2 + H2O`) → balance
   - reactions with reactants only (`CH4 + O2 ->`) → predict products
   - a single formula (`H2O`, `CuSO4·5H2O`) → molar mass
5. Write the result back:
   - **Insert result after selection** — appends a new paragraph after the
     selection as native Word OMML inside a tagged content control, with the JSON
     AST in a `customXmlPart` (`origin="calculator"`).
   - **Replace selection with result** — replaces the selection with the result
     equation using the same persistence model.
   - **Use in equation box** — copies the result LaTeX into the task pane's
     equation box so it can be edited and inserted with **Insert equation**.
   - **Copy LaTeX** / **Copy result** — clipboard actions that also work in
     preview mode.

Keyboard: **Ctrl+Alt+C** calculates the current selection while the pane has
focus; **Ctrl+Enter** in the input box calculates what you typed.

### PowerPoint

PowerPoint's Office.js API has no `Shape.getOoxml` / `insertOoxml`, so the flow
is:

1. Select a text box containing an equation/reaction, or a shape that carries
   Formularly equation metadata (`eqe.id` tag + `customXmlPart`).
2. Choose **Calculate selected equation** (or type in the box).
3. **Insert result as new slide** builds a one-slide deck with
   `/api/export/pptx` (native `a14:m` OMML, picture fallback, JSON metadata) and
   inserts it with `Presentation.insertSlidesFromBase64`.

`Use in equation box`, `Copy LaTeX` and `Copy result` work as in Word.

### Preview mode

Opening `office/word-addin/taskpane.html` or
`office/powerpoint-addin/taskpane.html` in a browser (without an Office host)
shows the same pane with the badge **preview mode**. The Calculate card remains
fully usable for typed input: local arithmetic and chemical balancing work with
no server, symbolic actions use the local service if it is running, and insert
actions explain that a document host is required instead of failing silently.

## Input understanding

The shared classifier recognises:

| Input | Example | Handling |
|---|---|---|
| Plain arithmetic | `2+3×4`, `0.1+0.2`, `1/3 + 1/6`, `10!`, `nCr(10,3)` | exact rational evaluation in the pane (offline) |
| Scientific functions | `sin(30)`, `ln(e^2)`, `sqrt(2)`, `log(8,2)` | local evaluation with the selected angle mode (degrees, radians, gradians) |
| LaTeX / caret maths | `\frac{1}{3}+\frac{1}{6}`, `x^2-5x+6=0` | preview and service requests |
| mhchem wrapper | `\ce{CH4 + O2 -> CO2 + H2O}` | chemistry balancer |
| Plain reaction | `CH4 + O2 -> CO2 + H2O`, `2H2 + O2 = 2H2O` | chemistry balancer |
| Reactants only | `CH4 + O2 ->` | product prediction |
| Single formula | `H2O`, `NaCl`, `CuSO4·5H2O` | molar mass |

Word selection reading order: equation content control at the cursor (restores
the stored AST, including native edits detected by the OMML hash check), then a
native Word equation in the selection OOXML, then plain selected text.
PowerPoint reads shape equation metadata first, then the shape's text.

## Results and steps

- Results are typeset with the editor's LaTeX → layout → SVG pipeline, in the
  same light/dark ink colours as the rest of the task pane
  (`#111827` light, `#f1f5f9` dark).
- Exact rational results show the exact form (`1/2`) and the decimal
  (`= 0.5`) together. `0.1 + 0.2` shows `3/10` and `0.3`; the floating point
  artefact `0.30000000000000004` never appears.
- Solver steps returned by the service (`rule`, `detail`, `latex`) are rendered
  as typeset mathematics; raw LaTeX such as `\Delta = 1` or `\frac{...}` is not
  shown as text. SymPy-style plain step sources (`x*cos(x) + sin(x)`) are
  converted to proper LaTeX before typesetting. A step that cannot be typeset
  shows an explicit warning instead of blank output.
- A **Verified** badge appears when the service or balancer reports a verified
  result; a **Not verified** badge appears when it reports a failed check.

## Errors and offline behaviour

Every failure has a specific title and the real reason:

| Code | Title | When |
|---|---|---|
| `server_unavailable` | Formularly service unavailable | `/api/tools/call` cannot be reached; the message includes `formularly serve --https --port 8443` |
| `timeout` | Service timed out | the service did not answer within the timeout |
| `parse_error` | Could not parse the input | the service or local parser rejected the expression; the parser message is shown |
| `chemistry_error` | Could not balance the reaction | both the local balancer and the service rejected the reaction; both messages are shown |
| `balance_unverified` | Balance check failed | the balancer produced coefficients that failed the atom/charge check |
| `not_chemistry` | Not a chemical reaction | balance/predict chosen for maths input |
| `unknown_tool` | Not available in this service build | `predict_products` or `molar_mass` is not exposed by the running service |
| `unsupported` | Cannot calculate this locally | local evaluation met a symbolic variable |
| `http_error` / `bad_response` / `no_result` | service request / response errors | non-2xx response, non-JSON body, or an empty `ok: true` payload |
| `selection_error` | Could not read the selection | the host refused the selection read; the host message is shown |
| `insert_error` | Could not insert the result | the host write failed |

The generic text "Could not reach the compute service" is not used anywhere in
this flow.

Offline behaviour:

- **No server:** arithmetic, scientific functions, unit-free exact rationals and
  chemical equation balancing still work in both task panes and in preview mode.
- **Service running:** solve, simplify, differentiate, integrate, balance
  (fallback), product prediction (`predict_products`), and molar mass
  (`molar_mass`) use the existing `/api/tools/call` endpoint and tool names.
- **PowerPoint slide insertion** always needs the local service because the
  slide package is built by `/api/export/pptx`; if it is unavailable the pane
  says so and leaves the result ready to copy.

## Setup

No new packages, permissions, or Office.js API sets are required.

```bash
formularly serve --https --host 127.0.0.1 --port 8443 --mcp-port 8765
```

1. Sideload `office/word-addin/manifest.xml` in Word (**Insert → Get Add-ins →
   My Add-ins → Upload My Add-in**) and `office/powerpoint-addin/manifest.xml`
   in PowerPoint.
2. The **Equations** ribbon tab now has three buttons: **Insert Equation**,
   **Edit Equation** and **Calculate Selected Equation**. The first two open
   `taskpane.html`; the third opens `taskpane.html?action=calculate`, which runs
   the selection flow once the pane is ready.
3. Preview mode: open
   `https://localhost:8443/office/word-addin/taskpane.html` (or the PowerPoint
   page) directly in a browser.

## Files

| File | Role |
|---|---|
| `office/shared/selection-calc.js` | input classification, exact local evaluator, local chemistry balancing, `/api/tools/call` client with error normalisation, action resolution and result normalisation |
| `office/shared/selection-office.js` | Word selection read + OMML/content-control/metadata insert; PowerPoint selection read + slide insert |
| `office/shared/calc-panel.js` | shared Calculate card controller, typeset rendering of results and steps, preview mode handling, copy and insert actions |
| `office/word-addin/taskpane.html`, `taskpane.js`, `manifest.xml` | Word Calculate card, wiring and ribbon button |
| `office/powerpoint-addin/taskpane.html`, `taskpane.js`, `manifest.xml` | PowerPoint Calculate card, wiring and ribbon button |
| `office/shared/taskpane.css` | Calculate card styles, focus visibility, reduced motion and forced-colors support |
| `tests/js/selection-calc.test.mjs` | classification, exact evaluator, chemistry balance, service client, error contracts |
| `tests/js/selection-office.test.mjs` | Word/PowerPoint read and insert paths against a mock Office.js host |
| `tests/js/calc-panel.test.mjs` | controller behaviour, preview mode, typeset rendering, keyboard shortcuts |
| `tests/js/mock-office.js`, `tests/js/xml-dom.js` | test doubles for the Office host and XML parsing |
| `tests/e2e/office_taskpane_preview.py` | Chromium run of both task pane pages in preview mode against the real solver service |

## Verification

- `node --test tests/js/*.test.mjs` — 74 tests pass (25 existing editor-core
  tests plus 49 tests for the calculation flow, Office adapters and controller).
- `python3 tests/e2e/office_taskpane_preview.py` — 22 browser checks pass:
  input preview, `1/3 + 1/6` → `1/2` and `0.5`, `0.1 + 0.2` → `0.3`, offline
  methane combustion balance, solving `x^2 - 5x + 6 = 0` with typeset steps,
  missing `predict_products` message, preview-mode insert message, clipboard,
  angle modes, differentiation, ribbon `?action=calculate`, PowerPoint flow,
  dark-mode ink colour and unavailable-service message; no browser errors.
- Manifests parse as XML.

Not verified here: the Office.js calls have not been run inside a real Microsoft
Word or PowerPoint host (none is installed in the test environment). The API
calls follow the same documented methods already used by the add-ins
(`Word.run`, `Range.insertOoxml`, `Range.insertContentControl`,
`ContentControl`, `Document.customXmlParts`, `Presentation.insertSlidesFromBase64`,
`Shape.tags`, `Shape.customXmlParts`) and are covered by mock-host tests that
check the generated Flat OPC OMML, content-control tags, metadata XML and slide
base64 payload.

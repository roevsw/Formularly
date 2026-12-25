# Word and PowerPoint equation fixtures

These files are the sample documents and link cases for the host checks in
[docs/TEST-PLAN-WORD-POWERPOINT.md](../../../docs/TEST-PLAN-WORD-POWERPOINT.md).
Every equation in them is a Formularly equation object: a vector EMF picture
drawn by Formularly, an embedded compound file carrying the lossless JSON
record, and a mirror record in the package's `customXml` store. There is no
Word equation markup (OMML) and no content control around an equation.

## Files

| File | What it is |
| --- | --- |
| `own-equations.docx` | Word document with six own equations: one inline in a sentence, three centred display equations, two numbered display equations with `SEQ` fields, a `REF` cross-reference sentence, chemistry, an integral, a matrix and a labelled arrow |
| `own-equations.pptx` | PowerPoint deck: one title slide and six slides, one equation each (display, numbered `(1)` and `(2)`, chemistry, matrix, labelled arrow), every equation a `p:graphicFrame` OLE object with an EMF picture fallback |
| `quadratic-formula.eqe` | `.eqe` file for `x = \frac{-b \pm \sqrt{b^2 - 4ac}}{2a}` |
| `gaussian-integral.eqe` | `.eqe` file for the Gaussian integral |
| `matrix-determinant.eqe` | `.eqe` file for the 3×3 matrix and its determinant |
| `water-synthesis.eqe` | `.eqe` file for the chemistry equation `\ce{2H2 + O2 ->[ignition] 2H2O}` |
| `arrow-ignition.eqe` | `.eqe` file for `\overset{\text{ignition}}{\longrightarrow}` |
| `spaced name + plus.eqe` | Copy of the quadratic file whose name carries a space and a plus sign (percent-encoding case) |
| `links.json` | Machine-readable `formularly://` link cases: action, mode, expected outcome, error code for refused addresses |
| `links.md` | The same link cases as a table |
| `make-links.mjs` | Prints the link cases with this checkout's absolute paths filled in (`--json`, `--name <case>`) |
| `generate.py` | Deterministic builder for every file above |
| `validate.mjs` | Structural validator (no Python needed); 1780 checks |
| `fixtures.test.mjs` | `node --test` entry point for the validator: 5 tests |

## The Word document

`own-equations.docx` has six equation objects in this order:

| Order | Equation id | Rev | Kind | Layout | Content |
| --- | --- | --- | --- | --- | --- |
| 1 | `eq_S9YAXP4K3B23` | 1 | inline | Run inside the sentence "The roots of a quadratic equation are …", lowered by `w:position w:val="-9"` (baseline 4.33 pt) | Quadratic formula |
| 2 | `eq_NFVEZ9KG1D22` | 1 | display | Own paragraph, `w:jc w:val="center"`, no number | Gaussian integral `\int_{-\infty}^{\infty} e^{-x^2}\,dx = \sqrt{\pi}` |
| 3 | `eq_REJY7PG2YEYB` | 2 | display | Centre tab at 4320 twips, right tab at 8640 twips, `SEQ Equation \* ARABIC` field with cached value `1`, bookmark `meqnum_REJY7PG2YEYB`, number `(1)` | Basel sum `\sum_{n=1}^{\infty}\frac{1}{n^2} = \frac{\pi^2}{6}` |
| 4 | `eq_MPAVWF2SZ3CW` | 3 | display | Same numbered layout, cached value `2`, bookmark `meqnum_MPAVWF2SZ3CW`, number `(2)` | `A = \begin{pmatrix} 1 & 2 & 3 \\ 4 & 5 & 6 \\ 7 & 8 & 9 \end{pmatrix}, \quad \det(A) = 0` |
| 5 | `eq_231E2P3MQE12` | 1 | display | Own centred paragraph | Chemistry `\ce{2H2 + O2 ->[ignition] 2H2O}` (stays a chemistry equation) |
| 6 | `eq_AR0WF4BE1XYZ` | 1 | display | Own centred paragraph | Labelled arrow `\overset{\text{ignition}}{\longrightarrow}` |

Between the two numbered equations there is a sentence with two `REF` fields
(`REF meqnum_REJY7PG2YEYB \h` and `REF meqnum_MPAVWF2SZ3CW \h`, cached `1`
and `2`) that exercises cross-references and renumbering.

Each anchor is a run with `w:object w:dxaOrig w:dyaOrig` (twips from the
payload's `render` record), a VML `v:shape` whose `style` holds the displayed
size and whose `v:imagedata` points at the EMF picture, and an
`o:OLEObject Type="Embed" ProgID="Formularly.Equation"` that points at the
compound file. The inline run is the only one with `w:position`. The document
uses `compatibilityMode` 15, has no `w:sdt` and no `m:oMath`.

## The PowerPoint deck

`own-equations.pptx` has seven slides:

| Slide | Equation id | Rev | Content | Number |
| --- | --- | --- | --- | --- |
| 1 | — | — | Title slide: "Formularly equation samples" | — |
| 2 | `eq_58TZT64EJSJ5` | 2 | Quadratic formula | — |
| 3 | `eq_2G9A4K7MPQ3R` | 1 | Gaussian integral | — |
| 4 | `eq_8B3N5T7WZQ2S` | 2 | Basel sum | `(1)` |
| 5 | `eq_6M4T8W2XZQ9A` | 3 | Matrix determinant | `(2)` |
| 6 | `eq_3C7H9J2KQX4B` | 1 | Chemistry: water synthesis | — |
| 7 | `eq_5A8R3W7NQX2D` | 1 | Labelled arrow | — |

Every equation on slides 2–7 is a `p:graphicFrame` at the horizontal centre
of the slide whose `a:graphicData` holds an `mc:AlternateContent`:

- `mc:Choice Requires="v"` with `<p:oleObj progId="Formularly.Equation"><p:embed/></p:oleObj>`;
- `mc:Fallback` with the same `<p:oleObj>` plus a `<p:pic>` whose `a:blip`
  points at the EMF picture.

The frame name is `Formularly Equation <id>`, its alt text names the equation
and revision, and a tags part (`ppt/tags/tagN.xml`) stores `FEQ_ID`,
`FEQ_REV`, `FEQ_HASH` and `FEQ_KIND`. Slides 4 and 5 also carry a text box
named `feqnum_<core>` whose text is `(1)` and `(2)`. No slide contains
`a14:m` or `m:oMath`, and no equation sits in a content control.

## Package layout (both documents)

| Part | Purpose |
| --- | --- |
| `word/media/eqe_eq_<12>.emf`, `ppt/media/eqe_eq_<12>.emf` | Vector preview drawn by Formularly |
| `word/embeddings/eqe_eq_<12>.bin`, `ppt/embeddings/eqe_eq_<12>.bin` | Compound file: `\x01CompObj` (ProgID `Formularly.Equation`, CLSID `{14209B92-0A1B-571E-AF61-84383679BB38}`), `\x01Ole`, `\x03ObjInfo`, `Formularly Equation` (canonical payload), `Formularly Preview` (the EMF bytes) |
| `customXml/item2.xml` | `feq:equations` store (namespace `urn:formularly:equation:1`, version 1), one `feq:equation` with `<feq:payload>` per equation |
| `customXml/itemProps2.xml`, `customXml/_rels/item2.xml.rels` | Item properties and the `customXmlProps` relationship |

The three carriers of one equation (picture comment, compound file stream,
store payload) hold byte-identical canonical JSON, so a reader can compare
them by content. The payload is:

- `format: "formularly-equation"`, `version: 1`, `id`, `rev`, `kind`
  (`inline` or `display`), `source`, fixed UTC timestamps;
- the editor AST and its LaTeX linearisation (chemistry is a
  `chem-equation` template, the arrow an `overunder` template, the matrix a
  `matrix` node);
- `hashes`: `ast`, `semantic`, `format` and `payload` (SHA-256 over canonical
  JSON);
- `render`: `width_pt`, `height_pt`, `depth_pt`, `font_size_pt` (12),
  `dpi` (600), colour, derived twips/EMU/half-points/pixels, and
  `media.emf` naming the preview part;
- `numbering` on the two numbered equations (`enabled`, `seq_name`
  `Equation`, `template` `({n})`, `bookmark`, `value`);
- `metadata` (`title`, `description`, `alt`, `lang`).

The EMF preview contains the outlines of every glyph and rule as filled paths
(no live text, no fonts needed) and one `EMR_COMMENT` record whose data is:

```
"Formularly\0"                 10 bytes
baseline in 1/16 pt            uint16 little-endian
payload length                 uint32 little-endian
canonical JSON payload         UTF-8, padded to a 4-byte boundary
```

The baseline equals the half-up rounding of `depth_pt × 16` and matches the
inline `w:position` (minus the half-up rounding of `depth_pt × 2` half-points)
and the payload's `render` numbers.

## Expected results in Word and PowerPoint

The structural checks below pass on Linux. The host results are what the test
plan records on each system; these fixtures were not opened in Microsoft Word,
PowerPoint or LibreOffice here.

| Check | Fixture | Expected result |
| --- | --- | --- |
| W4, W5, W6, W17 | `own-equations.docx` equations 1–6 | Double-click starts Formularly with that equation loaded (panel or separate window per the opening behaviour setting); Word's equation editor does not open. Editing updates the stored payload and the EMF picture; saving, closing and reopening keeps id, revision and content |
| W7, R1, R2, R3 | Both documents | Word and PowerPoint display and print the EMF outlines exactly as drawn, with or without Formularly installed; no font substitution |
| W8, P10 | Both documents | `formularly_object validate` (or `formularly validate`) reports `ok: true` with no errors and lists six equations |
| W9 | Equation 1 (inline) | The fraction sits on the text baseline, scales with the surrounding font size and stays sharp at 400% |
| W10 | Equations 2, 5, 6 and all slide equations | Display equations are centred on their own line |
| W11 | Equations 3 and 4 and the `REF` sentence | Numbers `(1)` and `(2)` sit on the right tab; the references show `1` and `2`; renumbering updates both |
| W12, P7 | Any equation | Copy and paste inside the document or into another document keeps a Formularly object that opens by double-click |
| W14, W15, W16 | Equation 2 | Loading a native Word equation or an older document converts it; the optional "Convert to Word equation" command affects only the chosen equation |
| W19 | `own-equations.docx` | Restyling with the format command keeps the objects openable by double-click |
| P3, P4, P5, P6, P9, P11, P12 | `own-equations.pptx` slides 2–7 | Double-click opens the equation; editing keeps its frame and position; metadata tags load back the same id, revision and LaTeX; the equation stays sharp when zoomed |
| P8, R1, R2, R3 | `own-equations.pptx` | Slides show and print the same equations without Formularly |
| L2, L3, L5, L6 | `links.json`, `.eqe` files | Valid links open or hand the file to a running Formularly; missing files and malformed addresses give a clear error and the application stays usable |
| MX1, MX2 | `.eqe` files, `links.json` | Finder/`open` and `open "formularly://…"` load the file or focus the running window |
| MW2–MW6, MP2–MP6, WW2–WW7, WP2–WP6 | Both documents | Same results as the desktop cases on Word and PowerPoint for Mac and for the web |

Link cases in `links.json`:

| Case | Valid | Refused with |
| --- | --- | --- |
| `edit-panel-word` | yes, opens `quadratic-formula.eqe` in panel mode with the title "Quadratic formula" | — |
| `open-window` | yes, opens `gaussian-integral.eqe` in a separate window | — |
| `edit-request-id` | yes, carries request id `0123456789abcdef0123456789abcdef` | — |
| `edit-file-address` | yes, local `file:///…` address | — |
| `edit-plus-and-space` | yes, `spaced name + plus.eqe` decodes literally | — |
| `missing-file` | no | `file_not_found` |
| `relative-path` | no | `relative_path` |
| `unsupported-extension` | no | `unsupported_file_type` |
| `unknown-action` | no | `invalid_action` |
| `unknown-parameter` | no | `unknown_parameter` |
| `fragment` | no | `invalid_url` |
| `missing-file-parameter` | no | `missing_parameter` |
| `bad-mode` | no | `invalid_mode` |
| `bad-request-id` | no | `invalid_request_id` |
| `both-file-and-path` | no | `duplicate_parameter` |
| `wrong-scheme` | no | `unsupported_scheme` |
| `new-editor` | shortcut `formularly://new` | — |

## Checks run on these files

| Command | Result |
| --- | --- |
| `node tests/fixtures/word-powerpoint/validate.mjs` | PASS: 1780 checks, 0 failed (docx 691, pptx 835, eqe 71, links 183) |
| `node --test tests/fixtures/word-powerpoint/fixtures.test.mjs` | 5 tests, 5 passed, 0 failed |
| `python3 -m equation_editor.formularly_object validate tests/fixtures/word-powerpoint/own-equations.docx` | ok (docx, 6 equations, 6 anchors, 0 errors, 0 warnings) |
| `python3 -m equation_editor.formularly_object validate tests/fixtures/word-powerpoint/own-equations.pptx` | ok (pptx, 6 equations, 6 anchors, 0 errors, 0 warnings) |
| `python3 -m equation_editor.feqdoc validate tests/fixtures/word-powerpoint/own-equations.docx` | `ok: true`, own 6, legacy 0, orphan 0, issues 0 |
| `python3 -m equation_editor.feqdoc validate tests/fixtures/word-powerpoint/own-equations.pptx` | `ok: true`, own 6, legacy 0, orphan 0, issues 0 |

The generator is deterministic: running it twice produces the same SHA-256
digests:

```
503836cb5a4cb3e878c6d7bec981ba3a8d09a7fc4d5f8061dae32e5f6653fbdd  own-equations.docx
b2a4b0463d8e49b90d87a62bf2fb2496afae2fbb5458fdad7b4080908e1159f4  own-equations.pptx
00141933986f85003b6401a52dd34a902970bfa5cb180843015937158f9969a1  quadratic-formula.eqe
b7e0a166939143c68a284272ca520b2ab467ddf3a076dc0fd7f81643fcf1c587  gaussian-integral.eqe
c647bed6d9e3900deb3b656e9cabc3039cb88d37ee478ed6f13c92bedab647a3  matrix-determinant.eqe
4f0d1d3c0590a532954d28610f6a3e2ac66b91479c4676939f773732059b4ebd  water-synthesis.eqe
72a09ccd2e157f19f247c5f55b5a88bd779f5b3730763872cd18ddb8e201ec54  arrow-ignition.eqe
68ab7269fe90795dc5f7cf797837eef3e9a3d9f7f750f9eff26f447fbef67d30  links.json
```

## Regenerating and checking

```bash
python3 tests/fixtures/word-powerpoint/generate.py
node tests/fixtures/word-powerpoint/validate.mjs
node --test tests/fixtures/word-powerpoint/fixtures.test.mjs
node tests/fixtures/word-powerpoint/make-links.mjs
```

The generator is a development helper: it parses the LaTeX with the JavaScript
engine (`app/js/core/latex.js`), renders the outlines with the equation
picture renderer, and writes the EMF, compound files and packages itself. The
validator needs only Node.js and reads the files from this folder.

## Notes

- `formularly_object` and `feqdoc` both accept the packages cleanly. The
  independent `scripts/ooxml_audit.py --profile own` currently looks for
  equation anchors through content controls and DrawingML pictures and treats
  every `/embeddings/` part as a foreign equation artefact, so it reports
  `own.no-equations` and a foreign-equation artefact for these packages; the packages
  themselves contain no data of other editors.
- `numbering.bookmark` uses the `meqnum_` prefix defined by
  `equation_editor/formularly_object/constants.py`. The `meq` prefix is part
  of the stored name format, not Word equation markup.

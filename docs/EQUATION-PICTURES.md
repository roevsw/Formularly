# Formularly equation pictures — SVG vector art with a lossless PNG fallback

`eqpic` turns a Formularly equation (editor AST, or LaTeX/OMML/MathML for legacy
content) into a sharp self-contained picture that carries the equation's own
lossless data:

* **SVG** — every glyph is a filled outline from the bundled STIX fonts, every
  fraction bar/radical/rule is a rectangle. No live `<text>`, no font lookup on
  the reader's machine, sharp at any zoom and in print.
* **PNG** — a high-DPI raster fallback (600 dpi by default) written by a pure
  standard-library encoder, with the sealed JSON payload in an `iTXt` chunk and
  the baseline record in a `tEXt` chunk.
* **Reader** — recovers the payload from either picture or from a `.docx`/
  `.pptx` package and reconciles it with the equation records stored in
  `customXml`, comparing equations by meaning instead of by XML.

In documents the native application writes the EMF or WMF vector picture by
default (sharp at every zoom and in print) and the Office add-ins request a
300 dpi PNG carrier on macOS and web hosts (`formularly export --picture
emf|wmf|png`; `POST /api/export/docx|pptx` with a `picture` field). The
picture size comes from the layout at the equation's font size, so a 28 pt
slide equation has a frame and picture of the same size.

A small browser module (`js/eqpicture.js`) produces the same canonical JSON,
digests, SVG metadata and PNG chunks as the Python package.

## Files

```
eqpic/
  schema.py    payload schema, canonical JSON, SHA-256 sealing, metric conversions
  pngcodec.py  deterministic RGBA PNG writer/reader, tEXt/iTXt chunk codec
  raster.py    SVG path parser, curve flattening, non-zero scanline rasteriser
  paint.py     layout Box -> coverage canvas -> RGBA -> PNG
  svg.py       layout Box -> self-contained SVG with embedded payload; SVG reader
  picture.py   render_picture()/picture_from_record()/rerender_picture()
  embed.py     attach/replace payload in an SVG or PNG produced elsewhere
  extract.py   payload extraction, package scan, reconciliation report
  cli.py       python -m eqpic render | extract | reconcile
js/
  eqpicture.js browser mirror: canonical JSON, SHA-256, metrics, SVG/PNG embedding
tests/
  test_eqpic.py      Python behaviour, rasterisation, packages, CLI
  test_js_eqpicture.py  browser parity checks in headless Chromium
```

## Payload format (`formularly.equation.picture/1`)

Every picture carries one JSON object, canonicalised as UTF-8 with sorted keys,
no insignificant whitespace, and numbers written identically in Python and
JavaScript (integral values without `.0`, fractions with up to twelve decimal
places and no trailing zeros).

| Field | Meaning |
|---|---|
| `schema`, `version`, `format` | `formularly.equation.picture/1`, `1`, `formularly-equation` |
| `id`, `rev`, `kind` | equation identity, monotonic revision, `inline` or `display` |
| `source`, `created`, `updated` | origin (`editor`, `word`, `pptx`, `import`) and timestamps |
| `ast` | lossless editor AST (same schema as the editor's equation documents) |
| `ast_sha256` | SHA-256 of the canonical AST (`""` when a legacy render has no AST) |
| `latex` | LaTeX linearisation, when known |
| `style`, `numbering` | presentation style and numbering/cross-reference data |
| `semantic_hash`, `format_hash` | record hashes used by the document store |
| `anchor`, `assets`, `extra` | package anchor, asset pointers and document metadata |
| `metadata` | `title`, `alt`, `description`, `lang` — accessible text for the picture |
| `render` | exact geometry and conversions (below) |
| `sha256` | SHA-256 of the canonical payload with this field removed |

`render` holds `width_pt`, `height_pt`, `depth_pt`, `baseline_from_top_pt`,
`width_em`, `height_em`, `depth_em`, `font_size_pt`, `dpi`, `px_width`,
`px_height`, `color`, `font`, `engine`, `engine_version`, `padding_em`, and the
derived OOXML numbers `baseline_record_16ths`, `position_halfpoints`,
`width_twips`, `height_twips`, `width_emu`, `height_emu`.

Rules enforced when a payload is read:

* `sha256` must equal the digest of the canonical body; `ast_sha256` must equal
  the digest of `ast`. Any edit without re-sealing is rejected;
* `px_width`/`px_height` must equal `round(width_pt / 72 × dpi)` and
  `round(height_pt / 72 × dpi)` (± the integer rounding rule);
* `baseline_from_top_pt + depth_pt == height_pt`;
* `baseline_record_16ths == round(depth_pt × 16)`,
  `position_halfpoints == -round(depth_pt × 2)`, and twips/EMU are derived from
  the rounded point sizes (twips = ×20, EMU = ×12700). Rounding is half-up;
* a PNG's `IHDR` size and its `formularly.metrics` chunk must agree with
  `render`, and the SVG's `data-formularly-id`/`rev` attributes must agree with
  the metadata payload.

### Where the payload sits

* **SVG**: `<metadata id="formularly-equation">…canonical JSON…</metadata>`
  plus convenience `data-formularly-id`, `data-formularly-rev` and
  `data-formularly-kind` attributes on the root `<svg>`. Width and height are in
  points and `viewBox="0 0 width height"` uses the same units.
* **PNG**: `iTXt` chunk `formularly.equation` (UTF-8, stored uncompressed so
  the bytes do not depend on a zlib version), `tEXt` chunk `formularly.metrics`
  (compact ASCII JSON with the baseline record and OOXML sizes) and `tEXt`
  `Software = Formularly 0.4.1.0`.
* **Document package**: the same payload is mirrored in the package's equation
  record (`customXml/itemN.xml`, `meq:equations`/`meq:equation`). The picture
  alone is sufficient to recover the equation; the record stays the primary
  copy for document-level services.

## Geometry and baseline

Layout comes from the repository's `equation_editor/eqrender` layout engine
(em units, y-up, baseline at 0, `height` above and `depth` below the baseline).
For font size `fs` and padding `p`:

```
width_em  = box.width + 2p           width_pt  = round(width_em × fs)
height_em = box.height + box.depth + 2p   height_pt = round(height_em × fs)
depth_em  = box.depth + p            depth_pt  = round(depth_em × fs)
```

Conversions (examples are the values measured on real Word equation objects):

| | 9 × 14 pt, 2 pt below baseline | 96 × 35 pt, 12 pt below baseline |
|---|---|---|
| `position_halfpoints` (`w:position`) | −4 | −24 |
| `baseline_record_16ths` | 32 | 192 |
| `width_twips` × `height_twips` (`w:dxaOrig`/`w:dyaOrig`) | 180 × 280 | 1920 × 700 |
| `width_emu` × `height_emu` | 114300 × 177800 | 1219200 × 444500 |

`EquationPicture` exposes the numbers the document writer needs directly:
`width_emu`, `height_emu`, `width_twips`, `height_twips`, `dxa_orig`,
`dya_orig`, `position_halfpoints` (alias `baseline_shift_halfpoints`),
`baseline_record_16ths`, `vml_style`, `px_width`, `px_height`. Inline pictures
render at the surrounding text size and are lowered by `position_halfpoints`
(negative lowers the run in Word); display pictures use the same geometry and
sit centred in their own paragraph in the writer.

## Determinism and fonts

* Only the bundled STIX fonts are used; glyphs are always emitted as outlines
  and never as live text, so the picture looks identical on a machine without
  any fonts installed.
* SVG numbers use four decimal places, trailing zeros trimmed, no `-0`.
* PNG uses 8-bit RGBA, filter 0, a single `IDAT`, fixed chunk order (IHDR,
  tEXt, iTXt, IDAT, IEND) and no timestamps. Rendering the same equation twice
  produces byte-identical SVG and PNG files.
* The rasteriser samples contours on four vertical sub-scanlines with exact
  horizontal span coverage and fills with the non-zero winding rule; rules are
  area-sampled exactly. It uses only `zlib` and `struct` — no external
  rasteriser or imaging library is needed, so PNG export works on Windows and
  macOS as well as Linux. Against an SVG reference renderer the mean alpha
  difference is about 0.2 %.

## Python API

```python
from eqpic import render_picture, picture_from_record, rerender_picture

record = {
    "id": "eq_QUAD00000001", "rev": 3, "kind": "display",
    "ast": {...}, "latex": r"x=\frac{-b\pm\sqrt{b^2-4ac}}{2a}",
    "extra": {"title": "Quadratic formula"},
}
pic = picture_from_record(record, font_size_pt=12.0, dpi=600)
pic.svg            # bytes: self-contained outline SVG with metadata payload
pic.png            # bytes: high-DPI transparent PNG with payload chunks
pic.width_emu, pic.height_emu, pic.position_halfpoints, pic.baseline_record_16ths
pic.payload.sha256

# Other sources (legacy conversions, tests, CLI previews):
render_picture(ast=ast, id="eq_...", kind="inline")
render_picture(latex=r"\int_0^1 x^2\,dx", id="eq_...")
render_picture(omml=omml_xml, id="eq_...")
render_picture(mathml=mathml_xml, id="eq_...")

# Re-render after an edit, keeping identity and bumping the revision:
updated = rerender_picture(pic.payload, bump_revision=True, dpi=600)
```

Readers and reconciliation:

```python
from eqpic import payload_from_png, payload_from_svg, payload_from_bytes
from eqpic import scan_package, reconcile_package

payload = payload_from_png(png_bytes)               # validates hash and metrics
payload = payload_from_svg(svg_bytes)
payload = payload_from_bytes(any_picture_bytes)     # sniffs PNG, SVG or JSON

report = reconcile_package("paper.docx")            # or .pptx, or bytes
report.ok                                           # False on conflicts
report.summary()                                    # {"in_sync": 4, ...}
report.updates()                                    # id -> record to store
report.render_ids()                                 # ids whose picture is stale
```

Reconciliation compares the canonical AST hash (or the stored `semantic_hash`
when no AST exists, then normalised LaTeX), so a save that rewrites run
formatting does not flag equations as edited. Statuses and actions:

| Status | Action | Meaning |
|---|---|---|
| `in_sync` | `none` | picture and stored record describe the same equation at the same revision |
| `picture_newer` | `use_picture` | picture carries a higher revision; store `updates()[id]` |
| `package_newer` | `regenerate_picture` | stored record is newer; render from `updates`/record |
| `conflict` | `conflict` | same revision, different equation content |
| `duplicate_conflict` | `manual_review` | several different equations claim one id at the newest revision |
| `picture_only` | `adopt_picture` | picture has a payload with no stored record |
| `package_only` | `render_picture` | stored record has no picture carrying its payload |

Identical copies (for example an SVG and a PNG of the same revision, or the
same equation rendered at two resolutions) are merged; older duplicates are
listed in `entry.stale_parts`. Media without a payload (logos, legacy pictures)
are counted in `media_without_payload` and never treated as errors.

To attach a payload to an SVG or PNG produced elsewhere (for example the
editor's browser SVG), use `embed_payload_in_svg(svg_bytes, payload)` or
`embed_payload_in_png(png_bytes, payload)`; both replace an existing payload
instead of duplicating it, and leave pixels/geometry untouched.

## Command line

```
python -m eqpic render --record examples/quadratic-formula.eqe -o out/quadratic --dpi 600
python -m eqpic render --ast equation.json -o out/eq
python -m eqpic render --latex "x=\\frac{-b\\pm\\sqrt{b^2-4ac}}{2a}" -o out/eq
python -m eqpic extract out/quadratic.png
python -m eqpic reconcile paper.docx --check
```

`render` writes `<stem>.svg` and `<stem>.png` and prints the geometry as JSON.
`extract` prints the payload from a picture or the scan/reconciliation report
for a package. `reconcile --check` exits non-zero when a conflict is present.

## Browser module

`js/eqpicture.js` exports `canonicalJson`, `sha256Hex`/`sha256Bytes`,
`metricsFromBox`/`metricsFromLayout`, `buildPayload`/`sealPayload`/
`validatePayload`, `embedSvgPayload`/`readSvgPayload`, and PNG helpers
`embedPayloadInPng`, `readPngPayload`, `addPngTextChunks`,
`readPngTextChunks`, `pngSize`. It has no dependencies; Web Crypto is used when
available and a built-in SHA-256 runs otherwise. The PNG helpers insert chunks
byte-for-byte identically to the Python encoder, so a browser-exported picture
and a server-exported picture of the same equation carry the same payload.

```js
import { metricsFromLayout, buildPayload, embedSvgPayload, embedPayloadInPng }
  from './eqpicture.js';
import { renderLayoutSvg } from './render.js';

const layout = layoutMath(doc, { fontSize: pxPerEm });
const render = metricsFromLayout(layout, { fontSizePt: 12, dpi: 600 });
const payload = await buildPayload({ id, rev, kind, ast, latex, metadata, render });
const svg = embedSvgPayload(renderLayoutSvg(layout, { pxPerEm }), payload);
const png = embedPayloadInPng(canvasPngBytes, payload);
```

## Wiring into Formularly

1. Copy `eqpic/` to `equation_editor/eqrender/eqpic/` (or keep it as a sibling
   package on the path). `eqpic` resolves `layout`, `fonts`, `mathml`, `omml`
   and `ast_bridge` from the repository automatically in both layouts.
2. Wherever the document writers call `eqrender.render_omml` / `render_mathml`
   for own equations, call `render_picture(record=record,
   dpi=300)` (300 dpi keeps the PNG small while the SVG stays resolution-free)
   and use `pic.svg`, `pic.png`, `pic.width_emu`, `pic.height_emu`,
   `pic.position_halfpoints` (`w:position` for inline runs),
   `pic.width_twips`/`height_twips` (`w:dxaOrig`/`w:dyaOrig`),
   `pic.vml_style` and `pic.baseline_record_16ths`.
3. Copy `js/eqpicture.js` to `app/js/core/eqpicture.js` and embed the payload in
   the editor's SVG/PNG exports as shown above.
4. On open/save, call `reconcile_package(path)`: store the records from
   `report.updates()` in the package's `customXml` equation store and re-render
   the ids in `report.render_ids()`. If Word or PowerPoint re-saves a picture
   and drops its metadata chunks, the stored record still gives the equation and
   the report identifies the stale picture to refresh.

## Running the checks

From this directory:

```
python -m pytest tests -q
```

The suite covers payload canonicalisation and tamper detection, metric
conversions against the measured numbers above, PNG chunk/CRC handling and
external decoding, byte determinism, outline-only SVG, the rasteriser (coverage,
fractional edges, curve flattening, non-zero winding holes, glyph counters,
comparison against an SVG reference renderer), colour/background/padding,
inline/display kinds, LaTeX/OMML/MathML sources, payload embedding in foreign
SVG/PNG, package scanning and every reconciliation status, real repository
example packages, the CLI via `sys.executable`, and browser parity of the
JavaScript module.

## Notes and limits

* PNG pixel bytes depend on the platform zlib compressor (same input and zlib
  version produce identical files); the payload and metrics chunks themselves
  are uncompressed and identical everywhere.
* Numbers in the AST are written with up to twelve decimal places in canonical
  form; integer literals should be stored as JSON integers.
* The browser module writes `iTXt` chunks uncompressed and reads uncompressed
  chunks synchronously; `eqpic` in Python reads both stored and zlib-compressed
  `iTXt` chunks.
* A legacy LaTeX/OMML/MathML render without an AST is accepted and marked by
  `ast: null` / `ast_sha256: ""`; pass `require_ast=True` when reading to
  enforce that only full Formularly equations are accepted.

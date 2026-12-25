# Integration notes

The package is self-contained: `formularly_omml/` plus `tests/`.  It imports
only the standard library; optional adapters import `equation_editor.eqpic`
and `equation_editor.eqbridge` when they are available.

## Drop-in layout

Copy the package into the repository, for example:

```text
equation_editor/eqbridge/formularly_omml/     <- formularly_omml/
tests/suites/formularly_omml/                   <- tests/ (including support.py)
```

The package uses relative imports only, so it works at either of these
locations:

- `equation_editor/eqbridge/formularly_omml/` (imported as
  `equation_editor.eqbridge.formularly_omml`), or
- `equation_editor/omml_interop/` (imported as `equation_editor.omml_interop`).

The tests add their own directory to `sys.path` and locate repository files
by walking up to the folder containing `examples/equation-samples.docx`, so
they run unchanged from either location:

```text
python3 -m unittest discover -s tests/suites/formularly_omml -p "test_*.py" -q
```

## Document open hook

`auto_convert_on_open` is the hook for the document-open path.  It leaves
packages without legacy equations byte-identical and reports `changed` so a
server can avoid writing a file when nothing happened.

```python
from pathlib import Path
from equation_editor.eqbridge.formularly_omml import (
    auto_convert_on_open, convert_document, PictureAsset,
)
from equation_editor.eqbridge.formularly_omml.integrate import eqpic_renderer

def open_document(path: str) -> dict:
    original = Path(path).read_bytes()
    result = auto_convert_on_open(original, renderer=eqpic_renderer)
    if result["changed"]:
        # Keep the original until the user saves; work on a copy.
        Path(path + ".working").write_bytes(result["data"])
    return {k: v for k, v in result.items() if k != "data"}
```

For a server endpoint, accept raw package bytes, call
`auto_convert_on_open(data, renderer=eqpic_renderer)` and return the JSON
report plus base64/stream `data` when `changed`.  The original upload stays
untouched until the user saves.

### Renderer choice

- `renderer=None` prefers `equation_editor.eqpic`: when the repository
  module is importable, pictures are drawn with `eqpic.render_picture` (STIX
  outline paths, exact width/height/depth, measured baseline).  If eqpic is
  absent or its render fails, conversion falls back to the built-in
  vector-text renderer (SVG with the linear equation text and embedded
  payload, a Pillow-rendered PNG when Pillow is installed, a solid PNG
  otherwise, and an estimated baseline).
- `renderer=eqpic_renderer` (from `formularly_omml.integrate`) forces the
  repository renderer and raises if it is unavailable.  The anchor writes
  `w:position` as the negated half-point baseline (`-2 × depth_pt`) and the
  DrawingML extent from the measured size; this matches the measured
  baseline in the sample documents.  `eqpic_renderer` returns a plain dict,
  so any other renderer with the same keys (`svg`, `png`, `width_pt`,
  `height_pt`, `baseline_pt`, optional `renderer`) plugs in the same way.

## Record bridge

`formularly_omml.integrate` converts between the own-object payload and the
existing `eqbridge` `EquationRecord`:

```python
from equation_editor.eqbridge.formularly_omml.integrate import (
    from_eqbridge_record, to_eqbridge_record,
)

record = to_eqbridge_record(obj)      # EquationRecord instance
obj2 = from_eqbridge_record(record)   # OwnEquationObject
```

The `customXml` store written by conversion uses the existing
`meq:equations` layout (`urn:openmath:eq:1`) that `eqbridge.customxml`
already reads, so `EquationStore` and `documents.inspect_document` can keep
working.  Records include `anchor.placement` (`inline`/`display`) and the
original legacy anchor under `anchor.legacy_anchor`.

## Convert to Word equation

`own_object_to_omml(obj, display=None)` returns
`{"ok", "omml", "validation", "lossy", "round_trip_equivalent", ...}` for a
single equation.  `convert_own_document_to_omml(package, eq_ids=[...])`
performs the replacement inside a package and keeps the record flagged
`plainWordEquation`.  Both are optional commands: legacy conversion never
produces OMML.

## CLI

The module entry point mirrors the API:

```text
python -m equation_editor.eqbridge.formularly_omml scan paper.docx --json
python -m equation_editor.eqbridge.formularly_omml convert paper.docx --out paper.own.docx
python -m equation_editor.eqbridge.formularly_omml convert-to-word paper.own.docx --out paper.word.docx
python -m equation_editor.eqbridge.formularly_omml inspect paper.own.docx
python -m equation_editor.eqbridge.formularly_omml validate paper.own.docx
```

## Existing document formats handled

- Formularly 0.2 documents: `w:sdt` tag `meq:eq_<id>`, bookmark
  `meqnum_<id>`, `SEQ Equation` field, `m:oMath`/`m:oMathPara`, and a
  `customXml/itemN.xml` `meq:equations` record whose `<meq:ast>` may be
  empty.  An empty stored AST is rebuilt from OMML; a non-empty stored AST is
  compared semantically with the OMML and kept when it matches.
- Formularly 0.1/native Word equations: bare `m:oMath`/`m:oMathPara` with no
  store; conversion allocates a new id, creates the store with the usual
  `itemProps`, relationship and content-type plumbing, and centres a bare
  display paragraph.
- PowerPoint equations: `mc:AlternateContent`/`mc:Choice Requires="a14"`/
  `a14:m` inside text-box shapes carrying `MEQ_EQUATION` tags and a
  `MEQ_EQMAP` map.  Each equation shape becomes a picture at the same
  position/size; a trailing number such as `(1)` is kept in a right-hand text
  box inside a group; legacy tag parts and media that become unused are
  removed.
- `Equation.DSMT4` OLE objects of other editors and their WMF previews are not OMML; they are left
  untouched by conversion (verified byte-for-byte on the sample documents).

## Renderer note for `noBar` fractions

`m:f` with type `noBar` parses to `template: "frac"` with
`props.variant: "noBar"`.  Renderers that read the AST should draw the stacked
numerator/denominator without the fraction rule (the existing `layoutFrac`
treats unknown variants as a plain bar; adding `variant === 'noBar'` beside
its bar-less branch is enough; `patches/layout-noBar.diff` contains that
change).  Binomial coefficients (`m:d` around a
`noBar` fraction) are already normalised to `template: "binom"`, which the
renderer draws with parentheses.

## Windows-safe notes

- All file reads/writes use `encoding="utf-8"`; tests invoke
  `sys.executable`, never a hard-coded interpreter name.
- Paths are built with `pathlib`; temporary files use `tempfile`.
- Zip entries keep their original compression and timestamps; XML parts that
  are only read keep their original bytes.

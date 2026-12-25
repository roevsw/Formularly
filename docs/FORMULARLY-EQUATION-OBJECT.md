# Formularly equation objects in Word and PowerPoint

A Formularly equation in a `.docx` or `.pptx` package is Formularly's own object. It is not a
Word equation, not OMML and not a flat picture: it is a picture Formularly draws, carrying
Formularly's lossless data, anchored so that Word and PowerPoint keep it intact through saves,
copy/paste and moves between documents and operating systems. Double-clicking it opens
Formularly; Word's and PowerPoint's own equation editors never see it.

This document defines the object format: the payload, the carriers, the package parts, the
anchors, the hashes used to tell a real edit from a formatting rewrite, and the rules a
validator checks. The reference implementation is the pure-standard-library Python package
`formularly_object` in this directory; the machine-readable schema is
`formularly_object/schemas/formularly-equation-1.schema.json`.

## Design rules

- **Drawn by Formularly.** The displayed picture is Formularly's vector output (SVG) with a
  high-resolution raster fallback (PNG). Nothing is redrawn by the host's maths engine, so
  chemical structures, orbital diagrams, matrix partition line styles and every other
  construct Formularly can draw appear exactly as Formularly draws them.
- **Lossless.** The complete editor AST travels with the object in every carrier. Editing
  never depends on reverse-engineering OMML.
- **Self-describing.** The picture itself carries the payload, so a plain copy/paste of the
  picture keeps the equation editable. Package-level copies exist for fast scanning and
  cross-referencing.
- **Host-neutral identity.** One id, one revision counter, one canonical encoding, the same
  in Word, PowerPoint and the editor.
- **No locked content controls.** An owned object is a normal inline or floating graphic; the
  optional identity content control is unlocked and never intercepts typing.
- **Presentation edits are not content edits.** Colours, run formatting and box fill are
  hashed separately from the mathematics, so a save by Word never looks like an edit.

## Object model at a glance

```text
Formularly equation object
├── picture (what everyone sees and prints)
│   ├── SVG   vector, carries the payload in <metadata>          word/media/eqe_<id>.svg
│   └── PNG   raster fallback, carries the payload in an iTXt chunk   word/media/eqe_<id>.png
├── embedded object (optional, OLE hosts)
│   └── CFB container, ProgID Formularly.Equation, stream "Formularly Equation" = payload
│                                                                word/embeddings/eqe_<id>.bin
├── anchor (where it sits)
│   ├── Word inline:  w:r with w:position baseline lowering + w:object or w:drawing
│   ├── Word display: own paragraph, centre/right tabs, optional SEQ number + bookmark
│   └── PowerPoint:   p:pic or p:graphicFrame with a:xfrm, SVG blip extension, alt text, tags
└── package mirror (fast scanning, cross-references)
    └── customXml/itemN.xml  <feq:equations> store, one <feq:equation> per id
```

## The payload

The payload is a single JSON object. It is stored as the canonical UTF-8 JSON bytes described
below in every carrier, so any two copies of the same equation are byte-identical.

### Canonical JSON

The same bytes must come out of the Python editor, the browser editor and any other tool that
rewrites an equation:

- object keys are sorted by Unicode code point;
- no whitespace between tokens (`:` and `,` only);
- UTF-8 text; non-ASCII characters are not escaped;
- integral numbers are written without a decimal point (`12`, not `12.0`); negative zero is
  `0`;
- other numbers use the shortest decimal form that round-trips, with a lower-case `e`
  exponent and no leading zero in the exponent (`1e-7`);
- non-finite numbers, NUL characters, non-string object keys and non-JSON values are rejected.

`canonical_json()` in `formularly_object.canonical` implements these rules; a JavaScript
implementation is a twenty-line key sorter over `JSON.stringify` with the same number
normalisation.

### Fields

| Field | Type | Presence | Meaning |
|---|---|---|---|
| `format` | string | required | Always `"formularly-equation"`. |
| `version` | integer | required | Payload version; `1`. |
| `id` | string | required | `eq_` plus 12 Crockford base32 characters (60 bits). Stable for the life of the object. |
| `rev` | integer ≥ 1 | required | Revision. Incremented on every accepted edit. |
| `kind` | `"inline"` or `"display"` | required | How the object sits in the host. |
| `source` | enum | required | Where the last revision came from: `editor`, `word`, `powerpoint`, `import`, `legacy-omml`, `clipboard`, `orphan`. |
| `created`, `updated` | ISO-8601 UTC | required | `YYYY-MM-DDTHH:MM:SSZ`; `updated` never precedes `created`. |
| `ast` | object | required | The editor AST: `{version:1, type:"math", style:"display"\|"inline", children:[…]}`. Authoritative. |
| `latex` | string or null | optional | Derived convenience text; never authoritative. |
| `style` | object | optional | Editor style preferences for this equation. |
| `numbering` | object or null | optional | Display numbering record (see below). |
| `render` | object | required for own objects | Rendered geometry and media part names (see below). |
| `metadata` | object | optional | `title`, `description`, `alt`, `lang`, `generator`, `host`. |
| `hashes` | object | required | `ast`, `semantic`, `format`, `payload` (64 lowercase hex digits each). |
| `assets` | object | optional | Extra part names such as an EMF preview. |
| `extra` | object | optional | Pass-through for producer-specific data. |

Unknown top-level fields are preserved on read and written back unchanged; readers ignore
fields they do not know. This is how later versions extend the format without breaking
existing documents.

The AST node vocabulary is the editor's own: `char`, `text`, `space`, `template`, `matrix`,
`pile`, `row`, `chem-structure`, `orbital`, `lewis`, plus the slot-bearing nodes `accent`,
`overunder`, `fence`, `arrow`, `box`, `strike`. Template names are `frac`, `mixed`, `binom`,
`root`, `longdiv`, `scripts`, `nary`, `fence`, `cases`, `accent`, `overunder`, `arrow`, `box`,
`strike`, `space`, `chem-formula`, `chem-equation`, `phantom`. Roles are `variable`,
`function`, `number`, `text`, `vector`, `matrix`, `tensor`, `symbol`, `operator`, `relation`,
`open`, `close`, `punctuation`, `space`, `chem`, `chem-state`, `mono`, `sans`, `blackboard`,
`fraktur`, `script`. A node that is not in the catalogue is a validation error for writers and
a warning for readers.

### Identity and lifecycle

- `id` is generated once (`eq_` + 60 bits from the Crockford alphabet
  `0123456789ABCDEFGHJKMNPQRSTVWXYZ`). It never changes when the equation is edited.
- `rev` starts at 1 and increases by one for every edit the user accepts, whether in the
  editor panel, in a converted document or through a batch command.
- **Copy/paste gives the copy a fresh identity.** `rekey` creates a new `id`, resets `rev` to
  1, sets `source` to `clipboard` and refreshes both timestamps. Two objects with the same id
  in one package are a validation error, not a merge.
- `source` records the last writer: `word` and `powerpoint` for edits made through the
  add-ins or a converted native edit, `legacy-omml` for an equation converted on open,
  `orphan` for a payload recovered without its anchor.

### Rendered geometry

`render` is derived from three point measurements: `width_pt`, `height_pt` and `depth_pt`,
where `depth_pt` is the distance from the maths baseline down to the bottom edge of the
picture. Every integer the document XML needs is derived from them with half-up rounding, so
no writer rounds by hand:

| Derived field | Formula | Quadratic example |
|---|---|---|
| `width_twips`, `height_twips`, `depth_twips` | `round(pt × 20)` | 1926, 692, 240 |
| `width_emu`, `height_emu`, `depth_emu` | `round(pt × 12700)` | 1223010, 439420, 152400 |
| `baseline_half_points` | `−round(depth_pt × 2)` | −24 |
| `pixel_width`, `pixel_height` | `round(pt ÷ 72 × dpi)` | 803, 288 at 600 dpi |

The example is the measured quadratic formula: 96.3 × 34.6 pt with a 12 pt depth. Word lowers
the inline run by `w:position w:val="−24"` (half-points); `w:dxaOrig="1926"` and
`w:dyaOrig="692"` are the twip size; the DrawingML extent is `cx="1223010" cy="439420"`; the
VML style is `width:96.3pt;height:34.6pt`. All four agree with the rendered picture.

Rules: `width_pt > 0`, `height_pt > 0`, `0 ≤ depth_pt ≤ height_pt`, `font_size_pt > 0`,
`dpi` a positive integer. Every derived integer is stored and must equal its formula exactly;
a mismatch is a validation error.

`render.media` optionally names the picture parts for the current host:
`{"png": "word/media/eqe_<id>.png", "svg": "word/media/eqe_<id>.svg"}`. Part names are
`<host>/media/eqe_<id>.<ext>` with `<host>` `word` or `ppt`. A payload copied to the other
host keeps working; the names are updated on rekey or next save and a stale host prefix is
only a warning.

### Hashes and reconciliation

Four SHA-256 digests over canonical JSON:

| Hash | Input | Changes when |
|---|---|---|
| `ast` | the AST exactly as stored | any AST change, including colour and box fill |
| `semantic` | the AST with presentation-only attributes removed | the mathematics changes |
| `format` | presentation attributes in document order (node colour, box fill/stroke, padding, font size, colour, DPI) plus the top-level style | only appearance changes |
| `payload` | the complete payload with `hashes.payload` removed (the `hashes` object stays, with its other entries) | anything in the payload changes |

The semantic projection drops node `color`, the presentation props `fill`, `stroke`,
`border`, `color`, `size`, `font`, `opacity`, `lineWidth`, `padding`, `background`,
`alignMark`, and any `metadata` entry. It keeps the mathematical alphabet `style`
(double-struck, fraktur, script, bold…), matrix partition line styles (`colLines`,
`rowLines`), fence kinds, template names, roles and text — everything that changes what is
printed.

Reconciling a stored payload with the copy found in the live document yields one state:

| State | Condition | Action |
|---|---|---|
| `identical` | same semantic and format hashes | nothing; `payload_equal` says whether the bytes match |
| `format_only` | same semantic hash, different format hash | take the new presentation; never report an external edit |
| `external_edit` | semantic hashes differ | adopt the live AST, keep the id, bump `rev`, set `source`, refresh `updated` |
| `corrupt` | a stored `payload` hash fails to verify | refuse to edit; restore from another carrier |
| `missing` | stored record with no live object | cleanup candidate |
| `orphan` | live object with no stored record | adopt and register |
| `duplicate` | two anchors share one id | rekey the copy |

Word and PowerPoint rewrite run properties, relationship ids and revision markers on every
save. None of that touches the payload: the picture bytes, and therefore the data and its
hashes, are unchanged. Comparing semantic hashes instead of XML is what keeps a save from
being reported as an edit.

### Numbering record

Display equations that are numbered carry:

```json
{
  "enabled": true,
  "seq_name": "Equation",
  "template": "({n})",
  "bookmark": "meqnum_01HQZ8XK7M4R",
  "value": 1,
  "chapter_style": "Heading1",
  "chapter_sep": "-",
  "restart_per_chapter": true
}
```

`seq_name` is the Word `SEQ` field name (letters, digits, underscore, at most 40 characters).
`template` contains `{n}` or `{counter}` exactly once, optionally `{chapter}`. `bookmark`
starts with `meqnum_` and fits in 40 characters. `value` is the cached counter. The bookmark
is how `REF` cross-references find the number.

## Carriers

Every carrier stores the same canonical UTF-8 payload bytes. A package may use any subset;
when it uses more than one, all copies must be identical.

### PNG picture

The PNG is a normal RGBA image at the payload's `pixel_width × pixel_height`, with metadata
written as PNG text chunks before `IEND`:

| Chunk | Keyword | Text |
|---|---|---|
| `iTXt` | `Formularly` | the canonical payload JSON, UTF-8, uncompressed (compression flag 0, method 0, empty language tag and translated keyword) |
| `tEXt` | `Formularly-ID` | the equation id |
| `tEXt` | `Formularly-Rev` | the revision |
| `tEXt` | `Formularly-Baseline` | `baseline_half_points` |
| `tEXt` | `Formularly-Hash` | `hashes.payload` |
| `tEXt` | `Software` | `Formularly 0.4.1.0` |

The `iTXt` layout is: keyword, NUL, compression flag, compression method, language tag, NUL,
translated keyword, NUL, text. Readers accept a compressed `iTXt` (flag 1, zlib) as well as
the uncompressed form; writers emit uncompressed. Chunk CRCs must be valid; the IHDR
dimensions must equal `render.pixel_width`/`pixel_height` within one pixel. The PNG
dimensions and the tEXt mirrors let a scanner find and identify an equation without parsing
the JSON.

### SVG picture

The SVG is Formularly's vector output (`width` and `height` in points, `viewBox` in the same
units, `<title>` and `<desc>` for accessibility) with one extra child directly under `<svg>`:

```xml
<metadata id="formularly-equation" data-format="formularly-equation">{canonical payload JSON, XML-escaped}</metadata>
```

The element is replaced in place when the payload changes; the drawing itself is never
rewritten. The SVG width and height must equal `render.width_pt`/`height_pt` within 0.1 pt.
Readers look for the id or for a `"format":"formularly-equation"` object in any `<metadata>`
element, so other metadata (such as renderer hints) can coexist.

### Embedded OLE object

For hosts that support OLE (Word and PowerPoint on Windows desktop) the object is a compound
file (CFB) with:

| Stream | Content |
|---|---|
| `\x01CompObj` | user type `Formularly Equation`, clipboard format `Formularly Equation Data`, ProgID `Formularly.Equation` |
| `\x01Ole` | version `0x02000001`, flags `0x8` (embedded, not linked) |
| `\x03ObjInfo` | `00 00 03 00 04 00` |
| `Formularly Equation` | the canonical payload UTF-8 bytes, nothing else |

Root class id `{14209B92-0A1B-571E-AF61-84383679BB38}` (UUID5 of
`https://formularly.app/clsid/Formularly.Equation`). ProgID `Formularly.Equation`,
version-independent ProgID `Formularly.Equations`. Double-clicking runs the primary verb
registered for the class, which opens Formularly with the stored data; the host keeps showing
the cached picture, exactly as an OLE equation works. The stream name is the contract: a
reader recovers the payload by finding the object whose `format` marker is
`"formularly-equation"`, so a stream padded by another writer still reads correctly.

### customXml store

One package-level part mirrors all equations in a package:

```xml
<feq:equations xmlns:feq="urn:formularly:equation:1" version="1" generator="Formularly 0.4.1.0">
  <feq:config><![CDATA[{"numbering":{"template":"({n})"}}]]></feq:config>
  <feq:equation id="eq_01HQZ8XK7M4R" rev="1" kind="inline" source="editor"
                hash="550f1b8e28e7a1c1eca39824321971c1332c0ff455da59281084619ddf912b9b">
    <feq:payload><![CDATA[{ … canonical payload … }]]></feq:payload>
  </feq:equation>
</feq:equations>
```

Records are sorted by id; `config` holds document-level settings (numbering template, tab
positions). The `id`, `rev`, `kind`, `source` and `hash` attributes repeat payload fields for
cheap indexing and must agree with the payload; a disagreement is an error. `]]>` inside JSON
strings is split across CDATA sections (`]]]]><![CDATA[>`).

The part has a companion `customXml/itemPropsN.xml` (`ds:datastoreItem` with a GUID `itemID`
and a `ds:schemaRef` for `urn:formularly:equation:1`) and a relationship of type
`…/relationships/customXmlProps` from it. The store is related from `word/document.xml`
(Word) or `ppt/presentation.xml` (PowerPoint) with relationship type `…/relationships/customXml`.

The 0.2 store in namespace `urn:openmath:eq:1` (`<meq:equations>`, one JSON child per field)
is read and upgraded on load into this payload shape, keeping id, revision, AST, LaTeX, style,
numbering and timestamps. Upgraded records are validated leniently and reported as
`store.legacy_record`.

### Carrier precedence

The picture is the primary carrier because it survives copy/paste and any save the host
performs. When several carriers exist they must agree byte for byte; if they do not, the
validator reports `payload.carrier_mismatch`. Readers pick the SVG or PNG payload first, then
the OLE stream, then the customXml record. The customXml record alone (no picture or OLE
object) is an orphan mirror: a warning, never a substitute for the picture.

## Package parts, content types and relationships

Part names are deterministic: the equation id is the file name suffix.

| Part | Content type | Word | PowerPoint |
|---|---|---|---|
| `<host>/media/eqe_<id>.png` | `image/png` (Default for `png`) | `word/media/…` | `ppt/media/…` |
| `<host>/media/eqe_<id>.svg` | `image/svg+xml` (Default for `svg`) | `word/media/…` | `ppt/media/…` |
| `<host>/embeddings/eqe_<id>.bin` | `application/vnd.openxmlformats-officedocument.oleObject` (Override) | `word/embeddings/…` | `ppt/embeddings/…` |
| `customXml/itemN.xml` | `application/xml` (Override) | one store per package | one store per package |
| `customXml/itemPropsN.xml` | `application/vnd.openxmlformats-officedocument.customXmlProperties+xml` (Override) | companion | companion |
| `ppt/tags/tagN.xml` | `application/vnd.openxmlformats-officedocument.presentationml.tags+xml` (Override) | — | shape tags |

Relationship types (all in `http://schemas.openxmlformats.org/officeDocument/2006/relationships/`):
`image` from the story part to each picture, `oleObject` from the story part to the embedded
object, `customXml` from `word/document.xml` or `ppt/presentation.xml` to the store,
`customXmlProps` from the store to its item properties, `tags` from a slide to its tags part.
Targets are relative to the source part (`media/eqe_<id>.png` from `word/document.xml`,
`../media/eqe_<id>.png` from `ppt/slides/slide1.xml`).

A generated Word document sets `w:compat/w:compatSetting w:name="compatibilityMode"
w:val="15"` in `word/settings.xml` so it does not open in Compatibility Mode. The validator
reports a warning when an owned object is present and the setting is missing.

`plan_package_parts(payload, host, …)` returns this table as a plan (parts, content types,
relationships) for writers.

## Anchors

### Identity grammar

| Carrier | Form | Notes |
|---|---|---|
| Content-control tag | `eqe:v1:<id>` | canonical; `meq:<id>` and `eqe:<id>` are read as legacy and reported as a warning |
| Word bookmark | `meq_eq_<core>`, `meqnum_<core>` | `<core>` is the id without `eq_`; at most 40 characters |
| PowerPoint shape name | `Formularly Equation <id>` | read by the add-in and by the validator |
| PowerPoint tags | `FEQ_ID`, `FEQ_REV`, `FEQ_HASH`, `FEQ_KIND` | `MEQ_EQUATION` and `eqe.id` are read as legacy ids |
| OLE ProgID | `Formularly.Equation` (or `.1`) | `Equation.DSMT4`, `Equation.3`, `DSEquations` are counted as foreign |

The picture payload is the primary identity: its `id` is authoritative. Tags, bookmarks and
shape names must agree with it; disagreement is an error (`ppt.identity_conflict`,
`anchor.missing_payload`).

### Word inline

An inline equation is a run in the text flow. The run carries the baseline lowering; the
object itself is either the OLE profile or the DrawingML profile.

**Baseline.** `w:rPr/w:position w:val="<baseline_half_points>"`. The value is negative and
equals `−round(depth_pt × 2)`. Word puts the bottom edge of the picture on the text baseline,
so lowering by the depth puts the maths baseline on the text baseline. The picture includes
the depth below the baseline.

**OLE profile (Windows Word desktop, double-click opens Formularly):**

```xml
<w:r>
  <w:rPr><w:position w:val="-24"/></w:rPr>
  <w:object w:dxaOrig="1926" w:dyaOrig="692">
    <v:shape id="_x0000_i1029" style="width:96.3pt;height:34.6pt" o:ole="">
      <v:imagedata r:id="rId4" o:title=""/>
    </v:shape>
    <o:OLEObject Type="Embed" ProgID="Formularly.Equation" ShapeID="_x0000_i1029"
                 DrawAspect="Content" ObjectID="_1859347876" r:id="rId5"/>
  </w:object>
</w:r>
```

`w:dxaOrig`/`w:dyaOrig` are `width_twips`/`height_twips`; the VML style holds `width_pt` and
`height_pt` in points; the VML image is the PNG picture; the OLE relationship points at
`word/embeddings/eqe_<id>.bin`. Optionally an unlocked inline content control carries the tag
`eqe:v1:<id>`; it must not contain `w:lock`, and it must not contain `m:oMath` (an owned
anchor with native OMML is an error, because Word would open its own editor).

**DrawingML profile (Word for the web, Word on macOS, sharp SVG everywhere):**

```xml
<w:r>
  <w:rPr><w:position w:val="-24"/></w:rPr>
  <w:drawing>
    <wp:inline distT="0" distB="0" distL="0" distR="0">
      <wp:extent cx="1223010" cy="439420"/>
      <wp:docPr id="1" name="Formularly Equation eq_01HQZ8XK7M4R" descr="x equals …"/>
      <a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">
        <pic:pic>
          <pic:nvPicPr><pic:cNvPr id="0" name="Formularly Equation eq_01HQZ8XK7M4R"/><pic:cNvPicPr/></pic:nvPicPr>
          <pic:blipFill>
            <a:blip r:embed="rId4">
              <a:extLst><a:ext uri="{96DAC541-7B7A-43D3-8B79-37D633B846F1}">
                <asvg:svgBlip r:embed="rIdSvg"/>
              </a:ext></a:extLst>
            </a:blip>
            <a:stretch><a:fillRect/></a:stretch>
          </pic:blipFill>
          <pic:spPr>
            <a:xfrm><a:off x="0" y="0"/><a:ext cx="1223010" cy="439420"/></a:xfrm>
            <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
          </pic:spPr>
        </pic:pic>
      </a:graphicData></a:graphic>
    </wp:inline>
  </w:drawing>
</w:r>
```

The raster blip is the PNG fallback; the `asvg:svgBlip` extension (URI
`{96DAC541-7B7A-43D3-8B79-37D633B846F1}`) is the sharp vector picture. Both `wp:extent` and
the picture `a:ext` equal `width_emu × height_emu`. `wp:docPr/@descr` carries the spoken
alt text. A floating object uses `wp:anchor` in place of `wp:inline` and the same checks.
When Word wraps the picture in `mc:AlternateContent` (a `mc:Choice` drawing and a
`mc:Fallback` VML `w:pict`), both branches are one anchor: the validator merges them by
their shared `mc:AlternateContent` element and checks the payload once.

### Word display

A display equation owns its paragraph:

- Paragraph style `FormularlyDisplayEquation` (based on the surrounding style) or an explicit
  `w:pPr/w:tabs`.
- **Numbered:** tabs `center` at half the text width and `right` at the text width, computed
  from the section (`w:pgSz/@w:w` minus `w:pgMar/@left` and `@right`, default 12240 − 1440 −
  1440 = 9360 twips, centre 4680, right 9360). Inside a table the width is the cell's
  `w:tcW` minus 216 twips of default cell margins; cells narrower than half an inch are not
  numbered. The line is `TAB equation TAB (number)`:

  ```xml
  <w:p>
    <w:pPr><w:tabs>
      <w:tab w:val="center" w:pos="4680"/>
      <w:tab w:val="right" w:pos="9360"/>
    </w:tabs></w:pPr>
    <w:r><w:tab/></w:r>
    <!-- equation run, no w:position -->
    <w:r><w:tab/></w:r>
    <w:r><w:t>(</w:t></w:r>
    <w:bookmarkStart w:id="7" w:name="meqnum_01HQZ8XK7M4R"/>
    <w:r><w:fldChar w:fldCharType="begin"/></w:r>
    <w:r><w:instrText xml:space="preserve"> SEQ Equation \h </w:instrText></w:r>
    <w:r><w:fldChar w:fldCharType="separate"/></w:r>
    <w:r><w:t>1</w:t></w:r>
    <w:r><w:fldChar w:fldCharType="end"/></w:r>
    <w:bookmarkEnd w:id="7"/>
    <w:r><w:t>)</w:t></w:r>
  </w:p>
  ```

  The bookmark name is `numbering.bookmark` (default `meqnum_<core>`). A left-numbered
  layout puts the number first; a chapter prefix adds a `STYLEREF` field and separator before
  the `SEQ` field. Cross-references are standard `REF <bookmark>` fields wrapped in
  `GOTOBUTTON`/`MACROBUTTON` as Word writes them. The bookmark is what a `REF` resolves to.
- **Unnumbered:** the paragraph is centred (`w:jc w:val="center"` or a centre tab) and has
  no `SEQ` field. The equation run has no `w:position` (a lowered display run is a warning).
- Inserting a display equation makes sure it has a paragraph of its own and a paragraph after
  it for the cursor.

### PowerPoint

Equations on slides, layouts, masters and notes pages are floating shapes; PowerPoint has no
inline equation in a text flow.

**Picture shape (default):**

```xml
<p:pic>
  <p:nvPicPr>
    <p:cNvPr id="2" name="Formularly Equation eq_01HQZ8XK7M4R" descr="x equals …"/>
    <p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr>
    <p:nvPr><p:custDataLst><p:tags r:id="rIdTags"/></p:custDataLst></p:nvPr>
  </p:nvPicPr>
  <p:blipFill>
    <a:blip r:embed="rIdPng"><a:extLst><a:ext uri="{96DAC541-7B7A-43D3-8B79-37D633B846F1}">
      <asvg:svgBlip r:embed="rIdSvg"/></a:ext></a:extLst></a:blip>
    <a:stretch><a:fillRect/></a:stretch>
  </p:blipFill>
  <p:spPr>
    <a:xfrm><a:off x="2387600" y="1782763"/><a:ext cx="1223010" cy="439420"/></a:xfrm>
    <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
  </p:spPr>
</p:pic>
```

- `a:off`/`a:ext` are EMU and preserve the position and size through saves; `a:ext` equals
  `width_emu × height_emu`. Shapes inside a group (`p:grpSp`) use the group's child
  coordinate space, so the extent check is skipped for grouped shapes.
- `p:cNvPr/@name` is `Formularly Equation <id>`; `@descr` is the spoken alt text (missing alt
  text is a warning).
- The shape tags part (`ppt/tags/tagN.xml`, related from the slide with type `tags`) carries
  `FEQ_ID` = id, `FEQ_REV` = revision, `FEQ_HASH` = `hashes.payload` and optionally
  `FEQ_KIND`. Tags must match the payload; a stale `FEQ_REV` or `FEQ_HASH` is an error.
- The aspect ratio is locked (`a:picLocks noChangeAspect="1"`) so dragging a corner keeps the
  equation sharp.
- Updating in place rewrites the picture parts under the same names, keeps `a:off`, `a:ext`
  and the z-order (the shape stays where it was in `p:spTree`), and updates the tags.

**OLE frame (PowerPoint on Windows):** a `p:graphicFrame` whose `a:graphicData` has URI
`http://schemas.openxmlformats.org/presentationml/2006/ole`, containing
`mc:AlternateContent` → `mc:Choice Requires="v"` → `p:oleObj progId="Formularly.Equation"`
with `p:embed`, and `mc:Fallback` → the same `p:oleObj` with a `p:pic` fallback carrying the
PNG and SVG blips. The frame's `p:xfrm` holds the position and size; the validator checks
them against the payload and reads the fallback picture through the same media payloads.

## Validation rules

Run `python -m formularly_object validate FILE` (add `--json` for machine output) or call
`validate_package()` / `validate_payload()`. Errors mean the package or payload is not
conformant; warnings are cleanup or upgrade opportunities.

**Payload**

| Code | Severity | Rule |
|---|---|---|
| `payload.format`, `payload.version` | error | format marker and version |
| `payload.id` | error | `eq_` + 12 Crockford characters |
| `payload.rev` | error | positive integer |
| `payload.kind`, `payload.source` | error | allowed tokens |
| `payload.created`, `payload.updated`, `payload.updated_before_created` | error | timestamps |
| `payload.kind_style_mismatch` | warning | `kind` and `ast.style` differ |
| `ast.*` | error (warning for unknown types when lenient) | AST structure, roles, slots, rows, limits (100 000 nodes, 128 deep) |
| `render.*` | error / warning | required fields, positivity, `depth ≤ height`, every derived integer equals its formula, media part names |
| `payload.hash_*`, `hash.*_mismatch` | error | four hashes present, 64 lowercase hex, recomputation matches |
| `payload.too_large` | error | canonical payload over 2 MiB |
| `payload.unknown_field` | warning | unknown top-level field preserved |
| `numbering.*` | error | template, `seq_name`, bookmark, value |

**Package and carriers**

| Code | Severity | Rule |
|---|---|---|
| `package.not_zip`, `package.kind` | error | readable zip with a Word or PowerPoint main part |
| `opc.*` | error | `[Content_Types].xml` present and well formed, every part typed, relationships parse, ids unique, targets exist, every `r:embed`/`r:id` resolves |
| `opc.content_type_wrong` | error | owned parts resolve to the table above (PNG, SVG, OLE, tags, store, itemProps) |
| `png.malformed`, `png.payload_missing`, `png.crc_invalid`, `png.size_mismatch` | error | readable PNG with a payload, valid CRCs, dimensions match |
| `png.id_mirror*`, `png.rev_mirror*`, `png.baseline_mirror*`, `png.hash_mirror*` | error on mismatch, warning when absent | tEXt mirrors agree with the payload |
| `svg.malformed`, `svg.payload_missing`, `svg.size_mismatch` | error | readable SVG with a payload and matching size |
| `svg.desc_missing` | warning | no `<desc>` accessible text |
| `ole.payload_missing` | error | embedded object has no readable payload |
| `ole.progid_missing`, `ole.multiple_payloads`, `emf.payload_missing` | warning | OLE/EMF housekeeping |
| `payload.carrier_mismatch` | error | two carriers hold different payloads for one id |
| `store.malformed`, `store.payload_invalid`, `store.payload_missing`, `store.attribute_mismatch`, `store.hash_mismatch` | error | customXml store consistency |
| `store.orphan_record`, `store.unlinked`, `store.item_props_*`, `store.legacy_record`, `store.legacy_no_ast` | warning | store housekeeping and 0.2 upgrades |
| `xml.malformed` | error | story XML is well formed |

**Anchors**

| Code | Severity | Rule |
|---|---|---|
| `identity.part_name_mismatch` | error | `eqe_<id>.*` part name carries the payload id |
| `identity.duplicate_anchor` | error | one id anchored more than once (rekey the copy) |
| `identity.orphan_payload` | warning | stored payload without an anchor |
| `anchor.missing_payload`, `anchor.payload_missing` | error | anchor or OLE object has no payload anywhere |
| `anchor.payload_conflict` | error | one anchor references pictures with different ids |
| `anchor.baseline_missing`, `anchor.baseline_mismatch` | error | inline `w:position` equals `baseline_half_points` |
| `anchor.display_lowered` | warning | display run carries a non-zero `w:position` |
| `anchor.orig_size_mismatch` | error | `w:dxaOrig`/`w:dyaOrig` equal width/height twips |
| `anchor.vml_size_mismatch` | error | VML `width`/`height` equal the payload in points |
| `anchor.extent_mismatch`, `anchor.extent_missing` | error / warning | `wp:extent` or `a:ext` equals width/height EMU |
| `anchor.display_tabs_missing` | error | numbered display paragraph has centre and right tabs at the computed positions (±2 twips) |
| `anchor.seq_field_missing` | error | numbered display paragraph has `SEQ <seq_name>` |
| `anchor.number_bookmark_missing` | error | numbered display paragraph has its `meqnum_` bookmark |
| `anchor.display_not_centred` | warning | unnumbered display paragraph is neither centred nor centre-tabbed |
| `anchor.locked_control` | error | owned object sits in a locked content control |
| `anchor.contains_omml` | error | owned anchor contains `m:oMath`/`a14:m` (the host's editor would open) |
| `anchor.legacy_tag` | warning | legacy `meq:` tag; rewrite as `eqe:v1:<id>` |
| `anchor.no_picture` | warning | identity wrapper contains no Formularly picture |
| `ppt.identity_conflict`, `ppt.shape_name_mismatch` | error | shape name, tags and picture identity agree |
| `ppt.tag_rev_mismatch`, `ppt.tag_hash_mismatch` | error | tags match revision and payload hash |
| `ppt.tag_missing`, `ppt.alt_text_missing` | warning | shape tags carry an id; alt text present |
| `word.compatibility_mode` | warning | `compatibilityMode` 15 in `word/settings.xml` |

The report also counts legacy OMML units (`stats.legacy_omml`), foreign OLE objects
(`stats.foreign_ole`), legacy tags, locked controls and carriers per kind, which is the input
for document-wide conversion and cleanup.

## Reconciliation and round-trip

1. **Insert.** The editor builds the payload from the AST, renders SVG and PNG, embeds the
   payload in both, writes the package parts, the anchor and the customXml record, and stamps
   the tags and alt text.
2. **Save in Word or PowerPoint.** The host rewrites run properties, rel ids and revision
   markers. The picture bytes and the customXml record are untouched, so `hashes.payload` and
   `hashes.semantic` still verify. Reconciliation reports `identical` (or `format_only` if the
   host changed a colour or size), never `external_edit`.
3. **Reopen days later or on another machine.** The picture payload restores the AST, id,
   revision and geometry with no loss. Everything needed is inside the picture, so the
   equation survives being copied to a document that has never seen the customXml store.
4. **Edit.** The editor loads the payload, the user edits, `rev` increases, the picture and
   every carrier are rewritten with the new canonical bytes. `adopt_live(stored, live)`
   implements the external-edit path: keep the id, take the live AST, bump `rev`, set
   `source`, refresh `updated`.
5. **Copy/paste.** A pasted copy goes through `rekey` / `retarget_copy`: new id, `rev` 1,
   `source` `clipboard`, media part names for the destination host, timestamps refreshed. The
   original keeps its identity when both remain in one package; the validator reports
   `identity.duplicate_anchor` otherwise.
6. **Cleanup.** Payloads without anchors (`identity.orphan_payload`), store records without
   pictures (`store.orphan_record`) and media without references are warnings a reconciler
   can delete. `source: "orphan"` marks a payload recovered from a picture whose store record
   was lost.

## Legacy documents and Convert to Word equation

- **0.1/0.2 documents** store equations as native OMML with a `meq:` content-control tag or a
  `urn:openmath:eq:1` customXml store. Opening such a document converts each OMML unit to the
  editor AST, builds a payload with `source: "legacy-omml"`, `rev` 1, renders it, and writes
  the own object; the legacy record is upgraded on read. The validator counts unconverted OMML
  (`stats.legacy_omml`) so a batch pass can find it.
- **Convert to Word equation** is an explicit command, never the default. It writes a plain
  OMML equation (`m:oMathPara` for display, `m:oMath` inline) replacing the owned object and
  removes the owned parts and record for that id. The AST is kept in the document's editor
  history so the conversion can be undone; the object id is retired, not reused.
- **Foreign equations** (Word OMML not created by Formularly, `Equation.DSMT4` objects of other editors, old
  Microsoft Equation objects) are not claimed by the validator: they are counted
  (`stats.legacy_omml`, `stats.foreign_ole`) and left untouched until the user converts them
  or the document's conversion pass adopts them.

## Versioning

- The payload version is the integer `version` (currently 1); incompatible changes bump it
  and the schema id `urn:formularly:equation:schema:1`.
- Identity tags carry their own version segment (`eqe:v1:<id>`). A future payload version uses
  a new segment so old readers can tell the object is newer rather than misreading it.
- Unknown payload fields are preserved; unknown node types are preserved by the editor as
  opaque nodes and reported as warnings.
- New optional fields are added without changing existing hashes: the hashes cover the whole
  payload, so adding a field always requires re-stamping, which writers do as part of saving.

## Worked example

`docs/example-payload.json` holds this payload (the inline quadratic formula at 12 pt,
600 dpi). In documents it is serialised as canonical JSON: 2037 bytes, keys sorted, no
whitespace.

```json
{
  "format": "formularly-equation",
  "version": 1,
  "id": "eq_01HQZ8XK7M4R",
  "rev": 1,
  "kind": "inline",
  "source": "editor",
  "created": "2026-03-14T09:26:53Z",
  "updated": "2026-03-14T09:26:53Z",
  "ast": {
    "version": 1,
    "type": "math",
    "style": "inline",
    "children": [
      {
        "type": "char",
        "value": "x",
        "role": "variable"
      },
      {
        "type": "char",
        "value": "=",
        "role": "relation"
      },
      {
        "type": "template",
        "template": "frac",
        "props": {},
        "slots": [
          [
            {
              "type": "char",
              "value": "-",
              "role": "operator"
            },
            {
              "type": "char",
              "value": "b",
              "role": "variable"
            },
            {
              "type": "char",
              "value": "±",
              "role": "operator"
            },
            {
              "type": "template",
              "template": "root",
              "props": {
                "index": false
              },
              "slots": [
                [
                  {
                    "type": "char",
                    "value": "b",
                    "role": "variable"
                  },
                  {
                    "type": "template",
                    "template": "scripts",
                    "props": {
                      "hasSup": true,
                      "hasSub": false
                    },
                    "slots": [
                      [
                        {
                          "type": "char",
                          "value": "b",
                          "role": "variable"
                        }
                      ],
                      [],
                      [
                        {
                          "type": "char",
                          "value": "2",
                          "role": "number"
                        }
                      ]
                    ]
                  },
                  {
                    "type": "char",
                    "value": "-",
                    "role": "operator"
                  },
                  {
                    "type": "char",
                    "value": "4",
                    "role": "number"
                  },
                  {
                    "type": "char",
                    "value": "a",
                    "role": "variable"
                  },
                  {
                    "type": "char",
                    "value": "c",
                    "role": "variable"
                  }
                ]
              ]
            }
          ],
          [
            {
              "type": "char",
              "value": "2",
              "role": "number"
            },
            {
              "type": "char",
              "value": "a",
              "role": "variable"
            }
          ]
        ]
      }
    ]
  },
  "latex": "x = \\frac{-b \\pm \\sqrt{b^2 - 4ac}}{2a}",
  "render": {
    "font_size_pt": 12.0,
    "width_pt": 96.3,
    "height_pt": 34.6,
    "depth_pt": 12.0,
    "width_twips": 1926,
    "height_twips": 692,
    "depth_twips": 240,
    "width_emu": 1223010,
    "height_emu": 439420,
    "depth_emu": 152400,
    "baseline_half_points": -24,
    "dpi": 600,
    "pixel_width": 803,
    "pixel_height": 288,
    "color": "#000000",
    "media": {
      "png": "word/media/eqe_eq_01HQZ8XK7M4R.png",
      "svg": "word/media/eqe_eq_01HQZ8XK7M4R.svg"
    }
  },
  "metadata": {
    "title": "Quadratic formula",
    "alt": "x equals negative b plus or minus the square root of b squared minus 4 a c, over 2 a",
    "lang": "en",
    "generator": "Formularly 0.4.0.1"
  },
  "hashes": {
    "ast": "591a014a70ac5b76956ad5069b446902e0f1dde71eba051d61ab8e80411d3370",
    "semantic": "d88fb5940f3139b6084cd3c9182f96b7ece2c14ebed170eb16f3b7244e4131cc",
    "format": "5df6c14cb762bae12236c9a356d98a97aa73935dcc7cb2a76040d1f8c4bf23bc",
    "payload": "550f1b8e28e7a1c1eca39824321971c1332c0ff455da59281084619ddf912b9b"
  }
}
```

(The formatted copy above abbreviates whitespace; the canonical bytes are what the hashes
cover.)

Anchor values for this payload:

| Anchor value | Value |
|---|---|
| `w:position` | `-24` |
| `w:dxaOrig`, `w:dyaOrig` | `1926`, `692` |
| VML style | `width:96.3pt;height:34.6pt` |
| `wp:extent` / `a:ext` | `cx="1223010" cy="439420"` |
| PNG pixel size | 803 × 288 |
| PowerPoint shape name | `Formularly Equation eq_01HQZ8XK7M4R` |
| Content-control tag | `eqe:v1:eq_01HQZ8XK7M4R` |
| Bookmarks | `meq_eq_01HQZ8XK7M4R`, `meqnum_01HQZ8XK7M4R` |

## Reference implementation

| Module | Responsibility |
|---|---|
| `formularly_object/constants.py` | names, ids, part names, content types, relationship types, limits |
| `formularly_object/canonical.py` | canonical JSON and the four hashes |
| `formularly_object/ast_schema.py` | AST structural validation and statistics |
| `formularly_object/model.py` | `EquationObject`, render derivations, payload validation, `reconcile`, `adopt_live`, `rekey` |
| `formularly_object/anchors.py` | identity grammar, unit conversions, tab positions, anchor expectations |
| `formularly_object/containers.py` | PNG chunk codec, SVG metadata, customXml store, blob finder |
| `formularly_object/parts.py` | the parts/content-types/relationships plan for writers |
| `formularly_object/package.py` | `scan_package` / `validate_package` over a zip archive |
| `formularly_object/cli.py` | `validate`, `inspect`, `payload`, `check-payload` commands |

The package is pure standard library and imports nothing from the editor, so it can be
dropped into `equation_editor/eqbridge/` unchanged.

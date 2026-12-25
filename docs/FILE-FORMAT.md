# File formats

Formularly 0.4.1.0 stores own equations in `.docx`/`.pptx` packages and uses `.eqe` JSON for single equations and collections. Legacy 0.1/0.2 packages (native OMML + `customXml` `urn:openmath:eq:1` store) are read and converted on open, and legacy `Equation.DSMT4` objects of other editors (MTEF v5) are converted to own equations; the optional **Convert to Word equation** command writes native OMML back.

## Own equation payload (`formularly-equation`)

Canonical JSON (sorted keys, no insignificant whitespace, UTF-8, NaN and Infinity rejected) with these fields:

| Field | Meaning |
|---|---|
| `format`, `format_version` | `formularly-equation`, `1` (picture payloads also carry `schema`: `formularly.equation.picture/1`, `format: formularly-equation`) |
| `id`, `rev`, `kind` | stable `eq_` + 12 Crockford base32 id, monotonic revision, `inline` or `display` |
| `source`, `created`, `updated` | origin (`editor`, `word`, `pptx`, `clipboard`, `legacy-omml`, `import` …) and UTC timestamps |
| `ast` | lossless editor AST (same schema as `app/js/core/ast.js`; `version: 1`) |
| `latex`, `style`, `numbering` | linearisation, presentation style, display numbering/cross-reference data |
| `render` | size/baseline measurements in points and derived OOXML numbers (`width_pt`, `height_pt`, `depth_pt`, `baseline_pt`, `baseline_from_top_pt`, `dpi`, `px_width/height`, `baseline_half_points`, `width_twips/height_twips`, `width_emu/height_emu`, `baseline_record_16ths`, `position_halfpoints`) |
| `metadata` | `title`, `alt`, `description`, `lang` |
| `anchor`, `assets`, `extra` | package anchor, asset pointers and document metadata; unknown top-level fields are preserved |
| `semantic_hash`, `format_hash` | record hashes: semantic ignores presentation-only attributes; format covers colour/size/DPI/presentation props |
| `hashes` / `sha256` | `{ast, semantic, format, payload}` or a single payload seal over the canonical body without the seal |
| `ast_sha256` | AST digest carried by picture payloads and object records |

Validation rules (see [FORMULARLY-EQUATION-OBJECT.md](FORMULARLY-EQUATION-OBJECT.md) and [EQUATION-PICTURES.md](EQUATION-PICTURES.md)): `sha256`/`hashes.payload` must match the canonical body; `ast_sha256` must match `ast`; pixel dimensions must equal `width_pt / 72 × dpi` (to the nearest pixel); `baseline_from_top_pt + depth_pt == height_pt`; OOXML twips/EMU/half-points derive from point sizes (twips ×20, EMU ×12700, half-points ×2); content controls never hold own equations, and own anchors contain no native OMML or `a14:m`.

## Carriers

Every carrier stores the same canonical UTF-8 payload bytes. A package may use more than one; when several exist they must agree.

### OLE compound file

`word/embeddings/eqe_<id>.bin` (Word) or `ppt/embeddings/eqe_<id>.bin` (PowerPoint; `oleObjectN.bin` when written by Office). The container is a standard Compound File Binary file (CFB v3 with 512-byte sectors, written by default; v4 with 4096-byte sectors is supported; FAT/DIFAT/miniFAT chains and a red-black directory). The root storage CLSID is `{14209B92-0A1B-571E-AF61-84383679BB38}` (UUIDv5 of `https://formularly.app/clsid/Formularly.Equation`). Streams:

| Stream | Size | Content |
|---|---|---|
| `\x01CompObj` | 121 bytes | OLE class header: version `0x0001`, byte order `0xFFFE`, OS version `0x00000A03`, class identifier, ANSI user type `Formularly Equation\0`, ANSI clipboard format `Formularly Equation Data\0`, program identifier `Formularly.Equation\0`, Unicode marker `0x71B239F4` and zero Unicode lengths |
| `\x01Ole` | 20 bytes | OLE object stream: version `0x02000001`, flags `0x00000008` (embedded; bit 0 marks a linked object), 12 reserved zero bytes |
| `\x03ObjInfo` | 6 bytes | Word's ODT structure: `00 00 03 00 04 00` (persist flags `0x0000`, clipboard format `0x0003` metafile/picture, `0x0004` queried EMF) |
| `Formularly Equation` | variable | UTF-8 canonical JSON payload, nothing else (the exact bytes are deterministic for a given record) |
| `Formularly Preview` | variable | Copy of the preview picture bytes; `render.preview_sha256` is the lower-case SHA-256 of these bytes |

Readers accept the Office variants (PowerPoint's `\x01Ole` flags `0`, its `\x02OlePres000` stream in place of `\x03ObjInfo`, and directory trees that are ordered but not perfectly black-balanced) and report structural problems instead of silently accepting damaged objects. The writer emits strictly balanced trees and the complete stream set. Command line: `formularly inspect` / `formularly validate` over packages; the Rust implementation is `native/crates/formularly-ole`.

### WMF vector picture

The placeable Windows Metafile that Word and PowerPoint display and print on Windows. The placeable header stores the picture bounds and extent in 1/32-point units (2305 units per inch): for example 3072 × 1120 units = 96 × 35 pt. Records draw the equation with pens and brushes as real vector graphics: `MOVETO`/`LINETO`, `POLYGON`/`POLYLINE` and `POLYBEZIER` (and optionally `EXTTEXTOUT`); all glyphs are outlines, so the picture stays sharp at every zoom and in print and does not depend on installed fonts. At the start is a **Formularly comment record** (GDI escape 15): the signature `Formularly`, the baseline above the bottom of the picture in 1/16 pt, and a complete copy of the canonical JSON payload. The record order is fixed and the output contains no timestamps or session data, so the same equation produces byte-identical WMF files. A picture pasted or copied on its own can therefore be recognised and turned back into an editable equation.

### EMF vector picture

The Enhanced Metafile equivalent used by the native writer (`native/crates/formularly-picture`): `EMR_HEADER` (bounds and frame), pen/brush creation records (`EMR_EXTCREATEPEN`, `EMR_CREATEBRUSHINDIRECT`/`EMR_EXTCREATBRUSH`), `EMR_MOVETOEX`, `EMR_LINETO`, `EMR_POLYGON16`/`EMR_POLYGON`, `EMR_POLYLINE16`/`EMR_POLYLINE`, `EMR_POLYBEZIERTO16`, optionally `EMR_EXTTEXTOUTW`, an `EMR_COMMENT` record carrying the same Formularly data (baseline in 1/16 pt + canonical JSON payload), and `EMR_EOF`. Records are 4-byte aligned as the EMF format dictates and the output is deterministic. Both metafiles record the baseline in 1/16 pt, the same value `w:position` derives from (`w:position = −baseline / 2` half-points).

### PNG picture

A normal RGBA image at the payload's pixel size with text chunks written before `IEND`, fixed chunk order, filter 0 and no timestamps:

| Chunk | Keyword | Text |
|---|---|---|
| `iTXt` | `formularly.equation` | the canonical payload JSON, UTF-8, uncompressed (flag 0, method 0, empty language and translated keyword) |
| `tEXt` | `formularly.metrics` | compact JSON with width/height/baseline in points, twips, EMU and baseline 1/16 pt |
| `tEXt` | `Software` | `Formularly 0.4.1.0` |

Chunk CRCs are valid; the IHDR dimensions match the payload's pixel size. Earlier releases wrote the payload under the `Formularly` iTXt keyword with `Formularly-ID`, `Formularly-Rev`, `Formularly-Baseline` and `Formularly-Hash` tEXt mirrors; readers accept both forms and prefer the newer keywords. The picture pipeline (`native/crates/formularly-picture`) renders the SVG with resvg/tiny-skia; PNG output is deterministic for the same input.

### SVG picture

Formularly's vector output with `width` and `height` in points, `viewBox` in the same units, `<title>`/`<desc>` for accessibility, and one child directly under `<svg>`:

```xml
<metadata id="formularly-equation" data-format="formularly-equation">{canonical payload JSON, XML-escaped}</metadata>
```

and `data-formularly-id`, `data-formularly-rev` and `data-formularly-kind` attributes. Every glyph is an outline path (no live text, no font dependency); the drawing is never rewritten when only the payload changes. The SVG width and height equal `render.width_pt`/`height_pt` within 0.1 pt.

### customXml store

One package-level part mirrors all equations in a package:

```xml
<feq:equations xmlns:feq="urn:formularly:equation:1" version="1" generator="Formularly 0.4.1.0">
  <feq:config><![CDATA[{"numbering":{"template":"({n})"}}]]></feq:config>
  <feq:equation id="eq_01HQZ8XK7M4R" rev="1" kind="inline" source="editor"
                hash="b3a1ed124e046d8eb7eebef5c2d6559bce9951f648d2bc7788e7f4e085b717a5">
    <feq:payload><![CDATA[{ … canonical payload … }]]></feq:payload>
  </feq:equation>
</feq:equations>
```

Records are sorted by id; the `id`, `rev`, `kind`, `source` and `hash` attributes repeat payload fields and must agree with the payload. The part has a companion `customXml/itemPropsN.xml` (`ds:datastoreItem` with a GUID `itemID` and a `ds:schemaRef` for `urn:formularly:equation:1`) and a `customXmlProps` relationship; the store is related from `word/document.xml` (Word) or `ppt/presentation.xml` (PowerPoint) with type `…/relationships/customXml`. The 0.2 store in namespace `urn:openmath:eq:1` (`<meq:equations>`) is read and upgraded on load, keeping id, revision, AST, LaTeX, style, numbering and timestamps.

## Word anchors

**Inline:** one run of its own containing `w:rPr/w:position` (half-points, negative lowers) and either `w:object` or a DrawingML picture:

```xml
<w:r>
  <w:rPr><w:position w:val="-24"/></w:rPr>
  <w:object w:dxaOrig="1926" w:dyaOrig="692">
    <v:shapetype id="_x0000_t75" …/>
    <v:shape id="_x0000_i1025" type="#_x0000_t75" style="width:96.3pt;height:34.6pt" o:ole="">
      <v:imagedata r:id="rId4" o:title=""/>
    </v:shape>
    <o:OLEObject Type="Embed" ProgID="Formularly.Equation" ShapeID="_x0000_i1025"
                 DrawAspect="Content" ObjectID="_1834567890" r:id="rId5"/>
  </w:object>
</w:r>
```

`w:dxaOrig`/`w:dyaOrig` are `width_twips`/`height_twips` (twips); the VML `style` holds the displayed size in points; `v:imagedata r:id` points at the vector picture (`word/media/eqe_<id>.emf` or `.wmf`, or an SVG/PNG carrier) and `o:OLEObject r:id` at `word/embeddings/eqe_<id>.bin`. `ShapeID` matches the `v:shape` id; `w:position w:val` is the negative of twice the depth in points (the nearest whole half-point) and puts the maths baseline on the text baseline. No content control wraps the equation and the anchor contains no `m:oMath`. The DrawingML profile (used on hosts and readers that prefer SVG) carries `wp:inline` with `wp:extent`/`a:ext` in EMU (12700 per point), the PNG fallback blip and an `asvg:svgBlip` extension (`{96DAC541-7B7A-43D3-8B79-37D633B846F1}`).

**Display:** own paragraph. Unnumbered display equations are centred (`w:jc w:val="center"` or a centre tab) and carry no `w:position`. Numbered equations use `w:tabs` with a centre stop at half the text width and a right stop at the text width, computed from `w:pgSz` minus `w:pgMar` margins (default 12240 − 1440 − 1440 = 9360 twips, centre 4680, right 9360) or from the table-cell width minus cell margins; the line is `TAB equation TAB (number)` with a `SEQ <seq_name> \h` field inside the `meqnum_<core>` bookmark (default template `({n})`, left-numbered layout puts the number first, chapter prefixes add a `STYLEREF` field). Cross-references are standard `REF <bookmark>` fields wrapped in `GOTOBUTTON`/`MACROBUTTON`; renumbering and formatting refresh cached field results and bookmarks.

**Package parts and content types (Word):**

| Part | Content type |
|---|---|
| `word/media/eqe_<id>.emf` / `.wmf` | `image/x-emf` / `image/x-wmf` |
| `word/media/eqe_<id>.svg` / `.png` | `image/svg+xml` / `image/png` |
| `word/embeddings/eqe_<id>.bin` | `application/vnd.openxmlformats-officedocument.oleObject` |
| `customXml/itemN.xml` | `application/xml` |
| `customXml/itemPropsN.xml` | `application/vnd.openxmlformats-officedocument.customXmlProperties+xml` |

Relationships (namespace `http://schemas.openxmlformats.org/officeDocument/2006/relationships/`): `oleObject` and `image` from the document/story part to the embedding and picture (`embeddings/eqe_<id>.bin`, `media/eqe_<id>.emf` relative to `word/document.xml`), `customXml` and `customXmlProps` for the store. `word/settings.xml` sets `w:compat/w:compatSetting w:name="compatibilityMode" w:val="15"`.

## PowerPoint anchors

Equations on slides, layouts, masters and notes pages are floating `p:graphicFrame` shapes:

```xml
<p:graphicFrame>
  <p:nvGraphicFramePr>
    <p:cNvPr id="2" name="Formularly Equation eq_01HQZ8XK7M4R" descr="…"/>
    <p:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect="1"/></p:cNvGraphicFramePr>
    <p:nvPr><p:custDataLst><p:tags r:id="rIdTags"/></p:custDataLst></p:nvPr>
  </p:nvGraphicFramePr>
  <p:xfrm><a:off x="2387600" y="1782763"/><a:ext cx="1223010" cy="439420"/></p:xfrm>
  <a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/presentationml/2006/ole">
    <mc:AlternateContent>
      <mc:Choice Requires="v">
        <p:oleObj name="Formularly Equation" r:id="rId2" imgW="1223010" imgH="439420"
                  progId="Formularly.Equation"><p:embed/></p:oleObj>
      </mc:Choice>
      <mc:Fallback>
        <p:oleObj name="Formularly Equation" r:id="rId2" imgW="1223010" imgH="439420"
                  progId="Formularly.Equation">
          <p:embed/>
          <p:pic> … <a:blip r:embed="rId3"/> … </p:pic>
        </p:oleObj>
      </mc:Fallback>
    </mc:AlternateContent>
  </a:graphicData></a:graphic>
</p:graphicFrame>
```

`a:off`/`a:ext` and `imgW`/`imgH` are EMU (12700 per point) and give the position and size; the fallback `p:pic` shows the same vector picture as the `p:oleObj` frame. The `oleObject` relationship points at `../embeddings/eqe_<id>.bin` and the `image` relationship at `../media/eqe_<id>.emf` (or `.wmf`/`.svg`/`.png`); content types are the same as for Word under `ppt/`. Shape tags in `ppt/tags/tagN.xml` (relationship type `…/relationships/tags`) carry `FEQ_ID`, `FEQ_REV`, `FEQ_HASH` and optionally `FEQ_KIND`; `p:cNvPr/@name` is `Formularly Equation <id>` and `@descr` is the alt text. The equation number is literal text `({n})` from the numbering template beside the frame — never a raw field code, so a numbered slide shows `(1)`, `(2)`, … Updating an equation in place rewrites the object and picture parts under the same names and keeps the frame geometry, z-order and relationship ids. No plain picture-only anchor is written for a new equation, and no `a14:m`/OMML is produced by default.

## Legacy documents and conversion

* **OMML (0.1/0.2 and plain Word/PowerPoint equations).** The scanner finds `m:oMath`/`m:oMathPara` and `a14:m` units in every story (body, headers, footers, footnotes, tables, text boxes) and on slides, converts them to the editor AST and writes own equations with `source: "legacy-omml"`, revision 1. Grouping is preserved: the relation after an operator stays outside the operator body (`\int_{-\infty}^{\infty} e^{-x^2}\,dx = \sqrt{\pi}`, `\sum_{n=1}^{\infty} \frac{1}{n^2} = \frac{\pi^2}{6}`), `\mathrm{det}(A)` parses as a function application, and chemistry stays `\ce{…}` (for example `\ce{2H2 + O2 ->[ignition] 2H2O}`). Legacy `meq:<id>` and `eqe:v1:<id>` content-control tags are read as legacy anchors and removed when the equation is rewritten as an own object; 0.2 stores are upgraded. Unconvertible constructs are reported.
* **`Equation.DSMT4` (other editors).** The embedded object's `Equation Native` stream starts with a 28-byte header (header size 2, version `0x00020000`, clipboard format number 2 — assigned at run time and never relied on, MTEF size 4, 16 reserved bytes) followed by MTEF v5 data (version 5, platform 1, product 0, product version, application key `DSMT6`, font/encoding/preference records, equation records). The WMF picture of such an equation also holds an `AppsMFCC` comment record with a complete copy of the MTEF data and a second comment with the baseline in 1/16 pt. The converter reads the MTEF from the object stream or from the WMF comment and writes a Formularly own equation (`Formularly.Equation` object, EMF/WMF picture, canonical payload); foreign objects without readable MTEF are reported and left untouched.
* **Convert to Word equation.** Explicit command only (`formularly to-word-equations FILE --id eq_… --out word.docx`): writes a plain OMML equation (`m:oMathPara` for display, `m:oMath` inline), removes that equation's own parts and store record, and keeps the AST in editor history so the change can be undone. Other equations in the document are untouched.

## `.eqe` and other single-equation files

`.eqe` is UTF-8 JSON `{format: "equation-editor", version: 1, title, description, latex, ast, …}`; `.tex`, `.mml`/MathML XML, SVG/PNG/WMF/EMF pictures with the embedded payload, and clipboard flavours (MIME JSON, CF_HTML with `data-formularly-equation`, RTF with `{\*\formularly …}` plus `\pict\pngblip`, SVG/PNG metadata) are accepted by the editor and interchange modules. See [CLIPBOARD-FORMAT.md](CLIPBOARD-FORMAT.md).

## Data files and versions

The product version is `0.4.1.0` (Rust crates use the semver `0.4.1` with `PRODUCT_VERSION = "0.4.1.0"` in `formularly-core`). Data-file **format** versions are independent and unchanged: element data `1.0.0`/schema `1`, `equations/symbols/templates` JSON `version: 1`, session-parity `version: 1`, identify/AST `1`/`1.0`, MCP protocol `2025-06-18` (plus earlier supported versions), handwriting protocol `2025-06-18`, example `.eqe` format version `1`. The canonical atomic-weight table is `data/atomic_weights.json`; periodic-table and elements views are generated from `app/data/elements.json` (see [DATA-NOTES.md](DATA-NOTES.md), [PERIODIC_TABLE_DATA_NOTICE.md](PERIODIC_TABLE_DATA_NOTICE.md)).

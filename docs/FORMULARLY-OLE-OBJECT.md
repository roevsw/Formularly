# Formularly equation objects in Word and PowerPoint

A Formularly equation inside a `.docx` or `.pptx` package is an embedded OLE
object of class `Formularly.Equation`. The document holds two things side by
side:

1. a **picture** drawn by Formularly (PNG, SVG, WMF or EMF), which Word and
   PowerPoint display and print;
2. a **compound file** (`*.bin`) holding Formularly's own lossless data: the
   JSON equation record with its AST, metadata, revision, hashes, timestamps
   and measured render geometry, plus a copy of the preview picture.

Word and PowerPoint never interpret the mathematics. They show the picture,
and a double-click asks the operating system to start the server registered for
`Formularly.Equation` and hand it the compound file. No OMML is written for a
Formularly object, so Word's and PowerPoint's equation editors never open for
it. Anyone without Formularly still sees and prints the picture.

## 1. Class identity

| Name | Value |
| --- | --- |
| Programmatic identifier | `Formularly.Equation` |
| Class identifier (root storage CLSID) | `{14209B92-0A1B-571E-AF61-84383679BB38}` |
| Display name (CompObj user type) | `Formularly Equation` |
| Clipboard format (CompObj) | `Formularly Equation Data` |
| OLE stream program identifier | stored in the third CompObj string |
| Equation stream | `Formularly Equation` |
| Preview stream | `Formularly Preview` |
| OLE plumbing streams | `\x01CompObj`, `\x01Ole`, `\x03ObjInfo` |

The identifiers are Formularly's own. Nothing from any third-party equation
editor is used or required.

## 2. Compound file layout

The object is a standard Compound File Binary container ([MS-CFB]). Version 3
(512-byte sectors) is written by default; version 4 (4096-byte sectors) is
supported by both reader and writer. Streams smaller than 4096 bytes live in
the mini stream; larger streams use regular FAT chains; files with more than
109 FAT sectors use a DIFAT chain. The directory is a valid red-black tree
ordered by name length and then by upper-cased UTF-16 code units.

| Stream | Size | Content |
| --- | --- | --- |
| `\x01CompObj` | 121 bytes | OLE class header, display name, clipboard format, program identifier |
| `\x01Ole` | 20 bytes | OLE object stream: version `0x02000001`, flags, reserved zeroes |
| `\x03ObjInfo` | 6 bytes | Word's ODT structure: persist flags and presentation format |
| `Formularly Equation` | variable | UTF-8 canonical JSON equation record |
| `Formularly Preview` | variable | The preview picture bytes (optional) |

The root storage CLSID is `{14209B92-0A1B-571E-AF61-84383679BB38}`.

### 2.1 `\x01CompObj`

The layout is the one Office writes for embedded objects ([MS-OLEDS]):

| Offset | Size | Field |
| --- | --- | --- |
| 0 | 2 | Version = `0x0001` |
| 2 | 2 | Byte order = `0xFFFE` |
| 4 | 4 | OS version = `0x00000A03` (Windows) |
| 8 | 4 | Reserved = `0xFFFFFFFF` |
| 12 | 16 | Class identifier (little-endian GUID) |
| 28 | 4 + n | ANSI user type (`Formularly Equation\0`, length includes the terminator) |
| ... | 4 + n | ANSI clipboard format (`Formularly Equation Data\0`) |
| ... | 4 + n | Program identifier (`Formularly.Equation\0`) in the reserved string slot |
| ... | 4 | Unicode marker `0x71B239F4` |
| ... | 4 | Unicode user type length (0) |
| ... | 4 | Unicode clipboard format length (0) |
| ... | 4 | Reserved2 length (0) |

The decoder also accepts non-empty UTF-16 user type and clipboard format
strings after the marker and prefers them over the ANSI values.

### 2.2 `\x01Ole`

20 bytes: `struct.pack("<II", 0x02000001, 0x00000008) + 12 zero bytes`. Bit 0
of the flags word marks a linked object. Word writes `0x00000008` for an
embedded object; PowerPoint writes `0x00000000` for the same embedded object,
so readers test bit 0 rather than requiring the exact value.

### 2.3 `\x03ObjInfo`

Six bytes: ODTPersist1 (2 bytes, `0x0000`), clipboard format `cf` (2 bytes),
ODTPersist2 (2 bytes, `0x0004`, "queried EMF"). `cf = 0x0003` is a
metafile/picture presentation and `0x0004` is a bitmap; the writer defaults to
`0x0003`, matching objects Word produces, and exposes the value as
`objinfo_cf` for callers that present bitmaps. PowerPoint's own embedded
objects replace this stream with `\x02OlePres000`; readers must not require
`\x03ObjInfo`.

### 2.4 `Formularly Equation`

The stream is the UTF-8 encoding of the canonical JSON payload: keys sorted,
separators `,` and `:` without spaces, non-ASCII characters kept as UTF-8,
NaN and Infinity rejected. The exact bytes are deterministic for a given
record, so unchanged equations produce identical objects.

| Field | Type | Meaning |
| --- | --- | --- |
| `format` | string | Always `formularly-equation` |
| `format_version` | integer | `1` |
| `id` | string | Equation identity (`eq_` plus 12 Crockford base32 characters) |
| `kind` | string | `inline` or `display` |
| `rev` | integer | Revision, incremented on every edit (`>= 1`) |
| `ast` | object | Lossless Formularly AST (authoritative) |
| `latex` | string or null | Derived LaTeX convenience text |
| `style` | object | Style and size settings |
| `numbering` | object or null | Equation number settings |
| `source` | string | `editor`, `word`, `pptx`, `import` or `orphan` |
| `semantic_hash` | string | Hash of the semantic content |
| `format_hash` | string | Hash of the formatted rendering |
| `created` / `updated` | string | UTC timestamps |
| `anchor` | object | Optional document-side anchor record |
| `assets` | object | Optional auxiliary assets |
| `extra` | object | Optional caller data |
| `render` | object | Measured geometry and preview digest |

The `render` block carries:

| Field | Meaning |
| --- | --- |
| `width_pt`, `height_pt` | Displayed picture size in points |
| `baseline_pt` | Distance from the bottom of the picture to the text baseline |
| `preview` | `png`, `svg`, `wmf`, `emf`, ... (sniffed from the bytes when not given) |
| `preview_sha256` | Lower-case SHA-256 hex digest of `Formularly Preview` |
| `preview_bytes` | Byte length of the preview |
| `width_px`, `height_px`, `dpi` | Optional raster details |

Render blocks produced by the picture layer (`depth_pt`,
`baseline_from_top_pt`, `baseline_record_16ths`, `position_halfpoints`,
`width_em`, `height_em`, `depth_em`, `font_size_pt`, `px_width`, `px_height`,
twips and EMU values, engine name) are preserved unchanged. The baseline is
read from `baseline_pt`, from `depth_pt` (the same distance below the maths
baseline), or derived as `height_pt - baseline_from_top_pt`.

`baseline_pt` follows the convention used by Word's inline lowering: an inline
equation is lowered by `baseline_pt`; it is non-negative and must not exceed
`height_pt` (a 0.01 pt rounding tolerance is accepted).

Example payload:

```json
{
  "format": "formularly-equation",
  "format_version": 1,
  "id": "eq_01J9Z8K3M4N5P6Q7R8S9T0V1W2",
  "kind": "inline",
  "rev": 3,
  "ast": {"version": 1, "type": "math", "children": []},
  "latex": "x = \\frac{-b \\pm \\sqrt{b^2-4ac}}{2a}",
  "source": "editor",
  "semantic_hash": "…",
  "format_hash": "…",
  "created": "2026-01-01T00:00:00Z",
  "updated": "2026-01-02T00:00:00Z",
  "render": {"width_pt": 96.3, "height_pt": 34.6, "baseline_pt": 12.0,
             "preview": "png", "preview_sha256": "…", "preview_bytes": 5129}
}
```

### 2.5 `Formularly Preview`

A second copy of the picture bytes so the embedded object alone is enough to
redraw the equation. Its SHA-256 digest must match `render.preview_sha256`
when the stream is present. The picture stored as a media part next to the
object is what Word and PowerPoint display.

## 3. Package parts and relationships

| Host | Object part | Preview part | Source part |
| --- | --- | --- | --- |
| Word | `word/embeddings/formularlyObject{n}.bin` | `word/media/formularlyEq{n}.{ext}` | `word/document.xml` (or header/footer/notes part) |
| PowerPoint | `ppt/embeddings/formularlyObject{n}.bin` | `ppt/media/formularlyEq{n}.{ext}` | `ppt/slides/slide{m}.xml` (or layout/master/notes part) |

Content types:

- `.bin` parts use `application/vnd.openxmlformats-officedocument.oleObject`
  as a default extension entry (an override is added when the package already
  maps `bin` to something else).
- preview pictures use `image/png`, `image/svg+xml`, `image/x-wmf`,
  `image/x-emf`, `image/jpeg`, `image/gif` or `image/bmp`.

Relationships from the source part:

- `http://schemas.openxmlformats.org/officeDocument/2006/relationships/oleObject`
  to the object part, target relative to the source part
  (`embeddings/formularlyObject1.bin` from `word/document.xml`,
  `../embeddings/formularlyObject1.bin` from `ppt/slides/slide1.xml`);
- `http://schemas.openxmlformats.org/officeDocument/2006/relationships/image`
  to the preview part.

Part names are allocated to the first free index so existing objects in a
document are never overwritten.

## 4. Anchor markup

### 4.1 Word inline equation

The object sits in a run of its own inside the paragraph:

```xml
<w:r>
  <w:rPr><w:position w:val="-24"/></w:rPr>
  <w:object w:dxaOrig="1926" w:dyaOrig="692">
    <v:shapetype id="_x0000_t75" …/>
    <v:shape id="_x0000_i1025" type="#_x0000_t75"
             style="width:96.3pt;height:34.6pt" o:ole="">
      <v:imagedata r:id="rId4" o:title=""/>
    </v:shape>
    <o:OLEObject Type="Embed" ProgID="Formularly.Equation" ShapeID="_x0000_i1025"
                 DrawAspect="Content" ObjectID="_1834567890" r:id="rId5"/>
  </w:object>
</w:r>
```

- `w:position` is in half-points and lowers the run: `-round(baseline_pt × 2)`.
  This puts the picture on the text baseline so inline equations line up with
  the surrounding text.
- `w:dxaOrig` and `w:dyaOrig` are twips (`round(points × 20)`).
- The VML `style` holds the displayed size in points.
- `v:imagedata r:id` points at the preview part; `o:OLEObject r:id` points at
  the compound file. `ShapeID` matches the `v:shape` id.
- The `v:shapetype id="_x0000_t75"` definition may appear once per document;
  later objects can omit it (`include_shapetype=False`).

| Measurement | Points | Twips | EMU | Half-points |
| --- | --- | --- | --- | --- |
| 1 in | 72 | 1440 | 914400 | 144 |
| example width | 96.3 | 1926 | 1223010 | — |
| example height | 34.6 | 692 | 439420 | — |
| example baseline | 12.0 | 240 | 152400 | −24 |

Display equations use the same object inside their own paragraph. Centring,
right-aligned numbers and cross-references are paragraph-level features:
centre tab stop at the text width, right tab stop at the right margin, a
`SEQ` field wrapped in a bookmark for numbering and `REF` fields pointing at
that bookmark. The equation object itself carries no number text.

### 4.2 PowerPoint equation

The object is a `p:graphicFrame` on the slide:

```xml
<p:graphicFrame>
  <p:nvGraphicFramePr>
    <p:cNvPr id="2" name="Formularly Equation"/>
    <p:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect="1"/></p:cNvGraphicFramePr>
    <p:nvPr/>
  </p:nvGraphicFramePr>
  <p:xfrm><a:off x="2387600" y="1782763"/><a:ext cx="1219200" cy="444500"/></p:xfrm>
  <a:graphic>
    <a:graphicData uri="http://schemas.openxmlformats.org/presentationml/2006/ole">
      <mc:AlternateContent>
        <mc:Choice Requires="v">
          <p:oleObj name="Formularly Equation" r:id="rId2" imgW="1219200" imgH="444500"
                    progId="Formularly.Equation"><p:embed/></p:oleObj>
        </mc:Choice>
        <mc:Fallback>
          <p:oleObj name="Formularly Equation" r:id="rId2" imgW="1219200" imgH="444500"
                    progId="Formularly.Equation">
            <p:embed/>
            <p:pic>
              <p:nvPicPr><p:cNvPr id="0" name=""/><p:cNvPicPr/><p:nvPr/></p:nvPicPr>
              <p:blipFill><a:blip r:embed="rId3"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>
              <p:spPr>
                <a:xfrm><a:off x="2387600" y="1782763"/><a:ext cx="1219200" cy="444500"/></a:xfrm>
                <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
              </p:spPr>
            </p:pic>
          </p:oleObj>
        </mc:Fallback>
      </mc:AlternateContent>
    </a:graphicData>
  </a:graphic>
</p:graphicFrame>
```

Positions and sizes are EMU (12700 per point). `imgW`/`imgH` are the picture
size in EMU; the fallback picture uses the same offset and extent. The
graphic frame keeps its z-order position in `p:spTree` when updated in place.

## 5. Save, copy and paste

- Office stores the compound file as a package part referenced by a
  relationship. Saving in Word or PowerPoint rewrites the XML around the
  anchor but keeps the part bytes, so the JSON record and preview stay intact.
- Copy and paste between documents re-creates the part and relationship in the
  destination package; the embedded payload keeps its `id`, `rev`, AST and
  hashes. Document-level bookmarks and `SEQ`/`REF` fields are re-anchored by
  the document layer, not by the object.
- The payload stream is authoritative. The preview stream is checked against
  `render.preview_sha256`; a mismatch means the picture was replaced or the
  object was damaged, and the object is reported rather than silently accepted.
- Scanning a package walks every `.rels` part, follows `oleObject`
  relationships and parses only compound files that contain the
  `Formularly Equation` stream. Foreign objects (for example `Equation.DSMT4`
  `Equation.DSMT4`) are ignored by the Formularly scanner and remain untouched.
- Updating an equation in place replaces the object part bytes and the preview
  part, bumps `rev`, refreshes `updated` and `render`, and leaves part names
  and relationship ids unchanged.

## 6. Validation rules

The payload validator reports every problem it finds:

- `format` and `format_version` must match this format;
- `id` is a non-empty string of at most 128 characters;
- `rev` is a positive integer; `kind` is `inline` or `display`;
- `ast` is an object; `latex` is a string or null;
- `style`, `anchor`, `assets`, `extra` are objects; `numbering` is an object
  or null;
- `render` values are finite, non-negative numbers, `baseline_pt <= height_pt`,
  `preview_sha256` is a lower-case SHA-256 digest, and pixel/dpi values are
  non-negative integers or positive numbers.

The compound file validator checks the header, sector chains, mini stream,
DIFAT chain, directory ordering and tree balance, and every stream chain.
Ordering, cycles, red-red links and missing entries are errors; an unbalanced
tree or a non-black tree root is reported as a warning so files from other
Office writers stay readable. Files written by this module pass the strict
form with no warnings.

## 7. Compatibility notes from Office-produced objects

Measured on the example documents produced by Microsoft Word and PowerPoint:

- the embedded object is a version 3 compound file with 512-byte sectors and
  the mini stream in use;
- `\x01CompObj` is 105 bytes for the metafile equation class and stores the
  program identifier in the third string; `\x01Ole` is 20 bytes; `\x03ObjInfo`
  is 6 bytes (`00 00 03 00 04 00`) in Word's object;
- Word's object stream flags are `0x00000008`; PowerPoint's are `0x00000000`;
- PowerPoint's object has an `\x02OlePres000` stream and no `\x03ObjInfo`;
- PowerPoint's directory tree is ordered but not perfectly black-balanced;
- the Office packages use `bin` → `application/vnd.openxmlformats-officedocument.oleObject`
  and one `oleObject` relationship from `word/document.xml` or the slide part.

The writer here produces a strictly balanced directory tree and the complete
plumbing stream set; readers accept the Office variants above.

## 8. API summary

```python
from formularly_ole import cfb, embed, oleobject

blob = oleobject.build_equation_object(record, preview=png_bytes,
                                       render={"width_pt": 96.3, "height_pt": 34.6,
                                               "baseline_pt": 12.0})
obj = oleobject.parse_equation_object(blob)        # payload, preview, 1CompObj, ...
container = cfb.read_cfb(blob)                     # streams, tree, validation
report = container.validate(strict=True)           # {"errors": [...], "warnings": [...]}

emb = embed.add_embedded_equation(package, "docx", blob)
anchor_xml = embed.word_inline_run_xml(emb, 96.3, 34.6, 12.0)
frame_xml = embed.pptx_graphic_frame_xml(emb, x_emu=2387600, y_emu=1782763,
                                         cx_emu=1223010, cy_emu=439420)
```

Command line:

```
python -m formularly_ole inspect equation.bin
python -m formularly_ole extract equation.bin --json record.json --preview eq.png
python -m formularly_ole build record.json --preview eq.png --render 96.3,34.6,12.0 --out equation.bin
python -m formularly_ole scan paper.docx
python -m formularly_ole verify equation.bin
```

[MS-CFB]: https://learn.microsoft.com/en-us/openspecs/windows_protocols/ms-cfb/
[MS-OLEDS]: https://learn.microsoft.com/en-us/openspecs/windows_protocols/ms-oleds/

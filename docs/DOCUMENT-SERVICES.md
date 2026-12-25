# Formularly equation objects — document services contract

This note describes how Formularly's own equation objects live in `.docx` and `.pptx`
packages and what the document services guarantee when they touch them.

## Identity

- An equation id is `eq_` followed by 12 characters from Crockford base32
  (`0-9A-HJKMNP-TV-Z`). Readers accept any `eq_[0-9A-Za-z]{6,32}` so documents written
  by earlier builds remain readable.
- Revision is an integer that increases whenever anything in the stored payload changes.
- Duplicate ids (a copied anchor) are flagged by `inspect`/`validate` and rekeyed by
  `reconcile`.

## Payload

The canonical payload is compact UTF-8 JSON with sorted keys:

```json
{
  "format": "formularly-equation/1",
  "id": "eq_0123456789AB",
  "rev": 3,
  "kind": "display",
  "ast": {"version": 1, "type": "math", "style": "display", "children": []},
  "latex": "x = \\frac{-b \\pm \\sqrt{b^2 - 4ac}}{2a}",
  "source": "editor",
  "style": {"size_pt": 12.0, "color": "#000000"},
  "rendered": {"width_pt": 96.3, "height_pt": 34.6, "ascent_pt": 22.6,
               "descent_pt": 12.0, "dpi": 600, "width_px": 803, "height_px": 288},
  "numbering": {"enabled": true, "seq": "Equation", "value": 1, "chapter": null,
                "number": "1", "display": "(1)", "bookmark": "feqnum_0123456789AB"},
  "semantic_hash": "…", "format_hash": "…",
  "created": "…Z", "updated": "…Z"
}
```

- `rendered.ascent_pt` is the distance from the top edge to the baseline;
  `ascent_pt + descent_pt = height_pt`. The reader also accepts `baseline_from_top_pt`,
  `baseline_pt`, `depth_pt`, `px_width`/`px_height`, widths in EMU or twips, and
  `width`/`height`.
- `legacy_omml` keeps the source markup of an equation imported from a 0.2 document.
- Unknown fields are preserved in `extra` so payloads written by other layers survive a
  roundtrip.
- `semantic_hash` hashes the AST (or LaTeX/OMML when there is no AST); `format_hash`
  hashes the style. The fingerprint used to compare stored copies ignores revision and
  timestamps.

## Stored copies

Every own object keeps the same payload in as many places as the anchor carries:

| Copy | Where | Written by |
|---|---|---|
| Package record | `customXml/itemN.xml` (`meq:equations`, or any `equations` root), `<meq:equation>` with `<meq:payload>` and the 0.2 child elements | store |
| Word picture | `word/media/feq_<core>.png` (`iTXt` keyword `formularly.equation`, ASCII mirror in `tEXt` `FormularlyEquation`) and `.svg` (`<metadata id="formularly-equation">`) | render/codec |
| PowerPoint picture | `ppt/media/feq_<core>.png` / `.svg`, same chunk/metadata keys | render/codec |
| Embedded object | `word/embeddings/feq_<core>.bin` or `ppt/embeddings/feq_<core>.bin`: CFB v3, root CLSID `{14209B92-0A1B-571E-AF61-84383679BB38}`, streams `\x01CompObj` (121-byte Office layout with ProgID `Formularly.Equation`), `\x01Ole` (20 bytes, flags 8), `\x03ObjInfo` (6 bytes), `Formularly Equation` (payload JSON) | cfb/codec |
| PowerPoint tags | `ppt/tags/tagN.xml` referenced from the shape: `FEQ_ID`, `FEQ_REV`, `FEQ_KIND`, `FEQ_HASH` | codec |
| Alt text | `wp:docPr@descr`, `pic:cNvPr@descr`, `p:cNvPr@descr`: `Formularly equation <id> rev <n>` | codec |

When copies disagree, the highest revision wins; equal revisions with different content
are flagged as `payload_conflict` and a newer picture with an older package record is
flagged as `stale_store`. `sync_payload` rewrites every copy named by the anchor.

## Anchors

Word:

- Content control `<w:sdt>` with `<w:tag w:val="feq:v1:<id>"/>`; the 0.2 tags
  `eqe:v1:<id>` and `meq:<id>` are read and upgraded on conversion. Content controls are
  never locked. A display equation is a block control wrapping the equation paragraph; an
  inline equation is a control inside the text paragraph.
- `w:object` with `o:OLEObject@ProgID="Formularly.Equation"` (VML picture + embedded
  object), or a DrawingML picture whose `wp:docPr`/blip carries the identity and payload.
- Inline pictures get `<w:position w:val="-round(descent_pt * 2)"/>` on the run so the
  equation baseline sits on the text baseline. Display equations carry no lowering.

PowerPoint:

- `p:pic` with `p:blipFill/a:blip` (PNG) plus `asvg:svgBlip` extension (SVG), or a
  `p:graphicFrame` holding `p:oleObj@progId="Formularly.Equation"` with a fallback
  picture. Identity comes from tags, alt text, blip payload or the embedded object.

## Package plumbing

- Content types: `png`/`svg` defaults, overrides for `customXml/itemN.xml`
  (`application/xml`), `itemPropsN.xml` (customXml properties) and `.bin`
  (`application/vnd.openxmlformats-officedocument.oleObject`).
- Relationships: `customXml`, `customXmlProps`, `image`, `oleObject`, `tags`; customXml
  parts carry the datastore item properties part with a GUID item id.
- PowerShell-free, Windows-safe: explicit UTF-8 everywhere, `pathlib` in tests,
  `sys.executable` for subprocess checks.

## Services

`inspect(source)` — lists objects (id, rev, kind, part, anchor, sources, issues, metrics,
numbering) plus counts of own, legacy and orphan records.

`convert_legacy(source, out=None, anchor="drawing")` — replaces every legacy OMML equation
(`m:oMath`/`m:oMathPara`, including inside content controls, tables, text boxes, headers,
footers, footnotes and PowerPoint `a14:m` shapes) with an own object:

- keeps the equation id from a 0.2 tag or number bookmark, otherwise assigns a new one;
- rebuilds the AST from OMML (never leaves it empty) and records `legacy_omml`;
- renders the picture from the OMML so the first picture matches the source exactly;
- keeps the surrounding paragraph, tab stops, `SEQ` field, bookmark and any `REF` fields;
- removes the lock from converted content controls; sets `compatibilityMode` 15 in
  `word/settings.xml`; skips equations inside `w:del`/`w:moveFrom`;
- PowerPoint: replaces the text box with a picture at the same z-order and centre, keeps
  the shape id and tags, and adds a companion number shape when the old text carried one.

`renumber_docx(pkg, config)` / `renumber_pptx(pkg, config)` — numbers display objects in
story order (main body including tables and text boxes, then headers/footers, footnotes,
endnotes) or slide order. `NumberingConfig` controls the SEQ name, template, chapter
style/restart and reference value. The pass updates cached `SEQ`/`STYLEREF` results,
inserts missing fields for objects whose record says numbered (or when `number_all_display`
is set), wraps the number in `feqnum_<core>` (or keeps an existing `meqnum_` bookmark),
updates every `REF` field in every story, reports stale references and writes the new
numbering into the payload and all stored copies. PowerPoint numbers are companion text
shapes `feqnum_<core>` placed to the right of the picture; recorded references are
refreshed in the same pass.

`add_cross_reference(...)` — inserts a `REF <bookmark> \h` field with the cached number
(Word) or a companion text run recorded in the store (PowerPoint).

`format_all(source, size_pt, color, font, bold, italic, regenerate=False)` — updates the
payload style, re-renders changed objects, rewrites the media parts, resizes the anchor
(Word `wp:extent`/`a:ext`/VML style/`dxaOrig`, PowerPoint `a:xfrm`), recomputes the inline
baseline shift, bumps the revision and syncs every copy. Unchanged objects are left alone.

`regenerate_fallbacks(source)` — re-renders SVG and PNG from the payload without changing
the style, repairs missing or corrupt metadata and refreshes extents.

`convert_to_word_equations(source)` — the optional inverse command: unwraps own anchors,
inserts clean OMML (`m:oMath`, or `a14:m`/`m:oMathPara` in PowerPoint), removes the
record and cleans up media parts and relationships.

`reconcile(source, fix=True, prune_orphans=False)` — rekeys duplicate ids with separate
media parts, syncs stale package/picture copies and optionally removes orphan records.

`validate(source)` — checks package integrity (content types, relationships, XML), object
payloads, duplicate ids/bookmarks/content-control ids, missing stored copies, orphan
records and `compatibilityMode` 15 when own objects are present.

## Invariants checked by the tests

- A converted document contains no legacy OMML anchor for the converted equations, a
  single canonical payload per object, and `validate` returns `ok`.
- Renumbering is idempotent: a second pass reports the same numbers and adds no fields.
- Formatting with the same style a second time changes nothing.
- Converting to native equations and back reproduces the same equation text.
- Produced packages open with `python-docx` / `python-pptx`.
- Foreign equation objects (`Equation.DSMT4` OLE objects of other editors, Microsoft Equation) are never treated as own
  objects and are left untouched.

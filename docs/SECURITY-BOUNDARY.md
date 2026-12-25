# eqguard security boundary

This note defines what `eqguard` guarantees when Formularly opens a document
or an equation payload, which inputs it treats as untrusted, and where the
responsibility of the surrounding application begins.

## Trust model

Word and PowerPoint files arrive from other people, mail, shared folders and
downloads. Every byte inside them — the ZIP directory, the XML
parts, relationships, `customXml` records, OLE embeddings and picture text
chunks — is treated as attacker-controlled until checked. `eqguard` assumes:

* the host process has normal user rights and the document directory is not
  trusted to contain only Formularly files;
* an attacker can craft arbitrary ZIP headers (sizes, flags, compression
  methods, names), arbitrary XML, arbitrary JSON and arbitrary image chunks;
* an attacker cannot change the code or the user's trust store;
* the seal in a payload is tamper evidence, not proof of origin. Anyone who
  can rewrite the document can recompute a SHA-256 digest, so authenticity has
  to come from the application's own trust policy (for example a list of
  documents or shared folders the user trusts, or an external signature the
  application checks itself).

## Statuses

A payload or equation candidate receives one of these statuses:

| Status | Meaning | Trusted |
|---|---|---|
| `own` | Structurally valid Formularly payload; seal verified or absent | yes |
| `own-container` | OLE embedding whose CompObj carries `Formularly.Equation`; the stream body is left to the CFB reader | no |
| `tampered` | Structurally valid payload whose stored digest does not match its contents | no |
| `damaged` | Claims to be a Formularly payload but fails JSON, schema or limit checks | no |
| `foreign` | Another equation or object format: OMML, `Equation.DSMT4` OLE of other editors, generic OLE, metafile, HTML, RTF, XML, ZIP, other JSON | no |
| `unknown` | Unrecognised content | no |
| `reference` | Identity anchor only (registry entry, tag, bookmark); carries no payload | no |

Only `own` candidates expose a decoded record (`safe_record`, `trusted`).
Tampered and damaged candidates still report their identity and reasons so a
repair or quarantine view can show what was rejected.

## Limits and defaults

All limits are frozen dataclasses in `eqguard/limits.py`; the CLI can tighten
the archive limits and applications can pass `IntakeLimits(...)` to the
scanner, adapter and helpers.

| Group | Field | Default | Blocks |
|---|---|---|---|
| Archive | `max_archive_bytes` | 192 MiB | whole-file read |
| | `max_entries` | 4096 | too many ZIP entries |
| | `max_entry_bytes` | 64 MiB | single entry |
| | `max_total_bytes` | 192 MiB | total uncompressed output |
| | `max_compression_ratio` | 200 | bomb ratios above 200:1 once an entry is at least `ratio_check_min_bytes` (64 KiB) |
| | `max_name_length` / `max_path_depth` | 512 / 16 | long or deep part names |
| | `allow_encrypted` / `allow_unsupported_compression` | false | encrypted or non-store/deflate entries |
| XML | `max_bytes` | 32 MiB | one XML part |
| | `max_depth` / `max_elements` | 128 / 2,000,000 | nesting and element floods |
| | `max_attributes_per_element` / `max_attribute_length` | 256 / 64 KiB | attribute floods |
| | `max_text_chunk` / `max_total_text` | 8 MiB / 64 MiB | character data floods |
| | `max_comments` / `max_comment_bytes` | 4096 / 1 MiB | comment floods |
| Payload | `max_bytes` | 4 MiB | JSON document |
| | `max_depth` / `max_nodes` | 64 / 200,000 | nesting and node floods |
| | `max_string_length` / `max_key_length` | 1 MiB / 256 | long strings and keys |
| | `max_keys_per_object` / `max_array_items` | 1024 / 100,000 | wide objects and arrays |
| | `max_number_digits` | 64 | huge integer and float literals |
| PNG | `max_bytes` | 32 MiB | picture |
| | `max_chunks` / `max_chunk_bytes` | 8192 / 16 MiB | chunk floods |
| | `max_text_bytes` / `max_total_text` / `max_text_chunks` | 4 MiB / 16 MiB / 64 | decompressed text bombs |
| | `max_width` / `max_height` | 32768 | absurd dimensions |
| SVG | `max_bytes` / `max_elements` / `max_depth` | 8 MiB / 200,000 / 64 | SVG floods |
| Scanner | `max_customxml_bytes` | 16 MiB | DOM parse of one customXml part |
| | `max_candidates` / `max_anchors` | 8192 / 8192 | candidate and anchor lists |

The archive reader enforces limits while reading, not from header values: a
file whose header understates or overstates its size is rejected
(`zip.size_mismatch`, `zip.crc`) or stopped at the limit
(`zip.entry_too_large`, `zip.package_too_large`).

## Reason codes

Findings use stable codes grouped by subsystem.

**Container and OPC** — `zip.invalid`, `zip.invalid_input`, `zip.unreadable`,
`zip.too_many_entries`, `zip.entry_too_large`, `zip.package_too_large`,
`zip.compression_ratio`, `zip.unsafe_path`, `zip.name_too_long`,
`zip.path_too_deep`, `zip.duplicate_entry`, `zip.encrypted`,
`zip.unsupported_compression`, `zip.symlink_entry`, `zip.size_mismatch`,
`zip.crc`, `opc.content_types_missing`, `opc.unsafe_override`,
`opc.unusual_rels_name`, `opc.too_many_relationships`,
`opc.relationship_id_missing`, `opc.duplicate_relationship`,
`opc.external_relationship`, `opc.external_relationship_other`,
`opc.external_unsafe_scheme`, `opc.missing_target`,
`opc.missing_content_type`, `macro.present`, `media.embedded_archive`,
`media.signature_mismatch`, `media.unrecognised_embedding`.

**Relationships** — `rel.empty_target`, `rel.invalid_target`,
`rel.unsafe_target`, `rel.unsafe_scheme`, `rel.path_traversal`.

**XML** — `xml.invalid_input`, `xml.too_large`, `xml.too_deep`,
`xml.too_many_elements`, `xml.too_many_attributes`,
`xml.attribute_too_long`, `xml.text_too_large`, `xml.too_many_comments`,
`xml.comment_too_large`, `xml.doctype`, `xml.entity_declaration`,
`xml.external_entity`, `xml.processing_instruction`, `xml.version`,
`xml.encoding`, `xml.malformed`.

**Payload** — `payload.empty`, `payload.encoding`, `payload.too_large`,
`payload.too_deep`, `payload.too_many_nodes`, `payload.string_too_long`,
`payload.key_too_long`, `payload.too_many_keys`, `payload.too_many_items`,
`payload.number_too_large`, `payload.json.invalid`,
`payload.json.duplicate_key`, `payload.json.non_finite`,
`payload.schema.*` (`not_object`, `id`, `id_missing`, `id_namespace_mismatch`,
`rev`, `rev_missing`, `kind`, `kind_missing`, `ast`, `ast_type`,
`ast_children`, `ast_version`, `ast_layout`, `ast_hash`, `meta`, `size`,
`source`, `hash`, `text`, `version`, `nul`, `attribute_mismatch`),
`payload.format_unknown`,
`payload.ast_hash_mismatch`, `payload.digest_invalid`,
`payload.digest_algorithm`, `payload.digest_conflict`,
`payload.digest_mismatch`, `payload.signature_unsupported`,
`payload.tampered`, `payload.damaged`.

**Foreign formats** — `payload.foreign.ole`, `payload.foreign.ole_formularly`,
`payload.foreign.omml`, `payload.foreign.svg`,
`payload.foreign.xml`, `payload.foreign.html`, `payload.foreign.rtf`,
`payload.foreign.zip`, `payload.foreign.json`, `foreign.omml`,
`foreign.ole_object`,
`foreign.metafile`, `ole.formularly_progid`, `ole.formularly_progid_ref`,
`anchor.registry`, `equation.progid`, `equation.duplicate_id`.

**Pictures** — `png.signature`, `png.invalid_input`, `png.invalid`,
`png.truncated`, `png.crc`, `png.dimensions`, `png.header_invalid`,
`png.too_large`, `png.chunk_too_large`, `png.too_many_chunks`,
`png.text_too_large`, `png.too_many_text_chunks`, `png.encoding`,
`png.zlib`, `png.trailing_data`, `png.unknown_critical_chunk`;
`svg.root_invalid`, `svg.missing_namespace`, `svg.foreign_namespace`,
`svg.forbidden_element`, `svg.event_handler`, `svg.unsafe_href`,
`svg.unsafe_attribute`, `svg.unsafe_style`, `svg.unsafe_url`.

**Extraction and quarantine** — `extract.invalid_package`,
`extract.missing_part`, `extract.exists`, `extract.symlink`,
`extract.unsafe_target`, `extract.path_escape`, `extract.io`,
`quarantine.full`, `quarantine.io`, `quarantine.symlink`,
`quarantine.invalid_input`, `report.truncated`.

## Package scan behaviour

`scan_package(source, limits=None, name=None, sink=None)` accepts bytes, a
path or a binary file object and never raises for hostile input.

* **Severity** — `error` findings block the package (`report.ok is False`);
  `warning` and `info` findings are recorded without blocking. The scan is
  complete even when the archive cannot be opened: the report then carries
  the archive code, `archive.opened = False`, and the whole blob is offered to
  the quarantine sink.
* **Content types** — `[Content_Types].xml` is parsed under the XML limits;
  overrides must be safe part names; missing content types are warnings.
* **Relationships** — every `.rels` part is checked; benign external links
  are info, unsafe schemes and escapes are errors, missing internal targets
  are warnings.
* **Flow parts** — `word/document.xml`, headers, footers, notes, comments,
  slides, notes slides, layouts and masters stream through the XML walker.
  The scan counts `m:oMath` units (one `foreign` candidate per part), collects
  anchors from `eqe:v1:`, `meq:eq_`, `urn:eqe:equation:v1:`, `meq_eq_` and
  `meqnum_` attributes, and records `Formularly.Equation`, `Equation.DSMT4`
  and `DSEquations` ProgID references.
* **customXml** — equation elements are rebuilt into records and verified.
  The canonical `feq:equations` store (`feq:equation` with a JSON `feq:payload`
  child, attribute agreement checked), the earlier `meq:equations` layout
  (child elements, including records whose AST is `{}` and whose LaTeX is the
  only carried form) and the browser `eqe:equation` root are supported.
  Registry entries become `reference` candidates and anchors. Unsafe XML
  blocks the part and quarantines it.
* **Pictures** — PNG parts go through the bounded chunk reader; each text
  chunk that classifies as an equation payload becomes a candidate and
  tampered or damaged payloads are errors. SVG parts pass the SVG policy;
  metadata/`desc`/`title` JSON and JSON-valued attributes are classified.
* **Embeddings** — OLE compound files are recognised by signature and
  scanned for the `Formularly.Equation` and `Equation.DSMT4` markers; a Formularly
  ProgID is `own-container` (identity only), `Equation.DSMT4` is `foreign`, other OLE
  is `foreign.ole_object`. A ZIP inside an embedding is a warning.
* **Other media** — WMF/EMF metafiles are `foreign`; JPEG/GIF/BMP/TIFF/WebP
  signatures are checked; a nested ZIP anywhere is a warning and quarantined.
* **Macros** — `vbaProject.bin` and macro-enabled content types produce a
  `macro.present` warning.
* **Duplicate ids** — two trusted candidates sharing an id produce an
  `equation.duplicate_id` warning naming the first locator.

## Quarantine layout

`QuarantineSink(directory, max_entries=256, max_bytes=64 MiB)` stores rejected
bytes under content-addressed names:

```
<quarantine>/
  <sha256 first 16 hex>_<sanitised original name>
  manifest.jsonl
```

Each manifest line is a JSON object with `file`, `sha256`, `bytes`, `reasons`
and `original`. Writing is atomic (temporary file then replace); names are
reduced to `[A-Za-z0-9._-]` and never traverse out of the directory; equal
content is deduplicated; a name collision with different content gets a
numeric suffix instead of overwriting. When either sink limit is reached
`QuarantineError("quarantine.full")` is raised and the scanner records a
warning rather than losing the rest of the report.

## Payload verification rules

* **Encoding** — UTF-8 only; a UTF-8 BOM is tolerated; invalid byte sequences
  and non-UTF-8 inputs are `damaged` (`payload.encoding`).
* **JSON hygiene** — duplicate keys, `NaN`/`Infinity`, over-long numbers and
  pathological nesting are rejected before a Python object is built.
* **Schema** — `format` must be `formularly-equation`, `formularly`,
  `eqe.equation/1` or start with `formularly-`; `id` is 1–128 characters of
  `[A-Za-z0-9_.:-]` starting alphanumeric; `rev` is an integer in
  `0..2^31-1`; `kind` is `inline` or `display`; `ast` is an object whose root
  `type` is `math` and whose `children` is a list when present; `meta`,
  `metadata`, `style`, `anchor`, `assets`, `extra`, `render` are objects;
  `numbering` is an object or null; width/height/baseline are finite
  non-negative numbers; `semantic_hash`, `format_hash`, `ommlSha256` and
  `ast_sha256` are 64-digit hex strings and `ast_sha256` must match the AST.
* **Digests** — picture payloads carry `sha256` (or
  `integrity: {algorithm: "sha256", digest: ...}`) computed over the canonical
  record without the digest fields, using twelve-decimal number formatting.
  Editor payloads carry `hashes.payload` computed over the record with
  `hashes.payload` removed and an always-present `hashes` object, using
  shortest exact decimal number formatting; `hashes.ast` covers the AST, and
  `ast_sha256`/`hashes.ast` mismatches are reported as
  `payload.ast_hash_mismatch`. A wrapper `{format, version, payload: {...},
  sha256}` is verified on the envelope and then on the inner record; envelope
  mismatch reports `tampered` with `envelope.digest_mismatch`. If both the
  stored digest and a caller-supplied digest exist they must agree.
* **Foreign inputs** — OLE signatures, ZIP signatures, RTF, HTML, XML
  (including UTF-16 XML) and SVG are recognised before JSON decoding. An
  OMML namespace or `oMath` element is `payload.foreign.omml`; `Equation.DSMT4`
  markers get their own foreign-format code.

## Picture policies

**PNG** (`inspect_png`, `extract_png_payloads`): signature, chunk structure,
per-chunk CRC, IHDR first with valid size/colour/depth/compression/filter/
interlace, IDAT presence, empty IEND with no trailing bytes, unknown critical
chunks refused, chunk count/size bounded, `tEXt`/`zTXt`/`iTXt` keyword rules,
bounded zlib decompression for compressed text, UTF-8 check for `iTXt`, total
text bound. The reader never inflates image data; only chunk headers and text
chunks are decoded.

**SVG** (`check_svg`, `extract_svg_payloads`): the XML gate rejects DTDs,
entities and processing instructions; the root must be `svg` in the SVG
namespace; elements from foreign namespaces are refused; `script`,
`foreignObject`, `iframe`, `frame`, `frameset`, `object`, `embed`, `applet`,
`audio`, `video`, `canvas`, `handler`, `listener`, `link` and animation
elements are refused; `on*` attributes, `src`/`srcset`/`action`/`formaction`/
`poster`/`background` attributes and `javascript:`/`vbscript:` values are
refused; `href` and `xlink:href` must be internal `#id` fragments; CSS in
`<style>` or `style` attributes may not use `@import`, `expression()`,
`behavior:`, `-moz-binding`, `data:` or `url(...)` targets other than `#id`.
Text in `<metadata>`, `<desc>`, `<title>` and JSON-valued attributes is
classified with the payload rules. Unsafe SVG is an error and is quarantined.

## Extraction rules

`safe_extract(package, part_name, dest_dir, overwrite=False)` re-validates the
part name, refuses a symlinked destination directory or any symlink in the
path, refuses to replace a symlink or directory, checks containment under the
resolved destination before writing, writes through a temporary file in the
target directory and replaces atomically. Existing files are kept unless
`overwrite=True`.

## Integration points

`integration/eqbridge_guard.py` patches the document package layer
(`opc.Package.load`/`load_bytes`), the XML entry point
(`xmlutil.parse_xml`/`opc.parse_xml`) and the customXml JSON loader
(`customxml._loads`), and also exposes the same checks as plain functions.
`uninstall()` restores every patched attribute.

Call sites that should stay guarded even without the patch:

1. opening a document or adding a package to the editor — `open_package` and
   `scan_package`;
2. parsing any part — `parse_xml`/`walk_xml` instead of a raw parser;
3. reading relationship targets and extracting media — `resolve_target` and
   `safe_extract`;
4. loading an equation payload or customXml record — `verify_payload`,
   `decode_customxml_records`; accept only `own`;
5. displaying a picture — `assert_svg_safe`, `inspect_png`,
   `extract_png_payloads`;
6. rejecting content — `QuarantineSink`.

## Out of scope

* **Signatures and origin** — no cryptographic signature scheme is
  implemented; `signature` fields that are not SHA-256 digests are reported as
  `payload.signature_unsupported`.
* **OLE stream bodies** — `eqguard` identifies OLE compound files by signature
  and ProgID markers. Parsing the compound file streams belongs to the CFB
  reader, which must apply its own sector/stream bounds before decoding the
  equation JSON; `verify_payload` then verifies that JSON.
* **Image pixel data** — raster pixels are not decoded here; image dimensions
  and chunks are bounded, and the renderer receives only validated payload
  text.
* **Word/PowerPoint behavioural safety** — macros are flagged, not removed;
  the application decides whether to open macro-enabled files.
* **Re-encoding** — `eqguard` never rewrites a document; it reads, classifies
  and extracts.

# Formularly equation clipboard format

An equation moving through the system clipboard, drag and drop, or an HTTP
hand-off is one **equation payload** rendered into several **flavours**.  Each
flavour is a byte string under a MIME type (or a platform clipboard format
name); the lossless flavours all carry the same payload, pictures included, so
a paste target that keeps only a picture still keeps the equation.

## 1. Equation payload

```json
{
  "format": "formularly-equation",
  "version": 1,
  "id": "eq_ABC123456789",
  "rev": 2,
  "kind": "inline",
  "ast": { "version": 1, "type": "math", "style": "inline", "children": [] },
  "latex": "x=\\frac{a \\le b}{2a}",
  "sha256": "594e7a3468e1933b75ba65cff0fc31195de987c9ad38cc4f77d0f2bc2b1328a8",
  "size": { "width": 42.5, "height": 22, "baseline": 6.5, "unit": "pt" },
  "source": "editor",
  "created": "2026-01-02T03:04:05Z",
  "updated": "2026-01-03T04:05:06Z",
  "metadata": { "title": "Quadratic formula", "description": "x equals a over b" }
}
```

| Field | Type | Required | Meaning |
|---|---|---|---|
| `format` | string | yes on write | always `formularly-equation` |
| `version` | integer | yes on write | `1` |
| `id` | string | yes | `eq_` plus 12 Crockford base32 characters; accepted ids match `[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}` |
| `rev` | integer | yes | revision counter, at least 1 |
| `kind` | string | yes | `inline` or `display`; taken from `ast.style` when absent |
| `ast` | object | yes | Formularly editor AST; `type` is `math`, `style` mirrors `kind` |
| `latex` | string | no | derived LaTeX convenience text |
| `sha256` | string | yes | 64 lower-case hex characters; see below |
| `size` | object | no | `width`, `height`, `baseline` in points (`unit` is `pt`); aliases `w`, `h`, `depth` are accepted on read |
| `source` | string | no | `editor`, `word`, `pptx`, `import`, `eqe`; defaults to `editor` |
| `created`, `updated` | string | no | UTC timestamps `YYYY-MM-DDTHH:MM:SSZ` |
| `style`, `numbering` | object | no | presentation hints carried through untouched |
| `metadata` | object | no | free-form; `title`, `description`, `convertedFrom`, `savedAt` are understood |
| other keys | any | no | preserved verbatim at the top level |

### 1.1 Size and baseline

`size.baseline` is the distance in points from the bottom edge of the rendered
picture to the text baseline — the amount an inline picture must be lowered to
sit on the surrounding baseline.  It follows the measured convention of the classic equation editors
(blank equation 2 pt, quadratic formula 12 pt).  Conversions:

| Target | Formula |
|---|---|
| CSS inline style | `vertical-align:-<baseline>pt` (omitted for display equations) |
| RTF picture goal | `\picwgoal`, `\pichgoal` = `round(points * 20)` twips |
| Word run position | `w:position` = `-round(baseline * 2)` half-points |

Display equations (`kind: "display"`) carry no vertical offset; HTML wraps them
in a centred block.

### 1.2 Canonical JSON and content hash

* Keys sorted by Unicode code point, no whitespace between tokens, UTF-8 with
  non-ASCII characters written literally.
* Floats with integral values are written as integers (`22.0` → `22`);
  non-finite numbers are rejected.
* `sha256 = SHA-256(canonical_json({"ast": ast, "kind": kind}))`.  Presentation
  fields (`size`, `metadata`, `rev`, `latex`) are not part of the hash.

### 1.3 Validation codes

`EquationPayload.issues()` returns objects `{code, path, message}`:

| Code | Condition |
|---|---|
| `bad_id` | id is empty, too long or contains unsafe characters |
| `missing_id` | id was absent on input and a new one was generated |
| `bad_rev` | revision is not a positive integer |
| `bad_kind` | kind is neither `inline` nor `display` |
| `bad_ast_type` / `bad_ast_children` | AST root is not `math` or `children` is not a list |
| `bad_size`, `bad_unit`, `baseline_exceeds_height` | malformed size record |
| `bad_hash`, `hash_mismatch` | hash malformed or does not match content |
| `bad_latex`, `bad_metadata`, `bad_style`, `bad_numbering` | wrong field type |
| `unknown_format` | `format` is neither `formularly-equation` nor `equation-editor` |

Non-strict reads repair a missing id or hash and record the issue; `strict=True`
raises `PayloadError` with the issue list.  `repair_hash=False` keeps a
supplied hash and reports `hash_mismatch` instead.

### 1.4 Compatible JSON shapes

`EquationPayload.from_json`/`from_dict` also accept:

* `.eqe` documents: `{format: "equation-editor", version: 1, title, latex, ast,
  description, preferences, savedAt}` — `preferences`, `title`, `description`
  and `savedAt` survive in `metadata`/unknown fields.
* Bare AST documents (`{version, type: "math", style, children}`).
* Sidecar records (`equation_editor.eqbridge.model.EquationRecord` fields):
  `id`, `kind`, `ast`, `latex`, `style`, `numbering`, `rev`, `source`,
  `semantic_hash`, `created`, `updated`, `anchor`, `assets`, `extra`.
* Picture-container payloads (`schema: "formularly.equation.picture/1"` with
  `render` metrics): `size` is derived from `render.width_pt`,
  `render.height_pt` and `render.depth_pt`; `schema`, `render`, `ast_sha256`
  and the other picture fields stay in the payload; the whole-object `sha256`
  seal is stored as `pictureSeal` when it differs from the content hash.

## 2. Flavours

Priority order on read: JSON → drag descriptor → HTML → RTF → SVG → PNG →
editor JSON → OMML → MathML → LaTeX → plain text.  All lossless carriers are
read even after a winner is found so conflicting copies can be reported as
`conflicting payload in <carrier>`.

### 2.1 `application/x-formularly-equation+json`

Canonical payload JSON, UTF-8.  The primary form; no transformation.

### 2.2 `text/html`

Fragment for an inline equation:

```html
<img src="data:image/png;base64,..." alt="x equals a over b"
     style="width:42.5pt;height:22pt;vertical-align:-6.5pt"
     data-formularly-equation="<base64url payload>"
     data-formularly-id="eq_ABC123456789" data-formularly-rev="2"
     data-formularly-kind="inline" />
```

A display equation is a `<div class="formularly-equation
formularly-equation-display" style="text-align:center" ...>` wrapping the
picture.  Without a picture the carrier is a `<span>` with escaped alt text.
The data URI picture itself carries the payload in its PNG `iTXt` or SVG
metadata, so losing the attributes does not lose the equation.

The full document adds a `<meta name="formularly-equation" content="...">` in
the head and may wrap the carrier in `<!--StartFragment-->` /
`<!--EndFragment-->` markers.  On Windows the document is wrapped in the
CF_HTML `Version:0.9` header (`StartHTML`, `EndHTML`, `StartFragment`,
`EndFragment`, optional `SourceURL`); offsets are UTF-8 byte offsets and point
at the marked fragment.  `parse_cf_html` accepts wrapped or plain HTML and
falls back safely when offsets are stale.

The reader also accepts: any element with `data-formularly-equation` or
`data-formularly-payload`; `<script type="application/json">` carriers;
`<meta name="formularly-equation">`; `<!--formularly-equation:<token>-->`
comments; MathML `<annotation encoding="application/x-formularly-equation+json">`;
PNG/SVG data URIs; inline `<svg>` blocks.  Tokens are base64url (standard
base64 and raw JSON objects are accepted) and must parse as a payload object.
Presence of `<math>` or `m:oMath`/`msEquation` HTML without a payload is
reported as legacy `mathml`/`omml`.

### 2.3 `text/rtf`

```
{\rtf1\ansi\ansicpg1252\deff0\uc1
{\fonttbl{\f0\fnil\fcharset0 Cambria Math;}}
{\*\formularly <base64url payload, wrapped at 120 characters>}
\pard\plain {\pict\pngblip\picw4\pich2\picwgoal850\pichgoal440
<hex picture data>
}
}
```

* The payload destination is an RTF ignorable destination (`{\*\...}`), so
  Word and RichEdit render the picture and ignore the data.
* Display equations use `\pard\plain\qc`; inline equations `\pard\plain`.
* Picture goals come from `size` (twips); without a size record they fall back
  to 96 dpi (`px * 15`).
* Text is escaped with `\\`, `\{`, `\}`, `\uN?` for non-ASCII (signed 16-bit
  values, surrogate pairs for astral characters), `\line`, `\tab`.
* The picture also contains the payload in its PNG metadata, so a reader that
  only receives the `\pict` block still recovers the equation.

### 2.4 `image/png`

An `iTXt` chunk is inserted directly after `IHDR`, before `IDAT`:

```
length | "iTXt" | keyword "Formularly" \0 compression-flag 0 method 0 language \0 translated \0 base64url(payload) | CRC32
```

The picture chunks (`IHDR`, `IDAT`, `IEND`, and any other ancillary chunks)
are copied byte for byte; the result is deterministic and idempotent.  On
read, `tEXt`, `zTXt` and compressed `iTXt` chunks are accepted as well, and
keywords `Formularly`, `Formularly Equation`, `Formularly/...` and
`formularly.equation` all match (the `formularly.metrics` chunk is ignored).

### 2.5 `image/svg+xml`

The payload is added as the first child of the root `<svg>`:

```xml
<metadata id="formularly-equation">BASE64URL</metadata>
```

or, with `mode="attr"`, as `data-formularly-equation="BASE64URL"` on the root
element.  `<!--formularly-equation:BASE64URL-->` comments are also read, and a
`<metadata>` element whose text is a raw JSON payload object is accepted.  The
rest of the SVG source is not reformatted.

### 2.6 Drag descriptor `application/x-formularly-drag+json`

```json
{
  "format": "formularly-drag",
  "version": 1,
  "intent": "copy",
  "source": { "app": "Formularly", "documentId": "doc_9", "elementId": "eq_ABC123456789" },
  "equation": { "...": "canonical payload" }
}
```

`intent` is `copy` or `move`.  A drag payload carries the descriptor plus every
clipboard flavour for the same equation.

### 2.7 Legacy and text flavours

`application/x-latex` holds LaTeX, `text/plain` holds LaTeX or a linear
fallback.  Without a converter these are reported in `parsed.legacy`
(`{kind: "latex"|"text"|"omml"|"mathml", flavour, data}`) and `lossless` is
false.  With `converters={"latex": fn}` (or `omml`, `mathml`, `text`) the
callable receives the text (LaTeX/text) or bytes (OMML/MathML) and returns an
AST, a payload mapping or an `EquationPayload`; the result has
`source="legacy-<kind>"`, `lossless=false` and `metadata.convertedFrom`.

## 3. Platform format names

| Canonical flavour | Windows clipboard | macOS pasteboard | X11 / web |
|---|---|---|---|
| `application/x-formularly-equation+json` | `Formularly Equation` | `org.formularly.equation` | MIME |
| `text/html` | `HTML Format` (CF_HTML) | `public.html` | `text/html` |
| `text/rtf` | `Rich Text Format` | `public.rtf` | `text/rtf` |
| `image/png` | `PNG` | `public.png` | `image/png` |
| `image/svg+xml` | `image/svg+xml` | `public.svg-image` | `image/svg+xml` |
| `text/plain` | `Unicode Text` (UTF-16LE + NUL) | `public.utf8-plain-text` | `text/plain`, `UTF8_STRING` |
| `application/x-latex` | MIME name | `org.formularly.latex` | MIME |
| `application/x-formularly-drag+json` | `Formularly Drag` | `org.formularly.equation-drag` | MIME |

`to_platform(flavours, system)` / `from_platform(formats, system)` convert a
flavour map; `parse_flavours` also accepts these platform names directly.
Web targets receive raw HTML (a CF_HTML header is stripped).  On Windows,
`winclip.set_clipboard`/`get_clipboard` use `ctypes` directly and require no
third-party modules.

## 4. Identity, revision and reconciliation

| Operation | Result |
|---|---|
| copy within a document | new id, `rev=1`, `extra.lineage = {sourceId, sourceRev, duplicatedAt, documentId}` |
| move within the same document | id and revision preserved |
| copy or move to another document | new id, `rev=1`, lineage recorded |
| edit and save | `with_ast(...)` increments `rev`, recomputes `sha256`, updates `updated` |
| paste over an existing object with the same id | `merge_incoming` compares content hashes and revisions; equal content + newer revision wins; different content at the same revision is reported as `conflict` and resolved by `prefer_incoming` |

`reconcile_identity(local, incoming)` exposes the raw comparison
(`unchanged`, `newer_revision_same_content`, `older_revision_same_content`,
`incoming_newer`, `local_newer`, `conflict`, `different_identity`).

## 5. Robustness

* Every text token is validated as strict base64url/JSON before it is treated
  as a payload; malformed carriers are skipped and the next carrier is tried.
* HTML attributes and alt text are escaped on write; the reader uses the
  standard HTML parser and never evaluates scripts, styles or comments.
* RTF parsing uses an escape-aware brace scanner; nested groups such as
  `\blipuid` are ignored; unclosed groups yield no payload rather than an
  error.
* PNG parsing validates the signature, chunk bounds and CRCs; a corrupt
  picture yields no payload.
* SVG metadata extraction uses the XML parser when the document is well formed
  and a narrow fallback regex otherwise; no external entities are resolved by
  the writer and no network or file access is performed.
* Unknown payload fields round-trip unchanged; unknown flavours are ignored.
* Canonical JSON rejects NaN/Infinity and non-string object keys.

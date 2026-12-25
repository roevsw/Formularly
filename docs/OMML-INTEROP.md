# OMML interop notes

Reference for the conversion engine: how OMML maps to the Formularly AST,
how the AST is emitted back to clean OMML, what the validator checks, how
legacy documents are scanned and what a converted package contains.

## Namespaces

| Role | URI |
|---|---|
| Math (transitional) | `http://schemas.openxmlformats.org/officeDocument/2006/math` |
| Math (strict) | `http://purl.oclc.org/ooxml/officeDocument/math` |
| WordprocessingML | `http://schemas.openxmlformats.org/wordprocessingml/2006/main` |
| PowerPoint | `http://schemas.openxmlformats.org/presentationml/2006/main` |
| PowerPoint 2010 math wrapper | `http://schemas.microsoft.com/office/drawing/2010/main` (`a14:m`) |
| Markup compatibility | `http://schemas.openxmlformats.org/markup-compatibility/2006` |

Input elements are matched by namespace URI, not prefix.  Emitted OMML uses
the `m:` prefix and declares `xmlns:m` and `xmlns:w` on its root element.

## OMML → AST

| OMML | AST |
|---|---|
| `m:oMathPara` | root `style: "display"`; `m:oMathParaPr/m:jc` kept in `metadata.omml.jc` |
| `m:oMath` | root `style: "inline"` unless overridden |
| `m:r` | one `char` per code point, or a `text` node for `m:nor`/`m:lit`; `m:sty` and `m:scr` become roles/styles; `w:rPr/w:color` becomes `color` |
| `m:f` | `template: frac` with `props.variant` (`bar`, `slash` for `lin`, `beveled` for `skw`, `noBar`) and `props.ommlType` |
| `m:rad` | `template: root`; `degHide`/empty degree → one slot, `props.index: false` |
| `m:sSup`, `m:sSub`, `m:sSubSup` | `template: scripts` with `hasSub`/`hasSup` |
| `m:sPre` | `template: scripts` with `props.pre: true`; a nested `sSubSup` inside its argument becomes a tensor (`pre` + 5 slots) |
| `m:nary` | `template: nary` slots `[body, sub, sup, preSub, preSup]`; `chr` → `op`, `limLoc` → `limits` (`abovebelow`/`scripts`), `integral`, `operatorText` for multi-character operators |
| `m:d` | `template: fence` (`left`, `right`, optional `middle`); a single `m:f` type `noBar` in parentheses becomes `template: binom`; a single `m:eqArr`/pile becomes `template: cases`; a single matrix folds its delimiters into `matrix.props.fence` |
| `m:m` / `m:mr` / `m:e` | `matrix` with rectangular `rows[].cells`; `m:mcs/mc/mcPr/count+mcJc` → `props.colAligns` |
| `m:eqArr` | `pile`; `&` text and `m:aln` marks become `char` nodes with `props.alignMark: true`; `props.align` is `al` when marks are present |
| `m:acc` | `template: accent` with `props.kind` (hat, tilde, bar, vec, dot, ddot, ddot3, check, breve, ring, not, arrows, …) |
| `m:bar` | `template: overunder` kind `overline`/`underline` |
| `m:groupChr` | `template: overunder` kind `overbrace`/`underbrace`/`overarrow`/`underarrow`/… |
| `m:limLow`, `m:limUpp` | `template: nary` for big operators and limit names (`lim`, `max`, `min`, `sup`, `inf`, `det`, …); `template: arrow` over an arrow character; label slot on an existing over/under construct; otherwise `overunder` kind `overset`/`underset` |
| `m:func` | name nodes followed by the argument; a limit operator in the name becomes the `nary` operator with its body filled |
| `m:box`, `m:borderBox` | `box` node (`props.ommlTag`, `props.ommlBoxFlags`); strike flags (`strikeH`, `strikeV`, `strikeBLTR`, `strikeTLBR`) produce a `strike` node (`single`/`cross`, exact flags kept) |
| `m:phant` | `template: phantom` when `show` is false; otherwise its content |
| `m:r/m:aln` | `char '&'` with `props.alignMark: true` |
| Unknown math container | children are kept and the local name is reported (`unknown`) |

Run mapping details:

- `m:sty` `p` → `number` for digits, `function` for letters, otherwise role
  classification; `b` → `vector`; `bi` → `tensor`; `i`/absent → classifier.
- `m:scr` double-struck/fraktur/script/monospace/sans-serif → `blackboard`,
  `fraktur`, `script`, `mono`, `sans`.
- Unicode Mathematical Alphanumeric Symbols (U+1D400–U+1D7FF, letterlike
  `ℝ ℂ ℤ …`) are decoded to their base character with the corresponding
  role/style, so equations authored with those code points match normal runs.
- Space characters in runs map to `space` nodes: U+2003 quad, U+2004 thick,
  U+205F medium, U+2009 thin, U+2005 and ASCII space custom 0.25 em.

## AST → OMML

- Characters with role `text`/`chem-state` emit `m:nor`; vectors/tensors
  emit `m:sty b/bi`; blackboard/fraktur/script/mono/sans emit `m:scr` plus
  `m:sty p`; operators, relations, numbers and upright functions emit
  `m:sty p`; variables emit `m:sty i` (uppercase Greek upright).  Colour is
  written to `w:rPr/w:color`.
- `frac`: `variant` `bar` (default, no `m:fPr`), `slash` → `lin`, `beveled`
  → `skw`, `noBar` → `noBar`; an explicit `props.ommlType` wins when valid.
- `root`: `m:rad` with `degHide=1` and an empty `m:deg` when no index.
- `scripts`: `m:sSubSup`, `m:sSub`, `m:sSup`, or `m:sPre`; tensors nest
  `sSubSup` inside `sPre/m:e` in the schema order `sub`, `sup`, `e`.
- `nary`: `m:nary` with `chr`, `limLoc`, `subHide`/`supHide`; text operators
  (`operatorText`, multi-character names) become `m:func` with
  `limLow`/`limUpp` around the name run.
- `fence`: `m:d` with `begChr`, `endChr`, optional `sepChr`, `grow=1`;
  empty delimiters are written as `m:val=""`.
- `cases`: `m:d` (`{`/empty) around `m:eqArr` rows.  `binom`: `m:d` around
  `m:f` type `noBar`.  `matrix`: `m:m` with `m:mcs` runs grouped by equal
  alignment (`l`/`c`/`r` → `left`/`center`/`right`), optional `m:d` fence.
- `accent`, `overunder`, `arrow`, `box`, `strike`, `phantom` map to their
  OMML counterparts as listed above.  `strike` uses `m:borderBox` with
  `strikeH` or the two diagonal flags.
- Unsupported drawing-only constructs are listed by `omml_lossy_features`:
  `longdiv`, `chem-structure`, `orbital`, `lewis`, `chem-formula`,
  `chem-equation`, non-rectangular boxes, double/cross strike, matrix
  partition lines/gaps, and `piece`/`continued` fraction variants.  They are
  emitted as the closest text or structure so the file still opens, while the
  own-object payload keeps the originals losslessly.

## Validator

`validate_omml(xml_or_element, strict=False)` returns
`{"ok", "errors", "warnings", "stats"}`.  It checks:

- root is `m:oMath` or `m:oMathPara` in the math namespace; XML parses;
- every element is in the math namespace (only `w:rPr` allowed inside math);
- element order and required slots: `f` (`num`, `den`), `rad` (`deg?`, `e`),
  `sSup`/`sSub`/`sSubSup`, `sPre` (`sub`, `sup`, `e`), `nary`
  (`sub`, `sup`, `e`), `d` (`e+`), `m` (`mr+`), `mr` (`e+`), `eqArr`
  (`e+`), `acc`/`bar`/`box`/`borderBox`/`groupChr`/`phant` (`e`), `func`
  (`fName`, `e`), `limLow`/`limUpp` (`e`, `lim`);
- property elements only contain their allowed children and only appear
  first; `mc` requires `mcPr`;
- property values: `m:type` (`bar|skw|lin|noBar`), `m:sty`
  (`p|b|i|bi`), `m:scr`, `m:limLoc` (`subSup|undOvr`), `m:pos`
  (`top|bot`), `m:jc`, `m:mcJc`, `m:count` ≥ 1, boolean-valued flags;
- runs contain `m:t` (or `m:aln`/`m:brk`);
- unknown math elements are warnings by default and errors in `strict`;
- non-`m:` prefixes in serialised text are reported as warnings.

## Legacy scan

`scan_legacy(package_or_bytes_or_path)` walks effective content (resolving
`mc:AlternateContent` to the first understood `Choice`, else `Fallback`)
through:

- Word: `document.xml`, headers, footers, footnotes, endnotes, comments and
  glossary parts; equations inside paragraphs, tables, `w:txbxContent`,
  content controls, hyperlinks and tracked insertions (`w:ins`/`w:moveTo`)
  are found; deleted content (`w:del`/`w:moveFrom`) is skipped unless
  requested.  Complex-field result ranges are flagged in `context.in_fld`.
- PowerPoint: slides, notes, layouts, masters and handout masters.

Identity is taken from the innermost content-control tag (`meq:` or
`eqe:v1:`), a `meq_eq_`/`meqnum_` bookmark range, or the enclosing
PowerPoint shape name/description/tags (`MEQ_EQUATION`, `eqe.id`, …).  A
matching record in the `customXml` store is attached to each result.

## Converted package layout

| Part | Content |
|---|---|
| `word/media/formularly_<id>.svg` / `.png` (or `ppt/media/…`) | Picture drawn with the equation payload in `<metadata id="formularly-equation">` and a PNG `iTXt` chunk (`formularly.equation`) |
| `word/document.xml` etc. | `w:r/w:drawing/wp:inline` with `wp:extent`, `wp:docPr` name/description, PNG blip and `asvg:svgBlip`; inline runs carry `w:rPr/w:position` (negated baseline in half-points) |
| `ppt/slides/slideN.xml` | `p:pic` with `p:blipFill` + SVG blip, or `p:grpSp` holding the picture and a right-aligned number text box |
| `customXml/itemN.xml` | `meq:equations` store (legacy `urn:openmath:eq:1`, compatible with `eqbridge`) with `ast`, `latex`, `hashes`, `numbering`, `anchor`, `assets`, `extra`; an existing canonical `feq:equations` store (`urn:formularly:equation:1`) is read and updated in place with full payload JSON |
| relationships / `[Content_Types].xml` | Image relationships per document part, SVG/PNG defaults, customXml overrides |

The store record's `anchor` records the host part, `placement`
(`inline`/`display`) and the original legacy anchor.  `source` remains the
record's original source (or `omml-import` for newly adopted equations).

## Payload compatibility

`OwnEquationObject` reads and writes its canonical JSON payload
(`format: "formularly.equation"`, `version: 1`, `revision`, `hashes`
with `ast`/`payload`, `rendered`, `metadata`, `origin`) and also accepts:

- eqbridge `EquationRecord` dictionaries (`rev`, `semantic_hash`,
  `format_hash`, `extra`, `numbering`, `anchor`, …);
- picture payloads with `rev`/`render`/`metadata`/`hashes`/`ast_sha256`/
  `sha256` (the `formularly.equation.picture/1` shape produced by
  `equation_editor.eqpic`);
- payloads written with the `formularly-equation` format name.

PNG payload extraction accepts `formularly.equation`, `Formularly` and any
text chunk whose value is a JSON object containing `ast`; SVG extraction
accepts any `<metadata>` JSON object containing `ast`, including CDATA.

## Open hook and Convert to Word equation

- `auto_convert_on_open(source, options=None, renderer=None)` scans first; if
  no convertible legacy equation exists it returns the original bytes
  unchanged with `changed: false`.  Otherwise it converts and reports
  `changed: true`.
- `convert_own_document_to_omml(source, output=None, eq_ids=None)` replaces
  own pictures (or groups) with `m:oMath`/`m:oMathPara` rebuilt from the AST.
  Word output wraps the equation in a `meq_eq_<id>` bookmark; placement is
  restored from the record anchor; PowerPoint output recreates the legacy
  text box with an `a14:m` choice and fallback text and keeps any trailing
  number.
- Records of equations converted on request are flagged
  `extra.plainWordEquation = true`; later automatic conversion leaves them as
  Word equations and reports them in `preserved_word_equations`.

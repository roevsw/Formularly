# Formularly equations: MathML Core and accessibility reference

This note describes how `eqaccess` maps the Formularly equation AST to MathML,
screen-reader text and Office picture properties, and how the output maps to
WCAG 2.1 AA. It is written to drop into `docs/` alongside `ACCESSIBILITY.md`
and `FILE-FORMAT.md`.

## 1. AST to MathML Core

The default `mode="core"` writes only elements from the W3C MathML Core
Candidate Recommendation (24 June 2025): `math`, `semantics`, `annotation`,
`mrow`, `mi`, `mn`, `mo`, `mtext`, `ms`, `mspace`, `mfrac`, `msqrt`, `mroot`,
`mstyle`, `merror`, `mpadded`, `mphantom`, `msub`, `msup`, `msubsup`, `munder`,
`mover`, `munderover`, `mmultiscripts`, `mprescripts`, `mtable`, `mtr`, `mtd`,
`maction`, `annotation-xml`.

| AST | MathML Core output | Notes |
|---|---|---|
| `char` role variable/function | `<mi>` | single character; italic by default, `mathvariant="normal"` when upright |
| `char` role number | `<mn>` | digits, including bold/sans/mono digit code points |
| `char` role operator/relation/open/close/punctuation | `<mo>` | operators get `form="infix"`, delimiters `stretchy="true" fence="true"` |
| `text` | `<mtext>` | `function`, `chem`, `chem-state`, `variable` roles marked with `data-formularly-role` |
| `space` | `<mspace width="…em"/>` | thin 0.1667, medium 0.2222, thick 0.2778, quad 1, negthin −0.1667, or `em` |
| `template` `frac` | `<mfrac>` | `slash` → `linethickness="0"`; `beveled` → plain `mfrac` with `data-formularly-variant="beveled"` in Core, `bevelled="true"` in full; `piece` wraps in `mstyle displaystyle="false"` |
| `mixed` | `<mrow><mn>…</mn><mfrac>…</mfrac></mrow>` | whole number followed by a fraction |
| `binom` | `<mrow><mo>(</mo><mfrac linethickness="0">…</mfrac><mo>)</mo></mrow>` | |
| `root` | `<msqrt>` or `<mroot>` | `props.index` or a second slot selects `mroot` |
| `longdiv` | Core: `mrow` with divisor, `)`, overbar `mover` and `data-formularly="longdiv"`; full: `menclose notation="longdiv"` | approximation in Core because `menclose` is outside the Core element set |
| `scripts` | `<msub>`, `<msup>`, `<msubsup>`, `<mmultiscripts>` | pre-scripts after `<mprescripts/>`; tensor order is base, post-sub, post-sup, `<mprescripts/>`, pre-sub, pre-sup |
| `nary` | `<mrow data-formularly="nary" data-op="…">` with `<mo largeop="true" movablelimits="true" stretchy="false">` and `munderover`/`munder`/`mover` or `msubsup`/`msub`/`msup` | `limits="abovebelow"` or `auto` without `integral` places limits above/below |
| `fence` | `<mrow>` with prefix/postfix `<mo stretchy="true" fence="true">` | multiple slots are separated by the `middle` delimiter |
| `cases` | `<mrow data-formularly="cases"><mo>{</mo><mtable>…</mtable></mrow>` | rows split on `props.alignMark` |
| `accent` | `<mover accent="true">`, `<munder accentunder="true">`, `<msup>` for `prime`; `not` uses `mstyle` with `data-formularly="accent"` in Core | `vec`/wide accents use `stretchy="true"` |
| `overunder` | `mover`/`munder`; braces nest a `mover`/`munder` around the brace glyph | `overline`, `underline`, `overbrace`, `underbrace`, `overarrow`, `underarrow`, `overset`, `underset` |
| `arrow` | `<mrow>` with `mo` glyph and `munderover`/`mover`/`munder` labels | above label is the over-script, below label the under-script |
| `box` | Core: `<mstyle data-formularly="box" data-shape="…" style="border:…">`; full: `menclose notation="box\|roundedbox\|circle"` | fill becomes `background`, stroke `border-color` in Core |
| `strike` | Core: `<mstyle data-formularly="strike" data-kind="…" style="text-decoration:line-through">`; full: `menclose notation="horizontalstrike"` or `updiagonalstrike downdiagonalstrike` | |
| `phantom` | `<mphantom>` | |
| `chem-formula`, `chem-equation` | `<mrow data-formularly="…">` | children are serialised normally |
| `chem-structure`, `orbital`, `lewis` | `<mtext data-formularly="…">` with SMILES, configuration or element symbol | readable fallback; the AST annotation keeps the full node |
| `matrix` | `<mtable>` with optional fence `mo` pair | Core: per-cell `style="text-align:…"`; full: `columnalign`, `columnlines`, `rowlines`, `rowspacing`, `columnspacing` |
| `pile` | `<mtable>` of single cells | `align` may be `l`, `c`, `r` or `al` |

### Text variants

MathML Core removed the general `mathvariant` attribute. `eqaccess` therefore
encodes styled letters and digits as their Unicode Mathematical Alphanumeric
Symbols:

| AST role or `style` | MathML 3 attribute | MathML Core code point |
|---|---|---|
| `style: "bold"`, `vector`, `matrix` | `bold` | 𝐀…𝐳, 𝟎…𝟗 (U+1D400…) |
| `style: "italic"`, `variable` | `italic` | 𝐴…𝑧 (U+1D434…), automatic for `<mi>` |
| `tensor` | `bold-italic` | 𝑨…𝒛 (U+1D468…) |
| `blackboard` | `double-struck` | ℝ, ℕ, ℚ… and 𝔸…𝕫 (U+1D538…) |
| `fraktur` | `fraktur` | ℭ, ℌ, ℑ, ℜ, ℨ and 𝔞…𝔷 (U+1D504…) |
| `script` | `script` | ℬ, ℰ, ℱ, ℋ, ℐ, ℒ, ℳ, ℛ, ℯ, ℊ, ℴ and 𝒜…𝓏 |
| `mono` | `monospace` | 𝙰…𝚣, 𝟶…𝟿 (U+1D670…) |
| `sans` | `sans-serif` | 𝖠…𝗓, 𝟢…𝟫 (U+1D5A0…) |

Greek capitals and lowercase letters map to the bold, italic, bold-italic and
sans-serif Greek ranges where Unicode provides them. Single-character `<mi>`
with an upright role uses `mathvariant="normal"`, the one value MathML Core
keeps for cancelling automatic italic.

### Lossless annotation

Every serialised document contains, unless `semantics=False`:

```xml
<semantics>…presentation MathML…
  <annotation encoding="application/x-equation-editor+json"><![CDATA[{…AST…}]]></annotation>
</semantics>
```

The payload is canonical JSON (`sort_keys`, compact separators, UTF-8) and
`]]>` is split safely inside the CDATA payload. `parse_mathml` prefers this
annotation when present and returns the identical AST; the parser also accepts
the alias encoding `application/x-formularly-ast+json`.

## 2. Parsing third-party MathML

Without an annotation the parser converts presentation MathML structurally:
`mi`/`mn`/`mo`/`mtext`/`ms`, `mspace`, `mfrac`, `msqrt`, `mroot`, `msub`,
`msup`, `msubsup`, `mmultiscripts`, `mtable` (single column becomes a `pile`),
`munder`/`mover`/`munderover` (big operators and `lim`/`max`/`min`/`sup`/`inf`
become `nary`, labelled arrows become `arrow`, accents and braces become
`accent`/`overunder`), `menclose`, `mfenced`, `mstyle`, `mpadded`,
`mphantom`, `merror` and `maction`. Useful recognitions include:

- `<mrow><mo>(</mo><mtable>…</mtable><mo>)</mo></mrow>` becomes a `matrix` with
  the matching `fence` property;
- `<mrow><mo>{</mo><mtable>…</mtable></mrow>` becomes `cases`;
- `<mrow><mn>2</mn><mfrac>…</mfrac></mrow>` becomes `mixed`;
- `<mrow><mo>(</mo><mfrac linethickness="0">…</mfrac><mo>)</mo></mrow>`
  becomes `binom`;
- a big operator with following siblings absorbs those siblings as the `nary`
  body, as in standard MathML row semantics;
- `mathvariant` and Unicode math alphanumerics both restore the matching role.

The parser rejects `DOCTYPE` and `ENTITY` declarations before XML parsing and
raises `ValueError` for malformed input.

## 3. Spoken and linear text

`ast_to_speech` (and `speak_math`, `latex_to_speech`, `chem_speech`) produces
one deterministic sentence:

| Construct | Spoken form |
|---|---|
| fraction | `1 over 2`; slash/bevelled `1 divided by 2` |
| mixed number | `2 and 1 over 2` |
| binomial | `5 choose 2` |
| root | `square root of x`, `cube root of x`, `5 root of y` |
| scripts | `x squared`, `x cubed`, `x to the power of n`, `x subscript n cubed` |
| n-ary | `integral from 0 to 1 of x squared`, `sum from k equals 1 to n of k` |
| fence | `open parenthesis x plus 1 close parenthesis` |
| cases | `cases: x greater than or equal to 0; minus x` |
| accent | `x hat`, `vector v`, `x dot`, `x double dot` |
| over/under | `x with label above`, `x with label below`, `A bar` |
| arrow | `right arrow with heat above and pressure below` |
| matrix | `2 by 2 matrix: 1, 2; 3, 4` |
| pile | `stacked: a; b` |
| box/strike | `boxed x`, `struck through x` |
| chemistry | `2 H 2 plus O 2 yields 2 H 2 O` |

`linear_text` is the compact Unicode form used for tooltips and `<title>`:
`x = (-b ± √(b² - 4ac))/(2a)`, `[1, 2; 3, 4]`, `C(n, k)`, `xₙ³`, `√[3](x)`.
`alt_text` adds a final full stop and optional length cap; OOXML descriptions
are capped at 255 characters with an ellipsis.

## 4. OOXML, SVG and HTML fields

| Host | Field | Value |
|---|---|---|
| Word DrawingML | `wp:docPr/@name` | `Formularly Equation <index or id>` |
| Word DrawingML | `wp:docPr/@descr` | spoken sentence (≤ 255 characters) |
| Word DrawingML | `wp:docPr/@title` | linear form |
| Word picture | `pic:cNvPr/@name`, `@descr` | same values as `wp:docPr` |
| Word VML object | `v:shape/@alt`, `v:imagedata/@o:title` | spoken sentence / linear form |
| PowerPoint picture | `p:cNvPr/@name`, `@descr`, `@title` | same values as `wp:docPr` |
| SVG root | `role="img"`, `focusable="false"`, `aria-labelledby="eq-title eq-desc"`, optional `lang`, `tabindex="0"` when interactive | from `svg_a11y_attrs` |
| SVG children | `<title id="eq-title">` linear, `<desc id="eq-desc">` spoken | from `svg_a11y_markup` |
| HTML wrapper | `role="math"`, `aria-label="…"`, optional `lang`, `tabindex="0"` | from `html_equation` |
| HTML fallback image | `<img src alt title>` | from `html_img_attrs` |
| MathML root | `display="block\|inline"`, `alttext="…"` | from `to_mathml` |

Word equations placed through VML `w:object` have no `wp:docPr`; the audit
accepts either `v:shape/@alt` or `v:imagedata/@o:title` as the description, and
also reads `wp:docPr/@descr` with `pic:cNvPr/@descr` as a fallback.

## 5. WCAG 2.1 AA coverage

| Criterion | How the output supports it | Checked by |
|---|---|---|
| 1.1.1 Non-text Content | every equation picture carries a spoken description in `wp:docPr`/`pic:cNvPr`/`p:cNvPr`, VML `alt`/`o:title`, SVG `<desc>` and HTML `alt`; MathML has `alttext` | `audit_ooxml`, `audit_svg`, `audit_html`, `audit_mathml` |
| 1.3.1 Info and Relationships | MathML preserves structure (fractions, scripts, tables, matrices); `<semantics>` keeps the AST; `<mtable>` rows/cells mirror matrices | `audit_mathml` |
| 1.3.2 Meaningful Sequence | MathML tokens and matrix cells are emitted in reading order; spoken text follows the same order | speech tests |
| 1.4.1 Use of Color | colour is carried by `mathcolor` and never required to understand the equation; the spoken form is colour-independent | save/reopen and speech tests |
| 1.4.3 Contrast (Minimum) | rendering theme/ink choice; the module preserves colour but does not evaluate contrast | not checked here |
| 1.4.4 Resize Text | MathML scales with the surrounding font; SVG is vector | renderer |
| 1.4.10 Reflow | MathML line layout and SVG `viewBox` scale; display equations use block layout | renderer |
| 2.4.7 Focus Visible | interactive SVG/HTML wrappers accept `tabindex="0"` for the host focus ring | `svg_a11y_attrs(interactive=True)` |
| 3.1.1 Language of Page | `lang` is written to SVG/HTML wrappers when supplied | `svg_a11y_markup`, `html_equation` |
| 4.1.2 Name, Role, Value | `role="img"`/`role="math"` with `aria-labelledby`/`aria-label`, `<title>`/`<desc>`, picture names and alt text | all audit entry points |

Audit reports are deterministic: findings sort by part, code, message and
severity, and `to_dict()` returns:

```json
{
  "ok": true,
  "source": "document.docx",
  "summary": {"errors": 0, "warnings": 0, "equations": 1, "parts_scanned": 1, "docx_parts": 1, "drawings": 1},
  "findings": [{"severity": "error", "code": "ooxml.missing-alt-text", "message": "…", "part": "word/document.xml"}]
}
```

The command exits 0 when every report is `ok` and 1 otherwise; unreadable or
malformed inputs exit 2 with a message on standard error.

## 6. Limits

- Contrast and colour-vision checks belong to the rendered themes rather than
  the equation data; this module checks presence and naming, not pixels.
- Core approximations for boxes, strikes, `not`, long division and chemistry
  are presentational fallbacks; the lossless AST annotation is the source of
  truth for editing and re-export.
- MathML Core table alignment relies on `style="text-align:…"` in cells; full
  MathML 3 consumers receive the table attributes instead.

## 7. References

- W3C, *MathML Core*, Candidate Recommendation Snapshot, 24 June 2025.
- W3C, *Mathematical Markup Language (MathML) Version 3.0*, 2nd Edition.
- W3C, *Web Content Accessibility Guidelines (WCAG) 2.1*.
- W3C, *Accessible Rich Internet Applications (WAI-ARIA) 1.2*, `math` role.
- ECMA-376, *Office Open XML*, Part 1: DrawingML picture properties
  (`wp:docPr`, `pic:cNvPr`, `p:cNvPr`) and VML (`v:shape`, `v:imagedata`).

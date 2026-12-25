# Equation typography: baseline, sizing and display placement

Formularly draws its own equation objects as vector pictures and stores the
lossless equation next to the picture. This note defines how the layout box
becomes the integer sizes and offsets Word and PowerPoint understand, so that
inline equations sit on the text baseline, scale with the surrounding text,
and display equations are centred on their own line.

## 1. The layout box

The layout engine works in em units with the math baseline at `y = 0` and `y`
growing downward. A laid-out equation is a box with:

| Quantity | Meaning |
|---|---|
| `width` | advance width from the left edge to the right edge |
| `height` | distance from the baseline to the top edge (ascent) |
| `depth` | distance from the baseline to the bottom edge (descent) |

At font size `S` points the picture is `width × S` wide, `height × S` above
the baseline and `depth × S` below it. Every other number is derived from
those three values and `S`.

If the renderer pads the canvas around the ink (the browser renderer pads by
0.2 em on every side by default), the picture box is the padded box:
`height_picture = height + top_pad` and `depth_picture = depth + bottom_pad`.
The baseline distance from the picture bottom is always `depth_picture`.

## 2. Units and rounding

| Unit | Per point | Used by |
|---|---|---|
| point (pt) | 1 | font size, SVG/CSS, WMF placeable bounds are 1/32 pt |
| twip | 20 | `w:dxaOrig`, `w:dyaOrig`, page and table geometry |
| half-point | 2 | `w:position`, `w:sz` |
| EMU | 12700 | DrawingML `wp:extent`, `a:ext`, `a:off` |
| 1/32 pt | 32 | WMF placeable bounding box |
| 1/16 pt | 16 | baseline record in the picture comment stream |
| HIMETRIC (0.01 mm) | 2540/72 | `p:oleObj/@imgW`, `@imgH` in PowerPoint |

Conversions use decimal arithmetic on the shortest representation of the
input value and round half away from zero, so negative positions (lowered
pictures) round symmetrically and values such as `96.3` pt convert to exactly
`1223010` EMU. EMU and twip values are computed from the point size, never by
accumulating rounded values, so resizing an equation to another font size
does not drift.

## 3. Baseline anchoring in Word

Word places the bottom edge of an inline picture on the text baseline, then
applies the run property `w:position` (signed half-points; positive raises,
negative lowers). To align the picture's internal math baseline with the text
baseline, lower it by the picture depth:

```
depth_pt = depth_em × S
k        = ceil(2 × depth_pt)            # half-points, float tolerance 1e-9
pad_pt   = k / 2 − depth_pt              # 0 ≤ pad_pt < 0.5
w:position = −k                          # half-points
```

Because `w:position` is integral in half-points, the picture canvas is
extended at the bottom by `pad_pt` of transparent space. The baseline then
lies exactly `k / 2` points above the picture bottom, Word lowers the picture
by `k / 2` points, and the residual baseline error is zero. Without the
padding, rounding the position alone leaves up to 0.25 pt of error.

The picture geometry and the values written to the document are:

| Value | Formula |
|---|---|
| picture height | `height_pt + depth_pt + pad_pt` |
| baseline above picture bottom | `depth_pt + pad_pt = k / 2` |
| `wp:extent/@cx`, `a:ext/@cx` | `round(width_pt × 12700)` |
| `wp:extent/@cy`, `a:ext/@cy` | `round((height_pt + depth_pt + pad_pt) × 12700)` |
| `w:dxaOrig` | `round(width_pt × 20)` |
| `w:dyaOrig` | `round((height_pt + depth_pt + pad_pt) × 20)` |
| `w:rPr/w:position/@w:val` | `−k` |
| baseline record (1/16 pt) | `round((depth_pt + pad_pt) × 16) = 8k` |
| VML `style` | `width:<width_pt>pt;height:<picture height_pt>pt` |

The renderer adds the padding band at the bottom of the picture: the SVG
`viewBox` keeps the same top-left origin and increases only its height, and
the raster fallback gains transparent rows at the bottom. The baseline stays
`height_pt` below the top edge.

When a picture already exists and cannot be padded, the nearest half-point can
be used instead: `k = round(2 × depth_pt)` with `pad_pt = 0`. The signed
residual is `depth_pt − k / 2` (positive means the ink sits above the text
baseline, negative below) and is bounded by 0.25 pt.

## 4. Measured reference values

The three Word/PowerPoint sample documents written by a classic equation editor agree
with the rule above to the unit:

| | Blank equation | Quadratic formula |
|---|---|---|
| WMF placeable bounds (1/32 pt) | 288 × 448 | 3072 × 1120 |
| Picture size (pt) | 9 × 14 | 96 × 35 |
| Baseline record (1/16 pt) | 32 | 192 |
| Baseline distance (pt) | 2 | 12 |
| `w:position` (half-points) | −4 | −24 |
| `w:dxaOrig` × `w:dyaOrig` (twips) | 180 × 279 | 1920 × 700 |
| VML displayed size (pt) | 9.35 × 14.05 | 96.3 × 34.6 |
| PowerPoint frame `a:ext` (EMU) | — | 1219200 × 444500 |
| PowerPoint `imgW` × `imgH` (EMU) | — | 1218960 × 444240 |

Observations that matter when writing and reading own objects:

* The baseline record and `w:position` are two representations of the same
  number: `baseline_pt = baseline_16ths / 16 = −w:position / 2`. The record is
  four times finer and belongs inside the picture, so a document service can
  recover the exact offset if Word rounds or rewrites the run property.
* The WMF placeable bounds are in 1/32 pt even though the header's
  units-per-inch field reads 2305 or 2308; `bounds / 32` gives the exact point
  size that `dxaOrig`/`dyaOrig` and the PowerPoint frame carry.
* For the blank equation that editor reports 279 twips (`13.95` pt) for
  `dyaOrig` while its metafile frame is 14.0 pt (280 twips). The values are
  stored independently by the producer; own objects derive both from the same
  rendered picture and stay consistent.
* The VML `style` in the samples differs from the metafile frame by up to
  1.1 % (96.3 × 34.6 versus 96 × 35). Own objects emit the exact point size in
  both VML and DrawingML so the displayed box equals the measured picture.
* PowerPoint stores the quadratic metafile without the 22-byte placeable
  header; the comment record still carries the 3072 × 1120 frame rectangle.
  `imgW`/`imgH` are the frame converted to HIMETRIC and rounded down
  (`floor(96 × 2540 / 72) × 360 = 1218960`). Readers use the frame extent
  (`p:xfrm/a:ext`), not `imgW`/`imgH`, as the authoritative size.

## 5. Inline equations and surrounding text

The picture is rendered at the effective font size of its run. The size is
resolved in Word order:

1. `w:rPr/w:sz` of the equation run (half-points),
2. `w:pPr/w:rPr/w:sz` of the paragraph,
3. the paragraph style's `w:rPr/w:sz`, following `w:basedOn`,
4. `w:docDefaults/w:rPrDefault/w:rPr/w:sz`,
5. 11 pt when a document defines none.

The layout box is expressed in em units, so changing the size scales every
extent from the same em box (`metrics.at_font_size(target_pt)`) and never
rescales already-rounded EMU values. A picture that Word already holds is
fixed in EMU; when the surrounding text size changes, the equation is
re-rendered at the new size by the insert or format-all path.

Line box contribution of a lowered picture:

* ascent = picture height − `k / 2` = `height_pt` (with bottom padding),
* descent = `k / 2` = `depth_pt + pad_pt`.

A tall equation grows its line by `max(0, ascent − text ascent) +
max(0, descent − text descent)`. Paragraphs containing inline equations must
use automatic or `atLeast` line spacing; `w:lineRule="exact"` clips lowered
pictures. Equations are not placed in `w:vertAlign` runs: nested
superscripts and subscripts are part of Formularly's own layout (scripts 58 %
and scripts of scripts 42 % of the base size, the classic book sizes), not
Word run formatting.

## 6. Display equations

A display equation has its own paragraph and uses the same baseline anchor,
so the equation's math axis and any equation number share the text baseline.
Horizontal placement uses the section geometry:

```
usable   = page_width − margin_left − margin_right − gutter
column   = usable                              (one column)
column   = floor((usable − (columns − 1) × column_space) / columns)
content  = column − indent_left − indent_right
centre   = indent_left + round(content / 2)     # twips, half up
right    = indent_left + content
```

`w:tabs` gets a centre tab at `centre` and a right tab at `right`. Run order:

| Kind | Runs |
|---|---|
| unnumbered | `TAB` · equation (`TAB` moves to the centre tab; the picture is centred on it) |
| right-numbered | `TAB` · equation · `TAB` · number |
| left-numbered | number · `TAB` · equation |

The number itself stays a normal `SEQ`/`REF` field inside a bookmark, so
renumbering and cross-references continue to work. An unnumbered display
equation may instead use paragraph centring (`w:jc="center"`); the horizontal
offset from the text area's left edge is `(content − width) / 2` twips. An
equation wider than the column overflows symmetrically; scaling down is
optional and never alters the equation data.

Inside a table cell the same formula applies to the cell text area:
`cell width` from `w:tcW` (dxa) or the spanned `w:gridCol` columns, minus
`w:tcMar`/`w:tblCellMar` left and right margins (108 twips when unspecified),
minus paragraph indents. Tab stops are only added when the text area is at
least 720 twips (half an inch) wide; narrower cells centre the equation and
place the number after it separated by a space.

In PowerPoint an equation is a floating frame positioned in EMU. Its size is
the same `width_emu × height_emu` rectangle; centring within a region is
`round((container − content) / 2)`. When a frame must fit a maximum box,
scale both sides by the same factor (`fit_preserve_aspect`).

## 7. Layout constructs

* **Fractions** sit on the math axis; the depth comes from the denominator
  and the fraction bar padding, and is padded to the half-point grid like
  every other box.
* **Large operators**: limits above and below extend the box height and
  depth; inline scripts attach to the right and extend the box less. Both use
  the same anchor formula.
* **Multi-line layouts** (matrices, cases, piles, equation arrays): `y = 0` is
  the first row's baseline, `depth` reaches the bottom of the last row. The
  anchor lowers the picture by that depth, aligning the first-row baseline
  with the surrounding text; subsequent rows sit below it.
* **Radicals, accents, fences, boxes and chemistry drawings** already report
  their stroke and glyph extents in `height`/`depth`; no special-case
  typography is applied.
* **Empty equations** carry the layout engine's placeholder box
  (`height = 0.5 em`, `depth = 0.16 em`), so they still have a valid anchor.

## 8. Validation rules

A picture anchor is consistent when all of the following hold:

1. `width_pt`, `height_pt`, `depth_pt`, `font_size_pt` are finite and
   non-negative (font size positive).
2. `width_emu = round(width_pt × 12700)` and
   `height_emu = round(picture_height_pt × 12700)`.
3. `dxa_orig = round(width_pt × 20)` and
   `dya_orig = round(picture_height_pt × 20)`.
4. `baseline_16ths = round((depth_pt + pad_bottom_pt) × 16)`.
5. For padded anchors `residual_pt = depth_pt + pad_bottom_pt + position / 2`
   is zero and `|position| ≤ 3168`.
6. `pad_bottom_pt` is in `[0, 0.5)` for padded anchors; nearest-half-point
   anchors report `|residual_pt| ≤ 0.25`.

The stored picture record carries `width_pt`, `height_pt`, `depth_pt`,
`pad_bottom_pt`, `font_size_pt`, `baseline_16ths` and `position_halfpoints`
so a reader can reconstruct and check the anchor even when Word has rewritten
the surrounding run properties.

## 9. Known considerations

* Consumers that ignore `w:position` (some non-Word viewers) place the
  picture bottom on the baseline. The baseline record in the picture still
  describes the correct offset, so a re-export or document service can restore
  it.
* That editor's metafile format and its sample documents were used only to
  measure sizes and offsets; no files, fonts or code of other editors are
  included in Formularly.
* Fonts: the SVG fallback emitted by the Python renderer uses glyph outlines,
  so it looks the same everywhere; the live editor renders with the bundled
  STIX Two Math font. The anchor arithmetic is independent of which outline or
  font produced the box.

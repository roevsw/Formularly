/**
 * Equation typography metrics for Word and PowerPoint equation objects.
 *
 * The layout engine returns an em box (w, h, d) relative to the math
 * baseline. This module turns that box into the integer sizes OOXML needs
 * (EMU, twips, half-points) and into the inline baseline anchor. Word lowers
 * an inline picture by `w:position` half-points; because the unit is a
 * half-point, the depth is padded up to the next half-point and the padding
 * is added to the picture canvas, which makes the baseline error exactly
 * zero instead of up to 0.25 pt.
 */

export const EMU_PER_INCH = 914400;
export const EMU_PER_PT = 12700;
export const TWIPS_PER_INCH = 1440;
export const TWIPS_PER_PT = 20;
export const HALFPOINTS_PER_PT = 2;
export const POINTS_PER_INCH = 72;
export const WMF_UNITS_PER_PT = 32;
export const BASELINE_UNITS_PER_PT = 16;
export const HIMETRIC_PER_INCH = 2540;
export const EMU_PER_HIMETRIC = 360;
export const EMU_PER_TWIP = 635;

export const W_POSITION_LIMIT_HALFPOINTS = 3168;
export const HALF_POINT_EPS = 1e-9;
export const DEFAULT_CELL_MARGIN_TWIPS = 108;
export const MIN_TABLE_TAB_WIDTH_TWIPS = 720;

/** Split a finite number into sign, decimal digits and base-10 exponent. */
function decimalParts(value) {
  let text = String(value).trim();
  let sign = 1;
  if (text.startsWith('-')) { sign = -1; text = text.slice(1); }
  let exp = 0;
  const eIdx = text.search(/[eE]/);
  if (eIdx >= 0) { exp = parseInt(text.slice(eIdx + 1), 10); text = text.slice(0, eIdx); }
  const dot = text.indexOf('.');
  let digits = text;
  let frac = 0;
  if (dot >= 0) { digits = text.slice(0, dot) + text.slice(dot + 1); frac = text.length - dot - 1; }
  digits = digits.replace(/^0+(?=\d)/, '');
  return { sign, digits: BigInt(digits || '0'), exp: exp - frac };
}

/** Multiply by an integer factor and round half away from zero, in decimal. */
function mulRoundHalfAway(value, factor) {
  if (!Number.isFinite(value)) throw new RangeError('value must be finite');
  const { sign, digits, exp } = decimalParts(value);
  let num = digits * BigInt(factor);
  if (exp >= 0) {
    num *= 10n ** BigInt(exp);
  } else {
    const denom = 10n ** BigInt(-exp);
    const q = num / denom;
    const r = num % denom;
    num = r * 2n >= denom ? q + 1n : q;
  }
  return sign * Number(num);
}

/** Round to nearest integer with ties away from zero (not banker's rounding). */
export function roundHalfAway(value) {
  return mulRoundHalfAway(value, 1);
}

export function ptToEmu(pt) { return mulRoundHalfAway(pt, EMU_PER_PT); }
export function ptToTwips(pt) { return mulRoundHalfAway(pt, TWIPS_PER_PT); }
export function ptToHalfpoints(pt) { return mulRoundHalfAway(pt, HALFPOINTS_PER_PT); }
export function emuToPt(emu) { return Number(emu) / EMU_PER_PT; }
export function twipsToPt(twips) { return Number(twips) / TWIPS_PER_PT; }
export function halfpointsToPt(hp) { return Number(hp) / HALFPOINTS_PER_PT; }

/** Format a point size with at most `places` decimals, no trailing zeros. */
export function formatPt(value, places = 3) {
  const text = Number(value).toFixed(places).replace(/0+$/, '').replace(/\.$/, '');
  return text === '' || text === '-0' ? '0' : text;
}

export function vmlSizeStyle(widthPt, heightPt, places = 3) {
  return `width:${formatPt(widthPt, places)}pt;height:${formatPt(heightPt, places)}pt`;
}

function extractBox(layout) {
  if (layout && typeof layout === 'object') {
    if ('w' in layout && 'h' in layout && 'd' in layout) {
      return { widthEm: Number(layout.w), heightEm: Number(layout.h), depthEm: Number(layout.d) };
    }
    if ('width' in layout && 'height' in layout && 'depth' in layout) {
      return { widthEm: Number(layout.width), heightEm: Number(layout.height), depthEm: Number(layout.depth) };
    }
  }
  throw new TypeError('layout must expose w/h/d or width/height/depth');
}

function checkBox(widthEm, heightEm, depthEm) {
  for (const [name, value] of [['width_em', widthEm], ['height_em', heightEm], ['depth_em', depthEm]]) {
    if (!Number.isFinite(value)) throw new RangeError(`${name} must be finite`);
    if (value < 0) throw new RangeError(`${name} must be non-negative`);
  }
}

/** Convert a layout result (ink box) to the rendered picture box in em. */
export function pictureBoxFromLayout(layout, padding = {}) {
  const { widthEm, heightEm, depthEm } = extractBox(layout);
  const uniform = padding.paddingEm ?? 0;
  const left = uniform + (padding.left ?? padding.leftPadEm ?? 0);
  const right = uniform + (padding.right ?? padding.rightPadEm ?? 0);
  const top = uniform + (padding.top ?? padding.topPadEm ?? 0);
  const bottom = uniform + (padding.bottom ?? padding.bottomPadEm ?? 0);
  const box = {
    widthEm: widthEm + (left + right),
    heightEm: heightEm + top,
    depthEm: depthEm + bottom,
  };
  checkBox(box.widthEm, box.heightEm, box.depthEm);
  return box;
}

/**
 * Half-point quantisation: returns `{ k, padPt }` with
 * `depthPt + padPt === k / 2`.
 */
export function halfPointQuantities(depthPt, quantize = 'ceil') {
  if (!Number.isFinite(depthPt)) throw new RangeError('depth_pt must be finite');
  if (depthPt < 0) throw new RangeError('depth_pt must be non-negative');
  const doubled = depthPt * 2;
  if (quantize === 'ceil') {
    let k = Math.max(0, Math.ceil(doubled - HALF_POINT_EPS));
    let pad = k / 2 - depthPt;
    if (pad < 0) pad = 0;
    return { k, padPt: pad };
  }
  if (quantize === 'nearest') {
    return { k: Math.max(0, roundHalfAway(doubled)), padPt: 0 };
  }
  throw new RangeError("quantize must be 'ceil' or 'nearest'");
}

function anchorFromParts(widthPt, heightPt, depthPt, fontSizePt, quantize) {
  if (!(Number.isFinite(fontSizePt) && fontSizePt > 0)) throw new RangeError('font_size_pt must be positive');
  const { k, padPt } = halfPointQuantities(depthPt, quantize);
  const positionHalfpoints = -k;
  const pictureHeightPt = heightPt + depthPt + padPt;
  const baselineOffsetPt = depthPt + padPt;
  const residualPt = baselineOffsetPt + halfpointsToPt(positionHalfpoints);
  const baseline16ths = roundHalfAway(baselineOffsetPt * 16);
  const descentPt = Math.max(0, -halfpointsToPt(positionHalfpoints));
  const anchor = {
    widthPt,
    heightPt,
    depthPt,
    fontSizePt,
    quantize,
    padBottomPt: padPt,
    padBottomEm: padPt / fontSizePt,
    positionHalfpoints,
    positionPt: halfpointsToPt(positionHalfpoints),
    pictureHeightPt,
    widthEmu: ptToEmu(widthPt),
    heightEmu: ptToEmu(pictureHeightPt),
    dxaOrig: ptToTwips(widthPt),
    dyaOrig: ptToTwips(pictureHeightPt),
    baseline16ths,
    baselineOffsetPt,
    residualPt,
    ascentPt: pictureHeightPt - descentPt,
    descentPt,
    exactBaseline: Math.abs(residualPt) <= 1e-9,
  };
  anchor.vmlStyle = vmlSizeStyle(anchor.widthPt, anchor.pictureHeightPt);
  return anchor;
}

/** Compute the OOXML anchor from a layout box in em units. */
export function computeAnchor(layout, fontSizePt = 12, options = {}) {
  const box = pictureBoxFromLayout(layout, options);
  const quantize = options.quantize ?? 'ceil';
  const size = Number(fontSizePt);
  return anchorFromParts(box.widthEm * size, box.heightEm * size, box.depthEm * size, size, quantize);
}

/** Compute the OOXML anchor from absolute point sizes (width, ascent, depth). */
export function anchorFromPoints(widthPt, heightPt, depthPt, fontSizePt = 12, options = {}) {
  const quantize = options.quantize ?? 'ceil';
  return anchorFromParts(Number(widthPt), Number(heightPt), Number(depthPt), Number(fontSizePt), quantize);
}

export function extraLineGrowthPt(anchor, textAscentPt, textDescentPt) {
  return Math.max(0, anchor.ascentPt - textAscentPt) + Math.max(0, anchor.descentPt - textDescentPt);
}

export function pngSizePx(anchor, dpi) {
  return {
    width: Math.max(1, roundHalfAway(anchor.widthPt / 72 * dpi)),
    height: Math.max(1, roundHalfAway(anchor.pictureHeightPt / 72 * dpi)),
  };
}

export function wAttributes(anchor) {
  return {
    position: String(anchor.positionHalfpoints),
    dxaOrig: String(anchor.dxaOrig),
    dyaOrig: String(anchor.dyaOrig),
  };
}

export function validateAnchor(anchor, metrics = null, tolerancePt = 1e-6) {
  const issues = [];
  if (anchor.widthPt < 0 || anchor.heightPt < 0 || anchor.depthPt < 0) issues.push('negative extent');
  if (!Number.isFinite(anchor.widthPt) || !Number.isFinite(anchor.pictureHeightPt)) issues.push('non-finite extent');
  if (!(anchor.fontSizePt > 0)) issues.push('font size must be positive');
  if (anchor.padBottomPt < 0) issues.push('negative bottom padding');
  if (anchor.widthEmu !== ptToEmu(anchor.widthPt)) issues.push('width EMU does not match width points');
  if (anchor.heightEmu !== ptToEmu(anchor.pictureHeightPt)) issues.push('height EMU does not match picture height points');
  if (anchor.dxaOrig !== ptToTwips(anchor.widthPt)) issues.push('dxaOrig does not match width points');
  if (anchor.dyaOrig !== ptToTwips(anchor.pictureHeightPt)) issues.push('dyaOrig does not match picture height points');
  const expected = roundHalfAway((anchor.depthPt + anchor.padBottomPt) * 16);
  if (Math.abs(anchor.baseline16ths - expected) > 1) issues.push('baseline record does not match picture geometry');
  if (Math.abs(anchor.positionHalfpoints) > W_POSITION_LIMIT_HALFPOINTS) issues.push('w:position outside the signed half-point range');
  const residual = anchor.baselineOffsetPt + halfpointsToPt(anchor.positionHalfpoints);
  if (anchor.quantize === 'ceil') {
    if (Math.abs(residual) > tolerancePt) issues.push('baseline residual is not zero');
    if (Math.abs(anchor.baselineOffsetPt + halfpointsToPt(anchor.positionHalfpoints)) > tolerancePt) {
      issues.push('padded depth does not equal the lowered position');
    }
  } else if (anchor.quantize === 'nearest') {
    if (Math.abs(residual) > 0.25 + tolerancePt) issues.push('baseline residual exceeds half a half-point');
  } else {
    issues.push(`unknown quantization mode ${anchor.quantize}`);
  }
  if (metrics) {
    if (Math.abs(anchor.widthPt - metrics.widthPt) > tolerancePt) issues.push('width differs from metrics');
    if (Math.abs(anchor.heightPt - metrics.heightPt) > tolerancePt) issues.push('ascent differs from metrics');
    if (Math.abs(anchor.depthPt - metrics.depthPt) > tolerancePt) issues.push('depth differs from metrics');
  }
  return issues;
}

/** First positive half-point size in run, style, document-default order. */
export function resolveFontSizePt(runSzHalfpoints = null, styleSzHalfpoints = null,
                                  defaultSzHalfpoints = null, fallbackPt = 11) {
  for (const value of [runSzHalfpoints, styleSzHalfpoints, defaultSzHalfpoints]) {
    if (value != null && Number(value) > 0) return Number(value) / 2;
  }
  return Number(fallbackPt);
}

// ---------------------------------------------------------------------------
// Display geometry
// ---------------------------------------------------------------------------
export function normalizeSection(section = {}) {
  return {
    pageWidthTwips: section.pageWidthTwips ?? 12240,
    pageHeightTwips: section.pageHeightTwips ?? 15840,
    marginLeftTwips: section.marginLeftTwips ?? 1440,
    marginRightTwips: section.marginRightTwips ?? 1440,
    marginTopTwips: section.marginTopTwips ?? 1440,
    marginBottomTwips: section.marginBottomTwips ?? 1440,
    gutterTwips: section.gutterTwips ?? 0,
    columns: section.columns ?? 1,
    columnSpaceTwips: section.columnSpaceTwips ?? 720,
  };
}

export function columnWidthTwips(section = {}) {
  const s = normalizeSection(section);
  const usable = Math.max(0, s.pageWidthTwips - s.marginLeftTwips - s.marginRightTwips - s.gutterTwips);
  const n = Math.max(1, Math.trunc(s.columns));
  if (n === 1) return usable;
  return Math.max(0, Math.floor((usable - (n - 1) * s.columnSpaceTwips) / n));
}

export function displayGeometry(section = {}, options = {}) {
  const indentLeft = options.indentLeftTwips ?? 0;
  const indentRight = options.indentRightTwips ?? 0;
  const minTabWidth = options.minTabWidthTwips ?? MIN_TABLE_TAB_WIDTH_TWIPS;
  const column = columnWidthTwips(section);
  const content = Math.max(0, column - indentLeft - indentRight);
  const centre = indentLeft + roundHalfAway(content / 2);
  return {
    columnWidthTwips: column,
    contentWidthTwips: content,
    indentLeftTwips: indentLeft,
    indentRightTwips: indentRight,
    centreTwips: centre,
    rightTwips: indentLeft + content,
    minTabWidthTwips: minTabWidth,
  };
}

export function tableCellGeometry(cellWidthTwips, options = {}) {
  const marginLeft = options.cellMarginLeftTwips ?? DEFAULT_CELL_MARGIN_TWIPS;
  const marginRight = options.cellMarginRightTwips ?? DEFAULT_CELL_MARGIN_TWIPS;
  const indentLeft = options.indentLeftTwips ?? 0;
  const indentRight = options.indentRightTwips ?? 0;
  const minTabWidth = options.minTabWidthTwips ?? MIN_TABLE_TAB_WIDTH_TWIPS;
  const column = Math.max(0, cellWidthTwips - marginLeft - marginRight);
  const content = Math.max(0, column - indentLeft - indentRight);
  return {
    columnWidthTwips: column,
    contentWidthTwips: content,
    indentLeftTwips: indentLeft,
    indentRightTwips: indentRight,
    centreTwips: indentLeft + roundHalfAway(content / 2),
    rightTwips: indentLeft + content,
    minTabWidthTwips: minTabWidth,
  };
}

export function tabStops(geometry) {
  if (geometry.contentWidthTwips < geometry.minTabWidthTwips) return [];
  return [['center', geometry.centreTwips], ['right', geometry.rightTwips]];
}

export function displayPlan(geometry, options = {}) {
  const numbered = Boolean(options.numbered);
  const side = options.side ?? 'right';
  const method = options.method ?? 'tabs';
  if (method !== 'tabs' && method !== 'center') throw new RangeError("method must be 'tabs' or 'center'");
  if (side !== 'left' && side !== 'right') throw new RangeError("side must be 'left' or 'right'");
  const roomy = geometry.contentWidthTwips >= geometry.minTabWidthTwips;
  if (!roomy) {
    if (numbered) {
      const runs = side === 'left' ? ['number', 'space', 'equation'] : ['equation', 'space', 'number'];
      return { kind: `${side}_number`, runs, tabs: [], jc: null, narrow: true };
    }
    return { kind: 'centre', runs: ['equation'], tabs: [], jc: 'center', narrow: true };
  }
  if (method === 'center' && !numbered) {
    return { kind: 'centre', runs: ['equation'], tabs: [], jc: 'center', narrow: false };
  }
  if (!numbered) {
    return {
      kind: 'centre', runs: ['tab', 'equation'],
      tabs: [['center', geometry.centreTwips]], jc: null, narrow: false,
    };
  }
  const tabs = tabStops(geometry);
  if (side === 'left') {
    return { kind: 'left_number', runs: ['number', 'tab', 'equation'], tabs, jc: null, narrow: false };
  }
  return {
    kind: 'right_number', runs: ['tab', 'equation', 'tab', 'number'],
    tabs, jc: null, narrow: false,
  };
}

export function centreOffsetTwips(containerWidthTwips, contentWidthTwips) {
  return roundHalfAway((containerWidthTwips - contentWidthTwips) / 2);
}

export function centreOffsetEmu(containerWidthEmu, contentWidthEmu) {
  return roundHalfAway((containerWidthEmu - contentWidthEmu) / 2);
}

export function fitPreserveAspect(naturalWidth, naturalHeight, maxWidth, maxHeight, allowUpscale = true) {
  if (naturalWidth <= 0 || naturalHeight <= 0) throw new RangeError('natural size must be positive');
  if (maxWidth <= 0 || maxHeight <= 0) return { width: Math.max(1, Math.trunc(maxWidth)), height: Math.max(1, Math.trunc(maxHeight)) };
  let scale = Math.min(maxWidth / naturalWidth, maxHeight / naturalHeight);
  if (!allowUpscale) scale = Math.min(scale, 1);
  return {
    width: Math.max(1, roundHalfAway(naturalWidth * scale)),
    height: Math.max(1, roundHalfAway(naturalHeight * scale)),
  };
}

export default {
  computeAnchor, anchorFromPoints, pictureBoxFromLayout, halfPointQuantities,
  displayGeometry, tableCellGeometry, displayPlan, validateAnchor,
  ptToEmu, ptToTwips, ptToHalfpoints, roundHalfAway,
};

/**
 * Small diagrams that show what each equation preference measures.
 *
 * Every picture is an inline SVG drawn from simple strokes so it follows the
 * interface theme (currentColor) and needs no image files.  A highlight stroke
 * marks the distance or item the value controls.
 */
const W = 84;
const H = 44;

const glyph = (x, y, text, size = 13) => `<text x="${x}" y="${y}" font-size="${size}" font-family="'STIX Two Math','STIX Two Text',serif" fill="currentColor">${text}</text>`;

/** Horizontal double arrow between x0 and x1 at height y. */
function hDim(x0, x1, y) {
  const a = Math.min(x0, x1), b = Math.max(x0, x1);
  return `<g class="fmt-pic-m" fill="none" stroke="currentColor" stroke-width="1.1">`
    + `<path d="M ${a} ${y} L ${b} ${y}"/>`
    + `<path d="M ${a + 3.2} ${y - 2.4} L ${a} ${y} L ${a + 3.2} ${y + 2.4}"/>`
    + `<path d="M ${b - 3.2} ${y - 2.4} L ${b} ${y} L ${b - 3.2} ${y + 2.4}"/>`
    + `</g>`;
}

/** Vertical double arrow between y0 and y1 at x. */
function vDim(x, y0, y1) {
  const a = Math.min(y0, y1), b = Math.max(y0, y1);
  return `<g class="fmt-pic-m" fill="none" stroke="currentColor" stroke-width="1.1">`
    + `<path d="M ${x} ${a} L ${x} ${b}"/>`
    + `<path d="M ${x - 2.4} ${a + 3.2} L ${x} ${a} L ${x + 2.4} ${a + 3.2}"/>`
    + `<path d="M ${x - 2.4} ${b - 3.2} L ${x} ${b} L ${x + 2.4} ${b - 3.2}"/>`
    + `</g>`;
}

const stroke = (d, extra = '') => `<path d="${d}" fill="none" stroke="currentColor" stroke-width="1.3" ${extra}/>`;
const bar = (x0, x1, y, w = 1.4) => `<path d="M ${x0} ${y} L ${x1} ${y}" stroke="currentColor" stroke-width="${w}"/>`;
const box = (x, y, w, h) => `<rect x="${x}" y="${y}" width="${w}" height="${h}" fill="none" stroke="currentColor" stroke-width="1.1" stroke-dasharray="2.5 2"/>`;

function picture(body) {
  return `<svg class="fmt-pic" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" aria-hidden="true" focusable="false">${body}</svg>`;
}

const linesPic = (count, highlighted) => {
  let out = '';
  const ys = [12, 22, 32];
  for (let i = 0; i < count; i++) out += bar(10, 52, ys[i]);
  out += vDim(64, ys[0], ys[highlighted] || ys[1]);
  return picture(out);
};

const matrixPic = (which) => {
  let out = box(12, 9, 30, 26);
  out += stroke('M 12 22 L 42 22') + stroke('M 27 9 L 27 35');
  if (which === 'row') out += vDim(60, 18, 30);
  else out += hDim(50, 62, 20);
  return picture(out);
};

const fractionPic = (part) => {
  let out = glyph(27, 15, 'a') + bar(18, 48, 20) + glyph(27, 37, 'b');
  if (part === 'num') out += vDim(60, 8, 20);
  else if (part === 'den') out += vDim(60, 20, 38);
  else if (part === 'gap') out += vDim(60, 16, 24);
  else if (part === 'over') out += hDim(12, 18, 36) + hDim(48, 54, 36);
  else if (part === 'thick') out += vDim(60, 18.5, 21.5);
  else if (part === 'pad') out += hDim(10, 18, 30);
  else out += hDim(10, 18, 30) + hDim(48, 56, 30);
  return picture(out);
};

const scriptPic = (part) => {
  let out = glyph(20, 30, 'x') + glyph(33, 19, '2', 9) + glyph(33, 38, '1', 9);
  if (part === 'sup') out += vDim(62, 12, 24);
  else if (part === 'sub') out += vDim(62, 26, 40);
  else if (part === 'gap') out += vDim(62, 20, 30);
  else if (part === 'side') out += hDim(6, 14, 28);
  else out += hDim(24, 33, 26);
  return picture(out);
};

const integralPic = (which, inline = false) => {
  let out = glyph(inline ? 20 : 22, 37, '∫', inline ? 24 : 30);
  out += glyph(34, 14, 'b', 10) + glyph(34, 41, 'a', 10) + glyph(56, 30, 'f(x)', 11);
  if (which === 'uppergap') out += hDim(24, 34, 10);
  else if (which === 'upperheight') out += vDim(76, 6, 18);
  else if (which === 'lowergap') out += vDim(76, 30, 40);
  else if (which === 'lowershift') out += hDim(26, 34, 43);
  else if (which === 'body') out += hDim(44, 56, 24);
  else out += hDim(24, 56, 24);
  return picture(out);
};

const operatorPic = (which) => {
  let out = glyph(26, 30, '∑', 22) + glyph(41, 12, 'n', 9) + glyph(41, 42, 'k=1', 8) + glyph(60, 30, 'a', 11);
  if (which === 'above') out += vDim(74, 5, 15);
  else if (which === 'below') out += vDim(74, 33, 43);
  else if (which === 'beside') out += hDim(34, 42, 22);
  else if (which === 'body') out += hDim(48, 60, 24);
  else if (which === 'height') out += vDim(74, 5, 22);
  else out += vDim(74, 22, 43);
  return picture(out);
};

const radicalPic = (which) => {
  let out = stroke('M 18 26 L 22 30 L 27 38 L 36 10 L 62 10');
  out += glyph(40, 28, 'x', 12) + glyph(19, 16, '3', 8);
  if (which === 'top') out += vDim(70, 5, 11);
  else if (which === 'side') out += hDim(30, 38, 32);
  else if (which === 'width') out += hDim(18, 36, 41);
  else if (which === 'stroke') out += vDim(70, 24, 34);
  else if (which === 'gap') out += hDim(22, 30, 14);
  else out += vDim(70, 8, 20);
  return picture(out);
};

const fencePic = (which) => {
  let out = stroke('M 32 8 C 26 14 26 30 32 36') + stroke('M 52 8 C 58 14 58 30 52 36');
  out += glyph(38, 26, 'a', 12);
  if (which === 'over') out += vDim(70, 4, 10);
  else if (which === 'horiz') out += hDim(32, 38, 22);
  else if (which === 'gap') out += hDim(32, 38, 28);
  else if (which === 'pad') out += vDim(70, 6, 14);
  else out += hDim(34, 42, 30);
  return picture(out);
};

const labelPic = (which) => {
  let out = glyph(30, 28, 'A', 12) + glyph(46, 28, 'B', 12);
  out += stroke('M 22 20 L 58 20') + stroke('M 54 17 L 58 20 L 54 23');
  if (which === 'accent') out += vDim(66, 8, 18);
  else if (which === 'prime') out += vDim(66, 6, 16);
  else if (which === 'label') out += vDim(66, 10, 20);
  else out += vDim(66, 8, 18) + vDim(74, 23, 34);
  return picture(out);
};

const symbolPic = (which) => {
  let out = glyph(20, 28, 'x', 13) + glyph(36, 28, '+', 13) + glyph(50, 28, 'y', 13);
  if (which === 'op') out += hDim(28, 36, 34) + hDim(40, 50, 34);
  else if (which === 'nonop') out += hDim(14, 22, 34);
  else if (which === 'char') out += hDim(22, 28, 34);
  else out += hDim(24, 36, 34);
  return picture(out);
};

const boxLinePic = (which) => {
  let out = box(18, 10, 34, 22) + glyph(31, 26, 'x', 12);
  if (which === 'box') out += vDim(66, 8, 12);
  else if (which === 'strike') out += bar(20, 50, 21, 2.2) + vDim(66, 18, 24);
  else out += stroke('M 18 14 L 52 14') + vDim(66, 12, 16);
  return picture(out);
};

const PICTURES = {
  LineSpacing: () => linesPic(3, 1),
  MatrixRowSpacing: () => matrixPic('row'),
  MatrixColSpacing: () => matrixPic('col'),
  LimLineSpacing: () => linesPic(2, 1),
  IntegralUpperGap: () => integralPic('uppergap'),
  IntegralUpperHeight: () => integralPic('upperheight'),
  IntegralLowerGap: () => integralPic('lowergap'),
  IntegralLowerShift: () => integralPic('lowershift'),
  IntegralBodyGap: () => integralPic('body'),
  IntegralInlineUpperGap: () => integralPic('uppergap', true),
  IntegralInlineUpperHeight: () => integralPic('upperheight', true),
  IntegralInlineLowerGap: () => integralPic('lowergap', true),
  IntegralInlineLowerShift: () => integralPic('lowershift', true),
  IntegralInlineBodyGap: () => integralPic('body', true),
  LimitAboveGap: () => operatorPic('above'),
  LimitBelowGap: () => operatorPic('below'),
  LimitBesideGap: () => operatorPic('beside'),
  OperatorBodyGap: () => operatorPic('body'),
  LimitMinHeight: () => operatorPic('height'),
  LimitMinDepth: () => operatorPic('depth'),
  SuperscriptHeight: () => scriptPic('sup'),
  SubscriptDepth: () => scriptPic('sub'),
  SubSupGap: () => scriptPic('gap'),
  LimHeight: () => operatorPic('height'),
  LimDepth: () => operatorPic('depth'),
  ScriptGap: () => scriptPic('gap'),
  ScriptMinHeight: () => scriptPic('sup'),
  ScriptMinDepth: () => scriptPic('sub'),
  ScriptLineGap: () => scriptPic('gap'),
  ScriptSideGap: () => scriptPic('side'),
  NumerHeight: () => fractionPic('num'),
  DenomDepth: () => fractionPic('den'),
  FractBarOver: () => fractionPic('over'),
  FractBarThick: () => fractionPic('thick'),
  SubFractBarThick: () => fractionPic('thick'),
  FractGap: () => fractionPic('gap'),
  FractionGap: () => fractionPic('gap'),
  PieceFractionGap: () => fractionPic('gap'),
  FractionPad: () => fractionPic('pad'),
  VertRadGap: () => radicalPic('top'),
  HorizRadGap: () => radicalPic('side'),
  RadWidth: () => radicalPic('width'),
  RadStrokeThick: () => radicalPic('stroke'),
  RootIndexGap: () => radicalPic('gap'),
  RootIndexRaise: () => radicalPic('raise'),
  FenceOver: () => fencePic('over'),
  HorizFenceGap: () => fencePic('horiz'),
  FenceGap: () => fencePic('gap'),
  FencePad: () => fencePic('pad'),
  FenceMatrixGap: () => fencePic('matrix'),
  EmbellGap: () => labelPic('accent'),
  PrimeHeight: () => labelPic('prime'),
  LabelGap: () => labelPic('label'),
  ArrowLabelGap: () => labelPic('arrow'),
  OperSpacing: () => symbolPic('op'),
  NonOperSpacing: () => symbolPic('nonop'),
  CharWidth: () => symbolPic('char'),
  MinGap: () => symbolPic('gap'),
  BoxStrokeThick: () => boxLinePic('box'),
  StrikeThruThick: () => boxLinePic('strike'),
  MatrixLineThick: () => boxLinePic('line'),
};

/** Diagram for a spacing preference key, showing what it measures. */
export function spacingPicture(key) {
  const draw = PICTURES[key];
  return draw ? draw() : picture(hDim(18, 66, 22));
}

/** Diagram of a fence placement around tall contents. */
export function fencePlacementPicture(id) {
  const left = id === 'top' ? 10 : id === 'bottom' ? 4 : 7;
  const right = left + 28;
  const fence = `<g fill="none" stroke="currentColor" stroke-width="1.4"><path d="M ${right + 8} ${left} C ${right + 2} ${left + 6} ${right + 2} ${left + 22} ${right + 8} ${left + 28}"/></g>`;
  const contents = `<rect x="22" y="${left + 6}" width="22" height="16" fill="none" stroke="currentColor" stroke-width="1.1" stroke-dasharray="2.5 2"/>` + glyph(29, left + 18, 'a', 10);
  const axis = `<path d="M 4 24 L 78 24" stroke="currentColor" stroke-width="0.8" stroke-dasharray="1 2.4"/>`;
  const leftFence = `<path d="M 22 ${left} C 28 ${left + 6} 28 ${left + 22} 22 ${left + 28}" fill="none" stroke="currentColor" stroke-width="1.4"/>`;
  let body = axis;
  if (id === 'center') {
    body += glyph(15, left + 29, '(', 30) + glyph(58, left + 29, ')', 30) + contents;
  } else if (id === 'baseline') {
    body += glyph(15, left + 29, '(', 30) + glyph(58, left + 29, ')', 30) + contents;
    body += hDim(16, 62, 40);
  } else if (id === 'group') {
    body += leftFence + `<path d="M ${right + 8} ${left} C ${right + 2} ${left + 6} ${right + 2} ${left + 22} ${right + 8} ${left + 28}" fill="none" stroke="currentColor" stroke-width="1.4"/>` + contents;
  } else if (id === 'top') {
    body += glyph(15, 27, '(', 26) + glyph(58, 27, ')', 26) + contents + hDim(16, 62, 10);
  } else {
    body += glyph(15, 37, '(', 26) + glyph(58, 37, ')', 26) + contents + hDim(16, 62, 40);
  }
  return picture(fence + body);
}

/** Diagram of a size value: the characters each typesize resizes. */
export function sizeSampleSvg(key, sizes, layout) {
  // Built by the dialog from the live layout so it follows the typed values;
  // this fallback only names the sample for a size without a live box.
  return picture(glyph(10, 28, key === 'Full' ? 'x + 1' : key === 'Symbol' ? '∑ ∫' : 'x²', 14));
}

export default { spacingPicture, fencePlacementPicture, sizeSampleSvg };

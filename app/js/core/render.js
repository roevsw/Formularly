/**
 * SVG renderer for laid-out equation boxes.
 * The SVG viewBox is expressed in em units, so equations scale losslessly to
 * any size/DPI. All text uses the bundled STIX Two Math font (or fallback).
 */
import * as A from './ast.js';
import { layoutMath, boxBounds } from './layout.js';
import { toLatex } from './latex.js';

const FONT_STACK = `'STIX Two Math', 'Latin Modern Math', 'Cambria Math', 'STIX Two Text', serif`;
const esc = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const num = n => (Math.abs(n) < 0.0005 ? 0 : n).toFixed(3).replace(/\.?0+$/, '') || '0';

function colorOf(op, opts) {
  const c = op.color || opts.color || '#111827';
  return c === 'currentColor' ? (opts.color || '#111827') : c;
}

function dashAttr(dash) {
  if (!dash || dash === 'solid') return '';
  if (dash === 'dash' || dash === 'dashed') return ' stroke-dasharray="0.18 0.12"';
  if (dash === 'dot' || dash === 'dotted') return ' stroke-dasharray="0.05 0.1"';
  return '';
}

function scalePath(d, S) {
  return String(d).replace(/-?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?/gi, m => num(parseFloat(m) * S));
}

function renderOp(op, opts, S = 24) {
  if (!op) return '';
  const col = colorOf(op, opts);
  switch (op.t) {
    case 'text': {
      const sx = op.sx ?? 1, sy = op.sy ?? 1;
      const x = num((op.x || 0) * S), y = num((op.y || 0) * S);
      let transform = '';
      if (sx !== 1 || sy !== 1) transform = ` transform="translate(${x} ${y}) scale(${num(sx)} ${num(sy)})"`;
      const attrs = [`x="${sx !== 1 || sy !== 1 ? '0' : x}"`, `y="${sx !== 1 || sy !== 1 ? '0' : y}"`, `font-size="${num((op.size || 1) * S)}"`, `fill="${esc(col)}"`, `font-family="${esc(opts.fontFamily || FONT_STACK)}"`];
      if (op.italic) attrs.push('font-style="italic"');
      if (op.role === 'mono') attrs.push('font-family="\'DejaVu Sans Mono\', monospace"');
      return `<text ${attrs.join(' ')}${transform}>${esc(op.text)}</text>`;
    }
    case 'rule':
      return `<rect x="${num(op.x * S)}" y="${num(op.y * S)}" width="${num(op.w * S)}" height="${num(op.h * S)}" fill="${esc(col)}"/>`;
    case 'rect': {
      const fill = op.fill && op.fill !== 'transparent' ? op.fill : 'none';
      const stroke = op.stroke && op.stroke !== 'none' ? (op.stroke === 'currentColor' ? col : op.stroke) : 'none';
      const attrs = [`x="${num(op.x * S)}"`, `y="${num(op.y * S)}"`, `width="${num(op.w * S)}"`, `height="${num(op.h * S)}"`, `fill="${esc(fill)}"`];
      if (op.rx != null) attrs.push(`rx="${num(op.rx * S)}"`, `ry="${num((op.ry ?? op.rx) * S)}"`);
      if (stroke !== 'none') attrs.push(`stroke="${esc(stroke)}"`, `stroke-width="${num((op.width || 0.04) * S)}"`);
      return `<rect ${attrs.join(' ')}/>`;
    }
    case 'circle': {
      const fill = op.fill === 'none' ? 'none' : (op.fill || col);
      const stroke = op.stroke ? (op.stroke === 'currentColor' ? col : op.stroke) : 'none';
      return `<circle cx="${num(op.x * S)}" cy="${num(op.y * S)}" r="${num(op.r * S)}" fill="${esc(fill)}"${stroke !== 'none' ? ` stroke="${esc(stroke)}" stroke-width="${num((op.width || 0.04) * S)}"` : ''}/>`;
    }
    case 'path': {
      const stroke = op.stroke === 'none' ? 'none' : (op.stroke === 'currentColor' || !op.stroke ? col : op.stroke);
      const fill = op.fill && op.fill !== 'none' ? (op.fill === 'currentColor' ? col : op.fill) : 'none';
      const attrs = [`d="${esc(scalePath(op.d, S))}"`, `fill="${esc(fill)}"`];
      if (stroke !== 'none') attrs.push(`stroke="${esc(stroke)}"`, `stroke-width="${num((op.width || 0.05) * S)}"`);
      if (op.linecap) attrs.push(`stroke-linecap="${esc(op.linecap)}"`);
      if (op.linejoin) attrs.push(`stroke-linejoin="${esc(op.linejoin)}"`);
      if (op.opacity != null) attrs.push(`opacity="${num(op.opacity)}"`);
      const tx = (op.x || 0) * S, ty = (op.y || 0) * S;
      if (tx || ty) attrs.push(`transform="translate(${num(tx)} ${num(ty)})"`);
      return `<path ${attrs.join(' ')}/>`;
    }
    case 'vline':
      return `<line x1="${num(op.x * S)}" y1="${num(op.y0 * S)}" x2="${num(op.x * S)}" y2="${num(op.y1 * S)}" stroke="${esc(col)}" stroke-width="${num((op.width || 0.04) * S)}"${dashAttr(op.dash)}/>`;
    case 'hline':
      return `<line x1="${num(op.x0 * S)}" y1="${num(op.y * S)}" x2="${num(op.x1 * S)}" y2="${num(op.y * S)}" stroke="${esc(col)}" stroke-width="${num((op.width || 0.04) * S)}"${dashAttr(op.dash)}/>`;
    case 'placeholder':
      // Empty slots must be easy to see while editing (where the next
      // character goes): a clearly dashed outline with a light fill.
      return `<rect x="${num(op.x * S)}" y="${num(op.y * S)}" width="${num(op.w * S)}" height="${num(op.h * S)}" rx="${num(0.08 * (op.size || 1) * S)}" fill="currentColor" fill-opacity="0.07" stroke="currentColor" stroke-opacity="0.6" stroke-width="${num(0.035 * S)}" stroke-dasharray="${num(0.09 * S)} ${num(0.06 * S)}" class="eqe-placeholder-rect"/>`;
    case 'group':
      return `<g transform="translate(${num((op.x || 0) * S)} ${num((op.y || 0) * S)})">${(op.ops || []).map(o => renderOp(o, opts, S)).join('')}</g>`;
    default:
      return '';
  }
}

/** Render a layout box to an SVG string. Coordinates are emitted in CSS pixels. */
export function renderLayoutSvg(layout, opts = {}) {
  const pad = opts.padding ?? 0.2;
  const bounds = boxBounds(layout, pad);
  const S = opts.pxPerEm || opts.fontSize || layout.fontSize || 24;
  const w = bounds.width * S, h = bounds.height * S;
  const pxW = Math.max(1, Math.round(w)), pxH = Math.max(1, Math.round(h));
  const label = opts.ariaLabel || (layout.doc ? A.toPlainText(layout.doc) : '');
  const latex = opts.latex ?? (layout.doc ? toLatex(layout.doc) : '');
  const title = esc(opts.title || label || 'Mathematical equation');
  const desc = esc(opts.desc || latex || label);
  const style = [];
  if (opts.embeddedFontCss) style.push(opts.embeddedFontCss);
  const body = (layout.ops || []).map(op => renderOp(op, opts, S)).join('');
  return `<svg xmlns="http://www.w3.org/2000/svg" class="eqe-svg${opts.className ? ' ' + esc(opts.className) : ''}" font-family="${esc(opts.fontFamily || FONT_STACK)}" viewBox="0 0 ${num(w)} ${num(h)}" width="${pxW}" height="${pxH}" role="img" aria-label="${esc(label || 'Equation')}" data-latex="${esc(latex)}" data-px-per-em="${num(S)}" data-left-pad="${num(pad)}" data-right-pad="${num(pad)}" data-top-pad="${num(pad)}"><title>${title}</title><desc>${desc}</desc><style>${style.join('')}</style><g transform="translate(${num(-bounds.minX * S)} ${num(-bounds.minY * S)})" fill="${esc(opts.color || '#111827')}" color="${esc(opts.color || '#111827')}">${body}</g></svg>`;
}

/** Layout and render an AST document to SVG. */
export function renderMathSvg(docOrNode, opts = {}) {
  const doc = docOrNode?.type === 'math' ? docOrNode : A.createMath(Array.isArray(docOrNode) ? docOrNode : [docOrNode]);
  const layout = layoutMath(doc, opts);
  const svg = renderLayoutSvg(layout, {
    ...opts,
    pxPerEm: opts.pxPerEm || opts.fontSize || layout.fontSize || 24,
    ariaLabel: opts.ariaLabel || A.toPlainText(doc),
    latex: opts.latex ?? toLatex(doc),
  });
  return { svg, layout, width: layout.w, height: layout.h, depth: layout.d };
}

/** Wrap SVG in responsive HTML for display. */
export function renderMathHtml(docOrNode, opts = {}) {
  const { svg } = renderMathSvg(docOrNode, opts);
  return `<div class="eqe-render" role="img" aria-label="${esc(A.toPlainText(docOrNode))}">${svg}</div>`;
}

/** Browser helper: rasterize an SVG string to PNG data URL. */
export async function svgToPng(svg, opts = {}) {
  if (typeof document === 'undefined') throw new Error('svgToPng requires a browser environment');
  const scale = opts.scale || 2;
  const bg = opts.background || '#ffffff';
  const blob = new Blob([svg], { type: 'image/svg+xml;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  try {
    const img = await new Promise((resolve, reject) => {
      const im = new Image();
      im.onload = () => resolve(im);
      im.onerror = () => reject(new Error('Failed to rasterize SVG'));
      im.src = url;
    });
    const w = Math.max(1, Math.round((img.naturalWidth || 300) * scale));
    const h = Math.max(1, Math.round((img.naturalHeight || 100) * scale));
    const canvas = document.createElement('canvas');
    canvas.width = w; canvas.height = h;
    const ctx = canvas.getContext('2d');
    if (opts.transparent !== true) { ctx.fillStyle = bg; ctx.fillRect(0, 0, w, h); }
    ctx.drawImage(img, 0, 0, w, h);
    return canvas.toDataURL('image/png');
  } finally {
    URL.revokeObjectURL(url);
  }
}

export default { renderMathSvg, renderLayoutSvg, renderMathHtml, svgToPng };

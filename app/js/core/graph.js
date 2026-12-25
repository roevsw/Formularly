/**
 * Dependency-free function/equation plotting (SVG).
 * Supports explicit y=f(x), multiple curves, parametric/polar optional, and
 * implicit equations via marching squares. Expressions are parsed by a safe
 * recursive-descent evaluator (no eval / Function constructor).
 * Titles and legend labels are typeset with the editor's maths renderer when
 * it is available, and every text node sets stroke="none" so host stylesheets
 * that outline icons cannot smear the labels.
 */
import { parseLatex } from './latex.js';
import { plainToLatex } from './transfer.js';
import { renderMathSvg } from './render.js';

const LABEL_FONT = "ui-sans-serif, system-ui, sans-serif";
const TICK_FONT = "'STIX Two Math', 'Cambria Math', 'Latin Modern Math', ui-sans-serif, sans-serif";

/**
 * Typeset an equation caption as vector mathematics.
 * Returns { inner, width, height, latex } in CSS pixels, or null when the text
 * cannot be parsed or the layout metrics have not been loaded.
 */
function typesetCaption(text, { fontSize, color }) {
  try {
    const raw = String(text);
    const truncated = raw.endsWith('…');
    const source = truncated ? raw.slice(0, -1).trimEnd() : raw;
    let latex = plainToLatex(source);
    if (truncated && latex) latex += '\\ldots';
    const parsed = parseLatex(latex);
    if (!parsed.doc || !parsed.doc.children || !parsed.doc.children.length) return null;
    const res = renderMathSvg(parsed.doc, { fontSize, padding: 0.08, editing: false, color });
    const svg = String(res.svg || '');
    const wm = /\bwidth="([0-9.]+)"/.exec(svg);
    const hm = /\bheight="([0-9.]+)"/.exec(svg);
    if (!wm || !hm) return null;
    const width = Number(wm[1]), height = Number(hm[1]);
    if (!(width > 0) || !(height > 0)) return null;
    const inner = svg
      .replace(/^[\s\S]*?<svg\b[^>]*>/, '')
      .replace(/<\/svg>\s*$/, '')
      .replace(/<title>[\s\S]*?<\/title>/g, '')
      .replace(/<desc>[\s\S]*?<\/desc>/g, '')
      .replace(/<style>[\s\S]*?<\/style>/g, '');
    if (!inner) return null;
    return { inner, width, height, latex };
  } catch {
    return null;
  }
}

function captionGroup(caption, x, y, scale, className) {
  const tr = `translate(${x.toFixed(2)} ${y.toFixed(2)})${scale < 1 ? ` scale(${scale.toFixed(4)})` : ''}`;
  const inner = caption.inner.replace(/<text\s/g, '<text stroke="none" ');
  return `<g class="${className}" data-latex="${escapeXml(caption.latex)}" stroke="none" transform="${tr}">${inner}</g>`;
}

const FUNCS = {
  sin: Math.sin, cos: Math.cos, tan: Math.tan, asin: Math.asin, acos: Math.acos, atan: Math.atan,
  sinh: Math.sinh, cosh: Math.cosh, tanh: Math.tanh, sqrt: Math.sqrt, abs: Math.abs,
  exp: Math.exp, ln: Math.log, log: Math.log10, log2: Math.log2, floor: Math.floor, ceil: Math.ceil,
  round: Math.round, sign: Math.sign, cbrt: Math.cbrt, sec: x => 1 / Math.cos(x), csc: x => 1 / Math.sin(x),
  cot: x => 1 / Math.tan(x), arcsin: Math.asin, arccos: Math.acos, arctan: Math.atan,
};
const CONSTS = { pi: Math.PI, e: Math.E, tau: Math.PI * 2, phi: (1 + Math.sqrt(5)) / 2 };

function normalizeExpr(src) {
  let s = String(src || '').trim();
  s = s.replace(/^\\?left\s*[\(\[\{.]/g, '(').replace(/\\?right\s*[\)\]\}.]/g, ')');
  s = s.replace(/\\frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}/g, '(($1)/($2))');
  s = s.replace(/\\sqrt\s*\{([^{}]*)\}/g, 'sqrt($1)');
  s = s.replace(/\\pi\b/g, 'pi').replace(/\\theta\b/g, 'theta').replace(/\\ln\b/g, 'ln').replace(/\\log\b/g, 'log');
  s = s.replace(/\\sin\b/g, 'sin').replace(/\\cos\b/g, 'cos').replace(/\\tan\b/g, 'tan');
  s = s.replace(/\\cdot/g, '*').replace(/\\times/g, '*').replace(/\\div/g, '/');
  s = s.replace(/[−–—]/g, '-').replace(/[×·]/g, '*').replace(/÷/g, '/').replace(/π/g, 'pi').replace(/√/g, 'sqrt');
  s = s.replace(/\^\s*\{([^{}]*)\}/g, '^($1)');
  return s;
}

function tokenize(s) {
  const tokens = [];
  let i = 0;
  while (i < s.length) {
    const ch = s[i];
    if (/\s/.test(ch)) { i++; continue; }
    if (/[0-9.]/.test(ch)) {
      let j = i; while (j < s.length && /[0-9.]/.test(s[j])) j++;
      if ((s[j] === 'e' || s[j] === 'E') && /[0-9+\-]/.test(s[j + 1] || '')) { j++; if (/[+\-]/.test(s[j])) j++; while (j < s.length && /[0-9]/.test(s[j])) j++; }
      tokens.push({ t: 'num', v: parseFloat(s.slice(i, j)) }); i = j; continue;
    }
    if (/[A-Za-z]/.test(ch)) {
      let j = i; while (j < s.length && /[A-Za-z0-9_]/.test(s[j])) j++;
      const name = s.slice(i, j).toLowerCase();
      tokens.push({ t: FUNCS[name] || name in CONSTS ? (FUNCS[name] ? 'func' : 'const') : 'var', v: name });
      i = j; continue;
    }
    if ('+-*/^(),'.includes(ch)) { tokens.push({ t: ch }); i++; continue; }
    if (ch === '{' || ch === '[') { tokens.push({ t: '(' }); i++; continue; }
    if (ch === '}' || ch === ']') { tokens.push({ t: ')' }); i++; continue; }
    throw new Error(`Unexpected character "${ch}" in expression`);
  }
  return tokens;
}

export function compileExpression(src) {
  const tokens = tokenize(normalizeExpr(src));
  let pos = 0;
  const peek = () => tokens[pos];
  const eat = t => { if (tokens[pos]?.t === t) return tokens[pos++]; return null; };
  function parseExpr() { return parseAdd(); }
  function parseAdd() {
    let left = parseMul();
    while (peek()?.t === '+' || peek()?.t === '-') { const op = tokens[pos++].t; const right = parseMul(); const l = left, r = right; left = op === '+' ? x => l(x) + r(x) : x => l(x) - r(x); }
    return left;
  }
  function parseMul() {
    let left = parseUnary();
    while (true) {
      const t = peek()?.t;
      if (t === '*' || t === '/') { pos++; const right = parseUnary(); const l = left, r = right; left = t === '*' ? x => l(x) * r(x) : x => l(x) / r(x); }
      else if (t === 'func' || t === 'var' || t === 'const' || t === '(' || t === 'num') {
        // implicit multiplication: 2x, x sin(x), (x+1)(x-1)
        const right = parseUnary(); const l = left, r = right; left = x => l(x) * r(x);
      } else break;
    }
    return left;
  }
  function parseUnary() {
    if (eat('-')) { const e = parseUnary(); return x => -e(x); }
    if (eat('+')) return parseUnary();
    return parsePow();
  }
  function parsePow() {
    const base = parsePrimary();
    if (eat('^')) { const exp = parseUnary(); return x => Math.pow(base(x), exp(x)); }
    return base;
  }
  function parsePrimary() {
    const tok = tokens[pos++];
    if (!tok) throw new Error('Unexpected end of expression');
    if (tok.t === 'num') { const v = tok.v; return () => v; }
    if (tok.t === 'const') { const v = CONSTS[tok.v]; return () => v; }
    if (tok.t === 'var') {
      if (tok.v === 'x' || tok.v === 'y' || tok.v === 't' || tok.v === 'theta' || tok.v === 'u') return x => (x && typeof x === 'object' ? (x[tok.v] ?? x.x) : x);
      // Treat unknown single-letter variable as x (useful for y=f(t) etc.)
      return x => (x && typeof x === 'object' ? (x[tok.v] ?? x.x) : x);
    }
    if (tok.t === 'func') {
      const fn = FUNCS[tok.v];
      if (eat('(')) { const arg = parseExpr(); if (!eat(')')) throw new Error('Missing )'); return x => fn(arg(x)); }
      // allow sin x without parens
      const arg = parseUnary(); return x => fn(arg(x));
    }
    if (tok.t === '(') { const inner = parseExpr(); if (!eat(')')) throw new Error('Missing )'); return inner; }
    throw new Error(`Unexpected token ${tok.v ?? tok.t}`);
  }
  const fn = parseExpr();
  if (pos < tokens.length) throw new Error('Unexpected trailing input');
  return fn;
}

function splitInput(input) {
  // Accept multiple lines or comma-separated equations (outside braces/parentheses)
  const raw = String(input || '').trim();
  if (!raw) return ['y = x^2'];
  const lines = raw.split(/\n+/).map(s => s.trim()).filter(Boolean);
  if (lines.length > 1) return lines;
  const parts = []; let depth = 0, cur = '';
  for (const ch of raw) {
    if ('([{'.includes(ch)) depth++;
    if (')]}'.includes(ch)) depth = Math.max(0, depth - 1);
    if (ch === ',' && depth === 0) { if (cur.trim()) parts.push(cur.trim()); cur = ''; } else cur += ch;
  }
  if (cur.trim()) parts.push(cur.trim());
  return parts.length ? parts : ['y = x^2'];
}

function niceStep(range, target = 8) {
  const raw = range / target;
  const mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const norm = raw / mag;
  const step = norm < 1.5 ? 1 : norm < 3 ? 2 : norm < 7 ? 5 : 10;
  return step * mag;
}

function fmtTick(v, step) {
  if (Math.abs(v) < 1e-12) return '0';
  const dec = Math.max(0, -Math.floor(Math.log10(step)) + (step < 1 ? 1 : 0));
  return dec === 0 ? String(Math.round(v)) : v.toFixed(Math.min(6, dec)).replace(/\.?0+$/, '');
}

const COLORS = ['#2563eb', '#dc2626', '#059669', '#d97706', '#7c3aed', '#0891b2', '#be185d', '#4d7c0f'];

/**
 * Plot functions/equations and return SVG + metadata.
 * options: {xmin,xmax,ymin,ymax,width,height,title,theme}
 */
export function plotEquations(input, options = {}) {
  const width = options.width || 720, height = options.height || 440;
  const pad = { l: 58, r: 26, t: 38, b: 46 };
  const plotW = width - pad.l - pad.r, plotH = height - pad.t - pad.b;
  const xmin = Number.isFinite(+options.xmin) ? +options.xmin : -10;
  const xmax = Number.isFinite(+options.xmax) && +options.xmax > xmin ? +options.xmax : 10;
  const entries = splitInput(input);
  const curves = [];
  const errors = [];
  for (let i = 0; i < entries.length; i++) {
    const spec = entries[i];
    const color = COLORS[i % COLORS.length];
    try {
      if (/^r\s*=|\\theta|\btheta\b|polar/i.test(spec)) {
        // polar: r = f(theta)
        const rhs = spec.replace(/^.*?=\s*/, '');
        const f = compileExpression(rhs);
        const pts = [];
        for (let k = 0; k <= 800; k++) {
          const th = (k / 800) * Math.PI * 4;
          const r = f(th);
          if (Number.isFinite(r)) pts.push({ x: r * Math.cos(th), y: r * Math.sin(th) });
        }
        curves.push({ label: spec, color, kind: 'parametric', points: pts });
        continue;
      }
      if (/^[xy]\s*=\s*\(?[^=]*\b[xt]\b/.test(spec) && /parametric/i.test(spec)) { /* handled below */ }
      const eq = spec.includes('=') ? spec.split('=') : ['y', spec];
      if (eq.length === 2) {
        const lhs = eq[0].trim(), rhs = eq[1].trim();
        const hasY = /\by\b/.test(lhs) || /\by\b/.test(rhs);
        const hasX = /\bx\b/.test(lhs) || /\bx\b/.test(rhs);
        if (hasY && hasX && !/^\s*y\s*$/.test(lhs)) {
          // implicit F(x,y)=0
          const f = compileExpression(`(${lhs}) - (${rhs})`);
          curves.push({ label: spec, color, kind: 'implicit', f });
          continue;
        }
        const expr = /^\s*y\s*$/.test(lhs) ? rhs : (/^\s*y\s*$/.test(rhs) ? lhs : rhs);
        const f = compileExpression(expr);
        curves.push({ label: spec, color, kind: 'explicit', f });
        continue;
      }
      const f = compileExpression(spec);
      curves.push({ label: `y = ${spec}`, color, kind: 'explicit', f });
    } catch (err) {
      errors.push({ input: spec, error: err.message });
    }
  }
  if (!curves.length) throw new Error(errors[0]?.error || 'No valid expression to plot');

  // Sample and determine y-range if not supplied
  const NS = 600;
  let dataMinY = Infinity, dataMaxY = -Infinity;
  for (const c of curves) {
    if (c.kind === 'explicit') {
      c.points = [];
      for (let k = 0; k <= NS; k++) {
        const x = xmin + (xmax - xmin) * k / NS;
        let y; try { y = c.f(x); } catch { y = NaN; }
        if (Number.isFinite(y) && Math.abs(y) < 1e6) { dataMinY = Math.min(dataMinY, y); dataMaxY = Math.max(dataMaxY, y); }
        c.points.push({ x, y });
      }
    } else if (c.kind === 'parametric') {
      for (const p of c.points) { dataMinY = Math.min(dataMinY, p.y); dataMaxY = Math.max(dataMaxY, p.y); }
    }
  }
  let ymin = Number.isFinite(+options.ymin) ? +options.ymin : NaN;
  let ymax = Number.isFinite(+options.ymax) ? +options.ymax : NaN;
  if (!Number.isFinite(ymin) || !Number.isFinite(ymax) || ymax <= ymin) {
    if (curves.some(c => c.kind === 'implicit') || !Number.isFinite(dataMinY)) { ymin = -(xmax - xmin) / 2; ymax = (xmax - xmin) / 2; }
    else {
      const span = Math.max(1e-6, dataMaxY - dataMinY);
      const yPad = span * 0.12 + 0.2;
      ymin = dataMinY - yPad; ymax = dataMaxY + yPad;
      if (ymin > 0) ymin = 0; if (ymax < 0) ymax = 0;
    }
  }
  const sx = x => pad.l + (x - xmin) / (xmax - xmin) * plotW;
  const sy = y => pad.t + (ymax - y) / (ymax - ymin) * plotH;

  const dark = options.theme === 'dark';
  const bg = dark ? '#0f172a' : '#ffffff';
  const fg = dark ? '#e2e8f0' : '#0f172a';
  const grid = dark ? '#1e293b' : '#e2e8f0';
  const axis = dark ? '#94a3b8' : '#475569';
  const parts = [];
  parts.push(`<rect x="0" y="0" width="${width}" height="${height}" rx="14" fill="${bg}" stroke="none"/>`);
  if (options.title) {
    const rawTitle = String(options.title);
    const titleText = rawTitle.length > 72 ? rawTitle.slice(0, 71) + '…' : rawTitle;
    const caption = typesetCaption(titleText, { fontSize: 16, color: fg });
    if (caption) {
      const scale = caption.width > plotW ? plotW / caption.width : 1;
      const tx = pad.l + Math.max(0, (plotW - caption.width * scale) / 2);
      const ty = Math.max(3, (pad.t - caption.height * scale) / 2 - 1);
      parts.push(captionGroup(caption, tx, ty, scale, 'eqe-graph-title'));
    } else {
      parts.push(`<text x="${pad.l}" y="24" font-family="${LABEL_FONT}" font-size="15" font-weight="600" fill="${fg}" stroke="none">${escapeXml(titleText)}</text>`);
    }
  }
  // grid + ticks
  const xstep = niceStep(xmax - xmin, 10), ystep = niceStep(ymax - ymin, 7);
  for (let x = Math.ceil(xmin / xstep) * xstep; x <= xmax + 1e-9; x += xstep) {
    const px = sx(x);
    parts.push(`<line x1="${px.toFixed(2)}" y1="${pad.t}" x2="${px.toFixed(2)}" y2="${pad.t + plotH}" stroke="${grid}" stroke-width="${Math.abs(x) < 1e-9 ? 1.6 : 1}"/>`);
    if (Math.abs(x) > 1e-9) parts.push(`<text x="${px.toFixed(2)}" y="${pad.t + plotH + 18}" text-anchor="middle" font-size="12" fill="${axis}" stroke="none" font-family="${TICK_FONT}">${fmtTick(x, xstep)}</text>`);
  }
  for (let y = Math.ceil(ymin / ystep) * ystep; y <= ymax + 1e-9; y += ystep) {
    const py = sy(y);
    parts.push(`<line x1="${pad.l}" y1="${py.toFixed(2)}" x2="${pad.l + plotW}" y2="${py.toFixed(2)}" stroke="${grid}" stroke-width="${Math.abs(y) < 1e-9 ? 1.6 : 1}"/>`);
    if (Math.abs(y) > 1e-9) parts.push(`<text x="${pad.l - 9}" y="${(py + 4).toFixed(2)}" text-anchor="end" font-size="12" fill="${axis}" stroke="none" font-family="${TICK_FONT}">${fmtTick(y, ystep)}</text>`);
  }
  // axes arrows
  const x0 = Math.max(pad.l, Math.min(pad.l + plotW, sx(0))), y0 = Math.max(pad.t, Math.min(pad.t + plotH, sy(0)));
  parts.push(`<line x1="${pad.l}" y1="${y0.toFixed(2)}" x2="${pad.l + plotW}" y2="${y0.toFixed(2)}" stroke="${axis}" stroke-width="1.6"/>`);
  parts.push(`<line x1="${x0.toFixed(2)}" y1="${pad.t}" x2="${x0.toFixed(2)}" y2="${pad.t + plotH}" stroke="${axis}" stroke-width="1.6"/>`);
  parts.push(`<path d="M ${pad.l + plotW} ${y0} l -8 -4 v 8 z" fill="${axis}" stroke="none"/><path d="M ${x0} ${pad.t} l -4 8 h 8 z" fill="${axis}" stroke="none"/>`);
  // curves
  for (const c of curves) {
    if (c.kind === 'explicit') {
      let d = ''; let pen = false;
      for (let i = 0; i < c.points.length; i++) {
        const p = c.points[i];
        if (!Number.isFinite(p.y) || p.y < ymin - (ymax - ymin) * 5 || p.y > ymax + (ymax - ymin) * 5) { pen = false; continue; }
        const jump = i > 0 && Number.isFinite(c.points[i - 1].y) && Math.abs(p.y - c.points[i - 1].y) > (ymax - ymin) * 0.8;
        if (!pen || jump) { d += `M ${sx(p.x).toFixed(2)} ${sy(p.y).toFixed(2)} `; pen = true; }
        else d += `L ${sx(p.x).toFixed(2)} ${sy(p.y).toFixed(2)} `;
      }
      parts.push(`<path d="${d.trim()}" fill="none" stroke="${c.color}" stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round"/>`);
    } else if (c.kind === 'parametric') {
      const d = c.points.map((p, i) => `${i ? 'L' : 'M'} ${sx(p.x).toFixed(2)} ${sy(p.y).toFixed(2)}`).join(' ');
      parts.push(`<path d="${d}" fill="none" stroke="${c.color}" stroke-width="2.2"/>`);
    } else if (c.kind === 'implicit') {
      // Marching squares on a 120x90 grid
      const nx = 120, ny = 90, segs = [];
      const vals = [];
      for (let j = 0; j <= ny; j++) {
        vals.push([]);
        for (let i = 0; i <= nx; i++) {
          const x = xmin + (xmax - xmin) * i / nx, y = ymin + (ymax - ymin) * j / ny;
          let v; try { v = c.f(x, y); } catch { v = NaN; }
          vals[j].push(v);
        }
      }
      const interp = (x1, y1, v1, x2, y2, v2) => { const t = Math.abs(v2 - v1) < 1e-12 ? 0.5 : v1 / (v1 - v2); return { x: x1 + (x2 - x1) * t, y: y1 + (y2 - y1) * t }; };
      for (let j = 0; j < ny; j++) for (let i = 0; i < nx; i++) {
        const x1 = xmin + (xmax - xmin) * i / nx, x2 = xmin + (xmax - xmin) * (i + 1) / nx;
        const y1 = ymin + (ymax - ymin) * j / ny, y2 = ymin + (ymax - ymin) * (j + 1) / ny;
        const v00 = vals[j][i], v10 = vals[j][i + 1], v11 = vals[j + 1][i + 1], v01 = vals[j + 1][i];
        if (![v00, v10, v11, v01].every(Number.isFinite)) continue;
        const pts = [];
        if ((v00 > 0) !== (v10 > 0)) pts.push(interp(x1, y1, v00, x2, y1, v10));
        if ((v10 > 0) !== (v11 > 0)) pts.push(interp(x2, y1, v10, x2, y2, v11));
        if ((v11 > 0) !== (v01 > 0)) pts.push(interp(x2, y2, v11, x1, y2, v01));
        if ((v01 > 0) !== (v00 > 0)) pts.push(interp(x1, y2, v01, x1, y1, v00));
        if (pts.length === 2) segs.push(pts);
        else if (pts.length === 4) { segs.push([pts[0], pts[1]]); segs.push([pts[2], pts[3]]); }
      }
      let d = '';
      for (const [a, b] of segs) d += `M ${sx(a.x).toFixed(2)} ${sy(a.y).toFixed(2)} L ${sx(b.x).toFixed(2)} ${sy(b.y).toFixed(2)} `;
      parts.push(`<path d="${d.trim()}" fill="none" stroke="${c.color}" stroke-width="2.2" stroke-linecap="round"/>`);
    }
  }
  // legend
  const leg = curves.filter(c => c.kind !== 'implicit' || curves.length > 1);
  if (leg.length) {
    const rowH = 22;
    const legendEntries = leg.map(c => {
      const caption = typesetCaption(c.label, { fontSize: 13, color: fg });
      const fallback = (c.label.length > 36 ? 36 : c.label.length) * 6.6;
      return { curve: c, caption, width: caption ? caption.width : fallback };
    });
    const availW = Math.max(80, plotW - 24);
    const maxCaptionW = Math.max(...legendEntries.map(e => e.width));
    const lw = Math.min(availW, Math.max(120, 44 + maxCaptionW + 12));
    const boxH = 10 + rowH * legendEntries.length;
    parts.push(`<g class="eqe-graph-legend" transform="translate(${pad.l + 10} ${pad.t + 10})" stroke="none">`);
    parts.push(`<rect width="${lw}" height="${boxH}" rx="8" fill="${dark ? '#1e293b' : '#f8fafc'}" opacity="0.92" stroke="${grid}" stroke-width="1"/>`);
    legendEntries.forEach((entry, i) => {
      const cy = 18 + i * rowH;
      parts.push(`<line x1="10" y1="${cy}" x2="30" y2="${cy}" stroke="${entry.curve.color}" stroke-width="3" stroke-linecap="round"/>`);
      if (entry.caption) {
        const room = lw - 44;
        const scale = entry.caption.width > room ? Math.max(0.55, room / entry.caption.width) : 1;
        const ty = cy - (entry.caption.height * scale) / 2;
        parts.push(captionGroup(entry.caption, 38, ty, scale, 'eqe-graph-legend-label'));
      } else {
        const label = entry.curve.label.length > 36 ? entry.curve.label.slice(0, 35) + '…' : entry.curve.label;
        parts.push(`<text x="38" y="${cy + 4}" font-size="12" fill="${fg}" font-family="${LABEL_FONT}" stroke="none">${escapeXml(label)}</text>`);
      }
    });
    parts.push('</g>');
  }
  return {
    svg: `<svg xmlns="http://www.w3.org/2000/svg" class="eqe-graph-svg" viewBox="0 0 ${width} ${height}" width="${width}" height="${height}" role="img" aria-label="Graph of ${escapeXml(entries.join('; '))}" font-family="${LABEL_FONT}">${parts.join('')}</svg>`,
    width, height, view: { xmin, xmax, ymin, ymax }, curves: curves.map(c => ({ label: c.label, kind: c.kind, color: c.color, points: c.points ? c.points.filter(p => Number.isFinite(p.y)).filter((_, i) => i % Math.max(1, Math.floor(c.points.length / 120)) === 0).slice(0, 130) : undefined })),
    errors,
  };
}

function escapeXml(s) { return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;'); }

export default { plotEquations, compileExpression };

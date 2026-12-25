/**
 * Canonical Formularly equation object payload and editor-side helpers.
 *
 * The object layout follows the Formularly equation payload format:
 *
 *   {
 *     format: "formularly-equation", version: 1,
 *     id: "eq_XXXXXXXXXXXX", rev: 1, kind: "display" | "inline",
 *     source: "editor", created: "<ISO>", updated: "<ISO>",
 *     ast: { ...editor AST... }, latex: "...",
 *     style: { fontSize: 12, color: "#111827" },
 *     numbering: null | { ... },
 *     render: { width_pt, height_pt, depth_pt, font_size_pt, dpi, color,
 *               width_twips, height_twips, depth_twips,
 *               width_emu, height_emu, depth_emu,
 *               baseline_half_points, pixel_width, pixel_height },
 *     metadata: { title?, description?, alt?, ... },
 *     assets: {}, extra: {},
 *     hashes: { ast, semantic, format, payload }
 *   }
 *
 * Hashes are SHA-256 over canonical JSON (sorted keys, no insignificant
 * whitespace, shortest exact decimal numbers):
 *   ast       the editor AST exactly as stored;
 *   semantic  the AST with presentation-only attributes and metadata removed,
 *             so a Word or PowerPoint formatting rewrite is not an edit;
 *   format    presentation attributes in document order plus style and the
 *             restyleable render bits (font size, colour, DPI);
 *   payload   the complete payload with hashes.payload itself removed.
 *
 * The module runs unchanged in the browser and in Node: hashing is a small
 * synchronous SHA-256 over UTF-8, so no async crypto API is needed.
 */
import * as A from './ast.js';
import { renderMathSvg } from './render.js';
import { toLatex } from './latex.js';
import { toOmml } from './omml.js';

export const PAYLOAD_FORMAT = 'formularly-equation';
export const SCHEMA = PAYLOAD_FORMAT;
export const PAYLOAD_VERSION = 1;
export const PICTURE_SCHEMA = 'formularly.equation.picture/1';
export const DEFAULT_STYLE = Object.freeze({ fontSize: 12, color: '#111827' });
export const SVG_METADATA_ID = 'formularly-equation';
export const SVG_METADATA_FORMAT = 'application/vnd.formularly.equation+json';
export const EQUATION_MIME = 'application/x-formularly-equation+json';

export const EMU_PER_PT = 12700;
export const TWIPS_PER_PT = 20;
export const HALF_POINTS_PER_PT = 2;

export const SOURCES = Object.freeze([
  'editor', 'word', 'powerpoint', 'import', 'legacy-omml', 'clipboard', 'orphan',
]);

const ID_ALPHABET = '0123456789ABCDEFGHJKMNPQRSTVWXYZ';
const ID_RE = /^eq_[0-9A-HJKMNP-TV-Z]{12}$/;
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const LEGACY_SCHEMAS = new Set(['formularly.equation/1', 'formularly.equation', 'eqe.equation/1']);
const WRAPPER_KEYS = new Set(['format', 'equation']);
const PRESENTATION_NODE_KEYS = ['color'];
const PRESENTATION_PROP_KEYS = [
  'fill', 'stroke', 'border', 'color', 'size', 'font', 'opacity',
  'lineWidth', 'padding', 'background', 'alignMark',
];
const PRESENTATION_PROP_SET = new Set(PRESENTATION_PROP_KEYS);
const HASH_KEYS = ['ast', 'semantic', 'format', 'payload'];

export class EquationObjectError extends Error {
  constructor(code, message, details = {}) {
    super(message);
    this.name = 'EquationObjectError';
    this.code = code;
    this.details = details;
  }
}

// ---------------------------------------------------------------------------
// SHA-256 (synchronous, UTF-8)
// ---------------------------------------------------------------------------

const SHA256_K = new Uint32Array([
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
  0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
  0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
  0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
  0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
  0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
  0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
  0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
]);

function utf8Bytes(text) {
  if (typeof TextEncoder !== 'undefined') return new TextEncoder().encode(String(text));
  const str = String(text);
  const out = [];
  for (let i = 0; i < str.length; i++) {
    let code = str.charCodeAt(i);
    if (code >= 0xd800 && code <= 0xdbff && i + 1 < str.length) {
      const next = str.charCodeAt(i + 1);
      if (next >= 0xdc00 && next <= 0xdfff) {
        code = 0x10000 + ((code - 0xd800) << 10) + (next - 0xdc00);
        i += 1;
      }
    }
    if (code < 0x80) out.push(code);
    else if (code < 0x800) out.push(0xc0 | (code >> 6), 0x80 | (code & 63));
    else if (code < 0x10000) out.push(0xe0 | (code >> 12), 0x80 | ((code >> 6) & 63), 0x80 | (code & 63));
    else out.push(0xf0 | (code >> 18), 0x80 | ((code >> 12) & 63), 0x80 | ((code >> 6) & 63), 0x80 | (code & 63));
  }
  return new Uint8Array(out);
}

function rotr(x, n) { return (x >>> n) | (x << (32 - n)); }

export function sha256Bytes(bytes) {
  const data = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  const bitLen = data.length * 8;
  const padded = new Uint8Array((((data.length + 9) + 63) >> 6) << 6);
  padded.set(data);
  padded[data.length] = 0x80;
  const view = new DataView(padded.buffer);
  view.setUint32(padded.length - 8, Math.floor(bitLen / 0x100000000));
  view.setUint32(padded.length - 4, bitLen >>> 0);
  const h = new Uint32Array([
    0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
    0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
  ]);
  const w = new Uint32Array(64);
  for (let off = 0; off < padded.length; off += 64) {
    for (let i = 0; i < 16; i++) w[i] = view.getUint32(off + i * 4);
    for (let i = 16; i < 64; i++) {
      const s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >>> 3);
      const s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >>> 10);
      w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
    }
    let a = h[0], b = h[1], c = h[2], d = h[3], e = h[4], f = h[5], g = h[6], hh = h[7];
    for (let i = 0; i < 64; i++) {
      const S1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
      const ch = (e & f) ^ (~e & g);
      const t1 = (hh + S1 + ch + SHA256_K[i] + w[i]) >>> 0;
      const S0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
      const maj = (a & b) ^ (a & c) ^ (b & c);
      const t2 = (S0 + maj) >>> 0;
      hh = g; g = f; f = e; e = (d + t1) >>> 0;
      d = c; c = b; b = a; a = (t1 + t2) >>> 0;
    }
    h[0] = (h[0] + a) >>> 0; h[1] = (h[1] + b) >>> 0; h[2] = (h[2] + c) >>> 0; h[3] = (h[3] + d) >>> 0;
    h[4] = (h[4] + e) >>> 0; h[5] = (h[5] + f) >>> 0; h[6] = (h[6] + g) >>> 0; h[7] = (h[7] + hh) >>> 0;
  }
  let hex = '';
  for (let i = 0; i < 8; i++) hex += h[i].toString(16).padStart(8, '0');
  return hex;
}

export function sha256Hex(text) {
  return sha256Bytes(utf8Bytes(text));
}

// ---------------------------------------------------------------------------
// Canonical JSON (sorted keys, shortest exact decimal numbers)
// ---------------------------------------------------------------------------

export function canonicalJson(value) {
  if (value === null) return 'null';
  if (value === true) return 'true';
  if (value === false) return 'false';
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) throw new Error('non-finite numbers are not valid in an equation payload');
    if (value === 0) return '0';
    return JSON.stringify(value);
  }
  if (typeof value === 'string') {
    if (value.includes('\u0000')) throw new Error('NUL characters are not allowed in payload strings');
    return JSON.stringify(value);
  }
  if (Array.isArray(value)) return '[' + value.map(canonicalJson).join(',') + ']';
  if (typeof value === 'object') {
    const keys = Object.keys(value).filter(key => value[key] !== undefined).sort();
    return '{' + keys.map(key => {
      if (key.includes('\u0000')) throw new Error('NUL characters are not allowed in object keys');
      return JSON.stringify(key) + ':' + canonicalJson(value[key]);
    }).join(',') + '}';
  }
  throw new Error(`cannot serialise ${typeof value} to canonical JSON`);
}

// ---------------------------------------------------------------------------
// Hashing projections
// ---------------------------------------------------------------------------

function withoutPresentation(value) {
  if (Array.isArray(value)) return value.map(withoutPresentation);
  if (!value || typeof value !== 'object') return value;
  const out = {};
  for (const key of Object.keys(value)) {
    if (PRESENTATION_NODE_KEYS.includes(key) || key === 'metadata') continue;
    const item = value[key];
    if (key === 'props' && item && typeof item === 'object' && !Array.isArray(item)) {
      const kept = {};
      for (const pk of Object.keys(item)) {
        if (!PRESENTATION_PROP_SET.has(pk)) kept[pk] = withoutPresentation(item[pk]);
      }
      if (Object.keys(kept).length) out[key] = kept;
      continue;
    }
    out[key] = withoutPresentation(item);
  }
  return out;
}

export function semanticProjection(ast) {
  const projected = withoutPresentation(ast);
  if (projected && typeof projected === 'object' && !Array.isArray(projected)) delete projected.metadata;
  return projected;
}

function presentationAttrs(node) {
  const attrs = {};
  for (const key of PRESENTATION_NODE_KEYS) {
    if (node[key] != null) attrs[key] = node[key];
  }
  const props = node.props;
  if (props && typeof props === 'object' && !Array.isArray(props)) {
    for (const key of PRESENTATION_PROP_KEYS) {
      if (props[key] != null) attrs[`props.${key}`] = props[key];
    }
  }
  return attrs;
}

function walkPresentation(node, path, out) {
  if (Array.isArray(node)) {
    node.forEach((child, index) => walkPresentation(child, path ? `${path}.${index}` : String(index), out));
    return;
  }
  if (!node || typeof node !== 'object') return;
  const attrs = presentationAttrs(node);
  if (Object.keys(attrs).length) out.push({ path: path || 'root', attrs });
  for (const key of ['children', 'slots', 'rows', 'lines']) {
    if (key in node) walkPresentation(node[key], path ? `${path}.${key}` : key, out);
  }
}

export function formatProjection(ast, style, render) {
  const nodes = [];
  walkPresentation(ast, '', nodes);
  const renderBits = {};
  if (render && typeof render === 'object') {
    for (const key of ['font_size_pt', 'color', 'dpi']) {
      if (render[key] != null) renderBits[key] = render[key];
    }
  }
  return { nodes, style: style || {}, render: renderBits };
}

export function astHash(ast) {
  return sha256Hex(canonicalJson(ast));
}

export function semanticHash(ast) {
  return sha256Hex(canonicalJson(semanticProjection(ast)));
}

export function formatHash(ast, style, render) {
  return sha256Hex(canonicalJson(formatProjection(ast, style, render)));
}

export function payloadHash(payload) {
  const body = { ...payload };
  const hashes = { ...(body.hashes && typeof body.hashes === 'object' ? body.hashes : {}) };
  delete hashes.payload;
  body.hashes = hashes;
  return sha256Hex(canonicalJson(body));
}

function stampObject(obj) {
  const hashes = {
    ast: astHash(obj.ast),
    semantic: semanticHash(obj.ast),
    format: formatHash(obj.ast, obj.style || {}, obj.render || {}),
  };
  const payload = { ...obj, hashes: { ...hashes } };
  hashes.payload = payloadHash(payload);
  obj.hashes = { ast: hashes.ast, semantic: hashes.semantic, format: hashes.format, payload: hashes.payload };
  return obj;
}

// ---------------------------------------------------------------------------
// Identity, time and style
// ---------------------------------------------------------------------------

function randomBytes(count) {
  const out = new Uint8Array(count);
  const webCrypto = globalThis.crypto;
  if (webCrypto && typeof webCrypto.getRandomValues === 'function') {
    webCrypto.getRandomValues(out);
    return out;
  }
  for (let i = 0; i < count; i++) out[i] = Math.floor(Math.random() * 256);
  return out;
}

export function newEquationId() {
  const bytes = randomBytes(12);
  let id = 'eq_';
  for (let i = 0; i < 12; i++) id += ID_ALPHABET[bytes[i] % 32];
  return id;
}

export function isValidEquationId(id) {
  if (typeof id !== 'string') return false;
  return ID_RE.test(id) || UUID_RE.test(id);
}

export function utcNow() {
  return new Date().toISOString().replace(/\.\d{3}Z$/, 'Z');
}

function isoNow(now) {
  if (now == null) return utcNow();
  if (now instanceof Date) return now.toISOString().replace(/\.\d{3}Z$/, 'Z');
  if (typeof now === 'number') return new Date(now).toISOString().replace(/\.\d{3}Z$/, 'Z');
  return String(now);
}

export function normalizeStyle(style) {
  const input = style && typeof style === 'object' && !Array.isArray(style) ? style : {};
  const out = { ...DEFAULT_STYLE };
  const size = Number(input.fontSize);
  if (Number.isFinite(size) && size > 0 && size <= 144) out.fontSize = Math.round(size * 100) / 100;
  if (typeof input.color === 'string' && input.color.trim()) out.color = input.color.trim();
  for (const key of Object.keys(input)) {
    if (key === 'fontSize' || key === 'color' || input[key] === undefined) continue;
    out[key] = A.clone(input[key]);
  }
  return out;
}

function cloneObject(value) {
  return value && typeof value === 'object' && !Array.isArray(value) ? A.clone(value) : {};
}

function normalizeAst(docOrNode) {
  return A.normalizeMath(docOrNode && docOrNode.type === 'math' ? A.clone(docOrNode) : docOrNode);
}

function validateCanonicalAst(doc) {
  const errors = [];
  if (!doc || typeof doc !== 'object' || Array.isArray(doc)) return { ok: false, errors: ['ast.root_not_object'] };
  if (doc.type !== 'math') errors.push('ast.root_type');
  if (doc.version !== 1) errors.push('ast.root_version');
  if (doc.style !== 'display' && doc.style !== 'inline') errors.push('ast.root_style');
  if (!Array.isArray(doc.children)) {
    errors.push('ast.root_children');
    return { ok: false, errors };
  }
  const walk = (node, path) => {
    if (!node || typeof node !== 'object' || Array.isArray(node)) {
      errors.push(`${path}.not_object`);
      return;
    }
    if (!node.type || typeof node.type !== 'string') errors.push(`${path}.missing_type`);
    if (node.type === 'char' && typeof node.value !== 'string') errors.push(`${path}.char_value`);
    if (node.type === 'template' && !Array.isArray(node.slots)) errors.push(`${path}.template_slots`);
    if (Array.isArray(node.slots)) node.slots.forEach((slot, si) => {
      if (Array.isArray(slot)) slot.forEach((child, ci) => walk(child, `${path}.slots.${si}.${ci}`));
    });
    if (Array.isArray(node.rows)) node.rows.forEach((row, ri) => {
      const cells = Array.isArray(row) ? row : (row && Array.isArray(row.cells) ? row.cells : null);
      if (cells) cells.forEach((cell, ci) => {
        if (Array.isArray(cell)) cell.forEach((child, ni) => walk(child, `${path}.rows.${ri}.${ci}.${ni}`));
      });
    });
    if (Array.isArray(node.lines)) node.lines.forEach((line, li) => {
      if (Array.isArray(line)) line.forEach((child, ni) => walk(child, `${path}.lines.${li}.${ni}`));
    });
    if (Array.isArray(node.children)) node.children.forEach((child, ci) => walk(child, `${path}.children.${ci}`));
  };
  doc.children.forEach((child, index) => walk(child, `ast.children.${index}`));
  return { ok: errors.length === 0, errors };
}

function requireValidAst(ast) {
  const check = A.validateAst(ast);
  if (!check.ok) {
    throw new EquationObjectError('invalid-ast', 'Equation AST is not valid', { errors: check.errors });
  }
  return ast;
}

function assertStrictAst(doc, opts) {
  if (!opts || opts.strict !== true) return;
  const check = validateCanonicalAst(doc);
  if (!check.ok) {
    throw new EquationObjectError('invalid-ast', 'Equation AST is not valid', { errors: check.errors });
  }
}

// ---------------------------------------------------------------------------
// Render metrics
// ---------------------------------------------------------------------------

export function roundHalfUp(value) {
  const v = Number(value);
  return v >= 0 ? Math.floor(v + 0.5) : -Math.floor(-v + 0.5);
}

export function roundMetric(value, digits = 4) {
  const v = Number(value);
  if (!Number.isFinite(v)) return 0;
  const factor = 10 ** digits;
  const rounded = (v < 0 ? -1 : 1) * Math.floor(Math.abs(v) * factor + 0.5) / factor;
  return rounded === 0 ? 0 : rounded;
}

export function renderDerivations(render) {
  if (!render || typeof render !== 'object') return {};
  const width = Number(render.width_pt);
  const height = Number(render.height_pt);
  const depth = Number(render.depth_pt);
  if (![width, height, depth].every(Number.isFinite)) return {};
  const dpi = Number.isInteger(Number(render.dpi)) && Number(render.dpi) > 0 ? Number(render.dpi) : 600;
  return {
    width_twips: roundHalfUp(width * TWIPS_PER_PT),
    height_twips: roundHalfUp(height * TWIPS_PER_PT),
    depth_twips: roundHalfUp(depth * TWIPS_PER_PT),
    width_emu: roundHalfUp(width * EMU_PER_PT),
    height_emu: roundHalfUp(height * EMU_PER_PT),
    depth_emu: roundHalfUp(depth * EMU_PER_PT),
    baseline_half_points: -roundHalfUp(depth * HALF_POINTS_PER_PT),
    pixel_width: Math.max(1, roundHalfUp((width / 72) * dpi)),
    pixel_height: Math.max(1, roundHalfUp((height / 72) * dpi)),
  };
}

export function normaliseRender(render) {
  const out = { ...(render && typeof render === 'object' ? render : {}) };
  Object.assign(out, renderDerivations(out));
  return out;
}

export function validateRenderRecord(render) {
  const errors = [];
  if (!render || typeof render !== 'object' || Array.isArray(render)) return ['render.missing'];
  for (const key of ['width_pt', 'height_pt', 'depth_pt', 'font_size_pt']) {
    if (typeof render[key] !== 'number' || !Number.isFinite(render[key])) errors.push(`render.${key}`);
  }
  if (errors.length) return errors;
  if (render.width_pt <= 0) errors.push('render.width_nonpositive');
  if (render.height_pt <= 0) errors.push('render.height_nonpositive');
  if (render.depth_pt < 0) errors.push('render.depth_negative');
  if (render.depth_pt > render.height_pt + 1e-6) errors.push('render.depth_exceeds_height');
  if (render.font_size_pt <= 0) errors.push('render.font_size_nonpositive');
  const dpi = render.dpi === undefined ? 600 : render.dpi;
  if (!Number.isInteger(dpi) || dpi <= 0) errors.push('render.dpi_invalid');
  for (const [key, want] of Object.entries(renderDerivations(render))) {
    if (!(key in render)) errors.push(`render.${key}_missing`);
    else if (render[key] !== want) errors.push(`render.${key}_mismatch`);
  }
  if (render.color != null && (typeof render.color !== 'string' || !render.color)) errors.push('render.color_invalid');
  return errors;
}

/** Spacing and size preferences carried by equation options or extra.preferences. */
export function preferenceOptions(opts = {}) {
  const pref = opts.preferences && typeof opts.preferences === 'object'
    ? opts.preferences
    : (opts.extra && typeof opts.extra === 'object' && opts.extra.preferences && typeof opts.extra.preferences === 'object'
      ? opts.extra.preferences
      : null);
  const sizes = opts.sizes || pref?.sizes || null;
  const spacing = opts.spacing || pref?.spacing || null;
  return {
    ...(sizes ? { sizes } : {}),
    ...(spacing ? { spacing } : {}),
  };
}

/** Render the AST with the editor layout/render pipeline and record its metrics. */
export function renderEquationMetrics(docOrNode, opts = {}) {
  const ast = normalizeAst(docOrNode);
  const prefs = preferenceOptions(opts);
  const full = prefs.sizes?.Full;
  const fullPt = full && typeof full === 'object' ? Number(full.value) : Number(full);
  const style = normalizeStyle({
    fontSize: opts.fontSize ?? opts.font_size_pt ?? (Number.isFinite(fullPt) && fullPt > 0 ? fullPt : undefined),
    color: opts.color,
  });
  const dpi = Number.isInteger(Number(opts.dpi)) && Number(opts.dpi) > 0 ? Number(opts.dpi) : 600;
  // The stored picture and its size are the finished equation, without the
  // editor's empty-box placeholders.
  const rendered = renderMathSvg(ast, {
    fontSize: 24,
    color: style.color,
    editing: false,
    ...preferenceOptions(opts),
  });
  const layout = rendered.layout || {};
  const widthEm = Number(rendered.width ?? layout.w ?? 0);
  const ascentEm = Number(rendered.height ?? layout.h ?? 0);
  const depthEm = Number(rendered.depth ?? layout.d ?? 0);
  const heightEm = Math.max(ascentEm + depthEm, depthEm, 1e-6);
  const widthPt = roundMetric(widthEm * style.fontSize);
  const heightPt = roundMetric(heightEm * style.fontSize);
  const depthPt = roundMetric(Math.max(0, depthEm) * style.fontSize);
  const render = normaliseRender({
    font_size_pt: style.fontSize,
    width_pt: widthPt,
    height_pt: heightPt,
    depth_pt: depthPt,
    dpi,
    color: style.color,
  });
  if (opts.media && typeof opts.media === 'object' && Object.keys(opts.media).length) {
    render.media = { ...opts.media };
  }
  return {
    render,
    svg: rendered.svg,
    width_em: roundMetric(widthEm),
    height_em: roundMetric(heightEm),
    depth_em: roundMetric(depthEm),
  };
}

export const renderEquationObject = renderEquationMetrics;

export function latexOf(docOrNode) {
  return toLatex(A.normalizeMath(docOrNode));
}

// ---------------------------------------------------------------------------
// Build / parse / update / duplicate
// ---------------------------------------------------------------------------

function mergedStyle(opts = {}) {
  return normalizeStyle({
    ...(opts.style && typeof opts.style === 'object' ? opts.style : {}),
    ...(opts.fontSize != null ? { fontSize: opts.fontSize } : {}),
    ...(opts.font_size_pt != null ? { fontSize: opts.font_size_pt } : {}),
    ...(opts.color != null ? { color: opts.color } : {}),
  });
}

function mergedMetadata(opts = {}) {
  const metadata = cloneObject(opts.metadata);
  if (opts.title != null) metadata.title = String(opts.title);
  if (opts.description != null) metadata.description = String(opts.description);
  if (opts.alt != null) metadata.alt = String(opts.alt);
  return metadata;
}

function pruneOptional(obj) {
  for (const key of ['metadata', 'assets', 'extra']) {
    if (obj[key] && typeof obj[key] === 'object' && Object.keys(obj[key]).length === 0) delete obj[key];
  }
  if (obj.numbering == null) delete obj.numbering;
  if (obj.render == null) delete obj.render;
  else if (typeof obj.render === 'object' && Object.keys(obj.render).length === 0) delete obj.render;
  if (obj.latex === null || obj.latex === undefined) delete obj.latex;
  return obj;
}

function hashesMatchPayload(obj, rawHashes) {
  if (!rawHashes || typeof rawHashes !== 'object') return false;
  if (!HASH_KEYS.every(key => typeof rawHashes[key] === 'string' && /^[0-9a-f]{64}$/.test(rawHashes[key]))) return false;
  return rawHashes.ast === astHash(obj.ast)
    && rawHashes.semantic === semanticHash(obj.ast)
    && rawHashes.format === formatHash(obj.ast, obj.style || {}, obj.render || {})
    && rawHashes.payload === payloadHash({ ...obj, hashes: { ast: rawHashes.ast, semantic: rawHashes.semantic, format: rawHashes.format } });
}

export function buildEquationObject(docOrNode, opts = {}) {
  assertStrictAst(docOrNode, opts);
  const ast = requireValidAst(normalizeAst(docOrNode));
  const now = isoNow(opts.now);
  const kind = opts.kind === 'inline' || (!opts.kind && ast.style === 'inline') ? 'inline' : 'display';
  ast.style = kind;
  const id = opts.id || newEquationId();
  if (!isValidEquationId(id)) {
    throw new EquationObjectError('invalid-id', `Not a valid equation id: ${String(id)}`);
  }
  const style = mergedStyle(opts);
  const metadata = mergedMetadata(opts);
  const rawRev = Number(opts.rev);
  const rev = Number.isFinite(rawRev) && rawRev >= 1 ? Math.trunc(rawRev) : 1;
  let render = null;
  if (opts.render === false) {
    if (opts.renderInfo && typeof opts.renderInfo === 'object') render = normaliseRender(opts.renderInfo);
  } else if (opts.render && typeof opts.render === 'object' && !Array.isArray(opts.render)
      && opts.render.width_pt != null) {
    render = normaliseRender(opts.render);
  } else {
    render = renderEquationMetrics(ast, {
      fontSize: style.fontSize,
      color: style.color,
      dpi: opts.dpi,
      media: opts.media,
      ...preferenceOptions(opts),
    }).render;
  }
  const source = opts.source ? String(opts.source) : 'editor';
  const obj = {
    format: PAYLOAD_FORMAT,
    version: PAYLOAD_VERSION,
    id,
    rev,
    kind,
    source: source === 'file' ? 'import' : source,
    created: opts.created ? String(opts.created) : now,
    updated: opts.updated ? String(opts.updated) : now,
    ast,
    latex: opts.latex != null ? String(opts.latex) : toLatex(ast),
    style,
    numbering: opts.numbering != null ? A.clone(opts.numbering) : null,
    render,
    metadata,
    assets: cloneObject(opts.assets),
    extra: cloneObject(opts.extra),
  };
  return stampObject(pruneOptional(obj));
}

function readDataUrlText(text) {
  const match = /^data:([^,]*?),(.*)$/is.exec(String(text).trim());
  if (!match) return null;
  const meta = match[1] || '';
  const body = match[2] || '';
  if (/;base64/i.test(meta)) {
    if (typeof atob === 'function') {
      const binary = atob(body);
      const bytes = new Uint8Array(binary.length);
      for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
      return new TextDecoder('utf-8').decode(bytes);
    }
    return null;
  }
  try { return decodeURIComponent(body); } catch { return body; }
}

function coerceRawPayload(input) {
  let raw = input;
  if (typeof raw === 'string') {
    const text = raw.trim();
    if (!text) throw new EquationObjectError('invalid-json', 'Empty equation payload');
    if (/^data:image\/svg\+xml/i.test(text)) {
      const svgText = readDataUrlText(text);
      const embedded = svgText ? extractEquationFromSvg(svgText) : null;
      if (!embedded) throw new EquationObjectError('no-payload', 'SVG data URL contains no Formularly equation payload');
      raw = embedded;
    } else if (text.startsWith('{') || text.startsWith('[')) {
      try {
        raw = JSON.parse(text);
      } catch (err) {
        throw new EquationObjectError('invalid-json', `Equation payload is not valid JSON: ${err.message}`);
      }
    } else if (/<svg[\s>]/i.test(text)) {
      const embedded = extractEquationFromSvg(text);
      if (!embedded) throw new EquationObjectError('no-payload', 'SVG contains no Formularly equation payload');
      raw = embedded;
    } else {
      try {
        raw = JSON.parse(text);
      } catch (err) {
        throw new EquationObjectError('invalid-json', `Equation payload is not valid JSON: ${err.message}`);
      }
    }
  }
  if (typeof raw === 'string') return coerceRawPayload(raw);
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
    throw new EquationObjectError('invalid-payload', 'Equation payload must be a JSON object');
  }
  if (raw.equation && typeof raw.equation === 'object'
      && (raw.format === PAYLOAD_FORMAT || raw.format === SCHEMA || raw.schema === SCHEMA || raw.schema === PICTURE_SCHEMA)) {
    raw = raw.equation;
  }
  return raw;
}

export function parseEquationObject(input, opts = {}) {
  const raw = coerceRawPayload(input);
  if (raw.format === 'equation-editor' && raw.ast) {
    const id = raw.id || newEquationId();
    return buildEquationObject(raw.ast, {
      id,
      kind: raw.kind,
      style: raw.style,
      source: 'import',
      latex: raw.latex,
      title: raw.title,
      description: raw.description,
      created: raw.savedAt,
      updated: raw.savedAt,
      now: opts.now,
      render: opts.render,
      pxPerEm: opts.pxPerEm,
    });
  }
  const isPicture = raw.schema === PICTURE_SCHEMA || raw.format === PICTURE_SCHEMA;
  const isLegacy = raw.schema != null && (LEGACY_SCHEMAS.has(raw.schema) || raw.schema === PAYLOAD_FORMAT);
  if (raw.format != null && raw.format !== PAYLOAD_FORMAT && !isPicture && !isLegacy) {
    throw new EquationObjectError('unsupported-format', `Unsupported equation payload format: ${String(raw.format)}`);
  }
  if (raw.schema != null && raw.schema !== PAYLOAD_FORMAT && !LEGACY_SCHEMAS.has(raw.schema) && !isPicture) {
    throw new EquationObjectError('unsupported-schema', `Unsupported equation schema: ${String(raw.schema)}`);
  }
  if (raw.version != null && Number(raw.version) !== PAYLOAD_VERSION) {
    throw new EquationObjectError('unsupported-version', `Unsupported equation payload version: ${String(raw.version)}`);
  }
  if (!raw.ast || typeof raw.ast !== 'object') {
    throw new EquationObjectError('invalid-ast', 'Equation payload has no AST');
  }
  assertStrictAst(raw.ast, opts);
  const ast = requireValidAst(normalizeAst(raw.ast));
  let id = raw.id;
  if (id == null || id === '') {
    if (opts.assignMissingId !== true) throw new EquationObjectError('invalid-id', 'Equation payload has no id');
    id = newEquationId();
  }
  if (!isValidEquationId(id)) {
    throw new EquationObjectError('invalid-id', `Not a valid equation id: ${String(id)}`);
  }
  const kind = raw.kind === 'inline' || raw.kind === 'display'
    ? raw.kind
    : (ast.style === 'inline' ? 'inline' : 'display');
  ast.style = kind;
  const style = normalizeStyle(raw.style);
  const now = isoNow(opts.now);
  const metadata = cloneObject(raw.metadata);
  const legacyExtra = cloneObject(raw.extra);
  if (metadata.title == null) {
    if (raw.title != null) metadata.title = String(raw.title);
    else if (legacyExtra.title != null) metadata.title = String(legacyExtra.title);
  }
  if (metadata.description == null) {
    if (raw.description != null) metadata.description = String(raw.description);
    else if (legacyExtra.description != null) metadata.description = String(legacyExtra.description);
  }
  if (metadata.title != null) delete legacyExtra.title;
  if (metadata.description != null) delete legacyExtra.description;
  const extra = isLegacy || isPicture ? legacyExtra : cloneObject(raw.extra);
  const rawRev = Number(raw.rev);
  const rev = Number.isFinite(rawRev) && rawRev >= 1 ? Math.trunc(rawRev) : 1;
  let render = null;
  if (opts.render === false) {
    if (raw.render && typeof raw.render === 'object' && raw.render.width_pt != null) {
      render = normaliseRender(raw.render);
    }
  } else if (!isLegacy && raw.render && typeof raw.render === 'object'
      && raw.render.width_pt != null && raw.render.height_pt != null && raw.render.depth_pt != null) {
    render = normaliseRender(raw.render);
  } else {
    render = renderEquationMetrics(ast, {
      fontSize: style.fontSize,
      color: style.color,
      dpi: opts.dpi,
      media: opts.media,
      ...preferenceOptions(opts),
      ...preferenceOptions({ extra: raw.extra }),
    }).render;
  }
  const source = raw.source ? String(raw.source) : (isPicture ? 'editor' : 'editor');
  const obj = {
    format: PAYLOAD_FORMAT,
    version: PAYLOAD_VERSION,
    id,
    rev,
    kind,
    source: source === 'file' ? 'import' : source,
    created: raw.created ? String(raw.created) : now,
    updated: raw.updated ? String(raw.updated) : now,
    ast,
    latex: raw.latex != null ? String(raw.latex) : toLatex(ast),
    style,
    numbering: raw.numbering != null ? A.clone(raw.numbering) : null,
    render,
    metadata,
    assets: cloneObject(raw.assets),
    extra,
  };
  const handled = new Set([
    'format', 'version', 'id', 'rev', 'kind', 'source', 'created', 'updated', 'ast', 'latex',
    'style', 'numbering', 'render', 'metadata', 'assets', 'extra', 'hashes',
    'schema', 'semantic_hash', 'format_hash', 'anchor', 'title', 'description',
    'sha256', 'ast_sha256', 'equation',
  ]);
  for (const key of Object.keys(raw)) {
    if (handled.has(key)) continue;
    obj[key] = A.clone(raw[key]);
  }
  pruneOptional(obj);
  const storedHashes = raw.format === PAYLOAD_FORMAT ? raw.hashes : null;
  if (hashesMatchPayload(obj, storedHashes)) {
    obj.hashes = {
      ast: storedHashes.ast,
      semantic: storedHashes.semantic,
      format: storedHashes.format,
      payload: storedHashes.payload,
    };
    return obj;
  }
  return stampObject(obj);
}

export function tryParseEquationObject(input, opts = {}) {
  try {
    return { ok: true, object: parseEquationObject(input, opts) };
  } catch (err) {
    if (err instanceof EquationObjectError) {
      return { ok: false, error: { code: err.code, message: err.message, details: err.details || {} } };
    }
    return { ok: false, error: { code: 'invalid-payload', message: String((err && err.message) || err), details: {} } };
  }
}

export function verifyEquationObject(input, opts = {}) {
  let raw;
  try {
    raw = coerceRawPayload(input);
  } catch (err) {
    return {
      ok: false, hash_valid: false, hashes_present: false, ast_match: false, semantic_match: false,
      format_match: false, payload_match: false,
      errors: [{ code: err.code || 'invalid-payload', message: err.message }],
    };
  }
  const errors = [];
  if (raw.format !== PAYLOAD_FORMAT) errors.push({ code: 'payload.format', message: 'format must be formularly-equation' });
  if (raw.version !== PAYLOAD_VERSION) errors.push({ code: 'payload.version', message: 'version must be 1' });
  if (!isValidEquationId(raw.id)) errors.push({ code: 'payload.id', message: 'id is not valid' });
  if (!Number.isInteger(raw.rev) || raw.rev < 1) errors.push({ code: 'payload.rev', message: 'rev must be a positive integer' });
  if (raw.kind !== 'inline' && raw.kind !== 'display') errors.push({ code: 'payload.kind', message: 'kind must be inline or display' });
  const astCheck = validateCanonicalAst(raw.ast);
  if (!astCheck.ok) errors.push({ code: 'payload.ast', message: 'AST is not valid', details: astCheck.errors });
  if (raw.render === undefined) errors.push({ code: 'render.missing', message: 'payload has no render record' });
  else {
    for (const code of validateRenderRecord(raw.render)) {
      errors.push({ code: 'render.invalid', message: `${code} is invalid or inconsistent` });
    }
  }
  const stored = raw.hashes && typeof raw.hashes === 'object' ? raw.hashes : {};
  const hex = value => typeof value === 'string' && /^[0-9a-f]{64}$/.test(value);
  const hashesPresent = HASH_KEYS.every(key => hex(stored[key]));
  if (!raw.hashes || typeof raw.hashes !== 'object') {
    errors.push({ code: 'payload.hashes_missing', message: 'payload has no hashes object' });
  } else {
    for (const key of HASH_KEYS) {
      if (!hex(stored[key])) errors.push({ code: `payload.hash_missing`, message: `hashes.${key} is missing or invalid` });
    }
  }
  let astMatch = false;
  let semanticMatch = false;
  let formatMatch = false;
  let payloadMatch = false;
  try {
    const ast = raw.ast;
    const computedAst = astHash(ast);
    const computedSemantic = semanticHash(ast);
    const computedFormat = formatHash(ast, raw.style || {}, raw.render || {});
    const computedPayload = payloadHash(raw);
    astMatch = hex(stored.ast) && stored.ast === computedAst;
    semanticMatch = hex(stored.semantic) && stored.semantic === computedSemantic;
    formatMatch = hex(stored.format) && stored.format === computedFormat;
    payloadMatch = hex(stored.payload) && stored.payload === computedPayload;
    if (hex(stored.ast) && !astMatch) errors.push({ code: 'hash.ast_mismatch', message: 'stored ast hash does not match the AST' });
    if (hex(stored.semantic) && !semanticMatch) errors.push({ code: 'hash.semantic_mismatch', message: 'stored semantic hash does not match the AST' });
    if (hex(stored.format) && !formatMatch) errors.push({ code: 'hash.format_mismatch', message: 'stored format hash does not match the presentation' });
    if (hex(stored.payload) && !payloadMatch) errors.push({ code: 'hash.payload_mismatch', message: 'stored payload hash does not match the payload contents' });
  } catch (err) {
    errors.push({ code: 'payload.serialisation', message: String((err && err.message) || err) });
  }
  return {
    ok: errors.length === 0,
    hash_valid: astMatch && semanticMatch && formatMatch && payloadMatch,
    hashes_present: hashesPresent,
    ast_match: astMatch,
    semantic_match: semanticMatch,
    format_match: formatMatch,
    payload_match: payloadMatch,
    errors,
  };
}

export function updateEquationObject(existing, astInput, opts = {}) {
  const base = parseEquationObject(existing, { assignMissingId: false, render: false });
  let nextInput = astInput;
  if (nextInput == null) nextInput = opts.ast;
  if (nextInput && typeof nextInput === 'object' && !Array.isArray(nextInput)
      && nextInput.ast && nextInput.type !== 'math' && nextInput.type !== 'row') {
    nextInput = nextInput.ast;
  }
  if (nextInput == null) {
    throw new EquationObjectError('invalid-ast', 'An AST is needed to update an equation object');
  }
  assertStrictAst(nextInput, opts);
  const ast = requireValidAst(normalizeAst(nextInput));
  const kind = opts.kind === 'inline' || opts.kind === 'display' ? opts.kind : base.kind;
  ast.style = kind;
  const style = normalizeStyle({
    ...base.style,
    ...(opts.style && typeof opts.style === 'object' ? opts.style : {}),
    ...(opts.fontSize != null ? { fontSize: opts.fontSize } : {}),
    ...(opts.font_size_pt != null ? { fontSize: opts.font_size_pt } : {}),
    ...(opts.color != null ? { color: opts.color } : {}),
  });
  const metadata = cloneObject(base.metadata);
  if (opts.metadata && typeof opts.metadata === 'object') Object.assign(metadata, A.clone(opts.metadata));
  if (opts.title !== undefined) metadata.title = opts.title == null ? undefined : String(opts.title);
  if (opts.description !== undefined) metadata.description = opts.description == null ? undefined : String(opts.description);
  if (opts.alt !== undefined) metadata.alt = opts.alt == null ? undefined : String(opts.alt);
  for (const key of Object.keys(metadata)) if (metadata[key] === undefined) delete metadata[key];
  const extra = cloneObject(base.extra);
  if (opts.extra && typeof opts.extra === 'object') Object.assign(extra, A.clone(opts.extra));
  const numbering = opts.numbering !== undefined ? (opts.numbering == null ? null : A.clone(opts.numbering)) : (base.numbering ?? null);
  const source = opts.source !== undefined ? String(opts.source) : base.source;
  const assets = opts.assets !== undefined ? cloneObject(opts.assets) : cloneObject(base.assets);
  const newSemantic = semanticHash(ast);
  const newFormat = formatHash(ast, style, base.render || {});
  const changed = newSemantic !== (base.hashes ? base.hashes.semantic : '');
  let render;
  if (opts.render === false) render = base.render ? normaliseRender(base.render) : undefined;
  else if (opts.render && typeof opts.render === 'object' && !Array.isArray(opts.render) && opts.render.width_pt != null) {
    render = normaliseRender(opts.render);
  } else {
    render = renderEquationMetrics(ast, {
      fontSize: style.fontSize,
      color: style.color,
      dpi: opts.dpi ?? (base.render && base.render.dpi),
      media: opts.media,
      ...preferenceOptions(opts),
      ...preferenceOptions({ extra: base.extra }),
    }).render;
  }
  const formatWithRender = formatHash(ast, style, render || {});
  const formatChanged = formatWithRender !== (base.hashes ? base.hashes.format : '');
  const metadataChanged = canonicalJson(metadata) !== canonicalJson(base.metadata || {})
    || canonicalJson(extra) !== canonicalJson(base.extra || {})
    || canonicalJson(numbering) !== canonicalJson(base.numbering ?? null)
    || source !== base.source
    || canonicalJson(assets) !== canonicalJson(base.assets || {})
    || canonicalJson(render || {}) !== canonicalJson(base.render || {});
  const anyChange = changed || formatChanged || metadataChanged;
  const revisionBumped = changed || opts.force === true || opts.forceRevision === true;
  const now = isoNow(opts.now);
  const rev = base.rev + (revisionBumped ? 1 : 0);
  const updated = anyChange || revisionBumped ? now : base.updated;
  const nextLatex = opts.latex != null ? String(opts.latex) : (changed ? toLatex(ast) : base.latex);
  const out = {
    ...base,
    format: PAYLOAD_FORMAT,
    version: PAYLOAD_VERSION,
    id: base.id,
    rev,
    kind,
    source,
    created: base.created,
    updated,
    ast,
    latex: nextLatex,
    style,
    numbering,
    render,
    metadata,
    assets,
    extra,
  };
  if (render === undefined) delete out.render;
  stampObject(pruneOptional(out));
  return {
    object: out,
    changed,
    formatChanged,
    metadataChanged,
    revisionBumped,
    previousRev: base.rev,
  };
}

export function duplicateEquationObject(existing, opts = {}) {
  const base = parseEquationObject(existing, { assignMissingId: false, render: false });
  const now = isoNow(opts.now);
  const id = opts.id || newEquationId();
  if (!isValidEquationId(id)) {
    throw new EquationObjectError('invalid-id', `Not a valid equation id: ${String(id)}`);
  }
  let render = base.render ? normaliseRender(base.render) : undefined;
  if (render && render.media && typeof render.media === 'object') {
    const prefix = opts.host === 'powerpoint' || opts.host === 'pptx' ? 'ppt' : 'word';
    const media = {};
    for (const ext of Object.keys(render.media)) {
      media[ext] = ['png', 'svg', 'emf'].includes(ext) ? `${prefix}/media/eqe_${id}.${ext}` : render.media[ext];
    }
    render = { ...render, media };
  }
  const obj = {
    format: PAYLOAD_FORMAT,
    version: PAYLOAD_VERSION,
    id,
    rev: 1,
    kind: base.kind,
    source: opts.source ? String(opts.source) : base.source,
    created: now,
    updated: now,
    ast: A.clone(base.ast),
    latex: base.latex,
    style: normalizeStyle(base.style),
    numbering: base.numbering != null ? A.clone(base.numbering) : null,
    render,
    metadata: A.clone(base.metadata || {}),
    assets: A.clone(base.assets || {}),
    extra: A.clone(base.extra || {}),
  };
  if (!render) delete obj.render;
  return stampObject(pruneOptional(obj));
}

// ---------------------------------------------------------------------------
// SVG / text payload transport
// ---------------------------------------------------------------------------

function escapeXml(text) {
  return String(text)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&apos;');
}

function unescapeXml(text) {
  return String(text)
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/&apos;/g, "'")
    .replace(/&amp;/g, '&');
}

/** Put the canonical payload inside an SVG <metadata> element. */
export function embedEquationInSvg(svg, equation) {
  const object = parseEquationObject(equation, { assignMissingId: false, render: false });
  const payload = escapeXml(canonicalJson(object));
  const meta = `<metadata id="${SVG_METADATA_ID}" data-format="${SVG_METADATA_FORMAT}">${payload}</metadata>`;
  let out = String(svg || '');
  const existing = new RegExp(`<metadata[^>]*id=["']${SVG_METADATA_ID}["'][^>]*>[\\s\\S]*?</metadata>`, 'i');
  if (existing.test(out)) return out.replace(existing, () => meta);
  const closing = /<\/svg>\s*$/i;
  if (!closing.test(out)) throw new EquationObjectError('invalid-svg', 'SVG has no closing </svg> element');
  out = out.replace(closing, () => `${meta}</svg>`);
  return out;
}

export function extractEquationFromSvg(svg) {
  const text = String(svg || '');
  const specific = new RegExp(`<metadata[^>]*id=["']${SVG_METADATA_ID}["'][^>]*>([\\s\\S]*?)</metadata>`, 'i').exec(text);
  const generic = specific || /<metadata[^>]*>([\s\S]*?)<\/metadata>/i.exec(text);
  if (!generic) return null;
  const body = unescapeXml(generic[1]).trim();
  if (!body) return null;
  try {
    const parsed = JSON.parse(body);
    return parsed && typeof parsed === 'object' ? parsed : null;
  } catch {
    return null;
  }
}

/** Decode a payload from JSON text, SVG markup, or an SVG data URL. */
export function extractEquationFromText(text) {
  if (typeof text !== 'string') return null;
  const trimmed = text.trim();
  if (!trimmed) return null;
  if (/^data:image\/svg\+xml/i.test(trimmed)) {
    const svgText = readDataUrlText(trimmed);
    return svgText ? extractEquationFromSvg(svgText) : null;
  }
  if (trimmed.startsWith('{') || trimmed.startsWith('[')) {
    try {
      const parsed = JSON.parse(trimmed);
      return parsed && typeof parsed === 'object' ? parsed : null;
    } catch {
      return null;
    }
  }
  if (/<svg[\s>]/i.test(trimmed)) return extractEquationFromSvg(trimmed);
  return null;
}

// ---------------------------------------------------------------------------
// Word / PowerPoint bridges
// ---------------------------------------------------------------------------

export function toWordOmml(input, opts = {}) {
  let obj = null;
  let ast;
  if (input && typeof input === 'object' && !Array.isArray(input)
      && input.type !== 'math' && input.type !== 'row' && input.ast) {
    obj = parseEquationObject(input, { assignMissingId: true, render: false });
    ast = obj.ast;
  } else {
    ast = normalizeAst(input);
  }
  const display = opts.display != null
    ? Boolean(opts.display)
    : (obj ? obj.kind !== 'inline' : ast.style !== 'inline');
  const wrap = opts.wrap !== false;
  return {
    omml: toOmml(ast, { display, wrap }),
    display,
    latex: obj ? (obj.latex ?? toLatex(ast)) : toLatex(ast),
  };
}

/** Metadata object accepted by office/shared/equation-meta.js buildMetaXml(). */
export function equationToOfficeMeta(input, opts = {}) {
  const obj = parseEquationObject(input, { assignMissingId: false, render: false });
  const display = obj.kind !== 'inline';
  const host = opts.host === 'powerpoint' || opts.host === 'pptx' ? 'powerpoint' : 'word';
  const metadata = obj.metadata || {};
  const extra = obj.extra || {};
  const render = obj.render || null;
  const metrics = render
    ? {
        width_pt: render.width_pt,
        height_pt: render.height_pt,
        baseline_pt: render.depth_pt,
        font_size_pt: render.font_size_pt,
        dpi: render.dpi,
      }
    : null;
  return {
    id: obj.id,
    rev: obj.rev,
    schema: 'eqe.equation/1',
    host,
    display,
    ast: A.clone(obj.ast),
    latex: obj.latex ?? '',
    language: metadata.alt || metadata.description || '',
    metrics,
    ommlSha256: sha256Hex(toOmml(obj.ast, { display })),
    sha256: obj.hashes ? obj.hashes.ast : '',
    sourceFormat: 'eqe-json/1',
    origin: metadata.origin || extra.origin || obj.source || 'editor',
    updatedAt: obj.updated,
    payload: A.clone(obj),
  };
}

export function describeEquationObject(input) {
  const obj = parseEquationObject(input, { assignMissingId: false, render: false });
  const metadata = obj.metadata || {};
  return {
    id: obj.id,
    rev: obj.rev,
    kind: obj.kind,
    source: obj.source,
    title: metadata.title || '',
    description: metadata.description || '',
    latex: obj.latex ?? '',
    text: A.toPlainText(obj.ast),
    nodeCount: A.countNodes(obj.ast),
    updated: obj.updated,
    semantic_hash: obj.hashes.semantic,
    format_hash: obj.hashes.format,
    payload_hash: obj.hashes.payload,
  };
}

export default {
  PAYLOAD_FORMAT,
  SCHEMA,
  PAYLOAD_VERSION,
  PICTURE_SCHEMA,
  DEFAULT_STYLE,
  EquationObjectError,
  canonicalJson,
  sha256Hex,
  semanticProjection,
  formatProjection,
  astHash,
  semanticHash,
  formatHash,
  payloadHash,
  newEquationId,
  isValidEquationId,
  normalizeStyle,
  renderDerivations,
  normaliseRender,
  validateRenderRecord,
  renderEquationMetrics,
  renderEquationObject,
  latexOf,
  buildEquationObject,
  parseEquationObject,
  tryParseEquationObject,
  verifyEquationObject,
  updateEquationObject,
  duplicateEquationObject,
  embedEquationInSvg,
  extractEquationFromSvg,
  extractEquationFromText,
  toWordOmml,
  equationToOfficeMeta,
  describeEquationObject,
};

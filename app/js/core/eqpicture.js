/**
 * Formularly equation picture payload helpers for the browser.
 *
 * Mirrors the Python eqpic package so an equation rendered by the editor's
 * layout engine can carry exactly the same sealed JSON payload as a picture
 * produced on the server: canonical JSON (sorted keys, shared number
 * formatting), SHA-256 sealing, SVG <metadata> embedding and PNG tEXt/iTXt
 * chunk insertion.  No dependencies; works in a browser or Office add-in
 * webview with Web Crypto (crypto.subtle).
 */

export const SCHEMA_ID = 'formularly.equation.picture/1';
export const PICTURE_FORMAT = 'formularly-equation';
export const PICTURE_VERSION = 1;
export const PNG_KEYWORD = 'formularly.equation';
export const PNG_METRICS_KEYWORD = 'formularly.metrics';
export const PNG_SOFTWARE_KEYWORD = 'Software';
export const SVG_METADATA_ID = 'formularly-equation';
export const FORMULARLY_VERSION = '0.4.1.0';
export const EMU_PER_PT = 12700;
export const TWIPS_PER_PT = 20;
export const HALFPOINTS_PER_PT = 2;
export const SIXTEENTHS_PER_PT = 16;

export const PNG_SIGNATURE = new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10]);

/** Round half-up to the nearest integer, halves away from zero. */
export function roundHalfUp(value) {
  const v = Number(value);
  if (v >= 0) return Math.floor(v + 0.5);
  return -Math.floor(-v + 0.5);
}

/** Round a measurement to fixed decimals with half-up rounding. */
export function roundMetric(value, digits = 4) {
  const v = Number(value);
  const factor = 10 ** digits;
  const r = (v < 0 ? -1 : 1) * Math.floor(Math.abs(v) * factor + 0.5) / factor;
  return r === 0 ? 0 : r;
}

function canonicalNumber(value) {
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    throw new Error('canonical JSON does not allow NaN or Infinity');
  }
  if (value === 0) return '0';
  let text = value.toFixed(12);
  if (text.includes('.')) text = text.replace(/0+$/, '').replace(/\.$/, '');
  if (text === '' || text === '-0') return '0';
  return text;
}

/** Canonical JSON text: sorted object keys, no whitespace, shared numbers. */
export function canonicalJson(value) {
  if (value === null) return 'null';
  if (value === true) return 'true';
  if (value === false) return 'false';
  if (typeof value === 'number') return canonicalNumber(value);
  if (typeof value === 'string') return JSON.stringify(value);
  if (Array.isArray(value)) return '[' + value.map(canonicalJson).join(',') + ']';
  if (typeof value === 'object') {
    const keys = Object.keys(value).sort();
    const parts = [];
    for (const key of keys) {
      if (value[key] === undefined) continue;
      parts.push(JSON.stringify(key) + ':' + canonicalJson(value[key]));
    }
    return '{' + parts.join(',') + '}';
  }
  throw new Error(`value of type ${typeof value} is not JSON serialisable`);
}

export function bytesToHex(buffer) {
  const bytes = buffer instanceof Uint8Array ? buffer : new Uint8Array(buffer);
  let out = '';
  for (const b of bytes) out += b.toString(16).padStart(2, '0');
  return out;
}

const SHA256_K = new Uint32Array([
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1,
  0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3,
  0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786,
  0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
  0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147,
  0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13,
  0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b,
  0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
  0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a,
  0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208,
  0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
]);

function rotr32(x, n) { return ((x >>> n) | (x << (32 - n))) >>> 0; }

/** Pure-JavaScript SHA-256 used when crypto.subtle is not available. */
export function sha256Bytes(input) {
  const bytes = input instanceof Uint8Array ? input : new TextEncoder().encode(String(input));
  const h = new Uint32Array([
    0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
    0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
  ]);
  const bitLen = bytes.length * 8;
  const paddedLen = Math.ceil((bytes.length + 9) / 64) * 64;
  const msg = new Uint8Array(paddedLen);
  msg.set(bytes);
  msg[bytes.length] = 0x80;
  const view = new DataView(msg.buffer);
  view.setUint32(paddedLen - 8, Math.floor(bitLen / 0x100000000));
  view.setUint32(paddedLen - 4, bitLen >>> 0);
  const w = new Uint32Array(64);
  for (let off = 0; off < paddedLen; off += 64) {
    for (let i = 0; i < 16; i++) w[i] = view.getUint32(off + i * 4);
    for (let i = 16; i < 64; i++) {
      const s0 = rotr32(w[i - 15], 7) ^ rotr32(w[i - 15], 18) ^ (w[i - 15] >>> 3);
      const s1 = rotr32(w[i - 2], 17) ^ rotr32(w[i - 2], 19) ^ (w[i - 2] >>> 10);
      w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
    }
    let a = h[0], b = h[1], c = h[2], d = h[3], e = h[4], f = h[5], g = h[6], hh = h[7];
    for (let i = 0; i < 64; i++) {
      const S1 = rotr32(e, 6) ^ rotr32(e, 11) ^ rotr32(e, 25);
      const ch = (e & f) ^ (~e & g);
      const t1 = (hh + S1 + ch + SHA256_K[i] + w[i]) >>> 0;
      const S0 = rotr32(a, 2) ^ rotr32(a, 13) ^ rotr32(a, 22);
      const maj = (a & b) ^ (a & c) ^ (b & c);
      const t2 = (S0 + maj) >>> 0;
      hh = g; g = f; f = e; e = (d + t1) >>> 0;
      d = c; c = b; b = a; a = (t1 + t2) >>> 0;
    }
    h[0] = (h[0] + a) >>> 0; h[1] = (h[1] + b) >>> 0;
    h[2] = (h[2] + c) >>> 0; h[3] = (h[3] + d) >>> 0;
    h[4] = (h[4] + e) >>> 0; h[5] = (h[5] + f) >>> 0;
    h[6] = (h[6] + g) >>> 0; h[7] = (h[7] + hh) >>> 0;
  }
  const out = new Uint8Array(32);
  const outView = new DataView(out.buffer);
  for (let i = 0; i < 8; i++) outView.setUint32(i * 4, h[i]);
  return out;
}

/** SHA-256 of UTF-8 text as lowercase hex (Web Crypto with a JS fallback). */
export async function sha256Hex(text) {
  const subtle = globalThis.crypto && globalThis.crypto.subtle;
  const data = new TextEncoder().encode(String(text));
  if (subtle) {
    try {
      const digest = await subtle.digest('SHA-256', data);
      return bytesToHex(digest);
    } catch (err) {
      // Fall through to the built-in implementation.
    }
  }
  return bytesToHex(sha256Bytes(data));
}

export function computeAstHash(ast) {
  if (ast === null || ast === undefined) return Promise.resolve('');
  return sha256Hex(canonicalJson(ast));
}

function j(v) { return v === undefined ? null : v; }

/** Render metrics matching eqpic.schema.RenderMetrics (layout box in em). */
export function metricsFromBox(widthEm, heightEm, depthEm, opts = {}) {
  const {
    fontSizePt = 12.0, dpi = 600, paddingEm = 0.0, color = '#000000',
    font = 'STIXGeneral', engine = 'formularly-eqrender', engineVersion = '1',
  } = opts;
  const pad = Number(paddingEm);
  const wEm = roundMetric(Number(widthEm) + 2 * pad);
  const hEm = roundMetric(Number(heightEm) + Number(depthEm) + 2 * pad);
  const dEm = roundMetric(Number(depthEm) + pad);
  const fs = Number(fontSizePt);
  const dpiInt = Math.trunc(dpi);
  const wPt = roundMetric(wEm * fs);
  const hPt = roundMetric(hEm * fs);
  const dPt = roundMetric(dEm * fs);
  const pxW = Math.max(1, roundHalfUp(wPt / 72.0 * dpiInt));
  const pxH = Math.max(1, roundHalfUp(hPt / 72.0 * dpiInt));
  const m = {
    engine, engine_version: engineVersion, font,
    font_size_pt: roundMetric(fs), dpi: dpiInt, color,
    padding_em: roundMetric(pad),
    width_pt: wPt, height_pt: hPt, depth_pt: dPt,
    baseline_from_top_pt: roundMetric(hPt - dPt),
    baseline_record_16ths: roundHalfUp(dPt * SIXTEENTHS_PER_PT),
    position_halfpoints: -roundHalfUp(dPt * HALFPOINTS_PER_PT),
    width_em: wEm, height_em: hEm, depth_em: dEm,
    px_width: pxW, px_height: pxH,
    width_twips: roundHalfUp(wPt * TWIPS_PER_PT),
    height_twips: roundHalfUp(hPt * TWIPS_PER_PT),
    width_emu: roundHalfUp(wPt * EMU_PER_PT),
    height_emu: roundHalfUp(hPt * EMU_PER_PT),
  };
  return m;
}

/** Metrics for a layoutMath result: box width, height above baseline, depth. */
export function metricsFromLayout(layout, opts = {}) {
  return metricsFromBox(layout.w, layout.h, layout.d, opts);
}

export function metricsChunkText(render) {
  return canonicalJson({
    dpi: render.dpi,
    px_width: render.px_width,
    px_height: render.px_height,
    width_pt: render.width_pt,
    height_pt: render.height_pt,
    depth_pt: render.depth_pt,
    baseline_record_16ths: render.baseline_record_16ths,
    position_halfpoints: render.position_halfpoints,
    width_emu: render.width_emu,
    height_emu: render.height_emu,
    width_twips: render.width_twips,
    height_twips: render.height_twips,
  });
}

/** Build and seal a picture payload (same fields and digest as Python). */
export async function buildPayload(fields = {}) {
  const {
    id, rev = 1, kind = 'display', ast = null, latex = null,
    style = {}, numbering = null, source = 'editor', created = '', updated = '',
    semantic_hash = '', format_hash = '', anchor = {}, assets = {}, extra = {},
    metadata = {}, render,
  } = fields;
  if (!id) throw new Error('buildPayload needs an equation id');
  if (!render) throw new Error('buildPayload needs render metrics');
  const payload = {
    schema: SCHEMA_ID,
    version: PICTURE_VERSION,
    format: PICTURE_FORMAT,
    id: String(id),
    rev: Math.trunc(rev),
    kind,
    source,
    created,
    updated,
    latex: j(latex),
    ast: j(ast),
    ast_sha256: await computeAstHash(ast),
    style: j(style) || {},
    numbering: j(numbering),
    semantic_hash,
    format_hash,
    anchor: j(anchor) || {},
    assets: j(assets) || {},
    extra: j(extra) || {},
    metadata: j(metadata) || {},
    render,
  };
  payload.sha256 = await sha256Hex(canonicalJson(payload));
  return payload;
}

/** Recompute both digests of an existing payload and validate its shape. */
export async function sealPayload(payload) {
  const body = { ...payload };
  delete body.sha256;
  body.ast_sha256 = await computeAstHash(body.ast ?? null);
  body.sha256 = await sha256Hex(canonicalJson(body));
  return body;
}

export async function validatePayload(payload) {
  if (!payload || typeof payload !== 'object') throw new Error('payload must be an object');
  if (payload.schema !== SCHEMA_ID) throw new Error(`unsupported payload schema: ${payload.schema}`);
  if (payload.version !== PICTURE_VERSION) throw new Error(`unsupported payload version: ${payload.version}`);
  if (payload.format !== PICTURE_FORMAT) throw new Error(`unsupported payload format: ${payload.format}`);
  if (!payload.id || !/^[A-Za-z0-9_.:-]{1,64}$/.test(payload.id)) throw new Error('invalid equation id');
  if (!Number.isInteger(payload.rev) || payload.rev < 1) throw new Error('rev must be a positive integer');
  if (payload.kind !== 'inline' && payload.kind !== 'display') throw new Error("kind must be 'inline' or 'display'");
  const expectedAst = await computeAstHash(payload.ast ?? null);
  if (payload.ast_sha256 !== expectedAst) throw new Error('ast_sha256 does not match the stored AST');
  const body = { ...payload };
  delete body.sha256;
  const actual = await sha256Hex(canonicalJson(body));
  if (payload.sha256 !== actual) throw new Error('payload sha256 does not match its contents');
  return true;
}

// ---------------------------------------------------------------------------
// SVG metadata
// ---------------------------------------------------------------------------
function escapeXmlText(text) {
  return String(text).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

function escapeXmlAttr(text) {
  return escapeXmlText(text).replace(/"/g, '&quot;').replace(/'/g, '&apos;');
}

function unescapeXml(text) {
  return String(text)
    .replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"')
    .replace(/&apos;/g, "'")
    .replace(/&amp;/g, '&');
}

function setRootAttr(svg, name, value) {
  const openRe = /<svg\b[^>]*>/i;
  const match = openRe.exec(svg);
  if (!match) return svg;
  let tag = match[0];
  const attrRe = new RegExp(`\\b${name}="[^"]*"`);
  const attr = `${name}="${escapeXmlAttr(value)}"`;
  if (attrRe.test(tag)) {
    tag = tag.replace(attrRe, attr);
  } else {
    tag = tag.replace(/\s*\/?>$/, (end) => ` ${attr}${end.trim() === '/>' ? '/>' : '>'}`);
  }
  return svg.slice(0, match.index) + tag + svg.slice(match.index + match[0].length);
}

const SVG_META_RE = /<metadata\b[^>]*\bid=["']formularly-equation["'][^>]*>[\s\S]*?<\/metadata>/;

/** Insert or replace the Formularly payload metadata in an SVG string. */
export function embedSvgPayload(svg, payload) {
  const json = canonicalJson(payload);
  const meta = `<metadata id="${SVG_METADATA_ID}">${escapeXmlText(json)}</metadata>`;
  let out = String(svg);
  if (SVG_META_RE.test(out)) {
    out = out.replace(SVG_META_RE, meta);
  } else if (/<\/desc>/i.test(out)) {
    out = out.replace(/<\/desc>/i, (m) => m + meta);
  } else if (/<\/title>/i.test(out)) {
    out = out.replace(/<\/title>/i, (m) => m + meta);
  } else {
    out = out.replace(/(<svg\b[^>]*>)/i, (m) => m + meta);
  }
  out = setRootAttr(out, 'data-formularly-id', payload.id);
  out = setRootAttr(out, 'data-formularly-rev', String(payload.rev));
  out = setRootAttr(out, 'data-formularly-kind', payload.kind);
  return out;
}

/** Read the Formularly payload from an SVG string; throws when absent. */
export function readSvgPayload(svg) {
  const match = SVG_META_RE.exec(String(svg));
  if (!match) throw new Error('SVG carries no Formularly equation payload');
  const inner = /<metadata\b[^>]*>([\s\S]*?)<\/metadata>/i.exec(match[0]);
  const payload = JSON.parse(unescapeXml(inner ? inner[1] : ''));
  if (!payload || payload.schema !== SCHEMA_ID) {
    throw new Error('SVG metadata is not a Formularly equation payload');
  }
  return payload;
}

// ---------------------------------------------------------------------------
// PNG text chunks
// ---------------------------------------------------------------------------
const CRC_TABLE = (() => {
  const table = new Uint32Array(256);
  for (let n = 0; n < 256; n++) {
    let c = n;
    for (let k = 0; k < 8; k++) c = (c & 1) ? (0xEDB88320 ^ (c >>> 1)) : (c >>> 1);
    table[n] = c >>> 0;
  }
  return table;
})();

export function crc32(bytes) {
  let c = 0xFFFFFFFF;
  for (let i = 0; i < bytes.length; i++) c = CRC_TABLE[(c ^ bytes[i]) & 0xFF] ^ (c >>> 8);
  return (c ^ 0xFFFFFFFF) >>> 0;
}

function latin1Bytes(text) {
  const s = String(text);
  const out = new Uint8Array(s.length);
  for (let i = 0; i < s.length; i++) {
    const code = s.charCodeAt(i);
    if (code > 255) throw new Error('PNG text value must be Latin-1');
    out[i] = code;
  }
  return out;
}

function utf8Bytes(text) { return new TextEncoder().encode(String(text)); }

function concatBytes(parts) {
  let length = 0;
  for (const p of parts) length += p.length;
  const out = new Uint8Array(length);
  let offset = 0;
  for (const p of parts) { out.set(p, offset); offset += p.length; }
  return out;
}

function u32(value) {
  return new Uint8Array([(value >>> 24) & 255, (value >>> 16) & 255, (value >>> 8) & 255, value & 255]);
}

function readU32(bytes, pos) {
  return ((bytes[pos] << 24) | (bytes[pos + 1] << 16) | (bytes[pos + 2] << 8) | bytes[pos + 3]) >>> 0;
}

function makeChunk(type, data) {
  const typeBytes = latin1Bytes(type);
  const crc = crc32(concatBytes([typeBytes, data]));
  return concatBytes([u32(data.length), typeBytes, data, u32(crc)]);
}

function checkKeyword(keyword) {
  const text = String(keyword);
  const raw = latin1Bytes(text);
  if (raw.length < 1 || raw.length > 79) throw new Error('PNG text keyword must be 1..79 bytes');
  if (text.startsWith(' ') || text.endsWith(' ') || text.includes('  ')) {
    throw new Error('PNG text keyword has invalid spacing');
  }
  for (const b of raw) if (b < 32 || b > 126) throw new Error('PNG text keyword must be printable Latin-1');
  return raw;
}

export function textChunkBytes(keyword, text) {
  const key = checkKeyword(keyword);
  return makeChunk('tEXt', concatBytes([key, new Uint8Array([0]), latin1Bytes(text)]));
}

export function itxtChunkBytes(keyword, text) {
  const key = checkKeyword(keyword);
  return makeChunk('iTXt', concatBytes([
    key, new Uint8Array([0, 0, 0, 0, 0]), utf8Bytes(text),
  ]));
}

function asUint8(bytes) {
  if (bytes instanceof Uint8Array) return bytes;
  if (bytes instanceof ArrayBuffer) return new Uint8Array(bytes);
  if (ArrayBuffer.isView(bytes)) return new Uint8Array(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  throw new Error('PNG input must be bytes');
}

export function isPng(bytes) {
  const data = asUint8(bytes);
  if (data.length < 8) return false;
  for (let i = 0; i < 8; i++) if (data[i] !== PNG_SIGNATURE[i]) return false;
  return true;
}

/** Parse PNG chunks, verifying CRCs and stopping at IEND. */
export function parsePngChunks(bytes) {
  const data = asUint8(bytes);
  if (!isPng(data)) throw new Error('missing PNG signature');
  const chunks = [];
  let pos = 8;
  const view = new DataView(data.buffer, data.byteOffset, data.byteLength);
  while (pos + 12 <= data.length) {
    const length = view.getUint32(pos);
    const type = String.fromCharCode(data[pos + 4], data[pos + 5], data[pos + 6], data[pos + 7]);
    const body = data.slice(pos + 8, pos + 8 + length);
    const stored = view.getUint32(pos + 8 + length);
    const actual = crc32(concatBytes([latin1Bytes(type), body]));
    if (stored !== actual) throw new Error(`CRC mismatch in ${type} chunk`);
    chunks.push({ type, data: body });
    pos += 12 + length;
    if (type === 'IEND') break;
  }
  if (!chunks.length || chunks[0].type !== 'IHDR') throw new Error('PNG must start with IHDR');
  return chunks;
}

export function pngSize(bytes) {
  const chunks = parsePngChunks(bytes);
  const ihdr = chunks[0].data;
  const view = new DataView(ihdr.buffer, ihdr.byteOffset, ihdr.byteLength);
  return { width: view.getUint32(0), height: view.getUint32(4) };
}

function decodeTextChunk(type, body) {
  const sep = body.indexOf(0);
  if (sep < 0) throw new Error(`${type} chunk has no keyword separator`);
  const keyword = String.fromCharCode(...body.slice(0, sep));
  const rest = body.slice(sep + 1);
  if (type === 'tEXt') {
    let text = '';
    for (const b of rest) text += String.fromCharCode(b);
    return [keyword, text];
  }
  if (rest.length < 2) throw new Error('truncated iTXt chunk');
  const flag = rest[0];
  const method = rest[1];
  if (method !== 0) throw new Error('unsupported iTXt compression method');
  let p = 2;
  const sep1 = rest.indexOf(0, p);
  const sep2 = rest.indexOf(0, sep1 + 1);
  if (sep1 < 0 || sep2 < 0) throw new Error('truncated iTXt header');
  const textBytes = rest.slice(sep2 + 1);
  if (flag === 1) throw new Error('compressed iTXt chunks are not decoded synchronously');
  return [keyword, new TextDecoder('utf-8').decode(textBytes)];
}

export function readPngTextChunks(bytes) {
  const chunks = parsePngChunks(bytes);
  const text = {};
  const itxt = {};
  for (const chunk of chunks) {
    if (chunk.type === 'tEXt') {
      const [k, v] = decodeTextChunk('tEXt', chunk.data);
      if (!(k in text)) text[k] = v;
    } else if (chunk.type === 'iTXt') {
      const [k, v] = decodeTextChunk('iTXt', chunk.data);
      if (!(k in itxt)) itxt[k] = v;
    }
  }
  return { text, itxt };
}

function textEntries(value) {
  if (!value) return [];
  if (Array.isArray(value)) return value.map(([k, v]) => [String(k), String(v)]);
  return Object.keys(value).sort().map((k) => [k, String(value[k])]);
}

/**
 * Return a copy of the PNG with the given tEXt/iTXt chunks inserted after
 * IHDR; existing chunks with the same keywords are replaced.
 */
export function addPngTextChunks(bytes, { text = {}, itxt = {} } = {}) {
  const chunks = parsePngChunks(bytes);
  const newText = textEntries(text);
  const newItxt = textEntries(itxt);
  const textKeys = new Set(newText.map(([k]) => k));
  const itxtKeys = new Set(newItxt.map(([k]) => k));
  const kept = [];
  for (const chunk of chunks) {
    if (chunk.type === 'tEXt') {
      const sep = chunk.data.indexOf(0);
      const key = sep >= 0 ? String.fromCharCode(...chunk.data.slice(0, sep)) : '';
      if (textKeys.has(key)) continue;
    } else if (chunk.type === 'iTXt') {
      const sep = chunk.data.indexOf(0);
      const key = sep >= 0 ? String.fromCharCode(...chunk.data.slice(0, sep)) : '';
      if (itxtKeys.has(key)) continue;
    }
    kept.push(chunk);
  }
  const inserted = [];
  for (const [k, v] of newText) inserted.push(textChunkBytes(k, v));
  for (const [k, v] of newItxt) inserted.push(itxtChunkBytes(k, v));
  const parts = [PNG_SIGNATURE];
  let insertedAfterIhdr = false;
  for (const chunk of kept) {
    parts.push(makeChunk(chunk.type, chunk.data));
    if (chunk.type === 'IHDR' && !insertedAfterIhdr) {
      for (const raw of inserted) parts.push(raw);
      insertedAfterIhdr = true;
    }
  }
  return concatBytes(parts);
}

/** Attach the sealed payload and metrics chunks to PNG bytes. */
export function embedPayloadInPng(pngBytes, payload) {
  return addPngTextChunks(pngBytes, {
    text: [
      [PNG_SOFTWARE_KEYWORD, `Formularly ${FORMULARLY_VERSION}`],
      [PNG_METRICS_KEYWORD, metricsChunkText(payload.render)],
    ],
    itxt: [[PNG_KEYWORD, canonicalJson(payload)]],
  });
}

/** Extract the payload object from PNG bytes (null when not present). */
export function readPngPayload(pngBytes) {
  const { itxt, text } = readPngTextChunks(pngBytes);
  const raw = itxt[PNG_KEYWORD] ?? text[PNG_KEYWORD];
  if (!raw) return null;
  const payload = JSON.parse(raw);
  if (!payload || payload.schema !== SCHEMA_ID) throw new Error('PNG payload has an unexpected schema');
  return payload;
}

export default {
  SCHEMA_ID, PICTURE_FORMAT, PICTURE_VERSION, PNG_KEYWORD, PNG_METRICS_KEYWORD,
  SVG_METADATA_ID, roundHalfUp, roundMetric, canonicalJson, sha256Hex,
  computeAstHash, metricsFromBox, metricsFromLayout, metricsChunkText,
  buildPayload, sealPayload, validatePayload, embedSvgPayload, readSvgPayload,
  parsePngChunks, pngSize, readPngTextChunks, addPngTextChunks,
  embedPayloadInPng, readPngPayload, textChunkBytes, itxtChunkBytes, crc32,
};

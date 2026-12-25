/**
 * Formularly — clipboard and drag/drop interchange for equation objects.
 *
 * One equation payload becomes a set of clipboard flavours (custom JSON, HTML
 * with CF_HTML header on Windows, RTF, SVG, PNG, plain text) and any of them
 * can be read back into the same lossless object.  The module is dependency
 * free and works in browsers, webviews and script engines: UTF-8, base64 and
 * SHA-256 are implemented here so no platform global is required.
 */

export const FORMAT = 'formularly-equation';
export const VERSION = 1;
export const MIME = {
  JSON: 'application/x-formularly-equation+json',
  EDITOR_JSON: 'application/x-equation-editor+json',
  HTML: 'text/html',
  RTF: 'text/rtf',
  PNG: 'image/png',
  SVG: 'image/svg+xml',
  PLAIN: 'text/plain',
  LATEX: 'application/x-latex',
  DRAG: 'application/x-formularly-drag+json',
  MATHML: 'application/mathml+xml',
  OMML: 'application/x-omml',
};
export const DRAG_FORMAT = 'formularly-drag';
export const PRIORITY = [
  MIME.JSON, MIME.DRAG, MIME.HTML, MIME.RTF, MIME.SVG, MIME.PNG,
  MIME.EDITOR_JSON, MIME.OMML, MIME.MATHML, MIME.LATEX, MIME.PLAIN,
];
export const PAYLOAD_ATTR = 'data-formularly-equation';
export const PAYLOAD_ATTR_ALT = 'data-formularly-payload';
export const META_NAME = 'formularly-equation';
export const COMMENT_PREFIX = 'formularly-equation:';
export const START_MARKER = '<!--StartFragment-->';
export const END_MARKER = '<!--EndFragment-->';
export const PNG_KEYWORD = 'Formularly';
export const PNG_SIGNATURE = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a];
export const SVG_METADATA_ID = 'formularly-equation';
export const RTF_DESTINATION = 'formularly';

const ID_ALPHABET = '0123456789ABCDEFGHJKMNPQRSTVWXYZ';
const HEX64 = /^[0-9a-f]{64}$/;
const KINDS = ['inline', 'display'];

// ---------------------------------------------------------------------------
// Bytes, UTF-8 and base64 (no platform globals)
// ---------------------------------------------------------------------------

export function utf8Encode(text) {
  const str = String(text);
  const out = [];
  for (let i = 0; i < str.length; i++) {
    let code = str.charCodeAt(i);
    if (code >= 0xd800 && code <= 0xdbff && i + 1 < str.length) {
      const next = str.charCodeAt(i + 1);
      if (next >= 0xdc00 && next <= 0xdfff) {
        code = 0x10000 + ((code - 0xd800) << 10) + (next - 0xdc00);
        i++;
      }
    }
    if (code < 0x80) {
      out.push(code);
    } else if (code < 0x800) {
      out.push(0xc0 | (code >> 6), 0x80 | (code & 0x3f));
    } else if (code < 0x10000) {
      out.push(0xe0 | (code >> 12), 0x80 | ((code >> 6) & 0x3f), 0x80 | (code & 0x3f));
    } else {
      out.push(0xf0 | (code >> 18), 0x80 | ((code >> 12) & 0x3f),
        0x80 | ((code >> 6) & 0x3f), 0x80 | (code & 0x3f));
    }
  }
  return new Uint8Array(out);
}

export function utf8Decode(bytes) {
  const data = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  let out = '';
  let i = 0;
  while (i < data.length) {
    const b = data[i++];
    let code;
    if (b < 0x80) {
      code = b;
    } else if ((b & 0xe0) === 0xc0 && i < data.length) {
      code = ((b & 0x1f) << 6) | (data[i++] & 0x3f);
    } else if ((b & 0xf0) === 0xe0 && i + 1 < data.length) {
      code = ((b & 0x0f) << 12) | ((data[i++] & 0x3f) << 6) | (data[i++] & 0x3f);
    } else if ((b & 0xf8) === 0xf0 && i + 2 < data.length) {
      code = ((b & 0x07) << 18) | ((data[i++] & 0x3f) << 12)
        | ((data[i++] & 0x3f) << 6) | (data[i++] & 0x3f);
    } else {
      code = 0xfffd;
    }
    if (code > 0xffff) {
      code -= 0x10000;
      out += String.fromCharCode(0xd800 + (code >> 10), 0xdc00 + (code & 0x3ff));
    } else {
      out += String.fromCharCode(code);
    }
  }
  return out;
}

const B64_ALPHABET = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/';

export function base64Encode(bytes) {
  const data = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  let out = '';
  for (let i = 0; i < data.length; i += 3) {
    const b0 = data[i];
    const b1 = i + 1 < data.length ? data[i + 1] : 0;
    const b2 = i + 2 < data.length ? data[i + 2] : 0;
    out += B64_ALPHABET[b0 >> 2];
    out += B64_ALPHABET[((b0 & 3) << 4) | (b1 >> 4)];
    out += i + 1 < data.length ? B64_ALPHABET[((b1 & 15) << 2) | (b2 >> 6)] : '=';
    out += i + 2 < data.length ? B64_ALPHABET[b2 & 63] : '=';
  }
  return out;
}

export function base64Decode(text) {
  const clean = String(text).replace(/\s+/g, '');
  if (!clean) return new Uint8Array(0);
  if (!/^[A-Za-z0-9+/_-]*={0,2}$/.test(clean)) throw new Error('invalid base64 payload');
  const normal = clean.replace(/-/g, '+').replace(/_/g, '/');
  const out = [];
  let buffer = 0;
  let bits = 0;
  for (let i = 0; i < normal.length; i++) {
    const ch = normal[i];
    if (ch === '=') break;
    const value = B64_ALPHABET.indexOf(ch);
    if (value < 0) throw new Error('invalid base64 payload');
    buffer = (buffer << 6) | value;
    bits += 6;
    if (bits >= 8) {
      bits -= 8;
      out.push((buffer >> bits) & 0xff);
    }
  }
  return new Uint8Array(out);
}

export function base64UrlEncode(bytes) {
  return base64Encode(bytes).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

export function base64UrlDecode(text) {
  return base64Decode(String(text));
}

function bytesEqual(a, b) {
  if (a.length !== b.length) return false;
  for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return false;
  return true;
}

function concatBytes(chunks) {
  let total = 0;
  for (const chunk of chunks) total += chunk.length;
  const out = new Uint8Array(total);
  let pos = 0;
  for (const chunk of chunks) {
    out.set(chunk, pos);
    pos += chunk.length;
  }
  return out;
}

// ---------------------------------------------------------------------------
// SHA-256
// ---------------------------------------------------------------------------

const SHA_K = [
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
  0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
  0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
  0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
  0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
  0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
  0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
  0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
];

function rotr(x, n) {
  return (x >>> n) | (x << (32 - n));
}

export function sha256Hex(input) {
  const bytes = input instanceof Uint8Array ? input : utf8Encode(String(input));
  const H = [0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
    0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19];
  const length = bytes.length;
  const padded = new Uint8Array(((length + 9 + 63) >> 6) << 6);
  padded.set(bytes);
  padded[length] = 0x80;
  const bitLen = length * 8;
  const hi = Math.floor(bitLen / 0x100000000) >>> 0;
  const lo = (bitLen >>> 0);
  const view = new DataView(padded.buffer);
  view.setUint32(padded.length - 8, hi);
  view.setUint32(padded.length - 4, lo);
  const w = new Uint32Array(64);
  for (let offset = 0; offset < padded.length; offset += 64) {
    for (let i = 0; i < 16; i++) w[i] = view.getUint32(offset + i * 4);
    for (let i = 16; i < 64; i++) {
      const s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >>> 3);
      const s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >>> 10);
      w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
    }
    let a = H[0], b = H[1], c = H[2], d = H[3];
    let e = H[4], f = H[5], g = H[6], h = H[7];
    for (let i = 0; i < 64; i++) {
      const S1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
      const ch = (e & f) ^ (~e & g);
      const t1 = (h + S1 + ch + SHA_K[i] + w[i]) >>> 0;
      const S0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
      const maj = (a & b) ^ (a & c) ^ (b & c);
      const t2 = (S0 + maj) >>> 0;
      h = g; g = f; f = e; e = (d + t1) >>> 0;
      d = c; c = b; b = a; a = (t1 + t2) >>> 0;
    }
    H[0] = (H[0] + a) >>> 0; H[1] = (H[1] + b) >>> 0;
    H[2] = (H[2] + c) >>> 0; H[3] = (H[3] + d) >>> 0;
    H[4] = (H[4] + e) >>> 0; H[5] = (H[5] + f) >>> 0;
    H[6] = (H[6] + g) >>> 0; H[7] = (H[7] + h) >>> 0;
  }
  return H.map(x => ('00000000' + x.toString(16)).slice(-8)).join('');
}

// ---------------------------------------------------------------------------
// Canonical JSON
// ---------------------------------------------------------------------------

function compareKeys(a, b) {
  const ac = Array.from(a);
  const bc = Array.from(b);
  const n = Math.min(ac.length, bc.length);
  for (let i = 0; i < n; i++) {
    const x = ac[i].codePointAt(0);
    const y = bc[i].codePointAt(0);
    if (x !== y) return x < y ? -1 : 1;
  }
  return ac.length - bc.length;
}

function formatNumber(n) {
  if (!Number.isFinite(n)) throw new Error('non-finite number in equation payload');
  if (Object.is(n, -0)) return '0';
  if (Number.isInteger(n)) return String(n);
  const abs = Math.abs(n);
  if (abs < 1e-4 || abs >= 1e16) {
    const parts = n.toExponential().split('e');
    let mant = parts[0];
    let exp = parts[1];
    const sign = exp[0] === '-' ? '-' : '+';
    let digits = exp.replace(/^[+-]/, '');
    if (digits.length < 2) digits = '0' + digits;
    if (mant.includes('.')) mant = mant.replace(/0+$/, '').replace(/\.$/, '');
    return mant + 'e' + sign + digits;
  }
  return String(n);
}

export function canonicalJson(value) {
  if (value === null) return 'null';
  if (typeof value === 'boolean') return value ? 'true' : 'false';
  if (typeof value === 'number') return formatNumber(value);
  if (typeof value === 'string') return JSON.stringify(value);
  if (Array.isArray(value)) return '[' + value.map(canonicalJson).join(',') + ']';
  if (typeof value === 'object') {
    if (value instanceof Uint8Array) throw new Error('bytes are not JSON');
    const keys = Object.keys(value).filter(k => value[k] !== undefined).sort(compareKeys);
    return '{' + keys.map(k => JSON.stringify(k) + ':' + canonicalJson(value[k])).join(',') + '}';
  }
  throw new Error('value is not JSON serialisable');
}

export function canonicalJsonBytes(value) {
  return utf8Encode(canonicalJson(value));
}

export function contentHash(ast, kind) {
  const normalisedKind = KINDS.includes(kind) ? kind : 'display';
  const body = canonicalJsonBytes({ ast: ast, kind: normalisedKind });
  return sha256Hex(body);
}

// ---------------------------------------------------------------------------
// Payload object
// ---------------------------------------------------------------------------

const KNOWN_KEYS = [
  'format', 'version', 'id', 'rev', 'kind', 'ast', 'latex', 'sha256',
  'size', 'source', 'created', 'updated', 'style', 'numbering', 'metadata',
];

export function newEquationId() {
  let random = null;
  const cryptoObj = (typeof crypto !== 'undefined' && crypto && crypto.getRandomValues) ? crypto : null;
  if (cryptoObj) {
    random = new Uint8Array(12);
    cryptoObj.getRandomValues(random);
  } else {
    random = new Uint8Array(12);
    for (let i = 0; i < 12; i++) random[i] = Math.floor(Math.random() * 256);
  }
  let out = 'eq_';
  for (let i = 0; i < 12; i++) out += ID_ALPHABET[random[i] % ID_ALPHABET.length];
  return out;
}

export function utcNow() {
  return new Date().toISOString().replace(/\.\d{3}Z$/, 'Z');
}

export function isValidId(value) {
  return typeof value === 'string' && /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}$/.test(value);
}

const SIZE_ALIASES = {
  width: 'width', w: 'width', height: 'height', h: 'height',
  baseline: 'baseline', depth: 'baseline', drop: 'baseline', unit: 'unit', units: 'unit',
};

export function normaliseSize(size) {
  if (size === null || size === undefined) return null;
  if (typeof size !== 'object' || Array.isArray(size)) return null;
  const values = {};
  for (const key of Object.keys(size)) {
    const target = SIZE_ALIASES[String(key).toLowerCase()];
    if (target) values[target] = size[key];
  }
  const out = {};
  for (const field of ['width', 'height']) {
    const raw = values[field];
    if (typeof raw !== 'number' || !Number.isFinite(raw) || raw < 0) return null;
    out[field] = raw;
  }
  let baseline = values.baseline === undefined ? 0 : values.baseline;
  if (typeof baseline !== 'number' || !Number.isFinite(baseline) || baseline < 0) baseline = 0;
  out.baseline = baseline;
  out.unit = 'pt';
  return out;
}

export function kindFromAst(ast) {
  return (ast && KINDS.includes(ast.style)) ? ast.style : 'display';
}

export function astPlainText(ast) {
  const parts = [];
  const walk = node => {
    if (Array.isArray(node)) { node.forEach(walk); return; }
    if (node === null || node === undefined) return;
    if (typeof node !== 'object') { parts.push(String(node)); return; }
    if (node.type === 'char') { parts.push(String(node.value === undefined ? '' : node.value)); return; }
    if (node.type === 'text') { parts.push(String(node.text === undefined ? '' : node.text)); return; }
    if (node.type === 'space') { parts.push(' '); return; }
    for (const key of ['children', 'slots', 'rows', 'cells']) {
      if (key in node) { walk(node[key]); return; }
    }
    if ('value' in node) parts.push(String(node.value));
  };
  walk(ast);
  const text = parts.join('').split(/\s+/).filter(Boolean).join(' ');
  return text || 'Equation';
}

export function createPayload(options) {
  const opts = options || {};
  const ast = opts.ast;
  if (!ast || typeof ast !== 'object' || Array.isArray(ast)) throw new Error('an equation payload needs an AST object');
  const kind = KINDS.includes(opts.kind) ? opts.kind : kindFromAst(ast);
  const now = utcNow();
  const payload = {
    format: FORMAT,
    version: VERSION,
    id: opts.id || newEquationId(),
    rev: Number.isInteger(opts.rev) && opts.rev >= 1 ? opts.rev : 1,
    kind: kind,
    ast: JSON.parse(JSON.stringify(ast)),
    sha256: contentHash(ast, kind),
  };
  if (typeof opts.latex === 'string') payload.latex = opts.latex;
  const size = normaliseSize(opts.size);
  if (size) payload.size = size;
  payload.source = typeof opts.source === 'string' && opts.source ? opts.source : 'editor';
  payload.created = typeof opts.created === 'string' && opts.created ? opts.created : now;
  payload.updated = typeof opts.updated === 'string' && opts.updated ? opts.updated : payload.created;
  if (opts.style && typeof opts.style === 'object') payload.style = JSON.parse(JSON.stringify(opts.style));
  if (opts.numbering && typeof opts.numbering === 'object') payload.numbering = JSON.parse(JSON.stringify(opts.numbering));
  if (opts.metadata && typeof opts.metadata === 'object') payload.metadata = JSON.parse(JSON.stringify(opts.metadata));
  if (opts.extra && typeof opts.extra === 'object') {
    for (const key of Object.keys(opts.extra)) {
      if (!KNOWN_KEYS.includes(key)) payload[key] = JSON.parse(JSON.stringify(opts.extra[key]));
    }
  }
  return payload;
}

export function toDict(payload) {
  const p = payload || {};
  const out = {
    format: FORMAT,
    version: VERSION,
    id: p.id,
    rev: p.rev,
    kind: p.kind,
    ast: p.ast,
    sha256: p.sha256,
  };
  if (typeof p.latex === 'string') out.latex = p.latex;
  if (p.size) out.size = normaliseSize(p.size) || p.size;
  if (p.source) out.source = p.source;
  if (p.created) out.created = p.created;
  if (p.updated) out.updated = p.updated;
  if (p.style && typeof p.style === 'object' && Object.keys(p.style).length) out.style = p.style;
  if (p.numbering) out.numbering = p.numbering;
  if (p.metadata && typeof p.metadata === 'object' && Object.keys(p.metadata).length) out.metadata = p.metadata;
  for (const key of Object.keys(p)) {
    if (!KNOWN_KEYS.includes(key) && p[key] !== undefined) out[key] = p[key];
  }
  return out;
}

export function serialisePayload(payload) {
  return utf8Encode(canonicalJson(toDict(payload)));
}

export function normalisePayload(data) {
  if (!data || typeof data !== 'object' || Array.isArray(data)) {
    throw new Error('equation payload must be a JSON object');
  }
  if (data.format === 'equation-editor') {
    if (!data.ast || typeof data.ast !== 'object') throw new Error('equation document has no ast object');
    const metadata = {};
    if (typeof data.title === 'string' && data.title) metadata.title = data.title;
    if (typeof data.description === 'string' && data.description) metadata.description = data.description;
    if (typeof data.savedAt === 'string' && data.savedAt) metadata.savedAt = data.savedAt;
    const extra = {};
    if ('preferences' in data) extra.preferences = data.preferences;
    const known = ['format', 'version', 'title', 'latex', 'ast', 'description', 'preferences', 'savedAt'];
    for (const key of Object.keys(data)) if (!known.includes(key)) extra[key] = data[key];
    return normalisePayload({
      format: FORMAT, version: VERSION, id: newEquationId(), rev: 1,
      kind: kindFromAst(data.ast), ast: data.ast,
      latex: typeof data.latex === 'string' ? data.latex : undefined,
      metadata: metadata, source: 'eqe', extra: extra,
    });
  }
  if (!('ast' in data) && data.type === 'math') {
    return normalisePayload({ format: FORMAT, version: VERSION, ast: data });
  }
  if (!('ast' in data)) throw new Error('JSON object is not an equation payload (no ast field)');
  if (data.format !== undefined && data.format !== FORMAT) {
    throw new Error('unsupported equation payload format ' + JSON.stringify(data.format));
  }
  const ast = data.ast;
  if (!ast || typeof ast !== 'object' || Array.isArray(ast)) throw new Error('equation payload ast must be an object');
  const kind = KINDS.includes(data.kind) ? data.kind : kindFromAst(ast);
  const id = isValidId(data.id) ? data.id : newEquationId();
  const rev = (Number.isInteger(data.rev) && data.rev >= 1) ? data.rev : 1;
  const isPicture = typeof data.schema === 'string'
    && data.schema.indexOf('formularly.equation.picture') === 0;
  const out = {
    format: FORMAT, version: VERSION, id: id, rev: rev, kind: kind,
    ast: JSON.parse(JSON.stringify(ast)), sha256: contentHash(ast, kind),
  };
  if (isPicture && typeof data.sha256 === 'string') {
    const seal = data.sha256.toLowerCase();
    if (seal !== out.sha256 && HEX64.test(seal)) out.pictureSeal = seal;
  }
  if (typeof data.latex === 'string') out.latex = data.latex;
  let sizeInput = data.size;
  if ((sizeInput === undefined || sizeInput === null) && data.render
      && typeof data.render === 'object'
      && 'width_pt' in data.render && 'height_pt' in data.render) {
    sizeInput = {
      width: data.render.width_pt, height: data.render.height_pt,
      baseline: data.render.depth_pt === undefined ? 0 : data.render.depth_pt,
    };
  }
  if (sizeInput !== undefined && sizeInput !== null) {
    const size = normaliseSize(sizeInput);
    if (size) out.size = size;
  }
  out.source = (typeof data.source === 'string' && data.source) ? data.source : 'editor';
  out.created = (typeof data.created === 'string' && data.created) ? data.created : utcNow();
  out.updated = (typeof data.updated === 'string' && data.updated) ? data.updated : out.created;
  if (data.style && typeof data.style === 'object' && !Array.isArray(data.style) && Object.keys(data.style).length) {
    out.style = JSON.parse(JSON.stringify(data.style));
  }
  if (data.numbering && typeof data.numbering === 'object' && !Array.isArray(data.numbering)) {
    out.numbering = JSON.parse(JSON.stringify(data.numbering));
  }
  if (data.metadata && typeof data.metadata === 'object' && !Array.isArray(data.metadata) && Object.keys(data.metadata).length) {
    out.metadata = JSON.parse(JSON.stringify(data.metadata));
  }
  for (const key of Object.keys(data)) {
    if (!KNOWN_KEYS.includes(key)) out[key] = JSON.parse(JSON.stringify(data[key]));
  }
  return out;
}

export function parsePayload(input) {
  if (input instanceof Uint8Array) {
    let bytes = input;
    if (bytes.length >= 3 && bytes[0] === 0xef && bytes[1] === 0xbb && bytes[2] === 0xbf) {
      bytes = bytes.subarray(3);
    }
    return normalisePayload(JSON.parse(utf8Decode(bytes)));
  }
  if (typeof input === 'string') {
    const text = input.replace(/^\ufeff/, '').trim();
    if (!text) throw new Error('empty equation payload');
    return normalisePayload(JSON.parse(text));
  }
  return normalisePayload(input);
}

export function withAst(payload, ast, options) {
  const opts = options || {};
  const next = parsePayload(toDict(payload));
  next.ast = JSON.parse(JSON.stringify(ast));
  if (Object.prototype.hasOwnProperty.call(opts, 'latex')) next.latex = opts.latex;
  if (Object.prototype.hasOwnProperty.call(opts, 'size')) next.size = normaliseSize(opts.size);
  if (opts.bump !== false) {
    next.rev = next.rev + 1;
    next.updated = utcNow();
  }
  next.sha256 = contentHash(next.ast, next.kind);
  return normalisePayload(next);
}

export function duplicatePayload(payload, options) {
  const opts = options || {};
  const next = parsePayload(toDict(payload));
  const sourceId = payload.id;
  const sourceRev = payload.rev;
  next.id = opts.newId || newEquationId();
  next.rev = 1;
  const now = utcNow();
  next.created = now;
  next.updated = now;
  next.lineage = { sourceId: sourceId, sourceRev: sourceRev, duplicatedAt: now };
  if (opts.documentId) next.lineage.documentId = opts.documentId;
  return normalisePayload(next);
}

// ---------------------------------------------------------------------------
// PNG chunk metadata
// ---------------------------------------------------------------------------

let CRC_TABLE = null;

function crc32(bytes) {
  if (!CRC_TABLE) {
    CRC_TABLE = new Uint32Array(256);
    for (let n = 0; n < 256; n++) {
      let c = n;
      for (let k = 0; k < 8; k++) c = (c & 1) ? (0xedb88320 ^ (c >>> 1)) : (c >>> 1);
      CRC_TABLE[n] = c >>> 0;
    }
  }
  let crc = 0xffffffff;
  for (let i = 0; i < bytes.length; i++) crc = CRC_TABLE[(crc ^ bytes[i]) & 0xff] ^ (crc >>> 8);
  return (crc ^ 0xffffffff) >>> 0;
}

function u32be(value) {
  return new Uint8Array([(value >>> 24) & 0xff, (value >>> 16) & 0xff, (value >>> 8) & 0xff, value & 0xff]);
}

function readU32be(bytes, offset) {
  return ((bytes[offset] << 24) | (bytes[offset + 1] << 16) | (bytes[offset + 2] << 8) | bytes[offset + 3]) >>> 0;
}

function asciiBytes(text) {
  const out = new Uint8Array(text.length);
  for (let i = 0; i < text.length; i++) out[i] = text.charCodeAt(i) & 0xff;
  return out;
}

function asciiText(bytes) {
  let out = '';
  for (let i = 0; i < bytes.length; i++) out += String.fromCharCode(bytes[i]);
  return out;
}

export function isPng(bytes) {
  if (!bytes || bytes.length < 8) return false;
  for (let i = 0; i < 8; i++) if (bytes[i] !== PNG_SIGNATURE[i]) return false;
  return true;
}

function makeChunk(type, data) {
  const ctype = asciiBytes(type);
  const body = concatBytes([ctype, data]);
  return concatBytes([u32be(data.length), body, u32be(crc32(body))]);
}

export function parsePngChunks(bytes) {
  const data = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  if (!isPng(data)) throw new Error('missing PNG signature');
  const chunks = [];
  let pos = 8;
  while (pos < data.length) {
    if (pos + 12 > data.length) throw new Error('truncated PNG chunk header');
    const length = readU32be(data, pos);
    const type = asciiText(data.subarray(pos + 4, pos + 8));
    const end = pos + 12 + length;
    if (end > data.length) throw new Error('truncated PNG chunk ' + type);
    chunks.push({
      type: type,
      data: data.subarray(pos + 8, pos + 8 + length),
      raw: data.subarray(pos, end),
    });
    pos = end;
    if (type === 'IEND') break;
  }
  if (!chunks.length || chunks[0].type !== 'IHDR' || chunks[0].data.length !== 13) {
    throw new Error('PNG does not start with a valid IHDR chunk');
  }
  if (chunks[chunks.length - 1].type !== 'IEND') throw new Error('PNG has no IEND chunk');
  return chunks;
}

export function pngDimensions(bytes) {
  const chunks = parsePngChunks(bytes);
  const ihdr = chunks[0].data;
  return { width: readU32be(ihdr, 0), height: readU32be(ihdr, 4) };
}

function encodeItxt(keyword, textBytes) {
  return concatBytes([
    asciiBytes(keyword), new Uint8Array([0, 0, 0, 0, 0]), textBytes,
  ]);
}

function decodeTextChunk(type, data) {
  let sep = -1;
  for (let i = 0; i < data.length; i++) if (data[i] === 0) { sep = i; break; }
  if (sep < 0) throw new Error('malformed ' + type + ' chunk');
  const keyword = asciiText(data.subarray(0, sep));
  const rest = data.subarray(sep + 1);
  if (type === 'tEXt') return { keyword: keyword, text: rest };
  if (type === 'zTXt') return { keyword: keyword, text: null };
  if (rest.length < 2) throw new Error('malformed iTXt chunk');
  const flag = rest[0];
  let pos = 2;
  let end = rest.indexOf(0, pos);
  if (end < 0) throw new Error('malformed iTXt chunk');
  pos = end + 1;
  end = rest.indexOf(0, pos);
  if (end < 0) throw new Error('malformed iTXt chunk');
  pos = end + 1;
  const text = rest.subarray(pos);
  if (flag === 1) return { keyword: keyword, text: null };  // compressed: not readable here
  return { keyword: keyword, text: text };
}

function isOurKeyword(keyword) {
  const low = String(keyword).trim().toLowerCase();
  return ['formularly', 'formularly equation', 'formularly-equation', 'formularly.equation']
    .some(k => low === k || low.startsWith(k + ' ') || low.startsWith(k + '/'));
}

function decodePayloadText(text) {
  if (!text || !text.length) return null;
  let start = 0;
  let end = text.length;
  while (start < end && text[start] <= 32) start++;
  while (end > start && text[end - 1] <= 32) end--;
  if (start >= end) return null;
  if (text[start] === 0x7b) return text.subarray(start, end);
  try {
    const decoded = base64UrlDecode(asciiText(text.subarray(start, end)));
    return decoded.length ? decoded : null;
  } catch (err) {
    return null;
  }
}

export function attachPngPayload(pngBytes, payloadBytes) {
  const payload = payloadBytes instanceof Uint8Array ? payloadBytes : utf8Encode(String(payloadBytes));
  const chunks = parsePngChunks(pngBytes);
  const token = utf8Encode(base64UrlEncode(payload));
  const newChunk = makeChunk('iTXt', encodeItxt(PNG_KEYWORD, token));
  const out = [new Uint8Array(PNG_SIGNATURE), chunks[0].raw, newChunk];
  for (let i = 1; i < chunks.length; i++) {
    const chunk = chunks[i];
    if (chunk.type === 'tEXt' || chunk.type === 'zTXt' || chunk.type === 'iTXt') {
      let decoded = null;
      try { decoded = decodeTextChunk(chunk.type, chunk.data); } catch (err) { decoded = null; }
      if (decoded && isOurKeyword(decoded.keyword)) continue;
    }
    out.push(chunk.raw);
  }
  return concatBytes(out);
}

export function extractPngPayload(pngBytes) {
  let chunks;
  try { chunks = parsePngChunks(pngBytes); } catch (err) { return null; }
  for (const chunk of chunks) {
    if (chunk.type !== 'tEXt' && chunk.type !== 'zTXt' && chunk.type !== 'iTXt') continue;
    let decoded;
    try { decoded = decodeTextChunk(chunk.type, chunk.data); } catch (err) { continue; }
    if (!isOurKeyword(decoded.keyword) || !decoded.text) continue;
    const payload = decodePayloadText(decoded.text);
    if (payload) return payload;
  }
  return null;
}

export function stripPngPayload(pngBytes) {
  const chunks = parsePngChunks(pngBytes);
  const out = [new Uint8Array(PNG_SIGNATURE), chunks[0].raw];
  for (let i = 1; i < chunks.length; i++) {
    const chunk = chunks[i];
    if (chunk.type === 'tEXt' || chunk.type === 'zTXt' || chunk.type === 'iTXt') {
      let decoded = null;
      try { decoded = decodeTextChunk(chunk.type, chunk.data); } catch (err) { decoded = null; }
      if (decoded && isOurKeyword(decoded.keyword)) continue;
    }
    out.push(chunk.raw);
  }
  return concatBytes(out);
}

// ---------------------------------------------------------------------------
// SVG metadata
// ---------------------------------------------------------------------------

const SVG_METADATA_RE = /<metadata\b[^>]*\bid\s*=\s*(["'])formularly-equation\1[^>]*>[\s\S]*?<\/metadata\s*>/i;
const SVG_ATTR_RE = /\bdata-formularly-equation\s*=\s*(["'])([\s\S]*?)\1/i;
const SVG_COMMENT_RE = /<!--\s*formularly-equation:\s*([A-Za-z0-9_\-=+/]+)\s*-->/;

function svgToText(svg) {
  if (svg instanceof Uint8Array) {
    let bytes = svg;
    if (bytes.length >= 3 && bytes[0] === 0xef && bytes[1] === 0xbb && bytes[2] === 0xbf) bytes = bytes.subarray(3);
    return utf8Decode(bytes);
  }
  return String(svg);
}

function rootTagSpan(text) {
  let i = text.charCodeAt(0) === 0xfeff ? 1 : 0;
  const n = text.length;
  while (i < n) {
    while (i < n && /\s/.test(text[i])) i++;
    if (text.startsWith('<?', i)) {
      const j = text.indexOf('?>', i + 2);
      if (j < 0) throw new Error('unterminated XML declaration');
      i = j + 2;
      continue;
    }
    if (text.startsWith('<!--', i)) {
      const j = text.indexOf('-->', i + 4);
      if (j < 0) throw new Error('unterminated XML comment');
      i = j + 3;
      continue;
    }
    if (text.startsWith('<!', i)) {
      let j = i + 2;
      let bracket = 0;
      let quote = '';
      while (j < n) {
        const ch = text[j];
        if (quote) { if (ch === quote) quote = ''; }
        else if (ch === '"' || ch === "'") quote = ch;
        else if (ch === '[') bracket++;
        else if (ch === ']') bracket = Math.max(0, bracket - 1);
        else if (ch === '>' && bracket === 0) break;
        j++;
      }
      if (j >= n) throw new Error('unterminated XML declaration');
      i = j + 1;
      continue;
    }
    if (text[i] === '<') {
      const m = /^<([A-Za-z_][\w.:-]*)/.exec(text.slice(i));
      if (!m) throw new Error('not an XML element');
      let j = i + m[0].length;
      let quote = '';
      while (j < n) {
        const ch = text[j];
        if (quote) { if (ch === quote) quote = ''; }
        else if (ch === '"' || ch === "'") quote = ch;
        else if (ch === '>') break;
        j++;
      }
      if (j >= n) throw new Error('unterminated root element');
      return { start: i, end: j + 1, name: m[1] };
    }
    throw new Error('not an SVG document');
  }
  throw new Error('empty SVG document');
}

export function attachSvgPayload(svg, payloadBytes, options) {
  const opts = options || {};
  const mode = opts.mode || 'metadata';
  const payload = payloadBytes instanceof Uint8Array ? payloadBytes : utf8Encode(String(payloadBytes));
  const text = svgToText(svg);
  const root = rootTagSpan(text);
  if (root.name.split(':').pop().toLowerCase() !== 'svg') {
    throw new Error('root element is <' + root.name + '>, not <svg>');
  }
  const token = base64UrlEncode(payload);
  if (mode === 'attr') {
    let rootTag = text.slice(root.start, root.end);
    const selfClosing = rootTag.endsWith('/>');
    let body = selfClosing ? rootTag.slice(0, -2) : rootTag.slice(0, -1);
    const closing = selfClosing ? '/>' : '>';
    const attrRe = /\bdata-formularly-equation\s*=\s*(["'])[\s\S]*?\1/i;
    if (attrRe.test(body)) body = body.replace(attrRe, PAYLOAD_ATTR + '="' + token + '"');
    else body = body.replace(/\s*$/, '') + ' ' + PAYLOAD_ATTR + '="' + token + '"';
    return utf8Encode(text.slice(0, root.start) + body + closing + text.slice(root.end));
  }
  if (mode !== 'metadata') throw new Error("mode must be 'metadata' or 'attr'");
  const element = '<metadata id="' + SVG_METADATA_ID + '">' + token + '</metadata>';
  const rootTag = text.slice(root.start, root.end);
  if (rootTag.replace(/\s+$/, '').endsWith('/>')) {
    const head = rootTag.replace(/\s+$/, '').slice(0, -2).replace(/\s+$/, '') + '>';
    return utf8Encode(text.slice(0, root.start) + head + element + '</' + root.name + '>'
      + text.slice(root.end));
  }
  const tail = text.slice(root.end);
  const replaced = SVG_METADATA_RE.exec(tail);
  if (replaced) {
    return utf8Encode(text.slice(0, root.end) + tail.slice(0, replaced.index) + element
      + tail.slice(replaced.index + replaced[0].length));
  }
  return utf8Encode(text.slice(0, root.end) + element + tail);
}

export function extractSvgPayload(svg) {
  const text = svgToText(svg);
  const meta = SVG_METADATA_RE.exec(text);
  if (meta) {
    const inner = meta[0].replace(/^<metadata\b[^>]*>/i, '').replace(/<\/metadata\s*>$/i, '');
    const token = inner.trim();
    if (token) {
      if (token[0] === '{') return utf8Encode(token);
      try { return base64UrlDecode(token); } catch (err) { /* fall through */ }
    }
  }
  const attr = SVG_ATTR_RE.exec(text);
  if (attr && attr[2].trim()) {
    try { return base64UrlDecode(attr[2].trim()); } catch (err) { /* fall through */ }
  }
  const comment = SVG_COMMENT_RE.exec(text);
  if (comment) {
    try { return base64UrlDecode(comment[1]); } catch (err) { /* fall through */ }
  }
  return null;
}

// ---------------------------------------------------------------------------
// HTML helpers (no DOM required)
// ---------------------------------------------------------------------------

function escapeHtml(value) {
  return String(value)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#x27;');
}

function unescapeHtml(value) {
  return String(value)
    .replace(/&quot;/g, '"').replace(/&#x27;/g, "'").replace(/&#39;/g, "'")
    .replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&');
}

function fmtNum(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) return '0';
  if (Number.isInteger(number)) return String(number);
  const text = number.toFixed(4).replace(/0+$/, '').replace(/\.$/, '');
  return text || '0';
}

function cssStyle(payload, display) {
  const size = payload.size && typeof payload.size === 'object' ? payload.size : null;
  const parts = [];
  if (size) {
    parts.push('width:' + fmtNum(size.width || 0) + 'pt');
    parts.push('height:' + fmtNum(size.height || 0) + 'pt');
    if (!display) {
      const baseline = Number(size.baseline || 0);
      if (baseline) parts.push('vertical-align:-' + fmtNum(baseline) + 'pt');
    }
  }
  return parts.join(';');
}

function altText(payload) {
  const metadata = payload.metadata && typeof payload.metadata === 'object' ? payload.metadata : {};
  for (const key of ['description', 'title', 'alt']) {
    if (typeof metadata[key] === 'string' && metadata[key].trim()) return metadata[key].trim();
  }
  if (typeof payload.latex === 'string' && payload.latex.trim()) return payload.latex.trim();
  return 'Equation';
}

function carrierAttrs(payload, token) {
  return PAYLOAD_ATTR + '="' + token + '"'
    + ' data-formularly-id="' + escapeHtml(payload.id || '') + '"'
    + ' data-formularly-rev="' + escapeHtml(payload.rev === undefined ? 1 : payload.rev) + '"'
    + ' data-formularly-kind="' + escapeHtml(payload.kind || 'display') + '"';
}

function ensurePicturePayload(pngBytes, svgBytes, payloadBytes) {
  let png = pngBytes || null;
  let svg = svgBytes || null;
  if (png && extractPngPayload(png) === null) {
    try { png = attachPngPayload(png, payloadBytes); } catch (err) { /* keep original */ }
  }
  if (svg && extractSvgPayload(svg) === null) {
    try { svg = attachSvgPayload(svg, payloadBytes); } catch (err) { /* keep original */ }
  }
  return { png: png, svg: svg };
}

export function buildHtmlFragment(payload, payloadBytes, options) {
  const opts = options || {};
  const pb = payloadBytes instanceof Uint8Array ? payloadBytes : utf8Encode(String(payloadBytes));
  const pictures = ensurePicturePayload(opts.pngBytes, opts.svgBytes, pb);
  const token = base64UrlEncode(pb);
  const attrs = carrierAttrs(payload, token);
  const alt = escapeHtml(altText(payload));
  const kind = KINDS.includes(payload.kind) ? payload.kind : 'display';
  const display = kind === 'display';
  const style = cssStyle(payload, display);

  let imageTag = null;
  if (pictures.png) {
    imageTag = '<img src="data:image/png;base64,' + base64Encode(pictures.png) + '" alt="' + alt + '"'
      + (style ? ' style="' + style + '"' : '') + ' />';
  } else if (pictures.svg) {
    imageTag = '<img src="data:image/svg+xml;base64,' + base64Encode(pictures.svg) + '" alt="' + alt + '"'
      + (style ? ' style="' + style + '"' : '') + ' />';
  }
  let frag;
  if (display) {
    const inner = imageTag !== null ? imageTag : escapeHtml(altText(payload));
    frag = '<div class="formularly-equation formularly-equation-display" '
      + 'style="text-align:center" ' + attrs + '>' + inner + '</div>';
    if (imageTag !== null) frag = frag.replace('<img ', '<img ' + attrs + ' ');
  } else if (imageTag !== null) {
    frag = imageTag.replace(' />', ' ' + attrs + ' />');
  } else {
    frag = '<span class="formularly-equation" ' + attrs
      + (style ? ' style="' + style + '"' : '') + '>' + escapeHtml(altText(payload)) + '</span>';
  }
  if (opts.includeScript) {
    frag += '<script type="application/json" ' + PAYLOAD_ATTR + '="' + token + '"></script>';
  }
  return frag;
}

export function buildHtmlDocument(payload, payloadBytes, options) {
  const opts = options || {};
  const pb = payloadBytes instanceof Uint8Array ? payloadBytes : utf8Encode(String(payloadBytes));
  const token = base64UrlEncode(pb);
  const fragment = buildHtmlFragment(payload, pb, opts);
  const body = opts.markers ? (START_MARKER + '\n' + fragment + '\n' + END_MARKER) : fragment;
  const title = escapeHtml(altText(payload));
  return '<!DOCTYPE html>\n'
    + '<html>\n'
    + '<!--[if gte mso 9]><xml><o:OfficeDocumentSettings xmlns:o="urn:schemas-microsoft-com:office:office">'
    + '<o:AllowPNG/></o:OfficeDocumentSettings></xml><![endif]-->\n'
    + '<head>\n'
    + '<meta http-equiv="Content-Type" content="text/html; charset=utf-8">\n'
    + '<meta name="' + META_NAME + '" content="' + token + '">\n'
    + '<title>' + title + '</title>\n'
    + '</head>\n'
    + '<body>\n' + body + '\n</body>\n'
    + '</html>\n';
}

function cfHeader(offsets, sourceUrl) {
  const lines = [
    'Version:0.9',
    'StartHTML:' + String(offsets[0]).padStart(10, '0'),
    'EndHTML:' + String(offsets[1]).padStart(10, '0'),
    'StartFragment:' + String(offsets[2]).padStart(10, '0'),
    'EndFragment:' + String(offsets[3]).padStart(10, '0'),
  ];
  if (sourceUrl) lines.push('SourceURL:' + String(sourceUrl).replace(/[\r\n]+/g, ''));
  return utf8Encode(lines.join('\r\n') + '\r\n');
}

function findBytes(haystack, needle, from) {
  const start = from || 0;
  outer: for (let i = start; i <= haystack.length - needle.length; i++) {
    for (let j = 0; j < needle.length; j++) if (haystack[i + j] !== needle[j]) continue outer;
    return i;
  }
  return -1;
}

export function buildCfHtml(htmlDoc, options) {
  const opts = options || {};
  const body = utf8Encode(String(htmlDoc));
  const startMarker = utf8Encode(START_MARKER);
  const endMarker = utf8Encode(END_MARKER);
  const si = findBytes(body, startMarker, 0);
  const ei = findBytes(body, endMarker, 0);
  let fragStart = 0;
  let fragEnd = body.length;
  if (si >= 0 && ei > si) {
    fragStart = si + startMarker.length;
    fragEnd = ei;
  }
  let htmlStart = findBytes(body, utf8Encode('<html'), 0);
  if (htmlStart < 0) htmlStart = 0;
  let htmlEnd = -1;
  for (let i = body.length - 7; i >= 0; i--) {
    if (body[i] === 0x3c && body[i + 1] === 0x2f && body[i + 2] === 0x68 && body[i + 3] === 0x74
      && body[i + 4] === 0x6d && body[i + 5] === 0x6c && body[i + 6] === 0x3e) { htmlEnd = i + 7; break; }
  }
  if (htmlEnd < 0) htmlEnd = body.length;
  let base = cfHeader([0, 0, 0, 0], opts.sourceUrl).length;
  let header = cfHeader([base + htmlStart, base + htmlEnd, base + fragStart, base + fragEnd], opts.sourceUrl);
  if (header.length !== base) {
    base = header.length;
    header = cfHeader([base + htmlStart, base + htmlEnd, base + fragStart, base + fragEnd], opts.sourceUrl);
  }
  return concatBytes([header, body]);
}

export function parseCfHtml(input, options) {
  const opts = options || {};
  const fragment = opts.fragment !== false;
  let raw;
  if (input instanceof Uint8Array) raw = input;
  else raw = utf8Encode(String(input));
  if (raw.length >= 2 && ((raw[0] === 0xff && raw[1] === 0xfe) || (raw[0] === 0xfe && raw[1] === 0xff))) {
    const decoded = utf8Encode(utf16Decode(raw));
    raw = decoded;
  }
  if (raw.length >= 3 && raw[0] === 0xef && raw[1] === 0xbb && raw[2] === 0xbf) raw = raw.subarray(3);
  const text = utf8Decode(raw);
  const head = text.slice(0, 512);
  if (!/^\s*Version:/.test(text) || head.indexOf('StartHTML:') < 0) return text;
  const fields = {};
  let pos = 0;
  while (pos < raw.length) {
    let nl = -1;
    for (let i = pos; i < raw.length; i++) if (raw[i] === 0x0a) { nl = i; break; }
    if (nl < 0) break;
    let lineEnd = nl;
    if (lineEnd > pos && raw[lineEnd - 1] === 0x0d) lineEnd--;
    const line = utf8Decode(raw.subarray(pos, lineEnd));
    const colon = line.indexOf(':');
    if (colon < 0) break;
    const name = line.slice(0, colon).trim();
    const value = line.slice(colon + 1).trim();
    if (!['Version', 'StartHTML', 'EndHTML', 'StartFragment', 'EndFragment',
      'SourceURL', 'StartSelection', 'EndSelection'].includes(name)) break;
    fields[name] = value;
    pos = nl + 1;
    if (Object.keys(fields).length > 12) break;
  }
  const num = name => {
    if (!(name in fields)) return -1;
    const value = parseInt(fields[name], 10);
    return Number.isFinite(value) ? value : -1;
  };
  const startFrag = num('StartFragment');
  const endFrag = num('EndFragment');
  const startHtml = num('StartHTML');
  const endHtml = num('EndHTML');
  let chunk = null;
  if (fragment && startFrag >= 0 && endFrag >= startFrag && endFrag <= raw.length) {
    chunk = raw.subarray(startFrag, endFrag);
  } else if (startHtml >= 0 && endHtml >= startHtml && endHtml <= raw.length) {
    chunk = raw.subarray(startHtml, endHtml);
  } else {
    chunk = raw.subarray(pos);
  }
  let out = utf8Decode(chunk);
  if (out.charCodeAt(0) === 0xfeff) out = out.slice(1);
  if (fragment) out = out.split(START_MARKER).join('').split(END_MARKER).join('');
  return out;
}

function utf16Decode(bytes) {
  let out = '';
  for (let i = 0; i + 1 < bytes.length; i += 2) {
    out += String.fromCharCode(bytes[i] | (bytes[i + 1] << 8));
  }
  return out;
}

function utf16LeEncode(text) {
  const str = String(text);
  const out = new Uint8Array(str.length * 2 + 2);
  for (let i = 0; i < str.length; i++) {
    const code = str.charCodeAt(i);
    out[i * 2] = code & 0xff;
    out[i * 2 + 1] = code >> 8;
  }
  return out;
}

function looksLikePayloadBytes(bytes) {
  let text;
  try { text = utf8Decode(bytes); } catch (err) { return false; }
  if (text.trim()[0] !== '{') return false;
  try {
    const obj = JSON.parse(text);
    if (!obj || typeof obj !== 'object' || Array.isArray(obj)) return false;
    return 'ast' in obj || obj.type === 'math'
      || obj.format === 'equation-editor' || obj.format === 'formularly-equation';
  } catch (err) {
    return false;
  }
}

function decodeTokenText(value) {
  const text = String(value || '').trim();
  if (!text) return null;
  if (text[0] === '{') {
    const bytes = utf8Encode(text);
    return looksLikePayloadBytes(bytes) ? bytes : null;
  }
  try {
    const raw = base64UrlDecode(text);
    return looksLikePayloadBytes(raw) ? raw : null;
  } catch (err) {
    return null;
  }
}

const HTML_KIND_PATTERNS = [
  { kind: 'html-attr', re: /\bdata-formularly-(?:equation|payload)\s*=\s*(["'])([\s\S]*?)\1/gi, group: 2 },
  { kind: 'html-meta', re: /<meta\b[^>]*\bname\s*=\s*(["'])formularly-equation\1[^>]*\bcontent\s*=\s*(["'])([\s\S]*?)\2/gi, group: 3 },
  { kind: 'html-meta', re: /<meta\b[^>]*\bcontent\s*=\s*(["'])([\s\S]*?)\1[^>]*\bname\s*=\s*(["'])formularly-equation\3/gi, group: 2 },
  { kind: 'html-comment', re: /<!--\s*formularly-equation:\s*(\S+)\s*-->/gi, group: 1 },
  { kind: 'html-annotation', re: /<annotation\b[^>]*\bencoding\s*=\s*(["'])[^"']*formularly-equation[^"']*\1[^>]*>([\s\S]*?)<\/annotation\s*>/gi, group: 2 },
  { kind: 'html-script', re: /<script\b[^>]*(?:data-formularly-equation|formularly[^>]*application\/json)[^>]*>([\s\S]*?)<\/script\s*>/gi, group: 1 },
];

export function extractHtmlPayload(htmlText) {
  let text = htmlText instanceof Uint8Array ? parseCfHtml(htmlText, { fragment: false }) : String(htmlText);
  if (/StartHTML:/.test(text.slice(0, 512))) text = parseCfHtml(text, { fragment: false });
  const candidates = [];
  for (const pattern of HTML_KIND_PATTERNS) {
    pattern.re.lastIndex = 0;
    let match;
    while ((match = pattern.re.exec(text)) !== null) {
      let value = unescapeHtml(match[pattern.group] || '');
      if (value) candidates.push({ kind: pattern.kind, index: match.index, token: value });
    }
  }
  // data: URIs inside src/href attributes
  const dataRe = /\b(?:src|href|xlink:href|data)\s*=\s*(["'])(data:image\/[^"']+)\1/gi;
  let dm;
  while ((dm = dataRe.exec(text)) !== null) {
    candidates.push({ kind: 'data-uri', index: dm.index, token: unescapeHtml(dm[2]) });
  }
  // inline <svg>...</svg> blocks
  const svgRe = /<svg\b[^>]*>[\s\S]*?<\/svg\s*>/gi;
  let sm;
  while ((sm = svgRe.exec(text)) !== null) {
    candidates.push({ kind: 'inline-svg', index: sm.index, token: sm[0] });
  }
  candidates.sort((a, b) => a.index - b.index);
  const result = { payloadBytes: null, source: null, candidates: [], legacy: null };
  for (const candidate of candidates) {
    let data = null;
    if (candidate.kind === 'data-uri') {
      const comma = candidate.token.indexOf(',');
      if (comma < 0) continue;
      const meta = candidate.token.slice(0, comma).toLowerCase();
      const body = candidate.token.slice(comma + 1);
      let raw;
      try {
        raw = meta.indexOf(';base64') >= 0
          ? base64Decode(body) : utf8Encode(decodeURIComponent(body));
      } catch (err) { continue; }
      if (meta.indexOf('image/png') === 0) {
        data = extractPngPayload(raw);
        if (data) result.candidates.push('html-png');
      } else if (meta.indexOf('image/svg+xml') === 0) {
        data = extractSvgPayload(raw);
        if (data) result.candidates.push('html-svg');
      }
    } else if (candidate.kind === 'inline-svg') {
      data = extractSvgPayload(candidate.token);
      if (data) result.candidates.push('html-inline-svg');
    } else {
      data = decodeTokenText(candidate.token);
      if (data) result.candidates.push(candidate.kind);
    }
    if (data && result.payloadBytes === null) {
      result.payloadBytes = data;
      result.source = result.candidates[result.candidates.length - 1];
    }
  }
  const lower = text.toLowerCase();
  if (/<\s*math[\s>]/.test(lower)) result.legacy = 'mathml';
  else if (lower.indexOf('msequation') >= 0 || lower.indexOf('omath') >= 0
    || lower.indexOf('urn:schemas-microsoft-com:office:math') >= 0) result.legacy = 'omml';
  return result;
}

// ---------------------------------------------------------------------------
// RTF
// ---------------------------------------------------------------------------

export function rtfEscapeText(text) {
  let out = '';
  for (const ch of String(text)) {
    const code = ch.codePointAt(0);
    if (ch === '\\' || ch === '{' || ch === '}') out += '\\' + ch;
    else if (ch === '\n') out += '\\line ';
    else if (ch === '\r') continue;
    else if (ch === '\t') out += '\\tab ';
    else if (code >= 32 && code < 127) out += ch;
    else if (code <= 0xffff) out += '\\u' + (code < 32768 ? code : code - 65536) + '?';
    else {
      const cp = code - 0x10000;
      const hi = 0xd800 + (cp >> 10);
      const lo = 0xdc00 + (cp & 0x3ff);
      out += '\\u' + (hi - 65536) + '?' + '\\u' + (lo - 65536) + '?';
    }
  }
  return out;
}

function wrapToken(token, width) {
  const size = width || 120;
  const lines = [];
  for (let i = 0; i < token.length; i += size) lines.push(token.slice(i, i + size));
  if (!lines.length) lines.push('');
  return lines.join('\r\n');
}

export function buildRtf(payload, payloadBytes, options) {
  const opts = options || {};
  const pb = payloadBytes instanceof Uint8Array ? payloadBytes : utf8Encode(String(payloadBytes));
  const token = base64UrlEncode(pb);
  const kind = KINDS.includes(payload.kind) ? payload.kind : 'display';
  const size = payload.size && typeof payload.size === 'object' ? payload.size : null;
  const metadata = payload.metadata && typeof payload.metadata === 'object' ? payload.metadata : {};
  const alt = metadata.description || metadata.title || payload.latex || 'Equation';
  let png = opts.pngBytes || null;
  if (png && extractPngPayload(png) === null) {
    try { png = attachPngPayload(png, pb); } catch (err) { png = null; }
  }
  const parts = [
    '{\\rtf1\\ansi\\ansicpg1252\\deff0\\uc1',
    '{\\fonttbl{\\f0\\fnil\\fcharset0 Cambria Math;}}',
    '{\\*\\' + RTF_DESTINATION + ' ' + wrapToken(token) + '}',
  ];
  const para = '\\pard\\plain' + (kind === 'display' ? '\\qc' : '');
  if (png) {
    let pngW = 0;
    let pngH = 0;
    try {
      const dims = pngDimensions(png);
      pngW = dims.width;
      pngH = dims.height;
    } catch (err) { /* leave zero */ }
    let goalW;
    let goalH;
    if (size) {
      goalW = Math.round(Number(size.width || 0) * 20);
      goalH = Math.round(Number(size.height || 0) * 20);
    } else {
      goalW = Math.round(pngW * 15);
      goalH = Math.round(pngH * 15);
    }
    const hex = [];
    for (let i = 0; i < png.length; i++) hex.push(png[i].toString(16).padStart(2, '0'));
    const hexText = hex.join('');
    const lines = [];
    for (let i = 0; i < hexText.length; i += 120) lines.push(hexText.slice(i, i + 120));
    const pictHead = '{\\pict\\pngblip\\picw' + pngW + '\\pich' + pngH
      + '\\picwgoal' + goalW + '\\pichgoal' + goalH;
    parts.push(para + ' ' + pictHead + '\r\n' + lines.join('\r\n') + '}');
  } else {
    parts.push(para + ' ' + rtfEscapeText(String(alt)));
  }
  parts.push('}');
  return utf8Encode(parts.join('\r\n') + '\r\n');
}

function skipControl(text, i) {
  const n = text.length;
  if (i + 1 >= n) return n;
  const nxt = text[i + 1];
  if ('\\{}'.indexOf(nxt) >= 0) return i + 2;
  if (nxt === "'") return Math.min(n, i + 4);
  if (nxt === '\r' || nxt === '\n') {
    let j = i + 2;
    if (nxt === '\r' && j < n && text[j] === '\n') j++;
    return j;
  }
  if (/[A-Za-z]/.test(nxt)) {
    let j = i + 2;
    while (j < n && /[A-Za-z]/.test(text[j])) j++;
    if (j < n && text[j] === '-') j++;
    while (j < n && /[0-9]/.test(text[j])) j++;
    if (j < n && text[j] === ' ') j++;
    return j;
  }
  return i + 2;
}

function groupEnd(text, start) {
  let depth = 0;
  let i = start;
  const n = text.length;
  while (i < n) {
    const ch = text[i];
    if (ch === '\\') { i = skipControl(text, i); continue; }
    if (ch === '{') depth++;
    else if (ch === '}') {
      depth--;
      if (depth === 0) return i;
    }
    i++;
  }
  return -1;
}

function destinationGroups(text, name) {
  const out = [];
  const pattern = new RegExp('\\{\\\\\\*?\\\\' + name + '(?![a-zA-Z])\\s*', 'g');
  let match;
  while ((match = pattern.exec(text)) !== null) {
    const end = groupEnd(text, match.index);
    if (end < 0) continue;
    out.push(text.slice(match.index + match[0].length, end));
  }
  return out;
}

function groupSpans(text) {
  const spans = [];
  const stack = [];
  let i = 0;
  const n = text.length;
  while (i < n) {
    const ch = text[i];
    if (ch === '\\') { i = skipControl(text, i); continue; }
    if (ch === '{') stack.push(i);
    else if (ch === '}') {
      if (stack.length) spans.push([stack.pop(), i]);
    }
    i++;
  }
  return spans;
}

function rtfPictBytes(rtf) {
  const re = /\\pict(?![a-zA-Z])/g;
  let match;
  while ((match = re.exec(rtf)) !== null) {
    const pos = match.index;
    let enclosing = null;
    for (const span of groupSpans(rtf)) {
      if (span[0] < pos && pos < span[1] && (!enclosing || span[0] > enclosing[0])) enclosing = span;
    }
    if (!enclosing) continue;
    const body = rtf.slice(enclosing[0] + 1, enclosing[1]);
    if (!/\\pngblip(?![a-zA-Z])/.test(body)) continue;
    let cleaned = body.replace(/\{\\\*[^{}]*\}/g, ' ');
    cleaned = cleaned.replace(/\\[a-zA-Z]+(-?\d+)? ?/g, ' ');
    cleaned = cleaned.replace(/\\/g, ' ');
    let hex = (cleaned.match(/[0-9a-fA-F]+/g) || []).join('');
    if (hex.length % 2) hex = hex.slice(0, -1);
    if (!hex) continue;
    const out = new Uint8Array(hex.length / 2);
    for (let i = 0; i < out.length; i++) out[i] = parseInt(hex.slice(i * 2, i * 2 + 2), 16);
    return out;
  }
  return null;
}

export function extractRtfPayload(rtfInput) {
  let text;
  if (rtfInput instanceof Uint8Array) {
    try { text = utf8Decode(rtfInput); } catch (err) { text = asciiText(rtfInput); }
  } else {
    text = String(rtfInput);
  }
  const result = { payloadBytes: null, source: null, pictPng: null, text: '' };
  for (const content of destinationGroups(text, RTF_DESTINATION)) {
    const token = content.replace(/\s+/g, '');
    if (!token) continue;
    let raw;
    try { raw = base64UrlDecode(token); } catch (err) { continue; }
    let started = false;
    for (const b of raw) {
      if (b === 0x20 || b === 0x0a || b === 0x0d || b === 0x09) continue;
      started = b === 0x7b;
      break;
    }
    if (started) {
      result.payloadBytes = raw;
      result.source = 'rtf-destination';
      break;
    }
  }
  const png = rtfPictBytes(text);
  if (png) {
    result.pictPng = png;
    if (result.payloadBytes === null) {
      const data = extractPngPayload(png);
      if (data) {
        result.payloadBytes = data;
        result.source = 'rtf-png';
      }
    }
  }
  return result;
}

export function rtfToText(rtfInput) {
  const text = rtfInput instanceof Uint8Array ? utf8Decode(rtfInput) : String(rtfInput);
  const skipNames = new Set(['fonttbl', 'colortbl', 'stylesheet', 'info', 'pict', 'formularly',
    'listtable', 'listoverridetable', 'rsidtbl', 'generator', 'xmlnstbl', 'themedata',
    'colorschememapping', 'latentstyles', 'datastoreitem', 'object', 'objdata']);
  let out = '';
  const stack = [];
  let ignorable = false;
  let uc = 1;
  let i = 0;
  const n = text.length;
  while (i < n) {
    const ch = text[i];
    if (ch === '{') {
      stack.push(ignorable);
      if (i + 1 < n && text[i + 1] === '\\') {
        if (i + 2 < n && text[i + 2] === '*') ignorable = true;
        else {
          const m = /^\\([a-zA-Z]+)/.exec(text.slice(i + 1));
          if (m && skipNames.has(m[1].toLowerCase())) ignorable = true;
        }
      }
      i++;
      continue;
    }
    if (ch === '}') {
      if (stack.length) ignorable = stack.pop();
      i++;
      continue;
    }
    if (ch === '\\') {
      if (i + 1 >= n) break;
      const nxt = text[i + 1];
      if ('\\{}'.indexOf(nxt) >= 0) {
        if (!ignorable) out += nxt;
        i += 2;
        continue;
      }
      if (nxt === "'") {
        const byte = parseInt(text.slice(i + 2, i + 4), 16);
        if (Number.isFinite(byte) && !ignorable) out += String.fromCharCode(byte);
        i += 4;
        continue;
      }
      if (nxt === '\r' || nxt === '\n') {
        i += 2;
        if (nxt === '\r' && i < n && text[i] === '\n') i++;
        continue;
      }
      const m = /^\\([a-zA-Z]+)(-?\d+)? ?/.exec(text.slice(i));
      if (m) {
        i += m[0].length;
        if (m[1] === 'u' && m[2] !== undefined) {
          const code = Number(m[2]) & 0xffff;
          if (!ignorable) out += String.fromCharCode(code);
          let skipped = 0;
          while (skipped < uc && i < n) {
            if (text[i] === '\\') i = skipControl(text, i);
            else if (text[i] === '{' || text[i] === '}') break;
            else i++;
            skipped++;
          }
          continue;
        }
        if (m[1] === 'par' || m[1] === 'line') { if (!ignorable) out += '\n'; }
        else if (m[1] === 'tab') { if (!ignorable) out += '\t'; }
        else if (m[1] === 'uc') uc = parseInt(m[2] || '1', 10) || 1;
        continue;
      }
      i += 2;
      continue;
    }
    if (ch !== '\r' && ch !== '\n' && !ignorable) out += ch;
    i++;
  }
  return out;
}

// ---------------------------------------------------------------------------
// Flavour maps
// ---------------------------------------------------------------------------

const ALIASES = {
  'html format': MIME.HTML, 'toolkit_html': MIME.HTML, 'public.html': MIME.HTML,
  'rich text format': MIME.RTF, 'application/rtf': MIME.RTF, 'public.rtf': MIME.RTF,
  'formularly equation': MIME.JSON, 'org.formularly.equation': MIME.JSON,
  'application/x-formularly-equation': MIME.JSON,
  [MIME.JSON]: MIME.JSON,
  'public.png': MIME.PNG, 'png': MIME.PNG, 'public.svg-image': MIME.SVG, 'public.svg': MIME.SVG,
  'public.utf8-plain-text': MIME.PLAIN, 'public.plain-text': MIME.PLAIN,
  'utf8_string': MIME.PLAIN, 'string': MIME.PLAIN, 'cf_unicode_text': MIME.PLAIN,
  'unicode text': MIME.PLAIN, 'formularly drag': MIME.DRAG,
  'org.formularly.equation-drag': MIME.DRAG, 'public.mathml': MIME.MATHML,
  'org.formularly.latex': MIME.LATEX, 'application/x-formularly-latex': MIME.LATEX,
};

export function normaliseFlavourName(name) {
  const base = String(name).split(';')[0].trim().toLowerCase();
  if (!base) return '';
  if (base in ALIASES) return ALIASES[base];
  return base;
}

export function flavourRank(name) {
  const canonical = normaliseFlavourName(name);
  const index = PRIORITY.indexOf(canonical);
  return index < 0 ? PRIORITY.length : index;
}

function asBytes(value) {
  if (value instanceof Uint8Array) return value;
  if (value instanceof ArrayBuffer) return new Uint8Array(value);
  return utf8Encode(String(value));
}

export function buildFlavours(payload, options) {
  const opts = options || {};
  const obj = normalisePayload(payload);
  const pb = serialisePayload(obj);
  const doc = toDict(obj);
  const attachedPng = opts.pngBytes ? (extractPngPayload(opts.pngBytes) === null
    ? attachPngPayload(opts.pngBytes, pb) : opts.pngBytes) : null;
  const attachedSvg = opts.svgBytes ? (extractSvgPayload(opts.svgBytes) === null
    ? attachSvgPayload(opts.svgBytes, pb) : opts.svgBytes) : null;
  const out = {};
  out[MIME.JSON] = pb;
  if (opts.includeEditorAlias !== false) out[MIME.EDITOR_JSON] = canonicalJsonBytes(obj.ast);
  const cfHtml = opts.cfHtml !== undefined ? !!opts.cfHtml
    : ['windows', 'win32'].includes(String(opts.system || 'web').toLowerCase());
  const htmlDoc = buildHtmlDocument(doc, pb, {
    pngBytes: attachedPng, svgBytes: attachedSvg, markers: cfHtml,
  });
  out[MIME.HTML] = cfHtml ? buildCfHtml(htmlDoc) : utf8Encode(htmlDoc);
  out[MIME.RTF] = buildRtf(doc, pb, { pngBytes: attachedPng });
  if (attachedPng) out[MIME.PNG] = attachedPng;
  if (attachedSvg) out[MIME.SVG] = attachedSvg;
  if (opts.includeLatex !== false && typeof obj.latex === 'string' && obj.latex) {
    out[MIME.LATEX] = utf8Encode(obj.latex);
  }
  if (opts.includePlain !== false) {
    out[MIME.PLAIN] = utf8Encode(typeof obj.latex === 'string' && obj.latex
      ? obj.latex : astPlainText(obj.ast));
  }
  if (opts.includeDrag) {
    const drag = {
      format: DRAG_FORMAT,
      version: 1,
      intent: ['copy', 'move'].includes(opts.dragIntent) ? opts.dragIntent : 'copy',
      source: opts.dragSource || {},
      equation: doc,
    };
    out[MIME.DRAG] = canonicalJsonBytes(drag);
  }
  const keys = Object.keys(out).sort((a, b) => (flavourRank(a) - flavourRank(b)) || (a < b ? -1 : a > b ? 1 : 0));
  const sorted = {};
  for (const key of keys) sorted[key] = out[key];
  return sorted;
}

function sameContent(a, b) {
  return a.sha256 === b.sha256 && a.kind === b.kind;
}

function tryParsePayload(raw) {
  try { return parsePayload(raw); } catch (err) { return null; }
}

export function parseFlavours(flavours, options) {
  const opts = options || {};
  const converters = opts.converters || {};
  const normalised = {};
  for (const rawName of Object.keys(flavours || {})) {
    const value = flavours[rawName];
    if (value === null || value === undefined) continue;
    let data;
    if (typeof value === 'string') {
      data = utf8Encode(value);
    } else {
      data = asBytes(value);
      if (['unicode text', 'cf_unicode_text'].includes(String(rawName).split(';')[0].trim().toLowerCase())) {
        let raw = data;
        if (raw.length >= 2 && raw[0] === 0xff && raw[1] === 0xfe) raw = raw.subarray(2);
        if (raw.length % 2) raw = raw.subarray(0, raw.length - 1);
        let text = '';
        for (let i = 0; i + 1 < raw.length; i += 2) {
          const code = raw[i] | (raw[i + 1] << 8);
          if (code !== 0) text += String.fromCharCode(code);
        }
        data = utf8Encode(text);
      }
    }
    const canonical = normaliseFlavourName(rawName);
    if (canonical && !(canonical in normalised)) normalised[canonical] = data;
  }
  const order = PRIORITY.filter(name => name in normalised);
  for (const name of Object.keys(normalised)) if (!order.includes(name)) order.push(name);

  const result = {
    payload: null, source: null, lossless: false, carriers: [],
    issues: [], legacy: null, intent: null, dragSource: null,
  };
  let best = null;
  let legacyInfo = null;

  for (const flavour of order) {
    const data = normalised[flavour];
    const found = [];
    if (flavour === MIME.JSON) {
      found.push(['json', data]);
    } else if (flavour === MIME.EDITOR_JSON) {
      found.push(['editor-json', data]);
    } else if (flavour === MIME.DRAG) {
      try {
        const doc = JSON.parse(utf8Decode(data));
        if (doc && doc.format === DRAG_FORMAT) {
          if (['copy', 'move'].includes(doc.intent)) result.intent = doc.intent;
          else result.intent = 'copy';
          if (doc.source && typeof doc.source === 'object') result.dragSource = doc.source;
          if (doc.equation && typeof doc.equation === 'object') found.push(['drag', canonicalJsonBytes(doc.equation)]);
          else result.issues.push('drag: descriptor has no equation');
        } else {
          result.issues.push('drag: not a formularly drag descriptor');
        }
      } catch (err) {
        result.issues.push('drag: invalid JSON');
      }
    } else if (flavour === MIME.HTML) {
      const extraction = extractHtmlPayload(data);
      if (extraction.payloadBytes) found.push([extraction.source || 'html', extraction.payloadBytes]);
      if (extraction.legacy && !legacyInfo) legacyInfo = { kind: extraction.legacy, flavour: flavour, data: data };
    } else if (flavour === MIME.RTF) {
      const extraction = extractRtfPayload(data);
      if (extraction.payloadBytes) found.push([extraction.source || 'rtf', extraction.payloadBytes]);
    } else if (flavour === MIME.SVG) {
      const raw = extractSvgPayload(data);
      if (raw) found.push(['svg-metadata', raw]);
    } else if (flavour === MIME.PNG) {
      const raw = extractPngPayload(data);
      if (raw) found.push(['png-itxt', raw]);
    } else if ([MIME.OMML, MIME.MATHML, MIME.LATEX, MIME.PLAIN].includes(flavour)) {
      const kind = flavour === MIME.OMML ? 'omml' : flavour === MIME.MATHML ? 'mathml'
        : flavour === MIME.LATEX ? 'latex' : 'text';
      if (!legacyInfo) legacyInfo = { kind: kind, flavour: flavour, data: data };
    }
    for (const entry of found) {
      const label = entry[0];
      const payload = tryParsePayload(entry[1]);
      if (!payload) {
        result.issues.push(label + ': invalid payload');
        continue;
      }
      result.carriers.push(label);
      if (!best) best = [label, payload];
      else if (!sameContent(best[1], payload)) result.issues.push('conflicting payload in ' + label);
    }
  }
  if (best) {
    result.payload = best[1];
    result.source = best[0];
    result.lossless = true;
    return result;
  }
  if (legacyInfo) {
    const converter = converters[legacyInfo.kind];
    if (typeof converter === 'function') {
      try {
        const argument = ['latex', 'text'].includes(legacyInfo.kind) ? utf8Decode(legacyInfo.data) : legacyInfo.data;
        const converted = converter(argument);
        let payload = null;
        if (converted && typeof converted === 'object' && !(converted instanceof Uint8Array)) {
          payload = 'ast' in converted ? parsePayload(converted)
            : (converted.type === 'math' ? parsePayload(converted) : null);
        } else if (typeof converted === 'string') {
          payload = parsePayload(converted);
        }
        if (payload) {
          payload.metadata = Object.assign({}, payload.metadata, { convertedFrom: legacyInfo.kind });
          result.payload = payload;
          result.source = 'legacy-' + legacyInfo.kind;
          result.lossless = false;
          result.issues.push('converted from legacy ' + legacyInfo.kind);
          return result;
        }
      } catch (err) {
        result.issues.push('legacy ' + legacyInfo.kind + ' converter failed: ' + err.message);
      }
    }
    result.legacy = legacyInfo;
  }
  return result;
}

export function buildDragFlavours(payload, options) {
  const opts = options || {};
  return buildFlavours(payload, Object.assign({}, opts, {
    includeDrag: true, dragIntent: opts.intent || 'copy', dragSource: opts.source || null,
  }));
}

export function parseDrop(flavours, options) {
  return parseFlavours(flavours, options);
}

export function adoptForPaste(payload, options) {
  const opts = options || {};
  const obj = parsePayload(toDict(payload));
  if (opts.keepIdentity) return obj;
  const mode = opts.mode || 'copy';
  if (!['copy', 'move'].includes(mode)) throw new Error("mode must be 'copy' or 'move'");
  const sameDocument = opts.sourceDocumentId != null && opts.documentId != null
    && opts.sourceDocumentId === opts.documentId;
  if (mode === 'move' && (sameDocument || opts.sourceDocumentId == null)) return obj;
  return duplicatePayload(obj, { documentId: opts.documentId });
}

// ---------------------------------------------------------------------------
// Platform clipboard naming
// ---------------------------------------------------------------------------

export const WINDOWS_FORMAT_NAMES = {
  [MIME.JSON]: 'Formularly Equation',
  [MIME.EDITOR_JSON]: 'application/x-equation-editor+json',
  [MIME.HTML]: 'HTML Format',
  [MIME.RTF]: 'Rich Text Format',
  [MIME.PNG]: 'PNG',
  [MIME.SVG]: 'image/svg+xml',
  [MIME.PLAIN]: 'Unicode Text',
  [MIME.LATEX]: 'application/x-latex',
  [MIME.DRAG]: 'Formularly Drag',
  [MIME.MATHML]: 'application/mathml+xml',
  [MIME.OMML]: 'application/x-omml',
};

export const MAC_PASTEBOARD_TYPES = {
  [MIME.JSON]: 'org.formularly.equation',
  [MIME.EDITOR_JSON]: 'application/x-equation-editor+json',
  [MIME.HTML]: 'public.html',
  [MIME.RTF]: 'public.rtf',
  [MIME.PNG]: 'public.png',
  [MIME.SVG]: 'public.svg-image',
  [MIME.PLAIN]: 'public.utf8-plain-text',
  [MIME.LATEX]: 'org.formularly.latex',
  [MIME.DRAG]: 'org.formularly.equation-drag',
  [MIME.MATHML]: 'public.mathml',
};

export function toWindowsClipboard(flavours) {
  const out = {};
  for (const name of Object.keys(flavours)) {
    const canonical = normaliseFlavourName(name);
    let data = asBytes(flavours[name]);
    const winName = WINDOWS_FORMAT_NAMES[canonical] || name;
    if (canonical === MIME.PLAIN) {
      data = utf16LeEncode(utf8Decode(data));
    } else if (canonical === MIME.HTML && !/^\s*Version:/.test(utf8Decode(data.slice(0, 32)))) {
      data = buildCfHtml(utf8Decode(data));
    }
    out[winName] = data;
  }
  return out;
}

export function fromWindowsClipboard(formats) {
  const out = {};
  for (const name of Object.keys(formats)) {
    let data = asBytes(formats[name]);
    let canonical;
    if (['unicode text', 'cf_unicode_text'].includes(name.trim().toLowerCase())) {
      canonical = MIME.PLAIN;
      let raw = data;
      if (raw.length >= 2 && raw[0] === 0xff && raw[1] === 0xfe) raw = raw.subarray(2);
      if (raw.length % 2) raw = raw.subarray(0, raw.length - 1);
      let text = '';
      for (let i = 0; i + 1 < raw.length; i += 2) {
        const code = raw[i] | (raw[i + 1] << 8);
        if (code !== 0) text += String.fromCharCode(code);
      }
      data = utf8Encode(text);
    } else {
      canonical = normaliseFlavourName(name);
      for (const key of Object.keys(WINDOWS_FORMAT_NAMES)) {
        if (WINDOWS_FORMAT_NAMES[key].toLowerCase() === name.trim().toLowerCase()) canonical = key;
      }
    }
    if (!(canonical in out)) out[canonical] = data;
  }
  return out;
}

export function toMacPasteboard(flavours) {
  const out = {};
  for (const name of Object.keys(flavours)) {
    const canonical = normaliseFlavourName(name);
    out[MAC_PASTEBOARD_TYPES[canonical] || name] = asBytes(flavours[name]);
  }
  return out;
}

export function fromMacPasteboard(types) {
  const out = {};
  for (const name of Object.keys(types)) {
    const canonical = normaliseFlavourName(name);
    if (!(canonical in out)) out[canonical] = asBytes(types[name]);
  }
  return out;
}

export function toLinuxTargets(flavours) {
  const out = {};
  for (const name of Object.keys(flavours)) out[normaliseFlavourName(name)] = asBytes(flavours[name]);
  if (out[MIME.PLAIN] && !out.UTF8_STRING) out.UTF8_STRING = out[MIME.PLAIN];
  return out;
}

export function fromLinuxTargets(targets) {
  const out = {};
  for (const name of Object.keys(targets)) {
    const canonical = normaliseFlavourName(name);
    if (!(canonical in out)) out[canonical] = asBytes(targets[name]);
  }
  return out;
}

export function toPlatform(flavours, system) {
  const name = String(system || 'web').toLowerCase();
  if (name === 'windows' || name === 'win32') return toWindowsClipboard(flavours);
  if (name === 'macos' || name === 'darwin' || name === 'mac') return toMacPasteboard(flavours);
  if (['linux', 'x11', 'wayland'].includes(name)) return toLinuxTargets(flavours);
  if (['web', 'browser', 'html5'].includes(name)) {
    const out = {};
    for (const key of Object.keys(flavours)) {
      const canonical = normaliseFlavourName(key);
      let data = asBytes(flavours[key]);
      if (canonical === MIME.HTML && /^\s*Version:/.test(utf8Decode(data.slice(0, 32)))) {
        data = utf8Encode(parseCfHtml(data, { fragment: false }));
      }
      out[canonical] = data;
    }
    return out;
  }
  throw new Error('unknown clipboard system ' + JSON.stringify(system));
}

export function fromPlatform(formats, system) {
  const name = String(system || 'web').toLowerCase();
  if (name === 'windows' || name === 'win32') return fromWindowsClipboard(formats);
  if (name === 'macos' || name === 'darwin' || name === 'mac') return fromMacPasteboard(formats);
  if (['linux', 'x11', 'wayland'].includes(name)) return fromLinuxTargets(formats);
  if (['web', 'browser', 'html5'].includes(name)) {
    const out = {};
    for (const key of Object.keys(formats)) {
      const canonical = normaliseFlavourName(key);
      if (!(canonical in out)) out[canonical] = asBytes(formats[key]);
    }
    return out;
  }
  throw new Error('unknown clipboard system ' + JSON.stringify(system));
}

// ---------------------------------------------------------------------------
// Browser event helpers (only run when a DOM object is passed in)
// ---------------------------------------------------------------------------

const TEXT_FLAVOURS = new Set([MIME.JSON, MIME.EDITOR_JSON, MIME.HTML, MIME.RTF, MIME.PLAIN, MIME.LATEX, MIME.DRAG]);

export function writeDataTransfer(dataTransfer, flavours) {
  if (!dataTransfer || !dataTransfer.setData) return;
  for (const type of Object.keys(flavours)) {
    if (!TEXT_FLAVOURS.has(type)) continue;
    const value = flavours[type] instanceof Uint8Array ? utf8Decode(flavours[type]) : String(flavours[type]);
    try { dataTransfer.setData(type, value); } catch (err) { /* unsupported type */ }
  }
}

export function readDataTransferFlavours(dataTransfer) {
  const out = {};
  if (!dataTransfer) return out;
  const types = dataTransfer.types ? Array.from(dataTransfer.types) : [];
  for (const type of types) {
    let value = '';
    try { value = dataTransfer.getData(type); } catch (err) { value = ''; }
    if (value) out[type] = value;
  }
  return out;
}

export async function writeClipboardApi(flavours) {
  if (typeof navigator === 'undefined' || !navigator.clipboard || !navigator.clipboard.write) {
    throw new Error('Clipboard API is not available');
  }
  if (typeof ClipboardItem === 'undefined') throw new Error('ClipboardItem is not available');
  const items = {};
  for (const type of Object.keys(flavours)) {
    const value = flavours[type];
    if (TEXT_FLAVOURS.has(type)) {
      items[type] = new Blob([value instanceof Uint8Array ? utf8Decode(value) : String(value)], { type: type });
    } else if (type === MIME.PNG || type === MIME.SVG) {
      items[type] = new Blob([value instanceof Uint8Array ? value : utf8Encode(String(value))], { type: type });
    }
  }
  const item = new ClipboardItem(items);
  await navigator.clipboard.write([item]);
}

export function attachClipboardHandlers(element, options) {
  const opts = options || {};
  const onCopy = event => {
    if (typeof opts.getPayload !== 'function' || !event.clipboardData) return;
    const payload = opts.getPayload(event);
    if (!payload) return;
    event.preventDefault();
    const flavours = buildFlavours(payload, {
      pngBytes: opts.pngBytes, svgBytes: opts.svgBytes, includeDrag: false,
    });
    writeDataTransfer(event.clipboardData, flavours);
    if (typeof opts.onCopy === 'function') opts.onCopy({ payload: payload, flavours: flavours });
  };
  const onPaste = event => {
    if (!event.clipboardData) return;
    const flavours = readDataTransferFlavours(event.clipboardData);
    const parsed = parseFlavours(flavours);
    if (parsed.payload && typeof opts.onPaste === 'function') {
      event.preventDefault();
      opts.onPaste(parsed);
    }
  };
  const onDragStart = event => {
    if (typeof opts.getPayload !== 'function' || !event.dataTransfer) return;
    const payload = opts.getPayload(event);
    if (!payload) return;
    const flavours = buildDragFlavours(payload, {
      intent: typeof opts.dragIntent === 'function' ? opts.dragIntent(event) : (opts.dragIntent || 'copy'),
      source: typeof opts.dragSource === 'function' ? opts.dragSource(event) : opts.dragSource,
      pngBytes: opts.pngBytes, svgBytes: opts.svgBytes,
    });
    writeDataTransfer(event.dataTransfer, flavours);
    try { event.dataTransfer.effectAllowed = 'copyMove'; } catch (err) { /* ignore */ }
  };
  const onDragOver = event => {
    if (!event.dataTransfer) return;
    const types = event.dataTransfer.types ? Array.from(event.dataTransfer.types) : [];
    if (types.includes(MIME.JSON) || types.includes(MIME.HTML)) {
      event.preventDefault();
      try { event.dataTransfer.dropEffect = opts.dragIntent === 'move' ? 'move' : 'copy'; } catch (err) { /* ignore */ }
    }
  };
  const onDrop = event => {
    if (!event.dataTransfer) return;
    const flavours = readDataTransferFlavours(event.dataTransfer);
    const parsed = parseDrop(flavours);
    if (parsed.payload && typeof opts.onDrop === 'function') {
      event.preventDefault();
      opts.onDrop(parsed);
    }
  };
  element.addEventListener('copy', onCopy);
  element.addEventListener('cut', onCopy);
  element.addEventListener('paste', onPaste);
  element.addEventListener('dragstart', onDragStart);
  element.addEventListener('dragover', onDragOver);
  element.addEventListener('drop', onDrop);
  return function detach() {
    element.removeEventListener('copy', onCopy);
    element.removeEventListener('cut', onCopy);
    element.removeEventListener('paste', onPaste);
    element.removeEventListener('dragstart', onDragStart);
    element.removeEventListener('dragover', onDragOver);
    element.removeEventListener('drop', onDrop);
  };
}

export default {
  FORMAT, VERSION, MIME, DRAG_FORMAT, PRIORITY, PAYLOAD_ATTR, META_NAME, PNG_KEYWORD,
  utf8Encode, utf8Decode, base64Encode, base64Decode, base64UrlEncode, base64UrlDecode,
  sha256Hex, canonicalJson, canonicalJsonBytes, contentHash,
  newEquationId, utcNow, isValidId, normaliseSize, kindFromAst, astPlainText, createPayload, toDict,
  serialisePayload, normalisePayload, parsePayload, withAst, duplicatePayload,
  isPng, parsePngChunks, pngDimensions, attachPngPayload, extractPngPayload, stripPngPayload,
  attachSvgPayload, extractSvgPayload,
  buildHtmlFragment, buildHtmlDocument, buildCfHtml, parseCfHtml, extractHtmlPayload,
  rtfEscapeText, buildRtf, extractRtfPayload, rtfToText,
  normaliseFlavourName, flavourRank, buildFlavours, parseFlavours,
  buildDragFlavours, parseDrop, adoptForPaste,
  WINDOWS_FORMAT_NAMES, MAC_PASTEBOARD_TYPES,
  toWindowsClipboard, fromWindowsClipboard, toMacPasteboard, fromMacPasteboard,
  toLinuxTargets, fromLinuxTargets, toPlatform, fromPlatform,
  writeDataTransfer, readDataTransferFlavours, writeClipboardApi, attachClipboardHandlers,
};

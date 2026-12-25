#!/usr/bin/env node
/**
 * Structural validator for the Word/PowerPoint own-equation fixtures.
 *
 * Checks every fixture in this folder without Python:
 *   - the .docx and .pptx zip containers (CRC, content types, relationships,
 *     no orphan relationships, fixed entry timestamps);
 *   - the Word anchors (no content controls, no OMML, inline w:position,
 *     centred display paragraphs, SEQ/REF numbering and bookmarks, VML/EMF
 *     preview, embedded Formularly.Equation object);
 *   - the PowerPoint anchors (p:graphicFrame with p:oleObj and fallback
 *     p:pic, tags part, shape name and alt text, numbered "(1)"/"(2)" text);
 *   - the EMF previews (header, record walk, Formularly comment record with
 *     the baseline in 1/16 pt and the canonical payload);
 *   - the compound files (FAT/miniFAT streams, CompObj ProgID, CLSID,
 *     "Formularly Equation" and "Formularly Preview" streams);
 *   - payload self-consistency (canonical JSON bytes, SHA-256 ast/semantic/
 *     format/payload hashes, derived OOXML numbers);
 *   - the customXml store mirror (feq:equations) and byte-identical carriers;
 *   - the .eqe files (schema and, when the repository engine is present, the
 *     AST the JavaScript parser produces from the same LaTeX);
 *   - the formularly:// link cases.
 *
 * Usage:
 *   node tests/fixtures/word-powerpoint/validate.mjs [folder]
 */
import { createHash } from 'node:crypto';
import { existsSync, readFileSync, readdirSync, statSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { inflateRawSync } from 'node:zlib';

const HERE = dirname(fileURLToPath(import.meta.url));

export const EXPECTED = {
  docx: [
    { id: 'eq_S9YAXP4K3B23', rev: 1, kind: 'inline' },
    { id: 'eq_NFVEZ9KG1D22', rev: 1, kind: 'display' },
    { id: 'eq_REJY7PG2YEYB', rev: 2, kind: 'display', number: 1 },
    { id: 'eq_MPAVWF2SZ3CW', rev: 3, kind: 'display', number: 2 },
    { id: 'eq_231E2P3MQE12', rev: 1, kind: 'display' },
    { id: 'eq_AR0WF4BE1XYZ', rev: 1, kind: 'display' },
  ],
  pptx: [
    { id: 'eq_58TZT64EJSJ5', rev: 2, kind: 'display' },
    { id: 'eq_2G9A4K7MPQ3R', rev: 1, kind: 'display' },
    { id: 'eq_8B3N5T7WZQ2S', rev: 2, kind: 'display', number: 1 },
    { id: 'eq_6M4T8W2XZQ9A', rev: 3, kind: 'display', number: 2 },
    { id: 'eq_3C7H9J2KQX4B', rev: 1, kind: 'display' },
    { id: 'eq_5A8R3W7NQX2D', rev: 1, kind: 'display' },
  ],
  eqe: [
    'quadratic-formula.eqe',
    'gaussian-integral.eqe',
    'matrix-determinant.eqe',
    'water-synthesis.eqe',
    'arrow-ignition.eqe',
  ],
  links: 17,
};

// ---------------------------------------------------------------------------
// Check collector
// ---------------------------------------------------------------------------

class Checks {
  constructor(label) {
    this.label = label;
    this.total = 0;
    this.failed = 0;
    this.failures = [];
  }
  ok(condition, name, detail = '') {
    this.total += 1;
    if (!condition) {
      this.failed += 1;
      this.failures.push(detail ? `${name}: ${detail}` : name);
    }
    return Boolean(condition);
  }
  eq(actual, expected, name) {
    return this.ok(Object.is(actual, expected), name, `expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`);
  }
  deep(actual, expected, name) {
    const a = JSON.stringify(actual);
    const b = JSON.stringify(expected);
    return this.ok(a === b, name, `expected ${b}, got ${a}`);
  }
}

// ---------------------------------------------------------------------------
// ZIP reader
// ---------------------------------------------------------------------------

let CRC_TABLE = null;
function crc32(bytes) {
  if (!CRC_TABLE) {
    CRC_TABLE = new Uint32Array(256);
    for (let i = 0; i < 256; i++) {
      let c = i;
      for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
      CRC_TABLE[i] = c >>> 0;
    }
  }
  let crc = 0xffffffff;
  for (let i = 0; i < bytes.length; i++) crc = CRC_TABLE[(crc ^ bytes[i]) & 0xff] ^ (crc >>> 8);
  return (crc ^ 0xffffffff) >>> 0;
}

export function readZip(buffer) {
  const buf = Buffer.isBuffer(buffer) ? buffer : Buffer.from(buffer);
  let eocd = -1;
  for (let i = buf.length - 22; i >= Math.max(0, buf.length - 65557); i--) {
    if (buf.readUInt32LE(i) === 0x06054b50) {
      eocd = i;
      break;
    }
  }
  if (eocd < 0) throw new Error('not a zip archive (no end of central directory)');
  const entryCount = buf.readUInt16LE(eocd + 10);
  let pos = buf.readUInt32LE(eocd + 16);
  const entries = new Map();
  const order = [];
  for (let n = 0; n < entryCount; n++) {
    if (buf.readUInt32LE(pos) !== 0x02014b50) throw new Error('bad central directory signature');
    const method = buf.readUInt16LE(pos + 10);
    const dosTime = buf.readUInt16LE(pos + 12);
    const dosDate = buf.readUInt16LE(pos + 14);
    const crc = buf.readUInt32LE(pos + 16);
    const compSize = buf.readUInt32LE(pos + 20);
    const size = buf.readUInt32LE(pos + 24);
    const nameLen = buf.readUInt16LE(pos + 28);
    const extraLen = buf.readUInt16LE(pos + 30);
    const commentLen = buf.readUInt16LE(pos + 32);
    const localOffset = buf.readUInt32LE(pos + 42);
    const name = buf.toString('utf8', pos + 46, pos + 46 + nameLen);
    pos += 46 + nameLen + extraLen + commentLen;
    if (buf.readUInt32LE(localOffset) !== 0x04034b50) throw new Error(`bad local header for ${name}`);
    const lNameLen = buf.readUInt16LE(localOffset + 26);
    const lExtraLen = buf.readUInt16LE(localOffset + 28);
    const dataStart = localOffset + 30 + lNameLen + lExtraLen;
    const raw = buf.subarray(dataStart, dataStart + compSize);
    let data;
    if (method === 0) data = Buffer.from(raw);
    else if (method === 8) data = inflateRawSync(raw);
    else throw new Error(`unsupported compression method ${method} for ${name}`);
    if (data.length !== size) throw new Error(`size mismatch for ${name}`);
    if (crc32(data) !== crc) throw new Error(`CRC mismatch for ${name}`);
    entries.set(name, { data, method, dosTime, dosDate, crc, size });
    order.push(name);
  }
  return { entries, order };
}

// ---------------------------------------------------------------------------
// Minimal XML parser
// ---------------------------------------------------------------------------

function decodeEntities(text) {
  return text.replace(/&(#x[0-9a-fA-F]+|#\d+|amp|lt|gt|quot|apos);/g, (_, ent) => {
    if (ent[0] === '#') {
      const code = ent[1] === 'x' ? parseInt(ent.slice(2), 16) : parseInt(ent.slice(1), 10);
      return String.fromCodePoint(code);
    }
    return { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'" }[ent];
  });
}

export function parseXml(text) {
  const src = String(text).replace(/^\uFEFF/, '');
  let i = 0;
  const root = { tag: '#document', attrs: {}, children: [], text: '' };
  const stack = [root];
  const attrRe = /([^\s=/>]+)\s*=\s*("([^"]*)"|'([^']*)')/g;
  const fail = (msg) => { throw new Error(`XML parse error at ${i}: ${msg}`); };
  while (i < src.length) {
    const lt = src.indexOf('<', i);
    if (lt < 0) {
      stack[stack.length - 1].text += decodeEntities(src.slice(i));
      break;
    }
    if (lt > i) stack[stack.length - 1].text += decodeEntities(src.slice(i, lt));
    if (src.startsWith('<?', lt)) {
      const end = src.indexOf('?>', lt);
      if (end < 0) fail('unterminated instruction');
      i = end + 2;
    } else if (src.startsWith('<!--', lt)) {
      const end = src.indexOf('-->', lt);
      if (end < 0) fail('unterminated comment');
      i = end + 3;
    } else if (src.startsWith('<![CDATA[', lt)) {
      const end = src.indexOf(']]>', lt);
      if (end < 0) fail('unterminated CDATA');
      stack[stack.length - 1].text += src.slice(lt + 9, end);
      i = end + 3;
    } else if (src.startsWith('<!DOCTYPE', lt)) {
      const end = src.indexOf('>', lt);
      if (end < 0) fail('unterminated doctype');
      i = end + 1;
    } else if (src[lt + 1] === '/') {
      const end = src.indexOf('>', lt);
      if (end < 0) fail('unterminated close tag');
      const name = src.slice(lt + 2, end).trim();
      const node = stack.pop();
      if (!node || node.tag !== name) fail(`mismatched close tag </${name}> (open ${node && node.tag})`);
      i = end + 1;
    } else {
      const end = src.indexOf('>', lt);
      if (end < 0) fail('unterminated open tag');
      let body = src.slice(lt + 1, end);
      const selfClosing = body.trimEnd().endsWith('/');
      if (selfClosing) body = body.trimEnd().slice(0, -1);
      const space = body.search(/\s/);
      const name = space < 0 ? body : body.slice(0, space);
      const attrs = {};
      if (space >= 0) {
        const rest = body.slice(space + 1);
        let m;
        attrRe.lastIndex = 0;
        while ((m = attrRe.exec(rest)) !== null) {
          attrs[m[1]] = decodeEntities(m[3] !== undefined ? m[3] : m[4]);
        }
        const leftover = rest.replace(attrRe, '').trim();
        if (leftover) fail(`unparsed attributes near ${leftover}`);
      }
      const node = { tag: name, attrs, children: [], text: '' };
      stack[stack.length - 1].children.push(node);
      if (!selfClosing) stack.push(node);
      i = end + 1;
    }
  }
  if (stack.length !== 1) fail(`unclosed element <${stack[stack.length - 1].tag}>`);
  if (root.children.length !== 1) fail('document must have one root element');
  return root.children[0];
}

function localName(tag) {
  const idx = tag.indexOf(':');
  return idx < 0 ? tag : tag.slice(idx + 1);
}

function walkXml(node, visit) {
  visit(node);
  for (const child of node.children || []) walkXml(child, visit);
}

function findAll(node, tagName) {
  const out = [];
  walkXml(node, (el) => { if (el.tag === tagName) out.push(el); });
  return out;
}

function findOne(node, tagName) {
  return findAll(node, tagName)[0] || null;
}

function attr(el, name) {
  return el && el.attrs ? el.attrs[name] : undefined;
}

function textOf(node) {
  return (node && node.text ? node.text : '').trim();
}

function childElements(node, tagName) {
  return (node && node.children ? node.children.filter((c) => c.tag === tagName) : []);
}

// ---------------------------------------------------------------------------
// CFB (compound file) reader
// ---------------------------------------------------------------------------

const ENDOFCHAIN = 0xfffffffe;
const FREESECT = 0xffffffff;

export function readCfb(buffer) {
  const buf = Buffer.isBuffer(buffer) ? buffer : Buffer.from(buffer);
  if (buf.length < 512 || buf.readUInt32LE(0) !== 0xe011cfd0 || buf.readUInt32LE(4) !== 0xe11ab1a1) {
    throw new Error('not a compound file');
  }
  const major = buf.readUInt16LE(26);
  const sectorShift = buf.readUInt16LE(30);
  const miniShift = buf.readUInt16LE(32);
  if (major !== 3 || sectorShift !== 9 || miniShift !== 6) throw new Error(`unexpected CFB version ${major}`);
  const numFat = buf.readUInt32LE(44);
  const firstDir = buf.readUInt32LE(48);
  const miniCutoff = buf.readUInt32LE(56);
  const firstMiniFat = buf.readUInt32LE(60);
  const numMiniFat = buf.readUInt32LE(64);
  const firstDifat = buf.readUInt32LE(68);
  const numDifat = buf.readUInt32LE(72);
  const sectorSize = 512;
  const sectorOffset = (n) => 512 + n * sectorSize;
  const difat = [];
  for (let i = 0; i < 109; i++) difat.push(buf.readUInt32LE(76 + i * 4));
  let difatSector = firstDifat;
  let guard = 0;
  while (difatSector !== ENDOFCHAIN && difatSector !== FREESECT && guard < numDifat + 1) {
    const off = sectorOffset(difatSector);
    for (let i = 0; i < 127; i++) difat.push(buf.readUInt32LE(off + i * 4));
    difatSector = buf.readUInt32LE(off + 127 * 4);
    guard += 1;
  }
  const fat = [];
  for (let i = 0; i < numFat && i < difat.length; i++) {
    const sec = difat[i];
    if (sec === FREESECT || sec === ENDOFCHAIN) continue;
    const off = sectorOffset(sec);
    for (let k = 0; k < 128; k++) fat.push(buf.readUInt32LE(off + k * 4));
  }
  const chain = (start, table) => {
    const out = [];
    let cur = start;
    let steps = 0;
    while (cur !== ENDOFCHAIN && cur !== FREESECT && cur !== 0xffffffff && cur < table.length) {
      out.push(cur);
      cur = table[cur];
      if (++steps > 100000) throw new Error('CFB chain loop');
    }
    return out;
  };
  const readChain = (start, size) => {
    const sectors = chain(start, fat);
    const chunks = sectors.map((s) => buf.subarray(sectorOffset(s), sectorOffset(s) + sectorSize));
    return Buffer.concat(chunks).subarray(0, size);
  };
  const dirBytes = readChain(firstDir, Number.MAX_SAFE_INTEGER);
  const entries = [];
  for (let off = 0; off + 128 <= dirBytes.length; off += 128) {
    const nameLen = dirBytes.readUInt16LE(off + 64);
    if (nameLen < 2 || nameLen > 64) break;
    const name = dirBytes.toString('utf16le', off, off + nameLen - 2);
    const type = dirBytes.readUInt8(off + 66);
    const clsidBytes = dirBytes.subarray(off + 80, off + 96);
    const startSector = dirBytes.readUInt32LE(off + 116);
    const streamSize = dirBytes.readUInt32LE(off + 120);
    entries.push({ name, type, clsidBytes, startSector, streamSize });
  }
  const root = entries[0];
  if (!root || root.type !== 5) throw new Error('CFB root entry missing');
  const miniStream = root.startSector === ENDOFCHAIN ? Buffer.alloc(0)
    : readChain(root.startSector, root.streamSize);
  let miniFat = [];
  if (numMiniFat > 0 && firstMiniFat !== ENDOFCHAIN) {
    const mfBytes = readChain(firstMiniFat, numMiniFat * sectorSize);
    for (let i = 0; i + 4 <= mfBytes.length; i += 4) miniFat.push(mfBytes.readUInt32LE(i));
  }
  const readMini = (start, size) => {
    const sectors = chain(start, miniFat);
    const chunks = sectors.map((s) => miniStream.subarray(s * 64, s * 64 + 64));
    return Buffer.concat(chunks).subarray(0, size);
  };
  const streams = new Map();
  for (const e of entries) {
    if (e.type !== 2) continue;
    streams.set(e.name, e.streamSize < miniCutoff ? readMini(e.startSector, e.streamSize)
      : readChain(e.startSector, e.streamSize));
  }
  return {
    rootClsid: root.clsidBytes,
    streams,
    entries,
    readStream(name) {
      if (!streams.has(name)) throw new Error(`missing stream ${JSON.stringify(name)}`);
      return streams.get(name);
    },
  };
}

function clsidToString(bytes) {
  const hex = (b) => b.toString(16).padStart(2, '0');
  return `{${hex(bytes[3])}${hex(bytes[2])}${hex(bytes[1])}${hex(bytes[0])}-${hex(bytes[5])}${hex(bytes[4])}-${hex(bytes[7])}${hex(bytes[6])}-${hex(bytes[8])}${hex(bytes[9])}-${hex(bytes[10])}${hex(bytes[11])}${hex(bytes[12])}${hex(bytes[13])}${hex(bytes[14])}${hex(bytes[15])}}`.toUpperCase();
}

// ---------------------------------------------------------------------------
// EMF reader
// ---------------------------------------------------------------------------

export function parseEmf(buffer) {
  const buf = Buffer.isBuffer(buffer) ? buffer : Buffer.from(buffer);
  if (buf.length < 88) throw new Error('EMF too short');
  const type = buf.readUInt32LE(0);
  if (type !== 1) throw new Error(`first record is ${type}, expected EMR_HEADER`);
  const headerSize = buf.readUInt32LE(4);
  const bounds = [buf.readInt32LE(8), buf.readInt32LE(12), buf.readInt32LE(16), buf.readInt32LE(20)];
  const frame = [buf.readInt32LE(24), buf.readInt32LE(28), buf.readInt32LE(32), buf.readInt32LE(36)];
  const signature = buf.readUInt32LE(40);
  const version = buf.readUInt32LE(44);
  const bytes = buf.readUInt32LE(48);
  const records = buf.readUInt32LE(52);
  const handles = buf.readUInt16LE(56);
  const descCount = buf.readUInt32LE(60);
  const descOffset = buf.readUInt32LE(64);
  const descBytes = descOffset + descCount * 2 <= buf.length
    ? buf.toString('utf16le', descOffset, descOffset + descCount * 2) : '';
  let pos = headerSize;
  let count = 1;
  let comment = null;
  let eofAt = -1;
  let fills = 0;
  let strokes = 0;
  let moves = 0;
  let lines = 0;
  const xs = [];
  const ys = [];
  const created = [];
  const selected = [];
  while (pos + 8 <= buf.length) {
    const rtype = buf.readUInt32LE(pos);
    const rsize = buf.readUInt32LE(pos + 4);
    if (rsize < 8 || pos + rsize > buf.length) throw new Error(`bad record size ${rsize} at ${pos}`);
    if ([38, 39, 81, 82, 91, 93, 94].includes(rtype) && rsize >= 12) created.push(buf.readUInt32LE(pos + 8));
    else if ([37, 40].includes(rtype) && rsize >= 12) {
      const index = buf.readUInt32LE(pos + 8);
      if ((index & 0x80000000) === 0) selected.push(index);
    }
    if (rtype === 70) {
      const cb = buf.readUInt32LE(pos + 8);
      const data = buf.subarray(pos + 12, pos + 12 + cb);
      const marker = data.subarray(0, 10).toString('latin1');
      if (marker === 'Formularly') {
        const baseline = data.readUInt16LE(11);
        let end = data.length;
        while (end > 13 && data[end - 1] === 0) end -= 1;
        const payload = data.subarray(13, end);
        comment = { baseline, payload, raw: data };
      }
    } else if (rtype === 27) {
      moves += 1;
      xs.push(buf.readInt32LE(pos + 8));
      ys.push(buf.readInt32LE(pos + 12));
    } else if (rtype === 54) {
      lines += 1;
      xs.push(buf.readInt32LE(pos + 8));
      ys.push(buf.readInt32LE(pos + 12));
    } else if (rtype === 3 || rtype === 4 || rtype === 5) {
      // EMR_POLYGON, EMR_POLYLINE, EMR_POLYBEZIERTO: bounds, point count, points.
      const count = buf.readUInt32LE(pos + 24);
      const points = (rsize - 28) / 8;
      const n = Math.min(count, points);
      for (let i = 0; i < n; i += 1) {
        xs.push(buf.readInt32LE(pos + 28 + i * 8));
        ys.push(buf.readInt32LE(pos + 28 + i * 8 + 4));
      }
      if (rtype === 3) { fills += 1; moves += 1; lines += Math.max(0, n - 1); }
      else { strokes += 1; moves += 1; lines += Math.max(0, n - 1); }
    } else if (rtype === 8) {
      // EMR_POLYPOLYGON: bounds, polygon count, total point count, counts, points.
      const polygons = buf.readUInt32LE(pos + 24);
      const total = buf.readUInt32LE(pos + 28);
      const pointsAt = pos + 32 + polygons * 4;
      for (let i = 0; i < total; i += 1) {
        xs.push(buf.readInt32LE(pointsAt + i * 8));
        ys.push(buf.readInt32LE(pointsAt + i * 8 + 4));
      }
      fills += polygons;
      moves += polygons;
      lines += Math.max(0, total - polygons);
    } else if (rtype === 62 || rtype === 63) fills += 1;
    else if (rtype === 64) strokes += 1;
    else if (rtype === 14) {
      eofAt = pos;
      count += 1;
      break;
    }
    pos += rsize;
    count += 1;
  }
  const maxObject = created.length ? Math.max(...created) : 0;
  return {
    length: buf.length, headerSize, bounds, frame, signature, version, bytes, records, handles,
    objectCount: created.length, maxObject,
    // MS-EMF 3.1.1.1: index 0 is reserved, so the table needs nHandles > max index.
    handlesCoverObjects: handles > maxObject,
    badSelects: selected.filter((index) => index === 0 || index >= handles || !created.includes(index)),
    descCount, descOffset, description: descBytes, comment, eofAt, count,
    fills, strokes, moves, lines, minX: Math.min(...xs), maxX: Math.max(...xs),
    minY: Math.min(...ys), maxY: Math.max(...ys),
  };
}

// ---------------------------------------------------------------------------
// Canonical JSON, hashes and payload checks
// ---------------------------------------------------------------------------

function canonicalJson(value) {
  if (value === null) return 'null';
  if (value === true) return 'true';
  if (value === false) return 'false';
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) throw new Error('non-finite number');
    if (Object.is(value, -0)) return '0';
    if (Number.isInteger(value)) return String(value);
    return JSON.stringify(value);
  }
  if (typeof value === 'string') return JSON.stringify(value);
  if (Array.isArray(value)) return '[' + value.map(canonicalJson).join(',') + ']';
  if (typeof value === 'object') {
    const keys = Object.keys(value).sort();
    return '{' + keys.map((k) => JSON.stringify(k) + ':' + canonicalJson(value[k])).join(',') + '}';
  }
  throw new Error('cannot canonicalise');
}

function sha256(data) {
  return createHash('sha256').update(data).digest('hex');
}

const PRESENTATION_NODE_KEYS = ['color'];
const PRESENTATION_PROP_KEYS = [
  'fill', 'stroke', 'border', 'color', 'size', 'font', 'opacity',
  'lineWidth', 'padding', 'background', 'alignMark',
];

function withoutPresentation(value) {
  if (Array.isArray(value)) return value.map(withoutPresentation);
  if (!value || typeof value !== 'object') return value;
  const out = {};
  for (const [key, item] of Object.entries(value)) {
    if (PRESENTATION_NODE_KEYS.includes(key)) continue;
    if (key === 'metadata') continue;
    if (key === 'props' && item && typeof item === 'object') {
      const kept = {};
      for (const [pk, pv] of Object.entries(item)) {
        if (!PRESENTATION_PROP_KEYS.includes(pk)) kept[pk] = withoutPresentation(pv);
      }
      if (Object.keys(kept).length) out[key] = kept;
      continue;
    }
    out[key] = withoutPresentation(item);
  }
  return out;
}

function presentationAttrs(node) {
  const attrs = {};
  for (const key of PRESENTATION_NODE_KEYS) if (node[key] != null) attrs[key] = node[key];
  if (node.props && typeof node.props === 'object') {
    for (const key of PRESENTATION_PROP_KEYS) {
      if (node.props[key] != null) attrs['props.' + key] = node.props[key];
    }
  }
  return attrs;
}

function walkPresentation(node, path, out) {
  if (Array.isArray(node)) {
    node.forEach((child, i) => walkPresentation(child, path ? `${path}.${i}` : String(i), out));
    return;
  }
  if (!node || typeof node !== 'object') return;
  const attrs = presentationAttrs(node);
  if (Object.keys(attrs).length) out.push({ path: path || 'root', attrs });
  for (const key of ['children', 'slots', 'rows']) {
    if (key in node) walkPresentation(node[key], path ? `${path}.${key}` : key, out);
  }
}

function formatProjection(ast, style, render) {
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

function roundHalfUp(value) {
  const v = Number(value);
  return v >= 0 ? Math.floor(v + 0.5) : -Math.floor(-v + 0.5);
}

function deriveRender(render) {
  const width = Number(render.width_pt);
  const height = Number(render.height_pt);
  const depth = Number(render.depth_pt);
  const dpi = Number.isInteger(Number(render.dpi)) && Number(render.dpi) > 0 ? Number(render.dpi) : 600;
  return {
    width_twips: roundHalfUp(width * 20),
    height_twips: roundHalfUp(height * 20),
    depth_twips: roundHalfUp(depth * 20),
    width_emu: roundHalfUp(width * 12700),
    height_emu: roundHalfUp(height * 12700),
    depth_emu: roundHalfUp(depth * 12700),
    baseline_half_points: (() => { const v = -roundHalfUp(depth * 2); return v === 0 ? 0 : v; })(),
    pixel_width: Math.max(1, roundHalfUp((width / 72) * dpi)),
    pixel_height: Math.max(1, roundHalfUp((height / 72) * dpi)),
  };
}

function checkPayload(checks, payload, rawBytes, label) {
  checks.ok(payload && typeof payload === 'object', `${label}: payload is an object`);
  checks.eq(payload.format, 'formularly-equation', `${label}: format`);
  checks.eq(payload.version, 1, `${label}: version`);
  checks.ok(/^eq_[0-9A-HJKMNP-TV-Z]{12}$/.test(String(payload.id || '')), `${label}: id shape`);
  checks.ok(Number.isInteger(payload.rev) && payload.rev >= 1, `${label}: rev positive`);
  checks.ok(['inline', 'display'].includes(payload.kind), `${label}: kind`);
  checks.ok(['editor', 'word', 'powerpoint', 'import', 'legacy-omml', 'clipboard', 'orphan'].includes(payload.source),
    `${label}: source`);
  checks.ok(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/.test(String(payload.created || '')), `${label}: created timestamp`);
  checks.eq(payload.updated, payload.created, `${label}: fixed timestamps`);
  checks.ok(payload.ast && payload.ast.type === 'math', `${label}: AST root`);
  checks.eq(payload.ast.style, payload.kind, `${label}: AST style matches kind`);
  checks.ok(typeof payload.latex === 'string' && payload.latex.length > 0, `${label}: latex text`);
  const render = payload.render || {};
  for (const key of ['width_pt', 'height_pt', 'depth_pt', 'font_size_pt']) {
    checks.ok(typeof render[key] === 'number' && render[key] >= 0, `${label}: render.${key}`);
  }
  checks.ok(render.width_pt > 0 && render.height_pt > 0, `${label}: positive size`);
  checks.ok(render.depth_pt <= render.height_pt + 1e-6, `${label}: depth within height`);
  const derived = deriveRender(render);
  for (const [key, want] of Object.entries(derived)) {
    checks.eq(render[key], want, `${label}: render.${key} derived`);
  }
  const media = render.media || {};
  const mediaKeys = Object.keys(media);
  checks.ok(mediaKeys.length === 1 && mediaKeys[0] === 'emf', `${label}: EMF is the declared preview`);
  checks.ok(/^(word|ppt)\/media\/eqe_eq_[0-9A-HJKMNP-TV-Z]{12}\.emf$/.test(media.emf || ''),
    `${label}: media part name`, String(media.emf));
  const hashes = payload.hashes || {};
  const astHash = sha256(canonicalJson(payload.ast));
  const semanticHash = sha256(canonicalJson(withoutPresentation(payload.ast)));
  const formatHash = sha256(canonicalJson(formatProjection(payload.ast, payload.style || {}, render)));
  const body = { ...payload, hashes: { ...hashes } };
  delete body.hashes.payload;
  const payloadHash = sha256(canonicalJson(body));
  checks.eq(hashes.ast, astHash, `${label}: hashes.ast`);
  checks.eq(hashes.semantic, semanticHash, `${label}: hashes.semantic`);
  checks.eq(hashes.format, formatHash, `${label}: hashes.format`);
  checks.eq(hashes.payload, payloadHash, `${label}: hashes.payload`);
  const canonical = Buffer.from(canonicalJson(payload), 'utf8');
  checks.ok(canonical.equals(rawBytes), `${label}: stored bytes are canonical JSON`);
  return { derived, mediaPart: media.emf };
}

// ---------------------------------------------------------------------------
// OPC package checks shared by docx and pptx
// ---------------------------------------------------------------------------

function checkOpcBasics(checks, zip, kind) {
  const names = [...zip.entries.keys()];
  checks.ok(zip.entries.has('[Content_Types].xml'), `${kind}: content types part`);
  checks.ok(zip.entries.has('_rels/.rels'), `${kind}: root relationships`);
  const fixedDate = (2026 - 1980) * 512 + (1 << 5) + 2;
  const fixedTime = (3 << 11) | (4 << 5) | (6 >> 1);
  let fixedTimestamps = true;
  for (const name of names) {
    const e = zip.entries.get(name);
    if (e.dosDate !== fixedDate || e.dosTime !== fixedTime) fixedTimestamps = false;
  }
  checks.ok(fixedTimestamps, `${kind}: fixed zip timestamps`);
  checks.deep(names, [...names].sort(), `${kind}: entries sorted`);
  checks.ok(!names.some((n) => n.includes('__pycache__') || n.endsWith('.pyc') || n.endsWith('/')), `${kind}: no caches`);

  const ct = parseXml(zip.entries.get('[Content_Types].xml').data.toString('utf8'));
  const defaults = {};
  const overrides = {};
  for (const child of ct.children) {
    if (localName(child.tag) === 'Default') defaults[(attr(child, 'Extension') || '').toLowerCase()] = attr(child, 'ContentType');
    if (localName(child.tag) === 'Override') overrides[attr(child, 'PartName')] = attr(child, 'ContentType');
  }
  checks.eq(defaults.emf, 'image/x-emf', `${kind}: EMF content type default`);
  const contentTypeOf = (name) => overrides['/' + name] || defaults[name.split('.').pop().toLowerCase()];
  for (const name of names) {
    if (name === '[Content_Types].xml') continue;
    checks.ok(Boolean(contentTypeOf(name)), `${kind}: content type for ${name}`);
  }
  checks.ok(!overrides['/word/document.xml'] || overrides['/word/document.xml'].includes('wordprocessingml.document.main'),
    `${kind}: main document content type`);
  return { defaults, overrides, contentTypeOf };
}

function readRels(zip, relsPart) {
  if (!zip.entries.has(relsPart)) return new Map();
  const root = parseXml(zip.entries.get(relsPart).data.toString('utf8'));
  const map = new Map();
  for (const child of root.children) {
    if (localName(child.tag) !== 'Relationship') continue;
    map.set(attr(child, 'Id'), {
      type: attr(child, 'Type'),
      target: attr(child, 'Target'),
      mode: attr(child, 'TargetMode') || '',
    });
  }
  return map;
}

function resolveTarget(sourcePart, target) {
  if (target.startsWith('/')) return target.slice(1);
  const parts = sourcePart.split('/');
  parts.pop();
  for (const seg of target.split('/')) {
    if (seg === '..') parts.pop();
    else if (seg !== '.') parts.push(seg);
  }
  return parts.join('/');
}

function checkRelationships(checks, zip, kind, xmlParts) {
  for (const name of zip.entries.keys()) {
    if (!name.endsWith('.rels')) continue;
    const rels = readRels(zip, name);
    const source = name === '_rels/.rels' ? '' : name.replace(/_rels\/([^/]+)\.rels$/, '$1');
    for (const [rid, rel] of rels) {
      if (rel.mode === 'External') continue;
      const target = resolveTarget(source, rel.target);
      checks.ok(zip.entries.has(target), `${kind}: relationship ${name}#${rid} target exists`, target);
    }
    if (xmlParts.has(source)) {
      const used = new Set();
      walkXml(xmlParts.get(source), (el) => {
        for (const [k, v] of Object.entries(el.attrs)) {
          if (k.startsWith('r:')) used.add(v);
        }
      });
      const explicit = new Set(['image', 'oleObject', 'tags', 'hyperlink']);
      for (const [rid, rel] of rels) {
        const tail = String(rel.type).split('/').pop();
        if (explicit.has(tail)) {
          checks.ok(used.has(rid), `${kind}: relationship ${name}#${rid} is referenced by ${source}`);
        }
      }
      for (const rid of used) {
        checks.ok(rels.has(rid), `${kind}: ${source} references missing relationship ${rid}`);
      }
    }
  }
}

function checkStore(checks, zip, storePart, expectedPayloads, payloadBytesById, kind) {
  checks.ok(zip.entries.has(storePart), `${kind}: store part ${storePart}`);
  if (!zip.entries.has(storePart)) return;
  const root = parseXml(zip.entries.get(storePart).data.toString('utf8'));
  checks.eq(root.tag, 'feq:equations', `${kind}: store root element`);
  checks.eq(attr(root, 'xmlns:feq'), 'urn:formularly:equation:1', `${kind}: store namespace`);
  checks.eq(attr(root, 'version'), '1', `${kind}: store version`);
  checks.eq(attr(root, 'generator'), 'Formularly 0.4.1.0', `${kind}: store generator`);
  const records = childElements(root, 'feq:equation');
  checks.eq(records.length, expectedPayloads.length, `${kind}: store record count`);
  const seen = new Set();
  for (const rec of records) {
    const id = attr(rec, 'id');
    seen.add(id);
    const payload = expectedPayloads.find((p) => p.id === id);
    checks.ok(Boolean(payload), `${kind}: store record ${id} matches a fixture equation`);
    if (!payload) continue;
    checks.eq(attr(rec, 'rev'), String(payload.rev), `${kind}: store rev for ${id}`);
    checks.eq(attr(rec, 'kind'), payload.kind, `${kind}: store kind for ${id}`);
    checks.eq(attr(rec, 'source'), payload.source, `${kind}: store source for ${id}`);
    checks.eq(attr(rec, 'hash'), payload.hashes.payload, `${kind}: store hash for ${id}`);
    const payloadEl = findOne(rec, 'feq:payload');
    checks.ok(Boolean(payloadEl), `${kind}: store payload element for ${id}`);
    const raw = Buffer.from(textOf(payloadEl), 'utf8');
    checks.ok(raw.equals(payloadBytesById.get(id)), `${kind}: store payload bytes for ${id} are canonical`);
  }
  for (const payload of expectedPayloads) {
    checks.ok(seen.has(payload.id), `${kind}: store has record for ${payload.id}`);
  }
  const index = storePart.match(/item(\d+)\.xml$/)[1];
  const propsPart = `customXml/itemProps${index}.xml`;
  checks.ok(zip.entries.has(propsPart), `${kind}: store itemProps part`);
  if (zip.entries.has(propsPart)) {
    const props = parseXml(zip.entries.get(propsPart).data.toString('utf8'));
    checks.eq(localName(props.tag), 'datastoreItem', `${kind}: itemProps root`);
    checks.ok(/^\{[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}\}$/.test(attr(props, 'ds:itemID') || ''),
      `${kind}: itemProps itemID is a GUID`);
    const schemas = findAll(props, 'ds:schemaRef').map((el) => attr(el, 'ds:uri'));
    checks.ok(schemas.includes('urn:formularly:equation:1'), `${kind}: itemProps schemaRef`);
  }
  const relsPart = `customXml/_rels/item${index}.xml.rels`;
  const rels = readRels(zip, relsPart);
  checks.ok([...rels.values()].some((r) => r.target === `itemProps${index}.xml`), `${kind}: store has itemProps relationship`);
  const hostPart = kind === 'docx' ? 'word/document.xml' : 'ppt/presentation.xml';
  const hostRels = readRels(zip, hostPart.replace(/^([^/]+)\//, '$1/_rels/') + '.rels');
  checks.ok([...hostRels.values()].some((r) => r.target.endsWith(storePart)), `${kind}: store linked from ${hostPart}`);
}

function checkOleObject(checks, data, payload, kind, label) {
  const cfb = readCfb(data);
  checks.eq(clsidToString(cfb.rootClsid), '{14209B92-0A1B-571E-AF61-84383679BB38}', `${label}: root CLSID`);
  const names = [...cfb.streams.keys()].sort();
  for (const need of ['\x01CompObj', '\x01Ole', '\x03ObjInfo', 'Formularly Equation', 'Formularly Preview']) {
    checks.ok(cfb.streams.has(need), `${label}: stream ${JSON.stringify(need)} present`);
  }
  checks.eq(names.length, 5, `${label}: five streams`);
  const compobj = cfb.readStream('\x01CompObj');
  checks.ok(compobj.includes(Buffer.from('Formularly.Equation', 'latin1')), `${label}: CompObj ProgID`);
  checks.ok(compobj.includes(Buffer.from('Formularly Equation', 'latin1')), `${label}: CompObj user type`);
  checks.ok(compobj.includes(Buffer.from('Formularly Equation Data', 'latin1')), `${label}: CompObj clipboard format`);
  const oleStream = cfb.readStream('\x01Ole');
  checks.eq(oleStream.length, 20, `${label}: \\x01Ole is 20 bytes`);
  checks.eq(oleStream.readUInt32LE(4) & 1, 0, `${label}: embedded (not linked)`);
  checks.eq(cfb.readStream('\x03ObjInfo').length, 6, `${label}: \\x03ObjInfo is 6 bytes`);
  const equation = cfb.readStream('Formularly Equation');
  checks.ok(equation.equals(Buffer.from(canonicalJson(payload), 'utf8')), `${label}: equation stream is the canonical payload`);
  const preview = cfb.readStream('Formularly Preview');
  return { preview, equation, cfb };
}

// ---------------------------------------------------------------------------
// Word document checks
// ---------------------------------------------------------------------------

function checkDocx(checks, folder) {
  const path = join(folder, 'own-equations.docx');
  checks.ok(existsSync(path), 'docx: own-equations.docx exists');
  if (!existsSync(path)) return 0;
  const zip = readZip(readFileSync(path));
  const opc = checkOpcBasics(checks, zip, 'docx');
  const xmlParts = new Map();
  for (const [name, entry] of zip.entries) {
    if (name.endsWith('.xml') || name.endsWith('.rels')) {
      xmlParts.set(name, parseXml(entry.data.toString('utf8')));
    }
  }
  checkRelationships(checks, zip, 'docx', xmlParts);

  const doc = xmlParts.get('word/document.xml');
  checks.ok(Boolean(doc), 'docx: document.xml parses');
  const settings = xmlParts.get('word/settings.xml');
  const compat = findAll(settings, 'w:compatSetting').find((el) => attr(el, 'w:name') === 'compatibilityMode');
  checks.eq(attr(compat, 'w:val'), '15', 'docx: compatibilityMode 15');
  checks.eq(findAll(doc, 'm:oMath').length + findAll(doc, 'm:oMathPara').length, 0, 'docx: no OMML');
  checks.eq(findAll(doc, 'w:sdt').length, 0, 'docx: no content controls');
  checks.eq(findAll(doc, 'w:tbl').length, 0, 'docx: no tables');
  checks.eq(findAll(doc, 'w:lock').length, 0, 'docx: no locks');

  const objects = findAll(doc, 'w:object');
  checks.eq(objects.length, EXPECTED.docx.length, 'docx: one w:object per equation');
  const payloads = [];
  const payloadBytesById = new Map();
  const emfBytesById = new Map();

  // Walk objects in document order and match against the expected list.
  const rels = readRels(zip, 'word/_rels/document.xml.rels');
  const docPr = findAll(doc, 'wp:docPr');
  checks.eq(docPr.length, 0, 'docx: no DrawingML pictures (own equations are OLE objects)');
  const seenShapeIds = new Set();
  const seenObjectIds = new Set();
  for (let idx = 0; idx < objects.length; idx++) {
    const obj = objects[idx];
    const expected = EXPECTED.docx[idx];
    if (!expected) continue;
    const label = `docx: ${expected.id}`;
    const ole = findOne(obj, 'o:OLEObject');
    checks.ok(Boolean(ole), `${label}: OLEObject present`);
    const progId = attr(ole, 'ProgID');
    checks.eq(progId, 'Formularly.Equation', `${label}: ProgID`);
    const shape = findOne(obj, 'v:shape');
    const shapeId = attr(shape, 'id');
    checks.eq(attr(ole, 'ShapeID'), shapeId, `${label}: OLEObject ShapeID matches v:shape`);
    checks.ok(!seenShapeIds.has(shapeId), `${label}: shape id unique`);
    seenShapeIds.add(shapeId);
    const objectId = attr(ole, 'ObjectID');
    checks.ok(/^_\d+$/.test(objectId || ''), `${label}: ObjectID shape`);
    checks.ok(!seenObjectIds.has(objectId), `${label}: ObjectID unique`);
    seenObjectIds.add(objectId);
    checks.eq(attr(ole, 'Type'), 'Embed', `${label}: embedded object`);
    checks.eq(attr(ole, 'DrawAspect'), 'Content', `${label}: DrawAspect Content`);
    const imagedata = findOne(obj, 'v:imagedata');
    checks.ok(Boolean(imagedata), `${label}: VML imagedata present`);
    const imageRid = attr(imagedata, 'r:id');
    const oleRid = attr(ole, 'r:id');
    const imageRel = rels.get(imageRid);
    const oleRel = rels.get(oleRid);
    checks.ok(imageRel && imageRel.type.endsWith('/image'), `${label}: image relationship`);
    checks.ok(oleRel && oleRel.type.endsWith('/oleObject'), `${label}: oleObject relationship`);
    const imagePart = imageRel ? resolveTarget('word/document.xml', imageRel.target) : '';
    const olePart = oleRel ? resolveTarget('word/document.xml', oleRel.target) : '';
    checks.eq(imagePart, `word/media/eqe_${expected.id}.emf`, `${label}: preview part name`);
    checks.eq(olePart, `word/embeddings/eqe_${expected.id}.bin`, `${label}: embedding part name`);
    checks.ok(zip.entries.has(imagePart), `${label}: preview part exists`);
    checks.ok(zip.entries.has(olePart), `${label}: embedding part exists`);
    checks.eq(opc.contentTypeOf(olePart), 'application/vnd.openxmlformats-officedocument.oleObject',
      `${label}: embedding content type`);
    if (!zip.entries.has(imagePart) || !zip.entries.has(olePart)) continue;
    const emfRaw = zip.entries.get(imagePart).data;
    emfBytesById.set(expected.id, emfRaw);
    const emf = parseEmf(emfRaw);
    checks.eq(emf.signature, 0x464d4520, `${label}: EMF signature`);
    checks.eq(emf.version, 0x10000, `${label}: EMF version`);
    checks.eq(emf.bytes, emfRaw.length, `${label}: EMF byte count`);
    checks.eq(emf.records, emf.count, `${label}: EMF record count`);
    checks.ok(emf.eofAt >= 0 && emf.eofAt + 20 === emfRaw.length, `${label}: EMF ends with EMR_EOF`);
    checks.ok(emf.handlesCoverObjects, `${label}: EMF header handle count covers every object (${emf.handles} handles, highest object ${emf.maxObject})`);
    checks.eq(emf.badSelects.join(','), '', `${label}: EMF selects only created objects inside the handle table`);
    checks.ok(emf.description === '' || emf.description === 'Formularly equation', `${label}: EMF description`);
    checks.ok(emf.fills > 0 && emf.moves > 0 && emf.lines > 0, `${label}: EMF draws outlines`);
    checks.ok(emf.comment, `${label}: EMF Formularly comment record`);
    const oleData = zip.entries.get(olePart).data;
    const cfb = readCfb(oleData);
    const equationBytes = cfb.readStream('Formularly Equation');
    const payload = JSON.parse(equationBytes.toString('utf8'));
    payloads.push(payload);
    payloadBytesById.set(expected.id, equationBytes);
    checks.eq(payload.id, expected.id, `${label}: payload id`);
    checks.eq(payload.rev, expected.rev, `${label}: payload rev`);
    checks.eq(payload.kind, expected.kind, `${label}: payload kind`);
    const info = checkPayload(checks, payload, equationBytes, label);
    checks.eq(info.mediaPart, imagePart, `${label}: render.media points at the preview part`);
    checks.eq(clsidToString(cfb.rootClsid), '{14209B92-0A1B-571E-AF61-84383679BB38}', `${label}: OLE root CLSID`);
    const compobj = cfb.readStream('\x01CompObj');
    checks.ok(compobj.includes(Buffer.from('Formularly.Equation', 'latin1')), `${label}: CompObj ProgID`);
    checks.eq(cfb.readStream('\x01Ole').length, 20, `${label}: OLE stream size`);
    checks.eq(cfb.readStream('\x03ObjInfo').length, 6, `${label}: ObjInfo stream size`);
    checks.eq([...cfb.streams.keys()].length, 5, `${label}: five OLE streams`);
    checks.ok(cfb.readStream('Formularly Preview').equals(emfRaw), `${label}: preview stream equals the EMF part`);
    checks.ok(emf.comment && emf.comment.payload.equals(equationBytes), `${label}: EMF comment payload equals the OLE stream`);
    const baseline16 = roundHalfUp(Number(payload.render.depth_pt) * 16);
    checks.eq(emf.comment ? emf.comment.baseline : null, baseline16, `${label}: EMF baseline record in 1/16 pt`);
    // VML geometry must agree with the payload.
    const style = attr(shape, 'style') || '';
    const wm = /width:([\d.]+)pt/.exec(style);
    const hm = /height:([\d.]+)pt/.exec(style);
    checks.ok(wm && Math.abs(parseFloat(wm[1]) - payload.render.width_pt) <= 0.01, `${label}: VML width matches render`);
    checks.ok(hm && Math.abs(parseFloat(hm[1]) - payload.render.height_pt) <= 0.01, `${label}: VML height matches render`);
    checks.eq(Number(attr(obj, 'w:dxaOrig')), payload.render.width_twips, `${label}: w:dxaOrig is width_twips`);
    checks.eq(Number(attr(obj, 'w:dyaOrig')), payload.render.height_twips, `${label}: w:dyaOrig is height_twips`);
    // EMF frame aspect versus render size.
    const frameW = emf.frame[2] - emf.frame[0];
    const frameH = emf.frame[3] - emf.frame[1];
    const aspect = (payload.render.width_pt / payload.render.height_pt);
    checks.ok(Math.abs(frameW / frameH - aspect) < 0.01 * aspect, `${label}: EMF frame aspect matches render`);
    checks.ok(emf.maxX <= roundHalfUp(payload.render.width_pt * 100) + 250 && emf.minX >= -250,
      `${label}: EMF outlines inside the logical width`);
    checks.ok(emf.maxY <= roundHalfUp(payload.render.height_pt * 100) + 250 && emf.minY >= -250,
      `${label}: EMF outlines inside the logical height`);
    // Alt text on the VML shape.
    checks.ok((attr(shape, 'alt') || '').includes(expected.id), `${label}: VML alt text names the equation`);
  }

  // Paragraph layout: centred display paragraphs and numbered tab paragraphs.
  const paragraphs = findAll(doc, 'w:p');
  const paragraphsWithObject = paragraphs.filter((p) => findAll(p, 'w:object').length > 0);
  checks.eq(paragraphsWithObject.length, EXPECTED.docx.length, 'docx: one paragraph per equation');
  let centred = 0;
  let numbered = 0;
  const cachedNumbers = [];
  const bookmarks = new Set();
  for (const p of paragraphsWithObject) {
    const objs = findAll(p, 'w:object');
    const ole = objs.length ? findOne(objs[0], 'o:OLEObject') : null;
    const rid = ole ? attr(ole, 'r:id') : '';
    const rel = rid ? rels.get(rid) : null;
    const part = rel ? resolveTarget('word/document.xml', rel.target) : '';
    const id = /eqe_(eq_[0-9A-Z]+)\.bin$/.exec(part);
    const expected = EXPECTED.docx.find((e) => id && e.id === id[1]);
    checks.ok(Boolean(expected), `docx: paragraph equation identity (${part})`);
    if (!expected) continue;
    const jc = findOne(p, 'w:jc');
    const instr = findAll(p, 'w:instrText').map((el) => textOf(el)).join(' ');
    if (expected.kind === 'inline') {
      const positionEl = findOne(p, 'w:position');
      const payload = payloads.find((pl) => pl.id === expected.id);
      checks.ok(Boolean(positionEl), `docx: inline ${expected.id} carries w:position`);
      if (positionEl && payload) {
        checks.eq(Number(attr(positionEl, 'w:val')), payload.render.baseline_half_points,
          `docx: inline ${expected.id} w:position equals baseline_half_points`);
        checks.ok(Number(attr(positionEl, 'w:val')) < 0, `docx: inline ${expected.id} lowers the run`);
      }
      checks.eq(instr, '', `docx: inline ${expected.id} has no SEQ field`);
      checks.ok(findAll(p, 'w:t').some((t) => textOf(t).includes('The roots of a quadratic equation are')),
        `docx: inline ${expected.id} sits inside its sentence`);
    } else if (expected.number) {
      numbered += 1;
      const tabs = findAll(p, 'w:tab');
      const stops = findAll(p, 'w:tab').filter((t) => attr(t, 'w:val'));
      checks.ok(stops.some((t) => attr(t, 'w:val') === 'center' && attr(t, 'w:pos') === '4320'),
        `docx: numbered ${expected.id} centre tab at 4320`);
      checks.ok(stops.some((t) => attr(t, 'w:val') === 'right' && attr(t, 'w:pos') === '8640'),
        `docx: numbered ${expected.id} right tab at 8640`);
      checks.ok(tabs.length >= 2, `docx: numbered ${expected.id} uses tab runs`);
      checks.ok(/SEQ\s+Equation/.test(instr), `docx: numbered ${expected.id} has a SEQ Equation field`);
      const bookmarkName = 'meqnum_' + expected.id.slice(3);
      const bm = findAll(p, 'w:bookmarkStart').map((b) => attr(b, 'w:name'));
      checks.ok(bm.includes(bookmarkName), `docx: numbered ${expected.id} bookmark ${bookmarkName}`);
      bookmarks.add(bookmarkName);
      const cached = findAll(p, 'w:t').map((t) => textOf(t)).filter((t) => /^\d+$/.test(t));
      checks.eq(cached[0], String(expected.number), `docx: numbered ${expected.id} cached value`);
      cachedNumbers.push(Number(cached[0]));
      const payload = payloads.find((pl) => pl.id === expected.id);
      const positionEl = findOne(p, 'w:position');
      checks.ok(Boolean(positionEl), `docx: numbered ${expected.id} lowers the equation run`);
      if (positionEl && payload) {
        checks.eq(Number(attr(positionEl, 'w:val')), payload.render.baseline_half_points,
          `docx: numbered ${expected.id} w:position equals baseline_half_points`);
        checks.ok(Number(attr(positionEl, 'w:val')) < 0, `docx: numbered ${expected.id} lowers the run`);
      }
      checks.eq(payload && payload.numbering && payload.numbering.value, expected.number,
        `docx: payload numbering.value for ${expected.id}`);
      checks.eq(payload && payload.numbering && payload.numbering.bookmark, bookmarkName,
        `docx: payload numbering.bookmark for ${expected.id}`);
      checks.eq(payload && payload.numbering && payload.numbering.seq_name, 'Equation',
        `docx: payload numbering.seq_name for ${expected.id}`);
      checks.eq(payload && payload.numbering && payload.numbering.template, '({n})',
        `docx: payload numbering.template for ${expected.id}`);
    } else {
      centred += 1;
      checks.eq(attr(jc, 'w:val'), 'center', `docx: display ${expected.id} is centred`);
      checks.eq(instr, '', `docx: display ${expected.id} has no SEQ field`);
      checks.eq(findAll(p, 'w:bookmarkStart').length, 0, `docx: display ${expected.id} has no number bookmark`);
    }
  }
  checks.eq(numbered, 2, 'docx: two numbered display equations');
  checks.eq(centred, 3, 'docx: three centred unnumbered display equations');
  checks.deep(cachedNumbers, [1, 2], 'docx: cached equation numbers are sequential');
  // Cross-reference paragraph: REF fields pointing at both bookmarks with cached digits.
  const refInstr = findAll(doc, 'w:instrText').map((el) => textOf(el)).filter((t) => /^\s*REF\s+/.test(t));
  checks.eq(refInstr.length, 2, 'docx: two REF cross-reference fields');
  checks.ok(refInstr.some((t) => t.includes('meqnum_REJY7PG2YEYB')), 'docx: REF to the Basel sum bookmark');
  checks.ok(refInstr.some((t) => t.includes('meqnum_MPAVWF2SZ3CW')), 'docx: REF to the matrix bookmark');
  const fldChars = findAll(doc, 'w:fldChar').map((el) => attr(el, 'w:fldCharType'));
  checks.eq(fldChars.filter((t) => t === 'begin').length, fldChars.filter((t) => t === 'end').length,
    'docx: balanced field characters');
  checks.eq(fldChars.filter((t) => t === 'separate').length, fldChars.filter((t) => t === 'begin').length,
    'docx: every field has a cached separate part');
  const bmStarts = findAll(doc, 'w:bookmarkStart');
  const bmEnds = findAll(doc, 'w:bookmarkEnd');
  checks.eq(bmStarts.length, bmEnds.length, 'docx: balanced bookmarks');
  const bmIds = bmStarts.map((b) => attr(b, 'w:id'));
  checks.eq(new Set(bmIds).size, bmIds.length, 'docx: unique bookmark ids');
  checks.ok(findAll(doc, 'w:t').some((t) => textOf(t).includes('The roots of a quadratic equation are')),
    'docx: inline sentence text');
  checks.ok(findAll(doc, 'w:t').some((t) => textOf(t).includes('The Basel sum is equation')),
    'docx: cross-reference sentence text');

  checkStore(checks, zip, 'customXml/item2.xml', payloads, payloadBytesById, 'docx');
  // Global: every media/embedding part is used.
  for (const name of zip.entries.keys()) {
    if (name.startsWith('word/media/')) {
      checks.ok([...emfBytesById.values()].length >= 1 &&
        EXPECTED.docx.some((e) => name.endsWith(`eqe_${e.id}.emf`)), `docx: media part ${name} belongs to an equation`);
    }
    if (name.startsWith('word/embeddings/')) {
      checks.ok(EXPECTED.docx.some((e) => name.endsWith(`eqe_${e.id}.bin`)), `docx: embedding part ${name} belongs to an equation`);
    }
  }
  return payloads.length;
}

// ---------------------------------------------------------------------------
// PowerPoint checks
// ---------------------------------------------------------------------------

function checkPptx(checks, folder) {
  const path = join(folder, 'own-equations.pptx');
  checks.ok(existsSync(path), 'pptx: own-equations.pptx exists');
  if (!existsSync(path)) return 0;
  const zip = readZip(readFileSync(path));
  const opc = checkOpcBasics(checks, zip, 'pptx');
  const xmlParts = new Map();
  for (const [name, entry] of zip.entries) {
    if (name.endsWith('.xml') || name.endsWith('.rels')) {
      xmlParts.set(name, parseXml(entry.data.toString('utf8')));
    }
  }
  checkRelationships(checks, zip, 'pptx', xmlParts);

  const pres = xmlParts.get('ppt/presentation.xml');
  const sldIds = findAll(pres, 'p:sldId');
  checks.eq(sldIds.length, 7, 'pptx: seven slides (title + six equations)');
  const presRels = readRels(zip, 'ppt/_rels/presentation.xml.rels');
  const slideParts = [];
  for (const sld of sldIds) {
    const rel = presRels.get(attr(sld, 'r:id'));
    checks.ok(Boolean(rel), 'pptx: slide relationship resolves');
    if (rel) slideParts.push(resolveTarget('ppt/presentation.xml', rel.target));
  }
  checks.deep(slideParts, [1, 2, 3, 4, 5, 6, 7].map((n) => `ppt/slides/slide${n}.xml`), 'pptx: slide order');
  for (const part of slideParts) {
    checks.ok(zip.entries.has(part), `pptx: slide part ${part} exists`);
    checks.eq(opc.contentTypeOf(part), 'application/vnd.openxmlformats-officedocument.presentationml.slide+xml',
      `pptx: content type for ${part}`);
  }
  // Title slide: text only.
  const titleSlide = xmlParts.get('ppt/slides/slide1.xml');
  checks.eq(findAll(titleSlide, 'p:graphicFrame').length, 0, 'pptx: title slide has no equation frame');
  checks.ok(findAll(titleSlide, 'a:t').some((t) => textOf(t).includes('Formularly equation samples')),
    'pptx: title slide text');

  const payloads = [];
  const payloadBytesById = new Map();
  for (let i = 0; i < EXPECTED.pptx.length; i++) {
    const expected = EXPECTED.pptx[i];
    const slidePart = slideParts[i + 1];
    const slide = xmlParts.get(slidePart);
    const label = `pptx: ${expected.id}`;
    if (!slide) { checks.ok(false, `${label}: slide parses`); continue; }
    checks.eq(findAll(slide, 'a14:m').length + findAll(slide, 'm:oMath').length, 0, `${label}: no OMML`);
    checks.eq(findAll(slide, 'w:sdt').length, 0, `${label}: no content controls`);
    const frames = findAll(slide, 'p:graphicFrame');
    checks.eq(frames.length, 1, `${label}: one graphic frame on the slide`);
    const frame = frames[0];
    if (!frame) continue;
    const cnv = findOne(frame, 'p:cNvPr');
    checks.eq(attr(cnv, 'name'), `Formularly Equation ${expected.id}`, `${label}: shape name`);
    checks.ok((attr(cnv, 'descr') || '').includes(expected.id), `${label}: alt text names the equation`);
    const xfrm = childElements(frame, 'p:xfrm')[0];
    const ext = xfrm ? childElements(xfrm, 'a:ext')[0] : null;
    const off = xfrm ? childElements(xfrm, 'a:off')[0] : null;
    checks.ok(Boolean(ext && off), `${label}: frame transform present`);
    const cx = ext ? Number(attr(ext, 'cx')) : 0;
    const cy = ext ? Number(attr(ext, 'cy')) : 0;
    const ac = findAll(frame, 'mc:AlternateContent');
    checks.eq(ac.length, 1, `${label}: mc:AlternateContent present`);
    const choice = ac[0] ? childElements(ac[0], 'mc:Choice')[0] : null;
    const fallback = ac[0] ? childElements(ac[0], 'mc:Fallback')[0] : null;
    checks.ok(Boolean(choice && fallback), `${label}: Choice and Fallback`);
    checks.eq(choice ? attr(choice, 'Requires') : null, 'v', `${label}: Choice requires v`);
    const oleChoice = choice ? findOne(choice, 'p:oleObj') : null;
    const oleFallback = fallback ? findOne(fallback, 'p:oleObj') : null;
    checks.ok(Boolean(oleChoice && oleFallback), `${label}: p:oleObj in Choice and Fallback`);
    for (const [name, ole] of [['Choice', oleChoice], ['Fallback', oleFallback]]) {
      if (!ole) continue;
      checks.eq(attr(ole, 'progId'), 'Formularly.Equation', `${label}: ${name} progId`);
      checks.ok(Boolean(findOne(ole, 'p:embed')), `${label}: ${name} has p:embed`);
      checks.eq(Number(attr(ole, 'imgW')), cx, `${label}: ${name} imgW equals extent`);
      checks.eq(Number(attr(ole, 'imgH')), cy, `${label}: ${name} imgH equals extent`);
    }
    const fallbackPic = oleFallback ? findOne(oleFallback, 'p:pic') : null;
    checks.ok(Boolean(fallbackPic), `${label}: fallback p:pic`);
    const blip = fallbackPic ? findOne(fallbackPic, 'a:blip') : null;
    const slideRelPart = slidePart.replace('slides/', 'slides/_rels/') + '.rels';
    const srels = readRels(zip, slideRelPart);
    checks.ok([...srels.values()].some((r) => r.type.endsWith('/slideLayout')),
      `${label}: slide has a slide layout relationship`);
    const imageRel = blip ? srels.get(attr(blip, 'r:embed')) : null;
    const oleRel = oleChoice ? srels.get(attr(oleChoice, 'r:id')) : null;
    checks.ok(imageRel && imageRel.type.endsWith('/image'), `${label}: fallback picture relationship`);
    checks.ok(oleRel && oleRel.type.endsWith('/oleObject'), `${label}: oleObject relationship`);
    const imagePart = imageRel ? resolveTarget(slidePart, imageRel.target) : '';
    const olePart = oleRel ? resolveTarget(slidePart, oleRel.target) : '';
    checks.eq(imagePart, `ppt/media/eqe_${expected.id}.emf`, `${label}: preview part name`);
    checks.eq(olePart, `ppt/embeddings/eqe_${expected.id}.bin`, `${label}: embedding part name`);
    checks.eq(attr(oleFallback, 'r:id'), attr(oleChoice, 'r:id'), `${label}: Choice and Fallback share the object relationship`);
    checks.ok(zip.entries.has(imagePart) && zip.entries.has(olePart), `${label}: preview and embedding exist`);
    if (!zip.entries.has(imagePart) || !zip.entries.has(olePart)) continue;
    checks.eq(opc.contentTypeOf(olePart), 'application/vnd.openxmlformats-officedocument.oleObject',
      `${label}: embedding content type`);
    const emfRaw = zip.entries.get(imagePart).data;
    const emf = parseEmf(emfRaw);
    checks.eq(emf.signature, 0x464d4520, `${label}: EMF signature`);
    checks.eq(emf.bytes, emfRaw.length, `${label}: EMF byte count`);
    checks.eq(emf.records, emf.count, `${label}: EMF record count`);
    checks.ok(emf.eofAt >= 0 && emf.eofAt + 20 === emfRaw.length, `${label}: EMF ends with EMR_EOF`);
    checks.ok(emf.handlesCoverObjects, `${label}: EMF header handle count covers every object (${emf.handles} handles, highest object ${emf.maxObject})`);
    checks.eq(emf.badSelects.join(','), '', `${label}: EMF selects only created objects inside the handle table`);
    checks.ok(emf.comment, `${label}: EMF Formularly comment record`);
    // Tags part.
    const tagsRef = findOne(frame, 'p:tags');
    checks.ok(Boolean(tagsRef), `${label}: p:tags relationship`);
    const tagsRel = tagsRef ? srels.get(attr(tagsRef, 'r:id')) : null;
    checks.ok(tagsRel && tagsRel.type.endsWith('/tags'), `${label}: tags relationship`);
    const tagsPart = tagsRel ? resolveTarget(slidePart, tagsRel.target) : '';
    checks.ok(zip.entries.has(tagsPart), `${label}: tags part exists`);
    checks.eq(opc.contentTypeOf(tagsPart), 'application/vnd.openxmlformats-officedocument.presentationml.tags+xml',
      `${label}: tags content type`);
    const tagRoot = xmlParts.get(tagsPart);
    checks.eq(tagRoot ? localName(tagRoot.tag) : '', 'tagLst', `${label}: tags part root`);
    const tags = {};
    for (const t of findAll(tagRoot, 'p:tag')) tags[attr(t, 'name')] = attr(t, 'val');
    // Payload from the embedding and preview carriers.
    const cfb = readCfb(zip.entries.get(olePart).data);
    const equationBytes = cfb.readStream('Formularly Equation');
    const payload = JSON.parse(equationBytes.toString('utf8'));
    payloads.push(payload);
    payloadBytesById.set(expected.id, equationBytes);
    checks.eq(payload.id, expected.id, `${label}: payload id`);
    checks.eq(payload.rev, expected.rev, `${label}: payload rev`);
    checks.eq(payload.kind, expected.kind, `${label}: payload kind`);
    const info = checkPayload(checks, payload, equationBytes, label);
    checks.eq(info.mediaPart, imagePart, `${label}: render.media points at the preview part`);
    checks.eq(cx, payload.render.width_emu, `${label}: frame cx equals width_emu`);
    checks.eq(cy, payload.render.height_emu, `${label}: frame cy equals height_emu`);
    checks.eq(clsidToString(cfb.rootClsid), '{14209B92-0A1B-571E-AF61-84383679BB38}', `${label}: OLE root CLSID`);
    checks.ok(cfb.readStream('\x01CompObj').includes(Buffer.from('Formularly.Equation', 'latin1')), `${label}: CompObj ProgID`);
    checks.ok(cfb.readStream('Formularly Preview').equals(emfRaw), `${label}: preview stream equals the EMF part`);
    checks.ok(emf.comment && emf.comment.payload.equals(equationBytes), `${label}: EMF comment payload equals the OLE stream`);
    checks.eq(emf.comment ? emf.comment.baseline : null, roundHalfUp(Number(payload.render.depth_pt) * 16),
      `${label}: EMF baseline record`);
    checks.eq(tags.FEQ_ID, payload.id, `${label}: FEQ_ID tag`);
    checks.eq(tags.FEQ_REV, String(payload.rev), `${label}: FEQ_REV tag`);
    checks.eq(tags.FEQ_HASH, payload.hashes.payload, `${label}: FEQ_HASH tag`);
    checks.eq(tags.FEQ_KIND, payload.kind, `${label}: FEQ_KIND tag`);
    // Equation number text box "(n)".
    const texts = findAll(slide, 'a:t').map((t) => textOf(t));
    if (expected.number) {
      const numberBox = findAll(slide, 'p:sp').find((sp) => {
        const c = findOne(sp, 'p:cNvPr');
        return attr(c, 'name') === 'feqnum_' + expected.id.slice(3);
      });
      checks.ok(Boolean(numberBox), `${label}: number text box feqnum_${expected.id.slice(3)}`);
      const boxText = numberBox ? findAll(numberBox, 'a:t').map((t) => textOf(t)).join('') : '';
      checks.eq(boxText, `(${expected.number})`, `${label}: number text is (${expected.number})`);
      const nb = payload.numbering || {};
      checks.eq(nb.value, expected.number, `${label}: payload numbering.value`);
      checks.eq(nb.template, '({n})', `${label}: payload numbering.template`);
      checks.eq(nb.bookmark, 'meqnum_' + expected.id.slice(3), `${label}: payload numbering.bookmark`);
      checks.ok(!texts.includes(String(expected.number * 13 + (expected.number - 1))), `${label}: no stray number text`);
    } else {
      checks.ok(!findAll(slide, 'p:sp').some((sp) => {
        const c = findOne(sp, 'p:cNvPr');
        return (attr(c, 'name') || '').startsWith('feqnum_');
      }), `${label}: unnumbered slide has no number box`);
    }
  }
  checkStore(checks, zip, 'customXml/item2.xml', payloads, payloadBytesById, 'pptx');
  for (const name of zip.entries.keys()) {
    if (name.startsWith('ppt/media/')) {
      checks.ok(EXPECTED.pptx.some((e) => name === `ppt/media/eqe_${e.id}.emf`), `pptx: media part ${name} belongs to an equation`);
    }
    if (name.startsWith('ppt/embeddings/')) {
      checks.ok(EXPECTED.pptx.some((e) => name === `ppt/embeddings/eqe_${e.id}.bin`),
        `pptx: embedding part ${name} belongs to an equation`);
    }
    if (name.startsWith('ppt/tags/')) {
      checks.ok(/^ppt\/tags\/tag[1-6]\.xml$/.test(name), `pptx: tags part ${name} in range`);
    }
  }
  return payloads.length;
}

// ---------------------------------------------------------------------------
// .eqe and link checks
// ---------------------------------------------------------------------------

async function loadJsParser() {
  for (const base of [HERE, ...ancestors(HERE)]) {
    const latex = join(base, 'app', 'js', 'core', 'latex.js');
    if (existsSync(latex)) {
      try {
        return await import(pathToFileURL(latex).href);
      } catch {
        return null;
      }
    }
  }
  return null;
}

function ancestors(dir) {
  const out = [];
  let cur = resolve(dir, '..');
  for (let i = 0; i < 12; i++) {
    out.push(cur);
    const next = resolve(cur, '..');
    if (next === cur) break;
    cur = next;
  }
  return out;
}

async function checkEqe(checks, folder) {
  const parser = await loadJsParser();
  checks.ok(Boolean(parser), 'eqe: JavaScript parser available for AST cross-check');
  let checked = 0;
  for (const name of EXPECTED.eqe) {
    const path = join(folder, name);
    if (!checks.ok(existsSync(path), `eqe: ${name} exists`)) continue;
    const raw = readFileSync(path, 'utf8');
    checks.ok(raw.endsWith('\n'), `eqe: ${name} ends with newline`);
    checks.ok(!raw.includes('\r'), `eqe: ${name} uses LF line endings`);
    let doc;
    try {
      doc = JSON.parse(raw);
    } catch (err) {
      checks.ok(false, `eqe: ${name} is valid JSON`, String(err));
      continue;
    }
    checks.eq(doc.format, 'equation-editor', `eqe: ${name} format`);
    checks.eq(doc.version, 1, `eqe: ${name} version`);
    checks.ok(typeof doc.title === 'string' && doc.title.length > 0, `eqe: ${name} title`);
    checks.ok(typeof doc.description === 'string' && doc.description.length > 0, `eqe: ${name} description`);
    checks.ok(typeof doc.latex === 'string' && doc.latex.length > 0, `eqe: ${name} latex`);
    checks.ok(doc.ast && doc.ast.type === 'math' && doc.ast.version === 1, `eqe: ${name} AST root`);
    checks.eq(doc.ast && doc.ast.style, 'display', `eqe: ${name} AST is display style`);
    checks.ok(Array.isArray(doc.ast && doc.ast.children) && doc.ast.children.length > 0, `eqe: ${name} AST children`);
    checks.ok(Object.keys(doc).sort().join(',') === 'ast,description,format,latex,title,version',
      `eqe: ${name} has only the documented fields`, Object.keys(doc).sort().join(','));
    if (parser) {
      try {
        const parsed = parser.parseLatex(doc.latex, { style: 'display' });
        const strip = (v) => {
          if (Array.isArray(v)) return v.map(strip);
          if (!v || typeof v !== 'object') return v;
          const out = {};
          for (const [k, item] of Object.entries(v)) {
            if (k === 'props' && v.template === 'chem-equation' && item && typeof item === 'object') {
              const copy = { ...item };
              delete copy.source;
              out[k] = strip(copy);
              continue;
            }
            out[k] = strip(item);
          }
          return out;
        };
        checks.deep(strip(parsed.doc), strip(doc.ast), `eqe: ${name} AST equals the parser output`);
        checks.eq(parser.toLatex(parsed.doc), doc.latex, `eqe: ${name} latex is the canonical linearisation`);
      } catch (err) {
        checks.ok(false, `eqe: ${name} parses with the engine`, String(err));
      }
    }
    checked += 1;
  }
  return checked;
}

function checkLinks(checks, folder) {
  const path = join(folder, 'links.json');
  checks.ok(existsSync(path), 'links: links.json exists');
  if (!existsSync(path)) return 0;
  const doc = JSON.parse(readFileSync(path, 'utf8'));
  checks.eq(doc.format, 'formularly-links', 'links: format');
  checks.eq(doc.version, 1, 'links: version');
  checks.eq(doc.cases.length, EXPECTED.links, 'links: case count');
  const placeholders = doc.placeholders || {};
  const allowedParams = new Set(['file', 'path', 'mode', 'title', 'origin', 'id']);
  let valid = 0;
  let refused = 0;
  let documented = 0;
  for (const c of doc.cases) {
    checks.ok(typeof c.name === 'string' && c.name.length > 0, 'links: case name');
    checks.ok(typeof c.url === 'string' && c.url.length > 0, `links: ${c.name} address`);
    checks.ok(typeof c.expected === 'string' && c.expected.length > 0, `links: ${c.name} expected result`);
    const tokenToKey = {
      FILE_QUADRATIC: 'quadratic', FILE_GAUSSIAN: 'gaussian', FILE_MATRIX: 'matrix',
      FILE_SPACED: 'spaced', FILE_URL_GAUSSIAN: 'gaussian', MISSING_FILE: 'missing',
      FILE_UNSUPPORTED: 'unsupported',
    };
    for (const m of c.url.matchAll(/\{([A-Z_]+)\}/g)) {
      checks.ok(Object.prototype.hasOwnProperty.call(tokenToKey, m[1]), `links: ${c.name} placeholder ${m[1]} known`);
      checks.ok(tokenToKey[m[1]] && Object.prototype.hasOwnProperty.call(placeholders, tokenToKey[m[1]]),
        `links: ${c.name} placeholder ${m[1]} mapped`);
    }
    if (c.valid === null) {
      documented += 1;
      checks.eq(c.url, 'formularly://new', 'links: documented new-editor case');
      continue;
    }
    if (c.valid) {
      valid += 1;
      checks.ok(c.url.startsWith('formularly://'), `links: ${c.name} scheme`);
      const rest = c.url.slice('formularly://'.length);
      const action = rest.split('?')[0].split('/')[0];
      checks.ok(['edit', 'open'].includes(action), `links: ${c.name} action`, action);
      checks.eq(action, c.action, `links: ${c.name} action matches expectation`);
      const query = rest.includes('?') ? rest.slice(rest.indexOf('?') + 1) : '';
      checks.ok(!query.includes('#'), `links: ${c.name} has no fragment`);
      const params = new URLSearchParams(query);
      for (const key of params.keys()) {
        checks.ok(allowedParams.has(key), `links: ${c.name} parameter ${key}`);
      }
      checks.ok(params.has('file') !== params.has('path'), `links: ${c.name} has exactly one of file/path`);
      const mode = params.get('mode') || 'panel';
      checks.eq(mode, c.mode, `links: ${c.name} mode`);
      checks.ok(['panel', 'window'].includes(mode), `links: ${c.name} mode allowed`);
      if (params.has('origin')) checks.ok(/^[A-Za-z0-9_.-]{1,40}$/.test(params.get('origin')), `links: ${c.name} origin`);
      if (params.has('title')) {
        checks.ok(params.get('title').length <= 200, `links: ${c.name} title length`);
        if (c.title) checks.eq(params.get('title'), c.title, `links: ${c.name} decoded title`);
      }
      if (params.has('id')) checks.ok(/^[0-9a-f]{32}$/.test(params.get('id')), `links: ${c.name} request id`);
      const fileValue = params.get('file') || params.get('path');
      checks.ok(Boolean(fileValue) && (fileValue.startsWith('{FILE_') || fileValue.startsWith('file://{FILE_')),
        `links: ${c.name} uses a documented file placeholder`, String(fileValue));
    } else {
      refused += 1;
      checks.ok(typeof c.error === 'string' && c.error.length > 0, `links: ${c.name} error code`);
    }
    checks.ok(!/(?:file|path)=(?:%2F|%5C|\/|[A-Za-z]:|file:)|\/workspace\//.test(c.url), `links: ${c.name} has no checkout path`);
  }
  checks.eq(valid, 5, 'links: five valid link cases');
  checks.eq(refused, 11, 'links: eleven refused link cases');
  checks.eq(documented, 1, 'links: one documented shortcut case');
  const md = existsSync(join(folder, 'links.md')) ? readFileSync(join(folder, 'links.md'), 'utf8') : '';
  checks.ok(md.length > 0, 'links: links.md exists');
  checks.eq((md.match(/^\| [a-z][a-z0-9-]* \|/gm) || []).length, doc.cases.length, 'links: links.md lists every case');
  checks.ok(!/(?:formularly:\/\/[^|` ]*[?&](?:file|path)=(?:%2F|%5C|\/|[A-Za-z]:|file:))|\/workspace\//.test(md), 'links: links.md has no checkout path');
  const spaced = join(folder, 'spaced name + plus.eqe');
  checks.ok(existsSync(spaced), 'links: spaced-name copy exists');
  if (existsSync(spaced)) {
    checks.ok(statSync(spaced).size > 100, 'links: spaced-name copy is not empty');
  }
  return doc.cases.length;
}

// ---------------------------------------------------------------------------
// Entry points
// ---------------------------------------------------------------------------

export function validateDocxSection(folder = HERE) {
  const dir = resolve(folder);
  const checks = new Checks(dir);
  let n = 0;
  try { n = checkDocx(checks, dir); }
  catch (err) { checks.ok(false, 'docx: validation ran', String(err && err.stack ? err.stack : err)); }
  return { ok: checks.failed === 0, checks: checks.total, failed: checks.failed, failures: checks.failures, equations: n };
}

export function validatePptxSection(folder = HERE) {
  const dir = resolve(folder);
  const checks = new Checks(dir);
  let n = 0;
  try { n = checkPptx(checks, dir); }
  catch (err) { checks.ok(false, 'pptx: validation ran', String(err && err.stack ? err.stack : err)); }
  return { ok: checks.failed === 0, checks: checks.total, failed: checks.failed, failures: checks.failures, equations: n };
}

export async function validateEqeSection(folder = HERE) {
  const dir = resolve(folder);
  const checks = new Checks(dir);
  let n = 0;
  try { n = await checkEqe(checks, dir); }
  catch (err) { checks.ok(false, 'eqe: validation ran', String(err && err.stack ? err.stack : err)); }
  return { ok: checks.failed === 0, checks: checks.total, failed: checks.failed, failures: checks.failures, files: n };
}

export function validateLinksSection(folder = HERE) {
  const dir = resolve(folder);
  const checks = new Checks(dir);
  let n = 0;
  try { n = checkLinks(checks, dir); }
  catch (err) { checks.ok(false, 'links: validation ran', String(err && err.stack ? err.stack : err)); }
  return { ok: checks.failed === 0, checks: checks.total, failed: checks.failed, failures: checks.failures, cases: n };
}

export function validateFixtures(folder = HERE) {
  const dir = resolve(folder);
  const checks = new Checks(dir);
  const sections = {};
  try {
    sections.docx = checkDocx(checks, dir);
  } catch (err) {
    checks.ok(false, 'docx: validation ran', String(err && err.stack ? err.stack : err));
  }
  try {
    sections.pptx = checkPptx(checks, dir);
  } catch (err) {
    checks.ok(false, 'pptx: validation ran', String(err && err.stack ? err.stack : err));
  }
  return finish(checks, sections, dir);
}

export async function validateFixturesAsync(folder = HERE) {
  const dir = resolve(folder);
  const checks = new Checks(dir);
  const sections = {};
  try { sections.docx = checkDocx(checks, dir); }
  catch (err) { checks.ok(false, 'docx: validation ran', String(err && err.stack ? err.stack : err)); }
  try { sections.pptx = checkPptx(checks, dir); }
  catch (err) { checks.ok(false, 'pptx: validation ran', String(err && err.stack ? err.stack : err)); }
  try { sections.eqe = await checkEqe(checks, dir); }
  catch (err) { checks.ok(false, 'eqe: validation ran', String(err && err.stack ? err.stack : err)); }
  try { sections.links = checkLinks(checks, dir); }
  catch (err) { checks.ok(false, 'links: validation ran', String(err && err.stack ? err.stack : err)); }
  return finish(checks, sections, dir);
}

function finish(checks, sections, dir) {
  return {
    ok: checks.failed === 0,
    folder: dir,
    checks: checks.total,
    failed: checks.failed,
    failures: checks.failures,
    sections,
    files: readdirSync(dir).sort(),
  };
}

const isMain = process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (isMain) {
  const folder = process.argv[2] ? resolve(process.argv[2]) : HERE;
  const result = await validateFixturesAsync(folder);
  if (process.argv.includes('--json')) {
    process.stdout.write(JSON.stringify(result, null, 2) + '\n');
  } else {
    for (const failure of result.failures) console.log('FAIL ' + failure);
    console.log(`${result.ok ? 'PASS' : 'FAIL'}: ${result.checks} checks, ${result.failed} failed (${result.folder})`);
  }
  process.exit(result.ok ? 0 : 1);
}

/**
 * MTEF, WMF comment and OLE equation conversion.
 *
 * A DSMT equation lives in a Word or PowerPoint package as an embedded
 * OLE object (ProgID ``Equation.DSMT4``) whose ``Equation Native`` stream
 * starts with a 28-byte header followed by MTEF (equation format)
 * version 5 records.  The preview WMF next to the object repeats the MTEF
 * bytes in an ``AppsMFCC`` comment and records the equation baseline in a
 * vendor-tag comment.
 *
 * This module reads all three carriers, converts the record tree into
 * Formularly's equation AST and LaTeX, and builds a sealed Formularly
 * equation object (the same payload the editor and the native writers use).
 * It runs unchanged in the browser, in Node and in the embedded engine: it
 * has no platform imports and works on plain byte arrays.
 */
import * as A from './ast.js';
import { toLatex } from './latex.js';
import { buildEquationObject, renderEquationMetrics } from './equation-object.js';

export const MTEF_VERSION = 5;
export const EQUATION_NATIVE_HEADER_SIZE = 28;

/** OLE programmatic identifiers used by other editors and Microsoft Equation. */
export const DSMT_PROGIDS = Object.freeze([
  'Equation.DSMT4', 'Equation.DSMT36', 'Equation.3', 'Equation.2',
  'Equation', 'DSEquations',
]);

/** Root storage class id of an ``Equation.DSMT4`` object. */
export const DSMT_CLSID = '{0002CE03-0000-0000-C000-000000000046}';

const CFB_SIGNATURE = [0xd0, 0xcf, 0x11, 0xe0, 0xa1, 0xb1, 0x1a, 0xe1];
const PLACEABLE_KEY = 0x9ac6cdd7;
const META_ESCAPE = 0x0626;
const MFCOMMENT = 15;
const WMF_UNITS_PER_POINT = 32;

export class MtefError extends Error {
  constructor(code, message, offset = null) {
    super(message);
    this.name = 'MtefError';
    this.code = code;
    this.offset = offset;
  }
}

// ---------------------------------------------------------------------------
// Byte helpers
// ---------------------------------------------------------------------------
export function toBytes(input) {
  if (input instanceof Uint8Array) return input;
  if (input instanceof ArrayBuffer) return new Uint8Array(input);
  if (ArrayBuffer.isView(input)) return new Uint8Array(input.buffer, input.byteOffset, input.byteLength);
  if (Array.isArray(input)) return Uint8Array.from(input);
  throw new MtefError('invalid-input', 'Expected a byte array');
}

function latin1(bytes) {
  let out = '';
  for (let i = 0; i < bytes.length; i++) out += String.fromCharCode(bytes[i]);
  return out;
}

function utf8(bytes) {
  if (typeof TextDecoder !== 'undefined') return new TextDecoder('utf-8').decode(bytes);
  let out = '';
  for (let i = 0; i < bytes.length; i++) out += String.fromCharCode(bytes[i]);
  return out;
}

function asciiStartsWith(bytes, offset, text) {
  if (offset + text.length > bytes.length) return false;
  for (let i = 0; i < text.length; i++) {
    if (bytes[offset + i] !== text.charCodeAt(i)) return false;
  }
  return true;
}

function hex(bytes) {
  let out = '';
  for (let i = 0; i < bytes.length; i++) out += bytes[i].toString(16).padStart(2, '0');
  return out;
}

function u16le(data, offset) {
  return data[offset] | (data[offset + 1] << 8);
}

function i16le(data, offset) {
  const v = u16le(data, offset);
  return v >= 0x8000 ? v - 0x10000 : v;
}

function u32le(data, offset) {
  return (data[offset] | (data[offset + 1] << 8) | (data[offset + 2] << 16) | (data[offset + 3] << 24)) >>> 0;
}

function i32le(data, offset) {
  return u32le(data, offset) | 0;
}

function createReader(input, what = 'data') {
  const data = toBytes(input);
  let offset = 0;
  const need = (n, label) => {
    if (offset + n > data.length) {
      throw new MtefError('truncated', `${what} ends inside ${label} at byte ${offset}`, offset);
    }
  };
  return {
    data,
    get offset() { return offset; },
    get remaining() { return data.length - offset; },
    seek(pos) { offset = pos; },
    u8(label = 'byte') { need(1, label); const v = data[offset]; offset += 1; return v; },
    u16(label = '16-bit value') { need(2, label); const v = u16le(data, offset); offset += 2; return v; },
    i16(label = '16-bit value') { need(2, label); const v = i16le(data, offset); offset += 2; return v; },
    u32(label = '32-bit value') { need(4, label); const v = u32le(data, offset); offset += 4; return v; },
    i32(label = '32-bit value') { need(4, label); const v = i32le(data, offset); offset += 4; return v; },
    bytes(n, label = 'bytes') { need(n, label); const out = data.subarray(offset, offset + n); offset += n; return out; },
    cstr(label = 'string') {
      const start = offset;
      while (offset < data.length && data[offset] !== 0) offset += 1;
      if (offset >= data.length) throw new MtefError('truncated', `${what} ends inside ${label}`, start);
      const text = latin1(data.subarray(start, offset));
      offset += 1;
      return text;
    },
    unsigned(label = 'unsigned value') {
      const b = this.u8(label);
      return b === 255 ? this.u16(label) : b;
    },
    signed(label = 'signed value') {
      const b = this.u8(label);
      return b === 255 ? this.u16(label) - 32768 : b - 128;
    },
    nudge() {
      const dx = this.u8('nudge x');
      const dy = this.u8('nudge y');
      if (dx === 128 && dy === 128) return { dx: this.i16('nudge x'), dy: this.i16('nudge y') };
      return { dx: dx - 128, dy: dy - 128 };
    },
  };
}

// ---------------------------------------------------------------------------
// MTEF v5 record stream
// ---------------------------------------------------------------------------
const UNSIGNED_NAMES = ['in', 'cm', 'pt', 'pc', '%'];

function parseDimensionArray(r) {
  const count = r.u8('dimension count');
  const base = r.offset;
  const data = r.data;
  let nibble = 0;
  let current = 0;
  const nextNibble = () => {
    if (nibble % 2 === 0) {
      const at = base + Math.floor(nibble / 2);
      if (at >= data.length) throw new MtefError('truncated', 'dimension array is truncated', at);
      current = data[at];
      nibble += 1;
      return current >> 4;
    }
    nibble += 1;
    return current & 0x0f;
  };
  const out = [];
  for (let i = 0; i < count; i++) {
    const units = nextNibble();
    let text = '';
    for (let guard = 0; guard < 64; guard++) {
      const n = nextNibble();
      if (n === 0x0f) break;
      if (n <= 9) text += String(n);
      else if (n === 0x0a) text += '.';
      else if (n === 0x0b) text += '-';
      else throw new MtefError('invalid-dimension', `Invalid dimension digit 0x${n.toString(16)}`, r.offset);
    }
    const value = Number.parseFloat(text);
    out.push({
      units: UNSIGNED_NAMES[units] || 'unknown',
      value: Number.isFinite(value) ? value : 0,
      text: text || '0',
    });
  }
  r.seek(base + Math.ceil(nibble / 2));
  return out;
}

function parseRulerBody(r) {
  const count = r.u8('ruler stop count');
  const stops = [];
  for (let i = 0; i < count; i++) {
    stops.push({ type: r.u8('ruler stop type'), offset: r.u16('ruler stop offset') });
  }
  return { type: 'ruler', stops };
}

function parseRecordList(r, defs, opts = {}) {
  const records = [];
  while (r.remaining > 0) {
    const rec = readRecord(r, defs, opts);
    if (rec.type === 'end') return records;
    records.push(rec);
  }
  if (opts.requireEnd) throw new MtefError('truncated', 'MTEF record list has no END record', r.offset);
  return records;
}

function readRecord(r, defs, opts = {}) {
  const at = r.offset;
  const recordType = r.u8('record type');
  if (recordType === 0) return { type: 'end', recordType: 0 };
  if (recordType >= 100) {
    const length = r.unsigned('future record length');
    return { type: 'future', recordType, data: r.bytes(length, 'future record') };
  }
  switch (recordType) {
    case 1: {
      const options = r.u8('LINE options');
      const rec = { type: 'line', recordType: 1, options, items: null };
      if (options & 0x08) rec.nudge = r.nudge();
      if (options & 0x04) rec.lineSpacing = r.u16('line spacing');
      if (options & 0x02) {
        const rulerType = r.u8('ruler record type');
        if (rulerType !== 7) throw new MtefError('invalid-record', 'RULER record expected after LINE', r.offset - 1);
        rec.ruler = parseRulerBody(r);
      }
      if (!(options & 0x01)) rec.items = parseRecordList(r, defs, { ...opts, requireEnd: true });
      return rec;
    }
    case 2: {
      const options = r.u8('CHAR options');
      const rec = { type: 'char', recordType: 2, options };
      if (options & 0x08) rec.nudge = r.nudge();
      rec.typeface = r.signed('character typeface');
      rec.mtcode = (options & 0x20) ? null : r.u16('MTCode value');
      rec.font8 = (options & 0x04) ? r.u8('8-bit font position') : null;
      rec.font16 = (options & 0x10) ? r.u16('16-bit font position') : null;
      if (options & 0x01) rec.embellishments = parseRecordList(r, defs, { ...opts, requireEnd: true });
      return rec;
    }
    case 3: {
      const options = r.u8('TMPL options');
      const rec = { type: 'tmpl', recordType: 3, options };
      if (options & 0x08) rec.nudge = r.nudge();
      rec.selector = r.u8('template selector');
      const b1 = r.u8('template variation');
      rec.variation = (b1 & 0x80) ? ((b1 & 0x7f) | (r.u8('template variation high byte') << 8)) : b1;
      rec.templateOptions = r.u8('template options');
      rec.items = parseRecordList(r, defs, { ...opts, requireEnd: true });
      return rec;
    }
    case 4: {
      const options = r.u8('PILE options');
      const rec = { type: 'pile', recordType: 4, options };
      if (options & 0x08) rec.nudge = r.nudge();
      rec.halign = r.u8('pile horizontal alignment');
      rec.valign = r.u8('pile vertical alignment');
      if (options & 0x02) {
        const rulerType = r.u8('ruler record type');
        if (rulerType !== 7) throw new MtefError('invalid-record', 'RULER record expected after PILE', r.offset - 1);
        rec.ruler = parseRulerBody(r);
      }
      rec.items = parseRecordList(r, defs, { ...opts, requireEnd: true });
      return rec;
    }
    case 5: {
      const options = r.u8('MATRIX options');
      const rec = { type: 'matrix', recordType: 5, options };
      if (options & 0x08) rec.nudge = r.nudge();
      rec.valign = r.u8('matrix vertical alignment');
      rec.hJust = r.u8('matrix horizontal justification');
      rec.vJust = r.u8('matrix vertical justification');
      rec.rows = r.u8('matrix rows');
      rec.cols = r.u8('matrix columns');
      rec.rowPartitions = r.bytes(Math.ceil((rec.rows + 1) / 4), 'matrix row partitions');
      rec.colPartitions = r.bytes(Math.ceil((rec.cols + 1) / 4), 'matrix column partitions');
      rec.items = parseRecordList(r, defs, { ...opts, requireEnd: true });
      return rec;
    }
    case 6: {
      const options = r.u8('EMBELL options');
      const rec = { type: 'embell', recordType: 6, options };
      if (options & 0x08) rec.nudge = r.nudge();
      rec.kind = r.u8('embellishment type');
      return rec;
    }
    case 7:
      return parseRulerBody(r);
    case 8: {
      const fontIndex = r.unsigned('font style font index');
      const charStyle = r.u8('font style bits');
      const rec = { type: 'font-style-def', recordType: 8, fontIndex, charStyle };
      defs.fontStyles.push(rec);
      return rec;
    }
    case 9: {
      const first = r.u8('SIZE selector');
      if (first === 101) {
        const raw = r.i16('SIZE point size');
        const pointSize32 = -raw;
        return {
          type: 'size', recordType: 9, explicit: true,
          pointSize32, pointSizePt: pointSize32 / 32,
          lsize: -pointSize32, dsize: 0,
        };
      }
      if (first === 100) {
        const lsize = r.u8('SIZE logical size');
        const dsize = r.i16('SIZE delta size');
        return { type: 'size', recordType: 9, explicit: false, lsize, dsize };
      }
      return { type: 'size', recordType: 9, explicit: false, lsize: first, dsize: r.u8('SIZE delta') - 128 };
    }
    case 10: case 11: case 12: case 13: case 14:
      return { type: 'typesize', recordType, size: recordType - 10, lsize: recordType - 10, dsize: 0 };
    case 15: {
      const index = r.unsigned('color index');
      return { type: 'color', recordType: 15, index };
    }
    case 16: {
      const options = r.u8('COLOR_DEF options');
      const rec = { type: 'color-def', recordType: 16, options, index: defs.colors.length + 1 };
      if (options & 0x01) rec.cmyk = [r.u16(), r.u16(), r.u16(), r.u16()];
      else rec.rgb = [r.u16(), r.u16(), r.u16()];
      if (options & 0x04) rec.name = r.cstr('color name');
      defs.colors.push(rec);
      return rec;
    }
    case 17: {
      const encodingIndex = r.unsigned('font encoding index');
      const name = r.cstr('font name');
      const rec = { type: 'font-def', recordType: 17, index: defs.fonts.length + 1, encodingIndex, name };
      defs.fonts.push(rec);
      return rec;
    }
    case 18: {
      const options = r.u8('EQN_PREFS options');
      const sizes = parseDimensionArray(r);
      const spaces = parseDimensionArray(r);
      const count = r.u8('style definition count');
      const styles = [];
      for (let i = 0; i < count; i++) {
        const index = r.unsigned('style font index');
        styles.push({ fontIndex: index, charStyle: index === 0 ? null : r.u8('style bits') });
      }
      return { type: 'equation-preferences', recordType: 18, options, sizes, spaces, styles };
    }
    case 19: {
      const name = r.cstr('encoding name');
      const rec = { type: 'encoding-def', recordType: 19, index: 5 + defs.encodings.length, name };
      defs.encodings.push(rec);
      return rec;
    }
    default:
      throw new MtefError('unknown-record', `Unknown MTEF record type ${recordType} at byte ${at}`, at);
  }
}

function looksLikeEquationNative(bytes) {
  return bytes.length >= EQUATION_NATIVE_HEADER_SIZE
    && u16le(bytes, 0) === EQUATION_NATIVE_HEADER_SIZE
    && u32le(bytes, 2) === 0x00020000;
}

/** Parse a raw MTEF v5 byte stream (or an Equation Native stream). */
export function parseMtef(input, opts = {}) {
  let bytes = toBytes(input);
  let nativeHeader = null;
  if (bytes.length < EQUATION_NATIVE_HEADER_SIZE && bytes.length >= 2 && u16le(bytes, 0) === EQUATION_NATIVE_HEADER_SIZE) {
    throw new MtefError('truncated', 'Equation Native header is truncated', 0);
  }
  if (looksLikeEquationNative(bytes)) {
    const native = parseEquationNative(bytes);
    nativeHeader = native.header;
    bytes = native.mtef;
  }
  const r = createReader(bytes, 'MTEF stream');
  const header = {
    version: r.u8('MTEF version'),
    platform: r.u8('platform'),
    product: r.u8('product'),
    productVersion: r.u8('product version'),
    productSubversion: r.u8('product subversion'),
    applicationKey: r.cstr('application key'),
    options: r.u8('equation options'),
  };
  header.inline = (header.options & 1) === 1;
  if (header.version !== MTEF_VERSION) {
    throw new MtefError('unsupported-version',
      `MTEF version ${header.version} is not supported (version ${MTEF_VERSION} expected)`, 0);
  }
  const defs = { encodings: [], fonts: [], colors: [], fontStyles: [], sizes: [] };
  const records = parseRecordList(r, defs, { requireEnd: false });
  let preferences = null;
  for (const rec of records) {
    if (rec.type === 'equation-preferences') { preferences = rec; break; }
  }
  return {
    header,
    records,
    definitions: defs,
    preferences,
    nativeHeader,
    consumed: r.offset,
    byteLength: bytes.length,
    trailingBytes: bytes.length - r.offset,
    warnings: [],
  };
}

// ---------------------------------------------------------------------------
// WMF comments (MTEF baseline, frame rectangle and AppsMFCC MTEF copy)
// ---------------------------------------------------------------------------
function parseAppsMfcc(payload) {
  const r = createReader(payload, 'AppsMFCC comment');
  if (!asciiStartsWith(payload, 0, 'AppsMFCC')) return null;
  r.seek(8);
  const version = r.u16('AppsMFCC version');
  const mtefLength = r.u32('AppsMFCC length');
  const repeatedLength = r.u32('AppsMFCC repeated length');
  const vendor = r.cstr('AppsMFCC vendor');
  const start = r.offset;
  if (start + mtefLength > payload.length) {
    throw new MtefError('truncated', 'AppsMFCC comment is shorter than its MTEF length', start);
  }
  const mtef = payload.subarray(start, start + mtefLength);
  return {
    signature: 'AppsMFCC',
    version,
    mtefLength,
    repeatedLength,
    vendor,
    mtefOffset: start,
    mtef,
  };
}

/** Parse a placeable or headerless Windows metafile and its MFCOMMENT records. */
export function parseWmf(input) {
  const data = toBytes(input);
  const out = { sizeBytes: data.length, comments: [], placeable: null, header: null };
  let offset = 0;
  if (data.length >= 22 && u32le(data, 0) === PLACEABLE_KEY) {
    const hmf = u16le(data, 4);
    const left = i16le(data, 6);
    const top = i16le(data, 8);
    const right = i16le(data, 10);
    const bottom = i16le(data, 12);
    const unitsPerInch = u16le(data, 14);
    const reserved = u32le(data, 16);
    const checksum = u16le(data, 20);
    out.placeable = {
      hmf, left, top, right, bottom, unitsPerInch, reserved, checksum,
      widthUnits: right - left,
      heightUnits: bottom - top,
    };
    offset = 22;
  }
  if (data.length < offset + 18) {
    throw new MtefError('truncated', 'WMF header is truncated', offset);
  }
  const header = {
    type: u16le(data, offset),
    headerWords: u16le(data, offset + 2),
    version: u16le(data, offset + 4),
    sizeWords: u32le(data, offset + 6),
    objects: u16le(data, offset + 10),
    maxRecordWords: u32le(data, offset + 12),
    params: u16le(data, offset + 16),
  };
  out.header = header;
  let pos = offset + header.headerWords * 2;
  if (pos < offset + 18) pos = offset + 18;
  let recordCount = 0;
  let baseline16ths = null;
  let frameRect = null;
  let appsMfcc = null;
  while (pos + 6 <= data.length) {
    const words = u32le(data, pos);
    if (words === 0) break;
    if (words < 3 || pos + words * 2 > data.length) {
      throw new MtefError('invalid-wmf', `WMF record at ${pos} has an invalid size`, pos);
    }
    const fn = u16le(data, pos + 4);
    if (fn === META_ESCAPE) {
      const escape = u16le(data, pos + 6);
      const length = u16le(data, pos + 8);
      if (escape === MFCOMMENT) {
        const payload = data.subarray(pos + 10, pos + 10 + length);
        const comment = { escape, length, payload };
        if (asciiStartsWith(payload, 0, '\x4d\x61\x74\x68\x54\x79\x70\x65') && payload.length >= 12) {
          const zero = u16le(payload, 8);
          const value = u16le(payload, 10);
          comment.kind = 'mtef-baseline';
          comment.baseline16ths = zero === 0 ? value : null;
          comment.baselinePt = comment.baseline16ths == null ? null : comment.baseline16ths / 16;
          if (comment.baseline16ths != null) baseline16ths = comment.baseline16ths;
        } else if (payload.length === 26 && u32le(payload, 0) === 0xffffffff) {
          const marker = u32le(payload, 0);
          const zero = i16le(payload, 4);
          const sixteen = i16le(payload, 6);
          const zero2 = i16le(payload, 8);
          const left = i32le(payload, 10);
          const top = i32le(payload, 14);
          const right = i32le(payload, 18);
          const bottom = i32le(payload, 22);
          comment.kind = 'mtef-frame';
          comment.frameRect = {
            marker, zero, sixteen, zero2, left, top, right, bottom,
            widthUnits: right - left,
            heightUnits: bottom - top,
          };
          frameRect = comment.frameRect;
        } else if (asciiStartsWith(payload, 0, 'AppsMFCC')) {
          comment.kind = 'apps-mfcc';
          comment.appsMfcc = parseAppsMfcc(payload);
          appsMfcc = comment.appsMfcc;
        } else {
          comment.kind = 'other';
        }
        out.comments.push(comment);
      }
    }
    recordCount += 1;
    pos += words * 2;
  }
  out.recordCount = recordCount;
  out.baseline16ths = baseline16ths;
  out.baselinePt = baseline16ths == null ? null : baseline16ths / 16;
  out.frameRect = frameRect;
  out.appsMfcc = appsMfcc;
  out.hasMtefCopy = Boolean(appsMfcc);
  out.widthUnits = out.placeable ? out.placeable.widthUnits : (frameRect ? frameRect.widthUnits : null);
  out.heightUnits = out.placeable ? out.placeable.heightUnits : (frameRect ? frameRect.heightUnits : null);
  out.widthPt = out.widthUnits == null ? null : out.widthUnits / WMF_UNITS_PER_POINT;
  out.heightPt = out.heightUnits == null ? null : out.heightUnits / WMF_UNITS_PER_POINT;
  return out;
}

/** Return the MTEF byte copy carried by a DSMT WMF, or null. */
export function extractMtefFromWmf(input) {
  const wmf = parseWmf(input);
  return wmf.appsMfcc ? wmf.appsMfcc.mtef : null;
}

// ---------------------------------------------------------------------------
// Compound File Binary (OLE) reader
// ---------------------------------------------------------------------------
export function isCompoundFile(input) {
  if (!input) return false;
  let bytes;
  try { bytes = toBytes(input); } catch { return false; }
  if (bytes.length < 8) return false;
  for (let i = 0; i < 8; i++) if (bytes[i] !== CFB_SIGNATURE[i]) return false;
  return true;
}

function formatGuid(bytes) {
  const d1 = u32le(bytes, 0).toString(16).padStart(8, '0').toUpperCase();
  const d2 = u16le(bytes, 4).toString(16).padStart(4, '0').toUpperCase();
  const d3 = u16le(bytes, 6).toString(16).padStart(4, '0').toUpperCase();
  let rest = '';
  for (let i = 8; i < 16; i++) rest += bytes[i].toString(16).padStart(2, '0').toUpperCase();
  return `{${d1}-${d2}-${d3}-${rest.slice(0, 4)}-${rest.slice(4)}}`;
}

function decodeUtf16(bytes, units) {
  let out = '';
  for (let i = 0; i < units; i++) out += String.fromCharCode(u16le(bytes, i * 2));
  return out;
}

/** Read a Compound File Binary container (versions 3 and 4). */
export function readCompoundFile(input) {
  const data = toBytes(input);
  if (!isCompoundFile(data)) throw new MtefError('invalid-cfb', 'Not a compound file');
  if (data.length < 512) throw new MtefError('truncated', 'Compound file header is truncated');
  const minorVersion = u16le(data, 24);
  const majorVersion = u16le(data, 26);
  const byteOrder = u16le(data, 28);
  if (byteOrder !== 0xfffe) throw new MtefError('invalid-cfb', `Unsupported byte order 0x${byteOrder.toString(16)}`);
  if (majorVersion !== 3 && majorVersion !== 4) {
    throw new MtefError('invalid-cfb', `Unsupported compound file version ${majorVersion}`);
  }
  const sectorShift = u16le(data, 30);
  const miniSectorShift = u16le(data, 32);
  if (sectorShift !== (majorVersion === 3 ? 9 : 12) || miniSectorShift !== 6) {
    throw new MtefError('invalid-cfb', 'Unsupported sector sizes');
  }
  const sectorSize = 1 << sectorShift;
  const miniSectorSize = 1 << miniSectorShift;
  const numFatSectors = u32le(data, 44);
  const firstDirectorySector = u32le(data, 48);
  const miniCutoff = u32le(data, 56) || 4096;
  const firstMiniFatSector = u32le(data, 60);
  const numMiniFatSectors = u32le(data, 64);
  const firstDifatSector = u32le(data, 68);
  const numDifatSectors = u32le(data, 72);
  const ENDOFCHAIN = 0xfffffffe;
  const FREESECT = 0xffffffff;
  const sectorBase = (sid) => (sid + 1) * sectorSize;
  const sectorSlice = (sid) => {
    const at = sectorBase(sid);
    if (at < 0 || at + sectorSize > data.length) {
      throw new MtefError('invalid-cfb', `Sector ${sid} lies outside the file`, at);
    }
    return data.subarray(at, at + sectorSize);
  };

  const fatSectorIds = [];
  for (let i = 0; i < 109; i++) {
    const v = u32le(data, 76 + i * 4);
    if (v !== FREESECT && v !== ENDOFCHAIN) fatSectorIds.push(v);
  }
  let difat = firstDifatSector;
  let difatSeen = 0;
  while (difat !== ENDOFCHAIN && difat !== FREESECT && difatSeen < Math.max(1, numDifatSectors) + 16) {
    const sector = sectorSlice(difat);
    const per = sectorSize / 4 - 1;
    for (let i = 0; i < per; i++) {
      const v = u32le(sector, i * 4);
      if (v !== FREESECT && v !== ENDOFCHAIN) fatSectorIds.push(v);
    }
    difat = u32le(sector, per * 4);
    difatSeen += 1;
  }
  const fat = [];
  const fatCount = Math.min(fatSectorIds.length, Math.max(numFatSectors, fatSectorIds.length));
  for (let i = 0; i < fatCount; i++) {
    const sector = sectorSlice(fatSectorIds[i]);
    for (let j = 0; j < sectorSize / 4; j++) fat.push(u32le(sector, j * 4));
  }
  const chain = (start, table, label) => {
    const out = [];
    const seen = new Set();
    let cur = start;
    while (cur !== ENDOFCHAIN && cur !== FREESECT) {
      if (cur >= table.length) throw new MtefError('invalid-cfb', `${label} chain points outside the allocation table`, cur);
      if (seen.has(cur)) throw new MtefError('invalid-cfb', `${label} chain loops`, cur);
      seen.add(cur);
      out.push(cur);
      cur = table[cur];
    }
    return out;
  };
  const readRegularChain = (start, size) => {
    const ids = chain(start, fat, 'sector');
    const out = new Uint8Array(size == null ? ids.length * sectorSize : size);
    let pos = 0;
    for (const sid of ids) {
      const sector = sectorSlice(sid);
      const take = Math.min(sector.length, out.length - pos);
      if (take <= 0) break;
      out.set(sector.subarray(0, take), pos);
      pos += take;
    }
    return out;
  };

  const dirBytes = readRegularChain(firstDirectorySector, null);
  const rawEntries = [];
  for (let off = 0; off + 128 <= dirBytes.length; off += 128) {
    const nameUnits = u16le(dirBytes, off + 64);
    const type = dirBytes[off + 66];
    if (type === 0 && nameUnits === 0) { rawEntries.push(null); continue; }
    const units = Math.min(32, Math.max(0, nameUnits / 2 - 1));
    const name = decodeUtf16(dirBytes.subarray(off, off + 64), units);
    rawEntries.push({
      index: rawEntries.length,
      name,
      type,
      color: dirBytes[off + 67],
      left: u32le(dirBytes, off + 68),
      right: u32le(dirBytes, off + 72),
      child: u32le(dirBytes, off + 76),
      clsid: dirBytes.subarray(off + 80, off + 96),
      startSector: u32le(dirBytes, off + 116),
      size: majorVersion === 3 ? u32le(dirBytes, off + 120) : u32le(dirBytes, off + 120) + u32le(dirBytes, off + 124) * 0x100000000,
    });
  }
  const root = rawEntries[0];
  if (!root || root.type !== 5) throw new MtefError('invalid-cfb', 'Compound file has no root entry');

  let miniStream = new Uint8Array(0);
  if (root.size > 0 && root.startSector !== ENDOFCHAIN && root.startSector !== FREESECT) {
    miniStream = readRegularChain(root.startSector, root.size);
  }
  const miniFat = [];
  if (firstMiniFatSector !== ENDOFCHAIN && firstMiniFatSector !== FREESECT) {
    const ids = chain(firstMiniFatSector, fat, 'mini FAT');
    for (const sid of ids) {
      const sector = sectorSlice(sid);
      for (let j = 0; j < sectorSize / 4; j++) miniFat.push(u32le(sector, j * 4));
    }
  }
  const readStream = (entry) => {
    if (entry.size === 0) return new Uint8Array(0);
    if (entry.size < miniCutoff) {
      const ids = chain(entry.startSector, miniFat, `mini stream ${entry.name}`);
      const out = new Uint8Array(entry.size);
      let pos = 0;
      for (const sid of ids) {
        const at = sid * miniSectorSize;
        if (at + miniSectorSize > miniStream.length) {
          throw new MtefError('invalid-cfb', `Mini sector ${sid} lies outside the mini stream`, at);
        }
        const take = Math.min(miniSectorSize, out.length - pos);
        out.set(miniStream.subarray(at, at + take), pos);
        pos += take;
        if (pos >= out.length) break;
      }
      return out;
    }
    return readRegularChain(entry.startSector, entry.size);
  };

  const entries = [];
  const streams = new Map();
  const visited = new Set();
  const visitSiblings = (index, prefix) => {
    if (index === 0xffffffff || index >= rawEntries.length) return;
    const entry = rawEntries[index];
    if (!entry || visited.has(index)) return;
    visited.add(index);
    visitSiblings(entry.left, prefix);
    const path = prefix ? `${prefix}/${entry.name}` : entry.name;
    entries.push({ ...entry, path, clsidText: formatGuid(entry.clsid) });
    if (entry.type === 2) streams.set(path, readStream(entry));
    else if (entry.type === 1) visitSiblings(entry.child, path);
    visitSiblings(entry.right, prefix);
  };
  entries.push({ ...root, path: '', clsidText: formatGuid(root.clsid) });
  visitSiblings(root.child, '');

  const findPath = (name) => {
    if (streams.has(name)) return name;
    const suffix = `/${name}`;
    for (const key of streams.keys()) if (key.endsWith(suffix)) return key;
    return null;
  };
  return {
    majorVersion,
    minorVersion,
    sectorSize,
    miniSectorSize,
    miniStreamCutoff: miniCutoff,
    rootClsid: formatGuid(root.clsid),
    entries,
    streams,
    listStreams: () => [...streams.keys()].sort(),
    has: (name) => findPath(name) !== null,
    stream: (name) => {
      const key = findPath(name);
      return key == null ? null : streams.get(key);
    },
  };
}

/** Parse the OLE \x01CompObj stream (class, user type, clipboard format, ProgID). */
export function parseCompObj(input) {
  const data = toBytes(input);
  if (data.length < 28) throw new MtefError('truncated', 'CompObj stream is truncated');
  const r = createReader(data, 'CompObj stream');
  const version = r.u16('CompObj version');
  const reserved = r.u16('CompObj reserved');
  const osVersion = r.u32('CompObj OS version');
  r.u32('CompObj flags');
  const clsidBytes = r.bytes(16, 'CompObj class id');
  const out = {
    version,
    reserved,
    osVersion,
    clsidBytes,
    clsid: formatGuid(clsidBytes),
    userType: '',
    clipboardFormat: '',
    progId: '',
  };
  const readShortString = (label) => {
    if (r.remaining < 4) return '';
    const length = r.u32(label);
    if (length === 0 || length > r.remaining) return '';
    const raw = r.bytes(length, label);
    let end = raw.length;
    while (end > 0 && raw[end - 1] === 0) end -= 1;
    return latin1(raw.subarray(0, end));
  };
  out.userType = readShortString('CompObj user type');
  out.clipboardFormat = readShortString('CompObj clipboard format');
  out.progId = readShortString('CompObj ProgID');
  if (r.remaining >= 4) {
    const marker = u32le(data, r.offset);
    if (marker === 0x71b239f4) {
      r.u32('CompObj unicode marker');
      const totalChars = r.remaining >= 4 ? r.u32('CompObj unicode length') : 0;
      if (totalChars > 0 && totalChars * 2 <= r.remaining) {
        const raw = r.bytes(totalChars * 2, 'CompObj unicode strings');
        out.unicode = decodeUtf16(raw, totalChars);
      }
    }
  }
  return out;
}

/** Parse the 28-byte header of an Equation Native stream. */
export function parseEquationNative(input) {
  const data = toBytes(input);
  if (data.length < EQUATION_NATIVE_HEADER_SIZE) {
    throw new MtefError('truncated', 'Equation Native header is truncated');
  }
  const headerSize = u16le(data, 0);
  const version = u32le(data, 2);
  const clipboardFormat = u16le(data, 6);
  const mtefSize = u32le(data, 8);
  if (headerSize < EQUATION_NATIVE_HEADER_SIZE) {
    throw new MtefError('invalid-native', `Equation Native header size ${headerSize} is too small`, 0);
  }
  if (headerSize + mtefSize > data.length) {
    throw new MtefError('truncated', 'Equation Native stream is shorter than its MTEF length', headerSize);
  }
  return {
    header: {
      headerSize,
      version,
      clipboardFormat,
      mtefSize,
      reserved: hex(data.subarray(12, Math.min(headerSize, 28))),
    },
    mtef: data.subarray(headerSize, headerSize + mtefSize),
  };
}

/** True when a ProgID belongs to another editor or Microsoft Equation. */
export function isDsmtProgId(progId) {
  if (!progId) return false;
  const lower = String(progId).trim().toLowerCase();
  return DSMT_PROGIDS.some((id) => id.toLowerCase() === lower);
}

/** Read a DSMT OLE compound file: CompObj, Equation Native header and MTEF. */
export function readMtefOle(input) {
  const cf = readCompoundFile(input);
  let compObj = null;
  const compBytes = cf.stream('\x01CompObj');
  if (compBytes) {
    try { compObj = parseCompObj(compBytes); } catch { compObj = null; }
  }
  const nativeBytes = cf.stream('Equation Native');
  if (!nativeBytes) throw new MtefError('missing-native-stream', 'OLE object has no Equation Native stream');
  let header = null;
  let mtef;
  if (nativeBytes.length > 0 && nativeBytes[0] === MTEF_VERSION) {
    // Some producers store the MTEF records without the 28-byte wrapper.
    mtef = nativeBytes;
  } else {
    const native = parseEquationNative(nativeBytes);
    header = native.header;
    mtef = native.mtef;
  }
  return {
    compoundFile: cf,
    streams: cf.listStreams(),
    compObj,
    progId: compObj ? compObj.progId : '',
    clsid: cf.rootClsid,
    header,
    mtef,
  };
}

// ---------------------------------------------------------------------------
// MTEF → Formularly AST
// ---------------------------------------------------------------------------
const TYPEFACE_ROLES = {
  1: 'text', 2: 'function', 3: 'variable', 4: 'variable', 5: 'variable',
  6: 'symbol', 7: 'vector', 8: 'number', 9: 'mono', 10: 'text',
  11: 'symbol', 12: 'text',
};

// Standard Symbol encoding positions for 8-bit characters.
const SYMBOL_FONT_MAP = {
  0x20: ' ', 0x21: '!', 0x22: '∀', 0x23: '#', 0x24: '∃', 0x25: '%', 0x26: '&',
  0x27: '∋', 0x28: '(', 0x29: ')', 0x2a: '∗', 0x2b: '+', 0x2c: ',', 0x2d: '−',
  0x2e: '.', 0x2f: '/', 0x3a: ':', 0x3b: ';', 0x3c: '<', 0x3d: '=', 0x3e: '>',
  0x3f: '?', 0x40: '≅', 0x41: 'Α', 0x42: 'Β', 0x43: 'Χ', 0x44: 'Δ', 0x45: 'Ε',
  0x46: 'Φ', 0x47: 'Γ', 0x48: 'Η', 0x49: 'Ι', 0x4a: 'ϑ', 0x4b: 'Κ', 0x4c: 'Λ',
  0x4d: 'Μ', 0x4e: 'Ν', 0x4f: 'Ο', 0x50: 'Π', 0x51: 'Θ', 0x52: 'Ρ', 0x53: 'Σ',
  0x54: 'Τ', 0x55: 'Υ', 0x56: 'ς', 0x57: 'Ω', 0x58: 'Ξ', 0x59: 'Ψ', 0x5a: 'Ζ',
  0x5b: '[', 0x5c: '∴', 0x5d: ']', 0x5e: '⊥', 0x5f: '_', 0x60: '`', 0x61: 'α',
  0x62: 'β', 0x63: 'χ', 0x64: 'δ', 0x65: 'ε', 0x66: 'φ', 0x67: 'γ', 0x68: 'η',
  0x69: 'ι', 0x6a: 'ϕ', 0x6b: 'κ', 0x6c: 'λ', 0x6d: 'μ', 0x6e: 'ν', 0x6f: 'ο',
  0x70: 'π', 0x71: 'θ', 0x72: 'ρ', 0x73: 'σ', 0x74: 'τ', 0x75: 'υ', 0x76: 'ϖ',
  0x77: 'ω', 0x78: 'ξ', 0x79: 'ψ', 0x7a: 'ζ', 0x7b: '{', 0x7c: '|', 0x7d: '}',
  0x7e: '∼', 0xa0: '€', 0xa1: 'ϒ', 0xa2: '′', 0xa3: '≤', 0xa4: '⁄', 0xa5: '∞',
  0xa6: 'ƒ', 0xa7: '♣', 0xa8: '♦', 0xa9: '♥', 0xaa: '♠', 0xab: '↔', 0xac: '←',
  0xad: '↑', 0xae: '→', 0xaf: '↓', 0xb0: '°', 0xb1: '±', 0xb2: '″', 0xb3: '≥',
  0xb4: '×', 0xb5: '∝', 0xb6: '∂', 0xb7: '•', 0xb8: '÷', 0xb9: '≠', 0xba: '≡',
  0xbb: '≈', 0xbc: '…', 0xbd: '|', 0xbe: '—', 0xbf: '↵', 0xc0: 'ℵ', 0xc1: 'ℑ',
  0xc2: 'ℜ', 0xc3: '℘', 0xc4: '⊗', 0xc5: '⊕', 0xc6: '∅', 0xc7: '∩', 0xc8: '∪',
  0xc9: '⊃', 0xca: '⊇', 0xcb: '⊄', 0xcc: '⊂', 0xcd: '⊆', 0xce: '∈', 0xcf: '∉',
  0xd0: '∠', 0xd1: '∇', 0xd2: '®', 0xd3: '©', 0xd4: '™', 0xd5: '∏', 0xd6: '√',
  0xd7: '⋅', 0xd8: '¬', 0xd9: '∧', 0xda: '∨', 0xdb: '⇔', 0xdc: '⇐', 0xdd: '⇑',
  0xde: '⇒', 0xdf: '⇓', 0xe0: '◊', 0xe1: '⟨', 0xe5: '∑', 0xf2: '∫',
};

const MTCODE_EXTRA = {
  0xe932: '%',
  0xe933: '‰',
  0xe934: '′',
  0xe935: '″',
};

function decodeChar(rec, ctx) {
  if (rec.mtcode != null) {
    const code = rec.mtcode & 0xffff;
    if (MTCODE_EXTRA[code] != null) return MTCODE_EXTRA[code];
    if (code === 0) return '';
    try { return String.fromCodePoint(code); } catch { return ''; }
  }
  const position = rec.font8 != null ? rec.font8 : rec.font16;
  if (position == null) return '';
  const font = fontForTypeface(rec.typeface, ctx);
  const name = font ? font.name.toLowerCase() : '';
  if (name.includes('symbol') || name.includes('mt extra')) {
    return SYMBOL_FONT_MAP[position] || String.fromCodePoint(position);
  }
  return String.fromCodePoint(position & 0xffff);
}

function fontForTypeface(typeface, ctx) {
  if (typeface >= 0) return null;
  const index = -typeface;
  return ctx.defs.fonts[index - 1] || null;
}

function roleForChar(rec, ctx, value = '') {
  if (rec.options & 0x02) return 'function';
  let base;
  if (rec.typeface > 0) {
    base = TYPEFACE_ROLES[rec.typeface] || 'variable';
  } else {
    const font = fontForTypeface(rec.typeface, ctx);
    if (!font) base = 'variable';
    else {
      const name = font.name.toLowerCase();
      if (name.includes('symbol') || name.includes('mt extra')) base = 'symbol';
      else if (name.includes('courier')) base = 'mono';
      else base = 'variable';
    }
  }
  // The classic editor uses its Symbol style for operators and relations as well as
  // symbols, so recover the mathematical role from the character itself.
  if (base === 'symbol' || base === 'number' || base === 'mono') {
    const cls = A.classifyRole(value);
    if (base === 'number') return cls === 'number' ? 'number' : cls;
    if (base === 'mono') return 'mono';
    return cls;
  }
  return base;
}

function colorValue(ctx) {
  if (!ctx.colorIndex) return null;
  const def = ctx.defs.colors[ctx.colorIndex - 1];
  if (!def) return null;
  let rgb;
  if (def.rgb) {
    rgb = def.rgb.map((v) => Math.round(Math.max(0, Math.min(1000, v)) * 255 / 1000));
  } else if (def.cmyk) {
    const [c, m, y, k] = def.cmyk.map((v) => Math.max(0, Math.min(1000, v)) / 1000);
    rgb = [
      Math.round(255 * (1 - Math.min(1, c + k))),
      Math.round(255 * (1 - Math.min(1, m + k))),
      Math.round(255 * (1 - Math.min(1, y + k))),
    ];
  }
  if (!rgb) return null;
  if (rgb[0] === 0 && rgb[1] === 0 && rgb[2] === 0) return null;
  return '#' + rgb.map((v) => v.toString(16).padStart(2, '0')).join('');
}

function convertChar(rec, ctx) {
  const value = decodeChar(rec, ctx);
  if (!value) return null;
  const role = roleForChar(rec, ctx, value);
  if (rec.typeface === 24) return A.space('thin');
  const opts = {};
  const color = colorValue(ctx);
  if (color) opts.color = color;
  return A.char(value, role, opts);
}

function sequenceText(nodes) {
  let out = '';
  for (const n of nodes || []) {
    if (!n) continue;
    if (n.type === 'char') out += n.value;
    else if (n.type === 'text') out += n.text;
    else out += A.toPlainText([n]);
  }
  return out;
}

function charValueOf(node) {
  if (!node) return '';
  if (node.type === 'char') return node.value;
  if (node.type === 'text') return node.text;
  return A.toPlainText([node]);
}

function mergeStyledRuns(nodes) {
  const out = [];
  let i = 0;
  while (i < nodes.length) {
    const n = nodes[i];
    const role = n && n.type === 'char' ? n.role : null;
    if (role === 'function' || role === 'text') {
      let j = i;
      let text = '';
      let color = null;
      while (j < nodes.length && nodes[j] && nodes[j].type === 'char' && nodes[j].role === role) {
        if (color == null && nodes[j].color) color = nodes[j].color;
        text += nodes[j].value;
        j += 1;
      }
      out.push(A.text(text, role, color ? { color } : {}));
      i = j;
      continue;
    }
    out.push(n);
    i += 1;
  }
  return out;
}

function convertSequence(records, ctx) {
  const out = [];
  const push = (node) => {
    if (!node) return;
    if (ctx.pendingPre) {
      const { sub, sup } = ctx.pendingPre;
      ctx.pendingPre = null;
      out.push(scriptsNode([node], sub, sup, true));
      return;
    }
    out.push(node);
  };
  for (const rec of records || []) {
    switch (rec.type) {
      case 'color': ctx.colorIndex = rec.index; break;
      case 'char': {
        const node = convertChar(rec, ctx);
        if (node) {
          const wrapped = rec.embellishments && rec.embellishments.length
            ? applyEmbellishments(node, rec.embellishments, ctx)
            : node;
          push(wrapped);
        }
        break;
      }
      case 'line': {
        if (rec.items) {
          for (const node of convertSequence(rec.items, ctx)) push(node);
        }
        break;
      }
      case 'tmpl': {
        const selector = rec.selector;
        if (selector === 27 || selector === 28 || selector === 29) {
          attachScripts(rec, out, ctx);
          if (ctx.pendingPre) {
            // A pre-script applies to the next content node, not to out.
            continue;
          }
        } else {
          const node = convertTemplate(rec, ctx);
          push(node);
        }
        break;
      }
      case 'pile':
        push(convertPile(rec, ctx));
        break;
      case 'matrix':
        push(convertMatrix(rec, ctx));
        break;
      default:
        break;
    }
  }
  if (ctx.pendingPre) {
    const { sub, sup } = ctx.pendingPre;
    ctx.pendingPre = null;
    out.push(scriptsNode([], sub, sup, true));
  }
  return mergeStyledRuns(out);
}

function subobjectSlots(rec, ctx) {
  const lines = [];
  const chars = [];
  const extra = [];
  for (const item of rec.items || []) {
    if (!item) continue;
    if (item.type === 'line') {
      lines.push(item.items ? convertSequence(item.items, ctx) : []);
    } else if (item.type === 'char') {
      const node = convertChar(item, ctx);
      if (node) chars.push(node);
    } else if (item.type === 'tmpl') {
      const node = convertTemplate(item, ctx);
      if (node) extra.push(node);
    } else if (item.type === 'pile') {
      extra.push(convertPile(item, ctx));
    } else if (item.type === 'matrix') {
      extra.push(convertMatrix(item, ctx));
    } else if (item.type === 'color') {
      ctx.colorIndex = item.index;
    }
  }
  return { lines, chars, extra };
}

function scriptSlots(rec, ctx) {
  const slots = [];
  for (const item of rec.items || []) {
    if (item && item.type === 'line') slots.push(item.items ? convertSequence(item.items, ctx) : []);
  }
  return { sub: slots[0] || [], sup: slots[1] || [] };
}

function scriptsNode(base, sub, sup, pre) {
  return A.template('scripts', [base, sub, sup], {
    hasSub: sub.length > 0,
    hasSup: sup.length > 0,
    ...(pre ? { pre: true } : {}),
  });
}

function attachScripts(rec, out, ctx) {
  const { sub, sup } = scriptSlots(rec, ctx);
  const pre = (rec.variation & 0x0001) !== 0;
  if (pre) {
    ctx.pendingPre = { sub, sup };
    return;
  }
  const base = out.length ? [out.pop()] : [];
  out.push(scriptsNode(base, sub, sup, false));
}

function pickChar(chars, index, fallback) {
  if (index < chars.length) {
    const value = charValueOf(chars[index]);
    if (value) return value;
  }
  return fallback;
}

const FENCE_DEFAULTS = {
  0: ['⟨', '⟩'], 1: ['(', ')'], 2: ['{', '}'], 3: ['[', ']'],
  4: ['|', '|'], 5: ['‖', '‖'], 6: ['⌊', '⌋'], 7: ['⌈', '⌉'],
  8: ['[', ']'], 9: ['(', ')'],
};

function convertFence(rec, ctx) {
  const { lines, chars } = subobjectSlots(rec, ctx);
  const body = lines[0] || [];
  const variation = rec.variation;
  const selector = rec.selector;
  let left = '';
  let right = '';
  if (selector === 9) {
    const lefts = ['(', ')', '[', ']'];
    const rights = ['(', ')', '[', ']'];
    left = lefts[variation & 0x03];
    right = rights[(variation >> 4) & 0x03];
  } else {
    const defaults = FENCE_DEFAULTS[selector] || ['(', ')'];
    if (variation & 0x0001) left = pickChar(chars, 0, defaults[0]);
    if (variation & 0x0002) right = pickChar(chars, variation & 1 ? 1 : 0, defaults[1]);
    if (!(variation & 0x0003) && chars.length) {
      left = right = '';
      if (chars.length >= 2) { left = charValueOf(chars[0]); right = charValueOf(chars[1]); }
      else if (selector === 4 || selector === 5) { left = right = charValueOf(chars[0]); }
    }
  }
  if (!left && !right) return body.length === 1 ? body[0] : A.template('row', [body], {});
  const props = { left, right };
  if (rec.templateOptions) props.fenceAlign = rec.templateOptions;
  return A.template('fence', [body], props);
}

function convertFrac(rec, ctx) {
  const { lines } = subobjectSlots(rec, ctx);
  const num = lines[0] || [];
  const den = lines[1] || [];
  let variant = 'bar';
  const variation = rec.variation;
  if (variation & 0x0001) variant = 'piece';
  else if (variation & 0x0002) variant = 'slash';
  const props = { variant };
  if (variation & 0x0004) props.baselineAligned = true;
  return A.template('frac', [num, den], props);
}

function convertRoot(rec, ctx) {
  const { lines } = subobjectSlots(rec, ctx);
  const body = lines[0] || [];
  const index = lines[1] || [];
  if (index.length) return A.template('root', [body, index], { index: true });
  return A.template('root', [body], { index: false });
}

function convertBar(rec, ctx) {
  const { lines } = subobjectSlots(rec, ctx);
  const body = lines[0] || [];
  const kind = rec.selector === 12 ? 'underline' : 'overline';
  let node = A.template('overunder', [body], { kind });
  if (rec.variation & 0x0001) node = A.template('overunder', [[node]], { kind });
  return node;
}

const BIG_OP_DEFAULTS = {
  15: '∫', 16: '∑', 17: '∏', 18: '∐', 19: '⋃', 20: '⋂', 21: '∫', 22: '∑',
};

function convertBigOp(rec, ctx) {
  const { lines, chars } = subobjectSlots(rec, ctx);
  const selector = rec.selector;
  const variation = rec.variation;
  // BigOpBoxClass subobjects: main slot, upper slot, lower slot, operator.
  const body = lines[0] || [];
  const upper = lines[1] || [];
  const lower = lines[2] || [];
  let op = chars.length ? charValueOf(chars[chars.length - 1]) : '';
  if (!op) {
    op = BIG_OP_DEFAULTS[selector] || '∫';
    if (selector === 15) {
      const signs = variation & 0x000f;
      if (signs === 2) op = '∬';
      else if (signs === 3) op = '∭';
      else if (signs === 4) op = '∮';
      else if (signs === 8) op = '∱';
      else if (signs === 12) op = '∲';
    }
  }
  const isIntegral = selector === 15 || selector === 21;
  // The layout places display integral limits beside the sign by default; \\limits overrides it.
  const limits = 'auto';
  const props = { op, limits };
  if (isIntegral) props.integral = true;
  return A.template('nary', [body, lower, upper, [], []], props);
}

function arrowKindFromChar(ch, variation) {
  const table = {
    '→': 'rightarrow', '←': 'leftarrow', '↔': 'leftrightarrow', '⇒': 'Rightarrow',
    '⇐': 'Leftarrow', '⇔': 'Leftrightarrow', '↦': 'mapsto', '⇀': 'rightharpoonup',
    '↼': 'leftharpoonup', '⇌': 'equilibrium', '⇄': 'equilibrium', '⇋': 'equilibrium',
    '⟶': 'rightarrow', '⟵': 'leftarrow', '⟷': 'leftrightarrow', '=': 'longequal',
  };
  if (table[ch]) return table[ch];
  if (variation & 0x0002) return (variation & 0x0010) ? 'leftharpoonup' : 'rightharpoonup';
  if (variation & 0x0001) return (variation & 0x0010) ? 'Leftarrow' : 'Rightarrow';
  return (variation & 0x0010) ? 'leftarrow' : 'rightarrow';
}

function convertArrowTemplate(rec, ctx) {
  const { lines, chars } = subobjectSlots(rec, ctx);
  const variation = rec.variation;
  const hasTop = (variation & 0x0004) !== 0;
  const hasBottom = (variation & 0x0008) !== 0;
  let above = [];
  let below = [];
  let main = [];
  let idx = 0;
  if (hasTop || hasBottom) {
    if (hasTop) above = lines[idx++] || [];
    if (hasBottom) below = lines[idx++] || [];
    main = lines[idx] || [];
  } else {
    main = lines[0] || [];
    above = lines[1] || [];
    below = lines[2] || [];
  }
  const arrowChar = chars.length ? charValueOf(chars[chars.length - 1]) : '';
  const kind = arrowKindFromChar(arrowChar, variation);
  if (above.length || below.length) {
    return A.template('arrow', [above, below], { kind });
  }
  if (arrowChar) return A.char(arrowChar, 'relation');
  if (main.length) {
    const kind2 = (variation & 0x0004) ? 'overleftarrow' : 'overrightarrow';
    return A.template('accent', [main], { kind: kind2 });
  }
  return null;
}

const LIMIT_OPERATOR_NAMES = new Set([
  'lim', 'max', 'min', 'sup', 'inf', 'limsup', 'liminf',
  'sin', 'cos', 'tan', 'cot', 'sec', 'csc', 'log', 'ln', 'lg', 'exp',
  'det', 'dim', 'ker', 'deg', 'gcd', 'hom', 'arg', 'Pr', 'tr', 'sgn', 'mod',
  'Re', 'Im', 'diag', 'span', 'rank', 'trace',
]);

function convertLimits(rec, ctx) {
  const { lines } = subobjectSlots(rec, ctx);
  const main = lines[0] || [];
  const lower = lines[1] || [];
  const upper = lines[2] || [];
  const text = sequenceText(main).trim();
  if (LIMIT_OPERATOR_NAMES.has(text)) {
    return A.template('nary', [[], lower, upper, [], []], {
      op: text, limits: 'abovebelow', operatorText: true,
    });
  }
  let node = main;
  if (lower.length) node = [A.template('overunder', [node, lower], { kind: 'underset' })];
  if (upper.length) node = [A.template('overunder', [node, upper], { kind: 'overset' })];
  return node.length === 1 ? node[0] : A.template('row', [node], {});
}

function convertHorizontalFence(rec, ctx) {
  const { lines } = subobjectSlots(rec, ctx);
  const body = lines[0] || [];
  const label = lines[1] || [];
  const top = (rec.variation & 0x0001) !== 0;
  if (rec.selector === 24) {
    return A.template('overunder', label.length ? [body, label] : [body], {
      kind: top ? 'overbrace' : 'underbrace',
    });
  }
  const marker = [A.char(top ? '⏞' : '⏟', 'symbol')];
  const annotation = label.length ? label : marker;
  return A.template('overunder', [body, annotation], { kind: top ? 'overset' : 'underset' });
}

function convertDirac(rec, ctx) {
  const { lines } = subobjectSlots(rec, ctx);
  const left = lines[0] || [];
  const right = lines[1] || [];
  const variation = rec.variation;
  const hasLeft = (variation & 0x0001) !== 0;
  const hasRight = (variation & 0x0002) !== 0;
  if (hasLeft && hasRight) {
    return A.template('fence', [left, right], { left: '⟨', right: '⟩', middle: '|' });
  }
  if (hasLeft) return A.template('fence', [left], { left: '⟨', right: '|' });
  if (hasRight) return A.template('fence', [right], { left: '|', right: '⟩' });
  if (left.length || right.length) return A.template('row', [[...left, ...right]], {});
  return null;
}

function convertAccentTemplate(rec, ctx) {
  const { lines } = subobjectSlots(rec, ctx);
  const body = lines[0] || [];
  const variation = rec.variation;
  if (rec.selector === 31) {
    const under = (variation & 0x0004) !== 0;
    const left = (variation & 0x0001) !== 0;
    let kind;
    if (under) kind = left ? 'underleftarrow' : 'underarrow';
    else kind = left ? 'overleftarrow' : 'overrightarrow';
    return A.template('accent', [body], { kind });
  }
  if (rec.selector === 32) return A.template('accent', [body], { kind: 'tilde' });
  if (rec.selector === 33) return A.template('accent', [body], { kind: 'hat' });
  if (rec.selector === 34) {
    const arc = (variation & 0x0001) ? '⌣' : '⌢';
    const label = lines[1] || [A.char(arc, 'symbol')];
    return A.template('overunder', [body, label], { kind: 'overset' });
  }
  if (rec.selector === 35) {
    if (lines.length > 1) return A.pile(lines, { align: 'c' });
    return body.length === 1 ? body[0] : A.template('row', [body], {});
  }
  return null;
}

function convertTemplate(rec, ctx) {
  const selector = rec.selector;
  if (selector <= 9) return convertFence(rec, ctx);
  switch (selector) {
    case 10: return convertRoot(rec, ctx);
    case 11: return convertFrac(rec, ctx);
    case 12: case 13: return convertBar(rec, ctx);
    case 14: return convertArrowTemplate(rec, ctx);
    case 15: case 16: case 17: case 18: case 19: case 20: case 21: case 22:
      return convertBigOp(rec, ctx);
    case 23: return convertLimits(rec, ctx);
    case 24: case 25: return convertHorizontalFence(rec, ctx);
    case 26: {
      const { lines } = subobjectSlots(rec, ctx);
      const dividend = lines[0] || [];
      const quotient = lines[1] || [];
      return A.template('longdiv', [dividend, quotient], {});
    }
    case 30: return convertDirac(rec, ctx);
    case 31: case 32: case 33: case 34: case 35:
      return convertAccentTemplate(rec, ctx);
    case 36: {
      const { lines } = subobjectSlots(rec, ctx);
      const body = lines[0] || [];
      const variation = rec.variation;
      const both = (variation & 0x0002) && (variation & 0x0004);
      const kind = both ? 'double' : (variation & 0x0001 ? 'single' : 'cross');
      return { type: 'strike', slots: [body], props: { kind, variation } };
    }
    case 37: {
      const { lines } = subobjectSlots(rec, ctx);
      const body = lines[0] || [];
      const variation = rec.variation;
      const shape = (variation & 0x0001) ? 'rounded' : 'rect';
      const sides = {
        left: (variation & 0x0002) !== 0,
        right: (variation & 0x0004) !== 0,
        top: (variation & 0x0008) !== 0,
        bottom: (variation & 0x0010) !== 0,
      };
      return { type: 'box', slots: [body], props: { shape, ...sides, variation } };
    }
    default: {
      const { lines, chars } = subobjectSlots(rec, ctx);
      const nodes = [...lines.flat(), ...chars];
      return nodes.length === 1 ? nodes[0] : A.template('row', [nodes], {});
    }
  }
}

const EMBELLISH_ACCENTS = {
  2: 'dot', 3: 'ddot', 4: 'dddot', 8: 'tilde', 9: 'hat', 10: 'not',
  11: 'overrightarrow', 12: 'overleftarrow', 13: 'overleftrightarrow',
  14: 'overrightarrow', 15: 'overleftarrow', 25: 'underdot', 30: 'undertilde',
  33: 'underarrow', 34: 'underleftarrow', 35: 'underarrow',
  36: 'underarrow', 37: 'underleftarrow',
};

function primeScript(base, count, mark = null) {
  if (count === 1 && !mark) return A.template('accent', [[base]], { kind: 'prime' });
  const glyph = mark || (count === 2 ? '″' : count === 3 ? '‴' : '′');
  const sup = [A.char(glyph, 'symbol')];
  return A.template('scripts', [[base], [], sup], { hasSub: false, hasSup: true });
}

function applyEmbellishments(base, records, ctx) {
  let node = base;
  for (const rec of records) {
    if (!rec || rec.type !== 'embell') continue;
    const kind = rec.kind;
    if (kind === 5) { node = primeScript(node, 1); continue; }
    if (kind === 6) { node = primeScript(node, 2); continue; }
    if (kind === 18) { node = primeScript(node, 3); continue; }
    if (kind === 7) { node = primeScript(node, 1, '‵'); continue; }
    if (kind === 16 || kind === 17) { node = A.template('overunder', [[node]], { kind: 'overline' }); continue; }
    if (kind === 29) { node = A.template('overunder', [[node]], { kind: 'underline' }); continue; }
    if (kind === 19) { node = A.template('overunder', [[node], [A.char('⌢', 'symbol')]], { kind: 'overset' }); continue; }
    if (kind === 20) { node = A.template('overunder', [[node], [A.char('⌣', 'symbol')]], { kind: 'overset' }); continue; }
    if (kind === 31) { node = A.template('overunder', [[node], [A.char('⌣', 'symbol')]], { kind: 'underset' }); continue; }
    if (kind === 32) { node = A.template('overunder', [[node], [A.char('⌢', 'symbol')]], { kind: 'underset' }); continue; }
    if (kind === 21) { node = { type: 'strike', slots: [[node]], props: { kind: 'double' } }; continue; }
    if (kind === 22 || kind === 23) { node = { type: 'strike', slots: [[node]], props: { kind: 'cross' } }; continue; }
    if (kind === 24 || kind === 27 || kind === 28) { node = A.template('accent', [[node]], { kind: 'dddot' }); continue; }
    if (kind === 26) { node = A.template('accent', [[node]], { kind: 'ddot' }); continue; }
    const accent = EMBELLISH_ACCENTS[kind];
    if (accent) node = A.template('accent', [[node]], { kind: accent });
    else ctx.warnings.push(`embellishment ${kind} has no direct equivalent`);
  }
  return node;
}

function convertPile(rec, ctx) {
  const rows = [];
  for (const item of rec.items || []) {
    if (item && item.type === 'line') rows.push(item.items ? convertSequence(item.items, ctx) : []);
  }
  const alignMap = { 1: 'l', 2: 'c', 3: 'r', 4: 'al', 5: 'c' };
  return A.pile(rows, { align: alignMap[rec.halign] || 'c', verticalAlign: rec.valign });
}

function partitionBits(bytes, index) {
  const b = bytes[Math.floor(index / 4)];
  if (b == null) return 0;
  return (b >> ((index % 4) * 2)) & 0x03;
}

function partitionStyle(bits) {
  return bits === 1 ? 'solid' : bits === 2 ? 'dashed' : bits === 3 ? 'dotted' : null;
}

function convertMatrix(rec, ctx) {
  const cells = [];
  for (const item of rec.items || []) {
    if (item && item.type === 'line') cells.push(item.items ? convertSequence(item.items, ctx) : []);
  }
  const rows = [];
  const cols = Math.max(1, rec.cols);
  for (let r = 0; r < rec.rows; r++) {
    const row = [];
    for (let c = 0; c < cols; c++) row.push(cells[r * cols + c] || []);
    rows.push(row);
  }
  const align = { 1: 'l', 2: 'c', 3: 'r' }[rec.hJust] || 'c';
  const colLines = [];
  for (let c = 0; c < cols - 1; c++) {
    const style = partitionStyle(partitionBits(rec.colPartitions, c + 1));
    if (style) colLines.push({ after: c, style });
  }
  const rowLines = [];
  for (let r = 0; r < rec.rows - 1; r++) {
    const style = partitionStyle(partitionBits(rec.rowPartitions, r + 1));
    if (style) rowLines.push({ after: r, style });
  }
  const props = { fence: null, align, colAligns: Array.from({ length: cols }, () => align) };
  if (colLines.length) props.colLines = colLines;
  if (rowLines.length) props.rowLines = rowLines;
  const borderLeft = partitionStyle(partitionBits(rec.colPartitions, 0));
  const borderRight = partitionStyle(partitionBits(rec.colPartitions, cols));
  const borderTop = partitionStyle(partitionBits(rec.rowPartitions, 0));
  const borderBottom = partitionStyle(partitionBits(rec.rowPartitions, rec.rows));
  if (borderLeft) props.borderLeft = borderLeft;
  if (borderRight) props.borderRight = borderRight;
  if (borderTop) props.borderTop = borderTop;
  if (borderBottom) props.borderBottom = borderBottom;
  return A.matrix(rows, props);
}

/**
 * Convert MTEF bytes (raw stream, Equation Native stream or parsed result)
 * into a Formularly AST document.
 */
export function mtefToAst(input, opts = {}) {
  const parsed = input && input.header && input.records && input.definitions ? input : parseMtef(input);
  const kind = opts.kind || opts.style || (parsed.header.inline ? 'inline' : 'display');
  const ctx = {
    defs: parsed.definitions,
    colorIndex: 0,
    pendingPre: null,
    warnings: [],
  };
  const children = convertSequence(parsed.records, ctx);
  const doc = A.createMath(children, { style: kind });
  parsed.warnings.push(...ctx.warnings);
  return doc;
}

/** Convert MTEF bytes to Formularly's LaTeX linearisation. */
export function mtefToLatex(input, opts = {}) {
  const ast = mtefToAst(input, opts);
  return toLatex(ast, opts);
}

// ---------------------------------------------------------------------------
// Source detection and own-equation conversion
// ---------------------------------------------------------------------------
function isWmfBytes(bytes) {
  if (bytes.length < 18) return false;
  if (u32le(bytes, 0) === PLACEABLE_KEY) return true;
  const type = u16le(bytes, 0);
  const headerWords = u16le(bytes, 2);
  const version = u16le(bytes, 4);
  return (type === 1 || type === 2) && headerWords === 9 && (version === 0x0300 || version === 0x0100);
}

/**
 * Pull MTEF bytes and geometry out of any supported carrier: raw MTEF,
 * Equation Native stream, OLE compound file, WMF preview, or an object with
 * ``mtef``/``wmf``/``ole`` byte fields.
 */
export function extractMtefEquation(input, opts = {}) {
  const result = {
    mtef: null,
    source: null,
    ole: null,
    wmf: null,
    progId: opts.progId || null,
    clipboardFormat: null,
    baseline16ths: null,
    baselinePt: null,
    widthPt: null,
    heightPt: null,
    frameRect: null,
    warnings: [],
  };
  const useWmf = (bytes) => {
    const wmf = parseWmf(bytes);
    result.wmf = wmf;
    if (wmf.baseline16ths != null) {
      result.baseline16ths = wmf.baseline16ths;
      result.baselinePt = wmf.baselinePt;
    }
    if (wmf.widthPt != null) result.widthPt = wmf.widthPt;
    if (wmf.heightPt != null) result.heightPt = wmf.heightPt;
    if (wmf.frameRect) result.frameRect = wmf.frameRect;
    return wmf.appsMfcc ? wmf.appsMfcc.mtef : null;
  };
  const useOle = (bytes) => {
    const ole = readMtefOle(bytes);
    result.ole = ole;
    if (ole.progId) result.progId = ole.progId;
    result.clipboardFormat = ole.header ? ole.header.clipboardFormat : null;
    return ole.mtef;
  };
  if (input && typeof input === 'object' && !(input instanceof Uint8Array) && !ArrayBuffer.isView(input) && !(input instanceof ArrayBuffer)) {
    if (input.ole) {
      try { result.mtef = useOle(toBytes(input.ole)); result.source = 'equation-native'; } catch (err) { result.warnings.push(String(err.message || err)); }
    }
    if (input.wmf) {
      const fromWmf = useWmf(toBytes(input.wmf));
      if (!result.mtef && fromWmf) { result.mtef = fromWmf; result.source = 'apps-mfcc'; }
    }
    if (!result.mtef && input.mtef) {
      const bytes = toBytes(input.mtef);
      const native = looksLikeEquationNative(bytes) ? parseEquationNative(bytes) : null;
      result.mtef = native ? native.mtef : bytes;
      if (native) result.clipboardFormat = native.header.clipboardFormat;
      result.source = 'equation-native';
    }
    if (input.progId) result.progId = input.progId;
    if (input.baseline16ths != null) {
      result.baseline16ths = input.baseline16ths;
      result.baselinePt = input.baseline16ths / 16;
    }
    if (input.widthPt != null) result.widthPt = input.widthPt;
    if (input.heightPt != null) result.heightPt = input.heightPt;
  } else {
    const bytes = toBytes(input);
    if (isCompoundFile(bytes)) {
      result.mtef = useOle(bytes);
      result.source = 'equation-native';
    } else if (looksLikeEquationNative(bytes)) {
      const native = parseEquationNative(bytes);
      result.mtef = native.mtef;
      result.clipboardFormat = native.header.clipboardFormat;
      result.source = 'equation-native';
    } else if (isWmfBytes(bytes)) {
      const fromWmf = useWmf(bytes);
      if (fromWmf) { result.mtef = fromWmf; result.source = 'apps-mfcc'; }
    } else if (bytes.length >= 10 && bytes[0] === MTEF_VERSION) {
      result.mtef = bytes;
      result.source = 'mtef';
    } else {
      throw new MtefError('unknown-source', 'Unrecognised equation container');
    }
  }
  if (!result.mtef) throw new MtefError('missing-mtef', 'No MTEF data found in the equation object');
  if (opts.wmf && !result.wmf) useWmf(toBytes(opts.wmf));
  try {
    result.parsed = parseMtef(result.mtef);
  } catch (err) {
    const copy = result.wmf && result.wmf.appsMfcc ? result.wmf.appsMfcc.mtef : null;
    if (!copy || copy === result.mtef) throw err;
    result.warnings.push(`equation stream rejected: ${err.message || err}`);
    result.parsed = parseMtef(copy);
    result.mtef = copy;
    result.source = 'apps-mfcc';
  }
  result.kind = opts.kind || (result.parsed.header.inline ? 'inline' : 'display');
  result.ast = mtefToAst(result.parsed, { kind: result.kind });
  result.latex = toLatex(result.ast);
  return result;
}

/**
 * Convert a DSMT equation carrier into a sealed Formularly equation
 * object.  ``opts.id``, ``opts.now`` and ``opts.rev`` make the output
 * deterministic for documents and tests.
 */
export function convertMtefObject(input, opts = {}) {
  const extracted = extractMtefEquation(input, opts);
  const mtefExtra = {
    format: 'mtef',
    version: extracted.parsed.header.version,
    application: extracted.parsed.header.applicationKey,
    platform: extracted.parsed.header.platform,
    product: extracted.parsed.header.product,
    productVersion: extracted.parsed.header.productVersion,
    productSubversion: extracted.parsed.header.productSubversion,
    inline: extracted.parsed.header.inline,
    source: extracted.source,
  };
  if (extracted.progId) mtefExtra.progId = extracted.progId;
  if (extracted.clipboardFormat != null) mtefExtra.clipboardFormat = extracted.clipboardFormat;
  if (extracted.baseline16ths != null) {
    mtefExtra.baseline16ths = extracted.baseline16ths;
    mtefExtra.baselinePt = extracted.baselinePt;
  }
  if (extracted.widthPt != null) mtefExtra.widthPt = extracted.widthPt;
  if (extracted.heightPt != null) mtefExtra.heightPt = extracted.heightPt;
  const buildOpts = {
    kind: extracted.kind,
    source: opts.source || 'import',
    id: opts.id,
    rev: opts.rev,
    now: opts.now,
    created: opts.created,
    updated: opts.updated,
    style: opts.style,
    fontSize: opts.fontSize,
    color: opts.color,
    dpi: opts.dpi,
    media: opts.media,
    metadata: {
      ...(opts.metadata || {}),
      convertedFrom: 'mtef',
    },
    extra: {
      ...(opts.extra || {}),
      mtef: mtefExtra,
    },
  };
  if (opts.render !== undefined) buildOpts.render = opts.render;
  if (opts.renderInfo) buildOpts.renderInfo = opts.renderInfo;
  if (opts.render !== false && !opts.renderInfo) {
    // An empty DSMT equation has no ink; reuse the preview dimensions so
    // the record still carries a valid, positive render box.
    const metrics = renderEquationMetrics(extracted.ast, {
      fontSize: opts.fontSize ?? opts.font_size_pt,
      color: opts.color,
      dpi: opts.dpi,
    });
    if (!(metrics.render.width_pt > 0) && extracted.widthPt > 0) {
      const heightPt = extracted.heightPt > 0 ? extracted.heightPt : metrics.render.height_pt;
      let depthPt = extracted.baselinePt != null ? extracted.baselinePt : metrics.render.depth_pt;
      if (!(depthPt >= 0)) depthPt = 0;
      if (depthPt > heightPt) depthPt = heightPt;
      buildOpts.render = false;
      buildOpts.renderInfo = {
        font_size_pt: metrics.render.font_size_pt,
        width_pt: extracted.widthPt,
        height_pt: heightPt,
        depth_pt: depthPt,
        dpi: metrics.render.dpi,
        color: metrics.render.color,
      };
    }
  }
  return buildEquationObject(extracted.ast, buildOpts);
}

// ---------------------------------------------------------------------------
// Legacy package scanning (DOCX / PPTX entry maps)
// ---------------------------------------------------------------------------
function entryMap(entries) {
  const map = new Map();
  if (!entries) return map;
  if (entries instanceof Map) {
    for (const [name, data] of entries) map.set(name, toBytes(data));
    return map;
  }
  if (Array.isArray(entries)) {
    for (const entry of entries) {
      if (!entry) continue;
      map.set(entry.name, toBytes(entry.data ?? entry.bytes ?? new Uint8Array(0)));
    }
    return map;
  }
  for (const [name, data] of Object.entries(entries)) map.set(name, toBytes(data));
  return map;
}

function attrOf(tag, name) {
  const escaped = name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const re = new RegExp(`\\b${escaped}\\s*=\\s*"([^"]*)"`, 'i');
  const m = re.exec(tag);
  return m ? m[1] : null;
}

function relsPartName(part) {
  const slash = part.lastIndexOf('/');
  const dir = slash >= 0 ? part.slice(0, slash + 1) : '';
  const base = slash >= 0 ? part.slice(slash + 1) : part;
  return `${dir}_rels/${base}.rels`;
}

function resolveTarget(part, target) {
  if (!target) return null;
  if (target.startsWith('/')) return target.slice(1).replace(/^\/+/, '');
  const dir = part.includes('/') ? part.slice(0, part.lastIndexOf('/')) : '';
  const parts = (dir ? dir.split('/') : []).concat(target.split('/'));
  const out = [];
  for (const p of parts) {
    if (!p || p === '.') continue;
    if (p === '..') out.pop();
    else out.push(p);
  }
  return out.join('/');
}

function parseRels(entries, part) {
  const relsName = relsPartName(part);
  const bytes = entries.get(relsName);
  if (!bytes) return new Map();
  const xml = utf8(bytes);
  const out = new Map();
  for (const m of xml.matchAll(/<Relationship\b[^>]*>/g)) {
    const tag = m[0];
    const id = attrOf(tag, 'Id');
    const target = attrOf(tag, 'Target');
    const type = attrOf(tag, 'Type');
    const targetMode = attrOf(tag, 'TargetMode');
    if (id) out.set(id, { id, target, type, targetMode, resolved: targetMode === 'External' ? target : resolveTarget(part, target) });
  }
  return out;
}

const WORD_PART_RE = /^word\/(?:document|header\d*|footer\d*|footnotes|endnotes|comments|glossary\/document|glossary\/header\d*|glossary\/footer\d*)\.xml$/;
const PPT_PART_RE = /^ppt\/(?:slides\/slide\d+|notesSlides\/notesSlide\d+|slideLayouts\/slideLayout\d+|slideMasters\/slideMaster\d+|notesMasters\/notesMaster\d+|handoutMasters\/handoutMaster\d+)\.xml$/;

/**
 * Find DSMT OLE equations in a DOCX/PPTX entry map.  Each result carries
 * the resolved OLE and picture parts plus the package anchor details.
 */
export function scanMtefPackage(entries) {
  const map = entryMap(entries);
  const results = [];
  let index = 0;
  for (const part of [...map.keys()].sort()) {
    const isWord = WORD_PART_RE.test(part);
    const isPpt = PPT_PART_RE.test(part);
    if (!isWord && !isPpt) continue;
    const xml = utf8(map.get(part));
    const rels = parseRels(map, part);
    if (isWord) {
      const objectRe = /<w:object\b[^>]*>[\s\S]*?<\/w:object>/g;
      let match;
      while ((match = objectRe.exec(xml)) !== null) {
        const m = match;
        const block = m[0];
        const oleTag = /<o:OLEObject\b[^>]*>/i.exec(block);
        if (!oleTag) continue;
        const progId = attrOf(oleTag[0], 'ProgID');
        if (!isDsmtProgId(progId)) continue;
        const oleRid = attrOf(oleTag[0], 'r:id');
        const imageTag = /<v:imagedata\b[^>]*>/i.exec(block);
        const imageRid = imageTag ? attrOf(imageTag[0], 'r:id') : null;
        const oleRel = oleRid ? rels.get(oleRid) : null;
        const imageRel = imageRid ? rels.get(imageRid) : null;
        const olePart = oleRel ? oleRel.resolved : null;
        const imagePart = imageRel ? imageRel.resolved : null;
        const openTag = block.slice(0, block.indexOf('>') + 1);
        const shapeTag = /<v:shape\b[^>]*>/i.exec(block);
        // Locate the enclosing run to pick up its baseline lowering.
        const runStart = xml.lastIndexOf('<w:r>', m.index);
        const runStartAlt = xml.lastIndexOf('<w:r ', m.index);
        const runFrom = Math.max(runStart, runStartAlt);
        const runEnd = xml.indexOf('</w:r>', m.index + block.length);
        const run = runFrom >= 0 && runEnd >= 0 ? xml.slice(runFrom, runEnd + 6) : '';
        const posTag = /<w:position\b[^>]*>/.exec(run);
        const positionHalfPoints = posTag ? Number(attrOf(posTag[0], 'w:val')) : null;
        results.push({
          index: index++,
          host: 'docx',
          part,
          progId,
          anchor: 'object',
          olePart,
          imagePart,
          oleBytes: olePart && map.has(olePart) ? map.get(olePart) : null,
          imageBytes: imagePart && map.has(imagePart) ? map.get(imagePart) : null,
          positionHalfPoints: Number.isFinite(positionHalfPoints) ? positionHalfPoints : null,
          dxaOrig: attrOf(openTag, 'w:dxaOrig'),
          dyaOrig: attrOf(openTag, 'w:dyaOrig'),
          shapeStyle: shapeTag ? attrOf(shapeTag[0], 'style') : null,
          block,
        });
      }
    } else {
      const frameRe = /<p:graphicFrame\b[^>]*>[\s\S]*?<\/p:graphicFrame>/g;
      let frameMatch;
      while ((frameMatch = frameRe.exec(xml)) !== null) {
        const frame = frameMatch[0];
        const oleTags = [];
        const oleRe = /<p:oleObj\b[^>]*>/g;
        let oleMatch;
        while ((oleMatch = oleRe.exec(frame)) !== null) oleTags.push(oleMatch[0]);
        const matched = oleTags
          .map((tag) => ({ tag, progId: attrOf(tag, 'progId') || attrOf(tag, 'progID') }))
          .filter((hit) => isDsmtProgId(hit.progId));
        if (!matched.length) continue;
        const hit = matched[0];
        const rid = attrOf(hit.tag, 'r:id');
        const oleRel = rid ? rels.get(rid) : null;
        const olePart = oleRel ? oleRel.resolved : null;
        const blip = /<a:blip\b[^>]*>/.exec(frame);
        const blipRid = blip ? (attrOf(blip[0], 'r:embed') || attrOf(blip[0], 'r:link')) : null;
        const imageRel = blipRid ? rels.get(blipRid) : null;
        const imagePart = imageRel ? imageRel.resolved : null;
        const xfrmBlock = /<p:xfrm\b[^>]*>[\s\S]*?<\/p:xfrm>/.exec(frame);
        const xfrmScope = xfrmBlock ? xfrmBlock[0] : frame;
        const offTag = /<a:off\b[^>]*>/.exec(xfrmScope);
        const extTag = /<a:ext\b[^>]*>/.exec(xfrmScope);
        let xfrm = null;
        if (offTag || extTag) {
          xfrm = {};
          if (offTag) {
            const x = attrOf(offTag[0], 'x');
            const y = attrOf(offTag[0], 'y');
            if (x != null) xfrm.x = Number(x);
            if (y != null) xfrm.y = Number(y);
          }
          if (extTag) {
            const cx = attrOf(extTag[0], 'cx');
            const cy = attrOf(extTag[0], 'cy');
            if (cx != null) xfrm.cx = Number(cx);
            if (cy != null) xfrm.cy = Number(cy);
          }
        }
        results.push({
          index: index++,
          host: 'pptx',
          part,
          progId: hit.progId,
          anchor: 'oleObj',
          olePart,
          imagePart,
          oleBytes: olePart && map.has(olePart) ? map.get(olePart) : null,
          imageBytes: imagePart && map.has(imagePart) ? map.get(imagePart) : null,
          xfrm,
          imgW: attrOf(hit.tag, 'imgW'),
          imgH: attrOf(hit.tag, 'imgH'),
          block: frame,
          tag: hit.tag,
        });
      }
    }
  }
  return results;
}

/**
 * Convert every DSMT OLE equation found in a DOCX/PPTX entry map into
 * sealed Formularly equation objects.  Returns the converted equations with
 * their package anchors; a package writer replaces the legacy OLE anchors
 * with the new equation objects and pictures.
 */
export function convertMtefPackage(entries, opts = {}) {
  const objects = scanMtefPackage(entries);
  const equations = [];
  const skipped = [];
  for (let i = 0; i < objects.length; i++) {
    const item = objects[i];
    try {
      const id = typeof opts.id === 'function' ? opts.id(item, i) : opts.id;
      const now = typeof opts.now === 'function' ? opts.now(item, i) : opts.now;
      const converted = convertMtefObject(
        { ole: item.oleBytes || undefined, wmf: item.imageBytes || undefined, progId: item.progId },
        {
          id,
          now,
          rev: opts.rev,
          kind: opts.kind || (item.host === 'pptx' ? 'display' : undefined),
          metadata: opts.metadata,
          style: opts.style,
          dpi: opts.dpi,
          source: opts.source || 'import',
        },
      );
      const extra = converted.extra && converted.extra.mtef ? converted.extra.mtef : {};
      equations.push({
        index: item.index,
        host: item.host,
        part: item.part,
        progId: item.progId,
        anchor: item.anchor,
        olePart: item.olePart,
        imagePart: item.imagePart,
        oleBytes: item.oleBytes,
        imageBytes: item.imageBytes,
        positionHalfPoints: item.positionHalfPoints ?? null,
        dxaOrig: item.dxaOrig ?? null,
        dyaOrig: item.dyaOrig ?? null,
        xfrm: item.xfrm ?? null,
        object: converted,
        id: converted.id,
        kind: converted.kind,
        latex: converted.latex,
        ast: converted.ast,
        source: extra.source || null,
        baseline16ths: extra.baseline16ths ?? null,
        baselinePt: extra.baselinePt ?? null,
        widthPt: extra.widthPt ?? null,
        heightPt: extra.heightPt ?? null,
      });
    } catch (err) {
      skipped.push({
        index: item.index,
        part: item.part,
        progId: item.progId,
        code: err && err.code ? err.code : null,
        reason: String((err && err.message) || err),
      });
    }
  }
  return { ok: skipped.length === 0, converted: equations.length, equations, skipped };
}

export default {
  MTEF_VERSION,
  EQUATION_NATIVE_HEADER_SIZE,
  DSMT_PROGIDS,
  DSMT_CLSID,
  MtefError,
  toBytes,
  parseMtef,
  mtefToAst,
  mtefToLatex,
  parseWmf,
  extractMtefFromWmf,
  isCompoundFile,
  readCompoundFile,
  parseCompObj,
  parseEquationNative,
  isDsmtProgId,
  readMtefOle,
  extractMtefEquation,
  convertMtefObject,
  scanMtefPackage,
  convertMtefPackage,
};

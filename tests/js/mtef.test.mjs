import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import {
  MTEF_VERSION, EQUATION_NATIVE_HEADER_SIZE, DSMT_CLSID,
  MtefError, parseMtef, mtefToAst, mtefToLatex,
  parseWmf, extractMtefFromWmf, isCompoundFile, readCompoundFile, parseCompObj,
  parseEquationNative, isDsmtProgId, readMtefOle,
  extractMtefEquation, convertMtefObject, scanMtefPackage,
  convertMtefPackage,
} from '../../app/js/core/mtef.js';
import { verifyEquationObject, parseEquationObject } from '../../app/js/core/equation-object.js';
import { parseLatex, toLatex } from '../../app/js/core/latex.js';

// ---------------------------------------------------------------------------
// MTEF / WMF / CFB builders for the synthetic cases
// ---------------------------------------------------------------------------
const enc = new TextEncoder();
function concat(...parts) {
  const chunks = parts.map((p) => (p instanceof Uint8Array ? p : Uint8Array.from(p)));
  const out = new Uint8Array(chunks.reduce((n, c) => n + c.length, 0));
  let at = 0;
  for (const c of chunks) { out.set(c, at); at += c.length; }
  return out;
}
const u8 = (v) => Uint8Array.of(v & 0xff);
const u16 = (v) => Uint8Array.of(v & 0xff, (v >>> 8) & 0xff);
const i16 = (v) => u16(v & 0xffff);
const u32 = (v) => Uint8Array.of(v & 0xff, (v >>> 8) & 0xff, (v >>> 16) & 0xff, (v >>> 24) & 0xff);
const cstr = (s) => concat(enc.encode(s), [0]);
const ascii = (s) => enc.encode(s);

function signedByte(value) {
  if (value >= -128 && value < 127) return u8(value + 128);
  return concat([255], u16((value + 32768) & 0xffff));
}

function dimArray(dims) {
  const nibbles = [];
  for (const d of dims) {
    nibbles.push(d.units & 0xf);
    for (const ch of String(d.text)) {
      if (ch >= '0' && ch <= '9') nibbles.push(Number(ch));
      else if (ch === '.') nibbles.push(0xa);
      else if (ch === '-') nibbles.push(0xb);
    }
    nibbles.push(0xf);
  }
  const bytes = [];
  for (let i = 0; i < nibbles.length; i += 2) bytes.push((nibbles[i] << 4) | (nibbles[i + 1] ?? 0));
  return concat(u8(dims.length), bytes);
}

const encodingDef = (name) => concat(u8(19), cstr(name));
const fontDef = (encIndex, name) => concat(u8(17), u8(encIndex), cstr(name));
const colorDef = (rgb, options = 0) => concat(u8(16), u8(options), ...rgb.map((v) => u16(v)));
const colorRef = (index) => concat(u8(15), u8(index));
const typesize = (size) => u8(10 + size);
const end = () => u8(0);
const ruler = (stops) => concat(u8(7), u8(stops.length), ...stops.map((s) => concat(u8(s.type), u16(s.offset))));

function eqnPrefs({
  sizes = [{ units: 2, text: '12' }],
  spaces = [{ units: 4, text: '150' }],
  styles = [{ fontIndex: 1, charStyle: 2 }],
} = {}) {
  return concat(
    u8(18), u8(0), dimArray(sizes), dimArray(spaces), u8(styles.length),
    ...styles.map((s) => concat(s.fontIndex === 0 ? u8(0) : concat(u8(s.fontIndex), u8(s.charStyle ?? 0)))),
  );
}

function prelude() {
  return concat(
    encodingDef('WinAllBasicCodePages'),
    fontDef(5, 'Times New Roman'),
    fontDef(3, 'Symbol'),
    fontDef(5, 'Courier New'),
    fontDef(4, 'MT Extra'),
    eqnPrefs(),
    typesize(0),
  );
}

function buildMtef(records, { inline = false, app = 'DSMT6', version = 5, includePrelude = true, finalEnd = true } = {}) {
  return concat(
    [version, 1, 0, 6, 7], cstr(app), u8(inline ? 1 : 0),
    includePrelude ? prelude() : [],
    ...records, finalEnd ? end() : [],
  );
}

function embellRec(kind, options = 0) {
  return concat(u8(6), u8(options), u8(kind));
}

function charRec(mtcode, typeface = 3, opts = {}) {
  let options = 0;
  if (opts.embell) options |= 0x01;
  if (opts.funcStart) options |= 0x02;
  if (opts.font8 != null) options |= 0x04;
  if (opts.nudge) options |= 0x08;
  if (opts.font16 != null) options |= 0x10;
  if (opts.noMtcode) options |= 0x20;
  const parts = [u8(2), u8(options)];
  if (opts.nudge) parts.push(u8(opts.nudge.dx + 128), u8(opts.nudge.dy + 128));
  parts.push(signedByte(typeface));
  if (!opts.noMtcode) parts.push(u16(mtcode));
  if (opts.font8 != null) parts.push(u8(opts.font8));
  if (opts.font16 != null) parts.push(u16(opts.font16));
  if (opts.embell) {
    const items = opts.embell.map((e) => (typeof e === 'number' ? embellRec(e) : e));
    parts.push(concat(...items), end());
  }
  return concat(...parts);
}

function lineRec(items, opts = {}) {
  const options = (opts.null ? 0x01 : 0) | (opts.ruler ? 0x02 : 0)
    | (opts.lspace != null ? 0x04 : 0) | (opts.nudge ? 0x08 : 0);
  const parts = [u8(1), u8(options)];
  if (opts.nudge) parts.push(u8(opts.nudge.dx + 128), u8(opts.nudge.dy + 128));
  if (opts.lspace != null) parts.push(u16(opts.lspace));
  if (opts.ruler) parts.push(ruler(opts.ruler));
  if (!opts.null) parts.push(concat(...items), end());
  return concat(...parts);
}

function tmplRec(selector, variation, items, opts = {}) {
  const parts = [u8(3), u8(opts.nudge ? 0x08 : 0)];
  if (opts.nudge) parts.push(u8(opts.nudge.dx + 128), u8(opts.nudge.dy + 128));
  parts.push(u8(selector));
  if (variation >= 0x80) parts.push(u8((variation & 0x7f) | 0x80), u8((variation >>> 8) & 0xff));
  else parts.push(u8(variation));
  parts.push(u8(opts.templateOptions ?? 0));
  parts.push(concat(...items), end());
  return concat(...parts);
}

function pileRec(lines, opts = {}) {
  const parts = [u8(4), u8(opts.ruler ? 0x02 : 0), u8(opts.halign ?? 2), u8(opts.valign ?? 1)];
  if (opts.ruler) parts.push(ruler(opts.ruler));
  parts.push(concat(...lines), end());
  return concat(...parts);
}

function matrixRec(rows, cols, cells, opts = {}) {
  const rowBytes = Math.ceil((rows + 1) / 4);
  const colBytes = Math.ceil((cols + 1) / 4);
  return concat(
    u8(5), u8(0), u8(opts.valign ?? 1), u8(opts.hJust ?? 2), u8(opts.vJust ?? 1), u8(rows), u8(cols),
    Uint8Array.from(opts.rowPartitions || new Array(rowBytes).fill(0)),
    Uint8Array.from(opts.colPartitions || new Array(colBytes).fill(0)),
    ...cells, end(),
  );
}

function wrapEquationNative(mtef, { cf = 0xc2d7 } = {}) {
  const reserved = Uint8Array.from([0x34, 0x00, 0xe3, 0x00, 0x90, 0x4e, 0x54, 0x00, 0, 0, 0, 0, 0x0c, 0x00, 0xe3, 0x00]);
  return concat(u16(28), u32(0x00020000), u16(cf), u32(mtef.length), reserved, mtef);
}

function lenString(s) {
  const raw = concat(enc.encode(s), [0]);
  return concat(u32(raw.length), raw);
}

const DSMT_CLSID_BYTES = Uint8Array.from([
  0x03, 0xce, 0x02, 0x00, 0x00, 0x00, 0x00, 0x00,
  0xc0, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x46,
]);

function buildCompObj({ progId = 'Equation.DSMT4', userType = '\x4d\x61\x74\x68\x54\x79\x70\x65 6.0 Equation', clipboard = '\x4d\x61\x74\x68\x54\x79\x70\x65 EF' } = {}) {
  return concat(
    u16(1), u16(0xfffe), u32(0x00000a03), u32(0xffffffff), DSMT_CLSID_BYTES,
    lenString(userType), lenString(clipboard), lenString(progId),
    u32(0x71b239f4), u32(0),
  );
}

function escapeRecord(escape, payload) {
  const pad = payload.length % 2 ? Uint8Array.of(0) : new Uint8Array(0);
  const words = (10 + payload.length + pad.length) / 2;
  return concat(u32(words), u16(0x0626), u16(escape), u16(payload.length), payload, pad);
}

function buildWmf(mtefBytes, {
  baseline16ths = 192, widthUnits = 3072, heightUnits = 1120, placeable = true,
  vendor = 'Design Science, Inc.', frame = true, includeCopy = true,
} = {}) {
  const records = [escapeRecord(15, concat(ascii('\x4d\x61\x74\x68\x54\x79\x70\x65'), u16(0), u16(baseline16ths)))];
  if (frame) {
    const rect = concat(
      u32(0xffffffff), i16(0), i16(16), i16(0),
      u32((-64) >>> 0), u32((-67) >>> 0),
      u32((-64 + widthUnits) >>> 0), u32((-67 + heightUnits) >>> 0),
    );
    records.push(escapeRecord(15, rect));
  }
  if (mtefBytes && includeCopy) {
    const apps = concat(ascii('AppsMFCC'), u16(1), u32(mtefBytes.length), u32(mtefBytes.length), cstr(vendor), mtefBytes);
    records.push(escapeRecord(15, apps));
  }
  records.push(escapeRecord(15, Uint8Array.from([0xff, 0xff, 0xff, 0xff, 1, 0, 0, 0, 0, 0])));
  const body = concat(...records);
  const sizeWords = (18 + body.length) / 2;
  let out = concat(u16(1), u16(9), u16(0x0300), u32(sizeWords), u16(0), u32(0), u16(0), body);
  if (placeable) {
    out = concat(
      u32(0x9ac6cdd7), u16(0), i16(0), i16(0), i16(widthUnits), i16(heightUnits),
      u16(2305), u32(0), u16(0), out,
    );
  }
  return out;
}

// Minimal CFB v3 writer: small streams live in the mini stream, large ones in FAT.
function buildCfb(streams, { rootClsid = DSMT_CLSID_BYTES } = {}) {
  const ENDOFCHAIN = 0xfffffffe;
  const FREESECT = 0xffffffff;
  const FATSECT = 0xfffffffd;
  const NOSTREAM = 0xffffffff;
  const SECTOR = 512;
  const MINI = 64;
  const CUTOFF = 4096;
  const entries = Object.entries(streams).map(([name, data]) => ({
    name, data: data instanceof Uint8Array ? data : Uint8Array.from(data),
  }));
  const keyOf = (name) => ({
    length: name.length,
    upper: [...name].map((ch) => {
      const up = ch.toUpperCase();
      return up.length === 1 ? up.charCodeAt(0) : ch.charCodeAt(0);
    }),
  });
  const sorted = [...entries].sort((a, b) => {
    const ka = keyOf(a.name); const kb = keyOf(b.name);
    if (ka.length !== kb.length) return ka.length - kb.length;
    for (let i = 0; i < ka.upper.length; i++) if (ka.upper[i] !== kb.upper[i]) return ka.upper[i] - kb.upper[i];
    return 0;
  });
  const miniFAT = [];
  let miniBytes = 0;
  for (const e of entries) {
    if (e.data.length === 0) { e.start = ENDOFCHAIN; continue; }
    if (e.data.length < CUTOFF) {
      e.mini = true;
      e.start = miniFAT.length;
      const count = Math.ceil(e.data.length / MINI);
      for (let i = 0; i < count; i++) miniFAT.push(i === count - 1 ? ENDOFCHAIN : miniFAT.length + 1);
      miniBytes = Math.max(miniBytes, (e.start + count) * MINI);
    }
  }
  const miniStream = new Uint8Array(miniBytes ? Math.ceil(miniBytes / MINI) * MINI : 0);
  for (const e of entries) if (e.mini) miniStream.set(e.data, e.start * MINI);
  const dirEntries = [{
    name: 'Root Entry', type: 5, clsid: rootClsid, start: ENDOFCHAIN, size: 0,
    left: NOSTREAM, right: NOSTREAM, child: NOSTREAM,
  }];
  sorted.forEach((e) => dirEntries.push({
    name: e.name, type: 2, clsid: new Array(16).fill(0), start: e.start, size: e.data.length,
    left: NOSTREAM, right: NOSTREAM, child: NOSTREAM,
  }));
  const buildTree = (lo, hi) => {
    if (lo > hi) return NOSTREAM;
    const mid = Math.floor((lo + hi) / 2);
    dirEntries[mid].left = buildTree(lo, mid - 1);
    dirEntries[mid].right = buildTree(mid + 1, hi);
    return mid;
  };
  if (sorted.length) dirEntries[0].child = buildTree(1, sorted.length);
  const dirSectors = Math.ceil((dirEntries.length * 128) / SECTOR);
  const miniStreamSectors = miniStream.length ? Math.ceil(miniStream.length / SECTOR) : 0;
  const miniFATSectors = miniFAT.length ? Math.ceil((miniFAT.length * 4) / SECTOR) : 0;
  const regularData = entries.filter((e) => !e.mini && e.data.length > 0);
  const dataSectors = regularData.reduce((n, e) => n + Math.ceil(e.data.length / SECTOR), 0);
  let fatSectors = 1;
  for (;;) {
    const total = fatSectors + dirSectors + miniStreamSectors + miniFATSectors + dataSectors;
    const needed = Math.ceil(total / (SECTOR / 4));
    if (needed === fatSectors) break;
    fatSectors = needed;
  }
  const totalSectors = fatSectors + dirSectors + miniStreamSectors + miniFATSectors + dataSectors;
  const fat = new Array(fatSectors * (SECTOR / 4)).fill(FREESECT);
  let cursor = 0;
  for (let i = 0; i < fatSectors; i++) { fat[cursor] = FATSECT; cursor += 1; }
  const dirStart = cursor;
  for (let i = 0; i < dirSectors; i++) { fat[cursor] = i === dirSectors - 1 ? ENDOFCHAIN : cursor + 1; cursor += 1; }
  let miniStart = ENDOFCHAIN;
  if (miniStreamSectors) {
    miniStart = cursor;
    for (let i = 0; i < miniStreamSectors; i++) { fat[cursor] = i === miniStreamSectors - 1 ? ENDOFCHAIN : cursor + 1; cursor += 1; }
  }
  let miniFatStart = ENDOFCHAIN;
  if (miniFATSectors) {
    miniFatStart = cursor;
    for (let i = 0; i < miniFATSectors; i++) { fat[cursor] = i === miniFATSectors - 1 ? ENDOFCHAIN : cursor + 1; cursor += 1; }
  }
  for (const e of regularData) {
    e.start = cursor;
    const count = Math.ceil(e.data.length / SECTOR);
    for (let i = 0; i < count; i++) { fat[cursor] = i === count - 1 ? ENDOFCHAIN : cursor + 1; cursor += 1; }
  }
  sorted.forEach((e, i) => { dirEntries[i + 1].start = e.start; });
  dirEntries[0].start = miniStart;
  dirEntries[0].size = miniStream.length;
  const file = new Uint8Array(512 + totalSectors * SECTOR);
  const putSector = (sid, bytes) => file.set(bytes, 512 + sid * SECTOR);
  const writeU32 = (buf, at, v) => {
    buf[at] = v & 0xff; buf[at + 1] = (v >>> 8) & 0xff; buf[at + 2] = (v >>> 16) & 0xff; buf[at + 3] = (v >>> 24) & 0xff;
  };
  for (let i = 0; i < fatSectors; i++) {
    const chunk = new Uint8Array(SECTOR);
    for (let j = 0; j < SECTOR / 4; j++) writeU32(chunk, j * 4, fat[i * (SECTOR / 4) + j]);
    putSector(i, chunk);
  }
  const dirBytes = new Uint8Array(dirSectors * SECTOR);
  dirEntries.forEach((e, i) => {
    const off = i * 128;
    for (let k = 0; k < e.name.length && k < 31; k++) {
      const code = e.name.charCodeAt(k);
      dirBytes[off + k * 2] = code & 0xff; dirBytes[off + k * 2 + 1] = code >>> 8;
    }
    const nameLen = (e.name.length + 1) * 2;
    dirBytes[off + 64] = nameLen & 0xff; dirBytes[off + 65] = nameLen >>> 8;
    dirBytes[66 + off] = e.type;
    dirBytes[67 + off] = 1;
    writeU32(dirBytes, off + 68, e.left >>> 0);
    writeU32(dirBytes, off + 72, e.right >>> 0);
    writeU32(dirBytes, off + 76, e.child >>> 0);
    if (e.clsid) for (let k = 0; k < 16; k++) dirBytes[off + 80 + k] = e.clsid[k];
    writeU32(dirBytes, off + 116, e.start >>> 0);
    writeU32(dirBytes, off + 120, e.size >>> 0);
  });
  for (let i = 0; i < dirSectors; i++) putSector(dirStart + i, dirBytes.subarray(i * SECTOR, (i + 1) * SECTOR));
  for (let i = 0; i < miniStreamSectors; i++) putSector(miniStart + i, miniStream.subarray(i * SECTOR, (i + 1) * SECTOR));
  if (miniFATSectors) {
    const mf = new Uint8Array(miniFATSectors * SECTOR).fill(0xff);
    miniFAT.forEach((v, i) => writeU32(mf, i * 4, v));
    for (let i = 0; i < miniFATSectors; i++) putSector(miniFatStart + i, mf.subarray(i * SECTOR, (i + 1) * SECTOR));
  }
  for (const e of regularData) {
    const count = Math.ceil(e.data.length / SECTOR);
    for (let i = 0; i < count; i++) {
      const chunk = new Uint8Array(SECTOR);
      chunk.set(e.data.subarray(i * SECTOR, (i + 1) * SECTOR));
      putSector(e.start + i, chunk);
    }
  }
  file.set([0xd0, 0xcf, 0x11, 0xe0, 0xa1, 0xb1, 0x1a, 0xe1], 0);
  const h16 = (at, v) => { file[at] = v & 0xff; file[at + 1] = (v >>> 8) & 0xff; };
  h16(24, 0x003e); h16(26, 3); h16(28, 0xfffe); h16(30, 9); h16(32, 6);
  writeU32(file, 44, fatSectors); writeU32(file, 48, dirStart); writeU32(file, 56, CUTOFF);
  writeU32(file, 60, miniFatStart); writeU32(file, 64, miniFATSectors);
  writeU32(file, 68, ENDOFCHAIN); writeU32(file, 72, 0);
  for (let i = 0; i < 109; i++) writeU32(file, 76 + i * 4, i < fatSectors ? i : FREESECT);
  return file;
}

function buildOle(mtef, { progId = 'Equation.DSMT4', clipboardFormat = 0xc2d7 } = {}) {
  return buildCfb({
    '\x01CompObj': buildCompObj({ progId }),
    '\x01Ole': concat(u16(1), u32(0x00020008), new Uint8Array(12)),
    '\x03ObjInfo': Uint8Array.from([0, 0, 3, 0, 4, 0]),
    'Equation Native': wrapEquationNative(mtef, { cf: clipboardFormat }),
  });
}

function quadraticMtef({ inline = true } = {}) {
  const sup2 = tmplRec(28, 0, [lineRec([], { null: true }), lineRec([charRec(0x32, 8)])]);
  const rootBody = lineRec([charRec(0x62, 3), sup2, charRec(0x2212, 6), charRec(0x34, 8), charRec(0x61, 3), charRec(0x63, 3)]);
  const root = tmplRec(10, 0, [rootBody]);
  const numerator = lineRec([charRec(0x2212, 6), charRec(0x62, 3), charRec(0xb1, 6), root]);
  const denominator = lineRec([charRec(0x32, 8), charRec(0x61, 3)]);
  const frac = tmplRec(11, 0, [numerator, denominator]);
  return buildMtef([lineRec([charRec(0x78, 3), charRec(0x3d, 6), frac])], { inline });
}

const QUADRATIC_LATEX = 'x=\\frac{-b\\pm \\sqrt{b^{2}-4ac}}{2a}';

// ---------------------------------------------------------------------------
// MTEF parsing and AST conversion
// ---------------------------------------------------------------------------
test('parses the MTEF v5 header, definitions and preferences', () => {
  const mtef = quadraticMtef();
  const parsed = parseMtef(mtef);
  assert.equal(parsed.header.version, MTEF_VERSION);
  assert.equal(parsed.header.platform, 1);
  assert.equal(parsed.header.product, 0);
  assert.equal(parsed.header.applicationKey, 'DSMT6');
  assert.equal(parsed.header.inline, true);
  assert.equal(parsed.consumed, mtef.length);
  assert.equal(parsed.trailingBytes, 0);
  assert.equal(parsed.definitions.encodings[0].name, 'WinAllBasicCodePages');
  assert.equal(parsed.definitions.encodings[0].index, 5);
  assert.deepEqual(parsed.definitions.fonts.map((f) => f.name), [
    'Times New Roman', 'Symbol', 'Courier New', 'MT Extra',
  ]);
  assert.equal(parsed.preferences.sizes[0].units, 'pt');
  assert.equal(parsed.preferences.sizes[0].value, 12);
  assert.equal(parsed.preferences.spaces[0].value, 150);
  assert.equal(parsed.preferences.spaces[0].units, '%');
  assert.equal(parsed.preferences.styles[0].fontIndex, 1);
  assert.equal(parsed.preferences.styles[0].charStyle, 2);
});

test('converts the quadratic formula MTEF to AST and LaTeX', () => {
  const mtef = quadraticMtef();
  const ast = mtefToAst(mtef);
  assert.equal(ast.type, 'math');
  assert.equal(ast.style, 'inline');
  assert.equal(ast.children.length, 3);
  assert.equal(ast.children[0].value, 'x');
  assert.equal(ast.children[1].value, '=');
  const frac = ast.children[2];
  assert.equal(frac.type, 'template');
  assert.equal(frac.template, 'frac');
  assert.equal(frac.slots.length, 2);
  const root = frac.slots[0].find((n) => n.template === 'root');
  assert.ok(root, 'numerator contains a root');
  assert.equal(root.props.index, false);
  const power = root.slots[0].find((n) => n.template === 'scripts');
  assert.ok(power, 'radicand contains a superscript');
  assert.equal(power.slots[2][0].value, '2');
  assert.equal(mtefToLatex(mtef), QUADRATIC_LATEX);
  // The serialised LaTeX re-parses to the same canonical text.
  const reparsed = parseLatex(QUADRATIC_LATEX, { style: 'inline' }).doc;
  assert.equal(toLatex(reparsed), QUADRATIC_LATEX);
});

test('display equations come from the MTEF options byte', () => {
  const mtef = buildMtef([lineRec([charRec(0x61, 3)])], { inline: false });
  const ast = mtefToAst(mtef);
  assert.equal(ast.style, 'display');
  assert.equal(mtefToLatex(mtef), 'a');
});

test('converts fences, intervals and template options', () => {
  const paren = buildMtef([lineRec([tmplRec(1, 3, [lineRec([charRec(0x78, 3)]), charRec(0x28, 6), charRec(0x29, 6)])])]);
  assert.equal(mtefToLatex(paren), '\\left( x \\right)');
  const interval = buildMtef([lineRec([tmplRec(9, 0x02 | 0x10, [lineRec([charRec(0x61, 3), charRec(0x2c, 6), charRec(0x62, 3)])])])]);
  assert.equal(mtefToLatex(interval), '\\left[ a,b \\right)');
  const brace = buildMtef([lineRec([tmplRec(2, 3, [lineRec([charRec(0x78, 3)]), charRec(0x7b, 6), charRec(0x7d, 6)])])]);
  assert.equal(mtefToLatex(brace), '\\left\\{ x \\right\\}');
});

test('converts integrals and summations with limits and operator bodies', () => {
  const integral = buildMtef([lineRec([tmplRec(15, 0x03, [
    lineRec([charRec(0x78, 3)]),
    lineRec([charRec(0x31, 8)]),
    lineRec([charRec(0x30, 8)]),
    charRec(0x222b, 6),
  ])])]);
  const integralAst = mtefToAst(integral);
  const nary = integralAst.children[0];
  assert.equal(nary.template, 'nary');
  assert.equal(nary.props.op, '∫');
  assert.equal(nary.props.integral, true);
  assert.equal(mtefToLatex(integral), '\\int_{0}^{1} x');

  const sum = buildMtef([lineRec([tmplRec(16, 0x43, [
    lineRec([charRec(0x61, 3)]),
    lineRec([charRec(0x221e, 6)]),
    lineRec([charRec(0x6e, 3), charRec(0x3d, 6), charRec(0x31, 8)]),
    charRec(0x2211, 6),
  ])])]);
  assert.equal(mtefToLatex(sum), '\\sum_{n=1}^{\\infty } a');
});

test('converts matrices, partitions and piles', () => {
  const matrix = buildMtef([matrixRec(2, 2, [
    lineRec([charRec(0x61, 3)]), lineRec([charRec(0x62, 3)]),
    lineRec([charRec(0x63, 3)]), lineRec([charRec(0x64, 3)]),
  ])]);
  assert.equal(mtefToLatex(matrix), '\\begin{matrix} a & b \\\\ c & d \\end{matrix}');
  const partitioned = buildMtef([matrixRec(2, 2, [
    lineRec([charRec(0x61, 3)]), lineRec([charRec(0x62, 3)]),
    lineRec([charRec(0x63, 3)]), lineRec([charRec(0x64, 3)]),
  ], { colPartitions: [0x04], rowPartitions: [0x04] })]);
  assert.equal(mtefToLatex(partitioned), '\\begin{array}{c|c} a & b \\\\ c & d \\end{array}');
  const pile = buildMtef([pileRec([lineRec([charRec(0x61, 3)]), lineRec([charRec(0x62, 3)])])]);
  assert.equal(mtefToLatex(pile), '\\begin{gathered} a \\\\ b \\end{gathered}');
});

test('converts embellishments, scripts, arrows, limits and boxes', () => {
  const accents = buildMtef([lineRec([
    charRec(0x78, 3, { embell: [9] }),
    charRec(0x79, 3, { embell: [17] }),
    charRec(0x7a, 3, { embell: [5] }),
    charRec(0x77, 3, { embell: [6] }),
    charRec(0x76, 3, { embell: [11] }),
  ])]);
  assert.equal(mtefToLatex(accents), '\\hat{x}\\overline{y}z\'w^{\\second }\\overrightarrow{v}');

  const scripts = buildMtef([lineRec([
    charRec(0x78, 3), tmplRec(29, 0, [lineRec([charRec(0x69, 3)]), lineRec([charRec(0x6e, 3)])]),
    charRec(0x79, 3), tmplRec(28, 0, [lineRec([], { null: true }), lineRec([charRec(0x32, 8)])]),
    tmplRec(29, 1, [lineRec([charRec(0x61, 3)]), lineRec([charRec(0x62, 3)])]),
    charRec(0x7a, 3),
  ])]);
  assert.equal(mtefToLatex(scripts), 'x_{i}^{n}y^{2}\\prescript{b}{a}{z}');

  const arrow = buildMtef([lineRec([tmplRec(14, 0x24, [
    lineRec([charRec(0x69, 3), charRec(0x67, 3)]),
    lineRec([], { null: true }),
    charRec(0x2192, 6),
  ])])]);
  assert.equal(mtefToLatex(arrow), '\\xrightarrow{ig}');

  const lim = buildMtef([lineRec([tmplRec(23, 0, [
    lineRec([charRec(0x6c, 2), charRec(0x69, 2), charRec(0x6d, 2)]),
    lineRec([charRec(0x78, 3), charRec(0x2192, 6), charRec(0x30, 8)]),
    lineRec([], { null: true }),
  ])])]);
  assert.equal(mtefToLatex(lim), '\\lim\\limits_{x\\to 0}');

  const box = buildMtef([lineRec([tmplRec(37, 0x01, [lineRec([charRec(0x78, 3)])])])]);
  assert.equal(mtefToLatex(box), '\\boxed[shape=rounded]{x}');
  const strike = buildMtef([lineRec([tmplRec(36, 0x01, [lineRec([charRec(0x78, 3)])])])]);
  assert.equal(mtefToLatex(strike), '\\cancel{x}');
  const dirac = buildMtef([lineRec([tmplRec(30, 3, [lineRec([charRec(0x61, 3)]), lineRec([charRec(0x62, 3)])])])]);
  assert.equal(mtefToLatex(dirac), '\\left\\langle a \\middle| b \\right\\rangle');
  const longdiv = buildMtef([lineRec([tmplRec(26, 1, [lineRec([charRec(0x61, 3)]), lineRec([charRec(0x62, 3)])])])]);
  assert.equal(mtefToLatex(longdiv), '\\longdiv{a}{b}');
  const hbrace = buildMtef([lineRec([tmplRec(24, 1, [lineRec([charRec(0x61, 3)]), lineRec([charRec(0x6e, 3)])])])]);
  assert.equal(mtefToLatex(hbrace), '\\overbrace{a}^{n}');
  const vec = buildMtef([lineRec([tmplRec(31, 2, [lineRec([charRec(0x76, 3)])])])]);
  assert.equal(mtefToLatex(vec), '\\overrightarrow{v}');
});

test('handles colours, 8-bit Symbol fallback and styled character runs', () => {
  const coloured = buildMtef([lineRec([colorDef([1000, 0, 0]), colorRef(1), charRec(0x78, 3)])]);
  assert.equal(mtefToLatex(coloured), '\\textcolor{#ff0000}{x}');
  const black = buildMtef([lineRec([colorDef([0, 0, 0]), colorRef(1), charRec(0x78, 3)])]);
  assert.equal(mtefToLatex(black), 'x');

  const symbol8 = buildMtef([lineRec([
    charRec(0, 6, { noMtcode: true, font8: 0x2d }),
    charRec(0, 6, { noMtcode: true, font8: 0xb1 }),
  ])]);
  assert.equal(mtefToLatex(symbol8), '-\\pm');

  const fn = buildMtef([lineRec([charRec(0x73, 2), charRec(0x69, 2), charRec(0x6e, 2), charRec(0x78, 3)])]);
  assert.equal(mtefToLatex(fn), '\\sin x');
  const text = buildMtef([lineRec([charRec(0x69, 1), charRec(0x66, 1), charRec(0x78, 3)])]);
  assert.equal(mtefToLatex(text), '\\text{if}x');
});

test('skips future records and reads nudges, line spacing and rulers', () => {
  const future = concat([120], [3], [1, 2, 3]);
  const stream = buildMtef([
    lineRec([charRec(0x78, 3, { nudge: { dx: 2, dy: -3 } }), future], {
      lspace: 200,
      ruler: [{ type: 1, offset: 100 }],
    }),
  ]);
  const parsed = parseMtef(stream);
  const line = parsed.records[parsed.records.length - 1];
  assert.equal(line.lineSpacing, 200);
  assert.deepEqual(line.ruler.stops, [{ type: 1, offset: 100 }]);
  assert.equal(line.items[0].nudge.dx, 2);
  assert.equal(line.items[0].nudge.dy, -3);
  assert.equal(line.items[1].type, 'future');
  assert.equal(mtefToLatex(stream), 'x');
});

test('reports clear errors for invalid MTEF streams', () => {
  assert.throws(() => parseMtef(buildMtef([], { version: 4 })), (err) => err instanceof MtefError && err.code === 'unsupported-version');
  assert.throws(() => parseMtef(Uint8Array.from([5, 1, 0, 6, 7, 68, 83, 77, 84, 54, 0, 0, 50])), (err) => err.code === 'unknown-record');
  const complete = quadraticMtef();
  assert.throws(() => parseMtef(complete.subarray(0, complete.length - 12)), (err) => err.code === 'truncated');
  assert.throws(() => parseMtef(Uint8Array.of(1, 2)), (err) => err.code === 'truncated');
});

// ---------------------------------------------------------------------------
// WMF comments
// ---------------------------------------------------------------------------
test('reads MTEF baseline, frame rectangle and AppsMFCC copy from WMF', () => {
  const mtef = quadraticMtef();
  const wmf = buildWmf(mtef, { baseline16ths: 192, widthUnits: 3072, heightUnits: 1120 });
  const parsed = parseWmf(wmf);
  assert.equal(parsed.baseline16ths, 192);
  assert.equal(parsed.baselinePt, 12);
  assert.equal(parsed.widthPt, 96);
  assert.equal(parsed.heightPt, 35);
  assert.equal(parsed.frameRect.widthUnits, 3072);
  assert.equal(parsed.frameRect.heightUnits, 1120);
  assert.equal(parsed.hasMtefCopy, true);
  assert.equal(parsed.appsMfcc.vendor, 'Design Science, Inc.');
  assert.equal(parsed.appsMfcc.version, 1);
  assert.equal(parsed.appsMfcc.mtefLength, mtef.length);
  assert.equal(parsed.appsMfcc.repeatedLength, mtef.length);
  assert.notEqual(parsed.appsMfcc.mtefOffset, 0);
  assert.deepEqual([...parsed.appsMfcc.mtef], [...mtef]);
  assert.deepEqual([...extractMtefFromWmf(wmf)], [...mtef]);
  assert.equal(mtefToLatex(extractMtefFromWmf(wmf)), QUADRATIC_LATEX);
  const kinds = parsed.comments.map((c) => c.kind);
  assert.deepEqual(kinds, ['mtef-baseline', 'mtef-frame', 'apps-mfcc', 'other']);
});

test('reads headerless PowerPoint WMF and its frame rectangle', () => {
  const mtef = quadraticMtef();
  const wmf = buildWmf(mtef, { baseline16ths: 32, widthUnits: 288, heightUnits: 448, placeable: false });
  const parsed = parseWmf(wmf);
  assert.equal(parsed.placeable, null);
  assert.equal(parsed.frameRect.widthUnits, 288);
  assert.equal(parsed.frameRect.heightUnits, 448);
  assert.equal(parsed.widthPt, 9);
  assert.equal(parsed.heightPt, 14);
  assert.equal(parsed.baselinePt, 2);
  assert.equal(parsed.hasMtefCopy, true);
});

test('a WMF without an AppsMFCC comment yields no MTEF copy', () => {
  const wmf = buildWmf(null, { baseline16ths: 32, widthUnits: 288, heightUnits: 448 });
  const parsed = parseWmf(wmf);
  assert.equal(parsed.hasMtefCopy, false);
  assert.equal(parsed.baselinePt, 2);
  assert.equal(extractMtefFromWmf(wmf), null);
});

// ---------------------------------------------------------------------------
// OLE compound file and Equation Native stream
// ---------------------------------------------------------------------------
test('reads a compound file with mini and regular streams', () => {
  const big = new Uint8Array(5000);
  for (let i = 0; i < big.length; i++) big[i] = i & 0xff;
  const cfb = buildCfb({
    '\x01CompObj': buildCompObj(),
    '\x01Ole': concat(u16(1), u32(0x00020008), new Uint8Array(12)),
    'Equation Native': wrapEquationNative(quadraticMtef()),
    'Large Stream': big,
  });
  assert.equal(isCompoundFile(cfb), true);
  const cf = readCompoundFile(cfb);
  assert.equal(cf.majorVersion, 3);
  assert.equal(cf.rootClsid, DSMT_CLSID);
  assert.deepEqual(cf.listStreams(), ['\x01CompObj', '\x01Ole', 'Equation Native', 'Large Stream']);
  assert.deepEqual([...cf.stream('Large Stream')], [...big]);
  assert.equal(cf.has('Equation Native'), true);
  assert.equal(cf.has('Missing'), false);
});

test('parses CompObj, Equation Native header and the DSMT OLE object', () => {
  const mtef = quadraticMtef();
  const comp = parseCompObj(buildCompObj());
  assert.equal(comp.progId, 'Equation.DSMT4');
  assert.equal(comp.clsid, DSMT_CLSID);
  assert.equal(comp.userType, '\x4d\x61\x74\x68\x54\x79\x70\x65 6.0 Equation');
  assert.equal(comp.clipboardFormat, '\x4d\x61\x74\x68\x54\x79\x70\x65 EF');
  assert.equal(isDsmtProgId('Equation.DSMT4'), true);
  assert.equal(isDsmtProgId('equation.dsmt4'), true);
  assert.equal(isDsmtProgId('Formularly.Equation'), false);
  assert.equal(isDsmtProgId(''), false);

  const native = wrapEquationNative(mtef, { cf: 0xc2d7 });
  const parsedNative = parseEquationNative(native);
  assert.equal(parsedNative.header.headerSize, EQUATION_NATIVE_HEADER_SIZE);
  assert.equal(parsedNative.header.version, 0x00020000);
  assert.equal(parsedNative.header.clipboardFormat, 0xc2d7);
  assert.equal(parsedNative.header.mtefSize, mtef.length);
  assert.deepEqual([...parsedNative.mtef], [...mtef]);

  const ole = buildOle(mtef);
  const info = readMtefOle(ole);
  assert.equal(info.progId, 'Equation.DSMT4');
  assert.equal(info.clsid, DSMT_CLSID);
  assert.equal(info.header.mtefSize, mtef.length);
  assert.equal(mtefToLatex(info.mtef), QUADRATIC_LATEX);
  assert.deepEqual(info.streams, ['\x01CompObj', '\x01Ole', '\x03ObjInfo', 'Equation Native']);
  assert.throws(() => readMtefOle(buildCfb({ '\x01Ole': new Uint8Array(4) })), (err) => err.code === 'missing-native-stream');
  assert.throws(() => parseMtef(native.subarray(0, 20)), (err) => err.code === 'truncated');
  assert.throws(() => parseEquationNative(native.subarray(0, 20)), (err) => err.code === 'truncated');
});

test('accepts an Equation Native wrapper and reports malformed containers', () => {
  const mtef = quadraticMtef();
  const native = wrapEquationNative(mtef);
  const parsed = parseMtef(native);
  assert.equal(parsed.nativeHeader.headerSize, 28);
  assert.equal(parsed.nativeHeader.mtefSize, mtef.length);
  assert.equal(mtefToLatex(native), QUADRATIC_LATEX);
  assert.equal(isCompoundFile(Uint8Array.of(1, 2, 3)), false);
  assert.equal(isCompoundFile(new Uint8Array(0)), false);
  assert.throws(() => readCompoundFile(Uint8Array.of(1, 2, 3)), (err) => err.code === 'invalid-cfb');
  assert.throws(() => parseWmf(Uint8Array.of(1, 2, 3)), (err) => err.code === 'truncated');
  assert.throws(() => parseCompObj(Uint8Array.of(1, 2, 3)), (err) => err.code === 'truncated');
  assert.throws(() => parseEquationNative(Uint8Array.of(0, 0)), (err) => err.code === 'truncated');
  // A truncated Equation Native header size is rejected.
  const badHeader = concat(u16(12), u32(0x00020000), u16(0), u32(4), new Uint8Array(16));
  assert.throws(() => parseEquationNative(badHeader), (err) => err.code === 'invalid-native');
  // A CFB without the Equation Native stream is reported clearly.
  const emptyOle = buildCfb({ '\x01CompObj': buildCompObj() });
  assert.throws(() => readMtefOle(emptyOle), (err) => err.code === 'missing-native-stream');
});

// ---------------------------------------------------------------------------
// Own equation object conversion
// ---------------------------------------------------------------------------
test('converts a DSMT OLE object and its WMF preview into a sealed equation object', () => {
  const mtef = quadraticMtef();
  const ole = buildOle(mtef);
  const wmf = buildWmf(mtef, { baseline16ths: 192, widthUnits: 3072, heightUnits: 1120 });
  const opts = { id: 'eq_0123456789AB', now: '2026-01-02T03:04:05Z', rev: 1 };
  const object = convertMtefObject({ ole, wmf }, opts);
  assert.equal(object.format, 'formularly-equation');
  assert.equal(object.version, 1);
  assert.equal(object.id, 'eq_0123456789AB');
  assert.equal(object.rev, 1);
  assert.equal(object.kind, 'inline');
  assert.equal(object.source, 'import');
  assert.equal(object.latex, QUADRATIC_LATEX);
  assert.equal(object.metadata.convertedFrom, 'mtef');
  assert.equal(object.extra.mtef.format, 'mtef');
  assert.equal(object.extra.mtef.version, 5);
  assert.equal(object.extra.mtef.application, 'DSMT6');
  assert.equal(object.extra.mtef.progId, 'Equation.DSMT4');
  assert.equal(object.extra.mtef.source, 'equation-native');
  assert.equal(object.extra.mtef.baseline16ths, 192);
  assert.equal(object.extra.mtef.baselinePt, 12);
  assert.equal(object.extra.mtef.widthPt, 96);
  assert.equal(object.extra.mtef.heightPt, 35);
  assert.ok(object.render && object.render.width_pt > 0 && object.render.height_pt > 0);
  const verified = verifyEquationObject(object);
  assert.equal(verified.ok, true, JSON.stringify(verified.errors || verified));
  const parsed = parseEquationObject(object);
  assert.equal(parsed.latex, QUADRATIC_LATEX);
  // Re-converting produces the same canonical payload.
  const again = convertMtefObject({ ole, wmf }, opts);
  assert.equal(JSON.stringify(again), JSON.stringify(object));

  // The WMF copy alone produces the same equation with the same geometry.
  const fromWmf = convertMtefObject(wmf, opts);
  assert.equal(fromWmf.latex, object.latex);
  assert.deepEqual(fromWmf.ast, object.ast);
  assert.equal(fromWmf.extra.mtef.source, 'apps-mfcc');
  assert.equal(fromWmf.extra.mtef.baselinePt, 12);
  assert.equal(fromWmf.extra.mtef.widthPt, 96);

  // Raw Equation Native and raw MTEF inputs are accepted too.
  const native = extractMtefEquation(wrapEquationNative(mtef));
  assert.equal(native.latex, QUADRATIC_LATEX);
  assert.equal(native.source, 'equation-native');
  const raw = extractMtefEquation(mtef);
  assert.equal(raw.latex, QUADRATIC_LATEX);
  assert.equal(raw.source, 'mtef');
  assert.throws(() => extractMtefEquation(Uint8Array.of(1, 2, 3, 4)), (err) => err.code === 'unknown-source');
});

test('converts a blank equation to an empty display equation object', () => {
  const blank = buildMtef([], { inline: false });
  const object = convertMtefObject(
    { wmf: buildWmf(blank, { baseline16ths: 32, widthUnits: 288, heightUnits: 448 }) },
    { id: 'eq_ABCDEFGHJKM1', now: '2026-01-02T03:04:05Z', rev: 1 },
  );
  assert.equal(object.kind, 'display');
  assert.equal(object.latex, '');
  assert.deepEqual(object.ast.children, []);
  assert.equal(object.extra.mtef.baselinePt, 2);
  assert.equal(object.extra.mtef.widthPt, 9);
  assert.equal(object.extra.mtef.heightPt, 14);
  assert.equal(verifyEquationObject(object).ok, true);
});

// ---------------------------------------------------------------------------
// Package scanning
// ---------------------------------------------------------------------------
function utf8(s) { return enc.encode(s); }

function buildDocxEntries() {
  const mtef = quadraticMtef({ inline: true });
  const ole = buildOle(mtef);
  const wmf = buildWmf(mtef, { baseline16ths: 192, widthUnits: 3072, heightUnits: 1120 });
  const documentXml = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    + '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    + ' xmlns:v="urn:schemas-microsoft-com:vml" xmlns:o="urn:schemas-microsoft-com:office:office"'
    + ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
    + '<w:body><w:p><w:r><w:t>The roots are </w:t></w:r>'
    + '<w:r><w:rPr><w:position w:val="-24"/></w:rPr>'
    + '<w:object w:dxaOrig="1920" w:dyaOrig="700">'
    + '<v:shape id="_x0000_i1029" type="#_x0000_t75" style="width:96.3pt;height:34.6pt" o:ole="">'
    + '<v:imagedata r:id="rId4" o:title=""/></v:shape>'
    + '<o:OLEObject Type="Embed" ProgID="Equation.DSMT4" ShapeID="_x0000_i1029" DrawAspect="Content" ObjectID="_1" r:id="rId5"/>'
    + '</w:object></w:r><w:r><w:t> for any a.</w:t></w:r></w:p></w:body></w:document>';
  const rels = '<?xml version="1.0" encoding="UTF-8"?>'
    + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    + '<Relationship Id="rId4" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/image1.wmf"/>'
    + '<Relationship Id="rId5" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/oleObject" Target="embeddings/oleObject1.bin"/>'
    + '</Relationships>';
  return new Map([
    ['word/document.xml', utf8(documentXml)],
    ['word/_rels/document.xml.rels', utf8(rels)],
    ['word/embeddings/oleObject1.bin', ole],
    ['word/media/image1.wmf', wmf],
  ]);
}

function buildPptxEntries() {
  const mtef = quadraticMtef({ inline: true });
  const ole = buildOle(mtef);
  const wmf = buildWmf(mtef, { baseline16ths: 192, widthUnits: 3072, heightUnits: 1120, placeable: false });
  const slideXml = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    + '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
    + ' xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
    + ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    + ' xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006">'
    + '<p:cSld><p:spTree><p:graphicFrame>'
    + '<p:nvGraphicFramePr><p:cNvPr id="4" name="Equation"/><p:cNvGraphicFramePr/></p:nvGraphicFramePr>'
    + '<p:xfrm><a:off x="2387600" y="1782763"/><a:ext cx="1219200" cy="444500"/></p:xfrm>'
    + '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/presentationml/2006/ole">'
    + '<mc:AlternateContent><mc:Choice Requires="v">'
    + '<p:oleObj name="Equation" r:id="rId2" imgW="1218960" imgH="444240" progId="Equation.DSMT4"><p:embed/></p:oleObj>'
    + '</mc:Choice><mc:Fallback>'
    + '<p:oleObj name="Equation" r:id="rId2" imgW="1218960" imgH="444240" progId="Equation.DSMT4"><p:embed/>'
    + '<p:pic><p:nvPicPr><p:cNvPr id="0" name="image1.wmf"/><p:cNvPicPr/><p:nvPr/></p:nvPicPr>'
    + '<p:blipFill><a:blip r:embed="rId3"/></p:blipFill>'
    + '<p:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="1218960" cy="444240"/></a:xfrm></p:spPr></p:pic>'
    + '</p:oleObj></mc:Fallback></mc:AlternateContent>'
    + '</a:graphicData></a:graphic></p:graphicFrame></p:spTree></p:cSld></p:sld>';
  const rels = '<?xml version="1.0" encoding="UTF-8"?>'
    + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    + '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/oleObject" Target="../embeddings/oleObject1.bin"/>'
    + '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="../media/image1.wmf"/>'
    + '</Relationships>';
  return new Map([
    ['ppt/slides/slide1.xml', utf8(slideXml)],
    ['ppt/slides/_rels/slide1.xml.rels', utf8(rels)],
    ['ppt/embeddings/oleObject1.bin', ole],
    ['ppt/media/image1.wmf', wmf],
  ]);
}

test('scans and converts DSMT objects in DOCX entry maps', () => {
  const entries = buildDocxEntries();
  const found = scanMtefPackage(entries);
  assert.equal(found.length, 1);
  assert.equal(found[0].host, 'docx');
  assert.equal(found[0].part, 'word/document.xml');
  assert.equal(found[0].progId, 'Equation.DSMT4');
  assert.equal(found[0].olePart, 'word/embeddings/oleObject1.bin');
  assert.equal(found[0].imagePart, 'word/media/image1.wmf');
  assert.equal(found[0].positionHalfPoints, -24);
  assert.equal(found[0].dxaOrig, '1920');
  assert.equal(found[0].dyaOrig, '700');
  const result = convertMtefPackage(entries, {
    id: 'eq_000000000001',
    now: '2026-01-02T03:04:05Z',
  });
  assert.equal(result.ok, true);
  assert.equal(result.converted, 1);
  assert.equal(result.skipped.length, 0);
  const eq = result.equations[0];
  assert.equal(eq.kind, 'inline');
  assert.equal(eq.latex, QUADRATIC_LATEX);
  assert.equal(eq.baselinePt, 12);
  assert.equal(eq.widthPt, 96);
  assert.equal(eq.heightPt, 35);
  assert.equal(eq.positionHalfPoints, -24);
  assert.equal(verifyEquationObject(eq.object).ok, true);
});

test('scans and converts DSMT objects in PPTX entry maps', () => {
  const entries = buildPptxEntries();
  const found = scanMtefPackage(entries);
  assert.equal(found.length, 1, 'choice and fallback oleObj deduplicate to one object');
  assert.equal(found[0].host, 'pptx');
  assert.equal(found[0].part, 'ppt/slides/slide1.xml');
  assert.equal(found[0].progId, 'Equation.DSMT4');
  assert.equal(found[0].olePart, 'ppt/embeddings/oleObject1.bin');
  assert.equal(found[0].imagePart, 'ppt/media/image1.wmf');
  assert.deepEqual(found[0].xfrm, { x: 2387600, y: 1782763, cx: 1219200, cy: 444500 });
  const result = convertMtefPackage(entries, {
    id: 'eq_000000000002',
    now: '2026-01-02T03:04:05Z',
  });
  assert.equal(result.converted, 1);
  const eq = result.equations[0];
  assert.equal(eq.kind, 'display');
  assert.equal(eq.latex, QUADRATIC_LATEX);
  assert.equal(eq.baselinePt, 12);
  assert.equal(eq.widthPt, 96);
  assert.equal(eq.heightPt, 35);
  assert.equal(eq.anchor, 'oleObj');
});

test('a package with non-DSMT objects reports skips without throwing', () => {
  const entries = new Map([['word/document.xml', utf8('<w:document xmlns:w="x"><w:body/></w:document>')]]);
  const result = convertMtefPackage(entries, {});
  assert.equal(result.converted, 0);
  assert.deepEqual(result.skipped, []);
  // A DSMT object whose stream is a legacy MTEF version reports an error entry.
  const badMtef = buildMtef([lineRec([charRec(0x78, 3)])], { version: 3 });
  const badEntries = new Map([
    ['word/document.xml', utf8('<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:v="urn:schemas-microsoft-com:vml" xmlns:o="urn:schemas-microsoft-com:office:office" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><w:body><w:p><w:r><w:object><v:shape id="s"><v:imagedata r:id="rId4"/></v:shape><o:OLEObject Type="Embed" ProgID="Equation.DSMT4" r:id="rId5"/></w:object></w:r></w:p></w:body></w:document>')],
    ['word/_rels/document.xml.rels', utf8('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId5" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/oleObject" Target="embeddings/oleObject1.bin"/></Relationships>')],
    ['word/embeddings/oleObject1.bin', buildOle(badMtef)],
  ]);
  const bad = convertMtefPackage(badEntries, {});
  assert.equal(bad.ok, false);
  assert.equal(bad.converted, 0);
  assert.equal(bad.skipped.length, 1);
  assert.equal(bad.skipped[0].code, 'unsupported-version');
});

test('covers nth roots, bars, bars with double lines, custom fences and scripts', () => {
  const nth = buildMtef([lineRec([tmplRec(10, 1, [
    lineRec([charRec(0x78, 3)]),
    lineRec([charRec(0x33, 8)]),
  ])])]);
  assert.equal(mtefToLatex(nth), '\\sqrt[3]{x}');
  const overbar = buildMtef([lineRec([tmplRec(13, 0, [lineRec([charRec(0x78, 3)])])])]);
  assert.equal(mtefToLatex(overbar), '\\overline{x}');
  const underbar = buildMtef([lineRec([tmplRec(12, 0, [lineRec([charRec(0x78, 3)])])])]);
  assert.equal(mtefToLatex(underbar), '\\underline{x}');
  const dbar = buildMtef([lineRec([tmplRec(5, 3, [lineRec([charRec(0x78, 3)]), charRec(0x2016, 6), charRec(0x2016, 6)])])]);
  assert.equal(mtefToLatex(dbar), '\\left\\| x \\right\\|');
  const sub = buildMtef([lineRec([charRec(0x61, 3), tmplRec(27, 0, [lineRec([charRec(0x69, 3)])])])]);
  assert.equal(mtefToLatex(sub), 'a_{i}');
  const noFence = buildMtef([lineRec([tmplRec(1, 0, [lineRec([charRec(0x78, 3)])])])]);
  assert.equal(mtefToLatex(noFence), 'x');
});

test('reads colour models, size records and 16-bit template variations', () => {
  const cmyk = buildMtef([lineRec([
    concat(u8(16), u8(0x05), u16(0), u16(1000), u16(1000), u16(0), cstr('Cyan')),
    colorRef(1),
    charRec(0x78, 3),
  ])]);
  const parsed = parseMtef(cmyk);
  const def = parsed.definitions.colors[0];
  assert.deepEqual(def.cmyk, [0, 1000, 1000, 0]);
  assert.equal(def.name, 'Cyan');
  assert.equal(mtefToLatex(cmyk), '\\textcolor{#ff0000}{x}');

  // Explicit point size (2 pt = 64 thirty-seconds of a point) and a large delta.
  const explicit = concat(u8(9), u8(101), i16(-64));
  const largeDelta = concat(u8(9), u8(100), u8(0), i16(200));
  const smallDelta = concat(u8(9), u8(1), u8(128 + 5));
  const records = parseMtef(buildMtef([lineRec([explicit, largeDelta, smallDelta, charRec(0x78, 3)])]));
  const line = records.records[records.records.length - 1];
  assert.equal(line.items[0].pointSizePt, 2);
  assert.equal(line.items[1].lsize, 0);
  assert.equal(line.items[1].dsize, 200);
  assert.equal(line.items[2].lsize, 1);
  assert.equal(line.items[2].dsize, 5);

  // Two-byte template variation: summation style bit 0x40 with 0x100 integral flag.
  const wide = buildMtef([lineRec([tmplRec(15, 0x0140 | 0x03, [
    lineRec([charRec(0x78, 3)]),
    lineRec([charRec(0x31, 8)]),
    lineRec([charRec(0x30, 8)]),
    charRec(0x222b, 6),
  ])])]);
  const wideParsed = parseMtef(wide);
  const wideLine = wideParsed.records[wideParsed.records.length - 1];
  const wideTmpl = wideLine.items[0];
  assert.equal(wideTmpl.variation, 0x0143);
  assert.equal(mtefToLatex(wide), '\\int_{0}^{1} x');
});

test('the embedded engine bridge passes bytes as base64 and returns JSON', async () => {
  const bridge = await import('../../native/crates/formularly-js/entry/mtef_bridge.js');
  const { encodeBase64, FormularlyMtef } = bridge;
  const mtef = quadraticMtef();
  const ole = buildOle(mtef);
  const wmf = buildWmf(mtef, { baseline16ths: 192, widthUnits: 3072, heightUnits: 1120 });
  assert.equal(FormularlyMtef.mtefToLatex(encodeBase64(mtef), ''), QUADRATIC_LATEX);
  const ast = JSON.parse(FormularlyMtef.mtefToAst(encodeBase64(mtef), '{"kind":"inline"}'));
  assert.equal(ast.type, 'math');
  const meta = JSON.parse(FormularlyMtef.parseMtef(encodeBase64(mtef)));
  assert.equal(meta.header.applicationKey, 'DSMT6');
  const wmfInfo = JSON.parse(FormularlyMtef.parseWmf(encodeBase64(wmf)));
  assert.equal(wmfInfo.baselinePt, 12);
  assert.equal(wmfInfo.hasMtefCopy, true);
  assert.equal(FormularlyMtef.extractMtefFromWmf(encodeBase64(wmf)), encodeBase64(mtef));
  const carrier = JSON.stringify({ oleBase64: encodeBase64(ole), wmfBase64: encodeBase64(wmf) });
  const own = JSON.parse(FormularlyMtef.convertMtefObject(carrier, JSON.stringify({
    id: 'eq_0123456789AB', now: '2026-01-02T03:04:05Z', rev: 1,
  })));
  assert.equal(own.latex, QUADRATIC_LATEX);
  assert.equal(own.extra.mtef.baseline16ths, 192);
  const entries = {};
  for (const [name, bytes] of buildDocxEntries()) entries[name] = encodeBase64(bytes);
  const scanned = JSON.parse(FormularlyMtef.scanMtefPackage(JSON.stringify(entries)));
  assert.equal(scanned.length, 1);
  assert.equal(scanned[0].olePart, 'word/embeddings/oleObject1.bin');
  const converted = JSON.parse(FormularlyMtef.convertMtefPackage(JSON.stringify(entries), JSON.stringify({
    id: 'eq_0123456789AB', now: '2026-01-02T03:04:05Z',
  })));
  assert.equal(converted.converted, 1);
  assert.equal(converted.equations[0].latex, QUADRATIC_LATEX);
});

// ---------------------------------------------------------------------------
// Stored reference samples (optional; set FORMULARLY_MTEF_SAMPLES)
// ---------------------------------------------------------------------------
const sampleDir = process.env.FORMULARLY_MTEF_SAMPLES || '';
const samplesAvailable = sampleDir
  && existsSync(join(sampleDir, 'blank-equation.docx'))
  && existsSync(join(sampleDir, 'quadratic-inline.docx'))
  && existsSync(join(sampleDir, 'quadratic-slide.pptx'));

test('converts the stored reference Word and PowerPoint samples', { skip: samplesAvailable ? false : 'sample folder not set' }, async () => {
  const { initNodeZip, readZip } = await import('../../office/shared/zip.js');
  await initNodeZip();
  const docx = readZip(new Uint8Array(readFileSync(join(sampleDir, 'quadratic-inline.docx'))));
  const scan = scanMtefPackage(docx);
  assert.equal(scan.length, 1);
  assert.equal(scan[0].progId, 'Equation.DSMT4');
  assert.equal(scan[0].positionHalfPoints, -24);
  const converted = convertMtefPackage(docx, { id: 'eq_5Q207Y2DRGHS', now: '2026-01-02T03:04:05Z' });
  assert.equal(converted.converted, 1);
  const eq = converted.equations[0];
  assert.equal(eq.latex, QUADRATIC_LATEX);
  assert.equal(eq.kind, 'inline');
  assert.equal(eq.baseline16ths, 192);
  assert.equal(eq.baselinePt, 12);
  assert.equal(eq.widthPt, 96);
  assert.equal(eq.heightPt, 35);
  assert.equal(eq.source, 'equation-native');
  assert.equal(verifyEquationObject(eq.object).ok, true);

  // The WMF preview carries the same MTEF bytes as the Equation Native stream.
  const oleBytes = scan[0].oleBytes;
  const wmfBytes = scan[0].imageBytes;
  const oleInfo = readMtefOle(oleBytes);
  assert.equal(oleInfo.progId, 'Equation.DSMT4');
  assert.equal(oleInfo.clsid, DSMT_CLSID);
  assert.deepEqual([...oleInfo.mtef], [...extractMtefFromWmf(wmfBytes)]);
  const wmf = parseWmf(wmfBytes);
  assert.equal(wmf.baselinePt, 12);
  assert.equal(wmf.appsMfcc.vendor, 'Design Science, Inc.');
  assert.equal(wmf.widthPt, 96);
  assert.equal(wmf.heightPt, 35);

  const blankDoc = readZip(new Uint8Array(readFileSync(join(sampleDir, 'blank-equation.docx'))));
  const blank = convertMtefPackage(blankDoc, { id: 'eq_ABCDEFGHJKM1', now: '2026-01-02T03:04:05Z' });
  assert.equal(blank.converted, 1);
  assert.equal(blank.equations[0].latex, '');
  assert.equal(blank.equations[0].kind, 'display');
  assert.equal(blank.equations[0].baseline16ths, 32);
  assert.equal(blank.equations[0].widthPt, 9);
  assert.equal(blank.equations[0].heightPt, 14);
  assert.equal(blank.equations[0].positionHalfPoints, -4);

  const slide = readZip(new Uint8Array(readFileSync(join(sampleDir, 'quadratic-slide.pptx'))));
  const slideFound = scanMtefPackage(slide);
  assert.equal(slideFound.length, 1);
  assert.deepEqual(slideFound[0].xfrm, { x: 2387600, y: 1782763, cx: 1219200, cy: 444500 });
  const slideConverted = convertMtefPackage(slide, { id: 'eq_0123456789AB', now: '2026-01-02T03:04:05Z' });
  assert.equal(slideConverted.converted, 1);
  assert.equal(slideConverted.equations[0].latex, QUADRATIC_LATEX);
  assert.equal(slideConverted.equations[0].kind, 'display');
  assert.equal(slideConverted.equations[0].baseline16ths, 192);
  assert.equal(slideConverted.equations[0].widthPt, 96);
  assert.equal(slideConverted.equations[0].heightPt, 35);
  assert.equal(slideConverted.equations[0].source, 'equation-native');
});

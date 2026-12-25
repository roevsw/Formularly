/**
 * String-in/JSON-out bridge for the embedded JavaScript engine.
 *
 * The native host passes package parts and equation bytes as base64 strings
 * and receives JSON text, matching the other FormularlyEngine methods.  The
 * module is independent of the entry point so it can be attached to the
 * engine object directly:
 *
 *   import { FormularlyMtef } from './mtef_bridge.js';
 *   globalThis.FormularlyEngine = { ...globalThis.FormularlyEngine, mtef: FormularlyMtef };
 */
import * as M from '../../../../app/js/core/mtef.js';

const B64 = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/';

export function encodeBase64(bytes) {
  const data = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  let out = '';
  for (let i = 0; i < data.length; i += 3) {
    const b0 = data[i];
    const b1 = i + 1 < data.length ? data[i + 1] : 0;
    const b2 = i + 2 < data.length ? data[i + 2] : 0;
    out += B64[b0 >> 2];
    out += B64[((b0 & 3) << 4) | (b1 >> 4)];
    out += i + 1 < data.length ? B64[((b1 & 15) << 2) | (b2 >> 6)] : '=';
    out += i + 2 < data.length ? B64[b2 & 63] : '=';
  }
  return out;
}

export function decodeBase64(text) {
  const clean = String(text || '').replace(/[^A-Za-z0-9+/=]/g, '');
  const lookup = new Int16Array(128).fill(-1);
  for (let i = 0; i < B64.length; i++) lookup[B64.charCodeAt(i)] = i;
  const out = [];
  let buffer = 0;
  let bits = 0;
  for (let i = 0; i < clean.length; i++) {
    const ch = clean.charCodeAt(i);
    if (ch === 61) break;
    const value = ch < 128 ? lookup[ch] : -1;
    if (value < 0) continue;
    buffer = (buffer << 6) | value;
    bits += 6;
    if (bits >= 8) {
      bits -= 8;
      out.push((buffer >> bits) & 0xff);
    }
  }
  return Uint8Array.from(out);
}

const J = (value) => JSON.stringify(value === undefined ? null : value);
const P = (text) => (text ? JSON.parse(text) : {});

function entriesFromJson(text) {
  const raw = P(text);
  const map = new Map();
  for (const [name, value] of Object.entries(raw || {})) {
    map.set(name, decodeBase64(value));
  }
  return map;
}

function bytesFromCarrier(carrierJson) {
  const raw = P(carrierJson);
  const carrier = {};
  if (raw.oleBase64) carrier.ole = decodeBase64(raw.oleBase64);
  if (raw.wmfBase64) carrier.wmf = decodeBase64(raw.wmfBase64);
  if (raw.mtefBase64) carrier.mtef = decodeBase64(raw.mtefBase64);
  if (raw.progId) carrier.progId = raw.progId;
  if (raw.baseline16ths != null) carrier.baseline16ths = raw.baseline16ths;
  if (raw.widthPt != null) carrier.widthPt = raw.widthPt;
  if (raw.heightPt != null) carrier.heightPt = raw.heightPt;
  return carrier;
}

/** Raw-value operations for an engine dispatcher such as the bundled OPS table. */
export const mtefOps = {
  mtefParse(bytesBase64) {
    const parsed = M.parseMtef(decodeBase64(bytesBase64));
    return {
      header: parsed.header,
      definitions: parsed.definitions,
      preferences: parsed.preferences,
      recordCount: parsed.records.length,
      consumed: parsed.consumed,
      byteLength: parsed.byteLength,
      trailingBytes: parsed.trailingBytes,
    };
  },
  mtefToAst(bytesBase64, optsJson) {
    return M.mtefToAst(decodeBase64(bytesBase64), P(optsJson));
  },
  mtefToLatex(bytesBase64, optsJson) {
    return M.mtefToLatex(decodeBase64(bytesBase64), P(optsJson));
  },
  mtefExtractFromWmf(wmfBase64) {
    const mtef = M.extractMtefFromWmf(decodeBase64(wmfBase64));
    return mtef ? encodeBase64(mtef) : '';
  },
  mtefConvertObject(carrierJson, optsJson) {
    return M.convertMtefObject(bytesFromCarrier(carrierJson), P(optsJson));
  },
  mtefScanPackage(entriesJson) {
    const found = M.scanMtefPackage(entriesFromJson(entriesJson));
    return found.map((item) => ({
      index: item.index,
      host: item.host,
      part: item.part,
      progId: item.progId,
      anchor: item.anchor,
      olePart: item.olePart,
      imagePart: item.imagePart,
      positionHalfPoints: item.positionHalfPoints ?? null,
      dxaOrig: item.dxaOrig ?? null,
      dyaOrig: item.dyaOrig ?? null,
      xfrm: item.xfrm ?? null,
    }));
  },
  mtefConvertPackage(entriesJson, optsJson) {
    return M.convertMtefPackage(entriesFromJson(entriesJson), P(optsJson));
  },
};

export const FormularlyMtef = {
  parseMtef(bytesBase64) {
    const parsed = M.parseMtef(decodeBase64(bytesBase64));
    return J({
      header: parsed.header,
      definitions: parsed.definitions,
      preferences: parsed.preferences,
      recordCount: parsed.records.length,
      consumed: parsed.consumed,
      byteLength: parsed.byteLength,
      trailingBytes: parsed.trailingBytes,
    });
  },
  mtefToAst(bytesBase64, optsJson) {
    return J(M.mtefToAst(decodeBase64(bytesBase64), P(optsJson)));
  },
  mtefToLatex(bytesBase64, optsJson) {
    return M.mtefToLatex(decodeBase64(bytesBase64), P(optsJson));
  },
  convertMtefObject(carrierJson, optsJson) {
    return J(M.convertMtefObject(bytesFromCarrier(carrierJson), P(optsJson)));
  },
  extractMtefFromWmf(wmfBase64) {
    const mtef = M.extractMtefFromWmf(decodeBase64(wmfBase64));
    return mtef ? encodeBase64(mtef) : '';
  },
  parseWmf(wmfBase64) {
    const wmf = M.parseWmf(decodeBase64(wmfBase64));
    return J({
      baseline16ths: wmf.baseline16ths,
      baselinePt: wmf.baselinePt,
      widthPt: wmf.widthPt,
      heightPt: wmf.heightPt,
      hasMtefCopy: wmf.hasMtefCopy,
      hasPlaceableHeader: Boolean(wmf.placeable),
      frameRect: wmf.frameRect,
      recordCount: wmf.recordCount,
      appsMfcc: wmf.appsMfcc ? {
        version: wmf.appsMfcc.version,
        mtefLength: wmf.appsMfcc.mtefLength,
        vendor: wmf.appsMfcc.vendor,
      } : null,
    });
  },
  scanMtefPackage(entriesJson) {
    const found = M.scanMtefPackage(entriesFromJson(entriesJson));
    return J(found.map((item) => ({
      index: item.index,
      host: item.host,
      part: item.part,
      progId: item.progId,
      anchor: item.anchor,
      olePart: item.olePart,
      imagePart: item.imagePart,
      positionHalfPoints: item.positionHalfPoints ?? null,
      dxaOrig: item.dxaOrig ?? null,
      dyaOrig: item.dyaOrig ?? null,
      xfrm: item.xfrm ?? null,
    })));
  },
  convertMtefPackage(entriesJson, optsJson) {
    return J(M.convertMtefPackage(entriesFromJson(entriesJson), P(optsJson)));
  },
};

export default FormularlyMtef;

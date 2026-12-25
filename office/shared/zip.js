// Dependency-free ZIP reader/writer used by the mock hosts and the PPTX slide builder.
// Node tests inject node:zlib with initNodeZip(); browsers fall back to STORE on write.
import { bytesToBase64 } from "./xml.js";

let zlib = null;
export async function initNodeZip() {
  if (!zlib) zlib = await import("node:zlib");
  return zlib;
}
export function setZipBackend(z) { zlib = z; }

const CRC_TABLE = (() => {
  const t = new Uint32Array(256);
  for (let n = 0; n < 256; n++) {
    let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    t[n] = c >>> 0;
  }
  return t;
})();

export function crc32(bytes) {
  let c = 0xffffffff;
  for (let i = 0; i < bytes.length; i++) c = CRC_TABLE[(c ^ bytes[i]) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

const enc = new TextEncoder();
const dec = new TextDecoder("utf-8");

function u16(buf, off) { return buf[off] | (buf[off + 1] << 8); }
function u32(buf, off) { return (buf[off] | (buf[off + 1] << 8) | (buf[off + 2] << 16) | (buf[off + 3] << 24)) >>> 0; }
function setU16(buf, off, v) { buf[off] = v & 255; buf[off + 1] = (v >>> 8) & 255; }
function setU32(buf, off, v) { buf[off] = v & 255; buf[off + 1] = (v >>> 8) & 255; buf[off + 2] = (v >>> 16) & 255; buf[off + 3] = (v >>> 24) & 255; }

// entries: array of {name, data: Uint8Array|string, store?: boolean}
export function writeZip(entries) {
  const files = [];
  let offset = 0;
  const chunks = [];
  // Deterministic DOS timestamp: 2026-01-01 00:00:00
  const dosTime = 0;
  const dosDate = ((2026 - 1980) << 9) | (1 << 5) | 1;
  for (const e of entries) {
    const nameBytes = enc.encode(e.name);
    const raw = typeof e.data === "string" ? enc.encode(e.data) : new Uint8Array(e.data);
    const crc = crc32(raw);
    let method = 0, comp = raw;
    if (!e.store && zlib && raw.length > 0) {
      const d = zlib.deflateRawSync(raw, { level: 6 });
      if (d.length < raw.length) { method = 8; comp = new Uint8Array(d); }
    }
    const local = new Uint8Array(30 + nameBytes.length);
    setU32(local, 0, 0x04034b50); setU16(local, 4, 20); setU16(local, 6, 0x0800);
    setU16(local, 8, method); setU16(local, 10, dosTime); setU16(local, 12, dosDate);
    setU32(local, 14, crc); setU32(local, 18, comp.length); setU32(local, 22, raw.length);
    setU16(local, 26, nameBytes.length); setU16(local, 28, 0);
    local.set(nameBytes, 30);
    chunks.push(local, comp);
    files.push({ nameBytes, method, crc, compSize: comp.length, rawSize: raw.length, offset });
    offset += local.length + comp.length;
  }
  const cdStart = offset;
  for (const f of files) {
    const cd = new Uint8Array(46 + f.nameBytes.length);
    setU32(cd, 0, 0x02014b50); setU16(cd, 4, 0x031e); setU16(cd, 6, 20); setU16(cd, 8, 0x0800);
    setU16(cd, 10, f.method); setU16(cd, 12, dosTime); setU16(cd, 14, dosDate);
    setU32(cd, 16, f.crc); setU32(cd, 20, f.compSize); setU32(cd, 24, f.rawSize);
    setU16(cd, 28, f.nameBytes.length); setU16(cd, 30, 0); setU16(cd, 32, 0);
    setU16(cd, 34, 0); setU16(cd, 36, 0); setU32(cd, 38, 0); setU32(cd, 42, f.offset);
    cd.set(f.nameBytes, 46);
    chunks.push(cd);
    offset += cd.length;
  }
  const eocd = new Uint8Array(22);
  setU32(eocd, 0, 0x06054b50); setU16(eocd, 4, 0); setU16(eocd, 6, 0);
  setU16(eocd, 8, files.length); setU16(eocd, 10, files.length);
  setU32(eocd, 12, offset - cdStart); setU32(eocd, 16, cdStart); setU16(eocd, 20, 0);
  chunks.push(eocd);
  const total = chunks.reduce((n, c) => n + c.length, 0);
  const out = new Uint8Array(total);
  let p = 0;
  for (const c of chunks) { out.set(c, p); p += c.length; }
  return out;
}

export function readZip(bytes) {
  const buf = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  let eocd = -1;
  for (let i = buf.length - 22; i >= Math.max(0, buf.length - 65557); i--) {
    if (u32(buf, i) === 0x06054b50) { eocd = i; break; }
  }
  if (eocd < 0) throw new Error("ZIP: EOCD not found");
  const count = u16(buf, eocd + 10);
  let cd = u32(buf, eocd + 16);
  const entries = new Map();
  for (let i = 0; i < count; i++) {
    if (u32(buf, cd) !== 0x02014b50) throw new Error("ZIP: bad central directory entry");
    const method = u16(buf, cd + 10);
    const crc = u32(buf, cd + 16);
    const compSize = u32(buf, cd + 20);
    const rawSize = u32(buf, cd + 24);
    const nameLen = u16(buf, cd + 28);
    const extraLen = u16(buf, cd + 30);
    const commentLen = u16(buf, cd + 32);
    const localOff = u32(buf, cd + 42);
    const name = dec.decode(buf.subarray(cd + 46, cd + 46 + nameLen));
    const lNameLen = u16(buf, localOff + 26);
    const lExtraLen = u16(buf, localOff + 28);
    const dataStart = localOff + 30 + lNameLen + lExtraLen;
    const comp = buf.subarray(dataStart, dataStart + compSize);
    let data;
    if (method === 0) data = comp.slice();
    else if (method === 8) {
      if (!zlib) throw new Error("ZIP: deflate entry but no zlib backend; call initNodeZip()");
      data = new Uint8Array(zlib.inflateRawSync(comp));
    } else throw new Error("ZIP: unsupported compression method " + method);
    if (crc32(data) !== crc) throw new Error("ZIP: CRC mismatch for " + name);
    entries.set(name, data);
    cd += 46 + nameLen + extraLen + commentLen;
  }
  return entries;
}

export function zipText(entries, name) {
  const b = entries.get(name);
  return b === undefined ? undefined : dec.decode(b);
}
export function zipSetText(entries, name, text) {
  entries.set(name, enc.encode(text));
}
export function zipBytesToBase64(bytes) { return bytesToBase64(bytes); }

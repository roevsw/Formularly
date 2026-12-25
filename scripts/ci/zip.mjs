// Minimal deterministic ZIP reader and writer for the CI helpers.
//
// The archives the build produces are plain deflate/store ZIP files: no
// ZIP64, no encryption, no data descriptors. Writing them here keeps the
// archive bytes identical between runs (fixed timestamps, sorted entries)
// and avoids an external zip program so the helpers run the same way on
// Linux, macOS and Windows.

import { chmodSync, mkdirSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import zlib from 'node:zlib';

const LOCAL_SIGNATURE = 0x04034b50;
const CENTRAL_SIGNATURE = 0x02014b50;
const END_SIGNATURE = 0x06054b50;
const UTF8_FLAG = 0x0800;
const DOS_TIME = 0;
const DOS_DATE = 0x0021; // 1980-01-01

let crcTable = null;

function crc32Fallback(buffer) {
  if (!crcTable) {
    crcTable = new Uint32Array(256);
    for (let n = 0; n < 256; n += 1) {
      let c = n;
      for (let k = 0; k < 8; k += 1) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
      crcTable[n] = c >>> 0;
    }
  }
  let crc = 0xffffffff;
  for (let index = 0; index < buffer.length; index += 1) {
    crc = crcTable[(crc ^ buffer[index]) & 0xff] ^ (crc >>> 8);
  }
  return (crc ^ 0xffffffff) >>> 0;
}

export function crc32(buffer) {
  if (typeof zlib.crc32 === 'function') return zlib.crc32(buffer) >>> 0;
  return crc32Fallback(buffer);
}

/** Normalise a file mode to the executable or regular bit pattern. */
export function modeFor(mode, executable) {
  if (Number.isInteger(mode)) return mode & 0o777;
  return executable ? 0o755 : 0o644;
}

/**
 * Build a ZIP archive from [{name, data, mode?}] entries.
 * Entries are written in the given order with a fixed timestamp.
 */
export function writeZip(entries, options = {}) {
  const chunks = [];
  const central = [];
  let offset = 0;
  const compress = options.compress !== false;
  for (const entry of entries) {
    const name = String(entry.name).replace(/\\/g, '/');
    if (!name || name.startsWith('/') || name.split('/').includes('..')) {
      throw new Error(`unsafe archive entry name: ${name}`);
    }
    const data = Buffer.isBuffer(entry.data) ? entry.data : Buffer.from(String(entry.data), 'utf8');
    const nameBytes = Buffer.from(name, 'utf8');
    const crc = crc32(data);
    let method = 0;
    let payload = data;
    if (compress) {
      const deflated = zlib.deflateRawSync(data, { level: 9 });
      if (deflated.length < data.length) {
        method = 8;
        payload = deflated;
      }
    }
    const local = Buffer.alloc(30);
    local.writeUInt32LE(LOCAL_SIGNATURE, 0);
    local.writeUInt16LE(20, 4);
    local.writeUInt16LE(UTF8_FLAG, 6);
    local.writeUInt16LE(method, 8);
    local.writeUInt16LE(DOS_TIME, 10);
    local.writeUInt16LE(DOS_DATE, 12);
    local.writeUInt32LE(crc, 14);
    local.writeUInt32LE(payload.length, 18);
    local.writeUInt32LE(data.length, 22);
    local.writeUInt16LE(nameBytes.length, 26);
    local.writeUInt16LE(0, 28);
    chunks.push(local, nameBytes, payload);

    const mode = modeFor(entry.mode, entry.executable);
    const record = Buffer.alloc(46);
    record.writeUInt32LE(CENTRAL_SIGNATURE, 0);
    record.writeUInt16LE((3 << 8) | 30, 4); // made by Unix, version 3.0
    record.writeUInt16LE(20, 6);
    record.writeUInt16LE(UTF8_FLAG, 8);
    record.writeUInt16LE(method, 10);
    record.writeUInt16LE(DOS_TIME, 12);
    record.writeUInt16LE(DOS_DATE, 14);
    record.writeUInt32LE(crc, 16);
    record.writeUInt32LE(payload.length, 20);
    record.writeUInt32LE(data.length, 24);
    record.writeUInt16LE(nameBytes.length, 28);
    record.writeUInt16LE(0, 30); // extra
    record.writeUInt16LE(0, 32); // comment
    record.writeUInt16LE(0, 34); // disk
    record.writeUInt16LE(0, 36); // internal attributes
    record.writeUInt32LE(((0o100000 | mode) << 16) >>> 0, 38);
    record.writeUInt32LE(offset, 42);
    central.push(record, nameBytes);
    offset += local.length + nameBytes.length + payload.length;
  }
  const centralSize = central.reduce((total, part) => total + part.length, 0);
  const end = Buffer.alloc(22);
  end.writeUInt32LE(END_SIGNATURE, 0);
  end.writeUInt16LE(0, 4);
  end.writeUInt16LE(0, 6);
  end.writeUInt16LE(entries.length, 8);
  end.writeUInt16LE(entries.length, 10);
  end.writeUInt32LE(centralSize, 12);
  end.writeUInt32LE(offset, 16);
  end.writeUInt16LE(0, 20);
  return Buffer.concat([...chunks, ...central, end]);
}

/** Read a ZIP archive and return [{name, data, mode}]. */
export function readZip(buffer) {
  const data = Buffer.isBuffer(buffer) ? buffer : Buffer.from(buffer);
  let endOffset = -1;
  for (let index = data.length - 22; index >= Math.max(0, data.length - 65557); index -= 1) {
    if (data.readUInt32LE(index) === END_SIGNATURE) {
      endOffset = index;
      break;
    }
  }
  if (endOffset < 0) throw new Error('not a ZIP archive (end of central directory not found)');
  const count = data.readUInt16LE(endOffset + 10);
  const centralOffset = data.readUInt32LE(endOffset + 16);
  const entries = [];
  let position = centralOffset;
  for (let index = 0; index < count; index += 1) {
    if (data.readUInt32LE(position) !== CENTRAL_SIGNATURE) {
      throw new Error('corrupt ZIP central directory');
    }
    const method = data.readUInt16LE(position + 10);
    const crc = data.readUInt32LE(position + 16);
    const compressedSize = data.readUInt32LE(position + 20);
    const uncompressedSize = data.readUInt32LE(position + 24);
    const nameLength = data.readUInt16LE(position + 28);
    const extraLength = data.readUInt16LE(position + 30);
    const commentLength = data.readUInt16LE(position + 32);
    const external = data.readUInt32LE(position + 38);
    const localOffset = data.readUInt32LE(position + 42);
    const name = data.subarray(position + 46, position + 46 + nameLength).toString('utf8');
    position += 46 + nameLength + extraLength + commentLength;
    if (data.readUInt32LE(localOffset) !== LOCAL_SIGNATURE) {
      throw new Error(`corrupt ZIP local header for ${name}`);
    }
    const localNameLength = data.readUInt16LE(localOffset + 26);
    const localExtraLength = data.readUInt16LE(localOffset + 28);
    const start = localOffset + 30 + localNameLength + localExtraLength;
    const payload = data.subarray(start, start + compressedSize);
    let content;
    if (method === 0) content = Buffer.from(payload);
    else if (method === 8) content = zlib.inflateRawSync(payload);
    else throw new Error(`unsupported ZIP compression method ${method} in ${name}`);
    if (content.length !== uncompressedSize) {
      throw new Error(`size mismatch in ${name}`);
    }
    if (crc32(content) !== crc) throw new Error(`checksum mismatch in ${name}`);
    const mode = (external >>> 16) & 0o777;
    entries.push({ name, data: content, mode });
  }
  return entries;
}

/** Extract a ZIP archive into a directory, refusing unsafe names. */
export function extractZip(entries, destination) {
  const root = path.resolve(destination);
  for (const entry of entries) {
    const name = entry.name.replace(/\\/g, '/');
    if (!name || name.startsWith('/') || name.split('/').includes('..')) {
      throw new Error(`unsafe archive entry name: ${entry.name}`);
    }
    const target = path.resolve(root, name);
    if (target !== root && !target.startsWith(root + path.sep)) {
      throw new Error(`archive entry escapes the destination: ${entry.name}`);
    }
    if (name.endsWith('/')) {
      mkdirSync(target, { recursive: true });
      continue;
    }
    mkdirSync(path.dirname(target), { recursive: true });
    writeFileSync(target, entry.data);
    if (entry.mode & 0o111) {
      try {
        chmodSync(target, 0o755);
      } catch {
        /* file systems without executable bits keep the file readable */
      }
    }
  }
}

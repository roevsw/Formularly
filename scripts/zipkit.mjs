// Minimal ZIP writer and reader for deterministic delivery archives.
//
// Only Node built-ins are used (`node:zlib`). The writer produces the
// classic 32-bit ZIP format: sorted entries, a fixed DOS timestamp, fixed
// Unix permission bits and UTF-8 names, so the same input tree yields the
// same archive bytes. Stored entries are used for empty or incompressible
// files; everything else is deflated at level 9.

import zlib from 'node:zlib';

export const FIXED_DOS_TIME = 0;
export const FIXED_DOS_DATE = 0x0021; // 1980-01-01 00:00:00

const LOCAL_SIG = 0x04034b50;
const CENTRAL_SIG = 0x02014b50;
const EOCD_SIG = 0x06054b50;
const FLAG_UTF8 = 0x0800;
const FLAG_ENCRYPTED = 0x0001;
const METHOD_STORE = 0;
const METHOD_DEFLATE = 8;
const VERSION_NEEDED = 20;
const VERSION_MADE_BY_UNIX = (3 << 8) | VERSION_NEEDED;
const MAX_UINT16 = 0xffff;
const MAX_UINT32 = 0xffffffff;

export class ZipFormatError extends Error {
  constructor(message) {
    super(message);
    this.name = 'ZipFormatError';
  }
}

const CRC_TABLE = (() => {
  const table = new Uint32Array(256);
  for (let n = 0; n < 256; n += 1) {
    let value = n;
    for (let bit = 0; bit < 8; bit += 1) {
      value = value & 1 ? 0xedb88320 ^ (value >>> 1) : value >>> 1;
    }
    table[n] = value >>> 0;
  }
  return table;
})();

export function crc32(data, seed = 0) {
  const bytes = Buffer.isBuffer(data) ? data : Buffer.from(data);
  let value = (seed ^ 0xffffffff) >>> 0;
  for (let index = 0; index < bytes.length; index += 1) {
    value = CRC_TABLE[(value ^ bytes[index]) & 0xff] ^ (value >>> 8);
  }
  return (value ^ 0xffffffff) >>> 0;
}

function isAscii(text) {
  for (let index = 0; index < text.length; index += 1) {
    if (text.charCodeAt(index) > 0x7f) return false;
  }
  return true;
}

function validateEntryName(name, { allowDirectory = false } = {}) {
  if (typeof name !== 'string' || name.length === 0) {
    throw new ZipFormatError('entry name must be a non-empty string');
  }
  if (name.startsWith('/') || name.startsWith('\\') || /^[A-Za-z]:/.test(name)) {
    throw new ZipFormatError(`absolute entry name: ${name}`);
  }
  if (name.includes('\\')) throw new ZipFormatError(`backslash in entry name: ${name}`);
  if (/[\u0000-\u001f\u007f]/.test(name)) throw new ZipFormatError(`control character in entry name: ${name}`);
  const body = allowDirectory && name.endsWith('/') ? name.slice(0, -1) : name;
  if (body.length === 0) throw new ZipFormatError(`empty entry name: ${name}`);
  for (const segment of body.split('/')) {
    if (segment === '' || segment === '.' || segment === '..') {
      throw new ZipFormatError(`unsafe entry name: ${name}`);
    }
  }
  if (!allowDirectory && name.endsWith('/')) {
    throw new ZipFormatError(`directory entry is not expected: ${name}`);
  }
}

function byteCompare(left, right) {
  return Buffer.compare(left, right);
}

function deflateRaw(data) {
  return zlib.deflateRawSync(data, {
    level: 9,
    memLevel: 9,
    strategy: zlib.constants.Z_DEFAULT_STRATEGY,
  });
}

/**
 * Build a deterministic ZIP archive.
 *
 * @param {Array<{name: string, data: Buffer|Uint8Array|string, mode?: number}>} entries
 * @param {{store?: boolean}} [options]
 * @returns {Buffer}
 */
export function buildZip(entries, options = {}) {
  if (!Array.isArray(entries) || entries.length === 0) {
    throw new ZipFormatError('an archive needs at least one entry');
  }
  const store = Boolean(options.store);
  const prepared = entries.map((entry) => {
    validateEntryName(entry.name);
    const data = Buffer.isBuffer(entry.data) ? entry.data : Buffer.from(entry.data ?? '');
    const mode = entry.mode ?? 0o644;
    if (!Number.isInteger(mode) || mode < 0 || mode > 0o7777) {
      throw new ZipFormatError(`invalid mode for ${entry.name}: ${mode}`);
    }
    return { name: entry.name, nameBytes: Buffer.from(entry.name, 'utf8'), data, mode };
  });
  prepared.sort((left, right) => byteCompare(left.nameBytes, right.nameBytes));
  for (let index = 1; index < prepared.length; index += 1) {
    if (byteCompare(prepared[index - 1].nameBytes, prepared[index].nameBytes) === 0) {
      throw new ZipFormatError(`duplicate entry name: ${prepared[index].name}`);
    }
  }
  if (prepared.length > MAX_UINT16) {
    throw new ZipFormatError('too many entries for the classic ZIP format');
  }

  const localParts = [];
  const centralParts = [];
  let offset = 0;
  for (const entry of prepared) {
    const crc = crc32(entry.data);
    let method = METHOD_STORE;
    let payload = entry.data;
    if (!store && entry.data.length > 0) {
      const deflated = deflateRaw(entry.data);
      if (deflated.length < entry.data.length) {
        method = METHOD_DEFLATE;
        payload = deflated;
      }
    }
    if (entry.data.length > MAX_UINT32 || payload.length > MAX_UINT32 || offset > MAX_UINT32) {
      throw new ZipFormatError('archive exceeds the classic ZIP size limit');
    }
    const flags = isAscii(entry.name) ? 0 : FLAG_UTF8;

    const local = Buffer.alloc(30);
    local.writeUInt32LE(LOCAL_SIG, 0);
    local.writeUInt16LE(VERSION_NEEDED, 4);
    local.writeUInt16LE(flags, 6);
    local.writeUInt16LE(method, 8);
    local.writeUInt16LE(FIXED_DOS_TIME, 10);
    local.writeUInt16LE(FIXED_DOS_DATE, 12);
    local.writeUInt32LE(crc, 14);
    local.writeUInt32LE(payload.length, 18);
    local.writeUInt32LE(entry.data.length, 22);
    local.writeUInt16LE(entry.nameBytes.length, 26);
    local.writeUInt16LE(0, 28);
    localParts.push(local, entry.nameBytes, payload);

    const central = Buffer.alloc(46);
    central.writeUInt32LE(CENTRAL_SIG, 0);
    central.writeUInt16LE(VERSION_MADE_BY_UNIX, 4);
    central.writeUInt16LE(VERSION_NEEDED, 6);
    central.writeUInt16LE(flags, 8);
    central.writeUInt16LE(method, 10);
    central.writeUInt16LE(FIXED_DOS_TIME, 12);
    central.writeUInt16LE(FIXED_DOS_DATE, 14);
    central.writeUInt32LE(crc, 16);
    central.writeUInt32LE(payload.length, 20);
    central.writeUInt32LE(entry.data.length, 24);
    central.writeUInt16LE(entry.nameBytes.length, 28);
    central.writeUInt16LE(0, 30);
    central.writeUInt16LE(0, 32);
    central.writeUInt16LE(0, 34);
    central.writeUInt16LE(0, 36);
    central.writeUInt32LE(((0o100000 | entry.mode) << 16) >>> 0, 38);
    central.writeUInt32LE(offset, 42);
    centralParts.push(central, entry.nameBytes);

    offset += local.length + entry.nameBytes.length + payload.length;
  }

  const centralSize = centralParts.reduce((total, part) => total + part.length, 0);
  const centralOffset = offset;
  if (centralOffset > MAX_UINT32 || centralSize > MAX_UINT32) {
    throw new ZipFormatError('archive exceeds the classic ZIP size limit');
  }
  const eocd = Buffer.alloc(22);
  eocd.writeUInt32LE(EOCD_SIG, 0);
  eocd.writeUInt16LE(0, 4);
  eocd.writeUInt16LE(0, 6);
  eocd.writeUInt16LE(prepared.length, 8);
  eocd.writeUInt16LE(prepared.length, 10);
  eocd.writeUInt32LE(centralSize, 12);
  eocd.writeUInt32LE(centralOffset, 16);
  eocd.writeUInt16LE(0, 20);

  return Buffer.concat([...localParts, ...centralParts, eocd]);
}

function decodeName(bytes, flags) {
  const decoder = new TextDecoder('utf-8', { fatal: true });
  try {
    return decoder.decode(bytes);
  } catch (error) {
    if (flags & FLAG_UTF8) {
      throw new ZipFormatError('entry name is not valid UTF-8');
    }
    return Buffer.from(bytes).toString('latin1');
  }
}

/**
 * Read a ZIP archive and verify every entry (CRC, sizes, supported method).
 *
 * @param {Buffer|Uint8Array} input
 * @returns {{entries: Array<object>, comment: string}}
 */
export function parseZip(input) {
  const buffer = Buffer.isBuffer(input) ? input : Buffer.from(input);
  if (buffer.length < 22) throw new ZipFormatError('file is too small to be a zip archive');

  let eocdOffset = -1;
  const lowest = Math.max(0, buffer.length - 22 - 0xffff);
  for (let index = buffer.length - 22; index >= lowest; index -= 1) {
    if (buffer.readUInt32LE(index) !== EOCD_SIG) continue;
    const commentLength = buffer.readUInt16LE(index + 20);
    if (index + 22 + commentLength === buffer.length) {
      eocdOffset = index;
      break;
    }
  }
  if (eocdOffset < 0) throw new ZipFormatError('end of central directory record not found');

  const diskNumber = buffer.readUInt16LE(eocdOffset + 4);
  const centralDisk = buffer.readUInt16LE(eocdOffset + 6);
  const entriesOnDisk = buffer.readUInt16LE(eocdOffset + 8);
  const entryCount = buffer.readUInt16LE(eocdOffset + 10);
  const centralSize = buffer.readUInt32LE(eocdOffset + 12);
  const centralOffset = buffer.readUInt32LE(eocdOffset + 16);
  const commentLength = buffer.readUInt16LE(eocdOffset + 20);
  if (diskNumber !== 0 || centralDisk !== 0 || entriesOnDisk !== entryCount) {
    throw new ZipFormatError('multi-disk archives are not supported');
  }
  if (entryCount === MAX_UINT16 || centralOffset === MAX_UINT32 || centralSize === MAX_UINT32) {
    throw new ZipFormatError('ZIP64 archives are not supported');
  }
  if (centralOffset + centralSize > eocdOffset) {
    throw new ZipFormatError('central directory lies outside the archive');
  }

  const entries = [];
  let position = centralOffset;
  for (let index = 0; index < entryCount; index += 1) {
    if (position + 46 > centralOffset + centralSize) {
      throw new ZipFormatError('truncated central directory');
    }
    if (buffer.readUInt32LE(position) !== CENTRAL_SIG) {
      throw new ZipFormatError(`bad central directory signature at offset ${position}`);
    }
    const versionMadeBy = buffer.readUInt16LE(position + 4);
    const flags = buffer.readUInt16LE(position + 8);
    const method = buffer.readUInt16LE(position + 10);
    const crc = buffer.readUInt32LE(position + 16);
    const compressedSize = buffer.readUInt32LE(position + 20);
    const uncompressedSize = buffer.readUInt32LE(position + 24);
    const nameLength = buffer.readUInt16LE(position + 28);
    const extraLength = buffer.readUInt16LE(position + 30);
    const entryCommentLength = buffer.readUInt16LE(position + 32);
    const externalAttributes = buffer.readUInt32LE(position + 38);
    const localOffset = buffer.readUInt32LE(position + 42);
    const nameStart = position + 46;
    const next = nameStart + nameLength + extraLength + entryCommentLength;
    if (next > centralOffset + centralSize) throw new ZipFormatError('truncated central directory entry');
    const name = decodeName(buffer.subarray(nameStart, nameStart + nameLength), flags);
    validateEntryName(name, { allowDirectory: true });
    if (flags & FLAG_ENCRYPTED) throw new ZipFormatError(`encrypted entry is not supported: ${name}`);

    if (localOffset + 30 > buffer.length || buffer.readUInt32LE(localOffset) !== LOCAL_SIG) {
      throw new ZipFormatError(`bad local header for ${name}`);
    }
    const localNameLength = buffer.readUInt16LE(localOffset + 26);
    const localExtraLength = buffer.readUInt16LE(localOffset + 28);
    const dataStart = localOffset + 30 + localNameLength + localExtraLength;
    if (dataStart + compressedSize > buffer.length) {
      throw new ZipFormatError(`truncated data for ${name}`);
    }
    const payload = buffer.subarray(dataStart, dataStart + compressedSize);
    let data;
    if (method === METHOD_STORE) {
      data = Buffer.from(payload);
    } else if (method === METHOD_DEFLATE) {
      try {
        data = zlib.inflateRawSync(payload);
      } catch (error) {
        throw new ZipFormatError(`cannot inflate ${name}: ${error.message}`);
      }
    } else {
      throw new ZipFormatError(`unsupported compression method ${method} for ${name}`);
    }
    if (data.length !== uncompressedSize) {
      throw new ZipFormatError(`size mismatch for ${name}: expected ${uncompressedSize}, got ${data.length}`);
    }
    const actualCrc = crc32(data);
    if (actualCrc !== crc) {
      throw new ZipFormatError(`CRC mismatch for ${name}: expected ${crc.toString(16)}, got ${actualCrc.toString(16)}`);
    }
    const createSystem = (versionMadeBy >>> 8) & 0xff;
    const mode = createSystem === 3 ? (externalAttributes >>> 16) & 0o7777 : null;
    entries.push({
      name,
      data,
      isDir: name.endsWith('/'),
      mode,
      method,
      flags,
      crc,
      compressedSize,
      uncompressedSize,
      externalAttributes,
      versionMadeBy,
      localOffset,
    });
    position = next;
  }
  if (position !== centralOffset + centralSize) {
    throw new ZipFormatError('central directory size does not match its entries');
  }
  const comment = buffer.subarray(eocdOffset + 22, eocdOffset + 22 + commentLength).toString('utf8');
  return { entries, comment };
}

export function formatBytes(count) {
  if (count < 1000) return `${count} B`;
  if (count < 1_000_000) return `${(count / 1000).toFixed(2)} kB`;
  return `${(count / 1_000_000).toFixed(2)} MB`;
}

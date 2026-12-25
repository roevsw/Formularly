#!/usr/bin/env node
// Create and trust the local HTTPS certificate used by the Office add-ins.
//
// Office add-ins load their task panes from https://localhost:8443, so the
// browser or Office WebView must trust the certificate the local server uses.
// This helper creates that certificate with Node's own cryptography (no
// OpenSSL executable and no Python needed), writes the PEM/DER files the
// server looks for, and installs or removes the certificate in the per-user
// trust store on Windows, macOS or Linux.
//
// Commands:
//   ensure    create or reuse the certificate (PEM key, PEM certificate, DER copy)
//   status    show certificate details and whether the trust store holds it
//   verify    check the key pair, subject alternative names and a real TLS handshake
//   trust     add the certificate to the current user's trust store
//   untrust   remove it again
//   export    print the path of the DER/PEM copy for manual import
//
// The generated key is a development key for this computer; do not distribute it.

import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import tls from 'node:tls';
import { spawnSync } from 'node:child_process';
import { fileURLToPath, pathToFileURL } from 'node:url';

export const CERT_FILE = 'localhost-cert.pem';
export const KEY_FILE = 'localhost-key.pem';
export const DER_FILE = 'localhost-cert.cer';
export const COMMON_NAME = 'Formularly Local Development';
export const ORG_NAME = 'Formularly';
export const DEFAULT_HOSTNAMES = ['localhost'];
export const DEFAULT_IPS = ['127.0.0.1', '::1'];
export const MIN_VALID_DAYS = 7;

const HERE = path.dirname(fileURLToPath(import.meta.url));
export const REPO_ROOT = path.resolve(HERE, '..', '..');

/**
 * Per-user certificate folder, matching the native application: FORMULARLY_TLS_DIR,
 * then FORMULARLY_HOME/data/certificates, then the platform data folder.
 */
export function defaultCertDir(env = process.env, platform = process.platform, home = os.homedir()) {
  const nonEmpty = (name) => {
    const value = env[name];
    return typeof value === 'string' && value.trim() ? value : '';
  };
  const tls = nonEmpty('FORMULARLY_TLS_DIR');
  if (tls) return path.resolve(tls);
  const homeOverride = nonEmpty('FORMULARLY_HOME');
  if (homeOverride) return path.join(path.resolve(homeOverride), 'data', 'certificates');
  if (platform === 'win32') {
    const local = nonEmpty('LOCALAPPDATA') || nonEmpty('APPDATA');
    if (local) return path.join(local, 'Formularly', 'certificates');
    return path.join(home, 'AppData', 'Local', 'Formularly', 'certificates');
  }
  if (platform === 'darwin') {
    return path.join(home, 'Library', 'Application Support', 'Formularly', 'certificates');
  }
  const base = nonEmpty('XDG_DATA_HOME') || path.join(home, '.local', 'share');
  return path.join(base, 'formularly', 'certificates');
}

export const DEFAULT_DIR = defaultCertDir();

// --- minimal ASN.1 DER encoding ------------------------------------------------

export function derLen(n) {
  if (n < 0x80) return Buffer.from([n]);
  const bytes = [];
  let value = n;
  while (value > 0) {
    bytes.unshift(value & 0xff);
    value = Math.floor(value / 256);
  }
  return Buffer.from([0x80 | bytes.length, ...bytes]);
}

export function der(tag, ...contents) {
  const body = Buffer.concat(contents.map((item) => (Buffer.isBuffer(item) ? item : Buffer.from(item))));
  return Buffer.concat([Buffer.from([tag]), derLen(body.length), body]);
}

export function derInt(value) {
  let n = BigInt(value);
  if (n < 0n) throw new Error('negative integers are not encoded');
  if (n === 0n) return der(0x02, Buffer.from([0x00]));
  return derIntBytes(Buffer.from(n.toString(16).padStart(2 * Math.ceil(n.toString(16).length / 2), '0'), 'hex'));
}

export function derIntBytes(bytes) {
  let body = Buffer.from(bytes);
  while (body.length > 1 && body[0] === 0 && body[1] < 0x80) body = body.subarray(1);
  if (body.length === 0) body = Buffer.from([0x00]);
  if (body[0] & 0x80) body = Buffer.concat([Buffer.from([0x00]), body]);
  return der(0x02, body);
}

export function derSeq(...parts) { return der(0x30, ...parts); }
export function derSet(...parts) { return der(0x31, ...parts); }
export function derNull() { return Buffer.from([0x05, 0x00]); }
export function derBool(value) { return der(0x01, Buffer.from([value ? 0xff : 0x00])); }
export function derOctet(body) { return der(0x04, body); }
export function derBitString(body, unused = 0) { return der(0x03, Buffer.from([unused]), body); }

export function derOid(dotted) {
  const nums = dotted.split('.').map((part) => BigInt(part));
  const body = [Number(40n * nums[0] + nums[1])];
  for (const num of nums.slice(2)) {
    if (num < 0x80n) {
      body.push(Number(num));
      continue;
    }
    const chunks = [];
    let value = num;
    while (value > 0n) {
      chunks.unshift(Number(value & 0x7fn));
      value >>= 7n;
    }
    for (let i = 0; i < chunks.length; i += 1) {
      body.push(chunks[i] | (i < chunks.length - 1 ? 0x80 : 0));
    }
  }
  return der(0x06, Buffer.from(body));
}

function pad(num, width = 2) {
  return String(num).padStart(width, '0');
}

export function derTime(epochSeconds) {
  const when = new Date(epochSeconds * 1000);
  const year = when.getUTCFullYear();
  const stamp = `${pad(year % 100)}${pad(when.getUTCMonth() + 1)}${pad(when.getUTCDate())}`
    + `${pad(when.getUTCHours())}${pad(when.getUTCMinutes())}${pad(when.getUTCSeconds())}Z`;
  if (year >= 2050) {
    return der(0x18, Buffer.from(`${pad(year, 4)}${stamp.slice(2)}`, 'ascii'));
  }
  return der(0x17, Buffer.from(stamp, 'ascii'));
}

export function derName(commonName, org) {
  const rdn = (oid, text) => derSet(derSeq(derOid(oid), der(0x0c, Buffer.from(text, 'utf8'))));
  return derSeq(rdn('2.5.4.3', commonName), rdn('2.5.4.10', org));
}

export function ipBytes(address) {
  if (address.includes(':')) {
    const [head, tail] = address.split('::');
    const left = head ? head.split(':') : [];
    const right = tail !== undefined && tail !== '' ? tail.split(':') : [];
    const groups = [...left, ...Array(8 - left.length - right.length).fill('0'), ...right];
    const out = Buffer.alloc(16);
    groups.forEach((group, index) => {
      const value = parseInt(group || '0', 16);
      out.writeUInt16BE(value, index * 2);
    });
    return out;
  }
  const parts = address.split('.').map((part) => Number(part));
  if (parts.length !== 4 || parts.some((part) => !Number.isInteger(part) || part < 0 || part > 255)) {
    throw new Error(`invalid IP address: ${address}`);
  }
  return Buffer.from(parts);
}

export function generalNames(hostnames, ips) {
  const names = [];
  for (const host of hostnames) names.push(der(0x82, Buffer.from(host, 'ascii')));
  for (const ip of ips) names.push(der(0x87, ipBytes(ip)));
  return derSeq(...names);
}

export function pemEncode(label, body) {
  const text = Buffer.from(body).toString('base64');
  const lines = [];
  for (let i = 0; i < text.length; i += 64) lines.push(text.slice(i, i + 64));
  return `-----BEGIN ${label}-----\n${lines.join('\n')}\n-----END ${label}-----\n`;
}

export function pemToDer(data) {
  const buffer = Buffer.isBuffer(data) ? data : Buffer.from(String(data), 'latin1');
  const text = buffer.toString('latin1');
  if (!text.includes('-----BEGIN')) return buffer;
  const lines = text.split(/\r?\n/).map((line) => line.trim())
    .filter((line) => line && !line.startsWith('-----'));
  return Buffer.from(lines.join(''), 'base64');
}

// --- certificate generation ----------------------------------------------------

export function generateSelfSigned({
  hostnames = DEFAULT_HOSTNAMES,
  ips = DEFAULT_IPS,
  days = 397,
  bits = 2048,
} = {}) {
  if (bits < 2048 || bits % 256 !== 0) {
    throw new Error('RSA key size must be a multiple of 256 and at least 2048 bits');
  }
  const { publicKey, privateKey } = crypto.generateKeyPairSync('rsa', {
    modulusLength: bits,
    publicExponent: 65537,
  });
  const rsaPublic = publicKey.export({ format: 'der', type: 'pkcs1' });
  const spki = publicKey.export({ format: 'der', type: 'spki' });
  const now = Date.now() / 1000;
  const notBefore = now - 300;
  const notAfter = now + Math.trunc(days) * 86400;
  const name = derName(COMMON_NAME, ORG_NAME);
  // Leaf profile: digitalSignature and keyEncipherment only (not a certificate authority).
  const keyUsage = derBitString(Buffer.from([0xa0]), 5);
  const ski = crypto.createHash('sha1').update(rsaPublic).digest();
  const extensions = [
    derSeq(derOid('2.5.29.19'), derBool(true), derOctet(derSeq())),
    derSeq(derOid('2.5.29.15'), derBool(true), derOctet(keyUsage)),
    derSeq(derOid('2.5.29.37'), derOctet(derSeq(derOid('1.3.6.1.5.5.7.3.1')))),
    derSeq(derOid('2.5.29.14'), derOctet(derOctet(ski))),
    derSeq(derOid('2.5.29.35'), derOctet(derSeq(der(0x80, ski)))),
    derSeq(derOid('2.5.29.17'), derOctet(generalNames(hostnames, ips))),
  ];
  const serial = crypto.randomBytes(15);
  serial[0] |= 0x80;
  const tbs = derSeq(
    der(0xa0, derInt(2)),
    derIntBytes(serial),
    derSeq(derOid('1.2.840.113549.1.1.11'), derNull()),
    name,
    derSeq(derTime(notBefore), derTime(notAfter)),
    name,
    spki,
    der(0xa3, derSeq(...extensions)),
  );
  const signature = crypto.sign('sha256', tbs, privateKey);
  const certDer = derSeq(
    tbs,
    derSeq(derOid('1.2.840.113549.1.1.11'), derNull()),
    derBitString(signature),
  );
  const keyPem = privateKey.export({ format: 'pem', type: 'pkcs8' });
  return { certPem: pemEncode('CERTIFICATE', certDer), keyPem, certDer };
}

// --- minimal DER reading -------------------------------------------------------

export function readTlv(data, pos = 0) {
  if (pos + 2 > data.length) throw new Error('truncated DER value');
  const tag = data[pos];
  let offset = pos + 1;
  const first = data[offset];
  offset += 1;
  let length = first;
  if (first & 0x80) {
    const count = first & 0x7f;
    if (count === 0 || offset + count > data.length) throw new Error('unsupported DER length');
    length = 0;
    for (let i = 0; i < count; i += 1) length = length * 256 + data[offset + i];
    offset += count;
  }
  if (offset + length > data.length) throw new Error('truncated DER content');
  return { tag, body: data.subarray(offset, offset + length), next: offset + length };
}

export function children(data) {
  const out = [];
  let pos = 0;
  while (pos < data.length) {
    const tlv = readTlv(data, pos);
    out.push([tlv.tag, tlv.body]);
    pos = tlv.next;
  }
  return out;
}

export function decodeOid(body) {
  if (!body || body.length === 0) return '';
  const parts = [Math.floor(body[0] / 40), body[0] % 40];
  let value = 0n;
  for (let i = 1; i < body.length; i += 1) {
    value = (value << 7n) | BigInt(body[i] & 0x7f);
    if (!(body[i] & 0x80)) {
      parts.push(Number(value));
      value = 0n;
    }
  }
  return parts.join('.');
}

export function parseTime(tag, body) {
  const text = body.toString('ascii');
  let year; let month; let day; let hour; let minute; let second;
  if (tag === 0x17) {
    year = 2000 + Number(text.slice(0, 2));
    if (year >= 2050) year -= 100;
    [month, day, hour, minute, second] = [2, 4, 6, 8, 10].map((i) => Number(text.slice(i, i + 2)));
  } else {
    year = Number(text.slice(0, 4));
    [month, day, hour, minute, second] = [4, 6, 8, 10, 12].map((i) => Number(text.slice(i, i + 2)));
  }
  return Date.UTC(year, month - 1, day, hour, minute, second) / 1000;
}

function toDer(certData) {
  if (Buffer.isBuffer(certData)) return pemToDer(certData);
  if (certData instanceof Uint8Array) return pemToDer(Buffer.from(certData));
  const text = String(certData);
  if (text.includes('-----BEGIN')) return pemToDer(Buffer.from(text, 'latin1'));
  return pemToDer(fs.readFileSync(text));
}

function certificateFields(derBytes) {
  const outer = readTlv(derBytes, 0);
  if (outer.tag !== 0x30) throw new Error('certificate is not a DER sequence');
  const parts = children(outer.body);
  if (parts.length < 3) throw new Error('certificate structure is incomplete');
  const [tbsTag, tbs] = parts[0];
  if (tbsTag !== 0x30) throw new Error('certificate body is not a sequence');
  const fields = children(tbs);
  const index = fields.length && fields[0][0] === 0xa0 ? 1 : 0;
  return { derBytes, parts, fields, index };
}

export function tbsExtensionRecords(derBytes) {
  const { fields, index } = certificateFields(derBytes);
  const entries = [];
  for (const [tag, body] of fields.slice(index + 6)) {
    if (tag !== 0xa3) continue;
    const wrapper = children(body);
    if (!wrapper.length) continue;
    for (const [extTag, extBody] of children(wrapper[0][1])) {
      if (extTag !== 0x30) continue;
      const extParts = children(extBody);
      if (!extParts.length) continue;
      const oid = decodeOid(extParts[0][1]);
      const critical = extParts.length >= 3 && extParts[1][0] === 0x01 && extParts[1][1][0] !== 0x00;
      entries.push({ oid, critical, value: extParts[extParts.length - 1][1] });
    }
  }
  return entries;
}

export function tbsExtensions(derBytes) {
  return tbsExtensionRecords(derBytes).map(({ oid, value }) => [oid, value]);
}

const KEY_USAGE_NAMES = [
  'digitalSignature', 'nonRepudiation', 'keyEncipherment', 'dataEncipherment',
  'keyAgreement', 'keyCertSign', 'cRLSign', 'encipherOnly', 'decipherOnly',
];
const EXTENDED_KEY_USAGE_NAMES = new Map([
  ['1.3.6.1.5.5.7.3.1', 'serverAuth'],
  ['1.3.6.1.5.5.7.3.2', 'clientAuth'],
  ['1.3.6.1.5.5.7.3.3', 'codeSigning'],
  ['1.3.6.1.5.5.7.3.4', 'emailProtection'],
  ['1.3.6.1.5.5.7.3.8', 'timeStamping'],
  ['1.3.6.1.5.5.7.3.9', 'OCSPSigning'],
]);

export function certificateProfile(info) {
  const usages = info.key_usage || [];
  const allowedUsages = ['digitalSignature', 'keyEncipherment'];
  const keyUsageOk = info.key_usage_critical === true
    && usages.includes('digitalSignature')
    && usages.includes('keyEncipherment')
    && usages.every((name) => allowedUsages.includes(name));
  const ok = info.basic_constraints === true
    && info.basic_constraints_critical === true
    && info.ca === false
    && keyUsageOk
    && info.server_auth === true;
  const constraint = info.basic_constraints ? (info.ca ? 'CA:TRUE' : 'CA:FALSE') : '(missing)';
  const detail = `basicConstraints ${constraint}${info.basic_constraints_critical ? ' critical' : ''}`
    + ` | keyUsage ${usages.join(', ') || '(none)'}${info.key_usage_critical ? ' critical' : ''}`
    + ` | EKU ${(info.extended_key_usage || []).join(', ') || '(none)'}`;
  return { ok, detail };
}

export function extensionOids(certData) {
  return tbsExtensions(toDer(certData)).map(([oid]) => oid);
}

export function duplicateExtensions(certData) {
  const seen = new Set();
  const duplicates = [];
  for (const [oid] of tbsExtensions(toDer(certData))) {
    if (seen.has(oid) && !duplicates.includes(oid)) duplicates.push(oid);
    seen.add(oid);
  }
  return duplicates;
}

export function readCertInfo(certData) {
  let raw;
  if (Buffer.isBuffer(certData) || certData instanceof Uint8Array) raw = Buffer.from(certData);
  else if (String(certData).includes('-----BEGIN')) raw = Buffer.from(String(certData), 'latin1');
  else raw = fs.readFileSync(certData);
  const derBytes = pemToDer(raw);
  const { fields, index } = certificateFields(derBytes);
  const serialBody = fields[index][1];
  const serial = BigInt(`0x${serialBody.toString('hex') || '0'}`);
  const validity = children(fields[index + 3][1]);
  const notBefore = parseTime(validity[0][0], validity[0][1]);
  const notAfter = parseTime(validity[1][0], validity[1][1]);
  const spki = children(fields[index + 5][1]);
  let keyBits = 0;
  if (spki.length >= 2 && spki[1][0] === 0x03) {
    const inner = children(spki[1][1].subarray(1));
    if (inner.length && inner[0][0] === 0x30) {
      const numbers = children(inner[0][1]);
      if (numbers.length) keyBits = BigInt(`0x${numbers[0][1].toString('hex') || '0'}`).toString(2).length;
    }
  }
  const info = {
    der: derBytes,
    sha1: crypto.createHash('sha1').update(derBytes).digest('hex').toUpperCase(),
    sha256: crypto.createHash('sha256').update(derBytes).digest('hex').toUpperCase(),
    serial: serial.toString(16).toUpperCase(),
    not_before: notBefore,
    not_after: notAfter,
    days_left: Math.floor((notAfter - Date.now() / 1000) / 86400),
    dns_names: [],
    ip_addresses: [],
    ca: false,
    basic_constraints: false,
    basic_constraints_critical: false,
    key_usage: [],
    key_usage_critical: false,
    extended_key_usage: [],
    server_auth: false,
    key_bits: keyBits,
  };
  for (const { oid, critical, value } of tbsExtensionRecords(derBytes)) {
    if (oid === '2.5.29.17') {
      const container = children(value);
      if (!container.length) continue;
      for (const [nameTag, nameBody] of children(container[0][1])) {
        if (nameTag === 0x82) info.dns_names.push(nameBody.toString('ascii'));
        else if (nameTag === 0x87) info.ip_addresses.push(formatIp(nameBody));
      }
    } else if (oid === '2.5.29.19') {
      const container = children(value);
      if (!container.length || container[0][0] !== 0x30) continue;
      info.basic_constraints = true;
      info.basic_constraints_critical = critical;
      const inner = children(container[0][1]);
      info.ca = Boolean(inner.length && inner[0][0] === 0x01 && inner[0][1][0] !== 0x00);
    } else if (oid === '2.5.29.15') {
      const container = children(value);
      if (!container.length || container[0][0] !== 0x03 || container[0][1].length < 2) continue;
      info.key_usage_critical = critical;
      const bits = container[0][1];
      const data = bits.subarray(1);
      const bitCount = data.length * 8 - bits[0];
      for (let i = 0; i < KEY_USAGE_NAMES.length && i < bitCount; i += 1) {
        if (data[Math.floor(i / 8)] & (0x80 >> (i % 8))) info.key_usage.push(KEY_USAGE_NAMES[i]);
      }
    } else if (oid === '2.5.29.37') {
      const container = children(value);
      if (!container.length || container[0][0] !== 0x30) continue;
      for (const [nameTag, nameBody] of children(container[0][1])) {
        if (nameTag !== 0x06) continue;
        const eku = decodeOid(nameBody);
        info.extended_key_usage.push(EXTENDED_KEY_USAGE_NAMES.get(eku) || eku);
      }
      info.server_auth = info.extended_key_usage.includes('serverAuth');
    }
  }
  return info;
}

function formatIp(bytes) {
  if (bytes.length === 4) return [...bytes].join('.');
  const groups = [];
  for (let i = 0; i < 16; i += 2) groups.push(bytes.readUInt16BE(i).toString(16));
  // Compress the longest run of zero groups, like standard IPv6 notation.
  let bestStart = -1; let bestLen = 0;
  for (let i = 0; i < 8;) {
    if (groups[i] !== '0') { i += 1; continue; }
    let j = i;
    while (j < 8 && groups[j] === '0') j += 1;
    if (j - i > bestLen) { bestStart = i; bestLen = j - i; }
    i = j;
  }
  if (bestLen < 2) return groups.join(':');
  const head = groups.slice(0, bestStart).join(':');
  const tail = groups.slice(bestStart + bestLen).join(':');
  return `${head}::${tail}`;
}

// --- trust store helpers -------------------------------------------------------

export function run(cmd, { timeout = 60000, cwd } = {}) {
  try {
    const proc = spawnSync(cmd[0], cmd.slice(1), {
      encoding: 'utf8',
      timeout,
      cwd,
      windowsHide: true,
    });
    if (proc.error) {
      if (proc.error.code === 'ENOENT') return [127, '', `program not found: ${cmd[0]}`];
      return [1, proc.stdout || '', String(proc.error.message || proc.error)];
    }
    if (proc.signal === 'SIGTERM') return [124, proc.stdout || '', `command timed out: ${cmd.slice(0, 2).join(' ')}`];
    return [proc.status ?? 1, proc.stdout || '', proc.stderr || ''];
  } catch (exc) {
    return [1, '', String(exc.message || exc)];
  }
}

function loginKeychain() {
  const home = os.homedir();
  const modern = path.join(home, 'Library', 'Keychains', 'login.keychain-db');
  return fs.existsSync(modern) ? modern : path.join(home, 'Library', 'Keychains', 'login.keychain');
}

export function isTrusted(certPath = path.join(defaultCertDir(), CERT_FILE), name = COMMON_NAME) {
  if (!fs.existsSync(certPath)) return [null, `certificate file not found: ${certPath}`];
  const info = readCertInfo(certPath);
  if (process.platform === 'win32') {
    const [rc, out, err] = run(['certutil', '-user', '-store', 'Root']);
    if (rc !== 0 && !out) return [null, `certutil unavailable: ${(err || '').trim() || `exit ${rc}`}`];
    const compact = out.replace(/\s+/g, '').toUpperCase();
    if (compact.includes(info.sha1)) return [true, `SHA-1 ${info.sha1} found in CurrentUser\\Root`];
    return [false, `SHA-1 ${info.sha1} not found in CurrentUser\\Root`];
  }
  if (process.platform === 'darwin') {
    const [rc, out, err] = run(['security', 'verify-cert', '-c', String(certPath), '-p', 'ssl', '-s', 'localhost']);
    if (rc === 0) return [true, 'security verify-cert trusted the certificate for localhost'];
    return [false, (err || out || 'security verify-cert failed').trim()];
  }
  const nssDir = path.join(os.homedir(), '.pki', 'nssdb');
  if (which('certutil') && fs.existsSync(path.join(nssDir, 'cert9.db'))) {
    const [rc, out] = run(['certutil', '-L', '-d', `sql:${nssDir}`, '-n', name, '-a']);
    if (rc === 0 && out.trim()) {
      let stored = '';
      try {
        stored = crypto.createHash('sha1').update(pemToDer(Buffer.from(out, 'ascii'))).digest('hex').toUpperCase();
      } catch { stored = ''; }
      if (stored === info.sha1) return [true, `certificate ${name} present in the NSS database ${nssDir}`];
    }
    return [false, `certificate ${name} not found in the NSS database ${nssDir}`];
  }
  const anchors = [
    '/usr/local/share/ca-certificates/formularly-local.crt',
    '/etc/ssl/certs/formularly-local.pem',
  ];
  for (const anchor of anchors) {
    try {
      if (fs.existsSync(anchor)
        && crypto.createHash('sha256').update(pemToDer(fs.readFileSync(anchor))).digest('hex').toUpperCase() === info.sha256) {
        return [true, `certificate found in the system anchor ${anchor}`];
      }
    } catch { /* ignore unreadable anchors */ }
  }
  return [false, 'not found in an NSS database or system anchor; browser trust is not installed'];
}

export function which(program) {
  const pathValue = process.env.PATH || '';
  const extensions = process.platform === 'win32'
    ? (process.env.PATHEXT || '.EXE;.CMD;.BAT;.COM').split(';') : [''];
  for (const dir of pathValue.split(path.delimiter)) {
    if (!dir) continue;
    for (const ext of extensions) {
      const candidate = path.join(dir, program + ext);
      try {
        if (fs.existsSync(candidate) && fs.statSync(candidate).isFile()) return candidate;
      } catch { /* ignore */ }
    }
  }
  return null;
}

export function trustInstructions(certPem = path.join(defaultCertDir(), CERT_FILE), derFile = path.join(defaultCertDir(), DER_FILE)) {
  if (process.platform === 'win32') {
    return [
      'Run: node scripts\\office\\office_cert.mjs trust',
      `or: certutil -user -addstore Root "${derFile}"`,
      'When Windows shows the security warning, choose Yes.',
      'Restart Word and PowerPoint (and the browser) afterwards.',
    ];
  }
  if (process.platform === 'darwin') {
    return [
      'Run: node scripts/office/office_cert.mjs trust',
      `or: security add-trusted-cert -r trustRoot -k ~/Library/Keychains/login.keychain-db "${certPem}"`,
      'Enter your login keychain password when macOS asks.',
      'Restart Word and PowerPoint (and the browser) afterwards.',
    ];
  }
  return [
    'Run: node scripts/office/office_cert.mjs trust',
    'This adds the certificate to the NSS database used by Chromium, Chrome and Edge.',
    `For system tools run: sudo cp "${certPem}" /usr/local/share/ca-certificates/formularly-local.crt && sudo update-ca-certificates`,
    'Restart the browser afterwards.',
  ];
}

export function trustCert(certPath = path.join(defaultCertDir(), CERT_FILE), { name = COMMON_NAME, system = false } = {}) {
  const derPath = certPath.replace(/\.[^./\\]+$/, '.cer');
  if (!fs.existsSync(certPath)) return [1, `certificate file not found: ${certPath} (run "ensure" first)`];
  if (!fs.existsSync(derPath)) fs.writeFileSync(derPath, readCertInfo(certPath).der);
  const info = readCertInfo(certPath);
  if (process.platform === 'win32') {
    const [rc, out, err] = run(['certutil', '-user', '-addstore', 'Root', derPath]);
    const detail = (out.trim() || err.trim());
    if (rc === 0 && detail.toLowerCase().includes('added to store')) {
      return [0, `Added to CurrentUser\\Root: ${info.sha1}`];
    }
    return [rc === 0 ? 0 : 1, detail || `certutil exited with ${rc}`];
  }
  if (process.platform === 'darwin') {
    const keychain = loginKeychain();
    const [rc, out, err] = run(['security', 'add-trusted-cert', '-r', 'trustRoot', '-k', keychain, certPath]);
    if (rc === 0) return [0, `Trusted for the user in ${keychain}`];
    return [1, (err.trim() || out.trim() || `security add-trusted-cert failed with exit ${rc}`)];
  }
  if (system) {
    const uid = typeof process.getuid === 'function' ? process.getuid() : null;
    if (uid !== 0) {
      return [1, `system trust needs root; run: sudo cp "${certPath}" /usr/local/share/ca-certificates/formularly-local.crt `
        + '&& sudo update-ca-certificates'];
    }
    if (which('update-ca-certificates')) {
      fs.copyFileSync(certPath, '/usr/local/share/ca-certificates/formularly-local.crt');
      const [rc, out, err] = run(['update-ca-certificates']);
      return [rc === 0 ? 0 : 1, (out.trim() || err.trim() || `update-ca-certificates exited with ${rc}`)];
    }
    return [1, 'no supported system certificate updater was found'];
  }
  if (!which('certutil')) {
    return [2, 'NSS certutil is not installed (package libnss3-tools). Install it and rerun this command, '
      + `or import ${certPath} in the browser certificate settings.`];
  }
  const nssDir = path.join(os.homedir(), '.pki', 'nssdb');
  fs.mkdirSync(nssDir, { recursive: true });
  if (!fs.existsSync(path.join(nssDir, 'cert9.db'))) {
    const [rc, out, err] = run(['certutil', '-N', '-d', `sql:${nssDir}`, '--empty-password']);
    if (rc !== 0) return [1, `could not create the NSS database in ${nssDir}: ${err.trim() || out.trim()}`];
  }
  const [rc, out, err] = run(['certutil', '-A', '-d', `sql:${nssDir}`, '-n', name, '-t', 'C,,', '-i', certPath]);
  if (rc === 0) return [0, `Added to the NSS database ${nssDir} as "${name}"`];
  return [1, (err.trim() || out.trim() || `certutil -A failed with exit ${rc}`)];
}

export function untrustCert(certPath = path.join(defaultCertDir(), CERT_FILE), { name = COMMON_NAME } = {}) {
  if (!fs.existsSync(certPath)) return [1, `certificate file not found: ${certPath}`];
  const info = readCertInfo(certPath);
  if (process.platform === 'win32') {
    const [rc, out, err] = run(['certutil', '-user', '-delstore', 'Root', info.sha1]);
    return [rc === 0 ? 0 : 1, (out.trim() || err.trim() || `certutil exited with ${rc}`)];
  }
  if (process.platform === 'darwin') {
    const keychain = loginKeychain();
    const [rc, out, err] = run(['security', 'delete-certificate', '-Z', info.sha1, keychain]);
    return [rc === 0 ? 0 : 1, (out.trim() || err.trim() || `security delete-certificate exited with ${rc}`)];
  }
  if (which('certutil')) {
    const nssDir = path.join(os.homedir(), '.pki', 'nssdb');
    if (fs.existsSync(path.join(nssDir, 'cert9.db'))) {
      const [rc, out, err] = run(['certutil', '-D', '-d', `sql:${nssDir}`, '-n', name]);
      if (rc === 0) return [0, `Removed "${name}" from the NSS database ${nssDir}`];
      return [1, (err.trim() || out.trim() || `certutil -D failed with exit ${rc}`)];
    }
  }
  const anchor = '/usr/local/share/ca-certificates/formularly-local.crt';
  if (fs.existsSync(anchor)) {
    if (typeof process.getuid === 'function' && process.getuid() === 0) {
      fs.unlinkSync(anchor);
      return [0, `Removed system anchor ${anchor}`];
    }
    return [1, `system anchor present; remove it with: sudo rm "${anchor}" && sudo update-ca-certificates`];
  }
  return [1, 'no trusted copy was found to remove'];
}

// --- verification --------------------------------------------------------------

function isIpAddress(value) {
  return /^[0-9.]+$/.test(value) || value.includes(':');
}

export function handshakeCheck(certPath, keyPath, serverHostname) {
  return new Promise((resolve) => {
    const outcome = { ok: false, detail: 'handshake did not run' };
    let cert;
    let key;
    try {
      cert = fs.readFileSync(certPath);
      key = fs.readFileSync(keyPath);
    } catch (exc) {
      resolve({ ok: false, detail: `load failed: ${exc.message}` });
      return;
    }
    let finished = false;
    const finish = () => {
      if (finished) return;
      finished = true;
      try { server.close(); } catch { /* ignore */ }
      resolve(outcome);
    };
    const server = tls.createServer({
      cert,
      key,
      minVersion: 'TLSv1.2',
      maxVersion: 'TLSv1.3',
    }, (socket) => {
      socket.on('error', (exc) => { outcome.detail = `server side: ${exc.message}`; });
      socket.once('data', () => {
        try { socket.end('ok'); } catch { /* ignore */ }
      });
    });
    server.on('error', (exc) => {
      outcome.detail = `load_cert_chain failed: ${exc.message}`;
      finish();
    });
    server.listen(0, '127.0.0.1', () => {
      const port = server.address().port;
      const options = {
        host: '127.0.0.1',
        port,
        ca: cert,
        minVersion: 'TLSv1.2',
      };
      if (!isIpAddress(serverHostname)) options.servername = serverHostname;
      const client = tls.connect(options, () => {
        client.write('ping');
      });
      let reply = '';
      const timer = setTimeout(() => {
        outcome.detail = 'client side: handshake timed out';
        client.destroy();
        finish();
      }, 10000);
      client.on('data', (chunk) => { reply += chunk.toString('ascii'); });
      client.on('end', () => {
        clearTimeout(timer);
        if (reply === 'ok') {
          outcome.ok = true;
          outcome.detail = `verified certificate and hostname ${serverHostname}`;
        } else if (outcome.detail === 'handshake did not run') {
          outcome.detail = 'unexpected reply from test listener';
        }
        finish();
      });
      client.on('error', (exc) => {
        clearTimeout(timer);
        if (!outcome.detail.startsWith('server side')) outcome.detail = `client side: ${exc.message}`;
        client.destroy();
        finish();
      });
    });
  });
}

export async function verifyCert(certPath = path.join(defaultCertDir(), CERT_FILE), keyPath = path.join(defaultCertDir(), KEY_FILE)) {
  const checks = [];
  const add = (name, ok, detail) => { checks.push({ name, ok: Boolean(ok), detail }); };
  if (!fs.existsSync(certPath)) {
    add('certificate file', false, `missing: ${certPath}`);
    return checks;
  }
  if (!fs.existsSync(keyPath)) {
    add('private key file', false, `missing: ${keyPath}`);
    return checks;
  }
  add('certificate file', true, String(certPath));
  add('private key file', true, String(keyPath));
  let info;
  try {
    info = readCertInfo(certPath);
    add('certificate parsing', true, `SHA-256 ${info.sha256}`);
  } catch (exc) {
    add('certificate parsing', false, String(exc.message || exc));
    return checks;
  }
  add('subject alternative names', info.dns_names.includes('localhost') && info.ip_addresses.includes('127.0.0.1'),
    `DNS: ${info.dns_names.join(', ') || '(none)'} | IP: ${info.ip_addresses.join(', ') || '(none)'}`);
  add('validity', info.days_left > 0, `expires in ${info.days_left} days`);
  add('key size', info.key_bits >= 2048, `${info.key_bits}-bit RSA`);
  const profile = certificateProfile(info);
  add('certificate profile', profile.ok, profile.detail);
  const duplicates = duplicateExtensions(fs.readFileSync(certPath));
  add('no duplicate extensions', duplicates.length === 0,
    duplicates.length ? `duplicate: ${duplicates.join(', ')}` : `${extensionOids(fs.readFileSync(certPath)).length} unique extensions`);
  try {
    tls.createSecureContext({ cert: fs.readFileSync(certPath), key: fs.readFileSync(keyPath) });
    add('certificate and key match', true, 'createSecureContext accepted the pair');
  } catch (exc) {
    add('certificate and key match', false, String(exc.message || exc));
    return checks;
  }
  let result = await handshakeCheck(certPath, keyPath, 'localhost');
  add('TLS handshake for localhost', result.ok, result.detail);
  result = await handshakeCheck(certPath, keyPath, '127.0.0.1');
  add('TLS handshake for 127.0.0.1', result.ok, result.detail);
  result = await handshakeCheck(certPath, keyPath, 'not-the-local-host.invalid');
  add('TLS rejects another hostname', !result.ok, 'a mismatching hostname is refused as expected');
  return checks;
}

// --- ensure --------------------------------------------------------------------

export function opensslConfig(hostnames, ips) {
  const san = [...hostnames.map((h) => `DNS:${h}`), ...ips.map((ip) => `IP:${ip}`)].join(', ');
  return [
    '[req]',
    'distinguished_name = formularly_dn',
    'prompt = no',
    'x509_extensions = formularly_ext',
    '',
    '[formularly_dn]',
    `CN = ${COMMON_NAME}`,
    `O = ${ORG_NAME}`,
    '',
    '[formularly_ext]',
    'basicConstraints = critical,CA:FALSE',
    'keyUsage = critical,digitalSignature,keyEncipherment',
    'extendedKeyUsage = serverAuth',
    `subjectAltName = ${san}`,
    'subjectKeyIdentifier = hash',
    'authorityKeyIdentifier = keyid:always',
    '',
  ].join('\n');
}

export function opensslGenerate(cert, key, der, hostnames, ips, days, bits) {
  const folder = path.dirname(cert);
  fs.mkdirSync(folder, { recursive: true });
  const token = crypto.randomBytes(6).toString('hex');
  const config = path.join(folder, `.openssl-${token}.cnf`);
  const keyTmp = path.join(folder, `.key-${token}.pem`);
  const certTmp = path.join(folder, `.cert-${token}.pem`);
  try {
    fs.writeFileSync(config, opensslConfig(hostnames, ips), { encoding: 'ascii' });
    const [rc, out, err] = run([
      'openssl', 'req', '-x509', '-newkey', `rsa:${bits}`, '-sha256', '-nodes',
      '-days', String(days), '-config', config, '-extensions', 'formularly_ext',
      '-subj', `/CN=${COMMON_NAME}/O=${ORG_NAME}`,
      '-keyout', keyTmp, '-out', certTmp,
    ], { timeout: 120000 });
    if (rc !== 0) throw new Error(err.trim() || out.trim() || `openssl exited with ${rc}`);
    const certPem = fs.readFileSync(certTmp, 'latin1');
    const derBytes = pemToDer(Buffer.from(certPem, 'latin1'));
    const duplicates = duplicateExtensions(derBytes);
    if (duplicates.length) throw new Error(`openssl produced duplicate extensions: ${duplicates.join(', ')}`);
    const info = readCertInfo(derBytes);
    if (!info.dns_names.includes('localhost') || !info.ip_addresses.includes('127.0.0.1')) {
      throw new Error('openssl produced a certificate with unexpected subject alternative names');
    }
    const profile = certificateProfile(info);
    if (!profile.ok) throw new Error(`openssl produced an unexpected certificate profile: ${profile.detail}`);
    try {
      tls.createSecureContext({ cert: fs.readFileSync(certTmp), key: fs.readFileSync(keyTmp) });
    } catch (exc) {
      throw new Error(`openssl produced an unusable key pair: ${exc.message}`);
    }
    fs.renameSync(certTmp, cert);
    fs.renameSync(keyTmp, key);
    fs.writeFileSync(der, derBytes);
  } finally {
    for (const leftover of [config, keyTmp, certTmp]) {
      try { fs.unlinkSync(leftover); } catch { /* already gone */ }
    }
  }
}

export function ensureCert(outDir = null, {
  days = 397,
  bits = 2048,
  backend = 'auto',
  force = false,
  hostnames = DEFAULT_HOSTNAMES,
  ips = DEFAULT_IPS,
} = {}) {
  const out = outDir ? String(outDir) : defaultCertDir();
  fs.mkdirSync(out, { recursive: true });
  const cert = path.join(out, CERT_FILE);
  const key = path.join(out, KEY_FILE);
  const der = path.join(out, DER_FILE);
  let generated = false;
  let usedBackend = 'reused';
  let reusable = false;
  if (!force && fs.existsSync(cert) && fs.existsSync(key)) {
    try {
      const info = readCertInfo(cert);
      tls.createSecureContext({ cert: fs.readFileSync(cert), key: fs.readFileSync(key) });
      reusable = info.days_left > MIN_VALID_DAYS
        && info.dns_names.includes('localhost')
        && info.ip_addresses.includes('127.0.0.1')
        && duplicateExtensions(fs.readFileSync(cert)).length === 0
        && certificateProfile(info).ok;
    } catch { reusable = false; }
  }
  if (!reusable) {
    const wanted = String(backend || 'auto').toLowerCase();
    if (wanted === 'openssl' && which('openssl')) {
      opensslGenerate(cert, key, der, hostnames, ips, days, bits);
      usedBackend = 'openssl';
      generated = true;
    }
    if (!generated) {
      const made = generateSelfSigned({ hostnames, ips, days, bits });
      fs.writeFileSync(cert, made.certPem, { encoding: 'ascii' });
      fs.writeFileSync(key, made.keyPem, { encoding: 'ascii', mode: 0o600 });
      fs.writeFileSync(der, made.certDer);
      usedBackend = 'builtin';
      generated = true;
    }
    try { fs.chmodSync(key, 0o600); } catch { /* not supported on this system */ }
  }
  const info = readCertInfo(cert);
  if (!fs.existsSync(der) || !pemToDer(fs.readFileSync(der)).equals(info.der)) fs.writeFileSync(der, info.der);
  const [trusted] = isTrusted(cert);
  return {
    cert,
    key,
    der,
    generated,
    backend: usedBackend,
    sha1: info.sha1,
    sha256: info.sha256,
    days_left: info.days_left,
    not_after: info.not_after,
    dns_names: info.dns_names,
    ip_addresses: info.ip_addresses,
    ca: info.ca,
    basic_constraints: info.basic_constraints,
    basic_constraints_critical: info.basic_constraints_critical,
    key_usage: info.key_usage,
    key_usage_critical: info.key_usage_critical,
    extended_key_usage: info.extended_key_usage,
    server_auth: info.server_auth,
    key_bits: info.key_bits,
    trusted,
  };
}

// --- command line --------------------------------------------------------------

function statusDict(certPath, keyPath) {
  const result = { platform: process.platform, cert: String(certPath), key: String(keyPath) };
  if (!fs.existsSync(certPath)) {
    result.present = false;
    return result;
  }
  result.present = true;
  const info = readCertInfo(certPath);
  delete info.der;
  Object.assign(result, info);
  const [trusted, detail] = isTrusted(certPath);
  result.trusted = trusted;
  result.trust_detail = detail;
  result.key_present = fs.existsSync(keyPath);
  return result;
}

function formatStatus(status) {
  const lines = ['Formularly local HTTPS certificate', `Platform: ${status.platform}`];
  if (!status.present) {
    lines.push(`Certificate: not created yet (${status.cert})`);
    for (const line of trustInstructions()) lines.push(`  ${line}`);
    return lines.join('\n');
  }
  lines.push(`Certificate: ${status.cert}`);
  lines.push(`Private key: ${status.key} (${status.key_present ? 'present' : 'missing'})`);
  lines.push(`SHA-256: ${status.sha256}`);
  lines.push(`SHA-1: ${status.sha1}`);
  lines.push(`Key: ${status.key_bits}-bit RSA | CA flag: ${status.ca ? 'yes' : 'no'}`);
  lines.push(`Names: DNS ${status.dns_names.join(', ') || '(none)'} | IP ${status.ip_addresses.join(', ') || '(none)'}`);
  lines.push(`Expires in ${status.days_left} days`);
  const trusted = status.trusted;
  const label = trusted === null || trusted === undefined ? 'unknown' : (trusted ? 'yes' : 'no');
  lines.push(`Trusted for this user: ${label} (${status.trust_detail || ''})`);
  if (trusted !== true) {
    const certFile = status.cert;
    lines.push('Next:');
    for (const line of trustInstructions(certFile, certFile.replace(/\.[^./\\]+$/, '.cer'))) lines.push(`  ${line}`);
  }
  return lines.join('\n');
}

function parseArgs(argv) {
  const options = { _: [] };
  const takesValue = new Set(['--dir', '--cert', '--key', '--days', '--bits', '--backend']);
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (takesValue.has(arg)) {
      if (i + 1 >= argv.length) throw new Error(`${arg} needs a value`);
      options[arg.slice(2)] = argv[i + 1];
      i += 1;
    } else if (arg === '--json') options.json = true;
    else if (arg === '--force') options.force = true;
    else if (arg === '--system') options.system = true;
    else if (arg === '--help' || arg === '-h') options.help = true;
    else if (arg.startsWith('--')) throw new Error(`unknown option: ${arg}`);
    else options._.push(arg);
  }
  return options;
}

export async function main(argv = process.argv.slice(2)) {
  let args;
  try {
    args = parseArgs(argv);
  } catch (exc) {
    console.error(`office_cert.mjs: ${exc.message}`);
    return 2;
  }
  if (args.help) {
    console.log('usage: office_cert.mjs [ensure|status|verify|trust|untrust|export] [--dir DIR] [--json] '
      + '[--cert FILE] [--key FILE] [--days N] [--bits N] [--backend auto|openssl|builtin] [--force] [--system]');
    return 0;
  }
  const command = args._[0] || 'status';
  const outDir = args.dir ? path.resolve(args.dir) : defaultCertDir();
  const certPath = args.cert ? path.resolve(args.cert) : path.join(outDir, CERT_FILE);
  const keyPath = args.key ? path.resolve(args.key) : path.join(outDir, KEY_FILE);
  if (command === 'ensure') {
    try {
      const result = ensureCert(args.cert ? path.dirname(certPath) : outDir, {
        days: args.days ? Number(args.days) : 397,
        bits: args.bits ? Number(args.bits) : 2048,
        backend: args.backend || 'auto',
        force: Boolean(args.force),
      });
      if (args.json) {
        console.log(JSON.stringify(result, null, 2));
      } else {
        console.log(result.generated ? `Created certificate (${result.backend} backend)` : 'Reused existing certificate');
        console.log(`  certificate: ${result.cert}`);
        console.log(`  private key: ${result.key}`);
        console.log(`  DER copy:    ${result.der}`);
        console.log(`  SHA-256:     ${result.sha256}`);
        console.log(`  expires in   ${result.days_left} days`);
        if (result.trusted !== true) {
          console.log('The certificate is not trusted for this user yet.');
          for (const line of trustInstructions(result.cert, result.der)) console.log(`  ${line}`);
        }
      }
      return 0;
    } catch (exc) {
      console.error(`office_cert.mjs: ${exc.message || exc}`);
      return 1;
    }
  }
  if (command === 'status') {
    const status = statusDict(certPath, keyPath);
    if (args.json) console.log(JSON.stringify(status, null, 2));
    else console.log(formatStatus(status));
    return 0;
  }
  if (command === 'verify') {
    const checks = await verifyCert(certPath, keyPath);
    const ok = checks.every((item) => item.ok);
    if (args.json) {
      console.log(JSON.stringify({ ok, checks }, null, 2));
    } else {
      for (const check of checks) {
        console.log(`[${check.ok ? 'PASS' : 'FAIL'}] ${check.name.padEnd(34)} ${check.detail}`);
      }
      console.log(`${checks.length} checks, ${checks.filter((item) => !item.ok).length} failed`);
    }
    return ok ? 0 : 1;
  }
  if (command === 'trust') {
    const [rc, detail] = trustCert(certPath, { system: Boolean(args.system) });
    if (args.json) console.log(JSON.stringify({ ok: rc === 0, detail }, null, 2));
    else {
      console.log(`${rc === 0 ? '[OK] ' : '[ERROR] '}${detail}`);
      if (rc !== 0) for (const line of trustInstructions(certPath)) console.log(`  ${line}`);
    }
    return rc;
  }
  if (command === 'untrust') {
    const [rc, detail] = untrustCert(certPath);
    if (args.json) console.log(JSON.stringify({ ok: rc === 0, detail }, null, 2));
    else console.log(`${rc === 0 ? '[OK] ' : '[ERROR] '}${detail}`);
    return rc;
  }
  if (command === 'export') {
    const derPath = certPath.replace(/\.[^./\\]+$/, '.cer');
    if (!fs.existsSync(certPath)) {
      console.error(`certificate file not found: ${certPath}`);
      return 1;
    }
    if (!fs.existsSync(derPath)) fs.writeFileSync(derPath, readCertInfo(certPath).der);
    if (args.json) console.log(JSON.stringify({ der: derPath, pem: certPath }));
    else console.log(derPath);
    return 0;
  }
  console.error(`office_cert.mjs: unknown command: ${command}`);
  return 2;
}

function invokedDirectly() {
  try {
    return process.argv[1] && import.meta.url === pathToFileURL(fs.realpathSync(process.argv[1])).href;
  } catch { return false; }
}

if (invokedDirectly()) {
  main().then((code) => { process.exitCode = code; }).catch((exc) => {
    console.error(`office_cert.mjs: ${exc.stack || exc}`);
    process.exitCode = 1;
  });
}

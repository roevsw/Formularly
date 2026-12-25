/**
 * Office add-in setup helpers: certificate generation and verification in
 * pure Node crypto, the readiness doctor (manifests, task panes, served URLs,
 * export endpoints, certificate and protocol checks), and command line
 * behaviour of scripts/office/office_cert.mjs and office_doctor.mjs.
 *
 * Run with `node --test tests/js/office-tooling.test.mjs`.
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import fs from 'node:fs';
import http from 'node:http';
import https from 'node:https';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import * as oc from '../../scripts/office/office_cert.mjs';
import * as od from '../../scripts/office/office_doctor.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, '..', '..');
const CERT_MJS = path.join(REPO, 'scripts', 'office', 'office_cert.mjs');
const DOCTOR_MJS = path.join(REPO, 'scripts', 'office', 'office_doctor.mjs');

function tempDir(prefix) {
  return fs.mkdtempSync(path.join(os.tmpdir(), prefix));
}

// Environment with every per-user Formularly location redirected inside one
// temporary folder, so a test can never read or write real user data.
function isolatedOfficeEnv(root, extra = {}) {
  return {
    ...process.env,
    FORMULARLY_HOME: path.join(root, 'state'),
    FORMULARLY_TLS_DIR: path.join(root, 'state', 'data', 'certificates'),
    FORMULARLY_RUNTIME_DIR: path.join(root, 'runtime'),
    FORMULARLY_CONFIG_DIR: path.join(root, 'config'),
    FORMULARLY_DATA_DIR: path.join(root, 'data'),
    FORMULARLY_CACHE_DIR: path.join(root, 'cache'),
    FORMULARLY_LOG_DIR: path.join(root, 'logs'),
    FORMULARLY_TEMP_DIR: path.join(root, 'tmp'),
    HOME: path.join(root, 'home'),
    USERPROFILE: path.join(root, 'home'),
    LOCALAPPDATA: path.join(root, 'local'),
    APPDATA: path.join(root, 'roaming'),
    XDG_DATA_HOME: path.join(root, 'xdg-data'),
    XDG_CONFIG_HOME: path.join(root, 'xdg-config'),
    XDG_CACHE_HOME: path.join(root, 'xdg-cache'),
    XDG_STATE_HOME: path.join(root, 'xdg-state'),
    ...extra,
  };
}

async function withIsolatedOfficeEnv(root, fn) {
  const keys = [
    'FORMULARLY_HOME', 'FORMULARLY_TLS_DIR', 'FORMULARLY_RUNTIME_DIR',
    'FORMULARLY_CONFIG_DIR', 'FORMULARLY_DATA_DIR', 'FORMULARLY_CACHE_DIR',
    'FORMULARLY_LOG_DIR', 'FORMULARLY_TEMP_DIR', 'HOME', 'USERPROFILE',
    'LOCALAPPDATA', 'APPDATA', 'XDG_DATA_HOME', 'XDG_CONFIG_HOME',
    'XDG_CACHE_HOME', 'XDG_STATE_HOME',
  ];
  const previous = Object.fromEntries(keys.map(key => [key, process.env[key]]));
  const isolated = isolatedOfficeEnv(root);
  for (const key of keys) process.env[key] = isolated[key];
  try {
    return await fn(isolated);
  } finally {
    for (const key of keys) {
      if (previous[key] === undefined) delete process.env[key];
      else process.env[key] = previous[key];
    }
  }
}

function run(args, options = {}) {
  return spawnSync(args[0], args.slice(1), {
    cwd: REPO,
    encoding: 'utf8',
    timeout: 180000,
    ...options,
  });
}

function crc32(buffer) {
  let table = crc32.table;
  if (!table) {
    table = crc32.table = new Uint32Array(256);
    for (let n = 0; n < 256; n += 1) {
      let c = n;
      for (let k = 0; k < 8; k += 1) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
      table[n] = c >>> 0;
    }
  }
  let crc = 0xffffffff;
  for (const byte of buffer) crc = table[(crc ^ byte) & 0xff] ^ (crc >>> 8);
  return (crc ^ 0xffffffff) >>> 0;
}

function makeZip(entries) {
  const locals = [];
  const centrals = [];
  let offset = 0;
  for (const [name, text] of entries) {
    const nameBuf = Buffer.from(name, 'utf8');
    const body = Buffer.from(text, 'utf8');
    const local = Buffer.alloc(30 + nameBuf.length);
    local.writeUInt32LE(0x04034b50, 0);
    local.writeUInt16LE(20, 4);
    local.writeUInt32LE(crc32(body), 14);
    local.writeUInt32LE(body.length, 18);
    local.writeUInt32LE(body.length, 22);
    local.writeUInt16LE(nameBuf.length, 26);
    nameBuf.copy(local, 30);
    locals.push(local, body);
    const central = Buffer.alloc(46 + nameBuf.length);
    central.writeUInt32LE(0x02014b50, 0);
    central.writeUInt16LE(20, 4);
    central.writeUInt16LE(20, 6);
    central.writeUInt32LE(crc32(body), 16);
    central.writeUInt32LE(body.length, 20);
    central.writeUInt32LE(body.length, 24);
    central.writeUInt16LE(nameBuf.length, 28);
    central.writeUInt32LE(offset, 42);
    nameBuf.copy(central, 46);
    centrals.push(central);
    offset += local.length + body.length;
  }
  const centralBuf = Buffer.concat(centrals);
  const eocd = Buffer.alloc(22);
  eocd.writeUInt32LE(0x06054b50, 0);
  eocd.writeUInt16LE(entries.length, 8);
  eocd.writeUInt16LE(entries.length, 10);
  eocd.writeUInt32LE(centralBuf.length, 12);
  eocd.writeUInt32LE(offset, 16);
  return Buffer.concat([...locals, centralBuf, eocd]);
}

function duplicateExtensionCert() {
  const { publicKey, privateKey } = crypto.generateKeyPairSync('rsa', {
    modulusLength: 2048,
    publicExponent: 65537,
  });
  const rsaPublic = publicKey.export({ format: 'der', type: 'pkcs1' });
  const spki = publicKey.export({ format: 'der', type: 'spki' });
  const name = oc.derName(oc.COMMON_NAME, oc.ORG_NAME);
  const ski = crypto.createHash('sha1').update(rsaPublic).digest();
  const basic = oc.derSeq(oc.derOid('2.5.29.19'), oc.derBool(true), oc.derOctet(oc.derSeq()));
  const extensions = [
    basic,
    basic,
    oc.derSeq(oc.derOid('2.5.29.15'), oc.derBool(true), oc.derOctet(oc.derBitString(Buffer.from([0xa0]), 5))),
    oc.derSeq(oc.derOid('2.5.29.37'), oc.derOctet(oc.derSeq(oc.derOid('1.3.6.1.5.5.7.3.1')))),
    oc.derSeq(oc.derOid('2.5.29.14'), oc.derOctet(oc.derOctet(ski))),
    oc.derSeq(oc.derOid('2.5.29.17'), oc.derOctet(oc.generalNames(['localhost'], ['127.0.0.1', '::1']))),
  ];
  const now = Date.now() / 1000;
  const serial = crypto.randomBytes(15);
  serial[0] |= 0x80;
  const tbs = oc.derSeq(
    oc.der(0xa0, oc.derInt(2)),
    oc.derIntBytes(serial),
    oc.derSeq(oc.derOid('1.2.840.113549.1.1.11'), oc.derNull()),
    name,
    oc.derSeq(oc.derTime(now - 300), oc.derTime(now + 397 * 86400)),
    name,
    spki,
    oc.der(0xa3, oc.derSeq(...extensions)),
  );
  const signature = crypto.sign('sha256', tbs, privateKey);
  const der = oc.derSeq(
    tbs,
    oc.derSeq(oc.derOid('1.2.840.113549.1.1.11'), oc.derNull()),
    oc.derBitString(signature),
  );
  return {
    certPem: oc.pemEncode('CERTIFICATE', der),
    keyPem: privateKey.export({ format: 'pem', type: 'pkcs8' }),
  };
}

const OWN_DOCX = '<w:document><w:body><w:object><o:OLEObject ProgID="Formularly.Equation"/></w:object></w:body></w:document>';
const OWN_PPTX = '<p:sld><p:cSld><p:spTree><p:graphicFrame><a:graphic><a:graphicData><p:oleObj name="Formularly.Equation"/></a:graphicData></a:graphic></p:graphicFrame></p:spTree></p:cSld></p:sld>';

const CONTENT_TYPES = {
  '.html': 'text/html; charset=utf-8',
  '.htm': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.xml': 'application/xml',
  '.png': 'image/png',
  '.json': 'application/json',
};

function startMockServer(certInfo = null) {
  const version = od.readVersion(REPO)[0];
  const handler = (req, res) => {
    const url = new URL(req.url, 'http://127.0.0.1');
    if (url.pathname === '/api/health') {
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ ok: true, name: 'Formularly', version, tools: 43, mcp: { name: 'formularly' } }));
      return;
    }
    if (url.pathname === '/api/tools') {
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ tools: [{ name: 'parse' }] }));
      return;
    }
    if (req.method === 'POST' && url.pathname === '/api/export/pptx') {
      res.writeHead(200, { 'Content-Type': 'application/vnd.openxmlformats-officedocument.presentationml.presentation' });
      res.end(makeZip([['ppt/slides/slide1.xml', OWN_PPTX]]));
      return;
    }
    if (req.method === 'POST' && url.pathname === '/api/export/docx') {
      res.writeHead(200, { 'Content-Type': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' });
      res.end(makeZip([['word/document.xml', OWN_DOCX]]));
      return;
    }
    let local = null;
    if (url.pathname === '/') local = path.join(REPO, 'app', 'index.html');
    else if (url.pathname.startsWith('/office/')) local = path.join(REPO, url.pathname.slice(1));
    else if (url.pathname.startsWith('/app/')) local = path.join(REPO, url.pathname.slice(1));
    if (!local || !fs.existsSync(local)) {
      res.writeHead(404, { 'Content-Type': 'text/plain' });
      res.end('not found');
      return;
    }
    const body = fs.readFileSync(local);
    const type = CONTENT_TYPES[path.extname(local).toLowerCase()] || 'application/octet-stream';
    res.writeHead(200, { 'Content-Type': type, 'Content-Length': body.length });
    res.end(body);
  };
  const server = certInfo
    ? https.createServer({ cert: fs.readFileSync(certInfo.cert), key: fs.readFileSync(certInfo.key) }, handler)
    : http.createServer(handler);
  return new Promise((resolve, reject) => {
    server.on('error', reject);
    server.listen(0, '127.0.0.1', () => {
      const { port } = server.address();
      resolve({ server, port, origin: `${certInfo ? 'https' : 'http'}://127.0.0.1:${port}` });
    });
  });
}

test('certificate: built-in generator creates a valid pair and verification passes', async () => {
  const dir = tempDir('office-js-cert-');
  try {
    const info = oc.ensureCert(dir, { backend: 'builtin' });
    assert.equal(info.generated, true);
    assert.equal(info.backend, 'builtin');
    for (const key of ['cert', 'key', 'der']) assert.ok(fs.existsSync(info[key]), key);
    assert.deepEqual(info.dns_names, ['localhost']);
    assert.deepEqual([...info.ip_addresses].sort(), ['127.0.0.1', '::1']);
    assert.equal(info.ca, false);
    assert.equal(info.basic_constraints, true);
    assert.equal(info.basic_constraints_critical, true);
    assert.deepEqual(info.key_usage, ['digitalSignature', 'keyEncipherment']);
    assert.equal(info.key_usage_critical, true);
    assert.deepEqual(info.extended_key_usage, ['serverAuth']);
    assert.equal(info.server_auth, true);
    assert.equal(oc.certificateProfile(info).ok, true);
    assert.ok(info.key_bits >= 2048);
    assert.ok(info.days_left > 300);
    if (process.platform !== 'win32') {
      const mode = fs.statSync(info.key).mode & 0o777;
      assert.equal(mode & 0o077, 0, mode.toString(8));
    }
    const checks = await oc.verifyCert(info.cert, info.key);
    assert.deepEqual(checks.filter((item) => !item.ok), []);
    const names = new Set(checks.map((item) => item.name));
    assert.ok(names.has('TLS handshake for localhost'));
    assert.ok(names.has('TLS handshake for 127.0.0.1'));
    assert.ok(names.has('TLS rejects another hostname'));
    assert.ok(names.has('no duplicate extensions'));
    const parsed = oc.readCertInfo(info.cert);
    assert.equal(parsed.sha1.length, 40);
    assert.equal(parsed.sha256.length, 64);
    assert.ok(parsed.not_after > parsed.not_before);
    assert.ok(parsed.days_left > 0);
    assert.ok(Buffer.from(parsed.der).equals(fs.readFileSync(info.der)));
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('certificate: ensure reuses a valid pair, force replaces, mismatched key is reported', async () => {
  const dir = tempDir('office-js-reuse-');
  try {
    const first = oc.ensureCert(path.join(dir, 'a'), { backend: 'builtin' });
    const second = oc.ensureCert(path.join(dir, 'a'), { backend: 'builtin' });
    assert.equal(first.generated, true);
    assert.equal(second.generated, false);
    assert.equal(first.sha256, second.sha256);
    const replaced = oc.ensureCert(path.join(dir, 'a'), { backend: 'builtin', force: true });
    assert.equal(replaced.generated, true);
    assert.notEqual(first.sha256, replaced.sha256);
    oc.ensureCert(path.join(dir, 'b'), { backend: 'builtin' });
    fs.copyFileSync(path.join(dir, 'b', oc.KEY_FILE), path.join(dir, 'a', oc.KEY_FILE));
    const checks = await oc.verifyCert(first.cert, path.join(dir, 'a', oc.KEY_FILE));
    assert.ok(checks.some((item) => !item.ok));
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('certificate: duplicate extensions are detected and replaced on ensure', async () => {
  const dir = tempDir('office-js-dup-');
  try {
    const bad = duplicateExtensionCert();
    const folder = path.join(dir, 'bad');
    fs.mkdirSync(folder, { recursive: true });
    fs.writeFileSync(path.join(folder, oc.CERT_FILE), bad.certPem);
    fs.writeFileSync(path.join(folder, oc.KEY_FILE), bad.keyPem);
    assert.deepEqual(oc.duplicateExtensions(bad.certPem), ['2.5.29.19']);
    const checks = await oc.verifyCert(path.join(folder, oc.CERT_FILE), path.join(folder, oc.KEY_FILE));
    assert.ok(checks.some((item) => item.name === 'no duplicate extensions' && !item.ok));
    const info = oc.ensureCert(folder, { backend: 'builtin' });
    assert.equal(info.generated, true);
    assert.deepEqual(oc.duplicateExtensions(fs.readFileSync(info.cert)), []);
    const after = await oc.verifyCert(info.cert, info.key);
    assert.deepEqual(after.filter((item) => !item.ok), []);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('certificate: openssl backend ignores the global openssl config', (t) => {
  if (!oc.which('openssl')) {
    t.skip('openssl is not installed');
    return;
  }
  const dir = tempDir('office-js-openssl-');
  const previous = process.env.OPENSSL_CONF;
  try {
    const config = path.join(dir, 'hostile.cnf');
    fs.writeFileSync(config, [
      '[ req ]',
      'default_bits = 2048',
      'distinguished_name = req_distinguished_name',
      'x509_extensions = v3_ca',
      '[ req_distinguished_name ]',
      'CN = Wrong Name',
      '[ v3_ca ]',
      'basicConstraints = critical,CA:TRUE',
      'subjectKeyIdentifier = hash',
      'authorityKeyIdentifier = keyid:always,issuer',
      'keyUsage = critical,keyCertSign',
      'extendedKeyUsage = clientAuth',
      'subjectAltName = DNS:evil.invalid',
      'nsCertType = server',
      '',
    ].join('\n'));
    process.env.OPENSSL_CONF = config;
    const info = oc.ensureCert(path.join(dir, 'out'), { backend: 'openssl' });
    assert.equal(info.backend, 'openssl');
    assert.deepEqual(info.dns_names, ['localhost']);
    assert.deepEqual([...info.ip_addresses].sort(), ['127.0.0.1', '::1']);
    assert.equal(info.ca, false);
    assert.equal(oc.certificateProfile(info).ok, true);
    assert.deepEqual(oc.extensionOids(fs.readFileSync(info.cert)),
      ['2.5.29.19', '2.5.29.15', '2.5.29.37', '2.5.29.17', '2.5.29.14', '2.5.29.35']);
    assert.deepEqual(oc.duplicateExtensions(fs.readFileSync(info.cert)), []);
    const text = run(['openssl', 'x509', '-in', info.cert, '-noout', '-text']);
    assert.equal(text.status, 0, text.stderr);
    assert.match(text.stdout, /X509v3 Basic Constraints: critical\s+CA:FALSE/);
    assert.match(text.stdout, /X509v3 Key Usage: critical\s+Digital Signature, Key Encipherment/);
    assert.doesNotMatch(text.stdout, /Certificate Sign/);
    assert.doesNotMatch(text.stdout, /CRL Sign/);
    assert.match(text.stdout, /X509v3 Extended Key Usage:\s+TLS Web Server Authentication/);
    const verified = run(['openssl', 'verify', '-CAfile', info.cert, info.cert]);
    assert.equal(verified.status, 0, verified.stderr);
  } finally {
    if (previous === undefined) delete process.env.OPENSSL_CONF;
    else process.env.OPENSSL_CONF = previous;
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('certificate: OpenSSL configuration has the entries OpenSSL 1.1.1 requires', () => {
  const config = oc.opensslConfig(oc.DEFAULT_HOSTNAMES, oc.DEFAULT_IPS);
  const lines = config.split('\n');
  for (const expected of [
    '[req]',
    'distinguished_name = formularly_dn',
    'prompt = no',
    'x509_extensions = formularly_ext',
    '[formularly_dn]',
    `CN = ${oc.COMMON_NAME}`,
    `O = ${oc.ORG_NAME}`,
    '[formularly_ext]',
    'basicConstraints = critical,CA:FALSE',
    'keyUsage = critical,digitalSignature,keyEncipherment',
    'extendedKeyUsage = serverAuth',
    'subjectAltName = DNS:localhost, IP:127.0.0.1, IP:::1',
    'subjectKeyIdentifier = hash',
    'authorityKeyIdentifier = keyid:always',
  ]) {
    assert.ok(lines.includes(expected), expected);
  }
  for (const forbidden of ['CA:TRUE', 'keyCertSign', 'cRLSign']) {
    assert.ok(!config.includes(forbidden), forbidden);
  }
});

test('certificate: both backends produce the documented leaf profile fields', (t) => {
  if (!oc.which('openssl')) {
    t.skip('openssl is not installed');
    return;
  }
  const dir = tempDir('office-js-profile-');
  try {
    for (const backend of ['builtin', 'openssl']) {
      const info = oc.ensureCert(path.join(dir, backend), { backend });
      assert.equal(info.ca, false, backend);
      assert.equal(info.basic_constraints, true, backend);
      assert.equal(info.basic_constraints_critical, true, backend);
      assert.deepEqual(info.key_usage, ['digitalSignature', 'keyEncipherment'], backend);
      assert.equal(info.key_usage_critical, true, backend);
      assert.deepEqual(info.extended_key_usage, ['serverAuth'], backend);
      assert.equal(info.server_auth, true, backend);
      assert.equal(oc.certificateProfile(info).ok, true, backend);
      const text = run(['openssl', 'x509', '-in', info.cert, '-noout', '-text']);
      assert.equal(text.status, 0, text.stderr);
      assert.match(text.stdout, /X509v3 Basic Constraints: critical\s+CA:FALSE/);
      assert.match(text.stdout, /X509v3 Key Usage: critical\s+Digital Signature, Key Encipherment/);
      assert.doesNotMatch(text.stdout, /Certificate Sign/);
      assert.doesNotMatch(text.stdout, /CRL Sign/);
      assert.match(text.stdout, /X509v3 Extended Key Usage:\s+TLS Web Server Authentication/);
      assert.match(text.stdout, /DNS:localhost/);
      assert.match(text.stdout, /IP Address:127\.0\.0\.1/);
      assert.match(text.stdout, /IP Address:0:0:0:0:0:0:0:1/);
      if (process.platform !== 'win32') {
        const mode = fs.statSync(info.key).mode & 0o777;
        assert.equal(mode & 0o077, 0, mode.toString(8));
      }
    }
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('certificate: ensure replaces a legacy CA:TRUE certificate', async (t) => {
  if (!oc.which('openssl')) {
    t.skip('openssl is not installed');
    return;
  }
  const dir = tempDir('office-js-legacy-');
  try {
    const folder = path.join(dir, 'legacy');
    fs.mkdirSync(folder, { recursive: true });
    const legacyConfig = path.join(folder, 'legacy.cnf');
    fs.writeFileSync(legacyConfig, [
      '[req]',
      'distinguished_name = legacy_dn',
      'prompt = no',
      '[legacy_dn]',
      `CN = ${oc.COMMON_NAME}`,
      `O = ${oc.ORG_NAME}`,
      '[legacy_ext]',
      'basicConstraints = critical,CA:TRUE',
      'keyUsage = critical,digitalSignature,keyEncipherment,keyCertSign,cRLSign',
      'extendedKeyUsage = serverAuth',
      'subjectAltName = DNS:localhost,IP:127.0.0.1,IP:::1',
      '',
    ].join('\n'));
    const certPath = path.join(folder, oc.CERT_FILE);
    const keyPath = path.join(folder, oc.KEY_FILE);
    const made = run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-sha256', '-nodes',
      '-days', '397', '-config', legacyConfig, '-extensions', 'legacy_ext',
      '-keyout', keyPath, '-out', certPath]);
    assert.equal(made.status, 0, made.stderr);
    const legacy = oc.readCertInfo(certPath);
    assert.equal(legacy.ca, true);
    assert.equal(oc.certificateProfile(legacy).ok, false);
    const checks = await oc.verifyCert(certPath, keyPath);
    assert.ok(checks.some((item) => item.name === 'certificate profile' && !item.ok));
    const replaced = oc.ensureCert(folder, { backend: 'builtin' });
    assert.equal(replaced.generated, true);
    assert.equal(replaced.ca, false);
    assert.equal(oc.certificateProfile(replaced).ok, true);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('certificate CLI: ensure, verify, status and export print JSON', () => {
  const dir = tempDir('office-js-cli-');
  try {
    const folder = path.join(dir, 'cert');
    const ensure = run([process.execPath, CERT_MJS, 'ensure', '--dir', folder, '--backend', 'builtin', '--json']);
    assert.equal(ensure.status, 0, ensure.stderr);
    const payload = JSON.parse(ensure.stdout);
    assert.equal(payload.generated, true);
    assert.ok(fs.existsSync(payload.cert));
    const verify = run([process.execPath, CERT_MJS, 'verify', '--dir', folder, '--json']);
    assert.equal(verify.status, 0, verify.stderr);
    assert.equal(JSON.parse(verify.stdout).ok, true);
    const status = run([process.execPath, CERT_MJS, 'status', '--dir', folder, '--json']);
    assert.equal(status.status, 0, status.stderr);
    const statusPayload = JSON.parse(status.stdout);
    assert.equal(statusPayload.present, true);
    assert.ok(Array.isArray(statusPayload.dns_names));
    const exported = run([process.execPath, CERT_MJS, 'export', '--dir', folder, '--json']);
    assert.equal(exported.status, 0, exported.stderr);
    const derPath = JSON.parse(exported.stdout).der;
    assert.ok(fs.existsSync(derPath));
    assert.equal(fs.readFileSync(derPath)[0], 0x30);
    const help = run([process.execPath, CERT_MJS, '--help']);
    assert.equal(help.status, 0);
    assert.ok(help.stdout.includes('ensure'));
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('doctor: XML reader, URL mapping and manifest validation', () => {
  const root = od.parseXml('<OfficeApp xmlns="urn:x" xsi:type="TaskPaneApp"><Id>abc</Id></OfficeApp>');
  assert.equal(root.local, 'officeapp');
  assert.equal(od.textOf(od.first(root, 'Id')), 'abc');
  assert.throws(() => od.parseXml('<a><b></a>'), /mismatched/);
  assert.equal(od.urlToRepoFile('https://localhost:8443/office/word-addin/taskpane.html', REPO),
    path.resolve(REPO, 'office', 'word-addin', 'taskpane.html'));
  assert.equal(od.urlToRepoFile('https://localhost:8443/', REPO), path.resolve(REPO, 'app', 'index.html'));
  assert.equal(od.urlToRepoFile('https://localhost:8443/office/../../etc/passwd', REPO), null);
  assert.equal(od.urlToRepoFile('https://localhost:8443/office/..%2f..%2fetc/passwd', REPO), null);
  assert.equal(od.rewriteUrl('https://localhost:8443/office/word-addin/taskpane.html?action=calculate', 'http://127.0.0.1:9999'),
    'http://127.0.0.1:9999/office/word-addin/taskpane.html?action=calculate');

  const work = tempDir('office-js-broken-');
  try {
    const broken = path.join(work, 'broken');
    fs.cpSync(path.join(REPO, 'office'), path.join(broken, 'office'), { recursive: true });
    const manifest = path.join(broken, 'office', 'word-addin', 'manifest.xml');
    let text = fs.readFileSync(manifest, 'utf8');
    text = text.replace('https://localhost:8443/office/word-addin/taskpane.html', 'https://localhost:8443/office/word-addin/missing-page.html');
    text = text.replace(/<Version>[^<]+<\/Version>/, '<Version>0.0.0.1</Version>');
    fs.writeFileSync(manifest, text);
    const page = path.join(broken, 'office', 'word-addin', 'taskpane.html');
    fs.writeFileSync(page, fs.readFileSync(page, 'utf8').replace('office.js', 'removed.js'));
    const report = new od.Report();
    const version = od.readVersion(REPO)[0];
    od.validateManifest(report, broken, od.WORD_MANIFEST, 'Document', 'https://localhost:8443', version);
    let failed = new Set(report.checks.filter((item) => item.status === 'FAIL').map((item) => item.id));
    assert.ok(failed.has('manifest.document.version.match'));
    assert.ok(failed.has('manifest.document.files'));
    od.checkTaskpane(report, broken, 'word', {
      urls: [['SourceLocation', 'https://localhost:8443/office/word-addin/taskpane.html', 'SourceLocation']],
    });
    failed = new Set(report.checks.filter((item) => item.status === 'FAIL').map((item) => item.id));
    assert.ok([...failed].some((id) => id.includes('officejs')));
  } finally {
    fs.rmSync(work, { recursive: true, force: true });
  }
});

test('doctor: export probe accepts own equations and OMML, zip reader extracts parts', () => {
  assert.equal(od.ownEquationKind(OWN_DOCX), 'own equation markup');
  assert.equal(od.ownEquationKind(OWN_PPTX), 'own equation markup');
  assert.equal(od.ownEquationKind('<w:document><m:oMath>x</m:oMath></w:document>'), 'OMML');
  assert.equal(od.ownEquationKind('<w:document><w:body>plain</w:body></w:document>'), '');
  const zip = makeZip([['word/document.xml', OWN_DOCX], ['ppt/slides/slide1.xml', OWN_PPTX]]);
  assert.equal(od.readZipEntry(zip, 'word/document.xml').toString('utf8'), OWN_DOCX);
  assert.equal(od.readZipEntry(zip, 'ppt/slides/slide1.xml').toString('utf8'), OWN_PPTX);
  assert.equal(od.readZipEntry(zip, 'missing.xml'), null);
  assert.equal(od.pngSize(fs.readFileSync(path.join(REPO, 'office', 'word-addin', 'assets', 'icon-32.png')))[0], 32);
});

test('doctor: HTTP readiness check passes against a mock server', async () => {
  const version = od.readVersion(REPO)[0];
  const mock = await startMockServer();
  try {
    const report = await od.runChecks(REPO, 'https://localhost:8443', version, {
      liveUrl: mock.origin,
      skipProtocol: true,
    });
    assert.deepEqual(report.checks.filter((item) => item.status === 'FAIL'), []);
    const statuses = Object.fromEntries(report.checks.map((item) => [item.id, item.status]));
    assert.equal(statuses['manifest.document.version.match'], 'PASS');
    assert.equal(statuses['server.health.ok'], 'PASS');
    assert.equal(statuses['server.health.version'], 'PASS');
    assert.equal(statuses['server.export.pptx'], 'PASS');
    assert.equal(statuses['server.export.docx'], 'PASS');
    assert.equal(statuses['server.app'], 'PASS');
    assert.equal(statuses['server.tools'], 'PASS');
    assert.equal(statuses['taskpane.word.ids'], 'PASS');
    assert.equal(statuses['taskpane.powerpoint.ids'], 'PASS');
  } finally {
    mock.server.close();
  }
});

test('doctor: HTTPS live check reports the certificate and passes', async () => {
  const dir = tempDir('office-js-https-');
  const info = oc.ensureCert(dir, { backend: 'builtin' });
  const version = od.readVersion(REPO)[0];
  const mock = await startMockServer(info);
  try {
    const report = await od.runChecks(REPO, 'https://localhost:8443', version, {
      liveUrl: mock.origin,
      certPath: info.cert,
      keyPath: info.key,
      skipProtocol: true,
    });
    assert.deepEqual(report.checks.filter((item) => item.status === 'FAIL'), []);
    const statuses = Object.fromEntries(report.checks.map((item) => [item.id, item.status]));
    assert.equal(statuses['cert.san.localhost'], 'PASS');
    assert.equal(statuses['cert.keypair'], 'PASS');
    assert.equal(statuses['cert.live'], 'PASS');
    assert.ok(['PASS', 'WARN', 'SKIP'].includes(statuses['cert.trusted']));
    assert.equal(statuses['server.health.ok'], 'PASS');
  } finally {
    mock.server.close();
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('doctor: version mismatch fails the check and JSON/text output are console safe', () => {
  const version = od.readVersion(REPO)[0];
  const work = tempDir('office-js-version-');
  try {
    return (async () => {
      await withIsolatedOfficeEnv(work, async () => {
        const report = await od.runChecks(REPO, 'https://localhost:8443', '9.9.9.9', {
          skipServer: true,
          skipProtocol: true,
        });
        assert.ok(report.counts().fail > 0);
        const failed = report.checks.filter((item) => item.status === 'FAIL');
        assert.ok(failed.some((item) => item.id.endsWith('version.match')));
      });

      const env = isolatedOfficeEnv(work);
      const json = run([process.execPath, DOCTOR_MJS, '--repo', REPO, '--skip-server', '--skip-protocol', '--json'], { env });
      assert.equal(json.status, 0, json.stderr);
      const payload = JSON.parse(json.stdout);
      assert.equal(payload.ok, true);
      assert.equal(payload.counts.fail, 0);
      assert.equal(payload.expect_version, version);
      assert.ok(payload.checks.length > 50);
      const text = run([process.execPath, DOCTOR_MJS, '--repo', REPO, '--skip-server', '--skip-protocol'], { env });
      assert.equal(text.status, 0, text.stderr);
      assert.ok([...text.stdout].every((ch) => ch.codePointAt(0) <= 0xff));
      assert.ok(text.stdout.includes('Summary:'));
      assert.ok(text.stdout.includes('Formularly Office add-in readiness check'));
      const help = run([process.execPath, DOCTOR_MJS, '--help'], { env });
      assert.equal(help.status, 0);
      for (const flag of ['--https', '--live', '--json', '--skip-server', '--skip-protocol']) {
        assert.ok(help.stdout.includes(flag), flag);
      }
    })();
  } finally {
    fs.rmSync(work, { recursive: true, force: true });
  }
});

test('doctor: Rust layout with PRODUCT_VERSION passes the file and version checks', async () => {
  const work = tempDir('office-js-rust-');
  try {
    const repo = path.join(work, 'repo');
    fs.mkdirSync(path.join(repo, 'native', 'crates', 'formularly-server'), { recursive: true });
    fs.mkdirSync(path.join(repo, 'native', 'crates', 'formularly-core', 'src'), { recursive: true });
    fs.mkdirSync(path.join(repo, 'app'), { recursive: true });
    fs.cpSync(path.join(REPO, 'office'), path.join(repo, 'office'), { recursive: true });
    fs.copyFileSync(path.join(REPO, 'app', 'index.html'), path.join(repo, 'app', 'index.html'));
    fs.writeFileSync(path.join(repo, 'native', 'crates', 'formularly-server', 'Cargo.toml'), '[package]\nname = "formularly-server"\n');
    fs.writeFileSync(path.join(repo, 'native', 'crates', 'formularly-core', 'src', 'lib.rs'),
      'pub const PRODUCT_VERSION: &str = "0.3.0.6";\n');
    for (const rel of [od.WORD_MANIFEST, od.POWERPOINT_MANIFEST]) {
      const file = path.join(repo, rel);
      fs.writeFileSync(file, fs.readFileSync(file, 'utf8').replace(/<Version>[^<]+<\/Version>/, '<Version>0.3.0.6</Version>'));
    }
    const [version, source] = od.readVersion(repo);
    assert.equal(version, '0.3.0.6');
    assert.equal(source, path.join('native', 'crates', 'formularly-core', 'src', 'lib.rs'));
    const report = await withIsolatedOfficeEnv(work, () => od.runChecks(repo, 'https://localhost:8443', version, {
      skipServer: true,
      skipProtocol: true,
    }));
    assert.deepEqual(report.checks.filter((item) => item.status === 'FAIL'), []);
    const statuses = Object.fromEntries(report.checks.map((item) => [item.id, item.status]));
    assert.equal(statuses['repo.server'], 'PASS');
    assert.equal(statuses['manifest.document.version.match'], 'PASS');
    assert.equal(statuses['manifest.presentation.version.match'], 'PASS');
  } finally {
    fs.rmSync(work, { recursive: true, force: true });
  }
});

test('doctor: --server-cmd starts a server over HTTP and HTTPS and stops it', () => {
  const work = tempDir('office-js-spawn-');
  try {
    const script = path.join(work, 'mock-server.mjs');
    fs.writeFileSync(script, `
import fs from 'node:fs';
import http from 'node:http';
import https from 'node:https';
import path from 'node:path';
const args = process.argv.slice(2);
const portIndex = args.indexOf('--port');
const port = Number(args[portIndex + 1]);
const repo = process.env.FORMULARLY_MOCK_REPO;
const version = JSON.parse(fs.readFileSync(path.join(repo, 'package.json'), 'utf8')).version;
const types = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.xml': 'application/xml', '.png': 'image/png' };
const handler = (req, res) => {
  const url = new URL(req.url, 'http://127.0.0.1');
  if (url.pathname === '/api/health') {
    res.writeHead(200, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify({ ok: true, name: 'Formularly', version, tools: 43, mcp: { name: 'formularly' } }));
    return;
  }
  if (url.pathname === '/api/tools') {
    res.writeHead(200, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify({ tools: [{ name: 'parse' }] }));
    return;
  }
  if (req.method === 'POST' && (url.pathname === '/api/export/pptx' || url.pathname === '/api/export/docx')) {
    res.writeHead(200, { 'Content-Type': 'application/zip' });
    res.end(Buffer.from('PK'));
    return;
  }
  let local = null;
  if (url.pathname === '/') local = path.join(repo, 'app', 'index.html');
  else if (url.pathname.startsWith('/office/')) local = path.join(repo, url.pathname.slice(1));
  if (!local || !fs.existsSync(local)) { res.writeHead(404); res.end('missing'); return; }
  const body = fs.readFileSync(local);
  res.writeHead(200, { 'Content-Type': types[path.extname(local)] || 'application/octet-stream' });
  res.end(body);
};
const cert = process.env.FORMULARLY_TLS_CERT;
const key = process.env.FORMULARLY_TLS_KEY;
const server = cert && key ? https.createServer({ cert: fs.readFileSync(cert), key: fs.readFileSync(key) }, handler) : http.createServer(handler);
server.listen(port, '127.0.0.1');
`);
    const env = isolatedOfficeEnv(work, { FORMULARLY_MOCK_REPO: REPO });
    const httpRun = run([process.execPath, DOCTOR_MJS, '--repo', REPO, '--skip-protocol', '--json',
      '--server-cmd', `"${process.execPath}" "${script}" --port {port}`], { env });
    const httpPayload = JSON.parse(httpRun.stdout);
    const httpStatuses = Object.fromEntries(httpPayload.checks.map((item) => [item.id, item.status]));
    assert.equal(httpStatuses['server.health.ok'], 'PASS', JSON.stringify(httpPayload.checks.filter((c) => c.status === 'FAIL')));
    assert.equal(httpStatuses['server.start'], undefined);
    assert.ok(httpRun.status === 1 || httpRun.status === 0);
    const httpsRun = run([process.execPath, DOCTOR_MJS, '--repo', REPO, '--https', '--skip-protocol', '--json',
      '--server-cmd', `"${process.execPath}" "${script}" --port {port}`], { env });
    const httpsPayload = JSON.parse(httpsRun.stdout);
    const httpsStatuses = Object.fromEntries(httpsPayload.checks.map((item) => [item.id, item.status]));
    assert.deepEqual(httpsPayload.checks.filter((item) => item.status === 'FAIL' && item.group !== 'server'), []);
    assert.equal(httpsStatuses['server.health.ok'], 'PASS');
    assert.equal(httpsStatuses['cert.san.localhost'], 'PASS');
    assert.equal(httpsStatuses['cert.keypair'], 'PASS');
    // The generated development certificate belongs to the isolated
    // Formularly home; no platform default location was touched.
    const certDir = path.join(work, 'state', 'data', 'certificates');
    assert.ok(fs.existsSync(path.join(certDir, oc.CERT_FILE)), 'certificate in isolated home');
    assert.equal(fs.existsSync(path.join(work, 'home', '.local', 'share', 'formularly')), false);
    assert.equal(fs.existsSync(path.join(work, 'local', 'Formularly')), false);
    assert.equal(fs.existsSync(path.join(work, 'xdg-data', 'formularly')), false);
  } finally {
    fs.rmSync(work, { recursive: true, force: true });
  }
});

test('doctor: linux protocol checks pass with fake xdg-mime', async (t) => {
  if (process.platform !== 'linux') {
    t.skip('Linux shell checks');
    return;
  }
  if (!oc.which('sh')) {
    t.skip('POSIX shell is not available');
    return;
  }
  const work = tempDir('office-js-xdg-');
  const previousPath = process.env.PATH;
  const previousData = process.env.XDG_DATA_HOME;
  try {
    const fakeBin = path.join(work, 'fake-bin');
    fs.mkdirSync(fakeBin, { recursive: true });
    const script = path.join(fakeBin, 'xdg-mime');
    fs.writeFileSync(script, [
      '#!/bin/sh',
      'if [ "$1" = "query" ] && [ "$2" = "default" ]; then',
      '  case "$3" in',
      '    x-scheme-handler/formularly) echo "formularly.desktop"; exit 0 ;;',
      '    application/x-formularly-eqe) echo "formularly-eqe.desktop"; exit 0 ;;',
      '  esac',
      '  exit 1',
      'fi',
      'if [ "$1" = "query" ] && [ "$2" = "filetype" ]; then echo "application/x-formularly-eqe"; exit 0; fi',
      'exit 1',
      '',
    ].join('\n'));
    fs.chmodSync(script, 0o755);
    const dataHome = path.join(work, 'xdg-data');
    const apps = path.join(dataHome, 'applications');
    fs.mkdirSync(apps, { recursive: true });
    fs.writeFileSync(path.join(apps, 'formularly.desktop'), '[Desktop Entry]\nType=Application\nName=Formularly\nExec=/opt/formularly %U\n');
    fs.writeFileSync(path.join(apps, 'formularly-eqe.desktop'), '[Desktop Entry]\nType=Application\nName=Formularly Equation\nExec=/opt/formularly %f\n');
    process.env.PATH = `${fakeBin}${path.delimiter}${previousPath}`;
    process.env.XDG_DATA_HOME = dataHome;
    const version = od.readVersion(REPO)[0];
    const report = await od.runChecks(REPO, 'https://localhost:8443', version, {
      skipServer: true,
      platform: 'linux',
    });
    assert.deepEqual(report.checks.filter((item) => item.status === 'FAIL'), []);
    const statuses = Object.fromEntries(report.checks.map((item) => [item.id, item.status]));
    assert.equal(statuses['protocol.linux.url'], 'PASS');
    assert.equal(statuses['protocol.linux.eqe'], 'PASS');
  } finally {
    process.env.PATH = previousPath;
    if (previousData === undefined) delete process.env.XDG_DATA_HOME;
    else process.env.XDG_DATA_HOME = previousData;
    fs.rmSync(work, { recursive: true, force: true });
  }
});

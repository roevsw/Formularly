import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { buildZip, crc32, parseZip } from '../../scripts/zipkit.mjs';
import {
  expectedMode,
  fileExclusionReason,
  directoryExclusionReason,
  isKnownTopLevel,
  REQUIRED_DOCS,
  REQUIRED_FILES,
} from '../../scripts/delivery_rules.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, '..', '..');
const BUILDER = path.join(REPO, 'scripts', 'build_delivery.mjs');
const VERIFIER = path.join(REPO, 'scripts', 'verify_delivery.mjs');
const SCRIPT_NAMES = ['zipkit.mjs', 'delivery_rules.mjs', 'build_delivery.mjs', 'verify_delivery.mjs'];
const VERSION = '0.3.0.6';

function sha256(buffer) {
  return crypto.createHash('sha256').update(buffer).digest('hex');
}

function temporaryDir(t, prefix = 'formularly-delivery-test-') {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), prefix));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  return dir;
}

function writeTree(root, files) {
  for (const [rel, content] of Object.entries(files)) {
    const target = path.join(root, ...rel.split('/'));
    fs.mkdirSync(path.dirname(target), { recursive: true });
    fs.writeFileSync(target, content);
  }
}

function changelogText() {
  const lines = [
    `# Formularly ${VERSION}`,
    '',
    'Windows, macOS, Linux, Word, PowerPoint and the web are covered below.',
    '',
  ];
  const sections = ['Installer', 'Command line', 'Editor', 'Word and PowerPoint', 'Chemistry', 'Tests'];
  for (const name of sections) {
    lines.push(`- **${name}.** Behaviour is covered by its checks and described in the documentation.`);
  }
  lines.push('');
  return lines.join('\n');
}

function buildSampleProject(t, extra = {}) {
  const root = temporaryDir(t);
  const files = {
    'README.md': '# Formularly\n\nEquation editor.\n',
    'LICENSE': 'MIT License\n',
    'package.json': `${JSON.stringify({ name: 'formularly', version: VERSION }, null, 2)}\n`,
    'app/index.html': '<!doctype html><title>Formularly</title>\n',
    'app/sw.js': "const CACHE = 'formularly-v0.3.0.6';\n",
    'scripts/tool.sh': '#!/bin/sh\necho ok\n',
    'scripts/run.mjs': '#!/usr/bin/env node\nconsole.log("ok");\n',
    'node_modules/pkg/index.js': 'module.exports = 1;\n',
    '__pycache__/mod.cpython-312.pyc': Buffer.from([0, 1, 2, 3]),
    '.git/config': '[core]\n',
    'dist/desktop/app.exe': 'MZ',
    'dist/formularly-word-addin.zip': Buffer.from('PK'),
    'packaging/frozen/artifacts/formularly': 'binary',
    'packaging/pip/dist/pkg.whl': 'wheel',
    'vendor/wheelhouse/a.whl': 'wheel',
    'build/out.txt': 'output',
    'unknown-top/secret.txt': 'not part of the project',
    'docs/notes.tmp': 'scratch',
    'app/.DS_Store': 'metadata',
    'native/target/debug/out.rs': 'fn main() {}\n',
    ...extra,
  };
  for (const rel of [...REQUIRED_FILES, ...REQUIRED_DOCS]) {
    if (!(rel in files)) files[rel] = `# ${rel}\n\nProject file.\n`;
  }
  for (const name of SCRIPT_NAMES) files[`scripts/${name}`] = fs.readFileSync(path.join(REPO, 'scripts', name));
  writeTree(root, files);
  fs.writeFileSync(path.join(root, `CHANGES-${VERSION}.md`), changelogText());
  fs.chmodSync(path.join(root, 'scripts', 'tool.sh'), 0o644);
  return root;
}

function runNode(script, args, cwd = os.tmpdir()) {
  return spawnSync(process.execPath, [script, ...args], { cwd, encoding: 'utf8', maxBuffer: 64 * 1024 * 1024 });
}

test('zipkit: writes sorted deterministic archives that read back intact', () => {
  assert.equal(crc32(Buffer.from('123456789')), 0xcbf43926);
  const entries = [
    { name: 'b/second.txt', data: 'second\n', mode: 0o644 },
    { name: 'a/first.txt', data: 'first\n', mode: 0o644 },
    { name: 'launch.sh', data: '#!/bin/sh\necho hi\n', mode: 0o755 },
    { name: 'blob.bin', data: Buffer.alloc(4096, 7), mode: 0o644 },
  ];
  const first = buildZip(entries);
  const second = buildZip([...entries].reverse());
  assert.equal(sha256(first), sha256(second));
  const parsed = parseZip(first);
  assert.deepEqual(parsed.entries.map((entry) => entry.name), ['a/first.txt', 'b/second.txt', 'blob.bin', 'launch.sh']);
  assert.equal(parsed.entries[0].data.toString('utf8'), 'first\n');
  assert.equal(parsed.entries[3].mode, 0o755);
  assert.equal(parsed.entries[0].mode, 0o644);
  // Fixed DOS date 1980-01-01 and time 00:00:00 in the local header.
  assert.equal(first.readUInt16LE(10), 0);
  assert.equal(first.readUInt16LE(12), 0x0021);
  const stored = buildZip(entries, { store: true });
  assert.ok(stored.length > first.length);
  assert.equal(sha256(stored), sha256(buildZip([...entries].reverse(), { store: true })));
});

test('zipkit: rejects corrupt data, unsafe names and duplicates', () => {
  const archive = buildZip([{ name: 'a.txt', data: 'hello world\n', mode: 0o644 }]);
  const damaged = Buffer.from(archive);
  const headerEnd = 30 + 'a.txt'.length;
  damaged[headerEnd] ^= 0xff;
  assert.throws(() => parseZip(damaged), /CRC mismatch|cannot inflate/);
  assert.throws(() => buildZip([{ name: '../escape.txt', data: 'x' }]), /unsafe entry name/);
  assert.throws(() => buildZip([{ name: '/absolute.txt', data: 'x' }]), /absolute entry name/);
  assert.throws(() => buildZip([{ name: 'a.txt', data: 'x' }, { name: 'a.txt', data: 'y' }]), /duplicate entry name/);
  assert.throws(() => parseZip(Buffer.from('not a zip archive at all, definitely not')), /end of central directory/);
});

test('delivery rules: keeps project files and excludes caches, build output and unknown folders', () => {
  assert.equal(fileExclusionReason('app/index.html'), null);
  assert.equal(fileExclusionReason('desktop/build/icon.ico'), null);
  assert.equal(fileExclusionReason('native/crates/formularly-core/src/lib.rs'), null);
  assert.ok(fileExclusionReason('node_modules/pkg/index.js'));
  assert.ok(fileExclusionReason('native/target/debug/out.rs'));
  assert.ok(fileExclusionReason('__pycache__/mod.pyc'));
  assert.ok(fileExclusionReason('.git/config'));
  assert.ok(fileExclusionReason('dist/desktop/app.exe'));
  assert.ok(fileExclusionReason('packaging/frozen/artifacts/formularly'));
  assert.ok(fileExclusionReason('packaging/pip/dist/pkg.whl'));
  assert.ok(fileExclusionReason('docs/notes.tmp'));
  assert.ok(fileExclusionReason('app/.DS_Store'));
  assert.equal(directoryExclusionReason('.github'), null);
  assert.equal(directoryExclusionReason('.github/workflows'), null);
  assert.ok(directoryExclusionReason('.hidden'));
  assert.ok(directoryExclusionReason('node_modules'));
  assert.ok(directoryExclusionReason('dist/desktop'));
  assert.equal(isKnownTopLevel('app'), true);
  assert.equal(isKnownTopLevel('build'), false);
  assert.equal(expectedMode('formularly.sh', Buffer.from('echo')), 0o755);
  assert.equal(expectedMode('Formularly.command', Buffer.from('echo')), 0o755);
  assert.equal(expectedMode('tool.mjs', Buffer.from('#!/usr/bin/env node\n')), 0o755);
  assert.equal(expectedMode('notes.txt', Buffer.from('plain')), 0o644);
});

test('delivery builder: packs Formularly/ and CHANGES-<version>.md deterministically', (t) => {
  const root = buildSampleProject(t);
  const work = temporaryDir(t);
  const outA = path.join(work, 'a.zip');
  const outB = path.join(work, 'b.zip');
  const summaryPath = path.join(work, 'summary.json');
  const first = runNode(BUILDER, ['--root', root, '--out', outA, '--json', summaryPath]);
  assert.equal(first.status, 0, first.stderr);
  const second = runNode(BUILDER, ['--root', root, '--out', outB]);
  assert.equal(second.status, 0, second.stderr);
  const bytesA = fs.readFileSync(outA);
  const bytesB = fs.readFileSync(outB);
  assert.equal(sha256(bytesA), sha256(bytesB));

  const summary = JSON.parse(fs.readFileSync(summaryPath, 'utf8'));
  assert.equal(summary.version, VERSION);
  assert.equal(summary.sha256, sha256(bytesA));
  assert.equal(summary.store, false);

  const { entries } = parseZip(bytesA);
  const names = entries.map((entry) => entry.name);
  assert.deepEqual(names, [...names].sort((a, b) => Buffer.compare(Buffer.from(a), Buffer.from(b))));
  assert.ok(names.includes(`CHANGES-${VERSION}.md`));
  assert.ok(names.includes('Formularly/README.md'));
  assert.ok(names.includes('Formularly/scripts/tool.sh'));
  assert.ok(names.includes('Formularly/dist/formularly-word-addin.zip'));
  for (const forbidden of [
    'Formularly/node_modules/pkg/index.js',
    'Formularly/__pycache__/mod.cpython-312.pyc',
    'Formularly/.git/config',
    'Formularly/dist/desktop/app.exe',
    'Formularly/packaging/frozen/artifacts/formularly',
    'Formularly/packaging/pip/dist/pkg.whl',
    'Formularly/vendor/wheelhouse/a.whl',
    'Formularly/build/out.txt',
    'Formularly/unknown-top/secret.txt',
    'Formularly/docs/notes.tmp',
    'Formularly/app/.DS_Store',
    'Formularly/native/target/debug/out.rs',
  ]) {
    assert.ok(!names.includes(forbidden), `unexpected entry ${forbidden}`);
  }
  const byName = new Map(entries.map((entry) => [entry.name, entry]));
  assert.equal(byName.get('Formularly/scripts/tool.sh').mode, 0o755);
  assert.equal(byName.get('Formularly/scripts/run.mjs').mode, 0o755);
  assert.equal(byName.get('Formularly/README.md').mode, 0o644);
  assert.equal(byName.get('Formularly/package.json').data.toString('utf8'), fs.readFileSync(path.join(root, 'package.json'), 'utf8'));
});

test('delivery builder: reports version mismatches unless allowed', (t) => {
  const root = buildSampleProject(t, {
    'Cargo.toml': '[workspace]\nmembers = ["native/crates/*"]\n\n[workspace.package]\nversion = "0.3.0"\n',
    'native/crates/formularly-core/src/lib.rs': 'pub const PRODUCT_VERSION: &str = "0.3.0.9";\n',
  });
  const work = temporaryDir(t);
  const out = path.join(work, 'out.zip');
  const strict = runNode(BUILDER, ['--root', root, '--out', out]);
  assert.equal(strict.status, 1);
  assert.match(strict.stderr, /version metadata disagrees/);
  assert.ok(!fs.existsSync(out));
  const allowed = runNode(BUILDER, ['--root', root, '--out', out, '--allow-version-mismatch']);
  assert.equal(allowed.status, 0, allowed.stderr);
  assert.match(allowed.stderr, /warning: version metadata disagrees/);
  assert.ok(fs.existsSync(out));
});

test('delivery verifier: accepts a well-formed archive and reports summary numbers', (t) => {
  const root = buildSampleProject(t);
  const work = temporaryDir(t);
  const archive = path.join(work, 'formularly-v0.3.0.6.zip');
  const report = path.join(work, 'report.json');
  const built = runNode(BUILDER, ['--root', root, '--out', archive]);
  assert.equal(built.status, 0, built.stderr);
  const verified = runNode(VERIFIER, ['--archive', archive, '--skip-extract', '--json', report]);
  assert.equal(verified.status, 0, verified.stdout + verified.stderr);
  const payload = JSON.parse(fs.readFileSync(report, 'utf8'));
  assert.equal(payload.summary.result, 'pass');
  assert.equal(payload.summary.failed, 0);
  assert.equal(payload.version, VERSION);
  const status = Object.fromEntries(payload.stages.map((stage) => [stage.name, stage.status]));
  assert.equal(status['archive.integrity'], 'PASS');
  assert.equal(status['layout.root'], 'PASS');
  assert.equal(status['layout.required'], 'PASS');
  assert.equal(status['hygiene.structure'], 'PASS');
  assert.equal(status['permissions'], 'PASS');
  assert.equal(status['changelog'], 'PASS');
  assert.equal(status['manifests.version'], 'PASS');
});

test('delivery verifier: fails on excluded entries, near-empty change notes and bad permissions', (t) => {
  const work = temporaryDir(t);
  const archive = path.join(work, 'bad.zip');
  const bad = buildZip([
    { name: 'Formularly/README.md', data: '# Formularly\n', mode: 0o644 },
    { name: 'Formularly/node_modules/pkg/index.js', data: 'x\n', mode: 0o644 },
    { name: 'Formularly/scripts/tool.sh', data: '#!/bin/sh\n', mode: 0o644 },
    { name: `CHANGES-${VERSION}.md`, data: `# Formularly ${VERSION}\n\n- **Only one line.**\n`, mode: 0o644 },
  ]);
  fs.writeFileSync(archive, bad);
  const report = path.join(work, 'report.json');
  const verified = runNode(VERIFIER, ['--archive', archive, '--skip-extract', '--json', report]);
  assert.equal(verified.status, 1);
  const payload = JSON.parse(fs.readFileSync(report, 'utf8'));
  const status = Object.fromEntries(payload.stages.map((stage) => [stage.name, stage.status]));
  assert.equal(status['hygiene.structure'], 'FAIL');
  assert.equal(status['permissions'], 'FAIL');
  assert.equal(status['changelog'], 'FAIL');
  const changelogStage = payload.stages.find((stage) => stage.name === 'changelog');
  assert.match(changelogStage.detail, /nearly empty/);
});

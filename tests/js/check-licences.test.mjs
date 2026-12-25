// Tests for scripts/check_licences.mjs: the third-party licence audit that
// keeps THIRD_PARTY_NOTICES.md and scripts/third_party_licences.json in sync
// with Cargo.lock, package.json files and the bundled fonts.
import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  audit,
  parseCrateManifest,
  renderCrateTable,
} from '../../scripts/check_licences.mjs';

const REPO_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');

function write(file, contents) {
  mkdirSync(path.dirname(file), { recursive: true });
  writeFileSync(file, contents);
}

const CRATES = [
  { name: 'base64', version: '0.22.1', license: 'MIT OR Apache-2.0', repository: 'https://github.com/marshallpierce/rust-base64' },
  { name: 'serde', version: '1.0.230', license: 'MIT OR Apache-2.0', repository: 'https://github.com/serde-rs/serde' },
];

function makeFixture({ crates = CRATES, lockCrates = CRATES, noticesRows = crates, npm = {}, packageJson = {}, extraNotices = '' } = {}) {
  const root = mkdtempSync(path.join(os.tmpdir(), 'formularly-licences-'));
  const lock = [
    'version = 4',
    '',
    '[[package]]',
    'name = "formularly-core"',
    'version = "0.3.0"',
    'dependencies = [',
    ' "serde",',
    ']',
    '',
    ...lockCrates.flatMap((crate) => [
      '[[package]]',
      `name = "${crate.name}"`,
      `version = "${crate.version}"`,
      'source = "registry+https://github.com/rust-lang/crates.io-index"',
      `checksum = "${'0'.repeat(64)}"`,
      '',
    ]),
  ].join('\n');
  write(path.join(root, 'Cargo.lock'), lock);
  const database = {
    schema: 'formularly-third-party-licences/1',
    notes: 'test fixture',
    crates: Object.fromEntries(crates.map((crate) => [`${crate.name}@${crate.version}`, { license: crate.license, repository: crate.repository }])),
    npm,
    hosted: [{ name: 'Office.js' }, { name: 'KaTeX' }],
  };
  write(path.join(root, 'scripts', 'third_party_licences.json'), `${JSON.stringify(database, null, 2)}\n`);
  const notices = [
    '# Third-party notices',
    '',
    '## Fonts',
    'STIX Two Math and Latin Modern Math are attributed here.',
    '',
    '## Rust crates',
    renderCrateTable(noticesRows),
    '',
    '## JavaScript packages and hosted components',
    'Office.js and KaTeX are loaded from the network and are not bundled.',
    extraNotices,
    '',
  ].join('\n');
  write(path.join(root, 'THIRD_PARTY_NOTICES.md'), notices);
  write(path.join(root, 'app', 'assets', 'fonts', 'STIXTwoMath-Regular.ttf'), 'font');
  write(path.join(root, 'app', 'assets', 'fonts', 'STIXTwoMath-OFL.txt'), 'ofl');
  write(path.join(root, 'app', 'assets', 'fonts', 'LatinModernMath-Regular.otf'), 'font');
  write(path.join(root, 'app', 'assets', 'fonts', 'LatinModernMath-LICENSE.txt'), 'gust');
  write(path.join(root, 'package.json'), JSON.stringify({ name: 'formularly', version: '0.3.0.6', private: true, license: 'MIT', ...packageJson }, null, 2));
  return root;
}

function withFixture(options, run) {
  const root = makeFixture(options);
  try {
    return run(root);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
}

test('parseCrateManifest reads licence and repository from the package table', () => {
  const fields = parseCrateManifest([
    '[package]',
    'name = "demo"',
    'version = "1.2.3"',
    'license = "MIT OR Apache-2.0"',
    'repository = "https://example.invalid/demo"',
    '',
    '[dependencies]',
    'license = "ignored"',
  ].join('\n'));
  assert.deepEqual(fields, { license: 'MIT OR Apache-2.0', repository: 'https://example.invalid/demo' });
});

test('audit passes on a tree whose notices match Cargo.lock', () => {
  withFixture({}, (root) => {
    const report = audit(root);
    assert.equal(report.ok, true, report.errors.join('\n'));
    assert.equal(report.summary.cargoPackages, 3);
    assert.equal(report.summary.workspacePackages, 1);
    assert.equal(report.summary.thirdPartyCrates, 2);
    assert.equal(report.summary.noticesRowsMatched, 2);
    assert.equal(report.summary.packageJsonFiles, 1);
    assert.equal(report.summary.shippedNpmPackages, 0);
    assert.equal(report.summary.fontsAttributed, 2);
    assert.deepEqual(report.summary.licences, { 'MIT OR Apache-2.0': 2 });
  });
});

test('audit reports a crate missing from the licence database', () => {
  withFixture({ crates: [CRATES[0]] }, (root) => {
    const report = audit(root, { registrySrc: path.join(root, 'no-registry-cache') });
    assert.equal(report.ok, false);
    assert.ok(report.errors.some((message) => message.includes('serde@1.0.230') && message.includes('lack licence metadata')));
  });
});

test('audit reports missing, mismatched and stale notice rows', () => {
  withFixture({ noticesRows: [CRATES[0]] }, (root) => {
    const report = audit(root);
    assert.equal(report.ok, false);
    assert.ok(report.errors.some((message) => message.includes('THIRD_PARTY_NOTICES.md is missing serde@1.0.230')));
  });
  withFixture({ noticesRows: [CRATES[0], { ...CRATES[1], license: 'MIT' }] }, (root) => {
    const report = audit(root);
    assert.equal(report.ok, false);
    assert.ok(report.errors.some((message) => message.includes('licence mismatch for serde@1.0.230')));
  });
  withFixture({
    noticesRows: [...CRATES, { name: 'old-crate', version: '1.0.0', license: 'MIT', repository: 'https://example.invalid/old' }],
  }, (root) => {
    const report = audit(root);
    assert.equal(report.ok, false);
    assert.ok(report.errors.some((message) => message.includes('old-crate@1.0.0') && message.includes('not in Cargo.lock')));
  });
});

test('audit rejects an unlisted runtime npm dependency and accepts a listed one', () => {
  withFixture({ packageJson: { dependencies: { katex: '^0.16.0' } } }, (root) => {
    const report = audit(root);
    assert.equal(report.ok, false);
    assert.ok(report.errors.some((message) => message.includes('runtime npm dependency katex')));
  });
  withFixture({
    packageJson: { dependencies: { katex: '^0.16.0' } },
    npm: { katex: { license: 'MIT', repository: 'https://github.com/KaTeX/KaTeX' } },
    extraNotices: '\nThe optional preview loads katex from the network.',
  }, (root) => {
    const report = audit(root);
    assert.equal(report.ok, true, report.errors.join('\n'));
    assert.equal(report.summary.shippedNpmPackages, 1);
  });
});

test('audit reports missing markers, fonts and hosted attributions', () => {
  withFixture({}, (root) => {
    const noticesPath = path.join(root, 'THIRD_PARTY_NOTICES.md');
    writeFileSync(noticesPath, readFileSync(noticesPath, 'utf8').replaceAll('<!-- BEGIN GENERATED RUST CRATES -->', ''));
    const report = audit(root);
    assert.equal(report.ok, false);
    assert.ok(report.errors.some((message) => message.includes('missing the generated crate table')));
  });
  withFixture({}, (root) => {
    rmSync(path.join(root, 'app', 'assets', 'fonts', 'STIXTwoMath-OFL.txt'));
    const report = audit(root);
    assert.equal(report.ok, false);
    assert.ok(report.errors.some((message) => message.includes('font licence file missing')));
  });
});

test('the repository tree passes the licence audit', () => {
  const report = audit(REPO_ROOT);
  assert.equal(report.ok, true, report.errors.join('\n'));
  assert.ok(report.summary.thirdPartyCrates > 0);
  assert.equal(report.summary.noticesRowsMatched, report.summary.thirdPartyCrates);
});

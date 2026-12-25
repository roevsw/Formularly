// Tests for scripts/check_docs.mjs: local links, repository paths, product
// version mentions and `formularly` command lines in the documentation.
import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, mkdirSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { runChecks, DEFAULT_DOCS } from '../../scripts/check_docs.mjs';

const VERSION = '0.3.0.6';

const INSTALL = [
  `# Installing Formularly ${VERSION}`,
  '',
  'Covers Windows, macOS, Apple Silicon, Intel, Linux, Word, PowerPoint, upgrading, uninstalling and offline use.',
  '',
  'See [testing](TESTING.md#suites) and [the same page](TESTING.md).',
  '',
  '```bash',
  'formularly --version',
  'formularly serve --https --port 8443 --port 8000 --mcp-port 8765',
  '```',
  '',
  'Files: `localhost-cert.pem`, `localhost-key.pem`; endpoint `/api/health`; environment `FORMULARLY_HOME`.',
  '',
].join('\n');

const DOC_FILES = {
  'README.md': `# Formularly ${VERSION}\n\nSee [the install guide](docs/INSTALL.md) and \`app/js/core/latex.js\`.\n`,
  'docs/INSTALL.md': INSTALL,
  'docs/TROUBLESHOOTING.md': `# Troubleshooting ${VERSION}\n\nPort 8443 and /api/health are checked.\n`,
  'docs/STORAGE.md': `# Storage ${VERSION}\n\nFORMULARLY_HOME, FORMULARLY_LIBRARY_DIR, FORMULARLY_TLS_CERT, FORMULARLY_TLS_KEY, localhost-cert.pem, localhost-key.pem.\n`,
  'docs/OFFLINE-INSTALL.md': `# Offline install ${VERSION}\n`,
  'docs/SIGNING.md': `# Signing ${VERSION}\n`,
  'docs/ICONS.md': `# Icons ${VERSION}\n`,
  'docs/TESTING.md': `# Testing ${VERSION}\n\n## Suites\n\nBody.\n`,
  'app/js/core/latex.js': '// stub\n',
  'native/crates/formularly-core/src/lib.rs': `pub const PRODUCT_VERSION: &str = "${VERSION}";\n`,
  'native/crates/formularly-cli/src/lib.rs': 'const HELP: &str = "--version --port --no-browser --https --mcp-port";\n',
  'native/crates/formularly-cli/Cargo.toml': 'name = "formularly-cli"\n',
};

function fixture(overrides = {}) {
  const root = mkdtempSync(path.join(tmpdir(), 'formularly-docs-'));
  const files = { ...DOC_FILES, ...overrides };
  for (const [rel, text] of Object.entries(files)) {
    const full = path.join(root, rel);
    mkdirSync(path.dirname(full), { recursive: true });
    writeFileSync(full, text, 'utf8');
  }
  return root;
}

test('a consistent document set passes every check', () => {
  const root = fixture();
  try {
    const result = runChecks(root, [], { all: true });
    assert.deepEqual(result.errors, []);
    assert.equal(result.ok, true);
    assert.equal(result.productVersion, VERSION);
    assert.ok(result.stats.docs >= DEFAULT_DOCS.length);
    assert.ok(result.stats.links >= 1);
    assert.ok(result.stats.paths >= 1);
    assert.ok(result.stats.commands >= 2);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('broken links, missing paths, stale versions and unknown commands are reported', () => {
  const root = fixture({
    'docs/INSTALL.md': [
      INSTALL.trimEnd(),
      '',
      'Version 0.3.0.0 of the guide.',
      'See [missing](MISSING.md).',
      'The file `app/js/core/missing.js` does not exist.',
      '```bash',
      'formularly frobnicate --port 8000',
      'formularly serve --unknown-flag',
      '```',
      '',
    ].join('\n'),
  });
  try {
    const result = runChecks(root, [], { all: true });
    assert.equal(result.ok, false);
    const joined = result.errors.join('\n');
    assert.match(joined, /link target does not exist: MISSING\.md/);
    assert.match(joined, /referenced path does not exist: app\/js\/core\/missing\.js/);
    assert.match(joined, /version 0\.3\.0\.0 does not match product version 0\.3\.0\.6/);
    assert.match(joined, /unknown formularly subcommand frobnicate/);
    assert.match(joined, /unknown option --unknown-flag for formularly serve/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('earlier releases are allowed in history context', () => {
  const root = fixture({
    'docs/INSTALL.md': [
      INSTALL.trimEnd(),
      '',
      'Upgraded from 0.3.0.0: the old Python environment is no longer used.',
      '',
    ].join('\n'),
  });
  try {
    const result = runChecks(root, [], { all: true });
    assert.equal(result.errors.some((e) => e.includes('version 0.3.0.0')), false);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('versions inside artifact names are checked and change-note names are history', () => {
  const stale = fixture({
    'docs/INSTALL.md': [
      INSTALL.trimEnd(),
      '',
      'Download `Formularly-0.3.0.0-win-x64.exe` and run it.',
      '',
    ].join('\n'),
  });
  try {
    const result = runChecks(stale, [], { all: true });
    assert.equal(result.ok, false);
    assert.ok(result.errors.some((e) => e.includes('version 0.3.0.0 does not match product version 0.3.0.6')));
  } finally {
    rmSync(stale, { recursive: true, force: true });
  }
  const history = fixture({
    'docs/INSTALL.md': [
      INSTALL.trimEnd(),
      '',
      'The earlier change notes are in `CHANGES-0.3.0.0.md` at the archive root.',
      '',
    ].join('\n'),
  });
  try {
    const result = runChecks(history, [], { all: true });
    assert.deepEqual(result.errors.filter((e) => e.includes('version')), []);
  } finally {
    rmSync(history, { recursive: true, force: true });
  }
});

test('unclosed code fences are reported and missing files are named', () => {
  const root = fixture({
    'README.md': `# Title\n\n\`\`\`bash\nformularly --version\n`,
  });
  try {
    const result = runChecks(root, [], { all: true });
    assert.equal(result.ok, false);
    assert.ok(result.errors.some((e) => e.includes('unclosed code fence')));
    const missingRoot = fixture();
    rmSync(path.join(missingRoot, 'docs', 'SIGNING.md'));
    try {
      const missing = runChecks(missingRoot, [], {});
      assert.ok(missing.errors.some((e) => e.includes('missing documentation file: docs/SIGNING.md')));
    } finally {
      rmSync(missingRoot, { recursive: true, force: true });
    }
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

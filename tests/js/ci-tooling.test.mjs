// Tests for the CI helpers in scripts/ci.
//
// The helpers run on Linux, macOS and Windows with the same Node.js that
// runs the JavaScript suites, so these tests use only node:test, node:assert
// and node:fs on temporary directories created under the OS temp folder.

import assert from 'node:assert/strict';
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

import { parseYaml } from '../../scripts/ci/yaml.mjs';
import { readZip, writeZip } from '../../scripts/ci/zip.mjs';
import { checkVersion, setVersion } from '../../scripts/ci/check_version.mjs';
import {
  validate,
  validateCommands,
  validateReleaseProcess,
  validateWorkflow,
} from '../../scripts/ci/check_workflows.mjs';
import { checkDist } from '../../scripts/ci/check_dist.mjs';
import { buildDist } from '../../scripts/build_dist.mjs';
import { checkExamples } from '../../scripts/ci/check_examples.mjs';
import { packageNative } from '../../scripts/ci/package_native.mjs';
import { inspectArchive, packageSource, collectFiles } from '../../scripts/ci/package_source.mjs';
import { scan, writeOutputs } from '../../scripts/ci/release_manifest.mjs';
import { discover } from '../../scripts/ci/run_js_tests.mjs';
import { calculatorRunner, chemistryRunner } from '../../scripts/ci/run_acceptance.mjs';
import { environmentReport } from '../../scripts/ci/check_environment.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, '..', '..');

function tempDir(prefix = 'formularly-ci-test-') {
  return mkdtempSync(path.join(os.tmpdir(), prefix));
}

function write(root, rel, content) {
  const file = path.join(root, ...rel.split('/'));
  mkdirSync(path.dirname(file), { recursive: true });
  writeFileSync(file, content, 'utf8');
  return file;
}

function semver(version) {
  return version.split('.').slice(0, 3).join('.');
}

function makeProductTree(root, version = '1.2.3.4') {
  const three = semver(version);
  const files = {
    'native/crates/formularly-core/src/lib.rs': `pub const PRODUCT_VERSION: &str = "${version}";\n`,
    'native/crates/formularly-cli/src/main.rs': 'fn main() {}\n',
    'native/crates/formularly-js/entry/engine_entry.js': `globalThis.FormularlyEngine = { version: '${version}' };\n`,
    'native/crates/formularly-core/Cargo.toml': '[package]\nname = "formularly-core"\nversion.workspace = true\n',
    'Cargo.toml': `[workspace]\nmembers = ["native/crates/*"]\n\n[workspace.package]\nversion = "${three}"\nedition = "2021"\n`,
    'Cargo.lock': `version = 4\n\n[[package]]\nname = "formularly-core"\nversion = "${three}"\n\n[[package]]\nname = "formularly-cli"\nversion = "${three}"\n`,
    'package.json': `${JSON.stringify({ name: 'formularly', version }, null, 2)}\n`,
    'pyproject.toml': `[project]\nname = "formularly"\nversion = "${version}"\n`,
    'equation_editor/__init__.py': `__version__ = '${version}'\n`,
    'app/sw.js': `const CACHE = 'formularly-v${version}';\n`,
    'app/index.html': `<footer><span>v${version} \u00b7 MIT License</span></footer>\n`,
    'app/js/core/calc-engine.js': `export const VERSION = '${version}';\n`,
    'app/js/core/kinetics.js': `export const KINETICS_VERSION = '${version}';\n`,
    'app/js/core/reaction.js': `export const REACTION_ENGINE_VERSION = '${version}';\n`,
    'app/js/core/reaction-predict.js': `export const VERSION = '${version}';\n`,
    'app/js/core/eqpicture.js': `export const FORMULARLY_VERSION = '${version}';\n`,
    'app/js/ui/calculator-keypad.js': `export const KEYPAD_VERSION = '${version}';\n`,
    'app/plugins/physics-pack.js': `export default { manifest: { id: 'physics-pack', version: '${version}' } };\n`,
    'office/word-addin/manifest.xml': `<OfficeApp><Version>${version}</Version></OfficeApp>\n`,
    'office/powerpoint-addin/manifest.xml': `<OfficeApp><Version>${version}</Version></OfficeApp>\n`,
    'integrations/libreoffice/description.xml': `<description><version value="${version}"/></description>\n`,
    'README.md': '# Formularly\n',
    'LICENSE': 'MIT\n',
    'examples/quadratic-formula.eqe': `${JSON.stringify({ format: 'equation-editor', version: 1, latex: 'x^2 = 1' })}\n`,
    'examples/quadratic-formula.tex': 'x^2 = 1\n',
    'scripts/ci/check_version.mjs': "console.log('OK: 1 version locations match 1.2.3.4');\n",
    'scripts/ci/check_workflows.mjs': "console.log('OK: 2 workflow(s) validated');\n",
  };
  for (const [rel, content] of Object.entries(files)) write(root, rel, content);
}

function makeDocx(entries) {
  return writeZip(entries.map(([name, data]) => ({ name, data: Buffer.from(data, 'utf8') })));
}

test('version check accepts a consistent tree', () => {
  const root = tempDir();
  try {
    makeProductTree(root);
    const result = checkVersion(root);
    assert.equal(result.canonical, '1.2.3.4');
    assert.deepEqual(result.problems, []);
    assert.ok(result.locations.length >= 15);
    assert.ok(result.locations.some((item) => item.location.includes('Cargo workspace version')));
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('version check reports a mismatching site and a wrong Cargo version', () => {
  const root = tempDir();
  try {
    makeProductTree(root);
    write(root, 'package.json', `${JSON.stringify({ name: 'formularly', version: '9.9.9.9' })}\n`);
    write(root, 'Cargo.toml', `[workspace.package]\nversion = "0.1.0"\n`);
    write(root, 'native/crates/formularly-picture/src/png.rs', 'const SOFTWARE: &str = "Formularly 0.3.0.0";\n');
    const result = checkVersion(root);
    const text = result.problems.join('\n');
    assert.match(text, /package\.json/);
    assert.match(text, /Cargo workspace version/);
    assert.match(text, /0\.1\.0/);
    assert.match(text, /formularly-picture\/src\/png\.rs:1 \(version literal\): 0\.3\.0\.0 \(expected 1\.2\.3\.4\)/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('version check handles --expect and --tag', () => {
  const root = tempDir();
  try {
    makeProductTree(root);
    assert.deepEqual(checkVersion(root, { expect: 'v1.2.3.4' }).problems, []);
    assert.ok(checkVersion(root, { expect: '9.9.9.9' }).problems.length > 0);
    assert.deepEqual(checkVersion(root, { tag: 'v1.2.3.4' }).problems, []);
    assert.deepEqual(checkVersion(root, { tag: 'main' }).problems, []);
    assert.ok(checkVersion(root, { tag: 'v9.9.9.9' }).problems.length > 0);
    assert.ok(checkVersion(root, { tag: 'v1.2.3' }).problems.length > 0);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('version check and sweep handle CRLF line endings', () => {
  const root = tempDir();
  try {
    makeProductTree(root);
    for (const rel of ['package.json', 'Cargo.toml', 'Cargo.lock', 'app/sw.js']) {
      const file = path.join(root, ...rel.split('/'));
      writeFileSync(file, readFileSync(file, 'utf8').replace(/\n/g, '\r\n'), 'utf8');
    }
    assert.deepEqual(checkVersion(root).problems, []);
    setVersion(root, '1.2.4.0');
    assert.deepEqual(checkVersion(root, { expect: '1.2.4.0' }).problems, []);
    const lock = readFileSync(path.join(root, 'Cargo.lock'), 'utf8');
    assert.match(lock, /\r\n/);
    assert.match(lock, /version = "1\.2\.4"/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('version sweep rewrites every site and keeps the Cargo semver form', () => {
  const root = tempDir();
  try {
    makeProductTree(root, '1.2.3.4');
    write(root, 'native/crates/formularly-picture/src/png.rs', 'const SOFTWARE: &str = "Formularly 1.2.3.4";\n');
    const changed = setVersion(root, '2.0.0.5');
    assert.ok(changed.includes('native/crates/formularly-picture/src/png.rs'));
    assert.match(readFileSync(path.join(root, 'native/crates/formularly-picture/src/png.rs'), 'utf8'), /Formularly 2\.0\.0\.5/);
    assert.ok(changed.includes('package.json'));
    assert.ok(changed.includes('Cargo.toml'));
    assert.ok(changed.includes('Cargo.lock'));
    const result = checkVersion(root, { expect: '2.0.0.5' });
    assert.equal(result.canonical, '2.0.0.5');
    assert.deepEqual(result.problems, []);
    assert.equal(JSON.parse(readFileSync(path.join(root, 'package.json'), 'utf8')).version, '2.0.0.5');
    assert.match(readFileSync(path.join(root, 'Cargo.toml'), 'utf8'), /version = "2\.0\.0"/);
    assert.match(readFileSync(path.join(root, 'Cargo.lock'), 'utf8'), /version = "2\.0\.0"/);
    assert.throws(() => setVersion(root, '1.2.3'), /four dot-separated/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('YAML reader handles workflows, flow lists and block scalars', () => {
  const data = parseYaml(
    [
      'name: Demo',
      'on:',
      '  push:',
      '    tags: [\'v*\']',
      '  workflow_dispatch:',
      'jobs:',
      '  build:',
      '    runs-on: ubuntu-latest',
      '    steps:',
      '      - uses: actions/checkout@v7',
      '      - name: Run two commands',
      '        run: |',
      '          node scripts/ci/check_version.mjs',
      '          node scripts/ci/check_workflows.mjs',
      '      - name: Quoted value',
      '        with:',
      '          node-version: \'22\'',
      '        run: echo done',
    ].join('\n')
  );
  assert.equal(data.name, 'Demo');
  assert.deepEqual(data.on.push.tags, ['v*']);
  assert.ok('workflow_dispatch' in data.on);
  assert.equal(data.jobs.build.steps.length, 3);
  assert.equal(data.jobs.build.steps[0].uses, 'actions/checkout@v7');
  assert.equal(
    data.jobs.build.steps[1].run,
    'node scripts/ci/check_version.mjs\nnode scripts/ci/check_workflows.mjs\n'
  );
  assert.equal(data.jobs.build.steps[2].with['node-version'], '22');
});

test('workflow command rules reject Python and unsafe PowerShell constructs', () => {
  const root = tempDir();
  try {
    write(root, 'scripts/ci/check_version.mjs', 'console.log("ok");\n');
    const workflow = (command, runsOn = 'windows-latest') => ({
      name: 'Demo',
      on: { push: null },
      permissions: { contents: 'read' },
      jobs: { build: { 'runs-on': runsOn, steps: [{ name: 'Run', run: command }] } },
    });
    let problems = [];
    validateCommands(root, 'demo.yml', workflow('node scripts/ci/check_version.mjs && echo done'), problems);
    assert.ok(problems.some((item) => item.includes('PowerShell')), problems.join('\n'));
    problems = [];
    validateCommands(root, 'demo.yml', workflow('python scripts/ci/check_version.py'), problems);
    assert.ok(problems.some((item) => item.includes('python')), problems.join('\n'));
    problems = [];
    validateCommands(root, 'demo.yml', workflow('node scripts/ci/check_version.mjs'), problems);
    assert.deepEqual(problems, []);
    problems = [];
    validateCommands(root, 'demo.yml', workflow('node scripts/ci/does_not_exist.mjs'), problems);
    assert.ok(problems.some((item) => item.includes('does not exist')), problems.join('\n'));
    problems = [];
    validateCommands(root, 'demo.yml', workflow('node scripts/ci/check_version.mjs > log.txt'), problems);
    assert.ok(problems.some((item) => item.includes('PowerShell')), problems.join('\n'));
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('workflow structure rules catch bad actions, inputs and env overrides', () => {
  const root = tempDir();
  try {
    write(root, 'scripts/ci/check_version.mjs', 'console.log("ok");\n');
    const data = {
      name: 'Demo',
      on: { push: null },
      permissions: { contents: 'read' },
      env: { PYTHONIOENCODING: 'utf-8' },
      jobs: {
        build: {
          'runs-on': 'ubuntu-latest',
          steps: [
            { uses: 'actions/checkout@v4' },
            { uses: 'someone/unknown@v1' },
            { uses: 'actions/checkout@v7', run: 'node scripts/ci/check_version.mjs' },
          ],
        },
      },
    };
    const problems = [];
    validateWorkflow('demo.yml', data, problems);
    const text = problems.join('\n');
    assert.match(text, /PYTHONIOENCODING/);
    assert.match(text, /checkout is pinned to v4/);
    assert.match(text, /unexpected action/);
    assert.match(text, /exactly one of/);
    const inputProblems = [];
    validateWorkflow(
      'demo.yml',
      {
        name: 'Demo',
        on: { push: null },
        permissions: { contents: 'read' },
        jobs: {
          build: {
            'runs-on': 'ubuntu-latest',
            steps: [{ uses: 'actions/setup-node@v7', with: { 'python-version': '3.12' } }],
          },
        },
      },
      inputProblems
    );
    assert.match(inputProblems.join('\n'), /unknown input 'python-version'/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('release process rules require every runner and helper', () => {
  const ci = {
    on: { push: null, pull_request: null, workflow_dispatch: null },
    permissions: { contents: 'read' },
    jobs: { tests: { 'runs-on': 'ubuntu-latest', steps: [{ run: 'node scripts/ci/check_environment.mjs' }] } },
  };
  const release = {
    on: { push: { tags: ['v*'] }, workflow_dispatch: null },
    permissions: { contents: 'write' },
    jobs: {
      verify: { 'runs-on': 'ubuntu-latest', steps: [{ run: 'node scripts/ci/check_version.mjs --tag "$GITHUB_REF_NAME"' }] },
      source: { 'runs-on': 'ubuntu-latest', steps: [{ run: 'node scripts/ci/package_source.mjs' }] },
      build: { 'runs-on': 'ubuntu-latest', steps: [{ run: 'node scripts/ci/package_native.mjs' }] },
    },
  };
  const problems = [];
  validateReleaseProcess({ 'ci.yml': ci, 'release.yml': release }, problems);
  const text = problems.join('\n');
  assert.match(text, /no job runs on windows-latest/);
  assert.match(text, /no job runs on macos-15/);
  assert.match(text, /no job runs on macos-15-intel/);
  assert.match(text, /does not run smoke_server\.mjs/);
  assert.match(text, /does not use release_manifest\.mjs/);
  assert.match(text, /missing job 'publish'/);
});

test('repository workflow files validate', () => {
  const { workflows, problems } = validate(ROOT);
  assert.ok(Object.keys(workflows).length >= 2);
  assert.deepEqual(problems, []);
});

test('ZIP writer and reader are deterministic and reject unsafe names', () => {
  const entries = [
    { name: 'a/one.txt', data: Buffer.from('one '.repeat(200)), executable: true },
    { name: 'b.bin', data: Buffer.from([1, 2, 3, 4]) },
  ];
  const first = writeZip(entries);
  const second = writeZip(entries);
  assert.ok(first.equals(second));
  const parsed = readZip(first);
  assert.deepEqual(parsed.map((entry) => entry.name), ['a/one.txt', 'b.bin']);
  assert.equal(parsed[0].data.toString(), 'one '.repeat(200));
  assert.equal(parsed[0].mode & 0o111, 0o111);
  assert.throws(() => writeZip([{ name: '../escape.txt', data: 'x' }]), /unsafe/);
  assert.throws(() => readZip(Buffer.from('not a zip file')), /ZIP/);
});

test('release manifest writes checksums and classifies desktop packages', () => {
  const root = tempDir();
  try {
    const folder = path.join(root, 'release');
    mkdirSync(folder, { recursive: true });
    write(folder, 'Formularly-1.2.3.4-win-x64.zip', 'exe');
    write(folder, 'Formularly-1.2.3.4-mac-arm64.zip', 'mac');
    write(folder, 'Formularly-1.2.3.4-source.zip', 'source');
    write(folder, 'formularly-1.2.3.4-py3-none-any.whl', 'wheel');
    const result = scan(folder);
    const flags = Object.fromEntries(result.entries.map((entry) => [entry.name, entry.desktop]));
    assert.equal(flags['Formularly-1.2.3.4-win-x64.zip'], true);
    assert.equal(flags['Formularly-1.2.3.4-mac-arm64.zip'], true);
    assert.equal(flags['Formularly-1.2.3.4-source.zip'], false);
    assert.equal(flags['formularly-1.2.3.4-py3-none-any.whl'], false);
    assert.deepEqual(result.violations, []);
    const [sumsPath, manifestPath] = writeOutputs(folder, folder, result.entries, 50, '1.2.3.4');
    const sums = readFileSync(sumsPath, 'utf8').trim().split('\n');
    assert.equal(sums.length, 4);
    const manifest = JSON.parse(readFileSync(manifestPath, 'utf8'));
    assert.equal(manifest.count, 4);
    assert.equal(manifest.version, '1.2.3.4');
    const limited = scan(folder, { maxMb: 0.000001 });
    assert.ok(limited.violations.some((item) => item.includes('exceeds')));
    const empty = tempDir();
    try {
      assert.equal(scan(empty).entries.length, 0);
    } finally {
      rmSync(empty, { recursive: true, force: true });
    }
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('source archive skips caches, build outputs and local folders', () => {
  const root = tempDir();
  try {
    for (const rel of [
      'app/index.html',
      'scripts/ci/tool.mjs',
      'build/out.zip',
      'release/out.zip',
      'dist/addin.zip',
      'dist/desktop/Formularly.AppImage',
      'node_modules/pkg/index.js',
      'equation_editor/__pycache__/mod.pyc',
      '.cache/tmp.txt',
      '.work/shot.png',
      '.git/config',
      '.local-tool/state.json',
      '.github/workflows/ci.yml',
      '.desktop-stage-abc/package.json',
    ]) {
      write(root, rel, 'x');
    }
    assert.deepEqual(collectFiles(root), ['.github/workflows/ci.yml', 'app/index.html', 'scripts/ci/tool.mjs']);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('source archive is complete, clean and reproducible', () => {
  const root = tempDir();
  try {
    makeProductTree(root);
    write(root, 'app/index.html', '<html>Formularly</html>\n');
    write(root, '.gitattributes', 'tests/** linguist-vendored\n');
    write(root, '.gitignore', 'build/\n');
    write(root, '.git/config', 'x');
    write(root, 'node_modules/pkg/index.js', 'x');
    write(root, 'build/out.zip', 'x');
    const out = path.join(root, 'out');
    const first = packageSource(root, out, { verify: true });
    assert.deepEqual(first.problems, []);
    assert.equal(path.basename(first.target), 'Formularly-1.2.3.4-source.zip');
    const buffer = readFileSync(first.target);
    const names = readZip(buffer).map((entry) => entry.name);
    assert.ok(names.every((name) => name.startsWith('Formularly-1.2.3.4/')));
    assert.ok(names.includes('Formularly-1.2.3.4/README.md'));
    assert.ok(names.includes('Formularly-1.2.3.4/office/word-addin/manifest.xml'));
    assert.ok(names.includes('Formularly-1.2.3.4/.gitattributes'));
    assert.ok(names.includes('Formularly-1.2.3.4/.gitignore'));
    for (const bad of ['__pycache__', '.cache/', '.work/', '.git/', 'node_modules/', 'build/', 'dist/']) {
      assert.ok(!names.some((name) => name.includes(bad)), bad);
    }
    const second = packageSource(root, out, { verify: false });
    assert.ok(readFileSync(second.target).equals(buffer));
    const broken = inspectArchive(buffer, 'Formularly-9.9.9.9');
    assert.ok(broken.problems.some((item) => item.includes('outside')));
    const hidden = inspectArchive(writeZip([{ name: 'Formularly-1.2.3.4/.cache/tmp.txt', data: Buffer.from('x') }]), 'Formularly-1.2.3.4');
    assert.ok(hidden.problems.includes('excluded directory shipped: Formularly-1.2.3.4/.cache/tmp.txt'));
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

function buildAddinArchives(root, version = '1.2.3.4') {
  const manifest = `<OfficeApp xmlns="http://schemas.microsoft.com/office/appforoffice/1.1"><Version>${version}</Version><IconUrl DefaultValue="https://localhost:8443/office/word-addin/assets/icon-32.png"/></OfficeApp>\n`;
  write(root, 'office/word-addin/manifest.xml', manifest);
  write(root, 'office/powerpoint-addin/manifest.xml', manifest.replace('word-addin', 'powerpoint-addin'));
  const assets = {
    'taskpane.html': '<html><script src="taskpane.js"></script></html>',
    'taskpane.js': '// taskpane',
    'commands.html': '<html></html>',
    'commands.js': '// commands',
    'assets/icon-32.png': 'png',
  };
  const shared = { 'shared/word-addin.js': '// word', 'shared/pptx-addin.js': '// pptx', 'shared/taskpane.css': 'body{}' };
  const pack = (entries) => writeZip(entries.map(([name, data]) => ({ name, data: Buffer.from(data, 'utf8') })));
  const dist = path.join(root, 'dist');
  mkdirSync(dist, { recursive: true });
  writeFileSync(
    path.join(dist, 'formularly-word-addin.zip'),
    pack([['manifest.xml', manifest], ...Object.entries(assets), ...Object.entries(shared)])
  );
  writeFileSync(
    path.join(dist, 'formularly-powerpoint-addin.zip'),
    pack([['manifest.xml', manifest.replace('word-addin', 'powerpoint-addin')], ...Object.entries(assets), ...Object.entries(shared)])
  );
  writeFileSync(
    path.join(dist, 'formularly-office-addins.zip'),
    pack([
      ['office/word-addin/manifest.xml', manifest],
      ['office/word-addin/taskpane.html', assets['taskpane.html']],
      ['office/powerpoint-addin/manifest.xml', manifest.replace('word-addin', 'powerpoint-addin')],
      ['office/powerpoint-addin/taskpane.html', assets['taskpane.html']],
      ['office/word-addin/assets/icon-32.png', assets['assets/icon-32.png']],
      ['office/powerpoint-addin/assets/icon-32.png', assets['assets/icon-32.png']],
      ['office/shared/word-addin.js', shared['shared/word-addin.js']],
      ['office/shared/pptx-addin.js', shared['shared/pptx-addin.js']],
    ])
  );
  writeFileSync(
    path.join(dist, 'formularly-libreoffice.oxt'),
    pack([
      ['description.xml', `<description xmlns="http://openoffice.org/extensions/description/2006"><version value="${version}"/></description>`],
      ['META-INF/manifest.xml', '<manifest/>'],
    ])
  );
}

test('dist check validates add-in archives and reports problems', () => {
  const root = tempDir();
  try {
    makeProductTree(root);
    buildAddinArchives(root);
    const ok = checkDist(root, { quiet: true });
    assert.equal(ok.checked, 4);
    assert.deepEqual(ok.problems, []);
    write(root, 'dist/formularly-word-addin.zip', 'not a zip');
    const bad = checkDist(root, { quiet: true });
    assert.ok(bad.problems.some((item) => item.includes('not a zip archive')));
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('add-in packages are built from office sources and pass the dist check', () => {
  const root = tempDir();
  try {
    makeProductTree(root);
    for (const host of ['word', 'powerpoint']) {
      const manifest = `<OfficeApp><Version>1.2.3.4</Version><IconUrl DefaultValue="https://localhost:8443/office/${host}-addin/assets/icon-32.png"/><AppDomains><AppDomain>https://localhost:8443/office/${host}-addin/taskpane.html</AppDomain></AppDomains></OfficeApp>\n`;
      write(root, `office/${host}-addin/manifest.xml`, manifest);
      write(root, `office/${host}-addin/taskpane.html`, '<html></html>');
      write(root, `office/${host}-addin/taskpane.js`, '// pane');
      write(root, `office/${host}-addin/commands.html`, '<html></html>');
      write(root, `office/${host}-addin/commands.js`, '// commands');
      write(root, `office/${host}-addin/assets/icon-32.png`, 'png');
    }
    write(root, 'office/shared/word-addin.js', '// word');
    write(root, 'office/shared/pptx-addin.js', '// pptx');
    write(root, 'office/shared/taskpane.css', 'body {}');
    write(root, 'integrations/libreoffice/description.xml', '<description><version value="1.2.3.4"/></description>\n');
    write(root, 'integrations/libreoffice/META-INF/manifest.xml', '<manifest/>\n');
    buildDist(root);
    const first = readFileSync(path.join(root, 'dist', 'formularly-office-addins.zip'));
    buildDist(root);
    assert.ok(readFileSync(path.join(root, 'dist', 'formularly-office-addins.zip')).equals(first));
    const result = checkDist(root, { quiet: true });
    assert.equal(result.checked, 4);
    assert.deepEqual(result.problems, []);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('dist check reports a manifest URL with no archive entry and a stale version', () => {
  const root = tempDir();
  try {
    makeProductTree(root);
    buildAddinArchives(root);
    const manifest = `<OfficeApp><Version>0.3.0.0</Version><IconUrl DefaultValue="https://localhost:8443/office/word-addin/assets/missing.png"/></OfficeApp>\n`;
    write(root, 'office/word-addin/manifest.xml', manifest);
    const pack = (entries) => writeZip(entries.map(([name, data]) => ({ name, data: Buffer.from(data, 'utf8') })));
    writeFileSync(
      path.join(root, 'dist', 'formularly-word-addin.zip'),
      pack([
        ['manifest.xml', manifest],
        ['taskpane.html', 'x'], ['taskpane.js', 'x'], ['commands.html', 'x'], ['commands.js', 'x'],
        ['shared/word-addin.js', 'x'], ['shared/taskpane.css', 'x'], ['assets/icon-32.png', 'x'],
        ['__pycache__/junk.pyc', 'junk'],
      ])
    );
    const result = checkDist(root, { quiet: true });
    const text = result.problems.join('\n');
    assert.match(text, /unexpected entry __pycache__\/junk\.pyc/);
    assert.match(text, /version 0\.3\.0\.0 \(expected 1\.2\.3\.4\)/);
    assert.match(text, /manifest URL \/office\/word-addin\/assets\/missing\.png has no archive entry/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('example check accepts own-equation documents and rejects legacy markup', () => {
  const root = tempDir();
  try {
    makeProductTree(root);
    const docx = makeDocx([
      ['[Content_Types].xml', '<Types/>'],
      ['word/document.xml', '<w:document><w:body><w:p><w:r><w:object><o:OLEObject ProgID="Formularly.Equation" r:id="rId1"/></w:object></w:r></w:p></w:body></w:document>'],
      ['word/embeddings/eqe_eq_0123456789AB.bin', 'cfb'],
      ['word/media/eqe_eq_0123456789AB.emf', 'emf'],
      ['customXml/item2.xml', '<feq:equations xmlns:feq="urn:formularly:equation:1"/>'],
    ]);
    write(root, 'examples/sample.docx', '');
    writeFileSync(path.join(root, 'examples', 'sample.docx'), docx);
    const good = checkExamples(root, { quiet: true });
    assert.deepEqual(good.problems, []);
    assert.ok(good.checked >= 3);
    const legacy = makeDocx([
      ['[Content_Types].xml', '<Types/>'],
      ['word/document.xml', '<w:document><w:body><w:sdt><w:tag w:val="meq:eq_1"/></w:sdt><m:oMath/></w:body></w:document>'],
    ]);
    writeFileSync(path.join(root, 'examples', 'legacy.docx'), legacy);
    const bad = checkExamples(root, { quiet: true });
    const text = bad.problems.join('\n');
    assert.match(text, /no Formularly equation markers/);
    assert.match(text, /legacy meq: tag/);
    assert.match(text, /m:oMath/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('native packaging builds a deterministic archive from the release binary', () => {
  const root = tempDir();
  try {
    makeProductTree(root);
    write(root, 'app/index.html', '<html>Formularly</html>\n');
    const out = path.join(root, 'out');
    const dry = packageNative(root, { platform: 'linux', arch: 'x64', dryRun: true });
    assert.equal(dry.name, 'Formularly-1.2.3.4-linux-x64.zip');
    const binary = write(root, 'target/release/formularly', 'binary-bytes');
    const windowBinary = write(root, 'target/release/formularly-window', 'window-bytes');
    const first = packageNative(root, { platform: 'linux', arch: 'x64', out, binary, windowBinary });
    assert.equal(first.written, true);
    const archive = readFileSync(first.target);
    const names = readZip(archive).map((entry) => entry.name);
    assert.ok(names.includes('formularly'));
    assert.ok(names.includes('formularly-window'));
    assert.ok(names.includes('app/index.html'));
    assert.ok(names.includes('README.md'));
    const second = packageNative(root, { platform: 'linux', arch: 'x64', out, binary, windowBinary });
    assert.ok(readFileSync(second.target).equals(archive));
    assert.throws(
      () => packageNative(root, { platform: 'linux', arch: 'x64', out, binary: path.join(root, 'missing') }),
      /release binary not found/
    );
    assert.throws(
      () => packageNative(root, { platform: 'linux', arch: 'x64', out, binary, windowBinary: path.join(root, 'missing-window') }),
      /release window binary not found/
    );
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('JavaScript test discovery returns sorted test files', () => {
  const root = tempDir();
  try {
    write(root, 'tests/js/b.test.mjs', '// b\n');
    write(root, 'tests/js/a.test.mjs', '// a\n');
    write(root, 'tests/js/helper.mjs', '// helper\n');
    const files = discover(root);
    assert.deepEqual(
      files.map((file) => path.relative(root, file).split(path.sep).join('/')),
      ['tests/js/a.test.mjs', 'tests/js/b.test.mjs']
    );
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('acceptance runner discovery prefers complete entry points', () => {
  const root = tempDir();
  try {
    write(root, 'tests/acceptance/bin/run-acceptance.mjs', '// runner\n');
    write(root, 'tests/acceptance/js/formularly-adapter.mjs', '// adapter\n');
    const calc = calculatorRunner(root);
    assert.ok(calc);
    assert.deepEqual(calc.args, [
      'tests/acceptance/bin/run-acceptance.mjs',
      '--adapter',
      'tests/acceptance/js/formularly-adapter.mjs',
      '--strict',
    ]);
    write(root, 'tests/chemistry_acceptance/scripts/report.mjs', '// report\n');
    const chem = chemistryRunner(root);
    assert.ok(chem);
    assert.equal(chem.report, true);
    assert.ok(chem.args.includes('--json'));
    write(root, 'tests/chemistry_acceptance/scripts/run_acceptance.mjs', '// runner\n');
    const preferred = chemistryRunner(root);
    assert.equal(preferred.report, false);
    assert.deepEqual(preferred.args, ['tests/chemistry_acceptance/scripts/run_acceptance.mjs', '--strict']);
    write(root, 'tests/acceptance/run.mjs', '// full runner\n');
    const full = calculatorRunner(root);
    assert.deepEqual(full.args, ['tests/acceptance/run.mjs', '--strict']);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('environment report describes the running Node.js', () => {
  const { report } = environmentReport();
  assert.equal(report.node, process.version);
  assert.match(report.platform, /linux|win32|darwin/);
  assert.ok(Number(process.versions.node.split('.')[0]) >= 20);
});

#!/usr/bin/env node
// Verify a Formularly delivery archive from the outside in.
//
//   node scripts/verify_delivery.mjs --archive build/delivery/formularly-v0.3.0.5.zip
//
// First the archive itself is checked: ZIP structure and CRCs, root layout
// (Formularly/ plus CHANGES-<version>.md), required files, hygiene, permission
// bits, UTF-8, host path leaks, change notes and version metadata. Then the
// archive is extracted to a fresh temporary directory and its own checks are
// run from that clean extraction: self-test, Node test suite, acceptance
// packs, Rust workspace tests, packaging audit, version audit and
// documentation check. Optional stages run the Python test suite
// (--python-tests) and the pytest object suites (--object-suites).

import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { formatBytes, parseZip } from './zipkit.mjs';
import {
  PRODUCT_FOLDER,
  REQUIRED_DOCS,
  REQUIRED_FILES,
  expectsExecutable,
  extensionOf,
  fileExclusionReason,
  directoryExclusionReason,
  isBinaryPath,
  isKnownTopLevel,
  isTextPath,
} from './delivery_rules.mjs';

const SCRIPT_PATH = fileURLToPath(import.meta.url);
const VERSION_RE = /^\d+\.\d+\.\d+\.\d+$/;
const CHANGES_RE = /^CHANGES-(\d+\.\d+\.\d+\.\d+)\.md$/;
const STATIC_STAGES = [
  ['archive.integrity', 'ZIP structure, CRCs and sizes'],
  ['layout.root', 'Formularly/ project folder and CHANGES-<version>.md at the archive root'],
  ['layout.required', 'required project files and documentation'],
  ['hygiene.structure', 'no caches, build output, working folders or unsafe names'],
  ['hygiene.case', 'no case-insensitive name collisions'],
  ['permissions', 'executable permission bits on launchers and scripts'],
  ['encoding', 'every text file is valid UTF-8'],
  ['paths.leaks', 'no host-specific absolute paths in shipped text files'],
  ['changelog', 'change notes present and complete'],
  ['manifests.version', 'manifest versions agree with the archive version'],
];

const RUN_STAGES = [
  ['selftest', 'built-in self-test'],
  ['node.tests', 'JavaScript core test suite (node --test)'],
  ['acceptance.maths', 'calculator acceptance pack'],
  ['acceptance.chemistry', 'chemistry acceptance pack'],
  ['rust.tests', 'Rust workspace tests (cargo test --workspace)'],
  ['audit.packaging', 'packaging audit on the archive'],
  ['audit.version', 'product version audit in the extracted tree'],
  ['audit.docs', 'documentation consistency check in the extracted tree'],
  ['tests.python', 'Python unit suite (with --python-tests)'],
  ['suites.objects', 'pytest object suites (with --object-suites)'],
];

function usage() {
  return `Usage: node scripts/verify_delivery.mjs --archive <zip> [options]

Checks a delivery archive and runs its suites from a clean extraction.

Options:
  --archive <file>            delivery zip archive (positional form allowed)
  --version <x.y.z.w>         expected product version (default: from the archive)
  --work <dir>                directory for the temporary extraction (default: system temp)
  --keep                      keep the extracted tree and print its path
  --skip-extract              run archive checks only
  --only <name[,name]>        run only stages whose name starts with one of these
  --skip <name[,name]>        skip stages whose name starts with one of these
  --python-tests              also run python3 -m unittest discover -s tests
  --object-suites             also run scripts/run_object_suites.py
  --cargo <path>              cargo executable (default: PATH, then CARGO_HOME)
  --python <path>             Python executable (default: python3, python or py -3)
  --timeout-ms <n>            per-command timeout for Node/audit stages (default 600000)
  --python-timeout-ms <n>     timeout for Python and Rust stages (default 1800000)
  --allow-version-mismatch    report version mismatches as warnings
  --strict-warnings           treat warnings as failures
  --json <file>               write a machine-readable report
  --list-checks               list stage names and exit
  --help                      show this help
`;
}

function parseArgs(argv) {
  const options = {
    archive: null,
    version: null,
    work: null,
    keep: false,
    skipExtract: false,
    only: [],
    skip: [],
    pythonTests: false,
    objectSuites: false,
    cargo: null,
    python: null,
    timeoutMs: 600000,
    pythonTimeoutMs: 1800000,
    allowVersionMismatch: false,
    strictWarnings: false,
    json: null,
    listChecks: false,
    help: false,
  };
  const take = (index, flag) => {
    if (index + 1 >= argv.length) throw new Error(`missing value for ${flag}`);
    return argv[index + 1];
  };
  for (let index = 0; index < argv.length; index += 1) {
    const arg = argv[index];
    switch (arg) {
      case '--archive': options.archive = path.resolve(take(index, arg)); index += 1; break;
      case '--version': options.version = take(index, arg); index += 1; break;
      case '--work': options.work = path.resolve(take(index, arg)); index += 1; break;
      case '--keep': options.keep = true; break;
      case '--skip-extract': options.skipExtract = true; break;
      case '--only': options.only.push(...take(index, arg).split(',').map((s) => s.trim()).filter(Boolean)); index += 1; break;
      case '--skip': options.skip.push(...take(index, arg).split(',').map((s) => s.trim()).filter(Boolean)); index += 1; break;
      case '--python-tests': options.pythonTests = true; break;
      case '--object-suites': options.objectSuites = true; break;
      case '--cargo': options.cargo = take(index, arg); index += 1; break;
      case '--python': options.python = take(index, arg); index += 1; break;
      case '--timeout-ms': options.timeoutMs = Number(take(index, arg)); index += 1; break;
      case '--python-timeout-ms': options.pythonTimeoutMs = Number(take(index, arg)); index += 1; break;
      case '--allow-version-mismatch': options.allowVersionMismatch = true; break;
      case '--strict-warnings': options.strictWarnings = true; break;
      case '--json': options.json = path.resolve(take(index, arg)); index += 1; break;
      case '--list-checks': options.listChecks = true; break;
      case '--help': case '-h': options.help = true; break;
      default:
        if (arg.startsWith('-')) throw new Error(`unknown option: ${arg}`);
        if (options.archive) throw new Error(`unexpected argument: ${arg}`);
        options.archive = path.resolve(arg);
    }
  }
  if (!Number.isFinite(options.timeoutMs) || options.timeoutMs <= 0) throw new Error('--timeout-ms must be positive');
  if (!Number.isFinite(options.pythonTimeoutMs) || options.pythonTimeoutMs <= 0) throw new Error('--python-timeout-ms must be positive');
  return options;
}

function tail(text, lines = 12) {
  const all = String(text ?? '').replace(/\r\n/g, '\n').split('\n').filter((line) => line.trim() !== '');
  return all.slice(-lines).join('\n');
}

function runCommand(command, args, { cwd, env, timeout }) {
  const started = Date.now();
  const result = spawnSync(command, args, {
    cwd,
    env: { ...process.env, ...env },
    encoding: 'utf8',
    maxBuffer: 256 * 1024 * 1024,
    timeout,
    windowsHide: true,
  });
  return {
    command,
    args,
    status: result.status,
    signal: result.signal,
    error: result.error,
    timedOut: Boolean(result.error && result.error.code === 'ETIMEDOUT'),
    stdout: result.stdout ?? '',
    stderr: result.stderr ?? '',
    durationMs: Date.now() - started,
  };
}

function probe(command, prefix, args) {
  const result = runCommand(command, [...prefix, ...args], { timeout: 15000 });
  if (result.error || result.status !== 0) return null;
  return { command, prefix, version: `${result.stdout}${result.stderr}`.trim().split('\n')[0] };
}

function findPython(explicit) {
  if (explicit) return probe(explicit, [], ['--version']);
  const candidates = process.platform === 'win32'
    ? [['py', ['-3']], ['python', []], ['python3', []]]
    : [['python3', []], ['python', []]];
  for (const [command, prefix] of candidates) {
    const found = probe(command, prefix, ['--version']);
    if (found) return found;
  }
  return null;
}

function findCargo(explicit) {
  if (explicit) return probe(explicit, [], ['--version']);
  const binary = process.platform === 'win32' ? 'cargo.exe' : 'cargo';
  const candidates = [binary];
  if (process.env.CARGO_HOME) candidates.push(path.join(process.env.CARGO_HOME, 'bin', binary));
  candidates.push(path.join(os.homedir(), '.cargo', 'bin', binary));
  for (const command of candidates) {
    const found = probe(command, [], ['--version']);
    if (found) return found;
  }
  return null;
}

function sha256(buffer) {
  return crypto.createHash('sha256').update(buffer).digest('hex');
}

function parseTap(text) {
  const number = (key) => {
    const matches = [...text.matchAll(new RegExp(`^# ${key} ([\\d.]+)\\s*$`, 'gm'))];
    return matches.length ? Number(matches[matches.length - 1][1]) : null;
  };
  return {
    tests: number('tests'),
    pass: number('pass'),
    fail: number('fail'),
    skipped: number('skipped'),
    cancelled: number('cancelled'),
    todo: number('todo'),
    durationMs: number('duration_ms'),
  };
}

function decodeUtf8(buffer) {
  return new TextDecoder('utf-8', { fatal: true }).decode(buffer);
}

function collectVersionMismatches(byName, version) {
  const read = (rel) => {
    const entry = byName.get(`${PRODUCT_FOLDER}/${rel}`);
    return entry && !entry.isDir ? entry.data.toString('utf8') : null;
  };
  const sources = [];
  const add = (label, rel, extractor) => {
    const text = read(rel);
    if (text === null) return;
    const value = extractor(text);
    if (value) sources.push({ label, file: rel, version: value });
  };
  add('package.json', 'package.json', (text) => {
    try { return JSON.parse(text).version ?? null; } catch { return null; }
  });
  add('desktop/package.json', 'desktop/package.json', (text) => {
    try { return JSON.parse(text).version ?? null; } catch { return null; }
  });
  add('pyproject.toml', 'pyproject.toml', (text) => (/^version\s*=\s*["']([^"']+)["']/m.exec(text) ?? [])[1] ?? null);
  add('equation_editor/__init__.py', 'equation_editor/__init__.py', (text) =>
    (/^__version__\s*=\s*['"]([^'"]+)['"]/m.exec(text) ?? [])[1] ?? null);
  add('native/crates/formularly-core/src/lib.rs', 'native/crates/formularly-core/src/lib.rs', (text) =>
    (/PRODUCT_VERSION\s*:\s*&str\s*=\s*"([^"]+)"/.exec(text) ?? [])[1] ?? null);
  add('Cargo.toml', 'Cargo.toml', (text) => {
    const block = /\[workspace\.package\]([\s\S]*?)(?:\n\[|$)/.exec(text);
    return block ? (block[1].match(/^version\s*=\s*"([^"]+)"/m) ?? [])[1] ?? null : null;
  });
  const mismatches = [];
  for (const source of sources) {
    const expected = source.file === 'Cargo.toml' && VERSION_RE.test(version)
      ? version.split('.').slice(0, 3).join('.')
      : version;
    if (source.version !== expected) mismatches.push({ ...source, expected });
  }
  return { sources, mismatches };
}

function main(argv) {
  let options;
  try {
    options = parseArgs(argv);
  } catch (error) {
    process.stderr.write(`error: ${error.message}\n`);
    return 2;
  }
  if (options.help) {
    process.stdout.write(usage());
    return 0;
  }
  if (options.listChecks) {
    for (const [name, description] of [...STATIC_STAGES, ...RUN_STAGES]) {
      process.stdout.write(`${name.padEnd(22)} ${description}\n`);
    }
    return 0;
  }
  if (!options.archive) {
    process.stderr.write('error: --archive <zip> is required\n');
    return 2;
  }
  if (!fs.existsSync(options.archive) || !fs.statSync(options.archive).isFile()) {
    process.stderr.write(`error: archive not found: ${options.archive}\n`);
    return 2;
  }

  const skipPrefixes = [...options.skip];
  if (options.skipExtract) skipPrefixes.push('selftest', 'node.', 'acceptance.', 'rust.', 'audit.', 'tests.', 'suites.');
  const onlyPrefixes = [...options.only];
  const enabled = (name) => {
    if (skipPrefixes.some((prefix) => name.startsWith(prefix))) return false;
    if (onlyPrefixes.length > 0 && !onlyPrefixes.some((prefix) => name.startsWith(prefix))) return false;
    if (name === 'tests.python' && !options.pythonTests) return false;
    if (name === 'suites.objects' && !options.objectSuites) return false;
    return true;
  };

  const stages = [];
  const record = (name, status, detail, extra = {}) => {
    stages.push({ name, status, detail, ...extra });
    process.stdout.write(`[${status}] ${name.padEnd(20)} ${detail}\n`);
    if (status === 'FAIL' && extra.outputTail) {
      for (const line of extra.outputTail.split('\n')) process.stdout.write(`        ${line}\n`);
    }
  };

  const archiveBuffer = fs.readFileSync(options.archive);
  const digest = sha256(archiveBuffer);
  process.stdout.write(`archive: ${options.archive}\n`);
  process.stdout.write(`sha256:  ${digest}\n`);
  process.stdout.write(`size:    ${archiveBuffer.length} bytes (${formatBytes(archiveBuffer.length)})\n`);

  let parsed = null;
  try {
    parsed = parseZip(archiveBuffer);
  } catch (error) {
    record('archive.integrity', 'FAIL', error.message);
    finish(options, { archive: options.archive, sha256: digest, bytes: archiveBuffer.length, stages });
    return 1;
  }
  const files = parsed.entries.filter((entry) => !entry.isDir);
  const byName = new Map(parsed.entries.map((entry) => [entry.name, entry]));
  const uncompressed = files.reduce((total, entry) => total + entry.data.length, 0);
  process.stdout.write(`entries: ${files.length} files, ${uncompressed} bytes uncompressed\n`);
  if (enabled('archive.integrity')) {
    record('archive.integrity', 'PASS',
      `${files.length} files, ${formatBytes(uncompressed)} uncompressed, ${formatBytes(archiveBuffer.length)} archive, CRCs and sizes match`);
  }

  // Root layout and product version.
  const rootFiles = files.map((entry) => entry.name).filter((name) => !name.includes('/'));
  const topSegments = new Set(parsed.entries.map((entry) => entry.name.split('/')[0]));
  const rootDirs = [...topSegments].filter((name) => parsed.entries.some((entry) => entry.name.startsWith(`${name}/`)));
  const changesFiles = rootFiles.filter((name) => CHANGES_RE.test(name));
  const derivedFromName = changesFiles.length === 1 ? CHANGES_RE.exec(changesFiles[0])[1] : null;
  let version = options.version ?? derivedFromName ?? null;
  if (!version) {
    const pkg = byName.get(`${PRODUCT_FOLDER}/package.json`);
    if (pkg) {
      try { version = JSON.parse(pkg.data.toString('utf8')).version ?? null; } catch { version = null; }
    }
  }
  if (version && !VERSION_RE.test(version)) {
    process.stderr.write(`error: invalid product version: ${version}\n`);
    return 2;
  }

  if (enabled('layout.root')) {
    const problems = [];
    const expectedRootFile = version ? `CHANGES-${version}.md` : null;
    if (!expectedRootFile) problems.push('no CHANGES-<version>.md at the archive root');
    for (const name of rootFiles) {
      if (name !== expectedRootFile) problems.push(`unexpected root file: ${name}`);
    }
    const expectedDirs = new Set([PRODUCT_FOLDER]);
    for (const name of rootDirs) {
      if (!expectedDirs.has(name)) problems.push(`unexpected top-level folder: ${name}/`);
    }
    if (!rootDirs.includes(PRODUCT_FOLDER)) problems.push(`project folder ${PRODUCT_FOLDER}/ is missing`);
    if (options.version && derivedFromName && options.version !== derivedFromName) {
      problems.push(`root change notes name ${derivedFromName} does not match requested version ${options.version}`);
    }
    if (problems.length > 0) record('layout.root', 'FAIL', problems.join('; '));
    else record('layout.root', 'PASS', `${PRODUCT_FOLDER}/ project folder and ${expectedRootFile} at the archive root`);
  }

  const projectFiles = files
    .filter((entry) => entry.name.startsWith(`${PRODUCT_FOLDER}/`))
    .map((entry) => ({ ...entry, rel: entry.name.slice(PRODUCT_FOLDER.length + 1) }));
  const projectByName = new Map(projectFiles.map((entry) => [entry.rel, entry]));

  if (enabled('layout.required')) {
    const missing = [...REQUIRED_FILES, ...REQUIRED_DOCS].filter((rel) => !projectByName.has(rel));
    if (missing.length > 0) record('layout.required', 'FAIL', `missing: ${missing.join(', ')}`);
    else record('layout.required', 'PASS', `${REQUIRED_FILES.length + REQUIRED_DOCS.length} required files present`);
  }

  if (enabled('hygiene.structure')) {
    const problems = [];
    for (const entry of parsed.entries) {
      const name = entry.name;
      if (name === `CHANGES-${version}.md`) continue;
      if (!name.startsWith(`${PRODUCT_FOLDER}/`)) continue;
      const rel = name.slice(PRODUCT_FOLDER.length + 1);
      const top = rel.split('/')[0];
      if (!isKnownTopLevel(top)) {
        problems.push(`${name} (unexpected top-level entry)`);
        continue;
      }
      const reason = entry.isDir ? directoryExclusionReason(rel.replace(/\/$/, '')) : fileExclusionReason(rel);
      if (reason) problems.push(`${name} (${reason})`);
    }
    if (problems.length > 0) {
      record('hygiene.structure', 'FAIL',
        `${problems.length} excluded entries: ${problems.slice(0, 8).join(', ')}${problems.length > 8 ? ` (+${problems.length - 8} more)` : ''}`);
    } else {
      record('hygiene.structure', 'PASS', `${projectFiles.length} project files, no caches, build output or working folders`);
    }
    const lower = new Map();
    for (const entry of parsed.entries) {
      const key = entry.name.toLowerCase();
      if (!lower.has(key)) lower.set(key, []);
      lower.get(key).push(entry.name);
    }
    const collisions = [...lower.values()].filter((group) => group.length > 1);
    if (collisions.length > 0) {
      record('hygiene.case', 'FAIL', `case-insensitive name collisions: ${collisions.slice(0, 5).map((g) => g.join(' / ')).join('; ')}`);
    } else {
      record('hygiene.case', 'PASS', 'no case-insensitive name collisions');
    }
  }

  if (enabled('permissions')) {
    const missingExec = [];
    const unexpectedExec = [];
    const oddModes = [];
    let launchers = 0;
    for (const entry of projectFiles) {
      const isExec = expectsExecutable(entry.rel, entry.data);
      if (isExec) launchers += 1;
      const mode = entry.mode;
      if (mode === null) {
        missingExec.push(`${entry.rel} (no Unix mode)`);
        continue;
      }
      if (isExec && (mode & 0o111) === 0) missingExec.push(entry.rel);
      if (!isExec && (mode & 0o111) !== 0) unexpectedExec.push(entry.rel);
      if ((mode & 0o777) !== 0o644 && (mode & 0o777) !== 0o755) oddModes.push(`${entry.rel} (0${mode.toString(8)})`);
    }
    const problems = [...missingExec];
    if (problems.length > 0) {
      record('permissions', 'FAIL', `${problems.length} launchers are not executable: ${problems.slice(0, 8).join(', ')}`);
    } else if (unexpectedExec.length > 0 || oddModes.length > 0) {
      const notes = [];
      if (unexpectedExec.length > 0) notes.push(`${unexpectedExec.length} non-launcher files are executable`);
      if (oddModes.length > 0) notes.push(`${oddModes.length} files use an unusual mode`);
      record('permissions', 'WARN', `${launchers} launchers executable; ${notes.join('; ')}`);
    } else {
      record('permissions', 'PASS', `${launchers} launchers executable, ${projectFiles.length} files use mode 0644 or 0755`);
    }
  }

  if (enabled('encoding')) {
    const invalid = [];
    const bom = [];
    let checked = 0;
    for (const entry of projectFiles) {
      if (isBinaryPath(entry.rel)) continue;
      const ext = extensionOf(entry.rel);
      if (entry.data.includes(0) && ![ '.json', '.xml', '.plist', '.xcu' ].includes(ext)) continue;
      checked += 1;
      try {
        decodeUtf8(entry.data);
      } catch (error) {
        invalid.push(`${entry.rel} (byte ${error.start ?? '?'})`);
        continue;
      }
      if (entry.data[0] === 0xef && entry.data[1] === 0xbb && entry.data[2] === 0xbf
          && ['.json', '.xml', '.xcu', '.plist', '.toml', '.js', '.mjs', '.html', '.css'].includes(ext)) {
        bom.push(entry.rel);
      }
    }
    if (invalid.length > 0) record('encoding', 'FAIL', `${invalid.length} files are not valid UTF-8: ${invalid.slice(0, 8).join(', ')}`);
    else if (bom.length > 0) record('encoding', 'WARN', `${checked} text files decode as UTF-8; ${bom.length} have a UTF-8 BOM (${bom.slice(0, 5).join(', ')})`);
    else record('encoding', 'PASS', `${checked} text files decode as UTF-8`);
  }

  if (enabled('paths.leaks')) {
    const patterns = [
      [/\/workspace\/[A-Za-z0-9_.-]+/g, 'workspace path'],
      [/\/home\/([A-Za-z0-9._-]+)\//g, 'home directory path'],
      [/\/Users\/([A-Za-z0-9._-]+)\//g, 'macOS home directory path'],
      [/[A-Za-z]:\\Users\\([^\\\s"']+)\\/g, 'Windows user directory path'],
    ];
    const allowed = new Set(['you', 'yourname', 'user', 'username', 'example', '<user>', '<name>', '%username%', 'public', 'default', 'ada', 'me']);
    const hits = [];
    for (const entry of projectFiles) {
      if (entry.rel.startsWith('tests/')) continue;
      if (!isTextPath(entry.rel) && extensionOf(entry.rel)) continue;
      const text = entry.data.toString('utf8');
      for (const [pattern, label] of patterns) {
        pattern.lastIndex = 0;
        for (const match of text.matchAll(pattern)) {
          if (match[1]) {
            const name = match[1].toLowerCase().replace(/[<>]/g, '');
            if (allowed.has(name) || name.startsWith('%')) continue;
          }
          hits.push(`${entry.rel}: ${label} ${JSON.stringify(match[0])}`);
          break;
        }
      }
    }
    if (hits.length > 0) record('paths.leaks', 'WARN', `${hits.length} example paths: ${hits.slice(0, 5).join('; ')}`);
    else record('paths.leaks', 'PASS', 'no host-specific absolute paths in shipped text files');
  }

  if (enabled('changelog')) {
    const changelogName = version ? `CHANGES-${version}.md` : null;
    const changelog = changelogName ? byName.get(changelogName) : null;
    if (!changelog) {
      record('changelog', 'FAIL', `CHANGES-${version ?? '?'}.md is missing from the archive root`);
    } else {
      const text = changelog.data.toString('utf8');
      const problems = [];
      const warnings = [];
      if (text.trim().length < 200) problems.push('change notes are nearly empty');
      if (version && !text.includes(version)) warnings.push(`version ${version} is not mentioned`);
      const lower = text.toLowerCase();
      for (const word of ['windows', 'macos', 'linux', 'web', 'word', 'powerpoint']) {
        if (!lower.includes(word)) warnings.push(`does not mention ${word}`);
      }
      const words = text.trim().split(/\s+/).length;
      if (problems.length > 0) record('changelog', 'FAIL', problems.join('; '));
      else if (warnings.length > 0) record('changelog', 'WARN', `${changelogName}: ${words} words; ${warnings.join('; ')}`);
      else record('changelog', 'PASS', `${changelogName}: ${words} words`);
    }
  }

  if (enabled('manifests.version') && version) {
    const { sources, mismatches } = collectVersionMismatches(byName, version);
    const nameNote = path.basename(options.archive).includes(version) ? '' : `; archive name does not contain ${version}`;
    if (mismatches.length > 0) {
      const detail = `${mismatches.length} of ${sources.length} version sources disagree with ${version}: ${mismatches.map((item) => `${item.file}=${item.version}`).join(', ')}${nameNote}`;
      record('manifests.version', options.allowVersionMismatch ? 'WARN' : 'FAIL', detail);
    } else {
      record('manifests.version', 'PASS', `${sources.length} version sources agree with ${version}${nameNote ? ` (note${nameNote})` : ''}`);
    }
  }

  // Clean extraction.
  let workRoot = null;
  const needsExtraction = RUN_STAGES.map(([name]) => name).some(enabled);
  if (!options.skipExtract && needsExtraction) {
    const base = options.work ?? os.tmpdir();
    workRoot = fs.mkdtempSync(path.join(base, 'formularly-delivery-'));
    for (const entry of parsed.entries) {
      if (entry.isDir) continue;
      const target = path.join(workRoot, ...entry.name.split('/'));
      callFs(() => fs.mkdirSync(path.dirname(target), { recursive: true }));
      callFs(() => fs.writeFileSync(target, entry.data));
      if (process.platform !== 'win32' && entry.mode && (entry.mode & 0o111) !== 0) {
        try { fs.chmodSync(target, entry.mode & 0o777); } catch { /* ignore permission errors on exotic file systems */ }
      }
    }
    const projectDir = path.join(workRoot, PRODUCT_FOLDER);
    process.stdout.write(`extracted: ${workRoot}\n`);
    runExtractionStages({ options, version, projectDir, workRoot, record, enabled });
  }

  const result = finish(options, {
    archive: options.archive,
    sha256: digest,
    bytes: archiveBuffer.length,
    entries: files.length,
    uncompressedBytes: uncompressed,
    version,
    workRoot,
    stages,
  });
  if (workRoot && !options.keep) {
    fs.rmSync(workRoot, { recursive: true, force: true });
  } else if (workRoot && options.keep) {
    process.stdout.write(`kept: ${workRoot}\n`);
  }
  return result;
}

function callFs(fn) {
  try { fn(); } catch { /* ignore */ }
}

function finish(options, report) {
  const counts = { PASS: 0, WARN: 0, FAIL: 0, SKIP: 0 };
  for (const stage of report.stages) counts[stage.status] = (counts[stage.status] ?? 0) + 1;
  const failed = counts.FAIL > 0 || (options.strictWarnings && counts.WARN > 0);
  const summary = {
    passed: counts.PASS,
    failed: counts.FAIL,
    warnings: counts.WARN,
    skipped: counts.SKIP,
    total: report.stages.length,
    result: failed ? 'fail' : 'pass',
  };
  process.stdout.write(`Summary: ${counts.PASS} passed, ${counts.FAIL} failed, ${counts.WARN} warnings, ${counts.SKIP} skipped\n`);
  process.stdout.write(`Result: ${failed ? 'FAIL' : 'PASS'}\n`);
  if (options.json) {
    fs.mkdirSync(path.dirname(options.json), { recursive: true });
    fs.writeFileSync(options.json, `${JSON.stringify({ schema: 1, name: 'formularly-delivery-verification', ...report, summary }, null, 2)}\n`);
  }
  return failed ? 1 : 0;
}

function runExtractionStages({ options, version, projectDir, workRoot, record, enabled }) {
  const node = process.execPath;
  const python = findPython(options.python);
  const cargo = findCargo(options.cargo);
  process.stdout.write(`tools: node ${process.versions.node}, python ${python ? python.version : 'not found'}, cargo ${cargo ? cargo.version : 'not found'}\n`);

  // --- Built-in self-test ---------------------------------------------------
  if (enabled('selftest')) {
    const pythonEntry = path.join(projectDir, 'equation_editor', '__init__.py');
    const cliManifest = path.join(projectDir, 'native', 'crates', 'formularly-cli', 'Cargo.toml');
    if (fs.existsSync(pythonEntry) && python) {
      const result = runCommand(python.command, [...python.prefix, '-m', 'equation_editor', 'selftest'], {
        cwd: projectDir,
        env: { PYTHONPATH: projectDir, PYTHONIOENCODING: 'utf-8' },
        timeout: options.timeoutMs,
      });
      const output = `${result.stdout}${result.stderr}`;
      const match = /(\d+)\/(\d+)\s+checks passed/.exec(output);
      if (result.error || result.status !== 0 || !match || match[1] !== match[2] || Number(match[2]) === 0) {
        record('selftest', 'FAIL', result.error ? result.error.message : `exit ${result.status}`, { outputTail: tail(output) });
      } else {
        record('selftest', 'PASS', `${match[1]}/${match[2]} checks passed (python -m equation_editor selftest)`);
      }
    } else if (fs.existsSync(cliManifest) && cargo) {
      const manifest = fs.readFileSync(cliManifest, 'utf8');
      if (!/name\s*=\s*"formularly"/.test(manifest)) {
        record('selftest', 'SKIP', 'formularly-cli does not declare the formularly binary');
      } else {
        const targetDir = path.join(workRoot, '.cargo-target');
        const tmpDir = path.join(workRoot, '.tmp');
        fs.mkdirSync(tmpDir, { recursive: true });
        const result = runCommand(cargo.command, [...cargo.prefix, 'run', '--quiet', '--locked', '--bin', 'formularly', '--', 'selftest'], {
          cwd: projectDir,
          env: { CARGO_TARGET_DIR: targetDir, TMPDIR: tmpDir, TMP: tmpDir, TEMP: tmpDir },
          timeout: options.pythonTimeoutMs,
        });
        const output = `${result.stdout}${result.stderr}`;
        const passed = result.status === 0 && !result.error
          && (/checks?\s+passed/i.test(output) || /^ok\b/m.test(output) || output.includes('\u2713'));
        if (!passed) {
          record('selftest', 'FAIL', result.error ? result.error.message : 'no pass report from formularly selftest', { outputTail: tail(output) });
        } else {
          const summary = output.split('\n').map((line) => line.trim()).filter(Boolean).pop() ?? 'ok';
          record('selftest', 'PASS', `${summary} (formularly selftest)`);
        }
      }
    } else {
      record('selftest', 'SKIP', 'no self-test entry point found');
    }
  }

  // --- JavaScript core tests -----------------------------------------------
  if (enabled('node.tests')) {
    const testDir = path.join(projectDir, 'tests', 'js');
    const files = fs.existsSync(testDir)
      ? fs.readdirSync(testDir).filter((name) => name.endsWith('.test.mjs')).sort().map((name) => `tests/js/${name}`)
      : [];
    if (files.length === 0) {
      record('node.tests', 'SKIP', 'no tests/js/*.test.mjs files');
    } else {
      const result = runCommand(node, ['--test', '--test-reporter=tap', ...files], { cwd: projectDir, timeout: options.timeoutMs });
      const output = `${result.stdout}${result.stderr}`;
      const tap = parseTap(output);
      if (result.error) {
        record('node.tests', 'FAIL', result.error.message, { outputTail: tail(output) });
      } else if (tap.tests === null) {
        record('node.tests', 'FAIL', `exit ${result.status}, no TAP summary`, { outputTail: tail(output) });
      } else {
        const ok = result.status === 0 && tap.fail === 0 && tap.tests > 0;
        const detail = `${tap.tests} tests, ${tap.pass} passed, ${tap.fail} failed, ${tap.skipped} skipped`
          + (tap.todo ? `, ${tap.todo} todo` : '') + (tap.cancelled ? `, ${tap.cancelled} cancelled` : '')
          + ` (${files.length} files, node ${process.versions.node})`;
        record('node.tests', ok ? 'PASS' : 'FAIL', detail, ok ? {} : { outputTail: tail(output, 20) });
      }
    }
  }

  // --- Calculator acceptance pack ------------------------------------------
  if (enabled('acceptance.maths')) {
    const runner = path.join(projectDir, 'tests', 'acceptance', 'bin', 'run-acceptance.mjs');
    const adapter = path.join(projectDir, 'tests', 'acceptance', 'js', 'formularly-adapter.mjs');
    if (!fs.existsSync(runner) || !fs.existsSync(adapter)) {
      record('acceptance.maths', 'SKIP', 'acceptance runner or adapter not found');
    } else {
      const result = runCommand(node, ['tests/acceptance/bin/run-acceptance.mjs', '--adapter', 'tests/acceptance/js/formularly-adapter.mjs'], {
        cwd: projectDir,
        timeout: options.timeoutMs,
      });
      const output = `${result.stdout}${result.stderr}`;
      const total = /Total:\s+(\d+)\/(\d+)\s+passed,\s+(\d+)\s+failed,\s+(\d+)\s+errors,\s+(\d+)\s+skipped/.exec(output);
      const verdict = /RESULT:\s+(\w+)/.exec(output);
      const ok = !result.error && result.status === 0 && verdict && verdict[1] === 'PASS' && total && Number(total[3]) === 0 && Number(total[4]) === 0;
      const detail = total
        ? `${total[1]}/${total[2]} passed, ${total[3]} failed, ${total[4]} errors, ${total[5]} skipped`
        : `exit ${result.status}`;
      record('acceptance.maths', ok ? 'PASS' : 'FAIL', detail, ok ? {} : { outputTail: tail(output, 20) });
    }
  }

  // --- Chemistry acceptance pack -------------------------------------------
  if (enabled('acceptance.chemistry')) {
    const jsRunner = path.join(projectDir, 'tests', 'chemistry_acceptance', 'scripts', 'run_acceptance.mjs');
    const pyRunner = path.join(projectDir, 'tests', 'chemistry_acceptance', 'scripts', 'run_acceptance.py');
    let result = null;
    let runnerNote = '';
    if (fs.existsSync(jsRunner)) {
      result = runCommand(node, ['tests/chemistry_acceptance/scripts/run_acceptance.mjs', '--strict'], { cwd: projectDir, timeout: options.timeoutMs });
      runnerNote = 'node';
    } else if (fs.existsSync(pyRunner) && python) {
      result = runCommand(python.command, [...python.prefix, 'tests/chemistry_acceptance/scripts/run_acceptance.py', '--strict'], {
        cwd: projectDir,
        env: { PYTHONIOENCODING: 'utf-8' },
        timeout: options.timeoutMs,
      });
      runnerNote = 'python';
    }
    if (!result) {
      record('acceptance.chemistry', 'SKIP', 'no chemistry acceptance runner available');
    } else {
      const output = `${result.stdout}${result.stderr}`;
      const py = /^\s*python\s+total=(\d+)\s+pass=(\d+)\s+fail=(\d+)\s+pending=(\d+)/m.exec(output);
      const js = /^\s*javascript\s+total=(\d+)\s+pass=(\d+)\s+fail=(\d+)\s+pending=(\d+)/m.exec(output);
      const parts = [];
      let ok = !result.error && result.status === 0;
      if (py) {
        parts.push(`python ${py[2]}/${py[1]}${Number(py[4]) ? ` (${py[4]} pending)` : ''}`);
        if (Number(py[3]) !== 0 || Number(py[4]) !== 0) ok = false;
      }
      if (js) {
        parts.push(`javascript ${js[2]}/${js[1]}${Number(js[4]) ? ` (${js[4]} pending)` : ''}`);
        if (Number(js[3]) !== 0 || Number(js[4]) !== 0) ok = false;
      }
      const detail = parts.length > 0
        ? `${parts.join(', ')} (${runnerNote} runner)`
        : `${runnerNote} runner exit ${result.status}`;
      record('acceptance.chemistry', ok ? 'PASS' : 'FAIL', detail, ok ? {} : { outputTail: tail(output, 20) });
    }
  }

  // --- Rust workspace -------------------------------------------------------
  if (enabled('rust.tests')) {
    const cargoToml = path.join(projectDir, 'Cargo.toml');
    const crateRoot = path.join(projectDir, 'native', 'crates');
    const crates = fs.existsSync(crateRoot)
      ? fs.readdirSync(crateRoot, { withFileTypes: true }).filter((entry) => entry.isDirectory()
        && fs.existsSync(path.join(crateRoot, entry.name, 'Cargo.toml'))).map((entry) => entry.name).sort()
      : [];
    if (!fs.existsSync(cargoToml) || !/\[workspace\]/.test(fs.readFileSync(cargoToml, 'utf8'))) {
      record('rust.tests', 'SKIP', 'no Cargo workspace in the project');
    } else if (crates.length === 0) {
      record('rust.tests', 'SKIP', 'Cargo workspace has no crates');
    } else if (!cargo) {
      record('rust.tests', 'SKIP', 'cargo not found (PATH and CARGO_HOME); pass --cargo <path>');
    } else {
      const targetDir = path.join(workRoot, '.cargo-target');
      const tmpDir = path.join(workRoot, '.tmp');
      fs.mkdirSync(tmpDir, { recursive: true });
      const result = runCommand(cargo.command, [...cargo.prefix, 'test', '--workspace', '--locked'], {
        cwd: projectDir,
        env: { CARGO_TARGET_DIR: targetDir, TMPDIR: tmpDir, TMP: tmpDir, TEMP: tmpDir },
        timeout: options.pythonTimeoutMs,
      });
      const output = `${result.stdout}${result.stderr}`;
      let passed = 0;
      let failed = 0;
      let ignored = 0;
      let binaries = 0;
      for (const match of output.matchAll(/^test result: (?:ok|FAILED)\. (\d+) passed; (\d+) failed; (\d+) ignored;/gm)) {
        binaries += 1;
        passed += Number(match[1]);
        failed += Number(match[2]);
        ignored += Number(match[3]);
      }
      if (result.error) {
        record('rust.tests', 'FAIL', result.error.message, { outputTail: tail(output) });
      } else if (binaries === 0) {
        record('rust.tests', 'FAIL', `exit ${result.status}, no test result lines`, { outputTail: tail(output, 20) });
      } else {
        const ok = result.status === 0 && failed === 0;
        record('rust.tests', ok ? 'PASS' : 'FAIL',
          `${passed} passed, ${failed} failed, ${ignored} ignored across ${binaries} test binaries (${crates.length} crates)`,
          ok ? {} : { outputTail: tail(output, 20) });
      }
    }
  }

  // --- Packaging audit on the archive --------------------------------------
  if (enabled('audit.packaging')) {
    const script = path.join(projectDir, 'scripts', 'audit_packaging.py');
    if (!fs.existsSync(script) || !python) {
      record('audit.packaging', 'SKIP', python ? 'scripts/audit_packaging.py not present' : 'Python not available');
    } else {
      const reportPath = path.join(workRoot, 'packaging-audit.json');
      const result = runCommand(python.command, [...python.prefix, 'scripts/audit_packaging.py',
        '--root', options.archive, '--delivery', '--target-version', version,
        '--format', 'json', '--output', reportPath], {
        cwd: projectDir,
        env: { PYTHONIOENCODING: 'utf-8' },
        timeout: options.timeoutMs,
      });
      const output = `${result.stdout}${result.stderr}`;
      if (!fs.existsSync(reportPath)) {
        record('audit.packaging', 'FAIL', `exit ${result.status}, no report written`, { outputTail: tail(output, 20) });
      } else {
        let report;
        try { report = JSON.parse(fs.readFileSync(reportPath, 'utf8')); } catch (error) {
          record('audit.packaging', 'FAIL', `cannot parse audit report: ${error.message}`);
          report = null;
        }
        if (report) {
          const summary = report.summary ?? {};
          const failedFindings = (report.findings ?? []).filter((item) => item.status === 'FAIL');
          const ok = result.status === 0 && summary.failed === 0 && summary.result === 'pass';
          const detail = `${summary.checks} checks: ${summary.passed} passed, ${summary.failed} failed, ${summary.warnings} warnings, ${summary.skipped} skipped (${summary.result})`;
          const extra = ok ? {} : {
            outputTail: failedFindings.slice(0, 6).map((item) => `${item.check}: ${item.message}${item.path ? ` [${item.path}]` : ''}`).join('\n') || tail(output, 20),
          };
          record('audit.packaging', ok ? 'PASS' : 'FAIL', detail, extra);
        }
      }
    }
  }

  // --- Version audit in the extracted tree ---------------------------------
  if (enabled('audit.version') && version) {
    const script = path.join(projectDir, 'scripts', 'ci', 'check_version.mjs');
    if (!fs.existsSync(script)) {
      record('audit.version', 'SKIP', 'scripts/ci/check_version.mjs not present');
    } else {
      const result = runCommand(node, ['scripts/ci/check_version.mjs', '--expect', version], {
        cwd: projectDir,
        timeout: options.timeoutMs,
      });
      const output = `${result.stdout}${result.stderr}`;
      const lines = output.split('\n').map((line) => line.trim()).filter(Boolean);
      const ok = !result.error && result.status === 0;
      const summary = lines.length ? lines[lines.length - 1] : `exit ${result.status}`;
      record('audit.version', ok ? 'PASS' : 'FAIL', summary, ok ? {} : { outputTail: tail(output, 20) });
    }
  }

  // --- Documentation consistency in the extracted tree ---------------------
  if (enabled('audit.docs')) {
    const script = path.join(projectDir, 'scripts', 'check_docs.mjs');
    if (!fs.existsSync(script)) {
      record('audit.docs', 'SKIP', 'scripts/check_docs.mjs not present');
    } else {
      const result = runCommand(node, ['scripts/check_docs.mjs'], {
        cwd: projectDir,
        timeout: options.timeoutMs,
      });
      const output = `${result.stdout}${result.stderr}`;
      const lines = output.split('\n').map((line) => line.trim()).filter(Boolean);
      const ok = !result.error && result.status === 0;
      const summary = lines.length ? lines[lines.length - 1] : `exit ${result.status}`;
      record('audit.docs', ok ? 'PASS' : 'FAIL', summary, ok ? {} : { outputTail: tail(output, 20) });
    }
  }

  // --- Optional Python unit suite ------------------------------------------
  if (enabled('tests.python')) {
    const testsDir = path.join(projectDir, 'tests');
    const hasTests = fs.existsSync(testsDir) && fs.readdirSync(testsDir).some((name) => /^test_.*\.py$/.test(name));
    if (!hasTests || !python) {
      record('tests.python', 'SKIP', python ? 'no tests/test_*.py files' : 'Python not available');
    } else {
      const result = runCommand(python.command, [...python.prefix, '-m', 'unittest', 'discover', '-s', 'tests', '-p', 'test_*.py', '-q'], {
        cwd: projectDir,
        env: { PYTHONPATH: projectDir, PYTHONIOENCODING: 'utf-8' },
        timeout: options.pythonTimeoutMs,
      });
      const output = `${result.stdout}${result.stderr}`;
      const ran = /Ran (\d+) tests? in/.exec(output);
      const okSummary = /^OK(?:\s+\(skipped=(\d+)\))?\s*$/m.exec(output);
      const failedSummary = /^FAILED \(([^)]*)\)\s*$/m.exec(output);
      const ok = !result.error && result.status === 0 && Boolean(ran) && Boolean(okSummary) && !failedSummary;
      let detail;
      if (ran) {
        const skipped = okSummary && okSummary[1] ? Number(okSummary[1]) : 0;
        detail = `${ran[1]} run, ${skipped} skipped, ${failedSummary ? `FAILED (${failedSummary[1]})` : okSummary ? 'OK' : `exit ${result.status}`}`;
      } else {
        detail = result.error ? result.error.message : `exit ${result.status}`;
      }
      record('tests.python', ok ? 'PASS' : 'FAIL', detail, ok ? {} : { outputTail: tail(output, 25) });
    }
  }

  // --- Optional pytest object suites ---------------------------------------
  if (enabled('suites.objects')) {
    const script = path.join(projectDir, 'scripts', 'run_object_suites.py');
    if (!fs.existsSync(script) || !python) {
      record('suites.objects', 'SKIP', python ? 'scripts/run_object_suites.py not present' : 'Python not available');
    } else {
      const result = runCommand(python.command, [...python.prefix, 'scripts/run_object_suites.py'], {
        cwd: projectDir,
        env: { PYTHONPATH: projectDir, PYTHONIOENCODING: 'utf-8' },
        timeout: options.pythonTimeoutMs,
      });
      const output = `${result.stdout}${result.stderr}`;
      const ok = !result.error && result.status === 0;
      const lines = output.split('\n').map((line) => line.trim()).filter(Boolean);
      const summary = lines.length ? lines[lines.length - 1] : `exit ${result.status}`;
      record('suites.objects', ok ? 'PASS' : 'FAIL', summary, ok ? {} : { outputTail: tail(output, 25) });
    }
  }
}

if (process.argv[1] && path.resolve(process.argv[1]) === SCRIPT_PATH) {
  process.exitCode = main(process.argv.slice(2));
}

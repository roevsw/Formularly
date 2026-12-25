#!/usr/bin/env node
// Build the Formularly source archive and verify that it is complete.
//
// The archive holds one top-level directory, Formularly-<version>/, laid
// out like the repository. Version control data, editor and build caches,
// virtual environments, installed node modules, hidden tool folders (except
// .github) and build outputs are left out. Entries are sorted and carry a
// fixed timestamp, so the same tree always produces the same archive.
//
// Unless --no-verify is given, the fresh archive is extracted to a
// temporary directory and the version and workflow checks are run from the
// extracted tree, which proves the archive is self-contained.
import { existsSync, lstatSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, renameSync, rmSync, statSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { parseArgs } from 'node:util';
import { fileURLToPath } from 'node:url';
import { ROOT, canonicalVersion, formatBytes, run, sha256 } from './common.mjs';
import { extractZip, readZip, writeZip } from './zip.mjs';

export const EXCLUDED_DIRS = new Set([
  '.work', 'node_modules', '__pycache__', '.pytest_cache',
  '.mypy_cache', '.ruff_cache', '.venv', 'venv', 'htmlcov', '.idea', '__MACOSX',
  '.tox', 'target', '.tmp',
]);
export const EXCLUDED_TOP_DIRS = ['build', 'release', 'dist'];
const EXCLUDED_NAMES = new Set(['.DS_Store', 'Thumbs.db']);
const EXCLUDED_SUFFIXES = ['.pyc', '.pyo', '.orig', '.rej'];
export const REQUIRED_ENTRIES = [
  'README.md', 'LICENSE', 'Cargo.toml', 'Cargo.lock',
  'app/index.html', 'app/sw.js', 'app/js/core/calc-engine.js',
  'office/word-addin/manifest.xml', 'office/powerpoint-addin/manifest.xml',
  'native/crates/formularly-core/src/lib.rs', 'native/crates/formularly-cli/src/main.rs',
  'scripts/ci/check_version.mjs',
];

function isExecutable(file) {
  if (process.platform === 'win32') {
    return /\.(sh|command)$/i.test(file) || readFileSync(file).subarray(0, 2).toString('latin1') === '#!';
  }
  try {
    return Boolean(statSync(file).mode & 0o111);
  } catch {
    return false;
  }
}

/** Return the sorted relative files that belong in the source archive. */
export function collectFiles(root, extraTopDirs = []) {
  const topExcluded = new Set([...EXCLUDED_TOP_DIRS, ...extraTopDirs.filter(Boolean)]);
  const collected = [];
  const visit = (dir, rel) => {
    for (const name of readdirSync(dir).sort()) {
      const absolute = path.join(dir, name);
      let info;
      try {
        info = lstatSync(absolute);
      } catch {
        continue;
      }
      if (info.isSymbolicLink()) continue;
      const childRel = rel ? `${rel}/${name}` : name;
      if (info.isDirectory()) {
        if (EXCLUDED_DIRS.has(name) || name.endsWith('.egg-info') || name.startsWith('.desktop-stage-')) continue;
        if (name.startsWith('.') && !['.github', '.config', '.well-known'].includes(name)) continue;
        if (!rel && topExcluded.has(name)) continue;
        if (!rel && name.startsWith('.') && name !== '.github') continue;
        visit(absolute, childRel);
      } else if (info.isFile()) {
        if (EXCLUDED_NAMES.has(name) || EXCLUDED_SUFFIXES.some((suffix) => name.endsWith(suffix))) continue;
        if (!rel && name.startsWith('Formularly-') && name.endsWith('-source.zip')) continue;
        collected.push(childRel);
      }
    }
  };
  visit(root, '');
  return collected.sort();
}

export function buildArchive(root, outDir, version, files, topName) {
  mkdirSync(outDir, { recursive: true });
  const target = path.join(outDir, `Formularly-${version}-source.zip`);
  const entries = files.map((rel) => {
    const absolute = path.join(root, rel);
    return {
      name: `${topName}/${rel}`,
      data: readFileSync(absolute),
      executable: isExecutable(absolute),
    };
  });
  const buffer = writeZip(entries);
  const temp = path.join(outDir, `.source-${process.pid}-${Date.now()}.zip`);
  writeFileSync(temp, buffer);
  renameSync(temp, target);
  return target;
}

export function inspectArchive(buffer, topName) {
  const problems = [];
  let entries;
  try {
    entries = readZip(buffer);
  } catch (error) {
    return { count: 0, problems: [`corrupt archive: ${error.message}`] };
  }
  const names = entries.map((entry) => entry.name);
  if (names.length !== new Set(names).size) problems.push('duplicate entries in archive');
  const prefix = `${topName}/`;
  for (const name of names) {
    if (!name.startsWith(prefix)) problems.push(`entry outside ${prefix}: ${name}`);
    const parts = name.split('/');
    if (parts.includes('..') || name.startsWith('/') || name.includes('\\')) {
      problems.push(`unsafe entry path: ${name}`);
    }
    // Folders only: files such as .gitattributes and .gitignore belong in the source.
    const dirs = parts.slice(0, -1);
    if (dirs.some((part) => EXCLUDED_DIRS.has(part) || part.endsWith('.egg-info') || (part.startsWith('.') && part !== '.' && part !== '..' && !['.github', '.config', '.well-known'].includes(part)))) {
      problems.push(`excluded directory shipped: ${name}`);
    }
    if (EXCLUDED_SUFFIXES.some((suffix) => name.endsWith(suffix)) || EXCLUDED_NAMES.has(parts[parts.length - 1])) {
      problems.push(`excluded file shipped: ${name}`);
    }
  }
  const nameSet = new Set(names);
  for (const required of REQUIRED_ENTRIES) {
    if (!nameSet.has(prefix + required)) problems.push(`missing required entry: ${required}`);
  }
  return { count: names.length, problems };
}

export function verifyArchive(target, topName) {
  const problems = [];
  const temp = mkdtempSync(path.join(os.tmpdir(), 'formularly-source-'));
  try {
    const entries = readZip(readFileSync(target));
    extractZip(entries, temp);
    const extracted = path.join(temp, topName);
    if (!existsSync(extracted)) {
      return [`extracted archive has no ${topName}/ directory`];
    }
    const checks = [
      ['version check', ['scripts/ci/check_version.mjs', '--root', extracted], 'version locations match'],
      ['workflow check', ['scripts/ci/check_workflows.mjs', '--root', extracted], 'validated'],
    ];
    for (const [label, args, marker] of checks) {
      const result = run(process.execPath, args, { cwd: extracted, timeout: 120000 });
      const output = `${result.stdout}${result.stderr}`;
      if (result.status !== 0 || !output.includes(marker)) {
        problems.push(`${label} failed in extracted archive (exit ${result.status}):\n${output.slice(-2000)}`);
      } else {
        console.log(`ok   archive ${label}: ${output.trim().split('\n').pop()}`);
      }
    }
  } finally {
    rmSync(temp, { recursive: true, force: true });
  }
  return problems;
}

export function packageSource(root, outDir, options = {}) {
  const resolved = path.resolve(root);
  const version = canonicalVersion(resolved);
  const topName = `Formularly-${version}`;
  let extraTop = [];
  const relOut = path.relative(resolved, path.resolve(outDir));
  if (relOut && !relOut.startsWith('..') && !path.isAbsolute(relOut)) {
    extraTop = [relOut.split(path.sep)[0]];
  }
  const files = collectFiles(resolved, extraTop);
  const target = buildArchive(resolved, outDir, version, files, topName);
  const buffer = readFileSync(target);
  const { count, problems } = inspectArchive(buffer, topName);
  if (options.verify !== false && problems.length === 0) {
    problems.push(...verifyArchive(target, topName));
  }
  return { target, count, problems, version };
}

export function main(argv = process.argv.slice(2)) {
  const { values } = parseArgs({
    args: argv,
    options: {
      root: { type: 'string', default: ROOT },
      out: { type: 'string', default: '' },
      'no-verify': { type: 'boolean', default: false },
      help: { type: 'boolean', default: false },
    },
  });
  if (values.help) {
    console.log('Usage: node scripts/ci/package_source.mjs [--root DIR] [--out DIR] [--no-verify]');
    return 0;
  }
  const root = path.resolve(values.root);
  const outDir = values.out ? path.resolve(values.out) : path.join(root, 'build', 'ci');
  let result;
  try {
    result = packageSource(root, outDir, { verify: !values['no-verify'] });
  } catch (error) {
    console.log(`FAIL ${error.message}`);
    return 1;
  }
  for (const problem of result.problems) console.log(`FAIL ${problem}`);
  if (result.problems.length) {
    console.log(`FAILED: ${result.problems.length} archive problem(s)`);
    return 1;
  }
  const size = statSync(result.target).size;
  console.log(
    `OK: ${path.basename(result.target)}: ${result.count} files, ${formatBytes(size)} bytes, sha256 ${sha256(readFileSync(result.target))}`
  );
  return 0;
}

if (process.argv[1] && path.resolve(process.argv[1]) === path.resolve(fileURLToPath(import.meta.url))) {
  process.exitCode = main();
}

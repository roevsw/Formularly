#!/usr/bin/env node
// Package the native Formularly application for one platform.
//
// The archive carries the compiled `formularly` and `formularly-window`
// binaries next to the files the application serves at runtime: the web app and JavaScript engine
// (app/), the Office add-ins (office/), the bundled data (data/), the
// examples and documentation. Archives are deterministic: sorted entries,
// fixed timestamps and executable bits preserved.
//
// Usage:
//   node scripts/ci/package_native.mjs --platform linux --arch x64
//   node scripts/ci/package_native.mjs --platform win --arch x64 --out dist/native
//   node scripts/ci/package_native.mjs --platform mac --arch arm64 --dry-run
import { existsSync, mkdirSync, readFileSync, statSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { parseArgs } from 'node:util';
import { fileURLToPath } from 'node:url';
import { ROOT, canonicalVersion, formatBytes, sha256, walkFiles } from './common.mjs';
import { writeZip } from './zip.mjs';

export const PLATFORMS = ['linux', 'win', 'mac'];
export const ARCHES = ['x64', 'arm64'];
const RUNTIME_DIRS = ['app', 'office', 'data', 'examples', 'docs'];
const RUNTIME_FILES = ['README.md', 'LICENSE', 'THIRD_PARTY_NOTICES.md'];
const SKIP_NAMES = new Set(['.DS_Store', 'Thumbs.db', '__pycache__']);

function keep(rel) {
  const parts = rel.split('/');
  if (parts.some((part) => SKIP_NAMES.has(part) || part === 'node_modules' || part === '.work' || (part.startsWith('.') && part !== '.'))) {
    return false;
  }
  return !/\.(pyc|pyo)$/i.test(rel);
}

/** Return the archive entries [{name, source, executable}] for one platform. */
export function collectNativeEntries(root, platform) {
  const entries = [];
  const binaryName = platform === 'win' ? 'formularly.exe' : 'formularly';
  const windowBinaryName = platform === 'win' ? 'formularly-window.exe' : 'formularly-window';
  entries.push({ name: binaryName, source: null, kind: 'app', executable: true });
  entries.push({ name: windowBinaryName, source: null, kind: 'window', executable: true });
  for (const dir of RUNTIME_DIRS) {
    const folder = path.join(root, dir);
    if (!existsSync(folder)) continue;
    for (const rel of walkFiles(folder, { skipDirs: ['.work', 'node_modules', '__pycache__'], skipHidden: true })) {
      if (!keep(rel)) continue;
      entries.push({ name: `${dir}/${rel}`, source: path.join(folder, rel), executable: /\.(sh|command)$/i.test(rel) });
    }
  }
  for (const rel of RUNTIME_FILES) {
    const file = path.join(root, rel);
    if (existsSync(file)) entries.push({ name: rel, source: file, executable: false });
  }
  entries.sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0));
  return entries;
}

export function packageNative(root, options = {}) {
  const platform = options.platform;
  const arch = options.arch;
  if (!PLATFORMS.includes(platform)) throw new Error(`--platform must be one of ${PLATFORMS.join(', ')}`);
  if (!ARCHES.includes(arch)) throw new Error(`--arch must be one of ${ARCHES.join(', ')}`);
  const resolved = path.resolve(root);
  const version = canonicalVersion(resolved);
  const binary = options.binary
    ? path.resolve(options.binary)
    : path.join(resolved, 'target', 'release', platform === 'win' ? 'formularly.exe' : 'formularly');
  const windowBinary = options.windowBinary
    ? path.resolve(options.windowBinary)
    : path.join(resolved, 'target', 'release', platform === 'win' ? 'formularly-window.exe' : 'formularly-window');
  const outDir = options.out ? path.resolve(options.out) : path.join(resolved, 'dist', 'native');
  const name = `Formularly-${version}-${platform}-${arch}.zip`;
  const entries = collectNativeEntries(resolved, platform);
  if (options.dryRun) {
    console.log(`archive: ${name}`);
    console.log(`binary:  ${binary}`);
    console.log(`window:  ${windowBinary}`);
    console.log(`files:   ${entries.length}`);
    for (const entry of entries.slice(0, 12)) console.log(`  ${entry.name}`);
    if (entries.length > 12) console.log(`  ... ${entries.length - 12} more`);
    console.log('OK: dry run, archive not written');
    return { name, count: entries.length, written: false };
  }
  if (!existsSync(binary)) {
    throw new Error(`release binary not found: ${binary} (run cargo build --release --workspace first)`);
  }
  if (!existsSync(windowBinary)) {
    throw new Error(`release window binary not found: ${windowBinary} (run cargo build --release --workspace first)`);
  }
  const records = entries.map((entry) => {
    if (entry.source === null) {
      return { name: entry.name, data: readFileSync(entry.kind === 'window' ? windowBinary : binary), executable: true };
    }
    const executable = entry.executable || Boolean(statSync(entry.source).mode & 0o111 && platform !== 'win');
    return { name: entry.name, data: readFileSync(entry.source), executable };
  });
  mkdirSync(outDir, { recursive: true });
  const target = path.join(outDir, name);
  const buffer = writeZip(records);
  writeFileSync(target, buffer);
  console.log(
    `OK: ${name}: ${records.length} files, ${formatBytes(buffer.length)} bytes, sha256 ${sha256(buffer)}`
  );
  return { name, count: records.length, written: true, target };
}

export function main(argv = process.argv.slice(2)) {
  const { values } = parseArgs({
    args: argv,
    options: {
      root: { type: 'string', default: ROOT },
      platform: { type: 'string', default: '' },
      arch: { type: 'string', default: 'x64' },
      binary: { type: 'string', default: '' },
      'window-binary': { type: 'string', default: '' },
      out: { type: 'string', default: '' },
      'dry-run': { type: 'boolean', default: false },
      help: { type: 'boolean', default: false },
    },
  });
  if (values.help || !values.platform) {
    console.log('Usage: node scripts/ci/package_native.mjs --platform linux|win|mac [--arch x64|arm64] [--root DIR] [--binary FILE] [--window-binary FILE] [--out DIR] [--dry-run]');
    return values.help ? 0 : 2;
  }
  try {
    packageNative(values.root, {
      platform: values.platform,
      arch: values.arch,
      binary: values.binary,
      windowBinary: values['window-binary'],
      out: values.out,
      dryRun: values['dry-run'],
    });
    return 0;
  } catch (error) {
    console.log(`FAIL ${error.message}`);
    return 1;
  }
}

if (process.argv[1] && path.resolve(process.argv[1]) === path.resolve(fileURLToPath(import.meta.url))) {
  process.exitCode = main();
}

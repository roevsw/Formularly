#!/usr/bin/env node
// Write checksums and a manifest for a directory of release artifacts.
//
// Every recognised artifact gets its SHA-256 recorded in SHA256SUMS.txt
// (sha256sum format) and in release-manifest.json. Desktop packages are
// additionally checked against the size target: 50 MB by default, using
// decimal megabytes (50,000,000 bytes). Pass --all-desktop for a directory
// that only holds desktop packages, as produced in the package jobs;
// otherwise desktop packages are recognised by file suffix and by the
// -mac-/ -win-/ -linux- platform segment of their names.
import { mkdirSync, statSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { parseArgs } from 'node:util';
import { fileURLToPath } from 'node:url';
import { ROOT, canonicalVersion, sha256File, walkFiles } from './common.mjs';

export const SUFFIXES = [
  '.appimage', '.deb', '.rpm', '.exe', '.msi', '.dmg', '.pkg',
  '.zip', '.tar.gz', '.tgz', '.tar.xz', '.whl', '.oxt',
];
const GENERATED = new Set(['SHA256SUMS.txt', 'release-manifest.json']);
const DESKTOP_PLATFORM_SEGMENTS = ['-mac-', '-win-', '-linux-'];

export function isArtifact(name) {
  const lowered = name.toLowerCase();
  return SUFFIXES.some((suffix) => lowered.endsWith(suffix));
}

export function isDesktop(name) {
  const lowered = name.toLowerCase();
  if (/\.(appimage|deb|rpm|exe|msi|dmg|pkg)$/.test(lowered)) return true;
  if (lowered.endsWith('.zip') && DESKTOP_PLATFORM_SEGMENTS.some((segment) => lowered.includes(segment))) return true;
  return false;
}

export function scan(directory, options = {}) {
  const allDesktop = Boolean(options.allDesktop);
  const maxMb = options.maxMb === undefined ? 50 : Number(options.maxMb);
  const limitBytes = Math.floor(maxMb * 1000 * 1000);
  const entries = [];
  const skipped = [];
  const violations = [];
  const files = [];
  const walk = (dir, rel) => {
    for (const name of walkFiles(dir).sort()) {
      files.push(rel ? `${rel}/${name}` : name);
    }
  };
  walk(directory, '');
  for (const relative of files.sort()) {
    const name = path.basename(relative);
    if (GENERATED.has(name) || name.startsWith('.')) continue;
    const absolute = path.join(directory, relative);
    if (!statSync(absolute).isFile()) continue;
    if (!isArtifact(name)) {
      skipped.push(relative);
      continue;
    }
    const size = statSync(absolute).size;
    const desktop = allDesktop ? true : isDesktop(name);
    const entry = { name: relative, size, sha256: sha256File(absolute), desktop };
    entries.push(entry);
    if (desktop) {
      if (size === 0) violations.push(`${entry.name}: empty desktop package`);
      else if (size > limitBytes) {
        violations.push(`${entry.name}: ${size.toLocaleString('en-US')} bytes exceeds ${maxMb} MB (${limitBytes.toLocaleString('en-US')} bytes)`);
      }
    }
  }
  return { entries, skipped, violations };
}

export function writeOutputs(directory, outDir, entries, maxMb, version) {
  mkdirSync(outDir, { recursive: true });
  const sumsLines = entries.map((entry) => `${entry.sha256}  ${entry.name}`);
  const sumsPath = path.join(outDir, 'SHA256SUMS.txt');
  writeFileSync(sumsPath, `${sumsLines.join('\n')}${sumsLines.length ? '\n' : ''}`, 'utf8');
  const manifest = {
    product: 'Formularly',
    version,
    limit_bytes: Math.floor(Number(maxMb) * 1000 * 1000),
    files: entries,
    count: entries.length,
    total_bytes: entries.reduce((total, entry) => total + entry.size, 0),
    desktop_bytes: entries.filter((entry) => entry.desktop).reduce((total, entry) => total + entry.size, 0),
  };
  const manifestPath = path.join(outDir, 'release-manifest.json');
  writeFileSync(manifestPath, `${JSON.stringify(manifest, null, 2)}\n`, 'utf8');
  return [sumsPath, manifestPath];
}

export function main(argv = process.argv.slice(2)) {
  const { values } = parseArgs({
    args: argv,
    options: {
      dir: { type: 'string' },
      out: { type: 'string', default: '' },
      root: { type: 'string', default: ROOT },
      'max-desktop-mb': { type: 'string', default: '50' },
      'all-desktop': { type: 'boolean', default: false },
      'no-write': { type: 'boolean', default: false },
      help: { type: 'boolean', default: false },
    },
  });
  if (values.help || !values.dir) {
    console.log('Usage: node scripts/ci/release_manifest.mjs --dir DIR [--out DIR] [--root DIR] [--max-desktop-mb N] [--all-desktop] [--no-write]');
    return values.help ? 0 : 2;
  }
  const directory = path.resolve(values.dir);
  let version = '';
  try {
    version = canonicalVersion(path.resolve(values.root));
  } catch {
    version = '';
  }
  const outDir = values.out ? path.resolve(values.out) : directory;
  const maxMb = Number(values['max-desktop-mb']);
  const { entries, skipped, violations } = scan(directory, { allDesktop: values['all-desktop'], maxMb });
  if (!entries.length) {
    console.log(`FAIL no release artifacts found in ${directory}`);
    return 1;
  }
  const width = Math.max(...entries.map((entry) => entry.name.length));
  for (const entry of entries) {
    const marker = entry.desktop ? 'desktop' : 'other  ';
    console.log(`${entry.name.padEnd(width)}  ${String(entry.size.toLocaleString('en-US')).padStart(12)} bytes  ${entry.sha256.slice(0, 16)}  ${marker}`);
  }
  for (const name of skipped) console.log(`skipped (not a release artifact): ${name}`);
  if (!values['no-write']) {
    const [sumsPath, manifestPath] = writeOutputs(directory, outDir, entries, maxMb, version);
    console.log(`wrote ${sumsPath}`);
    console.log(`wrote ${manifestPath}`);
  }
  for (const violation of violations) console.log(`FAIL ${violation}`);
  if (violations.length) {
    console.log(`FAILED: ${violations.length} desktop package size problem(s)`);
    return 1;
  }
  const desktopCount = entries.filter((entry) => entry.desktop).length;
  const total = entries.reduce((sum, entry) => sum + entry.size, 0);
  console.log(`OK: ${entries.length} artifacts (${desktopCount} desktop), ${total.toLocaleString('en-US')} bytes total; desktop packages within ${maxMb} MB`);
  return 0;
}

if (process.argv[1] && path.resolve(process.argv[1]) === path.resolve(fileURLToPath(import.meta.url))) {
  process.exitCode = main();
}

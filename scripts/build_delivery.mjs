#!/usr/bin/env node
// Build the Formularly delivery archive.
//
//   node scripts/build_delivery.mjs
//   node scripts/build_delivery.mjs --out release/formularly-v0.4.1.0.zip
//
// The archive holds the project folder `Formularly/` with the project tree
// (no build output, caches, installed packages, working folders or change
// notes) and `CHANGES-<version>.md` at the archive root. Entries are sorted,
// carry a fixed timestamp and fixed Unix permission bits, so the same tree
// produces the same archive bytes. Run scripts/verify_delivery.mjs afterwards
// to check the archive and run its checks from a clean extraction.

import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { buildZip, formatBytes, parseZip } from './zipkit.mjs';
import {
  PRODUCT_FOLDER,
  REQUIRED_FILES,
  directoryExclusionReason,
  expectedMode,
  fileExclusionReason,
  isKnownTopLevel,
} from './delivery_rules.mjs';

const SCRIPT_PATH = fileURLToPath(import.meta.url);
const DEFAULT_ROOT = path.resolve(path.dirname(SCRIPT_PATH), '..');
const VERSION_PATTERN = /^\d+\.\d+\.\d+\.\d+$/;

function usage() {
  return `Usage: node scripts/build_delivery.mjs [options]

Builds a deterministic delivery zip with ${PRODUCT_FOLDER}/ and
CHANGES-<version>.md at the archive root.

Options:
  --root <dir>              project root (default: the repository containing this script)
  --out <file>              archive path (default: <root>/build/delivery/formularly-v<version>.zip)
  --changelog <file>        change notes file (default: <root>/CHANGES-<version>.md)
  --version <x.y.z.w>       product version (default: read from the project)
  --include-top <name>      extra top-level project entry to pack (repeatable)
  --store                   store entries uncompressed (fully independent of zlib)
  --allow-version-mismatch  build even when manifests disagree on the version
  --json <file>             write a machine-readable summary
  --quiet                   print only the summary lines
  --help                    show this help
`;
}

function parseArgs(argv) {
  const options = {
    root: DEFAULT_ROOT,
    out: null,
    changelog: null,
    version: null,
    includeTop: [],
    store: false,
    allowVersionMismatch: false,
    json: null,
    quiet: false,
    help: false,
  };
  const take = (index, flag) => {
    if (index + 1 >= argv.length) throw new Error(`missing value for ${flag}`);
    return argv[index + 1];
  };
  for (let index = 0; index < argv.length; index += 1) {
    const arg = argv[index];
    switch (arg) {
      case '--root': options.root = path.resolve(take(index, arg)); index += 1; break;
      case '--out': options.out = path.resolve(take(index, arg)); index += 1; break;
      case '--changelog': options.changelog = path.resolve(take(index, arg)); index += 1; break;
      case '--version': options.version = take(index, arg); index += 1; break;
      case '--include-top': options.includeTop.push(take(index, arg)); index += 1; break;
      case '--json': options.json = path.resolve(take(index, arg)); index += 1; break;
      case '--store': options.store = true; break;
      case '--allow-version-mismatch': options.allowVersionMismatch = true; break;
      case '--quiet': options.quiet = true; break;
      case '--help': case '-h': options.help = true; break;
      default: throw new Error(`unknown option: ${arg}`);
    }
  }
  return options;
}

function readTextFile(file) {
  return fs.readFileSync(file, 'utf8');
}

function matchFirst(text, regex) {
  const match = regex.exec(text);
  return match ? match[1] : null;
}

/**
 * Read every product version published in the project. Missing files are
 * ignored so the builder works while parts of the tree change language.
 */
export function readVersionSources(root) {
  const sources = [];
  const add = (label, file, extractor) => {
    const full = path.join(root, file);
    if (!fs.existsSync(full)) return;
    const text = readTextFile(full);
    const value = extractor(text);
    if (value) sources.push({ label, file, version: value });
  };
  add('package.json', 'package.json', (text) => {
    try { return JSON.parse(text).version ?? null; } catch { return null; }
  });
  add('desktop/package.json', 'desktop/package.json', (text) => {
    try { return JSON.parse(text).version ?? null; } catch { return null; }
  });
  add('pyproject.toml', 'pyproject.toml', (text) => matchFirst(text, /^version\s*=\s*["']([^"']+)["']/m));
  add('equation_editor/__init__.py', 'equation_editor/__init__.py', (text) =>
    matchFirst(text, /^__version__\s*=\s*['"]([^'"]+)['"]/m));
  add('native/crates/formularly-core/src/lib.rs', 'native/crates/formularly-core/src/lib.rs', (text) =>
    matchFirst(text, /PRODUCT_VERSION\s*:\s*&str\s*=\s*"([^"]+)"/));
  add('Cargo.toml', 'Cargo.toml', (text) => {
    const block = /\[workspace\.package\]([\s\S]*?)(?:\n\[|$)/.exec(text);
    return block ? matchFirst(block[1], /^version\s*=\s*"([^"]+)"/m) : null;
  });
  return sources;
}

function expectedVersionFor(source, version) {
  if (source.file === 'Cargo.toml' && VERSION_PATTERN.test(version)) {
    return version.split('.').slice(0, 3).join('.');
  }
  return version;
}

/**
 * Compare the version sources with the chosen product version.
 * Returns { version, mismatches, sources }.
 */
export function resolveVersion(root, requested) {
  const sources = readVersionSources(root);
  let version = requested;
  if (!version) {
    const product = sources.find((source) => VERSION_PATTERN.test(source.version));
    if (!product) {
      throw new Error('cannot determine the product version; pass --version x.y.z.w');
    }
    version = product.version;
  }
  if (!VERSION_PATTERN.test(version)) {
    throw new Error(`invalid product version ${JSON.stringify(version)}; expected four numeric parts`);
  }
  const mismatches = [];
  for (const source of sources) {
    const expected = expectedVersionFor(source, version);
    if (source.version !== expected) {
      mismatches.push({ ...source, expected });
    }
  }
  return { version, sources, mismatches };
}

function collectFiles(root, includeTop) {
  const allowedTop = new Set(includeTop);
  const files = [];
  const skippedTop = new Set();
  const skippedLinks = [];
  const visit = (relDir) => {
    const absolute = relDir ? path.join(root, ...relDir.split('/')) : root;
    const entries = fs.readdirSync(absolute, { withFileTypes: true });
    entries.sort((left, right) => (left.name < right.name ? -1 : left.name > right.name ? 1 : 0));
    for (const entry of entries) {
      const rel = relDir ? `${relDir}/${entry.name}` : entry.name;
      const top = rel.split('/')[0];
      if (!isKnownTopLevel(top) && !allowedTop.has(top)) {
        if (!(rel === top && /^CHANGES-.*\.md$/.test(top))) skippedTop.add(top);
        continue;
      }
      if (entry.isSymbolicLink()) {
        skippedLinks.push(rel);
        continue;
      }
      if (entry.isDirectory()) {
        if (!directoryExclusionReason(rel)) visit(rel);
        continue;
      }
      if (!entry.isFile()) continue;
      if (fileExclusionReason(rel)) continue;
      files.push(rel);
    }
  };
  visit('');
  files.sort((left, right) => Buffer.compare(Buffer.from(left, 'utf8'), Buffer.from(right, 'utf8')));
  return { files, skippedTop: [...skippedTop].sort(), skippedLinks: skippedLinks.sort() };
}

function sha256(buffer) {
  return crypto.createHash('sha256').update(buffer).digest('hex');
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
  const root = options.root;
  if (!fs.existsSync(root) || !fs.statSync(root).isDirectory()) {
    process.stderr.write(`error: project root is not a directory: ${root}\n`);
    return 2;
  }

  let resolved;
  try {
    resolved = resolveVersion(root, options.version);
  } catch (error) {
    process.stderr.write(`error: ${error.message}\n`);
    return 2;
  }
  const { version, sources, mismatches } = resolved;
  if (mismatches.length > 0) {
    const lines = mismatches.map((item) => `  ${item.file}: ${item.version} (expected ${item.expected})`);
    if (!options.allowVersionMismatch) {
      process.stderr.write(`error: version metadata disagrees with ${version}:\n${lines.join('\n')}\n`);
      process.stderr.write('Pass --allow-version-mismatch to build the archive anyway.\n');
      return 1;
    }
    process.stderr.write(`warning: version metadata disagrees with ${version}:\n${lines.join('\n')}\n`);
  }

  const changelogName = `CHANGES-${version}.md`;
  const changelogPath = options.changelog ?? path.join(root, changelogName);
  if (!fs.existsSync(changelogPath) || !fs.statSync(changelogPath).isFile()) {
    process.stderr.write(`error: change notes not found: ${changelogPath}\n`);
    process.stderr.write(`Create ${changelogName} or pass --changelog <file>.\n`);
    return 2;
  }
  if (path.basename(changelogPath) !== changelogName) {
    process.stderr.write(`error: change notes must be named ${changelogName}, got ${path.basename(changelogPath)}\n`);
    return 2;
  }

  const { files, skippedTop, skippedLinks } = collectFiles(root, options.includeTop);
  const entries = [];
  for (const rel of files) {
    const absolute = path.join(root, ...rel.split('/'));
    const data = fs.readFileSync(absolute);
    entries.push({
      name: `${PRODUCT_FOLDER}/${rel}`,
      data,
      mode: expectedMode(rel, data),
    });
  }
  entries.push({
    name: changelogName,
    data: fs.readFileSync(changelogPath),
    mode: 0o644,
  });

  const missing = REQUIRED_FILES.filter((rel) => !files.includes(rel));
  if (missing.length > 0) {
    process.stderr.write(`error: required project files are missing:\n${missing.map((rel) => `  ${rel}`).join('\n')}\n`);
    return 1;
  }

  const out = options.out ?? path.join(root, 'build', 'delivery', `formularly-v${version}.zip`);
  fs.mkdirSync(path.dirname(out), { recursive: true });
  const archive = buildZip(entries, { store: options.store });

  // Read the finished archive back before writing it to disk.
  const parsed = parseZip(archive);
  if (parsed.entries.length !== entries.length) {
    process.stderr.write('error: internal check failed: entry count changed while building the archive\n');
    return 1;
  }

  const temporary = `${out}.tmp-${process.pid}`;
  fs.writeFileSync(temporary, archive);
  fs.renameSync(temporary, out);

  const summary = {
    archive: out,
    version,
    files: files.length,
    entries: entries.length,
    bytes: archive.length,
    uncompressedBytes: entries.reduce((total, entry) => total + entry.data.length, 0),
    sha256: sha256(archive),
    store: options.store,
    versionSources: sources,
    skippedTopLevel: skippedTop,
    skippedSymlinks: skippedLinks,
  };
  if (options.json) {
    fs.mkdirSync(path.dirname(options.json), { recursive: true });
    fs.writeFileSync(options.json, `${JSON.stringify(summary, null, 2)}\n`);
  }
  if (skippedLinks.length > 0 && !options.quiet) {
    process.stderr.write(`warning: skipped symbolic links: ${skippedLinks.join(', ')}\n`);
  }
  if (!options.quiet && skippedTop.length > 0) {
    process.stderr.write(`note: top-level entries not packed: ${skippedTop.join(', ')}\n`);
  }
  process.stdout.write(`archive: ${out}\n`);
  process.stdout.write(`version: ${version}\n`);
  process.stdout.write(`files: ${files.length} project files, ${entries.length} entries\n`);
  process.stdout.write(`size: ${archive.length} bytes (${formatBytes(archive.length)}), ${summary.uncompressedBytes} bytes uncompressed\n`);
  process.stdout.write(`sha256: ${summary.sha256}\n`);
  return 0;
}

if (process.argv[1] && path.resolve(process.argv[1]) === SCRIPT_PATH) {
  process.exitCode = main(process.argv.slice(2));
}

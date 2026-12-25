#!/usr/bin/env node
/**
 * Source-tree hygiene audit for Formularly.
 *
 * Checks that build outputs, caches, temporary files and editor residue are
 * absent from the tree, that resources kept in version control are not
 * accidentally ignored, that text files are UTF-8 and that no file carries a
 * machine-specific absolute path. With --fix the generated residue is removed
 * and the summary reports how much space was freed.
 *
 * Usage:
 *   node scripts/ci/audit_tree.mjs [--root DIR] [--fix] [--fix-tmp] [--strict]
 *                                  [--json] [--include-vcs] [--skip a,b,c]
 *
 * Exit status: 0 when no failure is found, 1 otherwise, 2 on bad arguments.
 * The .git folder is skipped by default; pass --include-vcs to report it.
 */
import fs from 'node:fs';
import path from 'node:path';
import process from 'node:process';
import { fileURLToPath } from 'node:url';

const SCRIPT_DIR = path.dirname(fileURLToPath(import.meta.url));
const DEFAULT_ROOT = path.resolve(SCRIPT_DIR, '..', '..');

const CACHE_DIRS = new Set([
  '.cache', '.cargo-target', '.git', '.hg', '.mypy_cache', '.next', '.nox',
  '.nyc_output', '.parcel-cache', '.pytest_cache', '.ruff_cache',
  '.svn', '.tmp', '.tox', '.turbo', '.venv', '.work', '__MACOSX',
  '__pycache__', 'coverage', 'htmlcov', 'node_modules', 'venv',
]);

const BUILD_OUTPUT_PREFIXES = [
  'build',
  'release',
  'dist/desktop',
];

// Directory names that are build output wherever they appear.
const BUILD_OUTPUT_NAMES = new Set(['target', 'vendor']);

// Generated icon resources are intentionally kept in version control.
const TRACKED_BUILD_DIRS = new Set([
  'desktop/build',
  'assets/generated/desktop/build',
]);

const TOP_LEVEL_ALLOWED_DOT = new Set([
  '.config', '.editorconfig', '.gitattributes', '.github', '.gitignore',
  '.gitmodules', '.mailmap', '.well-known',
]);

const JUNK_NAMES = new Set(['.DS_Store', 'Thumbs.db', 'desktop.ini', '.env']);
const JUNK_SUFFIXES = [
  '.bak', '.coverage', '.log', '.orig', '.pyc', '.pyo', '.rej', '.swo',
  '.swp', '.tmp',
];

const BINARY_SUFFIXES = new Set([
  '.bmp', '.docx', '.dylib', '.eot', '.gif', '.gz', '.icns', '.ico', '.jpeg',
  '.jpg', '.otf', '.pdf', '.png', '.pptx', '.pyc', '.pyo', '.tar', '.tgz',
  '.ttf', '.webp', '.woff', '.woff2', '.xlsx', '.zip',
]);

const HOME_PATTERNS = [
  { re: /\/home\/([A-Za-z0-9._-]+)\//g, label: 'home directory path' },
  { re: /\/Users\/([A-Za-z0-9._-]+)\//g, label: 'macOS home directory path' },
  { re: /[A-Za-z]:\\\\Users\\\\([^\\\s"'<>]+)\\\\/g, label: 'Windows user directory path' },
  { re: /[A-Za-z]:\/Users\/([^/\s"'<>]+)\//g, label: 'Windows user directory path' },
  { re: /\/workspace\/([A-Za-z0-9_.-]+)/g, label: 'workspace path' },
];

const PLACEHOLDER_NAMES = new Set([
  'ada', 'alice', 'bob', 'default', 'example', 'jane', 'jane doe', 'me',
  'public', 'someone', 'u', 'user', 'username', 'you', 'yourname',
]);

const REQUIRED_IGNORES = [
  'node_modules/x',
  '.venv/x',
  'venv/x',
  '__pycache__/x.pyc',
  'app/__pycache__/x.pyc',
  'x.pyc',
  'x.pyo',
  '.pytest_cache/x',
  '.mypy_cache/x',
  '.ruff_cache/x',
  '.coverage',
  'htmlcov/x',
  'coverage/x',
  'widget.egg-info/x',
  '.work/x',
  '.tmp/x',
  '.cargo-target/x',
  'build/x',
  'release/x',
  'dist/desktop/x',
  'vendor/x',
  'vendor/wheelhouse/x',
  'target/x',
  'native/target/debug/formularly',
  'x.orig',
  'x.rej',
  'x.swp',
  'x.swo',
  'x.log',
  '.DS_Store',
  'Thumbs.db',
  'desktop.ini',
  '.env',
];

const KEPT_PATHS = [
  '.gitignore',
  'README.md',
  'LICENSE',
  'desktop/build/icon.png',
  'desktop/build/icon.ico',
  'assets/generated/desktop/build/icon.png',
  'dist/formularly-word-addin.zip',
  'dist/formularly-libreoffice.oxt',
  'examples/quadratic-formula.docx',
  'native/crates/formularly-core/src/lib.rs',
  'app/js/core/latex.js',
  'office/word-addin/manifest.xml',
  'scripts/build_dist.py',
  'scripts/ci/audit_tree.mjs',
  'tests/js/core.test.mjs',
];

function parseArgs(argv) {
  const options = {
    root: DEFAULT_ROOT, fix: false, fixTmp: false, strict: false,
    json: false, includeVcs: false, skip: [],
  };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === '--fix') options.fix = true;
    else if (arg === '--fix-tmp') options.fixTmp = true;
    else if (arg === '--strict') options.strict = true;
    else if (arg === '--json') options.json = true;
    else if (arg === '--include-vcs') options.includeVcs = true;
    else if (arg === '--root') {
      if (i + 1 >= argv.length) return { error: '--root needs a directory' };
      options.root = path.resolve(argv[(i += 1)]);
    } else if (arg === '--skip') {
      if (i + 1 >= argv.length) return { error: '--skip needs a comma-separated list' };
      options.skip = argv[(i += 1)].split(',').map((name) => name.trim()).filter(Boolean);
    } else if (arg === '--help' || arg === '-h') {
      options.help = true;
    } else {
      return { error: `unknown argument: ${arg}` };
    }
  }
  return options;
}

function isUnderAny(rel, prefixes) {
  for (const prefix of prefixes) {
    if (rel === prefix || rel.startsWith(`${prefix}/`)) return true;
  }
  return false;
}

function escapeRegExp(text) {
  return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function globToRegExp(glob) {
  let out = '^';
  for (let i = 0; i < glob.length; i += 1) {
    const ch = glob[i];
    if (ch === '*') {
      if (glob[i + 1] === '*') {
        if (glob[i + 2] === '/') {
          out += '(?:.*/)?';
          i += 2;
        } else {
          out += '.*';
          i += 1;
        }
      } else {
        out += '[^/]*';
      }
    } else if (ch === '?') {
      out += '[^/]';
    } else if (ch === '[') {
      const end = glob.indexOf(']', i + 1);
      if (end === -1) out += '\\[';
      else {
        let body = glob.slice(i + 1, end);
        if (body.startsWith('!')) body = `^${body.slice(1)}`;
        out += `[${body}]`;
        i = end;
      }
    } else {
      out += escapeRegExp(ch);
    }
  }
  out += '$';
  return new RegExp(out);
}

function parseIgnoreFile(text) {
  const rules = [];
  for (const rawLine of text.split(/\r?\n/)) {
    let line = rawLine.replace(/\s+$/, '');
    if (!line || line.startsWith('#')) continue;
    let negated = false;
    if (line.startsWith('!')) {
      negated = true;
      line = line.slice(1);
    }
    let dirOnly = false;
    if (line.endsWith('/')) {
      dirOnly = true;
      line = line.slice(0, -1);
    }
    let anchored = line.includes('/');
    if (line.startsWith('/')) {
      line = line.slice(1);
      anchored = true;
    }
    if (!line) continue;
    rules.push({
      negated, dirOnly, anchored, source: rawLine.trim(),
      regex: globToRegExp(line),
    });
  }
  return rules;
}

function ruleMatches(rule, rel, isDir) {
  if (rule.dirOnly && !isDir) return false;
  if (rule.anchored) return rule.regex.test(rel);
  const base = rel.slice(rel.lastIndexOf('/') + 1);
  return rule.regex.test(base);
}

function isIgnored(rules, rel, isDir) {
  const parts = rel.split('/');
  const candidates = [];
  for (let i = 0; i < parts.length - 1; i += 1) {
    candidates.push({ path: parts.slice(0, i + 1).join('/'), isDir: true });
  }
  candidates.push({ path: rel, isDir });
  let ignored = false;
  for (const candidate of candidates) {
    for (const rule of rules) {
      if (ruleMatches(rule, candidate.path, candidate.isDir)) {
        ignored = !rule.negated;
      }
    }
  }
  return ignored;
}

function walk(root, options) {
  const skipTop = new Set(options.skip);
  if (!options.includeVcs) skipTop.add('.git');
  const dirs = [];
  const files = [];
  const symlinks = [];
  const stack = [{ abs: root, rel: '' }];
  while (stack.length) {
    const current = stack.pop();
    let entries;
    try {
      entries = fs.readdirSync(current.abs, { withFileTypes: true });
    } catch {
      continue;
    }
    entries.sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0));
    for (const entry of entries) {
      const rel = current.rel ? `${current.rel}/${entry.name}` : entry.name;
      const abs = path.join(current.abs, entry.name);
      if (!current.rel && skipTop.has(entry.name)) continue;
      if (entry.isSymbolicLink()) {
        symlinks.push({ rel, abs });
      } else if (entry.isDirectory()) {
        dirs.push(rel);
        if (entry.name === '.git' || entry.name === '.hg' || entry.name === '.svn') continue;
        if (cacheReason(rel) || buildOutputReason(rel)) continue;
        stack.push({ abs, rel });
      } else if (entry.isFile()) {
        files.push(rel);
      }
    }
  }
  dirs.sort();
  files.sort();
  symlinks.sort((a, b) => (a.rel < b.rel ? -1 : 1));
  return { dirs, files, symlinks };
}

function buildOutputReason(rel) {
  if (isUnderAny(rel, [...TRACKED_BUILD_DIRS])) return null;
  if (isUnderAny(rel, BUILD_OUTPUT_PREFIXES)) return 'build output';
  for (const part of rel.split('/')) {
    if (BUILD_OUTPUT_NAMES.has(part)) return 'build output';
  }
  return null;
}

const ALLOWED_HIDDEN_DIRS = new Set(['.github', '.config', '.well-known']);

function cacheReason(rel) {
  for (const part of rel.split('/')) {
    if (CACHE_DIRS.has(part)) return `cache directory ${part}`;
    if (part.startsWith('.') && !ALLOWED_HIDDEN_DIRS.has(part)) return `hidden directory ${part}`;
    if (part.endsWith('.egg-info')) return 'build metadata directory';
  }
  return null;
}

function junkReason(name) {
  if (JUNK_NAMES.has(name)) return 'OS or environment file';
  const lower = name.toLowerCase();
  for (const suffix of JUNK_SUFFIXES) {
    if (lower.endsWith(suffix)) return `residue file ${suffix}`;
  }
  return null;
}

function sizeOf(abs) {
  try {
    return fs.statSync(abs).size;
  } catch {
    return 0;
  }
}

function formatBytes(bytes) {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(2)} MiB`;
  if (bytes >= 1024) return `${(bytes / 1024).toFixed(1)} KiB`;
  return `${bytes} B`;
}

function isProbablyBinary(rel, buffer) {
  const lower = rel.toLowerCase();
  for (const suffix of BINARY_SUFFIXES) {
    if (lower.endsWith(suffix)) return true;
  }
  return buffer.subarray(0, 8192).includes(0);
}

function preview(items, limit = 8) {
  const shown = items.slice(0, limit).join(', ');
  if (items.length <= limit) return shown;
  return `${shown} (+${items.length - limit} more)`;
}

function collapseDirs(dirs) {
  const sorted = [...new Set(dirs)].sort(
    (a, b) => a.split('/').length - b.split('/').length || (a < b ? -1 : 1),
  );
  const kept = [];
  for (const rel of sorted) {
    if (kept.some((parent) => rel === parent || rel.startsWith(`${parent}/`))) continue;
    kept.push(rel);
  }
  return kept;
}

function audit(root, options) {
  const findings = [];
  const add = (level, check, message) => findings.push({ level, check, message });
  if (!fs.existsSync(root) || !fs.statSync(root).isDirectory()) return { findings, stats: null };
  const { dirs, files, symlinks } = walk(root, options);
  const totalBytes = files.reduce((sum, rel) => sum + sizeOf(path.join(root, rel)), 0);

  const topLevel = new Map();
  for (const rel of files) {
    const top = rel.includes('/') ? rel.split('/')[0] : '.';
    topLevel.set(top, (topLevel.get(top) || 0) + 1);
  }
  const topSummary = [...topLevel.entries()].sort((a, b) => b[1] - a[1]);
  const largest = files
    .map((rel) => ({ rel, size: sizeOf(path.join(root, rel)) }))
    .sort((a, b) => b.size - a.size || (a.rel < b.rel ? -1 : 1))
    .slice(0, 15);

  const buildDirs = [];
  const cacheDirs = [];
  for (const rel of dirs) {
    if (isUnderAny(rel, [...TRACKED_BUILD_DIRS])) continue;
    if (buildOutputReason(rel)) {
      buildDirs.push(rel);
      continue;
    }
    if (cacheReason(rel)) cacheDirs.push(rel);
  }
  const buildTop = collapseDirs(buildDirs);
  const cacheTop = collapseDirs(cacheDirs);
  if (buildTop.length) {
    add('FAIL', 'tree.build_outputs', `${buildTop.length} build output director${buildTop.length === 1 ? 'y' : 'ies'}: ${preview(buildTop)}`);
  }
  if (cacheTop.length) {
    add('FAIL', 'tree.caches', `${cacheTop.length} cache or temporary director${cacheTop.length === 1 ? 'y' : 'ies'}: ${preview(cacheTop)}`);
  }

  const unexpectedTop = [];
  for (const rel of dirs) {
    if (rel.includes('/')) continue;
    if (!rel.startsWith('.') || TOP_LEVEL_ALLOWED_DOT.has(rel)) continue;
    if (buildOutputReason(rel) || cacheReason(rel)) continue;
    unexpectedTop.push(rel);
  }
  for (const rel of files) {
    if (rel.includes('/') || !rel.startsWith('.')) continue;
    if (!TOP_LEVEL_ALLOWED_DOT.has(rel)) unexpectedTop.push(rel);
  }
  if (unexpectedTop.length) {
    add('FAIL', 'tree.unexpected_top', `${unexpectedTop.length} unexpected top-level entr${unexpectedTop.length === 1 ? 'y' : 'ies'}: ${preview(unexpectedTop)}`);
  }

  const junk = [];
  for (const rel of files) {
    const base = rel.slice(rel.lastIndexOf('/') + 1);
    if (junkReason(base)) junk.push(rel);
  }
  if (junk.length) {
    add('FAIL', 'tree.residue_files', `${junk.length} residue file${junk.length === 1 ? '' : 's'}: ${preview(junk)}`);
  }

  if (symlinks.length) {
    const outside = symlinks.filter((item) => {
      try {
        const target = fs.readlinkSync(item.abs);
        return path.isAbsolute(target) || target.split(/[\\/]/).includes('..');
      } catch {
        return true;
      }
    });
    add('FAIL', 'tree.symlinks', `${symlinks.length} symbolic link${symlinks.length === 1 ? '' : 's'} (${outside.length} escaping the tree): ${preview(symlinks.map((item) => item.rel))}`);
  }

  const ignorePath = path.join(root, '.gitignore');
  if (!fs.existsSync(ignorePath)) {
    add('FAIL', 'ignore.rules', '.gitignore is missing');
  } else {
    const rules = parseIgnoreFile(fs.readFileSync(ignorePath, 'utf8'));
    const ignoredShipped = files.filter((rel) => {
      const base = rel.slice(rel.lastIndexOf('/') + 1);
      if (buildOutputReason(rel) || cacheReason(rel) || junkReason(base)) return false;
      return isIgnored(rules, rel, false);
    });
    if (ignoredShipped.length) {
      add('FAIL', 'ignore.tracked_files', `${ignoredShipped.length} source file${ignoredShipped.length === 1 ? ' is' : 's are'} matched by .gitignore: ${preview(ignoredShipped)}`);
    }
    const missingCoverage = REQUIRED_IGNORES.filter((sample) => !isIgnored(rules, sample, false));
    if (missingCoverage.length) {
      add('FAIL', 'ignore.coverage', `${missingCoverage.length} build/cache path${missingCoverage.length === 1 ? '' : 's'} not ignored: ${preview(missingCoverage)}`);
    }
    const wronglyIgnored = KEPT_PATHS.filter((sample) => isIgnored(rules, sample, false));
    if (wronglyIgnored.length) {
      add('FAIL', 'ignore.coverage', `${wronglyIgnored.length} source path${wronglyIgnored.length === 1 ? '' : 's'} wrongly ignored: ${preview(wronglyIgnored)}`);
    }
  }

  const leakOutside = [];
  const leakTests = [];
  let textFiles = 0;
  const nonUtf8 = [];
  const bom = [];
  let crlf = 0;
  for (const rel of files) {
    const abs = path.join(root, rel);
    let buffer;
    try {
      buffer = fs.readFileSync(abs);
    } catch {
      continue;
    }
    if (isProbablyBinary(rel, buffer)) continue;
    let text;
    try {
      text = new TextDecoder('utf-8', { fatal: true }).decode(buffer);
    } catch {
      nonUtf8.push(rel);
      continue;
    }
    textFiles += 1;
    if (buffer.length >= 3 && buffer[0] === 0xef && buffer[1] === 0xbb && buffer[2] === 0xbf) bom.push(rel);
    if (text.includes('\r\n')) crlf += 1;
    for (const pattern of HOME_PATTERNS) {
      pattern.re.lastIndex = 0;
      let match;
      while ((match = pattern.re.exec(text)) !== null) {
        const name = (match[1] || '').trim().replace(/^<|>$/g, '').toLowerCase();
        if (PLACEHOLDER_NAMES.has(name) || name.startsWith('%')) continue;
        const entry = { rel, match: match[0], label: pattern.label };
        if (rel.startsWith('tests/')) leakTests.push(entry);
        else leakOutside.push(entry);
        break;
      }
    }
  }
  if (nonUtf8.length) {
    add('FAIL', 'encoding.utf8', `${nonUtf8.length} text file${nonUtf8.length === 1 ? '' : 's'} not valid UTF-8: ${preview(nonUtf8)}`);
  }
  if (bom.length) {
    add('WARN', 'encoding.bom', `${bom.length} text file${bom.length === 1 ? '' : 's'} start with a byte-order mark: ${preview(bom)}`);
  }
  const dedupLeaks = (items) => {
    const seen = new Map();
    for (const item of items) {
      const key = `${item.rel}:${item.match}`;
      if (!seen.has(key)) seen.set(key, item);
    }
    return [...seen.values()];
  };
  const outsideUnique = dedupLeaks(leakOutside);
  if (outsideUnique.length) {
    const sample = outsideUnique.slice(0, 10).map((item) => `${item.rel} (${item.match})`);
    add('FAIL', 'paths.leaks', `${outsideUnique.length} machine-specific absolute path${outsideUnique.length === 1 ? '' : 's'}: ${preview(sample)}`);
  }

  if (process.platform !== 'win32') {
    const notExecutable = [];
    for (const rel of files) {
      const lower = rel.toLowerCase();
      let needsExec = lower.endsWith('.sh') || lower.endsWith('.command');
      if (!needsExec && !path.basename(rel).includes('.')) {
        try {
          const head = fs.readFileSync(path.join(root, rel)).subarray(0, 2);
          needsExec = head[0] === 0x23 && head[1] === 0x21;
        } catch {
          needsExec = false;
        }
      }
      if (needsExec) {
        try {
          if (!(fs.statSync(path.join(root, rel)).mode & 0o111)) notExecutable.push(rel);
        } catch {
          notExecutable.push(rel);
        }
      }
    }
    if (notExecutable.length) {
      add('FAIL', 'permissions.executable', `${notExecutable.length} shell launcher${notExecutable.length === 1 ? '' : 's'} without an executable bit: ${preview(notExecutable)}`);
    }
  }

  const failed = findings.filter((item) => item.level === 'FAIL').length;
  const warned = findings.filter((item) => item.level === 'WARN').length;
  const stats = {
    files: files.length,
    directories: dirs.length,
    bytes: totalBytes,
    textFiles,
    topLevel: topSummary,
    largest,
    crlf,
    testPathExamples: dedupLeaks(leakTests).length,
    findings,
    failed,
    warned,
    clean: failed === 0 && (!options.strict || warned === 0),
  };
  return { findings, stats };
}

function directoryBytes(abs) {
  let total = 0;
  try {
    const stat = fs.lstatSync(abs);
    if (stat.isSymbolicLink()) return stat.size;
    if (!stat.isDirectory()) return stat.size;
    for (const entry of fs.readdirSync(abs, { withFileTypes: true })) {
      total += directoryBytes(path.join(abs, entry.name));
    }
  } catch {
    return total;
  }
  return total;
}

function removeGenerated(root, options) {
  const { dirs, files, symlinks } = walk(root, options);
  const removed = [];
  let freed = 0;
  const dirCandidates = [...new Set([...dirs, ...symlinks.map((item) => item.rel)])]
    .filter((rel) => {
      if (isUnderAny(rel, [...TRACKED_BUILD_DIRS])) return false;
      // Top-level dot directories other than .tmp may hold local tooling or
      // working data, so they are only removed when --fix-tmp is given.
      const top = rel.split('/')[0];
      const topDotNeedsFlag = top.startsWith('.') && top !== '.tmp' && top !== '.github';
      if (topDotNeedsFlag && !options.fixTmp) return false;
      if (buildOutputReason(rel)) return true;
      if (cacheReason(rel)) return true;
      if (options.fixTmp && !rel.includes('/') && rel.startsWith('.') && !TOP_LEVEL_ALLOWED_DOT.has(rel)) return true;
      return false;
    })
    .sort((a, b) => a.split('/').length - b.split('/').length || (a < b ? -1 : 1));
  const chosen = [];
  for (const rel of dirCandidates) {
    if (chosen.some((parent) => rel === parent || rel.startsWith(`${parent}/`))) continue;
    chosen.push(rel);
  }
  for (const rel of chosen) {
    const abs = path.join(root, rel);
    const bytes = directoryBytes(abs);
    fs.rmSync(abs, { recursive: true, force: true });
    removed.push({ path: rel, bytes, kind: 'directory' });
    freed += bytes;
  }
  const fileCandidates = files.filter((rel) => {
    if (chosen.some((parent) => rel === parent || rel.startsWith(`${parent}/`))) return false;
    const base = rel.slice(rel.lastIndexOf('/') + 1);
    return Boolean(junkReason(base));
  });
  for (const rel of fileCandidates) {
    const abs = path.join(root, rel);
    const bytes = sizeOf(abs);
    fs.rmSync(abs, { force: true });
    removed.push({ path: rel, bytes, kind: 'file' });
    freed += bytes;
  }
  return { removed, freed };
}

function printReport(root, stats, removed) {
  const lines = ['Tree hygiene audit', `Root: ${root}`, ''];
  lines.push(`Files: ${stats.files} in ${stats.directories} directories, ${stats.bytes} bytes (${formatBytes(stats.bytes)})`);
  lines.push(`Text files scanned: ${stats.textFiles}`);
  if (removed) {
    lines.push(`Removed: ${removed.removed.length} item${removed.removed.length === 1 ? '' : 's'}, ${removed.freed} bytes (${formatBytes(removed.freed)})`);
    for (const item of removed.removed.slice(0, 40)) lines.push(`  - ${item.path} (${item.kind}, ${item.bytes} bytes)`);
    if (removed.removed.length > 40) lines.push(`  ... ${removed.removed.length - 40} more`);
  }
  lines.push('');
  lines.push('Top-level file counts:');
  for (const [name, count] of stats.topLevel.slice(0, 15)) lines.push(`  ${String(count).padStart(5)}  ${name}`);
  lines.push('');
  lines.push('Largest files:');
  for (const item of stats.largest) lines.push(`  ${String(item.size).padStart(9)}  ${item.rel}`);
  lines.push('');
  if (stats.findings.length) {
    for (const finding of stats.findings) lines.push(`${finding.level.padEnd(4)} ${finding.check}: ${finding.message}`);
  } else {
    lines.push('No hygiene findings.');
  }
  lines.push('');
  lines.push(`Summary: ${stats.failed} failed, ${stats.warned} warnings, ${stats.testPathExamples} example path${stats.testPathExamples === 1 ? '' : 's'} in tests, ${stats.crlf} CRLF text files`);
  lines.push(`Result: ${stats.clean ? 'PASS' : 'FAIL'}`);
  return lines.join('\n') + '\n';
}

function main(argv) {
  const options = parseArgs(argv);
  if (options.error) {
    process.stderr.write(`audit_tree: ${options.error}\n`);
    return 2;
  }
  if (options.help) {
    process.stdout.write('Usage: node scripts/ci/audit_tree.mjs [--root DIR] [--fix] [--fix-tmp] [--strict] [--json] [--include-vcs] [--skip a,b]\n');
    return 0;
  }
  let removed = null;
  if (options.fix) removed = removeGenerated(options.root, options);
  const { stats } = audit(options.root, options);
  if (!stats) {
    process.stderr.write(`audit_tree: root not found: ${options.root}\n`);
    return 1;
  }
  if (options.json) {
    process.stdout.write(JSON.stringify({ root: options.root, removed, ...stats }, null, 2) + '\n');
  } else {
    process.stdout.write(printReport(options.root, stats, removed));
  }
  return stats.clean ? 0 : 1;
}

process.exitCode = main(process.argv.slice(2));

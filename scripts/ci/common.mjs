// Shared helpers for the CI scripts.
//
// Every script in scripts/ci runs on Linux, macOS and Windows with the same
// Node.js installation that runs the JavaScript test suites, so paths go
// through node:path, text I/O names its encoding and console output avoids
// characters the active code page cannot represent.

import { spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { existsSync, readFileSync, readdirSync, statSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

/** Repository root (the directory that contains Cargo.toml and app/). */
export const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');

/** Four-part product versions such as 0.4.1.0. */
export const VERSION_RE = /^\d+\.\d+\.\d+\.\d+$/;

/** Read a UTF-8 text file, strip a BOM and normalise CRLF for matching. */
export function readText(file) {
  return readFileSync(file, 'utf8').replace(/^\uFEFF/, '').replace(/\r\n/g, '\n');
}

export function readJson(file) {
  return JSON.parse(readText(file));
}

/** The first three parts of a four-part product version (Cargo semver form). */
export function semverVersion(version) {
  const parts = String(version).trim().split('.');
  if (parts.length >= 3) return parts.slice(0, 3).join('.');
  return String(version).trim();
}

/** Return the product version stored in the native core crate. */
export function nativeProductVersion(root = ROOT) {
  const file = path.join(root, 'native', 'crates', 'formularly-core', 'src', 'lib.rs');
  if (!existsSync(file)) return '';
  const match = /PRODUCT_VERSION\s*:\s*&str\s*=\s*"([^"]+)"/.exec(readText(file));
  return match ? match[1] : '';
}

/** Return equation_editor.__version__ without importing the package. */
export function pythonVersion(root = ROOT) {
  const file = path.join(root, 'equation_editor', '__init__.py');
  if (!existsSync(file)) return '';
  const match = /^__version__\s*=\s*['"]([^'"]+)['"]/m.exec(readText(file));
  return match ? match[1] : '';
}

/**
 * Return the canonical product version.
 *
 * The native core crate is the source of truth once the application has
 * moved to Rust; a tree that still carries only the Python package falls
 * back to equation_editor.__version__.
 */
export function canonicalVersion(root = ROOT) {
  const native = nativeProductVersion(root);
  if (native) return native;
  const python = pythonVersion(root);
  if (python) return python;
  throw new Error(
    `could not read PRODUCT_VERSION from native/crates/formularly-core/src/lib.rs or __version__ from equation_editor/__init__.py under ${root}`
  );
}

export function sha256(data) {
  return createHash('sha256').update(data).digest('hex');
}

export function sha256File(file) {
  return sha256(readFileSync(file));
}

/** Walk a directory tree and return sorted POSIX relative paths of files. */
const ALLOWED_HIDDEN_DIRS = new Set(['.github', '.config', '.well-known']);

export function walkFiles(root, options = {}) {
  const skipDirs = new Set(options.skipDirs || []);
  const visited = [];
  function visit(dir, rel) {
    let entries;
    try {
      entries = readdirSync(dir, { withFileTypes: true });
    } catch {
      return;
    }
    entries.sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0));
    for (const entry of entries) {
      if (entry.isSymbolicLink()) continue;
      const childRel = rel ? `${rel}/${entry.name}` : entry.name;
      const childAbs = path.join(dir, entry.name);
      if (entry.isDirectory()) {
        if (skipDirs.has(entry.name)) continue;
        if (options.skipHidden && entry.name.startsWith('.') && !ALLOWED_HIDDEN_DIRS.has(entry.name)) continue;
        visit(childAbs, childRel);
      } else if (entry.isFile()) {
        visited.push(childRel);
      }
    }
  }
  visit(root, '');
  return visited;
}

/** Run a command and return {status, stdout, stderr, error}. */
export function run(command, args, options = {}) {
  const result = spawnSync(command, args, {
    cwd: options.cwd,
    env: options.env || process.env,
    encoding: 'utf8',
    stdio: options.stdio || 'pipe',
    timeout: options.timeout,
  });
  return {
    status: result.status === null ? 1 : result.status,
    stdout: result.stdout || '',
    stderr: result.stderr || '',
    error: result.error,
  };
}

/** Format a byte count with thousands separators. */
export function formatBytes(bytes) {
  return Number(bytes).toLocaleString('en-US');
}

/** True when the path is a regular file. */
export function isFile(file) {
  try {
    return statSync(file).isFile();
  } catch {
    return false;
  }
}

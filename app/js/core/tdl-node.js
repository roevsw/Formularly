/**
 * Node.js helpers for loading user-supplied TDL translator files.
 *
 * The browser entry point (tdl.js) is filesystem-free and accepts a Map of
 * translator sources.  These helpers add directory-based include resolution
 * for command-line and server-side use.  Includes are confined to the
 * directory of the entry translator file.
 */
import fs from 'node:fs';
import path from 'node:path';
import { parseTDL, createTDLTranslator, TDLParseError } from './tdl.js';

function realRoot(rootDir) {
  try {
    return fs.realpathSync(rootDir);
  } catch {
    return path.resolve(rootDir);
  }
}

function insideRoot(root, candidate) {
  const relative = path.relative(root, candidate);
  return relative === '' || (!relative.startsWith('..') && !path.isAbsolute(relative));
}

export function createDirectoryLoader(rootDir, options = {}) {
  const root = realRoot(rootDir);
  return function resolveInclude(name, { fromFile } = {}) {
    const clean = String(name ?? '').replace(/\\/g, '/');
    if (!clean || clean.startsWith('/') || /^[A-Za-z]:/.test(clean) || clean.split('/').includes('..')) {
      throw new TDLParseError(`Include path "${name}" escapes the translator directory`, {
        code: 'include_outside_root', file: fromFile || null,
      });
    }
    // Resolve the including file's folder the same way as the root, so a folder
    // reached through a link (macOS: /var is a link to /private/var) is compared
    // with itself and not refused as outside the translator directory.
    const baseDir = fromFile && fromFile !== '<tdl>' ? realRoot(path.dirname(fromFile)) : root;
    const candidate = path.resolve(baseDir, clean);
    if (!options.allowOutsideRoot && !insideRoot(root, candidate)) {
      throw new TDLParseError(`Include path "${name}" escapes the translator directory`, {
        code: 'include_outside_root', file: fromFile || null,
      });
    }
    let real;
    try {
      real = fs.realpathSync(candidate);
    } catch {
      throw new TDLParseError(`Included translator "${name}" was not found`, {
        code: 'include_not_found', file: fromFile || null,
      });
    }
    if (!options.allowOutsideRoot && !insideRoot(root, real)) {
      throw new TDLParseError(`Include path "${name}" escapes the translator directory`, {
        code: 'include_outside_root', file: fromFile || null,
      });
    }
    return { source: fs.readFileSync(real, 'utf8'), filename: real };
  };
}

/** Parse a translator file from disk, resolving includes next to it. */
export function loadTDLFile(filePath, options = {}) {
  const resolved = path.resolve(String(filePath));
  const rootDir = options.rootDir ? path.resolve(options.rootDir) : path.dirname(resolved);
  const resolveInclude = options.resolveInclude || createDirectoryLoader(rootDir, options);
  const source = fs.readFileSync(resolved, 'utf8');
  return parseTDL(source, {
    ...options,
    filename: resolved,
    resolveInclude,
  });
}

/** Create a translator from a translator file on disk. */
export function createTDLTranslatorFromFile(filePath, options = {}) {
  const document = loadTDLFile(filePath, options);
  return createTDLTranslator(document, { ...options, filename: path.resolve(String(filePath)) });
}

export default { createDirectoryLoader, loadTDLFile, createTDLTranslatorFromFile };

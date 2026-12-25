#!/usr/bin/env node
/**
 * Rebuild the embedded JavaScript engine bundle.
 *
 * Delegates to the dependency-free bundler in scripts/build_js_bundle.mjs so
 * the bundle can be regenerated with Node alone (no npm packages).
 *
 * Usage: node native/crates/formularly-js/scripts/build_bundle.mjs [--check]
 */
import { execFileSync } from 'node:child_process';
import { dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const CRATE = resolve(HERE, '..');
const ROOT = resolve(CRATE, '..', '..', '..');
const rel = (path) => relative(ROOT, path).split('\\').join('/');
const args = [
  join(ROOT, 'scripts', 'build_js_bundle.mjs'),
  '--root', '.',
  '--entry', rel(join(CRATE, 'entry', 'engine_entry.js')),
  '--shim', rel(join(CRATE, 'js', 'dom-shim.js')),
  '--out', rel(join(CRATE, 'src', 'engine_bundle.js')),
  ...process.argv.slice(2),
];
execFileSync(process.execPath, args, { cwd: ROOT, stdio: 'inherit' });

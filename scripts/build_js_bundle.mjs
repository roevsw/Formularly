#!/usr/bin/env node
/**
 * Builds the self-contained JavaScript bundle embedded in the native
 * formularly-js crate.
 *
 * The bundle contains every module reachable from the entry module
 * (native/crates/formularly-js/entry/engine_entry.js), the DOM shim that runs
 * before them, the font metrics asset and a tiny CommonJS-style module
 * registry.  It runs unchanged inside QuickJS (rquickjs) and in Node, which
 * keeps the embedded engine and the browser code on exactly the same source
 * files.
 *
 * Usage:
 *   node scripts/build_js_bundle.mjs [--root DIR] [--entry FILE] [--shim FILE]
 *        [--assets a.json,b.json] [--out FILE] [--check] [--list] [--no-verify]
 *
 * Without --out the bundle is written to
 * native/crates/formularly-js/src/engine_bundle.js.
 */

import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';

const SCRIPT_FILE = fileURLToPath(import.meta.url);
const SCRIPT_DIR = path.dirname(SCRIPT_FILE);

export const DEFAULT_ENTRY = 'native/crates/formularly-js/entry/engine_entry.js';
export const DEFAULT_SHIM = 'native/crates/formularly-js/js/dom-shim.js';
export const DEFAULT_ASSETS = ['app/data/font-metrics.json'];
export const DEFAULT_OUT = 'native/crates/formularly-js/src/engine_bundle.js';

const IMPORT_FROM = /^import\s+([^;]*?)\s+from\s+(['"])([^'"]+)\2\s*;?[ \t]*$/gm;
const IMPORT_BARE = /^import\s+(['"])([^'"]+)\1\s*;?[ \t]*$/gm;
const EXPORT_NS = /^export\s+\*\s+as\s+([A-Za-z_$][\w$]*)\s+from\s+(['"])([^'"]+)\2\s*;?[ \t]*$/gm;
const EXPORT_STAR = /^export\s+\*\s+from\s+(['"])([^'"]+)\1\s*;?[ \t]*$/gm;
const EXPORT_FROM = /^export\s*\{([\s\S]*?)\}\s*from\s+(['"])([^'"]+)\2\s*;?[ \t]*$/gm;
const EXPORT_LIST = /^export\s*\{([\s\S]*?)\}\s*;?[ \t]*$/gm;
const EXPORT_DEFAULT = /^export\s+default\s+/gm;
const EXPORT_DECL = /^export\s+((?:async\s+)?function\s*\*?|class|const|let|var)\s+([A-Za-z_$][\w$]*)/gm;

function fail(message) {
  const error = new Error(message);
  error.name = 'BundleError';
  throw error;
}

function normalizeSource(source) {
  return String(source).replace(/\r\n?/g, '\n');
}

function parseNames(list) {
  const out = [];
  for (const chunk of String(list).split(',')) {
    const item = chunk.trim();
    if (!item) continue;
    const m = /^([A-Za-z_$][\w$]*)(?:\s+as\s+([A-Za-z_$][\w$]*))?$/.exec(item);
    if (!m) fail(`Unsupported binding in import/export list: ${item}`);
    out.push({ local: m[1], alias: m[2] || m[1] });
  }
  return out;
}

function resolveSpecifier(importer, specifier) {
  if (!specifier.startsWith('./') && !specifier.startsWith('../')) {
    fail(`Only relative module specifiers are supported (${importer} imports "${specifier}")`);
  }
  const base = path.posix.dirname(importer);
  const resolved = path.posix.normalize(path.posix.join(base, specifier));
  if (resolved.startsWith('..')) fail(`${importer} imports "${specifier}" outside the project root`);
  return resolved;
}

function importClauseToCode(clause, id) {
  const text = clause.trim();
  if (!text) return `__require(${JSON.stringify(id)});`;
  const req = `__require(${JSON.stringify(id)})`;
  const star = /^\*\s+as\s+([A-Za-z_$][\w$]*)$/.exec(text);
  if (star) return `const ${star[1]} = ${req};`;
  const braces = /^\{([\s\S]*)\}$/.exec(text);
  if (braces) {
    const names = parseNames(braces[1]);
    const pattern = names.map(n => (n.local === n.alias ? n.local : `${n.local}: ${n.alias}`)).join(', ');
    return `const { ${pattern} } = ${req};`;
  }
  const mixed = /^([A-Za-z_$][\w$]*)\s*,\s*(\{[\s\S]*\}|\*\s+as\s+[A-Za-z_$][\w$]*)$/.exec(text);
  if (mixed) {
    const rest = mixed[2].startsWith('{')
      ? `const { ${parseNames(mixed[2].slice(1, -1)).map(n => (n.local === n.alias ? n.local : `${n.local}: ${n.alias}`)).join(', ')} } = ${req};`
      : `const ${/\*\s+as\s+([A-Za-z_$][\w$]*)/.exec(mixed[2])[1]} = ${req};`;
    return `const ${mixed[1]} = ${req}.default;\n${rest}`;
  }
  if (/^[A-Za-z_$][\w$]*$/.test(text)) return `const ${text} = ${req}.default;`;
  return fail(`Unsupported import clause: ${text}`);
}

/**
 * Rewrite one ES module into a module factory body for the bundle registry.
 * Returns the transformed source plus every resolved dependency id.
 */
export function transformModule(source, moduleId) {
  let code = normalizeSource(source);
  const deps = [];
  const exports = []; // { local, exported }
  const reexports = []; // { id, local, exported }
  const starExports = []; // id
  const namespaceExports = []; // { id, name }
  let counter = 0;

  const addDep = specifier => {
    const id = resolveSpecifier(moduleId, specifier);
    if (!deps.includes(id)) deps.push(id);
    return id;
  };

  code = code.replace(IMPORT_FROM, (match, clause, quote, specifier) => {
    return importClauseToCode(clause, addDep(specifier));
  });
  code = code.replace(IMPORT_BARE, (match, quote, specifier) => `__require(${JSON.stringify(addDep(specifier))});`);

  code = code.replace(EXPORT_NS, (match, name, quote, specifier) => {
    namespaceExports.push({ id: addDep(specifier), name });
    return '';
  });
  code = code.replace(EXPORT_STAR, (match, quote, specifier) => {
    starExports.push(addDep(specifier));
    return '';
  });
  code = code.replace(EXPORT_FROM, (match, list, quote, specifier) => {
    const id = addDep(specifier);
    for (const item of parseNames(list)) reexports.push({ id, local: item.local, exported: item.alias });
    return '';
  });
  code = code.replace(EXPORT_LIST, (match, list) => {
    for (const item of parseNames(list)) exports.push({ local: item.local, exported: item.alias });
    return '';
  });
  let hasDefault = false;
  code = code.replace(EXPORT_DEFAULT, () => {
    hasDefault = true;
    return 'exports.default = ';
  });
  code = code.replace(EXPORT_DECL, (match, keyword, name) => {
    exports.push({ local: name, exported: name });
    return `${keyword} ${name}`;
  });

  const leftover = /^(?:import|export)\b.*$/m.exec(code);
  if (leftover) fail(`Unsupported module syntax in ${moduleId}: ${leftover[0].slice(0, 80)}`);

  const epilogue = [];
  for (const item of exports) epilogue.push(`exports[${JSON.stringify(item.exported)}] = ${item.local};`);
  for (const item of reexports) {
    const tmp = `__re${counter++}`;
    epilogue.push(`const ${tmp} = __require(${JSON.stringify(item.id)});`);
    epilogue.push(`exports[${JSON.stringify(item.exported)}] = ${tmp}[${JSON.stringify(item.local)}];`);
  }
  for (const id of starExports) {
    const tmp = `__star${counter++}`;
    const key = `__k${counter}`;
    epilogue.push(`const ${tmp} = __require(${JSON.stringify(id)});`);
    epilogue.push(`for (const ${key} in ${tmp}) { if (${key} !== "default" && !Object.prototype.hasOwnProperty.call(exports, ${key})) exports[${key}] = ${tmp}[${key}]; }`);
  }
  for (const item of namespaceExports) {
    epilogue.push(`exports[${JSON.stringify(item.name)}] = __require(${JSON.stringify(item.id)});`);
  }
  if (hasDefault) epilogue.push('exports.__esModule = true;');
  if (epilogue.length) code += '\n' + epilogue.join('\n') + '\n';
  return { code, deps };
}

function readProductVersion(root) {
  const core = path.join(root, 'native/crates/formularly-core/src/lib.rs');
  if (fs.existsSync(core)) {
    const text = fs.readFileSync(core, 'utf8');
    const m = /PRODUCT_VERSION\s*:\s*&str\s*=\s*"([^"]+)"/.exec(text);
    if (m) return m[1];
  }
  const pkg = path.join(root, 'package.json');
  if (fs.existsSync(pkg)) {
    try {
      const version = JSON.parse(fs.readFileSync(pkg, 'utf8')).version;
      if (version) return String(version);
    } catch { /* ignore */ }
  }
  return '0.0.0';
}

function headerComment(entry, count) {
  return `/* Formularly embedded JavaScript engine bundle (${count} modules from ${entry}).\n * Generated by scripts/build_js_bundle.mjs; edit the source modules instead. */\n`;
}

/**
 * Build the bundle text.  Returns { code, modules, bytes, version, entry }.
 */
export function buildBundle(options = {}) {
  const root = path.resolve(options.root || path.resolve(SCRIPT_DIR, '..'));
  const entry = (options.entry || DEFAULT_ENTRY).replace(/\\/g, '/');
  const shimRel = options.shim === null ? null : (options.shim || DEFAULT_SHIM).replace(/\\/g, '/');
  const assetList = options.assets || DEFAULT_ASSETS;
  const version = options.version || readProductVersion(root);

  const modules = new Map();
  const queue = [entry];
  while (queue.length) {
    const id = queue.shift();
    if (modules.has(id)) continue;
    const file = path.join(root, id);
    if (!fs.existsSync(file)) fail(`Module not found: ${id} (looked in ${root})`);
    const source = fs.readFileSync(file, 'utf8');
    const transformed = transformModule(source, id);
    modules.set(id, transformed.code);
    for (const dep of transformed.deps) if (!modules.has(dep)) queue.push(dep);
  }

  const shimSource = shimRel && fs.existsSync(path.join(root, shimRel))
    ? normalizeSource(fs.readFileSync(path.join(root, shimRel), 'utf8'))
    : '';
  if (shimRel && options.requireShim && !shimSource) fail(`DOM shim not found: ${shimRel}`);

  const assets = {};
  for (const rel of assetList) {
    const file = path.join(root, rel);
    if (!fs.existsSync(file)) fail(`Asset not found: ${rel}`);
    assets[rel] = JSON.parse(fs.readFileSync(file, 'utf8'));
  }

  const ids = [...modules.keys()].sort();
  const out = [];
  out.push(headerComment(entry, ids.length));
  out.push('(function (global) {');
  out.push('"use strict";');
  out.push(`global.__formularly_version__ = ${JSON.stringify(version)};`);
  out.push(`global.__formularly_module_count__ = ${ids.length};`);
  out.push('global.__formularly_assets__ = global.__formularly_assets__ || {};');
  for (const [rel, value] of Object.entries(assets)) {
    out.push(`global.__formularly_assets__[${JSON.stringify(rel)}] = JSON.parse(${JSON.stringify(JSON.stringify(value))});`);
  }
  if (shimSource) {
    out.push('// ---- DOM shim ----------------------------------------------------------');
    out.push(shimSource);
  }
  out.push('// ---- module registry ---------------------------------------------------');
  out.push('var __modules = Object.create(null);');
  out.push('var __cache = Object.create(null);');
  out.push('function __require(id) {');
  out.push('  var cached = __cache[id];');
  out.push('  if (cached) return cached.exports;');
  out.push('  var factory = __modules[id];');
  out.push('  if (!factory) throw new Error("Module not bundled: " + id);');
  out.push('  var module = { id: id, exports: {} };');
  out.push('  __cache[id] = module;');
  out.push('  factory(module, module.exports, __require);');
  out.push('  return module.exports;');
  out.push('}');
  for (const id of ids) {
    out.push(`__modules[${JSON.stringify(id)}] = function (module, exports, __require) {`);
    out.push(modules.get(id));
    out.push('};');
  }
  out.push('// ---- engine surface ----------------------------------------------------');
  out.push(`var __api = __require(${JSON.stringify(entry)});`);
  out.push('global.FormularlyEngine = __api;');
  out.push('global.__formularly_call__ = function (method, argsJson) { return __api.call(method, argsJson); };');
  out.push('global.__formularly_health__ = function () { return __api.health(); };');
  out.push('if (typeof global.__formularly_drain_timers__ === "function") { try { global.__formularly_drain_timers__(32); } catch (e) {} }');
  out.push('})(typeof globalThis !== "undefined" ? globalThis : this);');
  out.push('');
  const code = out.join('\n');
  return { code, modules: ids, bytes: Buffer.byteLength(code, 'utf8'), version, entry };
}

export function verifySyntax(code) {
  // Compiles without executing; catches transform mistakes early.
  new vm.Script(code, { filename: 'formularly-bundle.js' });
}

function parseArgs(argv) {
  const opts = { root: path.resolve(SCRIPT_DIR, '..'), entry: DEFAULT_ENTRY, shim: DEFAULT_SHIM, assets: DEFAULT_ASSETS.slice(), out: path.resolve(SCRIPT_DIR, '..', DEFAULT_OUT), check: false, list: false, verify: true, quiet: false };
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    const next = () => {
      if (i + 1 >= argv.length) fail(`Missing value for ${arg}`);
      return argv[++i];
    };
    switch (arg) {
      case '--root': opts.root = path.resolve(next()); break;
      case '--entry': opts.entry = next(); break;
      case '--shim': { const value = next(); opts.shim = value === 'none' ? null : value; break; }
      case '--no-shim': opts.shim = null; break;
      case '--assets': opts.assets = next().split(',').map(s => s.trim()).filter(Boolean); break;
      case '--out': opts.out = path.resolve(next()); break;
      case '--check': opts.check = true; break;
      case '--list': opts.list = true; break;
      case '--no-verify': opts.verify = false; break;
      case '--quiet': opts.quiet = true; break;
      case '--version': opts.version = next(); break;
      case '--help': case '-h':
        process.stdout.write('Usage: node scripts/build_js_bundle.mjs [--root DIR] [--entry FILE] [--shim FILE|none]\n  [--assets a,b] [--out FILE] [--check] [--list] [--no-verify] [--version X]\n');
        process.exit(0);
        break;
      default: fail(`Unknown option: ${arg}`);
    }
  }
  return opts;
}

export async function main(argv = process.argv.slice(2)) {
  const opts = parseArgs(argv);
  let result;
  try {
    result = buildBundle({ ...opts, requireShim: true });
    if (opts.verify) verifySyntax(result.code);
  } catch (error) {
    process.stderr.write(`build_js_bundle: ${error.message}\n`);
    return 1;
  }
  if (opts.list) {
    for (const id of result.modules) process.stdout.write(id + '\n');
    if (!opts.quiet) process.stderr.write(`${result.modules.length} modules, ${result.bytes} bytes, engine ${result.version}\n`);
    return 0;
  }
  if (opts.out) {
    if (opts.check) {
      const existing = fs.existsSync(opts.out) ? fs.readFileSync(opts.out, 'utf8') : null;
      if (existing !== result.code) {
        process.stderr.write(`build_js_bundle: engine bundle is out of date (${opts.out}); run node scripts/build_js_bundle.mjs\n`);
        return 1;
      }
      if (!opts.quiet) process.stderr.write(`engine bundle is up to date: ${result.modules.length} modules, ${result.bytes} bytes\n`);
      return 0;
    }
    fs.mkdirSync(path.dirname(opts.out), { recursive: true });
    fs.writeFileSync(opts.out, result.code);
    if (!opts.quiet) process.stderr.write(`wrote ${opts.out}: ${result.modules.length} modules, ${result.bytes} bytes, engine ${result.version}\n`);
    return 0;
  }
  process.stdout.write(result.code);
  return 0;
}

const invokedDirectly = process.argv[1] && path.resolve(process.argv[1]) === SCRIPT_FILE;
if (invokedDirectly) {
  main().then(code => { process.exitCode = code; }).catch(error => {
    process.stderr.write(`build_js_bundle: ${error.stack || error.message}\n`);
    process.exitCode = 1;
  });
}

/**
 * Plugin sandbox — manifest validation, permission checks and the host-side
 * loader for plugins that run outside the editor page.
 *
 * URL plugins are fetched with a size limit, checked for unsafe imports and
 * executed in an isolated worker (or a sandboxed iframe). Every call back into
 * the editor goes through the permission list declared in the manifest.
 */

import { createBrowserIsolate } from './plugin-isolate.js';

export const PLUGIN_PERMISSIONS = Object.freeze({
  templates: 'Add templates to the template palette',
  symbols: 'Add symbols to the symbol palette',
  notifications: 'Show status notifications',
  'document:read': 'Read the current equation',
  'document:write': 'Insert into or edit the current equation',
  render: 'Render and translate equations',
  storage: 'Store plugin data in a private namespace',
  network: 'Fetch from the origins listed in manifest.allowedOrigins',
});

export const DEFAULT_PLUGIN_PERMISSIONS = Object.freeze(['templates', 'symbols', 'notifications']);
export const MAX_PLUGIN_SOURCE_BYTES = 256 * 1024;
export const PLUGIN_STORAGE_LIMIT_BYTES = 64 * 1024;
export const PLUGIN_TIMEOUT_MS = 6000;

const MANIFEST_ID = /^[a-z0-9][a-z0-9._-]{0,63}$/i;
const TEMPLATE_ID = /^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$/;
const VERSION = /^\d+(?:\.\d+){0,3}(?:[-+][0-9A-Za-z.-]+)?$/;
const ALLOWED_PERMISSIONS = new Set(Object.keys(PLUGIN_PERMISSIONS));

export class PluginSandboxError extends Error {
  constructor(message, code = 'E_PLUGIN') {
    super(message);
    this.name = 'PluginSandboxError';
    this.code = code;
  }
}

function isPlainObject(value) {
  return !!value && typeof value === 'object' && !Array.isArray(value);
}

function isJsonValue(value, depth = 0, seen = null) {
  if (depth > 24) return false;
  if (value === null || typeof value === 'string' || typeof value === 'boolean') return true;
  if (typeof value === 'number') return Number.isFinite(value);
  if (typeof value !== 'object') return false;
  const visited = seen || new Set();
  if (visited.has(value)) return false;
  visited.add(value);
  let ok = true;
  if (Array.isArray(value)) {
    if (value.length > 2000) ok = false;
    else {
      for (const item of value) {
        if (!isJsonValue(item, depth + 1, visited)) { ok = false; break; }
      }
    }
  } else {
    const proto = Object.getPrototypeOf(value);
    if (proto !== Object.prototype && proto !== null) ok = false;
    else {
      const keys = Object.keys(value);
      if (keys.length > 400) ok = false;
      else {
        for (const key of keys) {
          if (!isJsonValue(value[key], depth + 1, visited)) { ok = false; break; }
        }
      }
    }
  }
  visited.delete(value);
  return ok;
}

function jsonSize(value) {
  try { return JSON.stringify(value).length; } catch { return Infinity; }
}

/**
 * Validate and normalise a plugin manifest. Missing permissions fall back to
 * the least-privilege defaults (declarative templates, symbols and status
 * notifications); unknown permission names are rejected.
 */
export function validateManifest(raw) {
  const errors = [];
  if (!isPlainObject(raw)) return { ok: false, errors: ['Plugin manifest must be an object'], manifest: null };
  const manifest = {
    id: typeof raw.id === 'string' ? raw.id.trim() : '',
    name: typeof raw.name === 'string' ? raw.name.trim() : '',
    version: raw.version === undefined || raw.version === ''
      ? '1.0.0'
      : (typeof raw.version === 'string' ? raw.version.trim() : ''),
    description: typeof raw.description === 'string' ? raw.description.trim() : '',
    author: typeof raw.author === 'string' ? raw.author.trim() : '',
    permissions: [],
    allowedOrigins: [],
  };
  if (!MANIFEST_ID.test(manifest.id)) errors.push('Manifest id must be 1-64 letters, digits, dots, dashes or underscores');
  if (!manifest.name) errors.push('Manifest name is required');
  else if (manifest.name.length > 80) errors.push('Manifest name is too long');
  if (raw.version !== undefined && typeof raw.version !== 'string') errors.push('Manifest version must be a string');
  if (!VERSION.test(manifest.version)) errors.push('Manifest version must look like 1.2.3');
  for (const field of ['description', 'author']) {
    if (raw[field] !== undefined && typeof raw[field] !== 'string') errors.push(`Manifest ${field} must be a string`);
  }
  if (manifest.description.length > 500) errors.push('Manifest description is too long');
  if (manifest.author.length > 120) errors.push('Manifest author is too long');

  let requested = raw.permissions === undefined ? [...DEFAULT_PLUGIN_PERMISSIONS] : raw.permissions;
  if (!Array.isArray(requested)) {
    errors.push('Manifest permissions must be a list');
    requested = [];
  }
  const seenPermissions = new Set();
  for (const permission of requested) {
    if (typeof permission !== 'string' || !ALLOWED_PERMISSIONS.has(permission)) {
      errors.push(`Unknown plugin permission: ${String(permission)}`);
      continue;
    }
    if (!seenPermissions.has(permission)) {
      seenPermissions.add(permission);
      manifest.permissions.push(permission);
    }
  }

  if (raw.allowedOrigins !== undefined) {
    if (!Array.isArray(raw.allowedOrigins)) errors.push('Manifest allowedOrigins must be a list');
    else {
      for (const entry of raw.allowedOrigins) {
        if (typeof entry !== 'string') { errors.push('Manifest allowedOrigins must contain URLs'); continue; }
        try {
          const url = new URL(entry);
          if (url.protocol !== 'https:' && !(url.protocol === 'http:' && isLocalHostname(url.hostname))) {
            errors.push(`Manifest allowedOrigins must use https or localhost: ${entry}`);
            continue;
          }
          if (!manifest.allowedOrigins.includes(url.origin)) manifest.allowedOrigins.push(url.origin);
        } catch {
          errors.push(`Invalid manifest allowedOrigin: ${entry}`);
        }
      }
    }
  }
  if (manifest.permissions.includes('network') && !manifest.allowedOrigins.length) {
    errors.push('The network permission needs at least one entry in manifest.allowedOrigins');
  }
  return { ok: errors.length === 0, errors, manifest };
}

export function describePermissions(permissions) {
  const list = Array.isArray(permissions) ? permissions : [];
  return list.map((id) => ({ id, description: PLUGIN_PERMISSIONS[id] || 'Unknown permission' }));
}

export function validateTemplateSpec(raw) {
  const errors = [];
  if (!isPlainObject(raw)) return { ok: false, errors: ['Template must be an object'], spec: null };
  const spec = {};
  const copyString = (key, max, required = false) => {
    const value = raw[key];
    if (value === undefined || value === null) {
      if (required) errors.push(`Template ${key} is required`);
      return;
    }
    if (typeof value !== 'string') { errors.push(`Template ${key} must be a string`); return; }
    if (value.length > max) { errors.push(`Template ${key} is too long`); return; }
    if (required && !value.trim()) { errors.push(`Template ${key} is empty`); return; }
    spec[key] = value;
  };
  copyString('id', 80, true);
  copyString('name', 120, true);
  copyString('category', 80);
  copyString('categoryName', 80);
  copyString('description', 300);
  copyString('icon', 8);
  copyString('latex', 20000);
  copyString('template', 80);
  if (spec.id && !TEMPLATE_ID.test(spec.id)) errors.push('Template id must be a short identifier');
  if (raw.slots !== undefined) {
    if (!Number.isInteger(raw.slots) || raw.slots < 1 || raw.slots > 20) errors.push('Template slots must be an integer from 1 to 20');
    else spec.slots = raw.slots;
  }
  if (raw.props !== undefined) {
    if (!isJsonValue(raw.props) || jsonSize(raw.props) > 20000) errors.push('Template props must be plain JSON data');
    else spec.props = raw.props;
  }
  if (raw.ast !== undefined) {
    if (!isJsonValue(raw.ast) || jsonSize(raw.ast) > 200000) errors.push('Template AST must be plain JSON data');
    else spec.ast = raw.ast;
  }
  if (!spec.latex && !spec.template && !spec.ast) errors.push('Template needs latex, template or ast');
  return { ok: errors.length === 0, errors, spec: errors.length ? null : spec };
}

export function validateSymbolSpec(raw) {
  const errors = [];
  if (!isPlainObject(raw)) return { ok: false, errors: ['Symbol must be an object'], spec: null };
  const spec = {};
  const copyString = (key, max, required = false) => {
    const value = raw[key];
    if (value === undefined || value === null) {
      if (required) errors.push(`Symbol ${key} is required`);
      return;
    }
    if (typeof value !== 'string') { errors.push(`Symbol ${key} must be a string`); return; }
    if (value.length > max) { errors.push(`Symbol ${key} is too long`); return; }
    if (required && !value) { errors.push(`Symbol ${key} is empty`); return; }
    spec[key] = value;
  };
  copyString('char', 8, true);
  copyString('name', 120);
  copyString('codePoint', 32);
  copyString('block', 80);
  copyString('category', 16);
  copyString('description', 300);
  if (raw.latex !== undefined) {
    if (!Array.isArray(raw.latex) || raw.latex.length > 20 || raw.latex.some((entry) => typeof entry !== 'string' || entry.length > 80)) {
      errors.push('Symbol latex must be a list of short strings');
    } else spec.latex = raw.latex.slice();
  }
  if (raw.tags !== undefined) {
    if (!Array.isArray(raw.tags) || raw.tags.length > 30 || raw.tags.some((entry) => typeof entry !== 'string' || entry.length > 40)) {
      errors.push('Symbol tags must be a list of short strings');
    } else spec.tags = raw.tags.slice();
  }
  if (spec.char && !spec.name) spec.name = spec.char;
  return { ok: errors.length === 0, errors, spec: errors.length ? null : spec };
}

function isLocalHostname(hostname) {
  return hostname === 'localhost' || hostname === '127.0.0.1' || hostname === '::1' || hostname === '[::1]';
}

/**
 * Resolve and check a plugin URL against the loading policy. Only http(s)
 * URLs ending in .js/.mjs/.json are accepted; plain http is limited to
 * localhost, credentials are rejected, and a non-empty allowedOrigins policy
 * restricts which origins may be loaded.
 */
export function resolvePluginUrl(input, policy = {}) {
  const baseUrl = policy.baseUrl || (typeof location !== 'undefined' ? location.href : undefined) || 'http://localhost/';
  if (typeof input !== 'string' || !input.trim()) throw new PluginSandboxError('Enter a plugin URL', 'E_URL');
  let text = input.trim();
  if (!/^[a-z][a-z0-9+.-]*:/i.test(text) && !text.startsWith('/') && !text.startsWith('.')) text = './' + text;
  let url;
  try { url = new URL(text, baseUrl); } catch { throw new PluginSandboxError(`Invalid plugin URL: ${input}`, 'E_URL'); }
  if (url.username || url.password) throw new PluginSandboxError('Plugin URLs must not contain credentials', 'E_URL');
  if (url.protocol !== 'https:' && url.protocol !== 'http:') {
    throw new PluginSandboxError('Plugins must be loaded from http or https URLs', 'E_URL');
  }
  if (url.protocol === 'http:' && !isLocalHostname(url.hostname)) {
    throw new PluginSandboxError('Plugins must use https (http is allowed only for localhost)', 'E_URL');
  }
  if (!/\.(?:js|mjs|json)$/i.test(url.pathname)) {
    throw new PluginSandboxError('Plugin URL must end in .js, .mjs or .json', 'E_URL');
  }
  const base = new URL(baseUrl);
  if (Array.isArray(policy.allowedOrigins) && policy.allowedOrigins.length) {
    let allowed;
    try {
      allowed = policy.allowedOrigins.map((entry) => new URL(entry, base).origin);
    } catch {
      throw new PluginSandboxError('The allowedOrigins policy contains an invalid origin', 'E_URL');
    }
    if (!allowed.includes(url.origin) && url.origin !== base.origin) {
      throw new PluginSandboxError(`Plugin origin ${url.origin} is not in the allowlist`, 'E_URL');
    }
  }
  return url.href;
}

function getHeader(response, name) {
  const headers = response && response.headers;
  if (!headers) return '';
  if (typeof headers.get === 'function') return headers.get(name) || '';
  const key = Object.keys(headers).find((entry) => entry.toLowerCase() === name.toLowerCase());
  return key ? String(headers[key]) : '';
}

export async function fetchPluginSource(url, options = {}) {
  const { fetchImpl = globalThis.fetch, maxBytes = MAX_PLUGIN_SOURCE_BYTES, timeoutMs = 8000, policy = {} } = options;
  if (typeof fetchImpl !== 'function') throw new PluginSandboxError('Fetching plugins is not available', 'E_FETCH');
  const controller = typeof AbortController === 'function' ? new AbortController() : null;
  const timer = controller ? setTimeout(() => controller.abort(), timeoutMs) : null;
  let response;
  try {
    response = await fetchImpl(url, {
      method: 'GET',
      credentials: 'omit',
      redirect: 'follow',
      ...(controller ? { signal: controller.signal } : {}),
    });
  } catch (error) {
    if (timer) clearTimeout(timer);
    throw new PluginSandboxError(`Could not fetch plugin: ${error && error.message ? error.message : error}`, 'E_FETCH');
  }
  try {
    if (!response || !response.ok) {
      throw new PluginSandboxError(`Plugin request failed (${response ? response.status : 'no response'})`, 'E_FETCH');
    }
    const finalUrl = response.url || url;
    const resolved = resolvePluginUrl(finalUrl, { ...policy, baseUrl: url });
    const declared = Number(getHeader(response, 'content-length'));
    if (Number.isFinite(declared) && declared > maxBytes) {
      throw new PluginSandboxError(`Plugin source is too large (${declared} bytes; limit ${maxBytes})`, 'E_SIZE');
    }
    const text = await response.text();
    const bytes = typeof TextEncoder !== 'undefined' ? new TextEncoder().encode(text).length : text.length;
    if (bytes > maxBytes) {
      throw new PluginSandboxError(`Plugin source is too large (${bytes} bytes; limit ${maxBytes})`, 'E_SIZE');
    }
    return { text, url: resolved, contentType: getHeader(response, 'content-type') };
  } finally {
    if (timer) clearTimeout(timer);
  }
}

/**
 * Replace comments and quoted strings with spaces (keeping offsets intact) so
 * import and API checks inspect code rather than text.
 */
export function maskPluginSource(source) {
  let out = '';
  let i = 0;
  const n = source.length;
  while (i < n) {
    const ch = source[i];
    const next = source[i + 1];
    if (ch === '/' && next === '/') {
      out += '  ';
      i += 2;
      while (i < n && source[i] !== '\n') { out += ' '; i++; }
      continue;
    }
    if (ch === '/' && next === '*') {
      out += '  ';
      i += 2;
      while (i < n && !(source[i] === '*' && source[i + 1] === '/')) {
        out += source[i] === '\n' ? '\n' : ' ';
        i++;
      }
      if (i < n) { out += '  '; i += 2; }
      continue;
    }
    if (ch === '"' || ch === "'" || ch === '`') {
      const quote = ch;
      out += quote;
      i++;
      while (i < n) {
        const current = source[i];
        if (current === '\\') {
          out += i + 1 < n ? '  ' : ' ';
          i += 2;
          continue;
        }
        if (current === quote) { out += quote; i++; break; }
        out += ' ';
        i++;
      }
      continue;
    }
    out += ch;
    i++;
  }
  return out;
}

function collectImportMatches(source, masked) {
  const items = [];
  const patterns = [
    { re: /\bfrom\s*(['"])( *)\1/g, kind: 'static' },
    { re: /\bimport\s*(['"])( *)\1/g, kind: 'static' },
    { re: /\bimport\s*\(\s*(['"])( *)\1\s*\)/g, kind: 'dynamic' },
  ];
  for (const { re, kind } of patterns) {
    let match;
    while ((match = re.exec(masked))) {
      const open = match.index + match[0].indexOf(match[1]);
      const close = open + 1 + match[2].length;
      items.push({ specifier: source.slice(open + 1, close), kind, start: open + 1, end: close });
    }
  }
  return items;
}

export function extractImportSpecifiers(source) {
  const masked = maskPluginSource(source);
  return collectImportMatches(source, masked).map(({ specifier, kind }) => ({ specifier, kind }));
}

function resolveImportUrl(specifier, baseUrl) {
  if (!/^(?:\.{0,2}\/|[a-z][a-z0-9+.-]*:)/i.test(specifier)) return null;
  try { return new URL(specifier, baseUrl); } catch { return null; }
}

/**
 * Check a plugin source before it runs: imports must resolve to an allowed
 * origin, dynamic imports must use a literal URL, and dangerous browser APIs
 * are rejected unless the manifest asks for network access.
 */
export function auditPluginSource(source, options = {}) {
  const { baseUrl, manifest = null, policy = {} } = options;
  if (typeof source !== 'string') throw new PluginSandboxError('Plugin source must be text', 'E_PARSE');
  if (!baseUrl) throw new PluginSandboxError('A plugin base URL is needed to check imports', 'E_URL');
  let base;
  try { base = new URL(baseUrl); } catch { throw new PluginSandboxError('Invalid plugin base URL', 'E_URL'); }
  const masked = maskPluginSource(source);
  const errors = [];
  const imports = [];
  const matches = collectImportMatches(source, masked);
  const dynamicLiteralCount = matches.filter((match) => match.kind === 'dynamic').length;
  const dynamicAny = (masked.match(/\bimport\s*\(/g) || []).length;
  if (dynamicAny > dynamicLiteralCount) {
    errors.push({ code: 'E_IMPORT', message: 'Dynamic import() must use a string literal URL' });
  }
  for (const match of matches) {
    const { specifier } = match;
    const resolved = resolveImportUrl(specifier, base);
    if (!resolved) {
      errors.push({ code: 'E_IMPORT', message: `Unsupported import "${specifier}": use a relative or absolute URL` });
      continue;
    }
    const fileAllowed = policy.allowFileUrls === true && resolved.protocol === 'file:' && base.protocol === 'file:';
    if (resolved.protocol !== 'https:' && resolved.protocol !== 'http:' && !fileAllowed) {
      errors.push({ code: 'E_IMPORT', message: `Unsupported import protocol in "${specifier}"` });
      continue;
    }
    if (resolved.protocol === 'http:' && !isLocalHostname(resolved.hostname)) {
      errors.push({ code: 'E_IMPORT', message: `Import "${specifier}" must use https` });
      continue;
    }
    if (!fileAllowed && resolved.origin !== base.origin) {
      errors.push({ code: 'E_IMPORT', message: `Cross-origin import "${specifier}" is not allowed` });
      continue;
    }
    imports.push({ specifier, kind: match.kind, url: resolved.href });
  }
  const referencesIdentifier = (name) => new RegExp(`(^|[^.\\w$])${name}\\b`).test(masked);
  const blocked = ['importScripts', 'XMLHttpRequest', 'WebSocket', 'EventSource', 'RTCPeerConnection', 'SharedWorker', 'Worker', 'indexedDB', 'sendBeacon'];
  for (const name of blocked) {
    if (referencesIdentifier(name)) {
      errors.push({ code: 'E_API', message: `${name} is not available in the plugin sandbox` });
    }
  }
  const allowsNetwork = !!manifest && Array.isArray(manifest.permissions) && manifest.permissions.includes('network');
  if (manifest && !allowsNetwork && new RegExp('(^|[^.\\w$])fetch\\b(?!\\s*:)').test(masked)) {
    errors.push({ code: 'E_NETWORK', message: 'Plugin uses fetch without the network permission' });
  }
  if (errors.length) {
    throw new PluginSandboxError(errors.map((entry) => entry.message).join('; '), errors[0].code);
  }
  return { ok: true, imports };
}

export function rewritePluginImports(source, baseUrl) {
  const masked = maskPluginSource(source);
  const matches = collectImportMatches(source, masked);
  const edits = [];
  const seen = new Set();
  for (const match of matches) {
    const resolved = resolveImportUrl(match.specifier, baseUrl);
    if (!resolved) continue;
    const href = resolved.href;
    if (href === match.specifier) continue;
    const key = `${match.start}:${match.end}`;
    if (seen.has(key)) continue;
    seen.add(key);
    edits.push({ start: match.start, end: match.end, text: href });
  }
  edits.sort((a, b) => b.start - a.start);
  let out = source;
  for (const edit of edits) out = out.slice(0, edit.start) + edit.text + out.slice(edit.end);
  return out;
}

export function createMemoryStorage() {
  const data = new Map();
  return {
    getItem(key) { return data.has(key) ? data.get(key) : null; },
    setItem(key, value) { data.set(key, String(value)); },
    removeItem(key) { data.delete(key); },
    keys() { return [...data.keys()]; },
  };
}

function storageKeys(backend) {
  if (!backend) return [];
  if (typeof backend.keys === 'function') return [...backend.keys()];
  if (typeof backend.length === 'number' && typeof backend.key === 'function') {
    const out = [];
    for (let i = 0; i < backend.length; i++) {
      const key = backend.key(i);
      if (key != null) out.push(key);
    }
    return out;
  }
  return [];
}

function textByteLength(text) {
  const value = String(text ?? '');
  if (typeof TextEncoder !== 'undefined') return new TextEncoder().encode(value).length;
  return value.length;
}

function scopedStorageKey(pluginId, key) {
  if (typeof key !== 'string' || !key || key.length > 120) {
    throw new PluginSandboxError('Plugin storage keys must be 1-120 characters', 'E_STORAGE');
  }
  return `eqe.plugin.${pluginId}.${encodeURIComponent(key)}`;
}

function permissionError(permission) {
  const error = new PluginSandboxError(`Plugin permission denied: ${permission}`, 'E_PERMISSION');
  return error;
}

function errorResult(error) {
  return {
    code: error && error.code ? error.code : 'E_API',
    message: error && error.message ? error.message : String(error),
  };
}

export function createPluginHost(options = {}) {
  const {
    api = {},
    policy = {},
    fetchImpl,
    isolateFactory,
    storage = createMemoryStorage(),
    onRegister,
    onApproval,
    toast,
  } = options;

  const policyBaseUrl = policy.baseUrl
    || (typeof location !== 'undefined' ? location.href : undefined)
    || 'http://localhost/';
  const maxSourceBytes = policy.maxSourceBytes ?? MAX_PLUGIN_SOURCE_BYTES;
  const timeoutMs = policy.timeoutMs ?? PLUGIN_TIMEOUT_MS;
  const records = new Map();
  const plugins = [];
  const pendingIds = new Set();
  const isolateFactoryResolved = isolateFactory || (() => createBrowserIsolate({ document: policy.document }));

  function notify(message, type = 'info', ms) {
    if (typeof api.toast === 'function') api.toast(message, type, ms);
    else if (typeof toast === 'function') toast(message, type, ms);
  }

  function storagePrefix(pluginId) { return `eqe.plugin.${pluginId}.`; }

  function storageGet(pluginId, key) {
    const scoped = scopedStorageKey(pluginId, key);
    const value = storage.getItem(scoped);
    return value == null ? null : String(value);
  }

  function storageSet(pluginId, key, value) {
    const scoped = scopedStorageKey(pluginId, key);
    if (typeof value !== 'string') throw new PluginSandboxError('Plugin storage values must be strings', 'E_STORAGE');
    const prefix = storagePrefix(pluginId);
    let used = 0;
    for (const existing of storageKeys(storage)) {
      if (!existing.startsWith(prefix)) continue;
      if (existing === scoped) continue;
      used += textByteLength(storage.getItem(existing));
    }
    if (used + textByteLength(value) > PLUGIN_STORAGE_LIMIT_BYTES) {
      throw new PluginSandboxError(`Plugin storage limit exceeded (${PLUGIN_STORAGE_LIMIT_BYTES} bytes)`, 'E_QUOTA');
    }
    try { storage.setItem(scoped, value); }
    catch { throw new PluginSandboxError(`Plugin storage limit exceeded (${PLUGIN_STORAGE_LIMIT_BYTES} bytes)`, 'E_QUOTA'); }
    return true;
  }

  function storageRemove(pluginId, key) {
    storage.removeItem(scopedStorageKey(pluginId, key));
    return true;
  }

  function storageList(pluginId) {
    const prefix = storagePrefix(pluginId);
    const out = [];
    for (const key of storageKeys(storage)) {
      if (!key.startsWith(prefix)) continue;
      try { out.push(decodeURIComponent(key.slice(prefix.length))); } catch { /* skip malformed keys */ }
    }
    return out;
  }

  function storageClear(pluginId) {
    const prefix = storagePrefix(pluginId);
    for (const key of storageKeys(storage)) {
      if (key.startsWith(prefix)) storage.removeItem(key);
    }
    return true;
  }

  function handleCall(state, method, args) {
    const permissions = state.permissions;
    const requirePermission = (permission) => {
      if (!permissions.has(permission)) throw permissionError(permission);
    };
    const list = Array.isArray(args) ? args : [];
    switch (method) {
      case 'toast': {
        requirePermission('notifications');
        const message = String(list[0] ?? '').slice(0, 500);
        if (typeof api.toast === 'function') api.toast(message, list[1] || 'info', list[2]);
        return true;
      }
      case 'insertLatex': {
        requirePermission('document:write');
        if (typeof api.insertLatex === 'function') api.insertLatex(String(list[0] ?? ''));
        return true;
      }
      case 'insertTemplate': {
        requirePermission('document:write');
        if (typeof api.insertTemplate === 'function') api.insertTemplate(list[0]);
        return true;
      }
      case 'registerTemplate': {
        requirePermission('templates');
        const result = validateTemplateSpec(list[0]);
        if (!result.ok) throw new PluginSandboxError(`Invalid template: ${result.errors.join(', ')}`, 'E_TEMPLATE');
        state.pendingTemplates.push(result.spec);
        return true;
      }
      case 'registerSymbol': {
        requirePermission('symbols');
        const result = validateSymbolSpec(list[0]);
        if (!result.ok) throw new PluginSandboxError(`Invalid symbol: ${result.errors.join(', ')}`, 'E_SYMBOL');
        state.pendingSymbols.push(result.spec);
        return true;
      }
      case 'getDoc': {
        requirePermission('document:read');
        return api.doc ?? null;
      }
      case 'getLatex': {
        requirePermission('document:read');
        return api.latex ?? null;
      }
      case 'translate': {
        requirePermission('render');
        if (typeof api.translate !== 'function') return '';
        return api.translate(String(list[0] ?? ''), list[1] ?? api.doc) ?? '';
      }
      case 'render': {
        requirePermission('render');
        if (typeof api.render !== 'function') return '';
        return api.render(list[0] ?? api.doc) ?? '';
      }
      case 'storage.get': {
        requirePermission('storage');
        return storageGet(state.manifest.id, String(list[0] ?? ''));
      }
      case 'storage.set': {
        requirePermission('storage');
        return storageSet(state.manifest.id, String(list[0] ?? ''), list[1]);
      }
      case 'storage.removeItem': {
        requirePermission('storage');
        return storageRemove(state.manifest.id, String(list[0] ?? ''));
      }
      case 'storage.keys': {
        requirePermission('storage');
        return storageList(state.manifest.id);
      }
      case 'storage.clear': {
        requirePermission('storage');
        return storageClear(state.manifest.id);
      }
      default:
        throw new PluginSandboxError(`Unknown plugin API method: ${method}`, 'E_UNKNOWN_METHOD');
    }
  }

  function validateAndCollectTemplates(rawList) {
    const templates = [];
    const seen = new Set();
    for (const raw of rawList) {
      const result = validateTemplateSpec(raw);
      if (!result.ok) throw new PluginSandboxError(`Invalid template: ${result.errors.join(', ')}`, 'E_TEMPLATE');
      if (seen.has(result.spec.id)) continue;
      seen.add(result.spec.id);
      templates.push(result.spec);
    }
    return templates;
  }

  function validateAndCollectSymbols(rawList) {
    const symbols = [];
    for (const raw of rawList) {
      const result = validateSymbolSpec(raw);
      if (!result.ok) throw new PluginSandboxError(`Invalid symbol: ${result.errors.join(', ')}`, 'E_SYMBOL');
      symbols.push(result.spec);
    }
    return symbols;
  }

  function commitRecord(record) {
    for (const template of record.templates) {
      if (typeof api.registerTemplate === 'function') api.registerTemplate(template);
    }
    for (const symbol of record.symbols) {
      if (typeof api.registerSymbol === 'function') api.registerSymbol(symbol);
    }
    records.set(record.manifest.id, record);
    plugins.push(record);
    pendingIds.delete(record.manifest.id);
    if (typeof onRegister === 'function') {
      try { onRegister(record); } catch (error) { console.error('Plugin registration callback failed', error); }
    }
    return record;
  }

  async function requestApproval(info, override) {
    if (typeof override === 'function') return !!(await override(info));
    if (typeof onApproval === 'function') return !!(await onApproval(info));
    return policy.autoApprove === true;
  }

  async function loadDeclarative(raw, url, approvalOverride) {
    if (!isPlainObject(raw)) throw new PluginSandboxError('Plugin JSON must contain an object', 'E_PARSE');
    const validation = validateManifest(raw.manifest);
    if (!validation.ok) throw new PluginSandboxError(`Invalid plugin manifest: ${validation.errors.join('; ')}`, 'E_MANIFEST');
    const manifest = validation.manifest;
    if (records.has(manifest.id) || pendingIds.has(manifest.id)) {
      throw new PluginSandboxError(`Plugin already loaded: ${manifest.id}`, 'E_DUPLICATE');
    }
    const permissions = new Set(manifest.permissions);
    const rawTemplates = Array.isArray(raw.templates) ? raw.templates : [];
    const rawSymbols = Array.isArray(raw.symbols) ? raw.symbols : [];
    if (rawTemplates.length && !permissions.has('templates')) {
      throw new PluginSandboxError('Plugin declares templates without the templates permission', 'E_PERMISSION');
    }
    if (rawSymbols.length && !permissions.has('symbols')) {
      throw new PluginSandboxError('Plugin declares symbols without the symbols permission', 'E_PERMISSION');
    }
    const templates = validateAndCollectTemplates(rawTemplates);
    const symbols = validateAndCollectSymbols(rawSymbols);
    pendingIds.add(manifest.id);
    try {
      const approved = await requestApproval({
        manifest,
        permissions: manifest.permissions,
        sourceUrl: url,
        kind: 'json',
      }, approvalOverride);
      if (!approved) throw new PluginSandboxError('Plugin load was cancelled', 'E_DENIED');
      return commitRecord({
        manifest,
        permissions: manifest.permissions.slice(),
        sandboxed: false,
        kind: 'json',
        sourceUrl: url,
        templates,
        symbols,
        warnings: [],
        loadedAt: Date.now(),
      });
    } catch (error) {
      pendingIds.delete(manifest.id);
      throw error;
    }
  }

  function loadCodePlugin(sourceText, url, approvalOverride) {
    auditPluginSource(sourceText, { baseUrl: url, policy: { ...policy, baseUrl: url } });
    const preparedSource = rewritePluginImports(sourceText, url);
    return new Promise((resolve, reject) => {
      let isolate;
      try {
        isolate = isolateFactoryResolved();
      } catch (error) {
        reject(new PluginSandboxError(`Could not start the plugin sandbox: ${error && error.message ? error.message : error}`, 'E_SANDBOX'));
        return;
      }
      let settled = false;
      let phase = 'loading';
      let timer = null;
      const state = {
        manifest: null,
        permissions: new Set(),
        pendingTemplates: [],
        pendingSymbols: [],
      };
      const cleanup = () => {
        if (timer) { clearTimeout(timer); timer = null; }
        try { isolate.terminate(); } catch { /* ignore */ }
      };
      const fail = (error) => {
        if (settled) return;
        settled = true;
        if (state.manifest) pendingIds.delete(state.manifest.id);
        cleanup();
        reject(error instanceof PluginSandboxError ? error : new PluginSandboxError(error && error.message ? error.message : String(error), 'E_PLUGIN'));
      };
      const succeed = (record) => {
        if (settled) return;
        settled = true;
        cleanup();
        resolve(record);
      };
      const send = (message) => {
        if (settled) return;
        isolate.post(message);
      };
      timer = setTimeout(() => {
        fail(new PluginSandboxError(`Plugin did not finish loading within ${timeoutMs} ms`, 'E_TIMEOUT'));
      }, timeoutMs);

      isolate.onMessage(async (message) => {
        if (settled || !message || message.__eqePlugin !== 'eqe-plugin-isolate') return;
        try {
          if (message.type === 'error') {
            fail(new PluginSandboxError(String(message.message || 'Plugin failed'), 'E_PLUGIN'));
            return;
          }
          if (message.type === 'manifest') {
            if (phase !== 'loading') return;
            const validation = validateManifest(message.manifest);
            if (!validation.ok) {
              fail(new PluginSandboxError(`Invalid plugin manifest: ${validation.errors.join('; ')}`, 'E_MANIFEST'));
              return;
            }
            const manifest = validation.manifest;
            if (records.has(manifest.id) || pendingIds.has(manifest.id)) {
              fail(new PluginSandboxError(`Plugin already loaded: ${manifest.id}`, 'E_DUPLICATE'));
              return;
            }
            try {
              auditPluginSource(sourceText, { baseUrl: url, manifest, policy: { ...policy, baseUrl: url } });
            } catch (error) {
              fail(error);
              return;
            }
            state.manifest = manifest;
            state.permissions = new Set(manifest.permissions);
            pendingIds.add(manifest.id);
            phase = 'approving';
            if (timer) { clearTimeout(timer); timer = null; }
            let approved;
            try {
              approved = await requestApproval({
                manifest,
                permissions: manifest.permissions,
                sourceUrl: url,
                kind: 'module',
              }, approvalOverride);
            } catch (error) {
              fail(error);
              return;
            }
            if (settled) return;
            if (!approved) {
              fail(new PluginSandboxError('Plugin load was cancelled', 'E_DENIED'));
              return;
            }
            phase = 'installing';
            timer = setTimeout(() => {
              fail(new PluginSandboxError(`Plugin did not finish loading within ${timeoutMs} ms`, 'E_TIMEOUT'));
            }, timeoutMs);
            send({
              __eqePlugin: 'eqe-plugin-host',
              type: 'init',
              permissions: manifest.permissions,
              networkOrigins: manifest.permissions.includes('network') ? manifest.allowedOrigins : [],
              snapshot: manifest.permissions.includes('document:read')
                ? { doc: api.doc ?? null, latex: api.latex ?? null }
                : null,
            });
            return;
          }
          if (message.type === 'call') {
            if (phase !== 'installing') {
              send({
                __eqePlugin: 'eqe-plugin-host',
                type: 'response',
                id: message.id,
                ok: false,
                error: { code: 'E_STATE', message: 'Plugin API is not available in this state' },
              });
              return;
            }
            try {
              const value = handleCall(state, message.method, message.args);
              send({
                __eqePlugin: 'eqe-plugin-host',
                type: 'response',
                id: message.id,
                ok: true,
                value: value === undefined ? null : value,
              });
            } catch (error) {
              send({
                __eqePlugin: 'eqe-plugin-host',
                type: 'response',
                id: message.id,
                ok: false,
                error: errorResult(error),
              });
            }
            return;
          }
          if (message.type === 'ready') {
            if (phase !== 'installing') return;
            const manifest = state.manifest;
            const permissions = state.permissions;
            const payload = isPlainObject(message.payload) ? message.payload : {};
            const rawTemplates = [...state.pendingTemplates, ...(Array.isArray(payload.templates) ? payload.templates : [])];
            const rawSymbols = [...state.pendingSymbols, ...(Array.isArray(payload.symbols) ? payload.symbols : [])];
            const hasPayloadTemplates = Array.isArray(payload.templates) && payload.templates.length > 0;
            const hasPayloadSymbols = Array.isArray(payload.symbols) && payload.symbols.length > 0;
            if (hasPayloadTemplates && !permissions.has('templates')) {
              fail(new PluginSandboxError('Plugin declares templates without the templates permission', 'E_PERMISSION'));
              return;
            }
            if (hasPayloadSymbols && !permissions.has('symbols')) {
              fail(new PluginSandboxError('Plugin declares symbols without the symbols permission', 'E_PERMISSION'));
              return;
            }
            let templates;
            let symbols;
            try {
              templates = validateAndCollectTemplates(rawTemplates);
              symbols = validateAndCollectSymbols(rawSymbols);
            } catch (error) {
              fail(error);
              return;
            }
            const warnings = Array.isArray(payload.warnings)
              ? payload.warnings.filter((entry) => typeof entry === 'string').slice(0, 50)
              : [];
            const record = commitRecord({
              manifest,
              permissions: manifest.permissions.slice(),
              sandboxed: true,
              kind: 'module',
              sourceUrl: url,
              templates,
              symbols,
              warnings,
              loadedAt: Date.now(),
            });
            succeed(record);
          }
        } catch (error) {
          fail(error);
        }
      });

      send({
        __eqePlugin: 'eqe-plugin-host',
        type: 'load',
        source: preparedSource,
        baseUrl: url,
      });
    });
  }

  async function loadFromUrl(input, loadOptions = {}) {
    const baseUrl = loadOptions.baseUrl || policyBaseUrl;
    const url = resolvePluginUrl(input, { ...policy, baseUrl });
    let source;
    try {
      source = await fetchPluginSource(url, {
        fetchImpl: loadOptions.fetchImpl || fetchImpl,
        maxBytes: maxSourceBytes,
        timeoutMs: policy.fetchTimeoutMs ?? 8000,
        policy: { ...policy, baseUrl },
      });
    } catch (error) {
      if (error instanceof PluginSandboxError) throw error;
      throw new PluginSandboxError(`Could not fetch plugin: ${error && error.message ? error.message : error}`, 'E_FETCH');
    }
    const isJson = /\.json$/i.test(url) || /json/i.test(source.contentType || '');
    if (isJson) {
      let raw;
      try { raw = JSON.parse(source.text); }
      catch { throw new PluginSandboxError('Plugin JSON is not valid JSON', 'E_PARSE'); }
      return loadDeclarative(raw, source.url || url, loadOptions.onApproval);
    }
    return loadCodePlugin(source.text, source.url || url, loadOptions.onApproval);
  }

  return {
    policy: { ...policy, baseUrl: policyBaseUrl, maxSourceBytes, timeoutMs },
    plugins,
    loadFromUrl,
    getPlugin(id) { return records.get(id) || null; },
    getPlugins() { return plugins.slice(); },
    describePermissions,
  };
}

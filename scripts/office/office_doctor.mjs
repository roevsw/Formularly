#!/usr/bin/env node
// Check that this computer and this checkout are ready for the Office add-ins.
//
// The checker inspects the Word and PowerPoint manifests, the files they point at,
// the local HTTPS/HTTP server, the development certificate and the system
// registration for formularly:// links and .eqe files. It runs the same checks on
// every operating system; checks that need Windows or macOS report SKIP elsewhere.
// Nothing here needs Microsoft Word or PowerPoint: those steps are in
// docs/TEST-PLAN-WORD-POWERPOINT.md.
//
// Examples:
//   node scripts/office/office_doctor.mjs
//   node scripts/office/office_doctor.mjs --https
//   node scripts/office/office_doctor.mjs --live https://localhost:8443
//   node scripts/office/office_doctor.mjs --json > readiness.json

import crypto from 'node:crypto';
import fs from 'node:fs';
import http from 'node:http';
import https from 'node:https';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import tls from 'node:tls';
import zlib from 'node:zlib';
import { spawn, spawnSync } from 'node:child_process';
import { fileURLToPath, pathToFileURL } from 'node:url';
import * as cert from './office_cert.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
export const REPO_ROOT = path.resolve(HERE, '..', '..');

export const WORD_MANIFEST = 'office/word-addin/manifest.xml';
export const POWERPOINT_MANIFEST = 'office/powerpoint-addin/manifest.xml';
export const OFFICE_JS = 'https://appsforoffice.microsoft.com/lib/1/hosted/office.js';
export const EXPECTED_PANES = {
  word: {
    html: 'office/word-addin/taskpane.html',
    ids: ['latex', 'display', 'preview', 'btn-insert', 'btn-update', 'btn-load', 'host-badge', 'status', 'msg', 'eq-id', 'rev'],
    module: 'office/shared/word-addin.js',
  },
  powerpoint: {
    html: 'office/powerpoint-addin/taskpane.html',
    ids: ['latex', 'preview', 'btn-slide', 'btn-meta', 'btn-load', 'host-badge', 'status', 'msg'],
    module: 'office/shared/pptx-addin.js',
  },
};

export class Report {
  constructor() {
    this.checks = [];
  }

  add(group, status, checkId, title, detail = '') {
    this.checks.push({ group, status, id: checkId, title, detail: String(detail ?? '') });
  }

  ok(group, id, title, detail = '') { this.add(group, 'PASS', id, title, detail); }
  fail(group, id, title, detail = '') { this.add(group, 'FAIL', id, title, detail); }
  warn(group, id, title, detail = '') { this.add(group, 'WARN', id, title, detail); }
  skip(group, id, title, detail = '') { this.add(group, 'SKIP', id, title, detail); }

  check(group, id, title, condition, detail = '') {
    (condition ? this.ok : this.fail).call(this, group, id, title, detail);
    return Boolean(condition);
  }

  counts() {
    const counts = { pass: 0, fail: 0, warn: 0, skip: 0, total: this.checks.length };
    for (const item of this.checks) {
      const key = item.status.toLowerCase();
      counts[key] = (counts[key] || 0) + 1;
    }
    return counts;
  }
}

// --- small helpers -------------------------------------------------------------

export function localName(tag) {
  const index = tag.indexOf(':');
  return index >= 0 ? tag.slice(index + 1) : tag;
}

function decodeEntities(text) {
  return text.replace(/&(#x[0-9a-fA-F]+|#[0-9]+|amp|lt|gt|quot|apos);/g, (match, body) => {
    if (body === 'amp') return '&';
    if (body === 'lt') return '<';
    if (body === 'gt') return '>';
    if (body === 'quot') return '"';
    if (body === 'apos') return "'";
    if (body.startsWith('#x') || body.startsWith('#X')) return String.fromCodePoint(parseInt(body.slice(2), 16));
    if (body.startsWith('#')) return String.fromCodePoint(parseInt(body.slice(1), 10));
    return match;
  });
}

function parseAttributes(text) {
  const attrs = {};
  const pattern = /([^\s=]+)\s*=\s*(?:"([^"]*)"|'([^']*)')/g;
  let match;
  while ((match = pattern.exec(text)) !== null) {
    attrs[match[1]] = decodeEntities(match[2] !== undefined ? match[2] : match[3]);
  }
  return attrs;
}

// Minimal well-formed XML reader: enough for Office manifests and plist files.
export function parseXml(text) {
  const source = String(text);
  let pos = 0;
  const root = { tag: '#document', local: '#document', attrs: {}, children: [], text: '' };
  const stack = [root];
  while (pos < source.length) {
    const lt = source.indexOf('<', pos);
    if (lt === -1) {
      const tail = source.slice(pos);
      if (tail.trim()) stack[stack.length - 1].text += decodeEntities(tail);
      break;
    }
    if (lt > pos) {
      const chunk = source.slice(pos, lt);
      if (chunk.trim()) stack[stack.length - 1].text += decodeEntities(chunk);
    }
    if (source.startsWith('<!--', lt)) {
      const end = source.indexOf('-->', lt + 4);
      if (end === -1) throw new Error('unterminated XML comment');
      pos = end + 3;
      continue;
    }
    if (source.startsWith('<![CDATA[', lt)) {
      const end = source.indexOf(']]>', lt + 9);
      if (end === -1) throw new Error('unterminated CDATA block');
      stack[stack.length - 1].text += source.slice(lt + 9, end);
      pos = end + 3;
      continue;
    }
    if (source.startsWith('<?', lt)) {
      const end = source.indexOf('?>', lt + 2);
      if (end === -1) throw new Error('unterminated processing instruction');
      pos = end + 2;
      continue;
    }
    if (source.startsWith('<!', lt)) {
      const end = source.indexOf('>', lt + 2);
      if (end === -1) throw new Error('unterminated declaration');
      pos = end + 1;
      continue;
    }
    const gt = source.indexOf('>', lt + 1);
    if (gt === -1) throw new Error('unterminated XML tag');
    let inner = source.slice(lt + 1, gt);
    pos = gt + 1;
    if (inner.startsWith('/')) {
      const name = inner.slice(1).trim();
      const top = stack.pop();
      if (stack.length === 0 || top.tag !== name) {
        throw new Error(`mismatched closing tag </${name}>`);
      }
      continue;
    }
    const selfClosing = inner.endsWith('/');
    if (selfClosing) inner = inner.slice(0, -1);
    const space = inner.search(/\s/);
    const name = space === -1 ? inner : inner.slice(0, space);
    if (!name) throw new Error('empty XML tag name');
    const attrs = space === -1 ? {} : parseAttributes(inner.slice(space + 1));
    const node = {
      tag: name,
      local: localName(name).toLowerCase(),
      attrs,
      children: [],
      text: '',
    };
    stack[stack.length - 1].children.push(node);
    if (!selfClosing) stack.push(node);
  }
  if (stack.length !== 1) throw new Error(`unclosed XML element <${stack[stack.length - 1].tag}>`);
  if (root.children.length !== 1) throw new Error('XML document must have one root element');
  return root.children[0];
}

export function elements(root, name) {
  const wanted = name.toLowerCase();
  const out = [];
  const walk = (node) => {
    for (const child of node.children) {
      if (child.local === wanted || localName(child.tag).toLowerCase() === wanted) out.push(child);
      walk(child);
    }
  };
  walk(root);
  return out;
}

export function first(root, name) {
  const found = elements(root, name);
  return found.length ? found[0] : null;
}

export function textOf(el) {
  return el ? String(el.text || '').trim() : '';
}

export function attrOf(el, name) {
  if (!el) return '';
  const wanted = name.toLowerCase();
  for (const [key, value] of Object.entries(el.attrs || {})) {
    if (localName(key).toLowerCase() === wanted) return value;
  }
  return '';
}

export function splitUrl(url) {
  const match = /^([a-zA-Z][a-zA-Z0-9+.-]*):\/\/([^/?#]*)([^?#]*)(\?[^#]*)?(#.*)?$/.exec(String(url));
  if (!match) return { scheme: '', host: '', hostname: '', port: null, path: '', query: '', href: String(url) };
  const scheme = match[1].toLowerCase();
  const host = match[2];
  const pathPart = match[3] || '';
  const query = match[4] ? match[4].slice(1) : '';
  let hostname = host;
  let portText = '';
  if (host.startsWith('[')) {
    const close = host.indexOf(']');
    hostname = host.slice(1, close);
    if (host[close + 1] === ':') portText = host.slice(close + 2);
  } else if (host.includes(':')) {
    const split = host.lastIndexOf(':');
    hostname = host.slice(0, split);
    portText = host.slice(split + 1);
  }
  let port = portText ? Number(portText) : null;
  if (port === null) {
    if (scheme === 'https') port = 443;
    else if (scheme === 'http') port = 80;
  }
  return { scheme, host, hostname: hostname.toLowerCase(), port, path: pathPart || '/', query, href: String(url) };
}

export function originOf(url) {
  const parsed = splitUrl(url);
  return [parsed.scheme, parsed.hostname, parsed.port];
}

export function isGuid(value) {
  return /^\{?[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\}?$/.test(String(value).trim());
}

export function pngSize(data) {
  if (!data || data.length < 24) return null;
  const signature = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
  if (!data.subarray(0, 8).equals(signature)) return null;
  if (data.subarray(12, 16).toString('ascii') !== 'IHDR') return null;
  return [data.readUInt32BE(16), data.readUInt32BE(20)];
}

export function readVersion(repo) {
  const init = path.join(repo, 'equation_editor', '__init__.py');
  if (fs.existsSync(init)) {
    const match = /__version__\s*=\s*['"]([^'"]+)['"]/.exec(fs.readFileSync(init, 'utf8'));
    if (match) return [match[1], path.relative(repo, init)];
  }
  const rust = path.join(repo, 'native', 'crates', 'formularly-core', 'src', 'lib.rs');
  if (fs.existsSync(rust)) {
    const match = /PRODUCT_VERSION\s*:\s*&str\s*=\s*"([^"]+)"/.exec(fs.readFileSync(rust, 'utf8'));
    if (match) return [match[1], path.relative(repo, rust)];
  }
  const packageFile = path.join(repo, 'package.json');
  if (fs.existsSync(packageFile)) {
    try {
      const data = JSON.parse(fs.readFileSync(packageFile, 'utf8'));
      if (data.version) return [String(data.version), 'package.json'];
    } catch { /* ignore an unreadable package file */ }
  }
  return ['', ''];
}

export function urlToRepoFile(url, repo) {
  const parsed = splitUrl(url);
  let pathname = parsed.path || '/';
  try { pathname = decodeURIComponent(pathname); } catch { /* keep undecoded */ }
  let target;
  let base;
  if (pathname.startsWith('/office/')) {
    target = path.resolve(repo, 'office', pathname.slice('/office/'.length));
    base = path.resolve(repo, 'office');
  } else if (pathname.startsWith('/app/')) {
    target = path.resolve(repo, 'app', pathname.slice('/app/'.length));
    base = path.resolve(repo, 'app');
  } else if (pathname === '/') {
    target = path.resolve(repo, 'app', 'index.html');
    base = path.resolve(repo, 'app');
  } else {
    target = path.resolve(repo, 'app', pathname.replace(/^\/+/, ''));
    base = path.resolve(repo, 'app');
  }
  const relative = path.relative(base, target);
  if (relative.startsWith('..') || path.isAbsolute(relative)) return null;
  return target;
}

export function rewriteUrl(url, origin) {
  const parsed = splitUrl(url);
  const base = splitUrl(origin);
  let pathname = parsed.path || '/';
  if (base.path && base.path !== '/') pathname = base.path.replace(/\/+$/, '') + pathname;
  const query = parsed.query ? `?${parsed.query}` : '';
  return `${base.scheme}://${base.host}${pathname}${query}`;
}

// --- manifest validation -------------------------------------------------------

export function collectManifestUrls(root) {
  const urls = [];
  for (const name of ['SourceLocation', 'IconUrl', 'HighResolutionIconUrl', 'SupportUrl']) {
    for (const el of elements(root, name)) {
      const value = textOf(el) || attrOf(el, 'DefaultValue');
      if (value) urls.push([name, value, name]);
    }
  }
  for (const el of elements(root, 'AppDomain')) {
    const value = textOf(el);
    if (value) urls.push(['AppDomain', value, 'AppDomain']);
  }
  for (const el of elements(root, 'Url')) {
    const value = attrOf(el, 'DefaultValue');
    if (value) urls.push([`Resource url ${attrOf(el, 'id')}`, value, 'Url']);
  }
  for (const el of elements(root, 'Image')) {
    const value = attrOf(el, 'DefaultValue');
    if (value && (value.startsWith('http://') || value.startsWith('https://'))) {
      urls.push([`Resource image ${attrOf(el, 'id')}`, value, 'Image']);
    }
  }
  return urls;
}

export function validateManifest(report, repo, manifestRel, expectedHost, baseUrl, expectVersion) {
  const hostKey = expectedHost.toLowerCase();
  const group = `manifest:${hostKey}`;
  const file = path.join(repo, manifestRel);
  const result = { path: file, urls: [], ids: [], version: '', id: '' };
  if (!fs.existsSync(file) || !fs.statSync(file).isFile()) {
    report.fail(group, `manifest.${hostKey}.exists`, 'Manifest file exists', String(file));
    return result;
  }
  const raw = fs.readFileSync(file, 'utf8');
  let root;
  try {
    root = parseXml(raw);
  } catch (exc) {
    report.fail(group, `manifest.${hostKey}.xml`, 'Manifest is well-formed XML', String(exc.message || exc));
    return result;
  }
  report.ok(group, `manifest.${hostKey}.xml`, 'Manifest is well-formed XML', manifestRel);
  report.check(group, `manifest.${hostKey}.root`, 'Root element is OfficeApp',
    root.local === 'officeapp', `found <${root.local}>`);
  let xsiType = '';
  for (const [key, value] of Object.entries(root.attrs)) {
    if (key.split(':').pop().toLowerCase() === 'type') xsiType = value;
  }
  report.check(group, `manifest.${hostKey}.type`, 'xsi:type is TaskPaneApp',
    xsiType.endsWith('TaskPaneApp'), xsiType || 'missing');
  report.check(group, `manifest.${hostKey}.namespace`, 'Office app namespace is declared',
    root.tag.includes('schemas.microsoft.com/office/appforoffice') || Object.keys(root.attrs).some((key) => key === 'xmlns' && root.attrs[key].includes('schemas.microsoft.com/office/appforoffice')),
    root.tag);

  const manifestId = textOf(first(root, 'Id'));
  result.id = manifestId;
  report.check(group, `manifest.${hostKey}.id`, 'Id is a GUID', isGuid(manifestId), manifestId || 'missing');

  const version = textOf(first(root, 'Version'));
  result.version = version;
  report.check(group, `manifest.${hostKey}.version.format`, 'Version has four numeric parts',
    /^\d+\.\d+\.\d+\.\d+$/.test(version), version || 'missing');
  if (expectVersion) {
    report.check(group, `manifest.${hostKey}.version.match`, 'Version matches the application version',
      version === expectVersion, `manifest ${version || '?'}, application ${expectVersion}`);
  } else {
    report.skip(group, `manifest.${hostKey}.version.match`, 'Version matches the application version',
      'no application version could be read');
  }

  const hosts = elements(root, 'Host').map((el) => attrOf(el, 'Name')).filter(Boolean);
  report.check(group, `manifest.${hostKey}.host`, `Host is ${expectedHost}`,
    hosts.includes(expectedHost), `hosts: ${hosts.join(', ') || 'none'}`);

  const permissions = textOf(first(root, 'Permissions'));
  report.check(group, `manifest.${hostKey}.permissions`, 'Permissions allow document edits',
    permissions === 'ReadWriteDocument', permissions || 'missing');

  for (const label of ['ProviderName', 'DisplayName', 'Description', 'DefaultLocale']) {
    const element = first(root, label);
    const value = textOf(element) || attrOf(element, 'DefaultValue');
    report.check(group, `manifest.${hostKey}.${label.toLowerCase()}`, `${label} is present`,
      Boolean(value), value.slice(70));
  }

  const urls = collectManifestUrls(root);
  result.urls = urls;
  const baseOrigin = originOf(baseUrl);
  const allowedOrigins = new Set([
    baseOrigin.join('|'),
    [baseOrigin[0] === 'https' ? 'https' : baseOrigin[0], '127.0.0.1', baseOrigin[2]].join('|'),
  ]);
  const badScheme = [];
  const badOrigin = [];
  const missingFiles = [];
  const iconMismatch = [];
  const pageUrls = [];
  for (const [context, url, kind] of urls) {
    const [scheme, host, port] = originOf(url);
    if (scheme !== 'https') {
      badScheme.push(`${context}=${url}`);
      continue;
    }
    if (!allowedOrigins.has([scheme, host, port].join('|'))) {
      badOrigin.push(`${context}=${url}`);
      continue;
    }
    if (kind === 'SourceLocation' || kind === 'Url' || kind === 'Image'
      || context === 'IconUrl' || context === 'HighResolutionIconUrl') {
      const local = urlToRepoFile(url, repo);
      if (local === null || !fs.existsSync(local) || !fs.statSync(local).isFile()) {
        missingFiles.push(`${context} -> ${url}`);
        continue;
      }
      if (kind === 'SourceLocation' || kind === 'Url') pageUrls.push([context, url]);
      if (local.toLowerCase().endsWith('.png')) {
        const size = pngSize(fs.readFileSync(local));
        let wanted = null;
        const nameMatch = /icon-(\d+)/.exec(path.basename(local));
        if (nameMatch) wanted = Number(nameMatch[1]);
        if (size && wanted && (size[0] !== wanted || size[1] !== wanted)) {
          iconMismatch.push(`${path.basename(local)} is ${size[0]}x${size[1]}, expected ${wanted}x${wanted}`);
        }
      }
    }
  }
  report.check(group, `manifest.${hostKey}.https`, 'Every URL uses https://',
    badScheme.length === 0, badScheme.slice(0, 4).join('; ') || `${urls.length} URLs checked`);
  report.check(group, `manifest.${hostKey}.origin`, `Every URL uses the expected origin (${baseUrl})`,
    badOrigin.length === 0, badOrigin.slice(0, 4).join('; ') || 'all on the expected host');
  report.check(group, `manifest.${hostKey}.files`, 'Every manifest file exists in the checkout',
    missingFiles.length === 0, missingFiles.slice(0, 4).join('; ') || `${pageUrls.length} URLs resolve to files`);
  report.check(group, `manifest.${hostKey}.icons`, 'Icon PNG sizes match their names',
    iconMismatch.length === 0, iconMismatch.slice(0, 4).join('; ') || 'all icon sizes match');

  const overrides = elements(root, 'VersionOverrides');
  report.check(group, `manifest.${hostKey}.overrides`, 'VersionOverrides is present', overrides.length > 0,
    `${overrides.length} block(s)`);
  const all = [];
  const collect = (node) => {
    all.push(node);
    for (const child of node.children) collect(child);
  };
  collect(root);
  const resids = [...new Set(all.flatMap((el) => Object.entries(el.attrs || {})
    .filter(([key]) => key.split(':').pop().toLowerCase() === 'resid')
    .map(([, value]) => value)).filter(Boolean))].sort();
  const resourceIds = new Set();
  for (const el of all) {
    if (['string', 'image', 'url'].includes(el.local) && attrOf(el, 'id')) resourceIds.add(attrOf(el, 'id'));
  }
  const missingResids = resids.filter((resid) => !resourceIds.has(resid));
  report.check(group, `manifest.${hostKey}.resources`, 'Every resid resolves to a resource',
    resids.length > 0 && missingResids.length === 0,
    missingResids.length ? `missing: ${missingResids.slice(0, 6).join(', ')}` : `${resids.length} resids, ${resourceIds.size} resources`);
  const controls = all.filter((el) => el.local === 'control');
  report.check(group, `manifest.${hostKey}.controls`, 'Ribbon commands are defined',
    controls.length >= 2, `${controls.length} controls`);
  const surfaces = all.filter((el) => el.local === 'extensionpoint' && attrOf(el, 'type').toLowerCase().includes('primarycommandsurface'));
  report.check(group, `manifest.${hostKey}.surface`, 'Primary command surface is declared',
    surfaces.length > 0, `${surfaces.length} extension point(s)`);
  return result;
}

// --- task pane pages -----------------------------------------------------------

export function htmlAssets(html) {
  const ids = new Set();
  const assets = [];
  const scripts = [];
  const tagPattern = /<([a-zA-Z][\w:-]*)([^>]*)>/g;
  let match;
  while ((match = tagPattern.exec(html)) !== null) {
    const tag = match[1].toLowerCase();
    const attrs = parseAttributes(match[2]);
    if (attrs.id) ids.add(attrs.id);
    if (tag === 'script' && attrs.src) {
      scripts.push(attrs.src);
      assets.push(['script', attrs.src]);
    }
    if (tag === 'link' && attrs.href) assets.push(['link', attrs.href]);
    if (tag === 'img' && attrs.src) assets.push(['img', attrs.src]);
  }
  return { ids, assets, scripts };
}

export function checkTaskpane(report, repo, host, manifest) {
  const group = `taskpane:${host}`;
  const info = EXPECTED_PANES[host];
  const pages = [];
  for (const [, url, kind] of manifest.urls || []) {
    if ((kind === 'SourceLocation' || kind === 'Url') && url.toLowerCase().match(/\.html?$/)) {
      const local = urlToRepoFile(url, repo);
      if (local && fs.existsSync(local) && fs.statSync(local).isFile() && !pages.includes(local)) pages.push(local);
    }
  }
  const expectedHtml = path.resolve(repo, info.html);
  if (!pages.includes(expectedHtml) && fs.existsSync(expectedHtml)) pages.unshift(expectedHtml);
  if (pages.length === 0) {
    report.fail(group, `taskpane.${host}.pages`, 'Task pane pages found', info.html);
    return;
  }
  report.ok(group, `taskpane.${host}.pages`, 'Task pane pages found', `${pages.length} page(s)`);
  let sharedIds = new Set();
  for (const page of pages) {
    const pagePath = page;
    const name = path.basename(pagePath);
    let parsed;
    try {
      parsed = htmlAssets(fs.readFileSync(pagePath, 'utf8'));
    } catch (exc) {
      report.fail(group, `taskpane.${host}.${name}.parse`, 'Task pane HTML parses', String(exc.message || exc));
      continue;
    }
    report.check(group, `taskpane.${host}.${name}.officejs`, 'Loads the Office.js runtime',
      parsed.scripts.includes(OFFICE_JS), parsed.scripts.join(', ').slice(0, 120) || 'no script tags');
    const missing = [];
    const external = [];
    for (const [, ref] of parsed.assets) {
      if (ref.startsWith('http://') || ref.startsWith('https://') || ref.startsWith('//') || ref.startsWith('data:') || ref.startsWith('#')) {
        external.push(ref);
        continue;
      }
      const clean = ref.split('?')[0].split('#')[0];
      const target = path.resolve(path.dirname(pagePath), clean);
      if (!fs.existsSync(target) || !fs.statSync(target).isFile()) missing.push(ref);
    }
    report.check(group, `taskpane.${host}.${name}.assets`, 'Relative scripts and styles exist',
      missing.length === 0, missing.length ? `missing: ${missing.slice(0, 5).join(', ')}` : `${parsed.assets.length - external.length} local asset(s)`);
    if (name === 'taskpane.html') sharedIds = parsed.ids;
  }
  const wanted = info.ids.filter((id) => !sharedIds.has(id));
  report.check(group, `taskpane.${host}.ids`, 'Task pane exposes the elements its script uses',
    wanted.length === 0, wanted.length ? `missing: ${wanted.join(', ')}` : `${info.ids.length} element ids present`);
  const moduleFile = path.join(repo, info.module);
  report.check(group, `taskpane.${host}.module`, 'Shared add-in module exists',
    fs.existsSync(moduleFile) && fs.statSync(moduleFile).isFile(),
    fs.existsSync(moduleFile) ? info.module : info.module);
}

// --- HTTP service --------------------------------------------------------------

export function httpRequest(url, { method = 'GET', payload = null, cafile = null, timeout = 20 } = {}, redirects = 3) {
  return new Promise((resolve, reject) => {
    const target = new URL(url);
    const isHttps = target.protocol === 'https:';
    const body = payload === null ? null : Buffer.from(JSON.stringify(payload), 'utf8');
    const headers = { Accept: '*/*', 'X-Formularly-Client': 'local' };
    if (body) {
      headers['Content-Type'] = 'application/json';
      headers['Content-Length'] = String(body.length);
    }
    const options = {
      protocol: target.protocol,
      hostname: target.hostname.replace(/^\[|\]$/g, ''),
      port: target.port || (isHttps ? 443 : 80),
      path: `${target.pathname}${target.search}`,
      method,
      headers,
      timeout: timeout * 1000,
    };
    if (isHttps) {
      if (cafile) options.ca = fs.readFileSync(cafile);
      else options.rejectUnauthorized = false;
    }
    const transport = isHttps ? https : http;
    const req = transport.request(options, (res) => {
      const chunks = [];
      res.on('data', (chunk) => chunks.push(chunk));
      res.on('end', () => {
        const responseBody = Buffer.concat(chunks);
        const lower = {};
        for (const [key, value] of Object.entries(res.headers)) {
          lower[key.toLowerCase()] = Array.isArray(value) ? value.join(', ') : String(value ?? '');
        }
        if ([301, 302, 303, 307, 308].includes(res.statusCode) && lower.location && redirects > 0) {
          const next = new URL(lower.location, url).toString();
          httpRequest(next, { method: 'GET', payload: null, cafile, timeout }, redirects - 1).then(resolve, reject);
          return;
        }
        resolve({ status: res.statusCode, headers: lower, body: responseBody });
      });
    });
    req.on('timeout', () => { req.destroy(new Error(`timed out after ${timeout}s`)); });
    req.on('error', (exc) => reject(exc));
    if (body) req.write(body);
    req.end();
  });
}

export function readZipEntry(buffer, name) {
  let eocd = -1;
  for (let i = buffer.length - 22; i >= Math.max(0, buffer.length - 65557); i -= 1) {
    if (buffer.readUInt32LE(i) === 0x06054b50) { eocd = i; break; }
  }
  if (eocd < 0) return null;
  const count = buffer.readUInt16LE(eocd + 10);
  let pos = buffer.readUInt32LE(eocd + 16);
  for (let index = 0; index < count; index += 1) {
    if (buffer.readUInt32LE(pos) !== 0x02014b50) return null;
    const method = buffer.readUInt16LE(pos + 10);
    const compressedSize = buffer.readUInt32LE(pos + 20);
    const nameLength = buffer.readUInt16LE(pos + 28);
    const extraLength = buffer.readUInt16LE(pos + 30);
    const commentLength = buffer.readUInt16LE(pos + 34);
    const localOffset = buffer.readUInt32LE(pos + 42);
    const entryName = buffer.subarray(pos + 46, pos + 46 + nameLength).toString('utf8');
    pos += 46 + nameLength + extraLength + commentLength;
    if (entryName !== name) continue;
    if (buffer.readUInt32LE(localOffset) !== 0x04034b50) return null;
    const localName = buffer.readUInt16LE(localOffset + 26);
    const localExtra = buffer.readUInt16LE(localOffset + 28);
    const start = localOffset + 30 + localName + localExtra;
    const data = buffer.subarray(start, start + compressedSize);
    if (method === 0) return Buffer.from(data);
    if (method === 8) return zlib.inflateRawSync(data);
    return null;
  }
  return null;
}

export function ownEquationKind(xml) {
  if (/oMath/i.test(xml)) return 'OMML';
  if (/OLEObject|<w:object|<w:object\b|eqe:v1|Formularly/i.test(xml)) return 'own equation markup';
  return '';
}

export async function checkHttpService(report, repo, origin, manifests, cafile, timeout, expectVersion) {
  const group = 'server';
  let response;
  try {
    response = await httpRequest(`${origin}/api/health`, { cafile, timeout });
  } catch (exc) {
    report.fail(group, 'server.reachable', 'Server answers /api/health', `${origin} (${exc.message || exc})`);
    return;
  }
  report.check(group, 'server.reachable', 'Server answers /api/health', response.status === 200, `HTTP ${response.status}`);
  let health;
  try {
    health = JSON.parse(response.body.toString('utf8'));
  } catch (exc) {
    report.fail(group, 'server.health.json', 'Health response is JSON', String(exc.message || exc));
    return;
  }
  report.check(group, 'server.health.json', 'Health response is JSON', health !== null && typeof health === 'object' && !Array.isArray(health),
    `keys: ${Object.keys(health).sort().slice(0, 8).join(', ')}`);
  report.check(group, 'server.health.ok', 'Health reports ok', health.ok === true, String(health.ok));
  report.check(group, 'server.health.name', 'Health reports the application name', health.name === 'Formularly', String(health.name));
  const serverVersion = String(health.version ?? '');
  if (expectVersion) {
    report.check(group, 'server.health.version', 'Server version matches the application version',
      serverVersion === expectVersion, `server ${serverVersion || '?'}, application ${expectVersion}`);
  }
  report.check(group, 'server.health.tools', 'Tool registry is exposed',
    Number.isInteger(health.tools) && health.tools > 0, `${health.tools} tools`);
  report.check(group, 'server.health.mcp', 'MCP metadata is present',
    health.mcp !== null && typeof health.mcp === 'object' && Boolean(health.mcp.name), String(JSON.stringify(health.mcp)).slice(0, 80));

  const seen = new Set();
  for (const [host, manifest] of manifests) {
    for (const [context, url, kind] of manifest.urls || []) {
      if (!['SourceLocation', 'Url', 'Image'].includes(kind) && context !== 'IconUrl' && context !== 'HighResolutionIconUrl') continue;
      const target = rewriteUrl(url, origin);
      if (seen.has(target)) continue;
      seen.add(target);
      const parsedUrl = splitUrl(url);
      const pathPart = parsedUrl.path || '/';
      const suffix = parsedUrl.query ? `?${parsedUrl.query}` : '';
      const checkId = `server.get.${host}${pathPart}${suffix}`;
      let res;
      try {
        res = await httpRequest(target, { cafile, timeout });
      } catch (exc) {
        report.fail(group, checkId, `Serves ${pathPart}`, String(exc.message || exc));
        continue;
      }
      if (res.status !== 200) {
        report.fail(group, checkId, `Serves ${pathPart}`, `HTTP ${res.status}`);
        continue;
      }
      if (res.body.length === 0) {
        report.fail(group, checkId, `Serves ${pathPart}`, 'empty body');
        continue;
      }
      const contentType = (res.headers['content-type'] || '').split(';')[0].trim().toLowerCase();
      const extension = path.extname(pathPart).toLowerCase();
      const expected = {
        '.html': 'text/html', '.htm': 'text/html', '.js': 'javascript', '.mjs': 'javascript',
        '.css': 'text/css', '.xml': 'xml', '.png': 'image/png', '.json': 'application/json',
      }[extension];
      let typeOk = true;
      if (expected === 'xml') typeOk = contentType.includes('xml');
      else if (expected === 'javascript') typeOk = contentType.includes('javascript') || contentType.includes('ecmascript');
      else if (expected) typeOk = contentType === expected;
      if (!typeOk) {
        report.fail(group, `${checkId}.type`, `Content type for ${pathPart}`, `got ${contentType || 'none'}`);
      } else if (extension === '.html') {
        const text = res.body.toString('utf8');
        report.check(group, checkId, `Serves ${pathPart}`,
          text.includes('office.js') || text.includes('Formularly'), `${res.body.length} bytes, ${contentType}`);
      } else if (extension === '.xml') {
        const text = res.body.toString('utf8');
        report.check(group, checkId, `Serves ${pathPart}`, text.includes('<OfficeApp'),
          `${res.body.length} bytes, ${contentType}`);
      } else if (extension === '.png') {
        const size = pngSize(res.body);
        report.check(group, checkId, `Serves ${pathPart}`, size !== null,
          `${size ? `${size[0]}x${size[1]}` : 'not a PNG'}, ${res.body.length} bytes`);
      } else {
        report.ok(group, checkId, `Serves ${pathPart}`, `${res.body.length} bytes, ${contentType || 'unknown type'}`);
      }
    }
  }

  const sharedAssets = ['/office/word-addin/commands.js', '/office/powerpoint-addin/commands.js',
    '/office/shared/word-addin.js', '/office/shared/pptx-addin.js',
    '/office/shared/calc-panel.js', '/office/shared/selection-office.js',
    '/office/shared/flat-opc.js', '/office/shared/omml-adapter.js',
    '/office/shared/preview.js', '/office/shared/taskpane.css'];
  for (const asset of sharedAssets) {
    try {
      const res = await httpRequest(origin + asset, { cafile, timeout });
      report.check(group, `server.asset${asset}`, `Serves ${asset}`,
        res.status === 200 && res.body.length > 0, `HTTP ${res.status}, ${res.body.length} bytes`);
    } catch (exc) {
      report.fail(group, `server.asset${asset}`, `Serves ${asset}`, String(exc.message || exc));
    }
  }

  try {
    const res = await httpRequest(`${origin}/`, { cafile, timeout });
    const text = res.body.toString('utf8');
    report.check(group, 'server.app', 'Serves the editor page at /',
      res.status === 200 && text.toLowerCase().includes('formularly'), `HTTP ${res.status}, ${res.body.length} bytes`);
  } catch (exc) {
    report.fail(group, 'server.app', 'Serves the editor page at /', String(exc.message || exc));
  }
  try {
    const res = await httpRequest(`${origin}/api/tools`, { cafile, timeout });
    const data = res.status === 200 ? JSON.parse(res.body.toString('utf8')) : {};
    report.check(group, 'server.tools', 'Tool list is served',
      res.status === 200 && Array.isArray(data.tools) && data.tools.length > 0,
      `HTTP ${res.status}, ${Array.isArray(data.tools) ? data.tools.length : 0} tools`);
  } catch (exc) {
    report.fail(group, 'server.tools', 'Tool list is served', String(exc.message || exc));
  }

  const sample = { title: 'Formularly readiness check', latex: String.raw`\frac{a}{b} + \sqrt{x^2 + 1}`, render_fallback: false };
  for (const [endpoint, partName] of [['/api/export/pptx', 'ppt/slides/slide1.xml'], ['/api/export/docx', 'word/document.xml']]) {
    const checkId = `server.export.${endpoint.split('/').pop()}`;
    let res;
    try {
      res = await httpRequest(`${origin}${endpoint}`, { method: 'POST', payload: sample, cafile, timeout });
    } catch (exc) {
      report.fail(group, checkId, `Exports a document through ${endpoint}`, String(exc.message || exc));
      continue;
    }
    if (res.status !== 200) {
      report.fail(group, checkId, `Exports a document through ${endpoint}`,
        `HTTP ${res.status}: ${res.body.subarray(0, 120).toString('utf8')}`);
      continue;
    }
    try {
      const entry = readZipEntry(res.body, partName);
      const xmlText = entry ? entry.toString('utf8') : '';
      const kind = ownEquationKind(xmlText);
      report.check(group, checkId, `Exports a document through ${endpoint}`,
        Boolean(entry) && kind !== '',
        `${res.body.length} bytes, ${partName} ${kind ? `has ${kind}` : 'lacks equation markup'}`);
    } catch (exc) {
      report.fail(group, checkId, `Exports a document through ${endpoint}`, `invalid archive: ${exc.message || exc}`);
    }
  }
}

// --- certificate checks --------------------------------------------------------

export function socketCertificate(host, port, timeout = 10) {
  return new Promise((resolve) => {
    let settled = false;
    const done = (value) => { if (!settled) { settled = true; resolve(value); } };
    const socket = tls.connect({
      host,
      port,
      rejectUnauthorized: false,
      servername: /^[0-9.]+$/.test(host) || host.includes(':') ? undefined : host,
    }, () => {
      const peer = socket.getPeerCertificate(true);
      done(peer && peer.raw ? peer.raw : null);
      socket.destroy();
    });
    socket.setTimeout(timeout * 1000, () => { socket.destroy(); done(null); });
    socket.on('error', () => done(null));
  });
}

export async function checkCertificate(report, certPath, keyPath, liveUrl = null) {
  const group = 'certificate';
  if (!certPath || !fs.existsSync(certPath)) {
    report.skip(group, 'cert.files', 'Development certificate exists',
      'run: node scripts/office/office_cert.mjs ensure');
    return;
  }
  let info;
  try {
    info = cert.readCertInfo(certPath);
  } catch (exc) {
    report.fail(group, 'cert.parse', 'Certificate can be parsed', String(exc.message || exc));
    return;
  }
  report.ok(group, 'cert.files', 'Development certificate exists', String(certPath));
  report.check(group, 'cert.san.localhost', 'Certificate covers localhost', info.dns_names.includes('localhost'),
    `DNS: ${info.dns_names.join(', ') || 'none'}`);
  report.check(group, 'cert.san.loopback', 'Certificate covers 127.0.0.1', info.ip_addresses.includes('127.0.0.1'),
    `IP: ${info.ip_addresses.join(', ') || 'none'}`);
  report.check(group, 'cert.expiry', 'Certificate is valid for at least a week', info.days_left > 7,
    `expires in ${info.days_left} days`);
  report.check(group, 'cert.keybits', 'Certificate key is at least 2048-bit RSA', info.key_bits >= 2048,
    `${info.key_bits} bits`);
  if (keyPath && fs.existsSync(keyPath)) {
    try {
      tls.createSecureContext({ cert: fs.readFileSync(certPath), key: fs.readFileSync(keyPath) });
      report.ok(group, 'cert.keypair', 'Certificate and private key match', String(keyPath));
    } catch (exc) {
      report.fail(group, 'cert.keypair', 'Certificate and private key match', String(exc.message || exc));
    }
  } else if (keyPath) {
    report.fail(group, 'cert.keypair', 'Private key exists', String(keyPath));
  }
  if (liveUrl && liveUrl.toLowerCase().startsWith('https://')) {
    const parsed = splitUrl(liveUrl);
    const der = await socketCertificate(parsed.hostname || '127.0.0.1', parsed.port || 443);
    if (der === null) {
      report.fail(group, 'cert.live', 'TLS endpoint presents a certificate', liveUrl);
    } else if (der.equals(info.der)) {
      report.ok(group, 'cert.live', 'TLS endpoint presents this certificate', `${liveUrl} SHA-256 ${info.sha256.slice(0, 16)}`);
    } else {
      let liveInfo;
      try { liveInfo = cert.readCertInfo(der); } catch { liveInfo = { sha256: '' }; }
      report.warn(group, 'cert.live', 'TLS endpoint presents this certificate',
        `endpoint SHA-256 ${(liveInfo.sha256 || '').slice(0, 16)} differs from ${info.sha256.slice(0, 16)}`);
    }
  }
  const [trusted, detail] = cert.isTrusted(certPath);
  if (trusted === true) report.ok(group, 'cert.trusted', 'Certificate is trusted for this user', detail);
  else if (trusted === false) {
    report.warn(group, 'cert.trusted', 'Certificate is trusted for this user',
      `${detail}; run: node scripts/office/office_cert.mjs trust`);
  } else report.skip(group, 'cert.trusted', 'Certificate is trusted for this user', detail);
}

// --- system registration for formularly:// and .eqe ----------------------------

export function readDesktopExec(desktopFile) {
  try {
    for (const line of fs.readFileSync(desktopFile, 'utf8').split(/\r?\n/)) {
      if (line.startsWith('Exec=')) return line.split('=').slice(1).join('=').trim();
    }
  } catch { return ''; }
  return '';
}

export function findDesktopFile(name) {
  if (!name) return null;
  const home = os.homedir();
  const dirs = [
    path.join(home, '.local', 'share', 'applications'),
    '/usr/local/share/applications',
    '/usr/share/applications',
  ];
  for (const entry of (process.env.XDG_DATA_DIRS || '').split(':')) {
    if (entry) dirs.push(path.join(entry, 'applications'));
  }
  for (const directory of dirs) {
    const candidate = path.join(directory, name);
    if (fs.existsSync(candidate) && fs.statSync(candidate).isFile()) return candidate;
  }
  return null;
}

function plistToJs(node) {
  const children = node.children || [];
  const dict = () => {
    const out = {};
    for (let i = 0; i < children.length; i += 1) {
      const keyNode = children[i];
      if (keyNode.local !== 'key') continue;
      const valueNode = children[i + 1];
      if (!valueNode) break;
      out[textOf(keyNode)] = plistToJs(valueNode);
      i += 1;
    }
    return out;
  };
  const array = () => children.map((child) => plistToJs(child));
  switch (node.local) {
    case 'dict': return dict();
    case 'array': return array();
    case 'true': return true;
    case 'false': return false;
    case 'string': case 'date': case 'data': case 'integer': case 'real': return textOf(node);
    default: return node.children && node.children.length ? dict() : textOf(node);
  }
}

function regQuery(key) {
  const proc = spawnSync('reg', ['query', key, '/ve'], { encoding: 'latin1', windowsHide: true, timeout: 20000 });
  if (proc.status !== 0 || !proc.stdout) return '';
  for (const line of proc.stdout.split(/\r?\n/)) {
    const match = /REG_(?:EXPAND_)?SZ\s+(.*)$/.exec(line);
    if (match) return match[1].trim().replace(/\0+$/, '');
  }
  return '';
}

export function checkProtocol(report, platform = process.platform) {
  const group = 'protocol';
  if (platform === 'win32') {
    let command = regQuery('HKCU\\Software\\Classes\\formularly\\shell\\open\\command');
    if (!command) command = regQuery('HKCR\\formularly\\shell\\open\\command');
    if (command) report.ok(group, 'protocol.windows.url', 'formularly:// handler is registered', command);
    else {
      report.warn(group, 'protocol.windows.url', 'formularly:// handler is registered',
        'not registered yet; install or run the Windows installer/launcher registration');
    }
    let progid = regQuery('HKCU\\Software\\Classes\\.eqe') || regQuery('HKCR\\.eqe');
    let eqeCommand = '';
    if (progid && !progid.startsWith('.')) {
      eqeCommand = regQuery(`HKCU\\Software\\Classes\\${progid}\\shell\\open\\command`)
        || regQuery(`HKCR\\${progid}\\shell\\open\\command`);
    }
    if (eqeCommand) report.ok(group, 'protocol.windows.eqe', '.eqe file association is registered', `${progid} -> ${eqeCommand}`);
    else {
      report.warn(group, 'protocol.windows.eqe', '.eqe file association is registered',
        'not registered yet; double-clicking an .eqe file falls back to the browser');
    }
    return;
  }
  if (platform === 'darwin') {
    const candidates = ['/Applications/Formularly.app', path.join(os.homedir(), 'Applications', 'Formularly.app')];
    let found = null;
    for (const candidate of candidates) {
      const plist = path.join(candidate, 'Contents', 'Info.plist');
      if (!fs.existsSync(plist)) continue;
      try {
        const data = plistToJs(parseXml(fs.readFileSync(plist, 'utf8')));
        const urlTypes = Array.isArray(data.CFBundleURLTypes) ? data.CFBundleURLTypes : [];
        const docTypes = Array.isArray(data.CFBundleDocumentTypes) ? data.CFBundleDocumentTypes : [];
        const schemes = urlTypes.flatMap((entry) => (Array.isArray(entry.CFBundleURLSchemes) ? entry.CFBundleURLSchemes : []));
        const extensions = docTypes.flatMap((entry) => (Array.isArray(entry.CFBundleTypeExtensions) ? entry.CFBundleTypeExtensions : []))
          .map((ext) => String(ext).toLowerCase());
        found = { app: candidate, schemes, extensions };
        break;
      } catch { continue; }
    }
    if (!found) {
      report.warn(group, 'protocol.macos.url', 'Formularly.app declares formularly:// and .eqe',
        'no Formularly.app found in /Applications or ~/Applications');
      return;
    }
    report.check(group, 'protocol.macos.url', 'Formularly.app declares the formularly:// scheme',
      found.schemes.map((item) => String(item).toLowerCase()).includes('formularly'),
      `schemes: ${found.schemes.join(', ') || 'none'}`);
    report.check(group, 'protocol.macos.eqe', 'Formularly.app declares the .eqe document type',
      found.extensions.includes('eqe'), `extensions: ${found.extensions.join(', ') || 'none'}`);
    return;
  }
  if (!cert.which('xdg-mime')) {
    report.skip(group, 'protocol.linux', 'Desktop registration can be read', 'xdg-mime is not installed');
    return;
  }
  const runCapture = (cmd) => {
    try {
      const proc = spawnSync(cmd[0], cmd.slice(1), { encoding: 'utf8', timeout: 20000, stdio: ['ignore', 'pipe', 'ignore'], windowsHide: true });
      return [proc.status ?? 1, proc.stdout || ''];
    } catch { return [1, '']; }
  };
  let [, out] = runCapture(['xdg-mime', 'query', 'default', 'x-scheme-handler/formularly']);
  const handler = out.trim() ? out.trim().split(/\r?\n/)[0].trim() : '';
  const desktop = handler ? findDesktopFile(handler) : null;
  if (handler && (desktop === null || readDesktopExec(desktop))) {
    report.ok(group, 'protocol.linux.url', 'formularly:// handler is registered',
      `${handler} (${desktop ? readDesktopExec(desktop) : 'desktop entry'})`);
  } else {
    report.warn(group, 'protocol.linux.url', 'formularly:// handler is registered',
      'not registered yet; install the .desktop entry with xdg-mime default formularly.desktop x-scheme-handler/formularly');
  }
  let mime = '';
  try {
    const sample = path.join(os.tmpdir(), `formularly-${process.pid}-${crypto.randomBytes(4).toString('hex')}.eqe`);
    fs.writeFileSync(sample, '{}');
    try {
      [, out] = runCapture(['xdg-mime', 'query', 'filetype', sample]);
      mime = out.trim() ? out.trim().split(/\r?\n/)[0].trim() : '';
    } finally {
      try { fs.unlinkSync(sample); } catch { /* ignore */ }
    }
  } catch { mime = ''; }
  let eqeHandler = '';
  const generic = new Set(['', 'text/plain', 'application/octet-stream', 'application/x-empty']);
  const candidates = generic.has(mime) ? [] : [mime];
  candidates.push('application/x-formularly-eqe');
  for (const candidate of candidates) {
    [, out] = runCapture(['xdg-mime', 'query', 'default', candidate]);
    eqeHandler = out.trim() ? out.trim().split(/\r?\n/)[0].trim() : '';
    if (eqeHandler) { mime = candidate; break; }
  }
  if (eqeHandler) {
    const eqeDesktop = findDesktopFile(eqeHandler);
    report.ok(group, 'protocol.linux.eqe', '.eqe file association is registered',
      `${mime} -> ${eqeDesktop || eqeHandler}`);
  } else {
    report.warn(group, 'protocol.linux.eqe', '.eqe file association is registered',
      `not registered yet; ${mime || 'application/x-formularly-eqe'} has no default application`);
  }
}

// --- server startup ------------------------------------------------------------

function freePort() {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.on('error', reject);
    server.listen(0, '127.0.0.1', () => {
      const port = server.address().port;
      server.close(() => resolve(port));
    });
  });
}

function splitCommand(template) {
  const args = [];
  const pattern = /"([^"]*)"|'([^']*)'|(\S+)/g;
  let match;
  while ((match = pattern.exec(template)) !== null) args.push(match[1] ?? match[2] ?? match[3]);
  return args;
}

function findServerTemplate(repo, useHttps, serverCmd) {
  if (serverCmd) return serverCmd;
  const candidates = [];
  if (process.env.FORMULARLY_BIN) candidates.push(process.env.FORMULARLY_BIN);
  const onPath = cert.which('formularly');
  if (onPath) candidates.push(onPath);
  for (const rel of ['native/target/release/formularly', 'native/target/debug/formularly', 'target/release/formularly', 'target/debug/formularly']) {
    const candidate = path.join(repo, rel);
    if (fs.existsSync(candidate)) candidates.push(candidate);
  }
  const suffix = useHttps ? ' --https' : '';
  if (candidates.length) return `"${candidates[0]}" serve --port {port}${suffix}`;
  if (fs.existsSync(path.join(repo, 'equation_editor', 'server.py'))) {
    const python = cert.which('python3') || cert.which('python');
    if (python) return `"${python}" -m equation_editor serve --port {port}${suffix}`;
  }
  return '';
}

async function startServer(repo, useHttps, certPath, keyPath, timeout, serverCmd) {
  const template = findServerTemplate(repo, useHttps, serverCmd);
  if (!template) throw new Error('no local server command was found; pass --live URL or --server-cmd "formularly serve --port {port}"');
  const port = await freePort();
  const argv = splitCommand(template.replaceAll('{port}', String(port)));
  const env = { ...process.env, PYTHONDONTWRITEBYTECODE: '1' };
  if (useHttps && certPath && keyPath) {
    env.FORMULARLY_TLS_CERT = certPath;
    env.FORMULARLY_TLS_KEY = keyPath;
  }
  const child = spawn(argv[0], argv.slice(1), { cwd: repo, env, stdio: ['ignore', 'pipe', 'pipe'], windowsHide: true });
  let stderr = '';
  child.stderr.on('data', (chunk) => { stderr += chunk.toString('utf8'); });
  child.stdout.on('data', () => {});
  let exited = false;
  let exitCode = null;
  child.on('exit', (code) => { exited = true; exitCode = code; });
  const scheme = useHttps ? 'https' : 'http';
  const origin = `${scheme}://127.0.0.1:${port}`;
  const deadline = Date.now() + Math.max(5000, Math.min(timeout * 1000, 20000));
  while (Date.now() < deadline) {
    if (exited) throw new Error(`server exited with code ${exitCode}: ${stderr.trim().slice(-300)}`);
    try {
      const res = await httpRequest(`${origin}/api/health`, { timeout: 2 });
      if (res.status === 200) {
        return {
          origin,
          stop: () => { try { child.kill(); } catch { /* already gone */ } },
        };
      }
    } catch { /* not ready yet */ }
    await new Promise((resolve) => setTimeout(resolve, 150));
  }
  try { child.kill(); } catch { /* ignore */ }
  throw new Error(`server did not answer /api/health in time: ${stderr.trim().slice(-300) || argv.join(' ')}`);
}

// --- orchestration -------------------------------------------------------------

export async function runChecks(repo, baseUrl, expectVersion = '', options = {}) {
  const {
    useHttps = false,
    liveUrl = null,
    skipServer = false,
    skipProtocol = false,
    timeout = 20,
    serverCmd = '',
    platform = process.platform,
  } = options;
  let certPath = options.certPath ?? null;
  let keyPath = options.keyPath ?? null;
  const report = new Report();
  const repoRoot = path.resolve(repo);
  baseUrl = baseUrl.replace(/\/+$/, '');
  if (!expectVersion) [, expectVersion] = readVersion(repoRoot);
  report.check('files', 'repo.root', 'Checkout directory exists', fs.existsSync(repoRoot) && fs.statSync(repoRoot).isDirectory(), repoRoot);
  const serverPresent = fs.existsSync(path.join(repoRoot, 'equation_editor', 'server.py'))
    || fs.existsSync(path.join(repoRoot, 'native', 'crates', 'formularly-server', 'Cargo.toml'))
    || fs.existsSync(path.join(repoRoot, 'native', 'crates', 'formularly-server', 'src', 'lib.rs'));
  report.check('files', 'repo.server', 'Server package is present', serverPresent,
    fs.existsSync(path.join(repoRoot, 'equation_editor', 'server.py')) ? 'equation_editor/server.py' : 'native/crates/formularly-server');
  report.check('files', 'repo.app', 'Editor page is present', fs.existsSync(path.join(repoRoot, 'app', 'index.html')), 'app/index.html');
  report.check('files', 'repo.office', 'Office add-in directory is present',
    fs.existsSync(path.join(repoRoot, 'office')) && fs.statSync(path.join(repoRoot, 'office')).isDirectory(), 'office/');

  const manifests = [];
  for (const [host, rel] of [['Document', WORD_MANIFEST], ['Presentation', POWERPOINT_MANIFEST]]) {
    manifests.push([host.toLowerCase(), validateManifest(report, repoRoot, rel, host, baseUrl, expectVersion)]);
  }
  const manifestMap = Object.fromEntries(manifests);
  const ids = manifests.map(([, item]) => item.id).filter(Boolean);
  report.check('manifest', 'manifest.ids.unique', 'Manifest ids are different', ids.length === new Set(ids).size, ids.join(', '));

  checkTaskpane(report, repoRoot, 'word', manifestMap.document);
  checkTaskpane(report, repoRoot, 'powerpoint', manifestMap.presentation);

  let certForCheck = certPath;
  let keyForCheck = keyPath;
  let started = null;
  if (liveUrl) {
    const origin = liveUrl.replace(/\/+$/, '');
    const cafile = certPath && origin.toLowerCase().startsWith('https://') ? String(certPath) : null;
    await checkHttpService(report, repoRoot, origin, manifests, cafile, timeout, expectVersion);
    const parsed = splitUrl(origin);
    if (parsed.scheme === 'https' && !certForCheck) {
      const der = await socketCertificate(parsed.hostname || '127.0.0.1', parsed.port || 443);
      if (der !== null) {
        const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'formularly-cert-'));
        certForCheck = path.join(folder, cert.CERT_FILE);
        fs.writeFileSync(certForCheck, der);
      }
    }
  } else if (!skipServer) {
    try {
      if (useHttps && (!certPath || !keyPath)) {
        const ensured = cert.ensureCert(cert.defaultCertDir());
        certPath = ensured.cert;
        keyPath = ensured.key;
      }
      if (useHttps) { certForCheck = certPath; keyForCheck = keyPath; }
      started = await startServer(repoRoot, useHttps, certPath, keyPath, timeout, serverCmd);
      const cafile = useHttps && certPath ? String(certPath) : null;
      await checkHttpService(report, repoRoot, started.origin, manifests, cafile, timeout, expectVersion);
    } catch (exc) {
      report.fail('server', 'server.start', 'Local server starts', String(exc.message || exc));
    } finally {
      if (started) started.stop();
    }
  } else {
    report.skip('server', 'server.start', 'Local server starts', 'skipped by --skip-server');
  }

  if (certForCheck || useHttps) {
    await checkCertificate(report, certForCheck, keyForCheck, liveUrl || null);
  } else if (!useHttps && !liveUrl) {
    const certDir = cert.defaultCertDir();
    const defaultCert = path.join(certDir, cert.CERT_FILE);
    const defaultKey = path.join(certDir, cert.KEY_FILE);
    if (fs.existsSync(defaultCert)) await checkCertificate(report, defaultCert, defaultKey);
    else {
      report.skip('certificate', 'cert.files', 'Development certificate exists',
        'run: node scripts/office/office_cert.mjs ensure');
    }
  }

  if (skipProtocol) report.skip('protocol', 'protocol.skipped', 'System registration checks', 'skipped by --skip-protocol');
  else checkProtocol(report, platform);
  return report;
}

export function formatReport(report, repo, baseUrl, expectVersion, verbose = false) {
  const lines = [];
  lines.push('Formularly Office add-in readiness check');
  lines.push(`Platform: ${process.platform} | Node ${process.version.replace(/^v/, '')}`);
  lines.push(`Checkout: ${repo}`);
  lines.push(`Manifest origin: ${baseUrl} | Application version: ${expectVersion || 'unknown'}`);
  lines.push('');
  const groupTitles = {
    files: 'Checkout files',
    manifest: 'Manifest cross-checks',
    'manifest:document': 'Word manifest',
    'manifest:presentation': 'PowerPoint manifest',
    'taskpane:word': 'Word task pane',
    'taskpane:powerpoint': 'PowerPoint task pane',
    server: 'Local service',
    certificate: 'HTTPS certificate',
    protocol: 'formularly:// and .eqe registration',
  };
  let current = null;
  for (const item of report.checks) {
    if (item.group !== current) {
      current = item.group;
      lines.push(`== ${groupTitles[current] || current} ==`);
    }
    const marker = { PASS: '[PASS]', FAIL: '[FAIL]', WARN: '[WARN]', SKIP: '[SKIP]' }[item.status];
    lines.push(`${marker} ${item.title.padEnd(44)} ${item.detail}`.replace(/\s+$/, ''));
  }
  lines.push('');
  const counts = report.counts();
  lines.push(`Summary: ${counts.pass} passed, ${counts.fail} failed, ${counts.warn} warnings, ${counts.skip} skipped (${counts.total} checks)`);
  const failed = report.checks.filter((item) => item.status === 'FAIL');
  if (failed.length) {
    lines.push('');
    lines.push('Failures:');
    for (const item of failed) lines.push(`  - [${item.group}] ${item.title}: ${item.detail}`);
  }
  const warnings = report.checks.filter((item) => item.status === 'WARN');
  if (warnings.length && verbose) {
    lines.push('');
    lines.push('Warnings:');
    for (const item of warnings) lines.push(`  - [${item.group}] ${item.title}: ${item.detail}`);
  }
  return lines.join('\n');
}

function parseArgs(argv) {
  const options = { _: [] };
  const valueFlags = new Set(['--repo', '--port', '--base-url', '--expect-version', '--cert', '--key', '--live', '--timeout', '--server-cmd']);
  const boolFlags = new Set(['--https', '--skip-server', '--skip-protocol', '--strict', '--json', '--verbose', '--help', '-h']);
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (valueFlags.has(arg)) {
      if (i + 1 >= argv.length) throw new Error(`${arg} needs a value`);
      options[arg.replace(/^--/, '').replace(/-([a-z])/g, (_m, c) => c.toUpperCase())] = argv[i + 1];
      i += 1;
    } else if (boolFlags.has(arg)) {
      if (arg === '-h') options.help = true;
      else options[arg.replace(/^--/, '').replace(/-([a-z])/g, (_m, c) => c.toUpperCase())] = true;
    } else if (arg.startsWith('--')) {
      throw new Error(`unknown option: ${arg}`);
    } else options._.push(arg);
  }
  return options;
}

export async function main(argv = process.argv.slice(2)) {
  let args;
  try {
    args = parseArgs(argv);
  } catch (exc) {
    console.error(`office_doctor.mjs: ${exc.message}`);
    return 2;
  }
  if (args.help) {
    console.log('usage: office_doctor.mjs [--repo DIR] [--port N] [--base-url URL] [--expect-version V] '
      + '[--https] [--cert FILE] [--key FILE] [--live URL] [--skip-server] [--skip-protocol] '
      + '[--timeout SECONDS] [--server-cmd CMD] [--strict] [--json] [--verbose]');
    return 0;
  }
  const repo = path.resolve(args.repo || REPO_ROOT);
  const port = args.port ? Number(args.port) : 8443;
  const baseUrl = (args.baseUrl || `https://localhost:${port}`).replace(/\/+$/, '');
  const expectVersion = args.expectVersion || readVersion(repo)[0];
  const report = await runChecks(repo, baseUrl, expectVersion, {
    useHttps: Boolean(args.https),
    certPath: args.cert ? path.resolve(args.cert) : null,
    keyPath: args.key ? path.resolve(args.key) : null,
    liveUrl: args.live || null,
    skipServer: Boolean(args.skipServer),
    skipProtocol: Boolean(args.skipProtocol),
    timeout: args.timeout ? Number(args.timeout) : 20,
    serverCmd: args.serverCmd || '',
  });
  const counts = report.counts();
  const ok = counts.fail === 0 && (!args.strict || counts.warn === 0);
  if (args.json) {
    console.log(JSON.stringify({
      ok,
      platform: process.platform,
      node: process.version.replace(/^v/, ''),
      repo,
      base_url: baseUrl,
      expect_version: expectVersion,
      counts,
      checks: report.checks,
    }, null, 2));
  } else {
    console.log(formatReport(report, repo, baseUrl, expectVersion, Boolean(args.verbose)));
  }
  return ok ? 0 : 1;
}

function invokedDirectly() {
  try {
    return process.argv[1] && import.meta.url === pathToFileURL(fs.realpathSync(process.argv[1])).href;
  } catch { return false; }
}

if (invokedDirectly()) {
  main().then((code) => { process.exitCode = code; }).catch((exc) => {
    console.error(`office_doctor.mjs: ${exc.stack || exc}`);
    process.exitCode = 1;
  });
}

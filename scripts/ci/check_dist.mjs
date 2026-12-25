#!/usr/bin/env node
// Validate the installable Office and LibreOffice packages in dist/.
//
// Run `node scripts/build_dist.mjs` first. Every archive is opened and
// checked for: a clean zip directory, no cache or scratch entries, the files
// the manifests and task panes need, a manifest <Version> equal to the
// package version, and every https://localhost:8443/office/... URL in a
// manifest resolving to a file inside the same archive. The archived
// manifests must also match the sources in office/ so a stale build cannot
// pass.
import { copyFileSync, existsSync, mkdirSync, readFileSync, statSync } from 'node:fs';
import path from 'node:path';
import { parseArgs } from 'node:util';
import { fileURLToPath } from 'node:url';
import { ROOT, canonicalVersion, readText } from './common.mjs';
import { readZip } from './zip.mjs';

const FORBIDDEN_PARTS = new Set([
  '__pycache__', '.work', 'node_modules', '__MACOSX',
  '.pytest_cache', '.mypy_cache', '.DS_Store', 'Thumbs.db',
]);
const URL_RE = /https:\/\/(?:localhost|127\.0\.0\.1):8443(\/[^\s"'<>]*)/g;
const VERSION_TAG_RE = /<Version>([^<]+)<\/Version>/;

export const REQUIRED = {
  'formularly-word-addin.zip': [
    'manifest.xml', 'taskpane.html', 'taskpane.js', 'commands.html', 'commands.js',
    'shared/word-addin.js', 'shared/taskpane.css', 'assets/icon-32.png',
  ],
  'formularly-powerpoint-addin.zip': [
    'manifest.xml', 'taskpane.html', 'taskpane.js', 'commands.html', 'commands.js',
    'shared/pptx-addin.js', 'shared/taskpane.css', 'assets/icon-32.png',
  ],
  'formularly-office-addins.zip': [
    'office/word-addin/manifest.xml', 'office/word-addin/taskpane.html',
    'office/powerpoint-addin/manifest.xml', 'office/powerpoint-addin/taskpane.html',
    'office/shared/word-addin.js', 'office/shared/pptx-addin.js',
  ],
};
export const PACKAGE_FILES = [...Object.keys(REQUIRED), 'formularly-libreoffice.oxt'];

export function forbiddenEntry(name) {
  if (name.startsWith('/') || name.includes('\\')) return true;
  const parts = name.split('/').filter(Boolean);
  if (parts.some((part) => FORBIDDEN_PARTS.has(part) || part === '..' || (part.startsWith('.') && part !== '.' && part !== '..' && part !== '.well-known'))) return true;
  return /\.(pyc|pyo)$/i.test(name);
}

/** Minimal well-formedness check for the manifest XML used by the add-ins. */
export function isWellFormedXml(text) {
  const stripped = String(text)
    .replace(/^\uFEFF/, '')
    .replace(/<\?[\s\S]*?\?>/g, '')
    .replace(/<!--[\s\S]*?-->/g, '')
    .replace(/<!\[CDATA\[[\s\S]*?\]\]>/g, '')
    .replace(/<!DOCTYPE[^>]*>/g, '');
  const stack = [];
  const tagRe = /<(\/?)([A-Za-z_][\w:.-]*)((?:\s+[^<>]*?)?)(\/?)>/g;
  let lastIndex = 0;
  let match;
  while ((match = tagRe.exec(stripped))) {
    if (stripped.slice(lastIndex, match.index).includes('<')) return false;
    lastIndex = tagRe.lastIndex;
    const [, closing, name, , selfClosing] = match;
    if (closing) {
      if (stack.pop() !== name) return false;
    } else if (!selfClosing) {
      stack.push(name);
    }
  }
  if (stripped.slice(lastIndex).includes('<')) return false;
  return stack.length === 0;
}

export function manifestVersion(xmlText) {
  if (!isWellFormedXml(xmlText)) throw new Error('manifest is not well-formed XML');
  const match = VERSION_TAG_RE.exec(xmlText);
  if (!match) throw new Error('manifest has no <Version> element');
  return match[1].trim();
}

export function manifestUrls(xmlText) {
  const paths = new Set();
  URL_RE.lastIndex = 0;
  let match;
  while ((match = URL_RE.exec(xmlText))) {
    const raw = match[1].split(/[?#]/)[0];
    if (raw && raw !== '/') paths.add(raw);
  }
  return [...paths].sort();
}

function checkManifestUrls(xmlText, names, hostPrefix, archivePrefix = '') {
  const problems = [];
  for (const urlPath of manifestUrls(xmlText)) {
    let entry;
    if (urlPath.startsWith('/office/shared/')) {
      entry = `${archivePrefix}shared/${urlPath.slice('/office/shared/'.length)}`;
    } else if (urlPath.startsWith(hostPrefix)) {
      entry = archivePrefix + urlPath.slice(hostPrefix.length);
    } else if (urlPath.startsWith('/office/')) {
      problems.push(`manifest URL outside ${hostPrefix}: ${urlPath}`);
      continue;
    } else {
      problems.push(`manifest URL outside /office/: ${urlPath}`);
      continue;
    }
    if (!names.has(entry)) problems.push(`manifest URL ${urlPath} has no archive entry ${entry}`);
  }
  return problems;
}

export function checkDist(root = ROOT, options = {}) {
  const quiet = Boolean(options.quiet);
  const dist = path.join(root, 'dist');
  const version = canonicalVersion(root);
  const problems = [];
  let checked = 0;
  if (!existsSync(dist)) {
    return { checked: 0, problems: [`${dist}: directory not found; run node scripts/build_dist.mjs first`] };
  }
  for (const [archiveName, required] of Object.entries(REQUIRED)) {
    const archive = path.join(dist, archiveName);
    const rel = `dist/${archiveName}`;
    if (!existsSync(archive)) {
      problems.push(`${rel}: missing; run node scripts/build_dist.mjs`);
      continue;
    }
    let entries;
    try {
      entries = readZip(readFileSync(archive));
    } catch (error) {
      problems.push(`${rel}: not a zip archive: ${error.message}`);
      continue;
    }
    const names = new Set(entries.map((entry) => entry.name));
    const data = new Map(entries.map((entry) => [entry.name, entry.data]));
    if (names.size !== entries.length) problems.push(`${rel}: duplicate entries`);
    for (const entry of names) {
      if (forbiddenEntry(entry)) problems.push(`${rel}: unexpected entry ${entry}`);
    }
    const missing = required.filter((entry) => !names.has(entry));
    if (missing.length) problems.push(`${rel}: missing entries ${JSON.stringify(missing)}`);
    const isCombined = archiveName === 'formularly-office-addins.zip';
    const hosts = isCombined ? ['word', 'powerpoint'] : [archiveName.split('-')[1]];
    for (const host of hosts) {
      const manifestEntry = isCombined ? `office/${host}-addin/manifest.xml` : 'manifest.xml';
      if (!names.has(manifestEntry)) continue;
      const xmlText = data.get(manifestEntry).toString('utf8');
      let found;
      try {
        found = manifestVersion(xmlText);
      } catch (error) {
        problems.push(`${rel}/${manifestEntry}: ${error.message}`);
        continue;
      }
      if (found !== version) problems.push(`${rel}/${manifestEntry}: version ${found} (expected ${version})`);
      const source = path.join(root, 'office', `${host}-addin`, 'manifest.xml');
      if (existsSync(source)) {
        const archived = data.get(manifestEntry).toString('utf8').replace(/\r\n/g, '\n');
        const current = readText(source).replace(/\r\n/g, '\n');
        if (archived !== current) problems.push(`${rel}/${manifestEntry}: differs from office/${host}-addin/manifest.xml (rebuild dist)`);
      }
      const prefix = `/office/${host}-addin/`;
      const archivePrefix = isCombined ? `office/${host}-addin/` : '';
      for (const message of checkManifestUrls(xmlText, names, prefix, archivePrefix)) {
        problems.push(`${rel}: ${message}`);
      }
    }
    checked += 1;
    if (!quiet) console.log(`ok   ${rel}: ${entries.length} files, ${statSync(archive).size} bytes, manifest version ${version}`);
  }
  const oxt = path.join(dist, 'formularly-libreoffice.oxt');
  if (!existsSync(oxt)) {
    problems.push('dist/formularly-libreoffice.oxt: missing; run node scripts/build_dist.mjs');
  } else {
    try {
      const entries = readZip(readFileSync(oxt));
      const names = new Set(entries.map((entry) => entry.name));
      const data = new Map(entries.map((entry) => [entry.name, entry.data]));
      for (const entry of names) {
        if (forbiddenEntry(entry)) problems.push(`dist/formularly-libreoffice.oxt: unexpected entry ${entry}`);
      }
      for (const entry of ['description.xml', 'META-INF/manifest.xml']) {
        if (!names.has(entry)) problems.push(`dist/formularly-libreoffice.oxt: missing ${entry}`);
      }
      if (names.has('description.xml')) {
        const text = data.get('description.xml').toString('utf8');
        if (!isWellFormedXml(text)) problems.push('dist/formularly-libreoffice.oxt: description.xml is not well-formed XML');
        const match = /<version\s+value="([^"]+)"/.exec(text);
        if (!match) problems.push('dist/formularly-libreoffice.oxt: description.xml has no version');
        else if (match[1] !== version) problems.push(`dist/formularly-libreoffice.oxt: version ${match[1]} (expected ${version})`);
      }
      checked += 1;
      if (!quiet) console.log(`ok   dist/formularly-libreoffice.oxt: ${entries.length} files, ${statSync(oxt).size} bytes`);
    } catch (error) {
      problems.push(`dist/formularly-libreoffice.oxt: not a zip archive: ${error.message}`);
    }
  }
  return { checked, problems };
}

export function copyAddins(root, target) {
  mkdirSync(target, { recursive: true });
  const copies = [];
  for (const name of PACKAGE_FILES) {
    const source = path.join(root, 'dist', name);
    const destination = path.join(target, name);
    copyFileSync(source, destination);
    copies.push(destination);
    console.log(`copied dist/${name} -> ${destination.split(path.sep).join('/')}`);
  }
  return copies;
}

export function main(argv = process.argv.slice(2)) {
  const { values } = parseArgs({
    args: argv,
    options: {
      root: { type: 'string', default: ROOT },
      'copy-addins': { type: 'string', default: '' },
      help: { type: 'boolean', default: false },
    },
  });
  if (values.help) {
    console.log('Usage: node scripts/ci/check_dist.mjs [--root DIR] [--copy-addins DIR]');
    return 0;
  }
  const root = path.resolve(values.root);
  let result;
  try {
    result = checkDist(root);
  } catch (error) {
    console.log(`FAIL ${error.message}`);
    return 1;
  }
  for (const problem of result.problems) console.log(`FAIL ${problem}`);
  if (result.problems.length) {
    console.log(`FAILED: ${result.problems.length} package problem(s)`);
    return 1;
  }
  if (values['copy-addins']) copyAddins(root, path.resolve(values['copy-addins']));
  console.log(`OK: ${result.checked} package(s) validated`);
  return 0;
}

if (process.argv[1] && path.resolve(process.argv[1]) === path.resolve(fileURLToPath(import.meta.url))) {
  process.exitCode = main();
}

#!/usr/bin/env node
/**
 * Print the formularly:// link examples with this checkout's absolute paths
 * filled in.
 *
 * Usage:
 *   node tests/fixtures/word-powerpoint/make-links.mjs
 *   node tests/fixtures/word-powerpoint/make-links.mjs --json
 *   node tests/fixtures/word-powerpoint/make-links.mjs --name edit-panel-word
 */
import { existsSync, readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const doc = JSON.parse(readFileSync(join(HERE, 'links.json'), 'utf8'));
const placeholders = doc.placeholders || {};

function absolute(file) {
  return resolve(HERE, file);
}

function expand(template) {
  let url = template;
  for (const [token, key] of Object.entries({
    FILE_QUADRATIC: 'quadratic',
    FILE_GAUSSIAN: 'gaussian',
    FILE_MATRIX: 'matrix',
    FILE_SPACED: 'spaced',
    FILE_URL_GAUSSIAN: 'gaussian',
    MISSING_FILE: 'missing',
    FILE_UNSUPPORTED: 'unsupported',
  })) {
    if (!url.includes(`{${token}}`)) continue;
    const target = absolute(placeholders[key]);
    if (token === 'FILE_URL_GAUSSIAN') {
      const posix = target.replace(/\\/g, '/');
      url = url.replace(`{${token}}`, 'file://' + (posix.startsWith('/') ? '' : '/')
        + posix.split('/').map(encodeURIComponent).join('/'));
    } else {
      url = url.replace(`{${token}}`, encodeURIComponent(target));
    }
  }
  return url;
}

const args = process.argv.slice(2);
const asJson = args.includes('--json');
const nameIndex = args.indexOf('--name');
const wanted = nameIndex >= 0 ? args[nameIndex + 1] : null;

const cases = doc.cases.map((c) => ({
  name: c.name,
  valid: c.valid,
  action: c.action || null,
  mode: c.mode || null,
  error: c.error || null,
  url: expand(c.url),
  expected: c.expected,
}));
const selected = wanted ? cases.filter((c) => c.name === wanted) : cases;
if (wanted && selected.length === 0) {
  console.error(`unknown link case: ${wanted}`);
  process.exit(2);
}
if (wanted) {
  process.stdout.write(asJson ? JSON.stringify(selected[0], null, 2) + '\n' : selected[0].url + '\n');
  process.exit(0);
}
if (asJson) {
  process.stdout.write(JSON.stringify({ folder: HERE, cases: selected }, null, 2) + '\n');
} else {
  for (const c of selected) {
    const tag = c.valid === true ? 'valid ' : c.valid === false ? `refuse (${c.error})` : 'shortcut';
    console.log(`${c.name}\t${tag}\t${c.url}`);
  }
}

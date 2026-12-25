// Node-side loader for the JSON fixture suite.

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { validateSuiteData } from './schema.js';

export const PACKAGE_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
export const DEFAULT_SUITE_DIR = path.join(PACKAGE_ROOT, 'fixtures');

function readJson(filePath) {
  let text;
  try {
    text = fs.readFileSync(filePath, 'utf8');
  } catch (err) {
    throw new Error(`Cannot read ${filePath}: ${err.message}`);
  }
  try {
    return JSON.parse(text);
  } catch (err) {
    throw new Error(`Invalid JSON in ${filePath}: ${err.message}`);
  }
}

export function loadSuite(suiteDir = DEFAULT_SUITE_DIR) {
  const dir = path.resolve(suiteDir);
  const manifest = readJson(path.join(dir, 'manifest.json'));
  const files = {};
  for (const name of manifest.files ?? []) files[name] = readJson(path.join(dir, name));
  const properties = manifest.properties ? readJson(path.join(dir, manifest.properties)) : [];
  const benchmarks = manifest.benchmarks ? readJson(path.join(dir, manifest.benchmarks)) : [];
  const parity = manifest.parity ? readJson(path.join(dir, manifest.parity)) : null;
  const suite = { dir, manifest, files, properties, benchmarks, parity };
  suite.validationErrors = validateSuiteData(suite);
  suite.cases = [];
  for (const name of manifest.files ?? []) {
    const group = name.replace(/\.json$/, '');
    for (const testCase of files[name] ?? []) {
      suite.cases.push({ ...testCase, file: name, group: testCase.group ?? group });
    }
  }
  return suite;
}

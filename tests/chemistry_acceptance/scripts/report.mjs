#!/usr/bin/env node
/**
 * Runs the JavaScript conformance cases and prints a JSON report.
 *
 *   node scripts/report.mjs --json
 */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { runCases, casesForLanguage, findRepoRoot } from '../src/adapters.js';
import { summarize } from '../src/harness.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PACK = path.resolve(HERE, '..');
const data = JSON.parse(fs.readFileSync(path.join(PACK, 'acceptance', 'cases.json'), 'utf8'));
const cases = casesForLanguage(data.cases, 'js');
const results = await runCases(cases);
const report = {
  language: 'js',
  repoRoot: findRepoRoot(),
  summary: summarize(results),
  results,
};
if (process.argv.includes('--json')) {
  process.stdout.write(JSON.stringify(report));
} else {
  for (const r of results) {
    const detail = r.detail ? ` - ${r.detail}` : '';
    console.log(`${r.status.toUpperCase().padEnd(7)} ${r.id} [${r.capability}]${detail}`);
  }
  console.log(JSON.stringify(report.summary));
}

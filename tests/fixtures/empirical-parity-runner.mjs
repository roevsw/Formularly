// Runs { fn, args } cases through the JS engine and writes JSON results to stdout.
// Usage: node parity_runner.mjs <cases.json | ->
import fs from 'node:fs';
import * as E from '../app/js/core/empirical.js';

const inputPath = process.argv[2];
if (!inputPath) {
  process.stderr.write('usage: node parity_runner.mjs <cases.json | ->\n');
  process.exit(2);
}
const raw = inputPath === '-' ? fs.readFileSync(0, 'utf8') : fs.readFileSync(inputPath, 'utf8');
const parsed = JSON.parse(raw);
const cases = Array.isArray(parsed) ? parsed : parsed.cases;
const results = cases.map(item => {
  const fn = E[item.fn];
  if (typeof fn !== 'function') return { ok: false, error: `Unknown function ${item.fn}` };
  try {
    return fn(...(item.args || []));
  } catch (error) {
    return { ok: false, thrown: `${error.name}: ${error.message}` };
  }
});
process.stdout.write(JSON.stringify(results));

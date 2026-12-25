/**
 * Evaluate the shared parity fixtures with the JavaScript engine and print a
 * JSON array on stdout. Used by the Python unittest suite to cross-check that
 * both implementations return the same results.
 *
 *     node tests/js_eval.mjs tests/cases.json
 */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import * as R from '../../app/js/core/reaction.js';

const here = path.dirname(fileURLToPath(import.meta.url));
const casesPath = process.argv[2] || path.join(here, 'cases.json');
const cases = JSON.parse(fs.readFileSync(casesPath, 'utf8'));

const results = cases.map((c) => {
  const opts = c.options || {};
  switch (c.op) {
    case 'balance': return R.tryBalanceEquation(c.input);
    case 'netionic': return R.tryNetIonicEquation(c.input);
    case 'predict':
    default: return R.predictProducts(c.input, opts);
  }
});
process.stdout.write(JSON.stringify(results));

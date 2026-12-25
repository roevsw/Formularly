import fs from 'node:fs';
import * as S from '../../../app/js/core/chem_solutions.js';
const cases = JSON.parse(fs.readFileSync(new URL('./parity_cases.json', import.meta.url), 'utf8'));
const out = cases.map(([name, args]) => {
  const fn = S[name];
  if (typeof fn !== 'function') return { case: name, missing: true };
  try {
    return { case: name, result: fn(...args) };
  } catch (e) {
    return { case: name, thrown: String(e && e.message ? e.message : e) };
  }
});
process.stdout.write(JSON.stringify(out));

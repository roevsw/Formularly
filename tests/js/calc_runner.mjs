// Reads a JSON array of { input, options } cases from stdin and prints the
// array of evaluation reports.  Used by the Python parity test so both
// engines are exercised on exactly the same inputs.
import fs from 'node:fs';
import { evaluate } from '../../app/js/core/calc-engine.js';

const cases = JSON.parse(fs.readFileSync(0, 'utf8'));
const out = cases.map(c => evaluate(c.input, c.options || {}));
process.stdout.write(JSON.stringify(out));

// Read a JSON payload of inputs on stdin and print the ES module's results as JSON.
// Used by tests/test_parity.py to compare the JavaScript and Python engines.
import * as N from '../../app/js/core/nomenclature.js';

const chunks = [];
for await (const chunk of process.stdin) chunks.push(chunk);
const payload = JSON.parse(Buffer.concat(chunks).toString('utf8'));
const out = { names: {}, formulas: {}, formats: {}, parse: {} };
for (const input of payload.names || []) out.names[input] = N.nameToFormula(input);
for (const input of payload.formulas || []) out.formulas[input] = N.formulaToName(input);
for (const pair of payload.formats || []) out.formats[`${pair[0]}|${pair[1]}`] = N.formatFormula(pair[0], pair[1]);
for (const input of payload.parse || []) out.parse[input] = N.parseFormula(input);
process.stdout.write(JSON.stringify(out));

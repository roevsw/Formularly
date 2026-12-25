// Runs the JavaScript engine over a JSON batch on stdin and prints JSON results.
// Used by tests/test_oxidation.py to cross-check the Python module.
import fs from 'node:fs';
import * as O from '../../app/js/core/oxidation.js';

const payload = JSON.parse(fs.readFileSync(0, 'utf8'));
const out = {};
out.assign = (payload.assign || []).map((f) => O.assignOxidationStates(f));
out.analyze = (payload.analyze || []).map((f) => O.analyzeRedox(f));
out.balance = (payload.balance || []).map((f) => O.balanceChemicalEquation(f));
out.half = (payload.half || []).map(([eq, med]) => O.balanceHalfReaction(eq, { medium: med }));
out.combine = (payload.combine || []).map(([a, b, med]) => O.combineHalfReactions(a, b, { medium: med }));
out.redox = (payload.redox || []).map(([eq, med]) => O.balanceRedoxEquation(eq, { medium: med }));
out.derive = (payload.derive || []).map(([eq, med]) => O.deriveHalfReactions(eq, med));
out.parse = (payload.parse || []).map((f) => {
  const p = O.parseFormula(f);
  return p.ok
    ? { ok: true, formula: p.formula, elements: p.elements, charge: p.charge, coefficient: p.coefficient, state: p.state, isElectron: !!p.isElectron }
    : { ok: false, error: p.error };
});
out.format = (payload.format || []).map((f) => ({ text: O.formatOxidationStates(f), latex: O.oxidationStatesToLatex(f) }));
out.formatRedox = (payload.formatRedox || []).map((f) => O.formatRedoxAnalysis(f));
process.stdout.write(JSON.stringify(out));

/**
 * Evaluate reaction naming fixtures with the JavaScript modules and print JSON.
 * Used by the Python test suite to check that the JavaScript and Python
 * reaction adapters both delegate to the nomenclature engine identically.
 */
import fs from 'node:fs';
import * as RN from '../../app/js/core/reaction-names.js';
import * as R from '../../app/js/core/reaction.js';

const payload = JSON.parse(fs.readFileSync(0, 'utf8'));

function netNames(net) {
  if (!net) return null;
  const pick = list => (list || []).map((item) => ({
    formula: item.formula,
    name: item.name,
    name_known: item.name_known,
  }));
  return {
    net_left: pick(net.net_left),
    net_right: pick(net.net_right),
    spectator_names: net.spectator_names || [],
  };
}

const out = {
  names: {},
  reactions: [],
};
for (const formula of payload.formulas || []) {
  out.names[formula] = RN.nameForFormula(formula);
}
for (const item of payload.reactions || []) {
  const result = R.predictProducts(item.input, item.options || {});
  out.reactions.push({
    product_names: result.product_names || [],
    reactant_names: result.reactant_names || [],
    product_records: result.product_records || [],
    reactant_records: result.reactant_records || [],
    net_ionic: netNames(result.net_ionic),
  });
}
process.stdout.write(JSON.stringify(out));

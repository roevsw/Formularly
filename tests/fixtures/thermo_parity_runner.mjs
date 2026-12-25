// Run the shared parity cases through the JavaScript engine and print JSON.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import * as T from '../../app/js/core/thermo.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, '../..');

const JS_NAMES = {
  balance_reaction: 'balanceReaction',
  species_data: 'speciesData',
  reaction_enthalpy: 'reactionEnthalpy',
  reaction_entropy: 'reactionEntropy',
  reaction_gibbs: 'reactionGibbs',
  gibbs_from_delta_h_delta_s: 'gibbsFromDeltaHDeltaS',
  equilibrium_constant_from_thermo: 'equilibriumConstantFromThermo',
  delta_g_from_k: 'deltaGFromK',
  equilibrium_expression: 'equilibriumExpression',
  kp_from_kc: 'kpFromKc',
  kc_from_kp: 'kcFromKp',
  reaction_quotient: 'reactionQuotient',
  equilibrium_direction: 'equilibriumDirection',
  solve_ice: 'solveICE',
  solve_coupled_equilibria: 'solveCoupledEquilibria',
  van_t_hoff: 'vanTHoff',
  hess_law: 'hessLaw',
  calorimetry: 'calorimetry',
  reaction_calorimetry: 'reactionCalorimetry',
  cell_potential: 'cellPotential',
  cell_from_notation: 'cellFromNotation',
  nernst: 'nernst',
  delta_g_from_e: 'deltaGFromE',
  faraday: 'faraday',
  electrolysis: 'electrolysis',
};

const cases = JSON.parse(fs.readFileSync(path.join(ROOT, 'tests', 'parity_cases.json'), 'utf8'));
const out = {};
for (const c of cases) {
  const jsName = JS_NAMES[c.fn] || c.fn;
  const fn = T[jsName];
  try {
    if (typeof fn !== 'function') throw new Error(`No JS export for ${c.fn}`);
    const args = c.args || [];
    let result;
    if (c.kwargs && Object.keys(c.kwargs).length) {
      // Python keywords map to a single options object for JS functions that take one
      result = fn(c.kwargs);
    } else {
      result = fn(...args);
    }
    out[c.id] = { ok: true, result };
  } catch (err) {
    out[c.id] = { ok: false, error: `${err.name}: ${err.message}` };
  }
}
process.stdout.write(JSON.stringify(out));

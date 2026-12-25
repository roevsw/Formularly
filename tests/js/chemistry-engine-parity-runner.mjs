#!/usr/bin/env node
/**
 * Evaluate a JSON list of chemistry engine requests and print the results.
 *
 * Input:  [{"capability": "empiricalFormula", "input": {...}}, ...]
 * Output: [{"ok": true, "result": {...}}, ...]
 */
import fs from 'node:fs';
import * as engine from '../../app/js/core/chemistry-engine.js';

const table = {
  empiricalFormula: engine.empiricalFormula,
  molecularFormula: engine.molecularFormula,
  hydrateFormula: engine.hydrateFormula,
  predictProducts: engine.predictProducts,
  netIonic: engine.netIonic,
  oxidationStates: engine.oxidationStates,
  stoichiometry: engine.stoichiometry,
  percentYield: engine.percentYield,
  strongAcidPH: engine.strongAcidPH,
  strongBasePH: engine.strongBasePH,
  weakAcidPH: engine.weakAcidPH,
  weakBasePH: engine.weakBasePH,
  bufferPH: engine.bufferPH,
  titrationStrong: engine.titrationStrong,
  eCell: engine.eCell,
  nernst: engine.nernst,
  faraday: engine.faraday,
  hess: engine.hess,
  qCalorimetry: engine.qCalorimetry,
  gibbs: engine.gibbs,
  equilibriumFromGibbs: engine.equilibriumFromGibbs,
  gibbsFromK: engine.gibbsFromK,
  cellPotentialFromGibbs: engine.cellPotentialFromGibbs,
};

const raw = fs.readFileSync(0, 'utf8').trim();
const requests = raw ? JSON.parse(raw) : [];
const results = requests.map(request => {
  const fn = table[request.capability];
  if (!fn) return { ok: false, error: `unknown capability ${request.capability}` };
  try {
    return { ok: true, result: fn(request.input, ...(request.args || [])) };
  } catch (error) {
    return { ok: false, error: error && error.message ? error.message : String(error) };
  }
});
process.stdout.write(JSON.stringify(results));

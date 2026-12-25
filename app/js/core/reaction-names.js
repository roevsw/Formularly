/**
 * Common names for reaction species.
 *
 * Every name comes from the nomenclature engine (`nomenclature.js`); this
 * module only adapts reaction results to name records and keeps a single
 * lookup path for the browser panel and the standalone reaction engine.
 */
import { formulaName } from './nomenclature.js';

/** Return the common name of a formula, or null when it cannot be named. */
export function nameForFormula(formula) {
  const text = String(formula ?? '').trim();
  if (!text) return null;
  const name = formulaName(text);
  return name && name.trim() ? name.trim() : null;
}

/** Names aligned with a list of formulas or species objects. */
export function namesFor(speciesList) {
  return (speciesList || []).map((item) => {
    const formula = typeof item === 'string' ? item : (item && (item.formula || item.raw)) || '';
    return nameForFormula(formula) || String(formula || '');
  });
}

/** Product/reactant records with formula, name, coefficient and state. */
export function recordsFor(speciesList, coefficients = [], states = []) {
  return (speciesList || []).map((item, index) => {
    const formula = typeof item === 'string' ? item : (item && (item.formula || item.raw)) || '';
    const known = nameForFormula(formula);
    return {
      formula: String(formula || ''),
      name: known || String(formula || ''),
      name_known: !!known,
      coefficient: coefficients[index] != null ? Number(coefficients[index]) : 1,
      state: states[index] != null ? states[index] : null,
    };
  });
}

/** Attach name records to a reaction result that has reactants and products. */
export function annotateReactionNames(result, { reactants, products, reactantCoefficients, productCoefficients, states } = {}) {
  if (!result || typeof result !== 'object') return result;
  const rList = reactants ?? result.reactants ?? [];
  const pList = products ?? result.products ?? [];
  const rCoef = reactantCoefficients ?? result.reactant_coefficients ?? result.reactantCoefficients ?? [];
  const pCoef = productCoefficients ?? result.product_coefficients ?? result.productCoefficients ?? [];
  const rStates = (states && states.reactants) ?? (result.states && result.states.reactants) ?? [];
  const pStates = (states && states.products) ?? (result.states && result.states.products) ?? [];
  result.reactant_names = namesFor(rList);
  result.product_names = namesFor(pList);
  result.reactant_records = recordsFor(rList, rCoef, rStates);
  result.product_records = recordsFor(pList, pCoef, pStates);
  return result;
}

export default { nameForFormula, namesFor, recordsFor, annotateReactionNames };

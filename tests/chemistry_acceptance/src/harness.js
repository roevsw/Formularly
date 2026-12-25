/**
 * ChemCheck comparison helpers shared by the JavaScript conformance suite.
 * Pure functions only: no application imports, no I/O.
 */

const CHAR_MAP = {
  '⁰': '0', '¹': '1', '²': '2', '³': '3', '⁴': '4', '⁵': '5', '⁶': '6', '⁷': '7', '⁸': '8', '⁹': '9',
  '₀': '0', '₁': '1', '₂': '2', '₃': '3', '₄': '4', '₅': '5', '₆': '6', '₇': '7', '₈': '8', '₉': '9',
  '⁺': '+', '⁻': '-', '−': '-', '–': '-', '—': '-',
  '→': '->', '⟶': '->', '⟹': '->', '⇒': '->', '↔': '<->', '⟷': '->',
  '⇌': '<=>', '⇄': '<=>', '←': '<-', '⟵': '<-',
};

/**
 * Canonical chemistry text for comparison: unwraps \ce{}, turns arrows and
 * Unicode scripts into ASCII, normalises hydrate dots and drops whitespace,
 * braces, carets and underscores. "Fe^{2+}", "Fe2+" and "Fe²⁺" all compare
 * equal; "CH4 + 2O2 → CO2 + 2H2O" equals "CH4+2O2->CO2+2H2O".
 */
export function canonicalChemText(input) {
  let t = String(input ?? '');
  t = t.replace(/\\ce\s*\{([\s\S]*)\}/g, '$1');
  t = t.replace(/\\(?:longrightarrow|rightarrow|to)\b/g, '->')
       .replace(/\\(?:longleftarrow|leftarrow)\b/g, '<-')
       .replace(/\\(?:rightleftharpoons|leftrightharpoons)\b/g, '<=>')
       .replace(/\\cdotp|\\cdot/g, '·');
  t = t.replace(/[⁰¹²³⁴⁵⁶⁷⁸⁹₀₁₂₃₄₅₆₇₈₉⁺⁻−–—→⟶⟹⇒⇌⇄↔⟷]/g, ch => CHAR_MAP[ch] ?? ch);
  t = t.replace(/[\s{}^_$]/g, '');
  t = t.replace(/[.⋅*]/g, '·');
  return t;
}

export function normalizeType(input) {
  let t = String(input ?? '').toLowerCase().trim();
  t = t.replace(/\([^)]*\)/g, ' ');
  t = t.replace(/[_\-]+/g, ' ').replace(/\s+/g, ' ').trim();
  const alias = {
    'neutralization': 'neutralisation',
    'acid base': 'neutralisation',
    'acid base neutralisation': 'neutralisation',
    'acid base neutralization': 'neutralisation',
    'single displacement': 'single replacement',
    'double displacement': 'double replacement',
    'precipitation': 'double replacement',
    'combination': 'synthesis',
    'direct combination': 'synthesis',
    'decomposition reaction': 'decomposition',
    'combustion reaction': 'combustion',
  };
  return alias[t] || t;
}

export function isNoReaction(value) {
  if (value === true) return true;
  if (value == null) return false;
  if (typeof value === 'string') return /no\s+reaction/i.test(value);
  if (typeof value === 'object') {
    if (value.noReaction === true || value.reaction === false) return true;
    if (typeof value.reaction === 'string' && /no\s+reaction/i.test(value.reaction)) return true;
    if (typeof value.outcome === 'string' && /no\s+reaction/i.test(value.outcome)) return true;
    if (Array.isArray(value.products) && value.products.length === 0) return true;
  }
  return false;
}

export function toNumber(value) {
  if (typeof value === 'number') return value;
  if (typeof value === 'string') {
    const cleaned = value.replace(/,/g, '').replace(/[^0-9eE+\-.]/g, '');
    if (cleaned === '' || cleaned === '-' || cleaned === '+') return NaN;
    return Number(cleaned);
  }
  if (value && typeof value === 'object') {
    for (const key of ['value', 'pH', 'V', 'P', 'T', 'n', 'C', 'percent', 'mass', 'E', 'dH', 'dG', 'q', 'K']) {
      if (key in value) return toNumber(value[key]);
    }
  }
  return NaN;
}

export function closeTo(actual, expected, tolerance = 1e-6) {
  const a = toNumber(actual);
  const e = toNumber(expected);
  if (!Number.isFinite(a) || !Number.isFinite(e)) return false;
  return Math.abs(a - e) <= tolerance + 1e-12 * Math.abs(e);
}

export function roundTo(value, decimals) {
  const f = 10 ** decimals;
  const sign = value < 0 ? -1 : 1;
  return sign * Math.round((Math.abs(value) + Number.EPSILON) * f) / f;
}

function getFormulaString(value) {
  if (typeof value === 'string') return value;
  if (value && typeof value === 'object') {
    for (const key of ['formula', 'empiricalFormula', 'molecularFormula', 'hydrateFormula', 'result', 'text']) {
      if (typeof value[key] === 'string') return value[key];
    }
  }
  return null;
}

function getEquationString(value) {
  if (typeof value === 'string') return value;
  if (value && typeof value === 'object') {
    for (const key of ['equation', 'balanced', 'balancedEquation', 'result', 'netIonic', 'netIonicEquation']) {
      if (typeof value[key] === 'string') return value[key];
    }
  }
  return null;
}

function fail(detail) { return { pass: false, detail }; }
function pass(detail = '') { return { pass: true, detail }; }

export function compareCase(def, actual) {
  const expect = def.expect || {};
  const tol = def.tolerance ?? 1e-6;
  const cap = def.capability;

  if (cap === 'parseFormula') {
    if (!actual || typeof actual !== 'object') return fail('no parsed formula object');
    const elems = actual.elements || {};
    const want = expect.elements || {};
    const gotKeys = Object.keys(elems).filter(k => elems[k] > 0).sort();
    const wantKeys = Object.keys(want).sort();
    if (JSON.stringify(gotKeys) !== JSON.stringify(wantKeys)) {
      return fail(`elements ${JSON.stringify(elems)} != ${JSON.stringify(want)}`);
    }
    for (const k of wantKeys) {
      if (Number(elems[k]) !== Number(want[k])) return fail(`element ${k}: ${elems[k]} != ${want[k]}`);
    }
    if (Number(actual.charge ?? NaN) !== Number(expect.charge)) {
      return fail(`charge ${actual.charge} != ${expect.charge}`);
    }
    return pass();
  }

  if (cap === 'balanceEquation') {
    const eq = getEquationString(actual);
    if (!eq) return fail('no equation string in result');
    if (canonicalChemText(eq) !== canonicalChemText(expect.equation)) {
      return fail(`"${eq}" != "${expect.equation}"`);
    }
    return pass();
  }

  if (cap === 'molarMass') {
    const value = (actual && typeof actual === 'object' && 'value' in actual) ? actual.value : actual;
    if (!closeTo(value, expect.value, tol)) return fail(`value ${value} != ${expect.value} (±${tol})`);
    if (expect.formatted != null) {
      const formatted = (actual && typeof actual === 'object') ? actual.formatted : null;
      if (typeof formatted !== 'string') return fail('formatted molar mass missing');
      const norm = s => String(s).replace(/\s+/g, ' ').trim();
      if (norm(formatted) !== norm(expect.formatted)) {
        return fail(`formatted "${formatted}" != "${expect.formatted}"`);
      }
    }
    return pass();
  }

  if (cap === 'percentComposition') {
    const elems = (actual && actual.elements) ? actual.elements : actual;
    if (!elems || typeof elems !== 'object') return fail('no percent composition object');
    const decimals = expect.decimals ?? 2;
    for (const [el, want] of Object.entries(expect.elements)) {
      if (!(el in elems)) return fail(`missing element ${el}`);
      const got = roundTo(Number(elems[el]), decimals);
      if (Math.abs(got - want) > 0.5 * 10 ** (-decimals) + 1e-9) {
        return fail(`${el}: ${elems[el]}% rounds to ${got}%, expected ${want}%`);
      }
    }
    return pass();
  }

  if (cap === 'empiricalFormula' || cap === 'molecularFormula' || cap === 'hydrateFormula') {
    const got = getFormulaString(actual);
    if (!got) return fail('no formula string in result');
    if (canonicalChemText(got) !== canonicalChemText(expect.formula)) {
      return fail(`"${got}" != "${expect.formula}"`);
    }
    return pass();
  }

  if (cap === 'predictProducts') {
    if (expect.noReaction) {
      return isNoReaction(actual) ? pass() : fail(`expected no reaction, got ${JSON.stringify(actual)}`);
    }
    if (isNoReaction(actual) && !expect.noReaction) return fail('reported no reaction');
    const eq = getEquationString(actual);
    if (!eq) return fail('no predicted equation');
    if (canonicalChemText(eq) !== canonicalChemText(expect.equation)) {
      return fail(`equation "${eq}" != "${expect.equation}"`);
    }
    if (expect.type != null) {
      const gotType = actual && actual.type != null ? actual.type : null;
      if (gotType == null) return fail(`reaction type missing (expected ${expect.type})`);
      if (normalizeType(gotType) !== normalizeType(expect.type)) {
        return fail(`type "${gotType}" != "${expect.type}"`);
      }
    }
    return pass();
  }

  if (cap === 'netIonic') {
    const eq = getEquationString(actual);
    if (!eq) return fail('no net ionic equation in result');
    const expected = String(expect.equation);
    // State symbols in the expectation are required; when the expectation omits
    // them, states the engine returns are ignored (aqueous/liquid/solid
    // conventions vary between textbooks).
    const hasState = /\((?:s|l|g|aq)\)/.test(expected);
    const stripStates = text => canonicalChemText(text).replace(/\((?:s|l|g|aq)\)/g, '');
    const left = hasState ? canonicalChemText(eq) : stripStates(eq);
    const right = hasState ? canonicalChemText(expected) : stripStates(expected);
    if (left !== right) {
      return fail(`"${eq}" != "${expect.equation}"`);
    }
    return pass();
  }

  if (cap === 'oxidationStates') {
    let states = actual;
    if (actual && typeof actual === 'object' && !Array.isArray(actual) && actual.states) states = actual.states;
    if (Array.isArray(actual)) {
      states = {};
      for (const item of actual) {
        if (item && typeof item === 'object' && item.element != null && item.oxidationState != null) {
          states[item.element] = item.oxidationState;
        }
      }
    }
    if (!states || typeof states !== 'object') return fail('no oxidation state map');
    for (const [el, want] of Object.entries(expect.states)) {
      if (!(el in states)) return fail(`missing element ${el}`);
      const got = toNumber(states[el]);
      if (!Number.isFinite(got) || Math.abs(got - want) > 1e-9) {
        return fail(`${el}: ${states[el]} != ${want}`);
      }
    }
    return pass();
  }

  if (cap === 'stoichiometry') {
    if (!actual || typeof actual !== 'object') return fail('no stoichiometry result object');
    if (expect.limiting != null) {
      const got = actual.limiting ?? actual.limitingReagent ?? actual.limitingFormula;
      if (canonicalChemText(got) !== canonicalChemText(expect.limiting)) {
        return fail(`limiting "${got}" != "${expect.limiting}"`);
      }
    }
    const products = {};
    if (Array.isArray(actual.products)) {
      for (const p of actual.products) {
        if (p && p.formula != null) products[p.formula] = p.mass ?? p.value ?? p.amount;
      }
    } else if (actual.products && typeof actual.products === 'object') {
      for (const [k, v] of Object.entries(actual.products)) {
        products[k] = (v && typeof v === 'object') ? (v.mass ?? v.value) : v;
      }
    } else if (actual.productMasses) {
      Object.assign(products, actual.productMasses);
    }
    for (const [formula, want] of Object.entries(expect.products || {})) {
      const key = Object.keys(products).find(k => canonicalChemText(k) === canonicalChemText(formula));
      if (key == null) return fail(`missing product ${formula}`);
      if (!closeTo(products[key], want, tol)) {
        return fail(`${formula}: ${products[key]} != ${want} (±${tol})`);
      }
    }
    if (expect.excess) {
      const excess = actual.excess || {};
      for (const [formula, want] of Object.entries(expect.excess)) {
        let got;
        if (Array.isArray(excess)) {
          const item = excess.find(e => canonicalChemText(e && e.formula) === canonicalChemText(formula));
          got = item ? (item.mass ?? item.value) : undefined;
        } else if (excess && typeof excess === 'object') {
          const key = Object.keys(excess).find(k => canonicalChemText(k) === canonicalChemText(formula));
          if (key != null) got = (excess[key] && typeof excess[key] === 'object') ? (excess[key].mass ?? excess[key].value) : excess[key];
        }
        if (got == null) return fail(`missing excess amount for ${formula}`);
        if (!closeTo(got, want, tol)) return fail(`excess ${formula}: ${got} != ${want} (±${tol})`);
      }
    }
    return pass();
  }

  if (cap === 'percentYield') {
    const value = (actual && typeof actual === 'object') ? (actual.percent ?? actual.value) : actual;
    if (!closeTo(value, expect.value, tol)) return fail(`percent yield ${value} != ${expect.value}`);
    return pass();
  }

  if (cap === 'gasLaw') {
    const kind = def.input.kind || 'ideal';
    if (kind === 'ideal') {
      if (!actual || typeof actual !== 'object') return fail('no ideal gas result object');
      for (const key of ['P', 'V', 'n', 'T']) {
        if (key in expect && !closeTo(actual[key], expect[key], tol)) {
          return fail(`${key}: ${actual[key]} != ${expect[key]} (±${tol})`);
        }
      }
      return pass();
    }
    if (kind === 'combined') {
      if (!actual || typeof actual !== 'object') return fail('no combined gas law result object');
      for (const key of ['P1', 'V1', 'T1', 'P2', 'V2', 'T2']) {
        if (key in expect && !closeTo(actual[key], expect[key], tol)) {
          return fail(`${key}: ${actual[key]} != ${expect[key]} (±${tol})`);
        }
      }
      return pass();
    }
    if (kind === 'molarVolume') {
      const v = (actual && typeof actual === 'object') ? (actual.V ?? actual.value ?? actual.molarVolume) : actual;
      return closeTo(v, expect.V, tol) ? pass() : fail(`${v} != ${expect.V}`);
    }
    if (kind === 'density' || kind === 'molarMassFromDensity' || kind === 'graham') {
      const v = (actual && typeof actual === 'object') ? (actual.value ?? actual.density ?? actual.molarMass ?? actual.ratio) : actual;
      return closeTo(v, expect.value, tol) ? pass() : fail(`${v} != ${expect.value} (±${tol})`);
    }
    if (kind === 'dalton') {
      const partial = (actual && actual.partial) ? actual.partial : actual;
      if (!partial || typeof partial !== 'object') return fail('no partial pressures');
      for (const [gas, want] of Object.entries(expect.partial)) {
        if (!closeTo(partial[gas], want, tol)) return fail(`${gas}: ${partial[gas]} != ${want}`);
      }
      return pass();
    }
    if (kind === 'pressure' || kind === 'volume' || kind === 'temperature') {
      const v = (actual && typeof actual === 'object') ? (actual.value ?? actual.converted) : actual;
      return closeTo(v, expect.value, tol) ? pass() : fail(`${v} != ${expect.value} (±${tol})`);
    }
    return fail(`unknown gasLaw kind ${kind}`);
  }

  if (cap === 'solutions') {
    const kind = def.input.kind;
    if (kind === 'dilution') {
      if (!actual || typeof actual !== 'object') return fail('no dilution result object');
      for (const key of ['C1', 'V1', 'C2', 'V2']) {
        if (key in expect && !closeTo(actual[key], expect[key], tol)) {
          return fail(`${key}: ${actual[key]} != ${expect[key]}`);
        }
      }
      return pass();
    }
    const v = (actual && typeof actual === 'object') ? (actual.value ?? actual.C ?? actual.percent ?? actual.result) : actual;
    return closeTo(v, expect.value, tol) ? pass() : fail(`${v} != ${expect.value} (±${tol})`);
  }

  if (cap === 'pH') {
    const pH = (actual && typeof actual === 'object') ? actual.pH : actual;
    if (pH == null || !Number.isFinite(Number(pH))) return fail('no pH value');
    if (expect.decimals != null) {
      const got = roundTo(Number(pH), expect.decimals);
      if (Math.abs(got - expect.pH) > 0.5 * 10 ** (-expect.decimals) + 1e-9) {
        return fail(`pH ${pH} rounds to ${got}, expected ${expect.pH}`);
      }
      return pass();
    }
    return closeTo(pH, expect.pH, tol) ? pass() : fail(`pH ${pH} != ${expect.pH}`);
  }

  if (cap === 'electrochemistry' || cap === 'thermochemistry') {
    let v;
    if (actual && typeof actual === 'object') {
      v = actual.value ?? actual.E ?? actual.Ecell ?? actual.dH ?? actual.dG ?? actual.q ?? actual.K ?? actual.mass ?? actual.pH;
    } else {
      v = actual;
    }
    return closeTo(v, expect.value, tol) ? pass() : fail(`${v} != ${expect.value} (±${tol})`);
  }

  if (cap === 'notation') {
    const kind = def.input.kind;
    if (!actual || typeof actual !== 'object') return fail('no notation result');
    if (kind === 'formulaLatex') {
      const latex = String(actual.latex ?? '');
      for (const needle of expect.contains || []) {
        if (!latex.includes(needle)) return fail(`LaTeX "${latex}" lacks "${needle}"`);
      }
      for (const bad of expect.notContains || []) {
        if (latex.includes(bad)) return fail(`LaTeX "${latex}" contains "${bad}"`);
      }
      return pass();
    }
    if (kind === 'formulaScript') {
      const sup = actual.sup == null ? null : String(actual.sup).trim();
      const sub = actual.sub == null ? null : String(actual.sub).trim();
      if ((expect.sup ?? null) !== sup) return fail(`superscript "${sup}" != "${expect.sup}"`);
      if ((expect.sub ?? null) !== (sub === '' ? null : sub)) return fail(`subscript "${sub}" != "${expect.sub}"`);
      return pass();
    }
    if (kind === 'formulaOmml') {
      const omml = String(actual.omml ?? '');
      for (const needle of expect.contains || []) {
        if (!omml.includes(needle)) return fail(`OMML lacks "${needle}"`);
      }
      for (const bad of expect.notContains || []) {
        if (omml.includes(bad)) return fail(`OMML contains "${bad}"`);
      }
      return pass();
    }
    if (kind === 'formulaCharge') {
      if (Number(actual.charge) !== Number(expect.charge)) {
        return fail(`charge ${actual.charge} != ${expect.charge}`);
      }
      return pass();
    }
    if (kind === 'formulaLayout') {
      const ops = Array.isArray(actual.ops) ? actual.ops : [];
      for (const bad of expect.forbidText || []) {
        if (ops.some(o => String(o.text).includes(bad))) {
          return fail(`layout contains literal "${bad}"`);
        }
      }
      for (const token of expect.above || []) {
        const hits = ops.filter(o => String(o.text) === token);
        if (!hits.length) return fail(`layout lacks "${token}"`);
        if (!hits.some(o => Number(o.y) < -0.05)) {
          return fail(`"${token}" is not above the baseline (y=${hits.map(h => h.y).join(',')})`);
        }
      }
      for (const token of expect.below || []) {
        const hits = ops.filter(o => String(o.text) === token);
        if (!hits.length) return fail(`layout lacks "${token}"`);
        if (!hits.some(o => Number(o.y) > 0.05)) {
          return fail(`"${token}" is not below the baseline (y=${hits.map(h => h.y).join(',')})`);
        }
      }
      return pass();
    }
    return fail(`unknown notation kind ${kind}`);
  }

  return fail(`unknown capability ${cap}`);
}

export function summarize(results) {
  const counts = { pass: 0, fail: 0, pending: 0, xfail: 0, xpass: 0, total: results.length };
  for (const r of results) {
    if (!(r.status in counts)) counts[r.status] = 0;
    counts[r.status] += 1;
  }
  return counts;
}

/** Turn an adapter outcome plus comparison into a final case status. */
export function finalizeCase(def, outcome, lang = null) {
  const known = Boolean(def.knownFault || (lang && (def.knownFaultLanguages || []).includes(lang)));
  let status;
  let detail = '';
  if (outcome.status === 'pending') {
    status = 'pending';
    detail = outcome.reason || 'capability not wired';
  } else if (outcome.status === 'fail') {
    status = known ? 'xfail' : 'fail';
    detail = outcome.reason || 'adapter error';
  } else {
    const cmp = compareCase(def, outcome.value);
    if (cmp.pass) {
      status = known ? 'xpass' : 'pass';
      detail = cmp.detail;
    } else {
      status = known ? 'xfail' : 'fail';
      detail = cmp.detail;
    }
  }
  return {
    id: def.id,
    section: def.section,
    capability: def.capability,
    status,
    detail,
    knownFault: known,
  };
}

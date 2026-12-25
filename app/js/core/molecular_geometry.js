/**
 * Molecular geometry, Lewis structure and VSEPR analysis.
 *
 * Pure ES module with no runtime dependencies.  Shares geometry_data.json with
 * the Python twin (geometry_data.js is generated from that JSON so the browser
 * needs no JSON import attributes).  Public entry point: analyzeMolecule().
 * Unsupported species return { ok: false, error } rather than a guessed result.
 */
import GEOMETRY_DATA from './geometry_data.js';

export { GEOMETRY_DATA };
export const ELEMENTS = GEOMETRY_DATA.elements;
export const ELECTRON_GEOMETRIES = GEOMETRY_DATA.electronGeometries;
export const SHAPES = GEOMETRY_DATA.shapes;
export const HYBRIDIZATION = GEOMETRY_DATA.hybridization;
export const REFERENCE_ANGLES = GEOMETRY_DATA.referenceAngles;
export const TEMPLATES = GEOMETRY_DATA.templates;
export const AMBIGUOUS_FORMULAS = GEOMETRY_DATA.ambiguousFormulas || {};

const LP_WEIGHT = 0.4;
const POLAR_THRESHOLD = 0.02;

// ---------------------------------------------------------------------------
// Small numeric and vector helpers (kept identical to the Python module)
// ---------------------------------------------------------------------------
function roundHalfUp(x, nd = 3) {
  if (x === 0) return 0;
  const f = 10 ** nd;
  return Math.sign(x) * Math.floor(Math.abs(x) * f + 0.5) / f;
}

function fmtNum(x) {
  const v = Number(x);
  const sign = v < 0 ? '-' : '';
  const scaled = Math.floor(Math.abs(v) * 1000 + 0.5);
  const whole = Math.floor(scaled / 1000);
  const frac = scaled % 1000;
  if (frac === 0) return sign + String(whole);
  const fracText = String(frac).padStart(3, '0').replace(/0+$/, '');
  return sign + String(whole) + '.' + fracText;
}

function vadd(a, b) { return [a[0] + b[0], a[1] + b[1], a[2] + b[2]]; }
function vscale(a, s) { return [a[0] * s, a[1] * s, a[2] * s]; }
function vdot(a, b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }
function vnorm(a) { return Math.sqrt(vdot(a, a)); }

function compareTuples(a, b) {
  const len = Math.max(a.length, b.length);
  for (let i = 0; i < len; i++) {
    if (i >= a.length) return -1;
    if (i >= b.length) return 1;
    const x = a[i];
    const y = b[i];
    if (Array.isArray(x) && Array.isArray(y)) {
      const c = compareTuples(x, y);
      if (c !== 0) return c;
    } else if (x < y) return -1;
    else if (x > y) return 1;
  }
  return 0;
}

// ---------------------------------------------------------------------------
// Formula parsing
// ---------------------------------------------------------------------------
function errorResult(message, inputValue) {
  const out = { ok: false, error: message };
  if (inputValue !== undefined && inputValue !== null) out.input = inputValue;
  return out;
}

function extractCharge(text) {
  const s = String(text).trim();
  let m = s.match(/\^\{?(\d*)([+-])\}?$/);
  if (m) {
    const mag = m[1] ? parseInt(m[1], 10) : 1;
    const sign = m[2] === '+' ? 1 : -1;
    return [s.slice(0, m.index).trim(), sign * mag];
  }
  m = s.match(/([+-])(\d+)$/);
  if (m) {
    const sign = m[1] === '+' ? 1 : -1;
    return [s.slice(0, m.index).trim(), sign * parseInt(m[2], 10)];
  }
  m = s.match(/\s+(\d+)([+-])$/);
  if (m) {
    const sign = m[2] === '+' ? 1 : -1;
    return [s.slice(0, m.index).trim(), sign * parseInt(m[1], 10)];
  }
  if (s.endsWith('+') || s.endsWith('-')) {
    const sign = s[s.length - 1] === '+' ? 1 : -1;
    const body = s.slice(0, -1).trim();
    if (!body) return ['', 0];
    m = body.match(/(\d+)$/);
    if (!m) return [body, sign];
    const digits = m[1];
    const single = body.match(/^([A-Z][a-z]?)(\d+)$/);
    if (single && Object.prototype.hasOwnProperty.call(ELEMENTS, single[1])) {
      const sym = single[1];
      if (sym === 'H') return [body, sign];
      if (['F', 'Cl', 'Br', 'I', 'At'].includes(sym)) return [body, sign];
      const mag = parseInt(digits, 10);
      if (mag >= 1 && mag <= 8) return [sym, sign * mag];
    }
    if (digits.length >= 2 && digits[digits.length - 1] !== '0') {
      return [body.slice(0, -1), sign * parseInt(digits[digits.length - 1], 10)];
    }
    return [body, sign];
  }
  return [s, 0];
}

function parseSequence(s, start, stopChars) {
  const composition = {};
  let i = start;
  const n = s.length;
  while (i < n) {
    const ch = s[i];
    if (stopChars.includes(ch)) return [composition, i];
    if (')]}'.includes(ch)) throw new Error(`unmatched closing bracket '${ch}'`);
    if ('([{'.includes(ch)) {
      const pairs = { '(': ')', '[': ']', '{': '}' };
      const close = pairs[ch];
      let inner;
      [inner, i] = parseSequence(s, i + 1, close);
      if (i >= n || s[i] !== close) throw new Error(`missing closing bracket '${close}'`);
      i += 1;
      let j = i;
      while (j < n && /[0-9]/.test(s[j])) j += 1;
      const mult = j > i ? parseInt(s.slice(i, j), 10) : 1;
      if (mult <= 0) throw new Error('group multiplier must be positive');
      for (const [sym, count] of Object.entries(inner)) {
        composition[sym] = (composition[sym] || 0) + count * mult;
      }
      i = j;
      continue;
    }
    if (/[A-Z]/.test(ch)) {
      let j = i + 1;
      if (j < n && /[a-z]/.test(s[j])) j += 1;
      const sym = s.slice(i, j);
      if (!Object.prototype.hasOwnProperty.call(ELEMENTS, sym)) {
        throw new Error(`unknown element symbol '${sym}'`);
      }
      let k = j;
      while (k < n && /[0-9]/.test(s[k])) k += 1;
      const count = k > j ? parseInt(s.slice(j, k), 10) : 1;
      if (count <= 0) throw new Error('element count must be positive');
      composition[sym] = (composition[sym] || 0) + count;
      i = k;
      continue;
    }
    if (/[0-9]/.test(ch)) {
      throw new Error('unexpected leading digit (stoichiometric coefficients are not part of a formula)');
    }
    if (/[a-z]/.test(ch)) throw new Error(`unexpected lowercase letter '${ch}'`);
    if (ch === '·' || ch === '⋅') throw new Error('hydrate or mixture dots are not a single molecule');
    throw new Error(`unexpected character '${ch}' in formula`);
  }
  return [composition, i];
}

function signature(composition, charge) {
  const keys = Object.keys(composition).sort();
  return keys.map((sym) => sym + composition[sym]).join('') + '|' + String(charge);
}

function formulaWithCharge(formula, charge) {
  if (charge === 0) return formula;
  const mag = Math.abs(charge);
  const sign = charge > 0 ? '+' : '-';
  if (mag === 1) return formula + sign;
  return formula + '^' + String(mag) + sign;
}

export function parseFormula(formula) {
  if (formula === null || formula === undefined) return errorResult('empty formula', formula);
  const raw = String(formula).trim();
  if (!raw) return errorResult('empty formula', formula);
  let s = raw.replace(/−/g, '-').replace(/–/g, '-');
  if (s.startsWith('\\ce{') && s.endsWith('}')) s = s.slice(4, -1).trim();
  if (s.startsWith('$') && s.endsWith('$') && s.length >= 2) s = s.slice(1, -1).trim();
  s = s.replace(/\s*\((?:s|l|g|aq|cr|am)\)\s*$/, '');
  if (!s) return errorResult('empty formula', formula);
  if (s.includes('.') || s.includes('·') || s.includes('⋅')) {
    return errorResult('hydrate or multi-component formulas are not a single molecule', formula);
  }
  const extracted = extractCharge(s);
  let body = extracted[0];
  const charge = extracted[1];
  body = body.replace(/ /g, '').trim();
  if (!body) return errorResult('no formula found', formula);
  let composition;
  try {
    const parsedSeq = parseSequence(body, 0, '');
    composition = parsedSeq[0];
    if (parsedSeq[1] !== body.length) throw new Error('unexpected trailing characters');
  } catch (exc) {
    return errorResult(exc.message, formula);
  }
  if (Object.keys(composition).length === 0) return errorResult('empty formula', formula);
  const totalAtoms = Object.values(composition).reduce((a, b) => a + b, 0);
  const sig = signature(composition, charge);
  const formulaWithChargeText = formulaWithCharge(body, charge);
  return {
    ok: true,
    input: raw,
    formula: body,
    charge,
    formulaWithCharge: formulaWithChargeText,
    composition,
    totalAtoms,
    signature: sig,
  };
}

export function getElement(symbol) {
  const rec = ELEMENTS[symbol];
  return rec ? { ...rec } : null;
}

export function countValenceElectrons(formula) {
  const parsed = typeof formula === 'string' ? parseFormula(formula) : formula;
  if (!parsed || !parsed.ok) return parsed || errorResult('empty formula', formula);
  const breakdown = [];
  let total = 0;
  for (const [sym, count] of Object.entries(parsed.composition)) {
    const rec = ELEMENTS[sym];
    if (!rec.mainGroup || rec.valenceElectrons === null) {
      return errorResult(`element ${sym} is not a main-group element with a simple valence count`, parsed.input);
    }
    const val = rec.valenceElectrons;
    total += val * count;
    breakdown.push({ element: sym, valence: val, count, subtotal: val * count });
  }
  const charge = parsed.charge;
  const adjusted = total - charge;
  return {
    ok: true,
    input: parsed.input !== undefined ? parsed.input : formula,
    formula: parsed.formula,
    charge,
    formulaWithCharge: parsed.formulaWithCharge,
    composition: parsed.composition,
    totalAtoms: parsed.totalAtoms,
    breakdown,
    totalValenceElectrons: adjusted,
  };
}

// ---------------------------------------------------------------------------
// Reference and template tables
// ---------------------------------------------------------------------------
function buildReferenceMap() {
  const out = {};
  for (const entry of REFERENCE_ANGLES) {
    const parsed = parseFormula(entry.formula);
    if (!parsed.ok) throw new Error(`bad reference formula ${entry.formula}`);
    const sig = signature(parsed.composition, parseInt(entry.charge, 10));
    out[sig] = entry;
  }
  return out;
}

function buildTemplateMaps() {
  const byFormula = {};
  const bySignature = {};
  for (const entry of TEMPLATES) {
    const parsed = parseFormula(entry.formula);
    if (!parsed.ok) throw new Error(`bad template formula ${entry.formula}`);
    const key = parsed.formula + chargeSuffix(parseInt(entry.charge, 10));
    if (Object.prototype.hasOwnProperty.call(byFormula, key)) {
      throw new Error(`duplicate template formula ${key}`);
    }
    byFormula[key] = entry;
    const sig = signature(parsed.composition, parseInt(entry.charge, 10));
    if (!bySignature[sig]) bySignature[sig] = [];
    bySignature[sig].push(entry);
  }
  return [byFormula, bySignature];
}

const REFERENCE_MAP = buildReferenceMap();
const TEMPLATE_MAPS = buildTemplateMaps();
const TEMPLATE_BY_FORMULA = TEMPLATE_MAPS[0];
const TEMPLATE_BY_SIGNATURE = TEMPLATE_MAPS[1];

function lookupReference(sig) {
  const entry = REFERENCE_MAP[sig];
  if (!entry) return null;
  return { angles: [...entry.angles], note: entry.note || '' };
}

function chargeSuffix(charge) {
  if (charge === 0) return '';
  const mag = Math.abs(charge);
  const sign = charge > 0 ? '+' : '-';
  return mag === 1 ? sign : '^' + String(mag) + sign;
}

function lookupTemplate(parsed) {
  const key = parsed.formula + chargeSuffix(parsed.charge);
  const direct = TEMPLATE_BY_FORMULA[key];
  if (direct) return [direct, null];
  const ambiguousList = AMBIGUOUS_FORMULAS[key];
  if (ambiguousList) {
    const choices = ambiguousList.join(' or ');
    return [null, errorResult(`ambiguous formula ${parsed.formulaWithCharge}: use one of ${choices}`, parsed.input)];
  }
  const matches = TEMPLATE_BY_SIGNATURE[parsed.signature] || [];
  if (matches.length === 1) return [matches[0], null];
  if (matches.length > 1) {
    const choices = matches.map((m) => `${m.formula} (${m.name})`).join(' or ');
    return [null, errorResult(`ambiguous formula ${parsed.formulaWithCharge}: use one of ${choices}`, parsed.input)];
  }
  return [null, null];
}

function elementEn(symbol) {
  const rec = ELEMENTS[symbol];
  if (!rec || rec.electronegativity === null || rec.electronegativity === undefined) return 0;
  return Number(rec.electronegativity);
}

function hybridizationFor(domains) {
  const v = HYBRIDIZATION[String(domains)];
  return v === undefined ? null : v;
}

function shapeFor(domains, effectiveLp) {
  const v = SHAPES[`${domains}-${effectiveLp}`];
  return v === undefined ? null : v;
}

function bondType(order) {
  const map = { 1: 'single', 2: 'double', 3: 'triple', 4: 'quadruple' };
  return map[order] || 'unknown';
}

function octetSatisfied(element, electronCount) {
  if (element === 'H') return electronCount === 2;
  const rec = ELEMENTS[element];
  if (rec.period <= 2) return electronCount === 8;
  return electronCount >= 8;
}

function atomRecord(index, element, bos, lonePairs, unpaired, formalCharge, bondingDomains, localGeometry) {
  const domains = bondingDomains + lonePairs + ((lonePairs === 0 && unpaired > 0) ? 1 : 0);
  const effectiveLp = lonePairs + ((lonePairs === 0 && unpaired > 0) ? 1 : 0);
  const eg = domains > 0 ? ((ELECTRON_GEOMETRIES[String(domains)] || {}).name ?? null) : 'monatomic';
  const shape = domains > 0 ? shapeFor(domains, effectiveLp) : null;
  let mg;
  if (localGeometry !== null && localGeometry !== undefined) mg = localGeometry;
  else if (bondingDomains === 1 && domains > 1) mg = 'terminal';
  else if (shape) mg = shape.name;
  else mg = domains === 0 ? 'monatomic' : null;
  const electronCount = 2 * bos + 2 * lonePairs + unpaired;
  return {
    index,
    element,
    lonePairs,
    unpairedElectrons: unpaired,
    formalCharge,
    bondOrderSum: bos,
    bondingDomains,
    electronDomains: domains,
    electronGeometry: eg,
    molecularGeometry: mg,
    vseprNotation: shape ? shape.notation : null,
    hybridization: hybridizationFor(domains),
    electronCount,
    octetSatisfied: octetSatisfied(element, electronCount),
  };
}

// ---------------------------------------------------------------------------
// Single-centre Lewis builder
// ---------------------------------------------------------------------------
function cartesianProduct(lists) {
  if (lists.length === 0) return [[]];
  const out = [];
  const rec = (idx, current) => {
    if (idx === lists.length) { out.push(current.slice()); return; }
    for (const item of lists[idx]) {
      current.push(item);
      rec(idx + 1, current);
      current.pop();
    }
  };
  rec(0, []);
  return out;
}

function terminalOrdersChoices(terminals) {
  const choices = [];
  for (const sym of terminals) {
    const rec = ELEMENTS[sym];
    const maxOrder = rec ? (rec.maxTerminalOrder || 0) : 0;
    if (!rec || !rec.mainGroup || maxOrder < 1) return null;
    const list = [];
    for (let o = 1; o <= maxOrder; o++) list.push(o);
    choices.push(list);
  }
  return choices;
}

function evaluateOrders(V, central, terminals, orders) {
  let bos = 0;
  const termNb = [];
  const termFc = [];
  const termLp = [];
  for (let i = 0; i < terminals.length; i++) {
    const sym = terminals[i];
    const order = orders[i];
    bos += order;
    let nb;
    if (sym === 'H') {
      if (order !== 1) return null;
      nb = 0;
    } else {
      nb = 8 - 2 * order;
      if (nb < 0) return null;
    }
    const fc = ELEMENTS[sym].valenceElectrons - nb - order;
    if (Math.abs(fc) >= 2) return null;
    termNb.push(nb);
    termFc.push(fc);
    termLp.push(Math.floor(nb / 2));
  }
  const sumTermNb = termNb.reduce((a, b) => a + b, 0);
  const nbC = V - 2 * bos - sumTermNb;
  if (nbC < 0) return null;
  const lpC = Math.floor(nbC / 2);
  const unpairedC = nbC % 2;
  const eC = 2 * bos + nbC;
  const fcC = ELEMENTS[central].valenceElectrons - nbC - bos;
  const recC = ELEMENTS[central];
  const period = recC.period;
  let complete;
  if (central === 'H') {
    if (eC > 2 || bos > 1) return null;
    complete = eC === 2;
  } else if (period <= 2) {
    if (eC > 8) return null;
    complete = (eC === 8) || (unpairedC === 1 && eC === 7);
  } else {
    const cap = period >= 5 ? 16 : 14;
    if (eC > cap) return null;
    complete = (eC >= 8) || (unpairedC === 1 && eC === 7);
  }
  let enScore = 0;
  const allSyms = [central, ...terminals];
  const allFc = [fcC, ...termFc];
  for (let i = 0; i < allSyms.length; i++) enScore += allFc[i] * elementEn(allSyms[i]);
  const absFc = Math.abs(fcC) + termFc.reduce((a, b) => a + Math.abs(b), 0);
  const maxFc = Math.max(Math.abs(fcC), ...termFc.map((f) => Math.abs(f)));
  return {
    orders: [...orders],
    central,
    terminals: [...terminals],
    B: bos,
    nb_c: nbC,
    lp_c: lpC,
    unpaired_c: unpairedC,
    e_c: eC,
    fc_c: fcC,
    term_nb: termNb,
    term_fc: termFc,
    term_lp: termLp,
    complete,
    abs_fc: absFc,
    max_fc: maxFc,
    en_score: roundHalfUp(enScore, 6),
  };
}

function uniquePermutations(values) {
  const arr = [...values].sort((a, b) => a - b);
  const res = [];
  const used = new Array(arr.length).fill(false);
  const cur = [];
  const rec = () => {
    if (cur.length === arr.length) { res.push([...cur]); return; }
    for (let i = 0; i < arr.length; i++) {
      if (used[i]) continue;
      if (i > 0 && arr[i] === arr[i - 1] && !used[i - 1]) continue;
      used[i] = true;
      cur.push(arr[i]);
      rec();
      cur.pop();
      used[i] = false;
    }
  };
  rec();
  return res;
}

function resonanceStructures(central, terminals, orders, fcC, lpC, unpairedC) {
  const groups = {};
  terminals.forEach((sym, idx) => {
    if (!groups[sym]) groups[sym] = [];
    groups[sym].push(idx);
  });
  const varying = [];
  for (const [sym, indices] of Object.entries(groups)) {
    if (indices.length > 1) {
      const vals = indices.map((i) => orders[i]);
      if (new Set(vals).size > 1) {
        varying.push([indices, uniquePermutations(vals)]);
      }
    }
  }
  const makeStructure = (arr) => {
    const fcs = [fcC];
    const lps = [lpC];
    for (let i = 0; i < terminals.length; i++) {
      const sym = terminals[i];
      const o = arr[i];
      if (sym === 'H') { fcs.push(0); lps.push(0); }
      else {
        const nb = 8 - 2 * o;
        fcs.push(ELEMENTS[sym].valenceElectrons - nb - o);
        lps.push(Math.floor(nb / 2));
      }
    }
    return { bondOrders: [...arr], formalCharges: fcs, lonePairs: lps };
  };
  if (varying.length === 0) {
    return { structures: [makeStructure(orders)], allOrders: [[...orders]] };
  }
  const combos = cartesianProduct(varying.map((v) => v[1]));
  const allOrders = [];
  for (const combo of combos) {
    const arr = [...orders];
    for (let g = 0; g < varying.length; g++) {
      const indices = varying[g][0];
      const perm = combo[g];
      for (let k = 0; k < indices.length; k++) arr[indices[k]] = perm[k];
    }
    allOrders.push(arr);
  }
  return { structures: allOrders.map(makeStructure), allOrders };
}

function computePolarity(parsed, central, terminals, orders, avgOrders, avgFc, domains, shape, lpC, unpairedC) {
  const n = terminals.length;
  if (n === 1 && terminals[0] === central) {
    return {
      polar: false, magnitude: 0.0, direction: 'none', negativeEnd: null,
      note: 'Homonuclear diatomic: symmetry cancels any dipole.', source: 'computed',
    };
  }
  const eg = ELECTRON_GEOMETRIES[String(domains)];
  const directions = eg ? eg.directions : [[1, 0, 0]];
  let bondSlots = shape.bondSlots;
  const loneSlots = shape.loneSlots;
  if (bondSlots.length !== n) {
    bondSlots = Array.from({ length: n }, (_, i) => i);
  }
  const units = [];
  for (let i = 0; i < n; i++) {
    const slot = bondSlots[i];
    units.push(slot < directions.length ? directions[slot] : [1, 0, 0]);
  }
  let bondVec = [0, 0, 0];
  for (let i = 0; i < n; i++) {
    const delta = elementEn(terminals[i]) - elementEn(central);
    bondVec = vadd(bondVec, vscale(units[i], delta));
  }
  let fcVec = [0, 0, 0];
  for (let i = 0; i < n; i++) {
    fcVec = vadd(fcVec, vscale(units[i], -avgFc[i + 1]));
  }
  let lpVec = [0, 0, 0];
  if (n > 1) {
    for (const slot of loneSlots) {
      if (slot < directions.length) lpVec = vadd(lpVec, vscale(directions[slot], LP_WEIGHT));
    }
  }
  const net = vadd(vadd(bondVec, fcVec), lpVec);
  const magnitude = vnorm(net);
  const polar = magnitude > POLAR_THRESHOLD;
  let negativeEnd = null;
  let direction;
  let note;
  if (!polar) {
    direction = 'none';
    note = 'Symmetry cancels the bond dipoles.';
  } else {
    let bestDot = null;
    let bestSym = null;
    for (let i = 0; i < n; i++) {
      const d = vdot(net, units[i]);
      if (bestDot === null || d > bestDot) { bestDot = d; bestSym = terminals[i]; }
    }
    if (bestDot !== null && bestDot > 1e-9) {
      direction = `toward terminal ${bestSym}`;
      negativeEnd = bestSym;
    } else {
      direction = `toward central ${central}`;
      negativeEnd = central;
    }
    note = 'Bond dipoles, lone pairs and formal-charge separation reinforce.';
  }
  return {
    polar,
    magnitude: roundHalfUp(magnitude, 3),
    direction,
    negativeEnd,
    note,
    source: 'computed',
  };
}

function analyzeSingleCenter(parsed) {
  const comp = parsed.composition;
  const charge = parsed.charge;
  const totalAtoms = parsed.totalAtoms;
  for (const sym of Object.keys(comp)) {
    const rec = ELEMENTS[sym];
    if (!rec) return errorResult(`unknown element '${sym}'`, parsed.input);
    if (!rec.mainGroup || rec.valenceElectrons === null) {
      return errorResult(`element ${sym} is not supported by the main-group VSEPR model`, parsed.input);
    }
  }
  let V = 0;
  for (const [sym, count] of Object.entries(comp)) V += ELEMENTS[sym].valenceElectrons * count;
  V -= charge;
  const centralElements = Object.keys(comp);
  let best = null;
  for (let candIndex = 0; candIndex < centralElements.length; candIndex++) {
    const central = centralElements[candIndex];
    const recC = ELEMENTS[central];
    if (recC.group === 18 && ['He', 'Ne', 'Ar'].includes(central)) continue;
    if (central === 'H' && centralElements.length > 1) continue;
    const terminals = [];
    let removed = false;
    for (const [sym, count] of Object.entries(comp)) {
      let use = count - ((sym === central && !removed) ? 1 : 0);
      if (sym === central && !removed) removed = true;
      if (use > 0) for (let k = 0; k < use; k++) terminals.push(sym);
    }
    const n = terminals.length;
    if (n < 1 || n > 7) continue;
    if ((recC.group === 17 || recC.group === 18) && terminals.includes('H') && n > 1) continue;
    const choices = terminalOrdersChoices(terminals);
    if (choices === null) continue;
    for (const orders of cartesianProduct(choices)) {
      const ev = evaluateOrders(V, central, terminals, orders);
      if (ev === null) continue;
      if (ev.fc_c + ev.term_fc.reduce((a, b) => a + b, 0) !== charge) continue;
      const energy = 10 * ev.abs_fc + 5 * ev.max_fc + (ev.complete ? 0 : 30);
      const score = [energy, ev.B, elementEn(central), ev.en_score, candIndex, [...orders]];
      if (best === null || compareTuples(score, best.score) < 0) {
        best = { score, ev };
      }
    }
  }
  if (best === null) {
    return errorResult('no single-centre Lewis structure could be assigned; the species may be multi-centre or outside the main-group model', parsed.input);
  }
  const ev = best.ev;
  const central = ev.central;
  const terminals = ev.terminals;
  const orders = ev.orders;
  const n = terminals.length;
  const atoms = [];
  const bonds = [];
  const termRecords = [];
  for (let i = 0; i < n; i++) {
    const sym = terminals[i];
    const order = orders[i];
    let nb;
    let lp;
    let fc;
    if (sym === 'H') { nb = 0; lp = 0; fc = 0; }
    else {
      nb = 8 - 2 * order;
      lp = Math.floor(nb / 2);
      fc = ELEMENTS[sym].valenceElectrons - nb - order;
    }
    termRecords.push({ element: sym, order, lonePairs: lp, formalCharge: fc, bondOrderSum: order });
  }
  const domains = n + ev.lp_c + ((ev.lp_c === 0 && ev.unpaired_c > 0) ? 1 : 0);
  const effectiveLp = ev.lp_c + ((ev.lp_c === 0 && ev.unpaired_c > 0) ? 1 : 0);
  const shape = shapeFor(domains, effectiveLp);
  if (shape === null) {
    return errorResult(`no VSEPR shape is tabulated for ${domains} domains with ${effectiveLp} lone pair(s)`, parsed.input);
  }
  const reference = lookupReference(parsed.signature);
  const res = resonanceStructures(central, terminals, orders, ev.fc_c, ev.lp_c, ev.unpaired_c);
  const structures = res.structures;
  const resonanceCount = structures.length;
  const avgOrders = [];
  for (let i = 0; i < n; i++) {
    let sum = 0;
    for (const s of structures) sum += s.bondOrders[i];
    avgOrders.push(sum / resonanceCount);
  }
  const avgFc = [];
  for (let atomIdx = 0; atomIdx <= n; atomIdx++) {
    let sum = 0;
    for (const s of structures) sum += s.formalCharges[atomIdx];
    avgFc.push(sum / resonanceCount);
  }
  const centralRecord = atomRecord(0, central, ev.B, ev.lp_c, ev.unpaired_c, ev.fc_c, n, shape.name);
  atoms.push(centralRecord);
  for (let i = 0; i < termRecords.length; i++) {
    const tr = termRecords[i];
    atoms.push(atomRecord(i + 1, tr.element, tr.bondOrderSum, tr.lonePairs, 0, tr.formalCharge, 1, 'terminal'));
  }
  for (let i = 0; i < termRecords.length; i++) {
    bonds.push({
      a: 0, b: i + 1, order: termRecords[i].order, type: bondType(termRecords[i].order),
      averageOrder: roundHalfUp(avgOrders[i], 4),
    });
  }
  const polarity = computePolarity(parsed, central, terminals, orders, avgOrders, avgFc, domains, shape, ev.lp_c, ev.unpaired_c);
  const bondDipoles = [];
  for (let i = 0; i < termRecords.length; i++) {
    const tr = termRecords[i];
    const delta = elementEn(tr.element) - elementEn(central);
    const ad = Math.abs(delta);
    let character;
    if (ad < 0.4) character = 'nonpolar covalent';
    else if (ad < 1.7) character = 'polar covalent';
    else character = 'ionic';
    bondDipoles.push({
      a: 0, b: i + 1, elements: [central, tr.element],
      deltaEN: roundHalfUp(ad, 2), order: roundHalfUp(avgOrders[i], 3),
      character, polar: ad >= 0.4,
    });
  }
  polarity.bondDipoles = bondDipoles;
  const avgBondOrders = [];
  for (let i = 0; i < n; i++) avgBondOrders.push({ a: 0, b: i + 1, order: roundHalfUp(avgOrders[i], 4) });
  const resonance = {
    count: resonanceCount,
    equivalent: resonanceCount > 1,
    structures: resonanceCount > 1 ? structures : [],
    averageBondOrders: avgBondOrders,
    note: resonanceCount > 1
      ? `${resonanceCount} equivalent resonance structures; bond orders are averaged over the equivalent terminal atoms.`
      : 'One Lewis structure; no equivalent resonance forms.',
  };
  const warnings = [];
  for (const atom of atoms) {
    if (!atom.octetSatisfied && atom.unpairedElectrons === 0) {
      warnings.push(`${atom.element} has an incomplete octet (${atom.electronCount} electrons).`);
    }
    if (atom.unpairedElectrons > 0) warnings.push(`${atom.element} carries an unpaired electron.`);
  }
  const ionicPairs = [];
  for (const bd of bondDipoles) {
    if (bd.character === 'ionic') {
      const pair = bd.elements[0] + '-' + bd.elements[1];
      if (!ionicPairs.includes(pair)) {
        ionicPairs.push(pair);
        warnings.push(`Bond ${pair} has strong ionic character (delta EN = ${fmtNum(bd.deltaEN)}).`);
      }
    }
  }
  let refAngles;
  let angleNote;
  if (reference) { refAngles = reference.angles; angleNote = reference.note; }
  else { refAngles = []; angleNote = shape.note || ''; }
  const bondAngles = {
    ideal: [...shape.idealAngles],
    predicted: [...shape.predictedAngles],
    reference: refAngles,
    note: angleNote,
  };
  const steps = singleCenterSteps(parsed, central, terminals, orders, ev, shape, domains, reference, polarity, resonanceCount);
  return {
    ok: true,
    input: parsed.input,
    formula: parsed.formula,
    charge,
    formulaWithCharge: parsed.formulaWithCharge,
    composition: comp,
    totalAtoms,
    signature: parsed.signature,
    totalValenceElectrons: V,
    multiCenter: false,
    centralAtom: central,
    centralIndex: 0,
    electronDomains: domains,
    bondingDomains: n,
    lonePairs: ev.lp_c,
    unpairedElectrons: ev.unpaired_c,
    vseprNotation: shape.notation,
    electronGeometry: ELECTRON_GEOMETRIES[String(domains)].name,
    molecularGeometry: shape.name,
    hybridization: hybridizationFor(domains),
    bondAngles,
    atoms,
    bonds,
    formalChargeSum: atoms.reduce((a, b) => a + b.formalCharge, 0),
    resonance,
    polarity,
    sites: [{ ...centralRecord, label: `${central}1` }],
    reference,
    latex: compositionToLatex(comp, charge),
    ce: compositionToCe(comp, charge),
    steps,
    warnings,
  };
}

function singleCenterSteps(parsed, central, terminals, orders, ev, shape, domains, reference, polarity, resonanceCount = 1) {
  const comp = parsed.composition;
  const charge = parsed.charge;
  const parts = [];
  for (const [sym, count] of Object.entries(comp)) {
    const val = ELEMENTS[sym].valenceElectrons;
    parts.push(`${sym} ${val} x ${count}`);
  }
  let vline = parts.join(' + ');
  let base = 0;
  for (const [sym, count] of Object.entries(comp)) base += ELEMENTS[sym].valenceElectrons * count;
  if (charge > 0) vline = `${vline} = ${base}; charge +${charge} removes ${charge} = ${base - charge}`;
  else if (charge < 0) vline = `${vline} = ${base}; charge ${charge} adds ${-charge} = ${base - charge}`;
  else vline = `${vline} = ${base}`;
  const steps = [`Count valence electrons: ${vline}.`];
  steps.push(`Central atom: ${central}; terminal atoms: ${terminals.join(', ')}.`);
  const singles = orders.filter((o) => o === 1).length;
  const doubles = orders.filter((o) => o === 2).length;
  const triples = orders.filter((o) => o === 3).length;
  const quads = orders.filter((o) => o === 4).length;
  const orderParts = [];
  if (singles) orderParts.push(`${singles} single`);
  if (doubles) orderParts.push(`${doubles} double`);
  if (triples) orderParts.push(`${triples} triple`);
  if (quads) orderParts.push(`${quads} quadruple`);
  const bondWord = orders.length === 1 ? 'bond' : 'bonds';
  steps.push(`Bonding: ${orderParts.join(', ')} ${bondWord} (${ev.B} electron pairs); remaining ${ev.nb_c} electron(s) on ${central} as ${ev.lp_c} lone pair(s)${ev.unpaired_c ? ` plus ${ev.unpaired_c} unpaired electron(s)` : ''}.`);
  const fcBits = [`${central} ${ev.fc_c}`];
  for (let i = 0; i < terminals.length; i++) fcBits.push(`${terminals[i]} ${ev.term_fc[i]}`);
  steps.push(`Formal charges: ${fcBits.join(', ')} (sum ${ev.fc_c + ev.term_fc.reduce((a, b) => a + b, 0)}).`);
  if (resonanceCount > 1) {
    steps.push(`Resonance: ${resonanceCount} equivalent structures; equivalent bonds share the bond order equally.`);
  }
  let lpText = `${ev.lp_c} lone pair(s)`;
  if (ev.unpaired_c) lpText += ` and ${ev.unpaired_c} unpaired electron(s)`;
  steps.push(`Electron domains around ${central}: ${terminals.length} bonding + ${lpText} = ${domains}; electron geometry ${ELECTRON_GEOMETRIES[String(domains)].name}, hybridization ${hybridizationFor(domains)}.`);
  if (reference) {
    const angleText = reference.angles.map((a) => fmtNum(a) + ' deg').join(', ');
    steps.push(`Molecular geometry: ${shape.name} (${shape.notation}); reference bond angle ${angleText}.`);
  } else if (shape.predictedAngles.length) {
    const angleText = shape.predictedAngles.map((a) => fmtNum(a) + ' deg').join(', ');
    steps.push(`Molecular geometry: ${shape.name} (${shape.notation}); predicted bond angle ${angleText}.`);
  } else {
    steps.push(`Molecular geometry: ${shape.name} (${shape.notation}); diatomic, no bond angle.`);
  }
  steps.push(`Polarity: ${polarity.polar ? 'polar' : 'nonpolar'}; ${polarity.note}`);
  return steps;
}

// ---------------------------------------------------------------------------
// Templates and monatomic species
// ---------------------------------------------------------------------------
function analyzeTemplate(parsed, template) {
  const atomsSyms = [...template.atoms];
  const bonds = template.bonds.map((b) => [...b]);
  const fc = [...template.formalCharges];
  const charge = parseInt(template.charge, 10);
  const n = atomsSyms.length;
  const bos = new Array(n).fill(0);
  const nbr = new Array(n).fill(0);
  for (const [a, b, order] of bonds) {
    bos[a] += order; bos[b] += order;
    nbr[a] += 1; nbr[b] += 1;
  }
  for (let i = 0; i < n; i++) {
    const sym = atomsSyms[i];
    const rec = ELEMENTS[sym];
    if (!rec || !rec.mainGroup || rec.valenceElectrons === null) {
      return errorResult(`element ${sym} is not supported by the main-group VSEPR model`, parsed.input);
    }
    const nb = rec.valenceElectrons - bos[i] - fc[i];
    if (nb < 0 || nb % 2 !== 0) {
      return errorResult(`invalid template electron count for ${sym} at atom ${i}`, parsed.input);
    }
  }
  let V = 0;
  for (const s of atomsSyms) V += ELEMENTS[s].valenceElectrons;
  V -= charge;
  const atoms = [];
  for (let i = 0; i < n; i++) {
    const sym = atomsSyms[i];
    const nb = ELEMENTS[sym].valenceElectrons - bos[i] - fc[i];
    const lp = Math.floor(nb / 2);
    const unpaired = nb % 2;
    const domains = nbr[i] + lp + ((lp === 0 && unpaired > 0) ? 1 : 0);
    const effectiveLp = lp + ((lp === 0 && unpaired > 0) ? 1 : 0);
    const shape = domains > 0 ? shapeFor(domains, effectiveLp) : null;
    let localGeometry;
    if (nbr[i] >= 2) localGeometry = shape ? shape.name : null;
    else if (nbr[i] === 1) localGeometry = 'terminal';
    else localGeometry = 'monatomic';
    atoms.push(atomRecord(i, sym, bos[i], lp, unpaired, fc[i], nbr[i], localGeometry));
  }
  const avgOrders = bonds.map(([, , order]) => Number(order));
  const eqPairs = (template.equivalentBonds || []).map((p) => [p[0], p[1]]);
  if (eqPairs.length) {
    const pairOrders = [];
    for (const [a, b] of eqPairs) {
      let found = null;
      for (let j = 0; j < bonds.length; j++) {
        const [x, y] = bonds[j];
        if ((x === a && y === b) || (x === b && y === a)) { found = [j, bonds[j][2]]; break; }
      }
      if (found) pairOrders.push(found);
    }
    if (pairOrders.length) {
      const meanOrder = pairOrders.reduce((acc, [, o]) => acc + o, 0) / pairOrders.length;
      for (const [j] of pairOrders) avgOrders[j] = meanOrder;
    }
  }
  const bondRecords = [];
  for (let j = 0; j < bonds.length; j++) {
    const [a, b, order] = bonds[j];
    bondRecords.push({ a, b, order, type: bondType(order), averageOrder: roundHalfUp(avgOrders[j], 4) });
  }
  const reference = lookupReference(parsed.signature);
  const sites = [];
  for (const atom of atoms) {
    if (atom.bondingDomains >= 2) sites.push({ ...atom, label: `${atom.element}${atom.index + 1}` });
  }
  const bondDipoles = [];
  for (let j = 0; j < bonds.length; j++) {
    const [a, b] = bonds[j];
    const symA = atomsSyms[a];
    const symB = atomsSyms[b];
    const delta = elementEn(symB) - elementEn(symA);
    const ad = Math.abs(delta);
    let character;
    if (ad < 0.4) character = 'nonpolar covalent';
    else if (ad < 1.7) character = 'polar covalent';
    else character = 'ionic';
    bondDipoles.push({
      a, b, elements: [symA, symB],
      deltaEN: roundHalfUp(ad, 2), order: roundHalfUp(avgOrders[j], 3),
      character, polar: ad >= 0.4,
    });
  }
  const polarity = {
    polar: Boolean(template.polar),
    magnitude: null,
    direction: null,
    negativeEnd: null,
    note: template.polarityNote || '',
    source: 'reference',
    bondDipoles,
  };
  let refAngles;
  let angleNote;
  if (reference) { refAngles = reference.angles; angleNote = reference.note; }
  else { refAngles = []; angleNote = ''; }
  const bondAngles = { ideal: [], predicted: [], reference: refAngles, note: angleNote };
  const resonanceCount = parseInt(template.resonanceCount || 1, 10);
  const avgBondOrders = bonds.map(([a, b], j) => ({ a, b, order: roundHalfUp(avgOrders[j], 4) }));
  const resonance = {
    count: resonanceCount,
    equivalent: resonanceCount > 1,
    structures: [],
    averageBondOrders: avgBondOrders,
    note: resonanceCount > 1
      ? `${resonanceCount} equivalent resonance forms; equivalent bond orders are averaged.`
      : 'Single Lewis structure in the template table.',
  };
  const warnings = [];
  for (const atom of atoms) {
    if (!atom.octetSatisfied && atom.unpairedElectrons === 0) {
      warnings.push(`${atom.element} has an incomplete octet (${atom.electronCount} electrons).`);
    }
    if (atom.unpairedElectrons > 0) warnings.push(`${atom.element} carries an unpaired electron.`);
  }
  const steps = [];
  const parts = [];
  for (const [sym, count] of Object.entries(parsed.composition)) {
    const val = ELEMENTS[sym].valenceElectrons;
    parts.push(`${sym} ${val} x ${count}`);
  }
  let base = 0;
  for (const [sym, count] of Object.entries(parsed.composition)) base += ELEMENTS[sym].valenceElectrons * count;
  let vline = parts.join(' + ');
  if (charge > 0) vline = `${vline} = ${base}; charge +${charge} removes ${charge} = ${base - charge}`;
  else if (charge < 0) vline = `${vline} = ${base}; charge ${charge} adds ${-charge} = ${base - charge}`;
  else vline = `${vline} = ${base}`;
  steps.push(`Count valence electrons: ${vline}.`);
  steps.push(`Connectivity: ${template.name} (${parsed.formulaWithCharge}) from the validated multi-centre template table.`);
  const fcBits = atomsSyms.map((sym, i) => `${sym} ${fc[i]}`).join(', ');
  steps.push(`Formal charges: ${fcBits} (sum ${fc.reduce((a, b) => a + b, 0)}).`);
  if (resonanceCount > 1) steps.push(`Resonance: ${resonanceCount} equivalent forms; equivalent bond orders are averaged.`);
  for (const site of sites) {
    if (site.vseprNotation) {
      steps.push(`Site ${site.label}: ${site.bondingDomains} bonding domains + ${site.lonePairs} lone pair(s) = ${site.electronDomains} (${site.electronGeometry}); ${site.molecularGeometry} (${site.vseprNotation}), ${site.hybridization}.`);
    } else {
      steps.push(`Site ${site.label}: ${site.bondingDomains} bonding domains + ${site.lonePairs} lone pair(s) = ${site.electronDomains} (${site.electronGeometry}); ${site.molecularGeometry}.`);
    }
  }
  steps.push(`Polarity: ${template.polar ? 'polar' : 'nonpolar'}; ${template.polarityNote || ''}`);
  return {
    ok: true,
    input: parsed.input,
    formula: parsed.formula,
    charge,
    formulaWithCharge: parsed.formulaWithCharge,
    composition: parsed.composition,
    totalAtoms: parsed.totalAtoms,
    signature: parsed.signature,
    totalValenceElectrons: V,
    multiCenter: true,
    templateName: template.name,
    centralAtom: null,
    centralIndex: null,
    electronDomains: null,
    bondingDomains: null,
    lonePairs: null,
    unpairedElectrons: null,
    vseprNotation: null,
    electronGeometry: null,
    molecularGeometry: null,
    hybridization: null,
    bondAngles,
    atoms,
    bonds: bondRecords,
    formalChargeSum: fc.reduce((a, b) => a + b, 0),
    resonance,
    polarity,
    sites,
    reference,
    latex: compositionToLatex(parsed.composition, charge),
    ce: compositionToCe(parsed.composition, charge),
    steps,
    warnings,
  };
}

function analyzeMonatomic(parsed) {
  const comp = parsed.composition;
  const sym = Object.keys(comp)[0];
  const rec = ELEMENTS[sym];
  if (!rec) return errorResult(`unknown element '${sym}'`, parsed.input);
  if (!rec.mainGroup || rec.valenceElectrons === null) {
    return errorResult(`element ${sym} is not supported by the main-group VSEPR model`, parsed.input);
  }
  const charge = parsed.charge;
  const V = rec.valenceElectrons - charge;
  const nb = V;
  const lp = Math.max(0, Math.floor(nb / 2));
  const unpaired = Math.max(0, nb % 2);
  const fc = charge;
  const atom = atomRecord(0, sym, 0, lp, unpaired, fc, 0, 'monatomic');
  const polarity = {
    polar: false, magnitude: 0.0, direction: 'none', negativeEnd: null,
    note: 'A monatomic species has no bond dipole.', source: 'computed', bondDipoles: [],
  };
  const steps = [
    `Monatomic species ${parsed.formulaWithCharge}: valence electrons = ${V}.`,
    `Formal charge ${charge}; ${lp} lone pair(s)${unpaired ? ` and ${unpaired} unpaired electron(s)` : ''}.`,
    'No bonds; geometry is monatomic.',
  ];
  return {
    ok: true,
    input: parsed.input,
    formula: parsed.formula,
    charge,
    formulaWithCharge: parsed.formulaWithCharge,
    composition: comp,
    totalAtoms: 1,
    signature: parsed.signature,
    totalValenceElectrons: V,
    multiCenter: false,
    centralAtom: sym,
    centralIndex: 0,
    electronDomains: 0,
    bondingDomains: 0,
    lonePairs: lp,
    unpairedElectrons: unpaired,
    vseprNotation: 'monatomic',
    electronGeometry: 'monatomic',
    molecularGeometry: 'monatomic',
    hybridization: null,
    bondAngles: { ideal: [], predicted: [], reference: [], note: 'Monatomic species: no bond angle.' },
    atoms: [atom],
    bonds: [],
    formalChargeSum: fc,
    resonance: { count: 1, equivalent: false, structures: [], averageBondOrders: [], note: 'Monatomic species.' },
    polarity,
    sites: [],
    reference: null,
    latex: compositionToLatex(comp, charge),
    ce: compositionToCe(comp, charge),
    steps,
    warnings: [],
  };
}

// ---------------------------------------------------------------------------
// Public analysis entry point
// ---------------------------------------------------------------------------
export function analyzeMolecule(formula) {
  const parsed = parseFormula(formula);
  if (!parsed.ok) return parsed;
  for (const sym of Object.keys(parsed.composition)) {
    if (!Object.prototype.hasOwnProperty.call(ELEMENTS, sym)) {
      return errorResult(`unknown element '${sym}'`, parsed.input);
    }
  }
  const templateResult = lookupTemplate(parsed);
  const template = templateResult[0];
  const templateError = templateResult[1];
  if (templateError !== null) return templateError;
  if (template !== null) return analyzeTemplate(parsed, template);
  if (parsed.totalAtoms === 1) return analyzeMonatomic(parsed);
  return analyzeSingleCenter(parsed);
}

export function buildLewisStructure(formula) {
  return analyzeMolecule(formula);
}

export function geometryForDomains(domains, lonePairs) {
  const shape = SHAPES[`${parseInt(domains, 10)}-${parseInt(lonePairs, 10)}`];
  return shape ? { ...shape } : null;
}

// ---------------------------------------------------------------------------
// Formatting helpers
// ---------------------------------------------------------------------------
function subCount(count) { return count !== 1 ? String(count) : ''; }

function compositionToLatex(composition, charge = 0) {
  let body = '';
  for (const [sym, count] of Object.entries(composition)) {
    body += sym;
    if (count !== 1) body += '_' + String(count);
  }
  if (charge !== 0) {
    const mag = Math.abs(charge);
    const sign = charge > 0 ? '+' : '-';
    const sup = (mag > 1 ? String(mag) : '') + sign;
    body += '^{' + sup + '}';
  }
  return '\\mathrm{' + body + '}';
}

function compositionToCe(composition, charge = 0) {
  const body = Object.entries(composition).map(([sym, count]) => sym + subCount(count)).join('');
  if (charge === 0) return '\\ce{' + body + '}';
  const sign = charge > 0 ? '+' : '-';
  const mag = Math.abs(charge);
  const suffix = mag === 1 ? sign : '^' + String(mag) + sign;
  return '\\ce{' + body + suffix + '}';
}

function asResult(value) {
  if (value && typeof value === 'object' && 'ok' in value) return value;
  return analyzeMolecule(value);
}

export function toLatex(value) {
  if (value && typeof value === 'object' && value.ok) {
    return value.latex || compositionToLatex(value.composition, value.charge || 0);
  }
  const parsed = parseFormula(value);
  if (!parsed.ok) return null;
  return compositionToLatex(parsed.composition, parsed.charge);
}

export function toCe(value) {
  if (value && typeof value === 'object' && value.ok) {
    return value.ce || compositionToCe(value.composition, value.charge || 0);
  }
  const parsed = parseFormula(value);
  if (!parsed.ok) return null;
  return compositionToCe(parsed.composition, parsed.charge);
}

export function formatLewisText(value) {
  const res = asResult(value);
  if (!res.ok) return `Error: ${res.error || 'unknown error'}`;
  const lines = [];
  lines.push(`Species: ${res.formulaWithCharge} (${res.totalValenceElectrons} valence electrons)`);
  lines.push('Atoms:');
  for (const atom of res.atoms) {
    lines.push(`  ${atom.element}${atom.index + 1}: ${atom.lonePairs} lone pair(s), formal charge ${atom.formalCharge}, ${atom.electronDomains} domain(s), ${atom.hybridization || 'n/a'}`);
  }
  lines.push('Bonds:');
  if (!res.bonds.length) lines.push('  none');
  for (const bond of res.bonds) {
    const a = res.atoms[bond.a].element;
    const b = res.atoms[bond.b].element;
    let extra = '';
    if (bond.averageOrder !== null && bond.averageOrder !== undefined && Math.abs(bond.averageOrder - bond.order) > 1e-9) {
      extra = `, average order ${fmtNum(bond.averageOrder)}`;
    }
    lines.push(`  ${a}${bond.a + 1}-${b}${bond.b + 1} (${bond.type}${extra})`);
  }
  if (res.multiCenter) {
    lines.push(`Multi-centre species (${res.templateName || 'template'}); local geometries:`);
    for (const site of res.sites) {
      lines.push(`  ${site.label}: ${site.vseprNotation || 'n/a'}, ${site.molecularGeometry}, ${site.hybridization || 'n/a'}`);
    }
  } else {
    lines.push(`Central atom: ${res.centralAtom}; ${res.vseprNotation}; electron geometry ${res.electronGeometry}; molecular geometry ${res.molecularGeometry}; hybridization ${res.hybridization || 'n/a'}.`);
  }
  return lines.join('\n');
}

export function formatReport(value) {
  const res = asResult(value);
  if (!res.ok) return `Error: ${res.error || 'unknown error'}`;
  const lines = [];
  lines.push(`${res.formulaWithCharge}: ${res.totalValenceElectrons} valence electrons`);
  lines.push(formatLewisText(res).split('\n').slice(1).join('\n'));
  const ba = res.bondAngles;
  if (res.multiCenter) {
    if (ba.reference && ba.reference.length) {
      lines.push('Reference bond angles: ' + ba.reference.map((a) => fmtNum(a) + ' deg').join(', '));
    }
    lines.push(`Polarity: ${res.polarity.polar ? 'polar' : 'nonpolar'} - ${res.polarity.note}`);
  } else {
    if (res.multiCenter === false && res.totalAtoms > 1 && res.vseprNotation !== 'monatomic') {
      const angles = (ba.reference && ba.reference.length ? ba.reference
        : (ba.predicted && ba.predicted.length ? ba.predicted
          : (ba.ideal || [])));
      const angleLabel = ba.reference && ba.reference.length ? 'reference'
        : (ba.predicted && ba.predicted.length ? 'predicted' : 'ideal');
      if (angles.length) {
        lines.push(`Bond angles (${angleLabel}): ` + angles.map((a) => fmtNum(a) + ' deg').join(', '));
      } else {
        lines.push('Bond angles: none (diatomic or monatomic).');
      }
    }
    lines.push(`Resonance: ${res.resonance.count} form(s); ${res.resonance.note}`);
    const pol = res.polarity;
    if (pol.polar) {
      lines.push(`Polarity: polar (${pol.direction}; magnitude ${fmtNum(pol.magnitude)} in Pauling-difference units)`);
    } else {
      lines.push(`Polarity: nonpolar (${pol.note})`);
    }
  }
  if (res.warnings && res.warnings.length) {
    for (const w of res.warnings) lines.push(`Note: ${w}`);
  }
  return lines.join('\n');
}

export function formatSummary(value) {
  const res = asResult(value);
  if (!res.ok) return `Error: ${res.error || 'unknown error'}`;
  if (res.multiCenter) {
    const sites = res.sites.map((s) => `${s.label} ${s.molecularGeometry} (${s.hybridization})`).join('; ');
    return `${res.formulaWithCharge}: multi-centre (${sites}); ${res.polarity.polar ? 'polar' : 'nonpolar'}`;
  }
  if (res.vseprNotation === 'monatomic') return `${res.formulaWithCharge}: monatomic`;
  const raw = res.bondAngles.reference && res.bondAngles.reference.length
    ? res.bondAngles.reference
    : (res.bondAngles.predicted || []);
  const angleText = raw.length ? raw.map((a) => fmtNum(a) + ' deg').join(', ') : 'no bond angle';
  return `${res.formulaWithCharge}: ${res.molecularGeometry} (${res.vseprNotation}), ${res.hybridization}, ${angleText}, ${res.polarity.polar ? 'polar' : 'nonpolar'}`;
}

export default {
  GEOMETRY_DATA, ELEMENTS, ELECTRON_GEOMETRIES, SHAPES, HYBRIDIZATION, REFERENCE_ANGLES, TEMPLATES,
  AMBIGUOUS_FORMULAS, parseFormula, countValenceElectrons, getElement, analyzeMolecule,
  buildLewisStructure, geometryForDomains, toLatex, toCe, formatLewisText, formatReport, formatSummary,
};

// Optional command-line entry point: node molecular_geometry.js [--json] FORMULA ...
if (typeof process !== 'undefined' && process.argv && process.argv[1] && process.argv[1].endsWith('molecular_geometry.js')) {
  const args = process.argv.slice(2);
  let asJson = false;
  let rest = args;
  if (rest[0] === '--json') { asJson = true; rest = rest.slice(1); }
  if (!rest.length) {
    process.stdout.write('usage: node molecular_geometry.js [--json] FORMULA [FORMULA ...]\n');
    process.exitCode = 1;
  } else {
    for (const item of rest) {
      const result = analyzeMolecule(item);
      if (asJson) process.stdout.write(JSON.stringify(result) + '\n');
      else process.stdout.write(formatReport(result) + '\n\n');
    }
  }
}

/**
 * Ion decomposition, ionic formula assembly, acids/bases, activity series,
 * ambient states and solubility rules — all driven by data/reaction_rules.json.
 */
import { REACTION_DATA } from './reaction-data.js';
import {
  ChemError, parseFormula, formulaKey, hillKey, isElementSymbol, elementName,
} from './reaction-formula.js';

const DATA = REACTION_DATA;
const ELEMENT_SET = new Set(DATA.elements);
const CATIONS = DATA.monatomic_cations;
const ANIONS = DATA.monatomic_anions;
const PREFERRED = DATA.preferred_cation_charge;

function gcdInt(a, b) {
  a = Math.abs(a); b = Math.abs(b);
  while (b) { const t = a % b; a = b; b = t; }
  return a || 1;
}

// Pre-parse polyatomic ions into element vectors.
const POLY_IONS = DATA.polyatomic_ions.map(ion => {
  const p = parseFormula(ion.formula);
  return {
    formula: ion.formula,
    charge: ion.charge,
    name: ion.name,
    kind: ion.kind,
    elements: p.elements,
    vector: p.elements,
  };
});

// Pre-parse acids and index by composition key.
const ACID_LIST = DATA.acids.map(a => {
  const p = parseFormula(a.formula);
  return { ...a, elements: p.elements, key: hillKey(p.elements, 0) };
});
const ACID_BY_KEY = new Map();
for (const a of ACID_LIST) {
  ACID_BY_KEY.set(a.key, a);
  for (const alias of a.aliases || []) {
    ACID_BY_KEY.set(formulaKey(alias), a);
  }
}

// Solubility overrides indexed by composition key.
const SOL_OVERRIDES = new Map();
for (const o of DATA.solubility.overrides || []) {
  SOL_OVERRIDES.set(formulaKey(o.formula), o);
}

// Ambient states indexed by composition key.
const STATE_BY_KEY = new Map();
for (const s of DATA.states || []) {
  STATE_BY_KEY.set(formulaKey(s.formula), s.state);
}

const METAL_SERIES = DATA.activity_series.metals;
const HALOGEN_SERIES = DATA.activity_series.halogens;

export function activityRank(symbol) {
  return METAL_SERIES.indexOf(symbol);
}

export function isMetalAbove(a, b) {
  const ra = activityRank(a);
  const rb = activityRank(b);
  if (ra < 0 || rb < 0) return null;
  return ra < rb;
}

export function halogenRank(formula) {
  const m = String(formula).match(/^([A-Z][a-z]?)(\d*)$/);
  if (!m) return -1;
  const diatomic = `${m[1]}2`;
  return HALOGEN_SERIES.indexOf(diatomic);
}

export function isHalogenAbove(a, b) {
  const ra = halogenRank(a);
  const rb = halogenRank(b);
  if (ra < 0 || rb < 0) return null;
  return ra < rb;
}

export function halogenSymbol(formula) {
  const m = String(formula).match(/^([A-Z][a-z]?)(\d*)$/);
  return m ? m[1] : null;
}

const ELEMENT_GASES = new Set(['H2', 'N2', 'O2', 'F2', 'Cl2', 'He', 'Ne', 'Ar', 'Kr', 'Xe', 'Rn']);
const ELEMENT_LIQUIDS = new Set(['Br2', 'Hg']);

// Room-temperature state for substances missing from the reference table:
// elemental substances follow their standard state and ionic compounds are solids.
function ambientState(p) {
  const els = p.elements || {};
  const syms = Object.keys(els);
  if (!syms.length) return null;
  if (p.skeleton && p.skeleton.includes('·')) return 's';
  if (syms.length === 1) {
    const sym = syms[0];
    const formula = sym + (els[sym] === 1 ? '' : String(els[sym]));
    if (ELEMENT_LIQUIDS.has(formula)) return 'l';
    if (ELEMENT_GASES.has(formula)) return 'g';
    return 's';
  }
  if (findAcid(p)) return null;
  if (decomposeIonic(p)) return 's';
  return null;
}

export function stateFor(formula, fallback = null) {
  try {
    const p = typeof formula === 'string' ? parseFormula(formula) : formula;
    if (p.charge !== 0) return fallback;
    const known = STATE_BY_KEY.get(hillKey(p.elements, 0));
    if (known !== undefined) return known;
    const ambient = ambientState(p);
    return ambient ?? fallback;
  } catch {
    return fallback;
  }
}

// ---------------------------------------------------------------------------
// Top-level structural units of a formula
// ---------------------------------------------------------------------------
export function topLevelUnits(skeleton) {
  if (!skeleton || skeleton.includes('·')) return null;
  const units = [];
  let i = 0;
  const n = skeleton.length;
  while (i < n) {
    const ch = skeleton[i];
    if (ch === ' ') { i++; continue; }
    if (ch === '(' || ch === '[') {
      const closers = [];
      let j = i;
      for (; j < n; j++) {
        if (skeleton[j] === '(') closers.push(')');
        else if (skeleton[j] === '[') closers.push(']');
        else if (skeleton[j] === ')' || skeleton[j] === ']') {
          if (!closers.length || closers[closers.length - 1] !== skeleton[j]) return null;
          closers.pop();
          if (!closers.length) break;
        }
      }
      if (j >= n) return null;
      const inner = skeleton.slice(i + 1, j);
      let k = j + 1;
      let digits = '';
      while (k < n && skeleton[k] >= '0' && skeleton[k] <= '9') { digits += skeleton[k]; k++; }
      const count = digits ? parseInt(digits, 10) : 1;
      let innerParsed;
      try { innerParsed = parseFormula(inner); } catch { return null; }
      if (innerParsed.charge !== 0) return null;
      units.push({ kind: 'group', text: inner, count, elements: innerParsed.elements });
      i = k;
      continue;
    }
    if (ch >= 'A' && ch <= 'Z') {
      let sym = ch;
      if (i + 1 < n && skeleton[i + 1] >= 'a' && skeleton[i + 1] <= 'z') {
        const two = skeleton.slice(i, i + 2);
        if (ELEMENT_SET.has(two)) sym = two;
      }
      if (!ELEMENT_SET.has(sym)) return null;
      let k = i + sym.length;
      let digits = '';
      while (k < n && skeleton[k] >= '0' && skeleton[k] <= '9') { digits += skeleton[k]; k++; }
      const count = digits ? parseInt(digits, 10) : 1;
      units.push({ kind: 'element', symbol: sym, count });
      i = k;
      continue;
    }
    return null;
  }
  return units;
}

function unitElements(unit) {
  if (unit.kind === 'element') return { [unit.symbol]: unit.count };
  const out = {};
  for (const [el, cnt] of Object.entries(unit.elements)) out[el] = cnt * unit.count;
  return out;
}

function sliceVector(units, start, end) {
  const vec = {};
  for (let i = start; i < end; i++) {
    for (const [el, cnt] of Object.entries(unitElements(units[i]))) {
      vec[el] = (vec[el] || 0) + cnt;
    }
  }
  return vec;
}

function matchVectorToIon(vec, ion) {
  // Find a positive integer n with vec === ion.elements * n.
  let n = null;
  const keys = new Set([...Object.keys(vec), ...Object.keys(ion.elements)]);
  for (const k of keys) {
    const a = vec[k] || 0;
    const b = ion.elements[k] || 0;
    if (b === 0) { if (a !== 0) return null; continue; }
    if (a === 0 || a % b !== 0) return null;
    const q = a / b;
    if (n === null) n = q;
    else if (n !== q) return null;
  }
  return n && n > 0 ? n : null;
}

function polyCandidates(vec, kind) {
  const out = [];
  for (const ion of POLY_IONS) {
    if (ion.kind !== kind) continue;
    const n = matchVectorToIon(vec, ion);
    if (n) out.push({ ion, count: n });
  }
  return out;
}

function matchAnionCandidates(units, start, end) {
  const out = [];
  // Monatomic: all units refer to the same element.
  const syms = new Set();
  let total = 0;
  let monoOk = true;
  for (let i = start; i < end; i++) {
    const u = units[i];
    if (u.kind !== 'element') { monoOk = false; break; }
    syms.add(u.symbol);
    total += u.count;
  }
  if (monoOk && syms.size === 1) {
    const sym = [...syms][0];
    const q = ANIONS[sym];
    if (q) out.push({
      anion: { formula: sym, charge: -q, polyatomic: false, element: sym, name: elementName(sym) },
      count: total,
    });
  }
  const vec = sliceVector(units, start, end);
  for (const { ion, count } of polyCandidates(vec, 'anion')) {
    out.push({
      anion: { formula: ion.formula, charge: ion.charge, polyatomic: true, name: ion.name },
      count,
    });
  }
  return out;
}

function matchCationCandidates(units, start, end) {
  const out = [];
  const vec = sliceVector(units, start, end);
  for (const { ion, count } of polyCandidates(vec, 'cation')) {
    out.push({
      cation: { formula: ion.formula, charge: ion.charge, polyatomic: true, name: ion.name },
      count,
    });
  }
  // Monatomic: exactly one element unit.
  if (end - start === 1 && units[start].kind === 'element') {
    const u = units[start];
    const allowed = CATIONS[u.symbol];
    if (allowed) {
      for (const q of allowed) {
        out.push({
          cation: { formula: u.symbol, charge: q, polyatomic: false, element: u.symbol, name: elementName(u.symbol) },
          count: u.count,
        });
      }
    }
  }
  return out;
}

/**
 * Decompose a neutral ionic formula into cation and anion.
 * Returns null when the formula is not a recognisable simple ionic compound.
 */
const MOLECULAR_KEYS = new Set(['H2O', 'H2O2', 'NH3', 'CH4', 'CO2', 'CO', 'SO2', 'SO3', 'NO', 'NO2', 'N2O', 'N2O4', 'O2', 'O3', 'H2', 'N2', 'F2', 'Cl2', 'Br2', 'I2'].map(f => hillKey(parseFormula(f).elements, 0)));

export function decomposeIonic(formula) {
  let p;
  try {
    p = typeof formula === 'string' ? parseFormula(formula) : formula;
  } catch {
    return null;
  }
  if (p.charge !== 0) return null;
  if (MOLECULAR_KEYS.has(hillKey(p.elements, 0))) return null;
  const units = topLevelUnits(p.skeleton);
  if (!units || units.length < 2) return null;
  const n = units.length;
  const trySplit = (catRange, anRange) => {
    const cations = matchCationCandidates(units, catRange[0], catRange[1]);
    if (!cations.length) return null;
    const anions = matchAnionCandidates(units, anRange[0], anRange[1]);
    if (!anions.length) return null;
    for (const { anion, count: nAn } of anions) {
      for (const { cation, count: nCat } of cations) {
        if (cation.charge * nCat + anion.charge * nAn !== 0) continue;
        return {
          formula: p.formula,
          skeleton: p.skeleton,
          cation,
          anion,
          cation_count: nCat,
          anion_count: nAn,
        };
      }
    }
    return null;
  };
  // Cation first (NaCl, Al2(SO4)3, ...), then anion first for organic salts
  // written in the conventional CH3COONa style.
  for (let k = 1; k < n; k++) {
    const res = trySplit([0, k], [k, n]);
    if (res) return res;
  }
  for (let k = 1; k < n; k++) {
    const res = trySplit([k, n], [0, k]);
    if (res) return res;
  }
  return null;
}

export function cationFromElement(symbol, charge = null) {
  const allowed = CATIONS[symbol];
  if (!allowed) return null;
  const q = charge != null ? charge : PREFERRED[symbol];
  if (q == null || !allowed.includes(q)) return null;
  return { formula: symbol, charge: q, polyatomic: false, element: symbol, name: elementName(symbol) };
}

export function anionFromElement(symbol, charge = null) {
  const q = ANIONS[symbol];
  if (!q) return null;
  const c = charge != null ? charge : -q;
  return { formula: symbol, charge: c, polyatomic: false, element: symbol, name: elementName(symbol) };
}

export function preferredCharge(symbol) {
  return PREFERRED[symbol] ?? (CATIONS[symbol] ? CATIONS[symbol][0] : null);
}

// ---------------------------------------------------------------------------
// Acid / base / oxide classification
// ---------------------------------------------------------------------------
export function findAcid(formula) {
  let p;
  try { p = typeof formula === 'string' ? parseFormula(formula) : formula; } catch { return null; }
  if (p.charge !== 0) return null;
  const key = hillKey(p.elements, 0);
  return ACID_BY_KEY.get(key) || null;
}

export function isAcid(formula) {
  return !!findAcid(formula);
}

export function findBase(formula) {
  let p;
  try { p = typeof formula === 'string' ? parseFormula(formula) : formula; } catch { return null; }
  if (p.charge !== 0) return null;
  const key = hillKey(p.elements, 0);
  if (key === formulaKey('NH3')) {
    return {
      formula: p.formula, name: 'ammonia', molecular: true,
      cation: { formula: 'NH4', charge: 1, polyatomic: true, name: 'ammonium' },
      anion: { formula: 'OH', charge: -1, polyatomic: true, name: 'hydroxide' },
      strength: 'weak',
    };
  }
  const ionic = decomposeIonic(p);
  if (ionic && ionic.anion.formula === 'OH' && ionic.anion.charge === -1) {
    return {
      formula: p.formula,
      name: `${ionic.cation.name} hydroxide`,
      molecular: false,
      cation: ionic.cation,
      anion: ionic.anion,
      cation_count: ionic.cation_count,
      anion_count: ionic.anion_count,
      strength: isStrongBase(ionic.cation.formula) ? 'strong' : 'weak',
    };
  }
  return null;
}

export function isBase(formula) {
  return !!findBase(formula);
}

export function isStrongBase(cationFormula) {
  return ['Li', 'Na', 'K', 'Rb', 'Cs', 'Ba', 'Sr'].includes(cationFormula);
}

export function isStrongAcid(formula) {
  const a = findAcid(formula);
  return !!(a && a.strong);
}

/** Metal oxide: ionic compound of a metal cation and O2-. */
export function metalOxideInfo(formula) {
  let p;
  try { p = typeof formula === 'string' ? parseFormula(formula) : formula; } catch { return null; }
  if (p.charge !== 0) return null;
  if (findAcid(p)) return null;
  const ionic = decomposeIonic(p);
  if (!ionic) return null;
  if (!ionic.anion || ionic.anion.formula !== 'O' || ionic.anion.charge !== -2) return null;
  if (ionic.cation.polyatomic) return null;
  if (!ELEMENT_SET.has(ionic.cation.formula)) return null;
  // Exclude nonmetals/metalloids that form acidic or neutral oxides.
  if (['H', 'C', 'N', 'P', 'S', 'Se', 'Te', 'Cl', 'Br', 'I', 'F', 'Si', 'B', 'As'].includes(ionic.cation.formula)) return null;
  return ionic;
}

export function nonmetalOxideInfo(formula) {
  let p;
  try { p = typeof formula === 'string' ? parseFormula(formula) : formula; } catch { return null; }
  if (p.charge !== 0) return null;
  const els = Object.keys(p.elements);
  if (!els.includes('O')) return null;
  const nonmetals = ['C', 'N', 'S', 'P', 'Cl', 'Br', 'I', 'Si', 'B', 'As', 'Se'];
  if (!els.every(e => e === 'O' || nonmetals.includes(e))) return null;
  if (els.length === 1) return null; // O2/O3
  const key = hillKey(p.elements, 0);
  const map = {
    [formulaKey('CO2')]: { acid: 'H2CO3', anion: { formula: 'CO3', charge: -2, polyatomic: true }, waterReaction: true, name: 'carbon dioxide' },
    [formulaKey('SO2')]: { acid: 'H2SO3', anion: { formula: 'SO3', charge: -2, polyatomic: true }, waterReaction: true, name: 'sulfur dioxide' },
    [formulaKey('SO3')]: { acid: 'H2SO4', anion: { formula: 'SO4', charge: -2, polyatomic: true }, waterReaction: true, name: 'sulfur trioxide' },
    [formulaKey('N2O5')]: { acid: 'HNO3', anion: { formula: 'NO3', charge: -1, polyatomic: true }, waterReaction: true, name: 'dinitrogen pentoxide' },
    [formulaKey('N2O3')]: { acid: 'HNO2', anion: { formula: 'NO2', charge: -1, polyatomic: true }, waterReaction: true, name: 'dinitrogen trioxide' },
    [formulaKey('P2O5')]: { acid: 'H3PO4', anion: { formula: 'PO4', charge: -3, polyatomic: true }, waterReaction: true, name: 'phosphorus pentoxide' },
    [formulaKey('P4O10')]: { acid: 'H3PO4', anion: { formula: 'PO4', charge: -3, polyatomic: true }, waterReaction: true, name: 'phosphorus pentoxide' },
    [formulaKey('Cl2O7')]: { acid: 'HClO4', anion: { formula: 'ClO4', charge: -1, polyatomic: true }, waterReaction: true, name: 'dichlorine heptoxide' },
    [formulaKey('Cl2O')]: { acid: 'HClO', anion: { formula: 'ClO', charge: -1, polyatomic: true }, waterReaction: true, name: 'dichlorine monoxide' },
    [formulaKey('NO2')]: { acid: 'HNO3', anion: { formula: 'NO3', charge: -1, polyatomic: true }, waterReaction: true, mixed: true, name: 'nitrogen dioxide' },
    [formulaKey('CO')]: { acid: null, anion: null, waterReaction: false, name: 'carbon monoxide' },
    [formulaKey('NO')]: { acid: null, anion: null, waterReaction: false, name: 'nitric oxide' },
    [formulaKey('SiO2')]: { acid: null, anion: null, waterReaction: false, name: 'silicon dioxide' },
  };
  const info = map[key];
  if (!info) return null;
  return { ...info, formula: p.formula, key };
}

// ---------------------------------------------------------------------------
// Ionic formula assembly
// ---------------------------------------------------------------------------
/** Smallest whole-number counts for a cation/anion charge pair. */
export function ionicCounts(cationCharge, anionCharge) {
  const a = Math.abs(cationCharge);
  const b = Math.abs(anionCharge);
  const g = gcdInt(a, b);
  return { cation_count: b / g, anion_count: a / g };
}

function isPolyatomicFormula(formula) {
  return !isElementSymbol(formula) && formula.length > 1;
}

/** Assemble a neutral formula from a cation and an anion. */
export function formatIonic(cation, anion, options = {}) {
  if (!cation || !anion) throw new ChemError('formatIonic requires a cation and an anion');
  if (cation.charge <= 0) throw new ChemError('Cation charge must be positive');
  if (anion.charge >= 0) throw new ChemError('Anion charge must be negative');
  const { cation_count: nCat, anion_count: nAn } = ionicCounts(cation.charge, anion.charge);
  const catFormula = typeof cation === 'string' ? cation : cation.formula;
  const anFormula = typeof anion === 'string' ? anion : anion.formula;
  // Acids: look up the conventional molecular formula for H+ + anion.
  if (catFormula === 'H') {
    const match = ACID_LIST.find(a => a.anion === anFormula && a.anion_charge === anion.charge);
    if (match) return match.formula;
    return `H${nCat > 1 ? nCat : ''}${anFormula}${nAn > 1 ? nAn : ''}`;
  }
  if (catFormula === 'NH4' && anFormula === 'OH') return 'NH4OH';
  const catPoly = cation.polyatomic ?? isPolyatomicFormula(catFormula);
  const anPoly = anion.polyatomic ?? isPolyatomicFormula(anFormula);
  const catText = catPoly && nCat > 1 ? `(${catFormula})${nCat}` : `${catFormula}${nCat > 1 ? nCat : ''}`;
  const anText = anPoly && nAn > 1 ? `(${anFormula})${nAn}` : `${anFormula}${nAn > 1 ? nAn : ''}`;
  return options.reverse ? anText + catText : catText + anText;
}

/** Formula written with the anion first (e.g. acetate salts: CH3COONa style). */
export function formatIonicAnionFirst(cation, anion) {
  return formatIonic(cation, anion, { reverse: true });
}

/** Unstable products that immediately collapse to gases/water. */
export function decomposeUnstable(formula) {
  let p;
  try { p = typeof formula === 'string' ? parseFormula(formula) : formula; } catch { return null; }
  const key = hillKey(p.elements, 0);
  const map = {
    [formulaKey('H2CO3')]: ['H2O', 'CO2'],
    [formulaKey('H2SO3')]: ['H2O', 'SO2'],
    [formulaKey('H2S2O3')]: ['H2O', 'SO2', 'S'],
    [formulaKey('NH4OH')]: ['H2O', 'NH3'],
    [formulaKey('AgOH')]: ['Ag2O', 'H2O'],
    [formulaKey('H2CrO4')]: ['H2O', 'CrO3'],
  };
  return map[key] || null;
}

// ---------------------------------------------------------------------------
// Solubility rules
// ---------------------------------------------------------------------------
export function solubility(formula) {
  let p;
  try { p = typeof formula === 'string' ? parseFormula(formula) : formula; } catch {
    return { category: 'unknown', soluble: null, precipitates: false, reason: 'unparseable formula' };
  }
  if (p.charge !== 0) {
    return { category: 'soluble', soluble: true, precipitates: false, ion: true, reason: 'ions are mobile in solution' };
  }
  const acid = findAcid(p);
  if (acid) {
    return { category: 'soluble', soluble: true, precipitates: false, acid: true, reason: 'common acids are soluble in water' };
  }
  const key = hillKey(p.elements, 0);
  const ionic = decomposeIonic(p);
  if (!ionic) {
    const ox = nonmetalOxideInfo(p);
    if (ox) {
      return { category: ox.waterReaction ? 'reacts' : 'insoluble', soluble: false, precipitates: false, oxide: true, reason: ox.waterReaction ? `${ox.name} reacts with water to form ${ox.acid}` : `${ox.name} is not appreciably soluble in water` };
    }
    const mo = metalOxideInfo(p);
    if (mo) {
      return { category: 'insoluble', soluble: false, precipitates: false, oxide: true, reason: 'metal oxides are generally insoluble in water' };
    }
    return { category: 'unknown', soluble: null, precipitates: false, reason: 'not a recognised simple ionic compound' };
  }
  const over = SOL_OVERRIDES.get(key);
  const base = { cation: ionic.cation, anion: ionic.anion };
  if (over) {
    const cat = over.category;
    return {
      ...base, category: cat,
      soluble: cat === 'soluble',
      precipitates: cat === 'insoluble' || cat === 'slightly_soluble',
      reason: over.note || `specific rule for ${p.formula}`,
    };
  }
  const catSym = ionic.cation.formula;
  const anSym = ionic.anion.formula;
  const sol = DATA.solubility;
  const out = (category, reason) => ({
    ...base, category,
    soluble: category === 'soluble',
    precipitates: category === 'insoluble' || category === 'slightly_soluble',
    reason,
  });
  // Oxides, peroxides, nitrides, phosphides, carbides and hydrides react with
  // water instead of dissolving into separate ions; keep them molecular.
  if (['O', 'O2', 'N', 'P', 'C', 'H'].includes(anSym)) {
    return out('insoluble', 'oxides, peroxides, nitrides, phosphides, carbides and hydrides do not dissolve as separate ions in water');
  }
  if (sol.always_soluble_cations.includes(catSym)) {
    return out('soluble', `${ionic.cation.name} salts are soluble (alkali metal / ammonium rule)`);
  }
  if (sol.always_soluble_anions.includes(anSym)) {
    return out('soluble', `${ionic.anion.name} salts are soluble (nitrate/acetate/chlorate/perchlorate rule)`);
  }
  if (anSym === 'OH') {
    if (sol.hydroxide_soluble_cations.includes(catSym)) return out('soluble', 'hydroxides of Group 1 metals, Ba, Sr and NH4+ are soluble');
    if (sol.hydroxide_slightly_soluble_cations.includes(catSym)) return out('slightly_soluble', `${ionic.cation.name} hydroxide is only slightly soluble`);
    return out('insoluble', `most metal hydroxides are insoluble (${ionic.cation.name} hydroxide is insoluble)`);
  }
  if (['Cl', 'Br', 'I'].includes(anSym)) {
    if (sol.halide_insoluble_cations.includes(catSym)) return out('insoluble', `halides of Ag, Pb, Hg and Tl are insoluble (${ionic.cation.name} halide precipitates)`);
    return out('soluble', 'most chloride, bromide and iodide salts are soluble');
  }
  if (anSym === 'SO4') {
    if (sol.sulfate_insoluble_cations.includes(catSym)) return out('insoluble', `sulfates of Ba, Sr, Pb, Ag and Hg(I) are insoluble`);
    return out('soluble', 'most sulfate salts are soluble');
  }
  if (sol.insoluble_anions.includes(anSym)) {
    if (sol.insoluble_exception_cations.includes(catSym)) return out('soluble', `salts of alkali metals and NH4+ are soluble`);
    return out('insoluble', `most ${ionic.anion.name} salts are insoluble`);
  }
  return out('unknown', `no solubility rule matches ${p.formula}`);
}

export function isSolubleSalt(formula) {
  const s = solubility(formula);
  return s.category === 'soluble';
}

export default {
  decomposeIonic, topLevelUnits, formatIonic, formatIonicAnionFirst, ionicCounts,
  solubility, isSolubleSalt, findAcid, isAcid, findBase, isBase, isStrongAcid,
  isStrongBase, metalOxideInfo, nonmetalOxideInfo, decomposeUnstable,
  activityRank, isMetalAbove, halogenRank, isHalogenAbove, halogenSymbol,
  stateFor, cationFromElement, anionFromElement, preferredCharge,
};

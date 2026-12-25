/**
 * Element database and atomic weights.
 *
 * A zero-dependency ES module used by the browser app, the Office task panes
 * and Node 20+ tests. The data lives in elements-data.js, generated from
 * app/data/elements.json, so lookups are synchronous and work offline without
 * a network request.
 *
 * Atomic weights are the CIAAW abridged standard atomic weights (2024 table,
 * based on the IUPAC "Atomic Weights 2021" report). Elements without a
 * standard atomic weight use the conventional bracketed mass number. Other
 * properties come from the PubChem periodic table compilation of CRC/NIST
 * values. See DATA_META and THIRD_PARTY_NOTICES.md for the full source notes.
 *
 * @module elements
 */
import { ELEMENTS_DATA } from './elements-data.js';

/** Deep-freeze a JSON-shaped value so shared records cannot be mutated. */
function deepFreeze(value) {
  if (value && typeof value === 'object' && !Object.isFrozen(value)) {
    Object.freeze(value);
    for (const key of Object.keys(value)) deepFreeze(value[key]);
  }
  return value;
}

/** Metadata: data version, atomic-weight basis, property sources and licence. */
export const DATA_META = deepFreeze(ELEMENTS_DATA.meta);

/** Data schema version. */
export const DATA_VERSION = DATA_META.version;

/** All 118 elements in atomic-number order (Z = 1..118). */
export const ELEMENTS = deepFreeze(ELEMENTS_DATA.elements);

/** Polyatomic ions (formula, charge, composition, display). */
export const POLYATOMIC_IONS = deepFreeze(ELEMENTS_DATA.polyatomicIons);

/** Element symbols in atomic-number order, e.g. ['H', 'He', ...]. */
export const ELEMENT_SYMBOLS = Object.freeze(ELEMENTS.map(e => e.symbol));

/** Symbol -> name map (US spelling; see element.nameIUPAC for Al/Cs). */
export const ELEMENT_NAMES = Object.freeze(
  Object.fromEntries(ELEMENTS.map(e => [e.symbol, e.name])),
);

/** Symbol -> atomic number map. */
export const ATOMIC_NUMBER = Object.freeze(
  Object.fromEntries(ELEMENTS.map(e => [e.symbol, e.atomicNumber])),
);

/** Symbol -> numeric atomic weight (bracketed mass number for radioactive elements). */
export const ATOMIC_WEIGHTS = Object.freeze(
  Object.fromEntries(ELEMENTS.map(e => [e.symbol, e.atomicWeight])),
);

const BY_Z = new Map(ELEMENTS.map(e => [e.atomicNumber, e]));
const BY_SYMBOL = new Map(ELEMENTS.map(e => [e.symbol, e]));

/** Frozen object keyed by atomic number (1..118); mirrors Python ELEMENTS_BY_Z. */
export const ELEMENTS_BY_Z = Object.freeze(
  Object.fromEntries(ELEMENTS.map(e => [e.atomicNumber, e])),
);

/** Frozen object keyed by element symbol; mirrors Python ELEMENTS_BY_SYMBOL. */
export const ELEMENTS_BY_SYMBOL = Object.freeze(
  Object.fromEntries(ELEMENTS.map(e => [e.symbol, e])),
);
const BY_NAME = new Map();
for (const e of ELEMENTS) {
  BY_NAME.set(e.name.toLowerCase(), e);
  if (e.nameIUPAC) BY_NAME.set(e.nameIUPAC.toLowerCase(), e);
  for (const alias of e.aliases || []) BY_NAME.set(alias.toLowerCase(), e);
}
const SUB_SUP_TO_ASCII = {
  '\u2080': '0', '\u2081': '1', '\u2082': '2', '\u2083': '3', '\u2084': '4',
  '\u2085': '5', '\u2086': '6', '\u2087': '7', '\u2088': '8', '\u2089': '9',
  '\u2070': '0', '\u00b9': '1', '\u00b2': '2', '\u00b3': '3', '\u2074': '4',
  '\u2075': '5', '\u2076': '6', '\u2077': '7', '\u2078': '8', '\u2079': '9',
  '\u207a': '+', '\u207b': '-', '^': '', '{': '', '}': '', ' ': '',
};

function ionKey(text) {
  return [...String(text ?? '').trim()].map(ch => SUB_SUP_TO_ASCII[ch] ?? ch).join('').toLowerCase();
}

const POLY_BY_KEY = new Map();
for (const p of POLYATOMIC_IONS) {
  for (const key of [p.formula, p.display, p.name, ...(p.aliases || [])]) {
    const k = ionKey(key);
    if (k && !POLY_BY_KEY.has(k)) POLY_BY_KEY.set(k, p);
  }
}

function normalizedKey(key) {
  if (typeof key === 'number') return Number.isFinite(key) ? String(Math.trunc(key)) : '';
  return String(key ?? '').trim();
}

/**
 * Look up an element by atomic number, symbol, name or alias.
 * Case-insensitive for symbols and names; numeric strings are treated as Z.
 * @param {number|string} key
 * @returns {object|null}
 */
export function getElement(key) {
  if (typeof key === 'number') {
    return Number.isInteger(key) ? BY_Z.get(key) ?? null : null;
  }
  const text = normalizedKey(key);
  if (!text) return null;
  if (/^\d+$/.test(text)) return BY_Z.get(Number(text)) ?? null;
  return BY_SYMBOL.get(text) ?? BY_SYMBOL.get(text[0].toUpperCase() + text.slice(1).toLowerCase())
    ?? BY_NAME.get(text.toLowerCase()) ?? null;
}

/**
 * Like getElement, but throws a RangeError when the key is unknown.
 * @param {number|string} key
 * @returns {object}
 */
export function requireElement(key) {
  const el = getElement(key);
  if (!el) throw new RangeError(`Unknown element: ${String(key)}`);
  return el;
}

/** Look up by atomic number (1..118). Returns null outside the range. */
export function byAtomicNumber(z) {
  return Number.isInteger(z) ? BY_Z.get(z) ?? null : null;
}

/** Look up by element symbol, e.g. 'Fe'. Returns null when unknown. */
export function bySymbol(symbol) {
  const text = String(symbol ?? '').trim();
  if (!text) return null;
  return BY_SYMBOL.get(text)
    ?? BY_SYMBOL.get(text[0].toUpperCase() + text.slice(1).toLowerCase())
    ?? null;
}

/** Look up by English name or alias, e.g. 'iron', 'aluminium', 'caesium'. */
export function byName(name) {
  return BY_NAME.get(String(name ?? '').trim().toLowerCase()) ?? null;
}

/** Atomic number for a symbol, or 0 for unknown input (parser-friendly). */
export function atomicNumber(symbol) {
  return bySymbol(symbol)?.atomicNumber ?? getElement(symbol)?.atomicNumber ?? 0;
}

/** Element name for a symbol, falling back to the input when unknown. */
export function elementName(symbol) {
  const el = bySymbol(symbol) ?? getElement(symbol);
  return el ? el.name : String(symbol ?? '');
}

/** True when the string is exactly a known element symbol (case-sensitive). */
export function isElement(symbol) {
  return typeof symbol === 'string' && BY_SYMBOL.has(symbol);
}

/**
 * Atomic weight used for calculations, in g/mol (numerically equal to u).
 * Radioactive elements without a standard atomic weight return the bracketed
 * mass number. Throws RangeError for unknown elements.
 * @param {number|string} key atomic number, symbol or name
 * @returns {number}
 */
export function atomicWeight(key) {
  return requireElement(key).atomicWeight;
}

/**
 * Atomic-weight details for display and provenance.
 * @param {number|string} key
 * @returns {{value:number, uncertainty:number|null, kind:string, display:string, standard:object}}
 */
export function atomicWeightInfo(key) {
  const el = requireElement(key);
  return {
    value: el.atomicWeight,
    uncertainty: el.atomicWeightUncertainty,
    kind: el.atomicWeightKind,
    display: el.atomicWeightDisplay,
    standard: el.standardAtomicWeight,
  };
}

/**
 * Sum atomic weights for a composition map, e.g. {H: 2, O: 1} -> 18.015.
 * Counts must be finite positive numbers.
 * @param {Record<string, number>} counts
 * @returns {number}
 */
export function sumAtomicWeights(counts) {
  if (!counts || typeof counts !== 'object') throw new TypeError('counts must be an object');
  let total = 0;
  for (const [symbol, count] of Object.entries(counts)) {
    const w = atomicWeight(symbol);
    if (typeof count !== 'number' || !Number.isFinite(count) || count < 0) {
      throw new RangeError(`Invalid count for ${symbol}: ${String(count)}`);
    }
    total += w * count;
  }
  return total;
}

/** Elements in an IUPAC group (1..18). f-block elements have group null. */
export function elementsInGroup(group) {
  if (!Number.isInteger(group) || group < 1 || group > 18) {
    throw new RangeError(`Group must be an integer 1..18, got ${String(group)}`);
  }
  return ELEMENTS.filter(e => e.group === group);
}

/** Elements in a period (1..7). */
export function elementsInPeriod(period) {
  if (!Number.isInteger(period) || period < 1 || period > 7) {
    throw new RangeError(`Period must be an integer 1..7, got ${String(period)}`);
  }
  return ELEMENTS.filter(e => e.period === period);
}

/** Elements in a block ('s', 'p', 'd' or 'f'). */
export function elementsInBlock(block) {
  const b = String(block ?? '').toLowerCase();
  if (!['s', 'p', 'd', 'f'].includes(b)) {
    throw new RangeError(`Block must be one of s, p, d, f, got ${String(block)}`);
  }
  return ELEMENTS.filter(e => e.block === b);
}

/** Lanthanide or actinide series (returns [] for other names). */
export function elementsInSeries(series) {
  const s = String(series ?? '').trim().toLowerCase();
  return ELEMENTS.filter(e => e.series === s);
}

/** Elements with a given category, e.g. 'transition metal' or 'halogen'. */
export function elementsByCategory(category) {
  const c = String(category ?? '').trim().toLowerCase();
  return ELEMENTS.filter(e => e.category === c);
}

/**
 * Ranked element search on symbol, name, IUPAC alias and atomic number.
 * Exact matches come first, then prefix matches, then substring matches.
 * @param {string} query
 * @param {{limit?: number}} [opts]
 * @returns {object[]}
 */
export function searchElements(query, opts = {}) {
  const text = String(query ?? '').trim();
  if (!text) return [];
  const lower = text.toLowerCase();
  const seen = new Set();
  const out = [];
  const push = el => {
    if (el && !seen.has(el.atomicNumber)) {
      seen.add(el.atomicNumber);
      out.push(el);
    }
  };
  if (/^\d+$/.test(text)) {
    const z = Number(text);
    if (z >= 1 && z <= 118) push(BY_Z.get(z));
  }
  const exact = bySymbol(text) ?? byName(text);
  if (exact) push(exact);
  for (const e of ELEMENTS) {
    if (e.symbol.toLowerCase().startsWith(lower)) push(e);
  }
  for (const e of ELEMENTS) {
    const names = [e.name, e.nameIUPAC, ...(e.aliases || [])].filter(Boolean).map(n => n.toLowerCase());
    if (names.some(n => n.startsWith(lower))) push(e);
  }
  for (const e of ELEMENTS) {
    const names = [e.name, e.nameIUPAC, ...(e.aliases || [])].filter(Boolean).map(n => n.toLowerCase());
    if (names.some(n => n.includes(lower))) push(e);
  }
  const limit = Number.isInteger(opts.limit) && opts.limit > 0 ? opts.limit : out.length;
  return out.slice(0, limit);
}

/**
 * Standard 18-column periodic-table coordinates.
 *
 * Main table occupies rows 1..7 and columns 1..18 (H at (1,1), He at (18,1)).
 * The f-block is laid out on rows 9 and 10 starting at column 3: La..Lu on
 * row 9 and Ac..Lr on row 10 (columns 3..17). Row 8 is intentionally empty.
 * @returns {{atomicNumber:number, symbol:string, column:number, row:number, block:string, series:string|null}[]}
 */
export function periodicTableLayout() {
  const out = [];
  for (const e of ELEMENTS) {
    let column;
    let row;
    if (e.series === 'lanthanide') {
      row = 9;
      column = 3 + (e.atomicNumber - 57);
    } else if (e.series === 'actinide') {
      row = 10;
      column = 3 + (e.atomicNumber - 89);
    } else {
      row = e.period;
      column = e.group;
    }
    out.push({ atomicNumber: e.atomicNumber, symbol: e.symbol, column, row, block: e.block, series: e.series });
  }
  return out;
}

/**
 * Full ground-state electron configuration for an atomic number, e.g.
 * electronConfigurationForZ(26) -> '1s2 2s2 2p6 3s2 3p6 3d6 4s2'.
 * Returns an empty string outside 1..118.
 */
export function electronConfigurationForZ(z) {
  return byAtomicNumber(z)?.electronConfigurationFull ?? '';
}

/**
 * Main-group valence electron count (groups 1-2 and 13-18); d- and f-block
 * elements return 2. Unknown symbols return 0.
 */
export function valenceElectrons(symbol) {
  const el = getElement(symbol);
  if (!el) return 0;
  if (el.block === 's') return el.atomicNumber === 2 ? 2 : el.group;
  if (el.block === 'p') return el.group - 10;
  return 2;
}

/** Common oxidation states for an element as a fresh array of integers. */
export function commonOxidationStates(key) {
  return [...requireElement(key).oxidationStates];
}

/** Common monatomic ions for an element as fresh objects. */
export function commonIons(key) {
  return requireElement(key).commonIons.map(ion => ({ ...ion }));
}

/**
 * Look up a polyatomic ion by formula ("SO4^2-", "SO4\u00b2\u207b"), name
 * ("sulfate") or alias ("bicarbonate"). Returns null when unknown.
 * @param {string} query
 * @returns {object|null}
 */
export function polyatomicIon(query) {
  return POLY_BY_KEY.get(ionKey(query)) ?? null;
}

/** Search polyatomic ions by name, alias, formula or body. */
export function findPolyatomicIons(query) {
  const text = String(query ?? '').trim().toLowerCase();
  if (!text) return [];
  return POLYATOMIC_IONS.filter(p => {
    const hay = [p.formula, p.body, p.name, p.display, ...(p.aliases || [])].map(s => String(s).toLowerCase());
    return hay.some(s => s.includes(text));
  });
}

/** Count electrons in an ASCII electron configuration such as "[Ar] 3d5 4s1". */
function countConfigElectrons(config) {
  const cores = {
    He: ['1s2'],
    Ne: ['1s2', '2s2', '2p6'],
    Ar: ['1s2', '2s2', '2p6', '3s2', '3p6'],
    Kr: ['1s2', '2s2', '2p6', '3s2', '3p6', '3d10', '4s2', '4p6'],
    Xe: ['1s2', '2s2', '2p6', '3s2', '3p6', '3d10', '4s2', '4p6', '4d10', '5s2', '5p6'],
    Rn: ['1s2', '2s2', '2p6', '3s2', '3p6', '3d10', '4s2', '4p6', '4d10', '5s2', '5p6', '4f14', '5d10', '6s2', '6p6'],
  };
  let text = String(config || '').trim();
  let total = 0;
  const core = text.match(/^\[(He|Ne|Ar|Kr|Xe|Rn)\]\s*/);
  if (core) {
    for (const part of cores[core[1]]) total += Number(part.match(/\d+$/)[0]);
    text = text.slice(core[0].length);
  }
  for (const m of text.matchAll(/(\d)([spdf])(\d+)/g)) total += Number(m[3]);
  return total;
}

/**
 * Self-check the embedded database. Returns {ok, errors}; used by tests and
 * available at runtime for diagnostics.
 * @returns {{ok:boolean, errors:string[]}}
 */
export function validateElements() {
  const errors = [];
  if (!Array.isArray(ELEMENTS) || ELEMENTS.length !== 118) errors.push(`expected 118 elements, got ${ELEMENTS?.length}`);
  const symbols = new Set();
  const names = new Set();
  for (const [i, e] of ELEMENTS.entries()) {
    const z = i + 1;
    if (e.atomicNumber !== z) errors.push(`element ${i}: atomicNumber ${e.atomicNumber} != ${z}`);
    if (!/^[A-Z][a-z]?$/.test(e.symbol)) errors.push(`Z=${z}: bad symbol ${e.symbol}`);
    if (symbols.has(e.symbol)) errors.push(`duplicate symbol ${e.symbol}`);
    symbols.add(e.symbol);
    if (names.has(e.name)) errors.push(`duplicate name ${e.name}`);
    names.add(e.name);
    if (!(typeof e.atomicWeight === 'number' && e.atomicWeight > 0 && e.atomicWeight < 400)) {
      errors.push(`Z=${z}: bad atomicWeight ${e.atomicWeight}`);
    }
    if (!(e.period >= 1 && e.period <= 7)) errors.push(`Z=${z}: bad period ${e.period}`);
    if (!['s', 'p', 'd', 'f'].includes(e.block)) errors.push(`Z=${z}: bad block ${e.block}`);
    if (e.group !== null && !(e.group >= 1 && e.group <= 18)) errors.push(`Z=${z}: bad group ${e.group}`);
    if (e.block === 'f' && e.group !== null) errors.push(`Z=${z}: f-block element must have null group`);
    if (!['gas', 'liquid', 'solid', 'unknown'].includes(e.stateAtSTP)) errors.push(`Z=${z}: bad state ${e.stateAtSTP}`);
    if (!Array.isArray(e.oxidationStates) || e.oxidationStates.some(v => !Number.isInteger(v))) {
      errors.push(`Z=${z}: bad oxidationStates`);
    } else if (e.oxidationStates.some((v, k, a) => k > 0 && a[k - 1] >= v)) {
      errors.push(`Z=${z}: oxidationStates not strictly increasing`);
    }
    if (countConfigElectrons(e.electronConfigurationFull) !== z) {
      errors.push(`Z=${z}: electronConfigurationFull has ${countConfigElectrons(e.electronConfigurationFull)} electrons`);
    }
    if (e.electronConfiguration !== null && countConfigElectrons(e.electronConfiguration) !== z) {
      errors.push(`Z=${z}: electronConfiguration has ${countConfigElectrons(e.electronConfiguration)} electrons`);
    }
    for (const ion of e.commonIons || []) {
      if (!ion.formula || !Number.isInteger(ion.charge) || ion.charge === 0) errors.push(`Z=${z}: bad common ion`);
      if (!ion.formula.startsWith(e.symbol)) errors.push(`Z=${z}: ion ${ion.formula} does not start with ${e.symbol}`);
    }
    for (const field of ['electronegativity', 'meltingPointK', 'boilingPointK', 'densityGcm3']) {
      const v = e[field];
      if (v !== null && !(typeof v === 'number' && Number.isFinite(v))) errors.push(`Z=${z}: bad ${field}`);
    }
  }
  const polyFormulas = new Set();
  for (const p of POLYATOMIC_IONS) {
    if (polyFormulas.has(p.formula)) errors.push(`duplicate polyatomic ion ${p.formula}`);
    polyFormulas.add(p.formula);
    if (!Number.isInteger(p.charge) || p.charge === 0) errors.push(`bad charge for ${p.formula}`);
    const counted = Object.values(p.composition || {}).reduce((a, b) => a + b, 0);
    if (!(counted > 0)) errors.push(`empty composition for ${p.formula}`);
    for (const sym of Object.keys(p.composition || {})) {
      if (!symbols.has(sym)) errors.push(`unknown element ${sym} in ${p.formula}`);
    }
  }
  return { ok: errors.length === 0, errors };
}

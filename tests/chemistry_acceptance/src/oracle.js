/**
 * ChemCheck reference oracle (JavaScript).
 *
 * Independent reference calculations used only by the acceptance tests. This
 * module does not import application code: it exists so expected values can be
 * derived from first principles and cross-checked against the Python oracle.
 *
 * Reference data
 *   - Standard atomic weights: IUPAC/CIAAW "Standard Atomic Weights of the
 *     Elements 2021" (abridged values; mass numbers for elements without a
 *     standard atomic weight).
 *   - Gas constant R = 0.082057366 L*atm/(mol*K) and 8.314462618 J/(mol*K),
 *     Faraday constant F = 96485.33212 C/mol: CODATA 2018.
 *   - Standard reduction potentials at 25 C vs SHE: CRC Handbook of Chemistry
 *     and Physics (95th ed.) conventional values.
 */

export const ATOMIC_WEIGHTS = Object.freeze({
  H: 1.008, He: 4.0026, Li: 6.94, Be: 9.0122, B: 10.81, C: 12.011, N: 14.007,
  O: 15.999, F: 18.998, Ne: 20.180, Na: 22.990, Mg: 24.305, Al: 26.982,
  Si: 28.085, P: 30.974, S: 32.06, Cl: 35.45, Ar: 39.95, K: 39.098, Ca: 40.078,
  Sc: 44.956, Ti: 47.867, V: 50.942, Cr: 51.996, Mn: 54.938, Fe: 55.845,
  Co: 58.933, Ni: 58.693, Cu: 63.546, Zn: 65.38, Ga: 69.723, Ge: 72.630,
  As: 74.922, Se: 78.971, Br: 79.904, Kr: 83.798, Rb: 85.468, Sr: 87.62,
  Y: 88.906, Zr: 91.224, Nb: 92.906, Mo: 95.95, Tc: 98, Ru: 101.07, Rh: 102.91,
  Pd: 106.42, Ag: 107.87, Cd: 112.41, In: 114.82, Sn: 118.71, Sb: 121.76,
  Te: 127.60, I: 126.90, Xe: 131.29, Cs: 132.91, Ba: 137.33, La: 138.91,
  Ce: 140.12, Pr: 140.91, Nd: 144.24, Pm: 145, Sm: 150.36, Eu: 151.96,
  Gd: 157.25, Tb: 158.93, Dy: 162.50, Ho: 164.93, Er: 167.26, Tm: 168.93,
  Yb: 173.05, Lu: 174.97, Hf: 178.49, Ta: 180.95, W: 183.84, Re: 186.21,
  Os: 190.23, Ir: 192.22, Pt: 195.08, Au: 196.97, Hg: 200.59, Tl: 204.38,
  Pb: 207.2, Bi: 208.98, Po: 209, At: 210, Rn: 222, Fr: 223, Ra: 226,
  Ac: 227, Th: 232.04, Pa: 231.04, U: 238.03, Np: 237, Pu: 244, Am: 243,
  Cm: 247, Bk: 247, Cf: 251, Es: 252, Fm: 257, Md: 258, No: 259, Lr: 266,
  Rf: 267, Db: 268, Sg: 269, Bh: 270, Hs: 269, Mt: 278, Ds: 281, Rg: 282,
  Cn: 285, Nh: 286, Fl: 289, Mc: 290, Lv: 293, Ts: 294, Og: 294,
});

const SYMBOLS = new Set(Object.keys(ATOMIC_WEIGHTS));

export const CONSTANTS = Object.freeze({
  R_L_ATM: 0.082057366,
  R_SI: 8.314462618,
  F: 96485.33212,
  KW: 1.0e-14,
  T_STD: 273.15,
  P_STD_ATM: 1.0,
  WATER: 18.015,
});

export const VDW_CONSTANTS = Object.freeze({
  He: { a: 0.034, b: 0.0237 },
  H2: { a: 0.244, b: 0.0266 },
  N2: { a: 1.39, b: 0.0391 },
  O2: { a: 1.36, b: 0.0318 },
  CH4: { a: 2.25, b: 0.0428 },
  CO2: { a: 3.59, b: 0.0427 },
  H2O: { a: 5.46, b: 0.0305 },
  NH3: { a: 4.17, b: 0.0371 },
});

export const STANDARD_POTENTIALS = Object.freeze({
  'Li+/Li': -3.04, 'K+/K': -2.93, 'Ca2+/Ca': -2.87, 'Na+/Na': -2.71,
  'Mg2+/Mg': -2.37, 'Al3+/Al': -1.66, 'Zn2+/Zn': -0.76, 'Cr3+/Cr': -0.74,
  'Fe2+/Fe': -0.44, 'Ni2+/Ni': -0.25, 'Sn2+/Sn': -0.14, 'Pb2+/Pb': -0.13,
  'H+/H2': 0.00, 'Cu2+/Cu': 0.34, 'I2/I-': 0.54, 'Fe3+/Fe2+': 0.77,
  'Ag+/Ag': 0.80, 'Br2/Br-': 1.07, 'O2/H2O': 1.23, 'Cr2O7^2-/Cr3+': 1.33,
  'Cl2/Cl-': 1.36, 'MnO4-/Mn2+': 1.51, 'F2/F-': 2.87,
});

// ---------------------------------------------------------------------------
// Number helpers
// ---------------------------------------------------------------------------

export function round(value, decimals = 0) {
  const f = 10 ** decimals;
  const sign = value < 0 ? -1 : 1;
  return sign * Math.round((Math.abs(value) + Number.EPSILON) * f) / f;
}

/** Format to `digits` significant figures, trimming trailing zeros. */
export function formatSig(value, digits = 5) {
  if (!Number.isFinite(value)) return String(value);
  if (value === 0) return '0';
  return String(Number(value.toPrecision(digits)));
}

/** Format to fixed decimal places (half away from zero for positive values). */
export function formatFixed(value, decimals = 2) {
  return round(value, decimals).toFixed(decimals);
}

// ---------------------------------------------------------------------------
// Formula parsing
// ---------------------------------------------------------------------------

function unwrapBraced(s, start) {
  // s[start] === '{'; returns index of matching '}' or -1
  let depth = 0;
  for (let j = start; j < s.length; j++) {
    if (s[j] === '{') depth++;
    else if (s[j] === '}') { depth--; if (depth === 0) return j; }
  }
  return -1;
}

export function normalizeFormulaText(input) {
  let s = String(input ?? '').trim();
  s = s.replace(/^\$+|\$+$/g, '').trim();
  // Unwrap one or more \ce{...} / \pu{...} wrappers.
  for (let k = 0; k < 3; k++) {
    const m = s.match(/^\\(?:ce|pu)\s*\{/);
    if (!m) break;
    const open = m[0].length - 1;
    const close = unwrapBraced(s, open);
    if (close !== s.length - 1) break;
    s = s.slice(open + 1, close).trim();
  }
  s = s.replace(/\\cdotp|\\cdot/g, '·');
  s = s.replace(/\\[,;:! ]/g, '');
  s = s.replace(/\\mathrm\s*\{([^{}]*)\}|\\text\s*\{([^{}]*)\}/g, (_, a, b) => a ?? b ?? '');
  s = s.replace(/[−–—]/g, '-');
  s = s.replace(/\s+/g, ' ').trim();
  return s;
}

function splitTopLevelDots(s) {
  const parts = [];
  let cur = '';
  let depth = 0;
  for (let i = 0; i < s.length; i++) {
    const ch = s[i];
    if (ch === '(' || ch === '[' || ch === '{') depth++;
    else if (ch === ')' || ch === ']' || ch === '}') depth = Math.max(0, depth - 1);
    if (depth === 0 && (ch === '·' || ch === '.' || ch === '⋅' || ch === '*')) {
      parts.push(cur);
      cur = '';
    } else {
      cur += ch;
    }
  }
  parts.push(cur);
  return parts.map(p => p.trim()).filter(p => p.length > 0);
}

function parseFormulaUnit(text) {
  const s = text.replace(/\s+/g, '');
  if (!s) throw new Error('Empty formula');
  const n = s.length;
  let i = 0;
  const elements = {};
  let charge = 0;
  let sawToken = false;
  let sawElectron = false;

  const addEl = (sym, count) => {
    elements[sym] = (elements[sym] || 0) + count;
  };

  function readDigits() {
    const start = i;
    while (i < n && s[i] >= '0' && s[i] <= '9') i++;
    return i > start ? parseInt(s.slice(start, i), 10) : null;
  }

  function readBracedDigits() {
    if (s[i] !== '{') return null;
    const j = s.indexOf('}', i);
    if (j < 0) throw new Error('Unclosed "{" in formula');
    const body = s.slice(i + 1, j).trim();
    if (!/^\d+$/.test(body)) throw new Error(`Expected digits in braces, got "${body}"`);
    i = j + 1;
    return parseInt(body, 10);
  }

  function readSubscript() {
    if (s[i] === '_') {
      i++;
      if (s[i] === '{') {
        const v = readBracedDigits();
        return v == null ? 1 : v;
      }
      const v = readDigits();
      return v == null ? 1 : v;
    }
    const v = readDigits();
    return v == null ? null : v;
  }

  function parseCaret() {
    // i points at '^'
    i++;
    let body;
    if (s[i] === '{') {
      const j = s.indexOf('}', i);
      if (j < 0) throw new Error('Unclosed "^{" in formula');
      body = s.slice(i + 1, j);
      i = j + 1;
    } else {
      const m = s.slice(i).match(/^(\d*[+-]|[+-]\d+|\d+)/);
      if (!m) throw new Error('Invalid "^" notation in formula');
      body = m[1];
      i += body.length;
    }
    body = body.replace(/\s+/g, '');
    let m = body.match(/^(\d*)([+-])$/);
    if (m) {
      const mag = m[1] ? parseInt(m[1], 10) : 1;
      return { kind: 'charge', value: (m[2] === '+' ? 1 : -1) * mag };
    }
    m = body.match(/^([+-])(\d+)$/);
    if (m) {
      return { kind: 'charge', value: (m[1] === '+' ? 1 : -1) * parseInt(m[2], 10) };
    }
    if (/^\d+$/.test(body)) {
      // Isotope mass prefix, optionally followed by _{atomicNumber}.
      if (s[i] === '_') {
        i++;
        if (s[i] === '{') {
          const j = s.indexOf('}', i);
          if (j < 0) throw new Error('Unclosed "_{" in formula');
          i = j + 1;
        } else {
          while (i < n && s[i] >= '0' && s[i] <= '9') i++;
        }
      }
      return { kind: 'isotope', mass: parseInt(body, 10) };
    }
    throw new Error(`Invalid charge or isotope "^${body}"`);
  }

  if (/[0-9]/.test(s[0] || '')) {
    // Leading stoichiometric coefficient on a standalone formula is ignored,
    // matching parseChemFormula/parse_formula in the application.
    readDigits();
  }

  while (i < n) {
    const ch = s[i];
    // Explicit charge or isotope prefix.
    if (ch === '^') {
      const c = parseCaret();
      if (c.kind === 'charge') charge += c.value;
      continue;
    }
    // Group.
    if (ch === '(' || ch === '[') {
      const stack = [];
      let j = i;
      for (; j < n; j++) {
        const c = s[j];
        if (c === '(' || c === '[') stack.push(c);
        else if (c === ')' || c === ']') {
          const open = stack.pop();
          if ((c === ')' && open !== '(') || (c === ']' && open !== '[')) {
            throw new Error('Mismatched brackets in formula');
          }
          if (stack.length === 0) break;
        }
      }
      if (j >= n) throw new Error('Unclosed group in formula');
      const inner = s.slice(i + 1, j);
      i = j + 1;
      const mult = readSubscript();
      const sub = parseFormulaUnit(inner);
      for (const [el, cnt] of Object.entries(sub.elements)) addEl(el, cnt * (mult == null ? 1 : mult));
      charge += sub.charge;
      sawToken = true;
      continue;
    }
    // Electron.
    if (ch === 'e') {
      const nxt = s[i + 1];
      if (nxt === '^' || nxt === '+' || nxt === '-' || nxt === undefined) {
        sawElectron = true;
        i++;
        sawToken = true;
        if (s[i] === '^') {
          const c = parseCaret();
          if (c.kind === 'charge') charge += c.value;
        } else if (s[i] === '+' || s[i] === '-') {
          const sign = s[i] === '+' ? 1 : -1;
          i++;
          const rest = s.slice(i);
          if (/^\d+$/.test(rest)) {
            charge += sign * parseInt(rest, 10);
            i = n;
          } else {
            charge += sign;
          }
        }
        continue;
      }
      throw new Error(`Unexpected "e" in formula "${text}"`);
    }
    // Element symbol.
    if (ch >= 'A' && ch <= 'Z') {
      const two = s.slice(i, i + 2);
      let sym;
      if (two.length === 2 && /^[A-Z][a-z]$/.test(two) && SYMBOLS.has(two)) {
        sym = two;
        i += 2;
      } else if (SYMBOLS.has(ch)) {
        sym = ch;
        i += 1;
      } else {
        throw new Error(`Unknown element symbol "${two.length === 2 && /^[A-Z][a-z]$/.test(two) ? two : ch}" in formula "${text}"`);
      }
      let count = 1;
      let hadDigits = false;
      if (s[i] === '_') {
        count = readSubscript();
        hadDigits = true;
      } else {
        const v = readDigits();
        if (v != null) { count = v; hadDigits = true; }
      }
      const firstToken = !sawToken;
      sawToken = true;
      if (s[i] === '^') {
        const c = parseCaret();
        if (c.kind === 'charge') charge += c.value;
        addEl(sym, count);
        continue;
      }
      if (s[i] === '+' || s[i] === '-') {
        const sign = s[i] === '+' ? 1 : -1;
        const rest = s.slice(i + 1);
        if (rest === '') {
          i++;
          if (firstToken && hadDigits) {
            // Fe2+ / O2- / Al3+: single-element ion, digits are the charge.
            charge += sign * count;
            addEl(sym, 1);
          } else {
            // NH4+ / MnO4- / Cl-: trailing sign is a unit charge.
            charge += sign;
            addEl(sym, count);
          }
          continue;
        }
        if (/^\d+$/.test(rest)) {
          // Fe+2 style charge.
          i = n;
          if (firstToken && hadDigits) {
            charge += sign * parseInt(rest, 10);
            addEl(sym, 1);
          } else {
            charge += sign * parseInt(rest, 10);
            addEl(sym, count);
          }
          continue;
        }
      }
      addEl(sym, count);
      continue;
    }
    // Trailing unit charge after a group or sequence.
    if (ch === '+' || ch === '-') {
      const sign = ch === '+' ? 1 : -1;
      const rest = s.slice(i + 1);
      if (rest === '') {
        charge += sign;
        i++;
        continue;
      }
      if (/^\d+$/.test(rest)) {
        charge += sign * parseInt(rest, 10);
        i = n;
        continue;
      }
      throw new Error(`Unexpected "${ch}" in formula "${text}"`);
    }
    throw new Error(`Unexpected character "${ch}" in formula "${text}"`);
  }

  if (Object.keys(elements).length === 0 && !sawElectron) throw new Error(`No elements found in formula "${text}"`);
  return { elements, charge, electron: sawElectron };
}

export function parseFormula(input) {
  const raw = String(input ?? '').trim();
  const normalized = normalizeFormulaText(raw).replace(/\((s|l|g|aq|cr|am)\)/g, '').trim();
  const segments = splitTopLevelDots(normalized);
  if (segments.length === 0) throw new Error(`Empty formula "${raw}"`);
  const elements = {};
  let charge = 0;
  let hasElectron = false;
  segments.forEach((seg, idx) => {
    let text = seg;
    let mult = 1;
    const m = text.match(/^(\d+)\s*(.*)$/);
    if (m) {
      if (idx > 0) mult = parseInt(m[1], 10);
      text = m[2].trim();
    }
    if (!text) throw new Error(`Empty hydrate segment in formula "${raw}"`);
    const part = parseFormulaUnit(text);
    for (const [el, cnt] of Object.entries(part.elements)) {
      elements[el] = (elements[el] || 0) + cnt * mult;
    }
    charge += part.charge;
    if (part.electron) hasElectron = true;
  });
  if (Object.keys(elements).length === 0 && !hasElectron) throw new Error(`No elements found in formula "${raw}"`);
  return { formula: raw, elements, charge };
}

export function hillOrder(elements) {
  const keys = Object.keys(elements).filter(k => elements[k] > 0 && k !== 'e');
  if (keys.includes('C')) {
    const rest = keys.filter(k => k !== 'C' && k !== 'H').sort();
    return ['C', ...(keys.includes('H') ? ['H'] : []), ...rest];
  }
  return keys.sort();
}

export function formulaFromCounts(counts) {
  const ordered = hillOrder(counts);
  let out = '';
  for (const el of ordered) {
    const c = counts[el];
    out += el + (c === 1 ? '' : String(c));
  }
  return out;
}

// ---------------------------------------------------------------------------
// Molar mass and composition
// ---------------------------------------------------------------------------

export function molarMass(formula) {
  const { elements } = parseFormula(formula);
  let total = 0;
  for (const [el, count] of Object.entries(elements)) {
    if (el === 'e') continue;
    if (!(el in ATOMIC_WEIGHTS)) throw new Error(`No atomic weight for ${el}`);
    total += ATOMIC_WEIGHTS[el] * count;
  }
  return total;
}

export function percentComposition(formula) {
  const { elements } = parseFormula(formula);
  const total = molarMass(formula);
  const out = {};
  for (const el of hillOrder(elements)) {
    out[el] = (ATOMIC_WEIGHTS[el] * elements[el] / total) * 100;
  }
  return { molarMass: total, elements: out };
}

// ---------------------------------------------------------------------------
// Empirical / molecular / hydrate formulas
// ---------------------------------------------------------------------------

function integerRatioSearch(ratios, maxMultiplier = 20, tolerance = 0.08) {
  const base = Math.min(...ratios);
  if (!(base > 0)) throw new Error('Mole ratios must be positive');
  const normalized = ratios.map(r => r / base);
  let best = null;
  for (let k = 1; k <= maxMultiplier; k++) {
    const scaled = normalized.map(r => r * k);
    const maxErr = Math.max(...scaled.map(v => Math.abs(v - Math.round(v))));
    const candidate = { multiplier: k, maxErr, counts: scaled.map(v => Math.round(v)) };
    if (maxErr <= tolerance) return { ...candidate, exact: true };
    if (!best || maxErr < best.maxErr) best = candidate;
  }
  return { ...best, exact: false };
}

function elementMolesFromMasses(masses) {
  const moles = {};
  for (const [el, mass] of Object.entries(masses)) {
    if (!(el in ATOMIC_WEIGHTS)) throw new Error(`No atomic weight for ${el}`);
    if (mass < 0) throw new Error('Mass cannot be negative');
    moles[el] = mass / ATOMIC_WEIGHTS[el];
  }
  return moles;
}

/**
 * Empirical formula from one of:
 *   { percent: {C: 40.0, H: 6.7, O: 53.3} }
 *   { masses: {C: 0.0400, H: 0.0067, O: 0.0533} }
 *   { combustion: { sampleMass, co2Mass, h2oMass } }  (C/H/O sample)
 */
export function empiricalFormula(input) {
  let masses;
  const tol = input.tolerance ?? 0.08;
  if (input.percent) {
    masses = { ...input.percent };
  } else if (input.masses) {
    masses = { ...input.masses };
  } else if (input.combustion) {
    const { sampleMass, co2Mass, h2oMass } = input.combustion;
    if (!(sampleMass > 0)) throw new Error('sampleMass must be positive');
    const mCO2 = ATOMIC_WEIGHTS.C + 2 * ATOMIC_WEIGHTS.O;
    const mH2O = 2 * ATOMIC_WEIGHTS.H + ATOMIC_WEIGHTS.O;
    const cMass = co2Mass * (ATOMIC_WEIGHTS.C / mCO2);
    const hMass = h2oMass * ((2 * ATOMIC_WEIGHTS.H) / mH2O);
    const oMass = sampleMass - cMass - hMass;
    if (oMass < -1e-9) throw new Error('Combustion masses exceed the sample mass');
    masses = { C: cMass, H: hMass };
    if (oMass > 1e-9) masses.O = oMass;
  } else {
    throw new Error('empiricalFormula needs percent, masses or combustion input');
  }
  const moles = elementMolesFromMasses(masses);
  const entries = Object.entries(moles).filter(([, v]) => v > 0);
  if (entries.length === 0) throw new Error('No positive element amounts');
  const elements = entries.map(([el]) => el);
  const ratios = entries.map(([, v]) => v);
  const result = integerRatioSearch(ratios, 20, tol);
  const counts = {};
  elements.forEach((el, idx) => { counts[el] = result.counts[idx]; });
  const formula = formulaFromCounts(counts);
  return { formula, multiplier: result.multiplier, exact: result.exact, maxError: result.maxErr };
}

export function molecularFormula({ empirical, molarMass: mm }) {
  const parsed = parseFormula(empirical);
  const empMass = molarMass(empirical);
  const ratio = mm / empMass;
  const n = Math.round(ratio);
  if (n < 1) throw new Error('Molar mass is smaller than the empirical formula mass');
  const counts = {};
  for (const [el, cnt] of Object.entries(parsed.elements)) counts[el] = cnt * n;
  return { formula: formulaFromCounts(counts), multiplier: n, residual: Math.abs(ratio - n) };
}

export function hydrateFromMassLoss({ anhydrousFormula, anhydrousMass, waterMass }) {
  if (!(anhydrousMass > 0) || !(waterMass > 0)) throw new Error('Masses must be positive');
  const mAnh = molarMass(anhydrousFormula);
  const nAnhydrous = anhydrousMass / mAnh;
  const nWater = waterMass / CONSTANTS.WATER;
  const n = Math.round(nWater / nAnhydrous);
  if (n < 1) throw new Error('Hydration number is below 1');
  const suffix = n === 1 ? 'H2O' : `${n}H2O`;
  return {
    formula: `${anhydrousFormula}·${suffix}`,
    waters: n,
    ratio: nWater / nAnhydrous,
    residual: Math.abs(nWater / nAnhydrous - n),
  };
}

// ---------------------------------------------------------------------------
// Equations and stoichiometry
// ---------------------------------------------------------------------------

function splitSpecies(side) {
  const s = side.trim();
  if (!s) return [];
  if (/\s+\+\s+/.test(s)) return s.split(/\s+\+\s+/).map(t => t.trim()).filter(Boolean);
  const out = [];
  let cur = '';
  for (let i = 0; i < s.length; i++) {
    const ch = s[i];
    if (ch === '+') {
      const prev = s[i - 1] || '';
      const next = s[i + 1] || '';
      const separator = prev !== '^' && next !== '' && /[A-Z0-9([]/.test(next);
      if (separator && cur.trim()) {
        out.push(cur.trim());
        cur = '';
        continue;
      }
    }
    cur += ch;
  }
  if (cur.trim()) out.push(cur.trim());
  return out;
}

export function parseEquation(equation) {
  const s = String(equation ?? '').replace(/\\ce\s*\{([\s\S]*)\}/, '$1').trim();
  const arrow = s.match(/<=>|⇌|⇄|<->|↔|-->|⟶|->|→|=>|⇒|←|<-/);
  if (!arrow) throw new Error(`No reaction arrow in "${equation}"`);
  const left = s.slice(0, arrow.index).trim();
  const right = s.slice(arrow.index + arrow[0].length).trim();
  const parseSide = (side, role) => splitSpecies(side).map(tok => {
    const m = tok.match(/^(\d+)\s*(.*)$/);
    const coef = m ? parseInt(m[1], 10) : 1;
    const formula = (m ? m[2] : tok).trim();
    const parsed = parseFormula(formula);
    const cleanFormula = formula.replace(/\((s|l|g|aq|cr|am)\)/g, '').trim();
    return { role, coef, formula: cleanFormula, elements: parsed.elements, charge: parsed.charge };
  });
  return {
    reactants: parseSide(left, 'reactant'),
    products: parseSide(right, 'product'),
    arrow: arrow[0],
  };
}

function formulaKey(formula) {
  const p = parseFormula(formula);
  return JSON.stringify([hillOrder(p.elements).map(e => [e, p.elements[e]]), p.charge]);
}

export function checkConservation(equation) {
  const eq = parseEquation(equation);
  const totals = {};
  let charge = 0;
  for (const sp of [...eq.reactants, ...eq.products]) {
    const sign = sp.role === 'reactant' ? -1 : 1;
    for (const [el, cnt] of Object.entries(sp.elements)) {
      totals[el] = (totals[el] || 0) + sign * sp.coef * cnt;
    }
    charge += sign * sp.coef * sp.charge;
  }
  return {
    balanced: Object.values(totals).every(v => v === 0) && charge === 0,
    atoms: totals,
    charge,
  };
}

export function stoichiometry({ equation, given }) {
  const eq = parseEquation(equation);
  const all = [...eq.reactants, ...eq.products];
  const givenItems = Object.entries(given || {});
  if (givenItems.length === 0) throw new Error('No given amounts supplied');
  const rows = givenItems.map(([formula, mass]) => {
    const key = formulaKey(formula);
    const sp = all.find(x => formulaKey(x.formula) === key);
    if (!sp) throw new Error(`Species "${formula}" is not in the equation`);
    if (sp.role !== 'reactant') throw new Error(`Given species "${formula}" is not a reactant`);
    const M = molarMass(sp.formula);
    const moles = mass / M;
    return { formula: sp.formula, coef: sp.coef, mass, molarMass: M, moles, extent: moles / sp.coef };
  });
  const limiting = rows.reduce((a, b) => (b.extent < a.extent ? b : a));
  const extent = limiting.extent;
  const products = eq.products.map(sp => {
    const M = molarMass(sp.formula);
    const moles = sp.coef * extent;
    return { formula: sp.formula, coef: sp.coef, moles, mass: moles * M, molarMass: M };
  });
  const reactants = eq.reactants.map(sp => {
    const M = molarMass(sp.formula);
    const molesUsed = sp.coef * extent;
    const supplied = rows.find(r => r.formula === sp.formula);
    const molesInitial = supplied ? supplied.moles : null;
    const molesRemaining = molesInitial == null ? null : molesInitial - molesUsed;
    return {
      formula: sp.formula, coef: sp.coef, molarMass: M,
      molesUsed, massUsed: molesUsed * M,
      molesInitial, massInitial: molesInitial == null ? null : molesInitial * M,
      molesRemaining, massRemaining: molesRemaining == null ? null : molesRemaining * M,
    };
  });
  const excess = reactants
    .filter(r => r.molesRemaining != null && r.formula !== limiting.formula)
    .map(r => ({ formula: r.formula, moles: r.molesRemaining, mass: r.massRemaining }));
  return { limiting: limiting.formula, extent, reactants, products, excess };
}

export function percentYield({ actual, theoretical }) {
  if (!(theoretical > 0)) throw new Error('Theoretical yield must be positive');
  return { percent: (actual / theoretical) * 100, actual, theoretical };
}

// ---------------------------------------------------------------------------
// Solutions
// ---------------------------------------------------------------------------

export function dilution({ C1 = null, V1 = null, C2 = null, V2 = null }) {
  const vars = { C1, V1, C2, V2 };
  const missing = Object.entries(vars).filter(([, v]) => v == null).map(([k]) => k);
  if (missing.length !== 1) throw new Error('Provide exactly three of C1, V1, C2, V2');
  const k = missing[0];
  if (k === 'C1') vars.C1 = (C2 * V2) / V1;
  if (k === 'V1') vars.V1 = (C2 * V2) / C1;
  if (k === 'C2') vars.C2 = (C1 * V1) / V2;
  if (k === 'V2') vars.V2 = (C1 * V1) / C2;
  return vars;
}

export function molarityFromMass({ mass, molarMass: mm, volumeL }) {
  return (mass / mm) / volumeL;
}

export function molalityFromMass({ massSolute, molarMass: mm, massSolventKg }) {
  return (massSolute / mm) / massSolventKg;
}

export function massPercent({ massSolute, massSolution }) {
  return (massSolute / massSolution) * 100;
}

export function moleFraction({ molesA, molesB }) {
  return molesA / (molesA + molesB);
}

export function ppm({ massSolute, massSolution }) {
  return (massSolute / massSolution) * 1e6;
}

export function molarityFromMassPercent({ massPercent: pct, density, molarMass: mm }) {
  // density in g/mL, pct in % w/w -> mol/L
  return (pct / 100) * density * 1000 / mm;
}

export function mixSolutions(solutions) {
  let moles = 0;
  let volume = 0;
  for (const { C, V } of solutions) {
    moles += C * V;
    volume += V;
  }
  if (!(volume > 0)) throw new Error('Total volume must be positive');
  return { C: moles / volume, totalVolume: volume, totalMoles: moles };
}

// ---------------------------------------------------------------------------
// Gas laws
// ---------------------------------------------------------------------------

export const PRESSURE_TO_ATM = Object.freeze({
  Pa: 1 / 101325, kPa: 1000 / 101325, MPa: 1e6 / 101325, bar: 1e5 / 101325,
  mbar: 100 / 101325, atm: 1, torr: 1 / 760, mmHg: 1 / 760, psi: 1 / 14.6959488,
});

export const VOLUME_TO_L = Object.freeze({
  L: 1, mL: 0.001, cm3: 0.001, m3: 1000, dm3: 1,
});

export function pressureToAtm(value, unit) {
  const f = PRESSURE_TO_ATM[unit];
  if (f == null) throw new Error(`Unknown pressure unit "${unit}"`);
  return value * f;
}

export function volumeToLitre(value, unit) {
  const f = VOLUME_TO_L[unit];
  if (f == null) throw new Error(`Unknown volume unit "${unit}"`);
  return value * f;
}

export function temperatureToKelvin(value, unit) {
  if (unit === 'K') return value;
  if (unit === 'C' || unit === '°C') return value + 273.15;
  if (unit === 'F' || unit === '°F') return (value - 32) * 5 / 9 + 273.15;
  throw new Error(`Unknown temperature unit "${unit}"`);
}

export function idealGas({ P = null, V = null, n = null, T = null }) {
  const vars = { P, V, n, T };
  const missing = Object.entries(vars).filter(([, v]) => v == null).map(([k]) => k);
  if (missing.length !== 1) throw new Error('Provide exactly three of P, V, n, T');
  const R = CONSTANTS.R_L_ATM;
  const k = missing[0];
  if (k === 'P') vars.P = (vars.n * R * vars.T) / vars.V;
  if (k === 'V') vars.V = (vars.n * R * vars.T) / vars.P;
  if (k === 'n') vars.n = (vars.P * vars.V) / (R * vars.T);
  if (k === 'T') vars.T = (vars.P * vars.V) / (R * vars.n);
  return vars;
}

export function molarVolume(T = 273.15, P = 1) {
  return (CONSTANTS.R_L_ATM * T) / P;
}

export function combinedGasLaw({ P1 = null, V1 = null, T1 = null, P2 = null, V2 = null, T2 = null }) {
  const vars = { P1, V1, T1, P2, V2, T2 };
  const missing = Object.entries(vars).filter(([, v]) => v == null).map(([k]) => k);
  if (missing.length !== 1) throw new Error('Provide exactly five of P1, V1, T1, P2, V2, T2');
  const k = missing[0];
  if (k === 'P1') vars.P1 = (P2 * V2 * T1) / (T2 * V1);
  if (k === 'V1') vars.V1 = (P2 * V2 * T1) / (T2 * P1);
  if (k === 'T1') vars.T1 = (P1 * V1 * T2) / (P2 * V2);
  if (k === 'P2') vars.P2 = (P1 * V1 * T2) / (T1 * V2);
  if (k === 'V2') vars.V2 = (P1 * V1 * T2) / (T1 * P2);
  if (k === 'T2') vars.T2 = (P2 * V2 * T1) / (P1 * V1);
  return vars;
}

export function dalton({ totalPressure, moleFractions }) {
  const sum = Object.values(moleFractions).reduce((a, b) => a + b, 0);
  if (Math.abs(sum - 1) > 1e-6) throw new Error('Mole fractions must sum to 1');
  const partial = {};
  for (const [gas, x] of Object.entries(moleFractions)) partial[gas] = x * totalPressure;
  return { totalPressure, partial };
}

export function gasDensity({ molarMass: mm, T, P }) {
  return (mm * P) / (CONSTANTS.R_L_ATM * T);
}

export function molarMassFromDensity({ density, T, P }) {
  return (density * CONSTANTS.R_L_ATM * T) / P;
}

export function graham({ M1, M2 }) {
  return Math.sqrt(M2 / M1);
}

export function vdwPressure({ n, V, T, a, b }) {
  return (n * CONSTANTS.R_L_ATM * T) / (V - n * b) - (a * n * n) / (V * V);
}

export function vdwVolume({ n, T, P, a, b }) {
  // Solve (P + a n^2/V^2)(V - n b) = n R T for V by Newton iteration.
  const R = CONSTANTS.R_L_ATM;
  let V = (n * R * T) / P + n * b;
  for (let iter = 0; iter < 100; iter++) {
    const f = (P + (a * n * n) / (V * V)) * (V - n * b) - n * R * T;
    const df = P + (a * n * n) / (V * V) - ((2 * a * n * n) / (V * V * V)) * (V - n * b);
    const step = f / df;
    V -= step;
    if (Math.abs(step) < 1e-13 * Math.max(1, V)) break;
  }
  return V;
}

// ---------------------------------------------------------------------------
// Acids and bases
// ---------------------------------------------------------------------------

export function strongAcidPH(C) {
  if (!(C > 0)) throw new Error('Concentration must be positive');
  const pH = -Math.log10(C);
  const H = C;
  const OH = CONSTANTS.KW / H;
  return { pH, pOH: 14 - pH, H, OH };
}

export function strongBasePH(C) {
  if (!(C > 0)) throw new Error('Concentration must be positive');
  const OH = C;
  const H = CONSTANTS.KW / OH;
  const pH = -Math.log10(H);
  return { pH, pOH: 14 - pH, H, OH };
}

export function weakAcidPH(C, Ka) {
  if (!(C > 0) || !(Ka > 0)) throw new Error('C and Ka must be positive');
  // Exact quadratic for HA <-> H+ + A- with [H+] = x:
  //   x^2 + Ka x - Ka C = 0  =>  x = (-Ka + sqrt(Ka^2 + 4 Ka C)) / 2
  const x = (-Ka + Math.sqrt(Ka * Ka + 4 * Ka * C)) / 2;
  const pH = -Math.log10(x);
  return { pH, pOH: 14 - pH, H: x, OH: CONSTANTS.KW / x, degree: x / C, approximatePH: -Math.log10(Math.sqrt(Ka * C)) };
}

export function weakBasePH(C, Kb) {
  if (!(C > 0) || !(Kb > 0)) throw new Error('C and Kb must be positive');
  const x = (-Kb + Math.sqrt(Kb * Kb + 4 * Kb * C)) / 2;
  const pOH = -Math.log10(x);
  return { pH: 14 - pOH, pOH, OH: x, H: CONSTANTS.KW / x, degree: x / C, approximatePOH: -Math.log10(Math.sqrt(Kb * C)) };
}

export function bufferPH({ acid, base, pKa }) {
  if (!(acid > 0) || !(base > 0)) throw new Error('Acid and base concentrations must be positive');
  const pH = pKa + Math.log10(base / acid);
  return { pH, pOH: 14 - pH, ratio: base / acid };
}

export function pKaFromKa(Ka) {
  if (!(Ka > 0)) throw new Error('Ka must be positive');
  return -Math.log10(Ka);
}

export function titrationStrong({ Ca, Va, Cb, Vb }) {
  // Strong acid (Ca, Va mL) titrated with strong base (Cb, Vb mL).
  const acid = (Ca * Va) / 1000;
  const base = (Cb * Vb) / 1000;
  const totalL = (Va + Vb) / 1000;
  if (Math.abs(acid - base) < 1e-12) return { pH: 7, pOH: 7, H: 1e-7, OH: 1e-7, equivalence: true };
  if (acid > base) {
    const H = (acid - base) / totalL;
    const pH = -Math.log10(H);
    return { pH, pOH: 14 - pH, H, OH: CONSTANTS.KW / H, equivalence: false };
  }
  const OH = (base - acid) / totalL;
  const pOH = -Math.log10(OH);
  const pH = 14 - pOH;
  return { pH, pOH, H: CONSTANTS.KW / OH, OH, equivalence: false };
}

// ---------------------------------------------------------------------------
// Thermochemistry and electrochemistry
// ---------------------------------------------------------------------------

export function hess({ products, reactants }) {
  const sum = list => list.reduce((acc, [coef, dH]) => acc + coef * dH, 0);
  return sum(products) - sum(reactants);
}

const STATE_RE = /\((?:s|l|g|aq|cr|am)\)/g;

/** Standard reaction enthalpy from a balanced equation and formation values keyed by formula. */
export function reactionEnthalpyFromFormation(equation, formation) {
  const eq = parseEquation(equation);
  const lookup = formula => {
    if (Object.prototype.hasOwnProperty.call(formation, formula)) return formation[formula];
    const stripped = formula.replace(STATE_RE, '').trim();
    if (Object.prototype.hasOwnProperty.call(formation, stripped)) return formation[stripped];
    for (const [key, value] of Object.entries(formation)) {
      if (key.replace(STATE_RE, '').trim() === stripped) return value;
    }
    throw new Error(`No formation enthalpy for ${formula}`);
  };
  let total = 0;
  for (const sp of eq.products) total += sp.coef * lookup(sp.formula);
  for (const sp of eq.reactants) total -= sp.coef * lookup(sp.formula);
  return total;
}

export function qCalorimetry({ mass, c, deltaT }) {
  return mass * c * deltaT;
}

export function gibbs({ dH, dS, T }) {
  // dH in kJ/mol, dS in J/(mol*K)
  return dH - (T * dS) / 1000;
}

export function equilibriumFromGibbs({ dG, T }) {
  // dG in kJ/mol
  return Math.exp((-dG * 1000) / (CONSTANTS.R_SI * T));
}

export function gibbsFromK({ K, T }) {
  return (-CONSTANTS.R_SI * T * Math.log(K)) / 1000;
}

export function eCell({ cathode, anode }) {
  const ec = STANDARD_POTENTIALS[cathode];
  const ea = STANDARD_POTENTIALS[anode];
  if (ec == null) throw new Error(`Unknown half-cell "${cathode}"`);
  if (ea == null) throw new Error(`Unknown half-cell "${anode}"`);
  return ec - ea;
}

export function nernst({ E0, n, Q, T = 298.15 }) {
  if (!(n > 0) || !(Q > 0)) throw new Error('n and Q must be positive');
  return E0 - ((CONSTANTS.R_SI * T) / (n * CONSTANTS.F)) * Math.log(Q);
}

export function faraday({ current, time, electrons, molarMass: mm = null }) {
  if (!(electrons > 0)) throw new Error('electrons must be positive');
  const charge = current * time;
  const molesElectrons = charge / CONSTANTS.F;
  const moles = molesElectrons / electrons;
  return { charge, molesElectrons, moles, mass: mm == null ? null : moles * mm };
}

export function cellPotentialFromGibbs({ dG, n }) {
  return (-dG * 1000) / (n * CONSTANTS.F);
}

// ---------------------------------------------------------------------------
// Batch CLI (used by the parity tests and the report script)
// ---------------------------------------------------------------------------

const OPS = {
  parseFormula: a => parseFormula(a.formula),
  molarMass: a => molarMass(a.formula),
  percentComposition: a => percentComposition(a.formula),
  formatSig: a => formatSig(a.value, a.digits ?? 5),
  formatFixed: a => formatFixed(a.value, a.decimals ?? 2),
  empirical: a => empiricalFormula(a.input),
  molecular: a => molecularFormula(a),
  hydrate: a => hydrateFromMassLoss(a),
  stoichiometry: a => stoichiometry(a),
  percentYield: a => percentYield(a),
  dilution: a => dilution(a),
  molarityFromMass: a => molarityFromMass(a),
  molarityFromMassPercent: a => molarityFromMassPercent(a),
  mixSolutions: a => mixSolutions(a.solutions),
  idealGas: a => idealGas(a),
  molarVolume: a => molarVolume(a.T ?? 273.15, a.P ?? 1),
  combinedGasLaw: a => combinedGasLaw(a),
  dalton: a => dalton(a),
  gasDensity: a => gasDensity(a),
  molarMassFromDensity: a => molarMassFromDensity(a),
  graham: a => graham(a),
  vdwPressure: a => vdwPressure(a),
  vdwVolume: a => vdwVolume(a),
  convertPressure: a => pressureToAtm(a.value, a.unit),
  convertVolume: a => volumeToLitre(a.value, a.unit),
  convertTemperature: a => temperatureToKelvin(a.value, a.unit),
  strongAcidPH: a => strongAcidPH(a.C),
  strongBasePH: a => strongBasePH(a.C),
  weakAcidPH: a => weakAcidPH(a.C, a.Ka),
  weakBasePH: a => weakBasePH(a.C, a.Kb),
  bufferPH: a => bufferPH(a),
  pKaFromKa: a => pKaFromKa(a.Ka),
  titrationStrong: a => titrationStrong(a),
  hess: a => hess(a),
  hessFormation: a => reactionEnthalpyFromFormation(a.equation, a.formation),
  qCalorimetry: a => qCalorimetry(a),
  gibbs: a => gibbs(a),
  equilibriumFromGibbs: a => equilibriumFromGibbs(a),
  gibbsFromK: a => gibbsFromK(a),
  eCell: a => eCell(a),
  nernst: a => nernst(a),
  faraday: a => faraday(a),
  cellPotentialFromGibbs: a => cellPotentialFromGibbs(a),
};

export function runOp(request) {
  const fn = OPS[request.op];
  if (!fn) throw new Error(`Unknown op "${request.op}"`);
  const { op, ...args } = request;
  return fn(args);
}

export async function runBatch(input) {
  const requests = JSON.parse(input);
  if (!Array.isArray(requests)) throw new Error('Batch input must be a JSON array');
  return requests.map(req => {
    try {
      return { ok: true, value: runOp(req) };
    } catch (err) {
      return { ok: false, error: err && err.message ? err.message : String(err) };
    }
  });
}

const isMain = (() => {
  try {
    return Boolean(process.argv[1]) && import.meta.url === new URL(`file://${process.argv[1].replace(/\\/g, '/')}`).href;
  } catch {
    return false;
  }
})();

if (isMain) {
  let buf = '';
  for await (const chunk of process.stdin) buf += chunk;
  const out = await runBatch(buf);
  process.stdout.write(JSON.stringify(out));
}

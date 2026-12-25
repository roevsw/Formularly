/**
 * Reaction product prediction.
 *
 * Given a reactant list (e.g. "CH4 + O2", "CaCO3", "Zn + CuSO4") the engine
 * classifies the reactants, applies the most specific reaction rule, balances
 * the resulting equation exactly and returns a structured, formatted answer.
 * When no rule applies it returns outcome "cannot_predict" with a reason
 * instead of inventing products; "no_reaction" is returned when a rule proves
 * that no reaction occurs (e.g. copper with hydrochloric acid).
 */
import { REACTION_DATA } from './reaction-data.js';
import {
  ChemError, parseFormula, parseEquation, parseConditions, describeConditions,
  hillKey, formulaKey, isElementSymbol, elementName, toUnicodeFormula, toMhchemFormula,
  withState, chargeSuffix,
} from './reaction-formula.js';
import {
  decomposeIonic, formatIonic, ionicCounts, findAcid, findBase, isStrongAcid,
  isStrongBase, metalOxideInfo, nonmetalOxideInfo, decomposeUnstable, solubility,
  activityRank, isMetalAbove, halogenRank, isHalogenAbove, halogenSymbol,
  stateFor, cationFromElement, anionFromElement, preferredCharge,
} from './reaction-ions.js';
import { balanceReaction, Fraction } from './reaction-balance.js';
import { netIonicEquation } from './reaction-netionic.js';
import { formatReaction } from './reaction-format.js';
import { annotateReactionNames, namesFor } from './reaction-names.js';

export const VERSION = '0.4.1.0';

const NONMETALS = new Set(['H', 'He', 'C', 'N', 'O', 'F', 'Ne', 'P', 'S', 'Cl', 'Ar', 'Se', 'Br', 'Kr', 'I', 'Xe', 'Si', 'B', 'As', 'Te', 'At', 'Rn']);
const METAL_SET = new Set(Object.keys(REACTION_DATA.monatomic_cations).filter(s => !NONMETALS.has(s)));

function keyOf(formula) {
  return formulaKey(formula);
}
const K = {};
for (const f of ['H2O', 'H2O2', 'O2', 'O3', 'H2', 'N2', 'F2', 'Cl2', 'Br2', 'I2', 'CO2', 'CO', 'SO2', 'SO3',
  'NO', 'NO2', 'N2O', 'N2O5', 'NH3', 'CH4', 'HCl', 'H2SO4', 'HNO3', 'H2SO3', 'H2CO3', 'NaOH', 'KOH',
  'Ca(OH)2', 'CaCO3', 'CaO', 'Na2O', 'Na2O2', 'K2O2', 'CaO2', 'BaO2', 'H2S', 'SiO2', 'C2H2', 'CH3OH',
  'C2H5OH', 'C6H12O6', 'P4', 'P2O5', 'P4O10', 'S', 'C', 'CaC2', 'Al4C3', 'Mg3N2', 'AlN', 'Li3N',
  'NaH', 'CaH2', 'LiH', 'NaCl', 'KCl', 'Na2SO4', 'K2SO4', 'Fe2O3', 'Fe3O4', 'FeO', 'CuO', 'ZnO',
  'PbO', 'Ag2O', 'HgO', 'MnO2', 'KMnO4', 'K2Cr2O7', 'Na2Cr2O7', 'Na2C2O4', 'H2C2O4', 'FeSO4',
  'FeCl2', 'FeCl3', 'KI', 'NaBr', 'NaI', 'H2SO4', 'NaHSO4', 'NaHCO3', 'Na2CO3']) {
  K[f] = keyOf(f);
}

function gcdInt(a, b) {
  a = Math.abs(a); b = Math.abs(b);
  while (b) { const t = a % b; a = b; b = t; }
  return a || 1;
}

// ---------------------------------------------------------------------------
// Species information
// ---------------------------------------------------------------------------
function makeInfo(parsed) {
  const els = parsed.elements || {};
  const syms = Object.keys(els);
  const totalAtoms = syms.reduce((a, s) => a + els[s], 0);
  const key = hillKey(els, parsed.charge);
  const singleElement = parsed.charge === 0 && syms.length === 1;
  const elementSymbol = singleElement ? syms[0] : null;
  const acid = findAcid(parsed);
  const base = findBase(parsed);
  const ionic = decomposeIonic(parsed);
  const metalOxide = metalOxideInfo(parsed);
  const nonmetalOxide = nonmetalOxideInfo(parsed);
  const sol = solubility(parsed);
  const isPermanganate = parsed.charge === -1 && syms.length === 2 && els.Mn === 1 && els.O === 4;
  const isDichromate = parsed.charge === -2 && syms.length === 2 && els.Cr === 2 && els.O === 7;
  const isOxalate = parsed.charge === -2 && syms.length === 2 && els.C === 2 && els.O === 4;
  const isSulfite = parsed.charge === -2 && syms.length === 2 && els.S === 1 && els.O === 3;
  const isHydrogenSulfite = parsed.charge === -1 && els.H === 1 && els.S === 1 && els.O === 3;
  const isSulfide = (parsed.charge === -2 && syms.length === 1 && els.S === 1) || (parsed.charge === -1 && els.H === 1 && els.S === 1);
  return {
    parsed, formula: parsed.formula, skeleton: parsed.skeleton, key, elements: els, syms,
    charge: parsed.charge, totalAtoms, phases: parsed.phases || [],
    singleElement, elementSymbol, atom: singleElement && totalAtoms === 1,
    isMetalAtom: singleElement && totalAtoms === 1 && METAL_SET.has(elementSymbol),
    isMetalElement: singleElement && METAL_SET.has(elementSymbol),
    isNonmetalAtom: singleElement && totalAtoms === 1 && NONMETALS.has(elementSymbol),
    acid, base, ionic, metalOxide, nonmetalOxide, sol,
    isWater: key === K.H2O, isO2: key === K.O2, isH2: key === K.H2, isO3: key === K.O3,
    isN2: key === K.N2, isCO2: key === K.CO2, isCO: key === K.CO, isSO2: key === K.SO2,
    isSO3: key === K.SO3, isNO2: key === K.NO2, isNO: key === K.NO, isNH3: key === K.NH3,
    isH2O2: key === K.H2O2, isHalogen2: ['F2', 'Cl2', 'Br2', 'I2'].includes(parsed.charge === 0 ? formulaFromElements(els) : ''),
    isHydrocarbon: parsed.charge === 0 && syms.includes('C') && syms.includes('H') && syms.every(s => s === 'C' || s === 'H'),
    isCHO: parsed.charge === 0 && syms.includes('C') && syms.includes('H') && syms.every(s => ['C', 'H', 'O'].includes(s)) && key !== K.H2CO3 && key !== K.H2O2,
    isCarbonate: parsed.charge === -2 && syms.length === 2 && els.C === 1 && els.O === 3,
    isBicarbonate: parsed.charge === -1 && els.H === 1 && els.C === 1 && els.O === 3,
    isSulfite, isHydrogenSulfite, isSulfide,
    isSulfate: parsed.charge === -2 && syms.length === 2 && els.S === 1 && els.O === 4,
    isNitrate: parsed.charge === -1 && syms.length === 2 && els.N === 1 && els.O === 3,
    isChlorate: parsed.charge === -1 && syms.length === 2 && els.Cl === 1 && els.O === 3,
    isPerchlorate: parsed.charge === -1 && syms.length === 2 && els.Cl === 1 && els.O === 4,
    isPermanganate, isDichromate, isOxalate,
    isNitrite: parsed.charge === -1 && syms.length === 2 && els.N === 1 && els.O === 2,
    isBromate: parsed.charge === -1 && syms.length === 2 && els.Br === 1 && els.O === 3,
    isIodate: parsed.charge === -1 && syms.length === 2 && els.I === 1 && els.O === 3,
    isHypochlorite: parsed.charge === -1 && syms.length === 2 && els.Cl === 1 && els.O === 1,
    isThiosulfate: parsed.charge === -2 && syms.length === 2 && els.S === 2 && els.O === 3,
    isCyanide: parsed.charge === -1 && els.C === 1 && els.N === 1,
    isThiocyanate: parsed.charge === -1 && els.S === 1 && els.C === 1 && els.N === 1,
    isPeroxide: parsed.charge === -2 && syms.length === 1 && els.O === 2,
    isAmmonium: parsed.charge === 1 && els.N === 1 && els.H === 4,
    isIron2: parsed.charge === 2 && syms.length === 1 && els.Fe === 1,
    isIron3: parsed.charge === 3 && syms.length === 1 && els.Fe === 1,
    isIodide: parsed.charge === -1 && syms.length === 1 && els.I === 1,
    isBromide: parsed.charge === -1 && syms.length === 1 && els.Br === 1,
    isChloride: parsed.charge === -1 && syms.length === 1 && els.Cl === 1,
    isTin2: parsed.charge === 2 && syms.length === 1 && els.Sn === 1,
    isHydrogenIon: parsed.charge === 1 && syms.length === 1 && els.H === 1,
    isHydroxideIon: parsed.charge === -1 && els.O === 1 && els.H === 1,
  };
}

function formulaFromElements(els) {
  const syms = Object.keys(els);
  if (syms.length !== 1) return '';
  return syms[0] + (els[syms[0]] === 1 ? '' : String(els[syms[0]]));
}

function isMetalFormula(info) {
  return info && info.singleElement && METAL_SET.has(info.elementSymbol);
}

function ionObj(formula, charge, polyatomic = null) {
  return { formula, charge, polyatomic: polyatomic != null ? polyatomic : !isElementSymbol(formula) };
}

const H_ION = { formula: 'H', charge: 1, polyatomic: false, element: 'H', name: 'Hydrogen' };
const OH_ION = { formula: 'OH', charge: -1, polyatomic: true, name: 'hydroxide' };
const O_ION = { formula: 'O', charge: -2, polyatomic: false, element: 'O', name: 'Oxygen' };

function saltFormula(cation, anionFormula, anionCharge) {
  return formatIonic(cation, { formula: anionFormula, charge: anionCharge, polyatomic: !isElementSymbol(anionFormula) });
}

function oxideOf(cationElement, charge = null) {
  const q = charge != null ? charge : preferredCharge(cationElement);
  const cat = cationFromElement(cationElement, q);
  if (!cat) return null;
  return formatIonic(cat, O_ION);
}

function hydroxideOf(cationElement, charge = null) {
  const q = charge != null ? charge : preferredCharge(cationElement);
  const cat = cationFromElement(cationElement, q);
  if (!cat) return null;
  return formatIonic(cat, OH_ION);
}

function cationOfInfo(info) {
  if (!info.ionic) return null;
  return info.ionic.cation;
}

function participantOf(info) {
  if (info.acid) {
    return {
      kind: 'acid', info,
      cation: H_ION,
      anion: ionObj(info.acid.anion, info.acid.anion_charge),
    };
  }
  if (info.base && !info.base.molecular) {
    return {
      kind: 'base', info,
      cation: info.base.cation,
      anion: OH_ION,
    };
  }
  if (info.metalOxide) {
    return { kind: 'metal_oxide', info, cation: info.metalOxide.cation, anion: O_ION };
  }
  if (info.ionic && !info.acid && !info.base && !info.metalOxide) {
    return { kind: 'salt', info, cation: info.ionic.cation, anion: info.ionic.anion };
  }
  return null;
}

const H_WITH_ANION = {
  OH: { formula: 'H2O', kind: 'water' },
  CO3: { formula: 'H2CO3', kind: 'unstable' },
  HCO3: { formula: 'H2CO3', kind: 'unstable' },
  SO3: { formula: 'H2SO3', kind: 'unstable' },
  HSO3: { formula: 'H2SO3', kind: 'unstable' },
  S: { formula: 'H2S', kind: 'gas' },
  HS: { formula: 'H2S', kind: 'gas' },
  HSO4: { formula: 'H2SO4', kind: 'strong_acid' },
  HPO4: { formula: 'H3PO4', kind: 'weak_acid' },
  H2PO4: { formula: 'H3PO4', kind: 'weak_acid' },
  SiO3: { formula: 'H2SiO3', kind: 'weak_acid' },
};

/** Combine a cation and anion into product formulas, resolving unstable acids. */
function combineIons(cation, anion) {
  const catF = cation.formula;
  const anF = anion.formula;
  if (catF === 'H') {
    const special = H_WITH_ANION[anF];
    if (special) {
      if (special.kind === 'water') return { products: ['H2O'], drivers: ['water'], state: 'l' };
      if (special.kind === 'unstable') {
        const dec = decomposeUnstable(special.formula) || [special.formula];
        return { products: dec, drivers: ['gas'], gas: special.formula === 'H2CO3' ? 'CO2' : 'SO2' };
      }
      if (special.kind === 'gas') return { products: ['H2S'], drivers: ['gas'], gas: 'H2S' };
      if (special.kind === 'strong_acid') return { products: ['H2SO4'], drivers: [] };
      return { products: [special.formula], drivers: ['weak_acid'] };
    }
    const formula = formatIonic(cation, anion);
    const acid = findAcid(formula);
    if (acid) {
      if (acid.unstable) {
        const dec = decomposeUnstable(formula) || [formula];
        return { products: dec, drivers: ['gas'], gas: acid.unstable };
      }
      return { products: [formula], drivers: acid.strong ? [] : ['weak_acid'] };
    }
    return { products: [formula], drivers: ['weak_acid'] };
  }
  if (catF === 'NH4' && anF === 'OH') {
    return { products: ['H2O', 'NH3'], drivers: ['gas', 'water'], gas: 'NH3' };
  }
  const formula = formatIonic(cation, anion);
  const unstable = decomposeUnstable(formula);
  if (unstable) {
    return { products: unstable, drivers: unstable.includes('H2O') ? ['water'] : [], decomposed_from: formula };
  }
  return { products: [formula], drivers: [] };
}

// ---------------------------------------------------------------------------
// Rule registry
// ---------------------------------------------------------------------------
const RULES = [];
function rule(id, fn) {
  RULES.push({ id, fn });
}

function pred(spec) {
  return { __prediction: true, ...spec };
}
function noReaction(spec) {
  return { __no_reaction: true, ...spec };
}
function cannot(spec) {
  return { __cannot: true, ...spec };
}

// ===========================================================================
// Single-reactant decomposition rules
// ===========================================================================
rule('decomposition_hydrate', ({ reactants, conditions }) => {
  if (reactants.length !== 1) return null;
  const r = reactants[0];
  if (!r.skeleton.includes('·')) return null;
  const anhydrous = r.skeleton.split('·')[0];
  let p;
  try { p = parseFormula(anhydrous); } catch { return null; }
  if (!p.elements || !Object.keys(p.elements).length) return null;
  return pred({
    products: [anhydrous, 'H2O'],
    reaction_type: 'decomposition',
    reaction_types: ['decomposition'],
    confidence: 'high',
    explanation: 'Heating a hydrate drives off the water of crystallisation, leaving the anhydrous salt.',
    rules: ['decomposition_hydrate'],
    conditions_text: conditions.text || 'heat',
    aqueous: false,
    product_states: { H2O: 'g' },
  });
});

rule('decomposition_unstable_acid', ({ reactants }) => {
  if (reactants.length !== 1) return null;
  const r = reactants[0];
  if (!r.acid || !r.acid.unstable) return null;
  const gas = r.acid.unstable;
  return pred({
    products: [gas, 'H2O'],
    reaction_type: 'decomposition',
    reaction_types: ['decomposition'],
    confidence: 'high',
    explanation: `${r.acid.name} is unstable and decomposes into ${gas === 'CO2' ? 'carbon dioxide' : 'sulfur dioxide'} and water.`,
    rules: ['decomposition_unstable_acid'],
  });
});

rule('decomposition_carbonate', ({ reactants }) => {
  if (reactants.length !== 1) return null;
  const r = reactants[0];
  if (!r.ionic || !r.ionic.anion || r.ionic.anion.formula !== 'CO3') return null;
  const cat = r.ionic.cation;
  if (cat.formula === 'NH4') return null;
  if (['Na', 'K', 'Rb', 'Cs'].includes(cat.formula)) {
    return cannot({
      reason_code: 'stable_alkali_carbonate',
      reason: `${cat.name} carbonate is stable to heat and does not decompose to the oxide on ordinary heating.`,
      reaction_type: 'decomposition',
      rules: ['decomposition_carbonate'],
    });
  }
  const oxide = oxideOf(cat.formula, cat.charge);
  if (!oxide) return null;
  const highConf = ['Ca', 'Mg', 'Ba', 'Sr', 'Li', 'Cu', 'Zn', 'Fe', 'Pb', 'Mn', 'Co', 'Ni'].includes(cat.formula);
  return pred({
    products: [oxide, 'CO2'],
    reaction_type: 'decomposition',
    reaction_types: ['decomposition'],
    confidence: highConf ? 'high' : 'medium',
    explanation: `Metal carbonates decompose on heating to the metal oxide and carbon dioxide (${cat.name} carbonate → ${cat.name.toLowerCase()} oxide + CO2).`,
    rules: ['decomposition_carbonate'],
    conditions_text: 'heat',
    aqueous: false,
  });
});

rule('decomposition_bicarbonate', ({ reactants }) => {
  if (reactants.length !== 1) return null;
  const r = reactants[0];
  if (!r.ionic || !r.ionic.anion || r.ionic.anion.formula !== 'HCO3') return null;
  const cat = r.ionic.cation;
  if (cat.formula === 'NH4') {
    return pred({
      products: ['NH3', 'CO2', 'H2O'],
      reaction_type: 'decomposition',
      reaction_types: ['decomposition'],
      confidence: 'high',
      explanation: 'Ammonium hydrogen carbonate decomposes on warming to ammonia, carbon dioxide and water.',
      rules: ['decomposition_bicarbonate'],
      conditions_text: 'heat',
    });
  }
  if (cat.formula === 'Na' || cat.formula === 'K') {
    const carbon = saltFormula(cat, 'CO3', -2);
    return pred({
      products: [carbon, 'CO2', 'H2O'],
      reaction_type: 'decomposition',
      reaction_types: ['decomposition'],
      confidence: 'high',
      explanation: 'Bicarbonates decompose on heating to the carbonate, carbon dioxide and water.',
      rules: ['decomposition_bicarbonate'],
      conditions_text: 'heat',
    });
  }
  if (cat.charge === 2) {
    return pred({
      products: [r.ionic.cation.formula + 'CO3', 'CO2', 'H2O'],
      reaction_type: 'decomposition',
      reaction_types: ['decomposition'],
      confidence: 'high',
      explanation: 'Metal hydrogen carbonates decompose on heating to the metal carbonate, carbon dioxide and water.',
      rules: ['decomposition_bicarbonate'],
      conditions_text: 'heat',
    });
  }
  return null;
});

rule('decomposition_hydroxide', ({ reactants }) => {
  if (reactants.length !== 1) return null;
  const r = reactants[0];
  if (!r.base || r.base.molecular) return null;
  const cat = r.base.cation;
  if (['Na', 'K', 'Rb', 'Cs'].includes(cat.formula)) {
    return cannot({
      reason_code: 'stable_alkali_hydroxide',
      reason: `${cat.name} hydroxide is thermally stable and does not decompose to the oxide on heating.`,
      reaction_type: 'decomposition',
      rules: ['decomposition_hydroxide'],
    });
  }
  const oxide = oxideOf(cat.formula, cat.charge);
  if (!oxide) return null;
  return pred({
    products: [oxide, 'H2O'],
    reaction_type: 'decomposition',
    reaction_types: ['decomposition'],
    confidence: 'high',
    explanation: 'Most metal hydroxides decompose on heating to the metal oxide and water (except alkali metal hydroxides).',
    rules: ['decomposition_hydroxide'],
    conditions_text: 'heat',
  });
});

rule('decomposition_chlorate', ({ reactants, conditions }) => {
  if (reactants.length !== 1) return null;
  const r = reactants[0];
  if (!r.ionic || !r.ionic.anion) return null;
  const an = r.ionic.anion;
  if (!(an.formula === 'ClO3' || an.formula === 'ClO4')) return null;
  const cat = r.ionic.cation;
  const chloride = formatIonic(cat, { formula: 'Cl', charge: -1, polyatomic: false });
  return pred({
    products: [chloride, 'O2'],
    reaction_type: 'decomposition',
    reaction_types: ['decomposition', 'redox'],
    confidence: 'high',
    explanation: `${an.name} salts decompose on heating to the chloride and oxygen${an.formula === 'ClO3' ? ' (MnO2 is commonly used as a catalyst)' : ''}.`,
    rules: ['decomposition_chlorate'],
    conditions_text: conditions.catalyst ? `heat, catalyst ${conditions.catalyst}` : 'heat',
  });
});

rule('decomposition_peroxide', ({ reactants, conditions }) => {
  if (reactants.length !== 1) return null;
  const r = reactants[0];
  if (r.key === K.H2O2) {
    return pred({
      products: ['H2O', 'O2'],
      reaction_type: 'decomposition',
      reaction_types: ['decomposition', 'redox'],
      confidence: 'high',
      explanation: 'Hydrogen peroxide decomposes slowly at room temperature and rapidly with a catalyst (MnO2, catalase or light) into water and oxygen.',
      rules: ['decomposition_peroxide'],
      conditions_text: conditions.catalyst ? `catalyst ${conditions.catalyst}` : (conditions.text || ''),
      product_states: { H2O: 'l', O2: 'g' },
    });
  }
  if (r.ionic && r.ionic.anion && r.ionic.anion.formula === 'O2' && r.ionic.anion.charge === -2) {
    const cat = r.ionic.cation;
    if (['Na', 'K', 'Li', 'Ca', 'Ba', 'Sr', 'Mg'].includes(cat.formula)) {
      const oxide = oxideOf(cat.formula, cat.charge);
      return pred({
        products: [oxide, 'O2'],
        reaction_type: 'decomposition',
        reaction_types: ['decomposition', 'redox'],
        confidence: 'high',
        explanation: 'Peroxides decompose on heating to the metal oxide and oxygen.',
        rules: ['decomposition_peroxide'],
        conditions_text: 'heat',
      });
    }
  }
  return null;
});

rule('decomposition_oxide', ({ reactants, conditions }) => {
  if (reactants.length !== 1) return null;
  const r = reactants[0];
  const map = {
    [keyOf('HgO')]: 'Hg',
    [keyOf('Ag2O')]: 'Ag',
    [keyOf('PtO2')]: 'Pt',
    [keyOf('Au2O3')]: 'Au',
  };
  if (r.key in map) {
    const metal = map[r.key];
    return pred({
      products: [metal, 'O2'],
      reaction_type: 'decomposition',
      reaction_types: ['decomposition', 'redox'],
      confidence: 'high',
      explanation: 'Some heavy-metal oxides (HgO, Ag2O) decompose on heating to the metal and oxygen.',
      rules: ['decomposition_oxide'],
      conditions_text: conditions.text || 'heat',
    });
  }
  return null;
});

rule('decomposition_electrolysis', ({ reactants, conditions }) => {
  if (reactants.length !== 1) return null;
  const r = reactants[0];
  if (!conditions.electrolysis) {
    if (r.isWater) {
      return cannot({
        reason_code: 'needs_electrolysis',
        reason: 'Water does not decompose on heating; electrolysis is needed to split it into hydrogen and oxygen.',
        reaction_type: 'decomposition',
        rules: ['decomposition_electrolysis'],
      });
    }
    if (r.ionic && r.ionic.cation && !r.ionic.cation.polyatomic && r.ionic.anion && (r.ionic.anion.formula === 'Cl' || r.ionic.anion.formula === 'O')) {
      if (['Na', 'K', 'Li', 'Mg', 'Ca', 'Al'].includes(r.ionic.cation.formula)) {
        return cannot({
          reason_code: 'needs_molten_electrolysis',
          reason: `${r.formula} is stable to heat; it decomposes only by electrolysis of the molten salt (or, for Al2O3, in molten cryolite).`,
          reaction_type: 'decomposition',
          rules: ['decomposition_electrolysis'],
        });
      }
    }
    return null;
  }
  if (r.isWater) {
    return pred({
      products: ['H2', 'O2'],
      reaction_type: 'decomposition',
      reaction_types: ['decomposition', 'redox'],
      confidence: 'high',
      explanation: 'Electrolysis of water produces hydrogen at the cathode and oxygen at the anode.',
      rules: ['decomposition_electrolysis'],
      conditions_text: conditions.text || 'electrolysis',
      product_states: { H2: 'g', O2: 'g' },
    });
  }
  if (r.ionic && r.ionic.anion && r.ionic.cation && !r.ionic.cation.polyatomic) {
    const cat = r.ionic.cation;
    const an = r.ionic.anion;
    if (an.formula === 'Cl' && an.charge === -1) {
      return pred({
        products: [cat.formula, 'Cl2'],
        reaction_type: 'decomposition',
        reaction_types: ['decomposition', 'redox'],
        confidence: 'high',
        explanation: 'Electrolysis of the molten chloride gives the metal and chlorine gas.',
        rules: ['decomposition_electrolysis'],
        conditions_text: conditions.text || 'electrolysis (molten)',
      });
    }
    if (cat.formula === 'Al' && an.formula === 'O') {
      return pred({
        products: ['Al', 'O2'],
        reaction_type: 'decomposition',
        reaction_types: ['decomposition', 'redox'],
        confidence: 'high',
        explanation: 'Electrolysis of alumina dissolved in molten cryolite gives aluminium and oxygen.',
        rules: ['decomposition_electrolysis'],
        conditions_text: conditions.text || 'electrolysis (molten, cryolite)',
      });
    }
    if (cat.formula === 'Mg' && an.formula === 'Cl') {
      return pred({
        products: ['Mg', 'Cl2'],
        reaction_type: 'decomposition',
        reaction_types: ['decomposition', 'redox'],
        confidence: 'high',
        explanation: 'Electrolysis of molten magnesium chloride gives magnesium and chlorine.',
        rules: ['decomposition_electrolysis'],
        conditions_text: conditions.text || 'electrolysis (molten)',
      });
    }
  }
  return null;
});

rule('decomposition_permanganate', ({ reactants, conditions }) => {
  if (reactants.length !== 1) return null;
  const r = reactants[0];
  if (!r.ionic || !r.ionic.anion || r.ionic.anion.formula !== 'MnO4' || r.ionic.anion.charge !== -1) return null;
  const cat = r.ionic.cation;
  if (!['K', 'Na'].includes(cat.formula)) return null;
  const manganate = formatIonic(cat, { formula: 'MnO4', charge: -2, polyatomic: true });
  return pred({
    products: [manganate, 'MnO2', 'O2'],
    reaction_type: 'decomposition',
    reaction_types: ['decomposition', 'redox'],
    confidence: 'high',
    explanation: 'Heating a permanganate gives the manganate, manganese(IV) oxide and oxygen.',
    rules: ['decomposition_permanganate'],
    conditions_text: conditions.text || 'heat',
    product_states: { MnO2: 's', O2: 'g' },
  });
});

rule('decomposition_nitrate', ({ reactants, conditions }) => {
  if (reactants.length !== 1) return null;
  const r = reactants[0];
  if (!r.ionic || !r.ionic.anion || r.ionic.anion.formula !== 'NO3' || r.ionic.anion.charge !== -1) return null;
  const cat = r.ionic.cation;
  if (['Li', 'Na', 'K', 'Rb', 'Cs'].includes(cat.formula)) {
    const nitrite = formatIonic(cat, { formula: 'NO2', charge: -1, polyatomic: true });
    return pred({
      products: [nitrite, 'O2'],
      reaction_type: 'decomposition',
      reaction_types: ['decomposition', 'redox'],
      confidence: 'high',
      explanation: 'Alkali metal nitrates decompose on heating to the nitrite and oxygen.',
      rules: ['decomposition_nitrate'],
      conditions_text: conditions.text || 'heat',
    });
  }
  if (cat.formula === 'Ag') {
    return pred({
      products: ['Ag', 'NO2', 'O2'],
      reaction_type: 'decomposition',
      reaction_types: ['decomposition', 'redox'],
      confidence: 'high',
      explanation: 'Silver nitrate decomposes on heating to silver, nitrogen dioxide and oxygen.',
      rules: ['decomposition_nitrate'],
      conditions_text: conditions.text || 'heat',
    });
  }
  if (!cat.polyatomic) {
    const oxide = oxideOf(cat.formula, cat.charge);
    if (!oxide) return null;
    return pred({
      products: [oxide, 'NO2', 'O2'],
      reaction_type: 'decomposition',
      reaction_types: ['decomposition', 'redox'],
      confidence: 'high',
      explanation: 'Most metal nitrates decompose on heating to the metal oxide, nitrogen dioxide and oxygen.',
      rules: ['decomposition_nitrate'],
      conditions_text: conditions.text || 'heat',
    });
  }
  return null;
});

rule('decomposition_ammonium', ({ reactants, conditions }) => {
  if (reactants.length !== 1) return null;
  const r = reactants[0];
  if (r.key === keyOf('NH4HCO3')) {
    return pred({ products: ['NH3', 'CO2', 'H2O'], reaction_type: 'decomposition', reaction_types: ['decomposition'], confidence: 'high', explanation: 'Ammonium hydrogen carbonate decomposes on warming into ammonia, carbon dioxide and water.', rules: ['decomposition_ammonium'], conditions_text: conditions.text || 'heat' });
  }
  if (r.key === keyOf('(NH4)2CO3')) {
    return pred({ products: ['NH3', 'CO2', 'H2O'], reaction_type: 'decomposition', reaction_types: ['decomposition'], confidence: 'high', explanation: 'Ammonium carbonate decomposes on warming into ammonia, carbon dioxide and water.', rules: ['decomposition_ammonium'], conditions_text: conditions.text || 'heat' });
  }
  if (r.key === keyOf('NH4NO2')) {
    return pred({ products: ['N2', 'H2O'], reaction_type: 'decomposition', reaction_types: ['decomposition', 'redox'], confidence: 'high', explanation: 'Ammonium nitrite decomposes on heating to nitrogen and water.', rules: ['decomposition_ammonium'], conditions_text: conditions.text || 'heat' });
  }
  if (r.key === keyOf('NH4NO3')) {
    return pred({ products: ['N2O', 'H2O'], reaction_type: 'decomposition', reaction_types: ['decomposition', 'redox'], confidence: 'high', explanation: 'Ammonium nitrate decomposes on careful heating to dinitrogen oxide (nitrous oxide) and water.', rules: ['decomposition_ammonium'], conditions_text: conditions.text || 'heat' });
  }
  if (r.key === keyOf('NH4Cl')) {
    return pred({ products: ['NH3', 'HCl'], reaction_type: 'decomposition', reaction_types: ['decomposition'], confidence: 'high', explanation: 'Ammonium chloride sublimes/decomposes on heating to ammonia and hydrogen chloride (which recombine on cooling).', rules: ['decomposition_ammonium'], conditions_text: conditions.text || 'heat' });
  }
  if (r.key === keyOf('NH4OH')) {
    return pred({ products: ['NH3', 'H2O'], reaction_type: 'decomposition', reaction_types: ['decomposition'], confidence: 'high', explanation: 'Ammonium hydroxide is unstable and breaks down into ammonia and water.', rules: ['decomposition_ammonium'] });
  }
  return null;
});

rule('decomposition_ozone', ({ reactants }) => {
  if (reactants.length !== 1) return null;
  if (reactants[0].key !== K.O3) return null;
  return pred({ products: ['O2'], reaction_type: 'decomposition', reaction_types: ['decomposition', 'redox'], confidence: 'high', explanation: 'Ozone decomposes to dioxygen.', rules: ['decomposition_ozone'] });
});

rule('decomposition_nitric_acid', ({ reactants, conditions }) => {
  if (reactants.length !== 1) return null;
  const r = reactants[0];
  if (r.key !== keyOf('HNO3')) return null;
  if (!(conditions.light || conditions.heat)) return null;
  return pred({
    products: ['NO2', 'O2', 'H2O'],
    reaction_type: 'decomposition',
    reaction_types: ['decomposition', 'redox'],
    confidence: 'medium',
    explanation: 'Nitric acid decomposes slowly in light or on heating into nitrogen dioxide, oxygen and water.',
    rules: ['decomposition_nitric_acid'],
    conditions_text: conditions.text || 'light or heat',
  });
});

rule('decomposition_silver_halide', ({ reactants, conditions }) => {
  if (reactants.length !== 1) return null;
  const r = reactants[0];
  if (!conditions.light) return null;
  if (!r.ionic || r.ionic.cation.formula !== 'Ag') return null;
  const an = r.ionic.anion;
  if (!['Cl', 'Br', 'I'].includes(an.formula)) return null;
  return pred({
    products: ['Ag', `${an.formula}2`],
    reaction_type: 'decomposition',
    reaction_types: ['decomposition', 'redox'],
    confidence: 'medium',
    explanation: 'Silver halides decompose in light to silver and the halogen.',
    rules: ['decomposition_silver_halide'],
    conditions_text: conditions.text || 'light',
  });
});

// ===========================================================================
// Combustion and oxidation in oxygen
// ===========================================================================
rule('combustion_oxygen', ({ reactants, conditions }) => {
  const oxy = reactants.filter(r => r.isO2);
  if (!oxy.length) return null;
  const fuels = reactants.filter(r => !r.isO2);
  if (fuels.length !== 1) return null;
  const f = fuels[0];
  // Elemental fuels
  if (f.singleElement && f.totalAtoms === 1) {
    const sym = f.elementSymbol;
    if (sym === 'C') {
      if (conditions.limited) return pred({ products: ['CO'], reaction_type: 'combustion', reaction_types: ['combustion', 'redox'], confidence: 'medium', explanation: 'Limited oxygen gives incomplete combustion of carbon to carbon monoxide.', rules: ['combustion_oxygen'], conditions_text: conditions.text || 'limited O2' });
      return pred({ products: ['CO2'], reaction_type: 'combustion', reaction_types: ['combustion', 'redox'], confidence: 'high', explanation: 'Carbon burns in excess oxygen to carbon dioxide.', rules: ['combustion_oxygen'], conditions_text: conditions.text || 'ignition' });
    }
    if (sym === 'S') {
      return pred({ products: ['SO2'], reaction_type: 'combustion', reaction_types: ['combustion', 'redox'], confidence: 'high', explanation: 'Sulfur burns in oxygen to sulfur dioxide.', rules: ['combustion_oxygen'], conditions_text: conditions.text || 'ignition' });
    }
    if (sym === 'H') return null; // H2 is diatomic, handled below
    if (sym === 'P') {
      return pred({ products: ['P2O5'], reaction_type: 'combustion', reaction_types: ['combustion', 'redox'], confidence: 'high', explanation: 'Phosphorus burns in excess oxygen to phosphorus(V) oxide (P4O10 / P2O5).', rules: ['combustion_oxygen'], conditions_text: conditions.text || 'ignition' });
    }
    if (['Au', 'Pt', 'Ag', 'Pd', 'Rh', 'Ir'].includes(sym)) {
      return noReaction({ reaction_type: 'oxidation', reaction_types: ['oxidation'], confidence: 'high', explanation: `${elementName(sym)} is too unreactive to combine directly with oxygen under ordinary conditions.`, rules: ['combustion_oxygen'], reason_code: 'noble_metal_oxygen' });
    }
    if (METAL_SET.has(sym)) {
      if (sym === 'Fe') {
        return pred({ products: ['Fe3O4'], reaction_type: 'synthesis', reaction_types: ['synthesis', 'oxidation', 'redox'], confidence: 'high', explanation: 'Iron burns in oxygen to form iron(II,III) oxide (Fe3O4). Rusting in moist air gives hydrated iron(III) oxide instead.', rules: ['combustion_oxygen'], conditions_text: conditions.text || 'ignition' });
      }
      const q = preferredCharge(sym);
      const oxide = oxideOf(sym, q);
      if (!oxide) return null;
      let conf = 'high';
      let note = '';
      if (sym === 'Na') { conf = 'medium'; note = 'Sodium normally forms Na2O at room temperature and Na2O2 with excess oxygen.'; }
      if (sym === 'K') { conf = 'medium'; note = 'Potassium can also form the superoxide KO2 in excess oxygen.'; }
      const p = pred({
        products: [oxide], reaction_type: 'synthesis', reaction_types: ['synthesis', 'oxidation', 'redox'],
        confidence: conf,
        explanation: `${elementName(sym)} combines with oxygen to form ${oxide}.${note ? ' ' + note : ''}`,
        rules: ['combustion_oxygen'], conditions_text: conditions.text || 'ignition',
      });
      return p;
    }
    if (sym === 'Si') {
      return pred({ products: ['SiO2'], reaction_type: 'synthesis', reaction_types: ['synthesis', 'oxidation', 'redox'], confidence: 'high', explanation: 'Silicon burns in oxygen to silicon dioxide.', rules: ['combustion_oxygen'], conditions_text: conditions.text || 'ignition' });
    }
  }
  if (f.key === K.H2) {
    return pred({ products: ['H2O'], reaction_type: 'combustion', reaction_types: ['combustion', 'synthesis', 'redox'], confidence: 'high', explanation: 'Hydrogen burns in oxygen (or air) to form water.', rules: ['combustion_oxygen'], conditions_text: conditions.text || 'ignition', product_states: { H2O: 'l' } });
  }
  if (f.key === K.CO) {
    return pred({ products: ['CO2'], reaction_type: 'combustion', reaction_types: ['combustion', 'oxidation', 'redox'], confidence: 'high', explanation: 'Carbon monoxide burns in oxygen to carbon dioxide.', rules: ['combustion_oxygen'], conditions_text: conditions.text || 'ignition' });
  }
  if (f.key === keyOf('H2S')) {
    return pred({ products: ['SO2', 'H2O'], reaction_type: 'combustion', reaction_types: ['combustion', 'redox'], confidence: 'high', explanation: 'Hydrogen sulfide burns in excess oxygen to sulfur dioxide and water.', rules: ['combustion_oxygen'], conditions_text: conditions.text || 'ignition' });
  }
  if (f.isNH3) {
    if (conditions.catalyst === 'Pt' || conditions.catalyst === 'Rh') {
      return pred({ products: ['NO', 'H2O'], reaction_type: 'oxidation', reaction_types: ['oxidation', 'redox'], confidence: 'high', explanation: 'Catalytic oxidation of ammonia over hot platinum/rhodium gauze gives nitrogen monoxide and water (Ostwald process).', rules: ['combustion_oxygen'], conditions_text: `catalyst ${conditions.catalyst}, heat`, product_states: { NO: 'g', H2O: 'g' } });
    }
    return pred({ products: ['N2', 'H2O'], reaction_type: 'combustion', reaction_types: ['combustion', 'redox'], confidence: 'high', explanation: 'Ammonia burns in oxygen to nitrogen and water (without a catalyst).', rules: ['combustion_oxygen'], conditions_text: conditions.text || 'ignition' });
  }
  if (f.isHydrocarbon || f.isCHO) {
    if (conditions.limited) {
      return pred({
        products: ['CO', 'H2O'], reaction_type: 'combustion', reaction_types: ['combustion', 'incomplete_combustion', 'redox'],
        confidence: 'medium',
        explanation: 'With limited oxygen, a hydrocarbon or oxygenate undergoes incomplete combustion to carbon monoxide and water.',
        rules: ['combustion_oxygen'], conditions_text: conditions.text || 'limited O2',
      });
    }
    const kind = f.isHydrocarbon ? 'hydrocarbon' : 'oxygen-containing organic compound';
    return pred({
      products: ['CO2', 'H2O'], reaction_type: 'combustion', reaction_types: ['combustion', 'redox'],
      confidence: 'high',
      explanation: `Complete combustion of a ${kind} in excess oxygen gives carbon dioxide and water.`,
      rules: ['combustion_oxygen'], conditions_text: conditions.text || 'ignition',
      product_states: { CO2: 'g', H2O: 'l' },
    });
  }
  return null;
});

// ===========================================================================
// Synthesis (combination) rules
// ===========================================================================
const DIRECT_COMBINATION = {
  // key sorted element symbols → product formula
  'ClFe': 'FeCl3',
  'FeS': 'FeS',
  'CuS': 'CuS',
  'ClCu': 'CuCl2',
  'CuO': 'CuO',
  'FeO': 'Fe3O4',
  'OFe': 'Fe3O4',
  'CCa': 'CaC2',
  'CAl': 'Al4C3',
  'HNa': 'NaH',
  'CaH': 'CaH2',
  'HLi': 'LiH',
  'ClSn': 'SnCl4',
  'MgN': 'Mg3N2',
  'AlN': 'AlN',
  'LiN': 'Li3N',
};

function pairKey(a, b) {
  return [a, b].sort().join('');
}

rule('synthesis_elements', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const [a, b] = reactants;
  if (!a.singleElement || !b.singleElement) return null;
  const sa = a.elementSymbol;
  const sb = b.elementSymbol;
  if (sa === sb) return null;
  const pk = pairKey(sa, sb);
  const metal = METAL_SET.has(sa) && !METAL_SET.has(sb) ? a : (METAL_SET.has(sb) && !METAL_SET.has(sa) ? b : null);
  const nonmetal = metal === a ? b : (metal === b ? a : null);
  if (metal && nonmetal) {
    const ms = metal.elementSymbol;
    const ns = nonmetal.elementSymbol;
    // Noble metals do not combine directly with oxygen; the oxygen rule above
    // already reports that outcome.
    if (ns === 'O' && ['Au', 'Pt', 'Ag', 'Pd', 'Rh', 'Ir'].includes(ms)) return null;
    let product = DIRECT_COMBINATION[pk] || linearCombinationOverride[ms] || null;
    if (!product) {
      const anionCharge = REACTION_DATA.monatomic_anions[ns];
      const q = preferredCharge(ms);
      if (anionCharge == null || q == null) return null;
      const cat = cationFromElement(ms, q);
      const an = { formula: ns, charge: -anionCharge, polyatomic: false, element: ns, name: elementName(ns) };
      product = formatIonic(cat, an);
    }
    let conf = 'high';
    if (pk === 'ClFe' || pk === 'ClCu' || pk === 'OFe') conf = 'high';
    const notes = [];
    if (pk === 'ClFe') notes.push('Chlorine oxidises iron to Fe(III); with sulfur the product is FeS.');
    if (pk === 'FeO') notes.push('Iron burns in oxygen to Fe3O4; Fe2O3 is the usual rust-related oxide.');
    return pred({
      products: [product], reaction_type: 'synthesis', reaction_types: ['synthesis', 'redox'],
      confidence: conf,
      explanation: `${elementName(ms)} combines directly with ${elementName(ns)} to form ${product}.`,
      rules: ['synthesis_elements'], conditions_text: conditions.text || (pk === 'FeO' || pk === 'ClFe' ? 'ignition' : ''),
      notes,
    });
  }
  // Nonmetal + nonmetal
  const pair = [sa, sb].sort().join('-');
  const mk = (product, explanation, extra = {}) => pred({
    products: [product], reaction_type: 'synthesis', reaction_types: ['synthesis', 'redox'],
    confidence: 'high', explanation, rules: ['synthesis_elements'], ...extra,
  });
  if (pair === 'Cl-H') return mk('HCl', 'Hydrogen and chlorine combine on heating or in light to form hydrogen chloride.', { conditions_text: conditions.text || 'heat or light' });
  if (pair === 'F-H') return mk('HF', 'Hydrogen and fluorine combine explosively to form hydrogen fluoride.', { conditions_text: conditions.text || '' });
  if (pair === 'Br-H') return mk('HBr', 'Hydrogen and bromine combine on heating to form hydrogen bromide.', { conditions_text: conditions.text || 'heat' });
  if (pair === 'H-I') return mk('HI', 'Hydrogen and iodine combine reversibly on heating to form hydrogen iodide.', { confidence: 'medium', reaction_types: ['synthesis', 'equilibrium'], explanation: 'Hydrogen and iodine combine reversibly (equilibrium) to form hydrogen iodide.' });
  if (pair === 'H-N') {
    return pred({
      products: ['NH3'], reaction_type: 'synthesis', reaction_types: ['synthesis', 'equilibrium', 'redox'],
      confidence: conditions.catalyst || conditions.high_pressure || conditions.heat ? 'high' : 'medium',
      explanation: 'Nitrogen and hydrogen combine reversibly to ammonia (Haber process: high temperature, high pressure, iron catalyst).',
      rules: ['synthesis_elements'], conditions_text: conditions.text || 'high temperature, high pressure, iron catalyst',
      arrow_kind: 'equilibrium',
    });
  }
  if (pair === 'N-O') {
    return pred({
      products: ['NO'], reaction_type: 'synthesis', reaction_types: ['synthesis', 'redox'],
      confidence: 'medium',
      explanation: 'Nitrogen and oxygen combine only at very high temperature (electric arc or lightning) to form nitrogen monoxide.',
      rules: ['synthesis_elements'], conditions_text: conditions.text || 'electric arc, high temperature',
    });
  }
  if (pair === 'O-S') return null; // handled by combustion_oxygen
  if (pair === 'C-H') {
    // C + H2 → CH4 (methane) at high temperature/catalyst
    return pred({ products: ['CH4'], reaction_type: 'synthesis', reaction_types: ['synthesis', 'redox'], confidence: 'medium', explanation: 'Carbon and hydrogen can combine at high temperature over a catalyst to form methane.', rules: ['synthesis_elements'], conditions_text: conditions.text || 'high temperature, catalyst' });
  }
  return null;
});

// Fallback overrides when a metal has a non-preferred product in direct combination.
const linearCombinationOverride = {
  // Only used when the pair table above has no entry; prefer standard preferred charge.
  FeO: null,
};

rule('synthesis_oxide_oxygen', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const other = reactants.find(r => !r.isO2);
  if (!other || reactants.filter(r => r.isO2).length !== 1) return null;
  if (other.key === K.SO2) {
    return pred({ products: ['SO3'], reaction_type: 'synthesis', reaction_types: ['synthesis', 'oxidation', 'redox', 'equilibrium'], confidence: conditions.catalyst ? 'high' : 'medium', explanation: 'Sulfur dioxide is oxidised to sulfur trioxide over a vanadium(V) oxide catalyst (contact process); the reaction is reversible.', rules: ['synthesis_oxide_oxygen'], conditions_text: conditions.text || 'V2O5 catalyst, heat', arrow_kind: 'equilibrium' });
  }
  if (other.key === K.NO) {
    return pred({ products: ['NO2'], reaction_type: 'synthesis', reaction_types: ['synthesis', 'oxidation', 'redox'], confidence: 'high', explanation: 'Nitrogen monoxide reacts rapidly with oxygen in air to form nitrogen dioxide.', rules: ['synthesis_oxide_oxygen'], conditions_text: conditions.text || '' });
  }
  return null;
});

rule('synthesis_oxides_water', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const water = reactants.find(r => r.isWater);
  if (!water) return null;
  const other = reactants.find(r => !r.isWater);
  if (!other) return null;
  if (other.metalOxide) {
    const cat = other.metalOxide.cation;
    if (['Li', 'Na', 'K', 'Rb', 'Cs', 'Ca', 'Sr', 'Ba'].includes(cat.formula)) {
      const hyd = hydroxideOf(cat.formula, cat.charge);
      return pred({ products: [hyd], reaction_type: 'synthesis', reaction_types: ['synthesis', 'acid_base'], confidence: 'high', explanation: `A soluble basic oxide reacts with water to form the metal hydroxide (${hyd}).`, rules: ['synthesis_oxides_water'], conditions_text: conditions.text || '', aqueous: true });
    }
    if (cat.formula === 'Mg') {
      return pred({ products: ['Mg(OH)2'], reaction_type: 'synthesis', reaction_types: ['synthesis', 'acid_base'], confidence: 'medium', explanation: 'Magnesium oxide reacts only slowly with water to form magnesium hydroxide.', rules: ['synthesis_oxides_water'], conditions_text: conditions.text || '' });
    }
    return noReaction({ reaction_type: 'synthesis', confidence: 'high', explanation: `${other.formula} is insoluble and does not react with water under ordinary conditions.`, rules: ['synthesis_oxides_water'], reason_code: 'insoluble_oxide_water' });
  }
  if (other.nonmetalOxide) {
    const nmo = other.nonmetalOxide;
    if (!nmo.waterReaction) {
      return noReaction({ reaction_type: 'synthesis', confidence: 'high', explanation: `${nmo.name} does not react with water under ordinary conditions.`, rules: ['synthesis_oxides_water'], reason_code: 'oxide_no_water_reaction' });
    }
    if (nmo.mixed) {
      return pred({ products: ['HNO3', 'HNO2'], reaction_type: 'synthesis', reaction_types: ['synthesis', 'acid_base', 'redox'], confidence: 'high', explanation: 'Nitrogen dioxide disproportionate in water to give nitric acid and nitrous acid.', rules: ['synthesis_oxides_water'], conditions_text: conditions.text || '' });
    }
    const notes = [];
    let conf = 'high';
    if (nmo.acid === 'H2CO3') { conf = 'medium'; notes.push('The hydration of CO2 is reversible and carbonic acid decomposes readily; the equilibrium strongly favours CO2(aq).'); }
    if (nmo.acid === 'H2SO3') { conf = 'medium'; notes.push('Sulfurous acid is unstable and exists mainly in equilibrium with SO2 and water.'); }
    return pred({ products: [nmo.acid], reaction_type: 'synthesis', reaction_types: ['synthesis', 'acid_base'], confidence: conf, explanation: `The acidic oxide ${nmo.name} reacts with water to form ${nmo.acid}.`, rules: ['synthesis_oxides_water'], conditions_text: conditions.text || '', notes });
  }
  return null;
});

rule('synthesis_oxides_salt', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const mo = reactants.find(r => r.metalOxide);
  const nmo = reactants.find(r => r.nonmetalOxide);
  if (!mo || !nmo) return null;
  const info = nmo.nonmetalOxide;
  if (!info || !info.anion || info.mixed) return null;
  const cat = mo.metalOxide.cation;
  const anion = { formula: info.anion.formula, charge: info.anion.charge, polyatomic: true };
  const product = formatIonic(cat, anion);
  const high = ['Ca', 'Na', 'K', 'Ba'].includes(cat.formula) && [K.CO2, K.SO2, K.SO3].includes(nmo.key);
  return pred({
    products: [product], reaction_type: 'synthesis', reaction_types: ['synthesis', 'acid_base'],
    confidence: high ? 'high' : 'medium',
    explanation: `A basic metal oxide and an acidic non-metal oxide combine to form the salt ${product}.`,
    rules: ['synthesis_oxides_salt'], conditions_text: conditions.text || '',
  });
});

rule('synthesis_ammonia_acid', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const ammonia = reactants.find(r => r.isNH3);
  const acid = reactants.find(r => r.acid);
  if (!ammonia || !acid) return null;
  const a = acid.acid;
  const nh4 = { formula: 'NH4', charge: 1, polyatomic: true, name: 'ammonium' };
  const anion = { formula: a.anion, charge: a.anion_charge, polyatomic: !isElementSymbol(a.anion) };
  const salt = formatIonic(nh4, anion);
  return pred({
    products: [salt], reaction_type: 'neutralisation', reaction_types: ['neutralisation', 'acid_base', 'synthesis'],
    confidence: 'high',
    explanation: `Ammonia acts as a base and accepts a proton from ${a.name} to form the ammonium salt ${salt}.`,
    rules: ['synthesis_ammonia_acid'], conditions_text: conditions.text || '',
  });
});

rule('synthesis_hydrate', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const water = reactants.find(r => r.isWater);
  const salt = reactants.find(r => !r.isWater && r.ionic);
  if (!water || !salt) return null;
  const h = (REACTION_DATA.hydrates || []).find(x => formulaKey(x.anhydrous) === salt.key);
  if (!h) return null;
  return pred({
    products: [h.hydrate], reaction_type: 'hydration', reaction_types: ['hydration', 'synthesis'],
    confidence: 'high',
    explanation: `The anhydrous salt hydrates in water to form ${h.hydrate}.`,
    rules: ['synthesis_hydrate'], conditions_text: conditions.text || '',
  });
});

rule('synthesis_limestone', ({ reactants, conditions }) => {
  if (reactants.length !== 3) return null;
  const water = reactants.find(r => r.isWater);
  const co2 = reactants.find(r => r.key === K.CO2);
  const carb = reactants.find(r => r.ionic && r.ionic.anion && r.ionic.anion.formula === 'CO3');
  if (!water || !co2 || !carb) return null;
  const cat = carb.ionic.cation;
  const bicarb = formatIonic(cat, { formula: 'HCO3', charge: -1, polyatomic: true });
  return pred({
    products: [bicarb], reaction_type: 'synthesis', reaction_types: ['synthesis', 'acid_base'],
    confidence: 'high',
    explanation: 'Carbon dioxide and water convert the carbonate into the soluble hydrogen carbonate (bicarbonate).',
    rules: ['synthesis_limestone'], conditions_text: conditions.text || '',
    aqueous: true, product_states: { [bicarb]: 'aq' },
  });
});

rule('synthesis_carbide_nitride_hydride', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const water = reactants.find(r => r.isWater);
  const other = reactants.find(r => !r.isWater);
  if (!water || !other) return null;
  const key = other.key;
  const map = {
    [keyOf('CaC2')]: ['Ca(OH)2', 'C2H2'],
    [keyOf('Al4C3')]: ['Al(OH)3', 'CH4'],
    [keyOf('Mg3N2')]: ['Mg(OH)2', 'NH3'],
    [keyOf('AlN')]: ['Al(OH)3', 'NH3'],
    [keyOf('Li3N')]: ['LiOH', 'NH3'],
    [keyOf('NaH')]: ['NaOH', 'H2'],
    [keyOf('CaH2')]: ['Ca(OH)2', 'H2'],
    [keyOf('LiH')]: ['LiOH', 'H2'],
  };
  if (!(key in map)) return null;
  const products = map[key];
  const productSol = solubility(products[0]);
  const productStates = {};
  if (productSol.category === 'soluble') productStates[products[0]] = 'aq';
  else if (productSol.precipitates) productStates[products[0]] = 's';
  return pred({
    products, reaction_type: 'hydrolysis', reaction_types: ['hydrolysis', 'decomposition'],
    confidence: 'high',
    explanation: `Water hydrolyses ${other.formula}, releasing ${products[1]}.`,
    rules: ['synthesis_carbide_nitride_hydride'], conditions_text: conditions.text || '',
    product_states: productStates,
  });
});

// ===========================================================================
// Single replacement rules
// ===========================================================================
rule('single_replacement_metal_water', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const water = reactants.find(r => r.isWater);
  const metal = reactants.find(r => r.isMetalAtom);
  if (!water || !metal) return null;
  const sym = metal.elementSymbol;
  if (['Li', 'Na', 'K', 'Rb', 'Cs', 'Ca', 'Sr', 'Ba'].includes(sym)) {
    const hyd = hydroxideOf(sym, preferredCharge(sym));
    return pred({
      products: [hyd, 'H2'], reaction_type: 'single_replacement', reaction_types: ['single_replacement', 'redox'],
      confidence: 'high',
      explanation: `${elementName(sym)} is high in the activity series and displaces hydrogen from cold water, forming ${hyd} and hydrogen gas.`,
      rules: ['single_replacement_metal_water'], conditions_text: conditions.text || '',
      product_states: { H2: 'g' }, aqueous: true,
    });
  }
  if (sym === 'Mg') {
    if (conditions.steam || conditions.heat || conditions.hot) {
      return pred({ products: ['MgO', 'H2'], reaction_type: 'single_replacement', reaction_types: ['single_replacement', 'redox'], confidence: 'high', explanation: 'Magnesium reacts with steam at high temperature to form magnesium oxide and hydrogen.', rules: ['single_replacement_metal_water'], conditions_text: conditions.text || 'steam, heat', product_states: { H2: 'g' } });
    }
    return pred({ products: ['Mg(OH)2', 'H2'], reaction_type: 'single_replacement', reaction_types: ['single_replacement', 'redox'], confidence: 'medium', explanation: 'Magnesium reacts slowly with hot water to form magnesium hydroxide and hydrogen; with steam the product is MgO.', rules: ['single_replacement_metal_water'], conditions_text: conditions.text || 'hot water', product_states: { H2: 'g' } });
  }
  if (conditions.steam || conditions.hot || conditions.heat) {
    if (sym === 'Fe') {
      return pred({ products: ['Fe3O4', 'H2'], reaction_type: 'single_replacement', reaction_types: ['single_replacement', 'redox'], confidence: 'high', explanation: 'Red-hot iron reacts with steam to give iron(II,III) oxide and hydrogen.', rules: ['single_replacement_metal_water'], conditions_text: conditions.text || 'steam, heat', product_states: { H2: 'g' } });
    }
    if (sym === 'Zn') {
      return pred({ products: ['ZnO', 'H2'], reaction_type: 'single_replacement', reaction_types: ['single_replacement', 'redox'], confidence: 'high', explanation: 'Zinc reacts with steam at high temperature to form zinc oxide and hydrogen.', rules: ['single_replacement_metal_water'], conditions_text: conditions.text || 'steam, heat', product_states: { H2: 'g' } });
    }
    if (sym === 'Al') {
      return pred({ products: ['Al2O3', 'H2'], reaction_type: 'single_replacement', reaction_types: ['single_replacement', 'redox'], confidence: 'medium', explanation: 'Aluminium can react with steam at high temperature to give aluminium oxide and hydrogen.', rules: ['single_replacement_metal_water'], conditions_text: conditions.text || 'steam, heat', product_states: { H2: 'g' } });
    }
  }
  const rank = activityRank(sym);
  if (rank >= 0 && rank > activityRank('H')) {
    return noReaction({
      reaction_type: 'single_replacement', confidence: 'high',
      explanation: `${elementName(sym)} lies below hydrogen in the activity series and does not react with water (or steam under ordinary conditions).`,
      rules: ['single_replacement_metal_water'], reason_code: 'metal_below_hydrogen',
    });
  }
  return null;
});

rule('redox_metal_nitric_acid', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const metal = reactants.find(r => r.isMetalAtom);
  const acid = reactants.find(r => r.acid && r.acid.formula === 'HNO3');
  if (!metal || !acid) return null;
  const sym = metal.elementSymbol;
  const rank = activityRank(sym);
  if (rank < 0) return null;
  const q = preferredCharge(sym);
  const cat = cationFromElement(sym, q);
  if (!cat) return null;
  const nitrate = formatIonic(cat, { formula: 'NO3', charge: -1, polyatomic: true });
  const make = (reduced, label, conf, explain, cond) => pred({
    products: [nitrate, reduced, 'H2O'], reaction_type: 'redox',
    reaction_types: ['redox', 'single_replacement', 'oxidation_reduction'],
    confidence: conf, explanation: explain, rules: ['redox_metal_nitric_acid'],
    conditions_text: cond, aqueous: true,
  });
  if (conditions.concentrated) {
    if (['Fe', 'Al'].includes(sym) && conditions.cold) {
      return noReaction({ reaction_type: 'redox', confidence: 'medium', explanation: `${elementName(sym)} is passivated by cold concentrated nitric acid and does not react appreciably.`, rules: ['redox_metal_nitric_acid'], reason_code: 'passivation' });
    }
    return make('NO2', 'concentrated', 'high', `With concentrated nitric acid, ${elementName(sym)} is oxidised to ${nitrate} and nitric acid is reduced to nitrogen dioxide.`, conditions.text || 'concentrated');
  }
  if (conditions.dilute) {
    return make('NO', 'dilute', 'high', `With dilute nitric acid, ${elementName(sym)} is oxidised to ${nitrate} and nitric acid is reduced to nitrogen monoxide.`, conditions.text || 'dilute');
  }
  return pred({
    products: [nitrate, 'NO', 'H2O'], reaction_type: 'redox',
    reaction_types: ['redox', 'single_replacement', 'oxidation_reduction'],
    confidence: 'medium',
    explanation: `Nitric acid is reduced to NO with dilute acid (and to NO2 with concentrated acid); assuming dilute nitric acid gives ${nitrate} and nitrogen monoxide.`,
    rules: ['redox_metal_nitric_acid'], conditions_text: conditions.text || 'dilute (assumed)',
    alternatives: [{
      products: [nitrate, 'NO2', 'H2O'],
      conditions_text: 'concentrated',
      explanation: `With concentrated nitric acid the reduction product is nitrogen dioxide and the same salt ${nitrate} is formed.`,
    }],
    aqueous: true,
  });
});

rule('redox_metal_conc_sulfuric', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const metal = reactants.find(r => r.isMetalAtom);
  const acid = reactants.find(r => r.acid && r.acid.formula === 'H2SO4');
  if (!metal || !acid) return null;
  if (!conditions.concentrated && !conditions.hot) return null;
  const sym = metal.elementSymbol;
  if (['Au', 'Pt'].includes(sym)) return noReaction({ reaction_type: 'redox', confidence: 'high', explanation: `${elementName(sym)} does not react with concentrated sulfuric acid.`, rules: ['redox_metal_conc_sulfuric'], reason_code: 'noble_metal' });
  const q = preferredCharge(sym);
  const cat = cationFromElement(sym, q);
  if (!cat) return null;
  const sulfate = formatIonic(cat, { formula: 'SO4', charge: -2, polyatomic: true });
  return pred({
    products: [sulfate, 'SO2', 'H2O'], reaction_type: 'redox',
    reaction_types: ['redox', 'single_replacement', 'oxidation_reduction'],
    confidence: 'high',
    explanation: `Hot concentrated sulfuric acid oxidises ${elementName(sym)} to ${sulfate} and is itself reduced to sulfur dioxide.`,
    rules: ['redox_metal_conc_sulfuric'], conditions_text: conditions.text || 'concentrated, heat', product_states: { SO2: 'g' },
  });
});

rule('single_replacement_metal_acid', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const metal = reactants.find(r => r.isMetalAtom);
  const acid = reactants.find(r => r.acid);
  if (!metal || !acid) return null;
  const a = acid.acid;
  // Nitric acid and hot concentrated sulfuric acid are handled by redox rules.
  if (a.formula === 'HNO3') return null;
  if (a.formula === 'H2SO4' && (conditions.concentrated || conditions.hot)) return null;
  const sym = metal.elementSymbol;
  const rank = activityRank(sym);
  if (rank < 0) return null;
  const q = preferredCharge(sym);
  const cat = cationFromElement(sym, q);
  if (!cat) return null;
  const salt = formatIonic(cat, { formula: a.anion, charge: a.anion_charge, polyatomic: !isElementSymbol(a.anion) });
  if (rank < activityRank('H')) {
    if (a.strong) {
      return pred({
        products: [salt, 'H2'], reaction_type: 'single_replacement', reaction_types: ['single_replacement', 'redox'],
        confidence: 'high',
        explanation: `${elementName(sym)} is above hydrogen in the activity series, so it displaces hydrogen from ${a.name}, giving ${salt} and H2.`,
        rules: ['single_replacement_metal_acid'], conditions_text: conditions.text || '',
        product_states: { H2: 'g' }, aqueous: true,
      });
    }
    return pred({
      products: [salt, 'H2'], reaction_type: 'single_replacement', reaction_types: ['single_replacement', 'redox'],
      confidence: 'medium',
      explanation: `${elementName(sym)} is above hydrogen in the activity series and reacts with ${a.name} (a weak acid) to give ${salt} and H2; the reaction is slower than with a strong acid.`,
      rules: ['single_replacement_metal_acid'], conditions_text: conditions.text || '',
      product_states: { H2: 'g' }, aqueous: true,
    });
  }
  return noReaction({
    reaction_type: 'single_replacement', confidence: 'high',
    explanation: `${elementName(sym)} lies below hydrogen in the activity series and cannot displace H+ from ${a.name}; no reaction occurs.`,
    rules: ['single_replacement_metal_acid'], reason_code: 'metal_below_hydrogen',
  });
});

rule('single_replacement_metal_salt', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const metal = reactants.find(r => r.isMetalAtom);
  const salt = reactants.find(r => r.ionic && !r.acid && !r.base && !r.metalOxide && r.ionic.cation && !r.ionic.cation.polyatomic && r.ionic.cation.element !== 'H');
  if (!metal || !salt) return null;
  const m1 = metal.elementSymbol;
  const cat2 = salt.ionic.cation;
  const m2 = cat2.formula;
  if (!METAL_SET.has(m2)) return null;
  if (m1 === m2) return noReaction({ reaction_type: 'single_replacement', confidence: 'high', explanation: `Both the metal and the salt contain ${elementName(m1)}; no displacement occurs.`, rules: ['single_replacement_metal_salt'], reason_code: 'same_metal' });
  if (salt.sol.category === 'insoluble' || salt.sol.category === 'slightly_soluble') {
    return noReaction({ reaction_type: 'single_replacement', confidence: 'medium', explanation: `${salt.formula} is insoluble in water, so no aqueous displacement reaction occurs with ${elementName(m1)}.`, rules: ['single_replacement_metal_salt'], reason_code: 'insoluble_salt' });
  }
  const r1 = activityRank(m1);
  const r2 = activityRank(m2);
  if (r1 < 0 || r2 < 0) return null;
  const q1 = preferredCharge(m1);
  const cat1 = cationFromElement(m1, q1);
  if (!cat1) return null;
  const an = salt.ionic.anion;
  if (r1 < r2) {
    const newSalt = formatIonic(cat1, an);
    const veryActive = ['Li', 'Na', 'K', 'Rb', 'Cs', 'Ca', 'Sr', 'Ba'].includes(m1);
    const notes = veryActive ? [`${elementName(m1)} also reacts vigorously with the water solvent; the displacement shown is the idealised single-replacement reaction.`] : [];
    return pred({
      products: [newSalt, m2], reaction_type: 'single_replacement', reaction_types: ['single_replacement', 'redox'],
      confidence: veryActive ? 'medium' : 'high',
      explanation: `${elementName(m1)} is above ${elementName(m2)} in the activity series, so ${elementName(m1)} displaces ${elementName(m2)} from ${salt.formula}, forming ${newSalt} and ${elementName(m2)}.`,
      rules: ['single_replacement_metal_salt'], conditions_text: conditions.text || '',
      product_states: { [m2]: 's' }, aqueous: true, notes,
    });
  }
  return noReaction({
    reaction_type: 'single_replacement', confidence: 'high',
    explanation: `${elementName(m1)} is below ${elementName(m2)} in the activity series and cannot displace ${elementName(m2)} from ${salt.formula}; no reaction occurs.`,
    rules: ['single_replacement_metal_salt'], reason_code: 'metal_less_reactive',
  });
});

rule('single_replacement_halogen_salt', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const halogen = reactants.find(r => r.isHalogen2);
  const salt = reactants.find(r => r.ionic && !r.acid && !r.base && r.ionic.anion && ['Cl', 'Br', 'I'].includes(r.ionic.anion.formula) && r.ionic.anion.charge === -1);
  if (!halogen || !salt) return null;
  const x2 = formulaFromElements(halogen.elements);
  const y = salt.ionic.anion.formula;
  const y2 = `${y}2`;
  const rx = halogenRank(x2);
  const ry = halogenRank(y2);
  if (rx < 0 || ry < 0) return null;
  const xSym = halogenSymbol(x2);
  const cat = salt.ionic.cation;
  if (rx < ry) {
    const newSalt = formatIonic(cat, { formula: xSym, charge: -1, polyatomic: false });
    return pred({
      products: [newSalt, y2], reaction_type: 'single_replacement', reaction_types: ['single_replacement', 'redox'],
      confidence: 'high',
      explanation: `${x2} is above ${y2} in the halogen activity series and displaces ${y} from ${salt.formula}, forming ${newSalt} and ${y2}.`,
      rules: ['single_replacement_halogen_salt'], conditions_text: conditions.text || '', aqueous: true,
    });
  }
  return noReaction({
    reaction_type: 'single_replacement', confidence: 'high',
    explanation: `${x2} is below ${y2} in the halogen activity series and cannot displace ${y} from ${salt.formula}; no reaction occurs.`,
    rules: ['single_replacement_halogen_salt'], reason_code: 'halogen_less_reactive',
  });
});

rule('single_replacement_thermite', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const metal = reactants.find(r => r.isMetalAtom);
  const oxide = reactants.find(r => r.metalOxide);
  if (!metal || !oxide) return null;
  const m1 = metal.elementSymbol;
  const cat2 = oxide.metalOxide.cation;
  const m2 = cat2.formula;
  if (m1 === m2) return null;
  const r1 = activityRank(m1);
  const r2 = activityRank(m2);
  if (r1 < 0 || r2 < 0) return null;
  if (r1 < r2) {
    const ox1 = oxideOf(m1, preferredCharge(m1));
    if (!ox1) return null;
    const highConf = ['Al', 'Mg'].includes(m1);
    return pred({
      products: [ox1, m2], reaction_type: 'single_replacement', reaction_types: ['single_replacement', 'redox'],
      confidence: highConf ? 'high' : 'medium',
      explanation: `${elementName(m1)} is above ${elementName(m2)} in the activity series and reduces ${oxide.formula} to ${elementName(m2)}, forming ${ox1} (thermite-type reaction).`,
      rules: ['single_replacement_thermite'], conditions_text: conditions.text || 'ignition',
      product_states: { [m2]: 's' }, notes: ['Highly exothermic; the mixture must be ignited.'],
    });
  }
  return noReaction({
    reaction_type: 'single_replacement', confidence: 'high',
    explanation: `${elementName(m1)} is below ${elementName(m2)} in the activity series and cannot reduce ${oxide.formula}.`,
    rules: ['single_replacement_thermite'], reason_code: 'metal_less_reactive',
  });
});

function reductionOxideRule(id, reducerTest, productsFn, explanationFn, confidence) {
  rule(id, ({ reactants, conditions }) => {
    if (reactants.length !== 2) return null;
    const reducer = reactants.find(reducerTest);
    const oxide = reactants.find(r => r.metalOxide);
    if (!reducer || !oxide) return null;
    const cat = oxide.metalOxide.cation;
    if (['Li', 'Na', 'K', 'Rb', 'Cs', 'Ca', 'Sr', 'Ba', 'Mg', 'Al'].includes(cat.formula)) {
      return noReaction({
        reaction_type: 'redox', confidence: 'high',
        explanation: `${oxide.formula} is too stable to be reduced by this reagent (the metal is too high in the activity series).`,
        rules: [id], reason_code: 'oxide_too_stable',
      });
    }
    return pred({
      products: productsFn(oxide, cat),
      reaction_type: 'redox', reaction_types: ['redox', 'reduction'],
      confidence,
      explanation: explanationFn(oxide, cat),
      rules: [id], conditions_text: conditions.text || 'heat',
      product_states: { [cat.formula]: 's' },
    });
  });
}

reductionOxideRule(
  'reduction_metal_oxide_h2',
  r => r.isH2,
  (oxide, cat) => [cat.formula, 'H2O'],
  (oxide, cat) => `Hydrogen reduces ${oxide.formula} on heating to ${elementName(cat.formula)} and water.`,
  'high',
);

reductionOxideRule(
  'reduction_metal_oxide_c',
  r => r.key === K.C,
  (oxide, cat) => [cat.formula, 'CO2'],
  (oxide, cat) => `Carbon reduces ${oxide.formula} at high temperature (smelting) to ${elementName(cat.formula)} and carbon dioxide.`,
  'high',
);

reductionOxideRule(
  'reduction_metal_oxide_co',
  r => r.key === K.CO,
  (oxide, cat) => [cat.formula, 'CO2'],
  (oxide, cat) => `Carbon monoxide reduces ${oxide.formula} on heating (blast furnace) to ${elementName(cat.formula)} and carbon dioxide.`,
  'high',
);

// ===========================================================================
// Extended redox and coordination rules
// ===========================================================================
const STRONG_BASE_CATIONS = ['Li', 'Na', 'K', 'Rb', 'Cs'];
const ACID_ANIONS = {
  H2SO4: { formula: 'SO4', charge: -2, polyatomic: true },
  HNO3: { formula: 'NO3', charge: -1, polyatomic: true },
  HCl: { formula: 'Cl', charge: -1, polyatomic: false },
  HBr: { formula: 'Br', charge: -1, polyatomic: false },
  HI: { formula: 'I', charge: -1, polyatomic: false },
};
const HALATE_ANIONS = {
  ClO3: { halogen: 'Cl', name: 'chlorate' },
  BrO3: { halogen: 'Br', name: 'bromate' },
  IO3: { halogen: 'I', name: 'iodate' },
};
const HALIDE_NAMES = { Cl: 'chloride', Br: 'bromide', I: 'iodide' };
const HALOGEN_ELEMENT_NAMES = { Cl: 'chlorine', Br: 'bromine', I: 'iodine' };
const HALOGEN_STATES = { Cl2: 'g', Br2: 'l', I2: 's' };

function isIonOf(info, formula, charge) {
  if (!info || info.charge !== charge) return false;
  const p = parseFormula(formula);
  return info.key === hillKey(p.elements, charge);
}

function ionText(formula, charge) {
  return formula + chargeSuffix(charge);
}

function exactElements(info, counts) {
  const els = (info && info.elements) || {};
  const keys = Object.keys(els);
  if (keys.length !== Object.keys(counts).length) return false;
  return Object.entries(counts).every(([el, n]) => els[el] === n);
}

function neutralKey(info, formula) {
  return !!info && info.charge === 0 && info.key === formulaKey(formula);
}

function saltWithIon(info, formula, charge) {
  if (!info || !info.ionic) return null;
  if (charge > 0) {
    if (info.ionic.cation.formula === formula && info.ionic.cation.charge === charge) return { ion: info.ionic.cation, counter: info.ionic.anion };
  } else if (info.ionic.anion.formula === formula && info.ionic.anion.charge === charge) {
    return { ion: info.ionic.anion, counter: info.ionic.cation };
  }
  return null;
}

function halateOf(info) {
  for (const f of Object.keys(HALATE_ANIONS)) {
    if (isIonOf(info, f, -1)) return { formula: f, halogen: HALATE_ANIONS[f].halogen, name: HALATE_ANIONS[f].name, isSalt: false, cation: null };
  }
  if (info && info.ionic && info.ionic.anion.charge === -1 && HALATE_ANIONS[info.ionic.anion.formula]) {
    const f = info.ionic.anion.formula;
    return { formula: f, halogen: HALATE_ANIONS[f].halogen, name: HALATE_ANIONS[f].name, isSalt: true, cation: info.ionic.cation };
  }
  return null;
}

function halideOf(info) {
  for (const f of ['Cl', 'Br', 'I']) {
    if (isIonOf(info, f, -1)) return { formula: f, isBare: true, cation: null, isAcid: false };
  }
  if (info && info.ionic && info.ionic.anion.charge === -1 && ['Cl', 'Br', 'I'].includes(info.ionic.anion.formula)) {
    const f = info.ionic.anion.formula;
    return { formula: f, isBare: false, cation: info.ionic.cation, isAcid: !!(info.acid && info.acid.formula === `H${f}`) };
  }
  return null;
}

function acidOf(info) {
  if (!info) return null;
  if (info.isHydrogenIon) return { formula: 'H^+', isProton: true, anion: null, isHalideAcid: false, halogen: null };
  if (info.acid && ACID_ANIONS[info.acid.formula]) {
    const a = ACID_ANIONS[info.acid.formula];
    return {
      formula: info.acid.formula, isProton: false,
      anion: { formula: a.formula, charge: a.charge, polyatomic: a.polyatomic },
      isHalideAcid: ['HCl', 'HBr', 'HI'].includes(info.acid.formula),
      halogen: ['HCl', 'HBr', 'HI'].includes(info.acid.formula) ? info.acid.formula.slice(1) : null,
    };
  }
  return null;
}

function halateHalideIonic(X, Y, conditions) {
  const xName = HALATE_ANIONS[`${X}O3`].name;
  const oxHalf = { react: [[`${X}O3^-`, 2], ['H^+', 12]], prod: [[`${X}2`, 1], ['H2O', 6]], e: 10 };
  const redHalf = { react: [[`${Y}^-`, 2]], prod: [[`${Y}2`, 1]], e: 2 };
  const terms = combineHalves(oxHalf, redHalf);
  const products = terms.products.map(t => t.formula);
  const product_states = {};
  for (const p of products) {
    if (HALOGEN_STATES[p]) product_states[p] = HALOGEN_STATES[p];
    if (p === 'H2O') product_states[p] = 'l';
  }
  const same = X === Y;
  const explanation = same
    ? `In acidic solution ${xName} and ${HALIDE_NAMES[Y]} comproportionate: the halate is reduced and the halide oxidised, both forming ${X}2, while H+ and H2O balance oxygen and hydrogen.`
    : `In acidic solution ${xName} oxidises ${HALIDE_NAMES[Y]} to ${Y}2 while being reduced to ${X}2; the half-reactions are combined by equalising electrons, with H+ and H2O balancing oxygen and hydrogen.`;
  return pred({
    products,
    terms: { reactants: terms.reactants, products: terms.products },
    reaction_type: 'redox',
    reaction_types: same ? ['redox', 'oxidation_reduction', 'comproportionation'] : ['redox', 'oxidation_reduction'],
    confidence: 'high',
    explanation,
    rules: ['redox_halate_halide'],
    conditions_text: conditions.text || 'acidic',
    product_states,
    already_ionic: true,
    half_reactions: [`2${X}O3^- + 12H^+ + 10e^- → ${X}2 + 6H2O`, `2${Y}^- → ${Y}2 + 2e^-`],
  });
}

rule('redox_halate_halide', ({ reactants, conditions }) => {
  if (reactants.length < 2 || reactants.length > 3) return null;
  const halates = reactants.filter(r => halateOf(r));
  if (halates.length !== 1) return null;
  const halate = halates[0];
  const hInfo = halateOf(halate);
  const others = reactants.filter(r => r !== halate);
  const halides = others.filter(r => halideOf(r));
  const acids = others.filter(r => acidOf(r));
  const hasOH = reactants.some(r => r.isHydroxideIon || r.base);
  if (conditions.basic || hasOH) {
    if (halides.length) {
      return cannot({
        reason_code: 'halate_basic_unsupported',
        reason: `${hInfo.name} is stable in basic solution; acidify the mixture so that it can oxidise ${HALIDE_NAMES[halides[0] ? halideOf(halides[0]).formula : 'I']}, otherwise products cannot be predicted reliably.`,
        reaction_type: 'redox', rules: ['redox_halate_halide'],
      });
    }
    return null;
  }
  if (others.some(r => !halideOf(r) && !acidOf(r))) return null;
  if (!hInfo.isSalt) {
    const hPlus = others.find(r => r.isHydrogenIon);
    const halideIon = others.find(r => halideOf(r) && halideOf(r).isBare);
    if (others.length === 2 && hPlus && halideIon) {
      const y = halideOf(halideIon).formula;
      return halateHalideIonic(hInfo.halogen, y, conditions);
    }
    if (others.length === 1 && halideIon) {
      return cannot({
        reason_code: 'halate_needs_acidic_medium',
        reason: `${hInfo.name} oxidises ${HALIDE_NAMES[halideOf(halideIon).formula]} only in acidic solution; add an acid such as H2SO4 or HCl, otherwise products cannot be predicted reliably.`,
        reaction_type: 'redox', rules: ['redox_halate_halide'],
      });
    }
    return null;
  }
  // Halate salt
  const nonAcid = others.filter(r => !acidOf(r));
  const acidEntries = others.map(acidOf).filter(Boolean);
  if (!others.length) return null;
  if (others.length === 1 && nonAcid.length === 0) {
    // halate salt + one acid
    if (acidEntries.length !== 1) return null;
    const ac = acidEntries[0];
    if (!ac.isHalideAcid || ac.halogen !== hInfo.halogen) return null;
    const X = hInfo.halogen;
    const salt = formatIonic(hInfo.cation, { formula: X, charge: -1, polyatomic: false });
    const products = [salt, `${X}2`, 'H2O'];
    return pred({
      products,
      reaction_type: 'redox', reaction_types: ['redox', 'oxidation_reduction', 'comproportionation'],
      confidence: 'high',
      explanation: `Concentrated ${ac.formula} comproportionates with ${hInfo.name}: ${hInfo.name} is reduced and the halide oxidised, both forming ${HALOGEN_ELEMENT_NAMES[X]} (${X}2), while H+ and H2O balance oxygen and hydrogen.`,
      rules: ['redox_halate_halide'], conditions_text: conditions.text || 'acidic',
      product_states: { [`${X}2`]: HALOGEN_STATES[`${X}2`], H2O: 'l' },
      aqueous: true, no_net_ionic: true,
    });
  }
  if (others.length === 2 && nonAcid.length === 1 && acidEntries.length === 1) {
    // halate salt + halide salt + acid
    const halideSrc = nonAcid[0];
    const hd = halideOf(halideSrc);
    if (!hd || hd.isBare || hd.isAcid) return null;
    const ac = acidEntries[0];
    if (ac.isProton) return null;
    const X = hInfo.halogen;
    const Y = hd.formula;
    const products = [];
    if (X === Y) products.push(`${X}2`);
    else { products.push(`${X}2`); products.push(`${Y}2`); }
    const cations = [hInfo.cation, hd.cation].filter(Boolean);
    const seen = new Set();
    for (const cat of cations) {
      const salt = formatIonic(cat, ac.anion);
      if (seen.has(salt)) continue;
      seen.add(salt);
      products.push(salt);
    }
    products.push('H2O');
    const product_states = {};
    for (const p of products) {
      if (HALOGEN_STATES[p]) product_states[p] = HALOGEN_STATES[p];
      if (p === 'H2O') product_states[p] = 'l';
    }
    const same = X === Y;
    return pred({
      products,
      reaction_type: 'redox',
      reaction_types: same ? ['redox', 'oxidation_reduction', 'comproportionation'] : ['redox', 'oxidation_reduction'],
      confidence: 'high',
      explanation: same
        ? `In acidic solution ${hInfo.name} and ${HALIDE_NAMES[Y]} comproportionate in the presence of ${ac.formula} to ${X}2; the spectator cations form their salts with the acid anion and water is formed.`
        : `In acidic solution ${hInfo.name} oxidises ${HALIDE_NAMES[Y]} to ${Y}2 while being reduced to ${X}2, in the presence of ${ac.formula}.`,
      rules: ['redox_halate_halide'], conditions_text: conditions.text || 'acidic',
      product_states, aqueous: true, no_net_ionic: true,
    });
  }
  if (others.length === 1 && nonAcid.length === 1 && acidEntries.length === 0) {
    const hd = halideOf(nonAcid[0]);
    if (!hd || hd.isBare || hd.isAcid) return null;
    return cannot({
      reason_code: 'halate_needs_acidic_medium',
      reason: `${hInfo.name} oxidises ${HALIDE_NAMES[hd.formula]} only in acidic solution; add an acid such as H2SO4 or HCl, otherwise products cannot be predicted reliably.`,
      reaction_type: 'redox', rules: ['redox_halate_halide'],
    });
  }
  return null;
});

// Hypochlorite (ClO-) as an oxidiser
function hypochloriteOf(info) {
  if (isIonOf(info, 'ClO', -1)) return { isBare: true, cation: null };
  if (info && info.ionic && info.ionic.anion.formula === 'ClO' && info.ionic.anion.charge === -1) {
    if (STRONG_BASE_CATIONS.includes(info.ionic.cation.formula)) return { isBare: false, cation: info.ionic.cation };
  }
  return null;
}

function alkaliSaltOf(info, formula, charge) {
  const found = saltWithIon(info, formula, charge);
  if (!found) return null;
  return STRONG_BASE_CATIONS.includes(found.counter.formula) ? found : null;
}

rule('redox_hypochlorite_iodide', ({ reactants, conditions }) => {
  if (reactants.length < 2 || reactants.length > 3) return null;
  const hypo = reactants.find(r => hypochloriteOf(r));
  if (!hypo) return null;
  const iod = reactants.find(r => r !== hypo && (isIonOf(r, 'I', -1) || alkaliSaltOf(r, 'I', -1) || (r.acid && r.acid.formula === 'HI')));
  if (!iod) return null;
  const extras = reactants.filter(r => r !== hypo && r !== iod);
  if (extras.length > 1) return null;
  const extra = extras[0] || null;
  const hPlus = extra && extra.isHydrogenIon;
  const acid = extra ? acidOf(extra) : null;
  const water = extra && extra.isWater;
  if (extra && !hPlus && !acid && !water) return null;
  const hs = hypochloriteOf(hypo);
  const isIon = isIonOf(iod, 'I', -1);
  const iodSalt = alkaliSaltOf(iod, 'I', -1);
  const iodAcid = iod.acid && iod.acid.formula === 'HI';
  if (hs.isBare) {
    if (isIon) {
      if (hPlus || conditions.acidic) {
        const override = hPlus ? null : ['ClO^-', 'I^-', 'H^+'];
        return pred({
          products: ['Cl^-', 'I2', 'H2O'],
          reactants_override: override || undefined,
          reaction_type: 'redox', reaction_types: ['redox', 'oxidation_reduction'],
          confidence: 'high',
          explanation: 'In acidic solution hypochlorite oxidises iodide to iodine while being reduced to chloride.',
          rules: ['redox_hypochlorite_iodide'], conditions_text: conditions.text || 'acidic',
          product_states: { I2: 's', H2O: 'l' }, already_ionic: true,
        });
      }
      if (extra && !water && !conditions.acidic) return null;
      return pred({
        products: ['Cl^-', 'I2', 'OH^-'],
        reactants_override: ['ClO^-', 'I^-', 'H2O'],
        reaction_type: 'redox', reaction_types: ['redox', 'oxidation_reduction'],
        confidence: 'high',
        explanation: 'Hypochlorite oxidises iodide to iodine in water; in neutral or basic solution the reaction produces hydroxide ions.',
        rules: ['redox_hypochlorite_iodide'], conditions_text: conditions.text || '',
        product_states: { I2: 's' }, already_ionic: true,
      });
    }
    return null;
  }
  // Hypochlorite salt
  if (!iodSalt && !iodAcid) return null;
  const cat0 = hs.cation;
  if (acid && !acid.isProton) {
    if (iodAcid) {
      // e.g. NaClO + 2HI -> NaCl + I2 + H2O
      const salt = formatIonic(cat0, { formula: 'Cl', charge: -1, polyatomic: false });
      return pred({
        products: [salt, 'I2', 'H2O'],
        reaction_type: 'redox', reaction_types: ['redox', 'oxidation_reduction'],
        confidence: 'high',
        explanation: `Hypochlorite oxidises iodide (from ${acid.formula}) to iodine in acidic solution while being reduced to chloride.`,
        rules: ['redox_hypochlorite_iodide'], conditions_text: conditions.text || 'acidic',
        product_states: { [salt]: 'aq', I2: 's', H2O: 'l' }, aqueous: true, no_net_ionic: true,
      });
    }
    if (!iodSalt) return null;
    const cat1 = iodSalt.counter;
    const p0 = formatIonic(cat0, { formula: 'Cl', charge: -1, polyatomic: false });
    const p1 = formatIonic(cat1, acid.anion);
    const products = ['I2'];
    if (p0 === p1) products.push(p0); else { products.push(p0); products.push(p1); }
    products.push('H2O');
    const product_states = { I2: 's', H2O: 'l' };
    for (const p of [p0, p1]) product_states[p] = 'aq';
    return pred({
      products,
      reaction_type: 'redox', reaction_types: ['redox', 'oxidation_reduction'],
      confidence: 'high',
      explanation: `In acidic solution hypochlorite oxidises ${HALIDE_NAMES.I} to iodine while being reduced to chloride; ${acid.formula} supplies the acid.`,
      rules: ['redox_hypochlorite_iodide'], conditions_text: conditions.text || 'acidic',
      product_states, aqueous: true, no_net_ionic: true,
    });
  }
  if (conditions.acidic) return null;
  if (iodAcid) {
    const salt = formatIonic(cat0, { formula: 'Cl', charge: -1, polyatomic: false });
    return pred({
      products: [salt, 'I2', 'H2O'],
      reaction_type: 'redox', reaction_types: ['redox', 'oxidation_reduction'],
      confidence: 'high',
      explanation: 'Hypochlorite oxidises iodide (from HI) to iodine in acidic solution while being reduced to chloride.',
      rules: ['redox_hypochlorite_iodide'], conditions_text: conditions.text || 'acidic',
      product_states: { [salt]: 'aq', I2: 's', H2O: 'l' }, aqueous: true, no_net_ionic: true,
    });
  }
  if (!iodSalt) return null;
  const cat1 = iodSalt.counter;
  const p0 = formatIonic(cat0, { formula: 'Cl', charge: -1, polyatomic: false });
  const p1 = formatIonic(cat1, { formula: 'OH', charge: -1, polyatomic: true });
  const products = ['I2'];
  if (p0 === p1) products.push(p0); else { products.push(p0); products.push(p1); }
  const override = [hypo.formula, iod.formula, 'H2O'];
  const product_states = { I2: 's' };
  for (const p of [p0, p1]) product_states[p] = 'aq';
  return pred({
    products,
    reactants_override: override,
    reaction_type: 'redox', reaction_types: ['redox', 'oxidation_reduction'],
    confidence: 'high',
    explanation: `Hypochlorite oxidises ${HALIDE_NAMES.I} to iodine in neutral or basic solution, forming the chloride and hydroxide of the spectator cations.`,
    rules: ['redox_hypochlorite_iodide'], conditions_text: conditions.text || '',
    product_states, aqueous: true, no_net_ionic: true,
  });
});

rule('redox_hypochlorite_sulfite', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const hypo = reactants.find(r => hypochloriteOf(r));
  if (!hypo) return null;
  const other = reactants.find(r => r !== hypo);
  const hs = hypochloriteOf(hypo);
  const sulfiteIon = isIonOf(other, 'SO3', -2);
  const sulfiteSalt = alkaliSaltOf(other, 'SO3', -2);
  if (!sulfiteIon && !sulfiteSalt) return null;
  if (hs.isBare && sulfiteIon) {
    return pred({
      products: ['Cl^-', 'SO4^2-'],
      reaction_type: 'redox', reaction_types: ['redox', 'oxidation_reduction'],
      confidence: 'high',
      explanation: 'Hypochlorite oxidises sulfite to sulfate while being reduced to chloride; no H+ or H2O is needed because the oxygen transfer balances directly.',
      rules: ['redox_hypochlorite_sulfite'], conditions_text: conditions.text || '',
      product_states: { 'Cl^-': 'aq', 'SO4^2-': 'aq' }, already_ionic: true,
    });
  }
  if (hs.isBare || !sulfiteSalt) return null;
  const p0 = formatIonic(hs.cation, { formula: 'Cl', charge: -1, polyatomic: false });
  const p1 = formatIonic(sulfiteSalt.counter, { formula: 'SO4', charge: -2, polyatomic: true });
  const products = p0 === p1 ? [p0] : [p0, p1];
  const product_states = {};
  for (const p of products) product_states[p] = 'aq';
  return pred({
    products,
    reaction_type: 'redox', reaction_types: ['redox', 'oxidation_reduction'],
    confidence: 'high',
    explanation: 'Hypochlorite oxidises sulfite to sulfate while being reduced to chloride.',
    rules: ['redox_hypochlorite_sulfite'], conditions_text: conditions.text || '',
    product_states, aqueous: true, no_net_ionic: true,
  });
});

rule('redox_hypochlorite_nitrite', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const hypo = reactants.find(r => hypochloriteOf(r));
  if (!hypo) return null;
  const other = reactants.find(r => r !== hypo);
  const hs = hypochloriteOf(hypo);
  const nitriteIon = isIonOf(other, 'NO2', -1);
  const nitriteSalt = alkaliSaltOf(other, 'NO2', -1);
  if (!nitriteIon && !nitriteSalt) return null;
  if (hs.isBare && nitriteIon) {
    return pred({
      products: ['Cl^-', 'NO3^-'],
      reaction_type: 'redox', reaction_types: ['redox', 'oxidation_reduction'],
      confidence: 'high',
      explanation: 'Hypochlorite oxidises nitrite to nitrate while being reduced to chloride.',
      rules: ['redox_hypochlorite_nitrite'], conditions_text: conditions.text || '',
      product_states: { 'Cl^-': 'aq', 'NO3^-': 'aq' }, already_ionic: true,
    });
  }
  if (hs.isBare || !nitriteSalt) return null;
  const p0 = formatIonic(hs.cation, { formula: 'Cl', charge: -1, polyatomic: false });
  const p1 = formatIonic(nitriteSalt.counter, { formula: 'NO3', charge: -1, polyatomic: true });
  const products = p0 === p1 ? [p0] : [p0, p1];
  const product_states = {};
  for (const p of products) product_states[p] = 'aq';
  return pred({
    products,
    reaction_type: 'redox', reaction_types: ['redox', 'oxidation_reduction'],
    confidence: 'high',
    explanation: 'Hypochlorite oxidises nitrite to nitrate while being reduced to chloride.',
    rules: ['redox_hypochlorite_nitrite'], conditions_text: conditions.text || '',
    product_states, aqueous: true, no_net_ionic: true,
  });
});

rule('redox_hypochlorite_sulfide', ({ reactants, conditions }) => {
  if (reactants.length < 2 || reactants.length > 3) return null;
  const hypo = reactants.find(r => hypochloriteOf(r));
  if (!hypo) return null;
  const others = reactants.filter(r => r !== hypo);
  const sulfide = others.find(r => isIonOf(r, 'S', -2) || alkaliSaltOf(r, 'S', -2) || r.key === K.H2S);
  if (!sulfide) return null;
  const medium = others.filter(r => r !== sulfide);
  if (medium.length > 1) return null;
  const med = medium[0] || null;
  const hPlus = med && med.isHydrogenIon;
  const acid = med ? acidOf(med) : null;
  if (med && !hPlus && !acid && !med.isWater) return null;
  const hs = hypochloriteOf(hypo);
  const H2S = sulfide.key === K.H2S;
  if (H2S) {
    if (hs.isBare) {
      return pred({
        products: ['S', 'Cl^-', 'H2O'],
        reaction_type: 'redox', reaction_types: ['redox', 'oxidation_reduction'],
        confidence: 'high',
        explanation: 'Hypochlorite oxidises hydrogen sulfide to sulfur while being reduced to chloride.',
        rules: ['redox_hypochlorite_sulfide'], conditions_text: conditions.text || '',
        product_states: { S: 's', H2O: 'l' }, already_ionic: true,
      });
    }
    const salt = formatIonic(hs.cation, { formula: 'Cl', charge: -1, polyatomic: false });
    return pred({
      products: ['S', salt, 'H2O'],
      reaction_type: 'redox', reaction_types: ['redox', 'oxidation_reduction'],
      confidence: 'high',
      explanation: 'Hypochlorite oxidises hydrogen sulfide to sulfur while being reduced to chloride; the spectator cation forms its chloride and water is formed.',
      rules: ['redox_hypochlorite_sulfide'], conditions_text: conditions.text || '',
      product_states: { S: 's', [salt]: 'aq', H2O: 'l' }, aqueous: true, no_net_ionic: true,
    });
  }
  const sulfideIon = isIonOf(sulfide, 'S', -2);
  const sulfideSalt = alkaliSaltOf(sulfide, 'S', -2);
  if (hs.isBare && sulfideIon) {
    if (hPlus || conditions.acidic) {
      return pred({
        products: ['S', 'Cl^-', 'H2O'],
        reaction_type: 'redox', reaction_types: ['redox', 'oxidation_reduction'],
        confidence: 'high',
        explanation: 'In acidic solution hypochlorite oxidises sulfide to sulfur while being reduced to chloride.',
        rules: ['redox_hypochlorite_sulfide'], conditions_text: conditions.text || 'acidic',
        product_states: { S: 's', H2O: 'l' }, already_ionic: true,
      });
    }
    return pred({
      products: ['S', 'Cl^-', 'OH^-'],
      reactants_override: ['ClO^-', 'S^2-', 'H2O'],
      reaction_type: 'redox', reaction_types: ['redox', 'oxidation_reduction'],
      confidence: 'high',
      explanation: 'Hypochlorite oxidises sulfide to sulfur in neutral or basic solution, producing chloride and hydroxide.',
      rules: ['redox_hypochlorite_sulfide'], conditions_text: conditions.text || '',
      product_states: { S: 's' }, already_ionic: true,
    });
  }
  if (hs.isBare || !sulfideSalt) return null;
  const cat0 = hs.cation;
  const cat1 = sulfideSalt.counter;
  if (acid && !acid.isProton) {
    const p0 = formatIonic(cat0, { formula: 'Cl', charge: -1, polyatomic: false });
    const p1 = formatIonic(cat1, acid.anion);
    const products = ['S'];
    if (p0 === p1) products.push(p0); else { products.push(p0); products.push(p1); }
    products.push('H2O');
    const product_states = { S: 's', H2O: 'l' };
    for (const p of [p0, p1]) product_states[p] = 'aq';
    return pred({
      products,
      reaction_type: 'redox', reaction_types: ['redox', 'oxidation_reduction'],
      confidence: 'high',
      explanation: `In acidic solution hypochlorite oxidises sulfide to sulfur while being reduced to chloride; ${acid.formula} supplies the acid.`,
      rules: ['redox_hypochlorite_sulfide'], conditions_text: conditions.text || 'acidic',
      product_states, aqueous: true, no_net_ionic: true,
    });
  }
  if (conditions.acidic) return null;
  const p0 = formatIonic(cat0, { formula: 'Cl', charge: -1, polyatomic: false });
  const p1 = formatIonic(cat1, { formula: 'OH', charge: -1, polyatomic: true });
  const products = ['S'];
  if (p0 === p1) products.push(p0); else { products.push(p0); products.push(p1); }
  const override = [hypo.formula, sulfide.formula, 'H2O'];
  const product_states = { S: 's' };
  for (const p of [p0, p1]) product_states[p] = 'aq';
  return pred({
    products,
    reactants_override: override,
    reaction_type: 'redox', reaction_types: ['redox', 'oxidation_reduction'],
    confidence: 'high',
    explanation: 'Hypochlorite oxidises sulfide to sulfur in neutral or basic solution, forming the chloride and hydroxide of the spectator cations.',
    rules: ['redox_hypochlorite_sulfide'], conditions_text: conditions.text || '',
    product_states, aqueous: true, no_net_ionic: true,
  });
});

rule('redox_hypochlorite_iron2', ({ reactants, conditions }) => {
  if (reactants.length < 2 || reactants.length > 3) return null;
  const hypo = reactants.find(r => isIonOf(r, 'ClO', -1));
  if (!hypo) return null;
  const fe = reactants.find(r => r !== hypo && isIonOf(r, 'Fe', 2));
  if (!fe) return null;
  const others = reactants.filter(r => r !== hypo && r !== fe);
  if (others.length > 1) return null;
  const extra = others[0] || null;
  if (extra && !extra.isHydrogenIon && !extra.isWater) return null;
  const acidic = !!(extra && extra.isHydrogenIon) || conditions.acidic;
  if (acidic) {
    return pred({
      products: ['Fe^3+', 'Cl^-', 'H2O'],
      reactants_override: (extra && extra.isHydrogenIon) ? undefined : ['ClO^-', 'Fe^2+', 'H^+'],
      reaction_type: 'redox', reaction_types: ['redox', 'oxidation_reduction'],
      confidence: 'high',
      explanation: 'In acidic solution hypochlorite oxidises iron(II) to iron(III) while being reduced to chloride.',
      rules: ['redox_hypochlorite_iron2'], conditions_text: conditions.text || 'acidic',
      product_states: { H2O: 'l' }, already_ionic: true,
      notes: (extra && extra.isHydrogenIon) ? [] : ['No H+ was supplied; an acidic medium is assumed and H+ is added on the left.'],
    });
  }
  return pred({
    products: ['Fe^3+', 'Cl^-', 'OH^-'],
    reactants_override: ['ClO^-', 'Fe^2+', 'H2O'],
    reaction_type: 'redox', reaction_types: ['redox', 'oxidation_reduction'],
    confidence: 'high',
    explanation: 'In neutral or basic solution hypochlorite oxidises iron(II) to iron(III), forming chloride and hydroxide.',
    rules: ['redox_hypochlorite_iron2'], conditions_text: conditions.text || '',
    already_ionic: true,
  });
});

rule('redox_aluminium_alkali', ({ reactants, conditions }) => {
  if (reactants.length < 2 || reactants.length > 3) return null;
  const aluminium = reactants.find(r => r.singleElement && r.elementSymbol === 'Al');
  if (!aluminium) return null;
  const base = reactants.find(r => r !== aluminium && r.base && !r.base.molecular && STRONG_BASE_CATIONS.includes(r.base.cation.formula));
  if (!base) return null;
  const others = reactants.filter(r => r !== aluminium && r !== base);
  if (others.some(r => !r.isWater)) return null;
  const cat = base.base.cation;
  const aluminate = formatIonic(cat, { formula: '[Al(OH)4]', charge: -1, polyatomic: true });
  const override = [aluminium.formula, base.formula, 'H2O'];
  return pred({
    products: [aluminate, 'H2'],
    reactants_override: override,
    reaction_type: 'redox', reaction_types: ['redox', 'oxidation_reduction'],
    confidence: 'high',
    explanation: `Aluminium dissolves in aqueous ${base.formula} to give the tetrahydroxoaluminate ${aluminate} and hydrogen gas.`,
    rules: ['redox_aluminium_alkali'], conditions_text: conditions.text || '',
    product_states: { [aluminate]: 'aq', H2: 'g' }, aqueous: true, no_net_ionic: true,
  });
});

// Thiosulfate and iodine (iodometry)
rule('redox_iodine_thiosulfate', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const iodine = reactants.find(r => r.isHalogen2 && formulaFromElements(r.elements) === 'I2');
  if (!iodine) return null;
  const thio = reactants.find(r => r !== iodine && (isIonOf(r, 'S2O3', -2) || saltWithIon(r, 'S2O3', -2)));
  if (!thio) return null;
  if (isIonOf(thio, 'S2O3', -2)) {
    return pred({
      products: ['I^-', 'S4O6^2-'],
      reaction_type: 'redox', reaction_types: ['redox', 'oxidation_reduction'],
      confidence: 'high',
      explanation: 'Iodine oxidises thiosulfate to tetrathionate and is reduced to iodide; this is the reaction used in iodometric titrations.',
      rules: ['redox_iodine_thiosulfate'], conditions_text: conditions.text || '',
      product_states: { 'I^-': 'aq', 'S4O6^2-': 'aq' }, already_ionic: true,
    });
  }
  const cat = thio.ionic.cation;
  const iodide = formatIonic(cat, { formula: 'I', charge: -1, polyatomic: false });
  const tetrathionate = formatIonic(cat, { formula: 'S4O6', charge: -2, polyatomic: true });
  return pred({
    products: [iodide, tetrathionate],
    reaction_type: 'redox', reaction_types: ['redox', 'oxidation_reduction'],
    confidence: 'high',
    explanation: 'Iodine oxidises thiosulfate to tetrathionate and is reduced to iodide; this is the reaction used in iodometric titrations.',
    rules: ['redox_iodine_thiosulfate'], conditions_text: conditions.text || '',
    product_states: { [iodide]: 'aq', [tetrathionate]: 'aq' }, aqueous: true, no_net_ionic: true,
  });
});

rule('redox_thiosulfate_acid', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const thio = reactants.find(r => isIonOf(r, 'S2O3', -2) || saltWithIon(r, 'S2O3', -2));
  if (!thio) return null;
  const other = reactants.find(r => r !== thio);
  if (isIonOf(thio, 'S2O3', -2)) {
    if (other.isHydrogenIon) {
      return pred({
        products: ['S', 'SO2', 'H2O'],
        reaction_type: 'redox', reaction_types: ['redox', 'disproportionation'],
        confidence: 'high',
        explanation: 'Thiosulfate disproportionates in acid to sulfur, sulfur dioxide and water.',
        rules: ['redox_thiosulfate_acid'], conditions_text: conditions.text || 'acidic',
        product_states: { S: 's', SO2: 'g', H2O: 'l' }, already_ionic: true,
      });
    }
    return null;
  }
  const ac = acidOf(other);
  if (!ac || ac.isProton) return null;
  const cat = thio.ionic.cation;
  const salt = formatIonic(cat, ac.anion);
  return pred({
    products: [salt, 'S', 'SO2', 'H2O'],
    reaction_type: 'redox', reaction_types: ['redox', 'disproportionation', 'gas_evolution'],
    confidence: 'high',
    explanation: 'Thiosulfuric acid is unstable: thiosulfate disproportionates in acid to sulfur, sulfur dioxide and water, leaving the spectator salt in solution.',
    rules: ['redox_thiosulfate_acid'], conditions_text: conditions.text || '',
    product_states: { [salt]: 'aq', S: 's', SO2: 'g', H2O: 'l' }, aqueous: true, no_net_ionic: true,
  });
});

rule('redox_fe3_iodide', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const fe3 = reactants.find(r => isIonOf(r, 'Fe', 3) || saltWithIon(r, 'Fe', 3));
  if (!fe3) return null;
  const iod = reactants.find(r => r !== fe3 && (isIonOf(r, 'I', -1) || saltWithIon(r, 'I', -1) || (r.acid && r.acid.formula === 'HI')));
  if (!iod) return null;
  const feIon = isIonOf(fe3, 'Fe', 3);
  const iodIon = isIonOf(iod, 'I', -1);
  const base = {
    reaction_type: 'redox', reaction_types: ['redox', 'oxidation_reduction'],
    confidence: 'high',
    explanation: 'Iron(III) oxidises iodide to iodine and is reduced to iron(II); the reaction is used for the iodometric determination of iron(III).',
    rules: ['redox_fe3_iodide'], conditions_text: conditions.text || '',
    product_states: { I2: 's' },
  };
  if (feIon && iodIon) {
    return pred({ ...base, products: ['Fe^2+', 'I2'], already_ionic: true });
  }
  if (feIon) {
    const iodSalt = saltWithIon(iod, 'I', -1);
    if (!iodSalt) return null;
    return pred({ ...base, products: ['Fe^2+', ionText(iodSalt.counter.formula, iodSalt.counter.charge), 'I2'], already_ionic: true });
  }
  const feSalt = saltWithIon(fe3, 'Fe', 3);
  if (!feSalt) return null;
  const an = feSalt.counter;
  const fe2 = formatIonic({ formula: 'Fe', charge: 2, polyatomic: false }, an);
  if (iodIon) {
    return pred({ ...base, products: [fe2, ionText(an.formula, an.charge), 'I2'], already_ionic: true });
  }
  if (iod.acid && iod.acid.formula === 'HI') {
    const hSalt = formatIonic(H_ION, an);
    return pred({ ...base, products: [fe2, hSalt, 'I2'], aqueous: true, no_net_ionic: true, product_states: { I2: 's', [fe2]: 'aq', [hSalt]: 'aq' } });
  }
  const iodSalt = saltWithIon(iod, 'I', -1);
  if (!iodSalt) return null;
  const catSalt = formatIonic(iodSalt.counter, an);
  return pred({ ...base, products: [fe2, catSalt, 'I2'], aqueous: true, no_net_ionic: true, product_states: { I2: 's', [fe2]: 'aq', [catSalt]: 'aq' } });
});

rule('redox_fe3_copper', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const fe3 = reactants.find(r => isIonOf(r, 'Fe', 3) || saltWithIon(r, 'Fe', 3));
  if (!fe3) return null;
  const cu = reactants.find(r => r !== fe3 && r.singleElement && r.elementSymbol === 'Cu' && r.totalAtoms === 1);
  if (!cu) return null;
  const base = {
    reaction_type: 'redox', reaction_types: ['redox', 'oxidation_reduction'],
    confidence: 'high',
    explanation: 'Iron(III) oxidises copper metal to copper(II) while being reduced to iron(II); this is the basis of copper etching with iron(III) chloride.',
    rules: ['redox_fe3_copper'], conditions_text: conditions.text || '',
  };
  if (isIonOf(fe3, 'Fe', 3)) {
    return pred({ ...base, products: ['Fe^2+', 'Cu^2+'], already_ionic: true, product_states: { 'Cu^2+': 'aq', 'Fe^2+': 'aq' } });
  }
  const feSalt = saltWithIon(fe3, 'Fe', 3);
  if (!feSalt) return null;
  const an = feSalt.counter;
  const fe2 = formatIonic({ formula: 'Fe', charge: 2, polyatomic: false }, an);
  const cu2 = formatIonic({ formula: 'Cu', charge: 2, polyatomic: false }, an);
  return pred({ ...base, products: [fe2, cu2], aqueous: true, no_net_ionic: true, product_states: { [fe2]: 'aq', [cu2]: 'aq' } });
});

rule('redox_cu2_iodide', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const cu2 = reactants.find(r => isIonOf(r, 'Cu', 2) || saltWithIon(r, 'Cu', 2));
  if (!cu2) return null;
  const iod = reactants.find(r => r !== cu2 && (isIonOf(r, 'I', -1) || saltWithIon(r, 'I', -1) || (r.acid && r.acid.formula === 'HI')));
  if (!iod) return null;
  const base = {
    reaction_type: 'redox', reaction_types: ['redox', 'oxidation_reduction', 'precipitation'],
    confidence: 'high',
    explanation: 'Copper(II) oxidises iodide to iodine and is reduced to insoluble copper(I) iodide; this reaction is used for the iodometric determination of copper.',
    rules: ['redox_cu2_iodide'], conditions_text: conditions.text || '',
    product_states: { CuI: 's', I2: 's' },
  };
  const cuIon = isIonOf(cu2, 'Cu', 2);
  const iodIon = isIonOf(iod, 'I', -1);
  if (cuIon && iodIon) return pred({ ...base, products: ['CuI', 'I2'], already_ionic: true });
  if (cuIon) {
    const iodSalt = saltWithIon(iod, 'I', -1);
    if (!iodSalt) return null;
    return pred({ ...base, products: ['CuI', 'I2', ionText(iodSalt.counter.formula, iodSalt.counter.charge)], already_ionic: true });
  }
  const cuSalt = saltWithIon(cu2, 'Cu', 2);
  if (!cuSalt) return null;
  const an = cuSalt.counter;
  if (iodIon) {
    return pred({ ...base, products: ['CuI', 'I2', ionText(an.formula, an.charge)], already_ionic: true });
  }
  if (iod.acid && iod.acid.formula === 'HI') {
    const hSalt = formatIonic(H_ION, an);
    return pred({ ...base, products: ['CuI', 'I2', hSalt], aqueous: true, no_net_ionic: true, product_states: { CuI: 's', I2: 's', [hSalt]: 'aq' } });
  }
  const iodSalt = saltWithIon(iod, 'I', -1);
  if (!iodSalt) return null;
  const catSalt = formatIonic(iodSalt.counter, an);
  return pred({ ...base, products: ['CuI', 'I2', catSalt], aqueous: true, no_net_ionic: true, product_states: { CuI: 's', I2: 's', [catSalt]: 'aq' } });
});

rule('redox_fe3_h2s', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const fe3 = reactants.find(r => isIonOf(r, 'Fe', 3) || saltWithIon(r, 'Fe', 3));
  if (!fe3) return null;
  const h2s = reactants.find(r => r !== fe3 && r.key === K.H2S);
  if (!h2s) return null;
  const base = {
    reaction_type: 'redox', reaction_types: ['redox', 'oxidation_reduction'],
    confidence: 'high',
    explanation: 'Iron(III) oxidises hydrogen sulfide to sulfur and is reduced to iron(II).',
    rules: ['redox_fe3_h2s'], conditions_text: conditions.text || '',
    product_states: { S: 's' },
  };
  if (isIonOf(fe3, 'Fe', 3)) {
    return pred({ ...base, products: ['Fe^2+', 'S', 'H^+'], already_ionic: true });
  }
  const feSalt = saltWithIon(fe3, 'Fe', 3);
  if (!feSalt) return null;
  const an = feSalt.counter;
  const fe2 = formatIonic({ formula: 'Fe', charge: 2, polyatomic: false }, an);
  const acid = formatIonic(H_ION, an);
  return pred({ ...base, products: [fe2, 'S', acid], aqueous: true, no_net_ionic: true, product_states: { S: 's', [fe2]: 'aq', [acid]: 'aq' } });
});

rule('redox_halogen_sulfide', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const halogen = reactants.find(r => r.isHalogen2 && ['Cl2', 'Br2', 'I2'].includes(formulaFromElements(r.elements)));
  if (!halogen) return null;
  const other = reactants.find(r => r !== halogen);
  const X = formulaFromElements(halogen.elements);
  const symbol = X.replace(/\d+$/, '');
  const halogenName = HALOGEN_ELEMENT_NAMES[symbol];
  const confidence = X === 'I2' ? 'medium' : 'high';
  if (other.key === K.H2S) {
    const hx = symbol === 'Cl' ? 'HCl' : (symbol === 'Br' ? 'HBr' : 'HI');
    return pred({
      products: ['S', hx],
      reaction_type: 'redox', reaction_types: ['redox', 'oxidation_reduction'],
      confidence,
      explanation: `${halogenName[0].toUpperCase() + halogenName.slice(1)} oxidises hydrogen sulfide to sulfur and forms the hydrogen halide ${hx}.`,
      rules: ['redox_halogen_sulfide'], conditions_text: conditions.text || '',
      product_states: { S: 's', [hx]: 'g' }, aqueous: true, no_net_ionic: true,
    });
  }
  const sulfideIon = isIonOf(other, 'S', -2);
  const sulfideSalt = saltWithIon(other, 'S', -2);
  if (sulfideIon) {
    return pred({
      products: ['S', ionText(symbol, -1)],
      reaction_type: 'redox', reaction_types: ['redox', 'oxidation_reduction'],
      confidence,
      explanation: `${halogenName[0].toUpperCase() + halogenName.slice(1)} oxidises sulfide to sulfur and forms the halide ion.`,
      rules: ['redox_halogen_sulfide'], conditions_text: conditions.text || '',
      product_states: { S: 's' }, already_ionic: true,
    });
  }
  if (!sulfideSalt) return null;
  const salt = formatIonic(sulfideSalt.counter, { formula: symbol, charge: -1, polyatomic: false });
  return pred({
    products: ['S', salt],
    reaction_type: 'redox', reaction_types: ['redox', 'oxidation_reduction'],
    confidence,
    explanation: `${halogenName[0].toUpperCase() + halogenName.slice(1)} oxidises the sulfide to sulfur and forms ${salt}.`,
    rules: ['redox_halogen_sulfide'], conditions_text: conditions.text || '',
    product_states: { S: 's', [salt]: 'aq' }, aqueous: true, no_net_ionic: true,
  });
});

rule('redox_chlorine_h2o2', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const halogen = reactants.find(r => r.isHalogen2 && ['Cl2', 'Br2'].includes(formulaFromElements(r.elements)));
  if (!halogen) return null;
  const peroxide = reactants.find(r => r !== halogen && r.isH2O2);
  if (!peroxide) return null;
  const X = formulaFromElements(halogen.elements);
  const symbol = X.replace(/\d+$/, '');
  const hx = symbol === 'Cl' ? 'HCl' : 'HBr';
  return pred({
    products: [hx, 'O2'],
    reaction_type: 'redox', reaction_types: ['redox', 'oxidation_reduction'],
    confidence: 'high',
    explanation: `Hydrogen peroxide is oxidised to oxygen while ${HALOGEN_ELEMENT_NAMES[symbol]} is reduced to the hydrogen halide ${hx}.`,
    rules: ['redox_chlorine_h2o2'], conditions_text: conditions.text || '',
    product_states: { O2: 'g', [hx]: 'aq' }, aqueous: true, no_net_ionic: true,
  });
});

rule('redox_so2_halogen_water', ({ reactants, conditions }) => {
  if (reactants.length !== 3) return null;
  const so2 = reactants.find(r => r.isSO2);
  const halogen = reactants.find(r => r.isHalogen2 && ['Cl2', 'Br2'].includes(formulaFromElements(r.elements)));
  const water = reactants.find(r => r.isWater);
  if (!so2 || !halogen || !water) return null;
  const symbol = formulaFromElements(halogen.elements).replace(/\d+$/, '');
  const hx = symbol === 'Cl' ? 'HCl' : 'HBr';
  return pred({
    products: ['H2SO4', hx],
    reaction_type: 'redox', reaction_types: ['redox', 'oxidation_reduction'],
    confidence: 'high',
    explanation: `Sulfur dioxide is oxidised by ${HALOGEN_ELEMENT_NAMES[symbol]} water to sulfuric acid and ${hx}.`,
    rules: ['redox_so2_halogen_water'], conditions_text: conditions.text || '',
    product_states: { H2SO4: 'aq', [hx]: 'aq' }, aqueous: true, no_net_ionic: true,
  });
});

rule('redox_mno2_hx', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const mno2 = reactants.find(r => neutralKey(r, 'MnO2'));
  if (!mno2) return null;
  const sulfuric = reactants.find(r => r !== mno2 && r.acid && r.acid.formula === 'H2SO4');
  if (sulfuric) {
    const mnso4 = formatIonic({ formula: 'Mn', charge: 2, polyatomic: false, element: 'Mn', name: 'Manganese' }, { formula: 'SO4', charge: -2, polyatomic: true });
    return pred({
      products: [mnso4, 'O2', 'H2O'],
      reaction_type: 'redox', reaction_types: ['redox', 'oxidation_reduction', 'gas_evolution'],
      confidence: 'high',
      explanation: 'Concentrated sulfuric acid oxidises manganese(IV) oxide to oxygen while manganese is reduced to manganese(II) sulfate.',
      rules: ['redox_mno2_hx'], conditions_text: conditions.text || 'concentrated H2SO4, heat',
      product_states: { O2: 'g', H2O: 'l' }, aqueous: true, no_net_ionic: true,
    });
  }
  const acidInfo = reactants.find(r => r !== mno2 && r.acid && ['HCl', 'HBr', 'HI'].includes(r.acid.formula));
  if (!acidInfo) return null;
  const ac = acidOf(acidInfo);
  const symbol = ac.halogen;
  const mn = { formula: 'Mn', charge: 2, polyatomic: false, element: 'Mn', name: 'Manganese' };
  const mnx2 = formatIonic(mn, { formula: symbol, charge: -1, polyatomic: false });
  const x2 = `${symbol}2`;
  const halogenName = HALOGEN_ELEMENT_NAMES[symbol];
  const hxName = `hydrogen ${HALIDE_NAMES[symbol]}`;
  return pred({
    products: [mnx2, x2, 'H2O'],
    reaction_type: 'redox', reaction_types: ['redox', 'oxidation_reduction', 'gas_evolution'],
    confidence: 'high',
    explanation: `Manganese(IV) oxide oxidises concentrated ${ac.formula} to ${halogenName} and is reduced to manganese(II) ${HALIDE_NAMES[symbol]}; this is the laboratory preparation of ${halogenName}.`,
    rules: ['redox_mno2_hx'], conditions_text: conditions.text || 'concentrated acid, heat',
    product_states: { [x2]: HALOGEN_STATES[x2], H2O: 'l' }, aqueous: true, no_net_ionic: true,
  });
});

rule('redox_sulfur_alkali', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const sulfur = reactants.find(r => r.singleElement && r.elementSymbol === 'S' && r.totalAtoms === 1);
  if (!sulfur) return null;
  const base = reactants.find(r => r !== sulfur && r.base && !r.base.molecular && STRONG_BASE_CATIONS.includes(r.base.cation.formula));
  if (!base) return null;
  const cat = base.base.cation;
  const sulfide = formatIonic(cat, { formula: 'S', charge: -2, polyatomic: false });
  const sulfite = formatIonic(cat, { formula: 'SO3', charge: -2, polyatomic: true });
  const hot = conditions.hot || conditions.concentrated;
  return pred({
    products: [sulfide, sulfite, 'H2O'],
    reaction_type: 'redox', reaction_types: ['redox', 'disproportionation'],
    confidence: hot ? 'high' : 'medium',
    explanation: 'Sulfur disproportionates in hot concentrated alkali to the sulfide and the sulfite.',
    rules: ['redox_sulfur_alkali'], conditions_text: conditions.text || 'hot, concentrated',
    product_states: { [sulfide]: 'aq', [sulfite]: 'aq', H2O: 'l' }, aqueous: true, no_net_ionic: true,
  });
});

rule('redox_phosphorus_alkali', ({ reactants, conditions }) => {
  if (reactants.length < 2 || reactants.length > 3) return null;
  const phosphorus = reactants.find(r => r.singleElement && r.elementSymbol === 'P');
  if (!phosphorus) return null;
  const base = reactants.find(r => r !== phosphorus && r.base && !r.base.molecular && STRONG_BASE_CATIONS.includes(r.base.cation.formula));
  if (!base) return null;
  const others = reactants.filter(r => r !== phosphorus && r !== base);
  if (others.some(r => !r.isWater)) return null;
  if (others.length > 1) return null;
  const cat = base.base.cation;
  const hypophosphite = formatIonic(cat, { formula: 'H2PO2', charge: -1, polyatomic: true });
  const override = [phosphorus.formula, base.formula, 'H2O'];
  return pred({
    products: ['PH3', hypophosphite],
    reactants_override: override,
    reaction_type: 'redox', reaction_types: ['redox', 'disproportionation'],
    confidence: 'high',
    explanation: 'White phosphorus disproportionates in hot alkali to phosphine and the hypophosphite.',
    rules: ['redox_phosphorus_alkali'], conditions_text: conditions.text || 'heat',
    product_states: { PH3: 'g', [hypophosphite]: 'aq' }, aqueous: true, no_net_ionic: true,
  });
});

rule('redox_h2s_so2', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const h2s = reactants.find(r => r.key === K.H2S);
  const so2 = reactants.find(r => r !== h2s && r.isSO2);
  if (!h2s || !so2) return null;
  return pred({
    products: ['S', 'H2O'],
    reaction_type: 'redox', reaction_types: ['redox', 'comproportionation'],
    confidence: 'high',
    explanation: 'Hydrogen sulfide reduces sulfur dioxide to elemental sulfur and water (Claus reaction); two sulfur atoms at -2 and +4 meet at elemental sulfur.',
    rules: ['redox_h2s_so2'], conditions_text: conditions.text || '',
    product_states: { S: 's', H2O: 'l' },
  });
});

rule('redox_chromate_dichromate', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const chromateIon = reactants.find(r => isIonOf(r, 'CrO4', -2));
  const dichromateIon = reactants.find(r => isIonOf(r, 'Cr2O7', -2));
  const chromateSalt = reactants.find(r => saltWithIon(r, 'CrO4', -2));
  const dichromateSalt = reactants.find(r => saltWithIon(r, 'Cr2O7', -2));
  const acidInfo = reactants.find(r => acidOf(r) && !acidOf(r).isProton);
  const hPlus = reactants.find(r => r.isHydrogenIon);
  const baseInfo = reactants.find(r => r.base && !r.base.molecular && STRONG_BASE_CATIONS.includes(r.base.cation.formula));
  if (chromateIon && hPlus && reactants.length === 2) {
    return pred({
      products: ['Cr2O7^2-', 'H2O'],
      reaction_type: 'acid_base', reaction_types: ['acid_base', 'equilibrium'],
      confidence: 'high',
      explanation: 'Acid converts yellow chromate (CrO4^2-) to orange dichromate (Cr2O7^2-); the equilibrium reverses when base is added.',
      rules: ['redox_chromate_dichromate'], conditions_text: conditions.text || '',
      product_states: { H2O: 'l' }, already_ionic: true, arrow_kind: 'equilibrium',
    });
  }
  if (dichromateIon && reactants.some(r => r.isHydroxideIon) && reactants.length === 2) {
    return pred({
      products: ['CrO4^2-', 'H2O'],
      reaction_type: 'acid_base', reaction_types: ['acid_base'],
      confidence: 'high',
      explanation: 'Base converts orange dichromate (Cr2O7^2-) back to yellow chromate (CrO4^2-).',
      rules: ['redox_chromate_dichromate'], conditions_text: conditions.text || '',
      product_states: { H2O: 'l' }, already_ionic: true,
    });
  }
  if (chromateSalt && acidInfo && reactants.length === 2) {
    const sol = saltWithIon(chromateSalt, 'CrO4', -2);
    const ac = acidOf(acidInfo);
    const dichromate = formatIonic(sol.counter, { formula: 'Cr2O7', charge: -2, polyatomic: true });
    const bySalt = formatIonic(sol.counter, ac.anion);
    return pred({
      products: [dichromate, bySalt, 'H2O'],
      reaction_type: 'acid_base', reaction_types: ['acid_base', 'equilibrium'],
      confidence: 'high',
      explanation: 'Acid converts yellow chromate (CrO4^2-) to orange dichromate (Cr2O7^2-); the equilibrium reverses when base is added.',
      rules: ['redox_chromate_dichromate'], conditions_text: conditions.text || '',
      product_states: { [dichromate]: 'aq', [bySalt]: 'aq', H2O: 'l' },
      aqueous: true, no_net_ionic: true, arrow_kind: 'equilibrium',
    });
  }
  if (dichromateSalt && baseInfo && reactants.length === 2) {
    const sol = saltWithIon(dichromateSalt, 'Cr2O7', -2);
    const cat0 = sol.counter;
    const cat1 = baseInfo.base.cation;
    const c0 = formatIonic(cat0, { formula: 'CrO4', charge: -2, polyatomic: true });
    const c1 = formatIonic(cat1, { formula: 'CrO4', charge: -2, polyatomic: true });
    const products = c0 === c1 ? [c0, 'H2O'] : [c0, c1, 'H2O'];
    const product_states = { H2O: 'l' };
    for (const p of products) if (p !== 'H2O') product_states[p] = 'aq';
    return pred({
      products,
      reaction_type: 'acid_base', reaction_types: ['acid_base'],
      confidence: 'high',
      explanation: 'Base converts orange dichromate (Cr2O7^2-) back to yellow chromate (CrO4^2-).',
      rules: ['redox_chromate_dichromate'], conditions_text: conditions.text || '',
      product_states, aqueous: true, no_net_ionic: true,
    });
  }
  return null;
});

// ===========================================================================
// Coordination (complex-ion) rules
// ===========================================================================
const AMMINE_METALS = [
  { element: 'Cu', charge: 2, ligands: 4, complex: '[Cu(NH3)4]', label: 'copper(II)', ionName: 'tetraamminecopper(II)', color: 'deep-blue' },
  { element: 'Zn', charge: 2, ligands: 4, complex: '[Zn(NH3)4]', label: 'zinc(II)', ionName: 'tetraamminezinc(II)', color: 'colourless' },
  { element: 'Ni', charge: 2, ligands: 6, complex: '[Ni(NH3)6]', label: 'nickel(II)', ionName: 'hexaamminenickel(II)', color: 'blue-violet' },
  { element: 'Ag', charge: 1, ligands: 2, complex: '[Ag(NH3)2]', label: 'silver(I)', ionName: 'diamminesilver(I)', color: 'colourless' },
];

rule('complex_ammine', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const nh3 = reactants.find(r => r.isNH3);
  if (!nh3) return null;
  const metal = reactants.find(r => r !== nh3);
  let def = null;
  let saltAnion = null;
  let bare = false;
  for (const cand of AMMINE_METALS) {
    if (isIonOf(metal, cand.element, cand.charge)) { def = cand; bare = true; break; }
    const found = saltWithIon(metal, cand.element, cand.charge);
    if (found) { def = cand; saltAnion = found.counter; break; }
  }
  if (!def) return null;
  if (saltAnion && def.element === 'Ag' && ['I', 'S', 'CN', 'SCN'].includes(saltAnion.formula)) return null;
  let products;
  let product_states = {};
  let explanation;
  let confidence = 'high';
  let aqueous = false;
  let already_ionic = false;
  if (bare) {
    products = [ionText(def.complex, def.charge)];
    explanation = `In excess aqueous ammonia ${def.label} ions are complexed by ${def.ligands} ammonia ligands to form the ${def.color} ${def.ionName} ion ${products[0]}.`;
    aqueous = true;
    already_ionic = true;
    product_states = { [products[0]]: 'aq' };
  } else {
    products = [formatIonic({ formula: def.complex, charge: def.charge, polyatomic: true }, saltAnion)];
    if (def.element === 'Ag' && saltAnion.formula === 'Br') confidence = 'medium';
    explanation = `In excess aqueous ammonia ${def.label} salts form the ${def.color} ${def.ionName} complex; ${metal.formula} dissolves to give ${products[0]}.`;
    product_states = { [products[0]]: 'aq' };
  }
  const notes = [];
  if (def.element === 'Cu') notes.push('With a small amount of ammonia, copper(II) hydroxide precipitates first; the tetraammine complex forms in excess ammonia.');
  if (def.element === 'Ag' && saltAnion && saltAnion.formula === 'Br') notes.push('Silver bromide dissolves only in concentrated ammonia; silver iodide is insoluble in ammonia.');
  if (def.element === 'Ag' && saltAnion && saltAnion.formula === 'Cl') notes.push('Silver chloride dissolves readily in dilute aqueous ammonia.');
  return pred({
    products,
    reaction_type: 'complexation', reaction_types: ['complexation', 'coordination'],
    confidence, explanation,
    rules: ['complex_ammine'], conditions_text: conditions.text || 'excess NH3',
    product_states, notes,
    ...(bare ? { already_ionic: true, no_net_ionic: true } : { aqueous: true, no_net_ionic: true }),
  });
});

rule('complex_amphoteric_hydroxide', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const base = reactants.find(r => r.base && !r.base.molecular && STRONG_BASE_CATIONS.includes(r.base.cation.formula));
  if (!base) return null;
  const other = reactants.find(r => r !== base);
  let complexFormula, ionName, charge;
  if (exactElements(other, { Al: 1, O: 3, H: 3 }) && other.charge === 0) {
    complexFormula = '[Al(OH)4]'; ionName = 'tetrahydroxoaluminate'; charge = -1;
  } else if (exactElements(other, { Zn: 1, O: 2, H: 2 }) && other.charge === 0) {
    complexFormula = '[Zn(OH)4]'; ionName = 'tetrahydroxozincate'; charge = -2;
  } else if (exactElements(other, { Pb: 1, O: 2, H: 2 }) && other.charge === 0) {
    complexFormula = '[Pb(OH)4]'; ionName = 'tetrahydroxoplumbate(II)'; charge = -2;
  } else {
    return null;
  }
  const cat = base.base.cation;
  const product = formatIonic(cat, { formula: complexFormula, charge, polyatomic: true });
  const label = exactElements(other, { Al: 1, O: 3, H: 3 }) ? 'Aluminium hydroxide' : (exactElements(other, { Zn: 1, O: 2, H: 2 }) ? 'Zinc hydroxide' : 'Lead(II) hydroxide');
  return pred({
    products: [product],
    reaction_type: 'complexation', reaction_types: ['complexation', 'coordination', 'acid_base'],
    confidence: 'high',
    explanation: `${label} is amphoteric: it dissolves in ${base.formula} to form the ${ionName} complex as ${product}.`,
    rules: ['complex_amphoteric_hydroxide'], conditions_text: conditions.text || '',
    product_states: { [product]: 'aq' }, aqueous: true, no_net_ionic: true,
  });
});

rule('complex_thiocyanate_iron', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const fe3 = reactants.find(r => isIonOf(r, 'Fe', 3) || saltWithIon(r, 'Fe', 3));
  if (!fe3) return null;
  const scn = reactants.find(r => r !== fe3 && (isIonOf(r, 'SCN', -1) || saltWithIon(r, 'SCN', -1)));
  if (!scn) return null;
  const feIon = isIonOf(fe3, 'Fe', 3);
  const scnIon = isIonOf(scn, 'SCN', -1);
  const feSalt = feIon ? null : saltWithIon(fe3, 'Fe', 3);
  const scnSalt = scnIon ? null : saltWithIon(scn, 'SCN', -1);
  const base = {
    reaction_type: 'complexation', reaction_types: ['complexation', 'coordination'],
    confidence: 'high',
    explanation: 'Thiocyanate is a ligand for iron(III): the blood-red thiocyanatoiron(III) complex forms; the ionic equation is Fe^3+ + SCN^- → [Fe(SCN)]^2+ and the molecular form is Fe(SCN)3.',
    rules: ['complex_thiocyanate_iron'], conditions_text: conditions.text || '',
  };
  if (feIon && scnIon) {
    return pred({ ...base, products: ['[Fe(SCN)]^2+'], already_ionic: true, no_net_ionic: true, product_states: { '[Fe(SCN)]^2+': 'aq' } });
  }
  if (feSalt) {
    const an = feSalt.counter;
    if (scnIon) {
      return pred({ ...base, products: ['Fe(SCN)3', ionText(an.formula, an.charge)], already_ionic: true, no_net_ionic: true, product_states: { 'Fe(SCN)3': 'aq' } });
    }
    const bySalt = formatIonic(scnSalt.counter, an);
    return pred({ ...base, products: ['Fe(SCN)3', bySalt], aqueous: true, no_net_ionic: true, product_states: { 'Fe(SCN)3': 'aq', [bySalt]: 'aq' } });
  }
  if (feIon && scnSalt) {
    const cat = scnSalt.counter;
    return pred({ ...base, products: ['Fe(SCN)3', ionText(cat.formula, cat.charge)], already_ionic: true, no_net_ionic: true, product_states: { 'Fe(SCN)3': 'aq' } });
  }
  return null;
});

rule('complex_cyanide_silver', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const silver = reactants.find(r => isIonOf(r, 'Ag', 1) || saltWithIon(r, 'Ag', 1));
  if (!silver) return null;
  const cyan = reactants.find(r => r !== silver && (isIonOf(r, 'CN', -1) || saltWithIon(r, 'CN', -1)));
  if (!cyan) return null;
  const base = {
    reaction_type: 'complexation', reaction_types: ['complexation', 'coordination'],
    confidence: 'high',
    explanation: 'Silver(I) dissolves in excess cyanide as the stable linear dicyanoargentate(I) complex [Ag(CN)2]^- (the basis of cyanide leaching of silver and gold).',
    rules: ['complex_cyanide_silver'], conditions_text: conditions.text || 'excess CN-',
  };
  if (isIonOf(silver, 'Ag', 1) && isIonOf(cyan, 'CN', -1)) {
    return pred({ ...base, products: ['[Ag(CN)2]^-'], already_ionic: true, no_net_ionic: true, product_states: { '[Ag(CN)2]^-': 'aq' } });
  }
  if (!conditions.excess) return null;
  const silverSalt = isIonOf(silver, 'Ag', 1) ? null : saltWithIon(silver, 'Ag', 1);
  const cyanSalt = isIonOf(cyan, 'CN', -1) ? null : saltWithIon(cyan, 'CN', -1);
  if (!silverSalt || !cyanSalt) return null;
  const cat = cyanSalt.counter;
  const complexSalt = formatIonic(cat, { formula: '[Ag(CN)2]', charge: -1, polyatomic: true });
  const bySalt = formatIonic(cat, silverSalt.counter);
  return pred({
    ...base,
    products: [complexSalt, bySalt], aqueous: true, no_net_ionic: true,
    product_states: { [complexSalt]: 'aq', [bySalt]: 'aq' },
    confidence: 'high',
  });
});

const FERROCYANIDE_FORMULAS = ['K4[Fe(CN)6]', 'Na4[Fe(CN)6]'];
const FERRICYANIDE_FORMULAS = ['K3[Fe(CN)6]', 'Na3[Fe(CN)6]'];

function ferrocyanideOf(info) {
  for (const f of FERROCYANIDE_FORMULAS) {
    if (neutralKey(info, f)) return { cation: f.startsWith('K') ? 'K' : 'Na', formula: f };
  }
  return null;
}

function ferricyanideOf(info) {
  for (const f of FERRICYANIDE_FORMULAS) {
    if (neutralKey(info, f)) return { cation: f.startsWith('K') ? 'K' : 'Na', formula: f };
  }
  return null;
}

rule('complex_hexacyanoferrate', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const ferro = reactants.find(r => ferrocyanideOf(r));
  const ferri = ferro ? null : reactants.find(r => ferricyanideOf(r));
  if (!ferro && !ferri) return null;
  const source = ferro || ferri;
  const partner = reactants.find(r => r !== source);
  const sourceInfo = ferro ? ferrocyanideOf(source) : ferricyanideOf(source);
  const partnerFe3 = saltWithIon(partner, 'Fe', 3);
  const partnerFe2 = saltWithIon(partner, 'Fe', 2);
  const partnerCu2 = saltWithIon(partner, 'Cu', 2);
  if (ferro && partnerFe3) {
    const prussianBlue = `${sourceInfo.cation}Fe[Fe(CN)6]`;
    const bySalt = formatIonic(sourceInfo.cation === 'K' ? { formula: 'K', charge: 1, polyatomic: false } : { formula: 'Na', charge: 1, polyatomic: false }, partnerFe3.counter);
    return pred({
      products: [prussianBlue, bySalt],
      reaction_type: 'complexation', reaction_types: ['complexation', 'coordination', 'precipitation'],
      confidence: 'high',
      explanation: 'Iron(III) and hexacyanoferrate(II) form the insoluble deep-blue Prussian blue complex ' + prussianBlue + '.',
      rules: ['complex_hexacyanoferrate'], conditions_text: conditions.text || '',
      product_states: { [prussianBlue]: 's', [bySalt]: 'aq' }, aqueous: true, no_net_ionic: true,
    });
  }
  if (ferri && partnerFe2) {
    const turnbull = `${sourceInfo.cation}Fe[Fe(CN)6]`;
    const bySalt = formatIonic(sourceInfo.cation === 'K' ? { formula: 'K', charge: 1, polyatomic: false } : { formula: 'Na', charge: 1, polyatomic: false }, partnerFe2.counter);
    return pred({
      products: [turnbull, bySalt],
      reaction_type: 'complexation', reaction_types: ['complexation', 'coordination', 'precipitation'],
      confidence: 'high',
      explanation: 'Iron(II) and hexacyanoferrate(III) form the insoluble deep-blue Turnbull\'s blue complex ' + turnbull + ' (the same mixed-valence solid as Prussian blue).',
      rules: ['complex_hexacyanoferrate'], conditions_text: conditions.text || '',
      product_states: { [turnbull]: 's', [bySalt]: 'aq' }, aqueous: true, no_net_ionic: true,
    });
  }
  if (ferro && partnerCu2) {
    const copperSalt = formatIonic(sourceInfo.cation === 'K' ? { formula: 'K', charge: 1, polyatomic: false } : { formula: 'Na', charge: 1, polyatomic: false }, partnerCu2.counter);
    const precipitate = 'Cu2[Fe(CN)6]';
    return pred({
      products: [precipitate, copperSalt],
      reaction_type: 'complexation', reaction_types: ['complexation', 'coordination', 'precipitation'],
      confidence: 'high',
      explanation: 'Copper(II) and hexacyanoferrate(II) form the reddish-brown insoluble copper(II) hexacyanoferrate(II) ' + precipitate + '.',
      rules: ['complex_hexacyanoferrate'], conditions_text: conditions.text || '',
      product_states: { [precipitate]: 's', [copperSalt]: 'aq' }, aqueous: true, no_net_ionic: true,
    });
  }
  return null;
});

function silverHalideOf(info) {
  if (neutralKey(info, 'AgCl')) return { formula: 'AgCl', halide: 'Cl', symbol: 'Cl' };
  if (neutralKey(info, 'AgBr')) return { formula: 'AgBr', halide: 'Br', symbol: 'Br' };
  if (neutralKey(info, 'AgI')) return { formula: 'AgI', halide: 'I', symbol: 'I' };
  return null;
}

rule('complex_silver_thiosulfate', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const agx = reactants.find(r => silverHalideOf(r));
  if (!agx) return null;
  const ag = silverHalideOf(agx);
  if (ag.symbol === 'I') return null;
  const other = reactants.find(r => r !== agx);
  const thioIon = isIonOf(other, 'S2O3', -2);
  const thioSalt = saltWithIon(other, 'S2O3', -2);
  if (!thioIon && !thioSalt) return null;
  const base = {
    reaction_type: 'complexation', reaction_types: ['complexation', 'coordination'],
    confidence: 'high',
    explanation: `Thiosulfate dissolves ${ag.formula} by forming the stable dithiosulfatoargentate(I) complex [Ag(S2O3)2]^3- (photographic fixing).`,
    rules: ['complex_silver_thiosulfate'], conditions_text: conditions.text || '',
  };
  if (thioIon) {
    return pred({
      ...base,
      products: ['[Ag(S2O3)2]^3-', ionText(ag.symbol, -1)],
      already_ionic: true, no_net_ionic: true,
      product_states: { '[Ag(S2O3)2]^3-': 'aq' },
    });
  }
  const cat = thioSalt.counter;
  const complexSalt = formatIonic(cat, { formula: '[Ag(S2O3)2]', charge: -3, polyatomic: true });
  const halideSalt = formatIonic(cat, { formula: ag.symbol, charge: -1, polyatomic: false });
  return pred({
    ...base,
    products: [complexSalt, halideSalt], aqueous: true, no_net_ionic: true,
    product_states: { [complexSalt]: 'aq', [halideSalt]: 'aq' },
  });
});

rule('no_reaction_silver_iodide', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const agi = reactants.find(r => neutralKey(r, 'AgI'));
  if (!agi) return null;
  const other = reactants.find(r => r !== agi);
  if (other.isNH3) {
    return noReaction({
      reaction_type: 'complexation', reaction_types: ['complexation', 'coordination'],
      confidence: 'high',
      explanation: 'Silver iodide is insoluble in aqueous ammonia: its lattice energy is too high for ammonia to dissolve it as the diamminesilver(I) complex.',
      rules: ['no_reaction_silver_iodide'], reason_code: 'silver_iodide_insoluble_in_ammonia',
    });
  }
  if (other.ionic && other.ionic.anion.formula === 'S2O3' && other.ionic.anion.charge === -2) {
    return noReaction({
      reaction_type: 'complexation', reaction_types: ['complexation', 'coordination'],
      confidence: 'high',
      explanation: 'Silver iodide is too insoluble to dissolve in thiosulfate solution, unlike silver chloride and silver bromide.',
      rules: ['no_reaction_silver_iodide'], reason_code: 'silver_iodide_insoluble_in_thiosulfate',
    });
  }
  return null;
});

// ===========================================================================
// Double replacement and acid–base rules
// ===========================================================================
const GAS_PRODUCTS = new Set(['CO2', 'SO2', 'H2S', 'NH3', 'Cl2', 'O2', 'NO2', 'NO', 'H2']);

function doubleReplacementRule({ reactants, conditions }) {
  if (reactants.length !== 2) return null;
  const [a, b] = reactants;
  // Halate + halide mixtures react in acid; leave them to the halate rule.
  if (reactants.some(r => halateOf(r)) && reactants.some(r => halideOf(r))) return null;
  if (reactants.some(r => hypochloriteOf(r)) && reactants.some(r => { const h = halideOf(r); return !!(h && h.formula === 'Br'); })) {
    return cannot({
      reason_code: 'hypochlorite_bromide_conditions',
      reason: 'Hypochlorite oxidises bromide, but the product (hypobromite in alkali, bromine in acid) depends on the pH; specify acidic or basic conditions, otherwise products cannot be predicted reliably.',
      reaction_type: 'redox', rules: ['double_replacement', 'redox_hypochlorite_iodide'],
    });
  }
  // A permanganate/dichromate with a reductant needs an explicit medium; do
  // not report "no reaction" merely because the spectator salts are soluble.
  const isReductantSpecies = (r) => {
    if (r.isIron2 || r.isIodide || r.isOxalate || r.isSulfite || r.isH2O2 || r.isTin2 || r.isChloride || r.isBromide) return true;
    if (r.ionic) {
      if (r.ionic.cation.formula === 'Fe' && r.ionic.cation.charge === 2) return true;
      if (['I', 'C2O4', 'SO3', 'Br'].includes(r.ionic.anion.formula)) return true;
    }
    return false;
  };
  const hasOxidizer = reactants.some(r => r.isPermanganate || r.isDichromate || (r.ionic && r.ionic.anion && ((r.ionic.anion.formula === 'MnO4' && r.ionic.anion.charge === -1) || (r.ionic.anion.formula === 'Cr2O7' && r.ionic.anion.charge === -2))));
  if (hasOxidizer && !conditions.acidic && !conditions.basic) {
    const red = reactants.some(isReductantSpecies);
    if (red) {
      return cannot({
        reason_code: 'redox_needs_medium',
        reason: 'A permanganate/dichromate oxidises this reductant, but the reduction product (Mn2+/MnO2, Cr3+) depends on whether the medium is acidic or basic; specify the medium.',
        reaction_type: 'redox',
        rules: ['double_replacement'],
      });
    }
  }
  const pa = participantOf(a);
  const pb = participantOf(b);
  if (!pa || !pb) return null;
  const kinds = [pa.kind, pb.kind].sort().join('+');
  if (kinds === 'acid+acid' || kinds === 'base+base' || kinds === 'metal_oxide+metal_oxide') {
    return noReaction({ reaction_type: 'double_replacement', confidence: 'high', explanation: 'Two reactants of the same acid/base class do not undergo a double replacement reaction.', rules: ['double_replacement'], reason_code: 'same_class' });
  }
  if (kinds === 'base+metal_oxide') {
    return noReaction({ reaction_type: 'double_replacement', confidence: 'high', explanation: 'Both a metal hydroxide and a metal oxide are basic; no double replacement occurs.', rules: ['double_replacement'], reason_code: 'both_basic' });
  }
  if (kinds === 'acid+base' || kinds === 'acid+metal_oxide' || kinds === 'acid+salt' || kinds === 'base+salt' || kinds === 'salt+salt') {
    // Aqueous double replacement between two salts requires soluble reactants.
    if (kinds === 'salt+salt') {
      if (a.sol.category === 'insoluble' || a.sol.category === 'slightly_soluble' || b.sol.category === 'insoluble' || b.sol.category === 'slightly_soluble') {
        return noReaction({
          reaction_type: 'double_replacement', confidence: 'medium',
          explanation: 'At least one reactant salt is insoluble in water, so no aqueous double replacement reaction occurs.',
          rules: ['double_replacement'], reason_code: 'insoluble_reactant',
        });
      }
    }
    if (kinds === 'base+salt') {
      if (a.base && !a.base.molecular && a.sol.category !== 'soluble' || b.base && !b.base.molecular && b.sol.category !== 'soluble') {
        // Insoluble hydroxide bases do not react with salts in aqueous solution.
        return noReaction({
          reaction_type: 'double_replacement', confidence: 'medium',
          explanation: 'The metal hydroxide reactant is insoluble in water, so no aqueous double replacement reaction occurs.',
          rules: ['double_replacement'], reason_code: 'insoluble_reactant',
        });
      }
    }
    const c1 = combineIons(pa.cation, pb.anion);
    const c2 = combineIons(pb.cation, pa.anion);
    const rawProducts = [...c1.products, ...c2.products];
    const isGasFormula = (f) => ['CO2', 'SO2', 'H2S', 'NH3'].includes(f);
    const products = [
      ...rawProducts.filter(f => f !== 'H2O' && !isGasFormula(f)),
      ...rawProducts.filter(f => isGasFormula(f)),
      ...rawProducts.filter(f => f === 'H2O'),
    ];
    const drivers = [...(c1.drivers || []), ...(c2.drivers || [])];
    // Check salt products for precipitation.
    const precipitates = [];
    const slightly = [];
    const salts = [];
    for (const f of products) {
      if (f === 'H2O' || f === 'CO2' || f === 'SO2' || f === 'H2S' || f === 'NH3' || f === 'Ag2O' || f === 'CrO3') continue;
      let p;
      try { p = parseFormula(f); } catch { continue; }
      if (p.charge !== 0) continue;
      const sol = solubility(p);
      if (sol.category === 'insoluble') { precipitates.push(f); drivers.push('precipitate'); }
      else if (sol.category === 'slightly_soluble') { slightly.push(f); drivers.push('precipitate_slight'); }
      else salts.push(f);
      // weak acid products count as driving forces
      const acidInfo = findAcid(f);
      if (acidInfo && !acidInfo.strong) drivers.push('weak_acid');
    }
    const uniqueDrivers = [...new Set(drivers)];
    if (!uniqueDrivers.length) {
      return noReaction({
        reaction_type: 'double_replacement', confidence: 'high',
        explanation: 'All possible products are soluble strong electrolytes; the ions remain in solution as spectator ions, so no reaction occurs.',
        rules: ['double_replacement'], reason_code: 'all_products_soluble',
      });
    }
    // Classify reaction type.
    let reaction_type = 'double_replacement';
    const types = ['double_replacement'];
    if (kinds === 'acid+base' || kinds === 'acid+metal_oxide') { reaction_type = 'neutralisation'; types.push('neutralisation', 'acid_base'); }
    else if (kinds === 'acid+salt' && uniqueDrivers.includes('gas')) { reaction_type = 'double_replacement'; types.push('gas_evolution', 'acid_base'); }
    else if (kinds === 'base+salt') { types.push('precipitation'); }
    else if (kinds === 'salt+salt') { types.push('precipitation'); }
    else if (uniqueDrivers.includes('precipitate')) types.push('precipitation');
    // Build explanation.
    const bits = [];
    if (uniqueDrivers.includes('water')) bits.push('water is formed');
    if (uniqueDrivers.includes('gas')) {
      const gasNames = products.filter(f => GAS_PRODUCTS.has(f) && (f === 'CO2' || f === 'SO2' || f === 'H2S' || f === 'NH3' || f === 'Cl2' || f === 'O2')).map(f => ({ CO2: 'carbon dioxide', SO2: 'sulfur dioxide', H2S: 'hydrogen sulfide', NH3: 'ammonia', Cl2: 'chlorine', O2: 'oxygen' }[f] || f));
      if (gasNames.length) bits.push(`${gasNames.join(' and ')} gas is evolved`);
    }
    if (precipitates.length) bits.push(`${precipitates.join(' and ')} precipitates`);
    if (slightly.length) bits.push(`${slightly.join(' and ')} is/are only slightly soluble and may precipitate at higher concentration`);
    if (uniqueDrivers.includes('weak_acid') && !bits.length) bits.push('a weak acid (or weak electrolyte) is formed');
    if (kinds === 'acid+base' && !bits.length) bits.push('a salt and water are formed');
    const explanation = (() => {
      if (kinds === 'acid+base') return `Acid–base neutralisation: H+ from the acid and OH− from the base form water, and the remaining ions form the salt${precipitates.length ? ` (${precipitates.join(', ')} is insoluble)` : ''}.`;
      if (kinds === 'acid+metal_oxide') return `An acid reacts with a basic metal oxide to form a salt and water.`;
      if (kinds === 'base+salt') return `Hydroxide ions from the base combine with the metal cation of the salt; ${bits.join('; ')}.`;
      if (kinds === 'acid+salt') return `An acid reacts with the salt; ${bits.join('; ')}.`;
      if (precipitates.length) return `Two soluble salts exchange ions; ${precipitates.join(' and ')} is insoluble and precipitates, while the other ions remain in solution.`;
      return `Double replacement: ${bits.join('; ')}.`;
    })();
    let confidence = 'high';
    if (slightly.length && !precipitates.length) confidence = 'medium';
    if (kinds === 'acid+salt' && uniqueDrivers.includes('weak_acid') && !precipitates.length && !uniqueDrivers.includes('gas')) confidence = 'medium';
    const product_states = {};
    for (const f of products) {
      if (f === 'H2O') product_states[f] = 'l';
      else if (GAS_PRODUCTS.has(f)) product_states[f] = 'g';
      else if (precipitates.includes(f) || slightly.includes(f)) product_states[f] = 's';
    }
    return pred({
      products, reaction_type, reaction_types: [...new Set(types)],
      confidence, explanation, rules: ['double_replacement'],
      conditions_text: conditions.text || '', aqueous: true, product_states,
      notes: slightly.length ? [`${slightly.join(', ')} is sparingly soluble; it precipitates from concentrated solutions.`] : [],
    });
  }
  return null;
}
rule('double_replacement', doubleReplacementRule);

// Acidic oxide + base → salt + water
rule('acidic_oxide_base', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const oxide = reactants.find(r => r.nonmetalOxide);
  const base = reactants.find(r => r.base && !r.base.molecular);
  if (!oxide || !base) return null;
  const info = oxide.nonmetalOxide;
  if (!info || !info.anion) return null;
  if (info.mixed) return null;
  const cat = base.base.cation;
  let anion = { formula: info.anion.formula, charge: info.anion.charge, polyatomic: true };
  let products;
  let note = '';
  if (conditions.excess && info.acid === 'H2CO3' && ['Li', 'Na', 'K'].includes(cat.formula)) {
    products = [formatIonic(cat, { formula: 'HCO3', charge: -1, polyatomic: true })];
    note = 'With excess carbon dioxide the hydrogen carbonate (bicarbonate) is formed.';
  } else {
    products = [formatIonic(cat, anion), 'H2O'];
  }
  return pred({
    products, reaction_type: 'neutralisation', reaction_types: ['neutralisation', 'acid_base', 'double_replacement'],
    confidence: 'high',
    explanation: `The acidic oxide ${info.name} reacts with the base to form the salt ${products[0]} and water.${note ? ' ' + note : ''}`,
    rules: ['acidic_oxide_base'], conditions_text: conditions.text || '', aqueous: true,
    product_states: { H2O: 'l' },
  });
});

// Preparation of volatile acids from a non-volatile acid and a salt
rule('prep_volatile_acid', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const acid = reactants.find(r => r.acid && r.acid.formula === 'H2SO4');
  const salt = reactants.find(r => r.ionic && !r.acid && !r.base && r.ionic.anion && ['Cl', 'NO3'].includes(r.ionic.anion.formula));
  if (!acid || !salt) return null;
  if (!(conditions.heat || conditions.concentrated)) return null;
  const cat = salt.ionic.cation;
  const an = salt.ionic.anion;
  const bisulfate = formatIonic(cat, { formula: 'HSO4', charge: -1, polyatomic: true });
  const volatileAcid = an.formula === 'Cl' ? 'HCl' : 'HNO3';
  return pred({
    products: [bisulfate, volatileAcid], reaction_type: 'double_replacement', reaction_types: ['double_replacement', 'acid_base', 'gas_evolution'],
    confidence: 'medium',
    explanation: `Non-volatile concentrated sulfuric acid displaces the volatile acid ${volatileAcid} from ${salt.formula} on heating.`,
    rules: ['prep_volatile_acid'], conditions_text: conditions.text || 'concentrated H2SO4, heat',
    product_states: { [volatileAcid]: 'g' },
  });
});

// ===========================================================================
// Redox rules
// ===========================================================================
const OXIDIZER_HALVES = {
  permanganate: {
    name: 'MnO4^-', color: 'purple', reducedElement: 'Mn', reducedCharge: 2,
    acid: { react: [['MnO4^-', 1], ['H^+', 8]], prod: [['Mn^2+', 1], ['H2O', 4]], e: 5 },
    base: { react: [['MnO4^-', 1], ['H2O', 2]], prod: [['MnO2', 1], ['OH^-', 4]], e: 3 },
    acidHalf: 'MnO4^- + 8H^+ + 5e^- → Mn^2+ + 4H2O',
    baseHalf: 'MnO4^- + 2H2O + 3e^- → MnO2 + 4OH^-',
  },
  dichromate: {
    name: 'Cr2O7^2-', color: 'orange', reducedElement: 'Cr', reducedCharge: 3,
    acid: { react: [['Cr2O7^2-', 1], ['H^+', 14]], prod: [['Cr^3+', 2], ['H2O', 7]], e: 6 },
    base: null,
    acidHalf: 'Cr2O7^2- + 14H^+ + 6e^- → 2Cr^3+ + 7H2O',
    baseHalf: null,
  },
};

const REDUCTANT_HALVES = [
  { id: 'Fe2+', test: r => r.isIron2, name: 'Fe^2+',
    acid: { react: [['Fe^2+', 1]], prod: [['Fe^3+', 1]], e: 1 },
    base: { react: [['Fe^2+', 1]], prod: [['Fe^3+', 1]], e: 1 },
    halfAcid: 'Fe^2+ → Fe^3+ + e^-', halfBase: 'Fe^2+ → Fe^3+ + e^-',
    oxidized: { cations: [{ formula: 'Fe', charge: 3, polyatomic: false }], neutrals: [] } },
  { id: 'C2O4^2-', test: r => r.isOxalate || r.key === keyOf('H2C2O4'), name: 'C2O4^2-',
    acid: { react: [['C2O4^2-', 1]], prod: [['CO2', 2]], e: 2 },
    base: { react: [['C2O4^2-', 1]], prod: [['CO2', 2]], e: 2 },
    halfAcid: 'C2O4^2- → 2CO2 + 2e^-', halfBase: 'C2O4^2- → 2CO2 + 2e^-',
    acidAlt: { test: r => r.key === keyOf('H2C2O4'), half: { react: [['H2C2O4', 1]], prod: [['CO2', 2], ['H^+', 2]], e: 2 }, halfLabel: 'H2C2O4 → 2CO2 + 2H^+ + 2e^-' },
    oxidized: { cations: [], neutrals: ['CO2'] } },
  { id: 'H2O2', test: r => r.isH2O2, name: 'H2O2',
    acid: { react: [['H2O2', 1]], prod: [['O2', 1], ['H^+', 2]], e: 2 },
    base: { react: [['H2O2', 1], ['OH^-', 2]], prod: [['O2', 1], ['H2O', 2]], e: 2 },
    halfAcid: 'H2O2 → O2 + 2H^+ + 2e^-', halfBase: 'H2O2 + 2OH^- → O2 + 2H2O + 2e^-',
    oxidized: { cations: [], neutrals: ['O2'] } },
  { id: 'I^-', test: r => r.isIodide, name: 'I^-',
    acid: { react: [['I^-', 2]], prod: [['I2', 1]], e: 2 },
    base: { react: [['I^-', 2]], prod: [['I2', 1]], e: 2 },
    halfAcid: '2I^- → I2 + 2e^-', halfBase: '2I^- → I2 + 2e^-',
    oxidized: { cations: [], neutrals: ['I2'] } },
  { id: 'SO3^2-', test: r => r.isSulfite || r.isHydrogenSulfite, name: 'SO3^2-',
    acid: { react: [['SO3^2-', 1], ['H2O', 1]], prod: [['SO4^2-', 1], ['H^+', 2]], e: 2 },
    base: { react: [['SO3^2-', 1], ['OH^-', 2]], prod: [['SO4^2-', 1], ['H2O', 1]], e: 2 },
    halfAcid: 'SO3^2- + H2O → SO4^2- + 2H^+ + 2e^-', halfBase: 'SO3^2- + 2OH^- → SO4^2- + H2O + 2e^-',
    oxidized: { cations: [], neutrals: [], anions: [{ formula: 'SO4', charge: -2, polyatomic: true }] } },
  { id: 'Sn2+', test: r => r.isTin2, name: 'Sn^2+',
    acid: { react: [['Sn^2+', 1]], prod: [['Sn^4+', 1]], e: 2 },
    base: { react: [['Sn^2+', 1]], prod: [['Sn^4+', 1]], e: 2 },
    halfAcid: 'Sn^2+ → Sn^4+ + 2e^-', halfBase: 'Sn^2+ → Sn^4+ + 2e^-',
    oxidized: { cations: [{ formula: 'Sn', charge: 4, polyatomic: false }], neutrals: [] } },
  { id: 'Cl^-', test: r => r.isChloride, name: 'Cl^-',
    acid: { react: [['Cl^-', 2]], prod: [['Cl2', 1]], e: 2 },
    base: null,
    halfAcid: '2Cl^- → Cl2 + 2e^-', halfBase: null,
    oxidized: { cations: [], neutrals: ['Cl2'] } },
  { id: 'Br^-', test: r => r.isBromide, name: 'Br^-',
    acid: { react: [['Br^-', 2]], prod: [['Br2', 1]], e: 2 },
    base: null,
    halfAcid: '2Br^- → Br2 + 2e^-', halfBase: null,
    oxidized: { cations: [], neutrals: ['Br2'] } },
];

const OXIDIZER_TESTS = [
  { id: 'permanganate', test: r => r.isPermanganate, info: OXIDIZER_HALVES.permanganate },
  { id: 'dichromate', test: r => r.isDichromate, info: OXIDIZER_HALVES.dichromate },
];

function addTerm(map, formula, n) {
  map.set(formula, (map.get(formula) || 0) + n);
}

/** Combine two half-reactions into a balanced net ionic equation. */
function combineHalves(oxHalf, redHalf) {
  const g = gcdInt(oxHalf.e, redHalf.e);
  const mOx = redHalf.e / g;
  const mRed = oxHalf.e / g;
  const left = new Map();
  const right = new Map();
  for (const [f, n] of oxHalf.react) addTerm(left, f, n * mOx);
  for (const [f, n] of oxHalf.prod) addTerm(right, f, n * mOx);
  for (const [f, n] of redHalf.react) addTerm(left, f, n * mRed);
  for (const [f, n] of redHalf.prod) addTerm(right, f, n * mRed);
  for (const f of [...left.keys()]) {
    if (right.has(f)) {
      const c = Math.min(left.get(f), right.get(f));
      left.set(f, left.get(f) - c);
      right.set(f, right.get(f) - c);
    }
  }
  const clean = (m) => [...m.entries()].filter(([, n]) => n > 0).map(([formula, coeff]) => ({ formula, coeff }));
  // Reduce common factor (should already be 1).
  let gg = 0;
  for (const t of [...left.values(), ...right.values()]) gg = gcdInt(gg, t);
  const divide = (list) => list.map(t => ({ formula: t.formula, coeff: gg > 1 ? t.coeff / gg : t.coeff }));
  const productList = divide(clean(right));
  // Conventional ordering: water last on the product side.
  const orderedProducts = [...productList.filter(t => t.formula !== 'H2O'), ...productList.filter(t => t.formula === 'H2O')];
  return { reactants: divide(clean(left)), products: orderedProducts };
}

rule('redox_ionic_permanganate_dichromate', ({ reactants, conditions }) => {
  const oxidizer = reactants.find(r => OXIDIZER_TESTS.some(o => o.test(r)));
  if (!oxidizer) return null;
  const oxDef = OXIDIZER_TESTS.find(o => o.test(oxidizer));
  const oxInfo = oxDef.info;
  const reductantInfos = reactants.filter(r => REDUCTANT_HALVES.some(x => x.test(r)));
  if (!reductantInfos.length) return null;
  if (reductantInfos.length > 1) {
    return cannot({
      reason_code: 'competing_reductants',
      reason: `More than one reductant (${reductantInfos.map(r => r.formula).join(', ')}) is present; the product distribution depends on relative rates and concentrations, so it cannot be predicted reliably.`,
      reaction_type: 'redox', rules: ['redox_ionic_permanganate_dichromate'],
    });
  }
  const redInfo = reductantInfos[0];
  const redDef = REDUCTANT_HALVES.find(x => x.test(redInfo));
  const hasH = reactants.some(r => r.isHydrogenIon);
  const hasOH = reactants.some(r => r.isHydroxideIon);
  if (hasH && hasOH) {
    return cannot({ reason_code: 'mixed_medium', reason: 'Both H+ and OH- are present; the medium is ambiguous, so the redox products cannot be predicted reliably.', reaction_type: 'redox', rules: ['redox_ionic_permanganate_dichromate'] });
  }
  const basic = !hasH && (hasOH || conditions.basic);
  if (basic && !oxInfo.base) {
    return cannot({ reason_code: 'basic_dichromate_unsupported', reason: 'Dichromate reductions in basic solution are not covered by the built-in rules; specify an acidic medium or write the half-reactions explicitly.', reaction_type: 'redox', rules: ['redox_ionic_permanganate_dichromate'] });
  }
  // Any other reactant species would be an unmodelled spectator; only allow H+, OH-, H2O.
  const allowedExtra = new Set(['H^+', 'OH^-', 'H2O']);
  for (const r of reactants) {
    if (r === oxidizer || r === redInfo) continue;
    if (r.isHydrogenIon || r.isHydroxideIon || r.isWater) continue;
    return null;
  }
  const oxHalf = basic ? oxInfo.base : oxInfo.acid;
  let redHalf = basic ? redDef.base : redDef.acid;
  if (!redHalf) {
    return cannot({ reason_code: 'basic_halide_unsupported', reason: `Oxidation of ${redDef.name} by ${oxInfo.name} in basic solution is not covered by the built-in rules; specify an acidic medium.`, reaction_type: 'redox', rules: ['redox_ionic_permanganate_dichromate'] });
  }
  if (!basic && redDef.acidAlt && redDef.acidAlt.test(redInfo)) redHalf = redDef.acidAlt.half;
  const terms = combineHalves(oxHalf, redHalf);
  // Replace H+/OH- with the actual supplied species if present (same formula anyway).
  const confidence = hasH || hasOH || conditions.acidic || conditions.basic ? 'high' : 'medium';
  const notes = [];
  if (!hasH && !basic) notes.push('No H+ was supplied; an acidic medium is assumed and H+ is added on the left.');
  if (basic && !hasOH) notes.push('A basic medium is assumed; OH- is added where needed.');
  const productStates = {};
  for (const t of terms.products) {
    if (t.formula === 'MnO2') productStates.MnO2 = 's';
    if (t.formula === 'I2') productStates.I2 = 's';
    if (t.formula === 'Cl2') productStates.Cl2 = 'g';
    if (t.formula === 'Br2') productStates.Br2 = 'l';
    if (t.formula === 'CO2') productStates.CO2 = 'g';
    if (t.formula === 'O2') productStates.O2 = 'g';
  }
  const usingAcidAlt = !basic && redDef.acidAlt && redDef.acidAlt.test(redInfo);
  const redHalfLabel = basic ? redDef.halfBase : (usingAcidAlt ? redDef.acidAlt.halfLabel : redDef.halfAcid);
  const halfReactions = [basic ? oxInfo.baseHalf : oxInfo.acidHalf, redHalfLabel].filter(Boolean);
  return pred({
    products: terms.products.map(t => t.formula),
    terms: { reactants: terms.reactants, products: terms.products },
    reaction_type: 'redox', reaction_types: ['redox', 'oxidation_reduction'],
    confidence,
    explanation: `${oxInfo.name} (${oxInfo.color} in solution) is reduced to ${basic ? 'MnO2' : (oxDef.id === 'permanganate' ? 'Mn^2+' : 'Cr^3+')} while ${redDef.name} is oxidised in ${basic ? 'basic' : 'acidic'} solution; the half-reactions are combined by equalising electrons, with H+/OH- and H2O balancing oxygen and hydrogen.`,
    rules: ['redox_ionic_permanganate_dichromate'],
    conditions_text: conditions.text || (basic ? 'basic' : 'acidic'),
    product_states: productStates,
    already_ionic: true,
    half_reactions: halfReactions,
    notes,
  });
});

// H2O2 as oxidiser with Fe2+ or I-
const H2O2_OX_HALF = {
  name: 'H2O2', color: 'colourless',
  acid: { react: [['H2O2', 1], ['H^+', 2]], prod: [['H2O', 2]], e: 2 },
  base: { react: [['H2O2', 1]], prod: [['OH^-', 2]], e: 2 },
  acidHalf: 'H2O2 + 2H^+ + 2e^- → 2H2O',
  baseHalf: 'H2O2 + 2e^- → 2OH^-',
};

rule('redox_ionic_peroxide', ({ reactants, conditions }) => {
  const h2o2 = reactants.find(r => r.isH2O2);
  if (!h2o2) return null;
  const redInfos = reactants.filter(r => r.isIron2 || r.isIodide);
  if (!redInfos.length) return null;
  if (redInfos.length > 1) {
    return cannot({ reason_code: 'competing_reductants', reason: 'More than one reductant is present with hydrogen peroxide; the product distribution cannot be predicted reliably.', reaction_type: 'redox', rules: ['redox_ionic_peroxide'] });
  }
  const redInfo = redInfos[0];
  const redDef = REDUCTANT_HALVES.find(x => x.test(redInfo));
  const hasH = reactants.some(r => r.isHydrogenIon);
  const hasOH = reactants.some(r => r.isHydroxideIon);
  const basic = !hasH && (hasOH || conditions.basic);
  const oxHalf = basic ? H2O2_OX_HALF.base : H2O2_OX_HALF.acid;
  const redHalf = basic ? redDef.base : redDef.acid;
  if (!redHalf) return cannot({ reason_code: 'basic_halide_unsupported', reason: `Oxidation of ${redDef.name} by hydrogen peroxide in basic solution is not covered by the built-in rules.`, reaction_type: 'redox', rules: ['redox_ionic_peroxide'] });
  const terms = combineHalves(oxHalf, redHalf);
  for (const r of reactants) {
    if (r === h2o2 || r === redInfo) continue;
    if (r.isHydrogenIon || r.isHydroxideIon || r.isWater) continue;
    return null;
  }
  const productStates = {};
  for (const t of terms.products) {
    if (t.formula === 'I2') productStates.I2 = 's';
  }
  const notes = [];
  if (!hasH && !basic) notes.push('No H+ was supplied; an acidic medium is assumed and H+ is added on the left.');
  return pred({
    products: terms.products.map(t => t.formula),
    terms: { reactants: terms.reactants, products: terms.products },
    reaction_type: 'redox', reaction_types: ['redox', 'oxidation_reduction'],
    confidence: hasH || hasOH || conditions.acidic || conditions.basic ? 'high' : 'medium',
    explanation: `Hydrogen peroxide is reduced to water (or OH- in base) while ${redDef.name} is oxidised.`,
    rules: ['redox_ionic_peroxide'], conditions_text: conditions.text || (basic ? 'basic' : 'acidic'),
    product_states: productStates, already_ionic: true, notes,
  });
});

// Molecular permanganate / dichromate redox: combine the ionic half-reactions
// and map the resulting ion coefficients back onto the molecular salts.
function molecularRedox(ctx, cfg) {
  const { reactants, conditions } = ctx;
  const acid = reactants.find(r => r.acid);
  if (!acid) return null;
  if (!cfg.acidFormulas.includes(acid.acid.formula)) return null;
  const oxidizer = reactants.find(r => cfg.oxidizerFormulas.includes(r.key));
  if (!oxidizer || !oxidizer.ionic) return null;
  const partnerAnion = { formula: acid.acid.anion, charge: acid.acid.anion_charge, polyatomic: !isElementSymbol(acid.acid.anion) };

  // Identify the reductant species.
  const redCandidates = [];
  for (const r of reactants) {
    if (r === acid || r === oxidizer) continue;
    if (r.isH2O2) { redCandidates.push({ kind: 'H2O2', info: r }); continue; }
    if (r.ionic) {
      const cat = r.ionic.cation;
      const an = r.ionic.anion;
      if (cat.formula === 'Fe' && cat.charge === 2) { redCandidates.push({ kind: 'Fe2+', info: r }); continue; }
      if (an.formula === 'I' && an.charge === -1) { redCandidates.push({ kind: 'I-', info: r }); continue; }
      if (an.formula === 'C2O4' && an.charge === -2) { redCandidates.push({ kind: 'C2O4', info: r }); continue; }
      if (an.formula === 'SO3' && an.charge === -2) { redCandidates.push({ kind: 'SO3', info: r }); continue; }
      if (an.formula === 'Br' && an.charge === -1) { redCandidates.push({ kind: 'Br-', info: r }); continue; }
      return null;
    }
    return null;
  }
  let acidAsReductant = null;
  if (!redCandidates.length) {
    if (acid.acid.formula === 'HCl') acidAsReductant = 'Cl-';
    else if (acid.acid.formula === 'HBr') acidAsReductant = 'Br-';
    else return null;
  } else if (redCandidates.length > 1) {
    return cannot({ reason_code: 'competing_reductants', reason: 'More than one reductant is present; the product distribution cannot be predicted reliably.', reaction_type: 'redox', rules: [cfg.ruleId] });
  }
  const oxInfo = OXIDIZER_HALVES[cfg.oxidizerHalf];
  let redDef;
  if (acidAsReductant) redDef = REDUCTANT_HALVES.find(x => x.id === (acidAsReductant === 'Cl-' ? 'Cl^-' : 'Br^-'));
  else redDef = REDUCTANT_HALVES.find(x => x.id === ({
    'Fe2+': 'Fe2+', 'H2O2': 'H2O2', 'I-': 'I^-', 'C2O4': 'C2O4^2-', 'SO3': 'SO3^2-', 'Br-': 'Br^-',
  }[redCandidates[0].kind]));
  if (!redDef) return null;
  const terms = combineHalves(oxInfo.acid, redDef.acid);
  const ionLeft = new Map(terms.reactants.map(t => [t.formula, new Fraction(t.coeff)]));
  const ionRight = new Map(terms.products.map(t => [t.formula, new Fraction(t.coeff)]));
  const addCoeff = (map, formula, frac) => {
    if (!frac || frac.isZero()) return;
    const cur = map.get(formula) || new Fraction(0n);
    map.set(formula, cur.add(frac));
  };
  const reactCoef = new Map();
  const prodCoef = new Map();
  // Oxidizer salt (e.g. KMnO4) carries the oxidizer ion.
  const oxidizerIonFormula = cfg.oxidizerIon;
  const oxCoeff = ionLeft.get(oxidizerIonFormula) || new Fraction(0n);
  if (oxCoeff.isZero()) return null;
  addCoeff(reactCoef, oxidizer.formula, oxCoeff);
  // Acid supplies H+.
  const hCoeff = ionLeft.get('H^+') || new Fraction(0n);
  if (!hCoeff.isZero()) addCoeff(reactCoef, acid.formula, hCoeff.div(new Fraction(BigInt(acid.acid.h_count))));
  // Reductant species.
  let redReactantFormula = null;
  if (acidAsReductant) {
    // Acid is also the reductant; already counted above.
  } else {
    const rc = redCandidates[0];
    redReactantFormula = rc.info.formula;
    const ionF = { 'Fe2+': 'Fe^2+', 'H2O2': 'H2O2', 'I-': 'I^-', 'C2O4': 'C2O4^2-', 'SO3': 'SO3^2-', 'Br-': 'Br^-' }[rc.kind];
    const c = ionLeft.get(ionF) || new Fraction(0n);
    if (c.isZero()) return null;
    addCoeff(reactCoef, redReactantFormula, c);
  }
  // Helper to turn an ion coefficient into a salt coefficient.
  const saltFromCation = (cation, ionCoeff) => {
    const salt = formatIonic(cation, partnerAnion);
    const nCat = ionicCounts(cation.charge, partnerAnion.charge).cation_count;
    addCoeff(prodCoef, salt, ionCoeff.div(new Fraction(BigInt(nCat))));
  };
  // Reduced metal cation salt.
  const redIonLabel = cfg.reducedIonLabel;
  const redIonCoeff = ionRight.get(redIonLabel) || new Fraction(0n);
  if (redIonCoeff.isZero()) return null;
  saltFromCation({ formula: cfg.reducedIon.element, charge: cfg.reducedIon.charge, polyatomic: false, element: cfg.reducedIon.element }, redIonCoeff);
  // Oxidised Fe(II) → Fe(III) salt.
  if (!acidAsReductant && redCandidates[0].kind === 'Fe2+') {
    const fe3 = ionRight.get('Fe^3+') || new Fraction(0n);
    if (fe3.isZero()) return null;
    saltFromCation({ formula: 'Fe', charge: 3, polyatomic: false, element: 'Fe' }, fe3);
  }
  // Spectator cations from the oxidizer salt and from reductant salts whose anion is oxidised.
  const oxCation = oxidizer.ionic.cation;
  const oxCatTotal = oxCoeff.mul(new Fraction(BigInt(oxidizer.ionic.cation_count)));
  saltFromCation(oxCation, oxCatTotal);
  if (!acidAsReductant) {
    const rc = redCandidates[0];
    if (['I-', 'C2O4', 'SO3', 'Br-'].includes(rc.kind)) {
      const cat = rc.info.ionic.cation;
      const catCount = rc.info.ionic.cation_count;
      saltFromCation(cat, ionLeft.get({ 'I-': 'I^-', 'C2O4': 'C2O4^2-', 'SO3': 'SO3^2-', 'Br-': 'Br^-' }[rc.kind]).mul(new Fraction(BigInt(catCount))));
    }
  }
  // Neutral oxidised products and water.
  for (const f of ['CO2', 'I2', 'Cl2', 'Br2', 'O2', 'SO4^2-', 'H2O']) {
    if (f === 'SO4^2-') continue;
    const c = ionRight.get(f);
    if (c) addCoeff(prodCoef, f, c);
  }
  // Clear denominators and reduce by gcd.
  let L = 1n;
  for (const v of [...reactCoef.values(), ...prodCoef.values()]) L = L / gcdBigInt(L, v.d) * v.d;
  const toIntMap = (map) => {
    const out = new Map();
    for (const [f, v] of map) out.set(f, (v.n * L) / v.d);
    return out;
  };
  let rInt = toIntMap(reactCoef);
  let pInt = toIntMap(prodCoef);
  let g = 0n;
  for (const v of [...rInt.values(), ...pInt.values()]) g = gcdBigInt(g, v < 0n ? -v : v);
  if (g > 1n) {
    for (const [k, v] of rInt) rInt.set(k, v / g);
    for (const [k, v] of pInt) pInt.set(k, v / g);
  }
  const rTerms = [...rInt.entries()].filter(([, c]) => c > 0n).map(([formula, coeff]) => ({ formula, coeff: Number(coeff) }));
  const pTerms = [...pInt.entries()].filter(([, c]) => c > 0n).map(([formula, coeff]) => ({ formula, coeff: Number(coeff) }));
  // Verify atom and charge conservation.
  const totals = {};
  let chargeTotal = 0;
  const all = [...rTerms.map(t => ({ ...t, sign: -1 })), ...pTerms.map(t => ({ ...t, sign: 1 }))];
  for (const t of all) {
    const p = parseFormula(t.formula);
    for (const [el, cnt] of Object.entries(p.elements)) totals[el] = (totals[el] || 0) + t.sign * t.coeff * cnt;
    chargeTotal += t.sign * t.coeff * p.charge;
  }
  if (!Object.values(totals).every(v => v === 0) || chargeTotal !== 0) return null;
  const products = pTerms.map(t => t.formula);
  const productStates = {};
  for (const p of products) {
    if (p === 'I2') productStates.I2 = 's';
    if (p === 'Br2') productStates.Br2 = 'l';
    if (p === 'Cl2') productStates.Cl2 = 'g';
    if (p === 'CO2') productStates.CO2 = 'g';
    if (p === 'O2') productStates.O2 = 'g';
    if (p === 'H2O') productStates.H2O = 'l';
  }
  return pred({
    products,
    terms: { reactants: rTerms, products: pTerms },
    reaction_type: 'redox', reaction_types: ['redox', 'oxidation_reduction'],
    confidence: 'high',
    explanation: `In acidic solution ${oxidizer.formula} is reduced and the reductant is oxidised; ${acid.acid.name} supplies H+ and the spectator anion pairs with the product cations to give ${products.filter(p => p !== 'H2O').join(', ')} and water.`,
    rules: [cfg.ruleId],
    conditions_text: conditions.text || 'acidic',
    product_states: productStates,
    aqueous: true,
  });
}

function gcdBigInt(a, b) {
  a = a < 0n ? -a : a; b = b < 0n ? -b : b;
  while (b) { const t = a % b; a = b; b = t; }
  return a || 1n;
}

rule('redox_molecular_permanganate', (ctx) => molecularRedox(ctx, {
  ruleId: 'redox_molecular_permanganate',
  oxidizerFormulas: [keyOf('KMnO4'), keyOf('NaMnO4')],
  oxidizerHalf: 'permanganate',
  oxidizerIon: 'MnO4^-',
  reducedIon: { element: 'Mn', charge: 2 },
  reducedIonLabel: 'Mn^2+',
  acidFormulas: ['H2SO4', 'HCl', 'HNO3'],
}));

rule('redox_molecular_dichromate', (ctx) => molecularRedox(ctx, {
  ruleId: 'redox_molecular_dichromate',
  oxidizerFormulas: [keyOf('K2Cr2O7'), keyOf('Na2Cr2O7')],
  oxidizerHalf: 'dichromate',
  oxidizerIon: 'Cr2O7^2-',
  reducedIon: { element: 'Cr', charge: 3 },
  reducedIonLabel: 'Cr^3+',
  acidFormulas: ['H2SO4', 'HCl', 'HNO3'],
}));

// Halogen + iron(II) chloride/other Fe(II) → Fe(III)
rule('redox_halogen_iron2', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const halogen = reactants.find(r => r.isHalogen2);
  const fe = reactants.find(r => r.key === keyOf('FeCl2') || r.key === keyOf('FeSO4') || r.key === keyOf('FeBr2') || r.key === keyOf('FeI2'));
  if (!halogen || !fe) return null;
  if (!['Cl2', 'Br2'].includes(formulaFromElements(halogen.elements))) return null;
  const xSym = halogenSymbol(formulaFromElements(halogen.elements));
  if (fe.ionic.anion.formula === xSym) {
    const ic = fe.ionic;
    // 2FeCl2 + Cl2 → 2FeCl3
    const fe3 = { formula: 'Fe', charge: 3, polyatomic: false };
    const product = formatIonic(fe3, { formula: ic.anion.formula, charge: ic.anion.charge, polyatomic: false });
    return pred({ products: [product], reaction_type: 'redox', reaction_types: ['redox', 'synthesis'], confidence: 'high', explanation: `${formulaFromElements(halogen.elements)} oxidises Fe(II) to Fe(III), forming ${product}.`, rules: ['redox_halogen_iron2'], conditions_text: conditions.text || '' });
  }
  return null;
});

// Disproportionation of halogens in alkali
rule('redox_halogen_alkali', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const halogen = reactants.find(r => r.isHalogen2 && ['Cl2', 'Br2'].includes(formulaFromElements(r.elements)));
  const base = reactants.find(r => r.base && !r.base.molecular && ['Li', 'Na', 'K'].includes(r.base.cation.formula));
  if (!halogen || !base) return null;
  const x = halogenSymbol(formulaFromElements(halogen.elements));
  const cat = base.base.cation;
  const halide = formatIonic(cat, { formula: x, charge: -1, polyatomic: false });
  const hypohalite = formatIonic(cat, { formula: `${x}O`, charge: -1, polyatomic: true });
  const halate = formatIonic(cat, { formula: `${x}O3`, charge: -1, polyatomic: true });
  if (conditions.hot || conditions.concentrated) {
    return pred({
      products: [halide, halate, 'H2O'], reaction_type: 'redox', reaction_types: ['redox', 'disproportionation'],
      confidence: 'high',
      explanation: `Hot concentrated alkali disproportionates ${x}2 into ${halide} and ${halate}.`,
      rules: ['redox_halogen_alkali'], conditions_text: conditions.text || 'hot, concentrated', aqueous: true,
    });
  }
  return pred({
    products: [halide, hypohalite, 'H2O'], reaction_type: 'redox', reaction_types: ['redox', 'disproportionation'],
    confidence: 'high',
    explanation: `Cold dilute alkali disproportionates ${x}2 into ${halide} and the hypohalite ${hypohalite}.`,
    rules: ['redox_halogen_alkali'], conditions_text: conditions.text || 'cold, dilute', aqueous: true,
  });
});

rule('redox_no2_alkali', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const no2 = reactants.find(r => r.isNO2);
  const base = reactants.find(r => r.base && !r.base.molecular && ['Li', 'Na', 'K'].includes(r.base.cation.formula));
  if (!no2 || !base) return null;
  const cat = base.base.cation;
  const nitrate = formatIonic(cat, { formula: 'NO3', charge: -1, polyatomic: true });
  const nitrite = formatIonic(cat, { formula: 'NO2', charge: -1, polyatomic: true });
  return pred({
    products: [nitrate, nitrite, 'H2O'], reaction_type: 'redox', reaction_types: ['redox', 'disproportionation'],
    confidence: 'high',
    explanation: 'Nitrogen dioxide disproportionates in alkali to the nitrate and nitrite.',
    rules: ['redox_no2_alkali'], conditions_text: conditions.text || '', aqueous: true,
  });
});

rule('redox_chlorine_water', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const cl2 = reactants.find(r => r.key === K.Cl2);
  const water = reactants.find(r => r.isWater);
  if (!cl2 || !water) return null;
  return pred({
    products: ['HCl', 'HClO'], reaction_type: 'redox', reaction_types: ['redox', 'disproportionation'],
    confidence: 'medium',
    explanation: 'Chlorine dissolves in water and disproportionates partly to hydrochloric acid and hypochlorous acid (chlorine water); the equilibrium strongly favours Cl2.',
    rules: ['redox_chlorine_water'], conditions_text: conditions.text || '',
    arrow_kind: 'equilibrium',
  });
});

rule('redox_so2_h2o2', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const so2 = reactants.find(r => r.isSO2);
  const h2o2 = reactants.find(r => r.isH2O2);
  if (!so2 || !h2o2) return null;
  return pred({
    products: ['H2SO4'], reaction_type: 'redox', reaction_types: ['redox', 'oxidation', 'synthesis'],
    confidence: 'high',
    explanation: 'Hydrogen peroxide oxidises sulfur dioxide to sulfuric acid.',
    rules: ['redox_so2_h2o2'], conditions_text: conditions.text || '',
  });
});

rule('redox_peroxide_water_co2', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const peroxide = reactants.find(r => r.ionic && r.ionic.anion && r.ionic.anion.formula === 'O2' && r.ionic.anion.charge === -2 && ['Na', 'K', 'Li'].includes(r.ionic.cation.formula));
  if (!peroxide) return null;
  const water = reactants.find(r => r.isWater);
  const co2 = reactants.find(r => r.key === K.CO2);
  const cat = peroxide.ionic.cation;
  if (water) {
    const hyd = hydroxideOf(cat.formula, cat.charge);
    return pred({ products: [hyd, 'O2'], reaction_type: 'redox', reaction_types: ['redox', 'hydrolysis'], confidence: 'high', explanation: `Sodium/potassium peroxide reacts with water to form the hydroxide and oxygen.`, rules: ['redox_peroxide_water_co2'], conditions_text: conditions.text || '', aqueous: true });
  }
  if (co2) {
    const carb = formatIonic(cat, { formula: 'CO3', charge: -2, polyatomic: true });
    return pred({ products: [carb, 'O2'], reaction_type: 'redox', reaction_types: ['redox'], confidence: 'high', explanation: 'Alkali metal peroxides react with carbon dioxide to form the carbonate and oxygen (used in self-contained breathing apparatus).', rules: ['redox_peroxide_water_co2'], conditions_text: conditions.text || '' });
  }
  return null;
});

rule('redox_mg_co2', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const mg = reactants.find(r => r.key === keyOf('Mg') && r.atom);
  const co2 = reactants.find(r => r.key === K.CO2);
  if (!mg || !co2) return null;
  return pred({
    products: ['MgO', 'C'], reaction_type: 'redox', reaction_types: ['redox', 'single_replacement'],
    confidence: 'high',
    explanation: 'Burning magnesium continues to burn in carbon dioxide, reducing it to carbon and forming magnesium oxide.',
    rules: ['redox_mg_co2'], conditions_text: conditions.text || 'ignition',
  });
});

rule('redox_halogen_metal_halide_iron', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const cl2 = reactants.find(r => r.key === K.Cl2);
  const fe = reactants.find(r => r.key === K.FeCl2);
  if (!cl2 || !fe) return null;
  return pred({ products: ['FeCl3'], reaction_type: 'redox', reaction_types: ['redox', 'synthesis'], confidence: 'high', explanation: 'Chlorine oxidises iron(II) chloride to iron(III) chloride.', rules: ['redox_halogen_metal_halide_iron'], conditions_text: conditions.text || '' });
});

rule('redox_co2_carbon', ({ reactants, conditions }) => {
  if (reactants.length !== 2) return null;
  const co2 = reactants.find(r => r.key === K.CO2);
  const c = reactants.find(r => r.key === K.C);
  if (!co2 || !c) return null;
  return pred({ products: ['CO'], reaction_type: 'redox', reaction_types: ['redox'], confidence: 'high', explanation: 'Carbon dioxide is reduced by carbon at high temperature to carbon monoxide (Boudouard equilibrium).', rules: ['redox_co2_carbon'], conditions_text: conditions.text || 'heat', arrow_kind: 'equilibrium' });
});


// ===========================================================================
// Explicit cannot-predict classification
// ===========================================================================
function isOrganicSpecies(info) {
  if (!info || info.charge !== 0) return false;
  const els = info.elements || {};
  if (!els.C) return false;
  if (!els.H && !els.Cl && !els.Br) return false;
  const key = formulaKey(info.formula);
  const inorganic = ['H2CO3', 'HCN'];
  return !inorganic.some(f => formulaKey(f) === key);
}

function isLigandSpecies(info) {
  if (!info) return false;
  if (info.isNH3) return true;
  if (isIonOf(info, 'CN', -1) || isIonOf(info, 'SCN', -1)) return true;
  if (info.ionic && ['CN', 'SCN'].includes(info.ionic.anion.formula) && info.ionic.anion.charge === -1) return true;
  if (info.key === formulaKey('C10H16N2O8')) return true; // EDTA
  return false;
}

function isOxidizerSpecies(info) {
  if (!info) return false;
  if (info.isPermanganate || info.isDichromate || info.isH2O2 || info.isNO2) return true;
  if (isIonOf(info, 'ClO', -1) || isIonOf(info, 'ClO3', -1) || isIonOf(info, 'BrO3', -1) || isIonOf(info, 'IO3', -1) || isIonOf(info, 'Cr2O7', -2)) return true;
  if (info.ionic && info.ionic.anion) {
    const a = info.ionic.anion;
    if (a.charge === -1 && ['ClO', 'ClO3', 'BrO3', 'IO3', 'MnO4'].includes(a.formula)) return true;
    if (a.charge === -2 && ['Cr2O7', 'CrO4'].includes(a.formula)) return true;
  }
  if (info.isHalogen2) return true;
  return false;
}

function isReductantSpecies(info) {
  if (!info) return false;
  if (info.isIron2 || info.isIodide || info.isBromide || info.isChloride || info.isOxalate || info.isSulfite || info.isHydrogenSulfite || info.isSulfide || info.isH2O2 || info.isTin2) return true;
  if (isIonOf(info, 'I', -1) || isIonOf(info, 'Br', -1) || isIonOf(info, 'Cl', -1) || isIonOf(info, 'S', -2) || isIonOf(info, 'SO3', -2) || isIonOf(info, 'S2O3', -2) || isIonOf(info, 'NO2', -1) || isIonOf(info, 'C2O4', -2) || isIonOf(info, 'Fe', 2) || isIonOf(info, 'Sn', 2)) return true;
  if (info.ionic && info.ionic.anion) {
    const a = info.ionic.anion;
    if (a.charge === -1 && ['I', 'Br', 'Cl', 'NO2'].includes(a.formula)) return true;
    if (a.charge === -2 && ['S', 'SO3', 'S2O3', 'C2O4'].includes(a.formula)) return true;
  }
  if (info.ionic && info.ionic.cation && info.ionic.cation.formula === 'Fe' && info.ionic.cation.charge === 2) return true;
  if (info.acid && ['H2S', 'H2SO3', 'HI', 'HBr'].includes(info.acid.formula)) return true;
  if (info.key === K.H2S) return true;
  return false;
}

rule('cannot_classify', ({ reactants, conditions }) => {
  if (reactants.length > 3) {
    return cannot({
      reason_code: 'too_many_reactants',
      reason: `${reactants.length} reactants were supplied; the built-in rules combine at most three species at a time, so products cannot be predicted reliably.`,
      rules: [],
    });
  }
  if (reactants.length === 3) {
    return cannot({
      reason_code: 'no_matching_rule',
      reason: `No built-in reaction rule matches the three-component mixture ${reactants.map(r => r.formula).join(' + ')}. Products cannot be predicted reliably; write the products explicitly to balance the equation.`,
      rules: [],
    });
  }
  if (reactants.length === 1) {
    const r = reactants[0];
    if (r.isWater) return null;
    return cannot({
      reason_code: 'no_decomposition_rule',
      reason: `No decomposition rule matches ${r.formula} under these conditions; products cannot be predicted reliably. Add a second reactant (for combustion or synthesis) or specify heat, electrolysis or a catalyst.`,
      rules: [],
    });
  }
  // Two reactants
  const organic = reactants.filter(r => isOrganicSpecies(r));
  if (organic.length) {
    return cannot({
      reason_code: 'organic_reaction_unsupported',
      reason: `Reactions of organic compounds (${organic.map(r => r.formula).join(', ')}) other than complete or limited combustion are not covered by the built-in rules; products cannot be predicted reliably.`,
      rules: [],
    });
  }
  const ligands = reactants.filter(r => isLigandSpecies(r));
  if (ligands.length) {
    const metal = reactants.find(r => !isLigandSpecies(r));
    if (metal) {
      return cannot({
        reason_code: 'coordination_unsupported',
        reason: `Coordination chemistry of ${metal.formula} with the ligand ${ligands[0].formula} is not covered by the built-in rules; products cannot be predicted reliably.`,
        rules: [],
      });
    }
  }
  if (reactants.some(r => r.isWater) && reactants.some(r => r.ionic && r.ionic.cation && STRONG_BASE_CATIONS.includes(r.ionic.cation.formula) && r.sol.category === 'soluble')) {
    const salt = reactants.find(r => r.ionic && r.ionic.cation && STRONG_BASE_CATIONS.includes(r.ionic.cation.formula) && r.sol.category === 'soluble');
    return cannot({
      reason_code: 'dissolution_only',
      reason: `Dissolving ${salt.formula} in water is a physical dissolution rather than a chemical reaction, so reaction products cannot be predicted from the built-in rules.`,
      rules: [],
    });
  }
  if (reactants.some(r => r.isNonmetalAtom && ['He', 'Ne', 'Ar', 'Kr', 'Xe', 'Rn'].includes(r.elementSymbol))) {
    const noble = reactants.find(r => r.isNonmetalAtom && ['He', 'Ne', 'Ar', 'Kr', 'Xe', 'Rn'].includes(r.elementSymbol));
    const other = reactants.find(r => r !== noble);
    return cannot({
      reason_code: 'noble_gas_chemistry',
      reason: `Noble-gas chemistry (${noble.elementSymbol} with ${other ? other.formula : 'other species'}) needs special conditions and is not covered by the built-in rules; products cannot be predicted reliably.`,
      rules: [],
    });
  }
  if (reactants.some(r => isOxidizerSpecies(r)) && reactants.some(r => isReductantSpecies(r))) {
    const ox = reactants.find(r => isOxidizerSpecies(r));
    const red = reactants.find(r => isReductantSpecies(r));
    if (ox && red && ox !== red) {
      return cannot({
        reason_code: 'redox_pair_unsupported',
        reason: `A redox reaction between ${ox.formula} and ${red.formula} is possible, but this oxidiser/reductant combination is not covered by the built-in rules; products cannot be predicted reliably. Specify the medium or write the products explicitly.`,
        rules: [],
      });
    }
  }
  return cannot({
    reason_code: 'no_matching_rule',
    reason: `No built-in reaction rule matches ${reactants.map(r => r.formula).join(' + ')}. Products cannot be predicted reliably; write the products explicitly to balance the equation.`,
    rules: [],
  });
});



// ===========================================================================
// Prediction pipeline
// ===========================================================================
function formatInputString(input) {
  if (typeof input === 'string') return input.trim();
  if (Array.isArray(input)) return input.join(' + ');
  if (input && typeof input === 'object' && Array.isArray(input.reactants)) return input.reactants.join(' + ');
  return String(input ?? '');
}

function parseInput(input, options) {
  // Returns { reactParsed, prodParsed, conditions, rawInput, productsGiven }
  if (Array.isArray(input)) {
    return {
      reactParsed: input.map(s => parseFormula(s)),
      prodParsed: [],
      conditions: parseConditions(null, null, options || {}),
      rawInput: input.join(' + '),
      productsGiven: false,
    };
  }
  if (input && typeof input === 'object' && Array.isArray(input.reactants)) {
    const cond = parseConditions(input.above ?? null, input.below ?? null, options || {});
    if (input.conditions && typeof input.conditions === 'object') {
      for (const k of Object.keys(cond)) {
        if (k === 'catalyst' || k === 'raw' || k === 'text') continue;
        if (input.conditions[k]) cond[k] = true;
      }
      if (input.conditions.catalyst) cond.catalyst = input.conditions.catalyst;
      if (input.conditions.text) { cond.text = input.conditions.text; cond.raw.push(input.conditions.text); }
    }
    return {
      reactParsed: input.reactants.map(s => parseFormula(s)),
      prodParsed: (input.products || []).map(s => parseFormula(s)),
      conditions: cond,
      rawInput: input.reactants.join(' + '),
      productsGiven: !!(input.products && input.products.length),
    };
  }
  const eq = parseEquation(String(input ?? ''));
  const cond = parseConditions(eq.above, eq.below, options || {});
  return {
    reactParsed: eq.reactants,
    prodParsed: eq.products,
    conditions: cond,
    rawInput: String(input ?? '').trim(),
    productsGiven: eq.products.length > 0,
  };
}

function productStateMap(spec, products, conditions) {
  const out = [];
  const ps = spec.product_states || {};
  for (const f of products) {
    let st = null;
    const bare = f.replace(/\s*\((s|l|g|aq|cr|am)\)\s*$/, '');
    if (Object.prototype.hasOwnProperty.call(ps, bare)) st = ps[bare];
    else if (Object.prototype.hasOwnProperty.call(ps, f)) st = ps[f];
    else {
      const p = parseFormula(bare);
      if (spec.aqueous) {
        if (bare === 'H2O') st = 'l';
        else if (GAS_PRODUCTS.has(bare)) st = 'g';
        else {
          const sol = solubility(p);
          if (sol.precipitates) st = 's';
          else if (sol.category === 'soluble') st = 'aq';
          else st = stateFor(bare);
        }
      } else {
        st = stateFor(bare);
      }
    }
    out.push(st);
  }
  return out;
}

function reactantStateMap(spec, reactParsed, conditions) {
  return reactParsed.map(r => {
    if (r.phases && r.phases.length) return r.phases[0];
    if (spec.aqueous) {
      const sol = solubility(r);
      if (sol.precipitates) return 's';
      if (sol.category === 'soluble') return 'aq';
    }
    return stateFor(r.formula);
  });
}

function cannotResult(base, spec) {
  return {
    ok: true,
    outcome: 'cannot_predict',
    predicted: false,
    input: base.rawInput,
    reactants: base.reactants,
    products: [],
    reactant_names: namesFor(base.reactants),
    product_names: [],
    reactant_records: [],
    product_records: [],
    reactants_with_states: [],
    products_with_states: [],
    product_coefficients: [],
    reactant_coefficients: [],
    coefficients: [],
    equation: null,
    equation_with_states: null,
    display: null,
    latex: null,
    ast: null,
    reaction_type: spec.reaction_type || null,
    reaction_types: spec.reaction_type ? [spec.reaction_type] : [],
    confidence: null,
    explanation: spec.reason || spec.explanation || 'No built-in reaction rule matches these reactants.',
    reason_code: spec.reason_code || 'no_matching_rule',
    reason: spec.reason || spec.explanation || 'No built-in reaction rule matches these reactants.',
    rules: spec.rules || [],
    conditions_text: base.conditions ? base.conditions.text : '',
    states: { reactants: [], products: [] },
    net_ionic: null,
    notes: spec.notes || [],
    alternatives: [],
  };
}

function noReactionResult(base, spec) {
  return {
    ok: true,
    outcome: 'no_reaction',
    predicted: false,
    input: base.rawInput,
    reactants: base.reactants,
    products: [],
    reactant_names: namesFor(base.reactants),
    product_names: [],
    reactant_records: [],
    product_records: [],
    reactants_with_states: [],
    products_with_states: [],
    product_coefficients: [],
    reactant_coefficients: [],
    coefficients: [],
    equation: null,
    equation_with_states: null,
    display: 'No reaction',
    latex: null,
    ast: null,
    reaction_type: spec.reaction_type || null,
    reaction_types: spec.reaction_types || (spec.reaction_type ? [spec.reaction_type] : []),
    confidence: spec.confidence || 'high',
    explanation: spec.explanation,
    reason_code: spec.reason_code || 'no_reaction',
    reason: spec.explanation,
    rules: spec.rules || [],
    conditions_text: base.conditions ? base.conditions.text : '',
    states: { reactants: [], products: [] },
    net_ionic: null,
    notes: spec.notes || [],
    alternatives: spec.alternatives || [],
  };
}

function finalizePrediction(base, spec, reactParsed, conditions) {
  // Rules may override the reactant list (e.g. adding H+ or OH- for redox).
  let rSpecies = reactParsed;
  let rLabels;
  if (spec.reactants_override) {
    rLabels = spec.reactants_override.slice();
  } else {
    rLabels = reactParsed.map(r => r.formula);
  }
  const pLabels = spec.products.slice();
  let bal;
  if (spec.terms) {
    // A rule already combined half-reactions into exact terms; verify them.
    const rTerms = spec.terms.reactants;
    const pTerms = spec.terms.products;
    const rL = rTerms.map(t => t.formula);
    const pL = pTerms.map(t => t.formula);
    const rC = rTerms.map(t => t.coeff);
    const pC = pTerms.map(t => t.coeff);
    const parsedAll = [...rL, ...pL].map(f => parseFormula(f));
    const totals = {};
    let chargeTotal = 0;
    parsedAll.forEach((p, i) => {
      const sign = i < rL.length ? -1 : 1;
      const coef = i < rL.length ? rC[i] : pC[i - rL.length];
      for (const [el, cnt] of Object.entries(p.elements)) totals[el] = (totals[el] || 0) + sign * coef * cnt;
      chargeTotal += sign * coef * p.charge;
    });
    const ok = Object.values(totals).every(v => v === 0) && chargeTotal === 0;
    if (!ok) {
      return cannotResult(base, { reason_code: 'balance_failed', reason: 'Half-reaction combination failed atom/charge verification.', reaction_type: spec.reaction_type, rules: spec.rules || [] });
    }
    const arrow = spec.arrow_kind === 'equilibrium' ? '⇌' : '→';
    const lhs = rL.map((f, i) => `${rC[i] === 1 ? '' : rC[i]}${f}`).join(' + ');
    const rhs = pL.map((f, i) => `${pC[i] === 1 ? '' : pC[i]}${f}`).join(' + ');
    bal = {
      ok: true, reactants: rL, products: pL,
      reactant_coefficients: rC, product_coefficients: pC,
      coefficients: [...rC, ...pC],
      equation: `${lhs} ${arrow} ${rhs}`,
      ascii: `${lhs} -> ${rhs}`,
      latex: `\\ce{${lhs} -> ${rhs}}`,
      arrow, verified: true, atom_totals: Object.fromEntries(Object.entries(totals).map(([k, v]) => [k, Number(v)])),
      charge_total: Number(chargeTotal), steps: [],
    };
    // Keep reactants in the order the user wrote them where possible.
    const inputOrder = new Map(base.reactants.map((f, i) => [f, i]));
    const orderOf = (f) => (inputOrder.has(f) ? inputOrder.get(f) : 1000);
    const paired = rL.map((f, i) => ({ f, c: rC[i] })).sort((x, y) => orderOf(x.f) - orderOf(y.f));
    rLabels.length = 0;
    rLabels.push(...paired.map(x => x.f));
    bal.reactants = paired.map(x => x.f);
    bal.reactant_coefficients = paired.map(x => x.c);
    bal.coefficients = [...bal.reactant_coefficients, ...bal.product_coefficients];
    const lhs2 = bal.reactants.map((f, i) => `${bal.reactant_coefficients[i] === 1 ? '' : bal.reactant_coefficients[i]}${f}`).join(' + ');
    const rhs2 = bal.products.map((f, i) => `${bal.product_coefficients[i] === 1 ? '' : bal.product_coefficients[i]}${f}`).join(' + ');
    bal.equation = `${lhs2} ${bal.arrow} ${rhs2}`;
    bal.ascii = `${lhs2} -> ${rhs2}`;
    bal.latex = `\\ce{${lhs2} -> ${rhs2}}`;
  } else {
    try {
      bal = balanceReaction(rLabels, pLabels, { arrow: spec.arrow_kind === 'equilibrium' ? '⇌' : '→', latexArrow: spec.arrow_kind === 'equilibrium' ? '<=>' : '->' });
    } catch (err) {
      return cannotResult(base, {
        reason_code: 'balance_failed',
        reason: `Predicted products could not be balanced atom/charge-conservation-wise: ${err.message}`,
        reaction_type: spec.reaction_type,
        rules: spec.rules || [],
      });
    }
  }
  // States
  const rParsedLabels = rLabels.map(s => parseFormula(s));
  const rStates = spec.reactants_override ? rParsedLabels.map(p => stateFor(p.formula) || (spec.aqueous && solubility(p).category === 'soluble' ? 'aq' : null)) : reactantStateMap(spec, rParsedLabels, conditions);
  const pStates = productStateMap(spec, pLabels, conditions);
  const fmt = formatReaction({
    reactants: rLabels,
    products: pLabels,
    reactant_coefficients: bal.reactant_coefficients,
    product_coefficients: bal.product_coefficients,
    states: { reactants: rStates, products: pStates },
    arrow: bal.arrow,
    arrow_kind: spec.arrow_kind || 'rightarrow',
    conditions_text: spec.conditions_text || '',
  });
  const productsWithStates = pLabels.map((p, i) => withState(p, pStates[i]));
  const reactantsWithStates = rLabels.map((p, i) => withState(p, rStates[i]));
  // Net ionic equation
  let netIonic = null;
  if (spec.already_ionic) {
    netIonic = {
      ok: true, ionic: true, outcome: 'reaction',
      equation: bal.equation, display: fmt.display, latex: fmt.latex,
      complete_ionic: { equation: bal.equation, display: fmt.display, latex: fmt.latex },
      net_ionic: { equation: bal.equation, display: fmt.display, latex: fmt.latex },
      spectators: [], spectator_display: [], spectator_names: [],
    };
  } else if (!spec.no_net_ionic && spec.aqueous) {
    try {
      const ni = netIonicEquation({
        reactants: rLabels, products: pLabels,
        reactant_coefficients: bal.reactant_coefficients,
        product_coefficients: bal.product_coefficients,
      });
      if (ni.ok && ni.ionic) netIonic = ni;
    } catch { netIonic = null; }
  }
  const result = {
    ok: true,
    outcome: 'reaction',
    predicted: true,
    input: base.rawInput,
    reactants: rLabels,
    products: pLabels,
    reactants_with_states: reactantsWithStates,
    products_with_states: productsWithStates,
    reactant_coefficients: bal.reactant_coefficients,
    product_coefficients: bal.product_coefficients,
    coefficients: bal.coefficients,
    equation: bal.equation,
    equation_with_states: fmt.equation_with_states,
    display: fmt.display,
    display_with_states: fmt.display_with_states,
    latex: fmt.latex,
    latex_with_states: fmt.latex_with_states,
    ascii: bal.ascii,
    ast: fmt.ast,
    arrow: bal.arrow,
    reaction_type: spec.reaction_type || 'unknown',
    reaction_types: spec.reaction_types || (spec.reaction_type ? [spec.reaction_type] : []),
    confidence: spec.confidence || 'medium',
    explanation: spec.explanation || '',
    rules: spec.rules || [],
    conditions_text: spec.conditions_text || '',
    states: { reactants: rStates, products: pStates },
    net_ionic: netIonic,
    notes: spec.notes || [],
    alternatives: spec.alternatives || [],
    half_reactions: spec.half_reactions || [],
    verified: bal.verified,
    atom_totals: bal.atom_totals,
    charge_total: bal.charge_total,
    steps: bal.steps,
  };
  annotateReactionNames(result, { states: { reactants: rStates, products: pStates } });
  return result;
}

/**
 * Predict the products of a reaction from its reactants.
 * Accepts a string ("CH4 + O2", "CaCO3", "CH4 + O2 ->"), an array of
 * formulas, or an object { reactants, conditions }.
 */
export function predictProducts(input, options = {}) {
  let parsedInput;
  try {
    parsedInput = parseInput(input, options);
  } catch (err) {
    return {
      ok: false, outcome: 'error', predicted: false, error: err.message,
      input: formatInputString(input), reactants: [], products: [],
      reactant_names: [], product_names: [], reactant_records: [], product_records: [],
      reaction_type: null,
      confidence: null, explanation: err.message, rules: [], notes: [],
    };
  }
  const { reactParsed, prodParsed, conditions, productsGiven } = parsedInput;
  const base = {
    rawInput: parsedInput.rawInput,
    reactants: reactParsed.map(r => r.formula),
    conditions,
  };
  if (!reactParsed.length) {
    return cannotResult(base, { reason_code: 'no_reactants', reason: 'No reactants were supplied.' });
  }
  if (productsGiven) {
    // Balance the supplied equation and report it without separate prediction.
    try {
      const bal = balanceReaction(reactParsed.map(r => r.formula), prodParsed.map(p => p.formula), { arrow: conditions ? '→' : '→' });
      const fmt = formatReaction({
        reactants: reactParsed.map(r => r.formula), products: prodParsed.map(p => p.formula),
        reactant_coefficients: bal.reactant_coefficients, product_coefficients: bal.product_coefficients,
      });
      const result = {
        ok: true, outcome: 'reaction', predicted: false, given_products: true,
        input: parsedInput.rawInput,
        reactants: bal.reactants, products: bal.products,
        reactant_coefficients: bal.reactant_coefficients,
        product_coefficients: bal.product_coefficients,
        coefficients: bal.coefficients,
        equation: bal.equation, equation_with_states: fmt.equation_with_states,
        display: fmt.display, latex: fmt.latex, ascii: bal.ascii, ast: fmt.ast,
        reaction_type: 'balanced_equation',
        reaction_types: ['balanced_equation'],
        confidence: 'high',
        explanation: 'Products were supplied; the equation has been balanced by exact atom and charge conservation.',
        rules: [], conditions_text: conditions.text || '',
        states: { reactants: [], products: [] },
        net_ionic: null, notes: [], alternatives: [], verified: bal.verified,
        atom_totals: bal.atom_totals, charge_total: bal.charge_total, steps: bal.steps,
      };
      annotateReactionNames(result);
      return result;
    } catch (err) {
      return cannotResult(base, { reason_code: 'balance_failed', reason: `The supplied equation could not be balanced: ${err.message}` });
    }
  }
  const infos = reactParsed.map(makeInfo);
  const ctx = { reactants: infos, conditions, raw: parsedInput.rawInput };
  const candidates = [];
  const ruleErrors = [];
  for (const r of RULES) {
    let out;
    try {
      out = r.fn(ctx);
    } catch (err) {
      ruleErrors.push({ rule: r.id, error: err.message });
      out = null;
    }
    if (!out) continue;
    out.rule_order = candidates.length;
    out.__rule_id = r.id;
    candidates.push(out);
  }
  if (options.debug && ruleErrors.length) console.error('rule errors:', JSON.stringify(ruleErrors));
  if (!candidates.length) {
    return cannotResult(base, {
      reason_code: 'no_matching_rule',
      reason: `No built-in reaction rule matches ${base.reactants.join(' + ')}. Products cannot be predicted reliably; write the products explicitly to balance the equation.`,
      rules: [],
    });
  }
  const predictions = candidates.filter(c => c.__prediction);
  const noReacts = candidates.filter(c => c.__no_reaction);
  const cannots = candidates.filter(c => c.__cannot);
  const confRank = { high: 3, medium: 2, low: 1 };
  if (predictions.length) {
    predictions.sort((a, b) => (confRank[b.confidence || 'medium'] - confRank[a.confidence || 'medium']) || (a.rule_order - b.rule_order));
    return finalizePrediction(base, predictions[0], reactParsed, conditions);
  }
  if (noReacts.length) {
    noReacts.sort((a, b) => (confRank[b.confidence || 'high'] - confRank[a.confidence || 'high']) || (a.rule_order - b.rule_order));
    return noReactionResult(base, noReacts[0]);
  }
  return cannotResult(base, cannots[0]);
}

export function tryPredictProducts(input, options = {}) {
  try {
    return predictProducts(input, options);
  } catch (err) {
    return {
      ok: false, outcome: 'error', predicted: false, error: err.message,
      input: formatInputString(input), reactants: [], products: [],
      reactant_names: [], product_names: [], reactant_records: [], product_records: [],
    };
  }
}

export default { VERSION, predictProducts, tryPredictProducts };

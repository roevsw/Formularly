/**
 * Atomic weights and physical constants used by the stoichiometry engine.
 *
 * Atomic weights: IUPAC CIAAW Abridged Standard Atomic Weights 2024, based on
 * the "Atomic Weights 2021" report with the 2024 revisions for Gd, Lu and Zr.
 * Source: https://ciaaw.org/abridged-atomic-weights.htm
 * Elements without a standard atomic weight (Tc, Pm and the transuranium and
 * superheavy elements) carry the mass number of a representative isotope from
 * the CIAAW radioactive-elements compilation; those values are placeholders
 * for molar-mass arithmetic, not standard atomic weights.
 *
 * The table is generated from data/atomic_weights.json into
 * ../atomic-weights-data.js by scripts/build_atomic_weight_views.py, so the
 * browser and Python modules share identical values.
 */

import {
  ATOMIC_WEIGHT_SOURCE,
  ELEMENT_RECORDS as ELEMENTS,
  ATOMIC_WEIGHTS,
  ELEMENT_NAMES,
  ATOMIC_NUMBERS,
} from '../atomic-weights-data.js';

export { ATOMIC_WEIGHT_SOURCE, ELEMENTS, ATOMIC_WEIGHTS, ELEMENT_NAMES, ATOMIC_NUMBERS };

export function isElementSymbol(symbol) {
  return Object.prototype.hasOwnProperty.call(ATOMIC_WEIGHTS, symbol);
}

export function atomicWeight(symbol) {
  if (!isElementSymbol(symbol)) throw new Error(`Unknown element symbol: ${symbol}`);
  return ATOMIC_WEIGHTS[symbol];
}

// ---------------------------------------------------------------------------
// Physical constants
// ---------------------------------------------------------------------------
/** Avogadro constant, mol^-1 (exact in the 2019 SI). */
export const AVOGADRO = 6.02214076e23;

/** Molar gas constant, J mol^-1 K^-1 (exact, SI 2019 / CODATA 2018). */
export const GAS_CONSTANT = 8.31446261815324;

/** Standard atmosphere in pascals (exact). */
export const STANDARD_PRESSURE_PA = 101325;

/** Molar gas constant in L atm mol^-1 K^-1. */
export const GAS_CONSTANT_L_ATM = GAS_CONSTANT / 101.325;

/** Normal boiling point of water at 1 atm, used as the conventional STP temperature, K. */
export const STP_TEMPERATURE = 273.15;

/** Conventional STP pressure, atm. */
export const STP_PRESSURE_ATM = 1;

/** Molar volume of an ideal gas at 273.15 K and 1 atm, L/mol (22.41396954...). */
export const STP_MOLAR_VOLUME = GAS_CONSTANT_L_ATM * STP_TEMPERATURE / STP_PRESSURE_ATM;

/** IUPAC SATP temperature, K (298.15 K). */
export const SATP_TEMPERATURE = 298.15;

/** IUPAC SATP pressure, bar (1 bar = 100000 Pa). */
export const SATP_PRESSURE_BAR = 1;

/** Molar volume of an ideal gas at 298.15 K and 1 bar, L/mol (24.78957...). */
export const SATP_MOLAR_VOLUME = GAS_CONSTANT * SATP_TEMPERATURE / 100000 * 1000;

/** Molar mass of the electron, g/mol. */
export const ELECTRON_MASS = 0.000548579909065;

/** Default significant figures for stoichiometry results. */
export const DEFAULT_SIG_FIGS = 3;

/** Default significant figures for molar-mass display. */
export const MOLAR_MASS_SIG_FIGS = 5;

export default {
  ATOMIC_WEIGHT_SOURCE, ELEMENTS, ATOMIC_WEIGHTS, ELEMENT_NAMES, ATOMIC_NUMBERS,
  isElementSymbol, atomicWeight, AVOGADRO, GAS_CONSTANT, STANDARD_PRESSURE_PA,
  GAS_CONSTANT_L_ATM, STP_TEMPERATURE, STP_PRESSURE_ATM, STP_MOLAR_VOLUME,
  SATP_TEMPERATURE, SATP_PRESSURE_BAR, SATP_MOLAR_VOLUME, ELECTRON_MASS,
  DEFAULT_SIG_FIGS, MOLAR_MASS_SIG_FIGS,
};

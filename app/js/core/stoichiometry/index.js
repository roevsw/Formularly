/**
 * Stoichiometry engine — public entry point.
 *
 * Re-exports the atomic-weight table, formula and equation parsing, quantity
 * conversions, stoichiometry solvers and formatting helpers from one module.
 */

export * from './atomic-weights.js';
export * from './errors.js';
export * from './format.js';
export * from './formula.js';
export * from './quantities.js';
export * from './equation.js';
export * from './stoichiometry.js';

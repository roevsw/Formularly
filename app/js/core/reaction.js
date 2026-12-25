/**
 * Public entry point for the Formularly reaction engine.
 *
 * Pure ES module — no build step and no runtime dependencies. Import from
 * app/js/core/reaction.js:
 *
 *   import { predictProducts, balanceEquation, netIonicEquation } from './reaction.js';
 *
 * The same functions are available to Python through
 * equation_editor/reaction_predict.py; both implementations share
 * data/reaction_rules.json and return the same JSON structure.
 */
export * from './reaction-data.js';
export * from './reaction-formula.js';
export * from './reaction-balance.js';
export * from './reaction-ions.js';
export * from './reaction-netionic.js';
export * from './reaction-format.js';
export * from './reaction-predict.js';

export const REACTION_ENGINE_VERSION = '0.4.1.0';

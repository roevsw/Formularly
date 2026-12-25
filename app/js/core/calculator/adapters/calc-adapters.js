/**
 * Formularly calculator adapter layer — public entry point.
 *
 * Re-exports the canonical IR, the text/LaTeX input adapter and the editor
 * AST bridge so the calculator UI only needs one import:
 *
 *   import { parseCalculatorInput, fromEditorAst, toEditorAst, buildInsertion }
 *     from './core/calc-adapters.js';
 */

export * from './calc-errors.js';
export * from './calc-ir.js';
export * from './calc-input.js';
export * from './calc-bridge.js';

export { default as calcErrors } from './calc-errors.js';
export { default as calcIR } from './calc-ir.js';
export { default as calcInput } from './calc-input.js';
export { default as calcBridge } from './calc-bridge.js';

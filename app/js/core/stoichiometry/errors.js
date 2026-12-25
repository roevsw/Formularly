/**
 * Error types shared by the chemistry modules.
 *
 * Every error thrown by the stoichiometry engine is a ChemError with a stable
 * machine-readable `code`, so callers (the calculator UI, the HTTP API and the
 * MCP server) can branch on the kind of failure and show the real reason.
 */

export class ChemError extends Error {
  constructor(message, code = 'CHEM_ERROR') {
    super(message);
    this.name = 'ChemError';
    this.code = code;
  }
}

export class FormulaError extends ChemError {
  constructor(message) {
    super(message, 'FORMULA_ERROR');
    this.name = 'FormulaError';
  }
}

export class EquationError extends ChemError {
  constructor(message) {
    super(message, 'EQUATION_ERROR');
    this.name = 'EquationError';
  }
}

export class StoichiometryError extends ChemError {
  constructor(message) {
    super(message, 'STOICHIOMETRY_ERROR');
    this.name = 'StoichiometryError';
  }
}

export default { ChemError, FormulaError, EquationError, StoichiometryError };

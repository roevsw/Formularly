/**
 * Error types shared by the symbolic engine.
 */

export class CasError extends Error {
  constructor(message, code = 'cas_error', extra = {}) {
    super(message);
    this.name = 'CasError';
    this.code = code;
    Object.assign(this, extra);
  }
}

export class ParseError extends CasError {
  constructor(message, position = 0, source = '') {
    const where = Number.isFinite(position) ? ` at position ${position}` : '';
    super(`${message}${where}`, 'parse_error', { position, source });
    this.name = 'ParseError';
  }
}

export class DivisionByZeroError extends CasError {
  constructor(message = 'Division by zero') {
    super(message, 'division_by_zero');
    this.name = 'DivisionByZeroError';
  }
}

export class LimitError extends CasError {
  constructor(message = 'Expression is too large to expand') {
    super(message, 'limit');
    this.name = 'LimitError';
  }
}

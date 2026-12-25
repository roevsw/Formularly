/**
 * Structured errors for the calculator numeric core.
 *
 * Every failure carries a stable machine-readable `code` so the interface can
 * translate it into a sentence in the user's language instead of leaking an
 * internal message. `toJSON()` produces a plain object ready for the service
 * bridge.
 */

export const ErrorCodes = Object.freeze({
  DIVISION_BY_ZERO: 'division_by_zero',
  DOMAIN_ERROR: 'domain_error',
  OVERFLOW: 'overflow',
  UNDERFLOW: 'underflow',
  INVALID_INPUT: 'invalid_input',
  INVALID_PRECISION: 'invalid_precision',
  INVALID_ROUNDING: 'invalid_rounding',
  RANGE_ERROR: 'range_error',
  NOT_INTEGER: 'not_integer',
  UNDEFINED: 'undefined',
  INTERNAL: 'internal',
});

export class CalcError extends Error {
  /**
   * @param {string} code  one of ErrorCodes
   * @param {string} message  human-readable, ends without a full stop
   * @param {object} [details]  optional structured context (operand, limit, ...)
   */
  constructor(code, message, details = {}) {
    super(message);
    this.name = 'CalcError';
    this.code = code;
    this.details = details;
  }

  toJSON() {
    return {
      code: this.code,
      message: this.message,
      ...(Object.keys(this.details).length ? { details: this.details } : {}),
    };
  }
}

export function calcError(code, message, details) {
  return new CalcError(code, message, details);
}

export function divisionByZero(details) {
  return new CalcError(ErrorCodes.DIVISION_BY_ZERO, 'Division by zero', details);
}

export function domainError(message, details) {
  return new CalcError(ErrorCodes.DOMAIN_ERROR, message, details);
}

export function invalidInput(message, details) {
  return new CalcError(ErrorCodes.INVALID_INPUT, message, details);
}

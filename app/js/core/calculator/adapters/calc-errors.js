/**
 * Error types shared by the calculator adapter layer.
 *
 * Every error carries a stable machine-readable `code`. Input errors also carry
 * the offending `position` (zero-based offset), one-based `line` and `column`
 * in the source text. Adapter errors carry the `path` of the editor-AST node
 * that could not be converted.
 */

export class CalcError extends Error {
  constructor(code, message, details = {}) {
    super(message);
    this.name = 'CalcError';
    this.code = code;
    for (const [key, value] of Object.entries(details)) {
      if (value !== undefined && value !== null) this[key] = value;
    }
  }

  toJSON() {
    const out = { name: this.name, code: this.code, message: this.message };
    for (const key of ['position', 'line', 'column', 'length', 'path']) {
      if (this[key] !== undefined) out[key] = this[key];
    }
    return out;
  }
}

export class CalcInputError extends CalcError {
  constructor(code, message, details = {}) {
    super(code, message, details);
    this.name = 'CalcInputError';
  }
}

export class CalcAdapterError extends CalcError {
  constructor(code, message, details = {}) {
    super(code, message, details);
    this.name = 'CalcAdapterError';
  }
}

/** Translate a zero-based offset in `source` to one-based line/column. */
export function positionInfo(source, offset) {
  const text = String(source ?? '');
  const pos = Math.max(0, Math.min(Number.isFinite(offset) ? offset : 0, text.length));
  let line = 1;
  let column = 1;
  for (let i = 0; i < pos; i++) {
    if (text[i] === '\n') {
      line += 1;
      column = 1;
    } else {
      column += 1;
    }
  }
  return { position: pos, line, column };
}

/** Build a CalcInputError whose message ends with the line/column location. */
export function inputError(code, detail, source, offset, extra = {}) {
  const text = source == null ? null : String(source);
  if (text == null) {
    const pos = Number.isFinite(offset) ? offset : 0;
    return new CalcInputError(code, `${detail} at position ${pos}`, { position: pos, ...extra });
  }
  const info = positionInfo(text, offset);
  return new CalcInputError(code, `${detail} at line ${info.line}, column ${info.column}`, { ...info, ...extra });
}

export default { CalcError, CalcInputError, CalcAdapterError, positionInfo, inputError };

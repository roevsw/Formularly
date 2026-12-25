/**
 * LaTeX and plain-text serialisation for canonical expressions.
 */

import { Rational } from './rational.js';
import { num, mul, pow, add, exprKey } from './expr.js';

const GREEK_COMMANDS = {
  alpha: '\\alpha', beta: '\\beta', gamma: '\\gamma', delta: '\\delta',
  epsilon: '\\varepsilon', zeta: '\\zeta', eta: '\\eta', theta: '\\theta',
  iota: '\\iota', kappa: '\\kappa', lambda: '\\lambda', mu: '\\mu', nu: '\\nu',
  xi: '\\xi', omicron: 'o', pi: '\\pi', rho: '\\rho', sigma: '\\sigma',
  tau: '\\tau', upsilon: '\\upsilon', phi: '\\varphi', chi: '\\chi',
  psi: '\\psi', omega: '\\omega',
  Gamma: '\\Gamma', Delta: '\\Delta', Theta: '\\Theta', Lambda: '\\Lambda',
  Xi: '\\Xi', Pi: '\\Pi', Sigma: '\\Sigma', Upsilon: '\\Upsilon',
  Phi: '\\Phi', Psi: '\\Psi', Omega: '\\Omega',
};

const LATEX_FUNCTIONS = new Set([
  'sin', 'cos', 'tan', 'cot', 'sec', 'csc',
  'sinh', 'cosh', 'tanh', 'coth', 'sech', 'csch',
  'ln', 'log', 'exp',
]);

const LATEX_INVERSE = {
  asin: '\\arcsin', acos: '\\arccos', atan: '\\arctan', acot: '\\arccot',
  asec: '\\arcsec', acsc: '\\arccsc',
  asinh: '\\operatorname{arsinh}', acosh: '\\operatorname{arcosh}', atanh: '\\operatorname{artanh}',
};

const OPERATOR_NAMES = new Set([
  'sign', 'floor', 'ceil', 'round', 'gcd', 'lcm', 'min', 'max', 'nCr', 'nPr',
  'factorial',
]);

const LATEX_OP_NAMES = {
  sign: '\\operatorname{sign}',
  floor: '\\operatorname{floor}',
  ceil: '\\operatorname{ceil}',
  round: '\\operatorname{round}',
  gcd: '\\gcd',
  lcm: '\\operatorname{lcm}',
  min: '\\min',
  max: '\\max',
  nCr: '\\operatorname{nCr}',
  nPr: '\\operatorname{nPr}',
};

function splitSign(expr) {
  if (expr.type === 'num') {
    if (expr.value.isNegative()) return { negative: true, abs: num(expr.value.neg()) };
    return { negative: false, abs: expr };
  }
  if (expr.type === 'mul' && expr.factors[0].type === 'num' && expr.factors[0].value.isNegative()) {
    const c = expr.factors[0].value.neg();
    const rest = expr.factors.slice(1);
    const factors = c.isOne() ? rest : [num(c), ...rest];
    const abs = factors.length === 1 ? factors[0] : mul(...factors);
    return { negative: true, abs };
  }
  return { negative: false, abs: expr };
}

function latexNumber(r) {
  if (r.isNegative()) return `-${latexNumber(r.neg())}`;
  if (r.d === 1n) return r.n.toString();
  return `\\frac{${r.n}}{${r.d}}`;
}

function escapeTextSubscript(sub) {
  return String(sub).replace(/([{}_])/g, (m) => `\\${m}`);
}

function latexSymbol(name) {
  if (name === 'pi') return '\\pi';
  if (name === 'infinity') return '\\infty';
  if (name === 'theta') return '\\theta';
  if (Object.prototype.hasOwnProperty.call(GREEK_COMMANDS, name)) return GREEK_COMMANDS[name];
  const underscore = name.indexOf('_');
  if (underscore > 0) {
    const base = name.slice(0, underscore);
    const sub = name.slice(underscore + 1);
    const baseLatex = latexSymbol(base);
    return `${baseLatex}_{${escapeTextSubscript(sub)}}`;
  }
  if ([...name].length === 1) return name;
  return `\\mathrm{${name}}`;
}

function joinParts(parts) {
  return parts.filter((p) => p !== '').join(' ');
}

function renderProductLatex(parts) {
  if (parts.length === 0) return '1';
  const rendered = parts.map((p) => renderLatex(p, 2));
  return joinParts(rendered);
}

function renderLatexMul(expr) {
  let factors = expr.factors.slice();
  let coeff = new Rational(1n);
  if (factors.length > 0 && factors[0].type === 'num') {
    coeff = factors[0].value;
    factors = factors.slice(1);
  }
  const negative = coeff.isNegative();
  const absCoeff = coeff.abs();
  const positive = [];
  const denominator = [];
  for (const f of factors) {
    if (f.type === 'pow' && f.exp.type === 'num' && f.exp.value.isNegative()) {
      const posExp = f.exp.value.neg();
      denominator.push(posExp.isOne() ? f.base : pow(f.base, num(posExp)));
    } else {
      positive.push(f);
    }
  }
  const hasDenominator = denominator.length > 0 || absCoeff.d !== 1n;
  if (!hasDenominator) {
    const parts = [];
    if (!absCoeff.isOne()) parts.push(num(absCoeff));
    parts.push(...positive);
    const body = renderProductLatex(parts);
    return (negative ? '-' : '') + body;
  }
  const numParts = [];
  if (absCoeff.n !== 1n) numParts.push(num(absCoeff.n));
  numParts.push(...positive);
  const denParts = [];
  if (absCoeff.d !== 1n) denParts.push(num(absCoeff.d));
  denParts.push(...denominator);
  const numerator = numParts.length === 0 ? '1' : renderProductLatex(numParts);
  const denominatorText = renderProductLatex(denParts);
  return `${negative ? '-' : ''}\\frac{${numerator}}{${denominatorText}}`;
}

function latexBaseForPower(base) {
  if (base.type === 'sym') return latexSymbol(base.name);
  if (base.type === 'num' && base.value.isInteger() && base.value.isPositive()) {
    return base.value.n.toString();
  }
  return `\\left(${renderLatex(base, 0)}\\right)`;
}

function renderLatexPow(expr) {
  const { base, exp } = expr;
  if (exp.type === 'num') {
    const v = exp.value;
    if (v.isOne()) return renderLatex(base, 3);
    if (v.equals(new Rational(1n, 2n))) return `\\sqrt{${renderLatex(base, 0)}}`;
    if (v.d === 1n && v.n === 1n) return renderLatex(base, 3);
    if (v.n === 1n && v.d > 1n) return `\\sqrt[${v.d}]{${renderLatex(base, 0)}}`;
    if (v.n === -1n && v.d === 1n) {
      return `\\frac{1}{${renderLatex(base, 2)}}`;
    }
    if (v.n === -1n && v.d === 2n) {
      return `\\frac{1}{\\sqrt{${renderLatex(base, 0)}}}`;
    }
    if (v.isNegative() && v.isInteger()) {
      const positiveExp = num(v.neg());
      const positivePow = pow(base, positiveExp);
      return `\\frac{1}{${renderLatex(positivePow, 2)}}`;
    }
  }
  const baseText = latexBaseForPower(base);
  const expText = renderLatex(exp, 0);
  return `${baseText}^{${expText}}`;
}

function latexFunction(expr) {
  const { name, args } = expr;
  if (name === 'abs') {
    return `\\left|${renderLatex(args[0], 0)}\\right|`;
  }
  if (name === 'factorial') {
    const inner = renderLatex(args[0], 3);
    const needsParens = args[0].type === 'add' || args[0].type === 'mul' || (args[0].type === 'num' && args[0].value.d !== 1n);
    return `${needsParens ? `\\left(${renderLatex(args[0], 0)}\\right)` : inner}!`;
  }
  if (name === 'sqrt') return `\\sqrt{${renderLatex(args[0], 0)}}`;
  if (name === 'cbrt') return `\\sqrt[3]{${renderLatex(args[0], 0)}}`;
  if (name === 'log') {
    if (args.length === 1) return `\\log(${renderLatex(args[0], 0)})`;
    return `\\log_{${renderLatex(args[1], 0)}}(${renderLatex(args[0], 0)})`;
  }
  if (name === 'nCr' && args.length === 2) {
    return `\\operatorname{nCr}(${renderLatex(args[0], 0)}, ${renderLatex(args[1], 0)})`;
  }
  if (name === 'floor' && args.length === 1) return `\\operatorname{floor}(${renderLatex(args[0], 0)})`;
  if (name === 'ceil' && args.length === 1) return `\\operatorname{ceil}(${renderLatex(args[0], 0)})`;
  let cmd;
  if (LATEX_FUNCTIONS.has(name)) cmd = `\\${name}`;
  else if (LATEX_INVERSE[name]) cmd = LATEX_INVERSE[name];
  else if (LATEX_OP_NAMES[name]) cmd = LATEX_OP_NAMES[name];
  else if ([...name].length === 1) cmd = name;
  else cmd = `\\operatorname{${name}}`;
  const argText = args.map((a) => renderLatex(a, 0)).join(', ');
  return `${cmd}(${argText})`;
}

/**
 * Serialises an expression to LaTeX. The output only uses commands accepted
 * by Formularly's LaTeX parser and by this module's own parser.
 */
export function renderLatex(expr, parentPrec = 0) {
  let text;
  let prec = 4;
  switch (expr.type) {
    case 'num':
      text = latexNumber(expr.value);
      prec = expr.value.d === 1n ? 4 : 4;
      break;
    case 'sym':
      text = latexSymbol(expr.name);
      prec = 4;
      break;
    case 'add': {
      const parts = [];
      let first = true;
      for (const term of expr.terms) {
        const { negative, abs } = splitSign(term);
        if (first) {
          if (negative) parts.push('-');
          parts.push(renderLatex(abs, 1));
          first = false;
        } else {
          parts.push(negative ? ' - ' : ' + ');
          parts.push(renderLatex(abs, 1));
        }
      }
      text = parts.join('');
      prec = 1;
      break;
    }
    case 'mul':
      text = renderLatexMul(expr);
      prec = 2;
      break;
    case 'pow':
      text = renderLatexPow(expr);
      prec = 3;
      break;
    case 'func':
      text = latexFunction(expr);
      prec = 4;
      break;
    default:
      text = '';
  }
  if (parentPrec > prec) return `\\left(${text}\\right)`;
  return text;
}

export function toLatex(input) {
  return renderLatex(input, 0);
}

// ---------------------------------------------------------------------------
// Plain text serialisation
// ---------------------------------------------------------------------------

function textNumber(r) {
  if (r.isNegative()) return `-${textNumber(r.neg())}`;
  if (r.d === 1n) return r.n.toString();
  return `${r.n}/${r.d}`;
}

function textSymbol(name) {
  if (name === 'pi') return 'pi';
  if (name === 'infinity') return 'Infinity';
  return name;
}

function renderText(expr, parentPrec = 0) {
  let body;
  let prec = 4;
  switch (expr.type) {
    case 'num':
      body = textNumber(expr.value);
      prec = 4;
      break;
    case 'sym':
      body = textSymbol(expr.name);
      prec = 4;
      break;
    case 'add': {
      const parts = [];
      let first = true;
      for (const term of expr.terms) {
        const { negative, abs } = splitSign(term);
        if (first) {
          if (negative) parts.push('-');
          parts.push(renderText(abs, 1));
          first = false;
        } else {
          parts.push(negative ? ' - ' : ' + ');
          parts.push(renderText(abs, 1));
        }
      }
      body = parts.join('');
      prec = 1;
      break;
    }
    case 'mul': {
      let factors = expr.factors.slice();
      let coeff = new Rational(1n);
      if (factors.length > 0 && factors[0].type === 'num') {
        coeff = factors[0].value;
        factors = factors.slice(1);
      }
      const negative = coeff.isNegative();
      const absCoeff = coeff.abs();
      const pieces = [];
      if (!absCoeff.isOne()) pieces.push(textNumber(absCoeff));
      for (const f of factors) pieces.push(renderText(f, 2));
      body = (negative ? '-' : '') + pieces.join('*');
      prec = 2;
      break;
    }
    case 'pow': {
      const { base, exp } = expr;
      const baseText = base.type === 'sym' || (base.type === 'num' && base.value.isInteger() && base.value.isPositive())
        ? renderText(base, 4)
        : `(${renderText(base, 0)})`;
      const expText = exp.type === 'num' && exp.value.isInteger() && exp.value.isPositive()
        ? exp.value.n.toString()
        : `(${renderText(exp, 0)})`;
      body = `${baseText}^${expText}`;
      prec = 3;
      break;
    }
    case 'func': {
      const { name, args } = expr;
      if (name === 'abs') body = `abs(${renderText(args[0], 0)})`;
      else if (name === 'factorial') body = `factorial(${renderText(args[0], 0)})`;
      else if (name === 'sqrt') body = `sqrt(${renderText(args[0], 0)})`;
      else body = `${name}(${args.map((a) => renderText(a, 0)).join(', ')})`;
      prec = 4;
      break;
    }
    default:
      body = '';
  }
  if (parentPrec > prec) return `(${body})`;
  return body;
}

export function toText(input) {
  return renderText(input, 0);
}

export default { toLatex, toText, renderLatex };

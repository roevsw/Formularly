/**
 * LaTeX and plain-text serialization for expression trees and equations.
 * The emitted LaTeX stays within the subset understood by the editor's
 * LaTeX parser: \\frac, \\sqrt, ^{...}, \\left...\\right, \\operatorname,
 * \\begin{pmatrix}, \\pi, \\cdot, and the standard function commands.
 */

import * as R from './rational.js';
import * as A from './ast.js';

const GREEK_TO_LATEX = {
  'α': '\\alpha', 'β': '\\beta', 'γ': '\\gamma', 'δ': '\\delta', 'ε': '\\epsilon',
  'ζ': '\\zeta', 'η': '\\eta', 'θ': '\\theta', 'ι': '\\iota', 'κ': '\\kappa',
  'λ': '\\lambda', 'μ': '\\mu', 'ν': '\\nu', 'ξ': '\\xi', 'ο': '\\omicron',
  'π': '\\pi', 'ρ': '\\rho', 'σ': '\\sigma', 'ς': '\\varsigma', 'τ': '\\tau',
  'υ': '\\upsilon', 'φ': '\\phi', 'χ': '\\chi', 'ψ': '\\psi', 'ω': '\\omega',
  'Γ': '\\Gamma', 'Δ': '\\Delta', 'Θ': '\\Theta', 'Λ': '\\Lambda', 'Ξ': '\\Xi',
  'Σ': '\\Sigma', 'Υ': '\\Upsilon', 'Φ': '\\Phi', 'Ψ': '\\Psi', 'Ω': '\\Omega',
};

const LATEX_FUNCTIONS = {
  sin: '\\sin', cos: '\\cos', tan: '\\tan', cot: '\\cot', sec: '\\sec', csc: '\\csc',
  asin: '\\arcsin', acos: '\\arccos', atan: '\\arctan', acot: '\\operatorname{arccot}',
  asec: '\\operatorname{arcsec}', acsc: '\\operatorname{arccsc}',
  sinh: '\\sinh', cosh: '\\cosh', tanh: '\\tanh', coth: '\\coth', sech: '\\operatorname{sech}',
  csch: '\\operatorname{csch}', asinh: '\\operatorname{arsinh}', acosh: '\\operatorname{arcosh}',
  atanh: '\\operatorname{artanh}', exp: '\\exp', ln: '\\ln', log: '\\log', log10: '\\log_{10}',
  log2: '\\log_{2}', nCr: '\\operatorname{nCr}', nPr: '\\operatorname{nPr}',
  gcd: '\\operatorname{gcd}', lcm: '\\operatorname{lcm}', mod: '\\operatorname{mod}',
  max: '\\max', min: '\\min', floor: '\\lfloor', ceil: '\\lceil', round: '\\operatorname{round}',
  sign: '\\operatorname{sign}', gamma: '\\Gamma', re: '\\operatorname{Re}', im: '\\operatorname{Im}',
  arg: '\\arg', conj: '\\overline',
};

function latexName(name) {
  let base = name;
  let sub = '';
  const us = name.indexOf('_');
  if (us >= 0) {
    base = name.slice(0, us);
    sub = name.slice(us + 1);
  }
  let out = '';
  for (const ch of base) out += GREEK_TO_LATEX[ch] || ch;
  if (sub) out += `_{${sub}}`;
  return out;
}

function fracLatex(n, d) {
  return `\\frac{${n}}{${d}}`;
}

function ratLatex(r) {
  if (R.isInteger(r)) return r.n.toString();
  const sign = r.n < 0n ? '-' : '';
  const n = r.n < 0n ? -r.n : r.n;
  return `${sign}${fracLatex(n.toString(), r.d.toString())}`;
}

/** Split a leading minus sign from an expression for clean addition spacing. */
function splitSign(node) {
  if (node.type === 'num' && node.value.n < 0n) {
    return { neg: true, node: A.num({ n: -node.value.n, d: node.value.d }) };
  }
  if (node.type === 'neg') {
    const inner = splitSign(node.arg);
    return { neg: !inner.neg, node: inner.node };
  }
  if (node.type === 'mul' && node.args.length > 0) {
    const first = node.args[0];
    if (first.type === 'num' && first.value.n < 0n) {
      const positive = A.mulList([
        A.num({ n: -first.value.n, d: first.value.d }),
        ...node.args.slice(1),
      ]);
      return { neg: true, node: positive };
    }
  }
  if (node.type === 'div' && node.num.type === 'num' && node.num.value.n < 0n) {
    return {
      neg: true,
      node: { type: 'div', num: A.num({ n: -node.num.value.n, d: node.num.value.d }), den: node.den },
    };
  }
  return { neg: false, node };
}

function precedenceOf(node) {
  switch (node.type) {
    case 'add': return 1;
    case 'mul': case 'div': case 'neg': return 2;
    case 'pow': return 3;
    case 'factorial': case 'percent': case 'degree': return 4;
    default: return 5;
  }
}

function wrapParens(text, wrap) {
  return wrap ? `\\left(${text}\\right)` : text;
}

function baseForPower(node) {
  switch (node.type) {
    case 'num': return !R.isInteger(node.value) || node.value.n < 0n;
    case 'add': case 'mul': case 'div': case 'neg': case 'pow': return true;
    default: return false;
  }
}

function latexNode(node, parentPrec = 0) {
  if (!A.isNode(node)) return String(node ?? '');
  switch (node.type) {
    case 'num':
      return ratLatex(node.value);
    case 'var':
      return latexName(node.name);
    case 'const':
      if (node.name === 'pi') return '\\pi';
      return node.name;
    case 'add': {
      const parts = [];
      let text = '';
      for (let i = 0; i < node.args.length; i += 1) {
        const { neg, node: term } = splitSign(node.args[i]);
        let body = latexNode(term, 1);
        if (term.type === 'add') body = wrapParens(body, true);
        if (i === 0) text = neg ? `-${body}` : body;
        else text += neg ? ` - ${body}` : ` + ${body}`;
      }
      return wrapParens(text, parentPrec > 1);
    }
    case 'mul': {
      const signed = splitSign(node);
      if (signed.neg) {
        const body = latexNode(signed.node, 2);
        return wrapParens(`-${body}`, parentPrec > 2 && signed.node.type !== 'num');
      }
      if (node.args.length === 0) return '1';
      let text = '';
      for (let i = 0; i < node.args.length; i += 1) {
        text += latexNode(node.args[i], 2);
      }
      return wrapParens(text, parentPrec > 2);
    }
    case 'div': {
      const signed = splitSign(node);
      if (signed.neg) {
        const d = signed.node;
        return wrapParens(`-${fracLatex(latexNode(d.num, 0), latexNode(d.den, 0))}`, parentPrec > 2);
      }
      return fracLatex(latexNode(node.num, 0), latexNode(node.den, 0));
    }
    case 'neg': {
      const inner = latexNode(node.arg, 2);
      return wrapParens(`-${inner}`, parentPrec > 2);
    }
    case 'pow': {
      // Unit-fraction exponents render as radicals: x^{1/3} -> \sqrt[3]{x}.
      if (node.exp.type === 'num' && node.exp.value.n === 1n && node.exp.value.d > 1n) {
        if (node.exp.value.d === 2n) return `\\sqrt{${latexNode(node.base, 0)}}`;
        return `\\sqrt[${node.exp.value.d.toString()}]{${latexNode(node.base, 0)}}`;
      }
      const baseText = baseForPower(node.base)
        ? wrapParens(latexNode(node.base, 0), true)
        : latexNode(node.base, 4);
      return `${baseText}^{${latexNode(node.exp, 0)}}`;
    }
    case 'call': {
      const name = node.name;
      if (name === 'sqrt') return `\\sqrt{${latexNode(node.args[0], 0)}}`;
      if (name === 'cbrt') return `\\sqrt[3]{${latexNode(node.args[0], 0)}}`;
      if (name === 'root') return `\\sqrt[${latexNode(node.args[0], 0)}]{${latexNode(node.args[1], 0)}}`;
      if (name === 'abs') return `\\left|${latexNode(node.args[0], 0)}\\right|`;
      if (name === 'log' && node.args.length === 2) {
        return `\\log_{${latexNode(node.args[1], 0)}}\\left(${latexNode(node.args[0], 0)}\\right)`;
      }
      const cmd = LATEX_FUNCTIONS[name] || `\\operatorname{${name}}`;
      if (cmd === '\\overline' && node.args.length === 1) {
        return `\\overline{${latexNode(node.args[0], 0)}}`;
      }
      if (cmd === '\\lfloor' || cmd === '\\lceil') {
        const closing = cmd === '\\lfloor' ? '\\rfloor' : '\\rceil';
        return `${cmd} ${latexNode(node.args[0], 0)} ${closing}`;
      }
      const args = node.args.map((a) => latexNode(a, 0)).join(', ');
      return `${cmd}\\left(${args}\\right)`;
    }
    case 'factorial': {
      const inner = latexNode(node.arg, 4);
      return node.arg.type === 'add' || node.arg.type === 'mul' || node.arg.type === 'div'
        ? `${wrapParens(inner, true)}!`
        : `${inner}!`;
    }
    case 'percent': {
      const inner = latexNode(node.arg, 4);
      return `${inner}\\%`;
    }
    case 'degree': {
      const inner = latexNode(node.arg, 4);
      return `${inner}^{\\circ}`;
    }
    default:
      return '';
  }
}

export function toLatex(node, opts = {}) {
  const text = latexNode(node, 0);
  if (opts.display && text && !opts.noDelimiters) return `$$${text}$$`;
  return text;
}

export function equationToLatex(eq, opts = {}) {
  if (!eq) return '';
  if (eq.type === 'equation' || ('lhs' in eq && 'rhs' in eq)) {
    return `${toLatex(eq.lhs, opts)} = ${toLatex(eq.rhs, opts)}`;
  }
  return toLatex(eq, opts);
}

/** Serialize a list of solution nodes as `x = ..., x = ...`. */
export function solutionsToLatex(variable, nodes, opts = {}) {
  if (!nodes || nodes.length === 0) return '';
  const sep = opts.separator ?? ', ';
  return nodes.map((n) => `${variable} = ${toLatex(n, opts)}`).join(sep);
}

// ---------------------------------------------------------------------------
// Plain text serialization
// ---------------------------------------------------------------------------

function plainNode(node, parentPrec = 0) {
  if (!A.isNode(node)) return String(node ?? '');
  switch (node.type) {
    case 'num': {
      if (node.value.d === 1n) return node.value.n.toString();
      const sign = node.value.n < 0n ? '-' : '';
      const n = node.value.n < 0n ? -node.value.n : node.value.n;
      return wrapParensText(`${sign}${n.toString()}/${node.value.d.toString()}`, parentPrec > 2);
    }
    case 'var': return node.name;
    case 'const': return node.name;
    case 'add': {
      let text = '';
      for (let i = 0; i < node.args.length; i += 1) {
        const { neg, node: term } = splitSign(node.args[i]);
        let body = plainNode(term, 1);
        if (term.type === 'add') body = wrapParensText(body, true);
        if (i === 0) text = neg ? `-${body}` : body;
        else text += neg ? ` - ${body}` : ` + ${body}`;
      }
      return wrapParensText(text, parentPrec > 1);
    }
    case 'mul': {
      const signed = splitSign(node);
      if (signed.neg) {
        const body = plainNode(signed.node, 2);
        return wrapParensText(`-${body}`, parentPrec > 2 && signed.node.type !== 'num');
      }
      const pieces = node.args.map((f, i) => {
        const p = plainNode(f, 2);
        if (i === 0 && f.type === 'num' && !R.isInteger(f.value) && node.args.length > 1) return `(${p})`;
        return p;
      });
      let text = pieces[0] ?? '1';
      for (let i = 1; i < pieces.length; i += 1) {
        const prev = node.args[i - 1];
        const implicit = i === 1 && prev.type === 'num';
        text += (implicit ? '' : '*') + pieces[i];
      }
      return wrapParensText(text, parentPrec > 2);
    }
    case 'div': {
      const signed = splitSign(node);
      if (signed.neg) {
        const d = signed.node;
        return wrapParensText(`-${plainNode(d.num, 2)}/${plainNode(d.den, 3)}`, parentPrec > 2);
      }
      return wrapParensText(`${plainNode(node.num, 2)}/${plainNode(node.den, 3)}`, parentPrec > 2);
    }
    case 'neg': {
      const inner = plainNode(node.arg, 2);
      return wrapParensText(`-${inner}`, parentPrec > 2);
    }
    case 'pow': {
      const base = baseForPower(node.base) || node.base.type === 'call' && node.base.name === 'sqrt'
        ? wrapParensText(plainNode(node.base, 0), true)
        : plainNode(node.base, 4);
      return `${base}^${wrapParensText(plainNode(node.exp, 0), node.exp.type !== 'num' && node.exp.type !== 'var')}`;
    }
    case 'call': {
      const args = node.args.map((a) => plainNode(a, 0)).join(', ');
      if (node.name === 'abs') return `|${plainNode(node.args[0], 0)}|`;
      return `${node.name}(${args})`;
    }
    case 'factorial': return `${plainNode(node.arg, 4)}!`;
    case 'percent': return `${plainNode(node.arg, 4)}%`;
    case 'degree': return `${plainNode(node.arg, 4)}deg`;
    default: return '';
  }
}

function wrapParensText(text, wrap) {
  return wrap ? `(${text})` : text;
}

export function toPlain(node) {
  return plainNode(node, 0);
}

export function equationToPlain(eq) {
  if (!eq) return '';
  if (eq.type === 'equation' || ('lhs' in eq && 'rhs' in eq)) {
    return `${toPlain(eq.lhs)} = ${toPlain(eq.rhs)}`;
  }
  return toPlain(eq);
}

export function solutionsToPlain(variable, nodes, opts = {}) {
  const sep = opts.separator ?? ', ';
  return nodes.map((n) => `${variable} = ${toPlain(n)}`).join(sep);
}

/** Compact summary such as `x = 2, 3`. */
export function solutionsSummary(variable, nodes) {
  if (!nodes || nodes.length === 0) return 'No solutions';
  return `${variable} = ${nodes.map((n) => toPlain(n)).join(', ')}`;
}

export function matrixToLatex(rows) {
  const body = rows.map((row) => row.map((v) => (R.isRational(v) ? ratLatex(v) : String(v))).join(' & ')).join(' \\\\ ');
  return `\\begin{pmatrix} ${body} \\end{pmatrix}`;
}

export default {
  toLatex, equationToLatex, solutionsToLatex, toPlain, equationToPlain,
  solutionsToPlain, solutionsSummary, matrixToLatex,
};

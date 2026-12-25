/**
 * Formularly — equation transfer codec.
 *
 * Converts equations between the editor AST, LaTeX, plain text and chemistry
 * notation, and packs them into drag-and-drop / clipboard payloads shared by
 * the editor, the calculator, the history tape and the chemistry panel.
 */
import * as A from './ast.js';
import { parseLatex, toLatex } from './latex.js';
import { parseChemEquation, parseChemFormula } from './chemistry.js';
import { toMathML, parseMathML } from './mathml.js';

export const MIME = {
  AST: 'application/x-formularly-equation+json',
  EDITOR_AST: 'application/x-equation-editor+json',
  LATEX: 'application/x-formularly-latex',
  CHEM: 'application/x-formularly-chem',
  TEXT: 'text/plain',
  HTML: 'text/html',
};

export const MODES = ['calculate', 'solve', 'integrate', 'differentiate', 'balance', 'predict', 'simplify', 'factor', 'chem'];

const ARROW_RE = /(<=>|<->|<--|-->|<=|=>|->|<-|⇌|⇄|→|←|↔|⇒|⇐|⟺|⟹)/;
const ARROW_SPLIT_RE = /(<=>|<->|<--|-->|<=|=>|->|<-|⇌|⇄|→|←|↔|⇒|⇐|⟺|⟹)/g;

const PREFIX_MODES = {
  solve: 'solve', integrate: 'integrate', integral: 'integrate',
  differentiate: 'differentiate', diff: 'differentiate', derivative: 'differentiate',
  simplify: 'simplify', factor: 'factor', expand: 'factor',
  balance: 'balance', predict: 'predict',
};

// ---------------------------------------------------------------------------
// Small string helpers
// ---------------------------------------------------------------------------
const clean = s => String(s ?? '').replace(/\u00a0/g, ' ').trim();

export function stripOuterMath(input) {
  let s = clean(input);
  if (s.length >= 4 && s.startsWith('$$') && s.endsWith('$$')) return s.slice(2, -2).trim();
  if (s.length >= 4 && s.startsWith('\\[') && s.endsWith('\\]')) return s.slice(2, -2).trim();
  if (s.length >= 4 && s.startsWith('\\(') && s.endsWith('\\)')) return s.slice(2, -2).trim();
  if (s.length >= 2 && s.startsWith('$') && s.endsWith('$') && !s.startsWith('$$')) return s.slice(1, -1).trim();
  return s;
}

/** Return the contents of a whole-string \ce{...} or \pu{...}, or null. */
export function extractChemContent(input) {
  const s = clean(input);
  const m = s.match(/^\\(?:ce|pu)\s*\{/);
  if (!m) return null;
  let depth = 0;
  const start = s.indexOf('{');
  for (let i = start; i < s.length; i++) {
    if (s[i] === '{') depth++;
    else if (s[i] === '}') {
      depth--;
      if (depth === 0) return i === s.length - 1 ? s.slice(start + 1, i) : null;
    }
  }
  return null;
}

/** Split a reaction at its first arrow. */
export function splitReaction(input) {
  const s = clean(input);
  ARROW_SPLIT_RE.lastIndex = 0;
  const m = ARROW_SPLIT_RE.exec(s);
  if (!m) return null;
  return {
    arrow: m[0],
    left: s.slice(0, m.index).trim(),
    right: s.slice(m.index + m[0].length).trim(),
    before: s.slice(0, m.index),
    after: s.slice(m.index + m[0].length),
  };
}

function looksLikeReaction(input) {
  const s = clean(input);
  if (!s || /\\/.test(s)) return false;
  const parts = splitReaction(s);
  if (!parts || !parts.left) return false;
  if (!/[A-Z]/.test(parts.left)) return false;
  // Require at least one recognisable element formula (digit, charge, second letter or group).
  if (!/[A-Z][a-z]?(?:\d|\^|\{)|[A-Z][a-z]?[A-Z][a-z]?|[A-Z][a-z]?\(/.test(parts.left + ' ' + parts.right)) return false;
  return true;
}

function looksLikeChemFormula(input) {
  const s = clean(input);
  if (!s || s.length > 120) return false;
  if (/[\s+\-*/=<>\\{}]/.test(s.replace(/\^\{?\d*[+-]\}?$/, ''))) return false;
  const charge = '(?:\\^\\{?\\d*[+-]\\}?|[+-]\\d*|\\d*[+-])?';
  const unit = '[A-Z][a-z]?\\d*|\\([^()]+\\)\\d*|\\[[^\\]]+\\]\\d*';
  if (!new RegExp(`^(?:\\d+)?(?:${unit})+(?:[·.](?:\\d+)?(?:${unit})+)*${charge}$`).test(s)) return false;
  // Plain single letters or variable-like tokens are maths, not chemistry.
  return /[A-Z][a-z]?\d|\d|[A-Z][a-z][A-Z]|[A-Z][a-z]?\^/.test(s) && /[A-Z]/.test(s);
}

function hasBackslashCommand(s) {
  return /\\[a-zA-Z]/.test(s);
}

function stripLatexCommands(s) {
  return String(s || '').replace(/\\[a-zA-Z]+\*?/g, ' ');
}

export function hasTopLevelEquals(s) {
  let depth = 0;
  for (let i = 0; i < s.length; i++) {
    const ch = s[i];
    if (ch === '{' || ch === '[' || ch === '(') depth++;
    else if (ch === '}' || ch === ']' || ch === ')') depth = Math.max(0, depth - 1);
    else if (ch === '=' && depth === 0) {
      const prev = s[i - 1] || '', next = s[i + 1] || '';
      if (prev !== '<' && prev !== '>' && prev !== '!' && prev !== '=' && next !== '=') return true;
    }
  }
  return false;
}

export function inferMode(input) {
  const s = String(input ?? '');
  if (/\\i{1,3}nt(?![a-zA-Z])|∫/.test(s)) return 'integrate';
  if (
    /(?:^|[^a-zA-Z])(?:d|∂)\s*\/\s*d[a-zA-Z]/.test(s)
    || /\\frac\s*\{\s*(?:d|\\mathrm\{d\})\s*(?:\^\{?\d\}?)?\s*\}\s*\{\s*(?:d|\\mathrm\{d\})\s*[a-zA-Z]/.test(s)
    || /\\partial\b/.test(s)
  ) return 'differentiate';
  if (hasTopLevelEquals(s)) {
    const bare = stripLatexCommands(s);
    if (/[a-zA-Z]/.test(bare)) return 'solve';
  }
  return 'calculate';
}

function mapPrefix(word) {
  return PREFIX_MODES[String(word || '').toLowerCase()] || null;
}

// ---------------------------------------------------------------------------
// Unicode → LaTeX/plain normalisation and a small plain-maths parser
// ---------------------------------------------------------------------------
const GREEK_UNICODE = {
  'α': 'alpha', 'β': 'beta', 'γ': 'gamma', 'δ': 'delta', 'ε': 'epsilon', 'ζ': 'zeta', 'η': 'eta',
  'θ': 'theta', 'ι': 'iota', 'κ': 'kappa', 'λ': 'lambda', 'μ': 'mu', 'ν': 'nu', 'ξ': 'xi', 'ρ': 'rho',
  'σ': 'sigma', 'τ': 'tau', 'υ': 'upsilon', 'φ': 'phi', 'χ': 'chi', 'ψ': 'psi', 'ω': 'omega',
  'Γ': 'Gamma', 'Δ': 'Delta', 'Θ': 'Theta', 'Λ': 'Lambda', 'Ξ': 'Xi', 'Π': 'Pi', 'Σ': 'Sigma',
  'Φ': 'Phi', 'Ψ': 'Psi', 'Ω': 'Omega',
};
const SUP_MAP = { '⁰': '0', '¹': '1', '²': '2', '³': '3', '⁴': '4', '⁵': '5', '⁶': '6', '⁷': '7', '⁸': '8', '⁹': '9', '⁻': '-', '⁺': '+' };
const SUB_MAP = { '₀': '0', '₁': '1', '₂': '2', '₃': '3', '₄': '4', '₅': '5', '₆': '6', '₇': '7', '₈': '8', '₉': '9', '₋': '-', '₊': '+' };

export function normalizeUnicodeMath(input) {
  let s = String(input ?? '');
  s = s.replace(/[−–]/g, '-')
    .replace(/[×·⋅∙]/g, ' * ')
    .replace(/÷/g, ' / ')
    .replace(/≤/g, ' <= ')
    .replace(/≥/g, ' >= ')
    .replace(/≠/g, ' != ')
    .replace(/≈/g, ' ≈ ')
    .replace(/π/g, ' pi ')
    .replace(/∞/g, ' \\infty ')
    .replace(/∫/g, ' \\int ')
    .replace(/∑/g, ' \\sum ')
    .replace(/∏/g, ' \\prod ')
    .replace(/√/g, ' sqrt ')
    .replace(/∛/g, ' cbrt ')
    .replace(/→/g, ' -> ')
    .replace(/⇌/g, ' <=> ')
    .replace(/[α-ωΑ-Ω]/g, ch => (GREEK_UNICODE[ch] ? ` \\${GREEK_UNICODE[ch]} ` : ch));
  s = s.replace(/[⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺]+/g, m => '^{' + [...m].map(c => SUP_MAP[c] || '').join('') + '}');
  s = s.replace(/[₀₁₂₃₄₅₆₇₈₉₋₊]+/g, m => '_{' + [...m].map(c => SUB_MAP[c] || '').join('') + '}');
  return s.replace(/\s+/g, ' ').trim();
}

const FUNCTIONS = {
  sin: '\\sin', cos: '\\cos', tan: '\\tan', sec: '\\sec', csc: '\\csc', cot: '\\cot',
  arcsin: '\\arcsin', arccos: '\\arccos', arctan: '\\arctan', asin: '\\arcsin', acos: '\\arccos', atan: '\\arctan',
  sinh: '\\sinh', cosh: '\\cosh', tanh: '\\tanh',
  ln: '\\ln', log: '\\log', exp: '\\exp',
  sqrt: '\\sqrt', cbrt: '\\sqrt[3]',
  abs: 'abs', floor: 'floor', ceil: 'ceil',
  min: '\\operatorname{min}', max: '\\operatorname{max}', gcd: '\\operatorname{gcd}', lcm: '\\operatorname{lcm}',
  round: '\\operatorname{round}', nCr: 'nCr', nPr: 'nPr',
  det: '\\operatorname{det}', inv: '\\operatorname{inv}', transpose: '\\operatorname{transpose}',
  rank: '\\operatorname{rank}', trace: '\\operatorname{tr}',
  Re: '\\operatorname{Re}', Im: '\\operatorname{Im}', arg: '\\operatorname{arg}', conj: '\\operatorname{conj}',
};

const GREEK_NAMES = {
  alpha: '\\alpha', beta: '\\beta', gamma: '\\gamma', delta: '\\delta', epsilon: '\\epsilon', zeta: '\\zeta',
  eta: '\\eta', theta: '\\theta', iota: '\\iota', kappa: '\\kappa', lambda: '\\lambda', mu: '\\mu', nu: '\\nu',
  xi: '\\xi', rho: '\\rho', sigma: '\\sigma', tau: '\\tau', upsilon: '\\upsilon', phi: '\\phi', chi: '\\chi',
  psi: '\\psi', omega: '\\omega', Gamma: '\\Gamma', Delta: '\\Delta', Theta: '\\Theta', Lambda: '\\Lambda',
  Xi: '\\Xi', Pi: '\\Pi', Sigma: '\\Sigma', Phi: '\\Phi', Psi: '\\Psi', Omega: '\\Omega',
};

const REL_LATEX = { '=': '=', '<': '<', '>': '>', '<=': '\\le ', '>=': '\\ge ', '!=': '\\ne ', '≈': '\\approx ', ',': ',', ';': ';' };

function tokenizePlain(src) {
  const tokens = [];
  let i = 0;
  while (i < src.length) {
    const ch = src[i];
    if (/\s/.test(ch)) { i++; continue; }
    if (/[0-9]/.test(ch) || (ch === '.' && /[0-9]/.test(src[i + 1] || ''))) {
      const hex = src.slice(i).match(/^0[xX][0-9a-fA-F]+/);
      const bin = src.slice(i).match(/^0[bB][01]+/);
      const oct = src.slice(i).match(/^0[oO][0-7]+/);
      if (hex) { tokens.push({ type: 'num', value: hex[0] }); i += hex[0].length; continue; }
      if (bin) { tokens.push({ type: 'num', value: bin[0] }); i += bin[0].length; continue; }
      if (oct) { tokens.push({ type: 'num', value: oct[0] }); i += oct[0].length; continue; }
      const m = src.slice(i).match(/^(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?/);
      tokens.push({ type: 'num', value: m[0] });
      i += m[0].length;
      continue;
    }
    if (/[A-Za-z]/.test(ch)) {
      const m = src.slice(i).match(/^[A-Za-z]+/);
      tokens.push({ type: 'ident', value: m[0] });
      i += m[0].length;
      continue;
    }
    if (ch === '(') { tokens.push({ type: 'lparen' }); i++; continue; }
    if (ch === ')') { tokens.push({ type: 'rparen' }); i++; continue; }
    if (ch === ',') { tokens.push({ type: 'comma' }); i++; continue; }
    const two = src.slice(i, i + 2);
    if (['<=', '>=', '!=', '==', '**'].includes(two)) { tokens.push({ type: 'op', value: two }); i += 2; continue; }
    if ('+-*/^_!%<>=|'.includes(ch)) { tokens.push({ type: 'op', value: ch }); i++; continue; }
    throw new Error(`Unsupported character "${ch}"`);
  }
  return tokens;
}

const isAtomNode = n => n && ['num', 'ident', 'paren', 'abs', 'call', 'factorial', 'percent'].includes(n.type);

function plainAstToLatex(node) {
  const L = n => plainAstToLatex(n);
  switch (node.type) {
    case 'num':
      return /^0[xXbBoO]/.test(node.value) ? `\\text{${node.value}}` : node.value;
    case 'ident': {
      if (node.value.startsWith('\\')) return node.value;
      const low = node.value.toLowerCase();
      if (low === 'pi') return '\\pi ';
      if (low === 'oo' || low === 'inf' || low === 'infinity') return '\\infty ';
      if (GREEK_NAMES[node.value]) return GREEK_NAMES[node.value] + ' ';
      if (FUNCTIONS[node.value] && FUNCTIONS[node.value].startsWith('\\')) return FUNCTIONS[node.value] + ' ';
      return node.value;
    }
    case 'paren': return `\\left(${L(node.inner)}\\right)`;
    case 'abs': return `\\left|${L(node.inner)}\\right|`;
    case 'unary': return `${node.op}${L(node.arg)}`;
    case 'factorial': return `${isAtomNode(node.arg) ? L(node.arg) : `{${L(node.arg)}}`}!`;
    case 'percent': return `${L(node.arg)}\\%`;
    case 'binary': {
      const { op, left, right } = node;
      if (op === '+' || op === '-') return `${L(left)} ${op} ${L(right)}`;
      if (op === '*') return `${L(left)} \\cdot ${L(right)}`;
      if (op === '*implicit') {
        const a = L(left), b = L(right);
        return `${a}${/[A-Za-z0-9]$/.test(a) && /^[A-Za-z0-9\\]/.test(b) ? ' ' : ''}${b}`;
      }
      if (op === '/') return `\\frac{${L(left)}}{${L(right)}}`;
      if (op === '^' || op === '**') {
        if (left.type === 'binary' && left.op === '_') {
          const base0 = isAtomNode(left.left) ? L(left.left) : `{${L(left.left)}}`;
          return `${base0}_{${L(left.right)}}^{${L(right)}}`;
        }
        const base = isAtomNode(left) ? L(left) : `{${L(left)}}`;
        return `${base}^{${L(right)}}`;
      }
      if (op === '_') {
        if (left.type === 'binary' && (left.op === '^' || left.op === '**')) {
          const base0 = isAtomNode(left.left) ? L(left.left) : `{${L(left.left)}}`;
          return `${base0}_{${L(right)}}^{${L(left.right)}}`;
        }
        const base = isAtomNode(left) ? L(left) : `{${L(left)}}`;
        return `${base}_{${L(right)}}`;
      }
      if (REL_LATEX[op]) return `${L(left)} ${REL_LATEX[op]} ${L(right)}`;
      return `${L(left)} ${op} ${L(right)}`;
    }
    case 'call': {
      const name = node.name;
      const low = name.toLowerCase();
      const args = (node.args || []).map(L);
      if (low === 'sqrt') return `\\sqrt{${args[0] || ''}}`;
      if (low === 'cbrt') return `\\sqrt[3]{${args[0] || ''}}`;
      if (low === 'abs') return `\\left|${args[0] || ''}\\right|`;
      if (low === 'floor') return `\\left\\lfloor ${args[0] || ''} \\right\\rfloor`;
      if (low === 'ceil') return `\\left\\lceil ${args[0] || ''} \\right\\rceil`;
      if (name === 'nCr') return `\\binom{${args[0] || ''}}{${args[1] || ''}}`;
      if (name === 'nPr') return `\\operatorname{nPr}\\left(${args.join(', ')}\\right)`;
      if (low === 'log' && node.base) return `\\log_{${L(node.base)}}\\left(${args.join(', ')}\\right)`;
      const cmd = FUNCTIONS[name] || FUNCTIONS[low];
      if (cmd && cmd.startsWith('\\')) return `${cmd}\\left(${args.join(', ')}\\right)`;
      return `\\operatorname{${name}}\\left(${args.join(', ')}\\right)`;
    }
    default:
      return '';
  }
}

function convertPlainExpression(src) {
  const tokens = tokenizePlain(src);
  let pos = 0;
  const peek = () => tokens[pos];
  const next = () => tokens[pos++];
  const PREC = { '=': 5, '==': 5, '<': 5, '>': 5, '<=': 5, '>=': 5, '!=': 5, '≈': 5, '+': 10, '-': 10, '*': 20, '/': 20, '*implicit': 25, '_': 35, '^': 40, '**': 40 };

  function parseExpr(minPrec = 0) {
    let left = parseUnary();
    while (true) {
      const t = peek();
      if (!t) break;
      let op = null;
      if (t.type === 'op') op = t.value;
      else if (t.type === 'num' || t.type === 'ident' || t.type === 'lparen') op = '*implicit';
      const prec = PREC[op];
      if (op == null || prec == null || prec < minPrec) break;
      if (t.type === 'op') next();
      let right;
      if (op === '^' || op === '**' || op === '_') right = op === '_' ? parseUnary() : parseExpr(prec);
      else right = parseExpr(prec + 1);
      left = { type: 'binary', op, left, right };
    }
    return left;
  }

  function parseUnary() {
    const t = peek();
    if (t && t.type === 'op' && (t.value === '-' || t.value === '+')) {
      next();
      return { type: 'unary', op: t.value, arg: parseUnary() };
    }
    return parsePostfix();
  }

  function parsePostfix() {
    let node = parsePrimary();
    while (true) {
      const t = peek();
      if (t && t.type === 'op' && (t.value === '!' || t.value === '%')) {
        next();
        node = { type: t.value === '!' ? 'factorial' : 'percent', arg: node };
      } else break;
    }
    return node;
  }

  function parseArgs() {
    const args = [];
    if (peek()?.type === 'rparen') { next(); return args; }
    while (true) {
      args.push(parseExpr(0));
      const t = peek();
      if (t && t.type === 'comma') { next(); continue; }
      if (t && t.type === 'rparen') { next(); break; }
      throw new Error('Expected , or )');
    }
    return args;
  }

  function parsePrimary() {
    const t = peek();
    if (!t) throw new Error('Unexpected end of expression');
    if (t.type === 'num') { next(); return { type: 'num', value: t.value }; }
    if (t.type === 'ident') {
      next();
      const name = t.value;
      const known = FUNCTIONS[name] || FUNCTIONS[name.toLowerCase()];
      if (known) {
        let base = null;
        if (name.toLowerCase() === 'log' && peek()?.type === 'op' && peek().value === '_') {
          next();
          base = parseUnary();
        }
        if (peek()?.type === 'lparen') {
          next();
          return { type: 'call', name, args: parseArgs(), base };
        }
        if (peek() && (peek().type === 'num' || peek().type === 'ident' || peek().type === 'lparen')) {
          return { type: 'call', name, args: [parsePostfix()], base };
        }
      }
      return { type: 'ident', value: name };
    }
    if (t.type === 'lparen') {
      next();
      const inner = parseExpr(0);
      if (peek()?.type !== 'rparen') throw new Error('Missing closing parenthesis');
      next();
      return { type: 'paren', inner };
    }
    if (t.type === 'op' && t.value === '|') {
      next();
      const inner = parseExpr(0);
      if (!(peek()?.type === 'op' && peek().value === '|')) throw new Error('Missing closing |');
      next();
      return { type: 'abs', inner };
    }
    throw new Error(`Unexpected token "${t.value ?? t.type}"`);
  }

  const ast = parseExpr(0);
  if (pos < tokens.length) throw new Error('Unexpected trailing input');
  return plainAstToLatex(ast);
}

function splitTopLevelRelations(s) {
  const parts = [];
  let depth = 0, cur = '';
  for (let i = 0; i < s.length; i++) {
    const ch = s[i];
    if ('([{'.includes(ch)) depth++;
    else if (')]}'.includes(ch)) depth = Math.max(0, depth - 1);
    if (depth === 0) {
      const two = s.slice(i, i + 2);
      if (['<=', '>=', '!=', '=='].includes(two)) {
        parts.push({ text: cur, rel: two === '==' ? '=' : two });
        cur = ''; i++; continue;
      }
      if ('=<>'.includes(ch)) { parts.push({ text: cur, rel: ch }); cur = ''; continue; }
      if (ch === ',' || ch === ';') { parts.push({ text: cur, rel: ch }); cur = ''; continue; }
    }
    cur += ch;
  }
  parts.push({ text: cur, rel: null });
  return parts;
}

function fallbackPlainToLatex(s) {
  return clean(s)
    .replace(/\*/g, ' \\cdot ')
    .replace(/%/g, '\\%')
    .replace(/(^|[^\\A-Za-z])pi(?![A-Za-z])/g, '$1\\pi ')
    .replace(/\s+/g, ' ')
    .trim();
}

/** Convert plain-text mathematics (`2*sin(30)+sqrt(2)`, `1/3+1/6`, `x^2=0`) to LaTeX. */
export function plainToLatex(input) {
  const s = normalizeUnicodeMath(input);
  if (!s) return '';
  if (hasBackslashCommand(s)) return s;
  try {
    const parts = splitTopLevelRelations(s);
    let out = '';
    for (const part of parts) {
      const text = part.text.trim();
      if (text) out += convertPlainExpression(text);
      if (part.rel) out += ` ${REL_LATEX[part.rel] ?? part.rel} `;
    }
    out = out.replace(/\s+/g, ' ').trim();
    return out || fallbackPlainToLatex(s);
  } catch {
    return fallbackPlainToLatex(s);
  }
}

// ---------------------------------------------------------------------------
// Classification and payload construction
// ---------------------------------------------------------------------------
function emptyPayload(extra = {}) {
  return { kind: 'empty', mode: 'calculate', latex: '', plain: '', ast: null, source: 'editor', ...extra };
}

function chemModeFor(inner) {
  const parts = splitReaction(inner);
  if (!parts) return 'chem';
  return parts.right ? 'balance' : 'predict';
}

export function chemPayload(inner, opts = {}) {
  const raw = clean(inner);
  const mode = opts.mode || chemModeFor(raw);
  const hasArrow = ARROW_RE.test(raw);
  ARROW_RE.lastIndex = 0;
  let node;
  try {
    if (hasArrow) {
      const eq = parseChemEquation(raw);
      node = A.template('chem-equation', [eq.children], { source: raw });
    } else {
      const f = parseChemFormula(raw);
      node = A.template('chem-formula', [f.nodes], { source: raw, mode: 'formula' });
    }
  } catch {
    node = A.template('chem-equation', [A.text(raw, 'chem')], { source: raw });
  }
  const ast = A.createMath([node]);
  return {
    kind: 'chem', mode, latex: `\\ce{${raw}}`, plain: raw, chem: raw, ast,
    source: opts.source || 'editor', chemistry: true, raw,
  };
}

function detectChemAst(doc) {
  const kids = doc?.children || [];
  if (kids.length !== 1) return null;
  const node = kids[0];
  if (node?.type !== 'template' || !['chem-equation', 'chem-formula'].includes(node.template)) return null;
  let inner = node.props?.source;
  if (!inner) {
    const t = toLatex(A.createMath([A.clone(node)]));
    const m = t.match(/^\\ce\{([\s\S]*)\}$/);
    inner = m ? m[1] : A.toPlainText(node);
  }
  const hasArrow = ARROW_RE.test(inner);
  ARROW_RE.lastIndex = 0;
  return { inner, mode: hasArrow ? chemModeFor(inner) : 'chem' };
}

export function payloadFromAst(ast, opts = {}) {
  const doc = A.normalizeMath(ast);
  if (!doc.children.length) return emptyPayload(opts);
  const chem = detectChemAst(doc);
  const latex = toLatex(doc);
  if (chem) {
    return {
      kind: 'chem',
      mode: opts.mode || chem.mode,
      latex: `\\ce{${chem.inner}}`,
      plain: chem.inner,
      chem: chem.inner,
      ast: doc,
      source: opts.source || 'editor',
      chemistry: true,
    };
  }
  const plain = A.toPlainText(doc);
  return {
    kind: opts.kind || 'ast',
    mode: opts.mode || inferMode(latex),
    latex,
    plain,
    ast: doc,
    source: opts.source || 'editor',
  };
}

function unwrapOuterParens(s) {
  const t = String(s || '').trim();
  if (!t.startsWith('(') || !t.endsWith(')')) return t;
  let depth = 0;
  for (let i = 0; i < t.length; i++) {
    if (t[i] === '(') depth++;
    else if (t[i] === ')') {
      depth--;
      if (depth === 0 && i < t.length - 1) return t;
    }
  }
  return depth === 0 ? t.slice(1, -1).trim() : t;
}

export function payloadFromText(input, opts = {}) {
  let raw = stripOuterMath(input);
  if (!raw) return emptyPayload(opts);
  let explicitMode = opts.mode || null;
  // Explicit command prefixes: "solve x^2-5x+6=0", "integrate x^2", "d/dx ..."
  const pm = raw.match(/^(solve|integrate|integral|differentiate|diff|derivative|simplify|factor|expand|balance|predict)\s*[:：]?\s+/i);
  if (pm) {
    explicitMode = explicitMode || mapPrefix(pm[1]);
    raw = raw.slice(pm[0].length).trim();
    if (!raw) return emptyPayload({ ...opts, mode: explicitMode || 'calculate' });
  }
  // Operator form: d/dx (x sin x), d^2/dx^2 x^3, ∂/∂x ...
  const dm = raw.match(/^(?:d|∂)(?:\s*\^\s*(\d+))?\s*\/\s*(?:d|∂)\s*([a-zA-Z])(?:\s*\^\s*(\d+))?\s*([\s\S]*)$/);
  if (dm && dm[4].trim() && !hasBackslashCommand(raw)) {
    const order = dm[1] || dm[3] || '';
    const dv = dm[2];
    const restRaw = unwrapOuterParens(dm[4].trim());
    const restLatex = hasBackslashCommand(normalizeUnicodeMath(restRaw)) ? normalizeUnicodeMath(restRaw) : plainToLatex(restRaw);
    const latex = `\\frac{d${order ? `^{${order}}` : ''}}{d${dv}${order ? `^{${order}}` : ''}}\\left(${restLatex}\\right)`;
    let ast = null;
    try { ast = parseLatex(latex).doc; } catch { ast = null; }
    return {
      kind: 'latex', mode: explicitMode || 'differentiate', latex,
      plain: restRaw, ast, source: opts.source || 'text', raw: input, variable: dv,
    };
  }
  const ce = extractChemContent(raw);
  if (ce != null) {
    const p = chemPayload(ce, { ...opts, mode: explicitMode || undefined });
    p.raw = input;
    return p;
  }
  if (looksLikeReaction(raw)) {
    const p = chemPayload(raw, { ...opts, mode: explicitMode || undefined });
    p.raw = input;
    return p;
  }
  if (explicitMode && ['predict', 'balance'].includes(explicitMode) && !looksLikeReaction(raw) && !hasBackslashCommand(raw)
      && /[A-Z]/.test(raw) && /[A-Za-z0-9()·.]+/.test(raw) && !/[=<>]/.test(raw)) {
    const p = chemPayload(raw, { ...opts, mode: explicitMode });
    p.raw = input;
    return p;
  }
  if (looksLikeChemFormula(raw) && !hasBackslashCommand(raw) && !/[=<>]/.test(raw)) {
    const p = chemPayload(raw, { ...opts, mode: explicitMode || 'chem' });
    p.raw = input;
    return p;
  }
  const normalized = normalizeUnicodeMath(raw);
  if (hasBackslashCommand(normalized) || /[{}]/.test(normalized)) {
    let ast = null;
    try { ast = parseLatex(normalized).doc; } catch { ast = null; }
    const embeddedChem = /\\ce\s*\{/.test(normalized);
    const mode = explicitMode || (embeddedChem ? 'chem' : inferMode(normalized));
    return {
      kind: embeddedChem ? 'chem' : 'latex',
      mode,
      latex: normalized,
      plain: ast ? A.toPlainText(ast) : normalized,
      ...(embeddedChem ? { chem: (normalized.match(/\\ce\s*\{([\s\S]*)\}/) || [])[1] || normalized } : {}),
      ast,
      source: opts.source || 'text',
      raw: input,
    };
  }
  const latex = plainToLatex(normalized);
  let ast = null;
  try { ast = parseLatex(latex).doc; } catch { ast = null; }
  const mode = explicitMode || inferMode(latex);
  return { kind: 'plain', mode, latex, plain: raw, ast, source: opts.source || 'text', raw: input };
}

export function payloadFromLatex(latex, opts = {}) {
  return payloadFromText(latex, { ...opts, kind: 'latex' });
}

function stripUndefined(obj) {
  const out = {};
  for (const [k, v] of Object.entries(obj || {})) if (v !== undefined) out[k] = v;
  return out;
}

/** Normalise any supported input into a transfer payload. */
export function normalizePayload(input, opts = {}) {
  if (input == null) return emptyPayload(opts);
  if (typeof input === 'string') return payloadFromText(input, opts);
  if (Array.isArray(input)) return payloadFromAst(A.createMath(input), opts);
  if (typeof input !== 'object') return payloadFromText(String(input), opts);
  if (input.type === 'math' || input.type === 'row' || (input.type && Array.isArray(input.children))) {
    return payloadFromAst(input, opts);
  }
  if (input.payload) return normalizePayload(input.payload, opts);
  let base = null;
  if (input.ast) base = payloadFromAst(input.ast, { mode: input.mode, source: input.source, kind: input.kind });
  else if (input.latex || input.chem) base = payloadFromText(input.latex || `\\ce{${input.chem}}`, { mode: input.mode, source: input.source });
  else if (input.text != null || input.plain != null) base = payloadFromText(String(input.text ?? input.plain), { mode: input.mode, source: input.source });
  else return emptyPayload(stripUndefined(input));
  const merged = stripUndefined({ ...base, ...input });
  if (input.mode) merged.mode = input.mode;
  if (input.kind && input.kind !== 'ast') merged.kind = input.kind;
  if (!merged.ast && (input.latex || input.text)) {
    try { merged.ast = parseLatex(merged.latex || plainToLatex(merged.plain || '')).doc; } catch { /* */ }
  }
  return merged;
}

export function classifyInput(input, opts = {}) {
  const p = normalizePayload(input, opts);
  return { kind: p.kind, mode: p.mode, latex: p.latex, plain: p.plain, ast: p.ast, chem: p.chem };
}

export function astFromPayload(payload) {
  const p = normalizePayload(payload);
  if (p.ast) return A.normalizeMath(p.ast);
  if (p.kind === 'chem' && p.chem) return chemPayload(p.chem, { mode: p.mode }).ast;
  if (p.latex || p.plain) {
    const ast = parseLatex(p.latex || plainToLatex(p.plain)).doc;
    return A.normalizeMath(ast);
  }
  return A.createMath([]);
}

// ---------------------------------------------------------------------------
// Calculator results → insertion payloads
// ---------------------------------------------------------------------------
export function guessVariable(input) {
  const s = typeof input === 'string' ? input : (input?.latex || input?.plain || input?.raw || '');
  const bare = stripLatexCommands(String(s)).replace(/\b(?:sin|cos|tan|log|ln|exp|sqrt|mod|abs|pi|e)\b/gi, ' ');
  const letters = (bare.match(/[a-zA-Z]/g) || []).filter(ch => !'eE'.includes(ch));
  if (!letters.length) return 'x';
  const counts = {};
  for (const ch of letters) counts[ch] = (counts[ch] || 0) + 1;
  return Object.entries(counts).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))[0][0];
}

export function formatSolutions(solutions, variable, opts = {}) {
  const items = (Array.isArray(solutions) ? solutions : [solutions])
    .map(s => (typeof s === 'string' ? s.trim() : (s?.latex ?? s?.expr ?? s?.value ?? String(s ?? '')).trim()))
    .filter(Boolean);
  if (!items.length) return '';
  const sep = opts.separator || ',\\quad ';
  const withVars = items.map(s => {
    if (!variable) return s;
    if (/^[a-zA-Z](?:_[^{}]+)?\s*=/.test(s) || s.includes('=')) return s;
    return `${variable} = ${s}`;
  });
  // Collapse "x = 2,\quad x = 3" to "x = 2,\quad x = 3" (kept explicit for clarity).
  return withVars.join(sep);
}

/** Normalise the many result shapes calculator engines return. */
export function normalizeCalculatorResult(result, opts = {}) {
  if (result == null) return null;
  if (typeof result === 'string') return payloadFromText(result, opts);
  if (typeof result !== 'object') return payloadFromText(String(result), opts);
  if (result.payload && !result.ast && !result.latex) return normalizePayload(result.payload, opts);
  if (result.error || result.ok === false) {
    const err = result.error;
    const message = (typeof err === 'string' && err)
      || (err && typeof err === 'object' && (err.message || err.code))
      || result.message
      || 'Calculation failed';
    return { ...emptyPayload(opts), kind: 'error', error: String(message), raw: result };
  }
  if (result.ast) return { ...payloadFromAst(result.ast, { ...opts, mode: result.mode || opts.mode }), raw: result };
  const variable = result.variable || opts.variable || guessVariable(result.expression || result.input || result.equation || result.latex || '');
  if (Array.isArray(result.solutions) && result.solutions.length) {
    const sols = result.solutions.map(s => (typeof s === 'string' ? s : (s?.latex ?? s?.expr ?? s?.value ?? String(s))));
    const simple = result.solutions.every(s => typeof s === 'string' || typeof s === 'number');
    let latex;
    if (simple && !result.solutions.some(s => String(s).includes('='))) {
      latex = formatSolutions(result.solutions.map(String), variable);
    } else {
      latex = result.latex || result.result_latex
        || (Array.isArray(result.solutions_latex) && result.solutions_latex.length ? formatSolutions(result.solutions_latex, variable) : formatSolutions(sols, variable));
    }
    const p = payloadFromText(latex, { ...opts, mode: result.mode || 'solve' });
    p.mode = result.mode || 'solve';
    p.solutions = sols;
    p.raw = result;
    return p;
  }
  const rawLatex = result.latex || result.result_latex;
  if (rawLatex != null && String(rawLatex).trim()) {
    const p = payloadFromText(String(rawLatex), { ...opts, mode: result.mode || opts.mode });
    if (result.exact != null) p.exact = result.exact;
    if (result.decimal != null) p.decimal = result.decimal;
    p.raw = result;
    return p;
  }
  if (Array.isArray(result.solutions_latex) && result.solutions_latex.length) {
    const p = payloadFromText(formatSolutions(result.solutions_latex, variable), { ...opts, mode: 'solve' });
    p.mode = 'solve';
    p.raw = result;
    return p;
  }
  for (const candidate of [result.exact, result.decimal, result.value, result.text, result.result, result.summary]) {
    if (candidate != null && String(candidate).trim() !== '') {
      const p = payloadFromText(String(candidate), { ...opts, mode: result.mode || opts.mode });
      if (result.exact != null) p.exact = result.exact;
      if (result.decimal != null) p.decimal = result.decimal;
      p.raw = result;
      return p;
    }
  }
  return null;
}

/**
 * Build the AST that should be inserted into the editor.
 * form: 'expression' | 'result' | 'both'
 */
export function buildInsertionAst(opts = {}) {
  const form = opts.form || (opts.result != null ? 'result' : 'expression');
  const exprPayload = opts.expression != null ? normalizePayload(opts.expression) : null;
  const variable = opts.variable || (exprPayload ? guessVariable(exprPayload) : 'x');
  const resPayload = opts.result != null ? normalizeCalculatorResult(opts.result, { variable }) : null;
  if (resPayload?.error) return { error: resPayload.error, payload: resPayload };
  if (form === 'expression') {
    if (!exprPayload) return { error: 'No expression to insert.' };
    const doc = astFromPayload(exprPayload);
    return { doc, payload: payloadFromAst(doc, { mode: exprPayload.mode }), form: 'expression' };
  }
  if (form === 'result') {
    if (!resPayload) return { error: 'No result to insert.' };
    const doc = astFromPayload(resPayload);
    return { doc, payload: payloadFromAst(doc, { mode: resPayload.mode }), form: 'result' };
  }
  // form === 'both'
  if (!exprPayload) {
    if (!resPayload) return { error: 'Nothing to insert.' };
    const doc = astFromPayload(resPayload);
    return { doc, payload: payloadFromAst(doc, { mode: resPayload.mode }), form: 'result' };
  }
  if (!resPayload) {
    const doc = astFromPayload(exprPayload);
    return { doc, payload: payloadFromAst(doc, { mode: exprPayload.mode }), form: 'expression' };
  }
  if (exprPayload.kind === 'chem' || resPayload.kind === 'chem') {
    const doc = astFromPayload(resPayload);
    return { doc, payload: payloadFromAst(doc, { mode: resPayload.mode }), form: 'result', note: 'chemistry' };
  }
  const resLatex = (resPayload.latex || '').trim();
  if (resPayload.solutions || /^[a-zA-Z](?:_[^{}]+)?\s*=/.test(resLatex)) {
    const doc = astFromPayload(resPayload);
    return { doc, payload: payloadFromAst(doc, { mode: resPayload.mode }), form: 'result', note: 'solutions' };
  }
  const exprNodes = (astFromPayload(exprPayload).children || []).map(A.clone);
  const resNodes = (astFromPayload(resPayload).children || []).map(A.clone);
  if (!exprNodes.length) {
    const doc = A.createMath(resNodes);
    return { doc, payload: payloadFromAst(doc), form: 'result' };
  }
  if (!resNodes.length) {
    const doc = A.createMath(exprNodes);
    return { doc, payload: payloadFromAst(doc), form: 'expression' };
  }
  const doc = A.createMath([...exprNodes, A.char('=', 'relation'), ...resNodes]);
  return { doc, payload: payloadFromAst(doc), form: 'both' };
}

/** Build a payload from a history entry ({latex, ast, expression, result, ...}). */
export function payloadFromHistoryEntry(entry, opts = {}) {
  if (!entry) return emptyPayload({ source: 'history' });
  if (entry.payload) return normalizePayload(entry.payload);
  if (entry.ast) return payloadFromAst(entry.ast, { source: 'history' });
  if (entry.expression != null && entry.result != null) {
    const built = buildInsertionAst({ expression: entry.expression, result: entry.result, form: entry.form || 'both', variable: entry.variable });
    if (built?.doc) return payloadFromAst(built.doc, { source: 'history' });
  }
  if (entry.latex) return payloadFromText(entry.latex, { source: 'history' });
  if (entry.text || entry.plain) return payloadFromText(entry.text || entry.plain, { source: 'history' });
  if (entry.result != null) return normalizeCalculatorResult(entry.result, opts) || emptyPayload({ source: 'history' });
  return emptyPayload({ source: 'history' });
}

export function toMathMLSafe(doc) {
  try {
    const mathml = toMathML(A.normalizeMath(doc), { semantics: true });
    return /<math[\s>]/i.test(mathml) ? mathml : '';
  } catch {
    return '';
  }
}

// ---------------------------------------------------------------------------
// Clipboard / drag-and-drop payloads
// ---------------------------------------------------------------------------
function safeSet(dt, type, value) {
  if (!dt || value == null) return;
  try { dt.setData(type, String(value)); } catch { /* ignore unsupported types */ }
}

export function writeDataTransfer(dt, input, opts = {}) {
  const p = normalizePayload(input, opts);
  if (p.kind === 'error') return p;
  if (p.ast) {
    const json = JSON.stringify(p.ast);
    safeSet(dt, MIME.AST, json);
    safeSet(dt, MIME.EDITOR_AST, json);
  }
  if (p.latex) safeSet(dt, MIME.LATEX, p.latex);
  if (p.kind === 'chem' && p.chem) safeSet(dt, MIME.CHEM, p.chem);
  const text = p.latex || p.plain || '';
  if (text) safeSet(dt, MIME.TEXT, text);
  if (p.ast) {
    const html = toMathMLSafe(p.ast);
    if (html) safeSet(dt, MIME.HTML, html);
  }
  try { if (dt) dt.effectAllowed = 'copyMove'; } catch { /* */ }
  return p;
}

export function readDataTransfer(dt) {
  if (!dt) return null;
  let files = [];
  try { files = dt.files && dt.files.length ? [...dt.files] : []; } catch { files = []; }
  if (files.length) return { kind: 'files', files };
  const get = type => { try { return dt.getData(type); } catch { return ''; } };
  const hasType = type => {
    try { return dt.types ? [...dt.types].includes(type) : false; } catch { return false; }
  };
  for (const mime of [MIME.AST, MIME.EDITOR_AST]) {
    const raw = get(mime);
    if (raw) {
      try {
        const parsed = JSON.parse(raw);
        const doc = A.normalizeMath(parsed.doc || parsed.ast || parsed);
        return payloadFromAst(doc, { source: 'clipboard' });
      } catch { /* fall through */ }
    }
  }
  const latex = get(MIME.LATEX);
  if (latex) return payloadFromText(latex, { source: 'clipboard' });
  const chem = get(MIME.CHEM);
  if (chem) return chemPayload(chem, { source: 'clipboard' });
  const html = get(MIME.HTML);
  if (html && /<math[\s>]/i.test(html) && typeof DOMParser !== 'undefined') {
    const m = html.match(/<math[\s\S]*<\/math>/i);
    if (m) {
      try { return payloadFromAst(parseMathML(m[0]), { source: 'clipboard' }); } catch { /* */ }
    }
  }
  const text = get(MIME.TEXT) || (hasType(MIME.TEXT) ? get('Text') : '');
  if (text && text.trim()) return payloadFromText(text, { source: 'clipboard' });
  return null;
}

export function payloadToText(payload) {
  const p = normalizePayload(payload);
  return p.latex || p.plain || '';
}

export default {
  MIME, MODES, stripOuterMath, extractChemContent, splitReaction, hasTopLevelEquals, inferMode,
  normalizeUnicodeMath, plainToLatex, chemPayload, payloadFromAst, payloadFromText, payloadFromLatex,
  normalizePayload, classifyInput, astFromPayload, guessVariable, formatSolutions,
  normalizeCalculatorResult, buildInsertionAst, payloadFromHistoryEntry, toMathMLSafe,
  writeDataTransfer, readDataTransfer, payloadToText,
};

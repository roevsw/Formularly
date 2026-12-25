/**
 * Natural-language ⇄ LaTeX conversion for common mathematical phrasing.
 *
 * The forward parser accepts compact and wordy English phrasing: word numbers
 * (including fractions and mixed numbers), operators written as words,
 * integrals with bounds in either order, ordinary and partial derivatives,
 * limits, sums/products, roots, fractions, quotients, ratios, binomial
 * coefficients, logarithmic bases and common function powers. Spoken
 * punctuation (open/close parenthesis, point decimals, sub/superscript) and
 * dictation blocks (start fraction … over … end fraction, start square root …
 * end square root, …) are normalised as well.
 *
 * The reverse describer turns LaTeX or an equation AST into a plain English
 * sentence for the equation description and screen-reader tools, and the
 * tool wrappers return the same result objects as the service tools:
 * `naturalLanguageToEquation`, `equationToNaturalLanguage` and their `*Safe`
 * variants that report failures as data instead of throwing.
 */

import { parseLatex, toLatex } from './latex.js';

const WORD_NUMBERS = {
  zero: 0, one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8,
  nine: 9, ten: 10, eleven: 11, twelve: 12, thirteen: 13, fourteen: 14, fifteen: 15,
  sixteen: 16, seventeen: 17, eighteen: 18, nineteen: 19, twenty: 20, thirty: 30,
  forty: 40, fifty: 50, sixty: 60, seventy: 70, eighty: 80, ninety: 90,
};
const NUMBER_WORDS = [...Object.keys(WORD_NUMBERS), 'hundred', 'thousand'];
const ORDINAL_WORDS = {
  first: 1, second: 2, third: 3, fourth: 4, fifth: 5, sixth: 6, seventh: 7, eighth: 8,
  ninth: 9, tenth: 10, eleventh: 11, twelfth: 12, thirteenth: 13, fourteenth: 14,
  fifteenth: 15, sixteenth: 16, seventeenth: 17, eighteenth: 18, nineteenth: 19, twentieth: 20,
};
const FRACTION_DENOMINATORS = {
  half: 2, halves: 2, third: 3, thirds: 3, quarter: 4, quarters: 4, fourth: 4, fourths: 4,
  fifth: 5, fifths: 5, sixth: 6, sixths: 6, seventh: 7, sevenths: 7, eighth: 8, eighths: 8,
  ninth: 9, ninths: 9, tenth: 10, tenths: 10,
};
const GREEK = {
  alpha: '\\alpha', beta: '\\beta', gamma: '\\gamma', delta: '\\delta', epsilon: '\\epsilon',
  zeta: '\\zeta', eta: '\\eta', theta: '\\theta', iota: '\\iota', kappa: '\\kappa',
  lambda: '\\lambda', mu: '\\mu', nu: '\\nu', xi: '\\xi', pi: '\\pi', rho: '\\rho',
  sigma: '\\sigma', tau: '\\tau', upsilon: '\\upsilon', phi: '\\phi', chi: '\\chi',
  psi: '\\psi', omega: '\\omega', infinity: '\\infty', infty: '\\infty',
};
const FUNCTIONS = {
  sine: '\\sin', sin: '\\sin', cosine: '\\cos', cos: '\\cos', tangent: '\\tan', tan: '\\tan',
  cotangent: '\\cot', cot: '\\cot', secant: '\\sec', sec: '\\sec', cosecant: '\\csc', csc: '\\csc',
  arcsine: '\\arcsin', arccosine: '\\arccos', arctangent: '\\arctan',
  'hyperbolic sine': '\\sinh', 'hyperbolic cosine': '\\cosh', 'hyperbolic tangent': '\\tanh',
  'natural logarithm': '\\ln', 'natural log': '\\ln', logarithm: '\\log', log: '\\log', ln: '\\ln',
  exponential: '\\exp', exp: '\\exp', 'absolute value': 'abs',
  'inverse sine': '\\arcsin', 'inverse cosine': '\\arccos', 'inverse tangent': '\\arctan',
  'arc sine': '\\arcsin', 'arc cosine': '\\arccos', 'arc tangent': '\\arctan',
};
const RELATIONS = [
  ['is greater than or equal to', '\\ge'], ['greater than or equal to', '\\ge'],
  ['is less than or equal to', '\\le'], ['less than or equal to', '\\le'],
  ['is not equal to', '\\ne'], ['not equal to', '\\ne'], ['does not equal', '\\ne'],
  ['is approximately equal to', '\\approx'], ['approximately equal to', '\\approx'],
  ['is approximately', '\\approx'], ['is about', '\\approx'], ['is roughly', '\\approx'],
  ['is proportional to', '\\propto'], ['proportional to', '\\propto'],
  ['is identically equal to', '\\equiv'], ['is identical to', '\\equiv'],
  ['is the same as', '='], ['is equal to', '='], ['equals', '='], ['equal to', '='],
  ['is greater than', '>'], ['greater than', '>'], ['is less than', '<'], ['less than', '<'],
  ['is at least', '\\ge'], ['is at most', '\\le'], ['at least', '\\ge'], ['at most', '\\le'],
  ['is no less than', '\\ge'], ['is no more than', '\\le'],
  ['plus or minus', '\\pm'], ['minus or plus', '\\mp'],
  ['plus', '+'], ['minus', '-'], ['multiplied by', '\\times'], ['times', '\\times'],
  ['divided by', '\\div'], ['over', '/'], ['per', '/'],
  ['squared', '^2'], ['cubed', '^3'],
  ['to the power of', '^'], ['raised to the power of', '^'], ['raised to', '^'],
  ['to the power', '^'], ['to the', '^'],
];
const POWER_WORDS = {
  first: 1, second: 2, third: 3, fourth: 4, fifth: 5, sixth: 6, seventh: 7, eighth: 8, ninth: 9, tenth: 10,
};

function escapeRegExp(text) {
  return String(text).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function splitCardinal(words) {
  if (!words.length) return null;
  let total = 0;
  let current = 0;
  let seen = false;
  for (const word of words) {
    if (word === 'and') {
      if (!seen) return null;
      continue;
    }
    if (word === 'hundred') {
      current = (current || 1) * 100;
      seen = true;
    } else if (word === 'thousand') {
      total += (current || 1) * 1000;
      current = 0;
      seen = true;
    } else if (word in WORD_NUMBERS) {
      const value = WORD_NUMBERS[word];
      if (value >= 10 && value % 10 === 0 && current && current % 10 !== 0) return null;
      current += value;
      seen = true;
    } else {
      return null;
    }
  }
  return seen ? total + current : null;
}

function replaceFractionPhrases(s) {
  const cardinals = Object.keys(WORD_NUMBERS).sort((a, b) => b.length - a.length).join('|');
  const denoms = Object.keys(FRACTION_DENOMINATORS).sort((a, b) => b.length - a.length).join('|');
  s = s.replace(new RegExp(`\\b(${cardinals})\\s+and\\s+(?:a\\s+)?(${denoms})\\b`, 'g'), (_m, wholeWord, denWord) => {
    const whole = WORD_NUMBERS[wholeWord];
    const den = FRACTION_DENOMINATORS[denWord];
    return ` \\frac{${whole * den + 1}}{${den}} `;
  });
  s = s.replace(new RegExp(`\\b(a|${cardinals})\\s+(${denoms})\\b`, 'g'), (_m, wholeWord, denWord) => {
    const whole = wholeWord === 'a' ? 1 : WORD_NUMBERS[wholeWord];
    const den = FRACTION_DENOMINATORS[denWord];
    const g = gcd(whole, den);
    return ` \\frac{${whole / g}}{${den / g}} `;
  });
  return s;
}

function gcd(a, b) {
  let x = Math.abs(a);
  let y = Math.abs(b);
  while (y) [x, y] = [y, x % y];
  return x || 1;
}

function replaceCardinals(s) {
  const numberWords = [...NUMBER_WORDS].sort((a, b) => b.length - a.length).join('|');
  const pattern = new RegExp(`\\b(?:${numberWords})(?:(?:\\s+and)?\\s+(?:${numberWords}))*\\b`, 'g');
  return s.replace(pattern, match => {
    const value = splitCardinal(match.split(/\s+/));
    return value !== null ? String(value) : match;
  });
}

function protectReplace(s, regex, replacer) {
  return s.replace(regex, (match, ...rest) => {
    const offset = rest[rest.length - 2];
    const whole = rest[rest.length - 1];
    if (offset > 0 && whole[offset - 1] === '\\') return match;
    return replacer(match, ...rest);
  });
}

const SINGLE_DIGITS = { zero: 0, one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9 };

function replaceSpokenDecimals(s) {
  const words = [...NUMBER_WORDS].sort((a, b) => b.length - a.length).join('|');
  const fracWordsToDigits = (text) => {
    const fracWords = text.split(/\s+/);
    if (fracWords.every(w => w in SINGLE_DIGITS)) return fracWords.map(w => String(SINGLE_DIGITS[w])).join('');
    const value = splitCardinal(fracWords);
    return value === null ? null : String(value);
  };
  const wordPattern = new RegExp(`\\b((?:${words})(?:[\\s-]+(?:${words}))*)\\s+point\\s+((?:${words})(?:\\s+(?:${words}))*)\\b`, 'g');
  s = s.replace(wordPattern, (match, wholeText, fracText) => {
    const whole = splitCardinal(wholeText.split(/[\s-]+/));
    const frac = fracWordsToDigits(fracText);
    if (whole === null || frac === null) return match;
    return ` ${whole}.${frac} `;
  });
  const mixedPattern = new RegExp(`\\b(\\d+)\\s+point\\s+((?:${words})(?:\\s+(?:${words}))*)\\b`, 'g');
  s = s.replace(mixedPattern, (match, whole, fracText) => {
    const frac = fracWordsToDigits(fracText);
    if (frac === null) return match;
    return ` ${whole}.${frac} `;
  });
  s = s.replace(/\b(\d+)\s+point\s+(\d+)\b/g, ' $1.$2 ');
  return s;
}

function replaceSpokenDelimiters(s) {
  s = s.replace(/\b(?:open|left)\s+(?:parenthesis|paren)\b/g, ' ( ');
  s = s.replace(/\b(?:close|right)\s+(?:parenthesis|paren)\b/g, ' ) ');
  s = s.replace(/\b(?:open|left)\s+(?:square\s+)?bracket\b/g, ' [ ');
  s = s.replace(/\b(?:close|right)\s+(?:square\s+)?bracket\b/g, ' ] ');
  s = s.replace(/\b(?:open|left)\s+(?:curly\s+)?(?:brace|braces)\b/g, ' \\{ ');
  s = s.replace(/\b(?:close|right)\s+(?:curly\s+)?(?:brace|braces)\b/g, ' \\} ');
  s = s.replace(/\b(?:open|left)\s+angle\s+bracket\b/g, ' \\langle ');
  s = s.replace(/\b(?:close|right)\s+angle\s+bracket\b/g, ' \\rangle ');
  return s;
}

function wordsToSymbols(phrase) {
  let s = ` ${String(phrase).trim().toLowerCase()} `;
  s = s.replace(/[−–—]/g, '-');
  s = s.replace(/×|·/g, ' times ').replace(/÷/g, ' divided by ');
  s = replaceSpokenDecimals(s);
  s = replaceSpokenDelimiters(s);
  s = replaceFractionPhrases(s);
  s = replaceCardinals(s);
  s = s.replace(/\b([a-z0-9])\s+(?:subscript|sub)\s+([a-z0-9]+)\b/g, ' $1_{$2} ');
  s = s.replace(/\b([a-z0-9])\s+(?:superscript|super)\s+([a-z0-9]+)\b/g, ' $1^{$2} ');
  s = s.replace(/\bcomma\b/g, ', ');
  s = s.replace(/\b(?:a\s+)?(half|third|quarter|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+of\b/g,
    (_m, word) => ` \\frac{1}{${FRACTION_DENOMINATORS[word]}} `);
  s = s.replace(/\btwice\b/g, ' 2 ').replace(/\bthrice\b/g, ' 3 ');
  s = s.replace(new RegExp(`\\bto\\s+the\\s+(${Object.keys(POWER_WORDS).join('|')})\\s+power\\b`, 'g'),
    (_m, word) => ` ^${POWER_WORDS[word]} `);
  s = s.replace(/square root of/g, ' sqrt ').replace(/cube root of/g, ' cbrt ').replace(/nth root of/g, ' root ');
  s = s.replace(/the square root of/g, ' sqrt ').replace(/absolute value of/g, ' abs ');
  const functionNames = Object.keys(FUNCTIONS).sort((a, b) => b.length - a.length);
  for (const name of functionNames) {
    const cmd = FUNCTIONS[name];
    const pat = escapeRegExp(name);
    s = protectReplace(s, new RegExp(`\\b${pat}\\s+(squared|cubed)\\s+(?:of\\s+)?`, 'g'),
      (m, power) => ` ${cmd}^{${power === 'squared' ? 2 : 3}} `);
    s = protectReplace(s, new RegExp(`\\b${pat}\\s+of\\b`, 'g'), () => ` ${cmd} `);
    s = protectReplace(s, new RegExp(`\\b${pat}\\b`, 'g'), () => ` ${cmd} `);
  }
  s = s.replace(/\b([b-z])\s+of\s+\(\s*([^()]+?)\s*\)/g, (_m, name, arg) => ` ${name}(${arg}) `);
  s = s.replace(/\b([b-z])\s+of\s+([a-z0-9])\b/g, ' $1($2) ');
  s = s.replace(/\bnegative\s+(\d+(?:\.\d+)?)\b/g, ' -$1 ');
  for (const [name, sym] of [...RELATIONS].sort((a, b) => b[0].length - a[0].length)) {
    s = s.replace(new RegExp(`\\b${escapeRegExp(name)}\\b`, 'g'), ` ${sym} `);
  }
  for (const name of Object.keys(GREEK).sort((a, b) => b.length - a.length)) {
    const sym = GREEK[name];
    s = protectReplace(s, new RegExp(`\\b${escapeRegExp(name)}\\b`, 'g'), () => ` ${sym} `);
  }
  s = s.replace(/\bpercent\b/g, ' \\% ');
  s = s.replace(/\bdegrees?\s+celsius\b/g, ' °C ');
  s = s.replace(/\bdegrees?\s+fahrenheit\b/g, ' °F ');
  s = s.replace(/\bdegrees?\b/g, ' ° ');
  return s.replace(/\s+/g, ' ').trim();
}

function cleanOutput(s) {
  return String(s)
    .replace(/\s+/g, ' ')
    .trim()
    .replace(/\( /g, '(').replace(/ \)/g, ')')
    .replace(/\s+([,;:])/g, '$1')
    .replace(/\s+([_^])\s*/g, '$1')
    // "e to the minus x squared" is e^{-x^2}: a power spoken after an
    // exponent belongs to that exponent, never a double superscript.
    .replace(/\^(\{[^{}]*\}|[A-Za-z0-9]+)\^(\{[^{}]*\}|[A-Za-z0-9]+)/g, (_m, inner, outer) => {
      const strip = t => (t.startsWith('{') ? t.slice(1, -1) : t);
      const o = strip(outer);
      return `^{${strip(inner)}^${o.length === 1 ? o : `{${o}}`}}`;
    });
}

function wrapTerm(text) {
  const t = String(text).trim();
  if (!t) return t;
  if (/ [+\-] /.test(t) && !(t.startsWith('(') && t.endsWith(')'))) return `(${t})`;
  return t;
}

function makeResult(latex, pattern, raw, extra = {}) {
  const out = { ok: Boolean(latex), latex: cleanOutput(latex), pattern, normalized: raw, ...extra };
  if (!out.ok) out.error = 'Could not interpret the phrase';
  return out;
}

function barePrefix(text) {
  let s = ` ${String(text ?? '').trim().toLowerCase()} `;
  s = s.replace(/[?!.]+$/, ' ');
  const lead = /^\s*(?:please\s+)?(?:can\s+you\s+|could\s+you\s+|would\s+you\s+|will\s+you\s+|help\s+me\s+)?(?:solve|find|calculate|compute|evaluate|work\s+out|determine|give\s+me|tell\s+me|what\s+is|what's|whats|what\s+are|how\s+much\s+is|how\s+many\s+is|write|express)?\s*(?:the\s+)?(?:value\s+of\s+|result\s+of\s+|equation\s+|expression\s+)?/;
  for (let i = 0; i < 3; i++) {
    const next = s.replace(lead, ' ');
    if (next === s) break;
    s = ` ${next.trim()} `;
  }
  s = s.replace(/\s+for\s+(?:the\s+)?(?:variable\s+)?[a-z]\s*$/, ' ');
  s = s.replace(/\s+please\s*$/, ' ');
  return s.replace(/\s+/g, ' ').trim();
}

function stripDifferential(body) {
  const padded = ` ${String(body).trim()} `;
  const m = padded.match(/\s+d\s*([a-z])\s*$/);
  if (m) return { body: padded.replace(/\s+d\s*[a-z]\s*$/, '').trim(), varName: m[1] };
  return { body: String(body).trim(), varName: null };
}

function orderValue(word) {
  const w = String(word || '').trim().toLowerCase();
  if (w in ORDINAL_WORDS) return ORDINAL_WORDS[w];
  if (w in POWER_WORDS) return POWER_WORDS[w];
  const m = w.match(/^(\d+)/);
  return m ? Number(m[1]) : 1;
}

function guessVariable(body) {
  const toks = (String(body).toLowerCase().match(/\b[a-z]\b/g) || [])
    .filter(t => !['a', 'an', 'the', 'of', 'to', 'from', 'and', 'or', 'd', 'e'].includes(t));
  for (const pref of ['x', 'y', 'z', 't', 'n', 'k']) if (toks.includes(pref)) return pref;
  return toks.length ? toks[toks.length - 1] : null;
}

function derivativeResult(body, varName, order, partial, raw, pattern) {
  const bodyTex = inlinePhrase(body);
  const d = partial ? '\\partial' : 'd';
  const sep = partial ? ' ' : '';
  const latex = order === 1
    ? `\\frac{${d}}{${d}${sep}${varName}}\\left(${bodyTex}\\right)`
    : `\\frac{${d}^${order}}{${d}${sep}${varName}^${order}}\\left(${bodyTex}\\right)`;
  return makeResult(latex, pattern, raw, { variable: varName, order, partial });
}

function inlinePhrase(phrase) {
  let s = ` ${String(phrase).trim().toLowerCase()} `;
  s = s.replace(/[?!.]+$/, ' ');
  s = s.replace(/\b([0-9]+)\s*([a-z])\b/g, '$1$2');
  s = wordsToSymbols(s);
  s = s.replace(/^(?:the\s+)?quantity\s+(.+)$/, (_m, body) => ` \\left(${body.trim()}\\right) `);
  s = s.replace(/(\\(?:sin|cos|tan|cot|sec|csc|arcsin|arccos|arctan|sinh|cosh|tanh|ln|log|exp))\^\{?(\d+)\}?\s+([A-Za-z0-9]+)/g,
    (_m, fn, power, arg) => `${fn}^{${power}}(${arg})`);
  s = s.replace(/(\\(?:sin|cos|tan|cot|sec|csc|arcsin|arccos|arctan|sinh|cosh|tanh|ln|log|exp))\s+([A-Za-z0-9]+(?:\s+[A-Za-z0-9]+)?)/g,
    (_m, fn, arg) => `${fn}(${arg.trim()})`);
  s = s.replace(/(\\(?:sin|cos|tan|cot|sec|csc|arcsin|arccos|arctan|sinh|cosh|tanh|ln|log|exp))\s*\(([^()]*)\)/g,
    (_m, fn, arg) => `${fn}(${arg.trim()})`);
  s = s.replace(/\^\s*-\s*([A-Za-z0-9]+)/g, '^{-$1}');
  s = s.replace(/_\s*-\s*([A-Za-z0-9]+)/g, '_{-$1}');
  s = s.replace(/\bsqrt\s*\(\s*([^()]*?)\s*\)/g, '\\sqrt{$1}');
  s = s.replace(/\bcbrt\s*\(\s*([^()]*?)\s*\)/g, '\\sqrt[3]{$1}');
  s = s.replace(/\babs\s*\(\s*([^()]*?)\s*\)/g, '\\left|$1\\right|');
  s = s.replace(/\broot\s*\(\s*([^()]*?)\s*\)/g, '\\sqrt{$1}');
  s = s.replace(/\bsqrt\s+([A-Za-z0-9]+)/g, '\\sqrt{$1}');
  s = s.replace(/\bcbrt\s+([A-Za-z0-9]+)/g, '\\sqrt[3]{$1}');
  s = s.replace(/\babs\s+([A-Za-z0-9]+)/g, '\\left|$1\\right|');
  s = s.replace(/\broot\s+([A-Za-z0-9]+)/g, '\\sqrt{$1}');
  s = s.replace(/\*/g, '\\cdot ');
  s = s.replace(/%/g, (match, offset, whole) => (offset > 0 && whole[offset - 1] === '\\' ? match : '\\%'));
  if (s.includes('\\frac')) s = s.replace(/of /g, ' ');
  s = s.replace(/\s+/g, ' ').trim();
  s = s.replace(/\s*([_^])\s*/g, '$1');
  s = s.replace(/([_^])\{?([A-Za-z0-9+\-]+)\}?/g, (_m, mark, body) =>
    mark + (body.length === 1 ? body : `{${body}}`));
  return s.replace(/\\\\ /g, ' ').trim();
}

function expandSpokenStructures(text) {
  let s = String(text);
  const rules = [
    [/\b(?:start|begin)\s+(?:square\s+)?root\b(.*?)\b(?:end|stop)\s+(?:square\s+)?root\b/g, (_m, body) => ` \\sqrt{${body.trim()}} `],
    [/\b(?:start|begin)\s+(?:superscript|exponent|power)\b(.*?)\b(?:end|stop)\s+(?:superscript|exponent|power)\b/g, (_m, body) => `^{${body.trim()}}`],
    [/\b(?:start|begin)\s+subscript\b(.*?)\b(?:end|stop)\s+subscript\b/g, (_m, body) => `_{${body.trim()}}`],
    [/\b(?:start|begin)\s+(?:parenthesis|parentheses|paren)\b(.*?)\b(?:end|stop)\s+(?:parenthesis|parentheses|paren)\b/g, (_m, body) => ` \\left(${body.trim()}\\right) `],
    [/\b(?:start|begin)\s+fraction\b(.*?)\b(?:over|divided\s+by)\b(.*?)\b(?:end|stop)\s+fraction\b/g, (_m, num, den) => ` \\frac{${num.trim()}}{${den.trim()}} `],
  ];
  for (let pass = 0; pass < 12; pass += 1) {
    let changed = false;
    for (const [pattern, replace] of rules) {
      pattern.lastIndex = 0;
      s = s.replace(pattern, (...args) => {
        changed = true;
        return replace(...args);
      });
    }
    if (!changed) break;
  }
  return s;
}

export function naturalLanguageToLatex(text) {
  const raw = String(text ?? '').trim();
  if (!raw) return { ok: false, error: 'Empty input' };
  let s = raw.toLowerCase();
  s = s.replace(/\\cdot\b/g, ' * ').replace(/\\times\b/g, ' * ').replace(/\\div\b/g, ' / ')
    .replace(/\\left\b|\\right\b/g, '')
    .replace(/\\,|\\;|\\:|\\!|\\quad\b|\\qquad\b/g, ' ')
    .replace(/\\pi\b/g, ' pi ').replace(/\\infty\b/g, ' infinity ').replace(/\\theta\b/g, ' theta ')
    .replace(/\\alpha\b/g, ' alpha ').replace(/\\beta\b/g, ' beta ').replace(/\\gamma\b/g, ' gamma ')
    .replace(/\\lambda\b/g, ' lambda ').replace(/\\mu\b/g, ' mu ').replace(/\\sigma\b/g, ' sigma ')
    .replace(/\\omega\b/g, ' omega ').replace(/\\phi\b/g, ' phi ').replace(/\\Delta\b/g, ' delta ');
  s = barePrefix(s);
  s = expandSpokenStructures(s);

  const integralKind = '(?:(double|triple|contour)\\s+)?integral';
  let m = s.match(new RegExp(`\\b(?:the\\s+)?${integralKind}\\s+(?:of\\s+)?(.+?)\\s+from\\s+(.+?)\\s+to\\s+(.+?)(?:\\s+(?:with\\s+respect\\s+to|w\\.?r\\.?t\\.?|d)\\s*([a-z]))?\\s*$`));
  let order = null;
  if (m) {
    order = { kind: m[1], body: m[2], lo: m[3], hi: m[4], varName: m[5], before: true };
  } else {
    m = s.match(new RegExp(`\\b(?:the\\s+)?${integralKind}\\s+from\\s+(.+?)\\s+to\\s+(.+?)\\s+(?:of\\s+)?(.+?)(?:\\s+(?:with\\s+respect\\s+to|w\\.?r\\.?t\\.?|d)\\s*([a-z]))?\\s*$`));
    if (m) order = { kind: m[1], lo: m[2], hi: m[3], body: m[4], varName: m[5], before: false };
  }
  if (order) {
    const stripped = stripDifferential(order.body);
    const varName = (order.varName || stripped.varName || guessVariable(stripped.body) || 'x').trim();
    const lo = order.lo.trim().replace(/^[a-z]\s*(?:=|equals)\s*/, '');
    const hi = order.hi.trim().replace(/^[a-z]\s*(?:=|equals)\s*/, '');
    const op = { double: '\\iint', triple: '\\iiint', contour: '\\oint' }[order.kind || ''] || '\\int';
    const latex = `${op}_{${inlinePhrase(lo)}}^{${inlinePhrase(hi)}} ${inlinePhrase(stripped.body)}\\, d${varName}`;
    return makeResult(latex, 'integral', raw, { variable: varName, lower: lo, upper: hi });
  }
  m = s.match(new RegExp(`\\b(?:the\\s+)?${integralKind}\\s+(?:of\\s+)?(.+?)(?:\\s+(?:with\\s+respect\\s+to|w\\.?r\\.?t\\.?|d)\\s*([a-z]))?\\s*$`));
  if (m && !s.includes(' from ')) {
    const stripped = stripDifferential(m[2]);
    const varName = (m[3] || stripped.varName || guessVariable(stripped.body) || 'x').trim();
    const op = { double: '\\iint', triple: '\\iiint', contour: '\\oint' }[m[1] || ''] || '\\int';
    return makeResult(`${op} ${inlinePhrase(stripped.body)}\\, d${varName}`, 'indefinite_integral', raw, { variable: varName });
  }

  const derivOrder = '(first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|\\d+(?:st|nd|rd|th))?';
  m = s.match(new RegExp(`\\b(?:the\\s+)?${derivOrder}\\s*(partial\\s+)?derivative\\s+of\\s+(.+?)(?:\\s+(?:with\\s+respect\\s+to|w\\.?r\\.?t\\.?)\\s+([a-z])\\b)?\\s*$`));
  if (m) return derivativeResult(m[3], (m[4] || guessVariable(m[3]) || 'x').trim(), orderValue(m[1] || 'first'), Boolean(m[2]), raw, 'derivative');
  m = s.match(new RegExp(`\\b(?:the\\s+)?${derivOrder}\\s*(partial\\s+)?derivative\\s+with\\s+respect\\s+to\\s+([a-z])\\s+of\\s+(.+?)\\s*$`));
  if (m) return derivativeResult(m[4], m[3], orderValue(m[1] || 'first'), Boolean(m[2]), raw, 'derivative');
  m = s.match(/\b(?:the\s+)?d\s*(?:\^\s*\(?(\d+)\)?)?\s*\/\s*d([a-z])\s*(?:\^\s*\(?(\d+)\)?)?\s*(?:of\s+)?(.+?)\s*$/);
  if (m) return derivativeResult(m[4], m[2], Number(m[1] || m[3] || 1), false, raw, 'derivative');
  m = s.match(/\bdifferentiate\s+(.+?)(?:\s+(?:with\s+respect\s+to|w\.?r\.?t\.?)\s+([a-z]))?\s*$/);
  if (m) return derivativeResult(m[1], (m[2] || guessVariable(m[1]) || 'x').trim(), 1, false, raw, 'derivative');
  m = s.match(/\b(?:the\s+)?derivative\s+of\s+(.+?)(?:\s+with\s+respect\s+to\s+([a-z]))?\s*$/);
  if (m) return derivativeResult(m[1], (m[2] || guessVariable(m[1]) || 'x').trim(), 1, false, raw, 'derivative');

  const limitWord = '(?:approaches|goes\\s+to|tends\\s+to|->|→)';
  m = s.match(new RegExp(`\\b(?:the\\s+)?limit\\s+(?:of\\s+)?(.+?)\\s+as\\s+([a-z])\\s+${limitWord}\\s+(.+?)\\s*$`));
  if (m) return makeResult(`\\lim_{${m[2]} \\to ${inlinePhrase(m[3])}} ${inlinePhrase(m[1])}`, 'limit', raw, { variable: m[2], point: m[3] });
  m = s.match(new RegExp(`\\b(?:the\\s+)?limit\\s+as\\s+([a-z])\\s+${limitWord}\\s+(.+?)\\s+of\\s+(.+?)\\s*$`));
  if (m) return makeResult(`\\lim_{${m[1]} \\to ${inlinePhrase(m[2])}} ${inlinePhrase(m[3])}`, 'limit', raw, { variable: m[1], point: m[2] });
  m = s.match(new RegExp(`\\b(?:the\\s+)?limit\\s+(?:of\\s+)?([a-z])\\s+${limitWord}\\s+(.+?)\\s+of\\s+(.+?)\\s*$`));
  if (m) return makeResult(`\\lim_{${m[1]} \\to ${inlinePhrase(m[2])}} ${inlinePhrase(m[3])}`, 'limit', raw, { variable: m[1], point: m[2] });

  const bigop = '(sum|product|series)';
  m = s.match(new RegExp(`\\b(?:the\\s+)?${bigop}\\s+(?:of\\s+)?(.+?)\\s+from\\s+([a-z])\\s*(?:=|equals|equal\\s+to)?\\s*(.+?)\\s+to\\s+(.+?)\\s*$`));
  if (m) {
    const op = ['product', 'series'].includes(m[1]) ? '\\prod' : '\\sum';
    return makeResult(`${op}_{${m[3]}=${inlinePhrase(m[4])}}^{${inlinePhrase(m[5])}} ${inlinePhrase(m[2])}`, m[1] === 'series' ? 'product' : m[1], raw, { variable: m[3], lower: m[4], upper: m[5] });
  }
  m = s.match(new RegExp(`\\b(?:the\\s+)?${bigop}\\s+from\\s+([a-z])\\s*(?:=|equals|equal\\s+to)?\\s*(.+?)\\s+to\\s+(.+?)\\s+of\\s+(.+?)\\s*$`));
  if (m) {
    const op = ['product', 'series'].includes(m[1]) ? '\\prod' : '\\sum';
    return makeResult(`${op}_{${m[2]}=${inlinePhrase(m[3])}}^{${inlinePhrase(m[4])}} ${inlinePhrase(m[5])}`, m[1] === 'series' ? 'product' : m[1], raw, { variable: m[2], lower: m[3], upper: m[4] });
  }
  m = s.match(new RegExp(`\\b(?:the\\s+)?${bigop}\\s+(?:of\\s+)?(.+?)\\s+from\\s+(.+?)\\s+to\\s+(.+?)\\s*$`));
  if (m) {
    const op = ['product', 'series'].includes(m[1]) ? '\\prod' : '\\sum';
    const varName = guessVariable(m[2]) || 'i';
    return makeResult(`${op}_{${varName}=${inlinePhrase(m[3])}}^{${inlinePhrase(m[4])}} ${inlinePhrase(m[2])}`, m[1] === 'series' ? 'product' : m[1], raw, { variable: varName, lower: m[3], upper: m[4] });
  }
  m = s.match(/\b(?:the\s+)?(sum|product|difference|quotient|ratio)\s+(?:of|between)\s+(.+?)\s+(?:and|to)\s+(.+?)\s*$/);
  if (m) {
    const left = inlinePhrase(m[2]);
    const right = inlinePhrase(m[3]);
    if (m[1] === 'sum') return makeResult(`${left} + ${right}`, 'sum', raw);
    if (m[1] === 'product') return makeResult(`${wrapTerm(left)} \\cdot ${wrapTerm(right)}`, 'product', raw);
    if (m[1] === 'difference') return makeResult(`${left} - ${wrapTerm(right)}`, 'difference', raw);
    return makeResult(`\\frac{${left}}{${right}}`, m[1] === 'quotient' ? 'quotient' : 'ratio', raw);
  }

  m = s.match(/\bfraction\s+(?:of\s+)?(.+?)\s+over\s+(.+?)\s*$/);
  if (m) return makeResult(`\\frac{${inlinePhrase(m[1])}}{${inlinePhrase(m[2])}}`, 'fraction', raw);
  m = s.match(/\b(?:the\s+)?quantity\s+(.+?)\s+over\s+(.+?)\s*$/);
  if (m) return makeResult(`\\frac{${inlinePhrase(m[1])}}{${inlinePhrase(m[2])}}`, 'fraction', raw);
  m = s.match(/\b(.+?)\s+all\s+over\s+(.+?)\s*$/);
  if (m) return makeResult(`\\frac{${inlinePhrase(m[1])}}{${inlinePhrase(m[2])}}`, 'fraction', raw);
  m = s.match(/\b(?:the\s+)?ratio\s+of\s+(.+?)\s+to\s+(.+?)\s*$/);
  if (m) return makeResult(`\\frac{${inlinePhrase(m[1])}}{${inlinePhrase(m[2])}}`, 'ratio', raw);

  const rootKind = '(square\\s+root|cube\\s+root|nth\\s+root|(?:\\d+(?:st|nd|rd|th)|first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\\s+root|sqrt)';
  m = s.match(new RegExp(`\\b(?:the\\s+)?${rootKind}\\s+(?:of\\s+)?(.+?)\\s*$`));
  if (m) {
    const bodyTex = inlinePhrase(m[2].replace(/^(?:the\s+)?quantity\s+/i, ''));
    let latex;
    if (m[1].startsWith('square') || m[1] === 'sqrt') latex = `\\sqrt{${bodyTex}}`;
    else if (m[1].startsWith('cube')) latex = `\\sqrt[3]{${bodyTex}}`;
    else if (m[1].startsWith('nth')) latex = `\\sqrt[n]{${bodyTex}}`;
    else latex = `\\sqrt[${orderValue(m[1].split(/\s+/)[0])}]{${bodyTex}}`;
    return makeResult(latex, 'root', raw);
  }
  m = s.match(/\b(?:the\s+)?root\s+(\d+)\s+of\s+(.+?)\s*$/);
  if (m) return makeResult(`\\sqrt[${m[1]}]{${inlinePhrase(m[2])}}`, 'root', raw);

  m = s.match(/\b(?:the\s+)?(?:absolute\s+value|modulus)\s+(?:of\s+)?(.+?)\s*$/);
  if (m) return makeResult(`\\left|${inlinePhrase(m[1])}\\right|`, 'absolute', raw);

  m = s.match(/\b(?:the\s+)?log(?:arithm)?\s+base\s+(.+?)\s+of\s+(.+?)\s*$/);
  if (m) return makeResult(`\\log_{${inlinePhrase(m[1])}}\\left(${inlinePhrase(m[2])}\\right)`, 'logarithm', raw);

  m = s.match(/\b(?:the\s+)?(?:binomial\s+coefficient\s+)?(.+?)\s+choose\s+(.+?)\s*$/);
  if (m) return makeResult(`\\binom{${inlinePhrase(m[1])}}{${inlinePhrase(m[2])}}`, 'binomial', raw);

  m = s.match(/\b(?:what\s+is\s+)?(.+?)\s+percent\s+of\s+(.+?)\s*$/);
  if (m) return makeResult(`\\frac{${inlinePhrase(m[1])}}{100} \\cdot ${wrapTerm(inlinePhrase(m[2]))}`, 'percent', raw);
  m = s.match(/^(?:what\s+is\s+)?(.+?)\s*%\s+of\s+(.+?)\s*$/);
  if (m) return makeResult(`\\frac{${inlinePhrase(m[1].trim())}}{100} \\cdot ${wrapTerm(inlinePhrase(m[2]))}`, 'percent', raw);

  m = s.match(/\b(?:the\s+)?factorial\s+of\s+(.+?)\s*$/);
  if (m) return makeResult(`\\left(${inlinePhrase(m[1])}\\right)!`, 'factorial', raw);
  m = s.match(/\b(.+?)\s+factorial\s*$/);
  if (m) return makeResult(`\\left(${inlinePhrase(m[1])}\\right)!`, 'factorial', raw);

  m = s.match(/\b(?:the\s+)?reciprocal\s+of\s+(.+?)\s*$/);
  if (m) return makeResult(`\\frac{1}{${inlinePhrase(m[1])}}`, 'reciprocal', raw);

  m = s.match(/\b(?:the\s+)?(square|cube)\s+of\s+(?:the\s+)?quantity\s+(.+?)\s*$/);
  if (m) return makeResult(`\\left(${inlinePhrase(m[2])}\\right)^${m[1] === 'square' ? 2 : 3}`, 'power', raw);
  m = s.match(/\b(?:the\s+)?(square|cube)\s+of\s+(.+?)\s*$/);
  if (m) return makeResult(`\\left(${inlinePhrase(m[2])}\\right)^${m[1] === 'square' ? 2 : 3}`, 'power', raw);
  m = s.match(/\b(?:the\s+)?(square|cube)\s+(.+?)\s*$/);
  if (m && !/^root/.test(s)) return makeResult(`\\left(${inlinePhrase(m[2])}\\right)^${m[1] === 'square' ? 2 : 3}`, 'power', raw);

  m = s.match(/\b(?:the\s+)?quantity\s+(.+?)\s+(squared|cubed)\s*$/);
  if (m) return makeResult(`\\left(${inlinePhrase(m[1])}\\right)^${m[2] === 'squared' ? 2 : 3}`, 'power', raw);
  m = s.match(/\b(?:the\s+)?quantity\s+(.+?)\s*$/);
  if (m) return makeResult(`\\left(${inlinePhrase(m[1])}\\right)`, 'quantity', raw);

  return makeResult(inlinePhrase(s), 'generic', raw);
}


/* ------------------------------------------------------------------------- */
/* Plain-English description: LaTeX or equation AST to a spoken sentence     */
/* ------------------------------------------------------------------------- */

/** Error raised by the natural-language tool wrappers. */
export class NaturalLanguageError extends Error {
  constructor(message, code = 'NLP_ERROR') {
    super(message);
    this.name = 'NaturalLanguageError';
    this.code = code;
  }
}

const GREEK_CHAR_WORDS = {
  'α': 'alpha', 'β': 'beta', 'γ': 'gamma', 'δ': 'delta', 'ε': 'epsilon', 'ϵ': 'epsilon',
  'ζ': 'zeta', 'η': 'eta', 'θ': 'theta', 'ϑ': 'theta', 'ι': 'iota', 'κ': 'kappa',
  'λ': 'lambda', 'μ': 'mu', 'ν': 'nu', 'ξ': 'xi', 'ο': 'omicron', 'π': 'pi', 'ϖ': 'pi',
  'ρ': 'rho', 'ϱ': 'rho', 'σ': 'sigma', 'ς': 'sigma', 'τ': 'tau', 'υ': 'upsilon',
  'φ': 'phi', 'ϕ': 'phi', 'χ': 'chi', 'ψ': 'psi', 'ω': 'omega',
  'Γ': 'capital gamma', 'Δ': 'capital delta', 'Θ': 'capital theta', 'Λ': 'capital lambda',
  'Ξ': 'capital xi', 'Π': 'capital pi', 'Σ': 'capital sigma', 'Υ': 'capital upsilon',
  'Φ': 'capital phi', 'Ψ': 'capital psi', 'Ω': 'capital omega',
  '∞': 'infinity', '∂': 'partial', '∇': 'del',
};

const SPOKEN_RELATIONS = {
  '=': 'equals', '≈': 'is approximately equal to', '≠': 'is not equal to',
  '<': 'is less than', '>': 'is greater than', '≤': 'is less than or equal to',
  '≥': 'is greater than or equal to', '≡': 'is identically equal to',
  '∼': 'is similar to', '≃': 'is approximately equal to', '≅': 'is congruent to',
  '∝': 'is proportional to', '∈': 'is an element of', '∉': 'is not an element of',
  '∋': 'contains', '⊂': 'is a subset of', '⊃': 'is a superset of',
  '⊆': 'is a subset of or equal to', '⊇': 'is a superset of or equal to',
  '→': 'approaches', '⟶': 'approaches', '←': 'is approached from', '↔': 'if and only if',
  '⇒': 'implies', '⟹': 'implies', '⇐': 'is implied by', '⟸': 'is implied by',
  '⇔': 'if and only if', '⟺': 'if and only if', '↦': 'maps to',
  '∣': 'divides', '∥': 'is parallel to', '⊥': 'is perpendicular to',
  '≪': 'is much less than', '≫': 'is much greater than',
};

const SPOKEN_BINARIES = {
  '±': 'plus or minus', '∓': 'minus or plus', '×': 'times', '·': 'times', '⋅': 'times',
  '∙': 'times', '∗': 'times', '÷': 'divided by', '∪': 'union', '∩': 'intersection',
  '∨': 'or', '∧': 'and', '⊕': 'exclusive or', '⊖': 'symmetric difference',
  '⊗': 'tensor product', '∘': 'composed with', '∖': 'minus', '⊎': 'multiset union',
  '⊔': 'join',
};

const SPOKEN_ACCENTS = {
  hat: 'hat', widehat: 'hat', bar: 'bar', overline: 'bar', vec: 'vector',
  overrightarrow: 'vector', dot: 'dot', ddot: 'double dot', dddot: 'triple dot',
  tilde: 'tilde', widetilde: 'tilde', check: 'check', breve: 'breve', ring: 'ring',
  underarrow: 'under arrow', underleftarrow: 'under left arrow',
  underdot: 'under dot', undertilde: 'under tilde',
};

const SPOKEN_FUNCTIONS = {
  sin: 'sine', cos: 'cosine', tan: 'tangent', cot: 'cotangent', sec: 'secant', csc: 'cosecant',
  arcsin: 'arcsine', arccos: 'arccosine', arctan: 'arctangent', arccot: 'arccotangent',
  arcsec: 'arcsecant', arccsc: 'arccosecant', sinh: 'hyperbolic sine', cosh: 'hyperbolic cosine',
  tanh: 'hyperbolic tangent', coth: 'hyperbolic cotangent', sech: 'hyperbolic secant',
  csch: 'hyperbolic cosecant', ln: 'natural log', log: 'log', lg: 'log', exp: 'exponential',
  det: 'determinant', dim: 'dimension', ker: 'kernel', deg: 'degree',
  gcd: 'greatest common divisor', lcm: 'least common multiple', mod: 'modulo', sgn: 'sign',
  tr: 'trace', trace: 'trace', rank: 'rank', arg: 'argument', max: 'maximum', min: 'minimum',
  sup: 'supremum', inf: 'infimum', lim: 'limit', limsup: 'limit superior',
  liminf: 'limit inferior', Pr: 'probability', Re: 'real part', Im: 'imaginary part',
  hom: 'homomorphism',
};

const SPOKEN_BIGOPS = {
  '∑': 'sum', '∏': 'product', '∐': 'coproduct', '∫': 'integral', '∬': 'double integral',
  '∭': 'triple integral', '⨌': 'quadruple integral', '∮': 'contour integral',
  '∯': 'surface integral', '∰': 'volume integral', '⋃': 'big union', '⋂': 'big intersection',
  '⋁': 'disjunction', '⋀': 'conjunction', '⨁': 'direct sum', '⨂': 'tensor product',
  '⨀': 'circled dot product', '⨄': 'disjoint union', '⨆': 'disjoint union',
  lim: 'limit', limsup: 'limit superior', liminf: 'limit inferior',
  max: 'maximum', min: 'minimum', sup: 'supremum', inf: 'infimum',
};

const INTEGRAL_OPS = new Set(['∫', '∬', '∭', '⨌', '∮', '∯', '∰']);
const LIMIT_OPS = new Set(['lim', 'limsup', 'liminf', 'max', 'min', 'sup', 'inf']);
const FUNCTION_LETTERS = new Set(['f', 'g', 'h', 'P', 'F', 'G', 'H']);

const CHAR_WORDS = {
  '∘': 'degrees', '□': 'square', '→': 'right arrow',
  '½': 'one half', '⅓': 'one third', '⅔': 'two thirds', '¼': 'one quarter', '¾': 'three quarters', '←': 'left arrow', '↔': 'left right arrow', '⇒': 'double right arrow',
  '⇐': 'double left arrow', '⇔': 'double left right arrow', '↦': 'maps to arrow',
  '∠': 'angle', '△': 'triangle', '°': 'degrees', '!': 'factorial', '%': 'percent',
  '∅': 'empty set', '(': 'open parenthesis', ')': 'close parenthesis',
  '[': 'open bracket', ']': 'close bracket', '{': 'open brace', '}': 'close brace',
  '|': 'vertical bar', '‖': 'double vertical bar', '⟨': 'open angle bracket',
  '⟩': 'close angle bracket', '⌊': 'open floor', '⌋': 'close floor',
  '⌈': 'open ceiling', '⌉': 'close ceiling', '+': 'plus', '−': 'minus', '-': 'minus',
  '±': 'plus or minus', '∓': 'minus or plus', '×': 'times', '·': 'times', '⋅': 'times',
  '÷': 'divided by', '/': 'over', '*': 'times', ',': 'comma', ';': 'semicolon', ':': 'colon',
  '.': 'point', "'": 'prime', '′': 'prime', '″': 'double prime', '…': 'dot dot dot',
  '⋯': 'dot dot dot', '⋮': 'vertical dots', '⋱': 'diagonal dots',
  '∼': 'similar to', '≃': 'approximately equal to',
};

const OPEN_DELIMS = { '(': ')', '[': ']', '{': '}', '⟨': '⟩', '⌊': '⌋', '⌈': '⌉', '⟦': '⟧', '‖': '‖', '|': '|' };
const CLOSE_DELIM_WORDS = {
  ')': 'close parenthesis', ']': 'close bracket', '}': 'close brace', '⟩': 'close angle bracket',
  '⌋': 'close floor', '⌉': 'close ceiling', '⟧': 'close double bracket', '|': 'vertical bar',
  '‖': 'double vertical bar',
};
const OPEN_DELIM_WORDS = {
  '(': 'open parenthesis', '[': 'open bracket', '{': 'open brace', '⟨': 'open angle bracket',
  '⌊': 'open floor', '⌈': 'open ceiling', '⟦': 'open double bracket', '|': 'vertical bar',
  '‖': 'double vertical bar',
};

function ordinalWord(value) {
  const n = Number(value);
  if (!Number.isFinite(n)) return `${value}th`;
  const tail = Math.abs(n) % 100;
  if (tail >= 11 && tail <= 13) return `${n}th`;
  switch (tail % 10) {
    case 1: return `${n}st`;
    case 2: return `${n}nd`;
    case 3: return `${n}rd`;
    default: return `${n}th`;
  }
}

function collapseSpaces(text) {
  return String(text ?? '').replace(/\s+/g, ' ').trim();
}

function symbolWord(name) {
  const s = String(name ?? '');
  if (Object.prototype.hasOwnProperty.call(GREEK_CHAR_WORDS, s)) return GREEK_CHAR_WORDS[s];
  if (Object.prototype.hasOwnProperty.call(CHAR_WORDS, s)) return CHAR_WORDS[s];
  return s;
}

function spokenFunction(name) {
  const s = String(name ?? '');
  if (Object.prototype.hasOwnProperty.call(SPOKEN_FUNCTIONS, s)) return SPOKEN_FUNCTIONS[s];
  const lower = s.toLowerCase();
  if (Object.prototype.hasOwnProperty.call(SPOKEN_FUNCTIONS, lower)) return SPOKEN_FUNCTIONS[lower];
  return s;
}

function powerSuffix(expText) {
  if (expText === '2') return ' squared';
  if (expText === '3') return ' cubed';
  return ` to the power of ${expText}`;
}

/* ------------------------------------------------------------------ */
/* Presentation AST -> description tree                                */
/* ------------------------------------------------------------------ */

function flattenNodes(nodes, out = []) {
  if (!nodes) return out;
  if (!Array.isArray(nodes)) {
    if (typeof nodes === 'object') {
      if (nodes.type === 'math' || nodes.type === 'row') flattenNodes(nodes.children || [], out);
      else out.push(nodes);
    }
    return out;
  }
  for (const node of nodes) {
    if (!node) continue;
    if (Array.isArray(node)) flattenNodes(node, out);
    else if (node.type === 'math' || node.type === 'row') flattenNodes(node.children || [], out);
    else out.push(node);
  }
  return out;
}

function charToSemantic(token) {
  const value = String(token.value ?? '');
  if (token.role === 'number') return { k: 'num', v: value };
  if (token.unknown) {
    const word = token.unknown.replace(/^\\/, '');
    const spoken = { bmod: 'modulo', pmod: 'modulo' }[word];
    return { k: 'sym', name: spoken || word };
  }
  if (value === '∘') return { k: 'sym', name: 'degrees' };
  return { k: 'sym', name: value };
}

function parseNode(node) {
  if (!node || typeof node !== 'object') return { k: 'empty' };
  if (node.k) return node;
  switch (node.type) {
    case 'math':
    case 'row':
      return parseSequenceNodes(node.children || []);
    case 'char':
      return charToSemantic(node);
    case 'text': {
      const role = node.role || 'text';
      if (role === 'function') return { k: 'op', name: String(node.text || '').trim() };
      if (role === 'chem') return { k: 'chem', raw: String(node.text || '') };
      return { k: 'text', t: String(node.text || '').trim() };
    }
    case 'space':
      return { k: 'empty' };
    case 'template':
      return parseTemplate(node.template || 'frac', node.slots || [], node.props || {});
    case 'matrix': {
      const rows = (node.rows || []).map(row => {
        const cells = Array.isArray(row) ? row : (row.cells || []);
        return cells.map(cell => parseSequenceNodes(Array.isArray(cell) ? cell : [cell]));
      });
      return { k: 'matrix', rows, env: node.props && node.props.env ? node.props.env : null };
    }
    case 'pile': {
      const rows = (node.rows || []).map(row => parseSequenceNodes(Array.isArray(row) ? row : []));
      return { k: 'pile', rows };
    }
    case 'lines': {
      const rows = (node.lines || []).map(row => parseSequenceNodes(Array.isArray(row) ? row : []));
      return { k: 'pile', rows };
    }
    case 'accent':
    case 'overunder':
    case 'arrow':
    case 'fence':
    case 'box':
    case 'strike':
      return parseTemplate(node.type, node.slots || [], { ...(node.props || {}), ...(node.kind ? { kind: node.kind } : {}) });
    case 'chem-structure':
      return { k: 'chem', raw: String(node.props && node.props.smiles ? node.props.smiles : 'structure') };
    case 'orbital':
      return { k: 'chem', raw: String(node.props && node.props.config ? node.props.config : 'orbital diagram') };
    case 'lewis':
      return { k: 'chem', raw: String(node.props && node.props.element ? node.props.element : 'Lewis structure') };
    default:
      if (Array.isArray(node.children)) return parseSequenceNodes(node.children);
      if (Array.isArray(node.slots)) return parseSequenceNodes(node.slots.flat());
      return { k: 'empty' };
  }
}

function parseTemplate(name, slots, props) {
  const slot = (i) => parseSequenceNodes(slots[i] || []);
  const has = (i) => Array.isArray(slots[i]) && slots[i].length > 0;
  switch (name) {
    case 'frac':
      return { k: 'frac', kind: props.variant || 'bar', num: slot(0), den: has(1) ? slot(1) : { k: 'empty' } };
    case 'mixed':
      return { k: 'mixed', whole: slot(0), num: slot(1), den: slot(2) };
    case 'binom':
      return { k: 'frac', kind: 'binom', num: slot(0), den: slot(1) };
    case 'root':
      return { k: 'sqrt', arg: slot(0), index: props.index && has(1) ? slot(1) : null };
    case 'longdiv':
      return { k: 'frac', kind: 'longdiv', num: slot(0), den: slot(1) };
    case 'scripts':
      return parseScriptsTemplate(slots, props);
    case 'nary': {
      const op = String(props.op == null ? '∑' : props.op);
      let bodyNodes = slots[0] || [];
      let variable = null;
      if (INTEGRAL_OPS.has(op)) {
        const stripped = splitIntegralDifferential(bodyNodes);
        bodyNodes = stripped.nodes;
        variable = stripped.variable;
      }
      return {
        k: 'bigop',
        op,
        body: parseSequenceNodes(bodyNodes),
        lower: has(1) ? slot(1) : null,
        upper: has(2) ? slot(2) : null,
        variable,
      };
    }
    case 'fence': {
      const open = props.left == null ? '(' : String(props.left);
      const close = props.right == null ? ')' : String(props.right);
      const body = slots.length <= 1 ? slot(0) : { k: 'list', args: slots.map((_, i) => slot(i)) };
      return { k: 'delim', open, close, body };
    }
    case 'cases':
      return { k: 'cases', rows: slots.map((_, i) => slot(i)) };
    case 'accent':
      return { k: 'accent', name: String(props.kind || 'hat'), base: slot(0) };
    case 'overunder':
      return { k: 'over', name: String(props.kind || 'overline'), base: slot(0), label: has(1) ? slot(1) : null };
    case 'arrow':
      return { k: 'arrow', kind: String(props.kind || 'rightarrow'), above: slot(0), below: has(1) ? slot(1) : null };
    case 'box':
      return { k: 'style', style: 'boxed', body: slot(0) };
    case 'strike':
      return { k: 'style', style: 'strike', body: slot(0) };
    case 'chem-formula':
    case 'chem-equation': {
      let raw = props.source ? String(props.source) : '';
      if (!raw) {
        const flat = flattenNodes(slots.flat ? slots.flat(Infinity) : []);
        raw = flat.map(n => (n && (n.value || n.text)) || '').join('');
      }
      return { k: 'chem', raw };
    }
    case 'space':
    case 'phantom':
      return { k: 'empty' };
    default: {
      const parts = slots.map((_, i) => slot(i)).filter(p => p.k !== 'empty');
      if (!parts.length) return { k: 'empty' };
      if (parts.length === 1) return parts[0];
      return { k: 'mul', args: parts, explicit: true };
    }
  }
}

function isPrimeToken(node) {
  return node && node.type === 'char' && (node.value === '′' || node.value === "'");
}

function parseScriptsTemplate(slots, props) {
  const base = parseSequenceNodes(slots[0] || []);
  const has = (i) => Array.isArray(slots[i]) && slots[i].length > 0;
  const supRaw = (slots[2] || []).filter(n => n && n.type !== 'space');
  if (!props.pre && !props.tensor && supRaw.length > 0 && supRaw.every(isPrimeToken)) {
    return { k: 'prime', base, marks: supRaw.length };
  }
  if (props.pre || props.tensor) {
    if (props.tensor) {
      const preSub = has(1) ? parseSequenceNodes(slots[1]) : null;
      const preSup = has(2) ? parseSequenceNodes(slots[2]) : null;
      const postSub = has(3) ? parseSequenceNodes(slots[3]) : null;
      const postSup = has(4) ? parseSequenceNodes(slots[4]) : null;
      let node = base;
      if (postSub || postSup) node = scriptedNode(base, postSub, postSup);
      if (preSub || preSup) return { k: 'prescript', base: node, preSub, preSup };
      return node;
    }
    const preSub = has(1) ? parseSequenceNodes(slots[1]) : null;
    const preSup = has(2) ? parseSequenceNodes(slots[2]) : null;
    return { k: 'prescript', base, preSub, preSup };
  }
  const sub = has(1) ? parseSequenceNodes(slots[1]) : null;
  const sup = has(2) ? parseSequenceNodes(slots[2]) : null;
  if (base.k === 'op') return { k: 'func', name: base.name, power: sup, sub, arg: null };
  if (base.k === 'func' && !base.arg) {
    return { ...base, power: sup || base.power || null, sub: sub || base.sub || null };
  }
  return scriptedNode(base, sub, sup);
}

function scriptedNode(base, sub, sup) {
  if (sub && sup) return { k: 'subsup', base, sub, sup };
  if (sub) return { k: 'subscript', base, sub };
  if (sup) return { k: 'power', base, exp: sup };
  return base;
}

function splitIntegralDifferential(nodes) {
  const flat = flattenNodes(nodes);
  const idx = [];
  flat.forEach((n, i) => { if (n && n.type !== 'space') idx.push(i); });
  if (idx.length >= 2) {
    const lastI = idx[idx.length - 1];
    const prevI = idx[idx.length - 2];
    const last = flat[lastI];
    const prev = flat[prevI];
    if (last && last.type === 'char' && /^[A-Za-z\u0370-\u03ff]$/.test(String(last.value))
        && prev && prev.type === 'char' && prev.value === 'd') {
      return { nodes: flat.slice(0, prevI), variable: String(last.value) };
    }
  }
  return { nodes, variable: null };
}

function atomizeNodes(nodes) {
  const out = [];
  for (const node of flattenNodes(nodes)) {
    if (!node || node.type === 'space') continue;
    if (node.type === 'char') {
      const unknown = node.props && typeof node.props.unknownLatex === 'string' ? node.props.unknownLatex : '';
      out.push({ t: 'char', value: String(node.value ?? ''), role: node.role || '', unknown });
    } else out.push(parseNode(node));
  }
  return out;
}

function isOpenCharToken(it) {
  return it && it.t === 'char' && Object.prototype.hasOwnProperty.call(OPEN_DELIMS, it.value)
    && (it.role === 'open' || it.value === '|' || it.value === '‖');
}

function groupDelimiters(items) {
  const out = [];
  let i = 0;
  while (i < items.length) {
    const it = items[i];
    if (isOpenCharToken(it)) {
      const open = it.value;
      const want = OPEN_DELIMS[open];
      let depth = 0;
      let found = -1;
      for (let j = i; j < items.length; j++) {
        const t = items[j];
        if (!t || t.t !== 'char') continue;
        if (open === '|' || open === '‖') {
          if (j > i && t.value === open) { found = j; break; }
        } else if (t.value === open && t.role === 'open') {
          depth += 1;
        } else if (t.value === want && (t.role === 'close' || open === '⟨' || open === '⟦')) {
          depth -= 1;
          if (depth === 0) { found = j; break; }
        }
      }
      if (found > i) {
        const inner = groupDelimiters(items.slice(i + 1, found));
        out.push({ k: 'delim', open, close: items[found].value, body: parseSequenceItems(inner) });
        i = found + 1;
        continue;
      }
    }
    out.push(it);
    i += 1;
  }
  return out;
}

function isDigitToken(it) {
  return it && it.t === 'char' && /^[0-9]$/.test(it.value);
}

function mergeNumbers(items) {
  const out = [];
  let i = 0;
  while (i < items.length) {
    const it = items[i];
    const startsDecimal = it && it.t === 'char' && it.value === '.' && isDigitToken(items[i + 1]);
    if (isDigitToken(it) || startsDecimal) {
      let text = '';
      let j = i;
      while (j < items.length) {
        const t = items[j];
        if (isDigitToken(t)) { text += t.value; j += 1; continue; }
        if (t && t.t === 'char' && t.value === '.' && isDigitToken(items[j + 1])) { text += '.'; j += 1; continue; }
        break;
      }
      out.push({ k: 'num', v: text });
      i = j;
      continue;
    }
    out.push(it);
    i += 1;
  }
  return out;
}

function fixScriptedNumbers(items) {
  const out = [];
  for (let i = 0; i < items.length; i += 1) {
    const it = items[i];
    const next = items[i + 1];
    if (it && it.k === 'num' && next
        && (next.k === 'power' || next.k === 'subscript' || next.k === 'subsup')
        && next.base && next.base.k === 'num' && /^[0-9]$/.test(next.base.v)) {
      out.push({ ...next, base: { k: 'num', v: it.v + next.base.v } });
      i += 1;
      continue;
    }
    out.push(it);
  }
  return out;
}

function rebalanceBigopBodies(nodes) {
  const list = flattenNodes(nodes);
  const out = [];
  for (let i = 0; i < list.length; i += 1) {
    const node = list[i];
    if (node && node.type === 'template' && node.template === 'nary'
        && Array.isArray(node.slots) && Array.isArray(node.slots[0])) {
      const body = flattenNodes(node.slots[0]);
      let balance = 0;
      for (const n of body) {
        if (n && n.type === 'char') {
          if (n.value === '(') balance += 1;
          else if (n.value === ')') balance -= 1;
        }
      }
      if (balance > 0) {
        const extra = [];
        let j = i + 1;
        while (j < list.length && balance > 0) {
          const n = list[j];
          extra.push(n);
          if (n && n.type === 'char') {
            if (n.value === '(') balance += 1;
            else if (n.value === ')') balance -= 1;
          }
          j += 1;
        }
        if (balance === 0) {
          out.push({ ...node, slots: [[...node.slots[0], ...extra], ...node.slots.slice(1)] });
          i = j - 1;
          continue;
        }
      }
    }
    out.push(node);
  }
  return out;
}

function pullDifferentialIntoIntegral(items) {
  const list = (items || []).filter(Boolean);
  if (list.length < 3) return list;
  const last = list[list.length - 1];
  const prev = list[list.length - 2];
  const isLetter = (it) => it && it.t === 'char' && /^[A-Za-z\u0370-\u03ff]$/.test(it.value);
  if (!isLetter(last) || !(prev && prev.t === 'char' && prev.value === 'd')) return list;
  for (let k = list.length - 3; k >= 0; k -= 1) {
    const it = list[k];
    if (it && it.k === 'bigop' && INTEGRAL_OPS.has(it.op)) {
      if (!it.variable) it.variable = last.value;
      return list.filter(x => x !== prev && x !== last);
    }
  }
  return list;
}

function parseSequenceNodes(nodes) {
  const balanced = rebalanceBigopBodies(nodes);
  const items = groupDelimiters(atomizeNodes(balanced));
  return parseSequenceItems(pullDifferentialIntoIntegral(fixScriptedNumbers(mergeNumbers(items))));
}

function relationToken(it) {
  if (!it || it.t !== 'char') return null;
  if (it.role === 'relation') return it.value;
  if (Object.prototype.hasOwnProperty.call(SPOKEN_RELATIONS, it.value) && it.role !== 'operator' && it.role !== 'open' && it.role !== 'close') return it.value;
  return null;
}

function splitOnComma(items) {
  const parts = [];
  let current = [];
  for (const it of items) {
    if (it && it.t === 'char' && it.value === ',' && it.role === 'punctuation') {
      parts.push(current);
      current = [];
    } else current.push(it);
  }
  parts.push(current);
  const filled = parts.map(p => p.filter(Boolean)).filter(p => p.length);
  return filled.length > 1 ? filled : null;
}

function splitOnPunctuation(items, mark) {
  const parts = [];
  let current = [];
  for (const it of items) {
    if (it && it.t === 'char' && it.value === mark) {
      parts.push(current);
      current = [];
    } else current.push(it);
  }
  parts.push(current);
  const filled = parts.map(p => p.filter(Boolean)).filter(p => p.length);
  return filled.length > 1 ? filled : null;
}

function splitOnRelation(items) {
  const ops = [];
  const args = [];
  let current = [];
  let found = false;
  for (const it of items) {
    const op = relationToken(it);
    if (op) {
      ops.push(op);
      args.push(current);
      current = [];
      found = true;
    } else current.push(it);
  }
  args.push(current);
  if (!found) return null;
  if (!args.some(part => part.length > 0)) return null;
  return { ops, args };
}

function parseSequenceItems(items) {
  const list = (items || []).filter(Boolean);
  if (!list.length) return { k: 'empty' };
  if (list.length === 1 && list[0].t === 'char') return charToSemantic(list[0]);
  const commaParts = splitOnComma(list);
  if (commaParts) return { k: 'list', args: commaParts.map(part => parseSequenceItems(part)) };
  const colonParts = splitOnPunctuation(list, ':');
  if (colonParts) return { k: 'joined', sep: ' : ', args: colonParts.map(part => parseSequenceItems(part)) };
  const semicolonParts = splitOnPunctuation(list, ';');
  if (semicolonParts) return { k: 'joined', sep: ' ; ', args: semicolonParts.map(part => parseSequenceItems(part)) };
  const rel = splitOnRelation(list);
  if (rel) return { k: 'rel', ops: rel.ops, args: rel.args.map(part => parseSequenceItems(part)) };
  return parseExpressionItems(list);
}

function isAddToken(it) {
  if (!it || it.t !== 'char' || it.role !== 'operator') return null;
  if (it.value === '+') return '+';
  if (it.value === '-' || it.value === '−') return '-';
  return null;
}

function isFactorJoinerToken(it) {
  if (!it || it.t !== 'char') return false;
  if (it.role === 'operator' && (it.value === '×' || it.value === '·' || it.value === '⋅' || it.value === '∙' || it.value === '÷' || it.value === '*')) return true;
  if (Object.prototype.hasOwnProperty.call(SPOKEN_BINARIES, it.value) && it.role === 'operator') return true;
  return false;
}

function splitAdditive(items) {
  const terms = [];
  let sign = '+';
  let current = [];
  const pushTerm = () => {
    if (current.length) {
      terms.push({ sign, items: current });
      current = [];
    }
  };
  for (const it of items) {
    const add = isAddToken(it);
    if (add) {
      if (!current.length) {
        if (add === '-') sign = sign === '+' ? '-' : '+';
        continue;
      }
      const prev = current[current.length - 1];
      if (isFactorJoinerToken(prev)) { current.push(it); continue; }
      pushTerm();
      sign = add === '+' ? '+' : '-';
      continue;
    }
    current.push(it);
  }
  pushTerm();
  if (!terms.length) return [{ sign: '+', items: [] }];
  return terms;
}

function parseExpressionItems(items) {
  const list = (items || []).filter(Boolean);
  if (!list.length) return { k: 'empty' };
  const terms = splitAdditive(list);
  if (terms.length === 1 && terms[0].sign === '+') return parseBinopItems(terms[0].items);
  const describedTerms = [];
  for (const term of terms) {
    const node = parseBinopItems(term.items);
    if (node.k === 'empty') continue;
    describedTerms.push({ sign: term.sign, node });
  }
  if (!describedTerms.length) return { k: 'empty' };
  return { k: 'sum', terms: describedTerms };
}

function parseBinopItems(items) {
  const list = (items || []).filter(Boolean);
  for (let i = 0; i < list.length; i++) {
    const it = list[i];
    if (it && it.t === 'char' && Object.prototype.hasOwnProperty.call(SPOKEN_BINARIES, it.value) && it.role === 'operator') {
      const left = list.slice(0, i);
      const right = list.slice(i + 1);
      if (!left.length || !right.length) continue;
      return { k: 'binop', op: it.value, left: parseMultiplicativeItems(left), right: parseBinopItems(right) };
    }
  }
  return parseMultiplicativeItems(list);
}

function parseMultiplicativeItems(items) {
  const list = (items || []).filter(Boolean);
  if (!list.length) return { k: 'empty' };
  const parts = [];
  const ops = [];
  let current = [];
  for (const it of list) {
    if (it && it.t === 'char' && it.value === '/') {
      parts.push(current);
      ops.push('/');
      current = [];
      continue;
    }
    if (it && it.t === 'char' && it.value === '÷') {
      parts.push(current);
      ops.push('÷');
      current = [];
      continue;
    }
    current.push(it);
  }
  parts.push(current);
  let node = parseFactorSequence(parts[0] || []);
  for (let i = 0; i < ops.length; i += 1) {
    const right = parseFactorSequence(parts[i + 1] || []);
    if (ops[i] === '/') node = { k: 'frac', kind: 'slash', num: node, den: right };
    else node = { k: 'binop', op: '÷', left: node, right };
  }
  return node;
}

function isFunctionHead(it) {
  if (!it) return false;
  if (it.k === 'op') return true;
  if (it.k === 'func' && !it.arg) return true;
  return false;
}

function isParenDelim(node) {
  return node && node.k === 'delim' && node.open === '(' && node.close === ')';
}

function parseSingleFactor(items, i) {
  const it = items[i];
  if (!it) return { node: { k: 'empty' }, next: i + 1 };
  if (it.t === 'char') return { node: charToSemantic(it), next: i + 1 };
  return { node: it, next: i + 1 };
}

function quantityWrap(node) {
  if (node && (node.k === 'sum' || node.k === 'binop' || node.k === 'rel')) return { k: 'quantity', body: node };
  return node;
}

function parseFactorSequence(items) {
  const list = (items || []).filter(Boolean);
  const nodes = [];
  let i = 0;
  while (i < list.length) {
    const it = list[i];
    if (it && it.t === 'char' && it.value === '!') {
      if (nodes.length) nodes[nodes.length - 1] = { k: 'factorial', base: nodes[nodes.length - 1] };
      else nodes.push({ k: 'sym', name: '!' });
      i += 1;
      continue;
    }
    if (it && it.t === 'char' && it.value === '%') {
      if (nodes.length) nodes[nodes.length - 1] = { k: 'postfix', word: 'percent', base: nodes[nodes.length - 1] };
      else nodes.push({ k: 'sym', name: '%' });
      i += 1;
      continue;
    }
    if (it && it.t === 'char' && it.value === '°') {
      const next = list[i + 1];
      const nextName = next && next.t === 'char' ? next.value : (next && next.k === 'sym' ? next.name : '');
      if (nextName === 'C') {
        if (nodes.length) nodes[nodes.length - 1] = { k: 'postfix', word: 'degrees Celsius', base: nodes[nodes.length - 1] };
        else nodes.push({ k: 'text', t: 'degrees Celsius' });
        i += 2;
        continue;
      }
      if (nextName === 'F') {
        if (nodes.length) nodes[nodes.length - 1] = { k: 'postfix', word: 'degrees Fahrenheit', base: nodes[nodes.length - 1] };
        else nodes.push({ k: 'text', t: 'degrees Fahrenheit' });
        i += 2;
        continue;
      }
      if (nodes.length) nodes[nodes.length - 1] = { k: 'postfix', word: 'degrees', base: nodes[nodes.length - 1] };
      else nodes.push({ k: 'sym', name: '°' });
      i += 1;
      continue;
    }
    if (it && it.t === 'char' && (it.value === '′' || it.value === "'")) {
      if (nodes.length) nodes[nodes.length - 1] = { k: 'prime', base: nodes[nodes.length - 1], marks: 1 };
      else nodes.push({ k: 'sym', name: it.value });
      i += 1;
      continue;
    }
    if (isAddToken(it) === '-') {
      const res = parseSingleFactor(list, i + 1);
      nodes.push({ k: 'neg', arg: res.node });
      i = res.next;
      continue;
    }
    if (it && it.t === 'char' && (it.value === '√' || it.value === '∛' || it.value === '∜')) {
      const res = parseSingleFactor(list, i + 1);
      let arg = res.node;
      if (isParenDelim(arg)) arg = arg.body;
      const index = it.value === '∛' ? '3' : (it.value === '∜' ? '4' : null);
      nodes.push({ k: 'sqrt', arg, index: index ? { k: 'num', v: index } : null });
      i = res.next;
      continue;
    }
    if (it && it.t === 'char' && (it.value === '±' || it.value === '∓')) {
      const res = parseSingleFactor(list, i + 1);
      const word = it.value === '±' ? 'plus or minus' : 'minus or plus';
      nodes.push({ k: 'prefix', word, arg: res.node });
      i = res.next;
      continue;
    }
    const res = parseSingleFactor(list, i);
    let node = res.node;
    i = res.next;
    if ((node.k === 'func' && !node.arg) || node.k === 'op') {
      let j = i;
      const argItems = [];
      while (j < list.length && !isFunctionHead(list[j])) { argItems.push(list[j]); j += 1; }
      if (argItems.length) {
        let arg;
        if (argItems.length === 1 && isParenDelim(argItems[0])) arg = quantityWrap(argItems[0].body);
        else arg = parseMultiplicativeItems(argItems);
        node = node.k === 'func'
          ? { ...node, arg }
          : { k: 'func', name: node.name, power: null, sub: null, arg };
        i = j;
      } else if (node.k === 'op') {
        node = { k: 'func', name: node.name, power: null, sub: null, arg: null };
      }
      nodes.push(node);
      continue;
    }
    if (i < list.length && isParenDelim(list[i])
        && ((node.k === 'sym' && FUNCTION_LETTERS.has(node.name)) || node.k === 'prime')) {
      node = { k: 'applied', head: node, arg: quantityWrap(list[i].body) };
      i += 1;
    }
    nodes.push(node);
  }
  if (!nodes.length) return { k: 'empty' };
  if (nodes.length === 1) return nodes[0];
  return { k: 'mul', args: nodes, explicit: false };
}

/* ------------------------------------------------------------------ */
/* Description tree -> English                                         */
/* ------------------------------------------------------------------ */

function describeProduct(node) {
  const parts = (node.args || []).map(describeTree).filter(Boolean);
  if (!parts.length) return '';
  let out = '';
  let lastKind = '';
  for (const part of parts) {
    if (!out) {
      out = part;
    } else if (node.explicit) {
      out += ` times ${part}`;
    } else if (/^[A-Za-z]$/.test(part)) {
      if (lastKind === 'digit' || lastKind === 'letter') out += part;
      else if (lastKind === 'word') out += ` ${part}`;
      else out += ` times ${part}`;
    } else if (/^[A-Za-z][A-Za-z ]*$/.test(part)) {
      if (lastKind === 'digit') out += ` ${part}`;
      else out += ` times ${part}`;
    } else {
      out += ` times ${part}`;
    }
    if (/^[A-Za-z]$/.test(part)) lastKind = 'letter';
    else if (/^\d+$/.test(part)) lastKind = 'digit';
    else if (/^[A-Za-z][A-Za-z ]*$/.test(part)) lastKind = 'word';
    else lastKind = 'other';
  }
  return out;
}

function describeDelimiter(node) {
  const open = String(node.open == null ? '(' : node.open);
  const close = String(node.close == null ? ')' : node.close);
  const body = describeTree(node.body);
  if (open === '|' && close === '|') return body ? `the absolute value of ${body}` : 'an empty absolute value';
  if (open === '‖' && close === '‖') return body ? `the norm of ${body}` : 'an empty norm';
  if (open === '⌊' && close === '⌋') return `the floor of ${body}`;
  if (open === '⌈' && close === '⌉') return `the ceiling of ${body}`;
  const openWord = OPEN_DELIM_WORDS[open] || `open ${open}`;
  const closeWord = CLOSE_DELIM_WORDS[close] || `close ${close}`;
  if (!body) return `${openWord} ${closeWord}`;
  return `${openWord} ${body} ${closeWord}`;
}

function describeMatrix(node) {
  const rows = node.rows || [];
  const rendered = rows.map(row => (row || []).map(cell => describeTree(cell)).filter(Boolean).join(', '));
  const filled = rendered.filter(Boolean);
  if (!filled.length) return 'an empty matrix';
  const cols = Math.max(0, ...rows.map(row => (row || []).length));
  if (node.env === 'cases') return `a piecewise expression with rows ${filled.join('; ')}`;
  return `a ${filled.length} by ${cols} matrix with rows ${filled.join('; ')}`;
}

function describeBigOp(node) {
  const op = String(node.op == null ? '∑' : node.op);
  const name = SPOKEN_BIGOPS[op] || `big operator ${op}`;
  const body = describeTree(node.body);
  const lower = node.lower ? describeTree(node.lower) : '';
  const upper = node.upper ? describeTree(node.upper) : '';
  if (INTEGRAL_OPS.has(op)) {
    let out = `the ${name}`;
    if (lower && upper) out += ` from ${lower} to ${upper}`;
    else if (lower) out += ` from ${lower}`;
    else if (upper) out += ` to ${upper}`;
    if (body) out += ` of ${body}`;
    if (node.variable) out += ` with respect to ${symbolWord(node.variable)}`;
    return out;
  }
  if (op === 'lim' || op === 'limsup' || op === 'liminf') {
    let out = `the ${name}`;
    if (lower) out += ` as ${lower}`;
    if (body) out += ` of ${body}`;
    return out;
  }
  if (LIMIT_OPS.has(op)) {
    let out = `the ${name}`;
    if (lower) out += ` over ${lower}`;
    if (body) out += ` of ${body}`;
    return out;
  }
  let out = `the ${name}`;
  if (lower) out += ` from ${lower}`;
  if (upper) out += ` to ${upper}`;
  if (body) out += ` of ${body}`;
  return out;
}

function describeOver(node) {
  const kind = node.name || 'overline';
  const base = describeTree(node.base);
  const label = node.label ? describeTree(node.label) : '';
  if (kind === 'overline') return `${base} with a bar over it`;
  if (kind === 'underline') return `${base} with a line under it`;
  if (kind === 'overbrace') return label ? `${base} with ${label} above` : `${base} with a brace above`;
  if (kind === 'underbrace') return label ? `${base} with ${label} below` : `${base} with a brace below`;
  if (kind === 'overarrow' || kind === 'overrightarrow') return label ? `${base} with ${label} above` : `${base} with an arrow above`;
  if (kind === 'underarrow' || kind === 'underrightarrow') return label ? `${base} with ${label} below` : `${base} with an arrow below`;
  if (kind === 'overset') return label ? `${base} with ${label} above` : base;
  if (kind === 'underset') return label ? `${base} with ${label} below` : base;
  return label ? `${base} with ${label} above` : base;
}

function describeArrow(node) {
  const kinds = {
    rightarrow: 'right arrow', leftarrow: 'left arrow', leftrightarrow: 'left right arrow',
    Rightarrow: 'double right arrow', Leftarrow: 'double left arrow',
    Leftrightarrow: 'double left right arrow', mapsto: 'maps-to arrow',
    rightharpoonup: 'right harpoon', leftharpoonup: 'left harpoon',
    equilibrium: 'equilibrium arrow', longequal: 'long equals sign',
  };
  const word = kinds[node.kind] || 'arrow';
  const above = describeTree(node.above);
  const below = node.below ? describeTree(node.below) : '';
  const conditions = [];
  if (above) conditions.push(`${above} above`);
  if (below) conditions.push(`${below} below`);
  return conditions.length ? `a ${word} with ${conditions.join(' and ')}` : `a ${word}`;
}

function describeTree(node) {
  if (!node) return '';
  if (node.k === undefined) return describeTree(parseNode(node));
  switch (node.k) {
    case 'empty':
      return '';
    case 'num':
      return String(node.v);
    case 'sym':
      return symbolWord(node.name);
    case 'text':
      return String(node.t || '');
    case 'op':
      return spokenFunction(node.name);
    case 'chem':
      return `chemical expression ${node.raw}`;
    case 'quantity':
      return `the quantity ${describeTree(node.body)}`;
    case 'func': {
      let out = spokenFunction(node.name);
      if (node.power) out += powerSuffix(describeTree(node.power));
      if (node.sub) out += ` base ${describeTree(node.sub)}`;
      if (node.arg) out += ` of ${describeTree(node.arg)}`;
      return out;
    }
    case 'applied':
      return `${describeTree(node.head)} of ${describeTree(node.arg)}`;
    case 'frac': {
      if (node.kind === 'binom') return `${describeTree(node.num)} choose ${describeTree(node.den)}`;
      return `the fraction ${describeTree(node.num)} over ${describeTree(node.den)}`;
    }
    case 'mixed':
      return `${describeTree(node.whole)} and ${describeTree(node.num)} over ${describeTree(node.den)}`;
    case 'sqrt': {
      const arg = describeTree(node.arg);
      if (!node.index) return `the square root of ${arg}`;
      const idx = describeTree(node.index);
      if (idx === '2') return `the square root of ${arg}`;
      if (idx === '3') return `the cube root of ${arg}`;
      const word = /^\d+$/.test(idx) ? ordinalWord(idx) : `${idx}th`;
      return `the ${word} root of ${arg}`;
    }
    case 'power': {
      const expText = describeTree(node.exp);
      if (expText === 'degrees') return `${describeTree(node.base)} degrees`;
      return `${describeTree(node.base)}${powerSuffix(expText)}`;
    }
    case 'subscript':
      return `${describeTree(node.base)} sub ${describeTree(node.sub)}`;
    case 'subsup':
      return `${describeTree(node.base)} sub ${describeTree(node.sub)} and superscript ${describeTree(node.sup)}`;
    case 'prescript': {
      const parts = [];
      if (node.preSup) parts.push(`superscript ${describeTree(node.preSup)}`);
      if (node.preSub) parts.push(`subscript ${describeTree(node.preSub)}`);
      return `${parts.join(' and ') || 'prescript'} before ${describeTree(node.base)}`;
    }
    case 'prime': {
      const marks = Math.max(1, Number(node.marks) || 1);
      return `${describeTree(node.base)} prime${' prime'.repeat(marks - 1)}`;
    }
    case 'factorial':
      return `${describeTree(node.base)} factorial`;
    case 'postfix':
      return `${describeTree(node.base)} ${node.word}`;
    case 'delim':
      return describeDelimiter(node);
    case 'matrix':
      return describeMatrix(node);
    case 'cases': {
      const rows = (node.rows || []).map(row => describeTree(row)).filter(Boolean);
      return rows.length ? `a piecewise expression with rows ${rows.join('; ')}` : 'an empty piecewise expression';
    }
    case 'pile': {
      const rows = (node.rows || []).map(row => describeTree(row)).filter(Boolean);
      return rows.length ? `a stacked expression with rows ${rows.join('; ')}` : 'an empty stack';
    }
    case 'bigop':
      return describeBigOp(node);
    case 'accent':
      return `${describeTree(node.base)} with a ${SPOKEN_ACCENTS[node.name] || node.name}`;
    case 'over':
      return describeOver(node);
    case 'arrow':
      return describeArrow(node);
    case 'style': {
      if (node.style === 'boxed') return `${describeTree(node.body)} inside a box`;
      if (node.style === 'strike') return `${describeTree(node.body)} struck through`;
      return describeTree(node.body);
    }
    case 'binop':
      return `${describeTree(node.left)} ${SPOKEN_BINARIES[node.op] || node.op} ${describeTree(node.right)}`;
    case 'rel': {
      const parts = [];
      const args = node.args || [];
      const ops = node.ops || [];
      for (let i = 0; i < args.length; i += 1) {
        parts.push(describeTree(args[i]));
        if (i < ops.length) parts.push(SPOKEN_RELATIONS[ops[i]] || ops[i]);
      }
      return parts.filter(Boolean).join(' ');
    }
    case 'list':
      return (node.args || []).map(describeTree).filter(Boolean).join(', ');
    case 'joined':
      return (node.args || []).map(describeTree).filter(Boolean).join(node.sep || ' ');
    case 'sum': {
      let out = '';
      (node.terms || []).forEach((term, index) => {
        const text = describeTree(term.node);
        if (!text) return;
        if (!out && index === 0) out = term.sign === '-' ? `negative ${text}` : text;
        else out += term.sign === '-' ? ` minus ${text}` : ` plus ${text}`;
      });
      return out;
    }
    case 'neg':
      return `negative ${describeTree(node.arg)}`;
    case 'prefix':
      return `${node.word} ${describeTree(node.arg)}`;
    case 'mul':
      return describeProduct(node);
    default:
      return '';
  }
}

function finishDescription(tree) {
  let text = collapseSpaces(describeTree(tree));
  text = text.replace(/\s+([,.;:?!])/g, '$1');
  if (!text) return '';
  if (/^[A-Za-z]\s/.test(`${text} `)) text = `The equation ${text}`;
  else text = text[0].toUpperCase() + text.slice(1);
  if (!/[.?!]$/.test(text)) text += '.';
  return text;
}

/**
 * Describe a LaTeX string or equation AST in plain English.
 *
 * Returns the same result shape as the service tool:
 * `{ ok, natural_language, description, spoken, latex }`, or
 * `{ ok: false, error, natural_language: '', description: '' }` when the input
 * cannot be parsed or is empty.
 */
export function latexToNaturalLanguage(input, options = {}) {
  let latex = typeof options.latex === 'string' ? options.latex : '';
  try {
    let doc = null;
    if (typeof input === 'string') {
      latex = input;
    } else if (input && typeof input === 'object') {
      if (Array.isArray(input)) doc = { type: 'math', children: input };
      else if (input.type === 'math') doc = input;
      else if (input.type === 'row') doc = { type: 'math', children: input.children || [] };
      else if (input.doc && input.doc.type === 'math') doc = input.doc;
      else if (input.ast && typeof input.ast === 'object') {
        const ast = input.ast;
        doc = ast.type === 'math' ? ast : { type: 'math', children: Array.isArray(ast) ? ast : [ast] };
        if (!latex && typeof input.latex === 'string') latex = input.latex;
      }
      else if (input.type) doc = { type: 'math', children: [input] };
      else if (Array.isArray(input.children)) doc = { type: 'math', children: input.children };
    }
    if (!doc) {
      const source = String(input ?? '').trim();
      if (!source) return naturalLanguageFailure('There is no equation to describe.', latex);
      doc = parseLatex(source).doc;
      if (!latex) latex = source;
    }
    if (!latex) {
      try { latex = toLatex(doc); } catch { latex = ''; }
    }
    const tree = parseSequenceNodes(doc.children || []);
    const text = finishDescription(tree);
    if (!text) return naturalLanguageFailure('There is no equation to describe.', latex);
    return { ok: true, natural_language: text, description: text, spoken: text, latex };
  } catch (err) {
    const message = err && err.message ? err.message : String(err);
    return naturalLanguageFailure(`Could not describe equation: ${message}`, latex);
  }
}

function naturalLanguageFailure(error, latex) {
  return { ok: false, error, natural_language: '', description: '', spoken: '', latex: latex || '' };
}

/* ------------------------------------------------------------------ */
/* Tool wrappers (match the service tool result shape)                 */
/* ------------------------------------------------------------------ */

const NLP_TEXT_KEYS = ['text', 'natural_language', 'phrase', 'input', 'query', 'sentence'];
const NLP_EQUATION_KEYS = ['equation', 'input', 'text', 'expression'];

function firstNonEmptyString(args, keys) {
  if (!args || typeof args !== 'object') return '';
  for (const key of keys) {
    const value = args[key];
    if (typeof value === 'string' && value.trim()) return value;
  }
  return '';
}

/** Tool `natural_language_to_equation`: English phrase -> LaTeX. */
export function naturalLanguageToEquation(args = {}) {
  const text = firstNonEmptyString(args, NLP_TEXT_KEYS);
  if (!text) throw new NaturalLanguageError("Missing 'text' (natural language description)", 'invalid_arguments');
  const res = { ...naturalLanguageToLatex(text) };
  res.tool = 'natural_language_to_equation';
  res.result_latex = res.latex || '';
  res.summary = res.ok ? `LaTeX: ${res.latex}` : (res.error || 'Could not interpret the phrase');
  return res;
}

export function naturalLanguageToEquationSafe(args = {}) {
  try {
    return naturalLanguageToEquation(args);
  } catch (err) {
    return {
      ok: false, tool: 'natural_language_to_equation', error: err && err.message ? err.message : String(err),
      code: err && err.code ? err.code : 'nlp_error', result_latex: '', summary: '',
    };
  }
}

/** Tool `equation_to_natural_language`: LaTeX or equation AST -> English. */
export function equationToNaturalLanguage(args = {}) {
  const latexArg = typeof args.latex === 'string' ? args.latex : '';
  const ast = args.ast && typeof args.ast === 'object' ? args.ast
    : (args.equation && typeof args.equation === 'object' ? args.equation : null);
  let latex = latexArg;
  if (!latex && !ast) latex = firstNonEmptyString(args, NLP_EQUATION_KEYS);
  if (!latex && !ast) throw new NaturalLanguageError("Missing 'latex' or 'ast'", 'invalid_arguments');
  const res = ast ? latexToNaturalLanguage(ast, latex ? { latex } : {}) : latexToNaturalLanguage(latex);
  res.tool = 'equation_to_natural_language';
  if (res.summary === undefined) res.summary = res.natural_language || res.error || '';
  return res;
}

export function equationToNaturalLanguageSafe(args = {}) {
  try {
    return equationToNaturalLanguage(args);
  } catch (err) {
    return {
      ok: false, tool: 'equation_to_natural_language', error: err && err.message ? err.message : String(err),
      code: err && err.code ? err.code : 'nlp_error', natural_language: '', description: '', spoken: '', summary: '',
    };
  }
}

export default {
  naturalLanguageToLatex,
  latexToNaturalLanguage,
  naturalLanguageToEquation,
  naturalLanguageToEquationSafe,
  equationToNaturalLanguage,
  equationToNaturalLanguageSafe,
};


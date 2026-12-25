/**
 * Formularly — screen-reader text for mathematics and chemistry.
 *
 * Converts the equation AST, LaTeX source and chemistry notation into short
 * spoken descriptions suitable for `aria-label`, `<desc>` and live
 * announcements. Pure functions, no DOM access, usable from Node tests.
 */

const GREEK_WORDS = {
  alpha: 'alpha', beta: 'beta', gamma: 'gamma', delta: 'delta', epsilon: 'epsilon',
  varepsilon: 'epsilon', zeta: 'zeta', eta: 'eta', theta: 'theta', vartheta: 'theta',
  iota: 'iota', kappa: 'kappa', lambda: 'lambda', mu: 'mu', nu: 'nu', xi: 'xi',
  omicron: 'omicron', pi: 'pi', varpi: 'pi', rho: 'rho', varrho: 'rho', sigma: 'sigma',
  varsigma: 'sigma', tau: 'tau', upsilon: 'upsilon', phi: 'phi', varphi: 'phi',
  chi: 'chi', psi: 'psi', omega: 'omega',
  Gamma: 'gamma', Delta: 'delta', Theta: 'theta', Lambda: 'lambda', Xi: 'xi',
  Pi: 'pi', Sigma: 'sigma', Upsilon: 'upsilon', Phi: 'phi', Psi: 'psi', Omega: 'omega',
};

const UNICODE_GREEK = {
  α: 'alpha', β: 'beta', γ: 'gamma', δ: 'delta', ε: 'epsilon', ζ: 'zeta', η: 'eta',
  θ: 'theta', ι: 'iota', κ: 'kappa', λ: 'lambda', μ: 'mu', ν: 'nu', ξ: 'xi', π: 'pi',
  ρ: 'rho', σ: 'sigma', τ: 'tau', υ: 'upsilon', φ: 'phi', χ: 'chi', ψ: 'psi', ω: 'omega',
  Γ: 'gamma', Δ: 'delta', Θ: 'theta', Λ: 'lambda', Ξ: 'xi', Π: 'pi', Σ: 'sigma',
  Υ: 'upsilon', Φ: 'phi', Ψ: 'psi', Ω: 'omega',
};

const FUNCTION_WORDS = {
  sin: 'sine', cos: 'cosine', tan: 'tangent', cot: 'cotangent', sec: 'secant', csc: 'cosecant',
  arcsin: 'arcsine', arccos: 'arccosine', arctan: 'arctangent', arccot: 'arccotangent',
  arcsec: 'arcsecant', arccsc: 'arccosecant', asin: 'arcsine', acos: 'arccosine', atan: 'arctangent',
  sinh: 'hyperbolic sine', cosh: 'hyperbolic cosine', tanh: 'hyperbolic tangent',
  coth: 'hyperbolic cotangent', sech: 'hyperbolic secant', csch: 'hyperbolic cosecant',
  ln: 'natural log', log: 'log', lg: 'log', exp: 'exponential', sqrt: 'square root',
  abs: 'absolute value', mod: 'modulo', gcd: 'greatest common divisor', lcm: 'least common multiple',
  lim: 'limit', max: 'maximum', min: 'minimum', det: 'determinant', sgn: 'sign', sign: 'sign',
  ncr: 'n choose r', npr: 'n permute r', arg: 'argument', deg: 'degrees', rank: 'rank', tr: 'trace',
};

const LATEX_SYMBOLS = {
  times: 'times', cdot: 'times', cdotp: 'times', ast: 'times', div: 'divided by',
  pm: 'plus or minus', mp: 'minus or plus', le: 'less than or equal to', leq: 'less than or equal to',
  ge: 'greater than or equal to', geq: 'greater than or equal to', ne: 'not equal to', neq: 'not equal to',
  approx: 'approximately equal to', equiv: 'equivalent to', sim: 'similar to', simeq: 'approximately equal to',
  propto: 'proportional to', ll: 'much less than', gg: 'much greater than',
  infty: 'infinity', partial: 'partial', nabla: 'nabla', forall: 'for all', exists: 'there exists',
  in: 'is an element of', notin: 'is not an element of', ni: 'contains', subset: 'is a subset of',
  subseteq: 'is a subset of or equal to', supset: 'is a superset of', supseteq: 'is a superset of or equal to',
  cup: 'union', cap: 'intersection', setminus: 'minus', emptyset: 'empty set', varnothing: 'empty set',
  land: 'and', wedge: 'and', lor: 'or', vee: 'or', neg: 'not', lnot: 'not', oplus: 'exclusive or',
  perp: 'perpendicular', parallel: 'parallel', angle: 'angle', triangle: 'triangle', square: 'square',
  circ: 'degrees', degree: 'degrees', prime: 'prime', ell: 'ell', hbar: 'h bar', planck: 'h bar',
  to: 'right arrow', rightarrow: 'right arrow', longrightarrow: 'right arrow', gets: 'right arrow',
  leftarrow: 'left arrow', longleftarrow: 'left arrow', leftrightarrow: 'left right arrow',
  longleftrightarrow: 'left right arrow', Rightarrow: 'implies', Longrightarrow: 'implies',
  Leftarrow: 'is implied by', Leftrightarrow: 'if and only if', leftrightarrows: 'in equilibrium with',
  rightleftharpoons: 'in equilibrium with', leftrightharpoons: 'in equilibrium with',
  mapsto: 'maps to', uparrow: 'up arrow', downarrow: 'down arrow',
  sum: 'sum', prod: 'product', coprod: 'coproduct', int: 'integral', iint: 'double integral',
  iiint: 'triple integral', oint: 'contour integral', bigcup: 'union', bigcap: 'intersection',
  ldots: 'dot dot dot', cdots: 'dot dot dot', dots: 'dot dot dot', vdots: 'vertical dots', ddots: 'diagonal dots',
  quad: '', qquad: '', enspace: '', thinspace: '', space: '', hspace: '', vspace: '',
  left: '', right: '', big: '', Big: '', bigg: '', Bigg: '', bigl: '', bigr: '', Bigl: '', Bigr: '',
  displaystyle: '', textstyle: '', scriptstyle: '', limits: '', nolimits: '',
  sin: 'sine', cos: 'cosine', tan: 'tangent', cot: 'cotangent', sec: 'secant', csc: 'cosecant',
  arcsin: 'arcsine', arccos: 'arccosine', arctan: 'arctangent', sinh: 'hyperbolic sine',
  cosh: 'hyperbolic cosine', tanh: 'hyperbolic tangent', ln: 'natural log', log: 'log',
  exp: 'exponential', lim: 'limit', max: 'maximum', min: 'minimum', det: 'determinant',
  gcd: 'greatest common divisor', lcm: 'least common multiple',
  alpha: 'alpha', beta: 'beta', gamma: 'gamma', delta: 'delta', epsilon: 'epsilon',
  varepsilon: 'epsilon', zeta: 'zeta', eta: 'eta', theta: 'theta', vartheta: 'theta',
  iota: 'iota', kappa: 'kappa', lambda: 'lambda', mu: 'mu', nu: 'nu', xi: 'xi',
  pi: 'pi', varpi: 'pi', rho: 'rho', varrho: 'rho', sigma: 'sigma', varsigma: 'sigma',
  tau: 'tau', upsilon: 'upsilon', phi: 'phi', varphi: 'phi', chi: 'chi', psi: 'psi', omega: 'omega',
  Gamma: 'gamma', Delta: 'delta', Theta: 'theta', Lambda: 'lambda', Xi: 'xi',
  Pi: 'pi', Sigma: 'sigma', Upsilon: 'upsilon', Phi: 'phi', Psi: 'psi', Omega: 'omega',
};

const NARY_WORDS = {
  '∫': 'integral', '∬': 'double integral', '∭': 'triple integral', '∮': 'contour integral',
  '∯': 'surface integral', '∰': 'volume integral', '∑': 'sum', '∏': 'product', '∐': 'coproduct',
  '⋃': 'union', '⋂': 'intersection', '⋁': 'disjunction', '⋀': 'conjunction',
  'lim': 'limit', 'max': 'maximum', 'min': 'minimum',
};

const NARY_COMMANDS = new Set(['int', 'iint', 'iiint', 'oint', 'sum', 'prod', 'coprod', 'bigcup', 'bigcap', 'lim', 'limsup', 'liminf']);

const ARROW_WORDS = {
  rightarrow: 'right arrow', longrightarrow: 'right arrow', to: 'right arrow', gets: 'right arrow',
  leftarrow: 'left arrow', longleftarrow: 'left arrow', leftrightarrow: 'left right arrow',
  longleftrightarrow: 'left right arrow', Leftrightarrow: 'double left right arrow',
  Rightarrow: 'double right arrow', Leftarrow: 'double left arrow',
  equilibrium: 'is in equilibrium with', equilibriumRight: 'is in equilibrium with',
  equilibriumLeft: 'is in equilibrium with', leftrightharpoons: 'is in equilibrium with',
  rightleftarrows: 'in equilibrium with', leftrightarrows: 'in equilibrium with',
  rightleftharpoons: 'is in equilibrium with', mapsto: 'maps to', longequal: 'equals',
  rightharpoonup: 'right arrow', leftharpoonup: 'left arrow',
  rightharpoondown: 'right arrow', leftharpoondown: 'left arrow',
  Longrightarrow: 'implies', Longleftarrow: 'is implied by', Longleftrightarrow: 'if and only if',
};

const DELIM_WORDS = {
  '(': 'open parenthesis', ')': 'close parenthesis',
  '[': 'open bracket', ']': 'close bracket',
  '{': 'open brace', '}': 'close brace',
  '|': 'vertical bar', '‖': 'double vertical bar',
  '⟨': 'open angle bracket', '⟩': 'close angle bracket',
  '⌊': 'floor', '⌋': 'floor', '⌈': 'ceiling', '⌉': 'ceiling',
  '<': 'less than', '>': 'greater than',
};

const SUPERSCRIPT_DIGITS = { '⁰': '0', '¹': '1', '²': '2', '³': '3', '⁴': '4', '⁵': '5', '⁶': '6', '⁷': '7', '⁸': '8', '⁹': '9', '⁺': '+', '⁻': '-', '⁼': '=', '⁽': '(', '⁾': ')', 'ⁿ': 'n' };
const SUBSCRIPT_DIGITS = { '₀': '0', '₁': '1', '₂': '2', '₃': '3', '₄': '4', '₅': '5', '₆': '6', '₇': '7', '₈': '8', '₉': '9', '₊': '+', '₋': '-', '₌': '=', '₍': '(', '₎': ')', 'ₐ': 'a', 'ₑ': 'e', 'ₒ': 'o', 'ₓ': 'x', 'ₙ': 'n' };

const CHAR_WORDS = new Map(Object.entries({
  '+': 'plus', '-': 'minus', '−': 'minus', '–': 'minus', '—': 'minus',
  '*': 'times', '×': 'times', '·': 'times', '⋅': 'times', '∙': 'times', '÷': 'divided by', '∕': 'divided by',
  '=': 'equals', '<': 'less than', '>': 'greater than', '≤': 'less than or equal to',
  '≥': 'greater than or equal to', '≠': 'not equal to', '≈': 'approximately equal to',
  '≡': 'equivalent to', '∼': 'similar to', '≃': 'approximately equal to', '≅': 'congruent to',
  '∝': 'proportional to', '±': 'plus or minus', '∓': 'minus or plus', '∞': 'infinity',
  '!': 'factorial', '%': 'percent', ',': 'comma', ';': 'semicolon', ':': 'colon', '.': 'point',
  "'": 'prime', '°': 'degrees', '′': 'prime', '″': 'double prime', '~': '',
  '(': 'open parenthesis', ')': 'close parenthesis', '[': 'open bracket', ']': 'close bracket',
  '{': 'open brace', '}': 'close brace', '|': 'vertical bar', '‖': 'double vertical bar',
  '⟨': 'open angle bracket', '⟩': 'close angle bracket', '⌊': 'floor', '⌋': 'floor',
  '⌈': 'ceiling', '⌉': 'ceiling', '√': 'square root', '∑': 'sum', '∏': 'product',
  '∫': 'integral', '∂': 'partial', '∇': 'nabla', '∈': 'is an element of', '∉': 'is not an element of',
  '⊂': 'is a subset of', '⊆': 'is a subset of or equal to', '∪': 'union', '∩': 'intersection',
  '→': 'right arrow', '←': 'left arrow', '↔': 'left right arrow', '⇒': 'implies',
  '⇔': 'if and only if', '↦': 'maps to', '∧': 'and', '∨': 'or', '¬': 'not',
  '⊕': 'exclusive or', '⊥': 'perpendicular', '∥': 'parallel', '∅': 'empty set',
  '²': 'squared', '³': 'cubed', '¹': 'to the power of 1', '⁰': 'to the power of 0',
  '⁴': 'to the power of 4', '⁵': 'to the power of 5', '⁶': 'to the power of 6',
  '⁷': 'to the power of 7', '⁸': 'to the power of 8', '⁹': 'to the power of 9',
  '⁺': 'plus', '⁻': 'minus', '⁼': 'equals', '⁽': 'open parenthesis', '⁾': 'close parenthesis',
  '₀': 'subscript 0', '₁': 'subscript 1', '₂': 'subscript 2', '₃': 'subscript 3',
  '₄': 'subscript 4', '₅': 'subscript 5', '₆': 'subscript 6', '₇': 'subscript 7',
  '₈': 'subscript 8', '₉': 'subscript 9', '₊': 'plus', '₋': 'minus', '₌': 'equals',
  '₍': 'open parenthesis', '₎': 'close parenthesis', 'ₐ': 'subscript a', 'ₑ': 'subscript e',
  'ₒ': 'subscript o', 'ₓ': 'subscript x', 'ₙ': 'subscript n', '·': 'times',
  ...UNICODE_GREEK,
}));

const CHEM_CHAR_MAP = {
  '→': ' yields ', '⟶': ' yields ', '⇒': ' yields ', '⇌': ' in equilibrium with ',
  '⇋': ' in equilibrium with ', '⇄': ' in equilibrium with ', '⇆': ' in equilibrium with ',
  '↔': ' resonates with ', '←': ' is produced from ', '⟵': ' is produced from ',
  '↑': ' gas evolved ', '↓': ' precipitate ', '·': ' dot ', '⋅': ' dot ', '∙': ' dot ',
  '+': ' plus ', '−': ' minus ', '-': ' minus ', '=': ' equals ',
};

function collapse(text) {
  return String(text ?? '').replace(/\s+/g, ' ').trim();
}

function join(parts) {
  return collapse(parts.filter(p => p != null && String(p).trim() !== '').join(' '));
}

function charSpeech(ch) {
  if (ch == null) return '';
  const s = String(ch);
  if (!s) return '';
  if (s === ' ' || s === '\u00a0') return '';
  if (CHAR_WORDS.has(s)) return CHAR_WORDS.get(s);
  if (/[A-Za-z0-9]/.test(s)) return s;
  return s;
}

function speakFunctionName(name) {
  const raw = String(name ?? '').trim();
  if (!raw) return '';
  const key = raw.toLowerCase().replace(/\\/g, '');
  return FUNCTION_WORDS[key] || raw;
}

function powerPhrase(base, exponent) {
  const exp = collapse(exponent);
  if (!exp) return base;
  if (exp === '2') return `${base} squared`;
  if (exp === '3') return `${base} cubed`;
  if (exp === 'degrees' || exp === 'degree') return `${base} degrees`;
  return `${base} to the power of ${exp}`;
}

function applyScripts(base, scripts) {
  const sup = scripts.find(s => s.type === 'sup');
  const sub = scripts.find(s => s.type === 'sub');
  if (sup && sub) return powerPhrase(`${base} subscript ${sub.text}`, sup.text);
  if (sup) return powerPhrase(base, sup.text);
  if (sub) return `${base} subscript ${sub.text}`;
  return base;
}

// ---------------------------------------------------------------------------
// Chemistry speech
// ---------------------------------------------------------------------------

function unwrapChemWrappers(text) {
  let out = '';
  let i = 0;
  while (i < text.length) {
    const m = /^\\(?:ce|pu)\{/.exec(text.slice(i));
    if (m) {
      let depth = 1;
      let j = i + m[0].length;
      const start = j;
      while (j < text.length && depth > 0) {
        if (text[j] === '{') depth++;
        else if (text[j] === '}') depth--;
        j++;
      }
      if (depth === 0) {
        out += ` ${unwrapChemWrappers(text.slice(start, j - 1))} `;
        i = j;
        continue;
      }
    }
    out += text[i];
    i++;
  }
  return out;
}

/** Convert chemistry source (plain, Unicode or mhchem) into spoken text. */
export function chemSpeech(input) {
  let text = String(input ?? '').trim();
  if (!text) return '';
  text = unwrapChemWrappers(text);
  text = text
    .replace(/\\(?:rightarrow|longrightarrow|to)\b/g, ' → ')
    .replace(/\\(?:rightleftharpoons|leftrightharpoons|xrightleftharpoons|xleftrightharpoons)\b/g, ' ⇌ ')
    .replace(/\\(?:leftrightarrow|longleftrightarrow|xleftrightarrow)\b/g, ' ↔ ')
    .replace(/\\(?:leftarrow|longleftarrow|xleftarrow)\b/g, ' ← ')
    .replace(/\\Delta\b/g, ' delta ')
    .replace(/\\pm\b/g, ' ± ')
    .replace(/\\(?:,|;|!|quad|qquad|\s)/g, ' ');

  // Reaction arrows with optional [above][below] conditions.
  text = text.replace(/(<=>>|<<=>|<=>>|<==>|<=>|<-->|<->|<-+>|->+|<-|=>|=)(?:\s*\[([^\]]*)\])?(?:\s*\[([^\]]*)\])?/g, (m, arrow, above, below) => {
    if (arrow === '=' && (above || below)) return m;
    let word = 'yields';
    if (arrow === '<=>' || arrow === '<=>>' || arrow === '<<=>' || arrow === '<==>' || arrow === '<-->') word = 'in equilibrium with';
    else if (arrow === '<->') word = 'resonates with';
    else if (arrow === '<-' || arrow === '<--') word = 'is produced from';
    else if (arrow === '=') word = 'equals';
    const conditions = [above, below].map(s => String(s || '').trim()).filter(Boolean);
    return conditions.length ? ` ${word} with ${conditions.join(' and ')} ` : ` ${word} `;
  });

  text = text.replace(/->/g, ' → ');
  const chargeSpeech = body => {
    const raw = String(body ?? '').trim();
    const m = /^([0-9]*)([+-])$/.exec(raw);
    if (m) {
      const sign = m[2] === '+' ? 'positive' : 'negative';
      return m[1] ? ` ${m[1]} ${sign} ` : ` ${sign} `;
    }
    const cleaned = raw.replace(/\+/g, ' positive ').replace(/-/g, ' negative ').replace(/−/g, ' negative ');
    return ` ${cleaned} `;
  };
  text = text.replace(/\^\{([^}]*)\}/g, (m, body) => chargeSpeech(body));
  text = text.replace(/\^([0-9]*[+-]|[0-9]+|[A-Za-z])/g, (m, body) => chargeSpeech(body));
  text = text.replace(/_\{([^}]*)\}/g, (m, body) => ` ${body} `);
  text = text.replace(/_([0-9]+|[A-Za-z])/g, (m, body) => ` ${body} `);
  text = text.replace(/\{([^{}]*)\}/g, ' $1 ');
  for (const [ch, value] of Object.entries(SUPERSCRIPT_DIGITS)) {
    text = text.split(ch).join(ch === '⁺' ? ' positive ' : ch === '⁻' ? ' negative ' : ` ${value} `);
  }
  for (const [ch, value] of Object.entries(SUBSCRIPT_DIGITS)) text = text.split(ch).join(` ${value} `);
  for (const [ch, value] of Object.entries(CHEM_CHAR_MAP)) text = text.split(ch).join(value);
  text = text
    .replace(/\((s|l|g|aq)\)/gi, (m, state) => ({ s: ' solid', l: ' liquid', g: ' gas', aq: ' aqueous' }[state.toLowerCase()] || m))
    .replace(/\[([^\]]+)\]/g, ' $1 ');
  text = collapse(text);
  // Separate element symbols, coefficients and counts: "2H2O" -> "2 H 2 O".
  text = text
    .replace(/([A-Za-z])(?=[0-9])/g, '$1 ')
    .replace(/([0-9])(?=[A-Za-z])/g, '$1 ')
    .replace(/([A-Z][a-z]?)(?=[A-Z])/g, '$1 ');
  return collapse(text);
}

// ---------------------------------------------------------------------------
// AST speech
// ---------------------------------------------------------------------------

function chemString(node) {
  if (node == null) return '';
  if (Array.isArray(node)) return node.map(chemString).join('');
  if (typeof node === 'string') return node;
  if (typeof node === 'number') return String(node);
  switch (node.type) {
    case 'char': return String(node.value ?? '');
    case 'text': return String(node.text ?? '');
    case 'space': return ' ';
    case 'math':
    case 'row': return chemString(node.children || []);
    case 'template': {
      const s = node.slots || [];
      if (node.template === 'scripts') {
        const tensor = node.props?.tensor || (node.props?.pre && s.length >= 5);
        if (tensor) return chemString(s[0]) + chemString(s[1]) + chemString(s[2]) + chemString(s[3]) + chemString(s[4]);
        return chemString(s[0]) + chemString(s[1]) + chemString(s[2]);
      }
      if (node.template === 'frac') return `${chemString(s[0])}/${chemString(s[1])}`;
      if (node.template === 'arrow') {
        const glyph = {
          rightarrow: '→', leftarrow: '←', leftrightarrow: '↔',
          longrightarrow: '⟶', longleftarrow: '⟵', longleftrightarrow: '⟷',
          Rightarrow: '⇒', Leftarrow: '⇐', Leftrightarrow: '⇔',
          Longrightarrow: '⟹', Longleftarrow: '⟸', Longleftrightarrow: '⟺',
          equilibrium: '⇌', leftrightharpoons: '⇋', equilibriumRight: '⇌', equilibriumLeft: '⇌',
          rightleftarrows: '⇄', leftrightarrows: '⇆', mapsto: '↦',
          rightharpoonup: '⇀', leftharpoonup: '↼', rightharpoondown: '⇁', leftharpoondown: '↽',
        }[node.props?.kind] || '→';
        return glyph;
      }
      return s.map(chemString).join(' ');
    }
    default: return nodeSpeech(node);
  }
}

function sequenceSpeech(nodes) {
  if (!nodes) return '';
  const parts = [];
  let i = 0;
  const list = Array.isArray(nodes) ? nodes : [nodes];

  const isLetterChar = n => n && n.type === 'char' && /^[A-Za-z]$/.test(String(n.value ?? ''));
  const isDigitChar = n => n && n.type === 'char' && /^[0-9.]$/.test(String(n.value ?? ''));

  while (i < list.length) {
    const node = list[i];
    if (!node) { i++; continue; }

    // Function nodes followed by a parenthesised argument read as "sine of x".
    if (node.type === 'text' && node.role === 'function') {
      const fnName = speakFunctionName(node.text);
      let k = i + 1;
      while (k < list.length && list[k]?.type === 'space') k++;
      let consumed = false;
      if (list[k]?.type === 'char' && list[k].value === '(') {
        let depth = 0;
        let m = k;
        for (; m < list.length; m++) {
          if (list[m]?.type === 'char' && list[m].value === '(') depth++;
          else if (list[m]?.type === 'char' && list[m].value === ')') { depth--; if (depth === 0) break; }
        }
        if (m < list.length) {
          const inner = sequenceSpeech(list.slice(k + 1, m));
          parts.push(inner ? `${fnName} of ${inner}` : fnName);
          i = m + 1;
          consumed = true;
        }
      }
      if (!consumed) { parts.push(fnName); i++; }
      continue;
    }

    // Runs of letters are pronounced as function names or spelled out.
    if (isLetterChar(node)) {
      let word = '';
      let j = i;
      while (j < list.length && isLetterChar(list[j])) { word += String(list[j].value); j++; }
      if (word.length > 1) {
        const lower = word.toLowerCase();
        let spoken;
        if (FUNCTION_WORDS[lower]) {
          spoken = FUNCTION_WORDS[lower];
          // Read a parenthesised argument as "sine of 30".
          let k = j;
          while (k < list.length && list[k].type === 'space') k++;
          if (list[k]?.type === 'char' && list[k].value === '(') {
            let depth = 0; let m = k;
            for (; m < list.length; m++) {
              if (list[m]?.type === 'char' && list[m].value === '(') depth++;
              else if (list[m]?.type === 'char' && list[m].value === ')') { depth--; if (depth === 0) break; }
            }
            if (m < list.length) {
              const inner = sequenceSpeech(list.slice(k + 1, m));
              spoken = inner ? `${spoken} of ${inner}` : spoken;
              j = m + 1;
            }
          }
        } else if (lower === 'pi') {
          spoken = 'pi';
        } else {
          spoken = word.split('').join(' ');
        }
        parts.push(spoken);
        i = j;
        continue;
      }
    }

    // Digits and decimal points stay together: 12.5 is read as one number.
    if (isDigitChar(node)) {
      let num = String(node.value);
      let j = i + 1;
      while (j < list.length) {
        const next = list[j];
        if (next?.type === 'char' && /^[0-9]$/.test(String(next.value))) {
          num += String(next.value);
          j++;
          continue;
        }
        if (next?.type === 'char' && next.value === '.' && j + 1 < list.length && isDigitChar(list[j + 1])) {
          num += '.' + String(list[j + 1].value);
          j += 2;
          continue;
        }
        break;
      }
      parts.push(num);
      i = j;
      continue;
    }

    parts.push(nodeSpeech(node));
    i++;
  }
  return join(parts);
}

function templateSpeech(node) {
  const name = node.template || 'frac';
  const slots = node.slots || [];
  const props = node.props || {};
  const slot = (i) => sequenceSpeech(slots[i] || []);

  switch (name) {
    case 'frac': {
      const num = slot(0);
      const den = slot(1);
      if (props.variant === 'slash' || props.variant === 'beveled') return join([num, 'divided by', den]);
      return join([num, 'over', den]);
    }
    case 'mixed': {
      const whole = slot(0);
      const num = slot(1);
      const den = slot(2);
      return join([whole, 'and', num, 'over', den]);
    }
    case 'binom':
      return join([slot(0), 'choose', slot(1)]);
    case 'root': {
      const radicand = slot(0);
      const index = slots.length > 1 ? slot(1) : '';
      if (!index) return join(['square root of', radicand]);
      if (index === '3') return join(['cube root of', radicand]);
      if (index === '2') return join(['square root of', radicand]);
      return join([index, 'root of', radicand]);
    }
    case 'longdiv':
      return join([slot(0), 'divided by', slot(1)]);
    case 'scripts': {
      const base = slot(0);
      const tensor = props.tensor || (props.pre && slots.length >= 5);
      if (tensor) {
        const preSub = slot(1), preSup = slot(2), postSub = slot(3), postSup = slot(4);
        const pre = join([preSub ? `subscript ${preSub}` : '', preSup ? `superscript ${preSup}` : '']);
        const post = join([postSup ? `superscript ${postSup}` : '', postSub ? `subscript ${postSub}` : '']);
        return join([pre, base, post]);
      }
      if (props.pre) {
        const sub = slot(1), sup = slot(2);
        const pre = join([sub ? `subscript ${sub}` : '', sup ? `superscript ${sup}` : '']);
        return join([pre, base]);
      }
      const scripts = [];
      const sub = slot(1), sup = slot(2);
      if (sub) scripts.push({ type: 'sub', text: sub });
      if (sup) scripts.push({ type: 'sup', text: sup });
      return scripts.length ? applyScripts(base, scripts) : base;
    }
    case 'nary': {
      const body = slot(0);
      const sub = slot(1);
      const sup = slot(2);
      const op = props.op || '∑';
      const word = NARY_WORDS[op] || props.operatorText || op;
      const parts = [word];
      if (sub) parts.push('from', sub);
      if (sup) parts.push('to', sup);
      if (body) parts.push('of', body);
      return join(parts);
    }
    case 'fence': {
      const left = DELIM_WORDS[props.left ?? '('] ?? props.left ?? '';
      const right = DELIM_WORDS[props.right ?? ')'] ?? props.right ?? '';
      const middle = DELIM_WORDS[props.middle ?? '|'] ?? props.middle ?? '';
      const segments = slots.map((_, i) => slot(i)).filter(Boolean);
      const inner = segments.join(` ${middle || 'comma'} `);
      return join([left, inner, right]);
    }
    case 'cases': {
      const rows = slots.map((_, i) => slot(i)).filter(Boolean);
      return join(['cases:', rows.join('; ')]);
    }
    case 'accent': {
      const base = slot(0);
      const kind = props.kind || node.kind || 'hat';
      if (kind === 'vec' || kind === 'overrightarrow') return join(['vector', base]);
      if (kind === 'hat' || kind === 'widehat') return join([base, 'hat']);
      if (kind === 'bar' || kind === 'overline') return join([base, 'bar']);
      if (kind === 'tilde' || kind === 'widetilde') return join([base, 'tilde']);
      if (kind === 'dot') return join([base, 'dot']);
      if (kind === 'ddot') return join([base, 'double dot']);
      if (kind === 'underline') return join(['underlined', base]);
      return join([base, kind]);
    }
    case 'overunder': {
      const base = slot(0);
      const label = slot(1);
      const kind = props.kind || node.kind || 'overline';
      if (kind === 'overline') return join([base, 'bar']);
      if (kind === 'underline') return join(['underlined', base]);
      if (kind === 'overbrace' || kind === 'overarrow' || kind === 'overleftarrow') return join([base, label ? `with ${label} above` : 'with a brace above']);
      if (kind === 'underbrace' || kind === 'underarrow' || kind === 'underleftarrow') return join([base, label ? `with ${label} below` : 'with a brace below']);
      if (kind === 'overset' || kind === 'stackrel') return join([base, label ? `with ${label} above` : '']);
      if (kind === 'underset') return join([base, label ? `with ${label} below` : '']);
      return join([base, label]);
    }
    case 'arrow': {
      const above = slot(0);
      const below = slot(1);
      const kind = props.kind || node.kind || 'rightarrow';
      const word = ARROW_WORDS[kind] || 'arrow';
      const conditions = [];
      if (above) conditions.push(`${above} above`);
      if (below) conditions.push(`${below} below`);
      return conditions.length ? join([word, 'with', conditions.join(' and ')]) : word;
    }
    case 'box':
      return join(['boxed', slot(0)]);
    case 'strike':
      return join(['struck through', slot(0)]);
    case 'space':
      return '';
    case 'phantom':
      return '';
    case 'chem-formula':
    case 'chem-equation':
      return chemSpeech(chemString(slots[0] || []));
    default:
      return join(slots.map((_, i) => slot(i)));
  }
}

function nodeSpeech(node) {
  if (node == null) return '';
  if (Array.isArray(node)) return sequenceSpeech(node);
  if (typeof node === 'string') return latexToSpeech(node);
  if (typeof node === 'number') return String(node);
  switch (node.type) {
    case 'math':
    case 'row':
      return sequenceSpeech(node.children || []);
    case 'char': {
      const value = String(node.value ?? '');
      if (node.role === 'chem') return chemSpeech(value);
      if (value.length > 1) return latexToSpeech(value);
      return charSpeech(value);
    }
    case 'text': {
      const text = String(node.text ?? '');
      if (node.role === 'chem') return chemSpeech(text);
      if (node.role === 'function') return speakFunctionName(text);
      return collapse(text);
    }
    case 'space':
      return '';
    case 'template':
      return templateSpeech(node);
    case 'matrix': {
      const rows = (node.rows || []).map(row => {
        const cells = Array.isArray(row) ? row : (row.cells || []);
        return cells.map(cell => sequenceSpeech(cell)).filter(Boolean).join(', ');
      }).filter(Boolean);
      const cols = Math.max(0, ...(node.rows || []).map(row => (Array.isArray(row) ? row : (row.cells || [])).length));
      if (!rows.length) return 'empty matrix';
      const size = cols ? `${rows.length} by ${cols} matrix` : 'matrix';
      return collapse(`${size}: ${rows.join('; ')}`);
    }
    case 'pile': {
      const rows = (node.rows || []).map(row => sequenceSpeech(row)).filter(Boolean);
      return rows.length ? join(['stacked:', rows.join('; ')]) : '';
    }
    case 'lines': {
      const rows = (node.lines || []).map(row => sequenceSpeech(row)).filter(Boolean);
      return rows.length ? join(['stacked lines:', rows.join('; ')]) : '';
    }
    case 'accent':
    case 'overunder':
    case 'arrow':
    case 'fence':
    case 'box':
    case 'strike':
      return templateSpeech({ ...node, template: node.type, props: node.props || {}, slots: node.slots || [] });
    case 'chem-structure':
      return node.props?.smiles ? `chemical structure ${node.props.smiles}` : 'chemical structure';
    case 'orbital':
      return node.props?.config ? `orbital diagram ${node.props.config}` : 'orbital diagram';
    case 'lewis':
      return node.props?.element ? `Lewis structure of ${node.props.element}` : 'Lewis structure';
    default: {
      if (Array.isArray(node.children)) return sequenceSpeech(node.children);
      if (Array.isArray(node.slots)) return join(node.slots.map(s => sequenceSpeech(s)));
      if (typeof node.value === 'string') return latexToSpeech(node.value);
      return '';
    }
  }
}

/** Spoken description of a Formularly AST node, array of nodes or `{ doc }` wrapper. */
export function astToSpeech(input) {
  if (input == null) return '';
  if (Array.isArray(input)) return sequenceSpeech(input);
  if (typeof input === 'object' && input.doc) return nodeSpeech(input.doc);
  if (typeof input === 'object' && input.type === 'math') return nodeSpeech(input);
  return nodeSpeech(input);
}

// ---------------------------------------------------------------------------
// LaTeX speech
// ---------------------------------------------------------------------------

function tokenizeLatex(src) {
  const root = [];
  const stack = [root];
  const push = token => { stack[stack.length - 1].push(token); };
  let i = 0;
  while (i < src.length) {
    const ch = src[i];
    if (ch === '\\') {
      const env = /^\\(begin|end)\{([^}]*)\}/.exec(src.slice(i));
      if (env) {
        push({ type: env[1], value: env[2] });
        i += env[0].length;
        continue;
      }
      const m = /^\\([A-Za-z]+\*?|.)/.exec(src.slice(i));
      if (m) {
        push({ type: 'command', value: m[1] });
        i += m[0].length;
        continue;
      }
      i++;
      continue;
    }
    if (ch === '{') {
      const group = { type: 'group', tokens: [] };
      push(group);
      stack.push(group.tokens);
      i++;
      continue;
    }
    if (ch === '}') {
      if (stack.length > 1) stack.pop();
      i++;
      continue;
    }
    if (ch === '^') { push({ type: 'sup' }); i++; continue; }
    if (ch === '_') { push({ type: 'sub' }); i++; continue; }
    if (ch === '&') { push({ type: 'align' }); i++; continue; }
    if (/\s/.test(ch)) { push({ type: 'space' }); i++; continue; }
    if (ch === '$') { i++; continue; }
    push({ type: 'char', value: ch });
    i++;
  }
  return root;
}

function tokensToRaw(tokens) {
  let out = '';
  for (const tok of tokens) {
    if (!tok) continue;
    switch (tok.type) {
      case 'char': out += tok.value; break;
      case 'space': out += ' '; break;
      case 'group': out += tokensToRaw(tok.tokens); break;
      case 'command': out += tok.value.length === 1 ? tok.value : `\\${tok.value}`; break;
      case 'sup': out += '^'; break;
      case 'sub': out += '_'; break;
      case 'align': out += ' '; break;
      default: break;
    }
  }
  return out;
}

function skipSpaces(tokens, i) {
  while (i < tokens.length && tokens[i]?.type === 'space') i++;
  return i;
}

function readArgument(tokens, i) {
  let j = skipSpaces(tokens, i);
  const tok = tokens[j];
  if (!tok) return { tokens: [], next: j };
  if (tok.type === 'group') return { tokens: tok.tokens, next: j + 1 };
  if (tok.type === 'space') return { tokens: [], next: j };
  return { tokens: [tok], next: j + 1 };
}

function readRawArgument(tokens, i) {
  const arg = readArgument(tokens, i);
  return { raw: tokensToRaw(arg.tokens), next: arg.next };
}

function readOptionalBracket(tokens, i) {
  const j = skipSpaces(tokens, i);
  if (!(tokens[j]?.type === 'char' && tokens[j].value === '[')) return { tokens: null, next: i };
  let depth = 0;
  let k = j;
  for (; k < tokens.length; k++) {
    const tok = tokens[k];
    if (tok.type === 'char' && tok.value === '[') depth++;
    else if (tok.type === 'char' && tok.value === ']') { depth--; if (depth === 0) break; }
  }
  if (k >= tokens.length) return { tokens: null, next: i };
  return { tokens: tokens.slice(j + 1, k), next: k + 1 };
}

function readScripts(tokens, i) {
  const scripts = [];
  let j = i;
  while (true) {
    const k = skipSpaces(tokens, j);
    const tok = tokens[k];
    if (!tok || (tok.type !== 'sup' && tok.type !== 'sub')) break;
    const arg = readArgument(tokens, k + 1);
    scripts.push({ type: tok.type, text: speakTokens(arg.tokens) });
    j = arg.next;
  }
  return scripts.length ? { scripts, next: j } : null;
}

function splitTopLevel(tokens, predicate) {
  const parts = [[]];
  for (const tok of tokens) {
    if (predicate(tok)) parts.push([]);
    else parts[parts.length - 1].push(tok);
  }
  return parts;
}

function environmentSpeech(tokens, startIndex) {
  const begin = tokens[startIndex];
  const name = begin.value || '';
  let depth = 0;
  let endIndex = -1;
  for (let i = startIndex; i < tokens.length; i++) {
    const tok = tokens[i];
    if (tok.type === 'begin') depth++;
    else if (tok.type === 'end') { depth--; if (depth === 0) { endIndex = i; break; } }
  }
  if (endIndex === -1) return { text: '', next: tokens.length };
  let inner = tokens.slice(startIndex + 1, endIndex);
  let next = endIndex + 1;
  if (name === 'array' && inner[0]?.type === 'group') inner = inner.slice(1);
  const rows = splitTopLevel(inner, tok => tok.type === 'command' && tok.value === '\\');
  const cleanRows = rows.map(row => row.filter(tok => tok.type !== 'space')).filter(row => row.length);
  const cells = cleanRows.map(row => splitTopLevel(row, tok => tok.type === 'align').map(cell => speakTokens(cell)));
  const hasAlign = inner.some(tok => tok.type === 'align') || cleanRows.length > 1;
  if (/matrix|array|pmatrix|bmatrix|Bmatrix|vmatrix|Vmatrix/i.test(name) && hasAlign) {
    const cols = Math.max(0, ...cells.map(row => row.length));
    const spokenRows = cells.map(row => row.filter(Boolean).join(', ')).filter(Boolean);
    if (!spokenRows.length) return { text: '', next };
    return { text: collapse(`${spokenRows.length} by ${cols} matrix: ${spokenRows.join('; ')}`), next };
  }
  if (name === 'cases') {
    const rowsText = cells.map(row => row.filter(Boolean).join(' comma ')).filter(Boolean);
    return { text: rowsText.length ? collapse(`cases: ${rowsText.join('; ')}`) : '', next };
  }
  if (/align|split|gather|eqnarray/i.test(name)) {
    const rowsText = cells.map(row => row.filter(Boolean).join(' ')).filter(Boolean);
    return { text: collapse(rowsText.join('; ')), next };
  }
  return { text: speakTokens(inner), next };
}

function commandSpeech(tokens, i) {
  const tok = tokens[i];
  const name = tok.value;
  if (!name) return { text: '', next: i + 1 };

  if (name === 'frac' || name === 'dfrac' || name === 'tfrac' || name === 'cfrac') {
    const a = readArgument(tokens, i + 1);
    const b = readArgument(tokens, a.next);
    return { text: join([speakTokens(a.tokens), 'over', speakTokens(b.tokens)]), next: b.next };
  }
  if (name === 'sqrt') {
    const opt = readOptionalBracket(tokens, i + 1);
    const arg = readArgument(tokens, opt.next);
    const radicand = speakTokens(arg.tokens);
    if (!opt.tokens) return { text: join(['square root of', radicand]), next: arg.next };
    const index = speakTokens(opt.tokens);
    if (index === '3') return { text: join(['cube root of', radicand]), next: arg.next };
    if (index === '2') return { text: join(['square root of', radicand]), next: arg.next };
    return { text: join([index, 'root of', radicand]), next: arg.next };
  }
  if (name === 'binom' || name === 'dbinom' || name === 'tbinom') {
    const a = readArgument(tokens, i + 1);
    const b = readArgument(tokens, a.next);
    return { text: join([speakTokens(a.tokens), 'choose', speakTokens(b.tokens)]), next: b.next };
  }
  if (name === 'ce' || name === 'pu') {
    const arg = readRawArgument(tokens, i + 1);
    return { text: chemSpeech(arg.raw), next: arg.next };
  }
  if (['text', 'textrm', 'textit', 'textbf', 'textsf', 'texttt', 'mbox', 'mathrm', 'mathbf', 'mathit', 'mathsf', 'mathtt', 'mathcal', 'mathbb', 'mathfrak', 'boldsymbol', 'bm'].includes(name)) {
    const arg = readRawArgument(tokens, i + 1);
    const raw = collapse(arg.raw);
    if (name === 'mathrm' || name === 'mathbf' || name === 'mathit' || name === 'boldsymbol' || name === 'bm') {
      const lower = raw.toLowerCase();
      if (FUNCTION_WORDS[lower]) return { text: FUNCTION_WORDS[lower], next: arg.next };
    }
    return { text: raw, next: arg.next };
  }
  if (name === 'operatorname' || name === 'operatorname*') {
    const arg = readRawArgument(tokens, i + 1);
    return { text: speakFunctionName(arg.raw), next: arg.next };
  }
  if (name === 'vec' || name === 'overrightarrow') {
    const arg = readArgument(tokens, i + 1);
    return { text: join(['vector', speakTokens(arg.tokens)]), next: arg.next };
  }
  if (name === 'hat' || name === 'widehat' || name === 'bar' || name === 'overline' || name === 'tilde' || name === 'widetilde' || name === 'dot' || name === 'ddot' || name === 'underline') {
    const arg = readArgument(tokens, i + 1);
    const base = speakTokens(arg.tokens);
    if (name === 'hat' || name === 'widehat') return { text: join([base, 'hat']), next: arg.next };
    if (name === 'tilde' || name === 'widetilde') return { text: join([base, 'tilde']), next: arg.next };
    if (name === 'dot') return { text: join([base, 'dot']), next: arg.next };
    if (name === 'ddot') return { text: join([base, 'double dot']), next: arg.next };
    if (name === 'underline') return { text: join(['underlined', base]), next: arg.next };
    return { text: join([base, 'bar']), next: arg.next };
  }
  if (name === 'overbrace' || name === 'underbrace') {
    const arg = readArgument(tokens, i + 1);
    return { text: join([speakTokens(arg.tokens), name === 'overbrace' ? 'with a brace above' : 'with a brace below']), next: arg.next };
  }
  if (name === 'overset' || name === 'stackrel' || name === 'underset') {
    const above = readArgument(tokens, i + 1);
    const base = readArgument(tokens, above.next);
    const position = name === 'underset' ? 'below' : 'above';
    return { text: join([speakTokens(base.tokens), 'with', speakTokens(above.tokens), position]), next: base.next };
  }
  if (name === 'xrightarrow' || name === 'xleftarrow' || name === 'xrightleftharpoons' || name === 'xleftrightharpoons') {
    let j = i + 1;
    let below = '';
    const opt = readOptionalBracket(tokens, j);
    if (opt.tokens) { below = speakTokens(opt.tokens); j = opt.next; }
    const aboveArg = readArgument(tokens, j);
    const above = speakTokens(aboveArg.tokens);
    let belowText = below;
    if (!belowText) {
      const opt2 = readOptionalBracket(tokens, aboveArg.next);
      if (opt2.tokens) { belowText = speakTokens(opt2.tokens); j = opt2.next; }
      else j = aboveArg.next;
    } else j = aboveArg.next;
    const word = name === 'xleftarrow' ? 'left arrow' : name === 'xrightleftharpoons' || name === 'xleftrightharpoons' ? 'is in equilibrium with' : 'right arrow';
    const conditions = [];
    if (above) conditions.push(`${above} above`);
    if (belowText) conditions.push(`${belowText} below`);
    return { text: conditions.length ? join([word, 'with', conditions.join(' and ')]) : word, next: j };
  }
  if (name === 'begin') return environmentSpeech(tokens, i);
  if (name === 'end') return { text: '', next: i + 1 };
  if (name === 'left' || name === 'right' || name === 'big' || name === 'Big' || name === 'bigg' || name === 'Bigg' || name === 'bigl' || name === 'bigr' || name === 'Bigl' || name === 'Bigr') {
    let j = skipSpaces(tokens, i + 1);
    if (tokens[j]?.type === 'char' && tokens[j].value === '.') j++;
    return { text: '', next: j };
  }
  if ([',', ';', ':', '!', ' ', 'quad', 'qquad', 'enspace', 'thinspace'].includes(name)) {
    return { text: '', next: i + 1 };
  }
  if (name === '\\') return { text: ';', next: i + 1 };
  if (name === '%' || name === '$' || name === '#' || name === '&' || name === '_' || name === '{' || name === '}') {
    return { text: charSpeech(name), next: i + 1 };
  }
  if (name === 'circ' || name === 'degree') return { text: 'degrees', next: i + 1 };
  if (name === 'to' || name === 'rightarrow' || name === 'longrightarrow') return { text: 'right arrow', next: i + 1 };

  if (Object.prototype.hasOwnProperty.call(LATEX_SYMBOLS, name)) {
    let text = LATEX_SYMBOLS[name];
    // Function names take a parenthesised argument naturally: \sin(x) -> sine of x.
    if (FUNCTION_WORDS[name.toLowerCase()] && text === FUNCTION_WORDS[name.toLowerCase()]) {
      let j = skipSpaces(tokens, i + 1);
      if (tokens[j]?.type === 'char' && tokens[j].value === '(') {
        let depth = 0; let k = j;
        for (; k < tokens.length; k++) {
          if (tokens[k].type === 'char' && tokens[k].value === '(') depth++;
          else if (tokens[k].type === 'char' && tokens[k].value === ')') { depth--; if (depth === 0) break; }
        }
        if (k < tokens.length) {
          const inner = speakTokens(tokens.slice(j + 1, k));
          text = inner ? `${text} of ${inner}` : text;
          return { text, next: k + 1 };
        }
      }
    }
    return { text, next: i + 1 };
  }
  if (/^[A-Za-z]+$/.test(name)) return { text: name, next: i + 1 };
  return { text: charSpeech(name), next: i + 1 };
}

function speakTokens(tokens) {
  const parts = [];
  let i = 0;
  while (i < tokens.length) {
    const tok = tokens[i];
    if (!tok || tok.type === 'space') { i++; continue; }
    if (tok.type === 'align') { parts.push('comma'); i++; continue; }
    if (tok.type === 'sup' || tok.type === 'sub') {
      const arg = readArgument(tokens, i + 1);
      const body = speakTokens(arg.tokens);
      parts.push(tok.type === 'sup' ? powerPhrase('', body).trim() || 'to the power of' : `subscript ${body}`);
      i = arg.next;
      continue;
    }
    if (tok.type === 'char' && /[A-Za-z]/.test(tok.value)) {
      let word = '';
      let j = i;
      while (j < tokens.length && tokens[j].type === 'char' && /^[A-Za-z]$/.test(tokens[j].value)) { word += tokens[j].value; j++; }
      // Keep single variables, function names and constants readable.
      const lower = word.toLowerCase();
      let text = '';
      if (word.length === 1) text = charSpeech(word);
      else if (FUNCTION_WORDS[lower]) {
        text = FUNCTION_WORDS[lower];
        let k = skipSpaces(tokens, j);
        if (tokens[k]?.type === 'char' && tokens[k].value === '(') {
          let depth = 0; let m = k;
          for (; m < tokens.length; m++) {
            if (tokens[m].type === 'char' && tokens[m].value === '(') depth++;
            else if (tokens[m].type === 'char' && tokens[m].value === ')') { depth--; if (depth === 0) break; }
          }
          if (m < tokens.length) {
            const inner = speakTokens(tokens.slice(k + 1, m));
            if (inner) text = `${text} of ${inner}`;
            j = m + 1;
          }
        }
      } else if (lower === 'pi') text = 'pi';
      else if (lower === 'dx' || lower === 'dy' || lower === 'dt') text = word.split('').join(' ');
      else if (/^[A-Za-z]+$/.test(word)) text = word.length <= 3 ? word.split('').join(' ') : word;
      else text = word;
      let next = j;
      const scripts = readScripts(tokens, next);
      if (scripts) { text = applyScripts(text, scripts.scripts); next = scripts.next; }
      if (text) parts.push(text);
      i = next;
      continue;
    }
    if (tok.type === 'char' && /[0-9]/.test(tok.value)) {
      let num = tok.value;
      let j = i + 1;
      while (j < tokens.length) {
        const next = tokens[j];
        if (next?.type === 'char' && /^[0-9]$/.test(next.value)) {
          num += next.value;
          j++;
          continue;
        }
        if (next?.type === 'char' && next.value === '.' && tokens[j + 1]?.type === 'char' && /^[0-9]$/.test(tokens[j + 1].value)) {
          num += '.' + tokens[j + 1].value;
          j += 2;
          continue;
        }
        break;
      }
      let text = num;
      const scripts = readScripts(tokens, j);
      if (scripts) { text = applyScripts(text, scripts.scripts); j = scripts.next; }
      parts.push(text);
      i = j;
      continue;
    }
    if (tok.type === 'char') {
      let text = charSpeech(tok.value);
      let next = i + 1;
      const scripts = readScripts(tokens, next);
      if (scripts) { text = applyScripts(text, scripts.scripts); next = scripts.next; }
      if (text) parts.push(text);
      i = next;
      continue;
    }
    if (tok.type === 'group') {
      let text = speakTokens(tok.tokens);
      let next = i + 1;
      const scripts = readScripts(tokens, next);
      if (scripts) { text = applyScripts(text, scripts.scripts); next = scripts.next; }
      if (text) parts.push(text);
      i = next;
      continue;
    }
    if (tok.type === 'command') {
      if (NARY_COMMANDS.has(tok.value)) {
        let j = i + 1;
        let sub = '';
        let sup = '';
        while (true) {
          const k = skipSpaces(tokens, j);
          const t = tokens[k];
          if (!t || (t.type !== 'sup' && t.type !== 'sub')) break;
          const arg = readArgument(tokens, k + 1);
          const text = speakTokens(arg.tokens);
          if (t.type === 'sub') sub = text;
          else sup = text;
          j = arg.next;
        }
        const body = speakTokens(tokens.slice(j));
        const word = LATEX_SYMBOLS[tok.value] || tok.value;
        if (tok.value === 'lim' || tok.value === 'limsup' || tok.value === 'liminf') {
          const limWord = tok.value === 'limsup' ? 'limit superior' : tok.value === 'liminf' ? 'limit inferior' : 'limit';
          parts.push(join([limWord, sub ? `as ${sub}` : '', sup ? `up to ${sup}` : '', body ? `of ${body}` : '']));
        } else {
          parts.push(join([word, sub ? `from ${sub}` : '', sup ? `to ${sup}` : '', body ? `of ${body}` : '']));
        }
        i = tokens.length;
        continue;
      }
      const res = commandSpeech(tokens, i);
      let text = res.text;
      let next = res.next;
      const scripts = readScripts(tokens, next);
      if (scripts) { text = applyScripts(text, scripts.scripts); next = scripts.next; }
      if (text) parts.push(text);
      i = next;
      continue;
    }
    if (tok.type === 'begin') {
      const res = environmentSpeech(tokens, i);
      if (res.text) parts.push(res.text);
      i = res.next;
      continue;
    }
    i++;
  }
  return join(parts);
}

/** Spoken description of a LaTeX expression. */
export function latexToSpeech(latex) {
  const source = String(latex ?? '').trim();
  if (!source) return '';
  const tokens = tokenizeLatex(source);
  return speakTokens(tokens);
}

/**
 * Spoken description for any supported input: LaTeX string, plain text,
 * Formularly AST node, AST array, or `{ doc }` parse result.
 */
export function speakMath(input, options = {}) {
  if (input == null) return '';
  if (typeof input === 'string') {
    const source = input.trim();
    if (!source) return '';
    // Prose without mathematical symbols is read as-is.
    if (/\s/.test(source) && !/[\\^_{}\d=+\-*/<>()[\]|]/.test(source)) return collapse(source);
    if (/\\ce\{|\\pu\{/.test(source)) return chemSpeech(source);
    return latexToSpeech(source);
  }
  if (typeof input === 'number') return String(input);
  if (Array.isArray(input)) return sequenceSpeech(input);
  if (typeof input === 'object') {
    if (input.type) return nodeSpeech(input);
    if (input.doc) return nodeSpeech(input.doc);
    if (typeof input.latex === 'string') return speakMath(input.latex, options);
    if (Array.isArray(input.children)) return sequenceSpeech(input.children);
    if (typeof input.text === 'string') return collapse(input.text);
  }
  return collapse(String(input));
}

export default speakMath;

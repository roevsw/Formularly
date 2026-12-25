/**
 * LaTeX ⇄ Equation AST translator.
 * Handles the full editor template set, matrices/arrays/align/cases, chemistry
 * (\ce, \pu), accents, extensible arrows, spacing, font styles and colors.
 */
import * as A from './ast.js';
import { findLineAnchor } from './lines-align.js';
import { LATEX_COMMANDS, CHAR_TO_LATEX } from './latex-symbols.js';
import { parseChemFormula, parseChemEquation, parseSmiles, parseElectronConfig, chemNodesToLatex, CHEM_ARROW_RE } from './chemistry.js';

const BIG_OPS = {
  sum: ['∑', false], prod: ['∏', false], coprod: ['∐', false], bigcup: ['⋃', false], bigcap: ['⋂', false],
  bigvee: ['⋁', false], bigwedge: ['⋀', false], bigoplus: ['⨁', false], bigotimes: ['⨂', false],
  bigodot: ['⨀', false], biguplus: ['⨄', false], bigsqcup: ['⨆', false],
  int: ['∫', true], iint: ['∬', true], iiint: ['∭', true], iiiint: ['⨌', true],
  oint: ['∮', true], oiint: ['∯', true], oiiint: ['∰', true],
};
const OP_CHAR_TO_CMD = {};
for (const [cmd, [ch]] of Object.entries(BIG_OPS)) OP_CHAR_TO_CMD[ch] = cmd;

const FUNCTIONS = new Set(['sin','cos','tan','cot','sec','csc','arcsin','arccos','arctan','arccot','arcsec','arccsc',
  'sinh','cosh','tanh','coth','sech','csch','arsinh','arcosh','artanh',
  'log','ln','lg','exp','det','dim','ker','deg','gcd','hom','arg','Pr','tr','sgn','mod',
  'Re','Im','diag','span','rank','trace','tr']);
const LIMIT_FUNCTIONS = new Set(['lim','max','min','sup','inf','limsup','liminf']);
// Function names the parser reads as control words and the serializer writes
// back the same way (\sin, \ln, \lim, ...). Names that are not standard LaTeX
// operators stay as \operatorname{...} so documents open cleanly elsewhere.
const NON_COMMAND_FUNCTIONS = new Set(['sgn', 'tr', 'diag', 'rank', 'Res', 'span', 'trace']);
const FUNCTION_COMMANDS = new Set([...FUNCTIONS, ...LIMIT_FUNCTIONS].filter(name => !NON_COMMAND_FUNCTIONS.has(name)));

const ACCENTS = {
  hat: 'hat', widehat: 'widehat', tilde: 'tilde', widetilde: 'widetilde', bar: 'bar', vec: 'vec',
  dot: 'dot', ddot: 'ddot', dddot: 'dddot', check: 'check', breve: 'breve', mathring: 'ring',
  overrightarrow: 'overrightarrow', overleftarrow: 'overleftarrow', overleftrightarrow: 'overleftrightarrow',
  underrightarrow: 'underarrow', underleftarrow: 'underleftarrow',
  dotunder: 'underdot', undertilde: 'undertilde',
};

const OVERUNDER_CMDS = {
  overline: 'overline', underline: 'underline', overbrace: 'overbrace', underbrace: 'underbrace',
  overarrow: 'overarrow', underarrow: 'underarrow', underrightarrow: 'underarrow',
};

const ARROW_CMDS = {
  xrightarrow: 'rightarrow', xleftarrow: 'leftarrow', xleftrightarrow: 'leftrightarrow',
  xRightarrow: 'Rightarrow', xLeftarrow: 'Leftarrow', xLeftrightarrow: 'Leftrightarrow',
  xmapsto: 'mapsto', xrightharpoonup: 'rightharpoonup', xleftharpoonup: 'leftharpoonup',
  xrightleftharpoons: 'equilibrium', xleftrightharpoons: 'equilibrium',
  xlongequal: 'longequal',
};

const STYLE_CMDS = {
  mathbf: 'vector', boldsymbol: 'vector', bm: 'vector', mathit: 'variable', mathrm: 'function',
  mathbb: 'blackboard', mathcal: 'script', mathscr: 'script', mathfrak: 'fraktur',
  mathsf: 'sans', mathtt: 'mono', mathnormal: null,
};

// TeX style declarations and the layout level each one selects.
const STYLE_DECL_LEVELS = {
  displaystyle: 'D', textstyle: 'T', scriptstyle: 'S', scriptscriptstyle: 'SS',
};

const MATRIX_ENVS = {
  matrix: { fence: null, align: 'c' },
  pmatrix: { fence: 'paren', align: 'c' },
  bmatrix: { fence: 'bracket', align: 'c' },
  Bmatrix: { fence: 'brace', align: 'c' },
  vmatrix: { fence: 'bar', align: 'c' },
  Vmatrix: { fence: 'norm', align: 'c' },
  smallmatrix: { fence: null, align: 'c', small: true },
};

const PILE_ENVS = {
  aligned: 'al', align: 'al', 'align*': 'al', alignedat: 'al', split: 'al', eqnarray: 'al', 'eqnarray*': 'al',
  gathered: 'c', gather: 'c', 'gather*': 'c', multline: 'l', 'multline*': 'l',
};

// ---------------------------------------------------------------------------
// Tokenizer
// ---------------------------------------------------------------------------
export function tokenize(src) {
  const tokens = [];
  let i = 0;
  const n = src.length;
  while (i < n) {
    const ch = src[i];
    if (ch === '%') {
      while (i < n && src[i] !== '\n') i++;
      continue;
    }
    if (ch === '\\') {
      const start = i;
      if (src[i + 1] === '\\') {
        tokens.push({ type: 'rowsep', raw: '\\\\', start, end: i + 2 });
        i += 2; continue;
      }
      if (i + 1 >= n) { tokens.push({ type: 'command', name: '', raw: '\\', start, end: i + 1 }); i++; continue; }
      const next = src[i + 1];
      if (/[A-Za-z]/.test(next)) {
        let j = i + 1;
        while (j < n && /[A-Za-z]/.test(src[j])) j++;
        // optional star (e.g. \operatorname*, \hspace*)
        if (src[j] === '*' && ['operatorname', 'hspace', 'vspace'].includes(src.slice(i + 1, j))) j++;
        const name = src.slice(i + 1, j);
        tokens.push({ type: 'command', name, raw: src.slice(i, j), start, end: j });
        i = j;
      } else {
        tokens.push({ type: 'command', name: next, raw: '\\' + next, start, end: i + 2 });
        i += 2;
      }
      continue;
    }
    if (ch === '{') { tokens.push({ type: 'lbrace', raw: '{', start: i, end: i + 1 }); i++; continue; }
    if (ch === '}') { tokens.push({ type: 'rbrace', raw: '}', start: i, end: i + 1 }); i++; continue; }
    if (ch === '^') { tokens.push({ type: 'sup', raw: '^', start: i, end: i + 1 }); i++; continue; }
    if (ch === '_') { tokens.push({ type: 'sub', raw: '_', start: i, end: i + 1 }); i++; continue; }
    if (ch === '&') { tokens.push({ type: 'amp', raw: '&', start: i, end: i + 1 }); i++; continue; }
    if (ch === "'") { tokens.push({ type: 'prime', raw: "'", start: i, end: i + 1 }); i++; continue; }
    if (/\s/.test(ch)) {
      let j = i;
      while (j < n && /\s/.test(src[j])) j++;
      tokens.push({ type: 'space', raw: src.slice(i, j), start: i, end: j });
      i = j; continue;
    }
    // Unicode superscript/subscript digits could be normalized to scripts by caller; keep as chars here.
    tokens.push({ type: 'char', value: ch, raw: ch, start: i, end: i + 1 });
    i++;
  }
  return tokens;
}

// ---------------------------------------------------------------------------
// Parser
// ---------------------------------------------------------------------------
export class LatexParser {
  constructor(tokens, opts = {}) {
    this.tokens = tokens;
    this.pos = 0;
    this.opts = opts;
    this.warnings = [];
  }

  peek(k = 0) { return this.tokens[this.pos + k]; }
  next() { return this.tokens[this.pos++]; }
  eof() { return this.pos >= this.tokens.length; }
  warn(message) { this.warnings.push(message); }

  skipSpaces() { while (!this.eof() && this.peek().type === 'space') this.pos++; }

  parse() {
    const children = this.parseSequence();
    return { children, warnings: this.warnings };
  }

  isStop(token, stop) {
    if (!token) return true;
    if (token.type === 'rbrace') return true;
    if (token.type === 'command' && token.name === 'end') return true;
    if (token.type === 'amp' || token.type === 'rowsep') return true;
    if (stop?.has(token)) return true;
    return false;
  }

  parseSequence(opts = {}) {
    const out = [];
    const stopAtBinRel = !!opts.stopAtBinRel;
    // A big operator's operand stops at a top-level binary operator or
    // relation, but a balanced group in parentheses, brackets or angle
    // brackets is one operand: operators inside it stay inside the body.
    let delimiterDepth = 0;
    while (!this.eof()) {
      this.skipSpaces();
      if (this.eof()) break;
      const tok = this.peek();
      if (tok.type === 'rbrace') break;
      if (tok.type === 'amp' || tok.type === 'rowsep') break;
      if (tok.type === 'command' && tok.name === 'end') break;
      if (tok.type === 'command' && tok.name === 'right') break;
      if (tok.type === 'command' && tok.name === 'middle') break;
      if (tok.type === 'command' && tok.name === 'cr') break;
      if (tok.type === 'command' && tok.name === '\\') break;

      // Style declarations apply to the rest of the current group.
      if (tok.type === 'command' && STYLE_DECL_LEVELS[tok.name]) {
        const level = STYLE_DECL_LEVELS[tok.name];
        this.pos++;
        const rest = this.parseSequence(opts);
        if (rest.length) out.push(A.template('style', [rest], { level }));
        break;
      }
      // Scripts at the start of a sequence become pre-scripts attached to the next atom.
      if (tok.type === 'sup' || tok.type === 'sub') {
        const { sub, sup } = this.parseScriptMarkers();
        const base = this.parseSingleAtomSafe();
        out.push(this.makeScripts(base, sub, sup, { pre: true }));
        continue;
      }
      if (tok.type === 'prime') {
        // prime on previous atom
        let count = 0; while (this.peek()?.type === 'prime') { this.pos++; count++; }
        const primeNodes = Array.from({ length: count }, () => A.char('′', 'symbol'));
        if (out.length) this.attachSup(out, primeNodes);
        else out.push(...primeNodes);
        continue;
      }

      const delimiter = stopAtBinRel ? this.peekDelimiterKind() : null;
      if (stopAtBinRel && delimiterDepth === 0) {
        if (delimiter === 'close') break;
        if (!delimiter) {
          const cls = this.peekAtomClass();
          if (cls === 'bin' || cls === 'rel' || cls === 'punct') break;
        }
      }

      const before = out.length;
      this.parseAtomInto(out);
      if (delimiter === 'open') delimiterDepth += 1;
      else if (delimiter === 'close' && delimiterDepth > 0) delimiterDepth -= 1;
      // Attach trailing scripts/primes to the last atom emitted by this atom.
      if (out.length > before) {
        const atomEnd = out.length;
        let baseStart = before;
        // Special: nary handles its own scripts; arrows/accents may accept limits after.
        const produced = out.slice(before);
        const single = produced.length === 1 ? produced[0] : null;
        const isNary = single?.type === 'template' && single.template === 'nary';
        if (isNary) continue;
        // collect script markers
        let sub = null, sup = null, primes = 0;
        while (!this.eof()) {
          const t = this.peek();
          if (t.type === 'space') { this.pos++; continue; }
          if (t.type === 'sub' && sub == null) { this.pos++; sub = this.parseArgumentNodes(); continue; }
          if (t.type === 'sup' && sup == null) { this.pos++; sup = this.parseArgumentNodes(); continue; }
          if (t.type === 'prime') { this.pos++; primes++; continue; }
          break;
        }
        if (sub || sup || primes) {
          const baseNodes = produced;
          if (baseNodes.length === 1 && baseNodes[0].type === 'template' && baseNodes[0].template === 'scripts') {
            // Merge script into existing scripts node
            const node = baseNodes[0];
            if (node.props?.pre && (node.slots[1]?.length || node.slots[2]?.length)) {
              // pre-script followed by post scripts → tensor
              const postSub = sub || [];
              const postSup = [...(sup || []), ...Array.from({ length: primes }, () => A.char('′', 'symbol'))];
              out.splice(before, 1, A.template('scripts', [node.slots[0], node.slots[1] || [], node.slots[2] || [], postSub, postSup], {
                pre: true, tensor: true, hasSub: true, hasSup: true,
              }));
            } else {
              if (sub) { node.slots[1] = sub; node.props.hasSub = true; }
              if (sup || primes) {
                node.slots[2] = [...(sup || []), ...Array.from({ length: primes }, () => A.char('′', 'symbol'))];
                node.props.hasSup = true;
              }
            }
          } else {
            const supFinal = [...(sup || []), ...Array.from({ length: primes }, () => A.char('′', 'symbol'))];
            out.splice(before, produced.length, this.makeScripts(baseNodes, sub, supFinal, {}));
          }
        }
      }
    }
    return out;
  }

  /** Opening/closing delimiter kind of the next token, or null. */
  peekDelimiterKind() {
    const tok = this.peek();
    if (!tok) return null;
    let ch = null;
    if (tok.type === 'char') ch = tok.value;
    else if (tok.type === 'command') {
      if (tok.name === '{') ch = '{';
      else if (tok.name === '}') ch = '}';
      else ch = LATEX_COMMANDS[tok.name] ?? null;
    }
    if (!ch) return null;
    if ('([{⟨⌊⌈⟦⟮'.includes(ch)) return 'open';
    if (')]}⟩⌋⌉⟧⟯'.includes(ch)) return 'close';
    return null;
  }

  peekAtomClass() {
    const tok = this.peek();
    if (!tok) return 'eof';
    if (tok.type === 'char') {
      if (tok.value === '&') return 'align';
      if (tok.value === '+' || tok.value === '-' || tok.value === '−' || tok.value === '±' || tok.value === '∓') return 'bin';
      if ('=<>≤≥≠≈≡∼≃≅∝→←↔⇒⇐⇔'.includes(tok.value)) return 'rel';
      if (')]}⟩'.includes(tok.value)) return 'close';
      if (',;'.includes(tok.value)) return 'punct';
      return 'ord';
    }
    if (tok.type === 'command') {
      if (['right', 'end', 'middle', 'rbrace'].includes(tok.name)) return 'close';
      const ch = LATEX_COMMANDS[tok.name];
      if (ch) {
        if (['+','-','−','±','∓','×','÷','·','∪','∩','∨','∧'].includes(ch)) return 'bin';
        if ('=<>≤≥≠≈≡∼≃≅∝→←↔⇒⇐⇔'.includes(ch)) return 'rel';
        if (')]}⟩'.includes(ch)) return 'close';
      }
      if (BIG_OPS[tok.name]) return 'op';
      return 'ord';
    }
    if (tok.type === 'rbrace' || tok.type === 'amp' || tok.type === 'rowsep') return 'close';
    return 'ord';
  }

  parseScriptMarkers() {
    let sub = null, sup = null;
    while (!this.eof()) {
      const t = this.peek();
      if (t.type === 'space') { this.pos++; continue; }
      if (t.type === 'sub' && sub == null) { this.pos++; sub = this.parseArgumentNodes(); continue; }
      if (t.type === 'sup' && sup == null) { this.pos++; sup = this.parseArgumentNodes(); continue; }
      if (t.type === 'command' && (t.name === 'limits' || t.name === 'nolimits')) { this.pos++; continue; }
      break;
    }
    return { sub, sup };
  }

  parseSingleAtomSafe() {
    const out = [];
    this.parseAtomInto(out);
    return out;
  }

  makeScripts(base, sub, sup, props = {}) {
    return A.template('scripts', [base || [], sub || [], sup || []], {
      hasSub: !!(sub && sub.length), hasSup: !!(sup && sup.length), ...props,
    });
  }

  attachSup(out, supNodes) {
    const last = out[out.length - 1];
    if (!last) { out.push(...supNodes); return; }
    if (last.type === 'template' && last.template === 'scripts') {
      last.slots[2] = [...(last.slots[2] || []), ...supNodes];
      last.props.hasSup = true;
    } else {
      out[out.length - 1] = this.makeScripts([last], null, supNodes, {});
    }
  }

  parseArgumentNodes() {
    this.skipSpaces();
    if (this.eof()) return [];
    const tok = this.peek();
    if (tok.type === 'lbrace') {
      this.pos++;
      const nodes = this.parseSequence();
      this.skipSpaces();
      if (this.peek()?.type === 'rbrace') this.pos++;
      else this.warn('Missing closing brace');
      return nodes;
    }
    // Single token argument, e.g. \frac12 or x^2
    return this.parseSingleAtomSafe();
  }

  readRawGroup() {
    this.skipSpaces();
    if (this.peek()?.type !== 'lbrace') {
      const t = this.next();
      return t ? (t.raw ?? t.value ?? '') : '';
    }
    this.pos++;
    let depth = 1;
    let out = '';
    while (!this.eof()) {
      const t = this.next();
      if (t.type === 'lbrace') { depth++; out += '{'; }
      else if (t.type === 'rbrace') { depth--; if (depth === 0) break; out += '}'; }
      else if (t.type === 'command') out += t.raw;
      else out += (t.raw ?? t.value ?? '');
    }
    return out;
  }

  readOptionalRaw() {
    this.skipSpaces();
    if (this.peek()?.type !== 'char' || this.peek().value !== '[') return null;
    this.pos++;
    let depth = 0, out = '';
    while (!this.eof()) {
      const t = this.next();
      if (t.type === 'char' && t.value === '[') depth++;
      if (t.type === 'char' && t.value === ']') {
        if (depth === 0) break;
        depth--;
      }
      if (t.type === 'lbrace') depth += 1000;
      if (t.type === 'rbrace') depth -= 1000;
      out += (t.raw ?? t.value ?? '');
    }
    return out;
  }

  parseOptionalNodes() {
    const raw = this.readOptionalRaw();
    if (raw == null) return null;
    const p = new LatexParser(tokenize(raw), this.opts);
    const r = p.parse();
    this.warnings.push(...r.warnings);
    return r.children;
  }

  parseAtomInto(out) {
    const tok = this.peek();
    if (!tok) return;
    if (tok.type === 'space') { this.pos++; return; }
    if (tok.type === 'char') {
      this.pos++;
      // Superscript/subscript unicode digits are kept as literal characters (visual scripts).
      const value = tok.value;
      if (value === '~') { out.push(A.space('quad')); return; }
      if (value === '$') return; // math delimiter
      out.push(A.char(value));
      return;
    }
    if (tok.type === 'lbrace') {
      this.pos++;
      const inner = this.parseSequence();
      this.skipSpaces();
      if (this.peek()?.type === 'rbrace') this.pos++;
      else this.warn('Missing closing brace');
      out.push(...inner);
      return;
    }
    if (tok.type === 'prime') {
      this.pos++;
      let count = 1;
      while (this.peek()?.type === 'prime') { this.pos++; count++; }
      out.push(...Array.from({ length: count }, () => A.char('′', 'symbol')));
      return;
    }
    if (tok.type === 'command') {
      this.pos++;
      this.parseCommand(tok, out);
      return;
    }
    // Unknown token type: consume as char if possible
    this.pos++;
    if (tok.raw) out.push(A.char(tok.raw[0]));
  }

  parseCommand(tok, out) {
    const name = tok.name;
    // Escaped characters
    if (name === '|') { out.push(A.char('‖')); return; }
    if (name === 'vert') { out.push(A.char('|')); return; }
    if (['{', '}', '%', '&', '#', '$', '_'].includes(name)) {
      out.push(A.char(name));
      return;
    }
    if (name === '{}') { return; }
    if (name === '\\') { return; }
    // Spaces
    if (name === ',' || name === 'thinspace') { out.push(A.space('thin')); return; }
    if (name === ':') { out.push(A.space('medium')); return; }
    if (name === ';') { out.push(A.space('thick')); return; }
    if (name === '!') { out.push(A.space('negthin')); return; }
    if (name === ' ' || name === 'space') { out.push(A.space('custom', 0.25)); return; }
    if (name === 'quad') { out.push(A.space('quad')); return; }
    if (name === 'qquad') { out.push(A.space('quad')); out.push(A.space('quad')); return; }
    if (name === 'enspace') { out.push(A.space('custom', 0.5)); return; }
    if (name === 'hspace' || name === 'hspace*' || name === 'kern') {
      const raw = this.readRawGroup().trim();
      const m = raw.match(/^([+-]?[0-9.]+)\s*(em|ex|pt|mu)?$/);
      const val = m ? parseFloat(m[1]) : 0.25;
      const em = m?.[2] === 'pt' ? val / 10 : m?.[2] === 'ex' ? val * 0.5 : val;
      out.push(A.space('custom', em));
      return;
    }
    // Sizing commands
    if (['left', 'right', 'middle', 'big', 'Big', 'bigg', 'Bigg', 'bigl', 'bigr', 'Bigl', 'Bigr', 'biggl', 'biggr', 'Biggl', 'Biggr', 'bigm', 'Bigm'].includes(name)) {
      this.parseFenceCommand(name, out);
      return;
    }
    // Fractions
    if (['frac', 'dfrac', 'tfrac', 'cfrac', 'slashfrac', 'bevelfrac', 'piecefrac', 'continuedfrac', 'binom', 'dbinom', 'tbinom'].includes(name)) {
      const variant = name.includes('slash') ? 'slash' : name.includes('bevel') ? 'beveled' : name.includes('piece') || name === 'tfrac' ? 'piece' : 'bar';
      const a = this.parseArgumentNodes();
      const b = this.parseArgumentNodes();
      if (name === 'binom' || name === 'dbinom' || name === 'tbinom') {
        out.push(A.template('binom', [a, b], {}));
      } else {
        out.push(A.template('frac', [a, b], { variant, ...(name === 'cfrac' || name === 'continuedfrac' ? { continued: true } : {}) }));
      }
      return;
    }
    if (name === 'over' || name === 'atop' || name === 'choose') {
      // infix fraction: wrap previous contents and next group
      const den = this.parseArgumentNodes();
      const num = out.splice(0, out.length);
      if (name === 'choose') out.push(A.template('binom', [num, den], {}));
      else out.push(A.template('frac', [num, den], { variant: name === 'atop' ? 'piece' : 'bar' }));
      return;
    }
    if (name === 'sqrt') {
      const index = this.parseOptionalNodes();
      const radicand = this.parseArgumentNodes();
      if (index) out.push(A.template('root', [radicand, index], { index: true }));
      else out.push(A.template('root', [radicand], { index: false }));
      return;
    }
    if (name === 'longdiv') {
      const a = this.parseArgumentNodes(); const b = this.parseArgumentNodes();
      out.push(A.template('longdiv', [a, b], {}));
      return;
    }
    if (name === 'prescript') {
      const sup = this.parseArgumentNodes(); const sub = this.parseArgumentNodes(); const base = this.parseArgumentNodes();
      out.push(A.template('scripts', [base, sub, sup], { pre: true, hasSub: !!sub.length, hasSup: !!sup.length }));
      return;
    }
    if (name === 'tensor') {
      const base = this.parseArgumentNodes(), preSub = this.parseArgumentNodes(), preSup = this.parseArgumentNodes();
      const postSub = this.parseArgumentNodes(), postSup = this.parseArgumentNodes();
      out.push(A.template('scripts', [base, preSub, preSup, postSub, postSup], { pre: true, tensor: true, hasSub: true, hasSup: true }));
      return;
    }
    if (name === 'mathop') {
      const opNodes = this.parseArgumentNodes();
      const op = A.toPlainText(opNodes);
      // parse limits/scripts
      let limits = 'auto', sub = [], sup = [], preSub = [], preSup = [];
      while (!this.eof()) {
        const t = this.peek();
        if (t.type === 'space') { this.pos++; continue; }
        if (t.type === 'command' && t.name === 'limits') { limits = 'abovebelow'; this.pos++; continue; }
        if (t.type === 'command' && t.name === 'nolimits') { limits = 'scripts'; this.pos++; continue; }
        if (t.type === 'sub' && !sub.length) { this.pos++; sub = this.parseArgumentNodes(); continue; }
        if (t.type === 'sup' && !sup.length) { this.pos++; sup = this.parseArgumentNodes(); continue; }
        break;
      }
      const body = this.parseSequence({ stopAtBinRel: true });
      out.push(A.template('nary', [body, sub, sup, preSub, preSup], { op, limits, operatorText: true }));
      return;
    }
    // Big operators
    if (name in BIG_OPS) {
      const [op, integral] = BIG_OPS[name];
      // The layout chooses above/below in display style and scripts inline;
      // \limits and \nolimits override that choice.
      let limits = 'auto';
      let sub = [], sup = [], preSub = [], preSup = [];
      while (!this.eof()) {
        const t = this.peek();
        if (t.type === 'space') { this.pos++; continue; }
        if (t.type === 'command' && t.name === 'limits') { limits = 'abovebelow'; this.pos++; continue; }
        if (t.type === 'command' && t.name === 'nolimits') { limits = 'scripts'; this.pos++; continue; }
        if (t.type === 'sub' && !sub.length) { this.pos++; sub = this.parseArgumentNodes(); continue; }
        if (t.type === 'sup' && !sup.length) { this.pos++; sup = this.parseArgumentNodes(); continue; }
        break;
      }
      const body = this.parseSequence({ stopAtBinRel: true });
      out.push(A.template('nary', [body, sub, sup, preSub, preSup], { op, limits, integral: !!integral }));
      return;
    }
    if (LIMIT_FUNCTIONS.has(name)) {
      let limits = 'auto';
      let sub = [], sup = [];
      while (!this.eof()) {
        const t = this.peek();
        if (t.type === 'space') { this.pos++; continue; }
        if (t.type === 'command' && t.name === 'limits') { limits = 'abovebelow'; this.pos++; continue; }
        if (t.type === 'command' && t.name === 'nolimits') { limits = 'scripts'; this.pos++; continue; }
        if (t.type === 'sub' && !sub.length) { this.pos++; sub = this.parseArgumentNodes(); continue; }
        if (t.type === 'sup' && !sup.length) { this.pos++; sup = this.parseArgumentNodes(); continue; }
        break;
      }
      const body = this.parseSequence({ stopAtBinRel: true });
      out.push(A.template('nary', [body, sub, sup, [], []], { op: name, limits: limits === 'auto' ? 'abovebelow' : limits, operatorText: true }));
      return;
    }
    if (FUNCTIONS.has(name)) {
      out.push(A.text(name, 'function'));
      return;
    }
    if (name === 'operatorname' || name === 'operatorname*') {
      const raw = this.readRawGroup();
      out.push(A.text(raw, 'function'));
      return;
    }
    if (name === 'text' || name === 'textrm' || name === 'textnormal' || name === 'mbox' || name === 'textup' || name === 'textit' || name === 'textbf' || name === 'textsf' || name === 'texttt') {
      const raw = this.readRawGroup();
      let role = 'text';
      if (name === 'textbf') role = 'vector';
      if (name === 'texttt') role = 'mono';
      if (name === 'textsf') role = 'sans';
      out.push(A.text(decodeTextEscapes(raw), role));
      return;
    }
    if (name === 'color' || name === 'textcolor' || name === 'colorbox') {
      const color = this.readRawGroup().trim();
      const body = name === 'color' && this.peek()?.type !== 'lbrace' ? this.parseSequence({ stopAtBinRel: true }) : this.parseArgumentNodes();
      if (name === 'colorbox') out.push(A.box('rect', body, { fill: color }));
      else applyColor(body, color);
      out.push(...body);
      return;
    }
    if (name in STYLE_CMDS) {
      const body = this.parseArgumentNodes();
      // An upright multi-letter function name (\mathrm{det}, \mathrm{sin}, ...)
      // is one function atom, not separate letters: it carries the \limits /
      // spacing behaviour of \det and serialises back as a single command.
      if ((name === 'mathrm' || name === 'mathnormal') && body.length > 1
          && body.every(n => n.type === 'char' && /^[A-Za-z]$/.test(n.value || ''))) {
        const word = body.map(n => n.value).join('');
        if (FUNCTIONS.has(word) || LIMIT_FUNCTIONS.has(word)) {
          out.push(A.text(word, 'function'));
          return;
        }
      }
      applyStyle(body, STYLE_CMDS[name]);
      out.push(...body);
      return;
    }
    if (name === 'boxed' || name === 'fbox' || name === 'framebox') {
      let shape = 'rect', fill = null, stroke = null;
      if (name === 'boxed') {
        const opt = this.readOptionalRaw();
        if (opt) {
          for (const part of opt.split(',')) {
            const [k, v] = part.split('=').map(s => s.trim());
            if (k === 'shape' || k === 'rounded' || k === 'circle') shape = v || k;
            else if (k === 'fill') fill = v;
            else if (k === 'stroke') stroke = v;
          }
        }
      }
      const body = this.parseArgumentNodes();
      out.push(A.box(shape, body, { ...(fill ? { fill } : {}), ...(stroke ? { stroke } : {}) }));
      return;
    }
    if (name === 'cancel' || name === 'bcancel' || name === 'xcancel' || name === 'sout') {
      const body = this.parseArgumentNodes();
      const kind = name === 'bcancel' ? 'cross' : name === 'xcancel' ? 'double' : 'single';
      out.push(A.strike(kind, body));
      return;
    }
    if (name in ACCENTS) {
      const base = this.parseArgumentNodes();
      if (['overrightarrow','overleftarrow','overleftrightarrow','underrightarrow','underarrow'].includes(name)) {
        out.push(A.template('accent', [base], { kind: ACCENTS[name] }));
      } else {
        out.push(A.template('accent', [base], { kind: ACCENTS[name] }));
      }
      return;
    }
    if (name === 'not') {
      const base = this.parseArgumentNodes();
      out.push(A.template('accent', [base], { kind: 'not' }));
      return;
    }
    if (name in OVERUNDER_CMDS) {
      const kind = OVERUNDER_CMDS[name];
      const base = this.parseArgumentNodes();
      let label = null;
      if (kind === 'overbrace' || kind === 'underbrace') {
        this.skipSpaces();
        const t = this.peek();
        if (t && (t.type === 'sup' || t.type === 'sub')) { this.pos++; label = this.parseArgumentNodes(); }
      }
      if (label) out.push(A.template('overunder', [base, label], { kind }));
      else out.push(A.template('overunder', [base], { kind }));
      return;
    }
    if (name === 'overset' || name === 'underset' || name === 'stackrel') {
      const annotation = this.parseArgumentNodes();
      const base = this.parseArgumentNodes();
      out.push(A.template('overunder', [base, annotation], { kind: name }));
      return;
    }
    if (name in ARROW_CMDS) {
      const below = this.parseOptionalNodes() || [];
      const above = this.parseArgumentNodes();
      out.push(A.template('arrow', [above, below], { kind: ARROW_CMDS[name] }));
      return;
    }
    if (name === 'begin') {
      const env = this.readRawGroup().trim();
      this.parseEnvironment(env, out);
      return;
    }
    if (name === 'end') {
      this.readRawGroup();
      return;
    }
    if (name === 'ce' || name === 'pu') {
      const raw = this.readRawGroup();
      const hasArrow = CHEM_ARROW_RE.test(raw);
      if (hasArrow) {
        const eq = parseChemEquation(raw);
        out.push(A.template('chem-equation', [eq.children], { source: raw }));
      } else {
        const f = parseChemFormula(raw);
        out.push(A.template('chem-formula', [f.nodes], { source: raw, mode: 'formula' }));
      }
      return;
    }
    if (name === 'chemfig') {
      const raw = this.readRawGroup();
      out.push(A.chemStructure(raw));
      return;
    }
    if (name === 'orbital') {
      const raw = this.readRawGroup();
      out.push(A.orbital(raw));
      return;
    }
    if (name === 'phantom' || name === 'hphantom' || name === 'vphantom') {
      const body = this.parseArgumentNodes();
      out.push(A.template('phantom', [body], { kind: name }));
      return;
    }
    if (name === 'substack') {
      const rows = this.parseSubstackRows();
      out.push(A.pile(rows, { align: 'c', substack: true }));
      return;
    }
    if (name === 'tag') {
      const raw = this.readRawGroup();
      out.push(A.text(`(${raw})`, 'function'));
      return;
    }
    if (['label', 'nonumber', 'notag', 'limits', 'nolimits', 'mathstrut', 'strut', 'allowbreak', 'nobreak', 'ignorespaces', 'relax', 'quad', 'sloppy'].includes(name)) {
      return;
    }
    if (name === 'hline') {
      out.push({ type: 'char', value: '', role: 'symbol', props: { hline: true } });
      return;
    }
    if (name === 'vline') {
      out.push({ type: 'char', value: '', role: 'symbol', props: { vline: true } });
      return;
    }
    if (name === 'mathbin' || name === 'mathrel' || name === 'mathord' || name === 'mathopen' || name === 'mathclose' || name === 'mathpunct' || name === 'mathinner') {
      const body = this.parseArgumentNodes();
      const role = name === 'mathbin' ? 'operator' : name === 'mathrel' ? 'relation' : name === 'mathopen' ? 'open' : name === 'mathclose' ? 'close' : name === 'mathpunct' ? 'punctuation' : 'symbol';
      for (const n of body) if (n.type === 'char') n.role = role;
      out.push(...body);
      return;
    }
    if (name in LATEX_COMMANDS) {
      const ch = LATEX_COMMANDS[name];
      if (ch === '\u2003') out.push(A.space('quad'));
      else if (ch === '\u2003\u2003') { out.push(A.space('quad')); out.push(A.space('quad')); }
      else if (ch === '\u2009') out.push(A.space('thin'));
      else out.push(A.char(ch));
      return;
    }
    // Unknown command: preserve it in props so serialization can round-trip.
    this.warn(`Unknown LaTeX command \\${name}`);
    out.push({ type: 'char', value: '□', role: 'symbol', props: { unknownLatex: '\\' + name } });
  }

  parseFenceCommand(name, out) {
    if (name === 'middle') {
      // handled in left parser; standalone becomes a separator char
      const d = this.readDelimiter();
      out.push(A.char(d, 'close'));
      return;
    }
    if (name !== 'left') {
      const d = this.readDelimiter();
      if (d) out.push(A.char(d, ['bigl','Bigl','biggl','Biggl'].includes(name) ? 'open' : 'close'));
      return;
    }
    const left = this.readDelimiter();
    const segments = [];
    let cur = this.parseSequence();
    segments.push(cur);
    let middle = null;
    while (this.peek()?.type === 'command' && this.peek().name === 'middle') {
      this.pos++;
      const m = this.readDelimiter();
      if (middle == null) middle = m; else middle += m;
      segments.push(this.parseSequence());
    }
    let right = '';
    if (this.peek()?.type === 'command' && this.peek().name === 'right') {
      this.pos++;
      right = this.readDelimiter();
    } else {
      this.warn('Missing \\right for \\left');
    }
    if (segments.length === 1) {
      const body = segments[0];
      // Normalise common \left[ \begin{array} ... \end{array} \right] into a matrix with fence prop.
      if (body.length === 1 && body[0].type === 'matrix' && !body[0].props?.fence) {
        const fm = { '(': 'paren', ')': 'paren', '[': 'bracket', ']': 'bracket', '{': 'brace', '}': 'brace', '|': 'bar', '‖': 'norm' }[left] || null;
        if (fm && ((fm === 'paren' && right === ')') || (fm === 'bracket' && right === ']') || (fm === 'brace' && right === '}') || (fm === 'bar' && right === '|') || (fm === 'norm' && right === '‖'))) {
          body[0].props.fence = fm;
          out.push(body[0]);
          return;
        }
        if (left === '|' && right === '|') { body[0].props.fence = 'bar'; out.push(body[0]); return; }
      }
      out.push(A.template('fence', [body], { left: left === '.' ? '' : left, right: right === '.' ? '' : right }));
      return;
    }
    // Multiple segments separated by \middle
    const slots = segments;
    out.push(A.template('fence', slots, { left: left === '.' ? '' : left, right: right === '.' ? '' : right, middle: middle || '|' }));
  }

  readDelimiter() {
    this.skipSpaces();
    const t = this.next();
    if (!t) return '';
    if (t.type === 'char') return t.value === '.' ? '' : t.value;
    if (t.type === 'command') {
      if (t.name === '{' || t.name === 'lbrace') return '{';
      if (t.name === '}' || t.name === 'rbrace') return '}';
      if (t.name === '|' || t.name === 'Vert') return '‖';
      if (t.name === 'vert') return '|';
      if (t.name === 'langle') return '⟨';
      if (t.name === 'rangle') return '⟩';
      if (t.name === 'lfloor') return '⌊';
      if (t.name === 'rfloor') return '⌋';
      if (t.name === 'lceil') return '⌈';
      if (t.name === 'rceil') return '⌉';
      if (t.name === 'llbracket' || t.name === 'lBrack') return '⟦';
      if (t.name === 'rrbracket' || t.name === 'rBrack') return '⟧';
      if (t.name === 'lgroup') return '⟮';
      if (t.name === 'rgroup') return '⟯';
      if (t.name === 'backslash') return '\\';
      if (LATEX_COMMANDS[t.name]) return LATEX_COMMANDS[t.name];
    }
    return t.raw || '';
  }

  parseSubstackRows() {
    this.skipSpaces();
    if (this.peek()?.type !== 'lbrace') return [[]];
    this.pos++;
    let depth = 1;
    const rows = [[]]; const cur = rows[0];
    while (!this.eof()) {
      const t = this.next();
      if (t.type === 'lbrace') depth++;
      if (t.type === 'rbrace') { depth--; if (depth === 0) break; }
      if (t.type === 'rowsep' && depth === 1) { rows.push([]); continue; }
      rows[rows.length - 1].push(t);
    }
    return rows.map(r => new LatexParser(r, this.opts).parseSequence());
  }

  collectEnvironment(envName) {
    // rows -> cells -> tokens
    const rows = [[[]]];
    let current = rows[0][0];
    let braceDepth = 0;
    const envStack = [envName];
    while (!this.eof()) {
      const t = this.next();
      if (t.type === 'command' && t.name === 'begin') {
        const g = this.readRawGroupFromTokens();
        envStack.push(g.value.trim());
        current.push(t, ...g.tokens);
        continue;
      }
      if (t.type === 'command' && t.name === 'end') {
        const g = this.readRawGroupFromTokens();
        const closed = g.value.trim();
        if (envStack.length === 1 && closed === envName) break;
        envStack.pop();
        current.push(t, ...g.tokens);
        continue;
      }
      if (braceDepth === 0 && envStack.length === 1) {
        if (t.type === 'amp') {
          rows[rows.length - 1].push([]);
          current = rows[rows.length - 1][rows[rows.length - 1].length - 1];
          continue;
        }
        if (t.type === 'rowsep' || (t.type === 'command' && t.name === 'cr')) {
          rows.push([[]]);
          current = rows[rows.length - 1][0];
          continue;
        }
      }
      if (t.type === 'lbrace') braceDepth++;
      if (t.type === 'rbrace') braceDepth = Math.max(0, braceDepth - 1);
      current.push(t);
    }
    // Drop trailing empty rows produced by a final row separator.
    while (rows.length > 1 && rows[rows.length - 1].every(cell => cell.length === 0)) rows.pop();
    return rows;
  }

  readRawGroupFromTokens() {
    const startPos = this.pos;
    this.skipSpaces();
    if (this.peek()?.type !== 'lbrace') return { value: '', tokens: [] };
    const toks = [];
    this.pos++;
    let depth = 1, value = '';
    while (!this.eof()) {
      const t = this.next();
      if (t.type === 'lbrace') { depth++; value += '{'; }
      else if (t.type === 'rbrace') { depth--; if (depth === 0) break; value += '}'; }
      else value += t.raw ?? t.value ?? '';
      toks.push(t);
    }
    return { value, tokens: toks };
  }

  parseEnvironment(env, out) {
    if (env === 'array' || env === 'alignat' || env === 'alignedat') {
      // column spec is first raw group for array
      let colSpec = null;
      if (env === 'array') {
        this.skipSpaces();
        if (this.peek()?.type === 'lbrace') {
          colSpec = this.readRawGroup();
        }
      } else if (env === 'alignat' || env === 'alignedat') {
        this.readRawGroup(); // number of columns
      }
      const rows = this.collectEnvironment(env);
      const parsed = rows.map(cells => cells.map(cellTokens => new LatexParser(cellTokens, this.opts).parseSequence()));
      if (env === 'array') {
        const colAligns = [];
        const colLines = [];
        if (colSpec) {
          let colIdx = 0;
          for (const ch of colSpec.replace(/\s/g, '')) {
            if (ch === '|') { colLines.push({ after: Math.max(0, colIdx - 1), style: 'solid' }); }
            else if ('lcr'.includes(ch)) { colAligns.push(ch); colIdx++; }
          }
        }
        const grid = parsed.map(row => row.length ? row : [[]]);
        if (!grid.length) grid.push([[]]);
        if (!colLines.length && colAligns.length === 1 && (colAligns[0] === 'l' || colAligns[0] === 'r') && grid.every(row => row.length <= 1)) {
          out.push(A.lines(grid.map(row => row[0] || []), { align: colAligns[0] === 'l' ? 'left' : 'right', valign: 'center', env: 'array' }));
          return;
        }
        const maxCols = Math.max(...grid.map(r => r.length), colAligns.length || 1);
        const norm = grid.map(r => Array.from({ length: maxCols }, (_, c) => r[c] || []));
        out.push(A.matrix(norm, { fence: null, align: colAligns[0] || 'c', colAligns, colLines }));
        return;
      }
      if (['alignat','alignedat'].includes(env)) {
        out.push(this.rowsToPile(parsed, 'al'));
        return;
      }
    }
    if (env in MATRIX_ENVS) {
      const cfg = MATRIX_ENVS[env];
      const rows = this.collectEnvironment(env);
      const parsed = rows.map(cells => cells.map(cellTokens => new LatexParser(cellTokens, this.opts).parseSequence()));
      const grid = parsed.map(row => row.length ? row : [[]]);
      if (!grid.length) grid.push([[]]);
      const maxCols = Math.max(...grid.map(r => r.length), 1);
      const norm = grid.map(r => Array.from({ length: maxCols }, (_, c) => r[c] || []));
      out.push(A.matrix(norm, { fence: cfg.fence, align: cfg.align, ...(cfg.small ? { small: true } : {}) }));
      return;
    }
    if (env === 'cases' || env === 'dcases' || env === 'rcases') {
      const rows = this.collectEnvironment(env);
      const parsed = rows.map(cells => cells.map(cellTokens => new LatexParser(cellTokens, this.opts).parseSequence()));
      const grid = parsed.length ? parsed : [[[]]];
      const maxCols = Math.max(...grid.map(r => r.length), 1);
      const norm = grid.map(r => Array.from({ length: maxCols }, (_, c) => r[c] || []));
      out.push(A.matrix(norm, { fence: env === 'rcases' ? 'braceRight' : 'braceLeft', align: 'l', colAligns: Array.from({ length: maxCols }, () => 'l'), env: 'cases', colGap: 0.85 }));
      return;
    }
    if (env in PILE_ENVS) {
      const rows = this.collectEnvironment(env);
      const parsed = rows.map(cells => cells.map(cellTokens => new LatexParser(cellTokens, this.opts).parseSequence()));
      const lineRows = parsed.map(cells => cells.flat());
      if (!lineRows.length) lineRows.push([]);
      if (env === 'gathered' || env === 'gather' || env === 'gather*' || env === 'multline' || env === 'multline*') {
        const align = env.startsWith('multline') ? 'left' : 'center';
        out.push(A.lines(lineRows, { align, valign: 'center', env }));
        return;
      }
      const maxCells = Math.max(...parsed.map(cells => cells.length), 1);
      if (maxCells > 2) {
        out.push(this.rowsToPile(parsed, 'al'));
        return;
      }
      let align = 'left';
      const hasAmp = parsed.some(cells => cells.length > 1);
      if (hasAmp) {
        align = 'at=';
        for (const cells of parsed) {
          if (cells.length <= 1) continue;
          const next = cells[1]?.[0];
          if (next && next.type === 'char' && next.value === '.') align = 'at.';
          break;
        }
      }
      out.push(A.lines(lineRows, { align, valign: 'center', env }));
      return;
    }
    if (env === 'equation' || env === 'equation*' || env === 'displaymath' || env === 'math') {
      const rows = this.collectEnvironment(env);
      for (const row of rows) {
        for (const cell of row) out.push(...new LatexParser(cell, this.opts).parseSequence());
      }
      return;
    }
    this.warn(`Unknown environment ${env}`);
    const rows = this.collectEnvironment(env);
    // Render contents as a pile rather than failing.
    const parsed = rows.map(cells => cells.map(cell => new LatexParser(cell, this.opts).parseSequence()));
    out.push(this.rowsToPile(parsed, 'l'));
  }

  rowsToPile(parsedCells, align) {
    if (align === 'al') {
      const grid = parsedCells.length ? parsedCells : [[[]]];
      const maxCols = Math.max(...grid.map(r => r.length), 1);
      const norm = grid.map(r => Array.from({ length: maxCols }, (_, c) => r[c] || []));
      const colAligns = Array.from({ length: maxCols }, (_, c) => (c % 2 === 0 ? 'r' : 'l'));
      return A.matrix(norm, { fence: null, align: 'al', colAligns, env: 'aligned', rowGap: 0.28 });
    }
    const rows = parsedCells.map(cells => {
      const nodes = [];
      cells.forEach((cell, idx) => {
        if (idx > 0) nodes.push(alignMark());
        nodes.push(...cell);
      });
      return nodes;
    });
    if (!rows.length) rows.push([]);
    return A.pile(rows, { align });
  }
}

function alignMark() {
  return { type: 'char', value: '&', role: 'space', props: { alignMark: true } };
}

function decodeTextEscapes(s) {
  return s.replace(/\\([{}%$#&_ ]|textbackslash)/g, (m, g) => g === 'textbackslash' ? '\\' : g)
    .replace(/~|\u00a0/g, ' ');
}

function applyStyle(nodes, role) {
  if (!role) return;
  for (const n of nodes) {
    if (n.type === 'char') {
      if (/[A-Za-z0-9]/.test(n.value) || /\p{L}/u.test(n.value)) n.role = role;
    } else if (Array.isArray(n.slots)) {
      for (const s of n.slots) applyStyle(s, role);
    }
  }
}

function applyColor(nodes, color) {
  for (const n of nodes || []) {
    n.color = color;
    if (Array.isArray(n.slots)) for (const s of n.slots) applyColor(s, color);
    if (Array.isArray(n.children)) applyColor(n.children, color);
    if (Array.isArray(n.rows)) {
      for (const r of n.rows) {
        if (Array.isArray(r)) applyColor(r, color);
        else if (Array.isArray(r.cells)) for (const c of r.cells) applyColor(c, color);
      }
    }
  }
}

export function parseLatex(input, opts = {}) {
  const src = String(input ?? '').trim();
  // Strip common math delimiters and environments
  let cleaned = src.replace(/^\$\$([\s\S]*)\$\$$/, '$1').replace(/^\$([\s\S]*)\$$/, '$1')
    .replace(/^\\\(([\s\S]*)\\\)$/, '$1').replace(/^\\\[([\s\S]*)\\\]$/, '$1');
  // Normalize Unicode superscripts/subscripts for convenience
  cleaned = normalizeUnicodeScripts(cleaned);
  const parser = new LatexParser(tokenize(cleaned), opts);
  const result = parser.parse();
  return {
    doc: A.createMath(result.children, { style: opts.style || 'display' }),
    warnings: result.warnings,
    source: src,
  };
}

export function latexToAst(input, opts = {}) {
  return parseLatex(input, opts).doc;
}

const SUP_MAP = { '⁰':'0','¹':'1','²':'2','³':'3','⁴':'4','⁵':'5','⁶':'6','⁷':'7','⁸':'8','⁹':'9','⁺':'+','⁻':'−','⁼':'=','⁽':'(','⁾':')','ⁿ':'n','ⁱ':'i','ᵃ':'a','ᵇ':'b','ᶜ':'c','ᵈ':'d','ᵏ':'k','ˣ':'x','ʸ':'y','ᶻ':'z' };
const SUB_MAP = { '₀':'0','₁':'1','₂':'2','₃':'3','₄':'4','₅':'5','₆':'6','₇':'7','₈':'8','₉':'9','₊':'+','₋':'−','₌':'=','₍':'(','₎':')','ₐ':'a','ₑ':'e','ₒ':'o','ₓ':'x','ₕ':'h','ₖ':'k','ₗ':'l','ₘ':'m','ₙ':'n','ₚ':'p','ₛ':'s','ₜ':'t','ᵢ':'i','ⱼ':'j' };
export function normalizeUnicodeScripts(s) {
  let out = '', i = 0;
  while (i < s.length) {
    if (SUP_MAP[s[i]]) {
      let buf = ''; while (i < s.length && SUP_MAP[s[i]]) { buf += SUP_MAP[s[i]]; i++; }
      out += '^{' + buf + '}';
    } else if (SUB_MAP[s[i]]) {
      let buf = ''; while (i < s.length && SUB_MAP[s[i]]) { buf += SUB_MAP[s[i]]; i++; }
      out += '_{' + buf + '}';
    } else { out += s[i]; i++; }
  }
  return out;
}

// ---------------------------------------------------------------------------
// Serializer
// ---------------------------------------------------------------------------
const ROLE_STYLE = {
  vector: 'mathbf', matrix: 'mathbf', tensor: 'boldsymbol', blackboard: 'mathbb',
  fraktur: 'mathfrak', script: 'mathcal', mono: 'mathtt', sans: 'mathsf',
};

function styleForChar(n) {
  if (n.style === 'bold') return 'mathbf';
  if (n.style === 'italic') return 'mathit';
  if (n.role === 'text') return 'text';
  if (ROLE_STYLE[n.role]) return ROLE_STYLE[n.role];
  const def = A.classifyRole(n.value);
  if (n.role === 'function' && (/\p{L}/u.test(n.value) || /\d/.test(n.value))) return 'mathrm';
  if ((n.role === 'variable' || n.role === 'symbol' || n.role === 'number' || n.role === 'operator' || n.role === 'relation') && n.role !== def) {
    if (n.role === 'number') return null; // digits are already upright
    if (n.role === 'variable' && /[A-Za-z\u03b1-\u03c9]/u.test(n.value)) return null;
  }
  return null;
}

function escapeLiteralChar(ch) {
  if ('{}\\^_&%#$'.includes(ch)) return '\\' + ch;
  return ch;
}

function charToLatex(n) {
  const ch = n.value;
  if (n.props?.alignMark) return '&';
  if (CHAR_TO_LATEX[ch]) {
    // Add a separator after alphabetic control words so a following letter cannot merge into the command.
    const cmd = CHAR_TO_LATEX[ch];
    return /[A-Za-z]$/.test(cmd) ? cmd + ' ' : cmd;
  }
  if (ch === '−' || ch === '–') return '-';
  if (ch === '\u00a0' || ch === ' ') return '\\ ';
  return escapeLiteralChar(ch);
}

function serializeSequence(nodes, opts = {}) {
  if (!nodes || !nodes.length) return '';
  let out = '';
  let i = 0;
  while (i < nodes.length) {
    const n = nodes[i];
    if (n.type === 'char') {
      const style = styleForChar(n);
      if (style) {
        // Group consecutive chars with same style and color
        let j = i; const buf = [];
        while (j < nodes.length && nodes[j].type === 'char' && styleForChar(nodes[j]) === style && (nodes[j].color || null) === (n.color || null)) {
          buf.push(nodes[j]); j++;
        }
        let inner = buf.map(c => charToLatex(c)).join('');
        if (n.color) inner = `\\textcolor{${n.color}}{${inner}}`;
        out += `\\${style}{${inner}}`;
        i = j; continue;
      }
      if (n.color) { out += `\\textcolor{${n.color}}{${charToLatex(n)}}`; i++; continue; }
      if (n.props?.unknownLatex) { out += n.props.unknownLatex; i++; continue; }
      out += charToLatex(n);
      i++; continue;
    }
    out += serializeNode(n, opts);
    if (n.type === 'text' && n.role === 'function' && FUNCTION_COMMANDS.has(n.text) && nextStartsWithLetter(nodes, i + 1, opts)) out += ' ';
    i++;
  }
  return out;
}

/** True when the node after a control word would otherwise merge into its name. */
function nextStartsWithLetter(nodes, start, opts) {
  for (let j = start; j < nodes.length; j++) {
    const m = nodes[j];
    if (!m) continue;
    if (m.type === 'char') {
      if (m.color || m.props?.unknownLatex || styleForChar(m)) return false;
      return /^[A-Za-z]$/.test(m.value || '');
    }
    return /^[A-Za-z]/.test(serializeNode(m, opts) || '');
  }
  return false;
}

function group(nodes, opts) {
  return '{' + serializeSequence(nodes || [], opts) + '}';
}

function delimLatex(d) {
  return ({
    '(': '(', ')': ')', '[': '[', ']': ']', '|': '|', '‖': '\\|', '⟨': '\\langle', '⟩': '\\rangle',
    '⌊': '\\lfloor', '⌋': '\\rfloor', '⌈': '\\lceil', '⌉': '\\rceil', '⟦': '\\llbracket', '⟧': '\\rrbracket',
    '{': '\\{', '}': '\\}', '': '.',
  })[d] ?? d;
}

function serializeNode(n, opts = {}) {
  const colorWrap = (s) => n.color ? `\\textcolor{${n.color}}{${s}}` : s;
  switch (n.type) {
    case 'text': {
      const txt = n.text.replace(/([{}%$#&_\\])/g, '\\$1');
      if (n.role === 'function') {
        if (FUNCTION_COMMANDS.has(n.text)) return `\\${n.text}`;
        return `\\operatorname{${txt}}`;
      }
      return `\\text{${txt}}`;
    }
    case 'space': return serializeSpace(n);
    case 'template': return serializeTemplate(n, opts);
    case 'matrix': return serializeMatrix(n, opts);
    case 'pile': return serializePile(n, opts);
    case 'lines': return serializeLines(n, opts);
    case 'accent': return serializeAccent(n, opts);
    case 'overunder': return serializeOverunder(n, opts);
    case 'fence': {
      const left = delimLatex(n.props?.left ?? '('), right = delimLatex(n.props?.right ?? ')');
      let body;
      if (n.slots.length > 1) {
        body = n.slots.map(s => serializeSequence(s, opts)).join(` \\middle${delimLatex(n.props?.middle || '|')} `);
      } else body = serializeSequence(n.slots[0] || [], opts);
      return `\\left${left} ${body} \\right${right}`;
    }
    case 'arrow': return serializeArrow(n, opts);
    case 'box': {
      if (n.props?.fill || n.props?.stroke) {
        const extras = [];
        if (n.props.shape && n.props.shape !== 'rect') extras.push(`shape=${n.props.shape}`);
        if (n.props.stroke) extras.push(`stroke=${n.props.stroke}`);
        if (extras.length) return `\\boxed[${extras.join(',')}]{${serializeSequence(n.slots[0] || [], opts)}}`;
        return `\\colorbox{${n.props.fill}}{${serializeSequence(n.slots[0] || [], opts)}}`;
      }
      const shape = n.props?.shape || 'rect';
      if (shape === 'rect') return `\\boxed{${serializeSequence(n.slots[0] || [], opts)}}`;
      return `\\boxed[shape=${shape}]{${serializeSequence(n.slots[0] || [], opts)}}`;
    }
    case 'strike': {
      const cmd = n.props?.kind === 'cross' ? 'bcancel' : n.props?.kind === 'double' ? 'xcancel' : 'cancel';
      return `\\${cmd}{${serializeSequence(n.slots[0] || [], opts)}}`;
    }
    case 'chem-structure': return `\\chemfig{${n.props?.smiles || ''}}`;
    case 'orbital': return `\\orbital{${n.props?.config || ''}}`;
    case 'lewis': return `\\ce{${n.props?.element || 'O'}}`;
    case 'char': return charToLatex(n);
    case 'row': return serializeSequence(n.children || [], opts);
    default: return '';
  }
}

function serializeSpace(n) {
  // A word gap kept for the on-screen entry only; LaTeX math has no word spaces.
  if (n.props?.wordSpace) return '';
  switch (n.width) {
    case 'thin': return '\\,';
    case 'medium': return '\\:';
    case 'thick': return '\\;';
    case 'quad': return '\\quad ';
    case 'negthin': return '\\!';
    case 'custom':
      if (n.em != null) return `\\hspace{${n.em}em}`;
      return '\\,';
    default: return '\\,';
  }
}

function serializeTemplate(n, opts = {}) {
  const t = n.template, p = n.props || {}, s = n.slots || [];
  const S = (i) => serializeSequence(s[i] || [], opts);
  switch (t) {
    case 'frac': {
      const variant = p.variant || 'bar';
      if (variant === 'slash') return `\\slashfrac{${S(0)}}{${S(1)}}`;
      if (variant === 'beveled') return `\\bevelfrac{${S(0)}}{${S(1)}}`;
      if (variant === 'piece') return `\\tfrac{${S(0)}}{${S(1)}}`;
      if (p.continued) return `\\continuedfrac{${S(0)}}{${S(1)}}`;
      return `\\frac{${S(0)}}{${S(1)}}`;
    }
    case 'mixed': return `${S(0)}\\frac{${S(1)}}{${S(2)}}`;
    case 'binom': return `\\binom{${S(0)}}{${S(1)}}`;
    case 'root': return p.index || s.length > 1 ? `\\sqrt[${S(1)}]{${S(0)}}` : `\\sqrt{${S(0)}}`;
    case 'longdiv': return `\\longdiv{${S(0)}}{${S(1)}}`;
    case 'scripts': {
      const base = S(0);
      if (p.tensor || (p.pre && s.length >= 5)) {
        return `\\tensor{${base}}{${S(1)}}{${S(2)}}{${S(3)}}{${S(4)}}`;
      }
      if (p.pre) return `\\prescript{${S(2)}}{${S(1)}}{${base}}`;
      // A base of several nodes (a selection made the base, {x+1}^2) is one
      // group: written bare, the script would attach to its last node only.
      const groupBase = (s[0]?.length || 0) > 1 && (s[1]?.length || s[2]?.length);
      let out = groupBase ? `{${base}}` : base;
      if (s[1]?.length) out += `_{${S(1)}}`;
      if (s[2]?.length) out += `^{${S(2)}}`;
      return out;
    }
    case 'nary': {
      const op = p.op || '∑';
      let cmd;
      if (p.operatorText) cmd = `\\${op}`;
      else if (OP_CHAR_TO_CMD[op]) cmd = `\\${OP_CHAR_TO_CMD[op]}`;
      else cmd = `\\mathop{${CHAR_TO_LATEX[op] || op}}`;
      if (p.limits === 'abovebelow') cmd += '\\limits';
      else if (p.limits === 'scripts' && !p.integral) cmd += '\\nolimits';
      let out = cmd;
      if (s[1]?.length) out += `_{${S(1)}}`;
      if (s[2]?.length) out += `^{${S(2)}}`;
      if (s[0]?.length) out += ` ${S(0)}`;
      return out;
    }
    case 'style': {
      const cmd = { D: '\\displaystyle', T: '\\textstyle', S: '\\scriptstyle', SS: '\\scriptscriptstyle' }[p.level] || '\\displaystyle';
      const body = S(0);
      if (!body) return '';
      return body.includes(' ') ? `${cmd} {${body}}` : `${cmd} ${body}`;
    }
    case 'fence': {
      const left = delimLatex(p.left ?? '('), right = delimLatex(p.right ?? ')');
      if (s.length > 1) return `\\left${left} ${s.map(x => serializeSequence(x, opts)).join(` \\middle${delimLatex(p.middle || '|')} `)} \\right${right}`;
      return `\\left${left} ${S(0)} \\right${right}`;
    }
    case 'cases': {
      const rows = s.map(row => serializeSequence(row || [], opts)).join(' \\\\ ');
      return `\\begin{cases} ${rows} \\end{cases}`;
    }
    case 'accent': return serializeAccent(n, opts);
    case 'overunder': return serializeOverunder(n, opts);
    case 'arrow': return serializeArrow(n, opts);
    case 'box': return serializeNode({ ...n, type: 'box' }, opts);
    case 'strike': return serializeNode({ ...n, type: 'strike' }, opts);
    case 'space': return serializeSpace(p);
    case 'chem-formula': {
      return `\\ce{${chemNodesToLatex(s[0] || [])}}`;
    }
    case 'chem-equation': {
      return `\\ce{${chemNodesToLatex(s[0] || [])}}`;
    }
    case 'phantom': return `\\phantom{${S(0)}}`;
    case 'colorbox': return `\\colorbox{${p.fill || 'yellow'}}{${S(0)}}`;
    default: return s.map(x => serializeSequence(x, opts)).join('');
  }
}

function serializeAccent(n, opts) {
  const kind = n.props?.kind || 'hat';
  const body = serializeSequence(n.slots[0] || [], opts);
  const map = {
    dot: 'dot', ddot: 'ddot', dddot: 'dddot', hat: 'hat', widehat: 'widehat', tilde: 'tilde', widetilde: 'widetilde',
    bar: 'bar', vec: 'vec', check: 'check', breve: 'breve', ring: 'mathring',
    overrightarrow: 'overrightarrow', overleftarrow: 'overleftarrow', overleftrightarrow: 'overleftrightarrow',
    underarrow: 'underrightarrow', underleftarrow: 'underleftarrow', underdot: 'dotunder', undertilde: 'undertilde',
  };
  if (kind === 'not') return `\\not{${body}}`;
  if (kind === 'prime') return `${body}'`;
  return `\\${map[kind] || 'hat'}{${body}}`;
}

function serializeOverunder(n, opts) {
  const kind = n.props?.kind || 'overline';
  const body = serializeSequence(n.slots[0] || [], opts);
  const label = serializeSequence(n.slots[1] || [], opts);
  switch (kind) {
    case 'overline': return `\\overline{${body}}`;
    case 'underline': return `\\underline{${body}}`;
    case 'overbrace': return `\\overbrace{${body}}${label ? `^{${label}}` : ''}`;
    case 'underbrace': return `\\underbrace{${body}}${label ? `_{${label}}` : ''}`;
    case 'overarrow': return `\\overrightarrow{${body}}`;
    case 'underarrow': return `\\underrightarrow{${body}}`;
    case 'overleftarrow': return `\\overleftarrow{${body}}`;
    case 'underleftarrow': return `\\underleftarrow{${body}}`;
    case 'overset': return `\\overset{${label}}{${body}}`;
    case 'underset': return `\\underset{${label}}{${body}}`;
    case 'stackrel': return `\\stackrel{${label}}{${body}}`;
    default: return `\\overline{${body}}`;
  }
}

function serializeArrow(n, opts) {
  const kind = n.props?.kind || 'rightarrow';
  const cmd = ({
    rightarrow: 'xrightarrow', leftarrow: 'xleftarrow', leftrightarrow: 'xleftrightarrow',
    Rightarrow: 'xRightarrow', Leftarrow: 'xLeftarrow', Leftrightarrow: 'xLeftrightarrow',
    mapsto: 'xmapsto', rightharpoonup: 'xrightharpoonup', leftharpoonup: 'xleftharpoonup',
    equilibrium: 'xrightleftharpoons', longequal: 'xlongequal',
  })[kind] || 'xrightarrow';
  const above = serializeSequence(n.slots[0] || [], opts);
  const below = serializeSequence(n.slots[1] || [], opts);
  return `\\${cmd}${below ? `[${below}]` : ''}{${above}}`;
}

function serializeMatrix(n, opts) {
  const p = n.props || {};
  const hasLines = (p.colLines && p.colLines.length) || (p.rowLines && p.rowLines.length);
  const rows = (n.rows || []).map(r => (r.cells || []).map(c => serializeSequence(c, opts)).join(' & ')).join(' \\\\ ');
  if (p.env === 'aligned') return `\\begin{aligned} ${rows} \\end{aligned}`;
  if (p.env === 'cases') return `\\begin{cases} ${rows} \\end{cases}`;
  if (hasLines) {
    const cols = Math.max(...(n.rows || []).map(r => r.cells.length), 1);
    const aligns = p.colAligns?.length ? p.colAligns : Array(cols).fill(p.align || 'c');
    let spec = '';
    const lineAfter = new Map((p.colLines || []).map(l => [l.after, l.style || 'solid']));
    for (let c = 0; c < cols; c++) { spec += aligns[c] || 'c'; if (lineAfter.has(c)) spec += '|'; }
    const body = `\\begin{array}{${spec}} ${rows} \\end{array}`;
    const fence = p.fence || null;
    const delims = { paren: ['(', ')'], bracket: ['[', ']'], brace: ['\\{', '\\}'], bar: ['|', '|'], norm: ['\\|', '\\|'] }[fence];
    return delims ? `\\left${delims[0]} ${body} \\right${delims[1]}` : body;
  }
  if (p.fence === 'braceLeft') return `\\left\\{ \\begin{matrix} ${rows} \\end{matrix} \\right.`;
  const env = { paren: 'pmatrix', bracket: 'bmatrix', brace: 'Bmatrix', bar: 'vmatrix', norm: 'Vmatrix' }[p.fence] || 'matrix';
  return `\\begin{${env}} ${rows} \\end{${env}}`;
}

function serializePile(n, opts) {
  const align = n.props?.align || n.align || 'c';
  const rows = (n.rows || []).map(r => serializeSequence(r, opts)).join(' \\\\ ');
  if (n.props?.substack) return `\\substack{${rows}}`;
  if (align === 'al') return `\\begin{aligned} ${rows} \\end{aligned}`;
  if (align === 'l' || align === 'r') return `\\begin{array}{${align}} ${rows} \\end{array}`;
  return `\\begin{gathered} ${rows} \\end{gathered}`;
}

function serializeLines(n, opts = {}) {
  const p = n.props || {};
  const align = n.align || p.align || 'left';
  const rows = Array.isArray(n.lines) ? n.lines : [];
  const sources = rows.map(line => {
    const arr = Array.isArray(line) ? line : [];
    if (!arr.length) return '{}';
    if (align !== 'at=' && align !== 'at.') return serializeSequence(arr, opts);
    const anchor = findLineAnchor(arr, align);
    const idx = anchor ? anchor.index : -1;
    if (idx < 0) return serializeSequence(arr, opts);
    const before = serializeSequence(arr.slice(0, idx), opts);
    const after = serializeSequence(arr.slice(idx), opts);
    return `${before}${before ? ' ' : ''}& ${after}`;
  });
  const body = sources.join(' \\\\ ');
  if (align === 'center') return `\\begin{gathered} ${body} \\end{gathered}`;
  if (align === 'right') return `\\begin{array}{r} ${body} \\end{array}`;
  if (align === 'left') return `\\begin{array}{l} ${body} \\end{array}`;
  return `\\begin{aligned} ${body} \\end{aligned}`;
}

/** Serialize any AST node/root to LaTeX. */
export function toLatex(docOrNode, opts = {}) {
  let s;
  if (!docOrNode) s = '';
  else if (docOrNode.type === 'math') s = serializeSequence(docOrNode.children || [], opts);
  else if (Array.isArray(docOrNode)) s = serializeSequence(docOrNode, opts);
  else if (docOrNode.type === 'row') s = serializeSequence(docOrNode.children || [], opts);
  else s = serializeNode(docOrNode, opts);
  s = fixCommandSpacing(s.replace(/\s+/g, ' ').trim());
  if (opts.display && s && !opts.noDelimiters) s = `$$${s}$$`;
  return s;
}


/** Insert a space after a control word when it is followed directly by a letter. */
function fixCommandSpacing(s) {
  let out = '';
  let i = 0;
  while (i < s.length) {
    if (s[i] === '\\' && i + 1 < s.length && /[A-Za-z]/.test(s[i + 1])) {
      let j = i + 1;
      while (j < s.length && /[A-Za-z]/.test(s[j])) j++;
      out += s.slice(i, j);
      if (j < s.length && /[A-Za-z]/.test(s[j])) out += ' ';
      i = j;
    } else {
      out += s[i];
      i++;
    }
  }
  return out;
}

export default { tokenize, LatexParser, parseLatex, latexToAst, toLatex, normalizeUnicodeScripts };

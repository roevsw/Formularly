/**
 * Typeset solver results.
 *
 * The compute service returns answers and step records that mix LaTeX
 * fragments, SymPy ``str()`` output (``x**3/3``, ``3*cos(x)``) and plain
 * prose. This module turns those records into HTML in which every
 * mathematical fragment is parsed with the editor's LaTeX parser, laid out by
 * the editor's layout engine and rendered to SVG — so solver steps look like
 * every other equation in Formularly and follow the active theme.
 *
 * Nothing is dropped silently: a fragment the parser cannot handle is shown
 * as readable source text with an explicit note, and an empty result is never
 * presented as an answer.
 *
 * No DOM APIs are used here, so the module runs unchanged in browsers and in
 * Node tests.
 */
import * as A from './ast.js';
import { parseLatex } from './latex.js';
import { renderMathSvg } from './render.js';

// ---------------------------------------------------------------------------
// Escaping and text helpers
// ---------------------------------------------------------------------------
const HTML_ESCAPES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };

export function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, ch => HTML_ESCAPES[ch]);
}

/** Remove ``$…$``, ``$$…$$``, ``\(…\)`` and ``\[…\]`` delimiters. */
export function stripMathWrappers(input) {
  let s = String(input ?? '').trim();
  if (s.length >= 4 && s.startsWith('$$') && s.endsWith('$$')) return s.slice(2, -2).trim();
  if (s.length >= 2 && s.startsWith('$') && s.endsWith('$') && !s.startsWith('$$')) return s.slice(1, -1).trim();
  if (s.length >= 4 && s.startsWith('\\(') && s.endsWith('\\)')) return s.slice(2, -2).trim();
  if (s.length >= 4 && s.startsWith('\\[') && s.endsWith('\\]')) return s.slice(2, -2).trim();
  return s;
}

/** True when the text already contains LaTeX commands or braced scripts. */
export function looksLikeLatex(input) {
  const s = String(input ?? '');
  return /\\[A-Za-z]+|\\[{}|,%]|\^\{|_\{|\\begin\{|\\frac\b|\\sqrt\b/.test(s);
}

const UNICODE_LATEX = {
  '−': '-', '–': '-', '—': '-', '‐': '-',
  '×': '\\times ', '÷': '\\div ', '·': '\\cdot ', '⋅': '\\cdot ',
  '±': '\\pm ', '∓': '\\mp ',
  '≤': '\\le ', '≥': '\\ge ', '≠': '\\ne ', '≈': '\\approx ', '≡': '\\equiv ',
  '∞': '\\infty ', 'π': '\\pi ', '∆': '\\Delta ', 'Δ': '\\Delta ',
  '√': '\\sqrt ', '∑': '\\sum ', '∏': '\\prod ', '∫': '\\int ', '∮': '\\oint ',
  '∈': '\\in ', '∉': '\\notin ', '∅': '\\emptyset ', '∂': '\\partial ', '∇': '\\nabla ',
  '→': '\\to ', '←': '\\leftarrow ', '⇒': '\\Rightarrow ', '⇐': '\\Leftarrow ',
  '⇔': '\\Leftrightarrow ', '↔': '\\leftrightarrow ',
  'α': '\\alpha ', 'β': '\\beta ', 'γ': '\\gamma ', 'δ': '\\delta ', 'ε': '\\varepsilon ',
  'ζ': '\\zeta ', 'η': '\\eta ', 'θ': '\\theta ', 'ϑ': '\\vartheta ', 'ι': '\\iota ',
  'κ': '\\kappa ', 'λ': '\\lambda ', 'μ': '\\mu ', 'ν': '\\nu ', 'ξ': '\\xi ',
  'ρ': '\\rho ', 'σ': '\\sigma ', 'τ': '\\tau ', 'υ': '\\upsilon ', 'φ': '\\varphi ',
  'χ': '\\chi ', 'ψ': '\\psi ', 'ω': '\\omega ',
  'Γ': '\\Gamma ', 'Θ': '\\Theta ', 'Λ': '\\Lambda ', 'Ξ': '\\Xi ', 'Π': '\\Pi ',
  'Σ': '\\Sigma ', 'Φ': '\\Phi ', 'Ψ': '\\Psi ', 'Ω': '\\Omega ',
  '²': '^{2}', '³': '^{3}', '¹': '^{1}', '⁰': '^{0}', '⁴': '^{4}', '⁵': '^{5}',
  '⁶': '^{6}', '⁷': '^{7}', '⁸': '^{8}', '⁹': '^{9}', '⁻': '^{-}',
  '₀': '_{0}', '₁': '_{1}', '₂': '_{2}', '₃': '_{3}', '₄': '_{4}', '₅': '_{5}',
  '₆': '_{6}', '₇': '_{7}', '₈': '_{8}', '₉': '_{9}',
  '…': '\\ldots ', '⋯': '\\cdots ', '′': "'", '″': "''",
  '∠': '\\angle ', '⊥': '\\perp ', '∥': '\\parallel ', '△': '\\triangle ',
  'ℝ': '\\mathbb{R}', 'ℕ': '\\mathbb{N}', 'ℤ': '\\mathbb{Z}', 'ℚ': '\\mathbb{Q}', 'ℂ': '\\mathbb{C}',
};

/** Replace Unicode maths characters with equivalent LaTeX commands. */
export function unicodeToLatex(input) {
  const s = String(input ?? '');
  if (!s) return '';
  let out = '';
  for (const ch of s) {
    out += UNICODE_LATEX[ch] !== undefined ? UNICODE_LATEX[ch] : ch;
  }
  return out;
}

// ---------------------------------------------------------------------------
// Plain / SymPy text -> LaTeX
// ---------------------------------------------------------------------------
const FUNCTION_NAMES = [
  'arcsinh', 'arccosh', 'arctanh', 'arcsin', 'arccos', 'arctan', 'arccot', 'arcsec', 'arccsc',
  'sinh', 'cosh', 'tanh', 'coth', 'sech', 'csch',
  'sin', 'cos', 'tan', 'cot', 'sec', 'csc',
  'log', 'ln', 'exp', 'sqrt', 'abs', 'gcd', 'lcm', 'det', 'min', 'max', 'lim', 'mod', 'sgn',
];
const FUNCTION_CALL_RE = new RegExp(`(?<![A-Za-z\\\\])(${FUNCTION_NAMES.join('|')})(?=\\s*\\()`, 'g');
const FUNCTION_SPACE_RE = new RegExp(`(?<![A-Za-z\\\\])(${FUNCTION_NAMES.filter(n => !['sqrt', 'abs'].includes(n)).join('|')})(?=\\s+[A-Za-z0-9(])`, 'g');

function findMatchingParen(s, openIdx) {
  let depth = 0;
  for (let i = openIdx; i < s.length; i++) {
    if (s[i] === '(') depth++;
    else if (s[i] === ')') {
      depth--;
      if (depth === 0) return i;
    }
  }
  return -1;
}

/** Replace ``name( ... )`` calls, including balanced nested parentheses. */
function replaceCalls(src, pattern, build) {
  let out = '';
  let i = 0;
  let guard = 0;
  while (i < src.length && guard++ < 5000) {
    const rest = src.slice(i);
    const m = pattern.exec(rest);
    if (!m) { out += rest; break; }
    const start = i + m.index;
    const openIdx = start + m[0].length - 1;
    if (src[openIdx] !== '(') { out += src.slice(i, start + m[0].length); i = start + m[0].length; continue; }
    const closeIdx = findMatchingParen(src, openIdx);
    if (closeIdx === -1) { out += src.slice(i, start + m[0].length); i = start + m[0].length; continue; }
    out += src.slice(i, start);
    out += build(m, src.slice(openIdx + 1, closeIdx));
    i = closeIdx + 1;
  }
  return out;
}

/**
 * Convert a plain or SymPy-style expression into LaTeX.
 *
 * Examples:
 *   ``x**3/3``              -> ``x^{3}/3``
 *   ``3*cos(x) + sin(x)``   -> ``3\\,\\cos(x) + \\sin(x)``
 *   ``d/dx(x*sin(x))``      -> ``\\frac{d}{dx}\\left(x\\,\\sin(x)\\right)``
 *   ``x ∈ {1, 2, 3}``       -> ``x \\in \\{1, 2, 3\\}``
 */
export function plainToLatex(input) {
  let s = stripMathWrappers(input);
  if (!s) return '';
  if (looksLikeLatex(s)) return normalizeLatex(s);
  const unitMatch = /^([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)\s+([A-Za-z]{2,}[A-Za-z0-9µμ°Ω/·^²³ ]*|[°Ωµμ][A-Za-z0-9µμ°Ω/·^²³ ]*)$/.exec(s);
  if (unitMatch) return `${unitMatch[1]}\\ \\text{${unitMatch[2].trim()}}`;

  // Literal TeX specials in plain text must be escaped before we add our own.
  s = s.replace(/([{}%&#$])/g, ch => `\\${ch}`);

  // derivative operators: d/dx(...) and d^2/dx^2(...)
  const derivRe = /(?<![A-Za-z\\])d(\^(?:\{\d+\}|\d+))?\s*\/\s*d([A-Za-z])(?:\^(?:\{\d+\}|\d+))?\s*\(/;
  s = replaceCalls(s, derivRe, (m, inner) => {
    const n = String(m[1] || m[3] || '').replace(/[{}^]/g, '');
    const v = m[2];
    const sup = n && n !== '1' ? `^{${n}}` : '';
    return `\\frac{d${sup}}{d${v}${sup}}\\left(${plainToLatex(inner)}\\right)`;
  });

  // sqrt(...) and Abs(...)/abs(...)
  s = replaceCalls(s, /(?<![A-Za-z\\])sqrt\s*\(/, (_m, inner) => `\\sqrt{${plainToLatex(inner)}}`);
  s = replaceCalls(s, /(?<![A-Za-z\\])(?:Abs|abs)\s*\(/, (_m, inner) => `\\left|${plainToLatex(inner)}\\right|`);

  // x**(n+1) -> x^{n+1}; x**(...) first, then single tokens
  s = s.replace(/\*\*/g, '^');
  s = replaceCalls(s, /\^\(/, (_m, inner) => `^{${plainToLatex(inner)}}`);
  s = replaceCalls(s, /_\(/, (_m, inner) => `_{${plainToLatex(inner)}}`);
  s = s.replace(/\^([A-Za-z0-9])/g, '^{$1}');
  s = s.replace(/_([A-Za-z0-9])/g, '_{$1}');

  // function names: sin(x), cos x -> \sin(x), \cos x
  s = s.replace(FUNCTION_CALL_RE, (_m, name) => `\\${name}`);
  s = s.replace(FUNCTION_SPACE_RE, (_m, name) => `\\${name} `);

  // relations and arrows
  s = s.replace(/<=>/g, ' \\Leftrightarrow ')
    .replace(/=>/g, ' \\Rightarrow ')
    .replace(/->/g, ' \\to ')
    .replace(/<=/g, ' \\le ')
    .replace(/>=/g, ' \\ge ')
    .replace(/!=/g, ' \\ne ')
    .replace(/~/g, ' \\sim ');

  // multiplication
  s = s.replace(/(\d)\s*\*\s*(\d)/g, '$1 \\cdot $2');
  s = s.replace(/\s*\*\s*/g, '\\,');
  s = s.replace(/\\,\\,+/g, '\\,');

  // standalone words
  s = s.replace(/(?<![\\A-Za-z])pi(?![A-Za-z])/g, '\\pi ');
  s = s.replace(/(?<![\\A-Za-z])oo(?![A-Za-z])/g, '\\infty ');
  s = s.replace(/(?<![\\A-Za-z])infinity(?![A-Za-z])/g, '\\infty ');

  // equation separator used by systems: "a; b" -> "a,\quad b"
  s = s.replace(/;/g, ',\\quad ');

  s = unicodeToLatex(s);
  return cleanupLatex(s);
}

/** Normalise an already-LaTeX fragment (Unicode maths, stray %, spacing). */
export function normalizeLatex(input) {
  let s = stripMathWrappers(input);
  if (!s) return '';
  s = unicodeToLatex(s);
  // Escape a bare percent sign (the tokenizer treats an unescaped % as a comment).
  s = s.replace(/(^|[^\\])%/g, '$1\\%');
  // A number followed by a unit word ("6.213711922 miles") reads better as text.
  s = s.replace(/^([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)\s+([A-Za-zµμ°Ω][A-Za-z0-9µμ°Ω/·^²³ ]*)$/, (_m, n, unit) => `${n}\\ \\text{${unit.trim()}}`);
  return cleanupLatex(s);
}

function cleanupLatex(s) {
  return String(s)
    .replace(/[ \t]+/g, ' ')
    .replace(/\s+([,;)])/g, '$1')
    .replace(/\(\s+/g, '(')
    .replace(/\s*\\,(\s*\\,)+/g, '\\,')
    .trim();
}

/** Convert ``d/dx(expr)`` or ``d^2/dx^2(expr)`` to a stacked derivative. */
export function derivativeNotationToLatex(input) {
  const s = stripMathWrappers(input);
  const m = /^(?<![A-Za-z\\])d(\^(?:\{\d+\}|\d+))?\s*\/\s*d([A-Za-z])(?:\^(?:\{\d+\}|\d+))?\s*\(([\s\S]*)\)$/.exec(s);
  if (!m) return '';
  const n = String(m[1] || '').replace(/[{}^]/g, '');
  const v = m[2];
  const sup = n && n !== '1' ? `^{${n}}` : '';
  return `\\frac{d${sup}}{d${v}${sup}}\\left(${plainToLatex(m[3])}\\right)`;
}

/** Prepare any solver fragment for the LaTeX parser. Idempotent on LaTeX. */
export function prepareStepLatex(input) {
  const source = stripMathWrappers(input);
  if (!source) return { latex: '', source: '', ok: false };
  if (looksLikeLatex(source)) return { latex: normalizeLatex(source), source, ok: true };
  const deriv = derivativeNotationToLatex(source);
  if (deriv) return { latex: deriv, source, ok: true };
  const latex = plainToLatex(source);
  return { latex, source, ok: !!latex };
}

// ---------------------------------------------------------------------------
// LaTeX -> AST -> SVG rendering
// ---------------------------------------------------------------------------
const renderCache = new Map();
const MAX_CACHE = 400;
export const DEFAULT_MATH_OPTIONS = Object.freeze({ fontSize: 19, padding: 0.14, color: 'currentColor' });

export function clearRenderCache() {
  renderCache.clear();
}

function hasDrawableOperations(svg) {
  return typeof svg === 'string' && svg.includes('<svg') && /<(text|path|line|rect|circle)\b/.test(svg);
}

/**
 * Parse a LaTeX fragment and render it with the editor engine.
 * Returns ``{ ok, svg, latex, source, plain, ast, error }``; ``ok`` is false
 * whenever parsing or layout failed, so callers can show the source instead.
 */
export function renderMathStep(input, opts = {}) {
  const prepared = prepareStepLatex(input);
  if (!prepared.ok) {
    return { ok: false, svg: '', latex: '', source: prepared.source, plain: prepared.source, ast: null, error: 'Empty expression' };
  }
  const fontSize = opts.fontSize ?? DEFAULT_MATH_OPTIONS.fontSize;
  const padding = opts.padding ?? DEFAULT_MATH_OPTIONS.padding;
  const color = opts.color || DEFAULT_MATH_OPTIONS.color;
  const key = `${fontSize}|${padding}|${color}|${prepared.latex}`;
  const cached = renderCache.get(key);
  if (cached) return { ...cached };
  let entry;
  try {
    const parsed = parseLatex(prepared.latex);
    const doc = parsed.doc || parsed;
    const { svg } = renderMathSvg(doc, {
      fontSize, padding, editing: false, color,
      ariaLabel: A.toPlainText(doc) || prepared.source,
      latex: prepared.latex,
    });
    if (!hasDrawableOperations(svg)) throw new Error('Renderer returned an empty drawing');
    entry = {
      ok: true, svg, latex: prepared.latex, source: prepared.source,
      plain: A.toPlainText(doc) || prepared.source, ast: doc, error: null,
    };
  } catch (err) {
    entry = {
      ok: false, svg: '', latex: prepared.latex, source: prepared.source,
      plain: prepared.source, ast: null, error: (err && err.message) || String(err),
    };
  }
  if (renderCache.size >= MAX_CACHE) {
    const first = renderCache.keys().next().value;
    renderCache.delete(first);
  }
  renderCache.set(key, entry);
  return { ...entry };
}

/** Render one fragment as an HTML block; falls back to visible source text. */
export function renderMathStepHtml(input, opts = {}) {
  const prepared = prepareStepLatex(input);
  const rendered = renderMathStep(prepared.latex || input, opts);
  const variant = opts.variant ? ` solve-math-${opts.variant}` : '';
  if (rendered.ok) {
    const label = rendered.plain || prepared.source;
    return `<div class="solve-math${variant}" data-latex="${escapeHtml(rendered.latex)}" data-plain="${escapeHtml(label)}">${rendered.svg}</div>`;
  }
  return `<div class="solve-math solve-math-fallback${variant}" data-latex="${escapeHtml(prepared.latex || prepared.source)}" data-render-error="${escapeHtml(rendered.error || 'render failed')}">
  <code class="solve-math-source">${escapeHtml(prepared.latex || prepared.source)}</code>
  <span class="solve-math-note">Could not typeset this expression; showing its source.</span>
</div>`;
}

// ---------------------------------------------------------------------------
// Step normalisation
// ---------------------------------------------------------------------------
const MATH_KEYS = ['latex', 'result_latex', 'derivative_latex', 'expression_latex', 'formula_latex', 'expansion_latex'];

export function humanizeRule(rule, index = 1) {
  const raw = String(rule ?? '').trim();
  if (!raw) return `Step ${index}`;
  if (/\s/.test(raw)) {
    const spaced = raw.replace(/[_-]+/g, ' ').replace(/\s+/g, ' ').trim();
    return spaced.charAt(0).toUpperCase() + spaced.slice(1);
  }
  const spaced = raw.replace(/[_-]+/g, ' ').trim();
  return spaced.charAt(0).toUpperCase() + spaced.slice(1).toLowerCase();
}

function sameMath(a, b) {
  const norm = s => String(s ?? '').replace(/\s+/g, '').replace(/[{}]/g, '').replace(/\\left|\\right/g, '');
  const x = norm(a), y = norm(b);
  return !!x && x === y;
}

const MATH_WORDS = new Set([
  'sin', 'cos', 'tan', 'cot', 'sec', 'csc', 'arcsin', 'arccos', 'arctan', 'sinh', 'cosh', 'tanh',
  'log', 'ln', 'exp', 'sqrt', 'abs', 'pi', 'dx', 'dy', 'dt', 'du', 'dv', 'oo', 'lim', 'max', 'min',
  'gcd', 'lcm', 'mod', 'if', 'and', 'or', 'for', 'det', 'tr', 'inf', 'sup',
]);

/** True when a detail string is mathematics rather than explanatory prose. */
export function detailLooksLikeMath(text) {
  const s = String(text ?? '').trim();
  if (!s) return false;
  if (looksLikeLatex(s)) return true;
  if (/[=<>±∫∑∏√∈≤≥≠→^_]/.test(s) && !/[A-Za-z]{4,}/.test(s.replace(/\b(?:sin|cos|tan|log|sqrt|exp|lim|oo|infinity|abs|arcsin|arccos|arctan)\b/gi, ''))) return true;
  const words = s.split(/\s+/).filter(w => /[A-Za-z]{2,}/.test(w));
  if (!words.length) return /[0-9]/.test(s);
  if (words.every(w => MATH_WORDS.has(w.toLowerCase().replace(/[^a-z]/g, '')))) return true;
  return false;
}

function inferVariable(step) {
  const texts = [step.expression, step.result, step.latex].filter(Boolean).join(' ');
  const letters = [...new Set(String(texts).match(/[a-zA-Z]/g) || [])];
  if (letters.includes('x')) return 'x';
  if (letters.includes('t')) return 't';
  for (const ch of letters) {
    if (!['e', 's', 'i', 'n', 'c', 'o', 'l', 'g', 'a', 'r', 'd', 'm', 'p'].includes(ch.toLowerCase())) return ch;
  }
  return letters[0] || 'x';
}

function isIntegrationStep(step) {
  const hay = [step.kind, step.strategy, step.rule].filter(Boolean).join(' ');
  return /integrat|table_rule|substitution|by_parts|partial_fraction|trig_sub|ftoc|power_rule|log_rule|exponential_rule|trig_rule/i.test(hay) && !step.derivative;
}

/**
 * Normalise one step record (object or string) into
 * ``{ index, title, detail, blocks: [{ kind, latex }] }``.
 */
export function normalizeStep(raw, index = 1) {
  if (raw == null) return null;
  const idx = Number.isFinite(Number(raw && raw.index)) && raw.index ? Number(raw.index) : index;
  if (typeof raw === 'string') {
    const text = raw.trim();
    if (!text) return null;
    if (detailLooksLikeMath(text)) {
      return { index: idx, title: `Step ${idx}`, detail: '', blocks: [{ kind: 'equation', latex: text }] };
    }
    return { index: idx, title: `Step ${idx}`, detail: text, blocks: [] };
  }
  if (typeof raw !== 'object') return null;

  const title = humanizeRule(raw.rule || raw.title || raw.description || raw.strategy || raw.kind || '', idx);
  let detail = String(raw.detail || raw.explanation || raw.description || '').trim();
  const blocks = [];
  const push = (kind, latex) => {
    const text = String(latex ?? '').trim();
    if (text) blocks.push({ kind, latex: text });
  };

  // If the only prose field is itself mathematics, typeset it.
  let detailIsMath = false;
  if (detail && detailLooksLikeMath(detail)) {
    detailIsMath = true;
    push('equation', detail);
    detail = '';
  }

  const expression = raw.expression ?? raw.input ?? '';
  const result = raw.result ?? '';
  const derivative = raw.derivative ?? '';
  const latexField = raw.latex || raw.result_latex || raw.derivative_latex || '';

  let main = '';
  if (derivative && result !== '' && String(derivative).trim() !== String(result).trim()) {
    const deriv = derivativeNotationToLatex(String(derivative)) || plainToLatex(String(derivative));
    main = `${deriv} = ${plainToLatex(String(result))}`;
  } else if (isIntegrationStep(raw) && expression && result !== '') {
    const v = raw.variable || inferVariable(raw);
    main = `\\int ${plainToLatex(String(expression))}\\,d${v} = ${plainToLatex(String(result))}`;
  } else if (expression && result !== '' && (!latexField || sameMath(latexField, result))) {
    main = `${plainToLatex(String(expression))} = ${plainToLatex(String(result))}`;
  } else if (latexField) {
    main = String(latexField);
  } else if (result !== '') {
    main = String(result);
  } else if (expression) {
    main = String(expression);
  }
  if (main) push('equation', main);
  if (detailIsMath && detail && !blocks.some(b => sameMath(b.latex, detail))) {
    push('equation', detail);
  }

  const formula = raw.formula_latex || raw.formula || '';
  if (formula && !sameMath(formula, main) && String(formula).trim() !== detail) push('formula', String(formula));

  const expansion = raw.expansion_latex || raw.expansion || '';
  if (expansion && !sameMath(expansion, main) && String(expansion).trim() !== detail) push('expansion', String(expansion));

  // Deduplicate identical maths shown twice (e.g. formula repeated as detail).
  const seen = new Set();
  const uniqueBlocks = blocks.filter(b => {
    const key = String(b.latex).replace(/\s+/g, '');
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });

  return { index: idx, title, detail, blocks: uniqueBlocks };
}

// ---------------------------------------------------------------------------
// Result normalisation
// ---------------------------------------------------------------------------
const EXTRA_SKIP = new Set([
  'ok', 'tool', 'latex', 'result_latex', 'derivative_latex', 'solutions', 'solutions_latex', 'solutions_raw',
  'steps', 'steps_by_side', 'summary', 'message', 'explanation', 'is_true', 'is_identity', 'verdict', 'error',
  'error_message', 'result', 'elapsed_ms', 'equation', 'equation_latex', 'input', 'expression', 'variable',
  'verified', 'verification', 'warnings', 'step_count', 'strategy_sequence', 'type', 'raw', 'difference',
  'difference_latex', 'lhs', 'rhs', 'next_step', 'suggestions', 'expression_latex', 'derivative',
  'derivative_raw', 'antiderivative', 'result_with_constant', 'constant_of_integration', 'lower', 'upper',
]);

/**
 * Normalise a tool result into the shape the result renderer expects.
 * Keeps the original payload under ``raw`` and never invents a LaTeX answer.
 */
export function normalizeSolveResult(result, action = '') {
  const r = (result && typeof result === 'object') ? result : { result };
  const solutionsRaw = Array.isArray(r.solutions) ? r.solutions : [];
  const solutionsLatex = (Array.isArray(r.solutions_latex) && r.solutions_latex.length
    ? r.solutions_latex.map(String)
    : solutionsRaw.map(s => (typeof s === 'string' ? s : (s && (s.latex || s.expr) ? (s.latex || s.expr) : JSON.stringify(s)))));

  let latex = '';
  if (typeof r.latex === 'string' && r.latex.trim()) latex = r.latex.trim();
  else if (typeof r.result_latex === 'string' && r.result_latex.trim()) latex = r.result_latex.trim();
  else if (solutionsLatex.length) latex = solutionsLatex.map(s => `${r.variable || 'x'} = ${s}`).join(', ');
  else if (typeof r.result === 'string' && r.result.trim() && !/^[[{]/.test(r.result.trim())) latex = r.result.trim();

  const summary = String(r.summary || r.message || r.explanation || '').trim();
  const steps = (Array.isArray(r.steps) ? r.steps : []).map((s, i) => normalizeStep(s, i + 1)).filter(Boolean);
  const warnings = (Array.isArray(r.warnings) ? r.warnings : []).map(String).filter(w => w.trim());
  const extras = Object.entries(r)
    .filter(([k, v]) => !EXTRA_SKIP.has(k) && !k.endsWith('_latex') && v != null
      && (typeof v === 'string' || typeof v === 'number' || typeof v === 'boolean')
      && !/[\\^{}]/.test(String(v)))
    .slice(0, 8)
    .map(([k, v]) => [k, String(v)]);

  const verified = r.verified !== undefined ? r.verified : r.verification?.verified;
  const verdict = r.verdict || (r.is_true === true ? 'true' : r.is_true === false ? 'false' : '');

  return {
    action,
    raw: r,
    latex,
    solutionsLatex,
    steps,
    summary,
    explanation: String(r.explanation || '').trim(),
    differenceLatex: String(r.difference_latex || '').trim(),
    warnings,
    verified: verified === true ? true : verified === false ? false : null,
    verdict,
    isTrue: r.is_true === true ? true : r.is_true === false ? false : null,
    extras,
    equationLatex: String(r.equation_latex || '').trim(),
  };
}

// ---------------------------------------------------------------------------
// HTML rendering
// ---------------------------------------------------------------------------
function renderStepHtml(step, opts) {
  const blocks = step.blocks.map(block => {
    if (block.kind === 'formula') {
      return `<div class="solve-formula"><span class="solve-math-label">Formula</span>${renderMathStepHtml(block.latex, { ...opts, fontSize: opts.stepFontSize, variant: 'formula' })}</div>`;
    }
    if (block.kind === 'expansion') {
      return `<div class="solve-formula"><span class="solve-math-label">Expansion</span>${renderMathStepHtml(block.latex, { ...opts, fontSize: opts.stepFontSize, variant: 'formula' })}</div>`;
    }
    return renderMathStepHtml(block.latex, { ...opts, fontSize: opts.stepFontSize });
  }).join('');
  const detail = step.detail ? `<div class="step-detail">${escapeHtml(step.detail)}</div>` : '';
  return `<li class="solve-step" data-step-index="${step.index}">
  <span class="step-num" aria-hidden="true">${step.index}</span>
  <div class="step-body">
    <div class="step-rule">${escapeHtml(step.title)}</div>
    ${blocks}${detail}
  </div>
</li>`;
}

/**
 * Render a complete solve result: typeset answer, optional solutions grid,
 * typeset step list, verification chip, warnings and extra metadata.
 */
export function renderSolveResultHtml(res, opts = {}) {
  const fontSize = opts.fontSize ?? 24;
  const stepFontSize = opts.stepFontSize ?? 18;
  const renderOpts = { ...opts, fontSize, stepFontSize };
  const parts = [];

  if (res.latex) {
    const rendered = renderMathStep(res.latex, { fontSize, padding: 0.16, color: opts.color || 'currentColor' });
    const plain = rendered.plain || res.latex;
    const summary = res.summary && !/[\\^{}]/.test(res.summary) && res.summary !== plain
      ? `<span class="solve-summary">${escapeHtml(res.summary)}</span>` : '';
    parts.push(`<section class="result-section solve-answer" aria-label="Answer">
  <div class="result-label">Answer</div>
  ${renderMathStepHtml(res.latex, { fontSize, padding: 0.16, color: opts.color || 'currentColor', variant: 'answer' })}
  <div class="solve-answer-foot">
    <span class="solve-sr">${escapeHtml(plain)}</span>
    ${summary}
    <button type="button" class="solve-copy-btn" data-copy-latex="${escapeHtml(res.latex)}" title="Copy the LaTeX source">Copy LaTeX</button>
  </div>
</section>`);
  } else if (res.summary) {
    parts.push(`<section class="result-section solve-answer" aria-label="Result">
  <div class="result-label">Result</div>
  <div class="solve-summary-lead">${escapeHtml(res.summary)}</div>
</section>`);
  }

  if (res.differenceLatex) {
    parts.push(`<section class="result-section solve-difference" aria-label="Difference">
  <div class="result-label">Left side − right side</div>
  ${renderMathStepHtml(res.differenceLatex, { fontSize: 20, variant: 'answer' })}
</section>`);
  }

  if (res.solutionsLatex.length > 1 && !(res.latex && res.solutionsLatex.every(s => String(res.latex).includes(s)))) {
    parts.push(`<section class="result-section solve-solutions" aria-label="Solutions">
  <div class="result-label">Solutions</div>
  <div class="solve-solution-grid">${res.solutionsLatex.map(s => renderMathStepHtml(s, { fontSize: 19 })).join('')}</div>
</section>`);
  }

  if (res.steps.length) {
    parts.push(`<section class="result-section solve-steps" aria-label="Step-by-step solution">
  <div class="result-label">Step-by-step</div>
  <ol class="steps-list">${res.steps.map(step => renderStepHtml(step, renderOpts)).join('')}</ol>
</section>`);
  }

  const meta = [];
  if (res.isTrue === true) meta.push(`<span class="meta-chip meta-ok">✓ True</span>`);
  else if (res.isTrue === false) meta.push(`<span class="meta-chip meta-bad">✗ False</span>`);
  else if (res.verified === true) meta.push(`<span class="meta-chip meta-ok">✓ Verified</span>`);
  else if (res.verified === false) meta.push(`<span class="meta-chip meta-warn">Not verified</span>`);
  if (res.verdict && !res.isTrue && !res.verified) meta.push(`<span class="meta-chip">${escapeHtml(res.verdict)}</span>`);
  for (const [k, v] of res.extras) meta.push(`<span class="meta-chip">${escapeHtml(k)}: ${escapeHtml(v)}</span>`);
  if (meta.length) parts.push(`<div class="result-meta">${meta.join('')}</div>`);

  if (res.warnings.length) {
    parts.push(`<div class="solve-warnings" role="status"><div class="result-label">Warnings</div><ul>${res.warnings.map(w => `<li>${escapeHtml(w)}</li>`).join('')}</ul></div>`);
  }

  if (!parts.length) {
    const raw = res.raw && typeof res.raw === 'object' ? res.raw : {};
    const keys = Object.keys(raw);
    if (!keys.length) {
      parts.push(`<div class="solve-empty">The compute service returned an empty result.</div>`);
    } else {
      parts.push(`<pre class="result-value">${escapeHtml(JSON.stringify(raw, null, 2))}</pre>`);
    }
  }
  return `<div class="solve-result" data-solve-state="ok">${parts.join('\n')}</div>`;
}

export default {
  escapeHtml,
  stripMathWrappers,
  looksLikeLatex,
  unicodeToLatex,
  plainToLatex,
  normalizeLatex,
  derivativeNotationToLatex,
  prepareStepLatex,
  renderMathStep,
  renderMathStepHtml,
  clearRenderCache,
  humanizeRule,
  detailLooksLikeMath,
  normalizeStep,
  normalizeSolveResult,
  renderSolveResultHtml,
  DEFAULT_MATH_OPTIONS,
};

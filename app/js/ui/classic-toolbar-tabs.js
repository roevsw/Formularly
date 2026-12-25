/**
 * classic-style tabbed expression bar.
 *
 * Seven ready-made tabs (Algebra, Derivs, Statistics, Matrices, Sets, Trig,
 * Geometry) each carry a row of expression pictures and, where useful, a
 * small bar of one-click expressions. Two further tabs are user-filled and
 * persisted in browser storage. Choosing any picture inserts its AST at the
 * editor caret; nothing is inserted before a picture is chosen.
 */
import * as A from '../core/ast.js';
import { parseLatex, toLatex } from '../core/latex.js';
import { insertSmallBarItem as insertSymbolSmallBarItem } from './classic-toolbar-symbols.js';

export const CUSTOM_TAB_COUNT = 2;
export const CUSTOM_TAB_STORAGE_KEY = 'eqe.classicTabs';
export const CUSTOM_TAB_DEFAULT_NAMES = ['Fill 1', 'Fill 2'];

const expression = (id, name, latex, extra = {}) => ({
  id,
  kind: 'expression',
  name,
  label: extra.label || name,
  latex,
  ...(extra.description ? { description: extra.description } : {}),
});

const smallExpression = (id, label, latex) => expression(id, label, latex, { label, description: label });

const trigSmallBar = [
  ({ ...smallExpression('trig-sm-theta', 'θ', '\\theta'), char: 'θ' }),
  ({ ...smallExpression('trig-sm-phi', 'φ', '\\varphi'), char: 'φ' }),
  ({ ...smallExpression('trig-sm-half', '½', '\\frac{1}{2}'), char: '½' }),
  smallExpression('trig-sm-e-theta', 'e^θ', 'e^{\\theta}'),
  smallExpression('trig-sm-sqrt2', '√2', '\\sqrt{2}'),
  ({ ...smallExpression('trig-sm-pi', 'π', '\\pi'), char: 'π' }),
  smallExpression('trig-sm-pi2', 'π/2', '\\frac{\\pi}{2}'),
  smallExpression('trig-sm-pi3', 'π/3', '\\frac{\\pi}{3}'),
  smallExpression('trig-sm-pi4', 'π/4', '\\frac{\\pi}{4}'),
  smallExpression('trig-sm-pi6', 'π/6', '\\frac{\\pi}{6}'),
  smallExpression('trig-sm-90', '90°', '90^{\\circ}'),
  smallExpression('trig-sm-60', '60°', '60^{\\circ}'),
];

export const BUILTIN_EXPRESSION_TABS = [
  {
    id: 'algebra',
    name: 'Algebra',
    smallBar: [
      smallExpression('alg-sm-x', 'x', 'x'),
      smallExpression('alg-sm-y', 'y', 'y'),
      smallExpression('alg-sm-eq', '=', '='),
      smallExpression('alg-sm-pm', '±', '\\pm'),
      smallExpression('alg-sm-frac', 'a/b', '\\frac{a}{b}'),
      smallExpression('alg-sm-square', 'x²', 'x^{2}'),
      smallExpression('alg-sm-power', 'xⁿ', 'x^{n}'),
      smallExpression('alg-sm-sqrt', '√x', '\\sqrt{x}'),
    ],
    expressions: [
      expression('algebra-quadratic', 'Quadratic formula', 'x=\\frac{-b\\pm\\sqrt{b^{2}-4ac}}{2a}'),
      expression('algebra-difference-squares', 'Difference of squares', 'a^{2}-b^{2}=(a-b)(a+b)'),
      expression('algebra-perfect-square', 'Perfect square', '(a\\pm b)^{2}=a^{2}\\pm2ab+b^{2}'),
      expression('algebra-binomial-theorem', 'Binomial theorem', '(x+a)^{n}=\\sum_{k=0}^{n}\\binom{n}{k}x^{n-k}a^{k}'),
      expression('algebra-quotient-power', 'Quotient of powers', '\\frac{a^{m}}{a^{n}}=a^{m-n}'),
      expression('algebra-log-product', 'Logarithm of a product', '\\log_{b}(xy)=\\log_{b}x+\\log_{b}y'),
      expression('algebra-slope', 'Slope', 'm=\\frac{y_{2}-y_{1}}{x_{2}-x_{1}}'),
      expression('algebra-distance', 'Distance formula', 'd=\\sqrt{(x_{2}-x_{1})^{2}+(y_{2}-y_{1})^{2}}'),
      expression('algebra-absolute-inequality', 'Absolute value inequality', '|x-a|<b\\iff a-b<x<a+b'),
    ],
  },
  {
    id: 'derivs',
    name: 'Derivs',
    smallBar: [
      smallExpression('der-sm-ddx', 'd/dx', '\\frac{d}{dx}'),
      smallExpression('der-sm-pdx', '∂/∂x', '\\frac{\\partial}{\\partial x}'),
      smallExpression('der-sm-dydx', 'dy/dx', '\\frac{dy}{dx}'),
      smallExpression('der-sm-d2ydx2', 'd²y/dx²', '\\frac{d^{2}y}{dx^{2}}'),
      smallExpression('der-sm-fprime', 'f′(x)', "f'(x)"),
      smallExpression('der-sm-dx', 'Δx', '\\Delta x'),
      smallExpression('der-sm-dy', 'Δy', '\\Delta y'),
      smallExpression('der-sm-int', '∫', '\\int'),
    ],
    expressions: [
      expression('derivs-definition', 'Derivative definition', "f'(x)=\\lim_{h\\to0}\\frac{f(x+h)-f(x)}{h}"),
      expression('derivs-power-rule', 'Power rule', '\\frac{d}{dx}x^{n}=nx^{n-1}'),
      expression('derivs-product-rule', 'Product rule', '\\frac{d}{dx}(uv)=u\\frac{dv}{dx}+v\\frac{du}{dx}'),
      expression('derivs-quotient-rule', 'Quotient rule', '\\frac{d}{dx}\\left(\\frac{u}{v}\\right)=\\frac{v\\frac{du}{dx}-u\\frac{dv}{dx}}{v^{2}}'),
      expression('derivs-chain-rule', 'Chain rule', '\\frac{dy}{dx}=\\frac{dy}{du}\\frac{du}{dx}'),
      expression('derivs-partial', 'Partial derivative', '\\frac{\\partial f}{\\partial x}=\\lim_{h\\to0}\\frac{f(x+h,y)-f(x,y)}{h}'),
      expression('derivs-second', 'Second derivative', '\\frac{d^{2}y}{dx^{2}}=\\frac{d}{dx}\\left(\\frac{dy}{dx}\\right)'),
      expression('derivs-total-differential', 'Total differential', 'df=\\frac{\\partial f}{\\partial x}dx+\\frac{\\partial f}{\\partial y}dy'),
      expression('derivs-integration-by-parts', 'Integration by parts', '\\int u\\,dv=uv-\\int v\\,du'),
      expression('derivs-fundamental-theorem', 'Fundamental theorem', "\\int_{a}^{b}f'(x)\\,dx=f(b)-f(a)"),
    ],
  },
  {
    id: 'statistics',
    name: 'Statistics',
    smallBar: [
      smallExpression('stat-sm-xbar', 'x̄', '\\bar{x}'),
      smallExpression('stat-sm-mu', 'μ', '\\mu'),
      smallExpression('stat-sm-sigma', 'σ', '\\sigma'),
      smallExpression('stat-sm-sigma2', 'σ²', '\\sigma^{2}'),
      smallExpression('stat-sm-s', 's', 's'),
      smallExpression('stat-sm-s2', 's²', 's^{2}'),
      smallExpression('stat-sm-n', 'n', 'n'),
      smallExpression('stat-sm-sumx', '∑x', '\\sum x'),
    ],
    expressions: [
      expression('statistics-mean', 'Sample mean', '\\bar{x}=\\frac{1}{n}\\sum_{i=1}^{n}x_{i}'),
      expression('statistics-population-mean', 'Population mean', '\\mu=\\frac{\\sum x_{i}}{N}'),
      expression('statistics-sample-stddev', 'Sample standard deviation', 's=\\sqrt{\\frac{1}{n-1}\\sum_{i=1}^{n}(x_{i}-\\bar{x})^{2}}'),
      expression('statistics-population-stddev', 'Population standard deviation', '\\sigma=\\sqrt{\\frac{1}{N}\\sum_{i=1}^{N}(x_{i}-\\mu)^{2}}'),
      expression('statistics-sample-variance', 'Sample variance', 's^{2}=\\frac{1}{n-1}\\sum_{i=1}^{n}(x_{i}-\\bar{x})^{2}'),
      expression('statistics-z-score', 'z-score', 'z=\\frac{x-\\mu}{\\sigma}'),
      expression('statistics-binomial', 'Binomial probability', 'P(X=k)=\\binom{n}{k}p^{k}(1-p)^{n-k}'),
      expression('statistics-normal', 'Normal density', 'f(x)=\\frac{1}{\\sigma\\sqrt{2\\pi}}e^{-\\frac{(x-\\mu)^{2}}{2\\sigma^{2}}}'),
      expression('statistics-covariance', 'Covariance', '\\operatorname{cov}(X,Y)=E[(X-\\mu_{X})(Y-\\mu_{Y})]'),
      expression('statistics-correlation', 'Correlation coefficient', 'r=\\frac{\\sum(x_{i}-\\bar{x})(y_{i}-\\bar{y})}{\\sqrt{\\sum(x_{i}-\\bar{x})^{2}\\sum(y_{i}-\\bar{y})^{2}}}'),
    ],
  },
  {
    id: 'matrices',
    name: 'Matrices',
    smallBar: [
      smallExpression('mat-sm-paren', '( )', '\\left(\\right)'),
      smallExpression('mat-sm-bracket', '[ ]', '\\left[\\right]'),
      smallExpression('mat-sm-det', 'det', '\\det'),
      smallExpression('mat-sm-inv', 'A⁻¹', 'A^{-1}'),
      smallExpression('mat-sm-transpose', 'Aᵀ', 'A^{T}'),
      smallExpression('mat-sm-2x2', '2×2', '\\begin{pmatrix}a & b\\\\ c & d\\end{pmatrix}'),
      smallExpression('mat-sm-3x3', '3×3', '\\begin{pmatrix}a & b & c\\\\ d & e & f\\\\ g & h & i\\end{pmatrix}'),
      smallExpression('mat-sm-identity', 'I', 'I_{n}'),
    ],
    expressions: [
      expression('matrices-2x2', '2×2 matrix', '\\begin{pmatrix}a & b\\\\ c & d\\end{pmatrix}'),
      expression('matrices-3x3', '3×3 matrix', '\\begin{pmatrix}a & b & c\\\\ d & e & f\\\\ g & h & i\\end{pmatrix}'),
      expression('matrices-determinant', '2×2 determinant', '\\begin{vmatrix}a & b\\\\ c & d\\end{vmatrix}'),
      expression('matrices-inverse', 'Inverse of a 2×2 matrix', 'A^{-1}=\\frac{1}{ad-bc}\\begin{pmatrix}d & -b\\\\ -c & a\\end{pmatrix}'),
      expression('matrices-product', 'Matrix product entry', '(AB)_{ij}=\\sum_{k=1}^{n}a_{ik}b_{kj}'),
      expression('matrices-transpose', 'Transpose entry', '(A^{T})_{ij}=A_{ji}'),
      expression('matrices-column', 'Column vector', '\\mathbf{v}=\\begin{pmatrix}v_{1}\\\\ v_{2}\\\\ \\vdots\\\\ v_{n}\\end{pmatrix}'),
      expression('matrices-rotation', 'Rotation matrix', 'R_{\\theta}=\\begin{pmatrix}\\cos\\theta & -\\sin\\theta\\\\ \\sin\\theta & \\cos\\theta\\end{pmatrix}'),
      expression('matrices-identity', 'Identity matrix', 'I_{n}=\\begin{pmatrix}1 & 0 & \\cdots & 0\\\\ 0 & 1 & \\cdots & 0\\\\ \\vdots & \\vdots & \\ddots & \\vdots\\\\ 0 & 0 & \\cdots & 1\\end{pmatrix}'),
    ],
  },
  {
    id: 'sets',
    name: 'Sets',
    smallBar: [
      smallExpression('set-sm-in', '∈', '\\in'),
      smallExpression('set-sm-notin', '∉', '\\notin'),
      smallExpression('set-sm-subset', '⊂', '\\subset'),
      smallExpression('set-sm-subseteq', '⊆', '\\subseteq'),
      smallExpression('set-sm-cup', '∪', '\\cup'),
      smallExpression('set-sm-cap', '∩', '\\cap'),
      smallExpression('set-sm-empty', '∅', '\\emptyset'),
      smallExpression('set-sm-r', 'ℝ', '\\mathbb{R}'),
    ],
    expressions: [
      expression('sets-builder', 'Set-builder notation', '\\{x\\in A\\mid P(x)\\}'),
      expression('sets-de-morgan', 'De Morgan law', '(A\\cup B)^{c}=A^{c}\\cap B^{c}'),
      expression('sets-cartesian', 'Cartesian product', 'A\\times B=\\{(a,b)\\mid a\\in A,\\ b\\in B\\}'),
      expression('sets-subset-definition', 'Subset definition', 'A\\subseteq B\\iff\\forall x\\,(x\\in A\\Rightarrow x\\in B)'),
      expression('sets-difference', 'Set difference', 'A\\setminus B=\\{x\\mid x\\in A\\ \\text{and}\\ x\\notin B\\}'),
      expression('sets-power-set', 'Power set', '\\mathcal{P}(A)=\\{S\\mid S\\subseteq A\\}'),
      expression('sets-cardinality', 'Inclusion-exclusion', '|A\\cup B|=|A|+|B|-|A\\cap B|'),
      expression('sets-interval', 'Half-open interval', '[a,b)=\\{x\\in\\mathbb{R}\\mid a\\le x<b\\}'),
      expression('sets-complement', 'Complement', 'A^{c}=\\{x\\in U\\mid x\\notin A\\}'),
    ],
  },
  {
    id: 'trig',
    name: 'Trig',
    smallBar: trigSmallBar,
    expressions: [
      expression('trig-cos-inverse', 'cos⁻¹θ', '\\cos^{-1}\\theta'),
      expression('trig-sin-inverse', 'sin⁻¹θ', '\\sin^{-1}\\theta'),
      expression('trig-arcsin', 'arcsin θ', '\\arcsin\\theta'),
      expression('trig-e-iota-theta', 'e^{iθ}', 'e^{i\\theta}', { label: 'e^{iθ}' }),
      expression('trig-opposite-hypotenuse', 'Opposite/Hypotenuse', '\\frac{\\text{Opposite}}{\\text{Hypotenuse}}'),
      expression('trig-cofunction', '(π/2 − θ)', '\\left(\\frac{\\pi}{2}-\\theta\\right)'),
    ],
  },
  {
    id: 'geometry',
    name: 'Geometry',
    smallBar: [
      smallExpression('geo-sm-pi', 'π', '\\pi'),
      smallExpression('geo-sm-r', 'r', 'r'),
      smallExpression('geo-sm-d', 'd', 'd'),
      smallExpression('geo-sm-angle', '∠', '\\angle'),
      smallExpression('geo-sm-theta', 'θ', '\\theta'),
      smallExpression('geo-sm-sqrt', '√', '\\sqrt{}'),
      smallExpression('geo-sm-pythagoras', 'a²+b²', 'a^{2}+b^{2}'),
      smallExpression('geo-sm-circle', 'A=πr²', 'A=\\pi r^{2}'),
    ],
    expressions: [
      expression('geometry-circle-area', 'Area of a circle', 'A=\\pi r^{2}'),
      expression('geometry-circumference', 'Circumference', 'C=2\\pi r'),
      expression('geometry-triangle-area', 'Area of a triangle', 'A=\\frac{1}{2}bh'),
      expression('geometry-pythagoras', 'Pythagorean theorem', 'a^{2}+b^{2}=c^{2}'),
      expression('geometry-distance', 'Distance formula', 'd=\\sqrt{(x_{2}-x_{1})^{2}+(y_{2}-y_{1})^{2}}'),
      expression('geometry-sphere-volume', 'Volume of a sphere', 'V=\\frac{4}{3}\\pi r^{3}'),
      expression('geometry-sphere-area', 'Surface area of a sphere', 'S=4\\pi r^{2}'),
      expression('geometry-cylinder-volume', 'Volume of a cylinder', 'V=\\pi r^{2}h'),
      expression('geometry-law-of-cosines', 'Law of cosines', 'c^{2}=a^{2}+b^{2}-2ab\\cos C'),
      expression('geometry-law-of-sines', 'Law of sines', '\\frac{a}{\\sin A}=\\frac{b}{\\sin B}=\\frac{c}{\\sin C}'),
      expression('geometry-trapezoid-area', 'Area of a trapezoid', 'A=\\frac{1}{2}(a+b)h'),
    ],
  },
];

export function defaultCustomTabs() {
  return CUSTOM_TAB_DEFAULT_NAMES.map(name => ({ name, expressions: [] }));
}

function defaultCustomTabObjects() {
  return CUSTOM_TAB_DEFAULT_NAMES.map((name, index) => ({
    id: `fill-${index + 1}`,
    name,
    custom: true,
    customIndex: index,
    smallBar: [],
    expressions: [],
  }));
}

export const EXPRESSION_TABS = [...BUILTIN_EXPRESSION_TABS, ...defaultCustomTabObjects()];

// Contract aliases for the shared toolbar shell: built-in tabs rendered from
// data, while the two user-fillable tabs come from the user tab store.
export const TABBED_BARS = BUILTIN_EXPRESSION_TABS;
export const USER_TAB_IDS = ['fill-1', 'fill-2'];

// ---------------------------------------------------------------------------
// Expression AST and insertion helpers
// ---------------------------------------------------------------------------
export function expressionToNodes(expression) {
  if (!expression || typeof expression !== 'object') throw new Error('No expression was chosen.');
  if (Array.isArray(expression.ast)) {
    if (!expression.ast.length) throw new Error('The chosen expression is empty.');
    return A.clone(expression.ast).map(A.normalizeNode);
  }
  if (expression.ast && expression.ast.type === 'math' && Array.isArray(expression.ast.children)) {
    if (!expression.ast.children.length) throw new Error('The chosen expression is empty.');
    return A.clone(expression.ast.children).map(A.normalizeNode);
  }
  const latex = typeof expression.latex === 'string' ? expression.latex.trim() : '';
  if (!latex) throw new Error('The chosen expression is empty.');
  const parsed = parseLatex(latex);
  if (parsed.warnings?.length) throw new Error(`The expression could not be read: ${parsed.warnings.join('; ')}`);
  if (!parsed.doc.children.length) throw new Error('The chosen expression is empty.');
  return parsed.doc.children;
}

export function expressionToLatex(expression) {
  if (expression && typeof expression.latex === 'string' && expression.latex.trim()) return expression.latex;
  return toLatex(A.createMath(expressionToNodes(expression)));
}

/** Renderer-ready document for an expression picture. */
export function expressionToDoc(expression) {
  return A.createMath(expressionToNodes(expression));
}

/** Insert a chosen ready-made expression at the editor caret. */
export function insertExpression(editor, expression) {
  if (!editor || typeof editor.insertNodes !== 'function') throw new Error('The equation editor is not available.');
  const nodes = expressionToNodes(expression);
  editor.insertNodes(nodes);
  return nodes;
}

/** Insert a small-bar entry belonging to an expression tab. */
export function insertTabSmallBarItem(editor, item) {
  if (!item || typeof item !== 'object') throw new Error('No small-bar item was chosen.');
  if (item.kind === 'expression') return insertExpression(editor, item);
  return insertSymbolSmallBarItem(editor, item);
}

/** Capture the current equation as an expression record for a custom tab. */
export function expressionFromEditor(editor, name = '') {
  if (!editor || !editor.doc || !Array.isArray(editor.doc.children)) throw new Error('The equation editor is not available.');
  if (!editor.doc.children.length) throw new Error('The equation is empty; nothing can be saved.');
  const latex = typeof editor.getLatex === 'function' ? editor.getLatex() : toLatex(editor.doc);
  const trimmed = typeof name === 'string' ? name.trim() : '';
  const fallback = latex.length > 24 ? `${latex.slice(0, 23)}…` : latex;
  return {
    name: trimmed || fallback || 'Expression',
    label: trimmed || fallback || 'Expression',
    latex,
    ast: A.clone(editor.doc.children),
  };
}

// ---------------------------------------------------------------------------
// User-filled custom tabs
// ---------------------------------------------------------------------------
export function defaultStorage() {
  try {
    return typeof globalThis !== 'undefined' && globalThis.localStorage ? globalThis.localStorage : null;
  } catch {
    return null;
  }
}

function normalizeStoredExpression(raw, tabIndex, position) {
  if (!raw || typeof raw !== 'object') return null;
  const latex = typeof raw.latex === 'string' ? raw.latex.trim() : '';
  let ast = null;
  if (Array.isArray(raw.ast)) ast = A.clone(raw.ast);
  else if (raw.ast && raw.ast.type === 'math' && Array.isArray(raw.ast.children)) ast = A.clone(raw.ast.children);
  if (!latex && !ast) return null;
  const name = typeof raw.name === 'string' && raw.name.trim() ? raw.name.trim() : `Expression ${position + 1}`;
  const label = typeof raw.label === 'string' && raw.label.trim() ? raw.label.trim() : name;
  const id = typeof raw.id === 'string' && raw.id.trim() ? raw.id.trim() : `custom-${tabIndex + 1}-${position + 1}`;
  return {
    id,
    kind: 'expression',
    name,
    label,
    latex,
    ...(ast && ast.length ? { ast } : {}),
  };
}

/** Parse stored custom tab data, reporting anything that could not be read. */
export function parseCustomTabs(raw) {
  const base = defaultCustomTabs();
  if (raw == null || raw === '') return { tabs: base, error: null };
  let data = raw;
  if (typeof raw === 'string') {
    try { data = JSON.parse(raw); }
    catch (error) { return { tabs: base, error: `Saved tab expressions could not be read: ${error?.message || error}` }; }
  }
  const list = Array.isArray(data) ? data : (data && Array.isArray(data.tabs) ? data.tabs : null);
  if (!list) return { tabs: base, error: 'Saved tab expressions have an unrecognised format.' };
  const errors = [];
  if (list.length > CUSTOM_TAB_COUNT) errors.push(`Only ${CUSTOM_TAB_COUNT} custom tabs are kept.`);
  const tabs = base.map((fallback, index) => {
    const source = list[index];
    if (source == null) return fallback;
    if (typeof source !== 'object' || Array.isArray(source)) {
      errors.push(`Tab ${index + 1} could not be read.`);
      return fallback;
    }
    const name = typeof source.name === 'string' && source.name.trim() ? source.name.trim() : fallback.name;
    const sourceExpressions = Array.isArray(source.expressions) ? source.expressions : [];
    const expressions = [];
    sourceExpressions.forEach((entry, position) => {
      const expr = normalizeStoredExpression(entry, index, position);
      if (expr) expressions.push(expr);
      else errors.push(`An expression in tab ${index + 1} could not be read.`);
    });
    return { name, expressions };
  });
  return { tabs, error: errors.length ? errors.join(' ') : null };
}

export function serializeCustomTabs(tabs) {
  return {
    version: 1,
    tabs: (Array.isArray(tabs) ? tabs : []).slice(0, CUSTOM_TAB_COUNT).map((tab, index) => ({
      name: typeof tab?.name === 'string' && tab.name.trim() ? tab.name.trim() : CUSTOM_TAB_DEFAULT_NAMES[index],
      expressions: (Array.isArray(tab?.expressions) ? tab.expressions : []).map(entry => ({
        id: typeof entry?.id === 'string' ? entry.id : '',
        name: typeof entry?.name === 'string' ? entry.name : '',
        ...(typeof entry?.label === 'string' && entry.label !== entry.name ? { label: entry.label } : {}),
        latex: typeof entry?.latex === 'string' ? entry.latex : '',
        ...(Array.isArray(entry?.ast) && entry.ast.length ? { ast: A.clone(entry.ast) } : {}),
      })),
    })),
  };
}

export function loadCustomTabs(storage = defaultStorage(), key = CUSTOM_TAB_STORAGE_KEY) {
  if (!storage || typeof storage.getItem !== 'function') {
    return { tabs: defaultCustomTabs(), error: 'Browser storage is not available, so saved tab expressions could not be loaded.' };
  }
  let raw;
  try { raw = storage.getItem(key); }
  catch (error) { return { tabs: defaultCustomTabs(), error: `Saved tab expressions could not be loaded: ${error?.message || error}` }; }
  return parseCustomTabs(raw);
}

function prepareExpressionInput(input, existingCount) {
  if (typeof input === 'string') input = { latex: input };
  if (!input || typeof input !== 'object') return { ok: false, error: 'No expression was given.' };
  let latex = typeof input.latex === 'string' ? input.latex.trim() : '';
  let ast = null;
  if (Array.isArray(input.ast)) {
    ast = A.clone(input.ast).map(A.normalizeNode);
  } else if (input.ast && input.ast.type === 'math' && Array.isArray(input.ast.children)) {
    ast = A.clone(input.ast.children).map(A.normalizeNode);
  }
  if (ast) {
    if (!ast.length) return { ok: false, error: 'The expression is empty.' };
    const checked = A.validateAst(A.createMath(ast));
    if (!checked.ok) return { ok: false, error: `The equation could not be saved: ${checked.errors.join('; ')}` };
    if (!latex) latex = toLatex(A.createMath(ast));
  } else {
    if (!latex) return { ok: false, error: 'The expression is empty.' };
    const parsed = parseLatex(latex);
    if (parsed.warnings?.length) return { ok: false, error: `The expression could not be read: ${parsed.warnings.join('; ')}` };
    if (!parsed.doc.children.length) return { ok: false, error: 'The expression is empty.' };
  }
  const name = typeof input.name === 'string' && input.name.trim() ? input.name.trim() : `Expression ${existingCount + 1}`;
  const label = typeof input.label === 'string' && input.label.trim() ? input.label.trim() : name;
  const id = typeof input.id === 'string' && input.id.trim() ? input.id.trim() : null;
  return { ok: true, value: { id, name, label, latex, ...(ast ? { ast } : {}) } };
}

let customIdCounter = 0;
function freshExpressionId(tab) {
  let id;
  do {
    customIdCounter += 1;
    id = `expr-${Date.now().toString(36)}-${customIdCounter.toString(36)}`;
  } while (tab.expressions.some(entry => entry.id === id));
  return id;
}

const cloneCustomTabs = tabs => (Array.isArray(tabs) ? tabs : defaultCustomTabs()).map(tab => ({
  name: tab?.name || '',
  expressions: (Array.isArray(tab?.expressions) ? tab.expressions : []).map(entry => ({ ...entry, ...(entry.ast ? { ast: A.clone(entry.ast) } : {}) })),
}));

/**
 * Persistent store for the two user-filled tabs. Every operation reports
 * `{ ok, error, tabs }`; failures in browser storage are returned, not hidden.
 */
export function createTabStore(storage = defaultStorage(), key = CUSTOM_TAB_STORAGE_KEY) {
  let current = null;
  let currentError = null;

  const read = () => {
    const loaded = loadCustomTabs(storage, key);
    current = cloneCustomTabs(loaded.tabs);
    currentError = loaded.error;
    return { tabs: cloneCustomTabs(current), error: currentError };
  };
  const ensure = () => { if (current === null) read(); };
  const snapshot = () => cloneCustomTabs(current);

  const write = next => {
    if (!storage || typeof storage.setItem !== 'function') {
      return { ok: false, error: 'Browser storage is not available, so custom tab expressions were not saved.' };
    }
    try {
      storage.setItem(key, JSON.stringify(serializeCustomTabs(next)));
    } catch (error) {
      return { ok: false, error: `Custom tab expressions could not be saved: ${error?.message || error}` };
    }
    return { ok: true };
  };

  const checkTab = tabIndex => (
    Number.isInteger(tabIndex) && tabIndex >= 0 && tabIndex < CUSTOM_TAB_COUNT
      ? null
      : { ok: false, error: `Choose one of the ${CUSTOM_TAB_COUNT} custom tabs.`, tabs: snapshot() }
  );

  const commit = (next, extra = {}) => {
    const saved = write(next);
    if (!saved.ok) return { ok: false, error: saved.error, tabs: snapshot() };
    current = next;
    currentError = null;
    return { ok: true, error: null, tabs: snapshot(), ...extra };
  };

  const api = {
    key,
    load: () => read(),
    getTabs: () => { ensure(); return { tabs: snapshot(), error: currentError }; },
    addExpression(tabIndex, input) {
      ensure();
      const bad = checkTab(tabIndex); if (bad) return bad;
      const prepared = prepareExpressionInput(input, current[tabIndex].expressions.length);
      if (!prepared.ok) return { ok: false, error: prepared.error, tabs: snapshot() };
      const next = snapshot();
      const tab = next[tabIndex];
      const value = prepared.value;
      if (value.id) {
        if (tab.expressions.some(entry => entry.id === value.id)) {
          return { ok: false, error: 'An expression with that identifier already exists in this tab.', tabs: snapshot() };
        }
      } else {
        value.id = freshExpressionId(tab);
      }
      tab.expressions.push(value);
      return commit(next, { expression: { ...value, ...(value.ast ? { ast: A.clone(value.ast) } : {}) } });
    },
    addExpressionFromEditor(tabIndex, editor, name = '') {
      let captured;
      try { captured = expressionFromEditor(editor, name); }
      catch (error) { ensure(); return { ok: false, error: error?.message || String(error), tabs: snapshot() }; }
      return api.addExpression(tabIndex, captured);
    },
    removeExpression(tabIndex, expressionId) {
      ensure();
      const bad = checkTab(tabIndex); if (bad) return bad;
      const next = snapshot();
      const tab = next[tabIndex];
      const position = tab.expressions.findIndex(entry => entry.id === expressionId);
      if (position < 0) return { ok: false, error: 'That expression is not in this tab.', tabs: snapshot() };
      tab.expressions.splice(position, 1);
      return commit(next);
    },
    renameTab(tabIndex, name) {
      ensure();
      const bad = checkTab(tabIndex); if (bad) return bad;
      const trimmed = typeof name === 'string' ? name.trim() : '';
      if (!trimmed) return { ok: false, error: 'A tab name cannot be empty.', tabs: snapshot() };
      const next = snapshot();
      next[tabIndex].name = trimmed;
      return commit(next);
    },
    clearTab(tabIndex) {
      ensure();
      const bad = checkTab(tabIndex); if (bad) return bad;
      const next = snapshot();
      next[tabIndex].expressions = [];
      return commit(next);
    },
  };
  return api;
}

/** Built-in tabs followed by the two stored custom tabs. */
export function createExpressionTabs(store = createTabStore()) {
  const loaded = store.load();
  const customTabs = loaded.tabs.map((tab, index) => ({
    id: `fill-${index + 1}`,
    name: tab.name || CUSTOM_TAB_DEFAULT_NAMES[index],
    custom: true,
    customIndex: index,
    smallBar: [],
    expressions: (tab.expressions || []).map(entry => ({ ...entry, kind: 'expression' })),
  }));
  return { tabs: [...BUILTIN_EXPRESSION_TABS, ...customTabs], error: loaded.error };
}

function fillTabIndex(tabId) {
  if (typeof tabId === 'number' && Number.isInteger(tabId)) return tabId >= 0 && tabId < CUSTOM_TAB_COUNT ? tabId : -1;
  const text = String(tabId ?? '');
  const match = /^(?:fill|custom)-([12])$/.exec(text);
  return match ? Number(match[1]) - 1 : -1;
}

/**
 * Store adapter for the toolbar shell: two user-fillable tabs named Fill 1 and
 * Fill 2, addressed by tab id, with boolean add and remove results.
 */
export function createUserTabStore(storage = defaultStorage(), key = CUSTOM_TAB_STORAGE_KEY) {
  const inner = createTabStore(storage, key);
  let lastError = null;
  return {
    getTabs() {
      const loaded = inner.load();
      lastError = loaded.error || null;
      return loaded.tabs.map((tab, index) => ({
        id: USER_TAB_IDS[index],
        name: tab.name || CUSTOM_TAB_DEFAULT_NAMES[index],
        user: true,
        expressions: tab.expressions.map(entry => ({ ...entry, ...(entry.ast ? { ast: A.clone(entry.ast) } : {}) })),
      }));
    },
    getError() { return lastError; },
    addExpression(tabId, entry) {
      const index = fillTabIndex(tabId);
      if (index < 0) { lastError = 'That tab cannot hold expressions.'; return false; }
      const result = inner.addExpression(index, entry);
      lastError = result.ok ? null : result.error;
      return result.ok === true;
    },
    removeExpression(tabId, position) {
      const index = fillTabIndex(tabId);
      if (index < 0 || !Number.isInteger(position) || position < 0) return false;
      const loaded = inner.load();
      const entry = loaded.tabs[index]?.expressions?.[position];
      if (!entry) return false;
      const result = inner.removeExpression(index, entry.id);
      lastError = result.ok ? null : result.error;
      return result.ok === true;
    },
  };
}

export default {
  CUSTOM_TAB_COUNT,
  CUSTOM_TAB_STORAGE_KEY,
  CUSTOM_TAB_DEFAULT_NAMES,
  BUILTIN_EXPRESSION_TABS,
  EXPRESSION_TABS,
  TABBED_BARS,
  USER_TAB_IDS,
  defaultCustomTabs,
  defaultStorage,
  parseCustomTabs,
  serializeCustomTabs,
  loadCustomTabs,
  createTabStore,
  createUserTabStore,
  createExpressionTabs,
  expressionFromEditor,
  expressionToNodes,
  expressionToLatex,
  expressionToDoc,
  insertExpression,
  insertTabSmallBarItem,
};

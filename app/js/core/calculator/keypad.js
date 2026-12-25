/**
 * Scientific calculator keypad definition.
 *
 * The keypad is pure data plus lookup helpers: pages with grid layouts, key
 * definitions with labels, accessible names, shortcuts, insertion strings and
 * actions. `keypad-component.js` renders it and `keyboard.js` maps physical
 * keyboards onto the same key ids, so pointer, touch and keyboard activation
 * always produce the same operation.
 *
 * Key kinds drive styling (`digit`, `operator`, `function`, `constant`,
 * `variable`, `memory`, `action`, `mode`). A key carries exactly one of:
 *   - `insert` (+ optional `latex`): text inserted into the calculator entry;
 *   - `action`: a calculator command such as `evaluate`, `delete`, `memoryAdd`;
 *   - `modeId`: a mode switch, either cycling/toggling the current mode or
 *     setting it to `modeValue`.
 */

import { modeActionLabel, modeShortLabel } from './modes.js';

export const KEYPAD_VERSION = 1;

function makeKey(definition) {
  const shortcuts = Object.freeze([...(definition.shortcuts || [])]);
  return Object.freeze({ ...definition, shortcuts });
}

function makePage(id, title, columns, rows, description = '') {
  const frozenRows = rows.map(row => Object.freeze(row.map(cell => {
    if (typeof cell === 'string') return Object.freeze({ id: cell, span: 1 });
    return Object.freeze({ id: cell.id, span: cell.span || 1 });
  })));
  return Object.freeze({ id, title, columns, description, rows: Object.freeze(frozenRows) });
}

const KEYS = [
  // -------------------------------------------------------------------------
  // Mode bar
  // -------------------------------------------------------------------------
  makeKey({ id: 'mode-angle', kind: 'mode', group: 'modes', label: 'DEG', ariaLabel: 'Angle unit', modeId: 'angleUnit', action: 'cycleMode', shortcuts: ['Alt+a'] }),
  makeKey({ id: 'mode-result', kind: 'mode', group: 'modes', label: 'EXACT', ariaLabel: 'Result mode', modeId: 'resultMode', action: 'cycleMode', shortcuts: ['Alt+e'] }),
  makeKey({ id: 'mode-format', kind: 'mode', group: 'modes', label: 'NORMAL', ariaLabel: 'Number format', modeId: 'numberFormat', action: 'cycleMode', shortcuts: ['Alt+n'] }),
  makeKey({ id: 'mode-complex', kind: 'mode', group: 'modes', label: 'REAL', ariaLabel: 'Complex numbers', modeId: 'complexMode', action: 'toggleMode', shortcuts: ['Alt+i'] }),
  makeKey({ id: 'mode-complex-format', kind: 'mode', group: 'modes', label: 'RECT', ariaLabel: 'Complex format', modeId: 'complexFormat', action: 'cycleMode', shortcuts: ['Alt+h'] }),
  makeKey({ id: 'mode-base', kind: 'mode', group: 'modes', label: 'DEC', ariaLabel: 'Number base', modeId: 'baseMode', action: 'cycleMode', shortcuts: ['Alt+b'] }),
  makeKey({ id: 'mode-precision', kind: 'mode', group: 'modes', label: '12 DIG', ariaLabel: 'Precision', modeId: 'precision', action: 'cycleMode', shortcuts: ['Alt+p'] }),
  makeKey({ id: 'mode-word-size', kind: 'mode', group: 'modes', label: '32-BIT', ariaLabel: 'Word size', modeId: 'wordSize', action: 'cycleMode', shortcuts: ['Alt+w'] }),

  // -------------------------------------------------------------------------
  // Memory, variables, constants
  // -------------------------------------------------------------------------
  makeKey({ id: 'mem-mc', kind: 'memory', group: 'memory', label: 'MC', ariaLabel: 'Memory clear', action: 'memoryClear', shortcuts: ['Mod+Alt+c'] }),
  makeKey({ id: 'mem-mr', kind: 'memory', group: 'memory', label: 'MR', ariaLabel: 'Memory recall', action: 'memoryRecall', shortcuts: ['Mod+Alt+r'] }),
  makeKey({ id: 'mem-mplus', kind: 'memory', group: 'memory', label: 'M+', ariaLabel: 'Memory add', action: 'memoryAdd', shortcuts: ['Mod+Alt+a'] }),
  makeKey({ id: 'mem-mminus', kind: 'memory', group: 'memory', label: 'M−', ariaLabel: 'Memory subtract', action: 'memorySubtract', shortcuts: ['Mod+Alt+s'] }),
  makeKey({ id: 'mem-ms', kind: 'memory', group: 'memory', label: 'MS', ariaLabel: 'Memory store', action: 'memoryStore', shortcuts: ['Mod+Alt+t'] }),
  makeKey({ id: 'var-ans', kind: 'variable', group: 'variables', label: 'Ans', ariaLabel: 'Previous answer', insert: 'Ans', latex: '\\mathrm{Ans}', shortcuts: ['a'] }),
  makeKey({ id: 'var-x', kind: 'variable', group: 'variables', label: 'x', ariaLabel: 'Variable x', insert: 'x', latex: 'x', shortcuts: ['x'] }),
  makeKey({ id: 'var-y', kind: 'variable', group: 'variables', label: 'y', ariaLabel: 'Variable y', insert: 'y', latex: 'y', shortcuts: ['y'] }),
  makeKey({ id: 'var-z', kind: 'variable', group: 'variables', label: 'z', ariaLabel: 'Variable z', insert: 'z', latex: 'z', shortcuts: ['z'] }),

  makeKey({ id: 'const-pi', kind: 'constant', group: 'constants', label: 'π', ariaLabel: 'Pi', insert: 'pi', latex: '\\pi', shortcuts: ['p'] }),
  makeKey({ id: 'const-e', kind: 'constant', group: 'constants', label: 'e', ariaLabel: "Euler's number", insert: 'e', latex: 'e', shortcuts: ['e'] }),
  makeKey({ id: 'const-phi', kind: 'constant', group: 'constants', label: 'φ', ariaLabel: 'Golden ratio', insert: 'phi', latex: '\\varphi', shortcuts: ['Shift+p'] }),
  makeKey({ id: 'const-i', kind: 'constant', group: 'complex', label: 'i', ariaLabel: 'Imaginary unit', insert: 'i', latex: 'i', shortcuts: ['i'] }),

  makeKey({ id: 'const-c', kind: 'constant', group: 'physics', label: 'c', ariaLabel: 'Speed of light in vacuum', insert: 'c', latex: 'c', constantId: 'speedOfLight', shortcuts: ['Alt+l'] }),
  makeKey({ id: 'const-g', kind: 'constant', group: 'physics', label: 'g', ariaLabel: 'Standard acceleration of gravity', insert: 'g', latex: 'g', constantId: 'standardGravity', shortcuts: ['Alt+g'] }),
  makeKey({ id: 'const-R', kind: 'constant', group: 'physics', label: 'R', ariaLabel: 'Molar gas constant', insert: 'R', latex: 'R', constantId: 'molarGasConstant', shortcuts: ['Alt+o'] }),
  makeKey({ id: 'const-h', kind: 'constant', group: 'physics', label: 'h', ariaLabel: 'Planck constant', insert: 'h', latex: 'h', constantId: 'planckConstant', shortcuts: ['Alt+k'] }),
  makeKey({ id: 'const-NA', kind: 'constant', group: 'physics', label: 'N_A', ariaLabel: 'Avogadro constant', insert: 'N_A', latex: 'N_{\\mathrm{A}}', constantId: 'avogadroConstant', shortcuts: ['Alt+j'] }),
  makeKey({ id: 'const-kB', kind: 'constant', group: 'physics', label: 'k_B', ariaLabel: 'Boltzmann constant', insert: 'k_B', latex: 'k_{\\mathrm{B}}', constantId: 'boltzmannConstant', shortcuts: ['Alt+u'] }),
  makeKey({ id: 'const-qe', kind: 'constant', group: 'physics', label: 'q_e', ariaLabel: 'Elementary charge', insert: 'q_e', latex: 'q_{\\mathrm{e}}', constantId: 'elementaryCharge', shortcuts: ['Alt+v'] }),
  makeKey({ id: 'const-me', kind: 'constant', group: 'physics', label: 'm_e', ariaLabel: 'Electron mass', insert: 'm_e', latex: 'm_{\\mathrm{e}}', constantId: 'electronMass', shortcuts: ['Alt+x'] }),
  makeKey({ id: 'const-eps0', kind: 'constant', group: 'physics', label: 'ε₀', ariaLabel: 'Vacuum electric permittivity', insert: 'eps0', latex: '\\varepsilon_0', constantId: 'vacuumPermittivity', shortcuts: ['Alt+y'] }),

  // -------------------------------------------------------------------------
  // Trigonometry, logarithms, powers and roots
  // -------------------------------------------------------------------------
  makeKey({ id: 'fn-sin', kind: 'function', group: 'trig', label: 'sin', ariaLabel: 'Sine', insert: 'sin(', latex: '\\sin(', shortcuts: ['s'] }),
  makeKey({ id: 'fn-cos', kind: 'function', group: 'trig', label: 'cos', ariaLabel: 'Cosine', insert: 'cos(', latex: '\\cos(', shortcuts: ['c'] }),
  makeKey({ id: 'fn-tan', kind: 'function', group: 'trig', label: 'tan', ariaLabel: 'Tangent', insert: 'tan(', latex: '\\tan(', shortcuts: ['t'] }),
  makeKey({ id: 'fn-asin', kind: 'function', group: 'trig', label: 'sin⁻¹', ariaLabel: 'Inverse sine', insert: 'asin(', latex: '\\arcsin(', shortcuts: ['Shift+s'] }),
  makeKey({ id: 'fn-acos', kind: 'function', group: 'trig', label: 'cos⁻¹', ariaLabel: 'Inverse cosine', insert: 'acos(', latex: '\\arccos(', shortcuts: ['Shift+c'] }),
  makeKey({ id: 'fn-atan', kind: 'function', group: 'trig', label: 'tan⁻¹', ariaLabel: 'Inverse tangent', insert: 'atan(', latex: '\\arctan(', shortcuts: ['Shift+t'] }),

  makeKey({ id: 'fn-sinh', kind: 'function', group: 'hyperbolic', label: 'sinh', ariaLabel: 'Hyperbolic sine', insert: 'sinh(', latex: '\\sinh(', shortcuts: ['Alt+s'] }),
  makeKey({ id: 'fn-cosh', kind: 'function', group: 'hyperbolic', label: 'cosh', ariaLabel: 'Hyperbolic cosine', insert: 'cosh(', latex: '\\cosh(', shortcuts: ['Alt+c'] }),
  makeKey({ id: 'fn-tanh', kind: 'function', group: 'hyperbolic', label: 'tanh', ariaLabel: 'Hyperbolic tangent', insert: 'tanh(', latex: '\\tanh(', shortcuts: ['Alt+t'] }),
  makeKey({ id: 'fn-asinh', kind: 'function', group: 'hyperbolic', label: 'sinh⁻¹', ariaLabel: 'Inverse hyperbolic sine', insert: 'asinh(', latex: '\\operatorname{arsinh}(', shortcuts: ['Alt+Shift+s'] }),
  makeKey({ id: 'fn-acosh', kind: 'function', group: 'hyperbolic', label: 'cosh⁻¹', ariaLabel: 'Inverse hyperbolic cosine', insert: 'acosh(', latex: '\\operatorname{arcosh}(', shortcuts: ['Alt+Shift+c'] }),
  makeKey({ id: 'fn-atanh', kind: 'function', group: 'hyperbolic', label: 'tanh⁻¹', ariaLabel: 'Inverse hyperbolic tangent', insert: 'atanh(', latex: '\\operatorname{artanh}(', shortcuts: ['Alt+Shift+t'] }),

  makeKey({ id: 'fn-ln', kind: 'function', group: 'logarithms', label: 'ln', ariaLabel: 'Natural logarithm', insert: 'ln(', latex: '\\ln(', shortcuts: ['l'] }),
  makeKey({ id: 'fn-log10', kind: 'function', group: 'logarithms', label: 'log₁₀', ariaLabel: 'Common logarithm (base 10)', insert: 'log10(', latex: '\\log_{10}(', shortcuts: ['g'] }),
  makeKey({ id: 'fn-logbase', kind: 'function', group: 'logarithms', label: 'log_b', ariaLabel: 'Logarithm with custom base', insert: 'logb(', latex: '\\log_{', shortcuts: ['Shift+g'] }),
  makeKey({ id: 'fn-exp', kind: 'function', group: 'logarithms', label: 'eˣ', ariaLabel: 'Exponential function', insert: 'exp(', latex: 'e^{', shortcuts: ['Shift+l'] }),

  makeKey({ id: 'fn-square', kind: 'function', group: 'powers', label: 'x²', ariaLabel: 'Square', insert: '^2', latex: '^{2}', shortcuts: ['q'] }),
  makeKey({ id: 'fn-cube', kind: 'function', group: 'powers', label: 'x³', ariaLabel: 'Cube', insert: '^3', latex: '^{3}', shortcuts: ['Shift+q'] }),
  makeKey({ id: 'fn-power', kind: 'function', group: 'powers', label: 'xʸ', ariaLabel: 'Power', insert: '^', latex: '^{}', shortcuts: ['^'] }),
  makeKey({ id: 'fn-exp10', kind: 'function', group: 'powers', label: '×10ˣ', ariaLabel: 'Times ten to the power', insert: '×10^(', latex: '\\times 10^{', shortcuts: ['Shift+e'] }),
  makeKey({ id: 'fn-pow10', kind: 'function', group: 'powers', label: '10ˣ', ariaLabel: 'Power of ten', insert: '10^(', latex: '10^{', shortcuts: ['Alt+1'] }),
  makeKey({ id: 'fn-reciprocal', kind: 'function', group: 'powers', label: '1/x', ariaLabel: 'Reciprocal', insert: '1/(', latex: '\\frac{1}{', shortcuts: ['u'] }),

  makeKey({ id: 'fn-sqrt', kind: 'function', group: 'roots', label: '√', ariaLabel: 'Square root', insert: 'sqrt(', latex: '\\sqrt{', shortcuts: ['r'] }),
  makeKey({ id: 'fn-cbrt', kind: 'function', group: 'roots', label: '∛', ariaLabel: 'Cube root', insert: 'cbrt(', latex: '\\sqrt[3]{', shortcuts: ['Shift+r'] }),
  makeKey({ id: 'fn-nthroot', kind: 'function', group: 'roots', label: 'ⁿ√', ariaLabel: 'Nth root', insert: 'nthroot(', latex: '\\sqrt[', shortcuts: ['Alt+2'] }),

  // -------------------------------------------------------------------------
  // General arithmetic functions and combinatorics
  // -------------------------------------------------------------------------
  makeKey({ id: 'fn-abs', kind: 'function', group: 'functions', label: '|x|', ariaLabel: 'Absolute value', insert: 'abs(', latex: '\\left|', shortcuts: ['b'] }),
  makeKey({ id: 'fn-factorial', kind: 'function', group: 'combinatorics', label: 'n!', ariaLabel: 'Factorial', insert: '!', latex: '!', shortcuts: ['!'] }),
  makeKey({ id: 'fn-ncr', kind: 'function', group: 'combinatorics', label: 'nCr', ariaLabel: 'Combinations (n choose r)', insert: 'nCr(', latex: '\\binom{', shortcuts: ['n'] }),
  makeKey({ id: 'fn-npr', kind: 'function', group: 'combinatorics', label: 'nPr', ariaLabel: 'Permutations', insert: 'nPr(', latex: '\\operatorname{P}(', shortcuts: ['Shift+n'] }),
  makeKey({ id: 'fn-percent', kind: 'function', group: 'functions', label: '%', ariaLabel: 'Percent', insert: '%', latex: '\\%', shortcuts: ['%'] }),
  makeKey({ id: 'fn-floor', kind: 'function', group: 'rounding', label: '⌊x⌋', ariaLabel: 'Floor', insert: 'floor(', latex: '\\lfloor', shortcuts: ['f'] }),
  makeKey({ id: 'fn-ceil', kind: 'function', group: 'rounding', label: '⌈x⌉', ariaLabel: 'Ceiling', insert: 'ceil(', latex: '\\lceil', shortcuts: ['Shift+f'] }),
  makeKey({ id: 'fn-round', kind: 'function', group: 'rounding', label: 'round', ariaLabel: 'Round to nearest integer', insert: 'round(', shortcuts: ['Alt+f'] }),
  makeKey({ id: 'fn-sign', kind: 'function', group: 'rounding', label: 'sgn', ariaLabel: 'Sign', insert: 'sign(', shortcuts: ['Alt+Shift+f'] }),
  makeKey({ id: 'fn-mod', kind: 'function', group: 'arithmetic', label: 'mod', ariaLabel: 'Remainder', insert: 'mod(', shortcuts: ['Alt+m'] }),
  makeKey({ id: 'fn-gcd', kind: 'function', group: 'arithmetic', label: 'gcd', ariaLabel: 'Greatest common divisor', insert: 'gcd(', shortcuts: ['Alt+d'] }),
  makeKey({ id: 'fn-lcm', kind: 'function', group: 'arithmetic', label: 'lcm', ariaLabel: 'Least common multiple', insert: 'lcm(', shortcuts: ['Alt+Shift+d'] }),
  makeKey({ id: 'fn-rand', kind: 'function', group: 'random', label: 'rand', ariaLabel: 'Random number between 0 and 1', insert: 'rand()', latex: '\\operatorname{rand}()', shortcuts: ['Alt+r'] }),
  makeKey({ id: 'fn-randint', kind: 'function', group: 'random', label: 'randint', ariaLabel: 'Random integer in a range', insert: 'randint(', shortcuts: ['Alt+Shift+r'] }),

  // -------------------------------------------------------------------------
  // Input, editing and operators
  // -------------------------------------------------------------------------
  makeKey({ id: 'digit-0', kind: 'digit', group: 'input', label: '0', ariaLabel: '0', insert: '0', latex: '0', shortcuts: ['0'] }),
  makeKey({ id: 'digit-1', kind: 'digit', group: 'input', label: '1', ariaLabel: '1', insert: '1', latex: '1', shortcuts: ['1'] }),
  makeKey({ id: 'digit-2', kind: 'digit', group: 'input', label: '2', ariaLabel: '2', insert: '2', latex: '2', shortcuts: ['2'] }),
  makeKey({ id: 'digit-3', kind: 'digit', group: 'input', label: '3', ariaLabel: '3', insert: '3', latex: '3', shortcuts: ['3'] }),
  makeKey({ id: 'digit-4', kind: 'digit', group: 'input', label: '4', ariaLabel: '4', insert: '4', latex: '4', shortcuts: ['4'] }),
  makeKey({ id: 'digit-5', kind: 'digit', group: 'input', label: '5', ariaLabel: '5', insert: '5', latex: '5', shortcuts: ['5'] }),
  makeKey({ id: 'digit-6', kind: 'digit', group: 'input', label: '6', ariaLabel: '6', insert: '6', latex: '6', shortcuts: ['6'] }),
  makeKey({ id: 'digit-7', kind: 'digit', group: 'input', label: '7', ariaLabel: '7', insert: '7', latex: '7', shortcuts: ['7'] }),
  makeKey({ id: 'digit-8', kind: 'digit', group: 'input', label: '8', ariaLabel: '8', insert: '8', latex: '8', shortcuts: ['8'] }),
  makeKey({ id: 'digit-9', kind: 'digit', group: 'input', label: '9', ariaLabel: '9', insert: '9', latex: '9', shortcuts: ['9'] }),
  makeKey({ id: 'decimal-point', kind: 'digit', group: 'input', label: '.', ariaLabel: 'Decimal point', insert: '.', latex: '.', shortcuts: ['.'] }),

  makeKey({ id: 'op-plus', kind: 'operator', group: 'operators', label: '+', ariaLabel: 'Plus', insert: '+', latex: '+', shortcuts: ['+'] }),
  makeKey({ id: 'op-minus', kind: 'operator', group: 'operators', label: '−', ariaLabel: 'Minus', insert: '−', latex: '-', shortcuts: ['-'] }),
  makeKey({ id: 'op-multiply', kind: 'operator', group: 'operators', label: '×', ariaLabel: 'Multiply', insert: '×', latex: '\\times', shortcuts: ['*'] }),
  makeKey({ id: 'op-divide', kind: 'operator', group: 'operators', label: '÷', ariaLabel: 'Divide', insert: '÷', latex: '\\div', shortcuts: ['/'] }),
  makeKey({ id: 'op-lparen', kind: 'operator', group: 'operators', label: '(', ariaLabel: 'Open parenthesis', insert: '(', latex: '(', shortcuts: ['('] }),
  makeKey({ id: 'op-rparen', kind: 'operator', group: 'operators', label: ')', ariaLabel: 'Close parenthesis', insert: ')', latex: ')', shortcuts: [')'] }),
  makeKey({ id: 'op-comma', kind: 'operator', group: 'operators', label: ',', ariaLabel: 'Argument separator comma', insert: ',', latex: ',', shortcuts: [','] }),
  makeKey({ id: 'op-semicolon', kind: 'operator', group: 'operators', label: ';', ariaLabel: 'Separator semicolon', insert: ';', latex: ';', shortcuts: [';'] }),
  makeKey({ id: 'op-rel-equals', kind: 'operator', group: 'operators', label: '=', ariaLabel: 'Equals relation', insert: '=', latex: '=', shortcuts: ['Alt+='] }),

  makeKey({ id: 'action-delete', kind: 'action', group: 'actions', label: 'DEL', ariaLabel: 'Delete last character', action: 'delete', shortcuts: ['Backspace'], variant: 'muted' }),
  makeKey({ id: 'action-clear', kind: 'action', group: 'actions', label: 'AC', ariaLabel: 'Clear entry', action: 'clear', shortcuts: ['Escape', 'Delete'], variant: 'danger' }),
  makeKey({ id: 'action-sign', kind: 'action', group: 'actions', label: '±', ariaLabel: 'Change sign', action: 'toggleSign', shortcuts: ['F9'] }),
  makeKey({ id: 'action-equals', kind: 'action', group: 'actions', label: '=', ariaLabel: 'Evaluate expression', action: 'evaluate', shortcuts: ['Enter', '='], variant: 'primary' }),

  // -------------------------------------------------------------------------
  // Calculus, series and equation solving
  // -------------------------------------------------------------------------
  makeKey({ id: 'calc-diff', kind: 'function', group: 'calculus', label: 'd/dx', ariaLabel: 'Derivative with respect to x', insert: 'diff(', latex: '\\frac{d}{dx}', shortcuts: ['Mod+Shift+d'] }),
  makeKey({ id: 'calc-diff2', kind: 'function', group: 'calculus', label: 'd²/dx²', ariaLabel: 'Second derivative with respect to x', insert: 'diff(', latex: '\\frac{d^2}{dx^2}', shortcuts: ['Alt+Shift+z'] }),
  makeKey({ id: 'calc-integral', kind: 'function', group: 'calculus', label: '∫', ariaLabel: 'Integral', insert: 'integrate(', latex: '\\int', shortcuts: ['Mod+Shift+i'] }),
  makeKey({ id: 'calc-definite', kind: 'function', group: 'calculus', label: '∫ₐᵇ', ariaLabel: 'Definite integral', insert: 'integrate(', latex: '\\int_{', shortcuts: ['Mod+Shift+b'] }),
  makeKey({ id: 'calc-limit', kind: 'function', group: 'calculus', label: 'lim', ariaLabel: 'Limit', insert: 'limit(', latex: '\\lim_{', shortcuts: ['Mod+Shift+l'] }),
  makeKey({ id: 'calc-sum', kind: 'function', group: 'calculus', label: 'Σ', ariaLabel: 'Summation', insert: 'sum(', latex: '\\sum', shortcuts: ['Mod+Shift+u'] }),
  makeKey({ id: 'calc-product', kind: 'function', group: 'calculus', label: 'Π', ariaLabel: 'Product', insert: 'prod(', latex: '\\prod', shortcuts: ['Mod+Shift+p'] }),
  makeKey({ id: 'calc-series', kind: 'function', group: 'calculus', label: 'series', ariaLabel: 'Taylor series', insert: 'series(', latex: '\\operatorname{series}', shortcuts: ['Mod+Shift+e'] }),
  makeKey({ id: 'calc-solve', kind: 'function', group: 'calculus', label: 'solve', ariaLabel: 'Solve equation', insert: 'solve(', latex: '\\operatorname{solve}', shortcuts: ['Mod+Shift+s'] }),
  makeKey({ id: 'calc-nsolve', kind: 'function', group: 'calculus', label: 'nsolve', ariaLabel: 'Numerical solve', insert: 'nsolve(', latex: '\\operatorname{nsolve}', shortcuts: ['Mod+Shift+n'] }),

  // -------------------------------------------------------------------------
  // Matrices and vectors
  // -------------------------------------------------------------------------
  makeKey({ id: 'mat-2x2', kind: 'function', group: 'matrix', label: '2×2', ariaLabel: 'Insert 2 by 2 matrix', insert: 'matrix(2,2)', latex: '\\begin{pmatrix} & \\\\ & \\end{pmatrix}', shortcuts: ['Mod+Alt+m'] }),
  makeKey({ id: 'mat-3x3', kind: 'function', group: 'matrix', label: '3×3', ariaLabel: 'Insert 3 by 3 matrix', insert: 'matrix(3,3)', latex: '\\begin{pmatrix} & & \\\\ & & \\\\ & & \\end{pmatrix}', shortcuts: ['Mod+Alt+n'] }),
  makeKey({ id: 'mat-identity', kind: 'function', group: 'matrix', label: 'I', ariaLabel: 'Identity matrix', insert: 'identity(', shortcuts: ['Mod+Alt+y'] }),
  makeKey({ id: 'mat-det', kind: 'function', group: 'matrix', label: 'det', ariaLabel: 'Determinant', insert: 'det(', shortcuts: ['Mod+Alt+d'] }),
  makeKey({ id: 'mat-inv', kind: 'function', group: 'matrix', label: 'inv', ariaLabel: 'Matrix inverse', insert: 'inv(', shortcuts: ['Mod+Alt+i'] }),
  makeKey({ id: 'mat-transpose', kind: 'function', group: 'matrix', label: 'Aᵀ', ariaLabel: 'Transpose', insert: 'transpose(', shortcuts: ['Mod+Alt+o'] }),
  makeKey({ id: 'mat-rank', kind: 'function', group: 'matrix', label: 'rank', ariaLabel: 'Matrix rank', insert: 'rank(', shortcuts: ['Mod+Alt+k'] }),
  makeKey({ id: 'mat-rref', kind: 'function', group: 'matrix', label: 'rref', ariaLabel: 'Reduced row echelon form', insert: 'rref(', shortcuts: ['Mod+Alt+f'] }),
  makeKey({ id: 'mat-trace', kind: 'function', group: 'matrix', label: 'tr', ariaLabel: 'Trace', insert: 'trace(', shortcuts: ['Mod+Alt+g'] }),
  makeKey({ id: 'mat-adjugate', kind: 'function', group: 'matrix', label: 'adj', ariaLabel: 'Adjugate', insert: 'adj(', shortcuts: ['Mod+Alt+j'] }),
  makeKey({ id: 'mat-linsolve', kind: 'function', group: 'matrix', label: 'solve', ariaLabel: 'Solve linear system', insert: 'linsolve(', shortcuts: ['Mod+Alt+l'] }),
  makeKey({ id: 'mat-pow', kind: 'function', group: 'matrix', label: 'Aⁿ', ariaLabel: 'Matrix power', insert: 'matpow(', shortcuts: ['Mod+Alt+e'] }),
  makeKey({ id: 'mat-dot', kind: 'function', group: 'matrix', label: 'u·v', ariaLabel: 'Dot product', insert: 'dot(', shortcuts: ['Mod+Alt+b'] }),
  makeKey({ id: 'mat-cross', kind: 'function', group: 'matrix', label: 'u×v', ariaLabel: 'Cross product', insert: 'cross(', shortcuts: ['Mod+Alt+x'] }),
  makeKey({ id: 'mat-norm', kind: 'function', group: 'matrix', label: '‖u‖', ariaLabel: 'Vector norm', insert: 'norm(', shortcuts: ['Mod+Alt+v'] }),
  makeKey({ id: 'mat-angle', kind: 'function', group: 'matrix', label: '∠(u,v)', ariaLabel: 'Angle between vectors', insert: 'angle(', shortcuts: ['Mod+Alt+w'] }),
  makeKey({ id: 'mat-nullspace', kind: 'function', group: 'matrix', label: 'null', ariaLabel: 'Nullspace', insert: 'nullspace(', shortcuts: ['Mod+Alt+q'] }),
  makeKey({ id: 'mat-eigen', kind: 'function', group: 'matrix', label: 'eig', ariaLabel: 'Eigenvalues', insert: 'eigen(', shortcuts: ['Mod+Alt+h'] }),
  makeKey({ id: 'mat-eigvec', kind: 'function', group: 'matrix', label: 'eigvec', ariaLabel: 'Eigenvectors', insert: 'eigenvectors(', shortcuts: ['Mod+Alt+u'] }),

  // -------------------------------------------------------------------------
  // Statistics and distributions
  // -------------------------------------------------------------------------
  makeKey({ id: 'stat-mean', kind: 'function', group: 'statistics', label: 'x̄', ariaLabel: 'Mean', insert: 'mean(', shortcuts: ['Mod+Alt+Shift+m'] }),
  makeKey({ id: 'stat-median', kind: 'function', group: 'statistics', label: 'median', ariaLabel: 'Median', insert: 'median(', shortcuts: ['Mod+Alt+Shift+n'] }),
  makeKey({ id: 'stat-mode', kind: 'function', group: 'statistics', label: 'mode', ariaLabel: 'Mode', insert: 'mode(', shortcuts: ['Mod+Alt+Shift+o'] }),
  makeKey({ id: 'stat-stdev-s', kind: 'function', group: 'statistics', label: 'sₓ', ariaLabel: 'Sample standard deviation', insert: 'stdev(', shortcuts: ['Mod+Alt+Shift+s'] }),
  makeKey({ id: 'stat-stdev-p', kind: 'function', group: 'statistics', label: 'σₓ', ariaLabel: 'Population standard deviation', insert: 'stdevp(', shortcuts: ['Mod+Alt+Shift+p'] }),
  makeKey({ id: 'stat-var-s', kind: 'function', group: 'statistics', label: 's²', ariaLabel: 'Sample variance', insert: 'variance(', shortcuts: ['Mod+Alt+Shift+v'] }),
  makeKey({ id: 'stat-var-p', kind: 'function', group: 'statistics', label: 'σ²', ariaLabel: 'Population variance', insert: 'variancep(', shortcuts: ['Mod+Alt+Shift+b'] }),
  makeKey({ id: 'stat-sum', kind: 'function', group: 'statistics', label: 'Σx', ariaLabel: 'Sum', insert: 'sum(', shortcuts: ['Mod+Alt+Shift+u'] }),
  makeKey({ id: 'stat-count', kind: 'function', group: 'statistics', label: 'n', ariaLabel: 'Count', insert: 'count(', shortcuts: ['Mod+Alt+Shift+c'] }),
  makeKey({ id: 'stat-linreg', kind: 'function', group: 'statistics', label: 'linreg', ariaLabel: 'Linear regression', insert: 'linreg(', shortcuts: ['Mod+Alt+Shift+r'] }),
  makeKey({ id: 'stat-quadreg', kind: 'function', group: 'statistics', label: 'quadreg', ariaLabel: 'Quadratic regression', insert: 'quadreg(', shortcuts: ['Mod+Alt+Shift+d'] }),
  makeKey({ id: 'stat-corr', kind: 'function', group: 'statistics', label: 'r', ariaLabel: 'Correlation coefficient', insert: 'corr(', shortcuts: ['Mod+Alt+Shift+j'] }),
  makeKey({ id: 'stat-normcdf', kind: 'function', group: 'statistics', label: 'Φ', ariaLabel: 'Normal cumulative probability', insert: 'normcdf(', shortcuts: ['Mod+Alt+Shift+f'] }),
  makeKey({ id: 'stat-normpdf', kind: 'function', group: 'statistics', label: 'φ', ariaLabel: 'Normal probability density', insert: 'normpdf(', shortcuts: ['Mod+Alt+Shift+g'] }),
  makeKey({ id: 'stat-invnorm', kind: 'function', group: 'statistics', label: 'Φ⁻¹', ariaLabel: 'Inverse normal cumulative probability', insert: 'invnorm(', shortcuts: ['Mod+Alt+Shift+h'] }),
  makeKey({ id: 'stat-binompdf', kind: 'function', group: 'statistics', label: 'Bin pdf', ariaLabel: 'Binomial probability mass', insert: 'binompdf(', shortcuts: ['Mod+Alt+Shift+t'] }),
  makeKey({ id: 'stat-binomcdf', kind: 'function', group: 'statistics', label: 'Bin cdf', ariaLabel: 'Binomial cumulative probability', insert: 'binomcdf(', shortcuts: ['Mod+Alt+Shift+y'] }),
  makeKey({ id: 'stat-tcdf', kind: 'function', group: 'statistics', label: 't cdf', ariaLabel: 'Student t cumulative probability', insert: 'tcdf(', shortcuts: ['Mod+Alt+Shift+w'] }),

  // -------------------------------------------------------------------------
  // Complex numbers
  // -------------------------------------------------------------------------
  makeKey({ id: 'cplx-rect', kind: 'function', group: 'complex', label: 'a+bi', ariaLabel: 'Convert to rectangular form', insert: 'rect(', latex: '\\operatorname{rect}(', shortcuts: ['Mod+Shift+a'] }),
  makeKey({ id: 'cplx-polar', kind: 'function', group: 'complex', label: 'r∠θ', ariaLabel: 'Convert to polar form', insert: 'polar(', latex: '\\operatorname{polar}(', shortcuts: ['Mod+Shift+c'] }),
  makeKey({ id: 'cplx-abs', kind: 'function', group: 'complex', label: '|z|', ariaLabel: 'Complex modulus', insert: 'abs(', shortcuts: ['Mod+Shift+k'] }),
  makeKey({ id: 'cplx-arg', kind: 'function', group: 'complex', label: 'arg', ariaLabel: 'Complex argument', insert: 'arg(', shortcuts: ['Mod+Shift+f'] }),
  makeKey({ id: 'cplx-conj', kind: 'function', group: 'complex', label: 'z̄', ariaLabel: 'Complex conjugate', insert: 'conj(', shortcuts: ['Mod+Shift+g'] }),
  makeKey({ id: 'cplx-re', kind: 'function', group: 'complex', label: 'Re', ariaLabel: 'Real part', insert: 're(', shortcuts: ['Mod+Shift+h'] }),
  makeKey({ id: 'cplx-im', kind: 'function', group: 'complex', label: 'Im', ariaLabel: 'Imaginary part', insert: 'im(', shortcuts: ['Mod+Shift+j'] }),

  // -------------------------------------------------------------------------
  // Bases and bitwise operations
  // -------------------------------------------------------------------------
  makeKey({ id: 'base-dec', kind: 'mode', group: 'bases', label: 'DEC', ariaLabel: 'Decimal base', modeId: 'baseMode', modeValue: 'dec', action: 'setMode', shortcuts: ['Mod+Shift+v'] }),
  makeKey({ id: 'base-bin', kind: 'mode', group: 'bases', label: 'BIN', ariaLabel: 'Binary base', modeId: 'baseMode', modeValue: 'bin', action: 'setMode', shortcuts: ['Mod+Shift+w'] }),
  makeKey({ id: 'base-oct', kind: 'mode', group: 'bases', label: 'OCT', ariaLabel: 'Octal base', modeId: 'baseMode', modeValue: 'oct', action: 'setMode', shortcuts: ['Mod+Shift+x'] }),
  makeKey({ id: 'base-hex', kind: 'mode', group: 'bases', label: 'HEX', ariaLabel: 'Hexadecimal base', modeId: 'baseMode', modeValue: 'hex', action: 'setMode', shortcuts: ['Mod+Shift+y'] }),
  makeKey({ id: 'base-word8', kind: 'mode', group: 'bases', label: '8-bit', ariaLabel: '8-bit word size', modeId: 'wordSize', modeValue: 8, action: 'setMode', shortcuts: ['Alt+Shift+q'] }),
  makeKey({ id: 'base-word16', kind: 'mode', group: 'bases', label: '16-bit', ariaLabel: '16-bit word size', modeId: 'wordSize', modeValue: 16, action: 'setMode', shortcuts: ['Alt+Shift+u'] }),
  makeKey({ id: 'base-word32', kind: 'mode', group: 'bases', label: '32-bit', ariaLabel: '32-bit word size', modeId: 'wordSize', modeValue: 32, action: 'setMode', shortcuts: ['Alt+Shift+v'] }),
  makeKey({ id: 'base-word64', kind: 'mode', group: 'bases', label: '64-bit', ariaLabel: '64-bit word size', modeId: 'wordSize', modeValue: 64, action: 'setMode', shortcuts: ['Alt+Shift+w'] }),

  makeKey({ id: 'base-and', kind: 'function', group: 'bitwise', label: 'AND', ariaLabel: 'Bitwise and', insert: 'and(', shortcuts: ['Mod+Shift+z'] }),
  makeKey({ id: 'base-or', kind: 'function', group: 'bitwise', label: 'OR', ariaLabel: 'Bitwise or', insert: 'or(', shortcuts: ['Mod+Shift+o'] }),
  makeKey({ id: 'base-xor', kind: 'function', group: 'bitwise', label: 'XOR', ariaLabel: 'Bitwise exclusive or', insert: 'xor(', shortcuts: ['Mod+Shift+q'] }),
  makeKey({ id: 'base-not', kind: 'function', group: 'bitwise', label: 'NOT', ariaLabel: 'Bitwise not', insert: 'not(', shortcuts: ['Mod+Shift+t'] }),
  makeKey({ id: 'base-shl', kind: 'function', group: 'bitwise', label: '≪', ariaLabel: 'Shift left', insert: 'shl(', shortcuts: ['Mod+Shift+m'] }),
  makeKey({ id: 'base-shr', kind: 'function', group: 'bitwise', label: '≫', ariaLabel: 'Shift right', insert: 'shr(', shortcuts: ['Mod+Shift+r'] }),
  makeKey({ id: 'base-rol', kind: 'function', group: 'bitwise', label: 'ROL', ariaLabel: 'Rotate left', insert: 'rol(', shortcuts: ['Alt+Shift+n'] }),
  makeKey({ id: 'base-ror', kind: 'function', group: 'bitwise', label: 'ROR', ariaLabel: 'Rotate right', insert: 'ror(', shortcuts: ['Alt+Shift+y'] }),

  makeKey({ id: 'base-0x', kind: 'operator', group: 'bases', label: '0x', ariaLabel: 'Hexadecimal prefix', insert: '0x', shortcuts: ['Alt+Shift+x'] }),
  makeKey({ id: 'base-0b', kind: 'operator', group: 'bases', label: '0b', ariaLabel: 'Binary prefix', insert: '0b', shortcuts: ['Alt+Shift+b'] }),
  makeKey({ id: 'base-0o', kind: 'operator', group: 'bases', label: '0o', ariaLabel: 'Octal prefix', insert: '0o', shortcuts: ['Alt+Shift+o'] }),

  makeKey({ id: 'hex-a', kind: 'digit', group: 'bases', label: 'A', ariaLabel: 'Hexadecimal digit A', insert: 'A', shortcuts: ['Alt+Shift+h'] }),
  makeKey({ id: 'hex-b', kind: 'digit', group: 'bases', label: 'B', ariaLabel: 'Hexadecimal digit B', insert: 'B', shortcuts: ['Alt+Shift+i'] }),
  makeKey({ id: 'hex-c', kind: 'digit', group: 'bases', label: 'C', ariaLabel: 'Hexadecimal digit C', insert: 'C', shortcuts: ['Alt+Shift+j'] }),
  makeKey({ id: 'hex-d', kind: 'digit', group: 'bases', label: 'D', ariaLabel: 'Hexadecimal digit D', insert: 'D', shortcuts: ['Alt+Shift+k'] }),
  makeKey({ id: 'hex-e', kind: 'digit', group: 'bases', label: 'E', ariaLabel: 'Hexadecimal digit E', insert: 'E', shortcuts: ['Alt+Shift+l'] }),
  makeKey({ id: 'hex-f', kind: 'digit', group: 'bases', label: 'F', ariaLabel: 'Hexadecimal digit F', insert: 'F', shortcuts: ['Alt+Shift+m'] }),
];

const KEYS_BY_ID = Object.freeze(Object.fromEntries(KEYS.map(key => [key.id, key])));

export const KEYPAD = Object.freeze({
  version: KEYPAD_VERSION,
  title: 'Scientific calculator keypad',
  modeBar: Object.freeze(['mode-angle', 'mode-result', 'mode-format', 'mode-complex', 'mode-complex-format', 'mode-base', 'mode-precision', 'mode-word-size']),
  pages: Object.freeze([
    makePage('main', 'Main', 6, [
      ['mem-mc', 'mem-mr', 'mem-mplus', 'mem-mminus', 'mem-ms', 'var-ans'],
      ['fn-sin', 'fn-cos', 'fn-tan', 'fn-ln', 'fn-log10', 'const-pi'],
      ['fn-square', 'fn-power', 'fn-sqrt', 'fn-cbrt', 'fn-reciprocal', 'const-e'],
      ['op-lparen', 'op-rparen', 'fn-abs', 'fn-factorial', 'fn-ncr', 'fn-npr'],
      ['digit-7', 'digit-8', 'digit-9', 'op-divide', 'fn-percent', 'action-delete'],
      ['digit-4', 'digit-5', 'digit-6', 'op-multiply', 'fn-exp10', 'action-clear'],
      ['digit-1', 'digit-2', 'digit-3', 'op-minus', 'var-x', 'const-i'],
      ['digit-0', 'decimal-point', 'action-sign', 'op-plus', { id: 'action-equals', span: 2 }],
    ], 'Digits, operators and the most-used scientific functions.'),
    makePage('functions', 'Functions', 6, [
      ['fn-sin', 'fn-cos', 'fn-tan', 'fn-asin', 'fn-acos', 'fn-atan'],
      ['fn-sinh', 'fn-cosh', 'fn-tanh', 'fn-asinh', 'fn-acosh', 'fn-atanh'],
      ['fn-exp', 'fn-ln', 'fn-log10', 'fn-logbase', 'fn-pow10', 'fn-exp10'],
      ['fn-sqrt', 'fn-cbrt', 'fn-nthroot', 'fn-square', 'fn-cube', 'fn-power'],
      ['fn-reciprocal', 'fn-abs', 'fn-factorial', 'fn-ncr', 'fn-npr', 'fn-percent'],
      ['fn-floor', 'fn-ceil', 'fn-round', 'fn-sign', 'fn-mod', 'fn-gcd'],
      ['fn-lcm', 'fn-rand', 'fn-randint', 'const-pi', 'const-e', 'const-phi'],
      ['const-i', 'var-x', 'var-y', 'var-z', 'var-ans', 'op-comma'],
    ], 'Trigonometric, hyperbolic, logarithmic and rounding functions.'),
    makePage('calculus', 'Calculus', 5, [
      ['calc-diff', 'calc-integral', 'calc-definite', 'calc-limit', 'calc-solve'],
      ['calc-sum', 'calc-product', 'calc-series', 'calc-nsolve', 'calc-diff2'],
      ['op-rel-equals', 'op-comma', 'op-semicolon', 'var-x', 'var-y'],
    ], 'Derivatives, integrals, limits, series and equation solving.'),
    makePage('matrix', 'Matrix', 6, [
      ['mat-2x2', 'mat-3x3', 'mat-identity', 'mat-det', 'mat-inv', 'mat-transpose'],
      ['mat-rank', 'mat-rref', 'mat-trace', 'mat-adjugate', 'mat-pow', 'mat-linsolve'],
      ['mat-dot', 'mat-cross', 'mat-norm', 'mat-angle', 'mat-nullspace', 'mat-eigen'],
      ['mat-eigvec'],
    ], 'Matrix templates, solvers and vector operations.'),
    makePage('statistics', 'Statistics', 6, [
      ['stat-mean', 'stat-median', 'stat-mode', 'stat-stdev-s', 'stat-stdev-p', 'stat-count'],
      ['stat-var-s', 'stat-var-p', 'stat-sum', 'stat-linreg', 'stat-quadreg', 'stat-corr'],
      ['stat-normcdf', 'stat-normpdf', 'stat-invnorm', 'stat-binompdf', 'stat-binomcdf', 'stat-tcdf'],
    ], 'Descriptive statistics, regression and probability distributions.'),
    makePage('complex', 'Complex', 5, [
      ['const-i', 'cplx-rect', 'cplx-polar', 'cplx-abs', 'cplx-arg'],
      ['cplx-conj', 'cplx-re', 'cplx-im'],
    ], 'Complex number entry, conversion and component functions.'),
    makePage('bases', 'Bases', 5, [
      ['base-dec', 'base-bin', 'base-oct', 'base-hex', 'base-0x'],
      ['base-0b', 'base-0o', 'base-and', 'base-or', 'base-xor'],
      ['base-not', 'base-shl', 'base-shr', 'base-rol', 'base-ror'],
      ['hex-a', 'hex-b', 'hex-c', 'hex-d', 'hex-e'],
      ['hex-f', 'base-word8', 'base-word16', 'base-word32', 'base-word64'],
    ], 'Number bases, word sizes and bitwise operations.'),
    makePage('constants', 'Constants', 5, [
      ['const-pi', 'const-e', 'const-phi', 'const-i', 'var-ans'],
      ['const-c', 'const-g', 'const-R', 'const-h', 'const-NA'],
      ['const-kB', 'const-qe', 'const-me', 'const-eps0', 'var-x'],
    ], 'Mathematical and physical constants.'),
  ]),
  keys: KEYS_BY_ID,
});

const PAGES_BY_ID = Object.freeze(Object.fromEntries(KEYPAD.pages.map(page => [page.id, page])));

export const KEYPAD_PAGE_IDS = Object.freeze(KEYPAD.pages.map(page => page.id));

export function getKey(id) {
  return typeof id === 'string' ? KEYS_BY_ID[id] : undefined;
}

export function requireKey(id) {
  const key = getKey(id);
  if (!key) throw new Error(`Unknown keypad key: ${String(id)}`);
  return key;
}

export function allKeys() {
  return Object.values(KEYPAD.keys);
}

export function getPage(id) {
  return typeof id === 'string' ? PAGES_BY_ID[id] : undefined;
}

export function requirePage(id) {
  const page = getPage(id);
  if (!page) throw new Error(`Unknown keypad page: ${String(id)}`);
  return page;
}

/**
 * Flatten a page grid into positioned cells. Row and column indices are
 * zero-based; `span` is the number of columns the key occupies.
 */
export function pageCells(pageOrId) {
  const page = typeof pageOrId === 'string' ? requirePage(pageOrId) : pageOrId;
  if (!page || !Array.isArray(page.rows)) throw new TypeError('pageCells expects a keypad page.');
  const cells = [];
  page.rows.forEach((row, rowIndex) => {
    let col = 0;
    row.forEach(entry => {
      const id = typeof entry === 'string' ? entry : entry.id;
      const span = typeof entry === 'string' ? 1 : (entry.span || 1);
      cells.push({ keyId: id, span, row: rowIndex, col });
      col += span;
    });
  });
  return cells;
}

export function keysInPage(pageOrId) {
  return pageCells(pageOrId).map(cell => ({ ...cell, key: requireKey(cell.keyId) }));
}

export function isDynamicModeKey(key) {
  return Boolean(key && key.modeId && (key.action === 'cycleMode' || key.action === 'toggleMode'));
}

/** Label shown on a key; mode-cycle keys show the current mode value. */
export function getKeyLabel(keyOrId, modes = null) {
  const key = typeof keyOrId === 'string' ? requireKey(keyOrId) : keyOrId;
  if (isDynamicModeKey(key) && modes && modes[key.modeId] !== undefined) {
    try {
      return modeShortLabel(key.modeId, modes[key.modeId]);
    } catch {
      return key.label;
    }
  }
  return key.label;
}

/** Accessible name for a key, including current and next state for mode keys. */
export function getKeyAriaLabel(keyOrId, modes = null) {
  const key = typeof keyOrId === 'string' ? requireKey(keyOrId) : keyOrId;
  if (isDynamicModeKey(key) && modes && modes[key.modeId] !== undefined) {
    try {
      return modeActionLabel(key.modeId, modes[key.modeId]);
    } catch {
      return key.ariaLabel;
    }
  }
  return key.ariaLabel;
}

/**
 * Resolve what activating a key does.
 * Returns `{ type: 'insert', text, latex }`, `{ type: 'action', action }` or
 * `{ type: 'mode', modeId, action: 'cycle'|'toggle'|'set', value? }`.
 */
export function resolveKey(keyOrId) {
  const key = typeof keyOrId === 'string' ? requireKey(keyOrId) : keyOrId;
  if (!key) throw new Error('resolveKey expects a key definition or key id.');
  if (key.modeId) {
    let action = key.action;
    if (action === 'cycleMode') action = 'cycle';
    else if (action === 'toggleMode') action = 'toggle';
    else if (action === 'setMode') action = 'set';
    else if (!action) action = key.modeValue !== undefined ? 'set' : 'cycle';
    if (action === 'set') {
      if (key.modeValue === undefined) throw new Error(`Key ${key.id} sets a mode but has no modeValue.`);
      return { type: 'mode', modeId: key.modeId, action: 'set', value: key.modeValue };
    }
    if (action === 'toggle') return { type: 'mode', modeId: key.modeId, action: 'toggle' };
    return { type: 'mode', modeId: key.modeId, action: 'cycle' };
  }
  if (key.insert !== undefined) {
    return { type: 'insert', text: key.insert, latex: key.latex !== undefined ? key.latex : key.insert };
  }
  if (key.action) return { type: 'action', action: key.action };
  throw new Error(`Key ${key.id} has no action or insert text.`);
}

/** Find keys by id, label, accessible name, insert text or shortcut. */
export function searchKeys(query, options = {}) {
  const text = String(query ?? '').trim().toLowerCase();
  if (!text) return [];
  const tokens = text.split(/\s+/);
  const limit = Number.isInteger(options.limit) && options.limit > 0 ? options.limit : Infinity;
  const matches = [];
  allKeys().forEach((key, index) => {
    const label = getKeyLabel(key, options.modes).toLowerCase();
    const aria = getKeyAriaLabel(key, options.modes).toLowerCase();
    const haystack = [key.id, key.group, key.kind, label, aria, key.insert || '', key.action || '', key.shortcuts.join(' ')].join(' ').toLowerCase();
    if (!tokens.every(token => haystack.includes(token))) return;
    let score = 4;
    if (label === text || key.id === text) score = 0;
    else if (label.startsWith(text) || key.id.startsWith(text)) score = 1;
    else if (aria.startsWith(text)) score = 2;
    else if (haystack.includes(text)) score = 3;
    matches.push({ key, index, score });
  });
  matches.sort((a, b) => a.score - b.score || a.index - b.index);
  return matches.slice(0, limit).map(entry => entry.key);
}

/** Count keys per page, useful for summaries and documentation checks. */
export function keypadStats() {
  const pageCounts = {};
  for (const page of KEYPAD.pages) pageCounts[page.id] = keysInPage(page).length;
  return {
    pages: KEYPAD.pages.length,
    keys: Object.keys(KEYPAD.keys).length,
    modeKeys: KEYPAD.modeBar.length,
    pageCounts,
  };
}


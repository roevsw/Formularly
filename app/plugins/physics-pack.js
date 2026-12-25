/**
 * Example plugin: Physics & Units pack.
 * Demonstrates the plugin API: adds templates and symbols to the editor.
 */
import * as A from '../js/core/ast.js';

const templates = [
  {
    id: 'plugin-schrodinger', name: 'Schrödinger eq.', category: 'physics', categoryName: 'Physics', latex: 'i\\hbar\\frac{\\partial\\psi}{\\partial t}=\\hat{H}\\psi', slots: 1,
    build: () => parseSimple('i\\hbar\\frac{\\partial\\psi}{\\partial t} = \\hat{H}\\psi'),
  },
  {
    id: 'plugin-maxwell-faraday', name: "Faraday's law", category: 'physics', categoryName: 'Physics', latex: '\\nabla\\times\\mathbf{E}=-\\frac{\\partial\\mathbf{B}}{\\partial t}', slots: 1,
    build: () => parseSimple('\\nabla \\times \\mathbf{E} = -\\frac{\\partial \\mathbf{B}}{\\partial t}'),
  },
  {
    id: 'plugin-idealgas', name: 'Ideal gas law', category: 'physics', categoryName: 'Physics', latex: 'PV=nRT', slots: 1,
    build: () => parseSimple('PV = nRT'),
  },
];

// Lazy import through the public API avoids a second parser bundle: templates use a builder callback.
function parseSimple(src) {
  // Convert to a minimal AST without importing the parser (public API inserts LaTeX when spec.latex is used).
  return A.createMath([A.text(src, 'function')]);
}

const symbols = [
  { char: 'ℏ', codePoint: 'U+210F', name: 'REDUCED PLANCK CONSTANT', block: 'Letterlike Symbols', category: 'Ll', latex: ['\\hbar'], tags: ['physics', 'constants'], description: 'Reduced Planck constant' },
  { char: '∇', codePoint: 'U+2207', name: 'NABLA', block: 'Mathematical Operators', category: 'Sm', latex: ['\\nabla'], tags: ['physics', 'calculus'], description: 'Nabla / del operator' },
  { char: '□', codePoint: 'U+25A1', name: 'WHITE SQUARE', block: 'Geometric Shapes', category: 'So', latex: ['\\square', '\\Box'], tags: ['physics', 'geometry'], description: "d'Alembertian / QED" },
];

export default {
  manifest: { id: 'physics-pack', name: 'Physics Pack', version: '0.4.1.0', description: 'Common physics equations and constants (example plugin).', author: 'Formularly', permissions: ['templates', 'symbols', 'notifications'] },
  install() {
    // The bundled example registers quietly on start-up: its templates and
    // symbols appear without a status notice on every new window.
  },
  templates,
  symbols,
};

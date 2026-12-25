// Shared taskpane preview helpers using the editor's core engine.
import { parseLatex, toLatex } from '../../app/js/core/latex.js';
import { renderMathSvg } from '../../app/js/core/render.js';
import { setFontMetrics } from '../../app/js/core/metrics.js';
import * as A from '../../app/js/core/ast.js';

let metricsReady = null;
export async function ensureMetrics() {
  if (!metricsReady) metricsReady = fetch('/data/font-metrics.json').then(r => r.ok ? r.json() : null).then(d => { if (d) setFontMetrics(d); }).catch(() => {});
  await metricsReady;
}

export function latexToAst(latex, display = true) {
  const parsed = parseLatex(latex || '', { style: display ? 'display' : 'inline' });
  return { ast: parsed.doc, warnings: parsed.warnings };
}

export function renderPreview(container, ast, dark = false) {
  try {
    const { svg } = renderMathSvg(ast, { fontSize: 24, editing: false, padding: 0.22, color: dark ? '#f1f5f9' : '#111827' });
    container.innerHTML = svg;
    return true;
  } catch (e) {
    container.textContent = 'Preview error: ' + e.message;
    return false;
  }
}

export function astToLatex(ast) { return toLatex(ast || A.createMath([])); }
export { A, parseLatex, toLatex, renderMathSvg };

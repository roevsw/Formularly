/**
 * Template row of the classic-style toolbar: menu catalogue, preview
 * pictures and insertion.
 *
 * Every menu belongs to one template-row button. Opening a menu only shows
 * its picture choices; nothing reaches the equation until the user picks one
 * and insertTemplateChoice() is called with that item.
 */
import * as A from '../core/ast.js';
import { renderMathSvg } from '../core/render.js';
import { toLatex } from '../core/latex.js';
import { CLASSIC_TEMPLATE_DATA } from './classic-toolbar-template-data.js';

const DATA = CLASSIC_TEMPLATE_DATA;

/** Every template spec, keyed by id. */
export const CLASSIC_TEMPLATE_SPECS = new Map(DATA.templates.map(spec => [spec.id, spec]));

function resolveSpec(specOrId) {
  if (typeof specOrId === 'string') {
    const spec = CLASSIC_TEMPLATE_SPECS.get(specOrId);
    if (!spec) throw new Error(`Unknown template: ${specOrId}`);
    return spec;
  }
  if (!specOrId || typeof specOrId !== 'object' || !specOrId.template) {
    throw new Error('A template spec or template id is needed');
  }
  return specOrId;
}

/**
 * Menus for the template-row buttons.
 * Each menu is { id, label, icon, sections, items }; a section is
 * { id, label, items }, and every item is a template spec that can
 * be passed straight to templatePreviewSvg() or insertTemplateChoice().
 */
export const CLASSIC_TEMPLATE_MENUS = DATA.menus.map(menu => {
  const sections = menu.sections.map(section => ({
    id: section.id,
    label: section.label,
    items: section.itemIds.map(id => resolveSpec(id)),
  }));
  return {
    id: menu.id,
    label: menu.label,
    icon: menu.icon,
    sections,
    items: sections.flatMap(section => section.items),
  };
});

export const CLASSIC_TEMPLATE_MENU_BY_ID = new Map(CLASSIC_TEMPLATE_MENUS.map(menu => [menu.id, menu]));

/** Short aliases used by the toolbar shell. */
export const TEMPLATE_MENUS = CLASSIC_TEMPLATE_MENUS;
export const TEMPLATE_SPECS = CLASSIC_TEMPLATE_SPECS;

export function templateMenu(id) {
  const menu = CLASSIC_TEMPLATE_MENU_BY_ID.get(id);
  if (!menu) throw new Error(`Unknown template menu: ${id}`);
  return menu;
}

export function templateSpec(id) {
  return resolveSpec(id);
}

/** Preview AST node carrying example content, as drawn in a menu picture. */
export function templatePreviewNode(specOrId) {
  return A.createTemplateFromSpec(resolveSpec(specOrId), {}, true);
}

/** Preview document for renderers that take an equation root. */
export function templatePreviewDoc(specOrId) {
  return A.createMath([templatePreviewNode(specOrId)]);
}

/** Preview picture as an SVG string. */
export function templatePreviewSvg(specOrId, opts = {}) {
  const doc = templatePreviewDoc(specOrId);
  return renderMathSvg(doc, {
    fontSize: 16, editing: false, padding: 0.12, color: 'currentColor', ...opts,
  }).svg;
}

/** LaTeX of the preview picture. */
export function templatePreviewLatex(specOrId) {
  return toLatex(templatePreviewDoc(specOrId));
}

/** Number of boxes the template creates for the user to fill. */
export function templateSlotCount(specOrId) {
  const spec = resolveSpec(specOrId);
  if (spec.template === 'matrix') {
    const rows = spec.props?.rows || 2;
    const cols = spec.props?.cols || 2;
    return rows * cols;
  }
  return spec.slots || 0;
}

/** LaTeX skeleton of a rows × cols matrix (no fence unless one is named). */
export function matrixLatex(rows, cols, fence = '', align = 'c') {
  const letters = 'abcdefghijklmnopqrstuvwxyz';
  const rowText = [];
  for (let r = 0; r < rows; r++) {
    const cells = [];
    for (let c = 0; c < cols; c++) cells.push(letters[(r * cols + c) % letters.length]);
    rowText.push(cells.join(' & '));
  }
  const env = { paren: 'pmatrix', bracket: 'bmatrix', brace: 'Bmatrix', bar: 'vmatrix', norm: 'Vmatrix' }[fence] || 'matrix';
  return `\\begin{${env}} ${rowText.join(' \\\\ ')} \\end{${env}}`;
}

/** Copy of a matrix spec sized to rows × cols. */
export function resizeMatrixSpec(specOrId, rows, cols) {
  const spec = resolveSpec(specOrId);
  const r = Math.max(1, Math.min(20, Math.trunc(Number(rows) || spec.props?.rows || 2)));
  const c = Math.max(1, Math.min(20, Math.trunc(Number(cols) || spec.props?.cols || 2)));
  // A matrix comes without brackets; the fence is chosen separately, before
  // the matrix, so any bracket style can go around it.
  const fence = spec.props?.fence || '';
  const align = spec.props?.align || 'c';
  // null, not a missing key: a matrix node without the key gets parentheses.
  const props = { ...spec.props, rows: r, cols: c, align, fence: fence || null };
  return {
    ...spec,
    name: `${r}×${c} matrix`,
    props,
    slots: r * c,
    latex: matrixLatex(r, c, fence, align),
  };
}

/**
 * Insert the picked template choice into the editor. The chosen variant's
 * limit flags travel unchanged, so a no-limits choice gains no limit boxes
 * and an above/below choice keeps its own placement.
 *
 * opts.rows / opts.cols size a variable-size matrix; other options are
 * passed through to editor.insertTemplate (for example { noWrap: true }).
 */
export function insertTemplateChoice(editor, specOrId, opts = {}) {
  if (!editor || typeof editor.insertTemplate !== 'function') {
    throw new Error('An editor with insertTemplate is needed to insert a template');
  }
  let spec = resolveSpec(specOrId);
  const { rows, cols, ...insertOpts } = opts || {};
  if (rows != null || cols != null) {
    spec = resizeMatrixSpec(spec, rows ?? spec.props?.rows ?? 2, cols ?? spec.props?.cols ?? 2);
  }
  return editor.insertTemplate(spec, insertOpts);
}

export default {
  CLASSIC_TEMPLATE_SPECS,
  CLASSIC_TEMPLATE_MENUS,
  TEMPLATE_MENUS,
  TEMPLATE_SPECS,
  CLASSIC_TEMPLATE_MENU_BY_ID,
  templateMenu,
  templateSpec,
  templatePreviewNode,
  templatePreviewDoc,
  templatePreviewSvg,
  templatePreviewLatex,
  templateSlotCount,
  matrixLatex,
  resizeMatrixSpec,
  insertTemplateChoice,
};

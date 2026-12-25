/**
 * Formatting of balanced reactions and formulas for the UI: canonical text,
 * Unicode display, mhchem LaTeX and the editor's equation AST.
 */
import {
  parseEquation, parseFormula, extractCharge, toUnicodeFormula, toMhchemFormula,
  normalizeChemText, ChemError,
} from './reaction-formula.js';

function astChar(value, role) {
  return { type: 'char', value, role };
}

function astText(text, role) {
  return { type: 'text', text: String(text), role };
}

function numberNodes(str) {
  return [...String(str)].map(ch => astChar(ch, 'number'));
}

function scriptsNode(base, sub, sup) {
  return {
    type: 'template',
    template: 'scripts',
    slots: [base, sub || [], sup || []],
    props: { hasSub: !!(sub && sub.length), hasSup: !!(sup && sup.length) },
  };
}

function chargeAstNodes(charge) {
  if (!charge) return [];
  const sign = charge > 0 ? '+' : '−';
  const mag = Math.abs(charge);
  return mag === 1 ? [astChar(sign, 'chem')] : [...numberNodes(mag), astChar(sign, 'chem')];
}

/** Convert one formula (coefficient, charge, state allowed) to AST nodes. */
export function formulaToAstNodes(input) {
  let text = normalizeChemText(String(input ?? '').trim());
  if (!text) return [];
  const nodes = [];
  const sm = text.match(/\s*\(\s*(s|l|g|aq|cr|am)\s*\)\s*$/);
  let state = null;
  if (sm) { state = sm[1]; text = text.slice(0, sm.index).trim(); }
  const cm = text.match(/^(\d+(?:\.\d+)?)\s*(?=[A-Z(\[\^])/);
  if (cm) { nodes.push(...numberNodes(cm[1])); text = text.slice(cm[0].length).trim(); }
  text = text.replace(/([A-Za-z0-9)\]])\s*\.\s*(?=\d*[A-Z(\[])/g, '$1·');
  const { skeleton, charge } = extractCharge(text);
  const base = skeletonToAst(skeleton);
  if (charge) nodes.push(scriptsNode(base, [], chargeAstNodes(charge)));
  else nodes.push(...base);
  if (state) nodes.push(astText(`(${state})`, 'chem-state'));
  return nodes;
}

function skeletonToAst(skeleton) {
  const out = [];
  let i = 0;
  const n = skeleton.length;
  const isUpper = c => c >= 'A' && c <= 'Z';
  const isLower = c => c >= 'a' && c <= 'z';
  const isDigit = c => c >= '0' && c <= '9';
  while (i < n) {
    const ch = skeleton[i];
    if (ch === ' ') { i++; continue; }
    if (ch === '·' || ch === '⋅' || ch === '*') {
      out.push(astChar('·', 'symbol'));
      i++;
      let j = i;
      while (j < n && isDigit(skeleton[j])) j++;
      if (j > i) { out.push(...numberNodes(skeleton.slice(i, j))); i = j; }
      continue;
    }
    if (ch === '(' || ch === '[') {
      const close = ch === '(' ? ')' : ']';
      let depth = 0;
      let j = i;
      for (; j < n; j++) {
        if (skeleton[j] === ch) depth++;
        else if (skeleton[j] === close) { depth--; if (depth === 0) break; }
      }
      if (j >= n) { out.push(astChar(ch, 'chem')); i++; continue; }
      const inner = skeletonToAst(skeleton.slice(i + 1, j));
      i = j + 1;
      let digits = '';
      while (i < n && isDigit(skeleton[i])) { digits += skeleton[i]; i++; }
      const groupNodes = [astChar(ch, 'open'), ...inner, astChar(close, 'close')];
      if (digits) out.push(scriptsNode(groupNodes, numberNodes(digits), []));
      else out.push(...groupNodes);
      continue;
    }
    if (isUpper(ch)) {
      let sym = ch;
      if (i + 1 < n && isLower(skeleton[i + 1])) sym += skeleton[i + 1];
      i += sym.length;
      let digits = '';
      while (i < n && isDigit(skeleton[i])) { digits += skeleton[i]; i++; }
      const base = [...sym].map(c => astChar(c, 'chem'));
      if (digits) out.push(scriptsNode(base, numberNodes(digits), []));
      else out.push(...base);
      continue;
    }
    out.push(astChar(ch, 'chem'));
    i++;
  }
  return out;
}

/** Build the editor AST for a chemical equation string. */
export function equationToAst(input) {
  const parsed = parseEquation(input);
  const children = [];
  const states = { reactants: [], products: [] };
  const pushSide = (speciesList) => {
    speciesList.forEach((sp, idx) => {
      if (idx > 0) children.push(astChar('+', 'operator'));
      const state = sp.phases && sp.phases.length ? sp.phases[0] : null;
      let nodes = [];
      if (sp.coefficient != null && sp.coefficient !== 1) nodes.push(...numberNodes(sp.coefficient));
      const bare = sp.skeleton + (sp.charge ? '' : '');
      const base = skeletonToAst(bare);
      if (sp.charge) nodes.push(scriptsNode(base, [], chargeAstNodes(sp.charge)));
      else nodes.push(...base);
      if (state) nodes.push(astText(`(${state})`, 'chem-state'));
      children.push(...nodes);
    });
  };
  const arrowKind = parsed.arrow_kind || 'rightarrow';
  const aboveNodes = parsed.above ? [astText(normalizeChemText(parsed.above), 'chem')] : [];
  const belowNodes = parsed.below ? [astText(normalizeChemText(parsed.below), 'chem')] : [];
  if (parsed.hasArrow) {
    pushSide(parsed.reactants);
    children.push({ type: 'template', template: 'arrow', slots: [aboveNodes, belowNodes], props: { kind: arrowKind } });
    pushSide(parsed.products);
  } else {
    pushSide(parsed.reactants);
  }
  return { version: 1, type: 'math', style: 'display', children };
}

function speciesLabel(formula, state) {
  if (!state) return String(formula);
  const base = String(formula).replace(/\s*\((s|l|g|aq|cr|am)\)\s*$/, '');
  return `${base}(${state})`;
}

function renderSide(species, coefficients, states, mode) {
  return species.map((sp, i) => {
    const coef = coefficients ? coefficients[i] : 1;
    const label = speciesLabel(sp, states ? states[i] : null);
    const f = mode === 'display' ? toUnicodeFormula(label)
      : mode === 'latex' ? toMhchemFormula(label)
        : label;
    return `${coef && coef !== 1 ? coef : ''}${f}`;
  }).join(' + ');
}

function latexArrow(arrowKind, conditionsText) {
  const base = arrowKind === 'equilibrium' ? '<=>' : (arrowKind === 'leftarrow' ? '<-' : '->');
  if (!conditionsText) return base;
  let cond = conditionsText.replace(/Δ/g, '\\Delta').replace(/\s+/g, ' ').trim();
  if (cond === 'heat') cond = '\\Delta';
  return `${base}[${cond}]`;
}

/**
 * Format a balanced reaction in every representation the app needs.
 * species entries may already carry state symbols; `states` overrides/appends.
 */
export function formatReaction(spec) {
  const {
    reactants, products, reactant_coefficients, product_coefficients,
    states = null, arrow = '→', arrow_kind = 'rightarrow', conditions_text = '',
  } = spec;
  const rc = reactant_coefficients || reactants.map(() => 1);
  const pc = product_coefficients || products.map(() => 1);
  const rs = states ? states.reactants : null;
  const ps = states ? states.products : null;
  const lhs = renderSide(reactants, rc, null, 'equation');
  const rhs = renderSide(products, pc, null, 'equation');
  const lhsD = renderSide(reactants, rc, null, 'display');
  const rhsD = renderSide(products, pc, null, 'display');
  const lhsL = renderSide(reactants, rc, null, 'latex');
  const rhsL = renderSide(products, pc, null, 'latex');
  const lhsS = renderSide(reactants, rc, rs, 'equation');
  const rhsS = renderSide(products, pc, ps, 'equation');
  const lhsDS = renderSide(reactants, rc, rs, 'display');
  const rhsDS = renderSide(products, pc, ps, 'display');
  const lhsLS = renderSide(reactants, rc, rs, 'latex');
  const rhsLS = renderSide(products, pc, ps, 'latex');
  const eqArrow = arrow_kind === 'equilibrium' ? '⇌' : (arrow_kind === 'leftarrow' ? '←' : '→');
  const asciiArrow = arrow_kind === 'equilibrium' ? '<=>' : (arrow_kind === 'leftarrow' ? '<-' : '->');
  const lArrow = latexArrow(arrow_kind, conditions_text);
  const equation = `${lhs} ${eqArrow} ${rhs}`;
  const equation_with_states = `${lhsS} ${eqArrow} ${rhsS}`;
  const display = `${lhsD} ${eqArrow} ${rhsD}`;
  const display_with_states = `${lhsDS} ${eqArrow} ${rhsDS}`;
  const latex = `\\ce{${lhsL} ${lArrow} ${rhsL}}`;
  const latex_with_states = `\\ce{${lhsLS} ${lArrow} ${rhsLS}}`;
  const ascii = `${lhs} ${asciiArrow} ${rhs}`;
  const ast = buildReactionAst(reactants, products, rc, pc, rs, ps, arrow_kind, conditions_text);
  return {
    equation, equation_with_states, display, display_with_states,
    latex, latex_with_states, ascii, arrow: eqArrow, ast,
  };
}

export function buildReactionAst(reactants, products, rc, pc, rs, ps, arrowKind, conditionsText) {
  const children = [];
  const pushSide = (list, coefs, states) => {
    list.forEach((sp, i) => {
      if (i > 0) children.push(astChar('+', 'operator'));
      const coef = coefs && coefs[i] ? coefs[i] : 1;
      if (coef !== 1) children.push(...numberNodes(coef));
      let text = String(sp).replace(/\s*\((s|l|g|aq|cr|am)\)\s*$/, '');
      const state = (states && states[i]) || (String(sp).match(/\((s|l|g|aq|cr|am)\)\s*$/) || [])[1] || null;
      const { skeleton, charge } = extractCharge(text);
      const base = skeletonToAst(skeleton);
      if (charge) children.push(scriptsNode(base, [], chargeAstNodes(charge)));
      else children.push(...base);
      if (state) children.push(astText(`(${state})`, 'chem-state'));
    });
  };
  pushSide(reactants, rc, rs);
  const aboveNodes = conditionsText ? [astText(conditionsText, 'chem')] : [];
  children.push({ type: 'template', template: 'arrow', slots: [aboveNodes, []], props: { kind: arrowKind || 'rightarrow' } });
  pushSide(products, pc, ps);
  return { version: 1, type: 'math', style: 'display', children };
}

/** Convenience: format a balanced equation string with an arrow/conditions. */
export function equationToLatex(equationString) {
  return equationToAst ? `\\ce{${normalizeChemText(equationString).replace(/→/g, '->')}}` : '';
}

export default { formulaToAstNodes, equationToAst, formatReaction, buildReactionAst };

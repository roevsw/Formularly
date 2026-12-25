/**
 * Bidirectional bridge between Formularly's equation-editor AST
 * (`app/js/core/ast.js`) and the canonical calculator IR.
 *
 *   fromEditorAst(doc)   editor AST -> canonical IR
 *   toEditorAst(ir)      canonical IR -> editor AST document
 *   toEditorNodes(ir)    canonical IR -> editor AST node array (for insertion)
 *   resultToEditorAst(r) calculator result (IR, text or LaTeX) -> editor AST
 *   buildInsertion(...)  expression / result / "expression = result" documents
 *
 * The bridge builds the same plain JSON node shapes that `ast.js` produces
 * (char, text, space, template, matrix, pile) and never mutates its input.
 */

import {
  canonicalize, canonicalizeDecimal, canonicalSymbolName, precedenceOf, GREEK_TO_NAME,
  NAME_TO_GREEK, FUNCTION_LOOKUP, INVERSE_FUNCTIONS,
} from './calc-ir.js';
import { parseCalculatorInput, parseTokens } from './calc-input.js';
import { CalcAdapterError, CalcInputError } from './calc-errors.js';

// ---------------------------------------------------------------------------
// Editor AST -> tokens -> IR
// ---------------------------------------------------------------------------

const LETTER_RE = /^\p{L}$/u;
const BINARY_ROLES = new Set([...'+−-±∓×÷·⋅∗*∘∙⊕⊖⊗⊘⊙∪∩∨∧∖⊎⊂⊃⊆⊇']);
const RELATION_ROLES = new Set([...'=<>≤≥≠≈≡∼≃≅∝≪≫∈∉∋⊢⊨∣∥⊥→←↔⇒⇐⇔↦⟶⟵⟷⟹⟸⟺']);
const OPEN_ROLES = new Set([...'([{⟨⌊⌈⟦‖|']);
const CLOSE_ROLES = new Set([...')]}⟩⌋⌉⟧']);
const PUNCT_ROLES = new Set([...',;:']);

function roleForChar(ch) {
  if (!ch) return 'symbol';
  if (ch === ' ' || ch === '\u00a0') return 'space';
  if (/[0-9]/.test(ch)) return 'number';
  if (BINARY_ROLES.has(ch)) return 'operator';
  if (RELATION_ROLES.has(ch)) return 'relation';
  if (OPEN_ROLES.has(ch)) return 'open';
  if (CLOSE_ROLES.has(ch)) return 'close';
  if (PUNCT_ROLES.has(ch)) return 'punctuation';
  if (/\p{L}/u.test(ch)) return 'variable';
  return 'symbol';
}

function adapterError(code, message, ctx, extra = {}) {
  const path = ctx?.path ? [...ctx.path] : [];
  return new CalcAdapterError(code, path.length ? `${message} (at editor node ${path.join('.')})` : message, { path, ...extra });
}

function childCtx(ctx, key, index) {
  const base = ctx.path ? [...ctx.path] : [];
  base.push(key);
  if (index != null) base.push(index);
  return { ...ctx, path: base };
}

function stripSpaces(nodes) {
  return (nodes || []).filter((n) => n && n.type !== 'space' && !(n.type === 'char' && (n.value === ' ' || n.value === '\u00a0')));
}

function stripTrailingSpaces(nodes) {
  const out = [...(nodes || [])];
  while (out.length) {
    const last = out[out.length - 1];
    if (!last || last.type === 'space' || (last.type === 'char' && (last.value === ' ' || last.value === '\u00a0'))) out.pop();
    else break;
  }
  return out;
}

function isDegreeMark(nodes) {
  const clean = stripSpaces(nodes);
  if (clean.length !== 1) return false;
  const n = clean[0];
  const text = n.type === 'char' ? n.value : n.type === 'text' ? n.text : null;
  return text === '°' || text === '∘';
}

function plainTextOf(nodes) {
  let out = '';
  for (const n of nodes || []) {
    if (!n) continue;
    if (n.type === 'char') out += n.value || '';
    else if (n.type === 'text') out += n.text || '';
    else if (n.type === 'space') out += ' ';
    else if (n.type === 'row' || n.type === 'math') out += plainTextOf(n.children || []);
    else if (n.type === 'template' && n.template === 'scripts') {
      out += plainTextOf(n.slots?.[0] || []);
      out += plainTextOf(n.slots?.[1] || []);
      out += plainTextOf(n.slots?.[2] || []);
    } else if (Array.isArray(n.slots)) out += plainTextOf(n.slots.flat());
  }
  return out;
}

function isDNode(n) {
  if (!n) return false;
  if (n.type === 'char') return n.value === 'd';
  if (n.type === 'text') return n.text === 'd';
  return false;
}

function singleLetterVarNode(n) {
  if (!n) return null;
  const s = n.type === 'char' ? n.value : n.type === 'text' ? n.text : null;
  if (!s) return null;
  const chars = [...s];
  if (chars.length !== 1 || !LETTER_RE.test(chars[0])) return null;
  return canonicalSymbolName(chars[0]);
}

function functionNameOfNodes(nodes) {
  const clean = stripSpaces(nodes);
  if (!clean.length) return null;
  let text = '';
  for (const n of clean) {
    if (n.type === 'char') text += n.value;
    else if (n.type === 'text') text += n.text;
    else return null;
  }
  const lower = text.toLowerCase();
  if (lower === 'lim') return 'lim';
  const hit = FUNCTION_LOOKUP.get(lower);
  return hit ? hit.name : null;
}

function matchDerivativeAst(node) {
  const slots = node.slots || [];
  const numRaw = stripSpaces(slots[0] || []);
  const denRaw = stripSpaces(slots[1] || []);
  if (!numRaw.length || !denRaw.length) return null;
  // Partial derivative: \frac{\partial f}{\partial x}
  const firstNumText = numRaw[0].type === 'char' ? numRaw[0].value : numRaw[0].type === 'text' ? numRaw[0].text : null;
  if (firstNumText === '∂' || firstNumText === 'partial') {
    let variable = null;
    const d0 = denRaw[0].type === 'char' ? denRaw[0].value : denRaw[0].type === 'text' ? denRaw[0].text : null;
    if (d0 === '∂' || d0 === 'partial') {
      if (denRaw.length === 2) {
        const v = singleLetterVarNode(denRaw[1]);
        if (v) variable = v;
      }
    } else if (d0) {
      const m = /^∂(\p{L})$/u.exec(d0);
      if (m && denRaw.length === 1) variable = canonicalSymbolName(m[1]);
    }
    return variable ? { variable, orderNodes: null, bodyNodes: numRaw.length > 1 ? numRaw.slice(1) : null } : null;
  }
  let orderNodes = null;
  if (numRaw.length === 1 && isDNode(numRaw[0])) {
    orderNodes = null;
  } else if (numRaw.length === 1 && numRaw[0].type === 'template' && numRaw[0].template === 'scripts') {
    const base = stripSpaces(numRaw[0].slots?.[0] || []);
    const sub = numRaw[0].slots?.[1] || [];
    const sup = numRaw[0].slots?.[2] || [];
    if (base.length === 1 && isDNode(base[0]) && !stripSpaces(sub).length && stripSpaces(sup).length) orderNodes = sup;
    else return null;
  } else return null;
  let variable = null;
  let denOrder = null;
  if (denRaw.length === 1) {
    const s = denRaw[0].type === 'char' ? denRaw[0].value : denRaw[0].type === 'text' ? denRaw[0].text : null;
    const m = s ? /^d(\p{L})$/u.exec(s) : null;
    if (!m) return null;
    variable = canonicalSymbolName(m[1]);
  } else if (isDNode(denRaw[0])) {
    const second = denRaw[1];
    const direct = singleLetterVarNode(second);
    if (direct && denRaw.length === 2) variable = direct;
    else if (second && second.type === 'template' && second.template === 'scripts') {
      const base = stripSpaces(second.slots?.[0] || []);
      const sub = second.slots?.[1] || [];
      const sup = second.slots?.[2] || [];
      if (base.length === 1 && stripSpaces(sup).length && !stripSpaces(sub).length) {
        const v = singleLetterVarNode(base[0]);
        if (v) { variable = v; denOrder = sup; }
      }
    }
    if (!variable) return null;
  } else return null;
  return { variable, orderNodes: orderNodes || denOrder || null, bodyNodes: null };
}

function chemRawFromNodes(nodes) {
  let out = '';
  for (const n of nodes || []) {
    if (!n) continue;
    if (n.type === 'char') out += n.value === '−' ? '-' : n.value;
    else if (n.type === 'text') out += n.text;
    else if (n.type === 'space') out += ' ';
    else if (n.type === 'template') {
      if (n.template === 'scripts') {
        const base = chemRawFromNodes(n.slots?.[0] || []);
        const sub = chemRawFromNodes(n.slots?.[1] || []);
        const sup = chemRawFromNodes(n.slots?.[2] || []);
        out += base + (sub ? `_${sub}` : '') + (sup ? `^{${sup}}` : '');
      } else if (n.template === 'arrow') out += ' -> ';
      else out += chemRawFromNodes((n.slots || []).flat());
    } else if (n.type === 'arrow') out += ' -> ';
    else if (n.type === 'row' || n.type === 'math') out += chemRawFromNodes(n.children || []);
  }
  return out.replace(/\s+/g, ' ').trim();
}

const DELIM_TO_TOKEN = {
  '(': 'lparen', ')': 'rparen', '[': 'lbracket', ']': 'rbracket',
  '⟨': 'langle', '⟩': 'rangle', '⌊': 'lfloor', '⌋': 'rfloor', '⌈': 'lceil', '⌉': 'rceil',
  '|': 'bar', '‖': 'bar', '{': 'lbrace', '}': 'rbrace', '\\{': 'lbrace', '\\}': 'rbrace',
  '\\|': 'bar', '\\vert': 'bar', '\\lvert': 'bar', '\\rvert': 'bar', '\\lVert': 'bar', '\\rVert': 'bar',
  '': null, '.': null,
};

function openCloseForFence(leftRaw, rightRaw) {
  const left = leftRaw == null ? '(' : String(leftRaw);
  const right = rightRaw == null ? ')' : String(rightRaw);
  const openType = Object.prototype.hasOwnProperty.call(DELIM_TO_TOKEN, left) ? DELIM_TO_TOKEN[left] : null;
  const closeType = Object.prototype.hasOwnProperty.call(DELIM_TO_TOKEN, right) ? DELIM_TO_TOKEN[right] : null;
  if (openType === 'bar' && closeType === 'bar') return { open: { type: 'bar' }, close: { type: 'bar' } };
  if (openType && closeType) return { open: { type: openType }, close: { type: closeType } };
  if (openType && !closeType) return { open: { type: openType }, close: { type: openType === 'lbrace' ? 'rbrace' : openType } };
  if (!openType && closeType) return { open: { type: closeType === 'rbrace' ? 'lbrace' : closeType }, close: { type: closeType } };
  return null;
}

function charToToken(ch, pos) {
  const simple = (type, extra = {}) => ({ type, pos, end: pos + 1, ...extra });
  switch (ch) {
    case '+': return simple('op', { value: '+' });
    case '-': case '−': case '–': case '—': return simple('op', { value: '-' });
    case '*': case '×': case '·': case '⋅': case '∗': case '∙': return simple('op', { value: '*' });
    case '/': case '÷': case '∕': return simple('op', { value: '/' });
    case '^': return simple('op', { value: '^' });
    case '_': return simple('op', { value: '_' });
    case '!': return simple('postfix', { value: '!' });
    case '%': return simple('postfix', { value: '%' });
    case '°': case '∘': return simple('postfix', { value: '°' });
    case '(': return simple('lparen');
    case ')': return simple('rparen');
    case '[': return simple('lbracket');
    case ']': return simple('rbracket');
    case '⟨': return simple('langle');
    case '⟩': return simple('rangle');
    case '⌊': return simple('lfloor');
    case '⌋': return simple('rfloor');
    case '⌈': return simple('lceil');
    case '⌉': return simple('rceil');
    case '|': case '‖': return simple('bar');
    case ',': return simple('comma');
    case ';': return simple('semicolon');
    case '=': return simple('rel', { value: '=' });
    case '<': return simple('rel', { value: '<' });
    case '>': return simple('rel', { value: '>' });
    case '≤': return simple('rel', { value: '<=' });
    case '≥': return simple('rel', { value: '>=' });
    case '≠': return simple('rel', { value: '!=' });
    case '≈': return simple('rel', { value: '≈' });
    case '→': return simple('rel', { value: '->' });
    case '√': return simple('rootop', { index: null });
    case '∛': return simple('rootop', { index: 3 });
    case '∜': return simple('rootop', { index: 4 });
    case '∑': return simple('bigop', { op: '∑' });
    case '∏': return simple('bigop', { op: '∏' });
    case '∫': return simple('bigop', { op: '∫' });
    case '∂': return { type: 'ident', value: 'partial', raw: 'partial', pos, end: pos + 1 };
    case '∞': return { type: 'ident', value: 'inf', raw: 'inf', pos, end: pos + 1 };
    case '\u2061': return null; // invisible function application
    default: return null;
  }
}

function flattenNode(node, ctx, out) {
  if (node == null) return;
  if (typeof node === 'string') {
    for (const ch of [...node]) out.push(ch === ' ' ? { kind: 'space' } : { kind: 'char', ch });
    return;
  }
  if (Array.isArray(node)) {
    node.forEach((n, i) => flattenNode(n, { ...ctx, path: [...ctx.path, i] }, out));
    return;
  }
  if (typeof node !== 'object') return;
  switch (node.type) {
    case 'math':
    case 'row':
      (node.children || []).forEach((n, i) => flattenNode(n, childCtx(ctx, 'children', i), out));
      return;
    case 'char': {
      const value = String(node.value ?? '');
      if (node.role === 'space' || value === '\u00a0') { out.push({ kind: 'space' }); return; }
      for (const ch of [...value]) out.push(ch === ' ' ? { kind: 'space' } : { kind: 'char', ch });
      return;
    }
    case 'text': {
      const text = String(node.text ?? '');
      if (node.role === 'function') {
        if (text.trim()) out.push({ kind: 'ident', text: text.trim() });
        return;
      }
      for (const ch of [...text]) out.push(ch === ' ' ? { kind: 'space' } : { kind: 'char', ch });
      return;
    }
    case 'space':
      out.push({ kind: 'space' });
      return;
    case 'template':
      flattenTemplate(node, ctx, out);
      return;
    case 'matrix':
      flattenMatrix(node, ctx, out);
      return;
    case 'pile':
      flattenPile(node, ctx, out);
      return;
    case 'lines':
      flattenPile({ rows: node.lines || [] }, ctx, out);
      return;
    case 'fence': {
      flattenFence(node, ctx, out);
      return;
    }
    case 'accent': {
      const arg = parseEditorNodes(node.slots?.[0] || [], childCtx(ctx, 'slots', 0));
      out.push({ kind: 'token', token: { type: 'ir', node: { type: 'accent', kind: node.props?.kind || node.kind || 'hat', arg } } });
      return;
    }
    case 'overunder': {
      const body = parseEditorNodes(node.slots?.[0] || [], childCtx(ctx, 'slots', 0));
      const annotation = (node.slots?.[1] || []).length ? parseEditorNodes(node.slots[1], childCtx(ctx, 'slots', 1)) : null;
      out.push({ kind: 'token', token: { type: 'ir', node: { type: 'overunder', kind: node.props?.kind || node.kind || 'overline', body, annotation } } });
      return;
    }
    case 'arrow':
      out.push({ kind: 'token', token: { type: 'rel', value: '->' } });
      return;
    case 'box':
    case 'strike': {
      (node.slots?.[0] || []).forEach((n, i) => flattenNode(n, childCtx(ctx, 'slots', 0), out));
      return;
    }
    case 'chem-structure':
    case 'orbital':
    case 'lewis':
      throw adapterError('unsupported_node', `Node "${node.type}" cannot be used as a calculator expression`, ctx);
    default:
      throw adapterError('unsupported_node', `Unknown editor node type "${String(node.type)}"`, ctx);
  }
}

function flattenFence(node, ctx, out) {
  const slots = node.slots || [];
  const delims = openCloseForFence(node.props?.left, node.props?.right);
  if (!delims) {
    slots.forEach((slot, i) => {
      if (i > 0) out.push({ kind: 'token', token: { type: 'bar' } });
      flattenNodesInto(slot || [], childCtx(ctx, 'slots', i), out);
    });
    return;
  }
  out.push({ kind: 'token', token: { ...delims.open } });
  slots.forEach((slot, i) => {
    if (i > 0) out.push({ kind: 'token', token: { type: 'bar' } });
    flattenNodesInto(slot || [], childCtx(ctx, 'slots', i), out);
  });
  out.push({ kind: 'token', token: { ...delims.close } });
}

function flattenNodesInto(nodes, ctx, out) {
  (nodes || []).forEach((n, i) => flattenNode(n, childCtx(ctx, 'slots', i), out));
}

function flattenMatrix(node, ctx, out) {
  const env = node.props?.env;
  const alignLike = env === 'aligned' || env === 'alignedat' || env === 'split' || env === 'gathered';
  const rows = (node.rows || []).map((row, r) => {
    const rawCells = (row.cells || (Array.isArray(row) ? row : []));
    let cellNodesList = rawCells.map((cell) => (Array.isArray(cell) ? cell : []));
    if (alignLike && cellNodesList.length > 1) {
      const merged = [];
      for (const cell of cellNodesList) {
        const first = stripSpaces(cell)[0];
        const firstText = first && first.type === 'char' ? first.value : first && first.type === 'text' ? first.text : null;
        if (merged.length && firstText && '=<>≤≥≠≈'.includes(firstText)) {
          merged[merged.length - 1] = [...merged[merged.length - 1], ...cell];
        } else merged.push(cell);
      }
      cellNodesList = merged;
    }
    return cellNodesList.map((cellNodes, c) => parseEditorNodes(cellNodes, { ...ctx, path: [...ctx.path, 'rows', r, 'cells', c] }));
  });
  const fence = node.props?.fence || 'paren';
  out.push({ kind: 'token', token: { type: 'ir', node: { type: 'matrix', fence, rows } } });
}

function flattenPile(node, ctx, out) {
  const rows = (node.rows || []).map((row, r) => parseEditorNodes(Array.isArray(row) ? row : [], { ...ctx, path: [...ctx.path, 'rows', r] }));
  if (rows.length === 1) out.push({ kind: 'token', token: { type: 'ir', node: rows[0] } });
  else out.push({ kind: 'token', token: { type: 'ir', node: { type: 'list', items: rows } } });
}

function flattenTemplate(node, ctx, out) {
  const t = node.template;
  const slots = node.slots || [];
  const slotCtx = (i) => ({ ...ctx, path: [...ctx.path, 'slots', i] });
  const slotIR = (i) => parseEditorNodes(slots[i] || [], slotCtx(i));
  const slotTokens = (i) => editorNodesToTokens(slots[i] || [], slotCtx(i));
  switch (t) {
    case 'frac': {
      const deriv = matchDerivativeAst(node);
      if (deriv) {
        out.push({
          kind: 'token',
          token: {
            type: 'derivop',
            variable: deriv.variable,
            orderTokens: deriv.orderNodes ? editorNodesToTokens(deriv.orderNodes, slotCtx(0)) : null,
            bodyTokens: deriv.bodyNodes ? editorNodesToTokens(deriv.bodyNodes, slotCtx(0)) : null,
          },
        });
        return;
      }
      const num = slotIR(0);
      const den = slotIR(1);
      out.push({ kind: 'token', token: { type: 'ir', node: { type: 'op', op: '/', args: [num, den] } } });
      return;
    }
    case 'root': {
      const radicand = slotIR(0);
      const hasIndex = Boolean(node.props?.index) && (slots[1] || []).length > 0;
      const index = hasIndex ? slotIR(1) : null;
      out.push({ kind: 'token', token: { type: 'ir', node: { type: 'root', index, radicand } } });
      return;
    }
    case 'scripts': {
      const base = slots[0] || [];
      const sub = slots[1] || [];
      const sup = slots[2] || [];
      const fnName = functionNameOfNodes(base);
      if (fnName === 'lim' && stripSpaces(sub).length) {
        out.push({ kind: 'token', token: { type: 'bigop', op: 'lim', subTokens: slotTokens(1), supTokens: (sup || []).length ? slotTokens(2) : null } });
        return;
      }
      if (isDegreeMark(sup) && !stripSpaces(sub).length) {
        flattenNodesInto(base, slotCtx(0), out);
        out.push({ kind: 'token', token: { type: 'postfix', value: '°' } });
        return;
      }
      if (fnName && stripSpaces(sup).length && !stripSpaces(sub).length) {
        out.push({ kind: 'token', token: { type: 'funcpow', name: fnName, expTokens: slotTokens(2) } });
        return;
      }
      if (fnName === 'log' && stripSpaces(sub).length && !stripSpaces(sup).length) {
        out.push({ kind: 'token', token: { type: 'funcsub', name: 'log', subTokens: slotTokens(1) } });
        return;
      }
      if (fnName && stripSpaces(sub).length && !stripSpaces(sup).length) {
        throw adapterError('unsupported_notation', `Function ${fnName} with a subscript is not supported; write ${fnName}(x, …)`, ctx);
      }
      const closeBase = stripSpaces(base).length === 1 ? stripSpaces(base)[0] : null;
      const closeText = closeBase ? (closeBase.type === 'char' ? closeBase.value : closeBase.type === 'text' ? closeBase.text : null) : null;
      if (closeText && [')', ']', '⟩', '⌋', '⌉'].includes(closeText)) {
        const closeType = { ')': 'rparen', ']': 'rbracket', '⟩': 'rangle', '⌋': 'rfloor', '⌉': 'rceil' }[closeText];
        out.push({ kind: 'token', token: { type: closeType } });
        if (stripSpaces(sub).length) {
          out.push({ kind: 'token', token: { type: 'op', value: '_' } });
          out.push({ kind: 'token', token: { type: 'group', tokens: editorNodesToTokens(sub, slotCtx(1)) } });
        }
        if (stripSpaces(sup).length) {
          out.push({ kind: 'token', token: { type: 'op', value: '^' } });
          out.push({ kind: 'token', token: { type: 'group', tokens: editorNodesToTokens(sup, slotCtx(2)) } });
        }
        return;
      }
      const baseIR = parseEditorNodes(base, slotCtx(0));
      let subIR = stripSpaces(sub).length ? slotIR(1) : null;
      const supIR = stripSpaces(sup).length ? slotIR(2) : null;
      if (subIR && subIR.type === 'list') subIR = { type: 'vector', items: subIR.items };
      let node2;
      if (subIR && supIR) node2 = { type: 'op', op: '^', args: [{ type: 'sub', base: baseIR, sub: subIR }, supIR] };
      else if (supIR) node2 = { type: 'op', op: '^', args: [baseIR, supIR] };
      else if (subIR) node2 = { type: 'sub', base: baseIR, sub: subIR };
      else node2 = baseIR;
      out.push({ kind: 'token', token: { type: 'ir', node: node2 } });
      return;
    }
    case 'nary':
      flattenNary(node, ctx, out);
      return;
    case 'fence':
      flattenFence(node, ctx, out);
      return;
    case 'accent': {
      const arg = slotIR(0);
      out.push({ kind: 'token', token: { type: 'ir', node: { type: 'accent', kind: node.props?.kind || node.kind || 'hat', arg } } });
      return;
    }
    case 'overunder': {
      const body = slotIR(0);
      const annotation = stripSpaces(slots[1] || []).length ? slotIR(1) : null;
      out.push({ kind: 'token', token: { type: 'ir', node: { type: 'overunder', kind: node.props?.kind || node.kind || 'overline', body, annotation } } });
      return;
    }
    case 'arrow':
      out.push({ kind: 'token', token: { type: 'rel', value: '->' } });
      return;
    case 'box':
    case 'strike':
      flattenNodesInto(slots[0] || [], slotCtx(0), out);
      return;
    case 'mixed': {
      const whole = slotIR(0);
      const numNode = slotIR(1);
      const den = slotIR(2);
      out.push({ kind: 'token', token: { type: 'ir', node: { type: 'op', op: '+', args: [whole, { type: 'op', op: '/', args: [numNode, den] }] } } });
      return;
    }
    case 'binom': {
      const n = slotIR(0);
      const k = slotIR(1);
      out.push({ kind: 'token', token: { type: 'ir', node: { type: 'call', name: 'nCr', args: [n, k] } } });
      return;
    }
    case 'longdiv': {
      const dividend = slotIR(0);
      const divisor = slotIR(1);
      out.push({ kind: 'token', token: { type: 'ir', node: { type: 'op', op: '/', args: [dividend, divisor] } } });
      return;
    }
    case 'chem-equation':
    case 'chem-formula': {
      const raw = (node.props?.source && String(node.props.source).trim()) || chemRawFromNodes(slots[0] || []);
      if (!raw) throw adapterError('empty_node', 'Chemistry expression is empty', ctx);
      out.push({ kind: 'token', token: { type: 'ir', node: { type: 'chem', raw } } });
      return;
    }
    case 'phantom':
      return;
    default:
      throw adapterError('unsupported_node', `Template "${t}" cannot be converted to a calculator expression`, ctx);
  }
}

function extractLimitAst(subNodes, ctx) {
  let nodes = stripSpaces(subNodes);
  let direction = 'both';
  if (nodes.length) {
    const last = nodes[nodes.length - 1];
    if (last.type === 'template' && last.template === 'scripts' && stripSpaces(last.slots?.[2] || []).length && !stripSpaces(last.slots?.[1] || []).length) {
      const supText = plainTextOf(last.slots[2]).trim();
      if (supText === '+' || supText === '−' || supText === '-') {
        direction = supText === '+' ? 'right' : 'left';
        nodes = [...nodes.slice(0, -1), ...(last.slots[0] || [])];
      }
    } else {
      const s = last.type === 'char' ? last.value : last.type === 'text' ? last.text : '';
      if (s === '+' || s === '−' || s === '-') {
        direction = s === '+' ? 'right' : 'left';
        nodes = nodes.slice(0, -1);
      }
    }
  }
  if (!nodes.length) throw adapterError('invalid_limit', 'Limit subscript is empty', ctx);
  let rel;
  try {
    rel = parseEditorNodes(nodes, { ...ctx, path: [...ctx.path, 'sub'] });
  } catch (err) {
    throw adapterError('invalid_limit', 'Limit subscript must have the form x → a', ctx);
  }
  if (!rel || rel.type !== 'relation' || rel.op !== '->' || rel.left.type !== 'sym') {
    throw adapterError('invalid_limit', 'Limit subscript must have the form x → a', ctx);
  }
  return { variable: rel.left.name, target: rel.right, direction };
}

function flattenNary(node, ctx, out) {
  const props = node.props || {};
  const op = props.op || '∑';
  const slots = node.slots || [];
  const bodyNodes = slots[0] || [];
  const subNodes = slots[1] || [];
  const supNodes = slots[2] || [];
  const subCtx = { ...ctx, path: [...ctx.path, 'slots', 1] };
  const supCtx = { ...ctx, path: [...ctx.path, 'slots', 2] };
  const bodyCtx = { ...ctx, path: [...ctx.path, 'slots', 0] };
  if (op === '∫' || props.integral) {
    const trimmed = stripTrailingSpaces(bodyNodes);
    let variable = null;
    let integrandNodes = bodyNodes;
    const n = trimmed.length;
    if (n >= 1) {
      const last = trimmed[n - 1];
      const s = last.type === 'char' ? last.value : last.type === 'text' ? last.text : null;
      const m = s ? /^d(\p{L})$/u.exec(s) : null;
      if (m) {
        variable = canonicalSymbolName(m[1]);
        integrandNodes = trimmed.slice(0, n - 1);
      } else if (n >= 2) {
        const prev = trimmed[n - 2];
        const ps = prev.type === 'char' ? prev.value : prev.type === 'text' ? prev.text : null;
        const vs = singleLetterVarNode(last);
        if (ps === 'd' && vs) {
          variable = vs;
          integrandNodes = trimmed.slice(0, n - 2);
        }
      }
    }
    const integrand = integrandNodes.length ? parseEditorNodes(integrandNodes, bodyCtx) : { type: 'num', value: '1' };
    const lower = stripSpaces(subNodes).length ? parseEditorNodes(subNodes, subCtx) : null;
    const upper = stripSpaces(supNodes).length ? parseEditorNodes(supNodes, supCtx) : null;
    out.push({ kind: 'token', token: { type: 'ir', node: { type: 'integral', lower, upper, variable, integrand } } });
    return;
  }
  if (op === '∑' || op === '∏' || op === 'sum' || op === 'prod') {
    const lower = stripSpaces(subNodes).length ? parseEditorNodes(subNodes, subCtx) : null;
    const upper = stripSpaces(supNodes).length ? parseEditorNodes(supNodes, supCtx) : null;
    const body = parseEditorNodes(bodyNodes, bodyCtx);
    out.push({
      kind: 'token',
      token: {
        type: 'ir',
        node: { type: op === '∑' || op === 'sum' ? 'sum' : 'product', lower, upper, variable: null, body },
      },
    });
    return;
  }
  if (op === 'lim') {
    const spec = extractLimitAst(subNodes, subCtx);
    const body = parseEditorNodes(bodyNodes, bodyCtx);
    out.push({ kind: 'token', token: { type: 'ir', node: { type: 'limit', variable: spec.variable, target: spec.target, direction: spec.direction, body } } });
    return;
  }
  throw adapterError('unsupported_node', `Operator "${op}" is not supported by the calculator input adapter`, ctx);
}

function scanItems(items, ctx) {
  const tokens = [];
  let identBuf = '';
  let identStart = 0;
  let numBuf = '';
  let numStart = 0;
  let offset = 0;
  const flushIdent = () => {
    if (identBuf) {
      tokens.push({ type: 'ident', value: identBuf, raw: identBuf, pos: identStart, end: offset });
      identBuf = '';
    }
  };
  const flushNum = () => {
    if (numBuf) {
      let value;
      try {
        value = canonicalizeDecimal(numBuf);
      } catch (err) {
        throw adapterError('invalid_number', `Invalid number "${numBuf}"`, ctx);
      }
      tokens.push({ type: 'num', value, raw: numBuf, pos: numStart, end: offset });
      numBuf = '';
    }
  };
  const flushAll = () => { flushIdent(); flushNum(); };
  for (let idx = 0; idx < items.length; idx++) {
    const item = items[idx];
    if (item.kind === 'space') { flushAll(); offset += 1; continue; }
    if (item.kind === 'token') {
      flushAll();
      tokens.push({ ...item.token, pos: offset, end: offset + 1 });
      offset += 1;
      continue;
    }
    if (item.kind === 'ident') {
      flushAll();
      tokens.push({ type: 'ident', value: item.text, raw: item.text, pos: offset, end: offset + item.text.length });
      offset += item.text.length;
      continue;
    }
    const ch = item.ch;
    const pos = offset;
    offset += 1;
    if (LETTER_RE.test(ch)) {
      if (numBuf === '0' && /[xXbBoO]/.test(ch)) {
        const kind = ch.toLowerCase();
        const base = kind === 'x' ? 16 : kind === 'b' ? 2 : 8;
        const re = base === 16 ? /^[0-9a-fA-F]$/ : base === 2 ? /^[01]$/ : /^[0-7]$/;
        let k = idx + 1;
        let digits = '';
        while (k < items.length && items[k].kind === 'char' && re.test(items[k].ch)) {
          digits += items[k].ch;
          k += 1;
        }
        if (digits.length) {
          const raw = numBuf + ch + digits;
          const value = BigInt(`0${kind}${digits}`).toString(10);
          numBuf = '';
          flushIdent();
          tokens.push({ type: 'num', value, raw, pos: numStart, end: offset + digits.length });
          offset += digits.length;
          idx = k - 1;
          continue;
        }
      }
      flushNum();
      if (!identBuf) identStart = pos;
      identBuf += ch;
      continue;
    }
    if (/[0-9]/.test(ch)) {
      if (identBuf) {
        let k = idx + 1;
        let digits = ch;
        while (k < items.length && items[k].kind === 'char' && /[0-9]/.test(items[k].ch)) {
          digits += items[k].ch;
          k += 1;
        }
        if (FUNCTION_LOOKUP.has((identBuf + digits).toLowerCase())) {
          identBuf += digits;
          offset += digits.length - 1;
          idx = k - 1;
          continue;
        }
      }
      flushIdent();
      if (!numBuf) numStart = pos;
      numBuf += ch;
      continue;
    }
    if (ch === '.') {
      const next = items[idx + 1];
      const nextIsDigit = next && next.kind === 'char' && /[0-9]/.test(next.ch);
      if (numBuf) { numBuf += '.'; continue; }
      flushIdent();
      if (nextIsDigit) { numStart = pos; numBuf = '.'; continue; }
      throw adapterError('unexpected_character', 'Unexpected "."', ctx);
    }
    flushAll();
    if (ch === '…' || ch === '⋯' || ch === '⋮' || ch === '⋱') {
      throw adapterError('unsupported_token', `Ellipsis "${ch}" is not supported in calculator expressions`, ctx);
    }
    const tok = charToToken(ch, pos);
    if (!tok) throw adapterError('unexpected_character', `Unexpected character "${ch}"`, ctx);
    tokens.push(tok);
  }
  flushAll();
  return tokens;
}

function cleanParseMessage(message) {
  return String(message || 'Invalid expression').replace(/ at (?:line \d+, column \d+|position \d+)$/, '');
}

function editorNodesToTokens(nodes, ctx) {
  const items = [];
  (nodes || []).forEach((n, i) => flattenNode(n, childCtx(ctx, 'nodes', i), items));
  return scanItems(items, ctx);
}

function parseEditorNodes(nodes, ctx) {
  const tokens = editorNodesToTokens(nodes, ctx);
  if (tokens.length === 0) throw adapterError('empty_input', 'Expected an expression', ctx);
  try {
    return parseTokens(tokens, { ...ctx.opts, source: null });
  } catch (err) {
    if (err instanceof CalcInputError) {
      throw adapterError(err.code || 'invalid_expression', cleanParseMessage(err.message), ctx);
    }
    throw err;
  }
}

/**
 * Convert an editor AST document (or node / node array) into canonical IR.
 * Options: `functions`, `variables` (names that must not be split into
 * single-letter products), `maxDepth`.
 */
export function fromEditorAst(input, opts = {}) {
  const ctx = { opts: opts || {}, path: [] };
  if (typeof input === 'string') {
    throw adapterError('invalid_editor_ast', 'fromEditorAst expects an editor AST object, not a string', ctx);
  }
  let nodes;
  if (Array.isArray(input)) nodes = input;
  else if (input && input.type === 'math') nodes = input.children || [];
  else if (input && input.type === 'row') nodes = input.children || [];
  else if (input && input.type) nodes = [input];
  else throw adapterError('invalid_editor_ast', 'Expected an editor AST node, array or document', ctx);
  const tokens = editorNodesToTokens(nodes, ctx);
  if (tokens.length === 0) throw adapterError('empty_input', 'The equation is empty', ctx);
  try {
    return parseTokens(tokens, { ...(opts || {}), source: null });
  } catch (err) {
    if (err instanceof CalcInputError) {
      throw adapterError(err.code || 'invalid_expression', cleanParseMessage(err.message), ctx);
    }
    throw err;
  }
}

// ---------------------------------------------------------------------------
// IR -> editor AST
// ---------------------------------------------------------------------------

function mkChar(value, role) {
  return { type: 'char', value, role: role || roleForChar(value) };
}

function mkChars(text) {
  return [...String(text)].map((c) => mkChar(c));
}

function mkText(text, role = 'function') {
  return { type: 'text', text: String(text), role };
}

function mkSpace() {
  return { type: 'space', width: 'thin' };
}

function mkFence(left, right, body) {
  return { type: 'template', template: 'fence', slots: [body], props: { left, right } };
}

function mkFrac(num, den) {
  return { type: 'template', template: 'frac', slots: [num, den], props: { variant: 'bar' } };
}

function mkRoot(rad, index) {
  return { type: 'template', template: 'root', slots: index ? [rad, index] : [rad], props: { index: Boolean(index) } };
}

function mkScripts(base, sub, sup) {
  return {
    type: 'template',
    template: 'scripts',
    slots: [base || [], sub || [], sup || []],
    props: { hasSub: Boolean(sub && sub.length), hasSup: Boolean(sup && sup.length) },
  };
}

function mkMatrix(rows, fence) {
  const f = fence || 'paren';
  const props = f === 'braceLeft'
    ? { align: 'l', fence: f, env: 'cases' }
    : { align: 'c', fence: f };
  return { type: 'matrix', rows: rows.map((cells) => ({ cells })), props };
}

function mkNary(op, body, sub, sup, props = {}) {
  return {
    type: 'template',
    template: 'nary',
    slots: [body || [], sub || [], sup || [], [], []],
    props: { op, limits: 'auto', integral: op === '∫', ...props },
  };
}

function mkAccent(kind, body) {
  return { type: 'template', template: 'accent', slots: [body], props: { kind } };
}

function mkOverunder(kind, body, annotation) {
  return { type: 'template', template: 'overunder', slots: annotation ? [body, annotation] : [body], props: { kind } };
}

function mkChem(raw, kind) {
  return {
    type: 'template',
    template: kind === 'formula' ? 'chem-formula' : 'chem-equation',
    slots: [[{ type: 'text', text: raw, role: 'chem' }]],
    props: { source: raw },
  };
}

const RELATION_CHARS = { '=': '=', '<': '<', '>': '>', '<=': '≤', '>=': '≥', '!=': '≠', '≈': '≈', '->': '→' };

function symbolDisplayNodes(name) {
  if (NAME_TO_GREEK[name]) return [mkChar(NAME_TO_GREEK[name], 'variable')];
  if (name === 'inf') return [mkChar('∞', 'symbol')];
  const chars = [...String(name)];
  if (chars.length === 1) return [mkChar(chars[0], LETTER_RE.test(chars[0]) ? 'variable' : roleForChar(chars[0]))];
  return chars.map((c) => mkChar(c, LETTER_RE.test(c) ? 'variable' : roleForChar(c)));
}

function joinWithComma(arrays) {
  const out = [];
  arrays.forEach((arr, i) => {
    if (i > 0) out.push(mkChar(',', 'punctuation'));
    out.push(...arr);
  });
  return out;
}

function callParens(args, opts) {
  return [mkFence('(', ')', joinWithComma(args.map((a) => renderNode(a, opts))))];
}

function isCloseParenTemplate(node) {
  return Boolean(node && node.type === 'template' && node.template === 'fence'
    && (node.props?.right === ')' || node.props?.right === ']' || node.props?.right === '⟩'));
}

function isOpenParenTemplate(node) {
  return Boolean(node && node.type === 'template' && node.template === 'fence' && node.props?.left === '(');
}

function startsWithNegative(parts) {
  const first = parts[0];
  return Boolean(first && first.type === 'char' && (first.value === '−' || first.value === '-'));
}

function canJuxtapose(a, b, leftParts, rightParts, opts) {
  if (!leftParts.length || !rightParts.length) return false;
  const first = rightParts[0];
  if (startsWithNegative(rightParts)) return false;
  const rightStartsPrimary = (() => {
    if (!first) return false;
    if (first.type === 'char') return LETTER_RE.test(first.value);
    if (first.type === 'text') return true;
    if (first.type === 'matrix') return true;
    if (first.type === 'template') return ['fence', 'root', 'frac', 'scripts', 'accent'].includes(first.template);
    return false;
  })();
  if (!rightStartsPrimary) return false;
  if (a.type === 'num' && !a.value.startsWith('-')) return true;
  const last = leftParts[leftParts.length - 1];
  if (isCloseParenTemplate(last)) return true;
  if (last && last.type === 'char' && (last.value === ')' || last.value === ']' || last.value === '⟩')) return true;
  if (a.type === 'sym' && [...a.name].length === 1 && !'fghFGH'.includes(a.name) && isOpenParenTemplate(first)) {
    const userFns = new Set((opts?.functions || []).map(String));
    if (!userFns.has(a.name)) return true;
  }
  return false;
}

const CALCULUS_TYPES = new Set(['integral', 'sum', 'product', 'limit', 'derivative']);

function renderWithPrec(node, minPrec, opts) {
  const parts = renderNode(node, opts);
  if (precedenceOf(node) < minPrec || (minPrec > 0 && CALCULUS_TYPES.has(node.type))) {
    return [mkFence('(', ')', parts)];
  }
  return parts;
}

function renderCall(node, opts) {
  const name = node.name;
  if (name === 'abs' && node.args.length === 1) {
    const body = renderNode(node.args[0], opts);
    const first = body[0];
    const startsWithBar = first && first.type === 'template' && first.template === 'fence' && first.props?.left === '|';
    if (!startsWithBar) return [mkFence('|', '|', body)];
    return [mkText('abs', 'function'), ...callParens(node.args, opts)];
  }
  const inverse = Object.entries(INVERSE_FUNCTIONS).find(([, inverseName]) => inverseName === name);
  if (inverse && node.args.length === 1) {
    const script = mkScripts([mkText(inverse[0], 'function')], [], [mkChar('−', 'operator'), mkChar('1', 'number')]);
    return [script, ...callParens(node.args, opts)];
  }
  return [mkText(name, 'function'), ...callParens(node.args, opts)];
}

function isAtomicRendered(parts) {
  if (!parts || parts.length !== 1) return false;
  const p = parts[0];
  if (p.type === 'char') return true;
  if (p.type === 'template') return ['fence', 'root', 'frac', 'scripts', 'accent'].includes(p.template);
  if (p.type === 'matrix' || p.type === 'space') return true;
  return false;
}

function renderScriptBase(baseNode, opts) {
  const parts = renderWithPrec(baseNode, 6, opts);
  return isAtomicRendered(parts) ? parts : [mkFence('(', ')', parts)];
}

function renderNode(input, opts) {
  const node = canonicalize(input);
  switch (node.type) {
    case 'num': {
      if (node.value.startsWith('-')) return [mkChar('−', 'operator'), ...mkChars(node.value.slice(1))];
      return mkChars(node.value);
    }
    case 'sym':
      return symbolDisplayNodes(node.name);
    case 'neg':
      return [mkChar('−', 'operator'), ...renderWithPrec(node.arg, 5, opts)];
    case 'op': {
      const [a, b] = node.args;
      if (node.op === '/') return [mkFrac(renderNode(a, opts), renderNode(b, opts))];
      if (node.op === '^') {
        if (a.type === 'sub') {
          return [mkScripts(renderScriptBase(a.base, opts), renderNode(a.sub, opts), renderNode(b, opts))];
        }
        if (a.type === 'call' && a.name !== 'abs' && a.args.length === 1 && FUNCTION_LOOKUP.has(a.name.toLowerCase())) {
          const script = mkScripts([mkText(a.name, 'function')], [], renderNode(b, opts));
          return [script, ...callParens(a.args, opts)];
        }
        if (a.type === 'call') {
          return [mkScripts([mkFence('(', ')', renderNode(a, opts))], [], renderNode(b, opts))];
        }
        return [mkScripts(renderScriptBase(a, opts), [], renderWithPrec(b, 5, opts))];
      }
      if (node.op === 'mod') {
        return [mkText('mod', 'function'), ...callParens([a, b], opts)];
      }
      const left = renderWithPrec(a, node.op === '+' || node.op === '-' ? 2 : 3, opts);
      const right = renderWithPrec(b, node.op === '+' || node.op === '-' ? 3 : 4, opts);
      if (node.op === '+') return [...left, mkChar('+', 'operator'), ...right];
      if (node.op === '-') return [...left, mkChar('−', 'operator'), ...right];
      if (canJuxtapose(a, b, left, right, opts)) return [...left, ...right];
      return [...left, mkChar('×', 'operator'), ...right];
    }
    case 'factorial':
      return [...renderWithPrec(node.arg, 6, opts), mkChar('!', 'symbol')];
    case 'percent':
      return [...renderWithPrec(node.arg, 6, opts), mkChar('%', 'symbol')];
    case 'degree':
      return [...renderWithPrec(node.arg, 6, opts), mkChar('°', 'symbol')];
    case 'call':
      return renderCall(node, opts);
    case 'root':
      return [mkRoot(renderNode(node.radicand, opts), node.index ? renderNode(node.index, opts) : null)];
    case 'sub':
      return [mkScripts(renderScriptBase(node.base, opts), renderNode(node.sub, opts), [])];
    case 'matrix':
      return [mkMatrix(node.rows.map((row) => row.map((cell) => renderNode(cell, opts))), node.fence)];
    case 'vector':
      return [mkFence('⟨', '⟩', joinWithComma(node.items.map((item) => renderNode(item, opts))))];
    case 'list':
      return joinWithComma(node.items.map((item) => renderNode(item, opts)));
    case 'relation': {
      const opChar = RELATION_CHARS[node.op] || node.op;
      return [...renderWithPrec(node.left, 2, opts), mkChar(opChar, 'relation'), ...renderWithPrec(node.right, 2, opts)];
    }
    case 'solution': {
      const varNodes = symbolDisplayNodes(node.variable);
      if (opts.repeatVariable) {
        const out = [];
        node.values.forEach((value, index) => {
          if (index > 0) out.push(mkChar(',', 'punctuation'));
          out.push(...varNodes, mkChar('=', 'relation'), ...renderWithPrec(value, 2, opts));
        });
        return out;
      }
      const out = [...varNodes, mkChar('=', 'relation')];
      node.values.forEach((value, index) => {
        if (index > 0) out.push(mkChar(',', 'punctuation'));
        out.push(...renderWithPrec(value, 2, opts));
      });
      return out;
    }
    case 'integral': {
      let body = renderNode(node.integrand, opts);
      if (node.variable) {
        body = [...body, mkSpace(), mkChar('d', 'variable'), ...symbolDisplayNodes(node.variable)];
      }
      return [mkNary('∫', body, node.lower ? renderNode(node.lower, opts) : [], node.upper ? renderNode(node.upper, opts) : [], { limits: 'scripts', integral: true })];
    }
    case 'sum':
    case 'product': {
      const sub = node.variable && node.lower
        ? [...symbolDisplayNodes(node.variable), mkChar('=', 'relation'), ...renderNode(node.lower, opts)]
        : node.lower ? renderNode(node.lower, opts) : [];
      const sup = node.upper ? renderNode(node.upper, opts) : [];
      return [mkNary(node.type === 'sum' ? '∑' : '∏', renderNode(node.body, opts), sub, sup)];
    }
    case 'limit': {
      let targetNodes = renderNode(node.target, opts);
      if (node.direction === 'right' || node.direction === 'left') {
        const sign = node.direction === 'right' ? '+' : '−';
        const base = isAtomicRendered(targetNodes) ? targetNodes : [mkFence('(', ')', targetNodes)];
        targetNodes = [mkScripts(base, [], [mkChar(sign, 'operator')])];
      }
      const sub = [...symbolDisplayNodes(node.variable), mkChar('→', 'relation'), ...targetNodes];
      return [mkNary('lim', renderNode(node.body, opts), sub, [], { limits: 'abovebelow', operatorText: true })];
    }
    case 'derivative': {
      const orderIsOne = node.order.type === 'num' && node.order.value === '1';
      const numNodes = orderIsOne
        ? [mkChar('d', 'variable')]
        : [mkScripts([mkChar('d', 'variable')], [], renderNode(node.order, opts))];
      const varNodes = symbolDisplayNodes(node.variable);
      const denNodes = orderIsOne
        ? [mkChar('d', 'variable'), ...varNodes]
        : [mkChar('d', 'variable'), mkScripts(varNodes, [], renderNode(node.order, opts))];
      const frac = mkFrac(numNodes, denNodes);
      const body = renderWithPrec(node.body, 3, opts);
      return [frac, ...body];
    }
    case 'accent':
      return [mkAccent(node.kind, renderNode(node.arg, opts))];
    case 'overunder':
      return [mkOverunder(node.kind, renderNode(node.body, opts), node.annotation ? renderNode(node.annotation, opts) : null)];
    case 'chem': {
      if (typeof opts.chemRenderer === 'function') {
        const rendered = opts.chemRenderer(node.raw, node.kind);
        if (Array.isArray(rendered)) {
          return [{
            type: 'template',
            template: node.kind === 'formula' ? 'chem-formula' : 'chem-equation',
            slots: [rendered],
            props: { source: node.raw },
          }];
        }
      }
      return [mkChem(node.raw, node.kind)];
    }
    default:
      throw new CalcAdapterError('unsupported_node', `Cannot render IR node type "${node.type}" to the editor`);
  }
}

/**
 * Convert canonical IR to editor AST nodes suitable for insertion at a caret.
 * Options: `repeatVariable` renders solutions as `x = 2, x = 3` instead of
 * `x = 2, 3`; `functions` lists user function names used by multiplication
 * juxtaposition decisions.
 */
export function toEditorNodes(ir, opts = {}) {
  return renderNode(ir, opts || {});
}

/** Convert canonical IR to a complete editor document `{ version, type: 'math', … }`. */
export function toEditorAst(ir, opts = {}) {
  const nodes = toEditorNodes(ir, opts);
  return { version: 1, type: 'math', style: opts.style === 'inline' ? 'inline' : 'display', children: nodes };
}

// ---------------------------------------------------------------------------
// Result coercion and insertion helpers
// ---------------------------------------------------------------------------

/** Coerce a calculator result (IR node, text, LaTeX, number, array or wrapper object) to canonical IR. */
export function coerceToIR(value, opts = {}) {
  if (value == null) throw new CalcAdapterError('invalid_result', 'No result to convert');
  if (typeof value === 'number' || typeof value === 'bigint') {
    return canonicalize({ type: 'num', value: canonicalizeDecimal(value) });
  }
  if (typeof value === 'string') {
    return parseCalculatorInput(value, opts);
  }
  if (Array.isArray(value)) {
    const items = value.map((v) => coerceToIR(v, opts));
    return canonicalize({ type: 'list', items });
  }
  if (typeof value === 'object') {
    if (typeof value.type === 'string') return canonicalize(value);
    for (const key of ['ir', 'exact', 'latex', 'text', 'value', 'decimal']) {
      if (value[key] != null) return coerceToIR(value[key], opts);
    }
  }
  throw new CalcAdapterError('invalid_result', 'Unsupported calculator result shape');
}

/** Convert any supported calculator result shape into an editor AST document. */
export function resultToEditorAst(result, opts = {}) {
  return toEditorAst(coerceToIR(result, opts), opts);
}

/**
 * Build the document for an "Insert into editor" action.
 *
 * mode:
 *   'auto'       expression if it is already an equation or the result is a
 *                solution/relation, otherwise "expression = result"
 *   'expression' the expression alone
 *   'result'     the result alone
 *   'equation'   expression = result (unless either side is already a solution)
 *
 * Returns `{ mode, ir, doc }`.
 */
export function buildInsertion(expression, result, opts = {}) {
  const exprIR = expression == null ? null : coerceToIR(expression, opts);
  const resIR = result == null ? null : coerceToIR(result, opts);
  const isSolutionLike = (ir) => Boolean(ir) && (
    ir.type === 'solution' || ir.type === 'relation'
    || (ir.type === 'list' && ir.items.length > 0 && ir.items.every((n) => n.type === 'relation' || n.type === 'solution'))
  );
  let mode = opts.mode || 'auto';
  if (mode === 'auto') {
    if (isSolutionLike(resIR)) mode = 'result';
    else if (isSolutionLike(exprIR)) mode = 'expression';
    else if (exprIR && resIR) mode = 'equation';
    else if (exprIR) mode = 'expression';
    else if (resIR) mode = 'result';
    else throw new CalcAdapterError('empty_insertion', 'Nothing to insert: both expression and result are empty');
  }
  let finalIR;
  if (mode === 'expression') {
    if (!exprIR) throw new CalcAdapterError('empty_insertion', 'An expression is required for this insertion mode');
    finalIR = exprIR;
  } else if (mode === 'result') {
    if (!resIR) throw new CalcAdapterError('empty_insertion', 'A result is required for this insertion mode');
    finalIR = resIR;
  } else if (mode === 'equation') {
    if (!exprIR || !resIR) throw new CalcAdapterError('empty_insertion', 'Both an expression and a result are required for this insertion mode');
    if (isSolutionLike(exprIR)) finalIR = exprIR;
    else if (isSolutionLike(resIR)) finalIR = resIR;
    else if (exprIR.type === 'list' || resIR.type === 'list') {
      throw new CalcAdapterError('invalid_equation', 'A list cannot be combined into an equation; insert the result on its own');
    } else finalIR = canonicalize({ type: 'relation', op: '=', left: exprIR, right: resIR });
  } else {
    throw new CalcAdapterError('invalid_mode', `Unknown insertion mode "${mode}"`);
  }
  const ir = canonicalize(finalIR);
  return { mode, ir, doc: toEditorAst(ir, opts) };
}

export default {
  fromEditorAst, toEditorAst, toEditorNodes, resultToEditorAst, buildInsertion, coerceToIR,
};

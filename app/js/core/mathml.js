/**
 * Presentation MathML 3 serializer + structural parser.
 * Our serializer embeds the canonical AST as an <annotation> so round-trips are
 * lossless; the parser also converts third-party Presentation MathML structurally.
 */
import * as A from './ast.js';

const XML_NS = 'http://www.w3.org/1998/Math/MathML';
const escXml = s => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const escAttr = escXml;

const BIG_OPS = new Set([...'∑∏∐∫∬∭⨌∮∯∰⋃⋂⋁⋀⨁⨂⨀⨄⨆']);
const ACCENT_GLYPHS = {
  dot: '˙', ddot: '¨', dddot: '⃛', hat: 'ˆ', widehat: 'ˆ', tilde: '˜', widetilde: '˜',
  bar: '¯', vec: '→', check: 'ˇ', breve: '˘', ring: '˚', overrightarrow: '→',
  overleftarrow: '←', overleftrightarrow: '↔',
};
const UNDER_ACCENT_GLYPHS = { underarrow: '→', underleftarrow: '←', underdot: '˙', undertilde: '˜', underline: '¯' };
const ARROW_GLYPHS = {
  rightarrow: '→', leftarrow: '←', leftrightarrow: '↔', Rightarrow: '⇒', Leftarrow: '⇐',
  Leftrightarrow: '⇔', mapsto: '↦', rightharpoonup: '⇀', leftharpoonup: '↼',
  rightharpoondown: '⇁', leftharpoondown: '↽',
  equilibrium: '⇌', leftrightharpoons: '⇋', rightleftarrows: '⇄', leftrightarrows: '⇆',
  equilibriumRight: '⇌', equilibriumLeft: '⇌',
  longrightarrow: '⟶', longleftarrow: '⟵', longleftrightarrow: '⟷',
  Longrightarrow: '⟹', Longleftarrow: '⟸', Longleftrightarrow: '⟺', longequal: '=' ,
};
const DELIMS = { paren: ['(', ')'], bracket: ['[', ']'], brace: ['{', '}'], bar: ['|', '|'], norm: ['‖', '‖'] };

function mathvariantForChar(n) {
  if (n.style === 'bold') return 'bold';
  if (n.style === 'italic') return 'italic';
  const role = n.role;
  if (role === 'vector' || role === 'matrix') return 'bold';
  if (role === 'tensor') return 'bold-italic';
  if (role === 'blackboard') return 'double-struck';
  if (role === 'fraktur') return 'fraktur';
  if (role === 'script') return 'script';
  if (role === 'mono') return 'monospace';
  if (role === 'sans') return 'sans-serif';
  if (role === 'function') return 'normal';
  if (role === 'number') return 'normal';
  if (role === 'text' || role === 'chem' || role === 'chem-state') return 'normal';
  if (role === 'variable') {
    const ch = n.value;
    if (/[\u0391-\u03a9]/u.test(ch)) return 'normal'; // uppercase Greek upright by convention
    if (/\p{L}/u.test(ch)) return 'italic';
    return 'normal';
  }
  return 'normal';
}

function serializeSequence(nodes, opts = {}, state = {}) {
  if (!nodes || !nodes.length) return '<mrow></mrow>';
  if (nodes.length === 1) return serializeNode(nodes[0], opts, state);
  return '<mrow>' + nodes.map(n => serializeNode(n, opts, state)).join('') + '</mrow>';
}

function serializeNode(n, opts = {}, state = {}) {
  if (!n) return '<mrow></mrow>';
  const colorAttr = n.color ? ` mathcolor="${escAttr(n.color)}"` : '';
  switch (n.type) {
    case 'char': {
      const ch = n.value;
      let tag = 'mi';
      if (/[0-9]/.test(ch)) tag = 'mn';
      else if (n.role === 'operator' || n.role === 'relation' || n.role === 'open' || n.role === 'close' || n.role === 'punctuation' || !/\p{L}/u.test(ch)) tag = 'mo';
      const variant = mathvariantForChar(n);
      const varAttr = (tag === 'mi' && variant !== 'italic') || (tag === 'mo' && n.role === 'variable') ? ` mathvariant="${variant}"` : '';
      // A bracket typed as a character is a plain, non-stretching character
      // (TeX's "(" ). Marked stretchy, Word paired it with other brackets
      // across the equation: f(x) … (matrix) pasted as "f(x" and a tall ")".
      // Brackets that do stretch are fence templates and matrix fences,
      // written below with stretchy="true".
      const stretch = (n.role === 'open' || n.role === 'close') && '()[]{}|‖⟨⟩⌊⌋⌈⌉⟦⟧'.includes(ch) ? ' stretchy="false"' : '';
      const fence = '';
      const form = n.role === 'operator' ? ' form="infix"' : '';
      return `<${tag}${varAttr}${stretch}${fence}${form}${colorAttr}>${escXml(ch)}</${tag}>`;
    }
    case 'text': {
      const variant = n.role === 'mono' ? ' mathvariant="monospace"' : n.role === 'sans' ? ' mathvariant="sans-serif"' : n.role === 'vector' ? ' mathvariant="bold"' : '';
      return `<mtext${variant}${colorAttr}>${escXml(n.text)}</mtext>`;
    }
    case 'space': {
      const w = { thin: 0.1667, medium: 0.2222, thick: 0.2778, quad: 1, negthin: -0.1667 }[n.width] ?? n.em ?? 0.1667;
      return `<mspace width="${w}em"/>`;
    }
    case 'template': return serializeTemplate(n, opts, state);
    case 'matrix': return serializeMatrix(n, opts, state);
    case 'pile': return serializePile(n, opts, state);
    case 'lines': return serializeLines(n, opts, state);
    case 'accent': return serializeAccent(n, opts, state);
    case 'overunder': return serializeOverunder(n, opts, state);
    case 'fence': {
      const left = n.props?.left ?? '(', right = n.props?.right ?? ')';
      const body = n.slots.length > 1
        ? n.slots.map((s, i) => (i ? `<mo stretchy="true" fence="true">${escXml(n.props?.middle || '|')}</mo>` : '') + serializeSequence(s, opts, state)).join('')
        : serializeSequence(n.slots[0] || [], opts, state);
      const l = left ? `<mo stretchy="true" fence="true" form="prefix">${escXml(left)}</mo>` : '<mo fence="true"></mo>';
      const r = right ? `<mo stretchy="true" fence="true" form="postfix">${escXml(right)}</mo>` : '<mo fence="true"></mo>';
      return `<mrow${colorAttr}>${l}${body}${r}</mrow>`;
    }
    case 'arrow': return serializeArrow(n, opts, state);
    case 'box': {
      const body = serializeSequence(n.slots[0] || [], opts, state);
      const shape = n.props?.shape || 'rect';
      const notation = shape === 'circle' ? 'circle' : shape === 'rounded' ? 'roundedbox' : 'box';
      const style = n.props?.fill || n.props?.stroke
        ? `<mstyle${n.props.fill ? ` mathbackground="${escAttr(n.props.fill)}"` : ''}${n.props.stroke ? ` mathcolor="${escAttr(n.props.stroke)}"` : ''}>${body}</mstyle>`
        : body;
      return `<menclose notation="${notation}"${colorAttr}>${style}</menclose>`;
    }
    case 'strike': {
      const notation = n.props?.kind === 'cross' ? 'updiagonalstrike downdiagonalstrike' : n.props?.kind === 'double' ? 'horizontalstrike' : 'horizontalstrike';
      return `<menclose notation="${notation}">${serializeSequence(n.slots[0] || [], opts, state)}</menclose>`;
    }
    case 'chem-structure':
      return `<mtext mathvariant="normal"${colorAttr}>${escXml(n.props?.smiles || '')}</mtext>`;
    case 'orbital':
      return `<mtext mathvariant="normal"${colorAttr}>${escXml(n.props?.config || '')}</mtext>`;
    case 'lewis':
      return `<mtext mathvariant="normal"${colorAttr}>${escXml(n.props?.element || 'O')}</mtext>`;
    case 'row': return serializeSequence(n.children || [], opts, state);
    default: return '';
  }
}

function serializeTemplate(n, opts = {}, state = {}) {
  const t = n.template, p = n.props || {}, s = n.slots || [];
  const S = i => serializeSequence(s[i] || [], opts, state);
  switch (t) {
    case 'frac': {
      const variant = p.variant || 'bar';
      const inner = `<mfrac${variant === 'slash' ? ' bevelled="true" linethickness="0"' : variant === 'beveled' ? ' bevelled="true"' : ''}>${S(0)}${S(1)}</mfrac>`;
      return variant === 'piece' ? `<mstyle displaystyle="false">${inner}</mstyle>` : inner;
    }
    case 'mixed':
      return `<mrow>${S(0)}<mfrac>${S(1)}${S(2)}</mfrac></mrow>`;
    case 'binom':
      return `<mrow><mo>(</mo><mfrac linethickness="0">${S(0)}${S(1)}</mfrac><mo>)</mo></mrow>`;
    case 'root':
      return (p.index || s.length > 1) ? `<mroot>${S(0)}${S(1)}</mroot>` : `<msqrt>${S(0)}</msqrt>`;
    case 'longdiv':
      return `<menclose notation="longdiv">${S(0)}<mspace width="0.3em"/>${S(1)}</menclose>`;
    case 'scripts': {
      if (p.tensor || (p.pre && s.length >= 5)) {
        return `<mmultiscripts>${S(0)}<mprescripts/>${S(1)}${S(2)}${S(3)}${S(4)}</mmultiscripts>`;
      }
      if (p.pre) {
        return `<mmultiscripts>${S(0)}<mprescripts/>${S(1)}${S(2)}</mmultiscripts>`;
      }
      const sub = s[1] || [], sup = s[2] || [];
      if (sub.length && sup.length) return `<msubsup>${S(0)}${S(1)}${S(2)}</msubsup>`;
      if (sub.length) return `<msub>${S(0)}${S(1)}</msub>`;
      if (sup.length) return `<msup>${S(0)}${S(2)}</msup>`;
      return S(0);
    }
    case 'nary': {
      const op = p.op || '∑';
      const opNode = BIG_OPS.has(op) || /[∑∏∫∮]/.test(op)
        ? `<mo largeop="true" movablelimits="true" stretchy="false">${escXml(op)}</mo>`
        : `<mi mathvariant="normal">${escXml(op)}</mi>`;
      const sub = s[1] || [], sup = s[2] || [];
      const abovebelow = p.limits === 'abovebelow' || (p.limits === 'auto' && !p.integral);
      let head;
      if (abovebelow) {
        if (sub.length && sup.length) head = `<munderover>${opNode}${S(1)}${S(2)}</munderover>`;
        else if (sub.length) head = `<munder>${opNode}${S(1)}</munder>`;
        else if (sup.length) head = `<mover>${opNode}${S(2)}</mover>`;
        else head = opNode;
      } else {
        if (sub.length && sup.length) head = `<msubsup>${opNode}${S(1)}${S(2)}</msubsup>`;
        else if (sub.length) head = `<msub>${opNode}${S(1)}</msub>`;
        else if (sup.length) head = `<msup>${opNode}${S(2)}</msup>`;
        else head = opNode;
      }
      const body = s[0] || [];
      return `<mrow>${head}${body.length ? `<mrow>${serializeSequence(body, opts, state)}</mrow>` : ''}</mrow>`;
    }
    case 'fence': {
      const left = p.left ?? '(', right = p.right ?? ')';
      const body = s.length > 1
        ? s.map((seg, i) => (i ? `<mo stretchy="true" fence="true">${escXml(p.middle || '|')}</mo>` : '') + serializeSequence(seg, opts, state)).join('')
        : serializeSequence(s[0] || [], opts, state);
      return `<mrow><mo stretchy="true" fence="true">${escXml(left)}</mo>${body}<mo stretchy="true" fence="true">${escXml(right)}</mo></mrow>`;
    }
    case 'cases': {
      const rows = s.map(row => `<mtr>${splitAlign(row).map(cell => `<mtd>${serializeSequence(cell, opts, state)}</mtd>`).join('')}</mtr>`).join('');
      return `<mrow><mo stretchy="true" fence="true">{</mo><mtable columnalign="left left" columnspacing="1em" rowspacing="0.3em">${rows}</mtable></mrow>`;
    }
    case 'accent': return serializeAccent(n, opts, state);
    case 'overunder': return serializeOverunder(n, opts, state);
    case 'arrow': return serializeArrow(n, opts, state);
    case 'strike': return serializeNode({ ...n, type: 'strike' }, opts, state);
    case 'box': return serializeNode({ ...n, type: 'box' }, opts, state);
    case 'space': return serializeNode({ ...n, type: 'space' }, opts, state);
    case 'chem-formula':
    case 'chem-equation':
      return `<mrow>${(s[0] || []).map(x => serializeNode(x, opts, state)).join('')}</mrow>`;
    case 'phantom': return `<mphantom>${S(0)}</mphantom>`;
    default: return `<mrow>${s.map(x => serializeSequence(x, opts, state)).join('')}</mrow>`;
  }
}

function serializeAccent(n, opts = {}, state = {}) {
  const kind = n.props?.kind || 'hat';
  const base = serializeSequence(n.slots[0] || [], opts, state);
  if (kind === 'not') return `<menclose notation="updiagonalstrike">${base}</menclose>`;
  if (kind === 'underdot') return `<munder accentunder="true">${base}<mo>˙</mo></munder>`;
  if (kind === 'undertilde') return `<munder accentunder="true">${base}<mo>˜</mo></munder>`;
  if (kind === 'underarrow') return `<munder accentunder="true">${base}<mo stretchy="true">→</mo></munder>`;
  if (kind === 'underleftarrow') return `<munder accentunder="true">${base}<mo stretchy="true">←</mo></munder>`;
  if (kind === 'prime') return `<msup>${base}<mo>′</mo></msup>`;
  const glyph = ACCENT_GLYPHS[kind] || 'ˆ';
  return `<mover accent="true">${base}<mo stretchy="${['widehat','widetilde','overrightarrow','overleftarrow','overleftrightarrow','vec'].includes(kind) ? 'true' : 'false'}">${glyph}</mo></mover>`;
}

function serializeOverunder(n, opts = {}, state = {}) {
  const kind = n.props?.kind || 'overline';
  const base = serializeSequence(n.slots[0] || [], opts, state);
  const label = serializeSequence(n.slots[1] || [], opts, state);
  switch (kind) {
    case 'overline': return `<mover accent="true">${base}<mo stretchy="true">¯</mo></mover>`;
    case 'underline': return `<munder accentunder="true">${base}<mo stretchy="true">_</mo></munder>`;
    case 'overbrace': return `<mover>${base}<mover accent="true"><mo stretchy="true">⏞</mo>${label}</mover></mover>`;
    case 'underbrace': return `<munder>${base}<munder accentunder="true"><mo stretchy="true">⏟</mo>${label}</munder></munder>`;
    case 'overarrow': return `<mover accent="true">${base}<mo stretchy="true">→</mo></mover>`;
    case 'underarrow': return `<munder accentunder="true">${base}<mo stretchy="true">→</mo></munder>`;
    case 'overset': return `<mover>${base}${label}</mover>`;
    case 'underset': return `<munder>${base}${label}</munder>`;
    case 'stackrel': return `<mover>${base}${label}</mover>`;
    default: return `<mover accent="true">${base}<mo>¯</mo></mover>`;
  }
}

function serializeArrow(n, opts = {}, state = {}) {
  const glyph = ARROW_GLYPHS[n.props?.kind] || '→';
  const above = n.slots[0] || [], below = n.slots[1] || [];
  const op = `<mo stretchy="true">${glyph}</mo>`;
  let core;
  if (above.length && below.length) core = `<munderover>${op}${serializeSequence(below, opts, state)}${serializeSequence(above, opts, state)}</munderover>`;
  else if (above.length) core = `<mover>${op}${serializeSequence(above, opts, state)}</mover>`;
  else if (below.length) core = `<munder>${op}${serializeSequence(below, opts, state)}</munder>`;
  else core = op;
  return `<mrow>${core}</mrow>`;
}

function splitAlign(row) {
  const cells = [[]];
  for (const n of row || []) {
    if (n?.type === 'char' && n.props?.alignMark) cells.push([]);
    else cells[cells.length - 1].push(n);
  }
  return cells;
}

function serializeMatrix(n, opts = {}, state = {}) {
  const p = n.props || {};
  const rows = (n.rows || []).map(r => `<mtr>${(r.cells || []).map(c => `<mtd>${serializeSequence(c, opts, state)}</mtd>`).join('')}</mtr>`).join('');
  const colCount = Math.max(...(n.rows || []).map(r => r.cells.length), 1);
  const aligns = p.colAligns?.length ? p.colAligns : Array(colCount).fill(p.align || 'c');
  const ca = aligns.map(a => ({ l: 'left', c: 'center', r: 'right' }[a] || 'center')).join(' ');
  const lineAfter = new Set((p.colLines || []).map(l => l.after));
  const colLines = Array.from({ length: Math.max(0, colCount - 1) }, (_, i) => lineAfter.has(i) ? 'solid' : 'none').join(' ');
  const table = `<mtable columnalign="${ca}"${colLines ? ` columnlines="${colLines}"` : ''} rowspacing="0.4em" columnspacing="0.9em">${rows}</mtable>`;
  if (!p.fence) return table;
  const [l, r] = DELIMS[p.fence] || ['(', ')'];
  return `<mrow><mo stretchy="true" fence="true">${escXml(l)}</mo>${table}<mo stretchy="true" fence="true">${escXml(r)}</mo></mrow>`;
}

function serializePile(n, opts = {}, state = {}) {
  const align = n.props?.align || n.align || 'c';
  const rows = (n.rows || []).map(row => {
    const cells = splitAlign(row);
    return `<mtr>${cells.map(c => `<mtd>${serializeSequence(c, opts, state)}</mtd>`).join('')}</mtr>`;
  }).join('');
  const colAlign = align === 'l' ? 'left' : align === 'r' ? 'right' : align === 'al' ? 'right left' : 'center';
  return `<mtable columnalign="${colAlign}" rowspacing="0.35em" columnspacing="0.8em">${rows}</mtable>`;
}

const MATHML_RELATION_VALUES = new Set([...'=<>≤≥≠≈≡∼≃≅∝≪≫∈∉∋⊢⊨∣∥⊥→←↔⇒⇐⇔↦⟶⟵⟷⟹⟸⟺⇌⇄⇋⇆↼⇀↽⇁↕']);

function splitLineAtAnchor(line, align) {
  for (let i = 0; i < (line || []).length; i++) {
    const node = line[i];
    if (!node || node.type !== 'char' || node.props?.alignMark) continue;
    const value = node.value ?? '';
    if (align === 'at=') {
      const role = node.role || A.classifyRole(value);
      if (role === 'relation' || MATHML_RELATION_VALUES.has(value)) return [line.slice(0, i), line.slice(i)];
    } else if (align === 'at.' && value === '.' && node.role !== 'text') {
      return [line.slice(0, i), line.slice(i)];
    }
  }
  return null;
}

function serializeLines(n, opts = {}, state = {}) {
  const align = A.normalizeLinesAlign(n.align ?? n.props?.align);
  const lines = (Array.isArray(n.lines) ? n.lines : []).map(line => (Array.isArray(line) ? line : []));
  if (!lines.length) lines.push([]);
  const split = align === 'at=' || align === 'at.';
  const rows = lines.map(line => {
    const cells = split ? (splitLineAtAnchor(line, align) || [line]) : [line];
    return `<mtr>${cells.map(c => `<mtd>${serializeSequence(c, opts, state)}</mtd>`).join('')}</mtr>`;
  }).join('');
  const colAlign = align === 'left' ? 'left' : align === 'right' ? 'right' : split ? 'right left' : 'center';
  return `<mtable columnalign="${colAlign}" rowspacing="0.35em" columnspacing="0.8em">${rows}</mtable>`;
}

/** Serialize AST root/node to Presentation MathML 3. */
export function toMathML(docOrNode, opts = {}) {
  const includeSemantics = opts.semantics !== false;
  const display = docOrNode?.type === 'math' ? docOrNode.style !== 'inline' : true;
  const body = docOrNode?.type === 'math' ? serializeSequence(docOrNode.children || [], opts) : serializeNode(docOrNode, opts);
  let inner = body;
  if (includeSemantics) {
    const json = JSON.stringify(docOrNode?.type === 'math' ? docOrNode : A.createMath([docOrNode])).replace(/]]>/g, ']]]]><![CDATA[>');
    inner = `<semantics>${body}<annotation encoding="application/x-equation-editor+json"><![CDATA[${json}]]></annotation></semantics>`;
  }
  return `<math xmlns="${XML_NS}" display="${display ? 'block' : 'inline'}"${opts.alttext ? ` alttext="${escAttr(opts.alttext)}"` : ''}>${inner}</math>`;
}

export function toMathMLDocument(docOrNode, opts = {}) {
  return `<?xml version="1.0" encoding="UTF-8"?>\n${toMathML(docOrNode, opts)}`;
}

// ---------------------------------------------------------------------------
// Minimal XML DOM (works in Node and browsers)
// ---------------------------------------------------------------------------
function decodeEntities(s) {
  return s.replace(/&(#x[0-9a-fA-F]+|#\d+|lt|gt|amp|quot|apos);/g, (m, e) => {
    if (e[0] === '#') return String.fromCodePoint(e[1] === 'x' ? parseInt(e.slice(2), 16) : parseInt(e.slice(1), 10));
    return { lt: '<', gt: '>', amp: '&', quot: '"', apos: "'" }[e] || m;
  });
}

export function parseXml(source) {
  const root = { tag: '#document', attrs: {}, children: [] };
  const stack = [root];
  let i = 0;
  const s = String(source).replace(/<\?[\s\S]*?\?>/g, '').replace(/<!--[\s\S]*?-->/g, '');
  while (i < s.length) {
    const lt = s.indexOf('<', i);
    if (lt === -1) {
      const txt = s.slice(i);
      if (txt.trim()) stack[stack.length - 1].children.push({ text: decodeEntities(txt) });
      break;
    }
    if (lt > i) {
      const txt = s.slice(i, lt);
      if (txt) stack[stack.length - 1].children.push({ text: decodeEntities(txt) });
    }
    if (s.startsWith('<![CDATA[', lt)) {
      const end = s.indexOf(']]>', lt + 9);
      const txt = s.slice(lt + 9, end === -1 ? s.length : end);
      stack[stack.length - 1].children.push({ text: txt });
      i = end === -1 ? s.length : end + 3;
      continue;
    }
    const gt = s.indexOf('>', lt);
    if (gt === -1) break;
    const raw = s.slice(lt + 1, gt).trim();
    i = gt + 1;
    if (raw.startsWith('/')) {
      const name = raw.slice(1).trim();
      // pop until matching
      for (let k = stack.length - 1; k > 0; k--) {
        if (stack[k].tag === name) { stack.length = k; break; }
      }
      continue;
    }
    const selfClosing = raw.endsWith('/');
    const content = selfClosing ? raw.slice(0, -1).trim() : raw;
    const m = content.match(/^([^\s/>]+)/);
    if (!m) continue;
    const tag = m[1];
    const attrs = {};
    const attrRe = /([^\s=]+)\s*=\s*("([^"]*)"|'([^']*)'|([^\s>]+))/g;
    let am;
    while ((am = attrRe.exec(content.slice(tag.length)))) {
      attrs[am[1]] = decodeEntities(am[3] ?? am[4] ?? am[5] ?? '');
    }
    const el = { tag, attrs, children: [] };
    stack[stack.length - 1].children.push(el);
    if (!selfClosing) stack.push(el);
  }
  return root;
}

export function localName(tag) { return String(tag).includes(':') ? String(tag).split(':').pop() : String(tag); }
export function elemChildren(el) { return (el.children || []).filter(c => c.tag); }
export function textContent(el) { return (el.children || []).map(c => c.tag ? textContent(c) : c.text || '').join(''); }

// ---------------------------------------------------------------------------
// MathML → AST
// ---------------------------------------------------------------------------
function childrenToNodes(el, ctx) {
  const kids = elemChildren(el);
  if (kids.length === 1) return [nodeFromElement(kids[0], ctx)];
  return kids.map(k => nodeFromElement(k, ctx));
}

function wrapOps(nodes) { return nodes; }

function styleFromVariant(variant, ch) {
  if (!variant) return null;
  const map = {
    bold: 'vector', 'bold-italic': 'tensor', 'double-struck': 'blackboard', fraktur: 'fraktur',
    script: 'script', monospace: 'mono', 'sans-serif': 'sans', normal: 'function', italic: 'variable',
  };
  if (variant === 'normal') {
    if (/[0-9]/.test(ch)) return 'number';
    if (/\p{L}/u.test(ch)) return 'function';
    return null;
  }
  return map[variant] || null;
}

function nodeFromElement(el, ctx = {}) {
  const tag = localName(el.tag);
  const attrs = el.attrs || {};
  if (tag === 'math') {
    const kids = elemChildren(el);
    const body = kids.length ? kids.map(k => nodeFromElement(k, { ...ctx })).flat() : [];
    return body.length === 1 ? body[0] : { type: 'row', children: body };
  }
  if (tag === 'semantics') {
    const annotation = elemChildren(el).find(k => localName(k.tag) === 'annotation' && /equation-editor\+json/.test(k.attrs?.encoding || ''));
    if (annotation) {
      try { const parsed = JSON.parse(textContent(annotation)); return parsed.type === 'math' ? parsed : parsed; } catch { /* fall through */ }
    }
    const first = elemChildren(el)[0];
    return first ? nodeFromElement(first, ctx) : { type: 'row', children: [] };
  }
  if (tag === 'mrow' || tag === 'mstyle' || tag === 'mpadded' || tag === 'merror' || tag === 'mphantom') {
    const nodes = elemChildren(el).map(k => nodeFromElement(k, { ...ctx, color: attrs.mathcolor || ctx.color })).flat();
    if (tag === 'mphantom') return { type: 'template', template: 'phantom', slots: [nodes], props: {} };
    if (attrs.mathcolor) { const colored = A.clone(nodes); applyColorNodes(colored, attrs.mathcolor); return { type: 'row', children: colored }; }
    return nodes.length === 1 ? nodes[0] : { type: 'row', children: nodes };
  }
  if (tag === 'mi' || tag === 'mn' || tag === 'mo' || tag === 'mtext' || tag === 'ms') {
    const text = textContent(el);
    if (tag === 'mtext' || tag === 'ms') {
      return A.text(text, attrs.mathvariant === 'monospace' ? 'mono' : attrs.mathvariant === 'sans-serif' ? 'sans' : 'text', attrs.mathcolor ? { color: attrs.mathcolor } : {});
    }
    if (tag === 'mi' && [...text].length > 1) {
      return A.text(text, 'function');
    }
    if (tag === 'mo') {
      const role = attrs.fence === 'true' || ['(', '[', '{', '|', '‖', '⟨', '⌊', '⌈'].includes(text) ? (/[)\]}|‖⟩⌋⌉]/.test(text) ? 'close' : 'open') : A.classifyRole(text);
      return A.char(text, role, { ...(attrs.mathcolor ? { color: attrs.mathcolor } : {}) });
    }
    const variantRole = styleFromVariant(attrs.mathvariant, text);
    let role = variantRole;
    if (!role) role = tag === 'mn' ? 'number' : A.classifyRole(text);
    if (tag === 'mi' && !attrs.mathvariant && /[\u0391-\u03a9]/u.test(text)) role = 'variable';
    return A.char(text, role, { ...(attrs.mathcolor ? { color: attrs.mathcolor } : {}) });
  }
  if (tag === 'mspace') {
    const w = attrs.width || '0.1667em';
    const m = String(w).match(/^(-?[0-9.]+)em$/);
    const em = m ? parseFloat(m[1]) : 0.1667;
    let width = 'custom';
    if (Math.abs(em - 0.1667) < 0.02) width = 'thin';
    else if (Math.abs(em - 0.2222) < 0.02) width = 'medium';
    else if (Math.abs(em - 0.2778) < 0.02) width = 'thick';
    else if (Math.abs(em - 1) < 0.01) width = 'quad';
    else if (em < 0) width = 'negthin';
    return A.space(width, em);
  }
  if (tag === 'mfrac') {
    const kids = elemChildren(el);
    const num = kids[0] ? nodeFromElement(kids[0], ctx) : [];
    const den = kids[1] ? nodeFromElement(kids[1], ctx) : [];
    let variant = 'bar';
    if (attrs.linethickness === '0') variant = 'slash';
    else if (attrs.bevelled === 'true') variant = 'beveled';
    return A.template('frac', [toNodeArray(num), toNodeArray(den)], { variant });
  }
  if (tag === 'msqrt') {
    return A.template('root', [toNodeArray({ type: 'row', children: elemChildren(el).flatMap(k => toNodeArray(nodeFromElement(k, ctx))) })], { index: false });
  }
  if (tag === 'mroot') {
    const kids = elemChildren(el);
    return A.template('root', [toNodeArray(nodeFromElement(kids[0], ctx)), toNodeArray(nodeFromElement(kids[1], ctx))], { index: true });
  }
  if (tag === 'msub' || tag === 'msup' || tag === 'msubsup') {
    const kids = elemChildren(el);
    const base = toNodeArray(nodeFromElement(kids[0], ctx));
    const sub = tag === 'msup' ? null : toNodeArray(nodeFromElement(kids[1], ctx));
    const sup = tag === 'msub' ? null : toNodeArray(nodeFromElement(kids[tag === 'msubsup' ? 2 : 1], ctx));
    return A.template('scripts', [base, sub || [], sup || []], { hasSub: !!sub, hasSup: !!sup });
  }
  if (tag === 'mmultiscripts') {
    const kids = elemChildren(el);
    return parseMultiScripts(kids, ctx);
  }
  if (tag === 'mtable') {
    const rows = elemChildren(el).filter(r => localName(r.tag) === 'mtr').map(tr => elemChildren(tr).filter(td => localName(td.tag) === 'mtd').map(td => elemChildren(td).flatMap(k => toNodeArray(nodeFromElement(k, ctx)))));
    // Detect single-column pile vs matrix
    const isFenced = ctx.fence;
    const grid = rows.length ? rows : [[]];
    const maxCols = Math.max(...grid.map(r => r.length), 1);
    if (maxCols === 1 && !isFenced) {
      return A.pile(grid.map(r => r[0] || []), { align: 'c' });
    }
    return A.matrix(grid.map(r => Array.from({ length: maxCols }, (_, c) => r[c] || [])), { fence: ctx.fence || null, align: 'c', ...(attrs.columnalign ? { colAligns: attrs.columnalign.split(/\s+/).map(a => ({ left: 'l', center: 'c', right: 'r' }[a] || 'c')) } : {}) });
  }
  if (tag === 'munder' || tag === 'mover' || tag === 'munderover') {
    return parseUnderOver(el, ctx);
  }
  if (tag === 'menclose') {
    const notation = attrs.notation || '';
    const body = elemChildren(el).flatMap(k => toNodeArray(nodeFromElement(k, ctx)));
    if (notation.includes('strike') || notation.includes('diagonalstrike')) {
      const kind = notation.includes('updiagonalstrike') && notation.includes('downdiagonalstrike') ? 'cross' : notation.includes('horizontalstrike') ? 'single' : 'single';
      return A.strike(kind, body);
    }
    const shape = notation.includes('circle') ? 'circle' : notation.includes('roundedbox') ? 'rounded' : 'rect';
    return A.box(shape, body, {});
  }
  if (tag === 'mfenced') {
    const open = attrs.open ?? '(', close = attrs.close ?? ')', sep = attrs.separators ?? ',';
    const kids = elemChildren(el).map(k => toNodeArray(nodeFromElement(k, ctx)));
    if (kids.length <= 1) return A.template('fence', [kids[0] || []], { left: open, right: close });
    const slots = [kids[0]];
    for (let i = 1; i < kids.length; i++) { slots.push([A.char(sep, 'punctuation')]); slots.push(kids[i]); }
    return A.template('fence', [slots.flat()], { left: open, right: close });
  }
  if (tag === 'mphantom') return { type: 'template', template: 'phantom', slots: [elemChildren(el).flatMap(k => toNodeArray(nodeFromElement(k, ctx)))], props: {} };
  if (tag === 'annotation' || tag === 'annotation-xml') return { type: 'row', children: [] };
  // Unknown element: traverse children
  const inner = elemChildren(el).flatMap(k => toNodeArray(nodeFromElement(k, ctx)));
  return inner.length === 1 ? inner[0] : { type: 'row', children: inner };
}

function toNodeArray(node) {
  if (!node) return [];
  if (Array.isArray(node)) return node;
  if (node.type === 'row' && !node.attrs) return node.children || [];
  return [node];
}

function parseMultiScripts(kids, ctx) {
  const out = { type: 'row', children: [] };
  let postSub = [], postSup = [], preSub = [], preSup = [], base = [];
  let afterPre = false;
  let idx = 0;
  const nodes = kids.map(k => (localName(k.tag) === 'mprescripts' ? 'PRE' : toNodeArray(nodeFromElement(k, ctx))));
  if (!nodes.length) return out;
  base = nodes[0] === 'PRE' ? [] : nodes[0];
  let pre = false, slot = 0;
  for (let i = 1; i < nodes.length; i++) {
    if (nodes[i] === 'PRE') { pre = true; slot = 0; continue; }
    if (!pre) { if (slot === 0) postSub = nodes[i]; else if (slot === 1) postSup = nodes[i]; }
    else { if (slot === 0) preSub = nodes[i]; else if (slot === 1) preSup = nodes[i]; }
    slot++;
  }
  if (pre || preSub.length || preSup.length) {
    if (postSub.length || postSup.length) {
      return A.template('scripts', [base, preSub, preSup, postSub, postSup], { pre: true, tensor: true, hasSub: true, hasSup: true });
    }
    return A.template('scripts', [base, preSub, preSup], { pre: true, hasSub: !!preSub.length, hasSup: !!preSup.length });
  }
  return A.template('scripts', [base, postSub, postSup], { hasSub: !!postSub.length, hasSup: !!postSup.length });
}

function parseUnderOver(el, ctx) {
  const tag = localName(el.tag);
  const kids = elemChildren(el);
  const baseNode = kids[0] ? nodeFromElement(kids[0], ctx) : { type: 'row', children: [] };
  const baseArr = toNodeArray(baseNode);
  const underArr = tag !== 'mover' && kids[1] ? toNodeArray(nodeFromElement(kids[1], ctx)) : [];
  const overArr = tag === 'mover' && kids[1] ? toNodeArray(nodeFromElement(kids[1], ctx)) : tag === 'munderover' && kids[2] ? toNodeArray(nodeFromElement(kids[2], ctx)) : [];
  const baseText = A.toPlainText(baseNode);
  const underText = A.toPlainText(underArr);
  const overText = A.toPlainText(overArr);
  // Big operator / limit operator
  if (BIG_OPS.has(baseText) || baseText === 'lim' || ['max','min','sup','inf'].includes(baseText)) {
    const sub = tag === 'mover' ? [] : underArr;
    const sup = tag === 'munder' ? [] : overArr;
    return A.template('nary', [[], sub, sup, [], []], { op: baseText, limits: 'abovebelow', ...(BIG_OPS.has(baseText) && /[∫∮∯∰]/.test(baseText) ? { integral: true } : {}), ...(baseText === 'lim' ? { operatorText: true } : {}) });
  }
  // Arrow with labels
  const arrowKind = Object.entries(ARROW_GLYPHS).find(([k, v]) => v === baseText)?.[0];
  if (arrowKind && /[→←↔⇒⇐⇔⇌⇄⇋⇆⟶⟵⟷⟹⟸⟺⇀↼⇁↽]/.test(baseText)) {
    return A.template('arrow', [overArr, underArr], { kind: arrowKind });
  }
  // Accents / overunder
  const accentMap = { '^': 'hat', 'ˆ': 'hat', '~': 'tilde', '˜': 'tilde', '¯': 'overline', '˙': 'dot', '¨': 'ddot', '→': tag === 'munder' ? 'underarrow' : 'overrightarrow', '←': tag === 'munder' ? 'underleftarrow' : 'overleftarrow', '↔': 'overleftrightarrow', 'ˇ': 'check', '˘': 'breve', '˚': 'ring', '⏞': 'overbrace', '⏟': 'underbrace' };
  if (tag === 'munder' && underText === '⏟') {
    return A.template('overunder', [overArr.length ? overArr : baseArr], { kind: 'underbrace' });
  }
  if (tag === 'mover' && overText === '⏞') {
    return A.template('overunder', [baseArr], { kind: 'overbrace' });
  }
  const label = tag === 'munder' ? underArr : overArr;
  const glyph = tag === 'munder' ? underText : overText;
  // munder/mover with nested brace/label handled generically below
  if (overArr.length && overText.length > 0 && !accentMap[overText] && overText.trim().length === 0) {
    return A.template('overunder', [baseArr, overArr], { kind: 'overset' });
  }
  if (tag === 'munder') {
    if (underText === '⏟') return A.template('overunder', [baseArr], { kind: 'underbrace' });
    if (accentMap[underText]) return A.template('accent', [baseArr], { kind: accentMap[underText] });
    return A.template('overunder', [baseArr, underArr], { kind: 'underset' });
  }
  if (tag === 'mover') {
    if (overText === '⏞') return A.template('overunder', [baseArr], { kind: 'overbrace' });
    if (accentMap[overText]) {
      const kind = accentMap[overText];
      if (kind === 'overline') return A.template('overunder', [baseArr], { kind: 'overline' });
      return A.template('accent', [baseArr], { kind });
    }
    return A.template('overunder', [baseArr, overArr], { kind: 'overset' });
  }
  return A.template('overunder', [baseArr, overArr.length ? overArr : underArr], { kind: 'overset' });
}

function applyColorNodes(nodes, color) {
  for (const n of nodes || []) {
    n.color = color;
    if (Array.isArray(n.slots)) n.slots.forEach(s => applyColorNodes(s, color));
    if (Array.isArray(n.children)) applyColorNodes(n.children, color);
    if (Array.isArray(n.rows)) for (const r of n.rows) {
      if (Array.isArray(r)) applyColorNodes(r, color);
      else if (Array.isArray(r.cells)) r.cells.forEach(c => applyColorNodes(c, color));
    }
  }
}

/** Parse a MathML document/string into an AST root. */
export function parseMathML(input, opts = {}) {
  if (input && typeof input === 'object' && input.type === 'math') return A.normalizeMath(input);
  const src = String(input ?? '').trim();
  if (!src) return A.createMath([]);
  let tree;
  if (typeof DOMParser !== 'undefined') {
    const dom = new DOMParser().parseFromString(src, 'application/xml');
    const err = dom.querySelector?.('parsererror');
    if (err) throw new Error('Invalid MathML/XML: ' + err.textContent.slice(0, 200));
    tree = domToTree(dom.documentElement);
  } else {
    tree = parseXml(src).children.find(c => c.tag);
  }
  if (!tree) return A.createMath([]);
  const node = nodeFromElement(tree, {});
  if (node.type === 'math') return A.normalizeMath(node);
  return A.normalizeMath(A.createMath(toNodeArray(node), { style: opts.style || (tree.attrs?.display === 'inline' ? 'inline' : 'display') }));
}

function domToTree(el) {
  return {
    tag: el.nodeName,
    attrs: Object.fromEntries([...el.attributes || []].map(a => [a.name, a.value])),
    children: [...el.childNodes].map(c => c.nodeType === 1 ? domToTree(c) : { text: c.nodeValue }),
  };
}

export default { toMathML, toMathMLDocument, parseMathML };

/**
 * Office Math Markup Language (OMML) ⇄ AST.
 * Emits schema-valid OMML for Word (m:oMath / m:oMathPara) and PowerPoint
 * (a14:m wrapper). Structural parsing enables native Word equations to be
 * imported and edited; full fidelity comes from the JSON custom XML part stored
 * beside equations by the OOXML layer.
 */
import * as A from './ast.js';
import { parseXml, localName, elemChildren, textContent } from './mathml.js';
import { ELEMENT_SYMBOLS, parseChemEquation, parseChemFormula } from './chemistry.js';

const M_NS = 'http://schemas.openxmlformats.org/officeDocument/2006/math';
const W_NS = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main';
const esc = s => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

const BIG_OPS = new Set([...'∑∏∐∫∬∭⨌∮∯∰⋃⋂⋁⋀⨁⨂⨀⨄⨆']);

// ---------------------------------------------------------------------------
// AST → OMML
// ---------------------------------------------------------------------------
function runProps(n) {
  let nor = false, sty = null, scr = null, color = n.color || null;
  const role = n.role;
  if (role === 'text' || role === 'chem-state') nor = true;
  else if (role === 'vector' || role === 'matrix') sty = 'b';
  else if (role === 'tensor') sty = 'bi';
  else if (role === 'blackboard') { scr = 'double-struck'; sty = 'p'; }
  else if (role === 'fraktur') { scr = 'fraktur'; sty = 'p'; }
  else if (role === 'script') { scr = 'script'; sty = 'p'; }
  else if (role === 'mono') { scr = 'monospace'; sty = 'p'; }
  else if (role === 'sans') { scr = 'sans-serif'; sty = 'p'; }
  else if (role === 'function' || role === 'number' || role === 'chem' || role === 'operator' || role === 'relation' || role === 'open' || role === 'close' || role === 'punctuation' || role === 'symbol' || role === 'space') sty = 'p';
  else if (role === 'variable') {
    if (/[\u0391-\u03a9]/u.test(n.value || '')) sty = 'p';
    else if (/\p{L}/u.test(n.value || '')) sty = 'i';
    else sty = 'p';
  }
  if (n.style === 'bold') sty = 'b';
  if (n.style === 'italic') sty = 'i';
  const rpr = [];
  if (nor) rpr.push('<m:nor/>');
  if (scr) rpr.push(`<m:scr m:val="${scr}"/>`);
  if (sty) rpr.push(`<m:sty m:val="${sty}"/>`);
  const wrpr = [];
  if (n.arrowKind === 'equilibriumRight') wrpr.push('<w:rStyle w:val="FormularlyChemArrowEquilibriumRight"/>');
  else if (n.arrowKind === 'equilibriumLeft') wrpr.push('<w:rStyle w:val="FormularlyChemArrowEquilibriumLeft"/>');
  wrpr.push('<w:rFonts w:ascii="Cambria Math" w:hAnsi="Cambria Math" w:eastAsia="Cambria Math" w:cs="Cambria Math"/>');
  if (color) wrpr.push(`<w:color w:val="${esc(String(color).replace('#', ''))}"/>`);
  return `<m:rPr>${rpr.join('')}</m:rPr><w:rPr>${wrpr.join('')}</w:rPr>`;
}

function mRun(text, n = {}) {
  return `<m:r>${runProps(n)}<m:t xml:space="preserve">${esc(text)}</m:t></m:r>`;
}

let ommlLevel = 'D';
function displayLevel() { return ommlLevel === 'D'; }

function isOpenChar(n) { return n?.type === 'char' && ['(', '[', '{', '⟨', '|', '‖'].includes(n.value); }
function isFenceNode(n) { return n?.type === 'template' && n.template === 'fence'; }
function isCloseChar(n, open) {
  const pairs = { '(': ')', '[': ']', '{': '}', '⟨': '⟩', '|': '|', '‖': '‖' };
  return n?.type === 'char' && n.value === pairs[open];
}

/** Collect the delimiter group starting at nodes[start] (open char or fence). */
function collectDelimited(nodes, start) {
  const first = nodes[start];
  if (isFenceNode(first)) return { end: start + 1, inner: [first] };
  if (!isOpenChar(first)) return null;
  const open = first.value;
  let depth = 0;
  for (let i = start; i < nodes.length; i++) {
    const n = nodes[i];
    if (n?.type === 'char' && n.value === open) depth++;
    else if (isCloseChar(n, open)) {
      depth--;
      if (depth === 0) return { end: i + 1, inner: nodes.slice(start, i + 1) };
    }
  }
  return null;
}

function serializeChildren(nodes) {
  if (!nodes || !nodes.length) return '';
  let out = '';
  for (let i = 0; i < nodes.length; i++) {
    const n = nodes[i];
    if (n?.type === 'text' && n.role === 'function') {
      const name = mRun(n.text || '', { ...n, role: 'function' });
      const next = nodes[i + 1];
      const group = (isOpenChar(next) || isFenceNode(next)) ? collectDelimited(nodes, i + 1) : null;
      if (group) {
        out += `<m:func><m:funcPr>${ctrl()}</m:funcPr><m:fName>${name}</m:fName>${e(group.inner)}</m:func>`;
        i = group.end - 1;
        continue;
      }
      out += name;
      continue;
    }
    out += serializeNode(n);
  }
  return out;
}

function serializeNode(n) {
  if (!n) return '';
  switch (n.type) {
    case 'char': {
      if (n.props?.alignMark) return mRun('&', { ...n, role: 'symbol' });
      return mRun(n.value || '', n);
    }
    case 'text': return mRun(n.text || '', n);
    case 'space': {
      const count = n.width === 'quad' ? 4 : n.width === 'thick' ? 2 : n.width === 'medium' ? 2 : 1;
      if (n.width === 'negthin') return '';
      return mRun('\u2003'.repeat(count / (n.width === 'quad' ? 4 : 1) || 1), { role: 'space' });
    }
    case 'template': return serializeTemplate(n);
    case 'matrix': return serializeMatrix(n);
    case 'pile': return serializePile(n);
    case 'lines': return serializeLines(n);
    case 'accent': return serializeAccent(n);
    case 'overunder': return serializeOverunder(n);
    case 'fence': return serializeFence(n);
    case 'arrow': return serializeArrow(n);
    case 'box': {
      return `<m:borderBox><m:borderBoxPr><m:ctrlPr>${runProps({ role: 'symbol' }).replace(/^<m:rPr>.*?<\/m:rPr>/, '')}</m:ctrlPr></m:borderBoxPr><m:e>${serializeChildren(n.slots?.[0] || [])}</m:e></m:borderBox>`;
    }
    case 'strike': {
      const inner = serializeChildren(n.slots?.[0] || []);
      return `<m:borderBox><m:e>${inner}</m:e></m:borderBox>`;
    }
    case 'chem-structure': return mRun(n.props?.smiles || '', { role: 'chem' });
    case 'orbital': return mRun(n.props?.config || '', { role: 'chem' });
    case 'lewis': return mRun(n.props?.element || 'O', { role: 'chem' });
    case 'row': return serializeChildren(n.children || []);
    default: return '';
  }
}

function e(nodes) { return `<m:e>${serializeChildren(nodes || [])}</m:e>`; }
function ctrl() { return '<m:ctrlPr><w:rPr><w:rFonts w:ascii="Cambria Math" w:hAnsi="Cambria Math"/></w:rPr></m:ctrlPr>'; }

function serializeTemplate(n) {
  const t = n.template, p = n.props || {}, s = n.slots || [];
  switch (t) {
    case 'frac': {
      const variant = p.variant || 'bar';
      const type = variant === 'slash' || variant === 'beveled' ? 'skw' : 'bar';
      return `<m:f><m:fPr><m:type m:val="${type}"/>${ctrl()}</m:fPr><m:num>${serializeChildren(s[0] || [])}</m:num><m:den>${serializeChildren(s[1] || [])}</m:den></m:f>`;
    }
    case 'mixed':
      return `<m:r>${runProps({ role: 'number' })}<m:t>${esc(A.toPlainText(s[0] || []))}</m:t></m:r><m:f><m:num>${serializeChildren(s[1] || [])}</m:num><m:den>${serializeChildren(s[2] || [])}</m:den></m:f>`;
    case 'binom':
      return `<m:d><m:dPr><m:begChr m:val="("/><m:endChr m:val=")"/></m:dPr><m:e><m:f><m:fPr><m:type m:val="noBar"/></m:fPr><m:num>${serializeChildren(s[0] || [])}</m:num><m:den>${serializeChildren(s[1] || [])}</m:den></m:f></m:e></m:d>`;
    case 'root': {
      const hasIndex = p.index || s.length > 1;
      return `<m:rad><m:radPr>${hasIndex ? '' : '<m:degHide m:val="1"/>'}${ctrl()}</m:radPr><m:deg>${hasIndex ? serializeChildren(s[1] || []) : ''}</m:deg><m:e>${serializeChildren(s[0] || [])}</m:e></m:rad>`;
    }
    case 'longdiv':
      return `<m:rad><m:radPr><m:degHide m:val="1"/>${ctrl()}</m:radPr><m:deg/><m:e>${serializeChildren(s[0] || [])}</m:e></m:rad>`;
    case 'scripts': {
      const base = serializeChildren(s[0] || []);
      if (p.tensor || (p.pre && s.length >= 5)) {
        const inner = `<m:sSubSup><m:sSubSupPr>${ctrl()}</m:sSubSupPr><m:e>${base}</m:e><m:sub>${serializeChildren(s[3] || [])}</m:sub><m:sup>${serializeChildren(s[4] || [])}</m:sup></m:sSubSup>`;
        return `<m:sPre><m:sPrePr>${ctrl()}</m:sPrePr><m:sub>${serializeChildren(s[1] || [])}</m:sub><m:sup>${serializeChildren(s[2] || [])}</m:sup><m:e>${inner}</m:e></m:sPre>`;
      }
      if (p.pre) {
        return `<m:sPre><m:sPrePr>${ctrl()}</m:sPrePr><m:sub>${serializeChildren(s[1] || [])}</m:sub><m:sup>${serializeChildren(s[2] || [])}</m:sup><m:e>${base}</m:e></m:sPre>`;
      }
      const sub = s[1] || [], sup = s[2] || [];
      if (sub.length && sup.length) return `<m:sSubSup><m:sSubSupPr>${ctrl()}</m:sSubSupPr><m:e>${base}</m:e><m:sub>${serializeChildren(sub)}</m:sub><m:sup>${serializeChildren(sup)}</m:sup></m:sSubSup>`;
      if (sub.length) return `<m:sSub><m:sSubPr>${ctrl()}</m:sSubPr><m:e>${base}</m:e><m:sub>${serializeChildren(sub)}</m:sub></m:sSub>`;
      if (sup.length) return `<m:sSup><m:sSupPr>${ctrl()}</m:sSupPr><m:e>${base}</m:e><m:sup>${serializeChildren(sup)}</m:sup></m:sSup>`;
      return base;
    }
    case 'style': {
      const previous = ommlLevel;
      ommlLevel = p.level || 'D';
      const inner = serializeChildren(s[0] || []);
      ommlLevel = previous;
      return inner;
    }
    case 'nary': {
      const op = p.op || '∑';
      const sub = s[1] || [], sup = s[2] || [], body = s[0] || [];
      if (p.operatorText) {
        const nameRun = mRun(op, { role: 'function' });
        let core = nameRun;
        if (sub.length && sup.length) core = `<m:limUpp><m:limLow><m:e>${nameRun}</m:e><m:lim>${serializeChildren(sub)}</m:lim></m:limLow><m:lim>${serializeChildren(sup)}</m:lim></m:limUpp>`;
        else if (sub.length) core = `<m:limLow><m:e>${nameRun}</m:e><m:lim>${serializeChildren(sub)}</m:lim></m:limLow>`;
        else if (sup.length) core = `<m:limUpp><m:e>${nameRun}</m:e><m:lim>${serializeChildren(sup)}</m:lim></m:limUpp>`;
        return `<m:func><m:funcPr>${ctrl()}</m:funcPr><m:fName>${core}</m:fName><m:e>${serializeChildren(body)}</m:e></m:func>`;
      }
      const limLoc = p.limits === 'abovebelow'
        ? 'undOvr'
        : p.limits === 'scripts'
          ? 'subSup'
          : p.integral
            ? 'subSup'
            : displayLevel() ? 'undOvr' : 'subSup';
      return `<m:nary><m:naryPr><m:chr m:val="${esc(op)}"/><m:limLoc m:val="${limLoc}"/>${sub.length ? '' : '<m:subHide m:val="1"/>'}${sup.length ? '' : '<m:supHide m:val="1"/>'}${ctrl()}</m:naryPr><m:sub>${serializeChildren(sub)}</m:sub><m:sup>${serializeChildren(sup)}</m:sup><m:e>${serializeChildren(body)}</m:e></m:nary>`;
    }
    case 'fence': return serializeFence(n);
    case 'cases': {
      const rows = (s || []).map(row => `<m:e>${serializeChildren(row || [])}</m:e>`).join('');
      return `<m:d><m:dPr><m:begChr m:val="{"/><m:endChr m:val=""/><m:grow m:val="1"/>${ctrl()}</m:dPr><m:e><m:eqArr><m:eqArrPr>${ctrl()}</m:eqArrPr>${rows}</m:eqArr></m:e></m:d>`;
    }
    case 'accent': return serializeAccent(n);
    case 'overunder': return serializeOverunder(n);
    case 'arrow': return serializeArrow(n);
    case 'box': return serializeNode({ ...n, type: 'box' });
    case 'strike': return serializeNode({ ...n, type: 'strike' });
    case 'space': return serializeNode({ ...n, type: 'space' });
    case 'chem-formula':
    case 'chem-equation':
      return serializeChildren(s[0] || []);
    case 'phantom':
      return `<m:phant><m:phantPr><m:show m:val="0"/>${ctrl()}</m:phantPr><m:e>${serializeChildren(s[0] || [])}</m:e></m:phant>`;
    default: return (s || []).map(x => serializeChildren(x)).join('');
  }
}

function serializeFence(n) {
  const p = n.props || {}, s = n.slots || [];
  const left = p.left ?? '(', right = p.right ?? ')', sep = p.middle || '|';
  const segs = s.length > 1 ? s : [s[0] || []];
  const segments = segs.map(x => e(x)).join('');
  return `<m:d><m:dPr><m:begChr m:val="${esc(left)}"/><m:sepChr m:val="${esc(sep)}"/><m:endChr m:val="${esc(right)}"/><m:grow m:val="1"/>${ctrl()}</m:dPr>${segments}</m:d>`;
}

function serializeAccent(n) {
  const kind = n.props?.kind || 'hat';
  const base = e(n.slots?.[0] || []);
  const chr = { dot: '˙', ddot: '¨', ddot2: '¨', dddot: '⃛', hat: '^', widehat: '^', tilde: '~', widetilde: '~', bar: '¯', vec: '→', check: 'ˇ', breve: '˘', ring: '˚', overrightarrow: '→', overleftarrow: '←', overleftrightarrow: '↔' }[kind] || '^';
  if (['underdot', 'undertilde', 'underarrow', 'underleftarrow'].includes(kind)) {
    const c = { underdot: '˙', undertilde: '~', underarrow: '→', underleftarrow: '←' }[kind];
    return `<m:bar><m:barPr><m:pos m:val="bot"/>${ctrl()}</m:barPr>${base}</m:bar>`;
  }
  if (kind === 'not') return `<m:acc><m:accPr><m:chr m:val="/"/>${ctrl()}</m:accPr>${base}</m:acc>`;
  if (kind === 'prime') return `<m:sSup><m:sSupPr>${ctrl()}</m:sSupPr>${base}<m:sup>${mRun('′', { role: 'symbol' })}</m:sup></m:sSup>`;
  return `<m:acc><m:accPr><m:chr m:val="${esc(chr)}"/>${ctrl()}</m:accPr>${base}</m:acc>`;
}

function serializeOverunder(n) {
  const kind = n.props?.kind || 'overline';
  const base = serializeChildren(n.slots?.[0] || []);
  const label = serializeChildren(n.slots?.[1] || []);
  switch (kind) {
    case 'overline': return `<m:bar><m:barPr><m:pos m:val="top"/>${ctrl()}</m:barPr><m:e>${base}</m:e></m:bar>`;
    case 'underline': return `<m:bar><m:barPr><m:pos m:val="bot"/>${ctrl()}</m:barPr><m:e>${base}</m:e></m:bar>`;
    case 'overbrace':
    case 'underbrace': {
      const top = kind === 'overbrace';
      const group = `<m:groupChr><m:groupChrPr><m:chr m:val="${top ? '⏞' : '⏟'}"/><m:pos m:val="${top ? 'top' : 'bot'}"/><m:vertJc m:val="${top ? 'bot' : 'top'}"/>${ctrl()}</m:groupChrPr><m:e>${base}</m:e></m:groupChr>`;
      if (!label) return group;
      return top ? `<m:limUpp>${group}<m:lim>${label}</m:lim></m:limUpp>` : `<m:limLow>${group}<m:lim>${label}</m:lim></m:limLow>`;
    }
    case 'overarrow': return `<m:groupChr><m:groupChrPr><m:chr m:val="→"/><m:pos m:val="top"/><m:vertJc m:val="bot"/>${ctrl()}</m:groupChrPr><m:e>${base}</m:e></m:groupChr>`;
    case 'underarrow': return `<m:groupChr><m:groupChrPr><m:chr m:val="→"/><m:pos m:val="bot"/><m:vertJc m:val="top"/>${ctrl()}</m:groupChrPr><m:e>${base}</m:e></m:groupChr>`;
    case 'overset': return `<m:limUpp><m:e>${base}</m:e><m:lim>${label}</m:lim></m:limUpp>`;
    case 'underset':
    case 'stackrel': return `<m:limLow><m:e>${base}</m:e><m:lim>${label}</m:lim></m:limLow>`;
    default: return `<m:bar><m:barPr><m:pos m:val="top"/></m:barPr><m:e>${base}</m:e></m:bar>`;
  }
}

function serializeArrow(n) {
  const kind = n.props?.kind || 'rightarrow';
  const chr = { rightarrow: '→', leftarrow: '←', leftrightarrow: '↔', Rightarrow: '⇒', Leftarrow: '⇐', Leftrightarrow: '⇔', mapsto: '↦', rightharpoonup: '⇀', leftharpoonup: '↼', rightharpoondown: '⇁', leftharpoondown: '↽', equilibrium: '⇌', leftrightharpoons: '⇋', rightleftarrows: '⇄', leftrightarrows: '⇆', equilibriumRight: '⇌', equilibriumLeft: '⇌', longrightarrow: '⟶', longleftarrow: '⟵', longleftrightarrow: '⟷', Longrightarrow: '⟹', Longleftarrow: '⟸', Longleftrightarrow: '⟺', longequal: '=' }[kind] || '→';
  const above = serializeChildren(n.slots?.[0] || []);
  const below = serializeChildren(n.slots?.[1] || []);
  const arrowKind = kind === 'equilibriumRight' || kind === 'equilibriumLeft' ? kind : null;
  let core = mRun(chr, { role: 'relation', arrowKind });
  if (below) core = `<m:limLow><m:e>${core}</m:e><m:lim>${below}</m:lim></m:limLow>`;
  if (above) core = `<m:limUpp><m:e>${core}</m:e><m:lim>${above}</m:lim></m:limUpp>`;
  return core;
}

function serializeMatrix(n) {
  const p = n.props || {};
  const rows = (n.rows || []).map(r => `<m:mr>${(r.cells || []).map(cell => `<m:e>${serializeChildren(cell)}</m:e>`).join('')}</m:mr>`).join('');
  const colCount = Math.max(...(n.rows || []).map(r => r.cells.length), 1);
  const aligns = p.colAligns?.length ? p.colAligns : Array(colCount).fill(p.align || 'c');
  const jc = j => ({ l: 'left', c: 'center', r: 'right' }[j] || 'center');
  // Group equal alignments into m:mc entries
  let mcs = '';
  let start = 0;
  while (start < colCount) {
    let end = start + 1;
    while (end < colCount && aligns[end] === aligns[start]) end++;
    mcs += `<m:mc><m:mcPr><m:count m:val="${end - start}"/><m:mcJc m:val="${jc(aligns[start])}"/></m:mcPr></m:mc>`;
    start = end;
  }
  const table = `<m:m><m:mPr><m:mcs>${mcs}</m:mcs>${ctrl()}</m:mPr>${rows}</m:m>`;
  if (!p.fence) return table;
  const delims = { paren: ['(', ')'], bracket: ['[', ']'], brace: ['{', '}'], bar: ['|', '|'], norm: ['‖', '‖'] }[p.fence] || ['(', ')'];
  return `<m:d><m:dPr><m:begChr m:val="${delims[0]}"/><m:endChr m:val="${delims[1]}"/><m:grow m:val="1"/>${ctrl()}</m:dPr><m:e>${table}</m:e></m:d>`;
}

function serializePile(n) {
  const rows = (n.rows || []).map(row => `<m:e>${serializeChildren(row)}</m:e>`).join('');
  return `<m:eqArr><m:eqArrPr>${ctrl()}</m:eqArrPr>${rows}</m:eqArr>`;
}

const OMML_ALIGN_MARK = Object.freeze({ type: 'char', value: '&', role: 'space', props: { alignMark: true } });

function ommlLineAnchor(line, align) {
  for (let i = 0; i < (line || []).length; i++) {
    const node = line[i];
    if (!node || node.type !== 'char') continue;
    if (node.props?.alignMark) continue;
    const value = node.value ?? '';
    if (align === 'at=') {
      const role = node.role || A.classifyRole(value);
      if (role === 'relation' || '=<>≤≥≠≈≡∼≃≅∝≪≫∈∉∋⊢⊨∣∥⊥→←↔⇒⇐⇔↦⟶⟵⟷⟹⟸⟺⇌⇄⇋⇆↼⇀↽⇁↕'.includes(value)) return i;
    } else if (align === 'at.' && value === '.' && node.role !== 'text') {
      return i;
    }
  }
  return -1;
}

function serializeLines(n) {
  const p = n.props || {};
  const align = A.normalizeLinesAlign(n.align ?? p.align);
  const valign = A.normalizeLinesVAlign(n.valign ?? p.valign, 'center');
  const lines = (Array.isArray(n.lines) ? n.lines : []).map(line => (Array.isArray(line) ? line : []));
  if (!lines.length) lines.push([]);
  const rows = lines.map(line => {
    let nodes = line;
    if (align === 'left') nodes = [OMML_ALIGN_MARK, ...line];
    else if (align === 'right') nodes = [...line, OMML_ALIGN_MARK];
    else if (align === 'at=' || align === 'at.') {
      const at = ommlLineAnchor(line, align);
      nodes = at >= 0 ? [...line.slice(0, at), OMML_ALIGN_MARK, ...line.slice(at)] : [...line, OMML_ALIGN_MARK];
    }
    return `<m:e>${serializeChildren(nodes)}</m:e>`;
  }).join('');
  const bj = ['top', 'center', 'bottom'].includes(valign) ? valign : 'center';
  return `<m:eqArr><m:eqArrPr><m:baseJc m:val="${bj}"/>${ctrl()}</m:eqArrPr>${rows}</m:eqArr>`;
}

/** Serialize AST to an <m:oMath> element (or <m:oMathPara> when display). */
export function toOmml(docOrNode, opts = {}) {
  const display = opts.display ?? (docOrNode?.type === 'math' ? docOrNode.style !== 'inline' : false);
  const previousLevel = ommlLevel;
  ommlLevel = opts.level || (display ? 'D' : 'T');
  let body;
  try {
    body = docOrNode?.type === 'math' ? serializeChildren(docOrNode.children || []) : (Array.isArray(docOrNode) ? serializeChildren(docOrNode) : serializeNode(docOrNode));
  } finally {
    ommlLevel = previousLevel;
  }
  const math = `<m:oMath xmlns:m="${M_NS}" xmlns:w="${W_NS}">${body}</m:oMath>`;
  if (opts.wrap === false) return math;
  if (display) return `<m:oMathPara xmlns:m="${M_NS}" xmlns:w="${W_NS}"><m:oMathParaPr><m:jc m:val="centerGroup"/></m:oMathParaPr>${math.replace(/^<m:oMath[^>]*>|<\/m:oMath>$/g, '') ? `<m:oMath>${body}</m:oMath>` : math}</m:oMathPara>`;
  return math;
}

/** Serialize to a PowerPoint a14:m wrapper containing an inline m:oMath. */
export function toPowerPointMath(docOrNode) {
  const inner = toOmml(docOrNode, { display: false });
  return `<a14:m xmlns:a14="http://schemas.microsoft.com/office/drawing/2010/main" xmlns:m="${M_NS}" xmlns:w="${W_NS}">${inner}</a14:m>`;
}


// ---------------------------------------------------------------------------
// Structural clean-up shared by the OMML reader
// ---------------------------------------------------------------------------
const NARY_STOP_RELATIONS = new Set([...'=<>≤≥≠≈≡∼≃≅∝≪≫∈∉∋⊢⊨∣∥⊥→←↔⇒⇐⇔↦⟶⟵⟷⟹⟸⟺,;']);

/** Split an operator body at the first top-level relation or punctuation. */
function splitOperatorBody(nodes) {
  const list = nodes || [];
  let i = 0;
  for (; i < list.length; i++) {
    const n = list[i];
    if (n?.type === 'char' && (n.role === 'relation' || NARY_STOP_RELATIONS.has(n.value))) break;
  }
  if (i >= list.length) return [list, []];
  if (i === 0) return [[], list];
  return [list.slice(0, i), list.slice(i)];
}

const FUNCTION_NAMES = new Set([
  'sin', 'cos', 'tan', 'cot', 'sec', 'csc', 'arcsin', 'arccos', 'arctan', 'arccot', 'arcsec', 'arccsc',
  'sinh', 'cosh', 'tanh', 'coth', 'sech', 'csch', 'arsinh', 'arcosh', 'artanh',
  'log', 'ln', 'lg', 'exp', 'det', 'dim', 'ker', 'deg', 'gcd', 'hom', 'arg', 'Pr', 'tr', 'sgn', 'mod',
  'Re', 'Im', 'diag', 'span', 'rank', 'trace', 'lim', 'max', 'min', 'sup', 'inf', 'limsup', 'liminf',
]);

/** Collapse runs of upright letters that spell a function name into one text atom. */
function collapseFunctionRuns(nodes) {
  if (!Array.isArray(nodes)) return nodes;
  const out = [];
  let i = 0;
  while (i < nodes.length) {
    const n = nodes[i];
    if (n?.type === 'char' && n.role === 'function' && /^[A-Za-z]$/.test(n.value || '')) {
      let j = i, word = '';
      while (j < nodes.length && nodes[j]?.type === 'char' && nodes[j].role === 'function' && /^[A-Za-z]$/.test(nodes[j].value || '')) {
        word += nodes[j].value;
        j++;
      }
      if (word.length > 1 && FUNCTION_NAMES.has(word)) {
        out.push(A.text(word, 'function'));
        i = j;
        continue;
      }
    }
    out.push(collapseNodeChildren(n));
    i++;
  }
  return out;
}

function collapseNodeChildren(n) {
  if (!n || typeof n !== 'object') return n;
  if (Array.isArray(n.slots)) n.slots = n.slots.map(collapseFunctionRuns);
  if (Array.isArray(n.children)) n.children = collapseFunctionRuns(n.children);
  if (Array.isArray(n.rows)) {
    n.rows = n.rows.map(r => {
      if (Array.isArray(r)) return collapseFunctionRuns(r);
      if (r && Array.isArray(r.cells)) return { ...r, cells: r.cells.map(collapseFunctionRuns) };
      return r;
    });
  }
  return n;
}

// ---------------------------------------------------------------------------
// Chemistry detection: upright element symbols, subscripts, charges and
// reaction arrows become a \ce{...} template instead of plain mathematics.
// ---------------------------------------------------------------------------
const CHEM_ELEMENT_SET = new Set(ELEMENT_SYMBOLS);
const CHEM_ARROW_MAP = {
  rightarrow: '->', leftarrow: '<-', leftrightarrow: '<->', equilibrium: '<=>',
  equilibriumRight: '<=>>', equilibriumLeft: '<<=>',
  rightleftarrows: '<-->', leftrightarrows: '⇆', leftrightharpoons: '⇋',
  Rightarrow: '=>', Leftarrow: '<=', Leftrightarrow: '<==>',
  longrightarrow: '-->', longleftarrow: '<--', longleftrightarrow: '⟷',
  Longrightarrow: '=>', Longleftarrow: '<=', Longleftrightarrow: '<==>',
  longequal: '==',
  mapsto: '↦', rightharpoonup: '->', leftharpoonup: '<-', rightharpoondown: '->', leftharpoondown: '<-',
};
// Canonical mhchem token for an arrow glyph that reached us as a plain run.
const CHEM_CHAR_TO_TOKEN = {
  '→': '->', '←': '<-', '↔': '<->', '⇌': '<=>', '⇋': '⇋', '⇄': '<-->', '⇆': '⇆',
  '⇔': '<==>', '⟶': '-->', '⟵': '<--', '⟷': '⟷', '⟹': '=>', '⟸': '<=', '⟺': '<==>',
};
// Characters whose line role does not make a run mathematical.  A run coming
// back from OMML has every character in the upright style, so operators such
// as the plus sign, the hydrate dot and the gas/precipitate arrows are neutral.
const CHEM_NEUTRAL_CHARS = new Set([...'·⋅.•↑↓+−-–()[]{}^_ ,;\u00a0\u2009\u2003→←↔⇒⇐⇔⇌⇋⇄⇆⟶⟵⟷⟹⟸⟺↦⇀↼⇁↽']);

function plainTextOf(nodes) {
  let s = '';
  for (const n of nodes || []) {
    if (!n) continue;
    if (n.type === 'char') s += n.value || '';
    else if (n.type === 'text') s += n.text || '';
    else if (n.type === 'space') s += ' ';
    else if (Array.isArray(n.slots)) s += n.slots.map(plainTextOf).join('');
    else if (Array.isArray(n.children)) s += plainTextOf(n.children);
  }
  return s.replace(/\s+/g, ' ').trim();
}

function chemSerialize(nodes, state) {
  let out = '';
  for (const n of nodes || []) {
    if (!n) continue;
    if (n.type === 'char') {
      const v = n.value || '';
      if (v === ' ' || v === '\u00a0' || v === '\u2009' || v === '\u2003') { out += ' '; continue; }
      if (v === '−' || v === '–') { out += '-'; continue; }
      if (v === '·' || v === '⋅' || v === '•') { out += '·'; continue; }
      const marked = n.props?.arrowKind;
      if (marked && CHEM_ARROW_MAP[marked]) {
        state.arrow = true;
        out += ` ${CHEM_ARROW_MAP[marked]} `;
        continue;
      }
      if (CHEM_CHAR_TO_TOKEN[v]) {
        state.arrow = true;
        out += ` ${CHEM_CHAR_TO_TOKEN[v]} `;
        continue;
      }
      if ('=<>'.includes(v)) { state.invalid = true; return null; }
      out += v;
      continue;
    }
    if (n.type === 'text') { out += n.text || ''; continue; }
    if (n.type === 'space') { out += ' '; continue; }
    if (n.type === 'row') {
      const s = chemSerialize(n.children, state);
      if (s == null) return null;
      out += s;
      continue;
    }
    if (n.type === 'template') {
      const t = n.template;
      if (t === 'scripts') {
        const base = chemSerialize(n.slots?.[0] || [], state);
        if (base == null) return null;
        const sub = chemSerialize(n.slots?.[1] || [], state);
        if (sub == null) return null;
        const sup = chemSerialize(n.slots?.[2] || [], state);
        if (sup == null) return null;
        if (n.props?.pre) out += (sup ? `^{${sup}}` : '') + (sub ? `_{${sub}}` : '') + base;
        else out += base + (sub ? `_{${sub}}` : '') + (sup ? `^{${sup}}` : '');
        continue;
      }
      if (t === 'arrow') {
        const sym = CHEM_ARROW_MAP[n.props?.kind || 'rightarrow'];
        if (!sym) { state.invalid = true; return null; }
        const above = plainTextOf(n.slots?.[0] || []);
        const below = plainTextOf(n.slots?.[1] || []);
        state.arrow = true;
        out += ` ${sym}${above ? `[${above}]` : ''}${below ? `[${below}]` : ''} `;
        continue;
      }
      if (t === 'overunder') {
        const baseNodes = n.slots?.[0] || [];
        const baseText = plainTextOf(baseNodes);
        const kind = n.props?.kind || '';
        if (['overset', 'underset', 'overarrow', 'underarrow'].includes(kind)) {
          let sym = null;
          if (baseNodes.length === 1 && baseNodes[0]?.type === 'template' && baseNodes[0].template === 'arrow') {
            sym = CHEM_ARROW_MAP[baseNodes[0].props?.kind || 'rightarrow'] || null;
          } else if (baseNodes.length === 1 && baseNodes[0]?.type === 'char' && baseNodes[0].props?.arrowKind) {
            sym = CHEM_ARROW_MAP[baseNodes[0].props.arrowKind] || null;
          } else if (baseText.length === 1 && CHEM_CHAR_TO_TOKEN[baseText]) {
            sym = CHEM_CHAR_TO_TOKEN[baseText];
          }
          if (sym) {
            const label = plainTextOf(n.slots?.[1] || []);
            state.arrow = true;
            out += kind === 'underset' || kind === 'underarrow'
              ? ` ${sym}[][${label}] ` : ` ${sym}[${label}] `;
            continue;
          }
        }
        state.invalid = true;
        return null;
      }
      if (t === 'fence') {
        const left = n.props?.left ?? '(', right = n.props?.right ?? ')';
        if (!'()[]{}'.includes(left) || !'()[]{}'.includes(right)) { state.invalid = true; return null; }
        if ((n.slots || []).length > 1) { state.invalid = true; return null; }
        const inner = chemSerialize(n.slots?.[0] || [], state);
        if (inner == null) return null;
        out += left + inner + right;
        continue;
      }
      state.invalid = true;
      return null;
    }
    if (n.type === 'arrow') {
      const sym = CHEM_ARROW_MAP[n.props?.kind || 'rightarrow'];
      if (!sym) { state.invalid = true; return null; }
      const above = plainTextOf(n.slots?.[0] || []);
      const below = plainTextOf(n.slots?.[1] || []);
      state.arrow = true;
      out += ` ${sym}${above ? `[${above}]` : ''}${below ? `[${below}]` : ''} `;
      continue;
    }
    if (n.type === 'fence') {
      const left = n.props?.left ?? '(', right = n.props?.right ?? ')';
      if (!'()[]{}'.includes(left) || !'()[]{}'.includes(right)) { state.invalid = true; return null; }
      if ((n.slots || []).length > 1) { state.invalid = true; return null; }
      const inner = chemSerialize(n.slots?.[0] || [], state);
      if (inner == null) return null;
      out += left + inner + right;
      continue;
    }
    state.invalid = true;
    return null;
  }
  return out;
}

function splitTopLevel(text, sep) {
  const parts = [];
  let depth = 0, start = 0;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (ch === '{' || ch === '[' || ch === '(') depth++;
    else if (ch === '}' || ch === ']' || ch === ')') depth = Math.max(0, depth - 1);
    else if (ch === sep && depth === 0) { parts.push(text.slice(start, i)); start = i + 1; }
  }
  parts.push(text.slice(start));
  return parts;
}

function validateChemSpecies(raw) {
  let s = String(raw || '').trim();
  if (!s) return false;
  s = s.replace(/^\d+(?:\.\d+)?/, '');
  if (!s) return false;
  if (/^hν$/.test(s)) return true;
  let i = 0, elements = 0;
  const readScriptAt = () => {
    if (s[i] !== '_' && s[i] !== '^') return true;
    while (s[i] === '_' || s[i] === '^') {
      const marker = s[i++];
      if (s[i] === '{') {
        const end = s.indexOf('}', i + 1);
        if (end < 0) return false;
        const body = s.slice(i + 1, end);
        if (!body || !(marker === '_' ? /^\d+$/ : /^[0-9+\-]+$/).test(body)) return false;
        i = end + 1;
      } else if (marker === '_') {
        if (!/\d/.test(s[i] || '')) return false;
        while (i < s.length && /\d/.test(s[i])) i++;
      } else {
        if (!/[+\-0-9]/.test(s[i] || '')) return false;
        while (i < s.length && /[+\-0-9]/.test(s[i])) i++;
      }
    }
    return true;
  };
  while (i < s.length) {
    const ch = s[i];
    if (ch === '(' || ch === '[') {
      const close = ch === '(' ? ')' : ']';
      let depth = 1, j = i + 1;
      for (; j < s.length; j++) {
        if (s[j] === ch) depth++;
        else if (s[j] === close) { depth--; if (depth === 0) break; }
      }
      if (depth !== 0) return false;
      const inner = s.slice(i + 1, j);
      if (/^(?:s|l|g|aq|cr|am)$/.test(inner)) { /* state label */ }
      else if (!validateChemSpecies(inner)) return false;
      else elements++;
      i = j + 1;
      if (s[i] === '_') {
        i++;
        if (s[i] === '{') { const end = s.indexOf('}', i + 1); if (end < 0 || !/^\d+$/.test(s.slice(i + 1, end))) return false; i = end + 1; }
        else { while (i < s.length && /\d/.test(s[i])) i++; }
      }
      continue;
    }
    if (/[A-Z]/.test(ch)) {
      const two = s.slice(i, i + 2);
      if (two.length === 2 && /[a-z]/.test(two[1]) && CHEM_ELEMENT_SET.has(two)) i += 2;
      else if (CHEM_ELEMENT_SET.has(ch)) i += 1;
      else return false;
      elements++;
      if (!readScriptAt()) return false;
      continue;
    }
    if (ch === 'e' && !/[a-z]/.test(s[i + 1] || '')) {
      // Free electron, e- / e^{-}.
      i += 1;
      elements++;
      if (!readScriptAt()) return false;
      continue;
    }
    if (/[0-9]/.test(ch)) { i++; continue; }
    if (ch === '·' || ch === '.') { i++; if (s[i] === '·' || s[i] === '.') i++; continue; }
    if (ch === '↑' || ch === '↓') { i++; continue; }
    if (ch === '^' || ch === '_') {
      if (!readScriptAt()) return false;
      continue;
    }
    if ((ch === '+' || ch === '-') && i === s.length - 1) { i++; continue; }
    if (ch === ' ') { i++; continue; }
    return false;
  }
  return elements > 0;
}

function validateChemText(text) {
  const t = String(text || '');
  const arrowRe = /(<<=>|<=>>|<==>|<-->|<=>|<->|<--|-->|<=|=>|->|<-|⟷|⟶|⟵|⟺|⟹|⟸|⇌|⇋|⇄|⇆|↔|→|←|⇒|⇐|⇔)/g;
  const parts = [];
  let last = 0, m, hasArrow = false;
  while ((m = arrowRe.exec(t))) {
    parts.push({ type: 'species', value: t.slice(last, m.index) });
    let i = arrowRe.lastIndex;
    for (let c = 0; c < 2; c++) {
      if (t[i] === '[') {
        let depth = 0, j = i;
        for (; j < t.length; j++) {
          if (t[j] === '[') depth++;
          else if (t[j] === ']') { depth--; if (depth === 0) break; }
        }
        if (j >= t.length) return { ok: false };
        i = j + 1;
      }
    }
    parts.push({ type: 'arrow', value: m[0] });
    last = i;
    arrowRe.lastIndex = i;
    hasArrow = true;
  }
  parts.push({ type: 'species', value: t.slice(last) });
  let species = 0, hasPlus = false;
  for (const p of parts) {
    if (p.type === 'arrow') continue;
    const seg = p.value.trim();
    if (!seg) {
      if (hasArrow) continue;
      return { ok: false };
    }
    if (/[=<>]/.test(seg)) return { ok: false };
    const items = splitTopLevel(seg, '+');
    if (items.length > 1) hasPlus = true;
    for (const it of items) {
      if (!validateChemSpecies(it.trim())) return { ok: false };
      species++;
    }
  }
  if (!species) return { ok: false };
  if (hasArrow && species < 2) return { ok: false };
  return { ok: true, hasArrow, hasPlus };
}

function countChemElements(text) {
  let count = 0;
  for (let i = 0; i < text.length;) {
    const ch = text[i];
    if (/[A-Z]/.test(ch)) {
      const two = text.slice(i, i + 2);
      if (two.length === 2 && /[a-z]/.test(two[1]) && CHEM_ELEMENT_SET.has(two)) { count++; i += 2; continue; }
      if (CHEM_ELEMENT_SET.has(ch)) count++;
      i += 1;
      continue;
    }
    i += 1;
  }
  return count;
}

function uprightChemNodes(nodes) {
  for (const n of nodes || []) {
    if (!n) continue;
    if (n.type === 'char') {
      if (['variable', 'operator', 'relation'].includes(n.role) && !CHEM_NEUTRAL_CHARS.has(n.value || '')) return false;
      continue;
    }
    if (n.type === 'template') {
      if (n.template === 'arrow') continue;
      for (const slot of n.slots || []) if (!uprightChemNodes(slot)) return false;
      continue;
    }
    if (n.type === 'row' || n.type === 'fence') {
      if (!uprightChemNodes(n.children || (n.slots || []).flat())) return false;
      continue;
    }
    if (n.type === 'matrix' || n.type === 'pile') return false;
  }
  return true;
}

function wrapChemistry(nodes) {
  if (!Array.isArray(nodes) || !nodes.length) return nodes;
  if (nodes.some(n => n?.type === 'template' && (n.template === 'chem-equation' || n.template === 'chem-formula'))) return nodes;
  const state = { arrow: false, invalid: false };
  const text = chemSerialize(nodes, state);
  if (text == null || state.invalid) return nodes;
  const trimmed = text.replace(/\s+/g, ' ').trim();
  if (!trimmed) return nodes;
  if (!uprightChemNodes(nodes)) return nodes;
  const check = validateChemText(trimmed);
  if (!check.ok) return nodes;
  const elementCount = countChemElements(trimmed);
  const electron = /(?:^|[^A-Za-z])e(?:\^\{?\s*[-−]\s*\}|[-−])/.test(trimmed);
  const photon = trimmed.includes('hν');
  if (elementCount === 0 && !electron && !photon) return nodes;
  const hasSub = trimmed.includes('_');
  const hasSup = trimmed.includes('^');
  const hasState = /\((?:s|l|g|aq|cr|am)\)/.test(trimmed);
  const hasHydrate = trimmed.includes('·');
  const looksChemical = check.hasArrow || check.hasPlus || hasSub || hasSup || hasState || hasHydrate
    || elementCount >= 2 || electron || photon;
  if (!looksChemical) return nodes;
  try {
    if (check.hasArrow) {
      const eq = parseChemEquation(trimmed);
      if (eq.warnings?.length) return nodes;
      return [A.template('chem-equation', [eq.children], { source: trimmed })];
    }
    if (check.hasPlus) {
      const eq = parseChemEquation(trimmed);
      if (eq.warnings?.length) return nodes;
      return [A.template('chem-formula', [eq.children], { source: trimmed, mode: 'formula' })];
    }
    const f = parseChemFormula(trimmed);
    if (f.warnings?.length) return nodes;
    return [A.template('chem-formula', [f.nodes], { source: trimmed, mode: 'formula' })];
  } catch {
    return nodes;
  }
}

// ---------------------------------------------------------------------------
// OMML → AST
// ---------------------------------------------------------------------------
function kids(el) { return elemChildren(el); }
function child(el, name) { return kids(el).find(k => localName(k.tag) === name); }
function childrenNamed(el, name) { return kids(el).filter(k => localName(k.tag) === name); }
function seqFrom(el, name) {
  const c = name ? child(el, name) : el;
  return c ? parseChildren(c) : [];
}
function parseChildren(el, ctx = {}) {
  const out = [];
  for (const k of kids(el)) out.push(...parseEl(k, ctx));
  return out;
}
function val(el, name, def = '') {
  const c = child(el, name);
  return c?.attrs?.['m:val'] ?? c?.attrs?.val ?? c?.attrs?.['w:val'] ?? def;
}

function splitRunText(text, n) {
  if (n.props?.nor) return [A.text(text, 'text')];
  const out = [];
  for (const ch of text) {
    if (ch === ' ') { out.push(A.space('custom', 0.25)); continue; }
    let role = null;
    if (n.style === 'p') role = /[0-9]/.test(ch) ? 'number' : /\p{L}/u.test(ch) ? 'function' : null;
    else if (n.style === 'b') role = 'vector';
    else if (n.style === 'bi') role = 'tensor';
    else if (n.scr === 'double-struck') role = 'blackboard';
    else if (n.scr === 'fraktur') role = 'fraktur';
    else if (n.scr === 'script') role = 'script';
    else if (n.scr === 'monospace') role = 'mono';
    else if (n.scr === 'sans-serif') role = 'sans';
    out.push(A.char(ch, role, n.color ? { color: n.color } : {}));
  }
  return out;
}

function parseEl(el, ctx = {}) {
  const tag = localName(el.tag);
  switch (tag) {
    case 'oMath':
    case 'oMathPara': {
      if (tag === 'oMathPara') {
        const jc = val(el, 'jc', 'centerGroup');
        return parseChildren(el, ctx);
      }
      return parseChildren(el, ctx);
    }
    case 'r': {
      const t = child(el, 't');
      const text = t ? textContent(t) : '';
      if (!text) return [];
      const rpr = child(el, 'rPr');
      let nor = false, sty = null, scr = null;
      if (rpr) {
        nor = !!child(rpr, 'nor');
        sty = val(rpr, 'sty', '') || null;
        scr = val(rpr, 'scr', '') || null;
      }
      let color = null, arrowKind = null;
      const wrpr = kids(el).find(k => localName(k.tag) === 'rPr' && String(k.tag).startsWith('w:'));
      if (wrpr) {
        for (const k of kids(wrpr)) {
          const ln = localName(k.tag);
          if (ln === 'color') color = k.attrs?.['w:val'] || k.attrs?.val || null;
          if (ln === 'rStyle') {
            const styleName = k.attrs?.['w:val'] || k.attrs?.val || '';
            if (styleName === 'FormularlyChemArrowEquilibriumRight') arrowKind = 'equilibriumRight';
            else if (styleName === 'FormularlyChemArrowEquilibriumLeft') arrowKind = 'equilibriumLeft';
          }
        }
      }
      const n = { props: { nor }, style: sty, scr, color };
      return splitRunText(text, n).map(x => {
        const out = color ? { ...x, color } : x;
        if (arrowKind && out.type === 'char') out.props = { ...(out.props || {}), arrowKind };
        return out;
      });
    }
    case 'f': {
      const type = val(el, 'fPr', '') || (child(el, 'fPr') ? val(child(el, 'fPr'), 'type', 'bar') : 'bar');
      const fpr = child(el, 'fPr');
      const typ = fpr ? val(fpr, 'type', 'bar') : 'bar';
      const variant = typ === 'noBar' ? 'bar' : typ === 'skw' || typ === 'lin' ? (typ === 'lin' ? 'slash' : 'beveled') : 'bar';
      const num = seqFrom(el, 'num'), den = seqFrom(el, 'den');
      if (typ === 'noBar') return [A.template('binom', [num, den], {})];
      return [A.template('frac', [num, den], { variant })];
    }
    case 'rad': {
      const radpr = child(el, 'radPr');
      const hide = radpr ? val(radpr, 'degHide', '0') : '0';
      const deg = seqFrom(el, 'deg'), body = seqFrom(el, 'e');
      if (hide === '1' || hide === 'true' || deg.length === 0) return [A.template('root', [body], { index: false })];
      return [A.template('root', [body, deg], { index: true })];
    }
    case 'sSup':
    case 'sSub':
    case 'sSubSup': {
      const base = seqFrom(el, 'e');
      const sub = tag === 'sSup' ? [] : seqFrom(el, 'sub');
      const sup = tag === 'sSub' ? [] : seqFrom(el, 'sup');
      return [A.template('scripts', [base, sub, sup], { hasSub: !!sub.length, hasSup: !!sup.length })];
    }
    case 'sPre': {
      const sub = seqFrom(el, 'sub'), sup = seqFrom(el, 'sup'), base = seqFrom(el, 'e');
      return [A.template('scripts', [base, sub, sup], { pre: true, hasSub: !!sub.length, hasSup: !!sup.length })];
    }
    case 'nary': {
      const npr = child(el, 'naryPr');
      const op = npr ? (val(npr, 'chr', '∫') || '∫') : '∫';
      const loc = npr ? val(npr, 'limLoc', 'subSup') : 'subSup';
      const sub = seqFrom(el, 'sub'), sup = seqFrom(el, 'sup');
      // Word stores the whole rest of the expression, relations included, in
      // the operator body.  The relation (and punctuation) belongs to the
      // surrounding expression, not to the integrand/summand.
      const [body, rest] = splitOperatorBody(seqFrom(el, 'e'));
      const integral = /[∫∬∭∮∯∰]/.test(op);
      return [A.template('nary', [body, sub, sup, [], []], { op, limits: loc === 'undOvr' ? 'abovebelow' : 'scripts', integral }), ...rest];
    }
    case 'd': {
      const dpr = child(el, 'dPr');
      const beg = dpr ? (val(dpr, 'begChr', '(') || '') : '(';
      const end = dpr ? (val(dpr, 'endChr', ')') || '') : ')';
      const sep = dpr ? (val(dpr, 'sepChr', '|') || '|') : '|';
      const segs = childrenNamed(el, 'e').map(x => parseChildren(x, ctx));
      // Cases: single e containing eqArr
      if (segs.length === 1 && segs[0].length === 1 && (segs[0][0].type === 'lines' || segs[0][0].type === 'pile')) {
        const stack = segs[0][0];
        return [A.template('cases', stack.lines || stack.rows, { left: beg, right: end })];
      }
      if (segs.length <= 1) return [A.template('fence', [segs[0] || []], { left: beg, right: end })];
      return [A.template('fence', segs, { left: beg, right: end, middle: sep })];
    }
    case 'm': {
      const rows = childrenNamed(el, 'mr').map(mr => childrenNamed(mr, 'e').map(x => parseChildren(x, ctx)));
      const maxCols = Math.max(...rows.map(r => r.length), 1);
      const grid = rows.map(r => Array.from({ length: maxCols }, (_, c) => r[c] || []));
      const mpr = child(el, 'mPr');
      let colAligns = [];
      if (mpr) {
        const mcs = child(mpr, 'mcs');
        if (mcs) {
          for (const mc of childrenNamed(mcs, 'mc')) {
            const mcpr = child(mc, 'mcPr');
            const count = mcpr ? parseInt(val(mcpr, 'count', '1'), 10) : 1;
            const jc = mcpr ? val(mcpr, 'mcJc', 'center') : 'center';
            const a = { left: 'l', center: 'c', right: 'r' }[jc] || 'c';
            for (let i = 0; i < count; i++) colAligns.push(a);
          }
        }
      }
      return [A.matrix(grid.length ? grid : [[[]]], { fence: null, align: colAligns[0] || 'c', colAligns })];
    }
    case 'eqArr': {
      const eqpr = child(el, 'eqArrPr');
      const bj = eqpr ? val(eqpr, 'baseJc', 'center') : 'center';
      const valign = ({ top: 'top', t: 'top', center: 'center', c: 'center', bottom: 'bottom', b: 'bottom' })[bj] || 'center';
      const rawRows = childrenNamed(el, 'e').map(x => parseChildren(x, ctx));
      const rows = [];
      let sawRelation = false, sawDot = false, sawLeft = false, sawRight = false;
      for (const raw of rawRows) {
        const row = [];
        for (let i = 0; i < raw.length; i++) {
          const node = raw[i];
          if (node?.type === 'char' && (node.value === '&' || node.props?.alignMark)) {
            let next = null, prev = null;
            for (let j = i + 1; j < raw.length; j++) { if (raw[j]?.type !== 'space') { next = raw[j]; break; } }
            for (let j = i - 1; j >= 0; j--) { if (raw[j]?.type !== 'space') { prev = raw[j]; break; } }
            if (!next) sawRight = true;
            else if (next.type === 'char') {
              const value = next.value ?? '';
              const role = next.role || A.classifyRole(value);
              if (role === 'relation') sawRelation = true;
              else if (value === '.' && next.role !== 'text') sawDot = true;
              else if (!prev) sawLeft = true;
            } else if (!prev) sawLeft = true;
            continue;
          }
          row.push(node);
        }
        rows.push(row);
      }
      let align = 'center';
      if (sawRelation) align = 'at=';
      else if (sawDot) align = 'at.';
      else if (sawRight) align = 'right';
      else if (sawLeft) align = 'left';
      return [A.normalizeNode({ type: 'lines', lines: rows.length ? rows : [[]], align, valign })];
    }
    case 'acc': {
      const accpr = child(el, 'accPr');
      const chr = accpr ? val(accpr, 'chr', '^') : '^';
      const kind = { '˙': 'dot', '¨': 'ddot', '⃛': 'dddot', '^': 'hat', 'ˆ': 'hat', '~': 'tilde', '˜': 'tilde', '¯': 'bar', '→': 'overrightarrow', '←': 'overleftarrow', '↔': 'overleftrightarrow', 'ˇ': 'check', '˘': 'breve', '˚': 'ring', '/': 'not' }[chr] || 'hat';
      return [A.template('accent', [seqFrom(el, 'e')], { kind })];
    }
    case 'bar': {
      const bpr = child(el, 'barPr');
      const pos = bpr ? val(bpr, 'pos', 'top') : 'top';
      const kind = pos === 'bot' ? 'underline' : 'overline';
      return [A.template('overunder', [seqFrom(el, 'e')], { kind })];
    }
    case 'groupChr': {
      const gpr = child(el, 'groupChrPr');
      const chr = gpr ? val(gpr, 'chr', '⏞') : '⏞';
      const pos = gpr ? val(gpr, 'pos', 'top') : 'top';
      let kind = pos === 'bot' ? 'underbrace' : 'overbrace';
      if (chr === '→') kind = pos === 'bot' ? 'underarrow' : 'overarrow';
      if (chr === '←') kind = pos === 'bot' ? 'underleftarrow' : 'overleftarrow';
      return [A.template('overunder', [seqFrom(el, 'e')], { kind })];
    }
    case 'limLow':
    case 'limUpp': {
      const base = seqFrom(el, 'e'), lim = seqFrom(el, 'lim');
      const baseText = A.toPlainText(base);
      const isOver = tag === 'limUpp';
      // Big operator / limit operator
      if (BIG_OPS.has(baseText) || ['lim', 'max', 'min', 'sup', 'inf'].includes(baseText)) {
        return [A.template('nary', [[], isOver ? [] : lim, isOver ? lim : [], [], []], { op: baseText, limits: 'abovebelow', operatorText: !BIG_OPS.has(baseText), integral: /[∫∮]/.test(baseText) })];
      }
      // Arrow
      if (base.some(n => n.type === 'char' && /[→←↔⇒⇐⇔⇌⇄⇋⇆⟶⟵⟷⟹⟸⟺↦⇀↼⇁↽]/.test(n.value))) {
        const ch = base.map(n => n.value || '').join('');
        const marked = base.find(n => n.type === 'char' && n.props?.arrowKind)?.props?.arrowKind;
        const kind = marked || Object.entries({ rightarrow: '→', leftarrow: '←', leftrightarrow: '↔', Rightarrow: '⇒', Leftarrow: '⇐', Leftrightarrow: '⇔', mapsto: '↦', equilibrium: '⇌', leftrightharpoons: '⇋', rightleftarrows: '⇄', leftrightarrows: '⇆', longrightarrow: '⟶', longleftarrow: '⟵', longleftrightarrow: '⟷', Longrightarrow: '⟹', Longleftarrow: '⟸', Longleftrightarrow: '⟺', rightharpoonup: '⇀', leftharpoonup: '↼', rightharpoondown: '⇁', leftharpoondown: '↽' }).find(([, v]) => v === ch)?.[0] || 'rightarrow';
        return [A.template('arrow', [isOver ? lim : [], isOver ? [] : lim], { kind })];
      }
      // Labelled arrow that lost its outer label slot on one side: keep the
      // arrow template so both conditions around one arrow survive.
      if (base.length === 1 && base[0].type === 'template' && base[0].template === 'arrow') {
        const node = A.clone(base[0]);
        if (!Array.isArray(node.slots)) node.slots = [[], []];
        while (node.slots.length < 2) node.slots.push([]);
        if (isOver) node.slots[0] = lim; else node.slots[1] = lim;
        return [node];
      }
      // groupChr base with label (overbrace/underbrace/overarrow)
      if (base.length === 1 && base[0].type === 'template' && base[0].template === 'overunder') {
        const node = A.clone(base[0]);
        node.slots[1] = lim;
        return [node];
      }
      return [A.template('overunder', [base, lim], { kind: isOver ? 'overset' : 'underset' })];
    }
    case 'func': {
      const fname = child(el, 'fName'), body = seqFrom(el, 'e');
      if (fname) {
        const nameNodes = parseChildren(fname, ctx);
        // limLow/limUpp inside fName
        if (nameNodes.length === 1 && nameNodes[0].type === 'template' && nameNodes[0].template === 'nary') {
          const [inner, rest] = splitOperatorBody(body);
          nameNodes[0].slots[0] = inner;
          return [...nameNodes, ...rest];
        }
        const nameText = A.toPlainText(nameNodes);
        return [...nameNodes, ...body];
      }
      return body;
    }
    case 'borderBox':
    case 'box': {
      const body = seqFrom(el, 'e');
      return [A.box('rect', body, {})];
    }
    case 'phant': {
      const ppr = child(el, 'phantPr');
      const show = ppr ? val(ppr, 'show', '1') : '1';
      const body = seqFrom(el, 'e');
      if (show === '0') return [A.template('phantom', [body], {})];
      return body;
    }
    case 'rPr':
    case 'ctrlPr':
    case 'oMathParaPr':
    case 'sSupPr':
    case 'sSubPr':
    case 'sSubSupPr':
    case 'sPrePr':
    case 'fPr':
    case 'radPr':
    case 'naryPr':
    case 'dPr':
    case 'mPr':
    case 'eqArrPr':
    case 'accPr':
    case 'barPr':
    case 'groupChrPr':
    case 'funcPr':
    case 'borderBoxPr':
    case 'phantPr':
      return [];
    default: {
      // Unknown/inline wrapper: parse children
      return parseChildren(el, ctx);
    }
  }
}

/** Parse OMML XML string into an AST root (or array). */
export function fromOmml(input, opts = {}) {
  let tree;
  if (typeof input === 'string') {
    const parsed = parseXml(input);
    tree = parsed.children.find(c => c.tag);
  } else {
    tree = input;
  }
  if (!tree) return A.createMath([]);
  let nodes = parseEl(tree, {});
  nodes = collapseFunctionRuns(nodes);
  nodes = wrapChemistry(nodes);
  const wrappedPara = typeof input === 'string' && /<m:oMathPara[\s>]/.test(input);
  return A.createMath(nodes, { style: opts.style || (wrappedPara ? 'display' : 'inline') });
}

export default { toOmml, toPowerPointMath, fromOmml };

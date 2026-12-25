/**
 * AsciiMath serializer/parser subset + Unicode plain-text export.
 */
import * as A from './ast.js';
import { styledChar } from './styled.js';

const CHAR_TO_ASCII = {
  'α':'alpha','β':'beta','γ':'gamma','δ':'delta','ε':'epsilon','ζ':'zeta','η':'eta','θ':'theta','ι':'iota','κ':'kappa','λ':'lambda','μ':'mu','ν':'nu','ξ':'xi','π':'pi','ρ':'rho','σ':'sigma','τ':'tau','υ':'upsilon','φ':'phi','χ':'chi','ψ':'psi','ω':'omega',
  'Γ':'Gamma','Δ':'Delta','Θ':'Theta','Λ':'Lambda','Ξ':'Xi','Π':'Pi','Σ':'Sigma','Φ':'Phi','Ψ':'Psi','Ω':'Omega',
  '∞':'oo','∑':'sum','∏':'prod','∫':'int','∮':'oint','√':'sqrt','±':'+-','∓':'-+','×':'xx','÷':'/:','≠':'!=','≤':'<=','≥':'>=','≈':'~~','∈':'in','∉':'notin','⊂':'sub','⊆':'sube','⊃':'sup','⊇':'supe','∪':'uu','∩':'nn','→':'->','←':'<-','↔':'<->','⇒':'=>','⇐':'<=','⇔':'<=>','∂':'del','∇':'grad','∀':'AA','∃':'EE','∧':'and','∨':'or','¬':'not','⊥':'_|_','⊤':'TT','ℝ':'RR','ℂ':'CC','ℤ':'ZZ','ℕ':'NN','ℚ':'QQ','·':'*','−':'-',
};

export function toAsciiMath(docOrNode) {
  const node = docOrNode?.type === 'math' ? docOrNode : A.createMath([docOrNode]);
  const seq = nodes => (nodes || []).map(ser).join('');
  function ser(n) {
    if (!n) return '';
    switch (n.type) {
      case 'char': return CHAR_TO_ASCII[n.value] || n.value;
      case 'text': return `"${(n.text || '').replace(/"/g, '\\"')}"`;
      case 'space': return { thin: ' ', medium: '  ', thick: '   ', quad: '    ', negthin: '' }[n.width] || ' ';
      case 'template': {
        const p = n.props || {}, s = n.slots || [];
        if (n.template === 'frac') return `(${seq(s[0])})/(${seq(s[1])})`;
        if (n.template === 'binom') return `((${seq(s[0])}),((${seq(s[1])})))`;
        if (n.template === 'root') return (p.index ? `root(${seq(s[1])})(${seq(s[0])})` : `sqrt(${seq(s[0])})`);
        if (n.template === 'scripts') {
          let base = seq(s[0]);
          if (p.pre) { base = `""_{${seq(s[1])}}^{${seq(s[2])}}${base}`; }
          else { if ((s[1] || []).length) base += `_${wrap(seq(s[1]))}`; if ((s[2] || []).length) base += `^${wrap(seq(s[2]))}`; }
          return base;
        }
        if (n.template === 'nary') {
          const op = CHAR_TO_ASCII[p.op] || p.op || 'sum';
          let out = op;
          if ((s[1] || []).length) out += `_(${seq(s[1])})`;
          if ((s[2] || []).length) out += `^(${seq(s[2])})`;
          if ((s[0] || []).length) out += ` ${seq(s[0])}`;
          return out;
        }
        if (n.template === 'fence') return `(${seq(s[0])})`;
        if (n.template === 'accent') return `hat(${seq(s[0])})`;
        if (n.template === 'cases') return `{(${s.map(x => seq(x)).join(', ')}):}`;
        if (n.template === 'chem-formula' || n.template === 'chem-equation') return `"${A.toPlainText({ type: 'row', children: s[0] || [] })}"`;
        return seq((s || []).flat());
      }
      case 'matrix': return `[${(n.rows || []).map(r => r.cells.map(c => seq(c)).join(', ')).join('; ')}]`;
      case 'pile': return `{(${(n.rows || []).map(r => seq(r)).join(', ')}):}`;
      case 'lines': return `{(${(n.lines || []).map(r => seq(r)).join(', ')}):}`;
      case 'accent': return `hat(${seq(n.slots?.[0])})`;
      case 'overunder': return `${n.props?.kind || 'bar'}(${seq(n.slots?.[0])})`;
      case 'fence': return `${n.props?.left || '('}${seq(n.slots?.[0])}${n.props?.right || ')'}`;
      case 'arrow': return `->(${seq(n.slots?.[0])})`;
      case 'box': return `box(${seq(n.slots?.[0])})`;
      case 'strike': return `cancel(${seq(n.slots?.[0])})`;
      case 'chem-structure': return `"${n.props?.smiles || ''}"`;
      case 'orbital': return `"${n.props?.config || ''}"`;
      case 'lewis': return `"${n.props?.element || ''}"`;
      case 'row': return seq(n.children);
      default: return '';
    }
  }
  const wrap = x => (/^[A-Za-z0-9]+$/.test(x) || x.length === 1 ? x : `(${x})`);
  return seq(node.children || []);
}

/** Unicode linear text (useful for search / fallback / accessibility). */
export function toUnicodeMath(docOrNode) {
  const node = docOrNode?.type === 'math' ? docOrNode : A.createMath([docOrNode]);
  const seq = nodes => (nodes || []).map(ser).join('');
  function ser(n) {
    if (!n) return '';
    switch (n.type) {
      case 'char': return styledChar(n.value, n.role, n.style);
      case 'text': return n.text || '';
      case 'space': return ' ';
      case 'template': {
        const p = n.props || {}, s = n.slots || [];
        if (n.template === 'frac') return `(${seq(s[0])})/(${seq(s[1])})`;
        if (n.template === 'root') return (p.index ? `(${seq(s[1])})√` : '√') + `(${seq(s[0])})`;
        if (n.template === 'scripts') {
          const supMap = { '0':'⁰','1':'¹','2':'²','3':'³','4':'⁴','5':'⁵','6':'⁶','7':'⁷','8':'⁸','9':'⁹','+':'⁺','−':'⁻','-':'⁻','n':'ⁿ','i':'ⁱ' };
          const subMap = { '0':'₀','1':'₁','2':'₂','3':'₃','4':'₄','5':'₅','6':'₆','7':'₇','8':'₈','9':'₉','+':'₊','−':'₋','-':'₋' };
          const s1 = seq(s[1] || []), s2 = seq(s[2] || []);
          const conv = (str, map) => [...str].every(c => map[c]) ? [...str].map(c => map[c]).join('') : null;
          let out = seq(s[0] || []);
          if (s1) out += conv(s1, subMap) || `_(${s1})`;
          if (s2) out += conv(s2, supMap) || `^(${s2})`;
          return out;
        }
        if (n.template === 'nary') return `${p.op || '∑'}${(s[1] || []).length ? '_(' + seq(s[1]) + ')' : ''}${(s[2] || []).length ? '^(' + seq(s[2]) + ')' : ''} ${seq(s[0])}`;
        if (n.template === 'chem-formula' || n.template === 'chem-equation') return A.toPlainText({ type: 'row', children: s[0] || [] });
        if (n.template === 'fence') return `${p.left || ''}${seq(s[0])}${p.right || ''}`;
        if (n.template === 'cases') return `{ ${s.map(x => seq(x)).join('; ')}`;
        return (s || []).map(seq).join('');
      }
      case 'matrix': return `[${(n.rows || []).map(r => r.cells.map(seq).join(', ')).join('; ')}]`;
      case 'pile': return (n.rows || []).map(seq).join('; ');
      case 'lines': return (n.lines || []).map(seq).join('; ');
      case 'accent': return seq(n.slots?.[0]) + ({ dot: '\u0307', ddot: '\u0308', hat: '\u0302', tilde: '\u0303', bar: '\u0304', vec: '\u20d7' }[n.props?.kind] || '\u0302');
      case 'overunder': return seq(n.slots?.[0]);
      case 'fence': return `${n.props?.left || '('}${seq(n.slots?.[0])}${n.props?.right || ')'}`;
      case 'arrow': return ({ rightarrow: '→', leftarrow: '←', leftrightarrow: '↔', equilibrium: '⇌' }[n.props?.kind] || '→');
      case 'box': return seq(n.slots?.[0]);
      case 'strike': return seq(n.slots?.[0]);
      case 'chem-structure': return n.props?.smiles || '';
      case 'orbital': return n.props?.config || '';
      case 'lewis': return n.props?.element || '';
      case 'row': return seq(n.children);
      default: return '';
    }
  }
  return seq(node.children || []);
}

export default { toAsciiMath, toUnicodeMath };

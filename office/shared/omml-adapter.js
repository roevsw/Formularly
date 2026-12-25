// Adapter between the add-in persistence code (shared helpers) and the editor's
// canonical OMML codec in /app/js/core/omml.js.
import { toOmml, fromOmml } from '../../app/js/core/omml.js';

/** Convert editor AST -> OMML. host='ppt' returns an <m:oMath> for a14:m wrappers. */
export function astToOmml(ast, opts = {}) {
  const host = opts.host || 'word';
  let doc = ast;
  if (Array.isArray(ast)) doc = { version: 1, type: 'math', style: opts.display === false ? 'inline' : 'display', children: ast };
  else if (ast && ast.type !== 'math' && Array.isArray(ast.nodes)) doc = { version: 1, type: 'math', style: opts.display === false ? 'inline' : 'display', children: ast.nodes };
  else doc = { ...(ast || { type: 'math', children: [] }), type: 'math', children: ast?.children || [] };
  if (opts.display != null) doc.style = opts.display ? 'display' : 'inline';
  if (host === 'ppt') {
    const xml = toOmml(doc, { display: false, wrap: false });
    return xml.replace(/^<m:oMath[^>]*>/, '<m:oMath>');
  }
  return toOmml(doc, { display: doc.style !== 'inline' });
}

/** Parse OMML XML (fragment or Flat OPC string) into the editor AST. */
export function parseOmml(xml) {
  const s = String(xml || '');
  const m = s.match(/<m:oMath[\s\S]*?<\/m:oMath>/);
  const src = m ? m[0] : s;
  return fromOmml(src, { style: /<m:oMathPara[\s>]/.test(s) ? 'display' : 'inline' });
}

// Namespace-aware canonical XML form: ignores namespace prefixes, attribute order,
// insignificant inter-element whitespace and XML declaration.
function canonicalXml(xml) {
  const src = String(xml || '').replace(/^\s*<\?xml[^?]*\?>\s*/i, '');
  try {
    if (typeof DOMParser !== 'undefined') {
      const dom = new DOMParser().parseFromString(src, 'application/xml');
      if (!dom.querySelector('parsererror')) {
        const walk = n => {
          if (n.nodeType === 3 || n.nodeType === 4) {
            const t = n.nodeValue || '';
            return t.trim() ? t : '';
          }
          if (n.nodeType !== 1) return '';
          const attrs = [...n.attributes].filter(a => !a.name.startsWith('xmlns') && a.name !== 'xml:space')
            .map(a => [a.localName, a.value]).sort((a, b) => a[0].localeCompare(b[0]));
          const kids = [...n.childNodes].map(walk).join('');
          return `<${n.localName}${attrs.map(([k, v]) => ` ${k}="${v}"`).join('')}>${kids}</${n.localName}>`;
        };
        return walk(dom.documentElement);
      }
    }
  } catch { /* fall through */ }
  return src.replace(/\s+/g, ' ').trim();
}

/** Deterministic SHA-256 of semantically normalized OMML. */
export async function hashOmml(xml) {
  const s = canonicalXml(xml);
  try {
    const buf = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(s));
    return [...new Uint8Array(buf)].map(b => b.toString(16).padStart(2, '0')).join('');
  } catch {
    let h = 2166136261 >>> 0;
    for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619) >>> 0; }
    return h.toString(16).padStart(8, '0').repeat(8).slice(0, 64);
  }
}

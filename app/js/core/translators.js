/**
 * Translator registry — TDL translator equivalents.
 * Text formats are produced locally; binary/raster formats (PNG, DOCX, PPTX,
 * PDF) are delegated to the app's export pipeline / server.
 */
import * as A from './ast.js';
import { toLatex } from './latex.js';
import { toMathML, toMathMLDocument } from './mathml.js';
import { toOmml, toPowerPointMath } from './omml.js';
import { toAsciiMath, toUnicodeMath } from './asciimath.js';
import { renderMathSvg } from './render.js';

const escHtml = s => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

export const TRANSLATORS = [
  { id: 'latex', name: 'LaTeX', group: 'TeX', mime: 'text/x-latex', ext: 'tex' },
  { id: 'amslatex', name: 'AMS-LaTeX', group: 'TeX', mime: 'text/x-latex', ext: 'tex' },
  { id: 'plaintex', name: 'Plain TeX', group: 'TeX', mime: 'text/x-tex', ext: 'tex' },
  { id: 'markdown', name: 'Markdown ($$…$$)', group: 'TeX', mime: 'text/markdown', ext: 'md' },
  { id: 'mathml', name: 'Presentation MathML 3', group: 'MathML', mime: 'application/mathml+xml', ext: 'mml' },
  { id: 'mathml-annotation', name: 'MathML 3 + AST annotation', group: 'MathML', mime: 'application/mathml+xml', ext: 'mml' },
  { id: 'mathml-nonamespace', name: 'MathML (no namespace)', group: 'MathML', mime: 'application/mathml+xml', ext: 'mml' },
  { id: 'mathml-m', name: 'MathML (m: namespace prefix)', group: 'MathML', mime: 'application/mathml+xml', ext: 'mml' },
  { id: 'mathml-namespace-attr', name: 'MathML (namespace attr)', group: 'MathML', mime: 'application/mathml+xml', ext: 'mml' },
  { id: 'mathml-maple', name: 'MathML (Maple)', group: 'MathML', mime: 'application/mathml+xml', ext: 'mml' },
  { id: 'mathml-mathematica', name: 'MathML (Mathematica)', group: 'MathML', mime: 'application/mathml+xml', ext: 'mml' },
  { id: 'omml', name: 'Office Math (OMML)', group: 'Office', mime: 'application/xml', ext: 'xml' },
  { id: 'omml-pptx', name: 'PowerPoint a14:m Math', group: 'Office', mime: 'application/xml', ext: 'xml' },
  { id: 'docx', name: 'Microsoft Word (.docx)', group: 'Office', mime: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', ext: 'docx', binary: true, server: true },
  { id: 'pptx', name: 'Microsoft PowerPoint (.pptx)', group: 'Office', mime: 'application/vnd.openxmlformats-officedocument.presentationml.presentation', ext: 'pptx', binary: true, server: true },
  { id: 'asciimath', name: 'AsciiMath', group: 'Text', mime: 'text/plain', ext: 'txt' },
  { id: 'unicode', name: 'Unicode math text', group: 'Text', mime: 'text/plain', ext: 'txt' },
  { id: 'plain', name: 'Plain text', group: 'Text', mime: 'text/plain', ext: 'txt' },
  { id: 'json', name: 'Equation JSON (.eqe)', group: 'Interchange', mime: 'application/json', ext: 'eqe' },
  { id: 'svg', name: 'SVG vector image', group: 'Image', mime: 'image/svg+xml', ext: 'svg' },
  { id: 'png', name: 'PNG image', group: 'Image', mime: 'image/png', ext: 'png', binary: true, client: true },
  { id: 'html', name: 'HTML + MathML', group: 'Web', mime: 'text/html', ext: 'html' },
  { id: 'html-svg', name: 'HTML + inline SVG', group: 'Web', mime: 'text/html', ext: 'html' },
  { id: 'gmail', name: 'Gmail / email HTML', group: 'Web', mime: 'text/html', ext: 'html' },
  { id: 'outlook', name: 'Outlook HTML', group: 'Web', mime: 'text/html', ext: 'html' },
  { id: 'google-docs', name: 'Google Docs', group: 'Web', mime: 'text/html', ext: 'html' },
  { id: 'evernote', name: 'Evernote ENML', group: 'Web', mime: 'text/html', ext: 'html' },
  { id: 'blackboard', name: 'Blackboard', group: 'Education', mime: 'text/html', ext: 'html' },
  { id: 'webassign', name: 'WebAssign', group: 'Education', mime: 'text/plain', ext: 'txt' },
  { id: 'moodle', name: 'Moodle TeX filter', group: 'Education', mime: 'text/plain', ext: 'txt' },
  { id: 'texvc', name: 'Texvc / Wikipedia', group: 'Wiki', mime: 'text/plain', ext: 'txt' },
  { id: 'wikibooks', name: 'Wikibooks', group: 'Wiki', mime: 'text/plain', ext: 'txt' },
  { id: 'wikidot', name: 'Wikidot', group: 'Wiki', mime: 'text/plain', ext: 'txt' },
  { id: 'wikispaces', name: 'Wikispaces', group: 'Wiki', mime: 'text/plain', ext: 'txt' },
  { id: 'artofproblemsolving', name: 'Art of Problem Solving', group: 'Education', mime: 'text/plain', ext: 'txt' },
  { id: 'wiris', name: 'Wiris MathML', group: 'Web', mime: 'application/mathml+xml', ext: 'mml' },
  { id: 'mathjax', name: 'MathJax HTML', group: 'Web', mime: 'text/html', ext: 'html' },
  { id: 'katex', name: 'KaTeX HTML', group: 'Web', mime: 'text/html', ext: 'html' },
  { id: 'latex-delimited', name: 'LaTeX with \\( delimiters', group: 'TeX', mime: 'text/x-latex', ext: 'tex' },
  { id: 'rtf', name: 'RTF (Unicode math)', group: 'Text', mime: 'application/rtf', ext: 'rtf' },
  { id: 'pdf', name: 'PDF (print)', group: 'Image', mime: 'application/pdf', ext: 'pdf', binary: true, client: true },
  { id: 'springnote', name: 'Springnote', group: 'Web', mime: 'text/html', ext: 'html' },
  { id: 'zoho', name: 'Zoho Writer', group: 'Web', mime: 'text/html', ext: 'html' },
];

export const TRANSLATOR_GROUPS = [...new Set(TRANSLATORS.map(t => t.group))];

function mathmlVariant(doc, id) {
  const mml = toMathML(doc, { semantics: false });
  switch (id) {
    case 'mathml-nonamespace': return mml.replace(/\sxmlns="[^"]+"/, '');
    case 'mathml-m': return mml.replace(/<(\/?)([a-zA-Z][\w-]*)/g, (m, slash, name) => `<${slash}m:${name}`).replace(/<m:math /, '<m:math xmlns:m="http://www.w3.org/1998/Math/MathML" ').replace(/<\/?m:/g, m => m).replace(/<m:math /, '<m:math ');
    case 'mathml-namespace-attr': return mml.replace('<math ', '<math xmlns:m="http://www.w3.org/1998/Math/MathML" ');
    case 'mathml-maple': return `<math xmlns="http://www.w3.org/1998/Math/MathML"><semantics>${mml.replace(/^<math[^>]*>|<\/math>$/g, '')}<annotation encoding="Maple">${escHtml(toAsciiMath(doc))}</annotation></semantics></math>`;
    case 'mathml-mathematica': return `<math xmlns="http://www.w3.org/1998/Math/MathML"><semantics>${mml.replace(/^<math[^>]*>|<\/math>$/g, '')}<annotation encoding="Mathematica">${escHtml(toLatex(doc))}</annotation></semantics></math>`;
    default: return toMathML(doc, { semantics: id === 'mathml-annotation' });
  }
}

export function translateEquation(format, docOrNode, opts = {}) {
  const doc = docOrNode?.type === 'math' ? docOrNode : A.createMath(Array.isArray(docOrNode) ? docOrNode : [docOrNode]);
  const latex = toLatex(doc);
  const maths = () => toMathML(doc, { semantics: false });
  switch (format) {
    case 'latex': return latex;
    case 'amslatex': return `% Requires amsmath\n\\begin{equation*}\n  ${latex}\n\\end{equation*}\n`;
    case 'plaintex': return latex;
    case 'markdown': return `$$\n${latex}\n$$`;
    case 'latex-delimited': return `\\(${latex}\\)`;
    case 'mathml':
    case 'mathml-annotation':
    case 'mathml-nonamespace':
    case 'mathml-m':
    case 'mathml-namespace-attr':
    case 'mathml-maple':
    case 'mathml-mathematica':
      return mathmlVariant(doc, format);
    case 'omml': return `<?xml version="1.0" encoding="UTF-8"?>\n${toOmml(doc, { display: true })}`;
    case 'omml-pptx': return toPowerPointMath(doc);
    case 'asciimath': return toAsciiMath(doc);
    case 'unicode': return toUnicodeMath(doc);
    case 'plain': return A.toPlainText(doc);
    case 'json': return JSON.stringify(doc, null, 2);
    case 'svg': return renderMathSvg(doc, { fontSize: opts.fontSize || 32, color: opts.color || '#111827', editing: false, ...opts }).svg;
    case 'html': return `<!doctype html><html><head><meta charset="utf-8"><title>Equation</title></head><body>${maths()}</body></html>`;
    case 'html-svg': return `<!doctype html><html><head><meta charset="utf-8"><title>Equation</title></head><body>${renderMathSvg(doc, { fontSize: opts.fontSize || 32, editing: false, ...opts }).svg}</body></html>`;
    case 'gmail': case 'outlook': case 'google-docs': case 'evernote': case 'blackboard': case 'springnote': case 'zoho':
    case 'mathjax': case 'katex': case 'wiris': {
      const inner = format === 'gmail' || format === 'outlook' ? `<span style="font-family:'Cambria Math','STIX Two Math',serif;font-size:${opts.fontSize || 16}px">${maths()}</span>` : maths();
     return `<div data-translator="${format}" data-latex="${escHtml(latex)}">${inner}</div>`;
    }
    case 'webassign': return `<eqn>${latex}</eqn>`;
    case 'moodle': return `$$${latex}$$`;
    case 'texvc': case 'wikibooks': case 'wikidot': case 'wikispaces': case 'artofproblemsolving': return `<math>${latex}</math>`;
    case 'rtf': {
      const uni = toUnicodeMath(doc);
      const rtf = [...uni].map(ch => { const c = ch.codePointAt(0); return c < 128 ? ch.replace(/[\\{}]/g, m => '\\' + m) : `\\u${c > 32767 ? c - 65536 : c}?`; }).join('');
      return `{\\rtf1\\ansi\\deff0{\\fonttbl{\\f0 STIX Two Math;}}\\f0\\fs32 ${rtf}}`;
    }
    case 'docx':
    case 'pptx':
    case 'png':
    case 'pdf':
      throw new Error(`Format "${format}" is a binary export; use the app export pipeline.`);
    default:
      throw new Error(`Unknown translator: ${format}`);
  }
}

export function translatorMeta(id) { return TRANSLATORS.find(t => t.id === id) || null; }

export default { TRANSLATORS, TRANSLATOR_GROUPS, translateEquation, translatorMeta };

// User-supplied TDL translators.  The interpreter itself lives in
// tdl.js and never bundles translator files.
export {
  parseTDL,
  inspectTDL,
  createTDLTranslator,
  translateWithTDL,
  TDLTranslator,
  TDLParseError,
  TDLError,
  TDLUnsupportedError,
} from './tdl.js';

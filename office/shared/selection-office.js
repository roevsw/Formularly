// Office.js adapters for the task pane calculation flow.
//
// Word:
//   - reads the equation content control at the cursor (lossless JSON AST when present),
//     a native Word equation in the selection (OOXML -> OMML -> AST), or the selected text
//   - writes a result as native Word OMML, either replacing the selection or inserted
//     after it inside a tagged content control with the usual JSON metadata sidecar
//
// PowerPoint:
//   - reads a selected shape's equation metadata (tags / customXmlPart) or its text
//   - inserts a result as a new Formularly own equation slide through /api/export/pptx and
//     Presentation.insertSlidesFromBase64 (Office.js cannot edit shape OOXML in place)
import { parseLatex, toLatex } from '../../app/js/core/latex.js';
import { astToOmml, parseOmml, hashOmml } from './omml-adapter.js';
import { buildFlatOpc, extractEquationFromFlatOpc } from './flat-opc.js';
import { insertEquation, readEquationAtSelection } from './word-addin.js';
import { insertOwnEquationInWord, insertOwnEquationSlide } from './own-equation.js';
import { mintEquationId, tagForId, buildMetaXml } from './equation-meta.js';
import { readEquationMetaFromShape } from './pptx-addin.js';

export class InsertError extends Error {
  constructor(message, code = 'insert_error') {
    super(message);
    this.name = 'InsertError';
    this.code = code;
  }
}

function normalizeAst(ast, display) {
  const a = Array.isArray(ast) ? { version: 1, display, nodes: ast } : { version: 1, ...ast };
  a.display = display ?? a.display ?? true;
  return a;
}

function astToLatexSafe(ast) {
  if (!ast) return '';
  try { return toLatex(ast); } catch { return ''; }
}

// ---------------------------------------------------------------------------
// Word
// ---------------------------------------------------------------------------

/**
 * Read what is selected in Word.
 * Returns { found, source, text, latex, ast, display, equationId, tag, reason? }.
 */
export async function readWordSelectionPayload(context) {
  // 1. Equation content control at the selection (restores the stored AST).
  let ccRes = null;
  try {
    ccRes = await readEquationAtSelection(context);
  } catch {
    ccRes = null;
  }
  if (ccRes && ccRes.found && !ccRes.error) {
    const ast = ccRes.storedAst || ccRes.astFromOmml || null;
    const latex = ast ? astToLatexSafe(ast) : '';
    if (ast || latex) {
      return {
        found: true,
        source: 'content-control',
        ast,
        latex,
        text: latex,
        display: ccRes.display !== false,
        equationId: ccRes.id || null,
        tag: ccRes.tag || null,
        drift: !!ccRes.drift,
      };
    }
    return {
      found: false,
      source: 'content-control',
      text: '',
      latex: '',
      ast: null,
      display: true,
      equationId: ccRes.id || null,
      tag: ccRes.tag || null,
      reason: 'The equation control at the cursor has no readable equation. Place the cursor inside the maths and try again.',
    };
  }

  // 2. Native Word equation in the selection, or plain selected text.
  const selection = context.document.getSelection();
  selection.load('text');
  const ooxml = typeof selection.getOoxml === 'function' ? selection.getOoxml() : null;
  await context.sync();

  if (ooxml && ooxml.value) {
    let extracted = null;
    try { extracted = extractEquationFromFlatOpc(ooxml.value); } catch { extracted = null; }
    if (extracted) {
      let ast = null;
      try { ast = parseOmml(extracted.omml); } catch { ast = null; }
      if (ast) {
        const latex = astToLatexSafe(ast);
        return {
          found: true,
          source: 'native-equation',
          ast,
          latex,
          text: latex,
          display: !!extracted.display,
          equationId: null,
          tag: null,
        };
      }
    }
  }

  const text = String(selection.text ?? '').trim();
  if (text) {
    return {
      found: true,
      source: 'selection-text',
      ast: null,
      latex: null,
      text,
      display: true,
      equationId: null,
      tag: null,
    };
  }

  return {
    found: false,
    source: null,
    text: '',
    latex: '',
    ast: null,
    display: true,
    equationId: null,
    tag: null,
    reason: 'No equation or text is selected. Select an equation, a reaction or a line of maths in Word, or type it in the box below.',
  };
}

/**
 * Insert a calculated result into Word as native OMML.
 * placement: 'after' (default) inserts a new paragraph after the selection inside a
 * tagged content control with JSON metadata; 'replace' replaces the selection.
 */
export async function insertAstIntoWord(context, {
  ast = null,
  latex = null,
  display = true,
  placement = 'after',
  title = 'Equation',
  origin = 'calculator',
  fetchImpl = null,
  baseUrl = '',
} = {}) {
  let doc = ast;
  let text = latex && String(latex).trim() ? String(latex) : null;
  if (!doc && !text) throw new InsertError('There is no result to insert.', 'empty_result');
  if (!doc) {
    const parsed = parseLatex(text, { style: display ? 'display' : 'inline' });
    if (!parsed.doc || !Array.isArray(parsed.doc.children) || parsed.doc.children.length === 0) {
      throw new InsertError('The result could not be parsed into an equation.', 'parse_error');
    }
    doc = parsed.doc;
  }
  const a = normalizeAst(doc, display);
  const res = await insertOwnEquationInWord(context, {
    ast: a, latex: text, display, id: null, origin, title, placement: placement === 'replace' ? 'Replace' : 'After',
    fetchImpl, baseUrl,
  });
  return { ...res, placement: placement === 'replace' ? 'replace' : 'after' };
}

// ---------------------------------------------------------------------------
// PowerPoint
// ---------------------------------------------------------------------------

/**
 * Read the selected shape in PowerPoint.
 * Returns { found, source, text, latex, ast, display, equationId, tag, reason? }.
 */
export async function readPowerPointSelectionPayload(context) {
  const selected = context.presentation.getSelectedShapes();
  selected.load('items/id,items/name');
  await context.sync();
  const shape = selected.items && selected.items[0];
  if (!shape) {
    return {
      found: false,
      source: null,
      text: '',
      latex: '',
      ast: null,
      display: true,
      equationId: null,
      tag: null,
      reason: 'Select a text box or equation shape, or type the equation in the box below.',
    };
  }

  let meta = null;
  try {
    meta = await readEquationMetaFromShape(context, shape);
  } catch {
    meta = null;
  }
  if (meta && meta.found && meta.metadata && meta.metadata.ast) {
    const ast = meta.metadata.ast;
    const latex = astToLatexSafe(ast);
    return {
      found: true,
      source: 'shape-metadata',
      ast,
      latex,
      text: latex,
      display: meta.metadata.display !== false,
      equationId: meta.id || null,
      tag: meta.tag || null,
      rev: meta.rev || meta.metadata.rev || null,
    };
  }

  let text = '';
  try {
    const textRange = shape.textFrame && shape.textFrame.textRange;
    if (textRange) {
      if (typeof textRange.load === 'function') textRange.load('text');
      await context.sync();
      text = String(textRange.text ?? '').trim();
    }
  } catch {
    text = '';
  }
  if (text) {
    return {
      found: true,
      source: 'shape-text',
      ast: null,
      latex: null,
      text,
      display: true,
      equationId: null,
      tag: null,
    };
  }

  return {
    found: false,
    source: null,
    text: '',
    latex: '',
    ast: null,
    display: true,
    equationId: null,
    tag: null,
    reason: 'The selected shape has no text and no Formularly equation metadata.',
  };
}

function arrayBufferToBase64(buf) {
  const bytes = new Uint8Array(buf);
  let binary = '';
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
  }
  return btoa(binary);
}

/**
 * Insert a result as a new Formularly own equation slide. The deck is built by the
 * service (/api/export/pptx) and contains a Formularly.Equation graphic frame,
 * a picture fallback carrying the payload, and equation metadata.
 */
export async function insertResultSlideInPowerPoint(context, {
  latex = null,
  ast = null,
  title = 'Formularly result',
  fetchImpl = null,
  baseUrl = '',
  timeoutMs = 30000,
} = {}) {
  if ((!latex || !String(latex).trim()) && !ast) {
    throw new InsertError('There is no result to insert.', 'empty_result');
  }
  try {
    const result = await insertOwnEquationSlide(context, {
      latex, ast, title, fetchImpl, baseUrl, timeoutMs,
    });
    return { inserted: true, mode: result.mode, bytes: result.bytes, id: result.id, rev: result.rev };
  } catch (error) {
    const message = String(error && error.message || error);
    const code = /HTTP [45]\d\d/.test(message) ? 'http_error' : 'server_unavailable';
    throw new InsertError(message, code);
  }
}

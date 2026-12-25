// Entry point bundled into the native application's JavaScript engine.
// It exposes the browser-side maths, layout, rendering, equation-object,
// OMML and chemistry modules through one object so the Rust host can call
// them directly.
import './polyfills.js';
import { parseLatex as parseLatexImpl, toLatex as toLatexImpl } from '../../../../app/js/core/latex.js';
import { setFontMetrics } from '../../../../app/js/core/metrics.js';
import { renderMathSvg } from '../../../../app/js/core/render.js';
import { layoutMath } from '../../../../app/js/core/layout.js';
import { toOmml, fromOmml } from '../../../../app/js/core/omml.js';
import { evaluate as evaluateImpl } from '../../../../app/js/core/calc-engine.js';
import * as chem from '../../../../app/js/core/chemistry-engine.js';
import * as A from '../../../../app/js/core/ast.js';
import { computeAnchor } from '../../../../app/js/core/eqmetrics.js';
import {
  PAYLOAD_FORMAT,
  PAYLOAD_VERSION,
  SCHEMA,
  PICTURE_SCHEMA,
  EQUATION_MIME,
  canonicalJson,
  astHash,
  semanticHash,
  formatHash,
  normalizeStyle,
  roundMetric,
  normaliseRender,
  buildEquationObject as buildEquationObjectImpl,
  parseEquationObject as parseEquationObjectImpl,
  tryParseEquationObject as tryParseEquationObjectImpl,
  verifyEquationObject as verifyEquationObjectImpl,
  updateEquationObject as updateEquationObjectImpl,
  duplicateEquationObject as duplicateEquationObjectImpl,
  embedEquationInSvg as embedEquationInSvgImpl,
  extractEquationFromSvg as extractEquationFromSvgImpl,
  extractEquationFromText as extractEquationFromTextImpl,
  equationToOfficeMeta as equationToOfficeMetaImpl,
  describeEquationObject as describeEquationObjectImpl,
  toWordOmml as toWordOmmlImpl,
} from '../../../../app/js/core/equation-object.js';
import { mtefOps } from './mtef_bridge.js';

// The layout engine reads glyph advances, ink boxes and italic corrections from
// the bundled font metrics.  The browser app loads them at start-up; the native
// bundle carries the same JSON in `__formularly_assets__`, so apply it here
// before any layout runs.
{
  const assets = globalThis.__formularly_assets__;
  const metrics = assets && assets['app/data/font-metrics.json'];
  if (metrics) setFontMetrics(metrics);
}

const VERSION = '0.4.1.0';
const J = v => JSON.stringify(v === undefined ? null : v);
const P = s => JSON.parse(s);
const isObject = v => Boolean(v) && typeof v === 'object' && !Array.isArray(v);

class EngineError extends Error {
  constructor(code, message) {
    super(message);
    this.name = 'EngineError';
    this.code = code;
  }
}

function asOpts(value) {
  if (!value) return {};
  let parsed = value;
  if (typeof value === 'string') parsed = P(value);
  if (!isObject(parsed)) throw new EngineError('invalid-options', 'Options must be a JSON object');
  return parsed;
}

function asJsonValue(value) {
  if (typeof value !== 'string') return value;
  const text = value.trim();
  if (!text) throw new EngineError('invalid-json', 'Empty JSON input');
  try {
    return P(text);
  } catch (err) {
    throw new EngineError('invalid-json', 'Invalid JSON input: ' + String(err && err.message || err));
  }
}

function isLatexText(value) {
  if (typeof value !== 'string') return false;
  const text = value.trim();
  return text !== '' && !text.startsWith('{') && !text.startsWith('[');
}

function astFromInput(input) {
  if (typeof input !== 'string') return input;
  const text = input.trim();
  if (!text) throw new EngineError('invalid-ast', 'Empty AST input');
  if (text.startsWith('{') || text.startsWith('[')) return asJsonValue(text);
  return parseLatexImpl(text).doc;
}

function plainWalkerText(doc) {
  const parts = [];
  (function walk(n) {
    if (!n) return;
    if (typeof n === 'string') { parts.push(n); return; }
    if (Array.isArray(n)) { n.forEach(walk); return; }
    if (n.type === 'char' || n.type === 'text') { parts.push(n.value ?? n.text ?? ''); return; }
    for (const k of Object.keys(n)) {
      if (k === 'type' || k === 'id' || k === 'role' || k === 'props' || k === 'style') continue;
      const v = n[k];
      if (v && typeof v === 'object') walk(v);
    }
  })(doc);
  return parts.join('');
}

function engineStyle(opts) {
  const source = isObject(opts.style) ? opts.style : {};
  const full = isObject(opts.sizes) ? opts.sizes.Full : null;
  const fullPt = full && typeof full === 'object' ? Number(full.value) : Number(full);
  const hasExplicitFont = opts.fontSize != null || opts.font_size_pt != null
    || (isObject(opts.style) && (opts.style.fontSize != null || opts.style.size_pt != null));
  return normalizeStyle({
    ...source,
    ...(!hasExplicitFont && Number.isFinite(fullPt) && fullPt > 0 ? { fontSize: fullPt } : {}),
    ...(opts.fontSize != null ? { fontSize: opts.fontSize } : {}),
    ...(opts.font_size_pt != null ? { fontSize: opts.font_size_pt } : {}),
    ...(opts.color != null ? { color: opts.color } : {}),
  });
}

function engineKind(opts, ast) {
  if (opts.kind === 'inline' || opts.kind === 'display') return opts.kind;
  if (opts.style === 'inline' || opts.style === 'display') return opts.style;
  return ast && ast.style === 'inline' ? 'inline' : 'display';
}

function renderAstInternal(astInput, optsJson) {
  const opts = asOpts(optsJson);
  const raw = astFromInput(astInput);
  const ast = A.normalizeMath(raw);
  const kind = engineKind(opts, ast);
  ast.style = kind;
  const style = engineStyle(opts);
  const dpi = Number.isInteger(Number(opts.dpi)) && Number(opts.dpi) > 0 ? Number(opts.dpi) : 600;
  // A finished picture (Word, PowerPoint, files) never shows the editor's
  // empty-box placeholders; the layout's default is the editing view, whose
  // dashed boxes the picture converters drew as solid black squares.
  const layoutOpts = {
    fontSize: 24,
    color: style.color,
    editing: false,
    ...(isObject(opts.sizes) ? { sizes: opts.sizes } : {}),
    ...(isObject(opts.spacing) ? { spacing: opts.spacing } : {}),
  };
  const rendered = renderMathSvg(ast, layoutOpts);
  const layout = rendered.layout || {};
  const widthEm = Number(rendered.width ?? layout.w ?? 0);
  const ascentEm = Number(rendered.height ?? layout.h ?? 0);
  const depthEm = Number(rendered.depth ?? layout.d ?? 0);
  const heightEm = Math.max(ascentEm + depthEm, depthEm, 1e-6);
  const render = normaliseRender({
    font_size_pt: style.fontSize,
    width_pt: roundMetric(widthEm * style.fontSize),
    height_pt: roundMetric(heightEm * style.fontSize),
    depth_pt: roundMetric(Math.max(0, depthEm) * style.fontSize),
    dpi,
    color: style.color,
    ...(isObject(opts.media) && Object.keys(opts.media).length ? { media: { ...opts.media } } : {}),
  });
  const padding = isObject(opts.padding) ? opts.padding : {};
  const anchor = computeAnchor(layout, style.fontSize, { ...padding, quantize: opts.quantize || 'ceil' });
  const hashes = {
    ast: astHash(ast),
    semantic: semanticHash(ast),
    format: formatHash(ast, style, render),
  };
  const out = {
    latex: toLatexImpl(ast),
    kind,
    style,
    svg: rendered.svg,
    width_em: roundMetric(widthEm),
    height_em: roundMetric(heightEm),
    depth_em: roundMetric(depthEm),
    render,
    anchor,
    hashes,
    ast,
    warnings: [],
  };
  if (opts.includeLayout === true) out.layout = layout;
  return out;
}

function renderEquationInternal(latex, optsJson) {
  const opts = asOpts(optsJson);
  const parseOpts = { ...(isObject(opts.parse) ? opts.parse : {}) };
  const kind = opts.kind === 'inline' || opts.kind === 'display' ? opts.kind : (opts.style === 'inline' || opts.style === 'display' ? opts.style : null);
  if (kind) parseOpts.style = kind;
  const parsed = parseLatexImpl(String(latex ?? ''), parseOpts);
  const out = renderAstInternal(parsed.doc, optsJson);
  out.source = String(parsed.source ?? '');
  out.warnings = Array.isArray(parsed.warnings) ? parsed.warnings.slice() : [];
  return out;
}

function buildEquationObjectInternal(input, optsJson) {
  const opts = asOpts(optsJson);
  let ast;
  if (isLatexText(input)) {
    ast = parseLatexImpl(String(input), opts.kind === 'inline' || opts.style === 'inline' ? { style: 'inline' } : {}).doc;
  } else {
    ast = astFromInput(input);
  }
  const buildOpts = { ...opts };
  if (buildOpts.render === true) delete buildOpts.render;
  const object = buildEquationObjectImpl(ast, buildOpts);
  return { object, canonical: canonicalJson(object) };
}

function parseEquationObjectInternal(input, optsJson) {
  const opts = asOpts(optsJson);
  const object = parseEquationObjectImpl(typeof input === 'string' ? input : J(input), opts);
  return { object, canonical: canonicalJson(object) };
}

function tryParseEquationObjectInternal(input, optsJson) {
  const opts = asOpts(optsJson);
  const result = tryParseEquationObjectImpl(typeof input === 'string' ? input : J(input), opts);
  return {
    ok: result.ok,
    object: result.ok ? result.object : null,
    canonical: result.ok ? canonicalJson(result.object) : null,
    error: result.ok ? null : result.error,
  };
}

function verifyEquationObjectInternal(input, optsJson) {
  return verifyEquationObjectImpl(typeof input === 'string' ? input : J(input), asOpts(optsJson));
}

function updateEquationObjectInternal(existing, astInput, optsJson) {
  const opts = asOpts(optsJson);
  const existingValue = typeof existing === 'string' ? existing : J(existing);
  let nextAst;
  if (astInput == null || astInput === '') nextAst = null;
  else if (isLatexText(astInput)) nextAst = parseLatexImpl(String(astInput), opts.kind === 'inline' || opts.style === 'inline' ? { style: 'inline' } : {}).doc;
  else nextAst = astFromInput(astInput);
  const result = updateEquationObjectImpl(existingValue, nextAst, opts);
  return {
    object: result.object,
    canonical: canonicalJson(result.object),
    changed: result.changed,
    formatChanged: result.formatChanged,
    metadataChanged: result.metadataChanged,
    revisionBumped: result.revisionBumped,
    previousRev: result.previousRev,
  };
}

function duplicateEquationObjectInternal(existing, optsJson) {
  const opts = asOpts(optsJson);
  const existingValue = typeof existing === 'string' ? existing : J(existing);
  const object = duplicateEquationObjectImpl(existingValue, opts);
  return { object, canonical: canonicalJson(object) };
}

function embedEquationInSvgInternal(svg, objectJson) {
  const object = typeof objectJson === 'string' ? objectJson : J(objectJson);
  const out = embedEquationInSvgImpl(String(svg ?? ''), object);
  return { svg: out, extracted: extractEquationFromSvgImpl(out), fromText: extractEquationFromTextImpl(out) };
}

function equationToOfficeMetaInternal(objectJson, optsJson) {
  const opts = asOpts(optsJson);
  return equationToOfficeMetaImpl(typeof objectJson === 'string' ? objectJson : J(objectJson), opts);
}

function describeEquationObjectInternal(objectJson) {
  return describeEquationObjectImpl(typeof objectJson === 'string' ? objectJson : J(objectJson));
}

const OPS = {
  version() {
    return VERSION;
  },
  health() {
    return {
      ok: true,
      engine: 'formularly-js',
      version: VERSION,
      payloadFormat: PAYLOAD_FORMAT,
      payloadVersion: PAYLOAD_VERSION,
      schema: SCHEMA,
      pictureSchema: PICTURE_SCHEMA,
      equationMime: EQUATION_MIME,
      methods: Object.keys(OPS).filter(name => name !== 'health').sort(),
    };
  },
  parseLatex(latex, optsJson) {
    return parseLatexImpl(String(latex ?? ''), asOpts(optsJson)).doc;
  },
  parseLatexInfo(latex, optsJson) {
    const parsed = parseLatexImpl(String(latex ?? ''), asOpts(optsJson));
    return {
      doc: parsed.doc,
      warnings: Array.isArray(parsed.warnings) ? parsed.warnings : [],
      source: String(parsed.source ?? ''),
      latex: toLatexImpl(parsed.doc),
    };
  },
  toLatex(astJson, optsJson) {
    return toLatexImpl(astFromInput(astJson), asOpts(optsJson));
  },
  normalizeAst(astJson) {
    return A.normalizeMath(astFromInput(astJson));
  },
  // The engine renders finished output (document pictures, exports, the
  // render tool): no editor placeholders unless a caller asks for the
  // editing view with `editing: true`.
  renderSvg(astJson, optsJson) {
    return renderMathSvg(astFromInput(astJson), { editing: false, ...asOpts(optsJson) });
  },
  renderEquation(latex, optsJson) {
    return renderEquationInternal(latex, optsJson);
  },
  renderAst(astJson, optsJson) {
    return renderAstInternal(astJson, optsJson);
  },
  layout(astJson, optsJson) {
    return layoutMath(astFromInput(astJson), { editing: false, ...asOpts(optsJson) });
  },
  ommlToAst(xml, optsJson) {
    return fromOmml(String(xml ?? ''), asOpts(optsJson));
  },
  astToOmml(astJson, optsJson) {
    const opts = asOpts(optsJson);
    return { ok: true, xml: toOmml(astFromInput(astJson), opts) };
  },
  evaluate(expr, optsJson) {
    return evaluateImpl(String(expr ?? ''), asOpts(optsJson));
  },
  chemistry(action, argsJson) {
    const fn = chem[String(action)];
    if (typeof fn !== 'function') throw new EngineError('unknown-chemistry-action', 'unknown chemistry action: ' + String(action));
    const args = argsJson ? (typeof argsJson === 'string' ? P(argsJson) : argsJson) : [];
    return fn(...args);
  },
  linearText(astJson) {
    return plainWalkerText(astFromInput(astJson));
  },
  plainText(astJson) {
    return A.toPlainText(astFromInput(astJson));
  },
  countNodes(astJson) {
    return A.countNodes(astFromInput(astJson));
  },
  buildEquationObject(input, optsJson) {
    return buildEquationObjectInternal(input, optsJson);
  },
  parseEquationObject(input, optsJson) {
    return parseEquationObjectInternal(input, optsJson);
  },
  tryParseEquationObject(input, optsJson) {
    return tryParseEquationObjectInternal(input, optsJson);
  },
  verifyEquationObject(input, optsJson) {
    return verifyEquationObjectInternal(input, optsJson);
  },
  updateEquationObject(existing, astInput, optsJson) {
    return updateEquationObjectInternal(existing, astInput, optsJson);
  },
  duplicateEquationObject(existing, optsJson) {
    return duplicateEquationObjectInternal(existing, optsJson);
  },
  embedEquationInSvg(svg, objectJson) {
    return embedEquationInSvgInternal(svg, objectJson);
  },
  extractEquationFromSvg(svg) {
    return extractEquationFromSvgImpl(String(svg ?? ''));
  },
  extractEquationFromText(text) {
    return extractEquationFromTextImpl(String(text ?? ''));
  },
  equationToOfficeMeta(objectJson, optsJson) {
    return equationToOfficeMetaInternal(objectJson, optsJson);
  },
  describeEquationObject(objectJson) {
    return describeEquationObjectInternal(objectJson);
  },
  toWordOmml(input, optsJson) {
    const opts = asOpts(optsJson);
    let value = input;
    if (isLatexText(input)) value = parseLatexImpl(String(input), opts.kind === 'inline' || opts.style === 'inline' ? { style: 'inline' } : {}).doc;
    else if (typeof input === 'string') value = asJsonValue(input);
    return toWordOmmlImpl(value, opts);
  },
  canonicalJson(valueJson) {
    return canonicalJson(asJsonValue(valueJson));
  },
  ...mtefOps,
};

function envelopeError(err) {
  return {
    name: String(err && err.name || 'Error'),
    code: err && err.code != null ? String(err.code) : null,
    message: String(err && err.message || err),
  };
}

function runOp(method, args) {
  const fn = OPS[method];
  if (typeof fn !== 'function') throw new EngineError('unknown-method', 'Unknown engine method: ' + String(method));
  return fn(...args);
}

function runBatch(requests) {
  if (!Array.isArray(requests)) throw new EngineError('invalid-args', 'Batch requests must be a JSON array');
  return requests.map((request) => {
    try {
      const args = Array.isArray(request && request.args) ? request.args : [];
      return { ok: true, value: runOp(String(request && request.method), args) };
    } catch (err) {
      return { ok: false, error: envelopeError(err) };
    }
  });
}

OPS.batch = (requestsJson) => runBatch(typeof requestsJson === 'string' ? P(requestsJson) : requestsJson);

const api = {
  version: VERSION,
  invoke(method, argsJson) {
    try {
      const args = argsJson ? P(argsJson) : [];
      if (!Array.isArray(args)) throw new EngineError('invalid-args', 'Engine arguments must be a JSON array');
      return J({ ok: true, value: runOp(String(method), args) });
    } catch (err) {
      return J({ ok: false, error: envelopeError(err) });
    }
  },
  batch(requestsJson) {
    try {
      const requests = typeof requestsJson === 'string' ? P(requestsJson) : requestsJson;
      return J({ ok: true, value: runBatch(requests) });
    } catch (err) {
      return J({ ok: false, error: envelopeError(err) });
    }
  },
};

// Public wrappers keep the historical JSON-text contract used by the web app
// and by direct Node evaluation of the bundle.
api.parseLatex = (latex, optsJson) => J(OPS.parseLatex(latex, optsJson));
api.toLatex = (astJson, optsJson) => OPS.toLatex(astJson, optsJson);
api.normalizeAst = (astJson) => J(OPS.normalizeAst(astJson));
api.renderSvg = (astJson, optsJson) => J(OPS.renderSvg(astJson, optsJson));
api.layout = (astJson, optsJson) => J(OPS.layout(astJson, optsJson));
api.ommlToAst = (xml, optsJson) => J(OPS.ommlToAst(xml, optsJson));
api.astToOmml = (astJson, optsJson) => J(OPS.astToOmml(astJson, optsJson));
api.evaluate = (expr, optsJson) => J(OPS.evaluate(expr, optsJson));
api.chemistry = (action, argsJson) => J(OPS.chemistry(action, argsJson));
api.linearText = (astJson) => OPS.linearText(astJson);
api.health = () => J(OPS.health());
api.renderEquation = (latex, optsJson) => J(OPS.renderEquation(latex, optsJson));
api.renderAst = (astJson, optsJson) => J(OPS.renderAst(astJson, optsJson));
api.buildEquationObject = (input, optsJson) => J(OPS.buildEquationObject(input, optsJson));
api.parseEquationObject = (input, optsJson) => J(OPS.parseEquationObject(input, optsJson));
api.tryParseEquationObject = (input, optsJson) => J(OPS.tryParseEquationObject(input, optsJson));
api.verifyEquationObject = (input, optsJson) => J(OPS.verifyEquationObject(input, optsJson));
api.updateEquationObject = (existing, astInput, optsJson) => J(OPS.updateEquationObject(existing, astInput, optsJson));
api.duplicateEquationObject = (existing, optsJson) => J(OPS.duplicateEquationObject(existing, optsJson));
api.embedEquationInSvg = (svg, objectJson) => J(OPS.embedEquationInSvg(svg, objectJson));
api.extractEquationFromSvg = (svg) => J(OPS.extractEquationFromSvg(svg));
api.extractEquationFromText = (text) => J(OPS.extractEquationFromText(text));
api.equationToOfficeMeta = (objectJson, optsJson) => J(OPS.equationToOfficeMeta(objectJson, optsJson));
api.describeEquationObject = (objectJson) => J(OPS.describeEquationObject(objectJson));
api.toWordOmml = (input, optsJson) => J(OPS.toWordOmml(input, optsJson));
api.canonicalJson = (valueJson) => OPS.canonicalJson(valueJson);
api.mtefParse = (bytesBase64) => J(OPS.mtefParse(bytesBase64));
api.mtefToAst = (bytesBase64, optsJson) => J(OPS.mtefToAst(bytesBase64, optsJson));
api.mtefToLatex = (bytesBase64, optsJson) => OPS.mtefToLatex(bytesBase64, optsJson);
api.mtefExtractFromWmf = (wmfBase64) => OPS.mtefExtractFromWmf(wmfBase64);
api.mtefConvertObject = (carrierJson, optsJson) => J(OPS.mtefConvertObject(carrierJson, optsJson));
api.mtefScanPackage = (entriesJson) => J(OPS.mtefScanPackage(entriesJson));
api.mtefConvertPackage = (entriesJson, optsJson) => J(OPS.mtefConvertPackage(entriesJson, optsJson));
api.plainText = (astJson) => OPS.plainText(astJson);
api.countNodes = (astJson) => J(OPS.countNodes(astJson));

globalThis.FormularlyEngine = api;
'ok';

// Named exports let the dependency-free bundler expose the same object as
// globalThis.FormularlyEngine (its entry module's exports become the surface).
const {
  version, health, parseLatex, parseLatexInfo, toLatex, normalizeAst, renderSvg,
  renderEquation, renderAst, layout, ommlToAst, astToOmml, evaluate, chemistry,
  linearText, plainText, countNodes, buildEquationObject, parseEquationObject,
  tryParseEquationObject, verifyEquationObject, updateEquationObject,
  duplicateEquationObject, embedEquationInSvg, extractEquationFromSvg,
  extractEquationFromText, equationToOfficeMeta, describeEquationObject,
  toWordOmml, invoke, batch, mtefParse, mtefToAst, mtefToLatex,
  mtefExtractFromWmf, mtefConvertObject, mtefScanPackage, mtefConvertPackage,
} = api;
// canonicalJson is already imported under that name.
const exportCanonicalJson = api.canonicalJson;
export {
  version, health, parseLatex, parseLatexInfo, toLatex, normalizeAst, renderSvg,
  renderEquation, renderAst, layout, ommlToAst, astToOmml, evaluate, chemistry,
  linearText, plainText, countNodes, buildEquationObject, parseEquationObject,
  tryParseEquationObject, verifyEquationObject, updateEquationObject,
  duplicateEquationObject, embedEquationInSvg, extractEquationFromSvg,
  extractEquationFromText, equationToOfficeMeta, describeEquationObject,
  toWordOmml, exportCanonicalJson as canonicalJson, invoke, batch,
  mtefParse, mtefToAst, mtefToLatex, mtefExtractFromWmf, mtefConvertObject,
  mtefScanPackage, mtefConvertPackage,
};
export default api;

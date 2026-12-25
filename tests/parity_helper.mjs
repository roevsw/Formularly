// Small JSON-over-stdin bridge used by the Python tests to compare the
// browser equation-object module with its server-side mirror.
import fs from 'node:fs';
import * as A from '../app/js/core/ast.js';
import { parseLatex, toLatex } from '../app/js/core/latex.js';
import {
  semanticHash,
  formatHash,
  canonicalJson,
  buildEquationObject,
  parseEquationObject,
  tryParseEquationObject,
  updateEquationObject,
  duplicateEquationObject,
  verifyEquationObject,
  toWordOmml,
  embedEquationInSvg,
  extractEquationFromSvg,
  extractEquationFromText,
  equationToOfficeMeta,
  describeEquationObject,
  renderEquationMetrics,
} from '../app/js/core/equation-object.js';

function run(op) {
  switch (op.op) {
    case 'ast_from_latex': {
      const doc = parseLatex(op.latex).doc;
      if (op.style === 'inline') doc.style = 'inline';
      return { ast: doc, latex: toLatex(doc) };
    }
    case 'hash': {
      return {
        semantic_hash: semanticHash(op.ast),
        format_hash: formatHash(op.ast, op.style || {}, op.render || {}),
        canonical_ast: canonicalJson(A.normalizeMath(op.ast)),
      };
    }
    case 'build': {
      const obj = buildEquationObject(op.ast, {
        id: op.id,
        now: op.now,
        rev: op.rev,
        kind: op.kind,
        style: op.style,
        title: op.title,
        description: op.description,
        source: op.source,
        extra: op.extra,
        render: op.render === undefined ? false : op.render,
      });
      return { object: obj, canonical: canonicalJson(obj) };
    }
    case 'parse': {
      const res = tryParseEquationObject(op.payload, {
        assignMissingId: op.assignMissingId,
        render: op.render,
        strict: op.strict,
      });
      return {
        ok: res.ok,
        object: res.ok ? res.object : null,
        canonical: res.ok ? canonicalJson(res.object) : null,
        error: res.ok ? null : res.error,
      };
    }
    case 'update': {
      const opts = { ...(op.opts || {}) };
      if (!('render' in opts)) opts.render = false;
      const result = updateEquationObject(op.existing, op.ast, opts);
      return {
        object: result.object,
        changed: result.changed,
        formatChanged: result.formatChanged,
        metadataChanged: result.metadataChanged,
        revisionBumped: result.revisionBumped,
        previousRev: result.previousRev,
        canonical: canonicalJson(result.object),
      };
    }
    case 'duplicate': {
      const obj = duplicateEquationObject(op.existing, op.opts || {});
      return { object: obj, canonical: canonicalJson(obj) };
    }
    case 'verify': {
      return verifyEquationObject(op.payload);
    }
    case 'convert': {
      return toWordOmml(op.payload, op.opts || {});
    }
    case 'embed_svg': {
      const svg = embedEquationInSvg(op.svg, op.object);
      return { svg, extracted: extractEquationFromSvg(svg), fromText: extractEquationFromText(svg) };
    }
    case 'office_meta': {
      return equationToOfficeMeta(op.object, op.opts || {});
    }
    case 'describe': {
      return describeEquationObject(op.object);
    }
    case 'render': {
      const metrics = renderEquationMetrics(op.ast, op.opts || {});
      return { render: metrics.render, width_em: metrics.width_em, height_em: metrics.height_em, depth_em: metrics.depth_em, svg: metrics.svg };
    }
    default:
      throw new Error(`Unknown op: ${op.op}`);
  }
}

const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const results = (input.ops || []).map((op) => {
  try {
    return { ok: true, value: run(op) };
  } catch (err) {
    return { ok: false, error: { code: err.code || 'error', message: String(err.message || err) } };
  }
});
process.stdout.write(JSON.stringify({ results }));

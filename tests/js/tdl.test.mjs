import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawnSync } from 'node:child_process';

import {
  parseTDL,
  inspectTDL,
  createTDLTranslator,
  translateWithTDL,
  TDLTranslator,
  TDLParseError,
  TDLError,
  TDLUnsupportedError,
  astToTDLObjects,
} from '../../app/js/core/tdl.js';
import { loadTDLFile, createTDLTranslatorFromFile, createDirectoryLoader } from '../../app/js/core/tdl-node.js';
import { parseLatex, toLatex } from '../../app/js/core/latex.js';
import { parseMathML, toMathML } from '../../app/js/core/mathml.js';
import * as A from '../../app/js/core/ast.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, '../..');
const fixture = JSON.parse(fs.readFileSync(path.join(ROOT, 'tests/fixtures/tdl-cases.json'), 'utf8'));

function translatorFor(definition) {
  const options = { filename: definition.filename || '<tdl>' };
  if (definition.files) options.files = definition.files;
  return createTDLTranslator(definition.tdl, options);
}

test('TDL fixture cases translate identically through the rule engine', () => {
  for (const testCase of fixture.cases) {
    const definition = fixture.translators[testCase.translator];
    if (testCase.expected_error_code) {
      let caught = null;
      try {
        const translator = translatorFor(definition);
        translator.translate(testCase.ast, testCase.options || {});
      } catch (err) {
        caught = err;
      }
      assert.ok(caught, `${testCase.name}: expected an error`);
      assert.equal(caught.code, testCase.expected_error_code, testCase.name);
      if (testCase.expected_error) assert.equal(caught.message, testCase.expected_error, testCase.name);
    } else {
      const translator = translatorFor(definition);
      const result = translator.translateDetailed(testCase.ast, testCase.options || {});
      assert.equal(result.text, testCase.expected, testCase.name);
      assert.ok(Array.isArray(result.warnings), `${testCase.name}: warnings array`);
    }
  }
});

test('TDL parser reads headers, settings, variables and includes', () => {
  const definition = fixture.translators['include-override'];
  const document = parseTDL(definition.tdl, { filename: definition.filename, files: definition.files });
  assert.equal(document.header.title, 'Include');
  assert.equal(document.header.version, '1.0');
  assert.deepEqual(document.sources, ['main.tdl', 'base.tdl']);
  assert.equal(document.variables.get('Open').value, '[');
  assert.equal(document.variables.get('Close').value, ']');
  assert.ok(document.rules.has('eqn'));
  assert.ok(document.rules.has('char/0x0078'));
  assert.equal(document.rules.get('char/0x0078').value, 'X');

  const inspected = inspectTDL(document);
  assert.equal(inspected.header.title, 'Include');
  assert.ok(inspected.variables.includes('Open'));
  assert.ok(inspected.rules.includes('eqn'));
  assert.equal(inspected.settings.sepchar, '#');

  const mathml = parseTDL(fixture.translators['mathml-style'].tdl, { filename: 'mathml.tdl' });
  assert.equal(mathml.settings.vardelims, '()');
  assert.equal(mathml.variables.get('ns').value, '');
  const latex = parseTDL(fixture.translators['lesson-latex'].tdl, { filename: 'lesson.tdl' });
  assert.equal(latex.settings.escchar, '@');
});

test('TDL parser reports malformed input with file and line details', () => {
  assert.throws(() => parseTDL('\x4d\x61\x74\x68\x54\x79\x70\x65 Output Translator 1.0: "Bad", "bad", language\neqn = "unterminated;\n', { filename: 'bad.tdl' }),
    (err) => err instanceof TDLParseError && err.code === 'unterminated_string' && err.file === 'bad.tdl' && err.line >= 2);
  assert.throws(() => parseTDL('eqn = "x"; /* open comment', { filename: 'comment.tdl' }),
    (err) => err instanceof TDLParseError && err.code === 'unterminated_comment');
  assert.throws(() => parseTDL('eqn "x";', { filename: 'syntax.tdl' }),
    (err) => err instanceof TDLParseError && err.line === 1);
  assert.throws(() => parseTDL('include "missing.tdl";', { filename: 'main.tdl', files: {} }),
    (err) => err instanceof TDLParseError && err.code === 'include_not_found');
  assert.throws(() => parseTDL('include "a.tdl";', { filename: 'a.tdl', files: { 'a.tdl': 'include "a.tdl";' } }),
    (err) => err instanceof TDLParseError && err.code === 'include_cycle');
  assert.throws(() => parseTDL('include "../outside.tdl";', { filename: 'main.tdl', files: { '../outside.tdl': 'eqn = "";' } }),
    (err) => err instanceof TDLParseError && err.code === 'include_outside_root');
  assert.throws(() => parseTDL('include "/etc/passwd";', { filename: 'main.tdl', files: {} }),
    (err) => err instanceof TDLParseError && err.code === 'include_outside_root');
  assert.throws(() => parseTDL('include "a.tdl";', {
    filename: 'main.tdl',
    maxIncludeDepth: 2,
    files: { 'a.tdl': 'include "b.tdl";', 'b.tdl': 'include "c.tdl";', 'c.tdl': 'eqn = "#";' },
  }), (err) => err instanceof TDLParseError && err.code === 'include_depth');
});

test('TDL parser accepts include maps and custom resolvers', () => {
  const files = {
    'rules/outer.tdl': 'include "inner.tdl";',
    'rules/inner.tdl': 'eqn = "ok#"; char/0x0078 = "x"; slot/1 = "#"; slot/t = "#";',
  };
  const fromMap = parseTDL('include "rules/outer.tdl";', { filename: 'main.tdl', files });
  assert.deepEqual(fromMap.sources, ['main.tdl', 'rules/outer.tdl', 'rules/inner.tdl']);
  assert.equal(new TDLTranslator(fromMap).translate(A.createMath([A.char('x')])), 'okx');

  const seen = [];
  const fromResolver = parseTDL('include "a.tdl";', {
    filename: 'main.tdl',
    resolveInclude(name, info) {
      seen.push([name, info.fromFile]);
      return 'eqn = "resolved#"; char/0x0078 = "x"; slot/1 = "#"; slot/t = "#";';
    },
  });
  assert.deepEqual(seen, [['a.tdl', 'main.tdl']]);
  assert.equal(new TDLTranslator(fromResolver).translate(A.createMath([A.char('x')])), 'resolvedx');
});

test('TDL input translator scripts are rejected explicitly', () => {
  const definition = fixture.translators['input-dialect'];
  assert.throws(() => parseTDL(definition.tdl, { filename: definition.filename }),
    (err) => err instanceof TDLUnsupportedError && err.code === 'tdl_input_dialect');
});

test('TDL file loader resolves includes inside the translator directory only', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'formularly-tdl-'));
  try {
    fs.writeFileSync(path.join(dir, 'base.tdl'), 'var/"Tag" = "B"; eqn = "<Tag>#"; char/0x0078 = "x"; slot/1 = "#"; slot/t = "#";', 'utf8');
    fs.writeFileSync(path.join(dir, 'main.tdl'), '\x4d\x61\x74\x68\x54\x79\x70\x65 Output Translator 1.0: "File", "file loader", language\ninclude "base.tdl";\n', 'utf8');
    const document = loadTDLFile(path.join(dir, 'main.tdl'));
    const translator = createTDLTranslatorFromFile(path.join(dir, 'main.tdl'));
    assert.equal(translator.translate(A.createMath([A.char('x')])), 'Bx');
    assert.equal(document.header.title, 'File');
    const loader = createDirectoryLoader(dir);
    assert.match(loader('base.tdl', { fromFile: path.join(dir, 'main.tdl') }).source, /var\/"Tag"/);

    fs.writeFileSync(path.join(dir, 'escape.tdl'), 'include "../outside.tdl";', 'utf8');
    assert.throws(() => loadTDLFile(path.join(dir, 'escape.tdl')),
      (err) => err instanceof TDLParseError && err.code === 'include_outside_root');
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('TDL translator adapts LaTeX and MathML equations', () => {
  const translator = translatorFor(fixture.translators['lesson-latex']);
  assert.equal(translator.translate(parseLatex('x^2 + 1').doc), '\\[x^{2} + 1\\]');
  assert.equal(translator.translate(parseLatex('\\frac{a}{b}').doc), '\\[\\frac{a}{b}\\]');
  assert.equal(translator.translate(parseLatex('x_1^2 + x^3').doc), '\\[x_{1}^{2} + x^{3}\\]');
  const inlineDoc = parseLatex('x', { style: 'inline' }).doc;
  assert.equal(translator.translate(inlineDoc), '$x$');
  assert.equal(translateWithTDL(parseLatex('x + 1').doc, fixture.translators['lesson-latex'].tdl, { filename: 'lesson.tdl' }), '\\[x + 1\\]');

  const mathmlDoc = parseMathML('<math><mi>x</mi><mo>+</mo><mn>1</mn></math>');
  assert.equal(translator.translate(mathmlDoc), '\\[x + 1\\]');

  const roundTrip = toLatex(parseLatex('\\frac{a}{b}').doc);
  assert.equal(roundTrip, '\\frac{a}{b}');
  assert.match(toMathML(parseLatex('x^2').doc), /<msup>/);
});

test('TDL translator reports unsupported equation nodes and missing rules', () => {
  const translator = translatorFor(fixture.translators['lesson-latex']);
  for (const node of [A.chemStructure('CCO'), A.orbital('1s2'), A.lewis('O')]) {
    assert.throws(() => translator.translate(A.createMath([node])),
      (err) => err instanceof TDLError && err.code === 'unsupported_node');
  }
  const emptyRules = parseTDL('eqn = "#";', { filename: 'minimal.tdl' });
  assert.throws(() => new TDLTranslator(emptyRules).translate(A.createMath([A.frac([A.char('a')], [A.char('b')])])),
    (err) => err instanceof TDLError && err.code === 'no_rule');
  const lenient = new TDLTranslator(emptyRules, { lenient: true }).translate(A.createMath([A.frac([A.char('a')], [A.char('b')])]));
  assert.equal(lenient, 'ab');
});

test('TDL error rules expand builtins and context descriptions', () => {
  const translator = translatorFor(fixture.translators.errors);
  assert.throws(() => translator.translate(A.createMath([A.frac([A.char('a')], [A.char('b')])])),
    (err) => err instanceof TDLError && err.code === 'tdl_unsupported' && err.message === 'No template frac (frac) in errors.tdl');
  assert.throws(() => translator.translate(A.createMath([A.char('@')])),
    (err) => err instanceof TDLError && err.message === "No character U+0040 '@'");
});

test('TDL unknown variables expand to empty and can be reported', () => {
  const source = 'eqn = "<Missing>#"; char/0x0078 = "x"; slot/1 = "#"; slot/t = "#";';
  const quiet = createTDLTranslator(source, { filename: 'vars.tdl' });
  const result = quiet.translateDetailed(A.createMath([A.char('x')]));
  assert.equal(result.text, 'x');
  assert.deepEqual(result.warnings, []);
  const noisy = createTDLTranslator(source, { filename: 'vars.tdl', warnUnknownVariables: true });
  const reported = noisy.translateDetailed(A.createMath([A.char('x')]));
  assert.equal(reported.text, 'x');
  assert.equal(reported.warnings[0].variable, 'Missing');
});

test('TDL object tree exposes the equation structure', () => {
  const doc = parseLatex('\\frac{a}{b} + x_1').doc;
  const root = astToTDLObjects(doc);
  assert.equal(root.type, 'eqn');
  assert.equal(root.selectors.length, 0);
  assert.ok(root.contentNodes.some(node => node.type === 'frac'));
  const inline = astToTDLObjects(doc, { inline: true, eqnData: 'AABB' });
  assert.deepEqual(inline.selectors, ['eqndata', 'inline']);
});

test('TDL command line translates and converts equations', () => {
  const script = path.join(ROOT, 'scripts/tdl.mjs');
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'formularly-tdl-cli-'));
  const tdlPath = path.join(dir, 'lesson.tdl');
  fs.writeFileSync(tdlPath, fixture.translators['lesson-latex'].tdl, 'utf8');
  try {
    const run = spawnSync(process.execPath, [script, '--tdl', tdlPath, '--from', 'latex', '--input', 'x + 1'], { encoding: 'utf8' });
    assert.equal(run.status, 0, run.stderr);
    assert.equal(run.stdout.trim(), '\\[x + 1\\]');
    const inspect = spawnSync(process.execPath, [script, '--tdl', tdlPath, '--inspect', '--json'], { encoding: 'utf8' });
    assert.equal(inspect.status, 0, inspect.stderr);
    assert.equal(JSON.parse(inspect.stdout).header.title, 'Lesson LaTeX');
    const convert = spawnSync(process.execPath, [script, '--from', 'latex', '--to', 'mathml', '--input', '\\frac{a}{b}'], { encoding: 'utf8' });
    assert.equal(convert.status, 0, convert.stderr);
    assert.match(convert.stdout, /<mfrac>/);
    const failed = spawnSync(process.execPath, [script, '--tdl', path.join(ROOT, 'no-such.tdl'), '--input', 'x'], { encoding: 'utf8' });
    assert.notEqual(failed.status, 0);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('TDL translates with reference translators when a directory is supplied', (t) => {
  const dir = process.env.FORMULARLY_TDL_REFERENCE_DIR;
  if (!dir) {
    t.skip('FORMULARLY_TDL_REFERENCE_DIR is not set');
    return;
  }
  const latex = createTDLTranslatorFromFile(path.join(dir, 'LaTeX.tdl'));
  assert.equal(latex.translate(parseLatex('x^2 + 1').doc), '\\[x^2 + 1\\]');
  assert.equal(latex.translate(parseLatex('\\frac{a}{b}').doc), '\\[\\frac{a}{b}\\]');
  const mathml = createTDLTranslatorFromFile(path.join(dir, 'MathML2Base.tdl'));
  const output = mathml.translate(parseLatex('x^2').doc);
  assert.match(output, /<msup>/);
  assert.match(output, /<mi>x<\/mi>/);
});

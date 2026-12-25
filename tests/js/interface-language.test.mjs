// Interface-language policy tests.
//
// Formularly ships an English-only interface and offers no interface-language
// selector (see docs/INTERFACE-LANGUAGE.md). These tests run the policy audit
// against the checkout and check that the audit itself catches a fake switch.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  auditInterfaceLanguage,
  scanJsStrings,
  proseScore,
  formatReport,
} from '../../scripts/interface_language_audit.mjs';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');

test('the string scanner finds prose literals and ignores comments, regexes and code', () => {
  const source = [
    "// 'Comment text that is not user visible'",
    "/* \"Block comment words\" */",
    "const re = /['\"]/g;",
    "const label = 'Show all instructional messages again';",
    'const tpl = `Click ${count} items to continue`;',
    'const cls = "btn primary";',
    "const latex = '\\\\frac{a}{b}';",
  ].join('\n');
  const found = scanJsStrings(source);
  assert.ok(found.includes('Show all instructional messages again'), JSON.stringify(found));
  assert.ok(found.includes('Click ') && found.includes(' items to continue'), JSON.stringify(found));
  assert.equal(found.some((s) => s.includes('Comment text') || s.includes('Block comment')), false);
  assert.ok(proseScore('Show all instructional messages again') >= 4);
  assert.equal(proseScore('\\\\frac{a}{b}'), 0);
  assert.equal(proseScore('btn primary'), 0);
  assert.equal(proseScore('/api/clipboard/equation'), 0);
});

test('the application declares English as its only page language', () => {
  const audit = auditInterfaceLanguage(ROOT);
  assert.equal(audit.pageLang, 'en');
  assert.ok(audit.htmlLangTags.length >= 1);
  for (const tag of audit.htmlLangTags) {
    assert.ok(!tag.lang || tag.lang.toLowerCase() === 'en', `${tag.file}: lang=${tag.lang}`);
  }
  assert.deepEqual(audit.controls.pageLangAssignments, []);
});

test('no interface-language control, preference or translation catalogue is offered', () => {
  const audit = auditInterfaceLanguage(ROOT);
  assert.deepEqual(audit.problems, []);
  assert.equal(audit.ok, true);
  assert.deepEqual(audit.catalogue.interfaceLanguages, ['en']);
  assert.deepEqual(audit.catalogue.catalogues, []);
  assert.deepEqual(audit.controls.languageLabels, []);
  assert.deepEqual(audit.controls.languageControls, []);
  assert.deepEqual(audit.controls.languageIdentifiers, []);
  assert.deepEqual(audit.controls.languagePrefKeys, []);
  assert.deepEqual(audit.controls.languageStorageKeys, []);
  // The saved editor preference keys are known and none of them is a language.
  assert.ok(audit.controls.uiPrefKeys.includes('theme'));
  assert.equal(audit.controls.uiPrefKeys.some((key) => /lang|locale/i.test(key)), false);
});

test('browser locale APIs are never used as an interface-language switch', () => {
  const audit = auditInterfaceLanguage(ROOT);
  assert.ok(audit.localeApis.navigatorLanguage.length >= 1);
  for (const entry of audit.localeApis.navigatorLanguage) {
    assert.match(
      entry.text,
      /\.lang\s*=|lang\s*:\s*navigator\.language|lang\s*\|\|/,
      `${entry.file}:${entry.line} must only use navigator.language for speech input`,
    );
  }
  // System date/time/number formatting and name collation are allowed and expected.
  assert.ok(audit.localeApis.toLocaleString.length >= 1);
  assert.ok(audit.localeApis.localeCompare.length >= 1);
});

test('the audit counts the English text corpus for translation planning', (t) => {
  const audit = auditInterfaceLanguage(ROOT);
  const s = audit.stats;
  t.diagnostic(formatReport(audit));
  assert.ok(s.totalSourceStrings >= 7000, `source strings ${s.totalSourceStrings}`);
  assert.ok(s.totalSourceWords >= 45000, `source words ${s.totalSourceWords}`);
  assert.ok(s.js.byArea.ui.strings >= 1500, `editor UI strings ${s.js.byArea.ui.strings}`);
  assert.ok(s.js.byArea.core.strings >= 5000, `engine strings ${s.js.byArea.core.strings}`);
  assert.ok(s.html.strings >= 250, `HTML strings ${s.html.strings}`);
  assert.ok(s.data.distinctStrings >= 8000, `data labels ${s.data.distinctStrings}`);
  assert.ok(s.data.words >= 30000, `data words ${s.data.words}`);
});

test('the audit reports a fake language selector or saved language key as a violation', () => {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'formularly-language-audit-'));
  try {
    fs.mkdirSync(path.join(temp, 'app', 'js'), { recursive: true });
    fs.writeFileSync(path.join(temp, 'app', 'index.html'),
      '<!doctype html><html lang="en"><body><select id="pref-language"><option>English</option></select></body></html>\n');
    fs.writeFileSync(path.join(temp, 'app', 'js', 'app.js'),
      "const label = 'Interface language';\nconst state = { uiPrefs: { language: 'en' } };\nlocalStorage.setItem('formularly.uiLanguage', 'en');\nstate.uiPrefs.language = 'en';\n");
    const audit = auditInterfaceLanguage(temp);
    assert.equal(audit.ok, false);
    const problems = audit.problems.join('\n');
    assert.match(problems, /interface-language control/);
    assert.match(problems, /interface-language switch identifier|uiPrefs exposes language/);
    assert.ok(audit.controls.languageControls.length >= 1);
    assert.ok(audit.controls.languageLabels.some((entry) => entry.interactive));
    assert.ok(audit.controls.languagePrefKeys.includes('language'));
    assert.ok(audit.controls.languageStorageKeys.some((entry) => entry.key === 'formularly.uiLanguage'));
  } finally {
    fs.rmSync(temp, { recursive: true, force: true });
  }
});

test('a page declaring another language or a runtime language assignment fails the audit', () => {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'formularly-language-audit-'));
  try {
    fs.mkdirSync(path.join(temp, 'app', 'js'), { recursive: true });
    fs.writeFileSync(path.join(temp, 'app', 'index.html'), '<!doctype html><html lang="de"><body>Editor</body></html>\n');
    fs.writeFileSync(path.join(temp, 'app', 'js', 'app.js'),
      "document.documentElement.lang = 'de';\nconst lang = navigator.language;\n");
    const audit = auditInterfaceLanguage(temp);
    assert.equal(audit.ok, false);
    const problems = audit.problems.join('\n');
    assert.match(problems, /must declare lang="en"/);
    assert.match(problems, /page language assigned at runtime/);
    assert.match(problems, /navigator\.language used outside speech recognition/);
  } finally {
    fs.rmSync(temp, { recursive: true, force: true });
  }
});

test('a static note naming English and a TeX-language checkbox are not fake language switches', () => {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'formularly-language-audit-'));
  try {
    fs.mkdirSync(path.join(temp, 'app', 'js'), { recursive: true });
    fs.writeFileSync(path.join(temp, 'app', 'index.html'), [
      '<!doctype html><html lang="en"><body>',
      '<p>Interface language: English only (no selector)</p>',
      '<label for="pref-tex-language">Allow TeX language entry from the keyboard</label>',
      '<input type="checkbox" id="pref-tex-language">',
      '</body></html>',
    ].join('\n'));
    fs.writeFileSync(path.join(temp, 'app', 'js', 'app.js'),
      "const note = 'Interface language: English only (no selector)' ;\nexport default note;\n");
    const audit = auditInterfaceLanguage(temp);
    assert.equal(audit.ok, true, audit.problems.join('\n'));
    assert.ok(audit.controls.languageLabels.length >= 1);
    assert.deepEqual(audit.controls.languageControls, []);
    assert.deepEqual(audit.controls.languageIdentifiers, []);
  } finally {
    fs.rmSync(temp, { recursive: true, force: true });
  }
});

test('a labelled interface-language select is reported as a control', () => {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'formularly-language-audit-'));
  try {
    fs.mkdirSync(path.join(temp, 'app', 'js'), { recursive: true });
    fs.writeFileSync(path.join(temp, 'app', 'index.html'), [
      '<!doctype html><html lang="en"><body>',
      '<label for="pref-lang-choice">Interface language</label>',
      '<select id="pref-lang-choice"><option>English</option></select>',
      '</body></html>',
    ].join('\n'));
    const audit = auditInterfaceLanguage(temp);
    assert.equal(audit.ok, false);
    assert.match(audit.problems.join('\n'), /interface-language control/);
    assert.ok(audit.controls.languageControls.length >= 1);
  } finally {
    fs.rmSync(temp, { recursive: true, force: true });
  }
});

test('the interface-language decision is documented and linked from the feature matrix', () => {
  const doc = fs.readFileSync(path.join(ROOT, 'docs', 'INTERFACE-LANGUAGE.md'), 'utf8');
  assert.match(doc, /English only/);
  assert.match(doc, /no interface-language/i);
  assert.match(doc, /Workspace Preferences/);
  assert.match(doc, /Adding an interface language later/);
  const matrix = fs.readFileSync(path.join(ROOT, 'docs', 'FEATURE-MATRIX.md'), 'utf8');
  assert.match(matrix, /\[INTERFACE-LANGUAGE\.md\]\(INTERFACE-LANGUAGE\.md\)/);
  assert.match(matrix, /English only, with no interface-language selector/);
});

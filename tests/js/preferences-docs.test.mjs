// Documentation coverage for the preferences and tools guide.
//
// The settings catalog is the machine-readable description of the dialogs
// documented in the guide: every control label and option it names must be
// described in the user guide and glossary, and the release notes must cover
// each dialog.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const read = rel => readFileSync(path.join(ROOT, rel), 'utf8');

const catalog = JSON.parse(read('docs/preferences-catalog.json'));
const guide = read('docs/PREFERENCES.md');
const glossary = read('docs/SETTINGS-GLOSSARY.md');
const notes = read('docs/PREFERENCES-CHANGES.md');
const readme = read('README.md');
const squash = text => text.replace(/\s+/g, ' ').trim();
const guideText = squash(guide);
const glossaryText = squash(glossary);
const notesText = squash(notes);

const EXPECTED_DIALOGS = [
  'define-spacing', 'define-sizes', 'define-styles', 'fence-alignment', 'cut-copy',
  'insert-symbol', 'zoom', 'web-gif-preferences', 'functions-recognized',
  'workspace-preferences', 'object-editing-preferences', 'customize-keyboard',
];

test('the settings catalog lists every dialog and control once', () => {
  assert.equal(catalog.product, 'Formularly');
  assert.equal(catalog.title, 'Preferences and tools settings catalog');
  assert.deepEqual(catalog.dialogs.map(d => d.id), EXPECTED_DIALOGS);
  const ids = new Set();
  for (const dialog of catalog.dialogs) {
    assert.ok(dialog.title && dialog.menu, `dialog ${dialog.id} is described`);
    assert.ok(Array.isArray(dialog.controls) && dialog.controls.length > 0);
    for (const control of dialog.controls) {
      assert.ok(!ids.has(control.id), `duplicate control id ${control.id}`);
      ids.add(control.id);
      assert.ok(control.label && control.type && control.summary, `${control.id} is complete`);
    }
  }
});

test('every control label and option appears in the user guide and glossary', () => {
  for (const dialog of catalog.dialogs) {
    for (const control of dialog.controls) {
      const label = squash(control.label);
      assert.ok(guideText.includes(label), `PREFERENCES.md describes "${control.label}"`);
      assert.ok(glossaryText.includes(label), `SETTINGS-GLOSSARY.md lists "${control.label}"`);
      for (const option of control.options || []) {
        assert.ok(guideText.includes(squash(option)), `PREFERENCES.md mentions option "${option}" of ${control.id}`);
      }
    }
  }
});

test('interface language is presented as a static note, not a fake selector', () => {
  const dialog = catalog.dialogs.find(d => d.id === 'workspace-preferences');
  const control = dialog.controls.find(c => c.id === 'workspace.language');
  assert.ok(control, 'workspace preferences catalogues the interface-language item');
  assert.equal(control.type, 'static');
  assert.equal(control.options, undefined, 'no language choices are offered');
  assert.ok(guideText.includes('static note'), 'the guide describes the static note');
  assert.ok(guideText.includes('does not offer a language selector'), 'the guide says no selector is offered');
});

test('the release notes cover every dialog and the glossary links back', () => {
  for (const title of [
    'Define Spacing', 'Define Sizes', 'Define Styles', 'Fence Alignment',
    'Cut and Copy Preferences', 'Insert Symbol', 'Zoom', 'Web and GIF Preferences',
    'Functions Recognized', 'Workspace Preferences', 'Object Editing Preferences',
    'Customize Keyboard',
  ]) {
    assert.ok(notesText.toLowerCase().includes(title.toLowerCase()), `release notes mention ${title}`);
  }
  assert.ok(readme.includes('docs/PREFERENCES.md'), 'README links the preferences guide');
  assert.ok(readme.includes('docs/SETTINGS-GLOSSARY.md'), 'README links the settings glossary');
  assert.ok(guide.includes('SETTINGS-GLOSSARY.md') && guide.includes('KEYBOARD.md') && guide.includes('TYPOGRAPHY.md'));
  assert.ok(glossary.includes('PREFERENCES.md'));
});

test('the product documents stay product prose', () => {
  const docs = [guide, glossary, notes];
  const banned = [
    /(^|[^\d.])2\.(?:[0-9]|1[0-9]|2[0-3])\b/,
    /\d+\.\d+\.\d+\.\d+/,
  ];
  for (const text of docs) {
    for (const pattern of banned) {
      assert.equal(pattern.test(text), false, `new document matches ${pattern}`);
    }
  }
});

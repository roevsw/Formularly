import test from 'node:test';
import assert from 'node:assert/strict';

import { WysiwygEditor } from '../../app/js/ui/editor.js';
import { installDom, ShimEvent } from './dom-shim.mjs';

if (typeof globalThis.getComputedStyle !== 'function') {
  globalThis.getComputedStyle = () => ({ getPropertyValue: () => '' });
}

function makeEditor(latex = '') {
  const doc = installDom();
  const mount = doc.createElement('div');
  const editor = new WysiwygEditor(mount, { baseFontSize: 32 });
  if (latex) editor.setLatex(latex, { silent: true });
  return { editor, mount, doc };
}

function fire(mount, type, init = {}) {
  const event = new ShimEvent(type, { bubbles: true, cancelable: true, ...init });
  if ('inputType' in init) event.inputType = init.inputType;
  if ('data' in init) event.data = init.data;
  event.isComposing = !!init.isComposing;
  if (init.dataTransfer) event.dataTransfer = init.dataTransfer;
  if (init.keyCode != null) event.keyCode = init.keyCode;
  mount.dispatchEvent(event);
  return event;
}

test('the editing surface accepts text input events and exposes an input anchor', () => {
  const { editor, mount } = makeEditor();
  assert.equal(mount.getAttribute('contenteditable'), 'true');
  assert.equal(mount.getAttribute('role'), 'application');
  assert.equal(mount.getAttribute('aria-label'), 'Equation editing area');
  assert.equal(mount.getAttribute('spellcheck'), 'false');
  assert.equal(mount.getAttribute('autocorrect'), 'off');
  assert.equal(mount.getAttribute('autocapitalize'), 'off');
  assert.equal(mount.getAttribute('aria-multiline'), 'false');
  const anchor = mount.querySelector('.eqe-input-anchor');
  assert.ok(anchor);
  assert.equal(anchor.getAttribute('aria-hidden'), 'true');
  assert.equal(anchor.textContent, '\u200b');
  editor.setReadOnly(true);
  assert.equal(mount.getAttribute('contenteditable'), 'false');
  assert.equal(mount.getAttribute('aria-readonly'), 'true');
  editor.setReadOnly(false);
  assert.equal(mount.getAttribute('contenteditable'), 'true');
});

test('beforeinput insertText reaches the AST at the caret with one undo step per event', () => {
  const { editor, mount } = makeEditor();
  const ev = fire(mount, 'beforeinput', { inputType: 'insertText', data: 'x+1' });
  assert.equal(ev.defaultPrevented, true);
  assert.equal(editor.getLatex(), 'x+1');
  assert.equal(editor.history.length, 1);
  editor.undo();
  assert.equal(editor.getLatex(), '');

  editor.setLatex('a+b', { silent: true });
  editor.cursor = { steps: [], offset: 1 };
  fire(mount, 'beforeinput', { inputType: 'insertText', data: 'c' });
  assert.equal(editor.getLatex(), 'ac+b');
  editor.undo();
  assert.equal(editor.getLatex(), 'a+b');

  // Spaces stay real spacing nodes and a word is one undo step.
  editor.setLatex('', { silent: true });
  editor.history.length = 0;
  fire(mount, 'beforeinput', { inputType: 'insertText', data: 'sin x' });
  assert.equal(editor.getLatex(), 'sin\\ x');
  assert.equal(editor.history.length, 1);
  editor.undo();
  assert.equal(editor.getLatex(), '');
});

test('inserted text handles dead-key ^ and _, emoji and multi-character text', () => {
  {
    const { editor, mount } = makeEditor('x');
    fire(mount, 'beforeinput', { inputType: 'insertText', data: '^2' });
    assert.equal(editor.getLatex(), 'x^{2}');
  }
  {
    const { editor, mount } = makeEditor('x');
    fire(mount, 'beforeinput', { inputType: 'insertText', data: '_i' });
    assert.equal(editor.getLatex(), 'x_{i}');
  }
  {
    const { editor, mount } = makeEditor();
    fire(mount, 'beforeinput', { inputType: 'insertText', data: '😀' });
    assert.equal(editor.getLatex(), '😀');
    assert.equal(editor.doc.children.length, 1);
    assert.equal(editor.doc.children[0].value, '😀');
    editor.undo();
    assert.equal(editor.getLatex(), '');
  }
  {
    const { editor, mount } = makeEditor('a');
    editor.cursor = { steps: [], offset: 1 };
    fire(mount, 'beforeinput', { inputType: 'insertText', data: 'x^2' });
    assert.equal(editor.getLatex(), 'ax^{2}');
  }
});

test('replacement text and paste or drop data are inserted; other input types are refused', () => {
  const { editor, mount } = makeEditor('a');
  const replaced = fire(mount, 'beforeinput', { inputType: 'insertReplacementText', data: 'b' });
  assert.equal(replaced.defaultPrevented, true);
  assert.equal(editor.getLatex(), 'ab');

  const transfer = { getData: kind => (kind === 'text/plain' ? '+c' : '') };
  const pasted = fire(mount, 'beforeinput', { inputType: 'insertFromPaste', data: null, dataTransfer: transfer });
  assert.equal(pasted.defaultPrevented, true);
  assert.equal(editor.getLatex(), 'ab+c');

  for (const inputType of ['insertParagraph', 'insertLineBreak', 'formatBold', 'formatUnderline', 'deleteContentBackward', 'historyUndo']) {
    const blocked = fire(mount, 'beforeinput', { inputType, cancelable: true });
    assert.equal(blocked.defaultPrevented, true, inputType);
  }
  assert.equal(editor.getLatex(), 'ab+c');
});

test('input events without beforeinput insert text and clear browser DOM residue', () => {
  const { editor, mount, doc } = makeEditor();
  fire(mount, 'input', { inputType: 'insertText', data: 'gh', cancelable: false });
  assert.equal(editor.getLatex(), 'gh');

  mount.appendChild(doc.createTextNode('k'));
  fire(mount, 'input', { inputType: 'insertText', data: null, cancelable: false });
  assert.equal(editor.getLatex(), 'ghk');
  assert.equal(mount.childNodes.filter(node => node.nodeType === 3).length, 0);

  const stray = doc.createElement('b');
  stray.textContent = 'residue';
  mount.appendChild(stray);
  fire(mount, 'input', { inputType: 'formatBold', cancelable: false });
  assert.ok(mount.querySelector('svg'));
  assert.equal(mount.childNodes.some(node => node.nodeType === 1 && node.tagName === 'B'), false);
  assert.equal(editor.getLatex(), 'ghk');
});

test('a non-cancelable beforeinput is not inserted twice by the following input event', () => {
  const { editor, mount } = makeEditor();
  const ev = fire(mount, 'beforeinput', { inputType: 'insertText', data: 'xy', cancelable: false });
  assert.equal(ev.defaultPrevented, false);
  assert.equal(editor.getLatex(), 'xy');
  fire(mount, 'input', { inputType: 'insertText', data: 'xy', cancelable: false });
  assert.equal(editor.getLatex(), 'xy');
});

test('IME composition commits once on compositionend and a cancelled composition changes nothing', () => {
  const { editor, mount } = makeEditor('a');
  fire(mount, 'compositionstart', { data: '' });
  assert.equal(mount.classList.contains('eqe-composing'), true);
  const anchor = mount.querySelector('.eqe-input-anchor');
  assert.ok(anchor);
  fire(mount, 'compositionupdate', { data: 'か' });
  const before = fire(mount, 'beforeinput', { inputType: 'insertCompositionText', data: 'か', isComposing: true, cancelable: false });
  assert.equal(before.defaultPrevented, false);
  fire(mount, 'input', { inputType: 'insertCompositionText', data: 'か', isComposing: true, cancelable: false });
  anchor.textContent = '\u200bか';
  assert.equal(editor.getLatex(), 'a');
  assert.equal(mount.classList.contains('eqe-composing'), true);
  fire(mount, 'compositionend', { data: 'かな' });
  assert.equal(mount.classList.contains('eqe-composing'), false);
  assert.equal(editor.getLatex(), 'aかな');
  assert.equal(mount.querySelector('.eqe-input-anchor').textContent, '\u200b');
  editor.undo();
  assert.equal(editor.getLatex(), 'a');

  editor.setLatex('b', { silent: true });
  fire(mount, 'compositionstart', { data: '' });
  fire(mount, 'compositionupdate', { data: 'ん' });
  fire(mount, 'beforeinput', { inputType: 'insertCompositionText', data: 'ん', isComposing: true, cancelable: false });
  fire(mount, 'input', { inputType: 'insertCompositionText', data: 'ん', isComposing: true, cancelable: false });
  mount.querySelector('.eqe-input-anchor').textContent = '\u200bん';
  fire(mount, 'compositionend', { data: '' });
  assert.equal(editor.getLatex(), 'b');
  assert.equal(mount.querySelector('.eqe-input-anchor').textContent, '\u200b');
  assert.equal(mount.classList.contains('eqe-composing'), false);
});

test('insertFromComposition commits text and a pending commit is applied once', () => {
  const { editor, mount } = makeEditor();
  const ev = fire(mount, 'beforeinput', { inputType: 'insertFromComposition', data: 'こ', cancelable: true });
  assert.equal(ev.defaultPrevented, true);
  assert.equal(editor.getLatex(), 'こ');

  editor.setLatex('', { silent: true });
  fire(mount, 'compositionstart', { data: '' });
  const pending = fire(mount, 'beforeinput', { inputType: 'insertFromComposition', data: '漢', isComposing: true, cancelable: true });
  assert.equal(pending.defaultPrevented, true);
  assert.equal(editor.getLatex(), '');
  fire(mount, 'compositionend', { data: '' });
  assert.equal(editor.getLatex(), '漢');
});

test('composition text delivered without composition events is inserted once', () => {
  const { editor, mount } = makeEditor();
  const ev = fire(mount, 'beforeinput', { inputType: 'insertCompositionText', data: 'え', cancelable: false });
  assert.equal(ev.defaultPrevented, false);
  assert.equal(editor.getLatex(), 'え');
  fire(mount, 'input', { inputType: 'insertCompositionText', data: 'え', cancelable: false });
  assert.equal(editor.getLatex(), 'え');
  fire(mount, 'input', { inputType: 'insertCompositionText', data: 'お', cancelable: false });
  assert.equal(editor.getLatex(), 'えお');

  editor.setLatex('', { silent: true });
  fire(mount, 'compositionstart', { data: '' });
  const removed = fire(mount, 'beforeinput', { inputType: 'deleteCompositionText', isComposing: true, cancelable: true });
  assert.equal(removed.defaultPrevented, false);
  fire(mount, 'compositionend', { data: 'か' });
  assert.equal(editor.getLatex(), 'か');
  // An input event delivered after compositionend does not commit the text twice.
  fire(mount, 'input', { inputType: 'insertCompositionText', data: 'か', cancelable: false });
  assert.equal(editor.getLatex(), 'か');

  editor.setLatex('', { silent: true });
  fire(mount, 'input', { inputType: 'insertCompositionText', data: 'ぬ', cancelable: false });
  assert.equal(editor.getLatex(), 'ぬ');
  fire(mount, 'compositionend', { data: 'ぬ' });
  assert.equal(editor.getLatex(), 'ぬ');
});

test('read-only editor ignores text input and accepts it again when editable', () => {
  const { editor, mount } = makeEditor('a');
  editor.setReadOnly(true);
  const ev = fire(mount, 'beforeinput', { inputType: 'insertText', data: 'b' });
  assert.equal(ev.defaultPrevented, true);
  assert.equal(editor.getLatex(), 'a');
  fire(mount, 'input', { inputType: 'insertText', data: 'b', cancelable: false });
  assert.equal(editor.getLatex(), 'a');
  editor.setReadOnly(false);
  fire(mount, 'beforeinput', { inputType: 'insertText', data: 'b' });
  assert.equal(editor.getLatex(), 'ab');
});

test('a native selection covering the editor is replaced as one undo step', () => {
  const { editor, mount, doc } = makeEditor('a+b');
  doc.defaultView.getSelection = () => ({
    rangeCount: 1,
    getRangeAt: () => ({
      collapsed: false,
      startContainer: mount,
      endContainer: mount,
      startOffset: 0,
      endOffset: mount.childNodes.length,
    }),
  });
  const ev = fire(mount, 'beforeinput', { inputType: 'insertText', data: 'x^2' });
  assert.equal(ev.defaultPrevented, true);
  assert.equal(editor.getLatex(), 'x^{2}');
  editor.undo();
  assert.equal(editor.getLatex(), 'a+b');
  editor.redo();
  assert.equal(editor.getLatex(), 'x^{2}');
  const del = fire(mount, 'keydown', { key: 'Delete' });
  assert.equal(del.defaultPrevented, true);
  assert.equal(editor.getLatex(), '');
  editor.undo();
  assert.equal(editor.getLatex(), 'x^{2}');
});

test('dead-key and input-method keydowns are left to the browser; ordinary keys still insert', () => {
  const { editor, mount, doc } = makeEditor();
  for (const init of [{ key: 'Dead' }, { key: 'Process' }, { key: 'a', isComposing: true }, { key: 'a', keyCode: 229 }]) {
    const ev = fire(mount, 'keydown', init);
    assert.equal(ev.defaultPrevented, false, JSON.stringify(init));
  }
  assert.equal(doc.querySelector('.eqe-text-input'), null);
  assert.equal(editor.getLatex(), '');

  const key = fire(mount, 'keydown', { key: 'x' });
  assert.equal(key.defaultPrevented, true);
  assert.equal(editor.getLatex(), 'x');

  const sup = fire(mount, 'keydown', { key: '^' });
  assert.equal(sup.defaultPrevented, true);
  fire(mount, 'keydown', { key: '2' });
  assert.equal(editor.getLatex(), 'x^{2}');
});

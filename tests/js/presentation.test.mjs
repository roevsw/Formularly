/**
 * Teaching / presentation mode: deck building from normalised solve results,
 * progressive reveal, playback, annotation persistence, keyboard mapping,
 * rendered HTML and overlay wiring.
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  PRESENTATION_ANNOTATIONS_KEY,
  PRESENTATION_MAX_NOTE_LENGTH,
  buildPresentationDeck,
  createAnnotationStore,
  createPresentationController,
  hashString,
  isPresentationDeck,
  presentationActionForEvent,
  presentationKey,
  presentationProgressText,
  renderPresentationHtml,
  renderPresentationSlideHtml,
} from '../../app/js/core/presentation.js';
import { normalizeSolveResult } from '../../app/js/core/solve-steps.js';
import { openPresentation, initPresentationMode } from '../../app/js/ui/presentation-mode.js';
import { initSolvePanel } from '../../app/js/ui/solve-panel.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const fixtures = JSON.parse(fs.readFileSync(path.join(HERE, '..', 'fixtures', 'tool-results.json'), 'utf8'));

function quadResult() {
  return normalizeSolveResult(fixtures.solve_quadratic.response, 'solve_equation');
}

function visibleText(html) {
  return String(html)
    .replace(/<svg[\s\S]*?<\/svg>/g, ' ')
    .replace(/<[^>]+>/g, ' ')
    .replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&')
    .replace(/&quot;/g, '"').replace(/&#39;/g, "'")
    .replace(/\s+/g, ' ')
    .trim();
}

function memoryStorage(initial = null) {
  const map = new Map();
  if (initial != null) map.set(PRESENTATION_ANNOTATIONS_KEY, String(initial));
  return {
    map,
    getItem(key) { return map.has(key) ? map.get(key) : null; },
    setItem(key, value) { map.set(String(key), String(value)); },
    removeItem(key) { map.delete(key); },
  };
}

function fakeTimers() {
  let seq = 0;
  const active = new Map();
  return {
    timers: {
      setInterval(fn, ms) { const id = ++seq; active.set(id, { fn, ms }); return id; },
      clearInterval(id) { active.delete(id); },
    },
    tick() { for (const { fn } of [...active.values()]) fn(); },
    get size() { return active.size; },
  };
}

function makeElement(tag = 'div') {
  const listeners = new Map();
  const attrs = new Map();
  const el = {
    ownerDocument: null,
    tagName: String(tag).toUpperCase(),
    className: '',
    innerHTML: '',
    textContent: '',
    value: '',
    hidden: false,
    focused: false,
    dataset: {},
    parentNode: null,
    children: [],
    _attrs: attrs,
    _listeners: listeners,
    setAttribute(name, value) { attrs.set(name, String(value)); },
    getAttribute(name) { return attrs.has(name) ? attrs.get(name) : null; },
    hasAttribute(name) { return attrs.has(name); },
    removeAttribute(name) { attrs.delete(name); },
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(fn);
    },
    removeEventListener(type, fn) {
      const list = listeners.get(type) || [];
      const i = list.indexOf(fn);
      if (i >= 0) list.splice(i, 1);
    },
    dispatch(type, ev) {
      for (const fn of [...(listeners.get(type) || [])]) fn(ev);
    },
    appendChild(child) {
      child.parentNode = el;
      el.children.push(child);
      return child;
    },
    removeChild(child) {
      const i = el.children.indexOf(child);
      if (i >= 0) el.children.splice(i, 1);
      child.parentNode = null;
      return child;
    },
    remove() { if (el.parentNode) el.parentNode.removeChild(el); },
    querySelector() { return null; },
    querySelectorAll() { return []; },
    focus() {
      el.focused = true;
      if (el.ownerDocument) el.ownerDocument.activeElement = el;
    },
  };
  return el;
}

function makeDocument() {
  const keyListeners = [];
  const doc = {
    activeElement: null,
    keyListeners,
    body: null,
    documentElement: null,
    createElement(tag) {
      const el = makeElement(tag);
      el.ownerDocument = doc;
      return el;
    },
    addEventListener(type, fn) { if (type === 'keydown') keyListeners.push(fn); },
    querySelector() { return null; },
    querySelectorAll() { return []; },
    removeEventListener(type, fn) {
      const i = keyListeners.indexOf(fn);
      if (i >= 0) keyListeners.splice(i, 1);
    },
    dispatchKey(ev) {
      for (const fn of [...keyListeners]) fn(ev);
    },
  };
  doc.body = makeElement('body');
  doc.body.ownerDocument = doc;
  doc.documentElement = makeElement('html');
  doc.documentElement.ownerDocument = doc;
  doc.activeElement = doc.body;
  return doc;
}

function fakeClickAction(overlay, action) {
  let prevented = false;
  overlay.dispatch('click', {
    target: { closest: () => ({ getAttribute: name => (name === 'data-present-action' ? action : null) }) },
    preventDefault() { prevented = true; },
  });
  return prevented;
}

// ---------------------------------------------------------------------------
// Deck construction
// ---------------------------------------------------------------------------
test('buildPresentationDeck turns a solve result into problem, steps and answer slides', () => {
  const deck = buildPresentationDeck(quadResult());
  assert.equal(deck.title, 'Solve equation');
  assert.equal(deck.action, 'solve_equation');
  assert.equal(deck.slideCount, undefined);
  assert.equal(deck.total, 6);
  assert.equal(deck.stepCount, 4);
  assert.deepEqual(deck.slides.map(slide => slide.kind), ['problem', 'step', 'step', 'step', 'step', 'answer']);
  assert.equal(deck.slides[0].id, 'problem');
  assert.equal(deck.slides[0].latex, 'x^{2} - 5 x + 6 = 0');
  assert.equal(deck.slides[1].title, 'Identify coefficients');
  assert.equal(deck.slides[2].title, 'Compute the discriminant');
  assert.ok(deck.slides[2].blocks.some(block => block.latex.includes('\\Delta = b^{2} - 4ac')));
  assert.equal(deck.slides[5].id, 'answer');
  assert.equal(deck.slides[5].latex, 'x = 2, x = 3');
  assert.equal(deck.slides[5].summary, 'x = 2, 3');
  assert.equal(isPresentationDeck(deck), true);
  assert.equal(deck.isEmpty, false);
  assert.match(deck.key, /^pres-[0-9a-f]{8}$/);
});

test('buildPresentationDeck reads the problem from calculus results and handles systems without one', () => {
  const diff = buildPresentationDeck(normalizeSolveResult(fixtures.differentiate_product.response, 'differentiate'));
  assert.equal(diff.title, 'Differentiate');
  assert.equal(diff.slides[0].kind, 'problem');
  assert.ok(diff.slides[0].latex.includes('sin'));
  assert.equal(diff.slides[0].latex, 'x \\sin{\\left(x \\right)}');
  assert.ok(diff.slides.at(-1).latex.includes('\\cos'));
  assert.equal(diff.stepCount, 3);

  const system = buildPresentationDeck(normalizeSolveResult(fixtures.solve_system.response, 'solve_equation'));
  assert.equal(system.slides[0].kind, 'step');
  assert.equal(system.slides.at(-1).kind, 'answer');
  assert.equal(system.slides.at(-1).latex, 'x = 2, y = 1');

  const explicit = buildPresentationDeck(normalizeSolveResult(fixtures.solve_quadratic.response, 'solve_equation'), {
    problem: 'x^2 - 5x + 6 = 0',
  });
  assert.equal(explicit.slides[0].latex, 'x^2 - 5x + 6 = 0');
});

test('buildPresentationDeck accepts plain chemistry-style step records', () => {
  const deck = buildPresentationDeck({
    title: 'Balance reaction',
    problem: 'CH4 + O2 -> CO2 + H2O',
    steps: [
      'Balance carbon and hydrogen first.',
      '\\ce{CH4 + 2O2 -> CO2 + 2H2O}',
    ],
    answer: '\\ce{CH4 + 2O2 -> CO2 + 2H2O}',
  });
  assert.equal(deck.title, 'Balance reaction');
  assert.deepEqual(deck.slides.map(slide => slide.kind), ['problem', 'step', 'step', 'answer']);
  assert.equal(deck.slides[1].detail, 'Balance carbon and hydrogen first.');
  assert.equal(deck.slides[2].blocks[0].latex, '\\ce{CH4 + 2O2 -> CO2 + 2H2O}');
  assert.equal(deck.steps[1].blocks.length, 1);
});

test('deck keys are stable per problem and change when the content changes', () => {
  const a = buildPresentationDeck(quadResult());
  const b = buildPresentationDeck(quadResult());
  assert.equal(a.key, b.key);
  const c = buildPresentationDeck({ ...quadResult(), latex: 'x = 2' });
  assert.notEqual(a.key, c.key);
  assert.equal(presentationKey({ action: 'solve', problemLatex: 'x=1', answerLatex: 'x=1', steps: [] }), presentationKey({ action: 'solve', problemLatex: 'x=1', answerLatex: 'x=1', steps: [] }));
  assert.equal(hashString('abc'), hashString('abc'));
  assert.equal(hashString('abc').length, 8);
  const keyed = buildPresentationDeck(quadResult(), { key: 'lesson-42' });
  assert.equal(keyed.key, 'lesson-42');
});

test('empty input produces an empty deck and a clear message', () => {
  const empty = buildPresentationDeck({});
  assert.equal(empty.slides.length, 0);
  assert.equal(empty.isEmpty, true);
  assert.equal(presentationProgressText(empty, 0), '');
  const html = renderPresentationHtml(empty, { index: 0 });
  assert.match(html, /present-empty/);
  assert.match(html, /Nothing to present yet/);
  assert.match(html, /Present steps/);
  assert.equal(openPresentation({}, { doc: makeDocument() }), null);
});

// ---------------------------------------------------------------------------
// Progress and keyboard mapping
// ---------------------------------------------------------------------------
test('progress text names the current step or slide', () => {
  const deck = buildPresentationDeck(quadResult());
  assert.equal(presentationProgressText(deck, 0), 'Problem · 1 of 6');
  assert.equal(presentationProgressText(deck, 1), 'Step 1 of 4');
  assert.equal(presentationProgressText(deck, 4), 'Step 4 of 4');
  assert.equal(presentationProgressText(deck, 5), 'Answer · 6 of 6');
  assert.equal(presentationProgressText(deck, -3), 'Problem · 1 of 6');
  assert.equal(presentationProgressText(deck, 99), 'Answer · 6 of 6');
  const stepOnly = buildPresentationDeck({ steps: ['one', 'two'], answer: '3' });
  assert.equal(presentationProgressText(stepOnly, 0), 'Step 1 of 2');
  assert.equal(presentationProgressText(stepOnly, 2), 'Answer · 3 of 3');
});

test('keyboard events map to presentation actions and ignore modifiers', () => {
  assert.equal(presentationActionForEvent({ key: 'ArrowRight' }), 'next');
  assert.equal(presentationActionForEvent({ key: 'ArrowDown' }), 'next');
  assert.equal(presentationActionForEvent({ key: 'PageDown' }), 'next');
  assert.equal(presentationActionForEvent({ key: ' ' }), 'next');
  assert.equal(presentationActionForEvent({ key: 'Enter' }), 'next');
  assert.equal(presentationActionForEvent({ key: 'ArrowLeft' }), 'previous');
  assert.equal(presentationActionForEvent({ key: 'ArrowUp' }), 'previous');
  assert.equal(presentationActionForEvent({ key: 'PageUp' }), 'previous');
  assert.equal(presentationActionForEvent({ key: 'Backspace' }), 'previous');
  assert.equal(presentationActionForEvent({ key: 'Home' }), 'first');
  assert.equal(presentationActionForEvent({ key: 'End' }), 'last');
  assert.equal(presentationActionForEvent({ key: 'p' }), 'togglePlay');
  assert.equal(presentationActionForEvent({ key: 'P' }), 'togglePlay');
  assert.equal(presentationActionForEvent({ key: 'a' }), 'toggleAnnotations');
  assert.equal(presentationActionForEvent({ key: 'A' }), 'toggleAnnotations');
  assert.equal(presentationActionForEvent({ key: 'f' }), 'toggleFullscreen');
  assert.equal(presentationActionForEvent({ key: 'Escape' }), 'exit');
  assert.equal(presentationActionForEvent({ key: 'x' }), null);
  assert.equal(presentationActionForEvent({ key: 'ArrowRight', ctrlKey: true }), null);
  assert.equal(presentationActionForEvent({ key: 'ArrowRight', metaKey: true }), null);
  assert.equal(presentationActionForEvent({ key: 'ArrowRight', altKey: true }), null);
  assert.equal(presentationActionForEvent({ key: 'ArrowRight', defaultPrevented: true }), null);
  assert.equal(presentationActionForEvent(null), null);
});

// ---------------------------------------------------------------------------
// Controller
// ---------------------------------------------------------------------------
test('controller reveals one slide at a time and clamps navigation', () => {
  const deck = buildPresentationDeck(quadResult());
  const seen = [];
  const controller = createPresentationController(deck, { onChange: (state, reason) => seen.push([reason, state.index]) });
  let state = controller.getState();
  assert.equal(state.index, 0);
  assert.equal(state.position, 1);
  assert.equal(state.canPrevious, false);
  assert.equal(state.canNext, true);
  assert.equal(controller.visibleSlides().length, 1);
  assert.equal(controller.progressText(), 'Problem · 1 of 6');

  assert.equal(controller.previous(), false);
  assert.equal(controller.next(), true);
  assert.equal(controller.getState().index, 1);
  assert.equal(controller.visibleSlides().length, 2);
  assert.equal(controller.visibleSlides()[1].id, 'step-1');

  controller.goTo(4);
  assert.equal(controller.getState().index, 4);
  assert.equal(controller.goTo(99), true);
  assert.equal(controller.getState().index, 5);
  assert.equal(controller.next(), false);
  assert.equal(controller.getState().canNext, false);
  assert.equal(controller.previous(), true);
  assert.equal(controller.first(), true);
  assert.equal(controller.getState().index, 0);
  assert.equal(controller.last(), true);
  assert.equal(controller.reset(), true);
  assert.equal(controller.getState().index, 0);
  assert.equal(controller.goTo(-5), false);

  controller.goTo(2);
  assert.deepEqual(seen.map(([reason]) => reason), ['next', 'goTo', 'goTo', 'previous', 'goTo', 'goTo', 'goTo', 'goTo']);
  assert.equal(seen[0][1], 1);
});

test('controller playback advances on each tick and stops at the end', () => {
  const deck = buildPresentationDeck(quadResult());
  const timers = fakeTimers();
  const reasons = [];
  const controller = createPresentationController(deck, {
    timers: timers.timers,
    intervalMs: 250,
    onChange: (_state, reason) => reasons.push(reason),
  });
  assert.equal(controller.play(), true);
  assert.equal(controller.isPlaying(), true);
  assert.equal(timers.size, 1);
  timers.tick();
  assert.equal(controller.getState().index, 1);
  assert.equal(controller.getState().playing, true);
  for (let i = 0; i < 10; i++) timers.tick();
  assert.equal(controller.getState().index, 5);
  assert.equal(controller.isPlaying(), false);
  assert.equal(timers.size, 0);
  assert.equal(reasons.at(-1), 'end');

  // Playing at the end restarts from the first slide.
  assert.equal(controller.play(), true);
  assert.equal(controller.getState().index, 0);
  assert.equal(controller.isPlaying(), true);

  // Manual navigation pauses playback and clears the timer.
  controller.next();
  assert.equal(controller.isPlaying(), false);
  assert.equal(timers.size, 0);

  // Toggle play/pause and explicit pause.
  assert.equal(controller.togglePlay(), true);
  assert.equal(controller.isPlaying(), true);
  assert.equal(controller.togglePlay(), false);
  assert.equal(controller.isPlaying(), false);
  controller.play();
  assert.equal(controller.pause(), true);
  assert.equal(controller.isPlaying(), false);
  assert.equal(controller.pause(), false);

  const single = createPresentationController(buildPresentationDeck({ answer: '42' }), { timers: timers.timers });
  assert.equal(single.play(), false);
});

test('controller startAt is clamped and a new controller restores saved notes', () => {
  const deck = buildPresentationDeck(quadResult());
  const storage = memoryStorage();
  const store = createAnnotationStore(storage);
  const first = createPresentationController(deck, { annotations: store, startAt: 2 });
  assert.equal(first.getState().index, 2);
  first.setAnnotation('step-2', 'Square both sides.');
  assert.equal(store.get(deck.key, 'step-2'), 'Square both sides.');
  assert.equal(first.getAnnotation('step-2'), 'Square both sides.');
  assert.equal(first.getAnnotation(''), '');

  const fresh = buildPresentationDeck(quadResult());
  const second = createPresentationController(fresh, { annotations: store });
  assert.equal(fresh.slides[2].annotation, 'Square both sides.');
  assert.equal(second.getState().index, 0);
  assert.equal(createPresentationController(deck, { startAt: 99 }).getState().index, 5);
});

// ---------------------------------------------------------------------------
// Annotation store
// ---------------------------------------------------------------------------
test('annotation store saves, trims and clears notes per deck', () => {
  const storage = memoryStorage();
  const store = createAnnotationStore(storage);
  assert.equal(store.persistent, true);
  assert.equal(store.key, PRESENTATION_ANNOTATIONS_KEY);
  assert.equal(store.get('pres-a', 'step-1'), '');

  assert.equal(store.set('pres-a', 'step-1', 'Factor the quadratic.'), 'Factor the quadratic.');
  assert.equal(store.get('pres-a', 'step-1'), 'Factor the quadratic.');
  assert.equal(store.get('pres-b', 'step-1'), '');
  assert.equal(store.count('pres-a'), 1);
  assert.deepEqual(store.entries('pres-a'), { 'step-1': 'Factor the quadratic.' });

  store.set('pres-a', 'step-2', '   ');
  assert.equal(store.count('pres-a'), 1, 'blank notes are not stored');

  const long = 'x'.repeat(PRESENTATION_MAX_NOTE_LENGTH + 50);
  assert.equal(store.set('pres-a', 'answer', long).length, PRESENTATION_MAX_NOTE_LENGTH);

  // A second store reads the persisted JSON.
  const reopened = createAnnotationStore(storage);
  assert.equal(reopened.get('pres-a', 'step-1'), 'Factor the quadratic.');
  assert.equal(reopened.count('pres-a'), 2);

  assert.equal(reopened.clearDeck('pres-a'), true);
  assert.equal(reopened.clearDeck('pres-a'), false);
  assert.equal(createAnnotationStore(storage).count('pres-a'), 0);

  assert.equal(store.set('', 'step-1', 'nope'), '');
  assert.equal(store.set('pres-a', '', 'nope'), '');
});

test('annotation store tolerates corrupt data and failing storage', () => {
  const corrupt = memoryStorage('{not json');
  const store = createAnnotationStore(corrupt);
  assert.equal(store.count('pres-a'), 0);
  assert.equal(store.set('pres-a', 'step-1', 'ok'), 'ok');

  const wrongShape = memoryStorage(JSON.stringify({ decks: { 'pres-a': { 'step-1': 5, 'step-2': 'kept' }, bad: null } }));
  const shaped = createAnnotationStore(wrongShape);
  assert.deepEqual(shaped.entries('pres-a'), { 'step-2': 'kept' });
  assert.deepEqual(shaped.entries('bad'), {});

  const failing = {
    getItem() { return null; },
    setItem() { throw new Error('Quota exceeded'); },
  };
  const memoryOnly = createAnnotationStore(failing);
  assert.equal(memoryOnly.set('pres-a', 'step-1', 'still works'), 'still works');
  assert.equal(memoryOnly.get('pres-a', 'step-1'), 'still works');
  assert.equal(memoryOnly.writeFailed, true);

  const detached = createAnnotationStore(null);
  assert.equal(detached.persistent, false);
  assert.equal(detached.set('pres-a', 'step-1', 'in memory'), 'in memory');
});

test('annotation export and import round-trip and reject invalid input', () => {
  const store = createAnnotationStore(memoryStorage());
  store.set('pres-a', 'step-1', 'First note');
  store.set('pres-a', 'answer', 'Check the units');
  const bundle = store.exportDeck('pres-a');
  assert.match(bundle, /First note/);

  const other = createAnnotationStore(memoryStorage());
  assert.equal(other.importDeck('pres-a', bundle), 2);
  assert.equal(other.get('pres-a', 'step-1'), 'First note');
  assert.equal(other.get('pres-a', 'answer'), 'Check the units');

  assert.equal(other.importDeck('pres-a', { 'step-3': 'Extra' }), 1);
  assert.equal(other.count('pres-a'), 3);
  assert.equal(other.importDeck('pres-a', { 'step-4': 'Replacement' }, { replace: true }), 1);
  assert.deepEqual(other.entries('pres-a'), { 'step-4': 'Replacement' });

  assert.throws(() => other.importDeck('pres-a', '{oops'), /valid JSON/);
  assert.throws(() => other.importDeck('pres-a', '[1,2,3]'), /object of slide notes/);
  assert.throws(() => other.importDeck('', { 'step-1': 'x' }), /deck key/);
});

// ---------------------------------------------------------------------------
// Rendered HTML
// ---------------------------------------------------------------------------
test('renderPresentationHtml reveals only the current slide and typesets every block', () => {
  const deck = buildPresentationDeck(quadResult());
  const atStart = renderPresentationHtml(deck, { index: 0 });
  assert.match(atStart, /id="present-title"/);
  assert.match(atStart, /Solve equation/);
  assert.match(atStart, /Problem · 1 of 6/);
  assert.match(atStart, /data-latex="x\^\{2\} - 5 x \+ 6 = 0"/);
  assert.equal(atStart.includes('Compute the discriminant'), false, 'future steps must not be rendered');
  assert.equal(atStart.includes('Apply the quadratic formula'), false);
  assert.equal(atStart.includes('data-slide-id="step-1"'), false);
  assert.match(atStart, /<svg/);
  assert.match(atStart, /role="progressbar"/);
  assert.match(atStart, /aria-valuenow="1"/);
  assert.match(atStart, /aria-valuemax="6"/);
  assert.match(atStart, /data-present-action="previous"[^>]*disabled/);
  assert.equal(/data-present-action="next"[^>]*disabled/.test(atStart), false);

  const atStep1 = renderPresentationHtml(deck, { index: 1 });
  assert.match(atStep1, /Step 1 of 4/);
  assert.match(atStep1, /Identify coefficients/);
  assert.match(atStep1, /data-slide-id="step-1"/);
  assert.match(atStep1, /aria-current="true"/);
  assert.equal(atStep1.includes('Compute the discriminant'), false);

  const atEnd = renderPresentationHtml(deck, { index: 5 });
  assert.match(atEnd, /Answer · 6 of 6/);
  assert.match(atEnd, /data-slide-id="answer"/);
  assert.match(atEnd, /data-latex="x = 2, x = 3"/);
  assert.match(atEnd, /data-present-action="next"[^>]*disabled/);
  assert.match(atEnd, /aria-valuenow="6"/);
  assert.match(atEnd, /width:100%/);

  // Every rendered fragment drew SVG rather than falling back to source.
  for (let i = 0; i < deck.slides.length; i++) {
    const html = renderPresentationHtml(deck, { index: i });
    assert.equal(html.includes('solve-math-fallback'), false, `slide ${i} fell back to source`);
    const text = visibleText(html);
    assert.equal(/\\[A-Za-z]+/.test(text), false, `slide ${i} shows raw LaTeX: ${text.slice(0, 120)}`);
  }
});

test('renderPresentationHtml shows notes, escapes them and hides them on request', () => {
  const deck = buildPresentationDeck(quadResult());
  deck.slides[1].annotation = 'Watch <b>signs</b> & divide by 2';
  const shown = renderPresentationHtml(deck, { index: 1, showAnnotations: true });
  assert.match(shown, /Watch &lt;b&gt;signs&lt;\/b&gt; &amp; divide by 2/);
  assert.equal(shown.includes('<b>signs</b>'), false);
  assert.match(shown, /data-present-note="step-1"/);
  assert.match(shown, /data-present-annotation="step-1"/);
  assert.match(shown, /Note for Step 1/);
  assert.equal(shown.includes('data-present-annotation="problem"'), false);
  assert.equal(shown.includes('hidden>'), true, 'empty notes are hidden');

  const hidden = renderPresentationHtml(deck, { index: 1, showAnnotations: false });
  assert.equal(hidden.includes('Watch'), false);
  assert.equal(hidden.includes('data-present-annotation'), false);
  assert.match(hidden, /Notes hidden/);
  assert.match(hidden, /aria-pressed="false"/);
});

test('renderPresentationHtml reflects playback state and deals with unparseable fragments', () => {
  const deck = buildPresentationDeck({ title: 'Broken', steps: [{ rule: 'Start', latex: '^{' }], answer: 'x = 1' });
  const html = renderPresentationHtml(deck, { index: 0, playing: true });
  assert.match(html, /Pause automatic advance/);
  assert.match(html, /❚❚ Pause/);
  assert.match(html, /solve-math-fallback/);
  assert.match(html, /Could not typeset this expression/);
  const paused = renderPresentationHtml(deck, { index: 0, playing: false });
  assert.match(paused, /Play automatic advance/);
  assert.match(paused, /▶ Play/);
  const slideHtml = renderPresentationSlideHtml({ id: 'step-1', kind: 'step', stepNumber: 3, title: 'Cube', blocks: [], detail: 'Take the cube root.' }, { current: true });
  assert.match(slideHtml, /present-step-badge/);
  assert.match(slideHtml, />3</);
  assert.match(slideHtml, /Take the cube root\./);
});

// ---------------------------------------------------------------------------
// Overlay wiring
// ---------------------------------------------------------------------------
test('openPresentation mounts a dialog, reveals steps and annotates through the overlay', () => {
  const doc = makeDocument();
  const storage = memoryStorage();
  const opener = makeElement('button');
  opener.ownerDocument = doc;
  doc.activeElement = opener;

  const handle = openPresentation(quadResult(), { doc, storage });
  assert.ok(handle);
  const { overlay, controller, deck } = handle;
  assert.equal(overlay.parentNode, doc.body);
  assert.equal(overlay.getAttribute('role'), 'dialog');
  assert.equal(overlay.getAttribute('aria-modal'), 'true');
  assert.equal(overlay.getAttribute('aria-labelledby'), 'present-title');
  assert.equal(overlay.getAttribute('id'), 'present-overlay');
  assert.match(overlay.innerHTML, /Problem · 1 of 6/);
  assert.equal(overlay.innerHTML.includes('Identify coefficients'), false);
  assert.equal(doc.keyListeners.length >= 1, true);

  // Next button advances; the previous step is kept and the next one is hidden.
  fakeClickAction(overlay, 'next');
  assert.equal(controller.getState().index, 1);
  assert.match(overlay.innerHTML, /Step 1 of 4/);
  assert.match(overlay.innerHTML, /Identify coefficients/);
  assert.equal(overlay.innerHTML.includes('Compute the discriminant'), false);

  // Keyboard navigation: right/left/End/Home.
  let prevented = 0;
  doc.dispatchKey({ key: 'ArrowRight', preventDefault() { prevented++; } });
  assert.equal(controller.getState().index, 2);
  assert.equal(prevented, 1);
  doc.dispatchKey({ key: 'ArrowLeft', preventDefault() {} });
  assert.equal(controller.getState().index, 1);
  doc.dispatchKey({ key: 'End', preventDefault() {} });
  assert.equal(controller.getState().index, 5);
  assert.match(overlay.innerHTML, /Answer · 6 of 6/);
  doc.dispatchKey({ key: 'Home', preventDefault() {} });
  assert.equal(controller.getState().index, 0);

  // Modifier combinations and typing in a textarea are ignored.
  doc.dispatchKey({ key: 'ArrowRight', ctrlKey: true, preventDefault() {} });
  assert.equal(controller.getState().index, 0);
  doc.dispatchKey({ key: 'a', target: { tagName: 'TEXTAREA' }, preventDefault() {} });
  assert.equal(controller.getState().showAnnotations, true);

  // Toggling notes hides them from the rendered slide.
  doc.dispatchKey({ key: 'a', preventDefault() {} });
  assert.equal(controller.getState().showAnnotations, false);
  assert.match(overlay.innerHTML, /Notes hidden/);
  assert.equal(overlay.innerHTML.includes('data-present-annotation'), false);
  doc.dispatchKey({ key: 'a', preventDefault() {} });
  assert.equal(controller.getState().showAnnotations, true);

  // Editing a note writes to storage, updates the callout and survives reopen.
  doc.dispatchKey({ key: 'ArrowRight', preventDefault() {} });
  const notes = new Map();
  overlay.querySelector = selector => {
    const match = /data-present-note="([^"]+)"/.exec(selector);
    if (match) {
      if (!notes.has(match[1])) notes.set(match[1], makeElement('div'));
      return notes.get(match[1]);
    }
    return null;
  };
  overlay.dispatch('input', {
    target: {
      getAttribute: name => (name === 'data-present-annotation' ? 'step-1' : null),
      value: 'Subtract 5, then factor.',
    },
  });
  assert.equal(controller.getAnnotation('step-1'), 'Subtract 5, then factor.');
  assert.equal(notes.get('step-1').textContent, 'Subtract 5, then factor.');
  assert.equal(notes.get('step-1').hidden, false);
  const saved = JSON.parse(storage.getItem(PRESENTATION_ANNOTATIONS_KEY));
  assert.equal(saved.decks[deck.key]['step-1'], 'Subtract 5, then factor.');

  // Escape closes, removes listeners, removes the overlay and restores focus.
  doc.dispatchKey({ key: 'Escape', preventDefault() {} });
  assert.equal(handle.isOpen(), false);
  assert.equal(overlay.parentNode, null);
  assert.equal(doc.keyListeners.length, 0);
  assert.equal(opener.focused, true);
  assert.equal(doc.activeElement, opener);

  // Reopening restores the note for the same deck key.
  const again = openPresentation(quadResult(), { doc, storage });
  assert.ok(again);
  assert.equal(again.deck.key, deck.key);
  fakeClickAction(again.overlay, 'next');
  assert.match(again.overlay.innerHTML, /Subtract 5, then factor\./);
  again.close();
});

test('overlay playback uses the injected timers and pauses at the end', () => {
  const doc = makeDocument();
  const timers = fakeTimers();
  const handle = openPresentation(quadResult(), { doc, storage: memoryStorage(), timers: timers.timers });
  fakeClickAction(handle.overlay, 'play');
  assert.equal(handle.controller.isPlaying(), true);
  assert.match(handle.overlay.innerHTML, /Pause automatic advance/);
  timers.tick();
  assert.equal(handle.controller.getState().index, 1);
  assert.match(handle.overlay.innerHTML, /Step 1 of 4/);
  for (let i = 0; i < 10; i++) timers.tick();
  assert.equal(handle.controller.getState().index, 5);
  assert.equal(handle.controller.isPlaying(), false);
  assert.match(handle.overlay.innerHTML, /Answer · 6 of 6/);
  assert.match(handle.overlay.innerHTML, /Play automatic advance/);
  fakeClickAction(handle.overlay, 'restart');
  assert.equal(handle.controller.getState().index, 0);
  fakeClickAction(handle.overlay, 'reveal-all');
  assert.equal(handle.controller.getState().index, 5);
  handle.close();
});

test('overlay traps Tab focus inside its controls', () => {
  const doc = makeDocument();
  const handle = openPresentation(quadResult(), { doc, storage: memoryStorage() });
  const first = makeElement('button');
  first.ownerDocument = doc;
  const last = makeElement('button');
  last.ownerDocument = doc;
  handle.overlay.querySelectorAll = () => [first, last];
  doc.activeElement = last;
  let prevented = false;
  doc.dispatchKey({ key: 'Tab', preventDefault() { prevented = true; } });
  assert.equal(prevented, true);
  assert.equal(doc.activeElement, first);
  doc.activeElement = first;
  let back = false;
  doc.dispatchKey({ key: 'Tab', shiftKey: true, preventDefault() { back = true; } });
  assert.equal(back, true);
  assert.equal(doc.activeElement, last);
  handle.close();
});

test('opening a second presentation closes the first', () => {
  const doc = makeDocument();
  const first = openPresentation(quadResult(), { doc, storage: memoryStorage() });
  const second = openPresentation({ steps: ['one'], answer: 'two' }, { doc, storage: memoryStorage() });
  assert.equal(first.isOpen(), false);
  assert.equal(second.isOpen(), true);
  assert.equal(doc.body.children.length, 1);
  second.close();
});

// ---------------------------------------------------------------------------
// Application hook
// ---------------------------------------------------------------------------
test('initPresentationMode opens the last solve result on Alt+P and reports missing results', () => {
  const doc = makeDocument();
  const toasts = [];
  const state = { lastSolveResult: null, uiPrefs: { reduceMotion: true } };
  const mode = initPresentationMode({ doc, state, toast: (message, type) => toasts.push([message, type]), storage: memoryStorage() });
  assert.equal(mode.isOpen(), false);

  assert.equal(mode.open(), null);
  assert.match(toasts.at(-1)[0], /Run a solve first/);

  state.lastSolveResult = quadResult();
  let prevented = false;
  mode.handleKey({ altKey: true, key: 'p', preventDefault() { prevented = true; } });
  assert.equal(prevented, true);
  assert.equal(mode.isOpen(), true);
  assert.match(doc.body.children[0].innerHTML, /Solve equation/);
  assert.equal(doc.body.children[0].getAttribute('data-motion'), 'reduce');

  mode.handleKey({ altKey: true, key: 'p', preventDefault() {} });
  assert.equal(mode.isOpen(), false);

  // Alt+P is ignored while typing, when another modifier is held and while a modal is open.
  assert.equal(mode.handleKey({ altKey: true, key: 'p', target: { tagName: 'INPUT' }, preventDefault() {} }), false);
  assert.equal(mode.handleKey({ altKey: true, ctrlKey: true, key: 'p', preventDefault() {} }), false);
  assert.equal(mode.handleKey({ key: 'p', preventDefault() {} }), false);
  doc.querySelector = selector => (selector === '#modal-backdrop' ? { hidden: false } : null);
  assert.equal(mode.handleKey({ altKey: true, key: 'p', preventDefault() {} }), false);
  doc.querySelector = () => null;
  assert.equal(mode.isOpen(), false);

  mode.open();
  assert.equal(mode.isOpen(), true);
  mode.destroy();
  assert.equal(mode.isOpen(), false);
  assert.equal(doc.keyListeners.length, 0);
});

// ---------------------------------------------------------------------------
// Solve panel integration
// ---------------------------------------------------------------------------
test('solve panel enables Present steps after a result and opens the overlay', async () => {
  const doc = makeDocument();
  globalThis.document = doc;
  try {
    const els = {
      '#solve-run': makeElement('button'),
      '#solve-input': makeElement('input'),
      '#solve-action': makeElement('select'),
      '#solve-variable': makeElement('input'),
      '#solve-extra': makeElement('input'),
      '#solve-extra-wrap': makeElement('div'),
      '#solve-result': makeElement('div'),
      '#solve-insert-result': makeElement('button'),
      '#solve-use-current': makeElement('button'),
      '#solve-present': makeElement('button'),
    };
    els['#solve-action'].value = 'solve_equation';
    els['#solve-variable'].value = 'x';
    els['#solve-insert-result'].disabled = true;
    els['#solve-present'].disabled = true;
    const $ = selector => els[selector] || null;
    const $$ = () => [];
    const state = {
      editor: { getLatex: () => '' },
      lastSolveResult: null,
      serverOnline: false,
      uiPrefs: { reduceMotion: true },
    };
    const toasts = [];
    const fetchImpl = async () => ({
      ok: true,
      status: 200,
      headers: { get: () => 'application/json' },
      text: async () => JSON.stringify({ ok: true, result: fixtures.solve_quadratic.response }),
    });
    const panel = initSolvePanel({ $, $$, state, toast: (message, type) => toasts.push([message, type]), fetchImpl });
    assert.equal(els['#solve-present'].disabled, true);

    els['#solve-input'].value = 'x^2 - 5x + 6 = 0';
    await panel.runSolve();
    assert.equal(els['#solve-result'].dataset.solveState, 'ok');
    assert.equal(els['#solve-present'].disabled, false);

    const handle = panel.present();
    assert.ok(handle);
    assert.equal(handle.isOpen(), true);
    assert.match(handle.overlay.innerHTML, /Solve equation/);
    assert.equal(handle.deck.slides[0].latex, 'x^2 - 5x + 6 = 0');
    assert.match(handle.overlay.innerHTML, /Problem · 1 of 6/);
    assert.equal(handle.overlay.getAttribute('data-motion'), 'reduce');
    handle.close();

    state.lastSolveResult = null;
    assert.equal(panel.present(), null);
    assert.match(toasts.at(-1)[0], /Run a solve first/);

    // A failed solve disables the button again.
    els['#solve-input'].value = 'x^2 + = 0';
    const failFetch = async () => ({
      ok: true,
      status: 200,
      headers: { get: () => 'application/json' },
      text: async () => JSON.stringify({
        ok: false,
        result: fixtures.parse_error_solve.response,
        error: fixtures.parse_error_solve.response.error.message,
        error_code: 'parse_error',
      }),
    });
    const failing = initSolvePanel({ $, $$, state, toast: () => {}, fetchImpl: failFetch });
    await failing.runSolve();
    assert.equal(els['#solve-result'].dataset.solveState, 'error');
    assert.equal(els['#solve-present'].disabled, true);
  } finally {
    delete globalThis.document;
  }
});

/**
 * Teaching / presentation mode for solver results.
 *
 * Turns a normalised solve result (see ``solve-steps.js``) — or any
 * ``{ title, problem, steps, answer }`` record — into a deck of slides and
 * runs it as a step-by-step reveal: one step at a time, optional automatic
 * advance, per-slide annotations that persist in ``localStorage`` and a
 * keyboard-first controller. Rendering reuses the editor's typesetting
 * pipeline so every slide shows real maths, not LaTeX source.
 *
 * No DOM APIs are used here, so the module runs unchanged in browsers and in
 * Node tests; ``ui/presentation-mode.js`` mounts the overlay.
 */
import { escapeHtml, humanizeRule, normalizeStep, renderMathStepHtml } from './solve-steps.js';
import { browserLocalStorage } from './web-storage.js';

export const PRESENTATION_ANNOTATIONS_KEY = 'eqe.present.annotations';
export const PRESENTATION_INTERVAL_MS = 3200;
export const PRESENTATION_MAX_NOTE_LENGTH = 2000;

// ---------------------------------------------------------------------------
// Small helpers
// ---------------------------------------------------------------------------
function clean(value) {
  return String(value ?? '').trim();
}

function firstText(...values) {
  for (const value of values) {
    const text = clean(value);
    if (text) return text;
  }
  return '';
}

/** FNV-1a 32-bit hash rendered as eight lowercase hex digits. */
export function hashString(text) {
  const value = String(text ?? '');
  let hash = 0x811c9dc5;
  for (let i = 0; i < value.length; i++) {
    hash ^= value.charCodeAt(i);
    hash = Math.imul(hash, 0x01000193);
  }
  return (hash >>> 0).toString(16).padStart(8, '0');
}

/** Stable key used to file annotations for one problem. */
export function presentationKey(input = {}) {
  const action = clean(input.action);
  const problem = clean(input.problemLatex ?? input.problem);
  const answer = clean(input.answerLatex ?? input.answer);
  const steps = (Array.isArray(input.steps) ? input.steps : []).map(step => {
    if (typeof step === 'string') return step;
    if (!step || typeof step !== 'object') return '';
    const blocks = (step.blocks || []).map(block => clean(block && block.latex)).join(';');
    return [clean(step.title), blocks, clean(step.detail)].join('|');
  }).join('||');
  return `pres-${hashString([action, problem, answer, steps].join('\n'))}`;
}

/** True when a value is already a deck built by ``buildPresentationDeck``. */
export function isPresentationDeck(value) {
  return !!value && typeof value === 'object'
    && Array.isArray(value.slides) && typeof value.key === 'string' && typeof value.title === 'string';
}

// ---------------------------------------------------------------------------
// Deck construction
// ---------------------------------------------------------------------------
function coerceStep(raw, fallbackIndex) {
  if (raw == null) return null;
  if (typeof raw === 'string') return normalizeStep(raw, fallbackIndex);
  if (typeof raw !== 'object') return null;
  if (Array.isArray(raw.blocks) && typeof raw.title === 'string') {
    const index = Number.isFinite(Number(raw.index)) && Number(raw.index) > 0 ? Math.trunc(Number(raw.index)) : fallbackIndex;
    return {
      index,
      title: clean(raw.title) || `Step ${index}`,
      detail: clean(raw.detail),
      blocks: raw.blocks
        .filter(block => block && clean(block.latex))
        .map(block => ({ kind: clean(block.kind) || 'equation', latex: String(block.latex) })),
    };
  }
  return normalizeStep(raw, fallbackIndex);
}

/**
 * Build a presentation deck from a normalised solve result or a plain
 * ``{ title, problem, steps, answer, summary }`` record. Slides are the
 * problem (when one is known), each step, then the answer (when known).
 */
export function buildPresentationDeck(input, opts = {}) {
  const source = input && typeof input === 'object' ? input : {};
  const raw = source.raw && typeof source.raw === 'object' ? source.raw : {};
  const action = clean(source.action || raw.tool || opts.action);
  const title = clean(opts.title || source.title || source.deckTitle)
    || (action ? humanizeRule(action) : 'Presentation');

  const problemLatex = firstText(
    opts.problem,
    source.problemLatex,
    source.problem,
    source.equationLatex,
    source.equation_latex,
    raw.equation_latex,
    raw.expression_latex,
    raw.equation,
    raw.input,
    raw.expression,
    raw.query,
  );
  const answerLatex = firstText(
    opts.answer,
    source.answerLatex,
    source.answer,
    source.latex,
    source.result_latex,
    raw.result_latex,
    raw.latex,
  );
  const summary = clean(opts.summary ?? source.summary);

  const rawSteps = Array.isArray(source.steps)
    ? source.steps
    : (Array.isArray(raw.steps) ? raw.steps : []);
  const steps = rawSteps
    .map((step, i) => coerceStep(step, i + 1))
    .filter(Boolean)
    .map((step, i) => ({
      index: i + 1,
      title: clean(step.title) || `Step ${i + 1}`,
      detail: clean(step.detail),
      blocks: Array.isArray(step.blocks) ? step.blocks : [],
    }));

  const slides = [];
  if (problemLatex) {
    slides.push({ id: 'problem', kind: 'problem', title: 'Problem', latex: problemLatex, blocks: [], annotation: '' });
  }
  steps.forEach((step, i) => {
    slides.push({
      id: `step-${i + 1}`,
      kind: 'step',
      stepNumber: i + 1,
      title: step.title,
      detail: step.detail,
      blocks: step.blocks,
      latex: '',
      annotation: '',
    });
  });
  if (answerLatex || summary) {
    const solutions = Array.isArray(source.solutionsLatex)
      ? source.solutionsLatex
      : (Array.isArray(raw.solutions_latex) ? raw.solutions_latex : []);
    const extraBlocks = [];
    if (answerLatex && solutions.length > 1 && !solutions.every(solution => answerLatex.includes(String(solution)))) {
      for (const solution of solutions) {
        const text = clean(solution);
        if (text) extraBlocks.push({ kind: 'equation', latex: text });
      }
    }
    slides.push({
      id: 'answer',
      kind: 'answer',
      title: 'Answer',
      latex: answerLatex,
      blocks: extraBlocks,
      summary,
      annotation: '',
    });
  }

  const deck = {
    key: clean(opts.key) || presentationKey({ action, problemLatex, answerLatex, steps }),
    title,
    action,
    problemLatex,
    answerLatex,
    summary,
    steps,
    slides,
    total: slides.length,
    stepCount: steps.length,
    isEmpty: slides.length === 0,
  };
  return deck;
}

// ---------------------------------------------------------------------------
// Progress text and keyboard mapping
// ---------------------------------------------------------------------------
export function presentationProgressText(deck, index) {
  const slides = deck && Array.isArray(deck.slides) ? deck.slides : [];
  const total = slides.length;
  if (!total) return '';
  const numeric = Number.isFinite(Number(index)) ? Math.trunc(Number(index)) : 0;
  const i = Math.max(0, Math.min(total - 1, numeric));
  const slide = slides[i];
  if (!slide) return '';
  if (slide.kind === 'step') {
    const count = deck.stepCount || slides.filter(item => item.kind === 'step').length || 1;
    return `Step ${slide.stepNumber || i + 1} of ${count}`;
  }
  if (slide.kind === 'answer') return `Answer · ${i + 1} of ${total}`;
  if (slide.kind === 'problem') return `Problem · ${i + 1} of ${total}`;
  return `Slide ${i + 1} of ${total}`;
}

const KEY_ACTIONS = Object.freeze({
  ArrowRight: 'next', ArrowDown: 'next', PageDown: 'next', ' ': 'next', Spacebar: 'next', Enter: 'next',
  ArrowLeft: 'previous', ArrowUp: 'previous', PageUp: 'previous', Backspace: 'previous',
  Home: 'first', End: 'last',
  p: 'togglePlay', P: 'togglePlay',
  a: 'toggleAnnotations', A: 'toggleAnnotations',
  f: 'toggleFullscreen', F: 'toggleFullscreen',
  Escape: 'exit', Esc: 'exit',
});

/**
 * Map a keyboard event to a presentation action, or ``null`` when the event
 * should be left alone (modifier combinations, unknown keys, handled events).
 */
export function presentationActionForEvent(event) {
  if (!event || event.defaultPrevented) return null;
  if (event.ctrlKey || event.metaKey || event.altKey) return null;
  const key = String(event.key ?? '');
  return Object.prototype.hasOwnProperty.call(KEY_ACTIONS, key) ? KEY_ACTIONS[key] : null;
}

// ---------------------------------------------------------------------------
// Annotation persistence
// ---------------------------------------------------------------------------
function defaultStorage() {
  return browserLocalStorage();
}

function emptyAnnotationData() {
  return { version: 1, decks: {} };
}

function normalizeAnnotationData(parsed) {
  const out = emptyAnnotationData();
  if (!parsed || typeof parsed !== 'object') return out;
  const decks = parsed.decks && typeof parsed.decks === 'object' ? parsed.decks : {};
  for (const [deckKey, entries] of Object.entries(decks)) {
    const key = clean(deckKey);
    if (!key || !entries || typeof entries !== 'object') continue;
    const cleanEntries = {};
    for (const [slideId, text] of Object.entries(entries)) {
      const id = clean(slideId);
      if (id && typeof text === 'string' && text.trim()) {
        cleanEntries[id] = text.slice(0, PRESENTATION_MAX_NOTE_LENGTH);
      }
    }
    if (Object.keys(cleanEntries).length) out.decks[key] = cleanEntries;
  }
  return out;
}

/**
 * Per-slide annotations stored under one ``localStorage`` key. Storage
 * failures (private mode, quota) fall back to the in-memory copy without
 * throwing, so annotating never breaks a lesson.
 */
export function createAnnotationStore(storage = defaultStorage(), options = {}) {
  const key = clean(options.key) || PRESENTATION_ANNOTATIONS_KEY;
  const target = storage && typeof storage.getItem === 'function' && typeof storage.setItem === 'function' ? storage : null;
  let writeFailed = false;
  let data = read();

  function read() {
    if (!target) return emptyAnnotationData();
    try {
      return normalizeAnnotationData(JSON.parse(target.getItem(key) || 'null'));
    } catch {
      return emptyAnnotationData();
    }
  }

  function persist() {
    if (!target) return false;
    try {
      target.setItem(key, JSON.stringify(data));
      writeFailed = false;
      return true;
    } catch {
      writeFailed = true;
      return false;
    }
  }

  function deckEntries(deckKey, create = false) {
    const id = clean(deckKey);
    if (!id) return null;
    if (!data.decks[id]) {
      if (!create) return null;
      data.decks[id] = {};
    }
    return data.decks[id];
  }

  function get(deckKey, slideId) {
    const entries = deckEntries(deckKey);
    const id = clean(slideId);
    if (!entries || !id) return '';
    return typeof entries[id] === 'string' ? entries[id] : '';
  }

  function remove(deckKey, slideId) {
    const entries = deckEntries(deckKey);
    const id = clean(slideId);
    if (!entries || !id || !(id in entries)) return '';
    delete entries[id];
    if (!Object.keys(entries).length) delete data.decks[clean(deckKey)];
    persist();
    return '';
  }

  function set(deckKey, slideId, text) {
    const id = clean(deckKey);
    const sid = clean(slideId);
    if (!id || !sid) return '';
    const value = String(text ?? '').slice(0, PRESENTATION_MAX_NOTE_LENGTH);
    if (!value.trim()) return remove(deckKey, slideId);
    const entries = deckEntries(id, true);
    entries[sid] = value;
    persist();
    return value;
  }

  function clearDeck(deckKey) {
    const id = clean(deckKey);
    if (!id || !data.decks[id]) return false;
    delete data.decks[id];
    persist();
    return true;
  }

  function entries(deckKey) {
    const current = deckEntries(deckKey);
    return current ? { ...current } : {};
  }

  function count(deckKey) {
    return Object.keys(entries(deckKey)).length;
  }

  function exportDeck(deckKey) {
    return JSON.stringify({ version: 1, deck: clean(deckKey), annotations: entries(deckKey) }, null, 2);
  }

  function importDeck(deckKey, json, opts = {}) {
    let parsed;
    try {
      parsed = typeof json === 'string' ? JSON.parse(json) : json;
    } catch {
      throw new Error('Annotations must be valid JSON.');
    }
    const source = parsed && typeof parsed === 'object' && !Array.isArray(parsed)
      && parsed.annotations && typeof parsed.annotations === 'object' && !Array.isArray(parsed.annotations)
      ? parsed.annotations
      : parsed;
    if (!source || typeof source !== 'object' || Array.isArray(source)) {
      throw new Error('Annotations must be an object of slide notes.');
    }
    const id = clean(deckKey);
    if (!id) throw new Error('A deck key is required.');
    if (opts.replace) delete data.decks[id];
    let changed = 0;
    for (const [slideId, text] of Object.entries(source)) {
      if (typeof text !== 'string') continue;
      const sid = clean(slideId);
      if (!sid || !text.trim()) continue;
      const current = deckEntries(id, true);
      current[sid] = text.slice(0, PRESENTATION_MAX_NOTE_LENGTH);
      changed += 1;
    }
    if (data.decks[id] && !Object.keys(data.decks[id]).length) delete data.decks[id];
    persist();
    return changed;
  }

  function reload() {
    data = read();
    return data;
  }

  function serialize() {
    return JSON.stringify(data);
  }

  return {
    key,
    get, set, remove, clearDeck,
    entries, count, exportDeck, importDeck,
    reload, serialize,
    get writeFailed() { return writeFailed; },
    get persistent() { return !!target; },
  };
}

// ---------------------------------------------------------------------------
// Controller: step-by-step reveal and playback
// ---------------------------------------------------------------------------
function clampIndex(value, total) {
  const numeric = Number.isFinite(Number(value)) ? Math.trunc(Number(value)) : 0;
  return Math.max(0, Math.min(total - 1, numeric));
}

/**
 * Drive one deck: progressive reveal (``index`` is the last revealed slide),
 * manual navigation, optional automatic advance and per-slide annotations.
 * ``options.timers`` accepts ``{ setInterval, clearInterval }`` so playback is
 * deterministic in tests.
 */
export function createPresentationController(deck, options = {}) {
  const slides = deck && Array.isArray(deck.slides) ? deck.slides : [];
  const total = slides.length;
  const annotations = options.annotations || createAnnotationStore(options.storage);
  const intervalMs = Number.isFinite(Number(options.intervalMs)) && Number(options.intervalMs) > 0
    ? Number(options.intervalMs)
    : PRESENTATION_INTERVAL_MS;
  const timers = {
    setInterval: options.timers && options.timers.setInterval ? options.timers.setInterval : setInterval,
    clearInterval: options.timers && options.timers.clearInterval ? options.timers.clearInterval : clearInterval,
  };
  let index = total ? clampIndex(options.startAt ?? 0, total) : 0;
  let playing = false;
  let showAnnotations = options.showAnnotations !== false;
  let timer = null;
  const listeners = new Set();
  if (typeof options.onChange === 'function') listeners.add(options.onChange);

  if (total && deck && typeof deck.key === 'string') {
    for (const slide of slides) {
      const saved = annotations.get(deck.key, slide.id);
      if (saved && !slide.annotation) slide.annotation = saved;
    }
  }

  function getState() {
    const current = slides[index] || null;
    return {
      index,
      total,
      position: total ? index + 1 : 0,
      currentSlideId: current ? current.id : '',
      currentKind: current ? current.kind : '',
      canNext: index < total - 1,
      canPrevious: index > 0,
      playing,
      showAnnotations,
      progressText: presentationProgressText(deck, index),
      progressPercent: total ? Math.round(((index + 1) / total) * 100) : 0,
    };
  }

  function emit(reason) {
    const snapshot = getState();
    for (const listener of [...listeners]) {
      try { listener(snapshot, reason); } catch { /* a listener must not break navigation */ }
    }
    return snapshot;
  }

  function stopTimer() {
    if (timer != null) {
      timers.clearInterval(timer);
      timer = null;
    }
  }

  function startTimer() {
    stopTimer();
    timer = timers.setInterval(() => {
      if (index < total - 1) {
        index += 1;
        if (index >= total - 1) {
          stopTimer();
          playing = false;
          emit('end');
        } else {
          emit('tick');
        }
      } else {
        stopTimer();
        playing = false;
        emit('end');
      }
    }, intervalMs);
  }

  function pause(reason = 'pause') {
    const was = playing || timer != null;
    stopTimer();
    playing = false;
    if (was) emit(reason);
    return was;
  }

  function next() {
    const wasPlaying = playing;
    if (wasPlaying) {
      stopTimer();
      playing = false;
    }
    if (index >= total - 1) return false;
    index += 1;
    emit('next');
    return true;
  }

  function previous() {
    if (playing) pause('manual');
    if (index <= 0) return false;
    index -= 1;
    emit('previous');
    return true;
  }

  function goTo(target) {
    if (!total) return false;
    const nextIndex = clampIndex(target, total);
    if (nextIndex === index) return false;
    if (playing) pause('manual');
    index = nextIndex;
    emit('goTo');
    return true;
  }

  function first() { return goTo(0); }
  function last() { return goTo(total - 1); }
  function reset() { return goTo(0); }

  function play() {
    if (total <= 1) return false;
    if (playing) return true;
    if (index >= total - 1) index = 0;
    playing = true;
    startTimer();
    emit('play');
    return true;
  }

  function togglePlay() {
    if (playing) {
      pause('pause');
      return false;
    }
    return play();
  }

  function setAnnotation(slideId, text) {
    const id = clean(slideId);
    if (!id) return '';
    const slide = slides.find(item => item.id === id);
    const saved = deck && typeof deck.key === 'string' ? annotations.set(deck.key, id, text) : String(text ?? '');
    if (slide) slide.annotation = saved;
    emit('annotation');
    return saved;
  }

  function getAnnotation(slideId) {
    const id = clean(slideId);
    if (!id) return '';
    const slide = slides.find(item => item.id === id);
    if (slide && slide.annotation) return slide.annotation;
    return deck && typeof deck.key === 'string' ? annotations.get(deck.key, id) : '';
  }

  function toggleAnnotations(force) {
    showAnnotations = force === undefined ? !showAnnotations : !!force;
    emit('annotations');
    return showAnnotations;
  }

  function visibleSlides() {
    return slides.slice(0, index + 1);
  }

  function subscribe(fn) {
    if (typeof fn !== 'function') return () => {};
    listeners.add(fn);
    return () => listeners.delete(fn);
  }

  function destroy() {
    stopTimer();
    playing = false;
    listeners.clear();
  }

  return {
    deck,
    slides,
    total,
    next, previous, goTo, first, last, reset,
    revealAll: last,
    play, pause, togglePlay,
    isPlaying: () => playing,
    setAnnotation, getAnnotation,
    toggleAnnotations,
    annotationsVisible: () => showAnnotations,
    visibleSlides,
    progressText: () => presentationProgressText(deck, index),
    getState,
    subscribe,
    destroy,
  };
}

// ---------------------------------------------------------------------------
// HTML rendering
// ---------------------------------------------------------------------------
function renderBlocks(blocks, opts, fontSize) {
  return (blocks || []).map(block => {
    const latex = clean(block && block.latex);
    if (!latex) return '';
    if (block.kind === 'formula' || block.kind === 'expansion') {
      const label = block.kind === 'formula' ? 'Formula' : 'Expansion';
      return `<div class="present-formula"><span class="present-math-label">${label}</span>${renderMathStepHtml(latex, { ...opts, fontSize, variant: block.kind })}</div>`;
    }
    return renderMathStepHtml(latex, { ...opts, fontSize });
  }).join('');
}

/** Render one slide as a section; future slides are simply not rendered. */
export function renderPresentationSlideHtml(slide, opts = {}) {
  if (!slide) return '';
  const isCurrent = !!opts.current;
  const showAnnotations = opts.showAnnotations !== false;
  const kind = slide.kind || 'step';
  const classes = ['present-slide', `present-slide-${kind}`];
  if (isCurrent) classes.push('is-current');
  const attrs = ` class="${classes.join(' ')}" data-slide-id="${escapeHtml(slide.id)}" data-slide-kind="${escapeHtml(kind)}"${isCurrent ? ' aria-current="true"' : ''}`;

  let badge = '';
  let title = slide.title || '';
  let body = '';
  if (kind === 'problem') {
    title = slide.title || 'Problem';
    body = slide.latex ? renderMathStepHtml(slide.latex, { fontSize: opts.problemFontSize ?? 34, variant: 'problem' }) : '';
    if (slide.blocks && slide.blocks.length) body += renderBlocks(slide.blocks, opts, opts.problemFontSize ?? 34);
  } else if (kind === 'answer') {
    title = slide.title || 'Answer';
    if (slide.latex) body += renderMathStepHtml(slide.latex, { fontSize: opts.answerFontSize ?? 38, variant: 'answer' });
    if (slide.blocks && slide.blocks.length) body += renderBlocks(slide.blocks, opts, opts.answerFontSize ?? 38);
    if (slide.summary) body += `<p class="present-summary">${escapeHtml(slide.summary)}</p>`;
  } else {
    badge = `<span class="present-step-badge" aria-hidden="true">${escapeHtml(slide.stepNumber ?? slide.index ?? '')}</span>`;
    body = renderBlocks(slide.blocks, opts, opts.stepFontSize ?? 26);
  }
  const detail = slide.detail ? `<p class="present-detail">${escapeHtml(slide.detail)}</p>` : '';
  const note = showAnnotations
    ? `<div class="present-note" data-present-note="${escapeHtml(slide.id)}"${slide.annotation ? '' : ' hidden'}>${escapeHtml(slide.annotation || '')}</div>`
    : '';
  return `<section${attrs}>
  <div class="present-slide-head">${badge}<h3 class="present-slide-title">${escapeHtml(title)}</h3></div>
  <div class="present-slide-body">${body}${detail}</div>
  ${note}
</section>`;
}

/**
 * Render the complete overlay contents for a deck at a controller state.
 * Only slides up to ``state.index`` are present, so unrevealed steps cannot
 * leak onto the projector or into the accessibility tree.
 */
export function renderPresentationHtml(deck, state = {}, opts = {}) {
  const slides = deck && Array.isArray(deck.slides) ? deck.slides : [];
  const total = slides.length;
  if (!total) {
    return '<div class="present-empty" role="status">Nothing to present yet. Solve an equation or run a calculation with steps, then choose “Present steps”.</div>';
  }
  const rawIndex = Number.isFinite(Number(state.index)) ? Math.trunc(Number(state.index)) : 0;
  const index = Math.max(0, Math.min(total - 1, rawIndex));
  const current = slides[index];
  const progressText = presentationProgressText(deck, index);
  const percent = Math.round(((index + 1) / total) * 100);
  const playing = !!state.playing;
  const showAnnotations = state.showAnnotations !== false;
  const canPrevious = index > 0;
  const canNext = index < total - 1;
  const renderOpts = { ...opts, showAnnotations };
  const slidesHtml = slides.slice(0, index + 1)
    .map((slide, i) => renderPresentationSlideHtml(slide, { ...renderOpts, current: i === index }))
    .join('\n');

  const noteValue = clean(current.annotation);
  const noteLabel = current.kind === 'step'
    ? `Step ${current.stepNumber || index + 1}`
    : (current.kind === 'answer' ? 'the answer' : 'the problem');
  const editorHtml = showAnnotations
    ? `<label class="present-editor"><span class="present-editor-label">Note for ${escapeHtml(noteLabel)}</span><textarea class="present-annotation-input" data-present-annotation="${escapeHtml(current.id)}" maxlength="${PRESENTATION_MAX_NOTE_LENGTH}" rows="2" spellcheck="true" placeholder="Add a note shown with this step…">${escapeHtml(noteValue)}</textarea></label>`
    : '<p class="present-notes-hint">Notes hidden — press <kbd>A</kbd> to show them.</p>';

  return `<div class="present-shell" data-present-shell>
  <header class="present-top">
    <div class="present-heading">
      <span class="present-kicker">Presentation</span>
      <h2 class="present-title" id="present-title">${escapeHtml(deck.title || 'Presentation')}</h2>
    </div>
    <div class="present-top-right">
      <span class="present-status" role="status" aria-live="polite" data-present-status>${escapeHtml(progressText)}</span>
      <button type="button" class="present-btn present-exit" data-present-action="exit" aria-label="Exit presentation (Escape)" aria-keyshortcuts="Escape" title="Exit presentation (Escape)">Exit <kbd>Esc</kbd></button>
    </div>
  </header>
  <div class="present-progress" role="progressbar" aria-label="Presentation progress" aria-valuemin="1" aria-valuemax="${total}" aria-valuenow="${index + 1}" aria-valuetext="${escapeHtml(progressText)}"><div class="present-progress-fill" style="width:${percent}%"></div></div>
  <p class="present-sr">Use the arrow keys or Space to advance, P to play or pause, A to show or hide notes, F for full screen, and Escape to exit.</p>
  <main class="present-stage" data-present-stage>
${slidesHtml}
  </main>
  <footer class="present-controls" data-present-controls>
    <div class="present-nav" role="group" aria-label="Presentation controls">
      <button type="button" class="present-btn" data-present-action="previous" aria-label="Previous step" aria-keyshortcuts="ArrowLeft"${canPrevious ? '' : ' disabled'}>← Back</button>
      <button type="button" class="present-btn primary" data-present-action="next" aria-label="Next step" aria-keyshortcuts="ArrowRight Space"${canNext ? '' : ' disabled'}>Next →</button>
      <button type="button" class="present-btn" data-present-action="play" aria-label="${playing ? 'Pause automatic advance' : 'Play automatic advance'}" aria-pressed="${playing}" aria-keyshortcuts="P">${playing ? '❚❚ Pause' : '▶ Play'}</button>
      <button type="button" class="present-btn" data-present-action="reveal-all" aria-label="Reveal all steps" aria-keyshortcuts="End"${canNext ? '' : ' disabled'}>Show all</button>
      <button type="button" class="present-btn" data-present-action="restart" aria-label="Restart from the first slide" aria-keyshortcuts="Home"${index > 0 ? '' : ' disabled'}>Restart</button>
      <button type="button" class="present-btn" data-present-action="toggle-annotations" aria-label="Show or hide notes" aria-pressed="${showAnnotations}" aria-keyshortcuts="A">Notes ${showAnnotations ? 'on' : 'off'}</button>
      <button type="button" class="present-btn" data-present-action="fullscreen" aria-label="Toggle full screen" aria-keyshortcuts="F">Full screen</button>
    </div>
    ${editorHtml}
  </footer>
</div>`;
}

export default {
  PRESENTATION_ANNOTATIONS_KEY,
  PRESENTATION_INTERVAL_MS,
  PRESENTATION_MAX_NOTE_LENGTH,
  hashString,
  presentationKey,
  isPresentationDeck,
  buildPresentationDeck,
  presentationProgressText,
  presentationActionForEvent,
  createAnnotationStore,
  createPresentationController,
  renderPresentationSlideHtml,
  renderPresentationHtml,
};

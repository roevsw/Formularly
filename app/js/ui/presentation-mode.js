/**
 * Presentation overlay controller.
 *
 * Mounts a full-screen presentation of a solve result (or any deck built by
 * ``core/presentation.js``) over the workspace: step-by-step reveal, play and
 * pause, per-step annotations saved in ``localStorage``, full-screen toggle,
 * focus trapping and keyboard control. The overlay is one DOM node appended
 * to ``document.body`` and removed on close; the page underneath is left
 * untouched.
 */
import {
  buildPresentationDeck,
  createAnnotationStore,
  createPresentationController,
  isPresentationDeck,
  presentationActionForEvent,
  renderPresentationHtml,
} from '../core/presentation.js';

let activePresentation = null;

function defaultDocument() {
  return typeof document !== 'undefined' ? document : null;
}

function isEditableTarget(target) {
  if (!target || typeof target !== 'object') return false;
  const tag = String(target.tagName || '').toUpperCase();
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true;
  return target.isContentEditable === true;
}

function isControlTarget(target) {
  if (!target || typeof target !== 'object') return false;
  const tag = String(target.tagName || '').toUpperCase();
  if (tag === 'BUTTON' || tag === 'A' || tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA') return true;
  return typeof target.getAttribute === 'function' && target.getAttribute('role') === 'button';
}

function focusElement(element) {
  if (element && typeof element.focus === 'function') {
    try { element.focus(); } catch { /* focus can be refused in some hosts */ }
  }
}

/**
 * Open the presentation overlay for a solve result or deck.
 * Returns a handle ``{ deck, controller, overlay, close, isOpen }`` or
 * ``null`` when there is nothing to present or no document is available.
 */
export function openPresentation(input, options = {}) {
  const doc = options.doc || defaultDocument();
  if (!doc || !doc.body || typeof doc.createElement !== 'function') return null;

  const annotations = options.annotations || createAnnotationStore(options.storage);
  const deck = isPresentationDeck(input)
    ? input
    : buildPresentationDeck(input, { annotations, ...options });
  if (!deck || !Array.isArray(deck.slides) || !deck.slides.length) return null;

  if (activePresentation) activePresentation.close();

  for (const slide of deck.slides) {
    const saved = annotations.get(deck.key, slide.id);
    if (saved) slide.annotation = saved;
  }

  const overlay = doc.createElement('div');
  overlay.className = 'present-overlay';
  if (typeof overlay.setAttribute === 'function') {
    overlay.setAttribute('id', 'present-overlay');
    overlay.setAttribute('role', 'dialog');
    overlay.setAttribute('aria-modal', 'true');
    overlay.setAttribute('aria-labelledby', 'present-title');
    overlay.setAttribute('data-present-overlay', '');
    overlay.setAttribute('tabindex', '-1');
    if (options.reducedMotion) overlay.setAttribute('data-motion', 'reduce');
  }

  const opener = doc.activeElement && doc.activeElement !== doc.body ? doc.activeElement : null;
  let closed = false;

  const controller = createPresentationController(deck, {
    annotations,
    intervalMs: options.intervalMs,
    timers: options.timers,
    startAt: options.startAt,
    showAnnotations: options.showAnnotations,
    onChange: (_state, reason) => {
      if (closed) return;
      if (reason === 'annotation') return;
      render({ restoreAction: true });
    },
  });

  function query(selector) {
    return typeof overlay.querySelector === 'function' ? overlay.querySelector(selector) : null;
  }

  function render({ restoreAction = false, focus = false } = {}) {
    if (closed) return;
    const activeEl = restoreAction ? doc.activeElement : null;
    const readAttr = name => (activeEl && typeof activeEl.getAttribute === 'function' ? activeEl.getAttribute(name) : null);
    const active = readAttr('data-present-action');
    const activeNote = readAttr('data-present-annotation');
    overlay.innerHTML = renderPresentationHtml(deck, controller.getState(), {
      reducedMotion: !!options.reducedMotion,
    });
    let target = null;
    if (active) {
      const remembered = query(`[data-present-action="${active}"]`);
      const disabled = remembered && typeof remembered.hasAttribute === 'function' && remembered.hasAttribute('disabled');
      target = remembered && !disabled ? remembered : (query('[data-present-action="exit"]') || overlay);
    } else if (activeNote) {
      target = query(`[data-present-annotation="${activeNote}"]`) || overlay;
    } else if (focus) {
      target = query('[data-present-action="next"]:not([disabled])')
        || query('[data-present-action="exit"]')
        || overlay;
    }
    if (target) focusElement(target);
    try { options.onRender?.(overlay, controller.getState()); } catch { /* observer errors are ignored */ }
  }

  function updateNote(slideId, value) {
    const note = query(`[data-present-note="${slideId}"]`);
    if (!note) return;
    note.textContent = value;
    if ('hidden' in note) note.hidden = !String(value || '').trim();
  }

  function close() {
    if (closed) return;
    closed = true;
    if (typeof doc.removeEventListener === 'function') doc.removeEventListener('keydown', onKeyDown);
    controller.destroy();
    if (typeof overlay.remove === 'function') overlay.remove();
    else if (overlay.parentNode && typeof overlay.parentNode.removeChild === 'function') overlay.parentNode.removeChild(overlay);
    if (doc.fullscreenElement && typeof doc.exitFullscreen === 'function') {
      try { doc.exitFullscreen(); } catch { /* leaving full screen is best effort */ }
    }
    if (activePresentation === handle) activePresentation = null;
    focusElement(opener);
    try { options.onClose?.(); } catch { /* */ }
  }

  function toggleFullscreen() {
    const root = doc.documentElement || doc.body;
    try {
      if (doc.fullscreenElement && typeof doc.exitFullscreen === 'function') doc.exitFullscreen();
      else if (root && typeof root.requestFullscreen === 'function') root.requestFullscreen();
    } catch { /* full screen is optional */ }
  }

  function runAction(action) {
    switch (action) {
      case 'next': controller.next(); break;
      case 'previous': controller.previous(); break;
      case 'first': controller.first(); break;
      case 'last': controller.last(); break;
      case 'reveal-all': controller.revealAll(); break;
      case 'restart': controller.reset(); break;
      case 'play': case 'togglePlay': controller.togglePlay(); break;
      case 'toggle-annotations': case 'toggleAnnotations': controller.toggleAnnotations(); break;
      case 'fullscreen': case 'toggleFullscreen': toggleFullscreen(); break;
      case 'exit': close(); break;
      default: break;
    }
  }

  function onOverlayClick(ev) {
    const target = ev && ev.target;
    const button = target && typeof target.closest === 'function' ? target.closest('[data-present-action]') : null;
    if (!button) return;
    if (typeof ev.preventDefault === 'function') ev.preventDefault();
    runAction(button.getAttribute('data-present-action'));
  }

  function onOverlayInput(ev) {
    const target = ev && ev.target;
    if (!target || typeof target.getAttribute !== 'function') return;
    const slideId = target.getAttribute('data-present-annotation');
    if (!slideId) return;
    const value = String(target.value ?? '');
    controller.setAnnotation(slideId, value);
    updateNote(slideId, value);
  }

  function trapFocus(ev) {
    if (typeof overlay.querySelectorAll !== 'function') return false;
    const focusables = [...overlay.querySelectorAll('button:not(:disabled), textarea:not(:disabled), [tabindex="0"]')];
    if (!focusables.length) return false;
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    const active = doc.activeElement;
    if (ev.shiftKey && (active === first || active === overlay)) {
      if (typeof ev.preventDefault === 'function') ev.preventDefault();
      focusElement(last);
      return true;
    }
    if (!ev.shiftKey && active === last) {
      if (typeof ev.preventDefault === 'function') ev.preventDefault();
      focusElement(first);
      return true;
    }
    return false;
  }

  function onKeyDown(ev) {
    if (closed || !ev) return;
    if (ev.key === 'Tab') {
      trapFocus(ev);
      return;
    }
    const editable = isEditableTarget(ev.target);
    if (editable && ev.key !== 'Escape' && ev.key !== 'Esc') return;
    if (!editable && isControlTarget(ev.target) && (ev.key === ' ' || ev.key === 'Spacebar' || ev.key === 'Enter')) return;
    const action = presentationActionForEvent(ev);
    if (!action) return;
    if (typeof ev.preventDefault === 'function') ev.preventDefault();
    if (action === 'exit') { close(); return; }
    runAction(action);
  }

  overlay.addEventListener('click', onOverlayClick);
  overlay.addEventListener('input', onOverlayInput);
  if (typeof doc.addEventListener === 'function') doc.addEventListener('keydown', onKeyDown);
  doc.body.appendChild(overlay);

  const handle = {
    deck,
    controller,
    overlay,
    annotations,
    next: () => controller.next(),
    previous: () => controller.previous(),
    close,
    isOpen: () => !closed,
  };
  activePresentation = handle;

  render({ focus: true });
  return handle;
}

/**
 * Application hook: opens the presentation for the last solve result on
 * ``Alt+P`` (outside text fields) and exposes ``open``/``close`` to callers.
 */
export function initPresentationMode(deps = {}) {
  const doc = deps.doc || defaultDocument();
  const state = deps.state || {};
  const toast = deps.toast || (() => {});

  const open = (input, options = {}) => {
    const result = input === undefined ? state.lastSolveResult : input;
    if (!result) {
      toast('Run a solve first to present its steps', 'info', 2000);
      return null;
    }
    const handle = openPresentation(result, {
      doc,
      storage: deps.storage,
      annotations: deps.annotations,
      intervalMs: deps.intervalMs,
      timers: deps.timers,
      reducedMotion: !!(state.uiPrefs && state.uiPrefs.reduceMotion),
      ...options,
    });
    if (!handle) toast('Nothing to present yet — solve an equation or run a calculation with steps', 'info', 2400);
    return handle;
  };

  const handleKey = ev => {
    if (!ev || ev.defaultPrevented) return false;
    if (ev.ctrlKey || ev.metaKey || ev.altKey !== true) return false;
    if (String(ev.key || '').toLowerCase() !== 'p') return false;
    if (isEditableTarget(ev.target)) return false;
    const backdrop = typeof doc.querySelector === 'function' ? doc.querySelector('#modal-backdrop') : null;
    if (backdrop && backdrop.hidden === false) return false;
    if (typeof ev.preventDefault === 'function') ev.preventDefault();
    if (activePresentation) activePresentation.close();
    else open();
    return true;
  };

  if (doc && typeof doc.addEventListener === 'function') doc.addEventListener('keydown', handleKey);

  return {
    open,
    close: () => { if (activePresentation) activePresentation.close(); },
    handleKey,
    isOpen: () => !!activePresentation,
    destroy: () => {
      if (doc && typeof doc.removeEventListener === 'function') doc.removeEventListener('keydown', handleKey);
      if (activePresentation) activePresentation.close();
    },
  };
}

export default { openPresentation, initPresentationMode };

/**
 * Minimal DOM implementation for component unit tests.
 * Supports the surface the periodic table and calculator panel components use:
 * element creation, tree mutation, innerHTML parsing, attributes, dataset and
 * classList, text content, event bubbling, focus and simple CSS selectors
 * (tag, #id, .class, [attr], [attr="value"], compound and descendant spaces).
 */
(function installFormularlyDom(global) {

// Some hosts (Node 22+) define read-only globals such as navigator and
// performance; define properties safely so the shim never throws there.
function safeGlobal(name, value) {
  try {
    global[name] = value;
    if (global[name] === value) return;
  } catch (e) { /* fall through to defineProperty */ }
  try {
    Object.defineProperty(global, name, { value, writable: true, configurable: true });
  } catch (e) { /* host refuses to replace the global */ }
}

class ShimEvent {
  constructor(type, init = {}) {
    this.type = type;
    this.bubbles = !!init.bubbles;
    this.cancelable = !!init.cancelable;
    this.detail = init.detail;
    this.key = init.key;
    this.code = init.code;
    this.ctrlKey = !!init.ctrlKey;
    this.metaKey = !!init.metaKey;
    this.altKey = !!init.altKey;
    this.shiftKey = !!init.shiftKey;
    this.defaultPrevented = false;
    this.propagationStopped = false;
    this.target = null;
    this.currentTarget = null;
  }
  preventDefault() { this.defaultPrevented = true; }
  stopPropagation() { this.propagationStopped = true; }
}

function parseSimple(selector) {
  const parts = { tag: null, id: null, classes: [], attrs: [] };
  const re = /([a-zA-Z][\w-]*)|#([\w-]+)|\.([\w-]+)|\[([\w-]+)(?:=(?:"([^"]*)"|'([^']*)'|([^\]]*)))?\]/g;
  let m;
  let consumed = 0;
  while ((m = re.exec(selector))) {
    if (m.index !== consumed) throw new Error(`Unsupported selector: ${selector}`);
    consumed = re.lastIndex;
    if (m[1]) parts.tag = m[1].toUpperCase();
    else if (m[2]) parts.id = m[2];
    else if (m[3]) parts.classes.push(m[3]);
    else if (m[4]) parts.attrs.push([m[4], m[5] ?? m[6] ?? m[7] ?? null]);
  }
  if (consumed !== selector.length) throw new Error(`Unsupported selector: ${selector}`);
  return parts;
}

function matchesSimple(node, parts) {
  if (!node || node.nodeType !== 1) return false;
  if (parts.tag && node.tagName.toUpperCase() !== parts.tag) return false;
  if (parts.id && node.getAttribute('id') !== parts.id) return false;
  for (const cls of parts.classes) {
    if (!node.classList.contains(cls)) return false;
  }
  for (const [key, value] of parts.attrs) {
    if (!node.hasAttribute(key)) return false;
    if (value != null && node.getAttribute(key) !== value) return false;
  }
  return true;
}

function matchesSelector(node, selector) {
  const chain = String(selector).trim().split(/\s+/).map(parseSimple);
  if (!matchesSimple(node, chain[chain.length - 1])) return false;
  let cur = node.parentNode;
  for (let i = chain.length - 2; i >= 0; i--) {
    while (cur && !matchesSimple(cur, chain[i])) cur = cur.parentNode;
    if (!cur) return false;
    cur = cur.parentNode;
  }
  return true;
}

const CAMEL_TO_KEBAB = name => name.replace(/[A-Z]/g, ch => `-${ch.toLowerCase()}`);

const ENTITY_MAP = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: '\u00a0' };

function decodeEntities(text) {
  return String(text).replace(/&(#x[0-9a-f]+|#\d+|[a-z][a-z0-9]+);/gi, (match, body) => {
    if (body[0] === '#') {
      const code = body[1].toLowerCase() === 'x' ? parseInt(body.slice(2), 16) : parseInt(body.slice(1), 10);
      return Number.isFinite(code) ? String.fromCodePoint(code) : match;
    }
    const key = body.toLowerCase();
    return Object.prototype.hasOwnProperty.call(ENTITY_MAP, key) ? ENTITY_MAP[key] : match;
  });
}

function escapeHtmlText(text) {
  return String(text ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

function escapeHtmlAttr(text) {
  return String(text ?? '').replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

const VOID_TAGS = new Set(['AREA', 'BASE', 'BR', 'COL', 'EMBED', 'HR', 'IMG', 'INPUT', 'LINK', 'META', 'PARAM', 'SOURCE', 'TRACK', 'WBR']);

function findTagEnd(src, from) {
  let quote = null;
  for (let i = from; i < src.length; i++) {
    const ch = src[i];
    if (quote) {
      if (ch === quote) quote = null;
    } else if (ch === '"' || ch === "'") {
      quote = ch;
    } else if (ch === '>') {
      return i;
    }
  }
  return -1;
}

function parseAttributes(text, el) {
  let i = 0;
  while (i < text.length) {
    while (i < text.length && /\s/.test(text[i])) i++;
    if (i >= text.length) break;
    let start = i;
    while (i < text.length && !/[\s=/>]/.test(text[i])) i++;
    const name = text.slice(start, i);
    if (!name) { i++; continue; }
    while (i < text.length && /\s/.test(text[i])) i++;
    let value = '';
    if (text[i] === '=') {
      i++;
      while (i < text.length && /\s/.test(text[i])) i++;
      if (text[i] === '"' || text[i] === "'") {
        const quote = text[i++];
        start = i;
        while (i < text.length && text[i] !== quote) i++;
        value = text.slice(start, i);
        if (i < text.length) i++;
      } else {
        start = i;
        while (i < text.length && !/[\s>]/.test(text[i])) i++;
        value = text.slice(start, i);
      }
      value = decodeEntities(value);
    }
    el.setAttribute(name, value);
  }
}

function parseHtml(html, doc) {
  const root = new ShimFragment(doc);
  const stack = [root];
  const src = String(html ?? '');
  let i = 0;
  const appendText = text => {
    if (text) stack[stack.length - 1].appendChild(doc.createTextNode(decodeEntities(text)));
  };
  while (i < src.length) {
    const lt = src.indexOf('<', i);
    if (lt < 0) { appendText(src.slice(i)); break; }
    if (lt > i) appendText(src.slice(i, lt));
    if (src.startsWith('<!--', lt)) {
      const end = src.indexOf('-->', lt + 4);
      i = end < 0 ? src.length : end + 3;
      continue;
    }
    if (src.startsWith('<!', lt) || src.startsWith('<?', lt)) {
      const end = src.indexOf('>', lt + 2);
      i = end < 0 ? src.length : end + 1;
      continue;
    }
    const gt = findTagEnd(src, lt + 1);
    if (gt < 0) { appendText(src.slice(lt)); break; }
    const raw = src.slice(lt + 1, gt);
    i = gt + 1;
    if (raw.startsWith('/')) {
      const name = raw.slice(1).trim().toUpperCase();
      for (let s = stack.length - 1; s >= 1; s--) {
        if (stack[s].tagName === name) { stack.length = s; break; }
      }
      continue;
    }
    const selfClosing = /\/\s*$/.test(raw);
    const body = selfClosing ? raw.replace(/\/\s*$/, '') : raw;
    const match = /^\s*([A-Za-z][\w:-]*)/.exec(body);
    if (!match) continue;
    const tag = match[1];
    const el = doc.createElement(tag);
    parseAttributes(body.slice(match[0].length), el);
    stack[stack.length - 1].appendChild(el);
    const upper = tag.toUpperCase();
    if (upper === 'SCRIPT' || upper === 'STYLE') {
      const close = new RegExp(`</${tag}\\s*>`, 'i');
      const rest = src.slice(i);
      const found = close.exec(rest);
      const text = found ? rest.slice(0, found.index) : rest;
      if (text) el.appendChild(doc.createTextNode(text));
      i = found ? i + found.index + found[0].length : src.length;
    } else if (!selfClosing && !VOID_TAGS.has(upper)) {
      stack.push(el);
    }
  }
  return root.childNodes.slice();
}

function serializeNode(node) {
  if (node.nodeType === 3) return escapeHtmlText(node.textContent);
  if (node.nodeType !== 1) return '';
  const tag = node.tagName.toLowerCase();
  let attrs = '';
  for (const [name, value] of node._attrs) {
    attrs += value === '' && node._booleanAttrs?.has(name) ? ` ${name}` : ` ${name}="${escapeHtmlAttr(value)}"`;
  }
  const inner = node.childNodes.map(serializeNode).join('');
  if (VOID_TAGS.has(node.tagName)) return `<${tag}${attrs}>`;
  return `<${tag}${attrs}>${inner}</${tag}>`;
}

class ShimNode {
  constructor(ownerDocument) {
    this.ownerDocument = ownerDocument;
    this.parentNode = null;
    this.childNodes = [];
    this._listeners = new Map();
  }
  get firstChild() { return this.childNodes[0] || null; }
  appendChild(node) {
    if (!node) return node;
    if (node.nodeType === 11) {
      for (const child of [...node.childNodes]) this.appendChild(child);
      return node;
    }
    if (node.parentNode) node.parentNode.removeChild(node);
    node.parentNode = this;
    this.childNodes.push(node);
    return node;
  }
  insertBefore(node, ref) {
    if (!node) return node;
    if (!ref) return this.appendChild(node);
    if (node.nodeType === 11) {
      for (const child of [...node.childNodes]) this.insertBefore(child, ref);
      return node;
    }
    if (node.parentNode) node.parentNode.removeChild(node);
    const i = this.childNodes.indexOf(ref);
    node.parentNode = this;
    if (i < 0) this.childNodes.push(node); else this.childNodes.splice(i, 0, node);
    return node;
  }
  removeChild(node) {
    const i = this.childNodes.indexOf(node);
    if (i >= 0) this.childNodes.splice(i, 1);
    node.parentNode = null;
    return node;
  }
  remove() {
    if (this.parentNode) this.parentNode.removeChild(this);
  }
  contains(node) {
    let cur = node;
    while (cur) {
      if (cur === this) return true;
      cur = cur.parentNode;
    }
    return false;
  }
  get textContent() {
    return this._text ?? this.childNodes.map(c => c.textContent).join('');
  }
  set textContent(value) {
    this.childNodes = [];
    this._text = String(value ?? '');
  }
  addEventListener(type, fn, options) {
    if (typeof fn !== 'function') return;
    if (options && options.signal) {
      if (options.signal.aborted) return;
      options.signal.addEventListener('abort', () => this.removeEventListener(type, fn), { once: true });
    }
    if (!this._listeners.has(type)) this._listeners.set(type, []);
    this._listeners.get(type).push(fn);
  }
  removeEventListener(type, fn) {
    const list = this._listeners.get(type);
    if (!list) return;
    const index = list.indexOf(fn);
    if (index >= 0) list.splice(index, 1);
  }
  dispatchEvent(event) {
    if (!event) return true;
    if (!event.target) event.target = this;
    let node = this;
    while (node) {
      event.currentTarget = node;
      const list = node._listeners?.get(event.type) || [];
      for (const fn of [...list]) fn.call(node, event);
      if (!event.bubbles || event.propagationStopped) break;
      node = node.parentNode;
    }
    return !event.defaultPrevented;
  }
}

class ShimText extends ShimNode {
  constructor(ownerDocument, text) {
    super(ownerDocument);
    this.nodeType = 3;
    this.textContent = text;
  }
}

class ShimFragment extends ShimNode {
  constructor(ownerDocument) {
    super(ownerDocument);
    this.nodeType = 11;
  }
}

class ShimElement extends ShimNode {
  constructor(ownerDocument, tagName, namespace = null) {
    super(ownerDocument);
    this.nodeType = 1;
    this.tagName = String(tagName).toUpperCase();
    this.namespaceURI = namespace;
    this._attrs = new Map();
    this._booleanAttrs = new Set();
    this._value = '';
    this.selectionStart = 0;
    this.selectionEnd = 0;
    this.style = {};
    this._text = null;
    const el = this;
    this.classList = {
      add(...tokens) {
        const set = new Set(el.className.split(/\s+/).filter(Boolean));
        for (const token of tokens) if (token) set.add(String(token));
        el.className = [...set].join(' ');
      },
      remove(...tokens) {
        const removeSet = new Set(tokens.map(String));
        el.className = el.className.split(/\s+/).filter(token => token && !removeSet.has(token)).join(' ');
      },
      toggle(token, force) {
        const has = this.contains(token);
        const next = force === undefined ? !has : !!force;
        if (next) this.add(token); else this.remove(token);
        return next;
      },
      contains(token) {
        return el.className.split(/\s+/).filter(Boolean).includes(String(token));
      },
      toString() { return el.className; },
    };
    this.dataset = new Proxy({}, {
      get(_, prop) {
        if (typeof prop !== 'string') return undefined;
        const attr = `data-${CAMEL_TO_KEBAB(prop)}`;
        return el.hasAttribute(attr) ? el.getAttribute(attr) : undefined;
      },
      set(_, prop, value) {
        if (typeof prop !== 'string') return true;
        el.setAttribute(`data-${CAMEL_TO_KEBAB(prop)}`, String(value));
        return true;
      },
      has(_, prop) {
        return typeof prop === 'string' && el.hasAttribute(`data-${CAMEL_TO_KEBAB(prop)}`);
      },
      deleteProperty(_, prop) {
        if (typeof prop === 'string') el.removeAttribute(`data-${CAMEL_TO_KEBAB(prop)}`);
        return true;
      },
      ownKeys() {
        return [...el._attrs.keys()].filter(name => name.startsWith('data-')).map(name => name.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase()));
      },
      getOwnPropertyDescriptor(_, prop) {
        if (typeof prop !== 'string') return undefined;
        const attr = `data-${CAMEL_TO_KEBAB(prop)}`;
        if (!el.hasAttribute(attr)) return undefined;
        return { configurable: true, enumerable: true, value: el.getAttribute(attr) };
      },
    });
  }

  get children() { return this.childNodes.filter(n => n.nodeType === 1); }
  get className() { return this._attrs.get('class') || ''; }
  set className(value) { this._attrs.set('class', String(value)); }
  get id() { return this._attrs.get('id') || ''; }
  set id(value) { this._attrs.set('id', String(value)); }
  get hidden() { return this.hasAttribute('hidden'); }
  set hidden(value) { if (value) this.setAttribute('hidden', ''); else this.removeAttribute('hidden'); }
  get disabled() { return this.hasAttribute('disabled'); }
  set disabled(value) { if (value) this.setAttribute('disabled', ''); else this.removeAttribute('disabled'); }
  get type() { return this._attrs.get('type') || (this.tagName === 'INPUT' ? 'text' : ''); }
  set type(value) { this.setAttribute('type', String(value)); }
  get value() { return this._value; }
  set value(v) {
    this._value = String(v ?? '');
    this.selectionStart = this._value.length;
    this.selectionEnd = this._value.length;
  }
  get innerHTML() { return this.childNodes.map(serializeNode).join(''); }
  set innerHTML(html) {
    this.childNodes = [];
    this._text = null;
    for (const child of parseHtml(html, this.ownerDocument)) this.appendChild(child);
  }
  get textContent() {
    if (this._text != null && this.childNodes.length === 0) return this._text;
    return (this._text ?? '') + this.childNodes.map(c => c.textContent).join('');
  }
  set textContent(value) {
    this.childNodes = [];
    this._text = String(value ?? '');
  }

  setAttribute(name, value) {
    const key = String(name);
    const text = String(value ?? '');
    this._attrs.set(key, text);
    if (text === '') this._booleanAttrs.add(key); else this._booleanAttrs.delete(key);
    if (key === 'value') this._value = text;
  }
  getAttribute(name) { return this._attrs.has(name) ? this._attrs.get(name) : null; }
  hasAttribute(name) { return this._attrs.has(name); }
  removeAttribute(name) {
    this._attrs.delete(name);
    this._booleanAttrs.delete(name);
  }

  setSelectionRange(start, end = start) {
    this.selectionStart = Number(start) || 0;
    this.selectionEnd = Number(end) || 0;
  }
  select() { this.setSelectionRange(0, this.value.length); }
  focus() {
    const doc = this.ownerDocument;
    if (doc.activeElement === this) return;
    const prev = doc.activeElement;
    if (prev) prev.dispatchEvent(new ShimEvent('focusout', { bubbles: true }));
    doc.activeElement = this;
    this.dispatchEvent(new ShimEvent('focus', { bubbles: false }));
    this.dispatchEvent(new ShimEvent('focusin', { bubbles: true }));
  }
  blur() {
    if (this.ownerDocument.activeElement === this) this.ownerDocument.activeElement = this.ownerDocument.body;
  }
  scrollIntoView() {}
  matches(selector) { return matchesSelector(this, selector); }
  closest(selector) {
    let cur = this;
    while (cur && cur.nodeType === 1) {
      if (matchesSelector(cur, selector)) return cur;
      cur = cur.parentNode;
    }
    return null;
  }
  querySelectorAll(selector) {
    const out = [];
    const walk = node => {
      for (const child of node.childNodes) {
        if (child.nodeType !== 1) continue;
        if (matchesSelector(child, selector)) out.push(child);
        walk(child);
      }
    };
    walk(this);
    return out;
  }
  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
  getElementById(id) { return this.querySelector(`#${id}`); }
  click() {
    if (this.hasAttribute('disabled')) return;
    this.dispatchEvent(new ShimEvent('click', { bubbles: true, cancelable: true }));
  }
}

function createDocument() {
  const doc = {
    nodeType: 9,
    parentNode: null,
    _listeners: new Map(),
    activeElement: null,
    createElement(tag) { return new ShimElement(doc, tag); },
    createElementNS(ns, tag) { return new ShimElement(doc, tag, ns); },
    createTextNode(text) { return new ShimText(doc, text); },
    createDocumentFragment() { return new ShimFragment(doc); },
    querySelector(selector) { return doc.body.querySelector(selector); },
    getElementById(id) { return doc.body.querySelector(`#${id}`); },
    querySelectorAll(selector) { return doc.body.querySelectorAll(selector); },
    execCommand() { return false; },
    addEventListener(type, fn, options) {
      if (typeof fn !== 'function') return;
      if (options && options.signal) {
        if (options.signal.aborted) return;
        options.signal.addEventListener('abort', () => this.removeEventListener(type, fn), { once: true });
      }
      if (!this._listeners.has(type)) this._listeners.set(type, []);
      this._listeners.get(type).push(fn);
    },
    removeEventListener(type, fn) {
      const list = this._listeners.get(type);
      if (!list) return;
      const index = list.indexOf(fn);
      if (index >= 0) list.splice(index, 1);
    },
    dispatchEvent(event) {
      if (!event) return true;
      if (!event.target) event.target = this;
      event.currentTarget = this;
      const list = this._listeners.get(event.type) || [];
      for (const fn of [...list]) fn.call(this, event);
      return !event.defaultPrevented;
    },
  };
  doc.documentElement = new ShimElement(doc, 'html');
  doc.head = new ShimElement(doc, 'head');
  doc.body = new ShimElement(doc, 'body');
  doc.documentElement.appendChild(doc.head);
  doc.documentElement.appendChild(doc.body);
  doc.documentElement.parentNode = doc;
  doc.activeElement = doc.body;
  doc.defaultView = { document: doc, Event: ShimEvent, CustomEvent: ShimEvent, HTMLInputElement: ShimElement };
  return doc;
}


  // ---- engine environment -------------------------------------------------
  const doc = createDocument();
  safeGlobal('document', doc);
  safeGlobal('window', global);
  safeGlobal('self', global);
  safeGlobal('CustomEvent', ShimEvent);
  safeGlobal('Event', ShimEvent);
  safeGlobal('HTMLElement', ShimElement);
  safeGlobal('HTMLInputElement', ShimElement);
  safeGlobal('Element', ShimElement);
  safeGlobal('Node', ShimNode);
  safeGlobal('Text', ShimText);
  safeGlobal('DocumentFragment', ShimFragment);
  safeGlobal('navigator', {
    userAgent: 'FormularlyEngine/1.0',
    language: 'en',
    languages: ['en'],
    platform: 'quickjs',
    onLine: false,
    hardwareConcurrency: 1,
  });
  safeGlobal('location', {
    href: 'formularly://engine/',
    protocol: 'formularly:',
    host: 'engine',
    hostname: 'engine',
    pathname: '/',
    search: '',
    hash: '',
    origin: 'formularly://engine',
  });
  safeGlobal('performance', { now: () => Date.now() });

  // Timers run from a deterministic queue drained after the bundle loads.
  let timerSeq = 1;
  const timers = new Map();
  const microtasks = [];
  global.setTimeout = (fn, delay = 0, ...args) => {
    const id = timerSeq++;
    timers.set(id, { fn, delay: Number(delay) || 0, args });
    return id;
  };
  global.clearTimeout = id => { timers.delete(id); };
  global.setInterval = (fn, delay = 0, ...args) => global.setTimeout(fn, delay, ...args);
  global.clearInterval = id => { timers.delete(id); };
  global.queueMicrotask = fn => { microtasks.push(fn); };
  global.requestAnimationFrame = fn => global.setTimeout(() => fn(Date.now()), 16);
  global.cancelAnimationFrame = id => { timers.delete(id); };
  global.__formularly_drain_timers__ = (maxRounds = 16) => {
    let rounds = 0;
    while (rounds++ < maxRounds) {
      let ran = false;
      while (microtasks.length) {
        const callback = microtasks.shift();
        ran = true;
        try { callback(); } catch (e) { logMessage('error', e && e.message ? e.message : String(e)); }
      }
      const due = [...timers.entries()].filter(([, t]) => t.delay <= 0).sort((a, b) => a[0] - b[0]);
      if (!due.length) break;
      for (const [id, timer] of due) {
        timers.delete(id);
        ran = true;
        try { timer.fn(...timer.args); } catch (e) { logMessage('error', e && e.message ? e.message : String(e)); }
      }
      if (!ran) break;
    }
    return rounds;
  };

  // Storage backed by a Map so preference modules load and persist in-process.
  const createStorage = () => {
    const store = new Map();
    return {
      get length() { return store.size; },
      key(index) { return [...store.keys()][index] ?? null; },
      getItem(key) { return store.has(String(key)) ? store.get(String(key)) : null; },
      setItem(key, value) { store.set(String(key), String(value)); },
      removeItem(key) { store.delete(String(key)); },
      clear() { store.clear(); },
    };
  };
  safeGlobal('localStorage', createStorage());
  safeGlobal('sessionStorage', createStorage());

  // Console keeps a bounded log that the host can inspect.
  const logs = [];
  const logMessage = (level, message) => {
    logs.push({ level, message: String(message) });
    if (logs.length > 200) logs.shift();
    if (typeof global.__formularly_log__ === 'function') {
      try { global.__formularly_log__(level, String(message)); } catch (e) { /* host hook must not break evaluation */ }
    }
  };
  global.__formularly_logs__ = logs;
  safeGlobal('console', {
    log: (...a) => logMessage('log', a.join(' ')),
    info: (...a) => logMessage('info', a.join(' ')),
    warn: (...a) => logMessage('warn', a.join(' ')),
    error: (...a) => logMessage('error', a.join(' ')),
    debug: (...a) => logMessage('debug', a.join(' ')),
  });

  // Base64 helpers for binary payloads.
  const B64 = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/';
  if (typeof global.btoa !== 'function') {
    global.btoa = input => {
      const s = String(input);
      let out = '';
      for (let i = 0; i < s.length; i += 3) {
        const a = s.charCodeAt(i) & 0xff;
        const b = i + 1 < s.length ? s.charCodeAt(i + 1) & 0xff : 0;
        const c = i + 2 < s.length ? s.charCodeAt(i + 2) & 0xff : 0;
        out += B64[a >> 2] + B64[((a & 3) << 4) | (b >> 4)];
        out += i + 1 < s.length ? B64[((b & 15) << 2) | (c >> 6)] : '=';
        out += i + 2 < s.length ? B64[c & 63] : '=';
      }
      return out;
    };
  }
  if (typeof global.atob !== 'function') {
    global.atob = input => {
      const s = String(input).replace(/[^A-Za-z0-9+/=]/g, '');
      let out = '';
      for (let i = 0; i < s.length; i += 4) {
        const n = (B64.indexOf(s[i]) << 18) | (B64.indexOf(s[i + 1]) << 12) | ((B64.indexOf(s[i + 2]) & 63) << 6) | (B64.indexOf(s[i + 3]) & 63);
        out += String.fromCharCode((n >> 16) & 0xff);
        if (s[i + 2] !== '=') out += String.fromCharCode((n >> 8) & 0xff);
        if (s[i + 3] !== '=') out += String.fromCharCode(n & 0xff);
      }
      return out;
    };
  }

  // UTF-8 text codecs (QuickJS does not ship them by default).
  if (typeof global.TextEncoder !== 'function') {
    global.TextEncoder = class TextEncoder {
      get encoding() { return 'utf-8'; }
      encode(text = '') {
        const s = String(text);
        const bytes = [];
        for (let i = 0; i < s.length; i++) {
          let cp = s.codePointAt(i);
          if (cp > 0xffff) i++;
          if (cp < 0x80) bytes.push(cp);
          else if (cp < 0x800) bytes.push(0xc0 | (cp >> 6), 0x80 | (cp & 63));
          else if (cp < 0x10000) bytes.push(0xe0 | (cp >> 12), 0x80 | ((cp >> 6) & 63), 0x80 | (cp & 63));
          else bytes.push(0xf0 | (cp >> 18), 0x80 | ((cp >> 12) & 63), 0x80 | ((cp >> 6) & 63), 0x80 | (cp & 63));
        }
        return Uint8Array.from(bytes);
      }
    };
  }
  if (typeof global.TextDecoder !== 'function') {
    global.TextDecoder = class TextDecoder {
      get encoding() { return 'utf-8'; }
      decode(input) {
        if (input == null) return '';
        const bytes = input instanceof Uint8Array ? input : Uint8Array.from(input);
        let out = '';
        for (let i = 0; i < bytes.length;) {
          const b = bytes[i++];
          if (b < 0x80) out += String.fromCharCode(b);
          else if (b < 0xe0) out += String.fromCharCode(((b & 31) << 6) | (bytes[i++] & 63));
          else if (b < 0xf0) out += String.fromCharCode(((b & 15) << 12) | ((bytes[i++] & 63) << 6) | (bytes[i++] & 63));
          else {
            const cp = ((b & 7) << 18) | ((bytes[i++] & 63) << 12) | ((bytes[i++] & 63) << 6) | (bytes[i++] & 63);
            out += String.fromCodePoint(cp);
          }
        }
        return out;
      }
    };
  }

  const installDom = () => {
    const fresh = createDocument();
    safeGlobal('document', fresh);
    safeGlobal('CustomEvent', ShimEvent);
    safeGlobal('Event', ShimEvent);
    return fresh;
  };

  global.__formularly_dom__ = {
    createDocument,
    parseHtml,
    matchesSelector,
    ShimEvent,
    ShimNode,
    ShimElement,
    ShimText,
    ShimFragment,
    installDom,
  };
})(typeof globalThis !== 'undefined' ? globalThis : this);

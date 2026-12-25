/**
 * Isolated execution environments for sandboxed plugins.
 *
 * The bootstrap below is serialized and evaluated inside a dedicated worker
 * (or inside a sandboxed, opaque-origin iframe when workers are unavailable).
 * It deliberately keeps every capability inside the isolate behind either a
 * postMessage channel or a closure variable so the plugin code cannot reach the
 * editor page directly.
 */

export function createIsolateScript() {
  return `(${isolateBootstrap.toString()})();`;
}

export function isolateBootstrap() {
  const HOST_CHANNEL = 'eqe-plugin-host';
  const ISOLATE_CHANNEL = 'eqe-plugin-isolate';
  const inIframe = typeof window !== 'undefined' && typeof window.parent !== 'undefined' && window.parent !== window;
  const isNode = typeof process !== 'undefined' && !!(process.versions && process.versions.node);

  const post = (message) => {
    if (inIframe) window.parent.postMessage(message, '*');
    else self.postMessage(message);
  };
  const subscribe = (handler) => {
    const listener = (event) => {
      const data = event && event.data;
      if (data && data.__eqePlugin === HOST_CHANNEL) handler(data);
    };
    if (inIframe) window.addEventListener('message', listener);
    else self.addEventListener('message', listener);
  };

  const nativeFetch = typeof fetch === 'function' ? fetch.bind(globalThis) : null;
  let networkOrigins = null;
  let baseUrl = typeof location !== 'undefined' ? location.href : '';
  let granted = new Set();
  let docSnapshot = null;
  let latexSnapshot = null;
  let plugin = null;
  let nextCallId = 1;
  const pending = new Map();
  const registeredPlugins = [];

  const PERMISSION_BY_METHOD = {
    toast: 'notifications',
    insertLatex: 'document:write',
    insertTemplate: 'document:write',
    registerTemplate: 'templates',
    registerSymbol: 'symbols',
    getDoc: 'document:read',
    getLatex: 'document:read',
    translate: 'render',
    render: 'render',
    'storage.get': 'storage',
    'storage.set': 'storage',
    'storage.removeItem': 'storage',
    'storage.keys': 'storage',
    'storage.clear': 'storage',
  };

  function requirePermission(method) {
    const permission = PERMISSION_BY_METHOD[method];
    if (permission && !granted.has(permission)) {
      const error = new Error('Permission denied: ' + permission);
      error.code = 'E_PERMISSION';
      throw error;
    }
  }

  function rpc(method, args) {
    try {
      requirePermission(method);
    } catch (error) {
      return Promise.reject(error);
    }
    return new Promise((resolve, reject) => {
      const id = nextCallId++;
      pending.set(id, { resolve, reject });
      post({ __eqePlugin: ISOLATE_CHANNEL, type: 'call', id, method, args });
    });
  }

  function lockGlobal(name, value) {
    try {
      Object.defineProperty(globalThis, name, { value, writable: false, configurable: false });
    } catch {
      try { globalThis[name] = value; } catch { /* immutable global */ }
    }
  }

  function deniedApi(name) {
    return function denied() {
      throw new Error(name + ' is not available in the plugin sandbox');
    };
  }

  function sandboxFetch(input, init) {
    if (!networkOrigins || !networkOrigins.size) {
      return Promise.reject(new Error('Network access is blocked for sandboxed plugins'));
    }
    const rawUrl = typeof input === 'string' ? input : (input && input.url) || String(input);
    let target;
    try {
      target = new URL(rawUrl, baseUrl);
    } catch {
      return Promise.reject(new Error('Invalid network URL: ' + rawUrl));
    }
    if (!networkOrigins.has(target.origin)) {
      return Promise.reject(new Error('Network access is not allowed for ' + target.origin));
    }
    if (!nativeFetch) return Promise.reject(new Error('Network access is not available'));
    return nativeFetch(input, init);
  }

  // Remove or neuter everything that can reach the network or other threads
  // before any plugin code runs. A granted network permission only re-enables
  // fetch for the origins listed in the manifest.
  lockGlobal('fetch', sandboxFetch);
  for (const name of ['XMLHttpRequest', 'WebSocket', 'EventSource', 'RTCPeerConnection', 'SharedWorker', 'Worker']) {
    lockGlobal(name, deniedApi(name));
  }
  lockGlobal('importScripts', deniedApi('importScripts'));
  lockGlobal('indexedDB', undefined);
  lockGlobal('caches', undefined);
  // Web storage is page-scoped. Workers do not expose it in browsers, but
  // recent Node versions define sessionStorage (and a lazy localStorage) on the
  // global object, so block both explicitly before plugin code runs.
  lockGlobal('localStorage', undefined);
  lockGlobal('sessionStorage', undefined);
  try {
    if (typeof navigator !== 'undefined' && 'sendBeacon' in navigator) {
      Object.defineProperty(navigator, 'sendBeacon', { value: deniedApi('sendBeacon'), configurable: true });
    }
  } catch { /* navigator is read-only in some engines */ }
  if (isNode) {
    // Remove everything that can reach modules, processes or files. Node's
    // built-in fetch (undici) reads Buffer, global and the immediate timers
    // while a request is in flight; keep those locked to their native values
    // so permitted network requests work on every Node release.
    for (const name of ['process', 'require', 'module', 'exports', '__dirname', '__filename']) {
      try { delete globalThis[name]; } catch { /* ignore */ }
    }
    for (const name of ['Buffer', 'global', 'setImmediate', 'clearImmediate']) {
      if (name in globalThis) lockGlobal(name, globalThis[name]);
    }
  }
  if (typeof window === 'undefined') {
    try { Object.defineProperty(globalThis, 'window', { value: globalThis, configurable: true }); } catch { /* ignore */ }
  }

  globalThis.EquationEditor = {
    api: null,
    plugins: registeredPlugins,
    registerPlugin(candidate) {
      if (candidate && typeof candidate === 'object') registeredPlugins.push(candidate);
      return candidate;
    },
  };

  function resolveSpecifier(specifier) {
    if (/^(?:[a-z][a-z0-9+.-]*:|\/\/)/i.test(specifier)) return specifier;
    if (specifier.startsWith('.') || specifier.startsWith('/')) {
      try { return new URL(specifier, baseUrl).href; } catch { return specifier; }
    }
    return specifier;
  }

  function rewriteImports(source) {
    return source
      .replace(/(\bfrom\s*)(['"])([^'"]+)\2/g, (m, prefix, quote, spec) => `${prefix}${quote}${resolveSpecifier(spec)}${quote}`)
      .replace(/(\bimport\s*)(['"])([^'"]+)\2/g, (m, prefix, quote, spec) => `${prefix}${quote}${resolveSpecifier(spec)}${quote}`)
      .replace(/(\bimport\s*\(\s*)(['"])([^'"]+)\2(\s*\))/g, (m, prefix, quote, spec, suffix) => `${prefix}${quote}${resolveSpecifier(spec)}${quote}${suffix}`);
  }

  function toBase64(text) {
    const bytes = new TextEncoder().encode(text);
    let binary = '';
    for (let i = 0; i < bytes.length; i += 0x8000) {
      binary += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    }
    return btoa(binary);
  }

  function jsonClone(value) {
    return JSON.parse(JSON.stringify(value));
  }

  function makeApi() {
    const api = {
      version: '1',
      toast(message, type, ms) { return rpc('toast', [String(message ?? ''), type || 'info', ms]); },
      insertLatex(source) { return rpc('insertLatex', [String(source ?? '')]); },
      insertTemplate(spec) { return rpc('insertTemplate', [spec]); },
      registerTemplate(spec) { return rpc('registerTemplate', [spec]); },
      registerSymbol(symbol) { return rpc('registerSymbol', [symbol]); },
      getDoc() { return rpc('getDoc', []); },
      getLatex() { return rpc('getLatex', []); },
      translate(format, doc) { return rpc('translate', [String(format ?? ''), doc]); },
      render(doc) { return rpc('render', [doc]); },
      storage: {
        getItem(key) { return rpc('storage.get', [String(key ?? '')]); },
        setItem(key, value) { return rpc('storage.set', [String(key ?? ''), value]); },
        removeItem(key) { return rpc('storage.removeItem', [String(key ?? '')]); },
        keys() { return rpc('storage.keys', []); },
        clear() { return rpc('storage.clear', []); },
      },
    };
    Object.defineProperty(api, 'doc', {
      enumerable: true,
      get() { requirePermission('getDoc'); return docSnapshot; },
    });
    Object.defineProperty(api, 'latex', {
      enumerable: true,
      get() { requirePermission('getLatex'); return latexSnapshot; },
    });
    return api;
  }

  function serialiseTemplate(raw, warnings) {
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
      warnings.push('Skipped a template that is not an object');
      return null;
    }
    const out = {};
    for (const key of ['id', 'name', 'category', 'categoryName', 'description', 'icon', 'latex', 'template']) {
      if (typeof raw[key] === 'string') out[key] = raw[key];
    }
    if (Number.isInteger(raw.slots)) out.slots = raw.slots;
    if (raw.props !== undefined) {
      try { out.props = jsonClone(raw.props); } catch { warnings.push(`Template ${out.id || '?'} has props that cannot be serialised`); }
    }
    if (raw.ast !== undefined) {
      try { out.ast = jsonClone(raw.ast); } catch { warnings.push(`Template ${out.id || '?'} has an AST that cannot be serialised`); }
    }
    if (!out.id || !out.name) {
      warnings.push('Skipped a template without id or name');
      return null;
    }
    if (out.latex || out.template || out.ast) return out;
    if (typeof raw.build === 'function') {
      try {
        const built = raw.build();
        if (built) { out.ast = jsonClone(built); return out; }
        warnings.push(`Template ${out.id} builder returned nothing`);
        return null;
      } catch (error) {
        warnings.push(`Template ${out.id} builder failed: ${error && error.message ? error.message : error}`);
        return null;
      }
    }
    warnings.push(`Template ${out.id} has neither latex nor build()`);
    return null;
  }

  function serialiseSymbol(raw, warnings) {
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
      warnings.push('Skipped a symbol that is not an object');
      return null;
    }
    const out = {};
    for (const key of ['char', 'name', 'codePoint', 'block', 'category', 'description']) {
      if (typeof raw[key] === 'string') out[key] = raw[key];
    }
    if (Array.isArray(raw.latex)) out.latex = raw.latex.filter((entry) => typeof entry === 'string');
    if (Array.isArray(raw.tags)) out.tags = raw.tags.filter((entry) => typeof entry === 'string');
    if (!out.char) {
      warnings.push('Skipped a symbol without char');
      return null;
    }
    if (!out.name) out.name = out.char;
    return out;
  }

  async function runInstall() {
    const api = makeApi();
    globalThis.EquationEditor.api = api;
    if (typeof plugin.install === 'function') await plugin.install(api);
    const warnings = [];
    const templates = [];
    const symbols = [];
    for (const raw of Array.isArray(plugin.templates) ? plugin.templates : []) {
      const serialised = serialiseTemplate(raw, warnings);
      if (serialised) templates.push(serialised);
    }
    for (const raw of Array.isArray(plugin.symbols) ? plugin.symbols : []) {
      const serialised = serialiseSymbol(raw, warnings);
      if (serialised) symbols.push(serialised);
    }
    post({ __eqePlugin: ISOLATE_CHANNEL, type: 'ready', payload: { templates, symbols, warnings } });
  }

  async function loadPlugin(message) {
    baseUrl = message.baseUrl || baseUrl;
    const source = String(message.source || '');
    const rewritten = rewriteImports(source);
    let moduleUrl;
    if (isNode) {
      moduleUrl = 'data:text/javascript;base64,' + toBase64(rewritten);
    } else {
      if (typeof Blob === 'undefined' || typeof URL === 'undefined' || typeof URL.createObjectURL !== 'function') {
        throw new Error('Module loading is not available in this sandbox');
      }
      moduleUrl = URL.createObjectURL(new Blob([rewritten], { type: 'text/javascript' }));
    }
    let moduleNamespace;
    try {
      moduleNamespace = await import(moduleUrl);
    } finally {
      if (!isNode && moduleUrl.startsWith('blob:')) {
        try { URL.revokeObjectURL(moduleUrl); } catch { /* ignore */ }
      }
    }
    const candidate = (moduleNamespace && (moduleNamespace.default || moduleNamespace.plugin)) || registeredPlugins[0];
    if (!candidate || typeof candidate !== 'object') {
      throw new Error('Plugin module does not export a plugin object');
    }
    plugin = candidate;
    post({ __eqePlugin: ISOLATE_CHANNEL, type: 'manifest', manifest: candidate.manifest || null });
  }

  function reportError(error) {
    post({
      __eqePlugin: ISOLATE_CHANNEL,
      type: 'error',
      message: error && error.message ? error.message : String(error),
      stack: error && error.stack ? error.stack : undefined,
    });
  }

  subscribe((message) => {
    if (message.type === 'response') {
      const entry = pending.get(message.id);
      if (!entry) return;
      pending.delete(message.id);
      if (message.ok) entry.resolve(message.value);
      else {
        const error = new Error((message.error && message.error.message) || 'Plugin API call failed');
        if (message.error && message.error.code) error.code = message.error.code;
        entry.reject(error);
      }
    } else if (message.type === 'load') {
      loadPlugin(message).catch(reportError);
    } else if (message.type === 'init') {
      granted = new Set(Array.isArray(message.permissions) ? message.permissions : []);
      docSnapshot = message.snapshot ? message.snapshot.doc : null;
      latexSnapshot = message.snapshot ? message.snapshot.latex : null;
      if (Array.isArray(message.networkOrigins) && message.networkOrigins.length) {
        networkOrigins = new Set(message.networkOrigins);
      }
      if (!plugin) {
        reportError(new Error('Plugin was initialised before it was loaded'));
        return;
      }
      runInstall().catch(reportError);
    } else if (message.type === 'deny') {
      for (const entry of pending.values()) entry.reject(new Error('Plugin load was cancelled'));
      pending.clear();
    }
  });
}

export function createWorkerIsolate() {
  const script = createIsolateScript();
  if (typeof Worker !== 'function' || typeof Blob !== 'function' || typeof URL === 'undefined' || typeof URL.createObjectURL !== 'function') {
    throw new Error('Web workers are not available');
  }
  const blobUrl = URL.createObjectURL(new Blob([script], { type: 'text/javascript' }));
  let worker;
  try {
    worker = new Worker(blobUrl, { name: 'eqe-plugin-sandbox' });
  } catch (error) {
    URL.revokeObjectURL(blobUrl);
    throw error;
  }
  const listeners = [];
  let terminated = false;
  const emit = (message) => {
    for (const listener of listeners.slice()) {
      try { listener(message); } catch (error) { console.error('Plugin sandbox listener failed', error); }
    }
  };
  worker.addEventListener('message', (event) => emit(event.data));
  worker.addEventListener('error', (event) => {
    emit({ __eqePlugin: 'eqe-plugin-isolate', type: 'error', message: (event && event.message) || 'Plugin worker failed' });
  });
  return {
    post(message) { if (!terminated) worker.postMessage(message); },
    onMessage(listener) { listeners.push(listener); },
    terminate() {
      if (terminated) return;
      terminated = true;
      try { worker.terminate(); } finally { try { URL.revokeObjectURL(blobUrl); } catch { /* ignore */ } }
    },
  };
}

export function createIframeIsolate(doc = typeof document !== 'undefined' ? document : null) {
  if (!doc || !doc.body) throw new Error('An iframe sandbox needs a document');
  const iframe = doc.createElement('iframe');
  iframe.setAttribute('sandbox', 'allow-scripts');
  iframe.setAttribute('aria-hidden', 'true');
  iframe.setAttribute('tabindex', '-1');
  iframe.style.cssText = 'position:absolute;width:0;height:0;border:0;visibility:hidden';
  const script = createIsolateScript().replace(/<\/script/gi, '<\\/script');
  iframe.srcdoc = `<!doctype html><meta charset="utf-8"><script>${script}<\/script>`;
  const listeners = [];
  let terminated = false;
  const view = doc.defaultView || globalThis;
  const onMessage = (event) => {
    if (event.source !== iframe.contentWindow) return;
    const data = event.data;
    if (!data || data.__eqePlugin !== 'eqe-plugin-isolate') return;
    for (const listener of listeners.slice()) {
      try { listener(data); } catch (error) { console.error('Plugin sandbox listener failed', error); }
    }
  };
  view.addEventListener('message', onMessage);
  let loadedResolve;
  const loaded = new Promise((resolve) => { loadedResolve = resolve; });
  iframe.addEventListener('load', () => loadedResolve());
  doc.body.appendChild(iframe);
  return {
    post(message) {
      if (terminated) return;
      loaded.then(() => { if (!terminated) iframe.contentWindow.postMessage(message, '*'); });
    },
    onMessage(listener) { listeners.push(listener); },
    terminate() {
      if (terminated) return;
      terminated = true;
      view.removeEventListener('message', onMessage);
      iframe.remove();
    },
  };
}

export function createBrowserIsolate(options = {}) {
  if (options.preferIframe) return createIframeIsolate(options.document);
  try {
    return createWorkerIsolate();
  } catch (workerError) {
    if (typeof document !== 'undefined') return createIframeIsolate(options.document || document);
    throw workerError;
  }
}

/**
 * Web storage access helpers.
 *
 * Browsers expose localStorage on the window; dedicated workers and sandboxed
 * plugin isolates do not. Some Node releases define an experimental
 * localStorage global whose accessor prints an ExperimentalWarning (and
 * returns undefined unless --localstorage-file was configured), so the engine
 * reads storage through window.localStorage and never touches that bare
 * global. Every accessor returns null when storage is missing or blocked.
 */

function isUsableStore(store) {
  return !!(store
    && typeof store.getItem === 'function'
    && typeof store.setItem === 'function');
}

/**
 * Return `window[name]` when it behaves like a Web Storage object, else null.
 */
export function browserStorage(name = 'localStorage', scope = typeof globalThis !== 'undefined' ? globalThis : null) {
  if (!scope) return null;
  try {
    const win = scope.window;
    if (!win) return null;
    const store = win[name];
    return isUsableStore(store) ? store : null;
  } catch {
    /* storage can be blocked in private, sandboxed or opaque contexts */
    return null;
  }
}

export function browserLocalStorage(scope) {
  return browserStorage('localStorage', scope);
}

export function browserSessionStorage(scope) {
  return browserStorage('sessionStorage', scope);
}

export default { browserStorage, browserLocalStorage, browserSessionStorage };

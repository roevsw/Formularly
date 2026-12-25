/**
 * Theme helpers for Formularly.
 *
 * The interface has four colour states: light, dark, high-contrast light and
 * high-contrast dark, selected through data-theme / data-contrast attributes
 * on <html>. This module reads the active tokens, supplies render options for
 * theme-aware equation previews and exposes WCAG contrast helpers used by
 * runtime checks.
 */

export const THEMES = Object.freeze(['light', 'dark']);

/** Semantic colour tokens defined by theme-contrast.css. */
export const THEME_TOKENS = Object.freeze([
  '--bg', '--bg-soft', '--surface', '--surface-2', '--surface-3',
  '--border', '--border-strong', '--border-control',
  '--text', '--text-2', '--muted', '--faint',
  '--primary', '--primary-strong', '--primary-soft', '--on-primary',
  '--focus-color', '--focus-ring',
  '--accent', '--accent-ink', '--accent-soft',
  '--teal', '--teal-ink', '--teal-soft',
  '--green', '--green-ink', '--green-soft',
  '--amber', '--amber-ink', '--amber-soft',
  '--red', '--red-ink', '--red-soft',
  '--pink', '--pink-ink', '--pink-soft',
  '--math-color', '--selection',
  '--calc-key-bg', '--calc-key-fg', '--calc-key-border', '--calc-key-muted',
  '--calc-display-bg', '--calc-display-fg',
  '--calc-accent-bg', '--calc-accent-fg',
  '--calc-danger-bg', '--calc-danger-fg',
  '--calc-ok-bg', '--calc-ok-fg',
]);

export const THEME_EVENT = 'formularly:themechange';

/** Fallback maths ink per theme state (used when CSS is not available). */
const MATH_INK_FALLBACK = Object.freeze({
  light: '#111827',
  dark: '#f1f5f9',
  'high-light': '#000000',
  'high-dark': '#ffffff',
});

/**
 * Return the active theme state of the document root.
 * @param {Element} [root]
 * @returns {'light'|'dark'|'high-light'|'high-dark'}
 */
export function themeState(root = document.documentElement) {
  const theme = root?.dataset?.theme === 'dark' ? 'dark' : 'light';
  const high = root?.dataset?.contrast === 'high';
  return high ? `high-${theme}` : theme;
}

/**
 * Read a single computed custom property from the root element.
 * @param {string} name Custom property name including the leading "--".
 * @param {Element} [root]
 * @returns {string}
 */
export function readToken(name, root = document.documentElement) {
  if (typeof getComputedStyle !== 'function' || !root) return '';
  return getComputedStyle(root).getPropertyValue(name).trim();
}

/**
 * Read all documented theme tokens as a plain object.
 * @param {Element} [root]
 * @returns {Record<string, string>}
 */
export function readThemeTokens(root = document.documentElement) {
  const out = {};
  for (const name of THEME_TOKENS) out[name] = readToken(name, root);
  return out;
}

/**
 * Concrete maths ink colour for the active theme.
 * @param {Element} [root]
 * @returns {string} Hex or rgb() colour string.
 */
export function currentMathColor(root = document.documentElement) {
  const value = readToken('--math-color', root);
  if (value) {
    const parsed = parseCssColor(value);
    return parsed ? formatColor(parsed) : value;
  }
  return MATH_INK_FALLBACK[themeState(root)] || MATH_INK_FALLBACK.light;
}

/**
 * Render options for equations shown in the interface. Passing "currentColor"
 * lets an inline SVG follow theme changes immediately; the container supplies
 * the colour through the --math-color token (see theme-contrast.css).
 * @param {object} [extra]
 * @returns {object}
 */
export function previewRenderOptions(extra = {}) {
  return { ...extra, color: 'currentColor' };
}

/**
 * Apply a theme state to the root element and notify listeners.
 * @param {{theme?: 'light'|'dark', contrast?: boolean}} options
 * @param {Element} [root]
 * @returns {'light'|'dark'|'high-light'|'high-dark'}
 */
export function applyTheme({ theme, contrast } = {}, root = document.documentElement) {
  if (!root) return 'light';
  if (theme === 'dark' || theme === 'light') root.dataset.theme = theme;
  if (contrast === true) root.dataset.contrast = 'high';
  else if (contrast === false) delete root.dataset.contrast;
  const state = themeState(root);
  if (typeof root.dispatchEvent === 'function' && typeof CustomEvent === 'function') {
    root.dispatchEvent(new CustomEvent(THEME_EVENT, { detail: { state, theme: root.dataset.theme || 'light', contrast: root.dataset.contrast === 'high' } }));
  }
  return state;
}

/**
 * Observe theme attribute changes on the root element.
 * @param {(state: string, root: Element) => void} listener
 * @param {Element} [root]
 * @returns {() => void} Unsubscribe function.
 */
export function onThemeChange(listener, root = document.documentElement) {
  if (!root || typeof MutationObserver !== 'function') return () => {};
  const notify = () => listener(themeState(root), root);
  const observer = new MutationObserver(notify);
  observer.observe(root, { attributes: true, attributeFilter: ['data-theme', 'data-contrast'] });
  root.addEventListener(THEME_EVENT, notify);
  return () => {
    observer.disconnect();
    root.removeEventListener(THEME_EVENT, notify);
  };
}

/* ------------------------------------------------------------------------- */
/* Colour utilities                                                          */
/* ------------------------------------------------------------------------- */

function clamp(value, min, max) {
  return Math.min(max, Math.max(min, value));
}

function parseComponent(token) {
  const text = String(token).trim();
  if (text.endsWith('%')) return (parseFloat(text) / 100) * 255;
  return parseFloat(text);
}

function parseAlpha(token) {
  if (token == null) return 1;
  const text = String(token).trim();
  if (text.endsWith('%')) return clamp(parseFloat(text) / 100, 0, 1);
  return clamp(parseFloat(text), 0, 1);
}

/**
 * Parse a CSS colour (hex, rgb/rgba, hsl/hsla, transparent, common names).
 * @param {string} input
 * @returns {{r: number, g: number, b: number, a: number} | null}
 */
export function parseCssColor(input) {
  if (typeof input !== 'string') return null;
  const text = input.trim().toLowerCase();
  if (!text) return null;
  if (text === 'transparent') return { r: 0, g: 0, b: 0, a: 0 };
  if (text === 'white') return { r: 255, g: 255, b: 255, a: 1 };
  if (text === 'black') return { r: 0, g: 0, b: 0, a: 1 };
  if (text === 'red') return { r: 255, g: 0, b: 0, a: 1 };
  if (text.startsWith('#')) {
    let h = text.slice(1);
    if (h.length === 3 || h.length === 4) h = [...h].map(c => c + c).join('');
    if (h.length === 6) h += 'ff';
    if (h.length !== 8 || !/^[0-9a-f]{8}$/.test(h)) return null;
    return {
      r: parseInt(h.slice(0, 2), 16),
      g: parseInt(h.slice(2, 4), 16),
      b: parseInt(h.slice(4, 6), 16),
      a: parseInt(h.slice(6, 8), 16) / 255,
    };
  }
  const m = /^rgba?\(([^)]+)\)$/.exec(text);
  if (m) {
    const body = m[1].trim();
    if (body.includes(',')) {
      const parts = body.split(',').map(s => s.trim());
      if (parts.length < 3) return null;
      return {
        r: clamp(parseComponent(parts[0]), 0, 255),
        g: clamp(parseComponent(parts[1]), 0, 255),
        b: clamp(parseComponent(parts[2]), 0, 255),
        a: parseAlpha(parts[3]),
      };
    }
    let alpha = 1;
    let core = body;
    if (body.includes('/')) {
      const [left, right] = body.split('/');
      core = left;
      alpha = parseAlpha(right);
    }
    const parts = core.trim().split(/\s+/);
    if (parts.length !== 3) return null;
    return {
      r: clamp(parseComponent(parts[0]), 0, 255),
      g: clamp(parseComponent(parts[1]), 0, 255),
      b: clamp(parseComponent(parts[2]), 0, 255),
      a: alpha,
    };
  }
  const hsl = /^hsla?\(([^)]+)\)$/.exec(text);
  if (hsl) {
    const parts = hsl[1].replace(/\//g, ' ').replace(/,/g, ' ').trim().split(/\s+/);
    if (parts.length < 3) return null;
    const h = ((parseFloat(parts[0]) % 360) + 360) % 360;
    const s = parseComponent(parts[1]) / 255;
    const l = parseComponent(parts[2]) / 255;
    const a = parseAlpha(parts[3]);
    const c = (1 - Math.abs(2 * l - 1)) * s;
    const x = c * (1 - Math.abs(((h / 60) % 2) - 1));
    const m0 = l - c / 2;
    let rgb;
    if (h < 60) rgb = [c, x, 0];
    else if (h < 120) rgb = [x, c, 0];
    else if (h < 180) rgb = [0, c, x];
    else if (h < 240) rgb = [0, x, c];
    else if (h < 300) rgb = [x, 0, c];
    else rgb = [c, 0, x];
    return {
      r: clamp((rgb[0] + m0) * 255, 0, 255),
      g: clamp((rgb[1] + m0) * 255, 0, 255),
      b: clamp((rgb[2] + m0) * 255, 0, 255),
      a,
    };
  }
  return null;
}

/** Format a colour object as a hex or rgba() string. */
export function formatColor(color) {
  if (!color) return '';
  const r = Math.round(clamp(color.r, 0, 255));
  const g = Math.round(clamp(color.g, 0, 255));
  const b = Math.round(clamp(color.b, 0, 255));
  const a = clamp(color.a ?? 1, 0, 1);
  if (a >= 0.999) {
    const hex = n => n.toString(16).padStart(2, '0');
    return `#${hex(r)}${hex(g)}${hex(b)}`;
  }
  return `rgba(${r}, ${g}, ${b}, ${a.toFixed(3).replace(/0+$/, '').replace(/\.$/, '')})`;
}

/** Composite a foreground colour over an opaque background colour. */
export function compositeOver(fg, bg) {
  const alpha = (fg?.a ?? 1) + (bg?.a ?? 1) * (1 - (fg?.a ?? 1));
  if (alpha <= 0) return { r: 0, g: 0, b: 0, a: 0 };
  const mix = (f, b) => (f * (fg?.a ?? 1) + b * (bg?.a ?? 1) * (1 - (fg?.a ?? 1))) / alpha;
  return {
    r: mix(fg?.r ?? 0, bg?.r ?? 0),
    g: mix(fg?.g ?? 0, bg?.g ?? 0),
    b: mix(fg?.b ?? 0, bg?.b ?? 0),
    a: alpha,
  };
}

/** WCAG 2.1 relative luminance of an sRGB colour. */
export function relativeLuminance(color) {
  if (!color) return 0;
  const channel = v => {
    const s = clamp(v, 0, 255) / 255;
    return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * channel(color.r) + 0.7152 * channel(color.g) + 0.0722 * channel(color.b);
}

/** WCAG 2.1 contrast ratio between two colours (0..21). */
export function contrastRatio(fg, bg) {
  if (!fg || !bg) return 0;
  const solidFg = (fg.a ?? 1) < 1 ? compositeOver(fg, bg) : fg;
  const l1 = relativeLuminance(solidFg);
  const l2 = relativeLuminance(bg);
  const hi = Math.max(l1, l2);
  const lo = Math.min(l1, l2);
  return (hi + 0.05) / (lo + 0.05);
}

/** Effective opaque background behind an element, walking its ancestors. */
export function effectiveBackground(element) {
  if (!element || typeof getComputedStyle !== 'function') return { r: 255, g: 255, b: 255, a: 1 };
  const layers = [];
  let node = element;
  while (node && node.nodeType === 1) {
    const parsed = parseCssColor(getComputedStyle(node).backgroundColor);
    if (parsed && parsed.a > 0) {
      layers.push(parsed);
      if (parsed.a >= 0.999) break;
    }
    node = node.parentElement;
  }
  let base = { r: 255, g: 255, b: 255, a: 1 };
  for (let i = layers.length - 1; i >= 0; i -= 1) base = compositeOver(layers[i], base);
  return base;
}

/** Extract colour stops from a computed gradient value. */
export function gradientStops(backgroundImage) {
  if (!backgroundImage || backgroundImage === 'none' || !/gradient\(/.test(backgroundImage)) return [];
  const stops = [];
  const re = /(rgba?\([^)]*\)|hsla?\([^)]*\)|#[0-9a-f]{3,8})/gi;
  let match;
  while ((match = re.exec(backgroundImage))) {
    const parsed = parseCssColor(match[1]);
    if (parsed) stops.push(parsed);
  }
  return stops;
}

/**
 * Measure one element's text contrast against its effective background.
 * Gradient backgrounds are checked against every colour stop and the lowest
 * ratio is reported.
 * @param {Element} element
 * @returns {{fg: string, bg: string, ratio: number, required: number, passes: boolean, large: boolean}}
 */
export function auditElement(element) {
  const style = getComputedStyle(element);
  const fg = parseCssColor(style.color) || { r: 0, g: 0, b: 0, a: 1 };
  const base = effectiveBackground(element);
  const stops = [];
  let node = element;
  while (node && node.nodeType === 1) {
    const nodeStyle = getComputedStyle(node);
    stops.push(...gradientStops(nodeStyle.backgroundImage));
    if (parseCssColor(nodeStyle.backgroundColor)?.a >= 0.999) break;
    node = node.parentElement;
  }
  const candidates = stops.length
    ? stops.map(stop => (stop.a < 1 ? compositeOver(stop, base) : stop))
    : [base];
  const size = parseFloat(style.fontSize) || 16;
  const weight = parseInt(style.fontWeight, 10) || 400;
  const large = size >= 24 || (size >= 18.66 && weight >= 700);
  const required = large ? 3 : 4.5;
  let ratio = Infinity;
  let worstBg = base;
  for (const bg of candidates) {
    const r = contrastRatio(fg, bg);
    if (r < ratio) {
      ratio = r;
      worstBg = bg;
    }
  }
  return { fg: formatColor(fg), bg: formatColor(worstBg), ratio, required, passes: ratio >= required, large };
}

export default {
  THEMES,
  THEME_TOKENS,
  THEME_EVENT,
  themeState,
  readToken,
  readThemeTokens,
  currentMathColor,
  previewRenderOptions,
  applyTheme,
  onThemeChange,
  parseCssColor,
  formatColor,
  compositeOver,
  relativeLuminance,
  contrastRatio,
  effectiveBackground,
  gradientStops,
  auditElement,
};

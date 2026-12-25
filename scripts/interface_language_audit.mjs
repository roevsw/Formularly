#!/usr/bin/env node
/**
 * Interface-language policy audit for Formularly.
 *
 * Formularly's interface ships in US English only; the decision and the
 * reasons are recorded in docs/INTERFACE-LANGUAGE.md. This script checks that
 * policy against the application sources and measures the English text
 * corpus so the decision and any future localisation rest on real numbers.
 *
 * Checks:
 *  - the application page declares lang="en" and no other page language;
 *  - no interface-language control, preference key or storage key exists in
 *    app/, and no translation catalogue ships with the application;
 *  - browser locale APIs are used only for system date/time/number formatting,
 *    name sorting and the spoken-input language of voice recognition;
 *  - counts candidate user-visible English strings in the HTML and JavaScript
 *    sources and the symbol, template and equation data files.
 *
 * Usage:
 *   node scripts/interface_language_audit.mjs [--root DIR] [--json]
 */
import fs from 'node:fs';
import path from 'node:path';
import process from 'node:process';
import { fileURLToPath } from 'node:url';

const SCRIPT_DIR = path.dirname(fileURLToPath(import.meta.url));
export const ROOT = path.resolve(SCRIPT_DIR, '..');

const LANGUAGE_LABEL = /\b(interface|menu|display|ui|application)\s+language\b/gi;
const LANGUAGE_IDENTIFIER = /\b(?:(?:interface|ui|menu|display|application|app|pref)[-_]?(?:lang(?:uage)?|locale)|language[-_]?select|lang[-_]?select|locale[-_]?switch|language[-_]?switch)\b/gi;
const LANGUAGE_CONTROL_TAG = /<(select|input|option|button|label)\b[^>]*>/gi;
const LANGUAGE_LABEL_ELEMENT = /<(label|button|option)\b([^>]*)>([\s\S]*?)<\/\1>/gi;
const INTERACTIVE_NEAR = /<(?:select|input|option|button)\b|role\s*=\s*["']combobox["']|createElement\(\s*["']select["']|\.appendChild\(|addEventListener\(|localStorage\.setItem|uiPrefs/;
const LOCALE_API = /\bnavigator\.language\b|\btoLocale(?:Date|Time)?String\b|\blocaleCompare\b|\bIntl\.\w+/g;
const HTML_LANG = /<html\b[^>]*>/gi;
const CATALOGUE_DIRS = new Set(['locale', 'locales', 'i18n', 'l10n', 'lang', 'langs', 'translation', 'translations']);
const CATALOGUE_EXT = /\.(po|pot|mo|xliff|xlf|arb|ftl)$/i;
const CATALOGUE_FILE = /^(?:messages|translation|translations|strings|locale)\.(?:json|js|mjs)$/i;

const PROSE_WORDS = /\b(the|a|an|and|or|of|to|in|on|for|with|from|by|as|is|are|was|were|be|been|being|this|that|these|those|it|its|you|your|we|our|they|their|not|no|yes|all|any|each|every|more|less|than|then|when|if|else|only|also|can|cannot|will|would|should|could|may|might|must|do|does|did|done|has|have|had|show|hide|open|save|close|cancel|apply|reset|insert|delete|remove|add|edit|new|copy|cut|paste|select|choose|set|use|using|used|click|press|type|enter|drag|drop|enable|disable|on|off|format|style|size|colour|color|equation|symbol|template|toolbar|keyboard|shortcut|window|file|image|settings|preferences|error|failed|please|try|again|here|there|what|which|how|why|where|who)\b/i;

/**
 * Return the string literals and template-literal text segments of a
 * JavaScript source, ignoring comments and regular-expression literals.
 */
export function scanJsStrings(src) {
  const out = [];
  const n = src.length;
  const isId = (c) => /[A-Za-z0-9_$]/.test(c);
  function skipRegex(i) {
    let inClass = false;
    i += 1;
    while (i < n) {
      const c = src[i];
      if (c === '\\') { i += 2; continue; }
      if (c === '[') inClass = true;
      else if (c === ']') inClass = false;
      else if (c === '/' && !inClass) {
        i += 1;
        while (i < n && /[a-z]/i.test(src[i])) i += 1;
        return i;
      } else if (c === '\n') return i;
      i += 1;
    }
    return i;
  }
  function scanTemplate(i) {
    let buf = '';
    while (i < n) {
      const c = src[i];
      if (c === '\\') {
        const e = src[i + 1];
        const map = { n: '\n', t: '\t', r: '\r' };
        buf += map[e] ?? e ?? '';
        i += 2;
        continue;
      }
      if (c === '`') {
        if (buf) out.push(buf);
        return i + 1;
      }
      if (c === '$' && src[i + 1] === '{') {
        if (buf) { out.push(buf); buf = ''; }
        i = scanCode(i + 2, true);
        continue;
      }
      buf += c;
      i += 1;
    }
    if (buf) out.push(buf);
    return i;
  }
  function scanString(i, quote) {
    let buf = '';
    i += 1;
    while (i < n) {
      const c = src[i];
      if (c === '\\') {
        const e = src[i + 1];
        const map = { n: '\n', t: '\t', r: '\r', b: '\b', f: '\f', v: '\v', '0': '\0' };
        buf += map[e] ?? e ?? '';
        i += 2;
        continue;
      }
      if (c === quote) {
        if (buf) out.push(buf);
        return i + 1;
      }
      if (c === '\n' && quote !== '`') return i + 1;
      buf += c;
      i += 1;
    }
    if (buf) out.push(buf);
    return i;
  }
  function scanCode(i, stopAtBrace) {
    let depth = 0;
    let prev = '';
    while (i < n) {
      const c = src[i];
      const d = src[i + 1];
      if (/\s/.test(c)) { i += 1; continue; }
      if (c === '/' && d === '/') { while (i < n && src[i] !== '\n') i += 1; continue; }
      if (c === '/' && d === '*') {
        i += 2;
        while (i < n && !(src[i] === '*' && src[i + 1] === '/')) i += 1;
        i += 2;
        continue;
      }
      if (stopAtBrace && c === '}' && depth === 0) return i + 1;
      if (c === '{') { depth += 1; prev = '{'; i += 1; continue; }
      if (c === '}') { if (depth > 0) depth -= 1; prev = '}'; i += 1; continue; }
      if (c === "'" || c === '"') { i = scanString(i, c); prev = 'str'; continue; }
      if (c === '`') { i = scanTemplate(i + 1); prev = 'str'; continue; }
      if (c === '/') {
        const regexAllowed = !(prev && (isId(prev[prev.length - 1]) || prev === ')' || prev === ']' || prev === 'str'));
        if (regexAllowed) { i = skipRegex(i); prev = 'regex'; continue; }
        prev = '/';
        i += 1;
        continue;
      }
      if (isId(c)) {
        let j = i;
        while (j < n && isId(src[j])) j += 1;
        prev = src.slice(i, j);
        i = j;
        continue;
      }
      prev = c;
      i += 1;
    }
    return i;
  }
  scanCode(0, false);
  return out;
}

/**
 * Score a candidate user-visible string: returns its word count when it
 * looks like English interface prose, otherwise 0. The check is deliberately
 * conservative so class names, selectors, paths and LaTeX are left out.
 */
export function proseScore(value) {
  const t = String(value).replace(/\s+/g, ' ').trim();
  if (t.length < 2 || t.length > 500) return 0;
  if (!/[A-Za-z]{2,}/.test(t)) return 0;
  if (!/\s/.test(t)) return 0;
  if (/^[./#[]/.test(t)) return 0;
  if (/https?:\/\//.test(t)) return 0;
  const words = t.match(/[A-Za-z][A-Za-z'’-]*/g) || [];
  if (words.length < 2) return 0;
  const hasStop = PROSE_WORDS.test(t);
  const hasSentencePunct = /[.!?:]$/.test(t);
  if (!hasStop && !hasSentencePunct && words.length < 4) return 0;
  if (/[{};]\s*$/.test(t) && !hasStop) return 0;
  if (/\\[a-zA-Z]+/.test(t) && !hasStop) return 0;
  if (/^[a-z0-9_.-]+(\s+[a-z0-9_./-]+)+$/.test(t) && /[._/]/.test(t)) return 0;
  if (/^(aria|data|role|class|id|for)=/.test(t)) return 0;
  if (/^[A-Z_]+$/.test(t)) return 0;
  const letters = (t.match(/[A-Za-z]/g) || []).length;
  if (letters < 4) return 0;
  const clean = (t.match(/[A-Za-z0-9\s.,!?;:'"()\-–—%/+×−·]/g) || []).length;
  if (clean / t.length < 0.7) return 0;
  return words.length;
}

function listFiles(dir, predicate, out = []) {
  if (!fs.existsSync(dir)) return out;
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) listFiles(full, predicate, out);
    else if (predicate(full)) out.push(full);
  }
  return out;
}

function linesWithMatches(src, regex) {
  const out = [];
  const lines = src.split('\n');
  for (let i = 0; i < lines.length; i += 1) {
    regex.lastIndex = 0;
    let m;
    while ((m = regex.exec(lines[i]))) {
      out.push({ line: i + 1, match: m[0], text: lines[i].trim().slice(0, 200) });
    }
  }
  return out;
}

function wordCount(value) {
  return (String(value).match(/[A-Za-z][A-Za-z'’-]*/g) || []).length;
}

function collectDataStrings(root) {
  const dataDir = path.join(root, 'app', 'data');
  const result = {
    files: 0,
    distinctStrings: 0,
    words: 0,
    byKind: {},
  };
  const addKind = (kind, values) => {
    const distinct = new Set();
    let words = 0;
    for (const value of values) {
      const text = String(value ?? '').trim();
      if (!text || !/[A-Za-z]/.test(text)) continue;
      if (distinct.has(text)) continue;
      distinct.add(text);
      words += wordCount(text);
    }
    result.byKind[kind] = { strings: distinct.size, words };
    result.distinctStrings += distinct.size;
    result.words += words;
  };
  const readJson = (name) => {
    const full = path.join(dataDir, name);
    if (!fs.existsSync(full)) return null;
    result.files += 1;
    try { return JSON.parse(fs.readFileSync(full, 'utf8')); } catch { return null; }
  };
  const symbols = readJson('symbols.json');
  if (symbols && Array.isArray(symbols.symbols)) {
    addKind('symbols.name', symbols.symbols.map((s) => s.name));
    addKind('symbols.description', symbols.symbols.map((s) => s.description));
    addKind('symbols.block', symbols.symbols.map((s) => s.block));
    addKind('symbols.tags', symbols.symbols.flatMap((s) => Array.isArray(s.tags) ? s.tags : []));
  }
  const templates = readJson('templates.json');
  if (templates && Array.isArray(templates.categories)) {
    addKind('templates.category', templates.categories.map((c) => c.name));
    addKind('templates.name', templates.categories.flatMap((c) => (c.templates || c.items || []).map((t) => t.name)));
  }
  const equations = readJson('equations.json');
  if (equations && Array.isArray(equations.equations)) {
    addKind('equations.title', equations.equations.map((e) => e.title));
    addKind('equations.description', equations.equations.map((e) => e.description));
    addKind('equations.category', equations.equations.map((e) => e.category));
    addKind('equations.tags', equations.equations.flatMap((e) => Array.isArray(e.tags) ? e.tags : []));
  }
  const elements = readJson('periodic-table-elements.json');
  if (elements) {
    const names = [];
    const walk = (node) => {
      if (Array.isArray(node)) { for (const v of node) walk(v); return; }
      if (!node || typeof node !== 'object') return;
      for (const [key, value] of Object.entries(node)) {
        if (key === 'name' && typeof value === 'string') names.push(value);
        else walk(value);
      }
    };
    walk(elements);
    addKind('elements.name', names);
  }
  return result;
}

/**
 * Audit the repository at `root` (default: this checkout).
 */
export function auditInterfaceLanguage(root = ROOT) {
  const base = path.resolve(root);
  const appDir = path.join(base, 'app');
  const htmlFiles = listFiles(appDir, (f) => /\.html$/i.test(f));
  const jsFiles = listFiles(appDir, (f) => /\.(js|mjs)$/i.test(f));
  const problems = [];
  const rel = (file) => path.relative(base, file).split(path.sep).join('/');

  // Page language declaration.
  const indexFile = path.join(appDir, 'index.html');
  const indexHtml = fs.existsSync(indexFile) ? fs.readFileSync(indexFile, 'utf8') : '';
  const htmlLangTags = [];
  for (const file of htmlFiles) {
    const src = fs.readFileSync(file, 'utf8');
    HTML_LANG.lastIndex = 0;
    let m;
    while ((m = HTML_LANG.exec(src))) {
      const tag = m[0];
      const lang = tag.match(/\blang\s*=\s*["']([^"']*)["']/i);
      const dir = tag.match(/\bdir\s*=\s*["']([^"']*)["']/i);
      htmlLangTags.push({ file: rel(file), lang: lang ? lang[1] : '', dir: dir ? dir[1] : '' });
    }
  }
  const pageTag = htmlLangTags.find((tag) => tag.file === 'app/index.html');
  const pageLang = pageTag ? pageTag.lang : '';
  if (pageLang !== 'en') problems.push(`app/index.html must declare lang="en" (found ${JSON.stringify(pageLang)})`);
  if (pageTag && pageTag.dir && pageTag.dir.toLowerCase() === 'rtl') problems.push('app/index.html must not be right-to-left');
  for (const tag of htmlLangTags) {
    if (tag.lang && tag.lang.toLowerCase() !== 'en') problems.push(`${tag.file}: HTML lang=${JSON.stringify(tag.lang)} conflicts with the English-only interface`);
  }

  // Translation catalogues.
  const catalogues = [];
  for (const file of listFiles(appDir, () => true)) {
    const relative = rel(file);
    const segments = relative.split('/').map((s) => s.toLowerCase());
    const name = segments[segments.length - 1];
    if (segments.slice(0, -1).some((s) => CATALOGUE_DIRS.has(s))
        || CATALOGUE_EXT.test(name)
        || CATALOGUE_FILE.test(name)) {
      catalogues.push(relative);
    }
  }

  // Interface-language controls, identifiers and saved keys.
  const languageLabels = [];
  const languageControls = [];
  const languageIdentifiers = [];
  const languageStorageKeys = [];
  const forbiddenStorageKey = /lang|locale/i;
  for (const file of [...htmlFiles, ...jsFiles]) {
    const src = fs.readFileSync(file, 'utf8');
    LANGUAGE_LABEL.lastIndex = 0;
    let lm;
    while ((lm = LANGUAGE_LABEL.exec(src))) {
      const line = src.slice(0, lm.index).split('\n').length;
      const context = src.slice(Math.max(0, lm.index - 240), lm.index + 240);
      const interactive = INTERACTIVE_NEAR.test(context);
      languageLabels.push({ file: rel(file), line, match: lm[0], interactive, text: context.replace(/\s+/g, ' ').trim().slice(0, 200) });
    }
    // Interactive controls that name or switch the interface language.
    LANGUAGE_CONTROL_TAG.lastIndex = 0;
    let tm;
    while ((tm = LANGUAGE_CONTROL_TAG.exec(src))) {
      const tag = tm[0];
      LANGUAGE_IDENTIFIER.lastIndex = 0;
      LANGUAGE_LABEL.lastIndex = 0;
      if (LANGUAGE_IDENTIFIER.test(tag) || LANGUAGE_LABEL.test(tag)) {
        languageControls.push({ file: rel(file), line: src.slice(0, tm.index).split('\n').length, match: tag.trim().slice(0, 120) });
      }
    }
    LANGUAGE_LABEL_ELEMENT.lastIndex = 0;
    let em;
    while ((em = LANGUAGE_LABEL_ELEMENT.exec(src))) {
      const tagName = em[1].toLowerCase();
      const attrs = em[2];
      const inner = em[3].replace(/<[^>]+>/g, ' ');
      LANGUAGE_LABEL.lastIndex = 0;
      if (!LANGUAGE_LABEL.test(inner)) continue;
      const after = src.slice(em.index + em[0].length, em.index + em[0].length + 240);
      const linked = /\bfor\s*=/.test(attrs) || /^\s*<(?:select|input|textarea)\b/i.test(after);
      if (tagName !== 'label' || linked) {
        languageControls.push({ file: rel(file), line: src.slice(0, em.index).split('\n').length, match: inner.replace(/\s+/g, ' ').trim().slice(0, 120) });
      }
    }
    for (const hit of linesWithMatches(src, LANGUAGE_IDENTIFIER)) languageIdentifiers.push({ file: rel(file), ...hit });
    const storageKeyRe = /\b(?:getItem|setItem|removeItem)\(\s*['"`]([^'"`]+)['"`]/g;
    let m;
    while ((m = storageKeyRe.exec(src))) {
      if (forbiddenStorageKey.test(m[1])) languageStorageKeys.push({ file: rel(file), key: m[1] });
    }
  }
  const uiPrefKeys = new Set();
  for (const file of jsFiles) {
    const src = fs.readFileSync(file, 'utf8');
    const re = /\buiPrefs(?:\?)?\.([A-Za-z_$][\w$]*)/g;
    let m;
    while ((m = re.exec(src))) uiPrefKeys.add(m[1]);
  }
  const languagePrefKeys = [...uiPrefKeys].filter((key) => /lang|locale/i.test(key)).sort();
  if (languageControls.length) problems.push(`interface-language control present in the application (${languageControls[0].file}:${languageControls[0].line})`);
  if (languageIdentifiers.length) problems.push(`interface-language switch identifier present (${languageIdentifiers[0].file}:${languageIdentifiers[0].line})`);
  if (languagePrefKeys.length) problems.push(`uiPrefs exposes language/locale keys: ${languagePrefKeys.join(', ')}`);
  if (languageStorageKeys.length) problems.push(`storage key mentions language/locale: ${languageStorageKeys[0].key}`);

  // Locale-sensitive browser APIs.
  const localeApis = { navigatorLanguage: [], toLocaleString: [], localeCompare: [], intl: [] };
  const pageLangAssignments = [];
  const langAssignment = /\bdocumentElement\.lang\s*=|setAttribute\(\s*['"]lang['"]/g;
  for (const file of jsFiles) {
    const src = fs.readFileSync(file, 'utf8');
    for (const hit of linesWithMatches(src, langAssignment)) pageLangAssignments.push({ file: rel(file), ...hit });
    const lines = src.split('\n');
    for (let i = 0; i < lines.length; i += 1) {
      const line = lines[i];
      const entry = { file: rel(file), line: i + 1, text: line.trim().slice(0, 200) };
      if (/\bnavigator\.language\b/.test(line)) {
        localeApis.navigatorLanguage.push(entry);
        const speechContext = /\.lang\s*=|lang\s*:\s*navigator\.language|lang\s*\|\|/.test(line);
        if (!speechContext) problems.push(`${rel(file)}:${i + 1}: navigator.language used outside speech recognition`);
      }
      if (/\btoLocale(?:Date|Time)?String\b/.test(line)) localeApis.toLocaleString.push(entry);
      if (/\blocaleCompare\b/.test(line)) localeApis.localeCompare.push(entry);
      if (/\bIntl\.\w+/.test(line)) localeApis.intl.push(entry);
    }
  }
  if (pageLangAssignments.length) problems.push(`page language assigned at runtime (${pageLangAssignments[0].file}:${pageLangAssignments[0].line})`);

  // Source text corpus.
  const stats = {
    html: { files: htmlFiles.length, lines: 0, strings: 0, words: 0 },
    js: { files: jsFiles.length, lines: 0, strings: 0, uniqueStrings: 0, words: 0, chars: 0, byArea: {} },
    data: collectDataStrings(base),
  };
  const uniqueJsStrings = new Set();
  const AREAS = [
    ['app', (relative) => relative === 'app/js/app.js'],
    ['ui', (relative) => relative.startsWith('app/js/ui/')],
    ['core', (relative) => relative.startsWith('app/js/core/')],
    ['other', () => true],
  ];
  const areaStats = Object.fromEntries(AREAS.map(([name]) => [name, { files: 0, lines: 0, strings: 0, uniqueStrings: 0, words: 0, chars: 0 }]));
  const areaUnique = Object.fromEntries(AREAS.map(([name]) => [name, new Set()]));
  for (const file of jsFiles) {
    const relative = rel(file);
    const area = AREAS.find(([, test]) => test(relative))[0];
    const src = fs.readFileSync(file, 'utf8');
    const lines = src.split('\n').length;
    stats.js.lines += lines;
    areaStats[area].files += 1;
    areaStats[area].lines += lines;
    for (const raw of scanJsStrings(src)) {
      const words = proseScore(raw);
      if (!words) continue;
      stats.js.strings += 1;
      stats.js.words += words;
      stats.js.chars += raw.length;
      uniqueJsStrings.add(raw);
      areaStats[area].strings += 1;
      areaStats[area].words += words;
      areaStats[area].chars += raw.length;
      areaUnique[area].add(raw);
    }
  }
  stats.js.uniqueStrings = uniqueJsStrings.size;
  for (const [name] of AREAS) areaStats[name].uniqueStrings = areaUnique[name].size;
  stats.js.byArea = areaStats;

  const attributeRe = /\b(?:title|aria-label|placeholder|alt)="([^"]*)"/g;
  for (const file of htmlFiles) {
    let src = fs.readFileSync(file, 'utf8');
    stats.html.lines += src.split('\n').length;
    for (const m of src.matchAll(attributeRe)) {
      const words = proseScore(m[1]);
      if (words) { stats.html.strings += 1; stats.html.words += words; }
    }
    src = src.replace(/<script[\s\S]*?<\/script>/gi, '')
      .replace(/<style[\s\S]*?<\/style>/gi, '')
      .replace(/<!--[\s\S]*?-->/g, '');
    for (const line of src.replace(/<[^>]+>/g, '\n').split('\n')) {
      const text = line.replace(/&[a-z#0-9]+;/gi, ' ').trim();
      if (!text) continue;
      const words = wordCount(text);
      if (words) { stats.html.strings += 1; stats.html.words += words; }
    }
  }
  stats.totalSourceStrings = stats.js.strings + stats.html.strings;
  stats.totalSourceWords = stats.js.words + stats.html.words;

  return {
    ok: problems.length === 0,
    problems,
    pageLang,
    htmlLangTags,
    catalogue: {
      interfaceLanguages: ['en'],
      catalogues,
    },
    controls: {
      languageLabels,
      languageControls,
      languageIdentifiers,
      languagePrefKeys,
      languageStorageKeys,
      uiPrefKeys: [...uiPrefKeys].sort(),
      pageLangAssignments,
    },
    localeApis,
    stats,
  };
}

export function formatReport(result) {
  const s = result.stats;
  const lines = [];
  lines.push(`Interface language: ${result.pageLang || 'missing'} (interface languages: ${result.catalogue.interfaceLanguages.join(', ')})`);
  lines.push(`Policy: ${result.ok ? 'OK' : 'VIOLATIONS'}`);
  for (const problem of result.problems) lines.push(`  - ${problem}`);
  lines.push('Translation catalogues: ' + (result.catalogue.catalogues.length ? result.catalogue.catalogues.join(', ') : 'none'));
  lines.push(`Interface-language controls: ${result.controls.languageControls.length} control(s), ${result.controls.languageLabels.length} label mention(s), ${result.controls.languageIdentifiers.length} identifier(s), ${result.controls.languagePrefKeys.length} preference key(s), ${result.controls.languageStorageKeys.length} storage key(s)`);
  lines.push(`Dedicated uiPrefs keys: ${result.controls.uiPrefKeys.join(', ')}`);
  lines.push(`Locale-aware calls: navigator.language ${result.localeApis.navigatorLanguage.length}, toLocaleString ${result.localeApis.toLocaleString.length}, localeCompare ${result.localeApis.localeCompare.length}, Intl ${result.localeApis.intl.length}`);
  lines.push('');
  lines.push('Candidate user-visible source strings (English):');
  lines.push(`  JavaScript: ${s.js.files} files, ${s.js.lines} lines, ${s.js.strings} strings (${s.js.uniqueStrings} unique), ${s.js.words} words, ${s.js.chars} characters`);
  for (const [name, area] of Object.entries(s.js.byArea)) {
    lines.push(`    ${name}: ${area.files} files, ${area.strings} strings (${area.uniqueStrings} unique), ${area.words} words`);
  }
  lines.push(`  HTML: ${s.html.files} files, ${s.html.lines} lines, ${s.html.strings} text strings, ${s.html.words} words`);
  lines.push(`  Source total: ${s.totalSourceStrings} strings, ${s.totalSourceWords} words`);
  lines.push(`  Data files: ${s.data.files} files, ${s.data.distinctStrings} distinct English labels, ${s.data.words} words`);
  for (const [kind, entry] of Object.entries(s.data.byKind)) {
    lines.push(`    ${kind}: ${entry.strings} strings, ${entry.words} words`);
  }
  lines.push('');
  lines.push('The interface is English only; there is no interface-language selector and no translation catalogue.');
  return lines.join('\n');
}

function parseArgs(argv) {
  const args = { root: ROOT, json: false, help: false };
  for (let i = 0; i < argv.length; i += 1) {
    const a = argv[i];
    if (a === '--root') args.root = path.resolve(argv[++i] ?? '');
    else if (a === '--json') args.json = true;
    else if (a === '--help' || a === '-h') args.help = true;
    else {
      console.error(`unknown option: ${a}`);
      process.exit(2);
    }
  }
  return args;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const args = parseArgs(process.argv.slice(2));
  if (args.help) {
    console.log('Usage: node scripts/interface_language_audit.mjs [--root DIR] [--json]');
    process.exit(0);
  }
  const result = auditInterfaceLanguage(args.root);
  if (args.json) console.log(JSON.stringify(result, null, 2));
  else console.log(formatReport(result));
  process.exit(result.ok ? 0 : 1);
}

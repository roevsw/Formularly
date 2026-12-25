/**
 * TDL translator interpreter.
 *
 * TDL translator files use a small rule language: an optional header,
 * include directives, variables, settings, and translation rules that map an
 * equation tree to text.  This module parses that language and applies the
 * rules to Formularly equation ASTs.  Translator files are never bundled with
 * Formularly: callers pass user-supplied source text, a file map, or a
 * resolver callback.  Includes are resolved inside the supplied translator
 * set only.
 */

export const TDL_DIALECT_OUTPUT = 'output';
export const TDL_DIALECT_INPUT = 'input';

export const TDL_DEFAULT_SETTINGS = Object.freeze({
  escchar: '$',
  sepchar: '#',
  vardelims: '<>',
  eqndatachars: '@+=',
  indent: '',
});

export class TDLParseError extends Error {
  constructor(message, info = {}) {
    const where = info.file ? `${info.file}${info.line ? `:${info.line}` : ''}${info.column ? `:${info.column}` : ''}: ` : '';
    super(where + message);
    this.name = 'TDLParseError';
    this.code = info.code || 'tdl_parse_error';
    this.detail = message;
    this.file = info.file || null;
    this.line = info.line || null;
    this.column = info.column || null;
  }
}

export class TDLError extends Error {
  constructor(message, info = {}) {
    super(message);
    this.name = 'TDLError';
    this.code = info.code || 'tdl_error';
    this.rule = info.rule || null;
    this.file = info.file || null;
    this.line = info.line || null;
    this.object = info.object || null;
  }
}

export class TDLUnsupportedError extends TDLError {
  constructor(message, info = {}) {
    super(message, { ...info, code: info.code || 'tdl_unsupported_dialect' });
    this.name = 'TDLUnsupportedError';
  }
}

// ---------------------------------------------------------------------------
// Rule keys and selector normalisation
// ---------------------------------------------------------------------------

function hex4(code) {
  return '0x' + Number(code).toString(16).toUpperCase().padStart(4, '0');
}

function canonicalSegment(segment) {
  const s = String(segment ?? '').trim();
  if (s.startsWith('"') && s.endsWith('"') && s.length >= 2) {
    const inner = s.slice(1, -1).replace(/\\"/g, '"');
    return '"' + inner.replace(/"/g, '\\"') + '"';
  }
  if (/^0x[0-9a-f]+$/i.test(s)) return hex4(parseInt(s.slice(2), 16));
  if (/^\d+$/.test(s)) return String(parseInt(s, 10));
  return s;
}

function canonicalKey(segments) {
  return segments.map(canonicalSegment).join('/');
}

function numericSegment(segment) {
  const s = String(segment ?? '').trim();
  if (/^0x[0-9a-f]+$/i.test(s)) return parseInt(s.slice(2), 16);
  if (/^\d+$/.test(s)) return parseInt(s, 10);
  return null;
}

function quotedSegmentValue(segment) {
  const s = String(segment ?? '').trim();
  if (s.startsWith('"') && s.endsWith('"') && s.length >= 2) {
    return s.slice(1, -1).replace(/\\"/g, '"');
  }
  return null;
}

// ---------------------------------------------------------------------------
// Lexer / parser
// ---------------------------------------------------------------------------

const SETTING_NAMES = new Set(['escchar', 'sepchar', 'eqndatachars', 'vardelims', 'indent']);

class SourceReader {
  constructor(source, filename = '<tdl>') {
    let text = String(source ?? '');
    if (text.charCodeAt(0) === 0xFEFF) text = text.slice(1);
    this.src = text.replace(/\r\n?/g, '\n');
    this.filename = filename;
    this.pos = 0;
    this.line = 1;
    this.column = 1;
  }

  eof() { return this.pos >= this.src.length; }
  peek(offset = 0) { return this.src[this.pos + offset] ?? ''; }

  advance(count = 1) {
    for (let i = 0; i < count && this.pos < this.src.length; i += 1) {
      if (this.src[this.pos] === '\n') { this.line += 1; this.column = 1; } else { this.column += 1; }
      this.pos += 1;
    }
  }

  error(message, code = 'tdl_parse_error') {
    throw new TDLParseError(message, { code, file: this.filename, line: this.line, column: this.column });
  }

  skipSpace(comments = true) {
    while (!this.eof()) {
      const c = this.peek();
      if (c === ' ' || c === '\t' || c === '\n' || c === '\f' || c === '\v') { this.advance(); continue; }
      if (comments && c === '/' && this.peek(1) === '/') {
        while (!this.eof() && this.peek() !== '\n') this.advance();
        continue;
      }
      if (comments && c === '/' && this.peek(1) === '*') {
        this.advance(2);
        while (!this.eof() && !(this.peek() === '*' && this.peek(1) === '/')) this.advance();
        if (this.eof()) this.error('Unterminated block comment', 'unterminated_comment');
        this.advance(2);
        continue;
      }
      break;
    }
  }

  startsWithKeyword(word) {
    if (!this.src.startsWith(word, this.pos)) return false;
    const after = this.src[this.pos + word.length] ?? '';
    return !/[A-Za-z0-9_]/.test(after);
  }

  readWord(pattern = /[^\s=;/]+/) {
    const start = this.pos;
    while (!this.eof() && pattern.test(this.peek())) this.advance();
    return this.src.slice(start, this.pos);
  }

  readIdentifier() {
    if (!/[A-Za-z_]/.test(this.peek())) this.error('Expected an identifier');
    const start = this.pos;
    this.advance();
    while (!this.eof() && /[A-Za-z0-9_.-]/.test(this.peek())) this.advance();
    return this.src.slice(start, this.pos);
  }

  readString(escchar, what = 'string') {
    if (this.peek() !== '"') this.error(`Expected ${what}`);
    this.advance();
    let out = '';
    while (!this.eof()) {
      const c = this.peek();
      if (escchar && c === escchar && this.peek(1) === '"') {
        out += '"';
        this.advance(2);
        continue;
      }
      if (c === '"') { this.advance(); return out; }
      out += c;
      this.advance();
    }
    return this.error(`Unterminated ${what}`, 'unterminated_string');
  }
}

function parseHeaderLine(line) {
  const match = /^\s*\x4d\x61\x74\x68\x54\x79\x70\x65\s+(Output|Input)\s+Translator\s+([0-9][0-9.]*)\s*:\s*(.*)$/i.exec(line);
  if (!match) return null;
  const rest = match[3];
  const parts = [];
  let i = 0;
  while (i < rest.length) {
    while (i < rest.length && /[\s,]/.test(rest[i])) i += 1;
    if (i >= rest.length) break;
    if (rest[i] === '"') {
      i += 1;
      let value = '';
      while (i < rest.length && rest[i] !== '"') {
        if (rest[i] === '\\' && i + 1 < rest.length) { value += rest[i + 1]; i += 2; continue; }
        value += rest[i];
        i += 1;
      }
      if (i < rest.length) i += 1;
      parts.push(value);
    } else {
      const start = i;
      while (i < rest.length && rest[i] !== ',') i += 1;
      parts.push(rest.slice(start, i).trim());
    }
  }
  return {
    dialect: match[1].toLowerCase(),
    version: match[2],
    title: parts[0] || '',
    description: parts[1] || '',
    language: parts[2] || '',
  };
}

function normaliseIncludeName(name) {
  return String(name ?? '').replace(/\\/g, '/').replace(/^\.\//, '');
}

function resolveInclude(name, options, fromFile) {
  const clean = normaliseIncludeName(name);
  if (!options.allowOutsideRoot) {
    if (!clean || clean.startsWith('/') || /^[A-Za-z]:/.test(clean) || clean.split('/').includes('..')) {
      throw new TDLParseError(`Include path "${name}" escapes the translator directory`, {
        code: 'include_outside_root', file: fromFile,
      });
    }
  }
  if (typeof options.resolveInclude === 'function') {
    const found = options.resolveInclude(name, { fromFile });
    if (typeof found === 'string') return { source: found, filename: clean };
    if (found && typeof found.source === 'string') return { source: found.source, filename: found.filename || clean };
    throw new TDLParseError(`Include "${name}" could not be resolved`, { code: 'include_not_found', file: fromFile });
  }
  if (options.files) {
    const files = options.files instanceof Map ? options.files : new Map(Object.entries(options.files));
    const fromDir = fromFile && fromFile !== '<tdl>' ? fromFile.replace(/\\/g, '/').split('/').slice(0, -1).join('/') : '';
    const joined = [fromDir, clean].filter(Boolean).join('/');
    const normalised = joined.split('/').reduce((acc, part) => {
      if (!part || part === '.') return acc;
      if (part === '..') { acc.pop(); return acc; }
      acc.push(part);
      return acc;
    }, []).join('/');
    for (const candidate of [normalised, clean, clean.split('/').pop()]) {
      if (files.has(candidate)) {
        const value = files.get(candidate);
        return { source: typeof value === 'string' ? value : String(value?.source ?? ''), filename: candidate };
      }
    }
    throw new TDLParseError(`Included translator "${name}" was not supplied`, {
      code: 'include_not_found', file: fromFile,
    });
  }
  throw new TDLParseError(`No include resolver is available for "${name}"`, {
    code: 'include_not_found', file: fromFile,
  });
}

function parseTDLSource(source, filename, doc, state, stack, options) {
  if (stack.includes(filename)) {
    throw new TDLParseError(`Include cycle: ${[...stack, filename].join(' -> ')}`, {
      code: 'include_cycle', file: filename,
    });
  }
  if (stack.length >= (options.maxIncludeDepth ?? 32)) {
    throw new TDLParseError('Include depth limit exceeded', { code: 'include_depth', file: filename });
  }
  stack.push(filename);
  try {
    const reader = new SourceReader(source, filename);
    doc.sources.push(filename);
    reader.skipSpace();
    if (doc.header === null) {
      const lineEnd = reader.src.indexOf('\n', reader.pos);
      const line = reader.src.slice(reader.pos, lineEnd < 0 ? undefined : lineEnd);
      const header = parseHeaderLine(line);
      if (header) {
        doc.header = header;
        doc.dialect = header.dialect;
        if (header.dialect === TDL_DIALECT_INPUT) {
          throw new TDLUnsupportedError(
            `"${filename}" is an input translator script. Input scripts use a pattern-matching dialect; this interpreter executes output translators and converts TeX/MathML input with the equation parsers.`,
            { code: 'tdl_input_dialect', file: filename },
          );
        }
        reader.advance(line.length);
      }
    }
    while (true) {
      reader.skipSpace();
      if (reader.eof()) break;
      const line = reader.line;
      if (reader.startsWithKeyword('include')) {
        reader.advance('include'.length);
        reader.skipSpace();
        const name = reader.readString(state.escchar, 'include path');
        reader.skipSpace();
        if (reader.peek() === ';') reader.advance();
        const resolved = resolveInclude(name, options, filename);
        parseTDLSource(resolved.source, resolved.filename, doc, state, stack, options);
        continue;
      }
      if (reader.startsWithKeyword('var') && reader.peek(3) === '/') {
        reader.advance(4);
        reader.skipSpace();
        const name = reader.peek() === '"' ? reader.readString(state.escchar, 'variable name') : reader.readWord(/[^\s=;]+/);
        reader.skipSpace();
        if (reader.peek() !== '=') reader.error(`Expected "=" after var/${name}`);
        reader.advance();
        reader.skipSpace();
        let value = '';
        if (reader.peek() === '"') {
          while (reader.peek() === '"') {
            value += reader.readString(state.escchar, 'variable value');
            reader.skipSpace();
          }
        } else {
          value = reader.readWord(/[^\s;]+/);
        }
        if (reader.peek() === ';') reader.advance();
        doc.variables.set(name, { value, file: filename, line });
        continue;
      }

      const segments = [reader.readIdentifier()];
      while (true) {
        const before = { pos: reader.pos, line: reader.line, column: reader.column };
        reader.skipSpace();
        if (reader.peek() !== '/') { reader.pos = before.pos; reader.line = before.line; reader.column = before.column; break; }
        reader.advance();
        reader.skipSpace();
        if (reader.peek() === '"') {
          const value = reader.readString(state.escchar, 'rule selector');
          segments.push('"' + value.replace(/\\/g, '\\\\').replace(/"/g, '\\"') + '"');
        } else {
          const segment = reader.readWord(/[^\s=;/]/);
          if (!segment) reader.error('Expected a rule selector after "/"');
          segments.push(segment);
        }
      }
      reader.skipSpace();
      if (reader.peek() !== '=') reader.error(`Expected "=" after rule "${segments.join('/')}"`);
      reader.advance();
      reader.skipSpace();

      let value = null;
      let error = null;
      let word = null;
      if (reader.startsWithKeyword('error')) {
        reader.advance('error'.length);
        reader.skipSpace();
        let message = '';
        while (reader.peek() === '"') {
          message += reader.readString(state.escchar, 'error message');
          reader.skipSpace();
        }
        if (!message && reader.peek() !== '"') reader.error('Expected an error message string');
        error = message;
      } else if (reader.peek() === '"') {
        let text = '';
        while (reader.peek() === '"') {
          text += reader.readString(state.escchar, 'rule value');
          reader.skipSpace();
        }
        value = text;
      } else {
        word = reader.readWord(/[^\s;]+/);
        if (!word) reader.error(`Expected a value for rule "${segments.join('/')}"`);
      }
      if (reader.peek() === ';') reader.advance();

      const canonical = canonicalKey(segments);
      if (segments.length === 1 && SETTING_NAMES.has(segments[0])) {
        const settingValue = value ?? word ?? '';
        doc.settings[segments[0]] = settingValue;
        if (segments[0] === 'escchar') state.escchar = settingValue[0] || '';
        if (segments[0] === 'sepchar') state.sepchar = settingValue[0] || '#';
        continue;
      }
      doc.rules.set(canonical, {
        name: segments[0],
        segments,
        key: canonical,
        value,
        error,
        word,
        file: filename,
        line,
      });
    }
  } finally {
    stack.pop();
  }
}

function buildCharIndex(doc) {
  const index = [];
  let order = 0;
  for (const rule of doc.rules.values()) {
    order += 1;
    if (rule.name !== 'char') continue;
    const segments = rule.segments.slice(1);
    if (!segments.length) continue;
    const start = numericSegment(segments[0]);
    if (start === null) continue;
    let cursor = 1;
    let end = start;
    if (cursor < segments.length) {
      const second = numericSegment(segments[cursor]);
      if (second !== null) { end = second; cursor += 1; }
    }
    const qualifiers = segments.slice(cursor);
    index.push({ rule, start, end, qualifiers, order });
  }
  return index;
}

/**
 * Parse a TDL output translator (.tdl) source string.
 *
 * options:
 *   filename       name used in diagnostics and include resolution
 *   files          Map/object of translator files (name -> source)
 *   resolveInclude (name, { fromFile }) => string | { source, filename }
 *   allowOutsideRoot  permit ".." includes (default false)
 *   maxIncludeDepth   include nesting limit (default 32)
 */
export function parseTDL(source, options = {}) {
  const doc = {
    dialect: TDL_DIALECT_OUTPUT,
    header: null,
    variables: new Map(),
    rules: new Map(),
    settings: { ...TDL_DEFAULT_SETTINGS },
    sources: [],
    warnings: [],
    charIndex: [],
  };
  const state = { escchar: doc.settings.escchar, sepchar: doc.settings.sepchar };
  const filename = options.filename || '<tdl>';
  parseTDLSource(source, filename, doc, state, [], options);
  doc.charIndex = buildCharIndex(doc);
  return doc;
}

/** Describe a parsed translator without translating an equation. */
export function inspectTDL(sourceOrDoc, options = {}) {
  const doc = typeof sourceOrDoc === 'string' ? parseTDL(sourceOrDoc, options) : sourceOrDoc;
  return {
    dialect: doc.dialect,
    header: doc.header ? { ...doc.header } : null,
    settings: { ...doc.settings },
    variables: [...doc.variables.keys()].sort(),
    rules: [...doc.rules.keys()],
    sources: [...doc.sources],
  };
}

function lookupRule(doc, type, selectors = []) {
  for (let count = selectors.length; count >= 0; count -= 1) {
    const key = canonicalKey([type, ...selectors.slice(0, count)]);
    if (doc.rules.has(key)) return doc.rules.get(key);
  }
  return null;
}

function charRuleMatches(ruleEntry, code, mode, styleName) {
  if (code < ruleEntry.start || code > ruleEntry.end) return false;
  for (const qualifier of ruleEntry.qualifiers) {
    const named = quotedSegmentValue(qualifier);
    if (named !== null) {
      if (!styleName || named !== styleName) return false;
      continue;
    }
    if (qualifier === 'mathmode' || qualifier === 'textmode') {
      if (qualifier !== mode) return false;
      continue;
    }
    return false;
  }
  return true;
}

function lookupCharRule(doc, code, mode, styleName) {
  let best = null;
  let bestScore = -1;
  let bestWidth = Infinity;
  let bestOrder = -1;
  for (const entry of doc.charIndex) {
    if (!charRuleMatches(entry, code, mode, styleName)) continue;
    const exact = entry.start === entry.end;
    const hasMode = entry.qualifiers.includes(mode);
    const hasName = entry.qualifiers.some(q => quotedSegmentValue(q) !== null);
    let score = 0;
    if (exact && hasMode) score = 100;
    else if (exact && hasName) score = 90;
    else if (exact && entry.qualifiers.length === 0) score = 80;
    else if (!exact && hasMode) score = 70;
    else if (!exact && hasName) score = 60;
    else if (!exact && entry.qualifiers.length === 0) score = 50;
    else score = 40;
    const width = entry.end - entry.start;
    if (score > bestScore || (score === bestScore && (width < bestWidth || (width === bestWidth && entry.order > bestOrder)))) {
      best = entry.rule;
      bestScore = score;
      bestWidth = width;
      bestOrder = entry.order;
    }
  }
  if (best) return best;
  const fallbackNames = mode === 'textmode'
    ? ['deftextchar', 'defchar']
    : ['defmathchar', 'defchar'];
  for (const name of fallbackNames) {
    const rule = doc.rules.get(canonicalKey([name]));
    if (rule) return rule;
  }
  return null;
}

// ---------------------------------------------------------------------------
// Object model helpers
// ---------------------------------------------------------------------------

function charCountOf(nodes) {
  let count = 0;
  for (const node of nodes || []) {
    if (!node) continue;
    if (node.category === 'char') count += [...(node.charText || '')].length;
    else count += 1;
  }
  return count;
}

function singleCharNode(nodes) {
  if (!nodes || nodes.length !== 1) return null;
  const node = nodes[0];
  if (!node) return null;
  if (node.category === 'char') return [...(node.charText || '')].length === 1 ? node : null;
  if (node.category === 'run' && node.contentNodes && node.contentNodes.length === 1) return singleCharNode(node.contentNodes);
  return null;
}

function slotSelectors(children, context, options = {}) {
  const selectors = [];
  if (context) selectors.push(context);
  const count = charCountOf(children);
  if (count === 0) selectors.push('0');
  else if (count === 1) {
    selectors.push('1');
    const single = singleCharNode(children);
    if (single && (single.embellished || options.embellished)) selectors.push('e');
  }
  return selectors;
}

function describeObject(obj) {
  if (!obj) return { cmd: '', desc: '', full: '' };
  if (obj.category === 'char') {
    const code = obj.code ?? 0x3F;
    const ch = obj.charText ?? String.fromCodePoint(code);
    const full = `U+${code.toString(16).toUpperCase().padStart(4, '0')} '${ch}'`;
    return { cmd: `char/${hex4(code)}`, desc: `character ${full}`, full };
  }
  if (obj.category === 'func') {
    return { cmd: `func/"${obj.name || ''}"`, desc: `function ${obj.name || ''}`, full: `function ${obj.name || ''}` };
  }
  const type = obj.type || 'object';
  const desc = obj.description || (obj.selectorText ? `${type} (${obj.selectorText})` : type);
  return { cmd: type, desc, full: desc };
}

// ---------------------------------------------------------------------------
// Translator
// ---------------------------------------------------------------------------

function newContext(doc, options) {
  return {
    doc,
    options,
    settings: doc.settings,
    warnings: [],
    warned: new Set(),
    indentLevel: 0,
    depth: 0,
    varStack: [],
    maxDepth: options.maxDepth ?? 256,
  };
}

function addWarning(ctx, code, message, extra = {}) {
  const key = `${code}:${extra.variable || extra.rule || message}`;
  if (ctx.warned.has(key)) return;
  ctx.warned.add(key);
  ctx.warnings.push({ code, message, ...extra });
}

function translateSequence(nodes, ctx) {
  let out = '';
  for (const node of nodes || []) out += translateObject(node, ctx);
  return out;
}

function renderContent(obj, ctx) {
  if (obj.contentContext) {
    return renderSlot(obj, 0, ctx, obj.contentNodes || [], obj.contentContext);
  }
  if (Array.isArray(obj.contentNodes)) return translateSequence(obj.contentNodes, ctx);
  if (obj.contentString != null) return String(obj.contentString);
  if (obj.category === 'func') return String(obj.name ?? '');
  if (obj.category === 'char') return String(obj.charText ?? '');
  return '';
}

function renderSlot(obj, index, ctx, explicitChildren = null, explicitContext = null) {
  let children;
  if (explicitChildren !== null) children = explicitChildren;
  else if (Array.isArray(obj.slots) && index >= 1 && obj.slots[index - 1] !== undefined) children = obj.slots[index - 1];
  else if (index === 0) children = obj.contentNodes || [];
  else children = [];
  let context = explicitContext;
  if (!context && obj.slotContexts && obj.slotContexts[index - 1]) context = obj.slotContexts[index - 1];
  if (!context && obj.type === 'pile') context = 'p';
  if (!context && obj.type === 'eqn') context = 't';
  const selectors = slotSelectors(children, context);
  const slotRule = lookupRule(ctx.doc, 'slot', selectors);
  if (!slotRule) return translateSequence(children, ctx);
  if (slotRule.error != null) {
    const message = expandTemplate(slotRule.error, obj, ctx, { allowExtension: false });
    throw new TDLError(message, { code: 'tdl_unsupported', rule: slotRule.key, file: slotRule.file, line: slotRule.line, object: describeObject(obj).full });
  }
  if (slotRule.value == null) return translateSequence(children, ctx);
  const slotObj = { type: 'slot', category: 'container', selectors, contentNodes: children };
  return expandTemplate(slotRule.value, slotObj, ctx, { allowExtension: false });
}

function resolveVariable(name, obj, ctx, state) {
  if (name === 'Char') return obj.category === 'char' ? (obj.charText ?? '') : '';
  if (name === 'CharHex') return obj.category === 'char' && obj.code != null ? Number(obj.code).toString(16).toUpperCase() : '';
  if (name === 'EqnData') return ctx.options.eqnData != null ? String(ctx.options.eqnData) : '';
  const description = describeObject(obj);
  if (name === 'Cmd') return description.cmd;
  if (name === 'Desc') return description.desc;
  if (name === 'FullDesc') return description.full;
  if (name === 'TranslatorName') {
    const variable = ctx.doc.variables.get('TranslatorName');
    if (variable) return expandTemplate(variable.value, obj, ctx, { allowExtension: false });
    return ctx.doc.header?.title || ctx.options.filename || '';
  }
  if (name === 'TranslatorFileName') {
    const variable = ctx.doc.variables.get('TranslatorFileName');
    if (variable) return expandTemplate(variable.value, obj, ctx, { allowExtension: false });
    const file = ctx.options.filename || ctx.doc.sources[0] || '';
    return file.replace(/\\/g, '/').split('/').pop();
  }
  const variable = ctx.doc.variables.get(name);
  if (!variable) {
    if (ctx.options.warnUnknownVariables) {
      addWarning(ctx, 'unknown_variable', `Unknown TDL variable "${name}"`, { variable: name });
    }
    return '';
  }
  if (ctx.varStack.includes(name)) {
    addWarning(ctx, 'variable_cycle', `Recursive TDL variable "${name}"`, { variable: name });
    return '';
  }
  ctx.varStack.push(name);
  try {
    return expandTemplate(variable.value, obj, ctx, { allowExtension: false });
  } finally {
    ctx.varStack.pop();
  }
}

function countBarePlaceholders(template, escchar, sepchar) {
  const positions = [];
  for (let i = 0; i < template.length; i += 1) {
    const c = template[i];
    if (escchar && c === escchar) { i += 1; continue; }
    if (c === sepchar) {
      if (/\d/.test(template[i + 1] || '')) {
        while (/\d/.test(template[i + 1] || '')) i += 1;
        continue;
      }
      positions.push(i);
    }
  }
  return positions;
}

function expandTemplate(template, obj, ctx, options = {}) {
  const text = String(template ?? '');
  const escchar = ctx.settings.escchar || '';
  const sepchar = ctx.settings.sepchar || '#';
  const [openVar, closeVar] = (ctx.settings.vardelims && ctx.settings.vardelims.length >= 2)
    ? [ctx.settings.vardelims[0], ctx.settings.vardelims[ctx.settings.vardelims.length - 1]]
    : ['<', '>'];
  const allowExtension = options.allowExtension !== false && obj.sequential && Array.isArray(obj.slots);
  let barePositions = [];
  let extraSlots = [];
  let extensionSeparator = '';
  if (allowExtension) {
    barePositions = countBarePlaceholders(text, escchar, sepchar);
    if (barePositions.length > 0 && obj.slots.length > barePositions.length) {
      extraSlots = obj.slots.slice(barePositions.length);
      if (barePositions.length >= 2) {
        extensionSeparator = text.slice(barePositions[barePositions.length - 2] + 1, barePositions[barePositions.length - 1]);
      }
    }
  }
  const state = { seqSlot: 1, bareSeen: 0 };
  let out = '';
  let i = 0;
  while (i < text.length) {
    const c = text[i];
    if (escchar && c === escchar) {
      const next = text[i + 1];
      if (next === undefined) { out += escchar; i += 1; continue; }
      if (next === 'n') out += '\n' + (ctx.settings.indent || '').repeat(ctx.indentLevel);
      else if (next === '+') ctx.indentLevel = Math.min(ctx.indentLevel + 1, 64);
      else if (next === '-') ctx.indentLevel = Math.max(0, ctx.indentLevel - 1);
      else if (next === 't') out += '\t';
      else if (next === sepchar) out += sepchar;
      else if (next === escchar || next === '$') out += escchar;
      else out += next;
      i += 2;
      continue;
    }
    if (c === sepchar) {
      let j = i + 1;
      while (j < text.length && /\d/.test(text[j])) j += 1;
      if (j > i + 1) {
        const index = parseInt(text.slice(i + 1, j), 10);
        out += renderSlot(obj, index, ctx);
        i = j;
        continue;
      }
      if (obj.sequential) {
        state.bareSeen += 1;
        out += renderSlot(obj, state.seqSlot, ctx);
        state.seqSlot += 1;
        if (extraSlots.length && state.bareSeen === barePositions.length) {
          for (const extra of extraSlots) {
            if (extensionSeparator) out += expandTemplate(extensionSeparator, obj, ctx, { allowExtension: false });
            out += renderSlot(obj, state.seqSlot, ctx);
            state.seqSlot += 1;
          }
          extraSlots = [];
        }
      } else {
        out += renderContent(obj, ctx);
      }
      i += 1;
      continue;
    }
    if (c === openVar) {
      const closeAt = text.indexOf(closeVar, i + 1);
      if (closeAt > i + 1) {
        const candidate = text.slice(i + 1, closeAt);
        if (/^[A-Za-z_][A-Za-z0-9_.-]*$/.test(candidate)) {
          out += resolveVariable(candidate, obj, ctx, state);
          i = closeAt + 1;
          continue;
        }
      }
    }
    out += c;
    i += 1;
  }
  return out;
}

function translateChar(obj, ctx) {
  const code = obj.code ?? 0x3F;
  const mode = obj.mode || 'mathmode';
  const rule = lookupCharRule(ctx.doc, code, mode, obj.styleName || null);
  if (!rule) return obj.charText ?? String.fromCodePoint(code);
  if (rule.error != null) {
    const message = expandTemplate(rule.error, obj, ctx, { allowExtension: false });
    throw new TDLError(message, { code: 'tdl_unsupported', rule: rule.key, file: rule.file, line: rule.line, object: describeObject(obj).full });
  }
  if (rule.value == null) return obj.charText ?? String.fromCodePoint(code);
  return expandTemplate(rule.value, obj, ctx, { allowExtension: false });
}

function fallbackDefRule(obj, ctx) {
  const candidates = [];
  if (obj.category === 'func') candidates.push('deffunc');
  else if (obj.category === 'emb') candidates.push('defemb');
  else if (obj.category === 'template') candidates.push('deftmpl');
  if (obj.category === 'char') candidates.push('defchar');
  for (const name of candidates) {
    const rule = ctx.doc.rules.get(canonicalKey([name]));
    if (rule) return rule;
  }
  return null;
}

function translateObject(obj, ctx) {
  if (!obj) return '';
  if (ctx.depth > ctx.maxDepth) {
    throw new TDLError('TDL translation depth limit exceeded', { code: 'depth_limit', object: describeObject(obj).full });
  }
  ctx.depth += 1;
  try {
    if (obj.category === 'char') return translateChar(obj, ctx);
    const selectors = obj.category === 'func'
      ? ['"' + String(obj.name || '').replace(/\\/g, '\\\\').replace(/"/g, '\\"') + '"']
      : (obj.selectors || []);
    const rule = lookupRule(ctx.doc, obj.type, selectors) || fallbackDefRule(obj, ctx);
    if (rule) {
      if (rule.error != null) {
        const message = expandTemplate(rule.error, obj, ctx, { allowExtension: false });
        throw new TDLError(message, { code: 'tdl_unsupported', rule: rule.key, file: rule.file, line: rule.line, object: describeObject(obj).full });
      }
      if (rule.value != null) return expandTemplate(rule.value, obj, ctx);
      if (rule.word != null) return rule.word;
    }
    if (obj.category === 'func') return obj.name || '';
    if (obj.category === 'container') return renderContent(obj, ctx);
    if (obj.category === 'template' || obj.category === 'emb') {
      if (ctx.options.lenient) {
        if (obj.sequential && Array.isArray(obj.slots)) {
          return obj.slots.map((_, index) => renderSlot(obj, index + 1, ctx)).join('');
        }
        return renderContent(obj, ctx);
      }
      throw new TDLError(
        `No translation rule for ${describeObject(obj).full} (${obj.selectors?.length ? obj.type + '/' + obj.selectors.join('/') : obj.type})`,
        { code: 'no_rule', rule: obj.type, object: describeObject(obj).full },
      );
    }
    return renderContent(obj, ctx);
  } finally {
    ctx.depth -= 1;
  }
}

export class TDLTranslator {
  constructor(document, options = {}) {
    if (!document || typeof document !== 'object' || !(document.rules instanceof Map)) {
      throw new TypeError('TDLTranslator requires a parsed TDL document');
    }
    this.document = document;
    this.defaults = { ...options };
  }

  get meta() {
    const header = this.document.header || {};
    return {
      title: header.title || this.document.variables.get('TranslatorName')?.value || '',
      description: header.description || '',
      language: header.language || '',
      version: header.version || '',
      sources: [...this.document.sources],
      settings: { ...this.document.settings },
    };
  }

  translateDetailed(docOrNode, options = {}) {
    const merged = { ...this.defaults, ...options };
    const root = astToTDLObjects(docOrNode, merged);
    const ctx = newContext(this.document, merged);
    const text = translateObject(root, ctx);
    return { text, warnings: ctx.warnings, translator: this.meta };
  }

  translate(docOrNode, options = {}) {
    return this.translateDetailed(docOrNode, options).text;
  }
}

/** Create a translator from user-supplied TDL source text or a parsed document. */
export function createTDLTranslator(sourceOrDocument, options = {}) {
  const document = typeof sourceOrDocument === 'string' ? parseTDL(sourceOrDocument, options) : sourceOrDocument;
  return new TDLTranslator(document, options);
}

/** Translate an equation AST with a user-supplied TDL translator. */
export function translateWithTDL(docOrNode, sourceOrDocument, options = {}) {
  const translator = sourceOrDocument instanceof TDLTranslator ? sourceOrDocument : createTDLTranslator(sourceOrDocument, options);
  return translator.translate(docOrNode, options);
}

// ---------------------------------------------------------------------------
// Formularly AST -> TDL object tree
// ---------------------------------------------------------------------------

const SPACE_CODES = {
  thin: 0x2009, med: 0x205F, thick: 0x2004, quad: 0x2003, qquad: 0x2003,
  en: 0x2002, em: 0x2003, negthin: 0x2009, negmed: 0x205F, negthick: 0x2004,
  space: 0x0020, normal: 0x0020,
};

function charObject(ch, options = {}) {
  const text = String(ch ?? '');
  const code = text.codePointAt(0) ?? 0x3F;
  return {
    type: 'char',
    category: 'char',
    code,
    charText: String.fromCodePoint(code),
    mode: options.mode || 'mathmode',
    styleName: options.styleName || null,
    selectors: [],
    embellished: !!options.embellished,
  };
}

function textObjects(value, options = {}) {
  return [...String(value ?? '')].map(ch => charObject(ch, options));
}

function charObjectsFor(value, options = {}) {
  const out = textObjects(value, options);
  if (out.length === 1 && options.embellished) out[0].embellished = true;
  return out;
}

function runObject(style, nodes, options = {}) {
  const contentNodes = [];
  for (const node of nodes) {
    if (!node) continue;
    if (node.type === 'char') {
      contentNodes.push(...charObjectsFor(node.value ?? node.char ?? '', {
        mode: style === 'text' ? 'textmode' : 'mathmode',
        embellished: !!node.props?.embellishment,
      }));
    } else if (node.type === 'text') {
      contentNodes.push(...charObjectsFor(node.text ?? '', {
        mode: style === 'text' ? 'textmode' : 'mathmode',
      }));
    } else {
      contentNodes.push(...objectsFromNode(node, options));
    }
  }
  const selectors = [style];
  if (style === 'text') selectors.push('single');
  return { type: 'run', category: 'container', selectors, contentNodes };
}

function conv(nodes, options = {}) {
  return objectsFromSequence(nodes || [], options);
}

function scriptObject(sub, sup, options = {}) {
  const subNodes = conv(sub, options);
  const supNodes = conv(sup, options);
  const selectors = options.pre ? ['pre'] : [];
  if (subNodes.length && supNodes.length) {
    return { type: 'subsup', category: 'template', sequential: true, selectors, slots: [subNodes, supNodes] };
  }
  if (subNodes.length) {
    return { type: 'sub', category: 'template', sequential: true, selectors, slots: [subNodes, []] };
  }
  if (supNodes.length) {
    return { type: 'sup', category: 'template', sequential: true, selectors, slots: [[], supNodes] };
  }
  return null;
}

function scriptsObjects(slots, props, options) {
  const out = [];
  const base = slots[0] || [];
  const pre = !!props.pre;
  if (props.tensor && slots.length >= 5) {
    const preSub = slots[1] || [];
    const preSup = slots[2] || [];
    const postSub = slots[3] || [];
    const postSup = slots[4] || [];
    const preScript = scriptObject(preSub, preSup, { ...options, pre: true });
    if (preScript) out.push(preScript);
    out.push(...conv(base, options));
    const postScript = scriptObject(postSub, postSup, { ...options, pre: false });
    if (postScript) out.push(postScript);
    return out;
  }
  const sub = slots[1] || [];
  const sup = slots[2] || [];
  const script = scriptObject(sub, sup, { ...options, pre });
  if (!script) return conv(base, options);
  if (pre) out.push(script, ...conv(base, options));
  else out.push(...conv(base, options), script);
  return out;
}

const NARY_TYPES = {
  '∑': { type: 'sum' },
  '∏': { type: 'prod' },
  '∐': { type: 'coprod' },
  '⋂': { type: 'inter' },
  '⋃': { type: 'union' },
  '∫': { type: 'int', selectors: [] },
  '∮': { type: 'int', selectors: ['c'] },
  '∬': { type: 'int', selectors: ['2', 'c'] },
  '∭': { type: 'int', selectors: ['3', 'c'] },
  '∯': { type: 'int', selectors: ['2', 'c'] },
  '∰': { type: 'int', selectors: ['3', 'c'] },
  '⨌': { type: 'intop' },
  '⋁': { type: 'sumop' },
  '⋀': { type: 'sumop' },
  '⨁': { type: 'sumop' },
  '⨂': { type: 'sumop' },
  '⨀': { type: 'sumop' },
  '⨄': { type: 'sumop' },
  '⨆': { type: 'sumop' },
};

function operatorObjects(op, options) {
  const text = String(op ?? '');
  if (/^[A-Za-z]{2,}$/.test(text)) {
    return [{ type: 'func', category: 'func', name: text, selectors: [] }];
  }
  return textObjects(text, options);
}

function limitsSelector(hasLower, hasUpper) {
  if (hasLower && hasUpper) return '';
  if (hasLower) return 'b';
  if (hasUpper) return 't';
  return 'nol';
}

function naryObjects(slots, props, options) {
  const body = slots[0] || [];
  const lower = slots[1] || [];
  const upper = slots[2] || [];
  const op = props.op || '∑';
  const entry = NARY_TYPES[op] || { type: props.integral ? 'intop' : 'sumop', selectors: [] };
  const lowerObjects = conv(lower, options);
  const upperObjects = conv(upper, options);
  const hasLower = lowerObjects.length > 0;
  const hasUpper = upperObjects.length > 0;
  if (entry.type === 'sumop' || entry.type === 'intop') {
    const selectors = [];
    if (hasLower && !hasUpper) selectors.push('b');
    else if (!hasLower && hasUpper) selectors.push('t');
    if (props.limits === 'scripts' && entry.type === 'sumop') selectors.unshift('int');
    const opObj = {
      type: entry.type,
      category: 'template',
      sequential: true,
      selectors,
      slots: [[], lowerObjects, upperObjects, operatorObjects(op, options)],
    };
    return [opObj, ...conv(body, options)];
  }
  const selectors = [];
  if (entry.type === 'int') {
    selectors.push(...(entry.selectors || []));
    if (props.limits === 'abovebelow') selectors.push('sum');
  } else if (props.limits === 'scripts') {
    selectors.push('int');
  }
  const limitSel = limitsSelector(hasLower, hasUpper);
  if (limitSel) selectors.push(limitSel);
  return [{
    type: entry.type,
    category: 'template',
    sequential: true,
    selectors,
    slots: [conv(body, options), lowerObjects, upperObjects],
  }];
}

function normaliseDelimiter(value) {
  const text = String(value ?? '').trim();
  const map = {
    '\\{': '{', '\\}': '}', '\\lbrace': '{', '\\rbrace': '}',
    '\\langle': '⟨', '\\rangle': '⟩', '\\lfloor': '⌊', '\\rfloor': '⌋',
    '\\lceil': '⌈', '\\rceil': '⌉', '\\|': '‖', '\\Vert': '‖', '\\vert': '|',
    '\\lvert': '|', '\\rvert': '|', '\\lVert': '‖', '\\rVert': '‖',
    '\\lbrack': '[', '\\rbrack': ']', '.': '',
  };
  return Object.prototype.hasOwnProperty.call(map, text) ? map[text] : text;
}

const FENCE_TYPES = {
  '(': 'paren', ')': 'paren', '[': 'brack', ']': 'brack', '{': 'brace', '}': 'brace',
  '⟨': 'abrack', '⟩': 'abrack', '⌊': 'floor', '⌋': 'floor', '⌈': 'ceil', '⌉': 'ceil',
  '|': 'bar', '‖': 'dbar',
};

function fenceObject(props, slots, options) {
  const left = normaliseDelimiter(props.left);
  const right = normaliseDelimiter(props.right);
  const bodyNodes = [];
  const rawSlots = slots || [];
  if (rawSlots.length <= 1) bodyNodes.push(...conv(rawSlots[0] || [], options));
  else {
    for (let i = 0; i < rawSlots.length; i += 1) {
      if (i > 0) bodyNodes.push(...charObjectsFor(props.middle || '|', options));
      bodyNodes.push(...conv(rawSlots[i] || [], options));
    }
  }
  let type = null;
  if (left && right && FENCE_TYPES[left] && FENCE_TYPES[left] === FENCE_TYPES[right]) type = FENCE_TYPES[left];
  else if (left && !right && FENCE_TYPES[left]) type = FENCE_TYPES[left];
  else if (!left && right && FENCE_TYPES[right]) type = FENCE_TYPES[right];
  if (!type) {
    const out = [];
    if (left) out.push(...charObjectsFor(left, options));
    out.push(...bodyNodes);
    if (right) out.push(...charObjectsFor(right, options));
    return out;
  }
  const selectors = [];
  if (left && !right) selectors.push('l');
  else if (!left && right) selectors.push('r');
  return [{ type, category: 'template', sequential: true, selectors, slots: [bodyNodes] }];
}

const ACCENT_TYPES = {
  hat: { type: 'hat' },
  widehat: { type: 'hat' },
  tilde: { type: 'tilde' },
  widetilde: { type: 'tilde' },
  vec: { type: 'vec' },
  overline: { type: 'obar' },
  bar: { type: 'obar' },
  underline: { type: 'ubar' },
  dot: { type: 'edot', emb: true },
  ddot: { type: 'edot', selectors: ['2'], emb: true },
  dddot: { type: 'edot', selectors: ['3'], emb: true },
  ddddot: { type: 'edot', selectors: ['4'], emb: true },
  check: { type: 'edot', emb: true },
  breve: { type: 'eubar', emb: true },
  acute: { type: 'eprime', emb: true },
  grave: { type: 'eprime', selectors: ['2'], emb: true },
  overrightarrow: { type: 'vec' },
  overleftarrow: { type: 'vec', selectors: ['l'] },
  overleftrightarrow: { type: 'vec', selectors: ['lr'] },
  mathring: { type: 'edot', emb: true },
  not: { type: 'enot', emb: true },
};

function accentObject(props, slots, options) {
  const kind = props.kind || props.name || 'hat';
  const base = conv(slots[0] || [], options);
  const entry = ACCENT_TYPES[kind];
  if (!entry) return null;
  if (entry.emb) {
    return [{
      type: entry.type,
      category: 'emb',
      selectors: entry.selectors || [],
      contentNodes: base,
      slots: [base],
      sequential: false,
    }];
  }
  return [{
    type: entry.type,
    category: 'template',
    sequential: true,
    selectors: entry.selectors || [],
    slots: [base],
  }];
}

function overunderObject(props, slots, options) {
  const kind = props.kind || 'overline';
  const base = slots[0] || [];
  const annotation = slots[1] || [];
  if (kind === 'overline') {
    return [{ type: 'obar', category: 'template', sequential: true, selectors: [], slots: [conv(base, options)] }];
  }
  if (kind === 'underline') {
    return [{ type: 'ubar', category: 'template', sequential: true, selectors: [], slots: [conv(base, options)] }];
  }
  if (kind === 'overbrace') {
    return [{ type: 'hbrace', category: 'template', sequential: true, selectors: ['t'], slots: [conv(base, options), conv(annotation, options)] }];
  }
  if (kind === 'underbrace') {
    return [{ type: 'hbrace', category: 'template', sequential: true, selectors: [], slots: [conv(base, options), conv(annotation, options)] }];
  }
  if (kind === 'overset' || kind === 'stackrel') {
    return [{ type: 'lim', category: 'template', sequential: true, selectors: ['t'], slots: [conv(base, options), [], conv(annotation, options)] }];
  }
  if (kind === 'underset') {
    return [{ type: 'lim', category: 'template', sequential: true, selectors: [], slots: [conv(base, options), conv(annotation, options), []] }];
  }
  if (kind === 'overleftarrow') {
    return [{ type: 'vec', category: 'template', sequential: true, selectors: ['l'], slots: [conv(base, options)] }];
  }
  if (kind === 'overrightarrow') {
    return [{ type: 'vec', category: 'template', sequential: true, selectors: [], slots: [conv(base, options)] }];
  }
  return null;
}

function arrowObject(props, slots, options) {
  const kind = props.kind || 'rightarrow';
  const above = conv(slots[0] || [], options);
  const below = conv(slots[1] || [], options);
  const selectors = [];
  if (kind === 'leftarrow' || kind === 'longleftarrow') selectors.push('l');
  else if (kind === 'leftrightarrow' || kind === 'longleftrightarrow') selectors.push('lr');
  else if (kind === 'leftleftarrows' || kind === 'rightrightarrows') selectors.push('2');
  if (above.length && below.length) selectors.push('tb');
  else if (!above.length && below.length) selectors.push('b');
  return [{ type: 'arrow', category: 'template', sequential: true, selectors, slots: [above, below] }];
}

function matrixObject(node, options) {
  const rows = node.rows || [];
  const props = node.props || {};
  const align = props.align || node.align || 'c';
  const matrowObjects = rows.map((row, rowIndex) => {
    const cells = Array.isArray(row) ? row : (row.cells || []);
    const cellObjects = cells.map((cell, cellIndex) => ({
      type: 'matelem',
      category: 'container',
      selectors: [...(cellIndex === cells.length - 1 ? ['last'] : []), align],
      contentNodes: conv(Array.isArray(cell) ? cell : [], options),
    }));
    return {
      type: 'matrow',
      category: 'container',
      selectors: rowIndex === rows.length - 1 ? ['last'] : [],
      contentNodes: cellObjects,
    };
  });
  const matrixObj = {
    type: 'matrix',
    category: 'container',
    selectors: align === 'l' || align === 'r' || align === 'c' ? [align] : [],
    contentNodes: matrowObjects,
  };
  const fence = props.fence;
  const fenceType = { paren: 'paren', bracket: 'brack', brace: 'brace', bar: 'bar', norm: 'dbar' }[fence];
  if (fenceType) {
    return [{ type: fenceType, category: 'template', sequential: true, selectors: [], slots: [[matrixObj]] }];
  }
  return [matrixObj];
}

function pileObject(node, options) {
  const props = node.props || {};
  const rows = node.type === 'lines' ? (node.lines || []) : (node.rows || []);
  const align = props.align || node.align || 'c';
  const selectors = [];
  if (props.limit && (rows.length === 2 || rows.length === 3)) {
    selectors.push('lim', String(rows.length));
    if (align === 'l' || align === 'c' || align === 'r') selectors.push(align);
  } else {
    if (options.topLevel) selectors.push('t');
    if (align === 'l' || align === 'c' || align === 'r' || align === 'al') selectors.push(align);
  }
  return [{
    type: 'pile',
    category: 'template',
    sequential: true,
    selectors,
    slots: rows.map(row => conv(Array.isArray(row) ? row : [], options)),
  }];
}

function templateObject(node, options) {
  const name = node.template || node.type;
  const props = node.props || {};
  const slots = Array.isArray(node.slots) ? node.slots : [];
  switch (name) {
    case 'frac': {
      const selectors = [];
      if (props.variant === 'slash' || props.variant === 'sl') selectors.push('sl');
      if (props.small) selectors.push('sm');
      return [{ type: 'frac', category: 'template', sequential: true, selectors, slots: [conv(slots[0] || [], options), conv(slots[1] || [], options)] }];
    }
    case 'binom': {
      const frac = { type: 'frac', category: 'template', sequential: true, selectors: [], slots: [conv(slots[0] || [], options), conv(slots[1] || [], options)] };
      return [{ type: 'paren', category: 'template', sequential: true, selectors: [], slots: [[frac]] }];
    }
    case 'root': {
      const hasIndex = props.index === true || slots.length > 1 && (slots[1] || []).length > 0;
      return [{
        type: 'root',
        category: 'template',
        sequential: true,
        selectors: hasIndex ? ['nth'] : [],
        slots: hasIndex ? [conv(slots[0] || [], options), conv(slots[1] || [], options)] : [conv(slots[0] || [], options)],
      }];
    }
    case 'scripts':
      return scriptsObjects(slots, props, options);
    case 'nary':
      return naryObjects(slots, props, options);
    case 'fence':
      return fenceObject(props, slots, options);
    case 'accent': {
      const built = accentObject(props, slots, options);
      if (built) return built;
      throw new TDLError(`Unsupported accent "${props.kind || ''}" in TDL translation`, { code: 'unsupported_node', object: `accent ${props.kind || ''}` });
    }
    case 'overunder': {
      const built = overunderObject(props, slots, options);
      if (built) return built;
      throw new TDLError(`Unsupported over/under template "${props.kind || ''}" in TDL translation`, { code: 'unsupported_node', object: `overunder ${props.kind || ''}` });
    }
    case 'arrow':
      return arrowObject(props, slots, options);
    case 'box':
      return [{ type: 'box', category: 'template', sequential: true, selectors: [], slots: [conv(slots[0] || [], options)] }];
    case 'strike':
      return [{ type: 'estrike', category: 'emb', selectors: props.kind === 'double' ? ['m'] : [], contentNodes: conv(slots[0] || [], options), slots: [conv(slots[0] || [], options)], sequential: false }];
    case 'longdiv': {
      const hasLower = (slots[1] || []).length > 0;
      return [{
        type: 'ldiv',
        category: 'template',
        sequential: true,
        selectors: hasLower ? [] : ['nq'],
        slots: [conv(slots[0] || [], options), conv(slots[1] || [], options)],
      }];
    }
    case 'phantom':
      throw new TDLError('Phantom templates cannot be expressed as TDL translation rules', { code: 'unsupported_node', object: 'phantom' });
    case 'chem-formula':
    case 'chem-equation':
      throw new TDLError('Chemistry structures cannot be expressed as TDL translation rules', { code: 'unsupported_node', object: name });
    default: {
      const custom = name || node.type;
      if (!custom) throw new TDLError('Unknown template node in TDL translation', { code: 'unsupported_node', object: 'template' });
      return [{
        type: custom,
        category: 'template',
        sequential: true,
        selectors: [],
        slots: slots.map(slot => conv(Array.isArray(slot) ? slot : [], options)),
      }];
    }
  }
}

function objectsFromNode(node, options = {}) {
  if (node === null || node === undefined) return [];
  if (typeof node === 'string') return charObjectsFor(node, options);
  if (Array.isArray(node)) return objectsFromSequence(node, options);
  if (node.type === 'row') return objectsFromSequence(node.children || [], options);
  if (node.type === 'char') {
    return charObjectsFor(node.value ?? node.char ?? '', {
      mode: node.role === 'text' ? 'textmode' : 'mathmode',
      embellished: !!node.props?.embellishment,
    });
  }
  if (node.type === 'text') {
    if (node.role === 'function') {
      return [{ type: 'func', category: 'func', name: String(node.text ?? ''), selectors: [] }];
    }
    return charObjectsFor(node.text ?? '', { mode: node.role === 'text' ? 'textmode' : 'mathmode' });
  }
  if (node.type === 'space') {
    const code = SPACE_CODES[node.width] ?? SPACE_CODES.thin;
    return [{ type: 'char', category: 'char', code, charText: String.fromCodePoint(code), mode: 'mathmode', styleName: null, selectors: [] }];
  }
  if (node.type === 'matrix') return matrixObject(node, options);
  if (node.type === 'pile' || node.type === 'lines') return pileObject(node, options);
  if (node.type === 'template' || node.type === 'accent' || node.type === 'overunder' || node.type === 'fence' || node.type === 'arrow' || node.type === 'box' || node.type === 'strike') {
    return templateObject(node, options);
  }
  if (node.type === 'chem-structure' || node.type === 'orbital' || node.type === 'lewis') {
    throw new TDLError(`Node type "${node.type}" cannot be expressed as TDL translation rules`, { code: 'unsupported_node', object: node.type });
  }
  throw new TDLError(`Unsupported AST node "${node.type || 'unknown'}" in TDL translation`, { code: 'unsupported_node', object: String(node.type || 'unknown') });
}

function objectsFromSequence(nodes, options = {}) {
  const out = [];
  const list = Array.isArray(nodes) ? nodes : [nodes];
  let i = 0;
  while (i < list.length) {
    const node = list[i];
    if (!node) { i += 1; continue; }
    const isTextRun = (node.type === 'text' && node.role !== 'function')
      || (node.type === 'char' && (node.role === 'text' || node.role === 'mono' || node.role === 'sans'));
    const isVectorRun = node.type === 'char' && node.role === 'vector';
    if (isTextRun || isVectorRun) {
      const style = isVectorRun ? 'vector' : 'text';
      const group = [];
      while (i < list.length) {
        const current = list[i];
        const same = isVectorRun
          ? current && current.type === 'char' && current.role === 'vector'
          : current && ((current.type === 'text' && current.role !== 'function') || (current.type === 'char' && (current.role === 'text' || current.role === 'mono' || current.role === 'sans')));
        if (!same) break;
        group.push(current);
        i += 1;
      }
      out.push(runObject(style, group, options));
      continue;
    }
    out.push(...objectsFromNode(node, options));
    i += 1;
  }
  return out;
}

/** Convert a Formularly AST document or node into the TDL object tree. */
export function astToTDLObjects(docOrNode, options = {}) {
  let doc;
  if (Array.isArray(docOrNode)) doc = { type: 'math', style: 'display', children: docOrNode };
  else if (docOrNode && docOrNode.type === 'math') doc = docOrNode;
  else if (docOrNode && docOrNode.type === 'row') doc = { type: 'math', style: 'display', children: docOrNode.children || [] };
  else if (docOrNode) doc = { type: 'math', style: 'display', children: [docOrNode] };
  else doc = { type: 'math', style: 'display', children: [] };
  const children = objectsFromSequence(doc.children || [], { ...options, topLevel: true });
  const selectors = [];
  if (options.eqnData != null) selectors.push('eqndata');
  if (doc.style === 'inline' || options.inline) selectors.push('inline');
  return { type: 'eqn', category: 'container', selectors, contentNodes: children, contentContext: 't' };
}

export default {
  parseTDL,
  inspectTDL,
  createTDLTranslator,
  translateWithTDL,
  TDLTranslator,
  astToTDLObjects,
  TDLParseError,
  TDLError,
  TDLUnsupportedError,
  TDL_DEFAULT_SETTINGS,
};

// A small YAML reader for GitHub Actions workflows.
//
// The workflows use a deliberately plain subset of YAML: block mappings,
// block sequences, flow lists and maps on one line, quoted and plain
// scalars, comments and literal/folded block scalars. Parsing that subset
// here keeps the workflow checks dependency-free on every runner.

function indentOf(line) {
  let count = 0;
  while (count < line.length && line[count] === ' ') count += 1;
  return count;
}

function isIgnorable(line) {
  const text = line.trim();
  return text === '' || text.startsWith('#');
}

function stripComment(value) {
  let quote = '';
  for (let index = 0; index < value.length; index += 1) {
    const char = value[index];
    if (quote) {
      if (char === quote) {
        if (quote === "'" && value[index + 1] === "'") index += 1;
        else quote = '';
      } else if (quote === '"' && char === '\\') {
        index += 1;
      }
      continue;
    }
    if (char === "'" || char === '"') {
      quote = char;
      continue;
    }
    if (char === '#' && (index === 0 || /\s/.test(value[index - 1]))) {
      return value.slice(0, index).trimEnd();
    }
  }
  return value.trimEnd();
}

function splitTopLevel(text, separator) {
  const parts = [];
  let current = '';
  let depth = 0;
  let quote = '';
  for (let index = 0; index < text.length; index += 1) {
    const char = text[index];
    if (quote) {
      current += char;
      if (char === quote) {
        if (quote === "'" && text[index + 1] === "'") {
          current += text[index + 1];
          index += 1;
        } else {
          quote = '';
        }
      } else if (quote === '"' && char === '\\' && index + 1 < text.length) {
        current += text[index + 1];
        index += 1;
      }
      continue;
    }
    if (char === "'" || char === '"') {
      quote = char;
      current += char;
      continue;
    }
    if (char === '[' || char === '{') depth += 1;
    if (char === ']' || char === '}') depth -= 1;
    if (char === separator && depth === 0) {
      parts.push(current);
      current = '';
      continue;
    }
    current += char;
  }
  parts.push(current);
  return parts;
}

function parseScalar(raw) {
  let text = stripComment(String(raw)).trim();
  if (text === '') return null;
  if (text.startsWith("'") && text.endsWith("'") && text.length >= 2) {
    return text.slice(1, -1).replace(/''/g, "'");
  }
  if (text.startsWith('"') && text.endsWith('"') && text.length >= 2) {
    try {
      return JSON.parse(text);
    } catch {
      return text.slice(1, -1);
    }
  }
  if (text.startsWith('[') && text.endsWith(']')) {
    const inner = text.slice(1, -1).trim();
    if (!inner) return [];
    return splitTopLevel(inner, ',').map((part) => parseScalar(part));
  }
  if (text.startsWith('{') && text.endsWith('}')) {
    const inner = text.slice(1, -1).trim();
    const result = {};
    if (!inner) return result;
    for (const part of splitTopLevel(inner, ',')) {
      const piece = part.trim();
      if (!piece) continue;
      const colon = piece.indexOf(':');
      if (colon < 0) {
        result[String(parseScalar(piece))] = null;
        continue;
      }
      const key = String(parseScalar(piece.slice(0, colon)));
      result[key] = parseScalar(piece.slice(colon + 1));
    }
    return result;
  }
  if (/^(?:true|True|TRUE)$/.test(text)) return true;
  if (/^(?:false|False|FALSE)$/.test(text)) return false;
  if (/^(?:null|Null|NULL|~)$/.test(text)) return null;
  if (/^-?\d+$/.test(text)) return Number(text);
  if (/^-?\d*\.\d+$/.test(text)) return Number(text);
  return text;
}

const KEY_RE = /^([A-Za-z0-9_./-]+)\s*:(?:\s+(.*)|\s*)$/;

class Reader {
  constructor(text) {
    this.lines = String(text).replace(/^\uFEFF/, '').split(/\r?\n/);
    this.pos = 0;
  }

  peek() {
    while (this.pos < this.lines.length && isIgnorable(this.lines[this.pos])) this.pos += 1;
    if (this.pos >= this.lines.length) return null;
    const raw = this.lines[this.pos];
    const indent = indentOf(raw);
    return { raw, indent, content: raw.slice(indent).trimEnd() };
  }

  parseBlock(minIndent) {
    const next = this.peek();
    if (!next || next.indent < minIndent) return null;
    if (next.content === '-' || next.content.startsWith('- ')) return this.parseSequence(next.indent);
    return this.parseMapping(next.indent);
  }

  parseMappingEntries(target, indent) {
    for (;;) {
      const next = this.peek();
      if (!next) break;
      if (next.indent !== indent) {
        if (next.indent < indent) break;
        throw new Error(`unexpected indentation at line ${this.pos + 1}: ${next.raw}`);
      }
      if (next.content === '-' || next.content.startsWith('- ')) break;
      const match = KEY_RE.exec(next.content);
      if (!match) throw new Error(`expected a mapping key at line ${this.pos + 1}: ${next.raw}`);
      const key = match[1];
      const rest = (match[2] ?? '').trim();
      this.pos += 1;
      target[key] = this.parseValue(rest, indent);
    }
    return target;
  }

  parseMapping(indent) {
    return this.parseMappingEntries({}, indent);
  }

  parseValue(rest, keyIndent) {
    if (rest === '') {
      const next = this.peek();
      if (next && next.indent > keyIndent) return this.parseBlock(keyIndent + 1);
      return null;
    }
    if (/^[|>][+-]?$/.test(rest)) return this.parseBlockScalar(rest, keyIndent);
    return parseScalar(rest);
  }

  parseBlockScalar(header, keyIndent) {
    const collected = [];
    while (this.pos < this.lines.length) {
      const raw = this.lines[this.pos];
      if (raw.trim() === '') {
        collected.push('');
        this.pos += 1;
        continue;
      }
      if (indentOf(raw) <= keyIndent) break;
      collected.push(raw);
      this.pos += 1;
    }
    let minIndent = Infinity;
    for (const raw of collected) {
      if (raw.trim() === '') continue;
      minIndent = Math.min(minIndent, indentOf(raw));
    }
    if (!Number.isFinite(minIndent)) minIndent = keyIndent + 1;
    const lines = collected.map((raw) => (raw.trim() === '' ? '' : raw.slice(minIndent)));
    while (lines.length && lines[lines.length - 1] === '' && !header.endsWith('+')) lines.pop();
    let text;
    if (header.startsWith('>')) {
      const folded = [];
      for (const line of lines) {
        if (line === '') folded.push('\n');
        else if (folded.length && !folded[folded.length - 1].endsWith('\n')) folded.push(` ${line}`);
        else folded.push(line);
      }
      text = folded.join('');
    } else {
      text = lines.join('\n');
    }
    if (header.endsWith('-')) return text;
    return `${text}\n`;
  }

  parseSequence(indent) {
    const items = [];
    for (;;) {
      const next = this.peek();
      if (!next || next.indent !== indent) break;
      if (!(next.content === '-' || next.content.startsWith('- '))) break;
      const raw = next.raw;
      const afterDash = raw.slice(indent + 1);
      const gap = afterDash.length - afterDash.trimStart().length;
      const mapIndent = indent + 1 + gap;
      const rest = next.content === '-' ? '' : next.content.slice(2).trimStart();
      this.pos += 1;
      if (rest === '') {
        const nested = this.peek();
        if (nested && nested.indent > indent) items.push(this.parseBlock(indent + 1));
        else items.push(null);
        continue;
      }
      const match = KEY_RE.exec(rest);
      if (match && !rest.startsWith("'") && !rest.startsWith('"') && !rest.startsWith('{') && !rest.startsWith('[')) {
        const item = {};
        const key = match[1];
        const value = (match[2] ?? '').trim();
        item[key] = this.parseValue(value, mapIndent);
        this.parseMappingEntries(item, mapIndent);
        items.push(item);
      } else {
        items.push(parseScalar(rest));
      }
    }
    return items;
  }
}

/** Parse a workflow document into plain JavaScript values. */
export function parseYaml(text) {
  const reader = new Reader(text);
  return reader.parseBlock(0);
}

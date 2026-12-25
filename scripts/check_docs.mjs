#!/usr/bin/env node
/**
 * Documentation consistency check for Formularly.
 *
 * Verifies that the documentation matches the repository:
 *
 * - every code fence is closed;
 * - every local Markdown link and image target exists and, when it has a
 *   #fragment, the heading anchor exists in the target document;
 * - repository paths written in inline code or code blocks exist;
 * - commands use real executables, scripts, subcommands and options
 *   (`formularly` against the CLI definition in native/crates/formularly-cli,
 *   cargo, node, npm, make, sh/bash, PowerShell -File and relative scripts);
 * - user guides do not tell people to run a Python interpreter (the installed
 *   application is native and needs no Python);
 * - four-part version strings match the product version in
 *   native/crates/formularly-core/src/lib.rs;
 * - the installation guide covers the supported systems and the documented
 *   defaults (ports, certificate names, health endpoint, environment
 *   variables) are present.
 *
 * Usage:
 *   node scripts/check_docs.mjs [--root DIR] [--overlay DIR] [--all] [--json]
 *                               [--strict] [--selftest]
 *
 * --overlay DIR reads documents from DIR first (same relative layout as the
 * repository) while resolving links and paths against the repository root.
 * --all checks README.md and every Markdown file under docs/ instead of the
 * default release documents.
 * --strict treats warnings as failures.
 * --selftest runs the built-in fixture tests and exits.
 */
import { existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { dirname, join, posix, relative, resolve, sep } from 'node:path';
import { fileURLToPath } from 'node:url';
import process from 'node:process';

const SCRIPT_DIR = dirname(fileURLToPath(import.meta.url));

export const DEFAULT_DOCS = [
  'docs/INSTALL.md',
  'docs/TROUBLESHOOTING.md',
  'docs/STORAGE.md',
  'docs/OFFLINE-INSTALL.md',
  'docs/SIGNING.md',
  'docs/ICONS.md',
];

// Documents people read to install and run the application. They must not
// require a Python interpreter.
const USER_DOCS = new Set([
  'docs/INSTALL.md',
  'docs/TROUBLESHOOTING.md',
  'docs/STORAGE.md',
  'docs/OFFLINE-INSTALL.md',
  'README.md',
]);

const COMMAND_LANGS = new Set(['bash', 'sh', 'shell', 'zsh', 'console', 'powershell', 'pwsh', 'bat', 'cmd']);

// Built-in description of the `formularly` command line. When the native CLI
// sources list their options explicitly, those are merged in as well.
const GLOBAL_FLAGS = ['--help', '-h', '--version', '-V'];
const SERVE_FLAGS = ['--host', '--port', '--https', '--open', '--mcp-port', '--quiet', '--no-window', '--no-browser', '--browser', '--new-instance', '--app-dir', '--repo'];
const CLI_SPEC = {
  serve: SERVE_FLAGS,
  export: ['--format', '--latex', '--ast-file', '--input', '--out', '--anchor', '--title', '--description', '--numbered', '--fontsize', '--dpi', '--color', '--picture', '--word-equations', '--quiet', '--json'],
  convert: ['--anchor', '--out', '--format', '--in-place', '--id', '--quiet', '--json'],
  update: ['--id', '--latex', '--input', '--out', '--in-place', '--quiet', '--json'],
  inspect: ['--json', '--quiet'],
  validate: ['--json', '--quiet'],
  renumber: ['--template', '--out', '--in-place', '--quiet', '--json'],
  format: ['--size', '--color', '--out', '--in-place', '--regenerate', '--quiet', '--json'],
  reconcile: ['--out', '--in-place', '--quiet', '--json'],
  'to-word-equations': ['--id', '--out', '--quiet', '--json'],
  selftest: ['--json', '--verbose', '--quiet'],
  mcp: ['--stdio', '--http', '--port', '--host', '--call', '--list-tools', '--quiet'],
  open: ['--mode', '--print-url', '--new-instance', '--quiet'],
  office: ['--json', '--https', '--strict', '--skip-protocol', '--live', '--port', '--base-url', '--force', '--system', '--trust-cert', '--out-dir', '--quiet'],
  doctor: ['--install-dir', '--scope', '--snapshot', '--plan', '--check-ole', '--data-dir', '--expect-version', '--skip-files', '--skip-registry', '--json'],
  examples: ['--out', '--quiet'],
  install: ['--user', '--system', '--quiet'],
};
const CONVERT_COMMANDS = ['to-own', 'to-word'];
const OFFICE_COMMANDS = {
  cert: ['ensure', 'trust', 'untrust', 'status', 'verify', 'export'],
  doctor: [],
  sideload: ['install', 'status', 'uninstall'],
  catalog: ['install', 'remove', 'status'],
};
const ROOT_FILES = new Set([
  'README.md', 'LICENSE', 'Cargo.toml', 'Cargo.lock', 'package.json', 'Makefile',
  'THIRD_PARTY_NOTICES.md', 'formularly.cmd', 'formularly.sh',
  'Formularly.command', '.gitignore',
]);
const PATH_PREFIXES = [
  'app', 'assets', 'data', 'desktop', 'docs', 'examples', 'integrations', 'native',
  'office', 'packaging', 'scripts', 'tests', '.github',
];
// Build outputs and generated locations that need not exist in a clean tree.
const SKIP_PATH_PREFIXES = ['dist/', 'target/', 'third_party/', 'node_modules/', '.cargo/'];
const VERSION_SKIP_PREFIXES = ['2.5.29.', '2.5.4.', '1.2.840.', '1.3.6.', '0.9.2342.'];

const SYSTEM_TOOLS = new Set([
  'apt', 'bash', 'cat', 'cd', 'certutil', 'certutil.exe', 'chmod', 'codesign', 'cp', 'curl',
  'ditto', 'dpkg-deb', 'echo', 'gpg', 'gtk-update-icon-cache', 'hdiutil', 'ie4uinit',
  'install', 'ln', 'lsof', 'mkdir', 'minisign', 'netstat', 'notarytool', 'open', 'osslsigncode',
  'pkgutil', 'productsign', 'rm', 'security', 'shasum', 'sha256sum', 'sha512sum', 'signtool',
  'signtool.exe', 'spctl', 'stapler', 'start', 'sudo', 'taskkill', 'uname', 'xdg-mime',
  'xdg-open', 'xcrun', 'Get-FileHash', 'Get-AuthenticodeSignature', 'Import-PfxCertificate',
  'New-Item', 'Set-ItemProperty', 'Get-ItemProperty', 'Test-Path', 'Write-Output', 'Copy-Item',
  'Remove-Item', 'New-Object', 'Format-List', 'Format-Table', 'Out-Null', 'Select-Object',
  'Where-Object', 'ForEach-Object', 'Get-ChildItem', 'Set-Location', 'Out-String',
]);

function parseArgs(argv) {
  const args = { root: resolve(SCRIPT_DIR, '..'), overlays: [], all: false, json: false, strict: false, selftest: false };
  for (let i = 0; i < argv.length; i += 1) {
    const a = argv[i];
    if (a === '--root') args.root = resolve(argv[++i] ?? '');
    else if (a === '--overlay') args.overlays.push(resolve(argv[++i] ?? ''));
    else if (a === '--all') args.all = true;
    else if (a === '--json') args.json = true;
    else if (a === '--strict') args.strict = true;
    else if (a === '--selftest') args.selftest = true;
    else if (a === '--help' || a === '-h') {
      console.log('Usage: node scripts/check_docs.mjs [--root DIR] [--overlay DIR]... [--all] [--json] [--strict] [--selftest]');
      process.exit(0);
    } else {
      console.error(`unknown option: ${a}`);
      process.exit(2);
    }
  }
  return args;
}

function readText(file) {
  return readFileSync(file, 'utf8');
}

function readProductVersion(root) {
  const lib = join(root, 'native/crates/formularly-core/src/lib.rs');
  if (existsSync(lib)) {
    const m = readText(lib).match(/PRODUCT_VERSION\s*:\s*&str\s*=\s*"([^"]+)"/);
    if (m) return { version: m[1], source: 'native/crates/formularly-core/src/lib.rs' };
  }
  const pkg = join(root, 'package.json');
  if (existsSync(pkg)) {
    try {
      const v = JSON.parse(readText(pkg)).version;
      if (v) return { version: String(v), source: 'package.json' };
    } catch { /* ignore */ }
  }
  return { version: null, source: null };
}

function makeContext(root, overlays = []) {
  const rootResolved = resolve(root);
  const overlayList = overlays.map((o) => resolve(o));
  const firstOverlay = (rel) => overlayList.find((o) => existsSync(join(o, rel))) ?? null;
  const inOverlay = (rel) => firstOverlay(rel) !== null;
  const read = (rel) => {
    const o = firstOverlay(rel);
    if (o) return readText(join(o, rel));
    const p = join(rootResolved, rel);
    return existsSync(p) ? readText(p) : null;
  };
  const exists = (rel) => inOverlay(rel) || existsSync(join(rootResolved, rel));
  const realFile = (rel) => {
    const o = firstOverlay(rel);
    return o ? join(o, rel) : join(rootResolved, rel);
  };
  const listDocs = () => {
    const out = [];
    const readme = 'README.md';
    if (exists(readme)) out.push(readme);
    const names = new Set();
    const dirs = [join(rootResolved, 'docs'), ...overlayList.map((o) => join(o, 'docs'))];
    for (const dir of dirs) {
      if (!existsSync(dir)) continue;
      for (const n of readdirSync(dir)) if (n.endsWith('.md')) names.add(n);
    }
    for (const n of [...names].sort()) out.push(`docs/${n}`);
    return out;
  };
  const cliSource = () => {
    let text = '';
    const roots = [rootResolved, ...overlayList];
    for (const base of roots.map((r) => join(r, 'native/crates/formularly-cli/src'))) {
      if (!existsSync(base)) continue;
      const walk = (dir) => {
        for (const entry of readdirSync(dir, { withFileTypes: true })) {
          const full = join(dir, entry.name);
          if (entry.isDirectory()) walk(full);
          else if (entry.name.endsWith('.rs')) text += readText(full) + '\n';
        }
      };
      walk(base);
    }
    return text;
  };
  return { root: rootResolved, overlays: overlayList, inOverlay, read, exists, realFile, listDocs, cliSource };
}

function stripInlineCode(text) {
  return text.replace(/`[^`\n]*`/g, (m) => ' '.repeat(m.length));
}

function withoutFences(text) {
  return text.replace(/^```[^\n]*\n[\s\S]*?^```\s*$/gm, (m) => m.replace(/[^\n]/g, ' '));
}

function splitFences(text) {
  const fences = [];
  const lines = text.split('\n');
  let open = null;
  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i];
    const m = line.match(/^\s*```([^\s`]*)\s*$/);
    if (m) {
      if (open) {
        fences.push({ lang: open.lang, startLine: open.startLine, endLine: i + 1, content: open.lines.join('\n') });
        open = null;
      } else {
        open = { lang: (m[1] || '').toLowerCase(), startLine: i + 1, lines: [] };
      }
    } else if (open) {
      open.lines.push(line);
    }
  }
  return { fences, unclosed: open ? open.startLine : null };
}

function slugify(heading) {
  return heading
    .trim()
    .toLowerCase()
    .replace(/`([^`]*)`/g, '$1')
    .replace(/<[^>]+>/g, '')
    .replace(/[^\p{L}\p{N}\s_-]/gu, '')
    .replace(/\s+/g, '-');
}

function anchorsIn(markdown) {
  const slugs = new Set();
  const counts = new Map();
  let inFence = false;
  for (const line of markdown.split('\n')) {
    if (/^\s*```/.test(line)) { inFence = !inFence; continue; }
    if (inFence) continue;
    const h = line.match(/^(#{1,6})\s+(.*?)\s*#*\s*$/);
    if (h) {
      const base = slugify(h[2]);
      const n = counts.get(base) ?? 0;
      counts.set(base, n + 1);
      slugs.add(n === 0 ? base : `${base}-${n}`);
      continue;
    }
    const anchor = line.match(/<a\s[^>]*(?:id|name)=["']([^"']+)["']/i);
    if (anchor) slugs.add(anchor[1]);
  }
  return slugs;
}

function decodeEntities(s) {
  return s.replace(/&amp;/g, '&');
}

function checkLinks(ctx, rel, text, docCache, errors, warnings) {
  const stats = { links: 0, anchors: 0 };
  const clean = withoutFences(stripInlineCode(text));
  const re = /!?\[([^\]]*)\]\(([^)\s]+)(?:\s+"[^"]*")?\)/g;
  const docDir = posix.dirname(rel);
  let m;
  while ((m = re.exec(clean))) {
    const target = decodeEntities(m[2]);
    if (/^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(target)) continue;
    if (target.startsWith('#')) {
      stats.anchors += 1;
      const anchors = anchorsOf(rel, ctx, docCache, errors, warnings);
      if (anchors && !anchors.has(target.slice(1))) {
        errors.push(`${rel}: anchor #${target.slice(1)} not found in ${rel}`);
      }
      continue;
    }
    const hashAt = target.indexOf('#');
    const pathPart = hashAt >= 0 ? target.slice(0, hashAt) : target;
    const anchor = hashAt >= 0 ? target.slice(hashAt + 1) : '';
    if (!pathPart) continue;
    let decoded;
    try { decoded = decodeURIComponent(pathPart); } catch { decoded = pathPart; }
    const resolved = posix.normalize(posix.join(docDir === '.' ? '' : docDir, decoded));
    if (resolved.startsWith('..')) {
      errors.push(`${rel}: link target leaves the repository: ${target}`);
      continue;
    }
    stats.links += 1;
    if (!ctx.exists(resolved)) {
      errors.push(`${rel}: link target does not exist: ${target}`);
      continue;
    }
    if (anchor && resolved.toLowerCase().endsWith('.md')) {
      stats.anchors += 1;
      const anchors = anchorsOf(resolved, ctx, docCache, errors, warnings);
      if (anchors && !anchors.has(anchor)) {
        errors.push(`${rel}: anchor #${anchor} not found in ${resolved}`);
      }
    }
  }
  return stats;
}

const anchorCache = new Map();
function anchorsOf(rel, ctx, docCache, errors, warnings) {
  const key = `${(ctx.overlays ?? []).join('|')}|${ctx.root}|${rel}`;
  if (anchorCache.has(key)) return anchorCache.get(key);
  const content = ctx.read(rel);
  if (content === null) {
    anchorCache.set(key, null);
    return null;
  }
  const anchors = anchorsIn(content);
  anchorCache.set(key, anchors);
  return anchors;
}

function codeFragments(text) {
  const out = [];
  const { fences } = splitFences(text);
  for (const f of fences) if (f.lang !== 'html' && f.lang !== 'htm') out.push(f.content);
  const stripped = withoutFences(text);
  const re = /`([^`\n]+)`/g;
  let m;
  while ((m = re.exec(stripped))) out.push(m[1]);
  return out;
}

function cleanPathToken(raw) {
  let t = raw.trim();
  t = t.replace(/^[("'`]+/, '').replace(/[)"'`,.;:]+$/, '');
  if (!t) return null;
  if (/[<>*?{}…$|"']/.test(t) || t.includes('...')) return null;
  if (t.startsWith('http://') || t.startsWith('https://')) return null;
  t = t.replace(/\\/g, '/');
  while (t.startsWith('./')) t = t.slice(2);
  if (t.includes('node_modules/')) return null;
  if (SKIP_PATH_PREFIXES.some((p) => t === p.slice(0, -1) || t.startsWith(p))) return null;
  t = t.replace(/\/+$/, '');
  if (!t) return null;
  return t;
}

function checkPaths(ctx, rel, text, errors, warnings) {
  const seen = new Set();
  let checked = 0;
  const candidates = [];
  for (const fragment of codeFragments(text)) {
    const tokens = fragment.split(/[\s()`"'<>,;]+/);
    for (let tok of tokens) {
      tok = tok.replace(/[.]+$/, '');
      if (!tok) continue;
      let cleaned = cleanPathToken(tok);
      if (!cleaned) continue;
      // A path token may be followed by a flag or punctuation inside the same word.
      cleaned = cleaned.split(/[#?]/)[0].replace(/\/+$/, '');
      if (!cleaned) continue;
      const first = cleaned.split('/')[0];
      const isRoot = ROOT_FILES.has(cleaned);
      const looksLikePath = PATH_PREFIXES.includes(first) && cleaned.includes('/');
      if (!isRoot && !looksLikePath) continue;
      if (seen.has(cleaned)) continue;
      seen.add(cleaned);
      candidates.push(cleaned);
    }
  }
  for (const token of candidates) {
    checked += 1;
    if (!ctx.exists(token)) {
      errors.push(`${rel}: referenced path does not exist: ${token}`);
    }
  }
  return checked;
}

function tokenizeShell(line) {
  const tokens = [];
  let cur = '';
  let quote = '';
  const push = () => { if (cur !== '') { tokens.push(cur); cur = ''; } };
  for (let i = 0; i < line.length; i += 1) {
    const ch = line[i];
    if (quote) {
      if (ch === quote) quote = '';
      else cur += ch;
      continue;
    }
    if (ch === '"' || ch === "'") { quote = ch; continue; }
    if (/\s/.test(ch)) { push(); continue; }
    cur += ch;
  }
  push();
  return tokens;
}

function splitSegments(line) {
  const chunks = [];
  let cur = '';
  let quote = '';
  for (let i = 0; i < line.length; i += 1) {
    const ch = line[i];
    if (quote) {
      cur += ch;
      if (ch === quote) quote = '';
      continue;
    }
    if (ch === '"' || ch === "'") { quote = ch; cur += ch; continue; }
    if (ch === ';' || ch === '|' || ch === '&') {
      chunks.push(cur);
      cur = '';
      if ((ch === '|' || ch === '&') && line[i + 1] === ch) i += 1;
      continue;
    }
    cur += ch;
  }
  chunks.push(cur);
  return chunks.map((c) => c.trim()).filter(Boolean);
}

function stripComment(line) {
  let quote = '';
  for (let i = 0; i < line.length; i += 1) {
    const ch = line[i];
    if (quote) {
      if (ch === quote) quote = '';
      continue;
    }
    if (ch === '"' || ch === "'") { quote = ch; continue; }
    if (ch === '#' && (i === 0 || /\s/.test(line[i - 1]))) return line.slice(0, i);
  }
  return line;
}

function commandFact(ctx) {
  const cliSrc = ctx.cliSource();
  const sourceFlags = new Set([...cliSrc.matchAll(/"(?:--[a-z0-9][a-z0-9-]*|-[a-zA-Z])"/g)].map((m) => m[0].slice(1, -1)));
  const packageScripts = new Set();
  for (const rel of ['package.json', 'desktop/package.json']) {
    const content = ctx.read(rel);
    if (!content) continue;
    try {
      const data = JSON.parse(content);
      for (const name of Object.keys(data.scripts ?? {})) packageScripts.add(name);
    } catch { /* ignore */ }
  }
  const makeTargets = new Set();
  const makeSrc = ctx.read('Makefile') ?? '';
  for (const line of makeSrc.split('\n')) {
    const m = line.match(/^([A-Za-z0-9][A-Za-z0-9_.-]*)\s*:(?!=)/);
    if (m) makeTargets.add(m[1]);
  }
  return { sourceFlags, packageScripts, makeTargets, hasCliSource: cliSrc.trim().length > 60 };
}

function checkCommands(ctx, rel, text, facts, errors, warnings) {
  const stats = { commands: 0, lines: 0, python: 0 };
  const { fences } = splitFences(text);
  const userDoc = USER_DOCS.has(rel);
  for (const fence of fences) {
    if (!COMMAND_LANGS.has(fence.lang)) continue;
    const rawLines = fence.content.split('\n');
    const joined = [];
    let buffer = '';
    for (const raw of rawLines) {
      let line = raw.trimEnd();
      if (!line.trim()) { if (buffer) { joined.push(buffer); buffer = ''; } continue; }
      const trimmed = line.trimStart();
      if (trimmed.startsWith('#') || /^rem\s/i.test(trimmed)) continue;
      if (trimmed.startsWith('$ ')) line = trimmed.slice(2);
      else if (trimmed.startsWith('> ')) line = trimmed.slice(2);
      line = stripComment(line).trim();
      if (!line) continue;
      if (line.endsWith('\\') && !line.endsWith('\\\\')) { buffer += line.slice(0, -1).trim() + ' '; continue; }
      if (line.endsWith('`') && (fence.lang === 'powershell' || fence.lang === 'pwsh')) { buffer += line.slice(0, -1).trim() + ' '; continue; }
      buffer += line;
      joined.push(buffer);
      buffer = '';
    }
    if (buffer) joined.push(buffer);
    for (const line of joined) {
      for (const segment of splitSegments(line)) {
        let tokens = tokenizeShell(segment);
        while (tokens.length && /^[A-Za-z_][A-Za-z0-9_]*=/.test(tokens[0])) tokens = tokens.slice(1);
        if (!tokens.length) continue;
        stats.lines += 1;
        const first = tokens[0];
        const base = first.replace(/\\/g, '/').split('/').pop();
        if (base === 'formularly' || base === 'formularly.exe' || base === 'formularly.cmd' || base === 'formularly.sh' || base === 'Formularly.command') {
          stats.commands += 1;
          validateFormularly(ctx, rel, tokens, line, facts, errors, warnings);
          continue;
        }
        if (base === 'cargo' || base === 'cargo.exe') {
          stats.commands += 1;
          continue;
        }
        if (base === 'node' || base === 'node.exe') {
          stats.commands += 1;
          const rest = tokens.slice(1);
          for (let i = 0; i < rest.length; i += 1) {
            const tok = rest[i];
            if (tok.startsWith('-')) continue;
            if (tok.includes('*')) {
              const dir = tok.split('*')[0].replace(/\/$/, '');
              if (dir && !ctx.exists(dir)) errors.push(`${rel}: glob ${tok} matches no folder in: ${line}`);
              break;
            }
            if (/\.(mjs|js|cjs)$/.test(tok)) {
              if (!ctx.exists(tok.replace(/^\.\//, ''))) errors.push(`${rel}: script does not exist: ${tok}`);
              break;
            }
            break;
          }
          continue;
        }
        if (base === 'npm' || base === 'npm.cmd') {
          stats.commands += 1;
          if (tokens[1] === 'run' && tokens[2] && !tokens[2].includes('<') && !facts.packageScripts.has(tokens[2])) {
            errors.push(`${rel}: unknown npm script ${tokens[2]}: ${line}`);
          }
          continue;
        }
        if (base === 'make' || base === 'make.exe') {
          stats.commands += 1;
          const targets = tokens.slice(1).filter((t) => !t.startsWith('-') && !t.includes('='));
          for (const t of targets) {
            if (/[<>{}$]/.test(t)) continue;
            if (!facts.makeTargets.has(t)) errors.push(`${rel}: unknown Makefile target ${t}: ${line}`);
          }
          continue;
        }
        if (base === 'sh' || base === 'bash' || base === 'zsh') {
          stats.commands += 1;
          const script = tokens.slice(1).find((t) => !t.startsWith('-'));
          if (script && /[./]/.test(script) && !script.includes('<')) {
            const cleaned = script.replace(/^\.\//, '');
            if (!ctx.exists(cleaned)) errors.push(`${rel}: script does not exist: ${script}`);
          }
          continue;
        }
        if (base === 'powershell' || base === 'pwsh' || base === 'powershell.exe') {
          stats.commands += 1;
          const idx = tokens.findIndex((t) => /^-file$/i.test(t));
          if (idx >= 0 && tokens[idx + 1]) {
            const script = tokens[idx + 1].replace(/^\.\//, '').replace(/\.exe$/i, '.ps1');
            // Paths written with Windows separators are normalised for lookup.
            const normal = tokens[idx + 1].replace(/\\/g, '/').replace(/^\.\//, '');
            if (!ctx.exists(normal)) errors.push(`${rel}: script does not exist: ${tokens[idx + 1]}`);
          }
          continue;
        }
        if (/^(\.\/|\.\.\/)/.test(first) || /\.(sh|py|mjs|ps1|cmd|exe)$/i.test(first)) {
          stats.commands += 1;
          const normal = first.replace(/\\/g, '/').replace(/^\.\//, '');
          if (normal.includes('/') && !normal.includes('<')
              && !SKIP_PATH_PREFIXES.some((p) => normal.startsWith(p) || normal === p.slice(0, -1))
              && !ctx.exists(normal)) {
            errors.push(`${rel}: script does not exist: ${first}`);
          }
          continue;
        }
        if (base === 'cd') {
          stats.commands += 1;
          if (tokens[1] && !/^[~/%]|^[A-Za-z]:|^\.\./.test(tokens[1])) {
            const dir = tokens[1].replace(/\\/g, '/').replace(/^\.\//, '');
            if (!ctx.exists(dir)) errors.push(`${rel}: 'cd ${tokens[1]}' directory does not exist`);
          }
          continue;
        }
        if (/^(python|python3|python3\.\d+|py|pip|pip3)(\.exe)?$/i.test(base)) {
          stats.python += 1;
          const msg = `${rel}: documentation must not instruct a Python interpreter for the native application: ${line}`;
          if (userDoc) errors.push(msg);
          else warnings.push(`${msg} (development helper)`);
          continue;
        }
        if (SYSTEM_TOOLS.has(base)) {
          stats.commands += 1;
          continue;
        }
        if (/^\$/.test(first) || /^[A-Za-z_][A-Za-z0-9_]*$/.test(base)) {
          // PowerShell assignments and other shell snippets: not an error.
          continue;
        }
        warnings.push(`${rel}: unrecognised command ${first}: ${line}`);
      }
    }
  }
  return stats;
}

function validateFormularly(ctx, rel, tokens, line, facts, errors, warnings) {
  const args = tokens.slice(1);
  const allKnownFlags = new Set([...GLOBAL_FLAGS]);
  for (const list of Object.values(CLI_SPEC)) for (const f of list) allKnownFlags.add(f);
  const first = args[0];
  let subcommand = null;
  let rest;
  if (!first || first.startsWith('-')) {
    // With no command name `formularly` starts the server and accepts the serve options.
    subcommand = 'serve';
    rest = args;
  } else if (Object.prototype.hasOwnProperty.call(CLI_SPEC, first)) {
    subcommand = first;
    rest = args.slice(1);
  } else if (/[\\/.]/.test(first) || first.startsWith('formularly:')) {
    // Positional file or link: `formularly equation.eqe` / `formularly formularly://new`.
    rest = args.slice(1);
  } else {
    errors.push(`${rel}: unknown formularly subcommand ${first}: ${line}`);
    return;
  }
  if (subcommand === 'convert') {
    const action = rest[0];
    if (action && !action.startsWith('-') && CONVERT_COMMANDS.includes(action)) {
      rest = rest.slice(1);
    }
  }
  if (subcommand === 'office') {
    const action = rest[0];
    if (action && !action.startsWith('-')) {
      if (!Object.prototype.hasOwnProperty.call(OFFICE_COMMANDS, action)) {
        errors.push(`${rel}: unknown formularly office command ${action}: ${line}`);
        return;
      }
      const sub = rest[1];
      if (sub && !sub.startsWith('-') && !OFFICE_COMMANDS[action].includes(sub)) {
        errors.push(`${rel}: unknown formularly office ${action} command ${sub}: ${line}`);
        return;
      }
    }
  }
  const allowed = subcommand ? new Set([...GLOBAL_FLAGS, ...CLI_SPEC[subcommand]]) : new Set(GLOBAL_FLAGS);
  for (const tok of rest) {
    if (!tok.startsWith('-')) continue;
    const name = tok.split('=', 1)[0];
    if (name === '-') continue;
    if (!name.startsWith('--') && name.length > 2) continue;
    if (!allowed.has(name)) {
      if (!(facts.sourceFlags.size > 0 && facts.sourceFlags.has(name))) {
        errors.push(`${rel}: unknown option ${name} for formularly${subcommand ? ` ${subcommand}` : ''}: ${line}`);
      }
      continue;
    }
    if (facts.sourceFlags.size > 0 && !facts.sourceFlags.has(name)) {
      warnings.push(`${rel}: option ${name} is not present in the CLI source (native/crates/formularly-cli): ${line}`);
    }
  }
}

function checkVersions(rel, text, productVersion, errors) {
  let sites = 0;
  const lines = text.split('\n');
  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i];
    // A version may be followed by a file name (`0.3.0.5-win-x64.exe`) or end
    // a sentence; it must not be the first part of a longer dotted number.
    const re = /(?<![\d.])(\d+\.\d+\.\d+\.\d+)(?!\d|\.\d)/g;
    let m;
    while ((m = re.exec(line))) {
      const token = m[1];
      const parts = token.split('.').map(Number);
      if (parts.every((n) => n <= 255) && ['10', '127', '169', '172', '192'].includes(String(parts[0]))) continue;
      if (VERSION_SKIP_PREFIXES.some((p) => token.startsWith(p))) continue;
      const before = line.slice(0, m.index);
      if (/https?:\/\/\S*$/.test(before)) continue;
      // Change notes of an earlier release keep the release number in the file name.
      if (/CHANGES-$/.test(before)) continue;
      sites += 1;
      if (productVersion && token !== productVersion) {
        // Previous release numbers are allowed when the line clearly describes history.
        const history = /\b(?:from|since|older|previous|before|history|fixed in|upgraded from|written by|converted by|created by)\b/i.test(line);
        if (history) continue;
        errors.push(`${rel}:${i + 1}: version ${token} does not match product version ${productVersion}`);
      }
    }
  }
  return sites;
}

function checkFacts(ctx, docs, productVersion, errors, warnings) {
  let facts = 0;
  const all = [...docs.values()].join('\n');
  const install = docs.get('docs/INSTALL.md') ?? '';
  const troubleshooting = docs.get('docs/TROUBLESHOOTING.md') ?? '';
  const storage = docs.get('docs/STORAGE.md') ?? '';
  const installLower = install.toLowerCase();

  for (const topic of ['windows', 'macos', 'apple silicon', 'intel', 'linux', 'word', 'powerpoint', 'upgrading', 'uninstalling', 'offline']) {
    facts += 1;
    if (installLower && !installLower.includes(topic)) {
      errors.push(`docs/INSTALL.md does not cover ${JSON.stringify(topic)}`);
    }
  }
  if (install) {
    facts += 1;
    if (!install.includes('8443')) errors.push('docs/INSTALL.md does not mention the Office add-in HTTPS port 8443');
    facts += 1;
    if (!install.includes('8000')) errors.push('docs/INSTALL.md does not mention the default HTTP port 8000');
    facts += 1;
    if (!install.includes('localhost-cert.pem') || !install.includes('localhost-key.pem')) {
      errors.push('docs/INSTALL.md does not mention localhost-cert.pem and localhost-key.pem');
    }
    facts += 1;
    if (!install.includes('/api/health')) errors.push('docs/INSTALL.md does not mention the /api/health endpoint');
    facts += 1;
    if (!install.includes('FORMULARLY_HOME')) errors.push('docs/INSTALL.md does not mention FORMULARLY_HOME');
  }
  if (troubleshooting) {
    facts += 1;
    if (!troubleshooting.includes('8443')) errors.push('docs/TROUBLESHOOTING.md does not mention the Office add-in HTTPS port 8443');
    facts += 1;
    if (!troubleshooting.includes('/api/health')) errors.push('docs/TROUBLESHOOTING.md does not mention /api/health');
  }
  if (storage) {
    facts += 1;
    for (const v of ['FORMULARLY_HOME', 'FORMULARLY_LIBRARY_DIR', 'FORMULARLY_TLS_CERT', 'FORMULARLY_TLS_KEY', 'localhost-cert.pem', 'localhost-key.pem']) {
      if (!storage.includes(v)) errors.push(`docs/STORAGE.md does not mention ${v}`);
    }
  }
  for (const rel of DEFAULT_DOCS) {
    if (!docs.has(rel)) continue;
    facts += 1;
    if (productVersion && !docs.get(rel).includes(productVersion)) {
      warnings.push(`${rel} does not mention the product version ${productVersion}`);
    }
  }
  const cli = ctx.read('native/crates/formularly-cli/src/main.rs');
  if (cli && productVersion && !cli.includes(productVersion) && !cli.includes('PRODUCT_VERSION')) {
    warnings.push('native/crates/formularly-cli/src/main.rs does not show the product version yet');
  }
  return facts;
}

export function runChecks(root, overlays = [], options = {}) {
  const ctx = makeContext(root, overlays);
  const errors = [];
  const warnings = [];
  const stats = {
    docs: 0, links: 0, anchors: 0, paths: 0, commands: 0, commandLines: 0,
    versionSites: 0, facts: 0,
  };
  const { version: productVersion, source: versionSource } = readProductVersion(ctx.root);
  if (!productVersion) errors.push('could not determine the product version');

  const docList = options.all ? ctx.listDocs() : DEFAULT_DOCS;
  const docs = new Map();
  for (const rel of docList) {
    const text = ctx.read(rel);
    if (text === null) {
      errors.push(`missing documentation file: ${rel}`);
      continue;
    }
    docs.set(rel, text);
    stats.docs += 1;
  }

  const facts = commandFact(ctx);
  const docCache = new Map();
  for (const [rel, text] of docs) {
    const { unclosed } = splitFences(text);
    if (unclosed) errors.push(`${rel}: unclosed code fence starting on line ${unclosed}`);
    const linkStats = checkLinks(ctx, rel, text, docCache, errors, warnings);
    stats.links += linkStats.links;
    stats.anchors += linkStats.anchors;
    stats.paths += checkPaths(ctx, rel, text, errors, warnings);
    const cmdStats = checkCommands(ctx, rel, text, facts, errors, warnings);
    stats.commands += cmdStats.commands;
    stats.commandLines += cmdStats.lines;
    stats.versionSites += checkVersions(rel, text, productVersion, errors);
  }
  if (!options.all) stats.facts = checkFacts(ctx, docs, productVersion, errors, warnings);
  else stats.facts = checkFacts(ctx, docs, productVersion, errors, warnings);

  return {
    ok: errors.length === 0 && !(options.strict && warnings.length > 0),
    productVersion,
    versionSource,
    root: ctx.root,
    overlays: ctx.overlays,
    documents: docList.filter((d) => docs.has(d)),
    stats,
    errors,
    warnings,
  };
}

function formatReport(result) {
  const lines = [];
  lines.push('Documentation consistency check');
  lines.push(`  root: ${result.root}`);
  for (const o of result.overlays ?? []) lines.push(`  overlay: ${o}`);
  lines.push(`  product version: ${result.productVersion ?? '(unknown)'}${result.versionSource ? ` (${result.versionSource})` : ''}`);
  lines.push(`  documents: ${result.stats.docs}`);
  lines.push(`  links checked: ${result.stats.links} (+ ${result.stats.anchors} anchors)`);
  lines.push(`  repository paths checked: ${result.stats.paths}`);
  lines.push(`  commands verified: ${result.stats.commands} (${result.stats.commandLines} command lines)`);
  lines.push(`  version sites checked: ${result.stats.versionSites}`);
  lines.push(`  facts checked: ${result.stats.facts}`);
  if (result.warnings.length) {
    lines.push(`\n${result.warnings.length} warning(s):`);
    for (const w of result.warnings) lines.push(`  - ${w}`);
  }
  if (result.errors.length) {
    lines.push(`\nFAILED: ${result.errors.length} problem(s)`);
    for (const e of result.errors) lines.push(`  - ${e}`);
  } else {
    lines.push('\nOK: documentation matches the repository');
  }
  return lines.join('\n');
}

function selftest() {
  const base = resolve(process.cwd(), '.check-docs-selftest');
  rmSync(base, { recursive: true, force: true });
  mkdirSync(join(base, 'native/crates/formularly-core/src'), { recursive: true });
  mkdirSync(join(base, 'docs'), { recursive: true });
  mkdirSync(join(base, 'scripts'), { recursive: true });
  writeFileSync(join(base, 'native/crates/formularly-core/src/lib.rs'),
    'pub const PRODUCT_VERSION: &str = "0.3.0.5";\n');
  writeFileSync(join(base, 'package.json'), JSON.stringify({ version: '0.3.0.5', scripts: { test: 'node --test' } }));
  writeFileSync(join(base, 'Makefile'), 'test:\n\techo ok\n');
  writeFileSync(join(base, 'scripts/build_js_bundle.mjs'), '// script\n');
  writeFileSync(join(base, 'docs/TESTING.md'), '# Testing\n\n## Suites\n\nBody.\n');

  const good = {
    'docs/INSTALL.md': [
      '# Installing Formularly 0.3.0.5',
      '',
      'Covers Windows, macOS, Apple Silicon, Intel, Linux, Word, PowerPoint, upgrading, uninstalling and offline use.',
      '',
      'See [testing](TESTING.md#suites) and [the same page](TESTING.md).',
      '',
      '```bash',
      'formularly --version',
      'formularly serve --https --port 8443 --mcp-port 8765',
      'formularly office cert ensure --force',
      'node scripts/build_js_bundle.mjs --check',
      '```',
      '',
      'Paths: `scripts/build_js_bundle.mjs`, `docs/TESTING.md`; port 8000; `/api/health`;',
      '`localhost-cert.pem`; `localhost-key.pem`; `FORMULARLY_HOME`.',
      '',
    ].join('\n'),
  };
  const cases = [];
  const run = (name, files, expectOk) => {
    const dir = join(base, 'case');
    rmSync(dir, { recursive: true, force: true });
    mkdirSync(join(dir, 'native/crates/formularly-core/src'), { recursive: true });
    mkdirSync(join(dir, 'docs'), { recursive: true });
    mkdirSync(join(dir, 'scripts'), { recursive: true });
    writeFileSync(join(dir, 'native/crates/formularly-core/src/lib.rs'), 'pub const PRODUCT_VERSION: &str = "0.3.0.5";\n');
    writeFileSync(join(dir, 'package.json'), JSON.stringify({ version: '0.3.0.5', scripts: { test: 'node --test' } }));
    writeFileSync(join(dir, 'Makefile'), 'test:\n\techo ok\n');
    writeFileSync(join(dir, 'scripts/build_js_bundle.mjs'), '// script\n');
    writeFileSync(join(dir, 'docs/TESTING.md'), '# Testing\n\n## Suites\n\nBody.\n');
    for (const [rel, content] of Object.entries(files)) {
      const full = join(dir, rel);
      mkdirSync(dirname(full), { recursive: true });
      writeFileSync(full, content);
    }
    const res = runChecks(dir, [], {});
    const passed = expectOk ? res.ok : !res.ok;
    cases.push({ name, passed, errors: res.errors });
  };
  const baseFiles = () => {
    const files = { ...good };
    const header = 'Windows macOS Apple Silicon Intel Linux Word PowerPoint upgrading uninstalling offline 8000 8443 /api/health localhost-cert.pem localhost-key.pem FORMULARLY_HOME\n';
    files['docs/TROUBLESHOOTING.md'] = `# Troubleshooting 0.3.0.5\n\n${header}See [install](INSTALL.md).\n`;
    files['docs/STORAGE.md'] = `# Storage 0.3.0.5\n\n${header}FORMULARLY_LIBRARY_DIR FORMULARLY_TLS_CERT FORMULARLY_TLS_KEY\n`;
    files['docs/OFFLINE-INSTALL.md'] = '# Offline 0.3.0.5\n\nNo network.\n';
    files['docs/SIGNING.md'] = '# Signing 0.3.0.5\n\nChecksums.\n';
    files['docs/ICONS.md'] = '# Icons 0.3.0.5\n\n![sheet](TESTING.md)\n';
    return files;
  };
  run('baseline passes', baseFiles(), true);
  {
    const f = baseFiles();
    f['docs/INSTALL.md'] = f['docs/INSTALL.md'].replaceAll('TESTING.md#suites', 'MISSING.md');
    run('missing link fails', f, false);
  }
  {
    const f = baseFiles();
    f['docs/INSTALL.md'] = f['docs/INSTALL.md'].replaceAll('TESTING.md#suites', 'TESTING.md#nope');
    run('missing anchor fails', f, false);
  }
  {
    const f = baseFiles();
    f['docs/INSTALL.md'] = f['docs/INSTALL.md'] + '\n```bash\nformularly --version\n';
    run('unclosed fence fails', f, false);
  }
  {
    const f = baseFiles();
    f['docs/INSTALL.md'] = f['docs/INSTALL.md'] + '\nUse `scripts/missing_tool.mjs`.\n';
    run('missing repo path fails', f, false);
  }
  {
    const f = baseFiles();
    f['docs/INSTALL.md'] = f['docs/INSTALL.md'] + '\n```bash\nformularly serve --bogus-option\n```\n';
    run('unknown CLI option fails', f, false);
  }
  {
    const f = baseFiles();
    f['docs/INSTALL.md'] = f['docs/INSTALL.md'] + '\n```bash\npython3 scripts/build_icons.py\n```\n';
    run('python command in user guide fails', f, false);
  }
  {
    const f = baseFiles();
    f['docs/INSTALL.md'] = f['docs/INSTALL.md'] + '\nCurrent 0.3.0.0 build.\n';
    run('version mismatch fails', f, false);
  }
  {
    const f = baseFiles();
    f['docs/INSTALL.md'] = f['docs/INSTALL.md'] + '\nDownload `Formularly-0.3.0.0-win-x64.exe` and run it.\n';
    run('stale version in an artifact name fails', f, false);
  }
  {
    const f = baseFiles();
    f['docs/INSTALL.md'] = f['docs/INSTALL.md'] + '\nThe earlier change notes are in `CHANGES-0.3.0.0.md` at the archive root.\n';
    run('earlier change-note file name is accepted', f, true);
  }
  {
    const f = baseFiles();
    f['docs/INSTALL.md'] = f['docs/INSTALL.md'] + '\n```bash\nsh scripts/missing.sh\n```\n';
    run('missing shell script fails', f, false);
  }
  {
    const f = baseFiles();
    f['docs/INSTALL.md'] = f['docs/INSTALL.md'].replace('formularly serve --https --port 8443 --mcp-port 8765',
      'formularly serve --unknown-flag');
    run('unknown formularly option fails', f, false);
  }
  {
    const f = baseFiles();
    f['docs/INSTALL.md'] = f['docs/INSTALL.md'] + '\n```bash\nformularly frobnicate\n```\n';
    run('unknown formularly subcommand fails', f, false);
  }
  {
    const f = baseFiles();
    f['docs/INSTALL.md'] = f['docs/INSTALL.md'] + '\nSee [outside](../../outside.md).\n';
    run('link leaving the repository fails', f, false);
  }
  {
    const f = baseFiles();
    f['docs/INSTALL.md'] = f['docs/INSTALL.md'] + '\n```bash\ncd missing-folder\n```\n';
    run('cd into missing folder fails', f, false);
  }
  const passed = cases.filter((c) => c.passed).length;
  for (const c of cases) {
    console.log(`${c.passed ? 'ok' : 'FAIL'}  ${c.name}${c.passed ? '' : `: ${c.errors.join('; ')}`}`);
  }
  console.log(`selftest: ${passed}/${cases.length} cases passed`);
  rmSync(base, { recursive: true, force: true });
  return passed === cases.length;
}

function main() {
  const args = parseArgs(process.argv.slice(2));
  if (args.selftest) process.exit(selftest() ? 0 : 1);
  const result = runChecks(args.root, args.overlays, { all: args.all, strict: args.strict });
  if (args.json) console.log(JSON.stringify(result, null, 2));
  else console.log(formatReport(result));
  process.exit(result.ok ? 0 : 1);
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main();
}

#!/usr/bin/env node
// Third-party licence audit for the Formularly source tree.
//
// Reads the Rust workspace's Cargo.lock and the package.json files in the
// delivered tree, and checks that:
//   - every third-party Rust crate resolved by Cargo.lock has a licence entry
//     in scripts/third_party_licences.json;
//   - THIRD_PARTY_NOTICES.md lists exactly those crates, with the same version
//     and licence expression;
//   - the bundled fonts are attributed;
//   - no package.json declares runtime npm dependencies that are not listed.
//
// Usage:
//   node scripts/check_licences.mjs [--root DIR] [--write] [--update]
//        [--registry-src DIR] [--json]
//
//   --write        rewrite the generated crate table in THIRD_PARTY_NOTICES.md
//   --update       add or refresh entries in scripts/third_party_licences.json
//                  from the local Cargo registry source cache
//   --registry-src override the Cargo registry src directory used by --update
//   --json         print a machine-readable report
import { existsSync, readdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { gunzipSync } from 'node:zlib';

const SCRIPT_DIR = path.dirname(fileURLToPath(import.meta.url));
const DEFAULT_ROOT = path.resolve(SCRIPT_DIR, '..');

const BEGIN_MARKER = '<!-- BEGIN GENERATED RUST CRATES -->';
const END_MARKER = '<!-- END GENERATED RUST CRATES -->';
const EXCLUDED_DIRS = new Set([
  '.git', '.hg', '.svn', 'node_modules', '.work', '.tmp',
  'target', 'dist', 'build', 'release', 'vendor', '__pycache__', '.pytest_cache',
  '.mypy_cache', '.ruff_cache',
]);
const REQUIRED_FONTS = [
  { name: 'STIX Two Math', file: 'app/assets/fonts/STIXTwoMath-Regular.ttf', licenceFile: 'app/assets/fonts/STIXTwoMath-OFL.txt' },
  { name: 'Latin Modern Math', file: 'app/assets/fonts/LatinModernMath-Regular.otf', licenceFile: 'app/assets/fonts/LatinModernMath-LICENSE.txt' },
];

function parseArgs(argv) {
  const opts = { root: DEFAULT_ROOT, write: false, update: false, registrySrc: null, json: false };
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    if (arg === '--root') {
      opts.root = path.resolve(argv[++i] ?? '');
    } else if (arg === '--write') {
      opts.write = true;
    } else if (arg === '--update') {
      opts.update = true;
    } else if (arg === '--registry-src') {
      opts.registrySrc = path.resolve(argv[++i] ?? '');
    } else if (arg === '--json') {
      opts.json = true;
    } else if (arg === '-h' || arg === '--help') {
      printHelp();
      process.exit(0);
    } else {
      console.error(`error: unknown argument: ${arg}`);
      process.exit(2);
    }
  }
  return opts;
}

function printHelp() {
  const text = readFileSync(fileURLToPath(import.meta.url), 'utf8');
  for (const line of text.split('\n').slice(1, 24)) {
    if (!line.startsWith('//')) break;
    console.log(line.replace(/^\/\/ ?/, ''));
  }
}

function readCargoLock(lockPath) {
  if (!existsSync(lockPath)) {
    throw new Error(`Cargo.lock not found: ${lockPath}`);
  }
  const text = readFileSync(lockPath, 'utf8');
  const packages = [];
  const blocks = text.split(/^\[\[package\]\]\s*$/m).slice(1);
  for (const block of blocks) {
    const name = /^name = "((?:[^"\\]|\\.)*)"/m.exec(block)?.[1];
    const version = /^version = "((?:[^"\\]|\\.)*)"/m.exec(block)?.[1];
    const source = /^source = "((?:[^"\\]|\\.)*)"/m.exec(block)?.[1] ?? null;
    if (!name || !version) continue;
    packages.push({ name, version, source, thirdParty: source !== null });
  }
  return packages;
}

function unquoteTomlString(raw) {
  const value = raw.trim();
  if (value.startsWith('"') && value.endsWith('"')) {
    return value.slice(1, -1).replace(/\\(["\\])/g, '$1');
  }
  if (value.startsWith("'") && value.endsWith("'")) {
    return value.slice(1, -1);
  }
  return null;
}

// Read the licence/repository fields from the [package] table of a Cargo.toml.
export function parseCrateManifest(text) {
  let inPackage = false;
  const fields = {};
  for (const rawLine of text.split(/\r?\n/)) {
    const line = rawLine.trim();
    if (line.startsWith('[')) {
      inPackage = line === '[package]';
      continue;
    }
    if (!inPackage || line === '' || line.startsWith('#')) continue;
    const match = /^([A-Za-z0-9_-]+)\s*=\s*(.+)$/.exec(line);
    if (!match) continue;
    const key = match[1];
    if (!['license', 'license-file', 'repository', 'homepage'].includes(key)) continue;
    const value = unquoteTomlString(match[2]);
    if (value !== null) fields[key] = value;
  }
  return fields;
}

function candidateRegistryRoots(root, explicit) {
  if (explicit) return [explicit];
  const roots = [];
  const add = (base) => {
    if (!base) return;
    for (const candidate of [
      path.join(base, 'registry', 'src'),
      path.join(base, '.cargo', 'registry', 'src'),
    ]) {
      if (existsSync(candidate) && !roots.includes(candidate)) roots.push(candidate);
    }
  };
  add(process.env.CARGO_HOME);
  add(process.env.HOME);
  add(root);
  add(process.cwd());
  return roots;
}

function readRegistryCrate(roots, name, version) {
  for (const regRoot of roots) {
    let indexes;
    try {
      indexes = readdirSync(regRoot);
    } catch {
      continue;
    }
    for (const index of indexes) {
      const crateDir = path.join(regRoot, index, `${name}-${version}`);
      const manifest = path.join(crateDir, 'Cargo.toml');
      if (!existsSync(manifest)) continue;
      try {
        const fields = parseCrateManifest(readFileSync(manifest, 'utf8'));
        if (fields.license || fields['license-file']) {
          return {
            license: fields.license ?? `see ${fields['license-file']}`,
            repository: fields.repository ?? fields.homepage ?? `https://crates.io/crates/${name}`,
          };
        }
      } catch {
        // try the next registry root
      }
    }
  }
  return null;
}

function loadRegistryDatabase(root) {
  const jsonPath = path.join(root, 'scripts', 'third_party_licences.json');
  let data;
  let exists = false;
  if (existsSync(jsonPath)) {
    data = JSON.parse(readFileSync(jsonPath, 'utf8'));
    exists = true;
  } else {
    data = {
      schema: 'formularly-third-party-licences/1',
      notes: 'Licence and repository metadata for third-party Rust crates, keyed by name@version. Values come from the published Cargo.toml of each crate. THIRD_PARTY_NOTICES.md lists the crates resolved by Cargo.lock.',
      crates: {},
      npm: {},
      hosted: [],
    };
  }
  data.crates ??= {};
  data.npm ??= {};
  data.hosted ??= [];
  return { jsonPath, data, exists };
}

function collectPackageJsonFiles(root) {
  const results = [];
  const walk = (dir) => {
    let entries;
    try {
      entries = readdirSync(dir, { withFileTypes: true });
    } catch {
      return;
    }
    for (const entry of entries) {
      if (entry.isDirectory()) {
        if (EXCLUDED_DIRS.has(entry.name) || entry.name.startsWith('.')) continue;
        walk(path.join(dir, entry.name));
      } else if (entry.isFile() && entry.name === 'package.json') {
        results.push(path.join(dir, entry.name));
      }
    }
  };
  walk(root);
  return results.sort();
}

function collectNodeModules(root) {
  const found = [];
  const walk = (dir) => {
    let entries;
    try {
      entries = readdirSync(dir, { withFileTypes: true });
    } catch {
      return;
    }
    for (const entry of entries) {
      if (!entry.isDirectory()) continue;
      if (entry.name === 'node_modules') {
        found.push(path.relative(root, path.join(dir, entry.name)));
        continue;
      }
      if (EXCLUDED_DIRS.has(entry.name) || entry.name.startsWith('.')) continue;
      walk(path.join(dir, entry.name));
    }
  };
  walk(root);
  return found.sort();
}

function escapeCell(value) {
  return String(value).replace(/\|/g, '\\|').replace(/\r?\n/g, ' ');
}

export function renderCrateTable(crates) {
  const lines = [
    BEGIN_MARKER,
    '',
    '| Crate | Version | Licence | Repository |',
    '|---|---|---|---|',
  ];
  for (const crate of crates) {
    lines.push(
      `| ${escapeCell(crate.name)} | ${escapeCell(crate.version)} | ${escapeCell(crate.license)} | ${escapeCell(crate.repository)} |`,
    );
  }
  lines.push('', `_${crates.length} third-party Rust crate${crates.length === 1 ? '' : 's'} resolved by \`Cargo.lock\`._`, '', END_MARKER);
  return lines.join('\n');
}

function parseCrateTable(noticesText) {
  const begin = noticesText.indexOf(BEGIN_MARKER);
  const end = noticesText.indexOf(END_MARKER);
  if (begin === -1 || end === -1 || end < begin) return null;
  const block = noticesText.slice(begin, end);
  const rows = [];
  for (const line of block.split(/\r?\n/)) {
    if (!line.startsWith('|') || line.startsWith('|---')) continue;
    const cells = line.slice(1, -1).split(/(?<!\\)\|/).map((cell) => cell.trim().replace(/\\\|/g, '|'));
    if (cells.length < 4) continue;
    if (cells[0] === 'Crate' && cells[1] === 'Version') continue;
    rows.push({ name: cells[0], version: cells[1], license: cells[2], repository: cells[3] });
  }
  return { begin, end: end + END_MARKER.length, rows };
}

function replaceCrateTable(noticesText, table) {
  const parsed = parseCrateTable(noticesText);
  if (!parsed) {
    throw new Error(`THIRD_PARTY_NOTICES.md does not contain the ${BEGIN_MARKER} / ${END_MARKER} markers`);
  }
  return noticesText.slice(0, parsed.begin) + table + noticesText.slice(parsed.end);
}

function normalise(value) {
  return String(value).replace(/\s+/g, ' ').trim();
}

export function audit(root, options = {}) {
  const errors = [];
  const warnings = [];
  const lockPath = path.join(root, 'Cargo.lock');
  const noticesPath = path.join(root, 'THIRD_PARTY_NOTICES.md');
  const packages = readCargoLock(lockPath);
  const thirdParty = packages.filter((pkg) => pkg.thirdParty);
  const { jsonPath, data, exists: databaseExists } = loadRegistryDatabase(root);
  const registryRoots = candidateRegistryRoots(root, options.registrySrc);

  const resolved = [];
  const missingMeta = [];
  for (const pkg of thirdParty) {
    const key = `${pkg.name}@${pkg.version}`;
    let entry = data.crates[key];
    if (!entry || !entry.license) {
      const fromCache = readRegistryCrate(registryRoots, pkg.name, pkg.version);
      if (fromCache) {
        entry = fromCache;
        if (options.update) data.crates[key] = fromCache;
      }
    }
    if (!entry || !entry.license) {
      missingMeta.push(key);
      resolved.push({ name: pkg.name, version: pkg.version, license: '', repository: '', key });
      continue;
    }
    resolved.push({
      name: pkg.name,
      version: pkg.version,
      license: entry.license,
      repository: entry.repository ?? `https://crates.io/crates/${pkg.name}`,
      key,
    });
  }
  resolved.sort((a, b) => (a.name === b.name ? a.version.localeCompare(b.version) : a.name.localeCompare(b.name)));

  if (missingMeta.length > 0) {
    errors.push(
      `${missingMeta.length} crate(s) lack licence metadata: ${missingMeta.join(', ')}. ` +
        'Run `cargo fetch` and `node scripts/check_licences.mjs --update`, or add them to scripts/third_party_licences.json.',
    );
  }
  if (!databaseExists && !options.update) {
    errors.push(`licence database not found: ${jsonPath}`);
  }

  if (options.update) {
    writeFileSync(jsonPath, `${JSON.stringify(sortDatabase(data), null, 2)}\n`, 'utf8');
  }

  if (!existsSync(noticesPath)) {
    errors.push(`THIRD_PARTY_NOTICES.md not found: ${noticesPath}`);
  }
  let noticesText = existsSync(noticesPath) ? readFileSync(noticesPath, 'utf8') : '';
  if (options.write) {
    if (!existsSync(noticesPath)) {
      writeFileSync(noticesPath, `${renderCrateTable(resolved)}\n`, 'utf8');
    } else {
      noticesText = replaceCrateTable(noticesText, renderCrateTable(resolved));
      writeFileSync(noticesPath, noticesText, 'utf8');
    }
  }

  const table = parseCrateTable(noticesText);
  let matched = 0;
  if (!table) {
    errors.push(`THIRD_PARTY_NOTICES.md is missing the generated crate table (${BEGIN_MARKER} / ${END_MARKER})`);
  } else {
    const noticeByKey = new Map(table.rows.map((row) => [`${row.name}@${row.version}`, row]));
    const lockKeys = new Set(resolved.map((crate) => crate.key));
    for (const crate of resolved) {
      const row = noticeByKey.get(crate.key);
      if (!row) {
        errors.push(`THIRD_PARTY_NOTICES.md is missing ${crate.key}`);
        continue;
      }
      if (normalise(row.license) !== normalise(crate.license)) {
        errors.push(`licence mismatch for ${crate.key}: notices say "${row.license}", database says "${crate.license}"`);
        continue;
      }
      matched += 1;
    }
    for (const row of table.rows) {
      const key = `${row.name}@${row.version}`;
      if (!lockKeys.has(key)) {
        errors.push(`THIRD_PARTY_NOTICES.md lists ${key}, which is not in Cargo.lock (run --write to refresh)`);
      }
    }
  }

  // Bundled fonts and their licence files.
  let fontsAttributed = 0;
  for (const font of REQUIRED_FONTS) {
    const fontPath = path.join(root, font.file);
    const licencePath = path.join(root, font.licenceFile);
    if (!existsSync(fontPath)) {
      errors.push(`bundled font missing: ${font.file}`);
      continue;
    }
    if (!existsSync(licencePath)) {
      errors.push(`font licence file missing: ${font.licenceFile}`);
    }
    if (!noticesText.includes(font.name)) {
      errors.push(`THIRD_PARTY_NOTICES.md does not mention font ${font.name}`);
      continue;
    }
    fontsAttributed += 1;
  }

  // npm packages: only runtime dependencies ship; dev/build tools do not.
  const packageFiles = collectPackageJsonFiles(root);
  const shippedNpm = new Map();
  let devDependencyCount = 0;
  for (const file of packageFiles) {
    let pkg;
    try {
      pkg = JSON.parse(readFileSync(file, 'utf8'));
    } catch (error) {
      errors.push(`cannot parse ${path.relative(root, file)}: ${error.message}`);
      continue;
    }
    const rel = path.relative(root, file);
    const runtime = {
      ...(pkg.dependencies ?? {}),
      ...(pkg.optionalDependencies ?? {}),
      ...(pkg.peerDependencies ?? {}),
    };
    for (const [name, range] of Object.entries(runtime)) {
      shippedNpm.set(name, { range, file: rel });
    }
    devDependencyCount += Object.keys(pkg.devDependencies ?? {}).length;
    if (pkg.bundledDependencies || pkg.bundleDependencies) {
      errors.push(`${rel} declares bundledDependencies; list them in scripts/third_party_licences.json and THIRD_PARTY_NOTICES.md`);
    }
  }
  for (const [name, info] of shippedNpm) {
    const entry = data.npm[name];
    if (!entry) {
      errors.push(`runtime npm dependency ${name} (${info.file}) is not in scripts/third_party_licences.json`);
    } else if (!noticesText.includes(name)) {
      errors.push(`runtime npm dependency ${name} is not mentioned in THIRD_PARTY_NOTICES.md`);
    }
  }
  const nodeModules = collectNodeModules(root);
  if (nodeModules.length > 0) {
    warnings.push(`node_modules directories present (excluded from delivery): ${nodeModules.join(', ')}`);
  }
  for (const hosted of data.hosted ?? []) {
    if (hosted.name && !noticesText.includes(hosted.name)) {
      errors.push(`THIRD_PARTY_NOTICES.md does not mention hosted component ${hosted.name}`);
    }
  }

  const licenceCounts = {};
  for (const crate of resolved) {
    if (!crate.license) continue;
    licenceCounts[crate.license] = (licenceCounts[crate.license] ?? 0) + 1;
  }

  return {
    ok: errors.length === 0,
    errors,
    warnings,
    summary: {
      cargoPackages: packages.length,
      workspacePackages: packages.length - thirdParty.length,
      thirdPartyCrates: thirdParty.length,
      cratesWithMetadata: resolved.filter((crate) => crate.license).length,
      noticesRowsMatched: matched,
      databaseEntries: Object.keys(data.crates).length,
      packageJsonFiles: packageFiles.length,
      shippedNpmPackages: shippedNpm.size,
      devDependencies: devDependencyCount,
      fontsAttributed,
      licences: licenceCounts,
    },
    resolved,
  };
}

function sortDatabase(data) {
  const crates = {};
  for (const key of Object.keys(data.crates).sort()) crates[key] = data.crates[key];
  const npm = {};
  for (const key of Object.keys(data.npm ?? {}).sort()) npm[key] = data.npm[key];
  return { ...data, crates, npm };
}

function readTarFile(archive, wantedSuffix) {
  const buffer = gunzipSync(archive);
  let offset = 0;
  while (offset + 512 <= buffer.length) {
    const header = buffer.subarray(offset, offset + 512);
    if (header.every((byte) => byte === 0)) break;
    let name = header.subarray(0, 100).toString('utf8').replace(/\0.*$/s, '');
    const prefix = header.subarray(345, 500).toString('utf8').replace(/\0.*$/s, '');
    if (prefix) name = `${prefix}/${name}`;
    const sizeText = header.subarray(124, 136).toString('utf8').replace(/\0.*$/s, '').trim();
    const size = Number.parseInt(sizeText || '0', 8);
    const type = header[156];
    const dataStart = offset + 512;
    if ((type === 48 || type === 0) && name.endsWith(wantedSuffix)) {
      return buffer.subarray(dataStart, dataStart + size).toString('utf8');
    }
    offset = dataStart + Math.ceil(size / 512) * 512;
  }
  return null;
}

function updateDatabase(root, registrySrc) {
  const registryRoots = candidateRegistryRoots(root, registrySrc);
  const { jsonPath, data } = loadRegistryDatabase(root);
  const seen = new Set();
  let added = 0;
  let updated = 0;
  const record = (text, fields) => {
    if (!fields.license && !fields['license-file']) return;
    const name = /^name = "([^"]+)"/m.exec(text)?.[1];
    const version = /^version = "([^"]+)"/m.exec(text)?.[1];
    if (!name || !version) return;
    const key = `${name}@${version}`;
    if (seen.has(key)) return;
    seen.add(key);
    const entry = {
      license: fields.license ?? `see ${fields['license-file']}`,
      repository: fields.repository ?? fields.homepage ?? `https://crates.io/crates/${name}`,
    };
    if (!data.crates[key]) {
      data.crates[key] = entry;
      added += 1;
    } else if (data.crates[key].license !== entry.license || data.crates[key].repository !== entry.repository) {
      data.crates[key] = entry;
      updated += 1;
    }
  };
  for (const regRoot of registryRoots) {
    let indexes;
    try {
      indexes = readdirSync(regRoot);
    } catch {
      continue;
    }
    for (const index of indexes) {
      const indexDir = path.join(regRoot, index);
      let crates;
      try {
        crates = readdirSync(indexDir);
      } catch {
        continue;
      }
      for (const dir of crates) {
        const manifest = path.join(indexDir, dir, 'Cargo.toml');
        if (!existsSync(manifest)) continue;
        try {
          const text = readFileSync(manifest, 'utf8');
          record(text, parseCrateManifest(text));
        } catch {
          // ignore unreadable crate directories
        }
      }
    }
    // Crates that cargo downloaded but has not extracted yet live in the
    // registry cache as .crate archives next to the src directory.
    if (path.basename(regRoot) === 'src') {
      const cacheRoot = path.join(path.dirname(regRoot), 'cache');
      let cacheIndexes = [];
      try {
        cacheIndexes = readdirSync(cacheRoot);
      } catch {
        cacheIndexes = [];
      }
      for (const index of cacheIndexes) {
        const indexDir = path.join(cacheRoot, index);
        let archives = [];
        try {
          archives = readdirSync(indexDir).filter((name) => name.endsWith('.crate'));
        } catch {
          archives = [];
        }
        for (const archiveName of archives) {
          try {
            const text = readTarFile(readFileSync(path.join(indexDir, archiveName)), 'Cargo.toml');
            if (text) record(text, parseCrateManifest(text));
          } catch {
            // ignore corrupt archives
          }
        }
      }
    }
  }
  writeFileSync(jsonPath, `${JSON.stringify(sortDatabase(data), null, 2)}\n`, 'utf8');
  return { added, updated, total: Object.keys(data.crates).length, jsonPath };
}

function main() {
  const opts = parseArgs(process.argv.slice(2));
  let updateResult = null;
  if (opts.update) {
    updateResult = updateDatabase(opts.root, opts.registrySrc);
  }
  const report = audit(opts.root, opts);
  if (opts.json) {
    console.log(JSON.stringify({ ...report, update: updateResult }, null, 2));
  } else {
    if (updateResult) {
      console.log(`licence database updated: ${updateResult.added} added, ${updateResult.updated} refreshed, ${updateResult.total} entries`);
    }
    const s = report.summary;
    console.log(`Cargo.lock: ${s.cargoPackages} packages (${s.workspacePackages} workspace, ${s.thirdPartyCrates} third-party)`);
    console.log(`licence database: ${s.databaseEntries} entries; ${s.cratesWithMetadata}/${s.thirdPartyCrates} lock crates have metadata`);
    console.log(`THIRD_PARTY_NOTICES.md: ${s.noticesRowsMatched}/${s.thirdPartyCrates} crate rows match Cargo.lock`);
    console.log(`npm: ${s.packageJsonFiles} package.json files, ${s.shippedNpmPackages} shipped packages, ${s.devDependencies} devDependencies`);
    console.log(`fonts: ${s.fontsAttributed}/${REQUIRED_FONTS.length} attributed`);
    for (const message of report.warnings) console.log(`warning: ${message}`);
    for (const message of report.errors) console.error(`error: ${message}`);
    console.log(report.ok ? `PASS: ${s.thirdPartyCrates} third-party crates, 0 missing, 0 stale, 0 unlisted npm packages` : `FAIL: ${report.errors.length} problem(s)`);
  }
  process.exit(report.ok ? 0 : 1);
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main();
}

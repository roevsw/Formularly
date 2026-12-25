#!/usr/bin/env node
// Check that every version-bearing file carries the same product version.
//
// The canonical value is PRODUCT_VERSION in the native core crate (with
// equation_editor.__version__ as the fallback for a tree that still ships
// only the Python package). The check covers the Cargo manifests, the npm
// manifests, both Office add-in manifests, the LibreOffice extension
// description, the JavaScript engine exports, the service worker cache
// name, the footer version in the web app and the tests that pin the
// release, so a release cannot ship mixed versions.
//
// Usage:
//   node scripts/ci/check_version.mjs [--root DIR] [--expect VERSION] [--tag TAG]
//   node scripts/ci/check_version.mjs --set VERSION [--root DIR]
//   node scripts/ci/check_version.mjs --json
//
// --expect requires the canonical version to equal VERSION (a leading v is
// accepted). --tag does the same for release tags only: a tag such as
// v0.4.0.1 must match while branch names are ignored. --set rewrites the
// version-bearing lines in place and preserves quoting and line endings.

import { existsSync, readFileSync, renameSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';
import { ROOT, VERSION_RE, canonicalVersion, readText, semverVersion, walkFiles } from './common.mjs';

const SITES = [
  {
    path: 'native/crates/formularly-core/src/lib.rs',
    pattern: /PRODUCT_VERSION\s*:\s*&str\s*=\s*"(?<v>[^"]+)"/,
    label: 'formularly-core PRODUCT_VERSION',
    kind: 'canonical',
  },
  {
    path: 'equation_editor/__init__.py',
    pattern: /^__version__\s*=\s*'(?<v>[^']+)'/m,
    label: 'equation_editor.__version__',
    kind: 'python',
    optional: true,
  },
  {
    path: 'pyproject.toml',
    pattern: /^version\s*=\s*"(?<v>[^"]+)"/m,
    label: 'pyproject.toml version',
    kind: 'manifest',
    optional: true,
  },
  {
    path: 'package.json',
    pattern: /"version"\s*:\s*"(?<v>[^"]+)"/,
    label: 'package.json version',
    kind: 'manifest',
  },
  {
    path: 'desktop/package.json',
    pattern: /"version"\s*:\s*"(?<v>[^"]+)"/,
    label: 'desktop/package.json version',
    kind: 'manifest',
    optional: true,
  },
  {
    path: 'office/word-addin/manifest.xml',
    pattern: /<Version>(?<v>[^<]+)<\/Version>/,
    label: 'Word add-in manifest Version',
    kind: 'office',
  },
  {
    path: 'office/powerpoint-addin/manifest.xml',
    pattern: /<Version>(?<v>[^<]+)<\/Version>/,
    label: 'PowerPoint add-in manifest Version',
    kind: 'office',
  },
  {
    path: 'integrations/libreoffice/description.xml',
    pattern: /<version\s+value="(?<v>[^"]+)"\s*\/>/,
    label: 'LibreOffice description.xml version',
    kind: 'office',
  },
  {
    path: 'app/sw.js',
    pattern: /const CACHE = 'formularly-v(?<v>[^']+)';/,
    label: 'service-worker cache name',
    kind: 'web',
  },
  {
    path: 'app/index.html',
    pattern: /<span>v(?<v>[0-9.]+)\s*·\s*MIT License<\/span>/,
    label: 'application footer version',
    kind: 'web',
  },
  {
    path: 'app/js/core/calc-engine.js',
    pattern: /export const VERSION = '(?<v>[^']+)';/,
    label: 'calc-engine.js VERSION',
    kind: 'javascript',
  },
  {
    path: 'app/js/core/kinetics.js',
    pattern: /export const KINETICS_VERSION = '(?<v>[^']+)';/,
    label: 'kinetics.js KINETICS_VERSION',
    kind: 'javascript',
  },
  {
    path: 'app/js/core/reaction.js',
    pattern: /export const REACTION_ENGINE_VERSION = '(?<v>[^']+)';/,
    label: 'reaction.js REACTION_ENGINE_VERSION',
    kind: 'javascript',
  },
  {
    path: 'app/js/core/reaction-predict.js',
    pattern: /export const VERSION = '(?<v>[^']+)';/,
    label: 'reaction-predict.js VERSION',
    kind: 'javascript',
  },
  {
    path: 'app/js/core/eqpicture.js',
    pattern: /export const FORMULARLY_VERSION = '(?<v>[^']+)';/,
    label: 'eqpicture.js FORMULARLY_VERSION',
    kind: 'javascript',
  },
  {
    path: 'app/js/ui/calculator-keypad.js',
    pattern: /export const KEYPAD_VERSION = '(?<v>[^']+)';/,
    label: 'calculator-keypad.js KEYPAD_VERSION',
    kind: 'javascript',
  },
  {
    path: 'app/plugins/physics-pack.js',
    pattern: /manifest:\s*\{[^}\n]*\bversion:\s*'(?<v>[^']+)'/,
    label: 'physics-pack plugin manifest',
    kind: 'javascript',
  },
  {
    path: 'native/crates/formularly-js/entry/engine_entry.js',
    pattern: /(?:const VERSION\s*=\s*|version:\s*)'(?<v>[^']+)'/,
    label: 'formularly-js engine entry version',
    kind: 'native',
  },
  {
    path: 'integrations/word-automation/generated/vsto/Properties/AssemblyInfo.cs',
    pattern: /AssemblyVersion\("(?<v>[^"]+)"\)/,
    label: 'Word automation AssemblyVersion',
    kind: 'office',
    optional: true,
  },
  {
    path: 'integrations/word-automation/generated/vsto/Properties/AssemblyInfo.cs',
    pattern: /AssemblyFileVersion\("(?<v>[^"]+)"\)/,
    label: 'Word automation AssemblyFileVersion',
    kind: 'office',
    optional: true,
  },
  {
    path: 'tests/js/calc-engine.test.mjs',
    pattern: /assert\.equal\(VERSION,\s*'(?<v>[^']+)'\);/,
    label: 'calc-engine.test.mjs version assertion',
    kind: 'test',
    optional: true,
  },
  {
    path: 'tests/js/kinetics.test.mjs',
    pattern: /assert\.equal\(K\.KINETICS_VERSION,\s*'(?<v>[^']+)'\);/,
    label: 'kinetics.test.mjs version assertion',
    kind: 'test',
    optional: true,
  },
  {
    path: 'docs/PLUGINS.md',
    pattern: /version:\s*'(?<v>\d+\.\d+\.\d+\.\d+)'/,
    label: 'plugin example in docs/PLUGINS.md',
    kind: 'docs',
    optional: true,
    soft: true,
  },
  {
    path: 'tests/test_calc_engine.py',
    pattern: /self\.assertEqual\(ce\.VERSION,\s*"(?<v>[^"]+)"\)/,
    label: 'test_calc_engine version assertion',
    kind: 'test',
    optional: true,
  },
  {
    path: 'tests/test_kinetics.py',
    pattern: /self\.assertEqual\(K\.KINETICS_VERSION,\s*"(?<v>[^"]+)"\)/,
    label: 'test_kinetics version assertion',
    kind: 'test',
    optional: true,
  },
  {
    path: 'tests/test_version_consistency.py',
    pattern: /EXPECTED_RELEASE\s*=\s*"(?<v>[^"]+)"/,
    label: 'release pin in version consistency test',
    kind: 'test',
    optional: true,
  },
  {
    path: 'packaging/pip/build_package.py',
    pattern: /^VERSION = "(?<v>[^"]+)"/m,
    label: 'pip packaging VERSION',
    kind: 'packaging',
    optional: true,
  },
  {
    path: 'packaging/pip/overlay/pyproject.toml',
    pattern: /^version = "(?<v>[^"]+)"/m,
    label: 'pip overlay pyproject version',
    kind: 'packaging',
    optional: true,
  },
  {
    path: 'packaging/pip/tests/test_package_metadata.py',
    pattern: /assertEqual\(self\.project\["version"\], "(?<v>[^"]+)"\)/,
    label: 'pip metadata test version assertion',
    kind: 'test',
    optional: true,
  },
  {
    path: 'packaging/pip/tests/test_package_archives.py',
    pattern: /^VERSION = "(?<v>[^"]+)"/m,
    label: 'pip archive test VERSION',
    kind: 'test',
    optional: true,
  },
  {
    path: 'packaging/pip/tests/test_installed_runtime.py',
    pattern: /^VERSION = "(?<v>[^"]+)"/m,
    label: 'installed runtime test VERSION',
    kind: 'test',
    optional: true,
  },
  {
    path: 'scripts/audit_packaging.py',
    pattern: /DEFAULT_TARGET_VERSION = "(?<v>[^"]+)"/,
    label: 'packaging audit target version',
    kind: 'packaging',
    optional: true,
  },
  {
    path: 'scripts/formularly_release.py',
    pattern: /DEFAULT_PRODUCT_VERSION = "(?<v>[^"]+)"/,
    label: 'release helper product version',
    kind: 'packaging',
    optional: true,
  },
  {
    path: 'scripts/windows/tests/test_windows_package.py',
    pattern: /return "(?<v>\d+\.\d+\.\d+\.\d+)"/m,
    label: 'Windows package test VERSION',
    kind: 'test',
    optional: true,
  },
  {
    path: 'Cargo.toml',
    pattern: /\[workspace\.package\][^\[]*?^version\s*=\s*"(?<v>[^"]+)"/m,
    label: 'Cargo workspace version (semver)',
    kind: 'semver',
  },
];

function withFlags(pattern, flags) {
  return new RegExp(pattern.source, `${pattern.flags.replace(/[gdy]/g, '')}${flags}`);
}

function firstMatch(text, pattern) {
  const match = withFlags(pattern, 'd').exec(text);
  if (!match || !match.groups || match.groups.v === undefined) return null;
  return { value: match.groups.v, indices: match.indices.groups.v };
}

function allMatches(text, pattern) {
  const results = [];
  const regex = withFlags(pattern, 'gd');
  for (let match = regex.exec(text); match; match = regex.exec(text)) {
    if (!match.groups || match.groups.v === undefined) continue;
    results.push({ value: match.groups.v, indices: match.indices.groups.v });
    if (match[0].length === 0) regex.lastIndex += 1;
  }
  return results;
}

function cargoLockVersions(root) {
  const file = path.join(root, 'Cargo.lock');
  if (!existsSync(file)) return [];
  const text = readText(file);
  const regex = /\[\[package\]\]\nname = "(?<name>formularly-[^"]+)"\nversion = "(?<v>[^"]+)"/g;
  const results = [];
  for (let match = regex.exec(text); match; match = regex.exec(text)) {
    results.push({ name: match.groups ? match.groups.name : match[1], value: match.groups ? match.groups.v : match[2] });
  }
  return results;
}

function scanNativeVersions(root, canonical, locations, problems) {
  const base = path.join(root, 'native', 'crates');
  if (!existsSync(base)) return;
  for (const rel of walkFiles(base, { skipDirs: ['target', '.git', 'node_modules'] })) {
    if (!rel.endsWith('.rs')) continue;
    const text = readText(path.join(base, rel));
    let lineNumber = 0;
    for (const line of text.split('\n')) {
      lineNumber += 1;
      const code = line.replace(/\/\/.*$/, '');
      if (!code.trim()) continue;
      for (const literal of code.matchAll(/"([^"\n]*)"/g)) {
        for (const found of literal[1].matchAll(/(?<![0-9.])\d+\.\d+\.\d+\.\d+(?![0-9.])/g)) {
          const value = found[0];
          // Skip loopback and wildcard IPv4 addresses used by sockets, and
          // earlier product versions kept in upgrade fixtures and tests.
          if (value === "0.0.0.0" || value === "255.255.255.255" || /^127\./.test(value) || /^192\.168\./.test(value) || /^10\./.test(value)) continue;
          if (value === "0.1.0.0" || value === "0.2.0.0") continue;
          if (/(^|\/)tests?\//.test(rel.replace(/\\/g, "/"))) continue;
          const location = `native/crates/${rel}:${lineNumber} (version literal)`;
          locations.push({ location, value, expected: canonical, ok: value === canonical });
          if (value !== canonical) {
            problems.push(`${location}: ${value} (expected ${canonical})`);
          }
        }
      }
    }
  }
}

export function collectVersions(root = ROOT) {
  const canonical = canonicalVersion(root);
  const expectedCargo = semverVersion(canonical);
  const locations = [];
  const problems = [];
  const skipped = [];

  const expectedFor = (site) => (site.kind === 'semver' ? expectedCargo : canonical);

  for (const site of SITES) {
    const file = path.join(root, site.path);
    if (!existsSync(file)) {
      if (!site.optional) problems.push(`${site.path}: file not found`);
      else skipped.push(site.label);
      continue;
    }
    const text = readText(file);
    const matches = allMatches(text, site.pattern);
    if (matches.length === 0) {
      if (site.optional && site.soft) {
        skipped.push(site.label);
        continue;
      }
      problems.push(`${site.path}: ${site.label} not found`);
      continue;
    }
    const distinct = [...new Set(matches.map((item) => item.value))];
    if (distinct.length > 1) {
      problems.push(`${site.path}: conflicting ${site.label} values ${distinct.join(', ')}`);
      continue;
    }
    const value = distinct[0];
    const expected = expectedFor(site);
    locations.push({ location: `${site.path} (${site.label})`, value, expected, ok: value === expected });
    if (value !== expected) {
      problems.push(`${site.path} (${site.label}): ${value} (expected ${expected})`);
    }
  }

  const lockEntries = cargoLockVersions(root);
  if (lockEntries.length === 0) {
    if (existsSync(path.join(root, 'Cargo.lock'))) {
      problems.push('Cargo.lock: no formularly workspace packages found');
    }
  } else {
    for (const entry of lockEntries) {
      locations.push({
        location: `Cargo.lock (${entry.name})`,
        value: entry.value,
        expected: expectedCargo,
        ok: entry.value === expectedCargo,
      });
      if (entry.value !== expectedCargo) {
        problems.push(`Cargo.lock (${entry.name}): ${entry.value} (expected ${expectedCargo})`);
      }
    }
  }

  scanNativeVersions(root, canonical, locations, problems);

  return { canonical, locations, problems, skipped };
}

export function checkVersion(root = ROOT, options = {}) {
  const { canonical, locations, problems, skipped } = collectVersions(root);
  const allProblems = [...problems];
  let wanted = '';
  if (options.expect) wanted = String(options.expect).trim().replace(/^v/, '');
  if (options.tag) {
    let candidate = String(options.tag).trim();
    if (candidate.startsWith('v')) candidate = candidate.slice(1);
    if (VERSION_RE.test(candidate)) {
      if (wanted && wanted !== candidate) {
        allProblems.push(`--expect ${wanted} conflicts with --tag ${options.tag}`);
      }
      wanted = candidate;
    } else if (/^\d+\.\d+/.test(candidate)) {
      allProblems.push(`tag ${options.tag} is not a four-part version such as v0.4.0.1`);
    }
  }
  if (wanted && wanted !== canonical) {
    allProblems.push(`canonical version ${canonical} does not match expected ${wanted}`);
  }
  return { canonical, locations, problems: allProblems, skipped };
}

/** Rewrite every version-bearing line to `version`. Returns the changed files. */
export function setVersion(root = ROOT, version = '') {
  const next = String(version).trim().replace(/^v/, '');
  if (!VERSION_RE.test(next)) {
    throw new Error(`version ${JSON.stringify(version)} must be four dot-separated numbers, for example 0.4.0.1`);
  }
  const nextCargo = semverVersion(next);
  let previous = '';
  try {
    previous = canonicalVersion(root);
  } catch {
    previous = '';
  }
  const changed = [];
  const byFile = new Map();
  for (const site of SITES) {
    if (!byFile.has(site.path)) byFile.set(site.path, []);
    byFile.get(site.path).push(site);
  }
  for (const [rel, sites] of byFile) {
    const file = path.join(root, rel);
    if (!existsSync(file)) continue;
    let text = readFileSync(file, 'utf8');
    let original = text;
    for (const site of sites) {
      const replacement = site.kind === 'semver' ? nextCargo : next;
      const regex = withFlags(site.pattern, 'gd');
      const edits = [];
      for (let match = regex.exec(text); match; match = regex.exec(text)) {
        if (!match.groups || match.groups.v === undefined) continue;
        const [start, end] = match.indices.groups.v;
        edits.push([start, end, replacement]);
        if (match[0].length === 0) regex.lastIndex += 1;
      }
      for (let index = edits.length - 1; index >= 0; index -= 1) {
        const [start, end, value] = edits[index];
        text = text.slice(0, start) + value + text.slice(end);
      }
    }
    if (text !== original) {
      const temp = `${file}.version-tmp`;
      writeFileSync(temp, text, 'utf8');
      renameSync(temp, file);
      changed.push(rel);
    }
  }
  if (previous && previous !== next) {
    const base = path.join(root, 'native', 'crates');
    if (existsSync(base)) {
      for (const rel of walkFiles(base, { skipDirs: ['target', '.git', 'node_modules'] })) {
        if (!rel.endsWith('.rs')) continue;
        const file = path.join(base, rel);
        const original = readFileSync(file, 'utf8');
        const pattern = new RegExp(`(?<![0-9.])${previous.replace(/\./g, '\\.')}(?![0-9.])`, 'g');
        const text = original.replace(pattern, next);
        if (text !== original) {
          const temp = `${file}.version-tmp`;
          writeFileSync(temp, text, 'utf8');
          renameSync(temp, file);
          changed.push(`native/crates/${rel}`);
        }
      }
    }
  }
  const lockFile = path.join(root, 'Cargo.lock');
  if (existsSync(lockFile)) {
    const original = readFileSync(lockFile, 'utf8');
    const text = original.replace(
      /(\[\[package\]\]\r?\nname = "formularly-[^"]+"\r?\nversion = ")([^"]+)(")/g,
      (match, head, value, tail) => `${head}${nextCargo}${tail}`
    );
    if (text !== original) {
      const temp = `${lockFile}.version-tmp`;
      writeFileSync(temp, text, 'utf8');
      renameSync(temp, lockFile);
      changed.push('Cargo.lock');
    }
  }
  return changed;
}

function printReport(result, asJson) {
  if (asJson) {
    process.stdout.write(`${JSON.stringify(result, null, 2)}\n`);
    return;
  }
  for (const location of result.locations) {
    const status = location.ok ? 'ok  ' : 'FAIL';
    console.log(`${status} ${location.location}: ${location.value}`);
  }
  for (const problem of result.problems) console.log(`FAIL ${problem}`);
  if (result.problems.length) {
    console.log(`FAILED: ${result.problems.length} version problem(s) for ${result.canonical}`);
  } else {
    console.log(`OK: ${result.locations.length} version locations match ${result.canonical}`);
  }
}

export const check = checkVersion;

export function main(argv = process.argv.slice(2)) {
  const { values } = parseArgs({
    args: argv,
    options: {
      root: { type: 'string', default: ROOT },
      expect: { type: 'string', default: '' },
      tag: { type: 'string', default: '' },
      set: { type: 'string', default: '' },
      json: { type: 'boolean', default: false },
      help: { type: 'boolean', default: false },
    },
  });
  if (values.help) {
    console.log('Usage: node scripts/ci/check_version.mjs [--root DIR] [--expect V] [--tag TAG] [--set V] [--json]');
    return 0;
  }
  const root = path.resolve(values.root);
  try {
    if (values.set) {
      const changed = setVersion(root, values.set);
      for (const rel of changed) console.log(`updated ${rel}`);
      const result = checkVersion(root, { expect: values.set });
      printReport(result, values.json);
      return result.problems.length ? 1 : 0;
    }
    const result = checkVersion(root, { expect: values.expect, tag: values.tag });
    printReport(result, values.json);
    return result.problems.length ? 1 : 0;
  } catch (error) {
    console.log(`FAIL ${error.message}`);
    return 1;
  }
}

if (process.argv[1] && path.resolve(process.argv[1]) === path.resolve(fileURLToPath(import.meta.url))) {
  process.exitCode = main();
}

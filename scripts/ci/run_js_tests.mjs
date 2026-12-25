#!/usr/bin/env node
// Run the JavaScript test suite with an explicitly enumerated file list.
//
// Node's test runner can expand a glob itself, but passing the sorted file
// list works on every Node.js 20+ release and every shell, including
// Windows PowerShell and cmd where the shell does not expand tests/js/*.test.mjs.
import { existsSync, readdirSync } from 'node:fs';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { parseArgs } from 'node:util';
import { fileURLToPath } from 'node:url';
import { ROOT } from './common.mjs';

export function discover(root = ROOT, directory = 'tests/js') {
  const folder = path.join(root, directory);
  if (!existsSync(folder)) return [];
  return readdirSync(folder)
    .filter((name) => name.endsWith('.test.mjs'))
    .sort()
    .map((name) => path.join(folder, name));
}

export function findNode(explicit = '') {
  const candidates = [];
  if (explicit) candidates.push(explicit);
  if (process.env.NODE) candidates.push(process.env.NODE);
  candidates.push('node');
  candidates.push(process.execPath);
  for (const candidate of candidates) {
    if (candidate === process.execPath) return process.execPath;
    if (candidate === 'node') {
      const probe = spawnSync('node', ['--version'], { encoding: 'utf8' });
      if (probe.status === 0) return 'node';
      continue;
    }
    if (existsSync(candidate)) return candidate;
  }
  return '';
}

export function main(argv = process.argv.slice(2)) {
  const { values } = parseArgs({
    args: argv,
    options: {
      root: { type: 'string', default: ROOT },
      node: { type: 'string', default: '' },
      list: { type: 'boolean', default: false },
      help: { type: 'boolean', default: false },
    },
  });
  if (values.help) {
    console.log('Usage: node scripts/ci/run_js_tests.mjs [--root DIR] [--node PATH] [--list]');
    return 0;
  }
  const root = path.resolve(values.root);
  const files = discover(root);
  if (values.list) {
    for (const file of files) console.log(path.relative(root, file).split(path.sep).join('/'));
    return files.length ? 0 : 1;
  }
  if (!files.length) {
    console.log(`FAIL no JavaScript test files found in ${path.join(root, 'tests', 'js')}`);
    return 1;
  }
  const node = findNode(values.node);
  if (!node) {
    console.log('FAIL node was not found on PATH; install Node.js 20 or newer');
    return 1;
  }
  const relative = files.map((file) => path.relative(root, file).split(path.sep).join('/'));
  console.log(`Running ${relative.length} JavaScript test files with ${node}`);
  const completed = spawnSync(node, ['--test', ...relative], { cwd: root, stdio: 'inherit' });
  if (completed.status !== 0) {
    console.log(`FAIL JavaScript tests exited with ${completed.status}`);
    return completed.status || 1;
  }
  console.log(`OK: ${relative.length} JavaScript test files passed`);
  return 0;
}

if (process.argv[1] && path.resolve(process.argv[1]) === path.resolve(fileURLToPath(import.meta.url))) {
  process.exitCode = main();
}

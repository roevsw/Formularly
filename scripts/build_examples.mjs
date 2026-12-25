#!/usr/bin/env node
// Rebuild examples/ with the native Formularly command.
//
// Uses the release binary when one is already built, otherwise runs the
// native CLI through cargo. No Python is involved.
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const outIndex = process.argv.indexOf('--out');
const out = outIndex >= 0 && process.argv[outIndex + 1]
  ? path.resolve(process.argv[outIndex + 1])
  : path.join(ROOT, 'examples');

function findBinary() {
  const names = process.platform === 'win32' ? ['formularly.exe', 'formularly'] : ['formularly'];
  const dirs = [
    process.env.FORMULARLY_TARGET,
    path.join(ROOT, 'target', 'release'),
    path.join(ROOT, 'native', 'target', 'release'),
    process.env.CARGO_TARGET_DIR ? path.join(process.env.CARGO_TARGET_DIR, 'release') : null,
  ].filter(Boolean);
  for (const dir of dirs) {
    for (const name of names) {
      const candidate = path.join(dir, name);
      if (fs.existsSync(candidate)) return candidate;
    }
  }
  return null;
}

const binary = process.env.FORMULARLY_BINARY || findBinary();
const extra = [];
const argv = process.argv.slice(2);
for (let i = 0; i < argv.length; i += 1) {
  if (argv[i] === '--out') { i += 1; continue; }
  extra.push(argv[i]);
}
let result;
if (binary) {
  result = spawnSync(binary, ['examples', '--out', out, ...extra], {
    cwd: ROOT,
    stdio: 'inherit',
  });
} else {
  result = spawnSync('cargo', ['run', '--release', '-p', 'formularly-cli', '--', 'examples', '--out', out, ...extra], {
    cwd: ROOT,
    stdio: 'inherit',
  });
}
process.exit(result.status ?? 1);

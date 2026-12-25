#!/usr/bin/env node
// Cross-platform Python launcher for the package.json helper scripts.
// Tries FORMULARLY_PYTHON, python3, python and the Windows py launcher.
import { spawnSync } from 'node:child_process';

const args = process.argv.slice(2);
const candidates = [];
if (process.env.FORMULARLY_PYTHON) candidates.push([process.env.FORMULARLY_PYTHON]);
if (process.platform === 'win32') {
  candidates.push(['py', '-3'], ['python'], ['python3']);
} else {
  candidates.push(['python3'], ['python']);
}
let lastError = null;
for (const [command, ...prefix] of candidates) {
  const result = spawnSync(command, [...prefix, ...args], { stdio: 'inherit' });
  if (result.error) { lastError = result.error; continue; }
  process.exit(result.status === null ? 1 : result.status);
}
console.error(`run_py: could not start Python (${lastError ? lastError.message : 'not found'}); set FORMULARLY_PYTHON`);
process.exit(127);

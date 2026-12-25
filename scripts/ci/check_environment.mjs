#!/usr/bin/env node
// Check that the CI host provides the tools and text handling the suites use.
//
// Prints the Node.js, Cargo and rustc versions, confirms that the Node.js
// release is 20 or newer, and writes and reads back a UTF-8 file in a
// temporary directory so a broken locale or file system shows up early.
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { parseArgs } from 'node:util';
import { fileURLToPath } from 'node:url';
import { ROOT, run } from './common.mjs';

export function environmentReport() {
  const problems = [];
  const major = Number(process.versions.node.split('.')[0]);
  const report = {
    node: process.version,
    platform: `${process.platform} ${process.arch}`,
    cargo: 'not found',
    rustc: 'not found',
    cwd: ROOT,
  };
  if (!(major >= 20)) problems.push(`Node.js ${process.version} is older than 20`);
  for (const tool of ['cargo', 'rustc']) {
    const result = run(tool, ['--version']);
    if (result.status === 0) report[tool] = result.stdout.trim();
    else problems.push(`${tool} was not found on PATH`);
  }
  return { report, problems };
}

export function main(argv = process.argv.slice(2)) {
  parseArgs({ args: argv, options: { help: { type: 'boolean', default: false } } });
  const { report, problems } = environmentReport();
  console.log(`node: ${report.node} (${report.platform}) at ${process.execPath}`);
  console.log(`cargo: ${report.cargo}`);
  console.log(`rustc: ${report.rustc}`);
  if (problems.length) {
    for (const problem of problems) console.log(`FAIL ${problem}`);
    return 1;
  }
  const probeText = 'Formularly \u2014 \u2713 \u03c0\n';
  const temp = mkdtempSync(path.join(os.tmpdir(), 'formularly-ci-'));
  try {
    const probe = path.join(temp, 'probe.txt');
    writeFileSync(probe, probeText, 'utf8');
    if (readFileSync(probe, 'utf8') !== probeText) {
      console.log('FAIL UTF-8 file read back different text');
      return 1;
    }
  } finally {
    rmSync(temp, { recursive: true, force: true });
  }
  console.log('OK: plain environment, UTF-8 file I/O available');
  return 0;
}

if (process.argv[1] && path.resolve(process.argv[1]) === path.resolve(fileURLToPath(import.meta.url))) {
  process.exitCode = main();
}

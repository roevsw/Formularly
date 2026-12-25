// Checks that the packaged Office add-in archives in dist/ contain exactly
// the files in office/ with no stale entries.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync, statSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { readZip } from '../../scripts/ci/zip.mjs';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');

function filesUnder(folder) {
  const out = [];
  const visit = (current, prefix) => {
    for (const name of readdirSync(current).sort()) {
      const full = path.join(current, name);
      const rel = prefix ? `${prefix}/${name}` : name;
      if (statSync(full).isDirectory()) visit(full, rel);
      else out.push(rel);
    }
  };
  visit(folder, '');
  return out;
}

function namesFor(archive) {
  if (archive === 'formularly-office-addins.zip') {
    return ['word-addin', 'powerpoint-addin', 'shared']
      .flatMap((folder) => filesUnder(path.join(ROOT, 'office', folder)).map((rel) => `office/${folder}/${rel}`));
  }
  const host = archive.includes('word') ? 'word' : 'powerpoint';
  return [
    ...filesUnder(path.join(ROOT, 'office', `${host}-addin`)),
    ...filesUnder(path.join(ROOT, 'office', 'shared')).map((rel) => `shared/${rel}`),
  ];
}

for (const archive of [
  'formularly-word-addin.zip',
  'formularly-powerpoint-addin.zip',
  'formularly-office-addins.zip',
]) {
  test(`${archive} contains exactly the add-in sources`, () => {
    const entries = readZip(readFileSync(path.join(ROOT, 'dist', archive))).map((entry) => entry.name);
    assert.deepEqual(entries.slice().sort(), namesFor(archive).sort());
  });
}

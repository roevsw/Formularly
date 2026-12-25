#!/usr/bin/env node
// Build the installable packages in dist/ from the sources in office/ and
// integrations/. The archives are written deterministically (sorted entries,
// fixed timestamps) so the same tree produces the same bytes.
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';
import { ROOT, walkFiles } from './ci/common.mjs';
import { writeZip } from './ci/zip.mjs';

function files(folder) {
  return walkFiles(folder, { skipDirs: ['.git', '__pycache__', 'node_modules'] })
    .filter((name) => !name.endsWith('.pyc'))
    .map((name) => path.join(folder, name));
}

export function buildDist(root = ROOT) {
  const dist = path.join(root, 'dist');
  mkdirSync(dist, { recursive: true });
  const office = path.join(root, 'office');
  const shared = files(path.join(office, 'shared')).map((source) => ({
    source,
    name: `shared/${path.relative(path.join(office, 'shared'), source).split(path.sep).join('/')}`,
  }));
  for (const host of ['word', 'powerpoint']) {
    const addin = path.join(office, `${host}-addin`);
    const own = files(addin).map((source) => ({
      source,
      name: path.relative(addin, source).split(path.sep).join('/'),
    }));
    const out = path.join(dist, `formularly-${host}-addin.zip`);
    writeArchive(out, [...own, ...shared], root);
  }
  const both = [];
  for (const sub of ['word-addin', 'powerpoint-addin', 'shared']) {
    for (const source of files(path.join(office, sub))) {
      both.push({ source, name: path.relative(root, source).split(path.sep).join('/') });
    }
  }
  writeArchive(path.join(dist, 'formularly-office-addins.zip'), both, root);
  const libre = path.join(root, 'integrations', 'libreoffice');
  const oxt = files(libre).map((source) => ({
    source,
    name: path.relative(libre, source).split(path.sep).join('/'),
  }));
  writeArchive(path.join(dist, 'formularly-libreoffice.oxt'), oxt, root);
}

function writeArchive(out, entries, root = ROOT) {
  const records = entries
    .slice()
    .sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0))
    .map(({ source, name }) => ({
      name,
      data: readFileSync(source),
      executable: /\.(sh|command)$/i.test(name),
    }));
  writeFileSync(out, writeZip(records));
  const rel = path.relative(root, out).split(path.sep).join('/');
  console.log(`${rel}  ${records.length} files`);
}

export function main(argv = process.argv.slice(2)) {
  parseArgs({ args: argv, options: { help: { type: 'boolean', default: false } } });
  buildDist(ROOT);
  return 0;
}

if (process.argv[1] && path.resolve(process.argv[1]) === path.resolve(fileURLToPath(import.meta.url))) {
  process.exitCode = main();
}

/**
 * Translator files opened through a linked folder (macOS: /var is a link to
 * /private/var, so every temporary folder is reached through a link) still
 * resolve their includes inside the translator directory, and an include that
 * really leaves the directory is still refused.
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { loadTDLFile, createDirectoryLoader } from '../../app/js/core/tdl-node.js';
import { TDLParseError } from '../../app/js/core/tdl.js';

function linkedFolder(t) {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'formularly-tdl-link-'));
  const real = path.join(base, 'real');
  const link = path.join(base, 'link');
  fs.mkdirSync(real);
  try {
    fs.symlinkSync(real, link, process.platform === 'win32' ? 'junction' : 'dir');
  } catch (error) {
    fs.rmSync(base, { recursive: true, force: true });
    t.skip(`cannot create a folder link here: ${error.code || error.message}`);
    return null;
  }
  return { base, real, link };
}

test('includes resolve when the translator folder is reached through a link', (t) => {
  const dirs = linkedFolder(t);
  if (!dirs) return;
  try {
    fs.writeFileSync(path.join(dirs.real, 'base.tdl'), 'var/"Tag" = "B"; eqn = "<Tag>#"; char/0x0078 = "x"; slot/1 = "#"; slot/t = "#";', 'utf8');
    fs.writeFileSync(path.join(dirs.real, 'main.tdl'), '\x4d\x61\x74\x68\x54\x79\x70\x65 Output Translator 1.0: "Linked", "linked folder", language\ninclude "base.tdl";\n', 'utf8');
    // Opened through the link, as a macOS temporary folder always is.
    const document = loadTDLFile(path.join(dirs.link, 'main.tdl'));
    assert.equal(document.header.title, 'Linked');
    const loader = createDirectoryLoader(dirs.link);
    assert.match(loader('base.tdl', { fromFile: path.join(dirs.link, 'main.tdl') }).source, /var\/"Tag"/);
  } finally {
    fs.rmSync(dirs.base, { recursive: true, force: true });
  }
});

test('an include that leaves the linked translator folder is still refused', (t) => {
  const dirs = linkedFolder(t);
  if (!dirs) return;
  try {
    fs.writeFileSync(path.join(dirs.base, 'outside.tdl'), 'eqn = "#";', 'utf8');
    fs.writeFileSync(path.join(dirs.real, 'escape.tdl'), '\x4d\x61\x74\x68\x54\x79\x70\x65 Output Translator 1.0: "Escape", "escape", language\ninclude "../outside.tdl";\n', 'utf8');
    assert.throws(() => loadTDLFile(path.join(dirs.link, 'escape.tdl')),
      (err) => err instanceof TDLParseError && err.code === 'include_outside_root');
  } finally {
    fs.rmSync(dirs.base, { recursive: true, force: true });
  }
});

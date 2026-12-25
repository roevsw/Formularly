#!/usr/bin/env node
// Mock Apps Script host check for integrations/google-docs/Code.gs.
//
// Google Apps Script cannot run outside Google's servers; this harness provides
// a minimal DocumentApp / PropertiesService / UrlFetchApp / Utilities / HtmlService
// implementation in Node and exercises the add-on's own functions against a live
// Formularly service.  It validates the script logic (insert, list, cursor
// lookup, update, delete, menu wiring) and the Sidebar script syntax.
//
// Usage: node scripts/integration_smoke/google_docs_mock_check.mjs [serviceUrl]
//   serviceUrl defaults to http://127.0.0.1:8000
//   PROJECT_ROOT overrides the repository root (default: two directories above this script)
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import crypto from 'node:crypto';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = process.env.PROJECT_ROOT || path.resolve(HERE, '..', '..');
const SERVICE = (process.argv[2] || 'http://127.0.0.1:8000').replace(/\/+$/, '');
const results = [];
const check = (name, ok, detail = '') => {
  results.push({ name, ok: Boolean(ok), detail: String(detail) });
  console.log(`${ok ? 'PASS' : 'FAIL'} ${name}${ok || !detail ? '' : ' :: ' + detail}`);
};

function curl(args) {
  const res = spawnSync('curl', ['-sS', '-m', '30', ...args], { encoding: 'buffer', maxBuffer: 64 * 1024 * 1024 });
  if (res.error) throw new Error('curl failed: ' + res.error.message);
  return res;
}

class FakeInlineImage {
  constructor(doc, blob) {
    this.doc = doc;
    this.blob = blob;
    this.type = 'INLINE_IMAGE';
    this.description = '';
    this.title = '';
    this.parent = null;
  }
  getType() { return 'INLINE_IMAGE'; }
  asInlineImage() { return this; }
  getDescription() { return this.description; }
  setDescription(v) { this.description = v; return this; }
  getTitle() { return this.title; }
  setTitle(v) { this.title = v; return this; }
  getParent() { return this.parent; }
  getBlob() { return this.blob; }
  removeFromParent() {
    if (!this.parent) return;
    const i = this.parent.children.indexOf(this);
    if (i >= 0) this.parent.children.splice(i, 1);
    this.parent = null;
  }
}

class FakeParagraph {
  constructor(doc) {
    this.doc = doc;
    this.type = 'PARAGRAPH';
    this.children = [];
  }
  getType() { return 'PARAGRAPH'; }
  asParagraph() { return this; }
  getNumChildren() { return this.children.length; }
  getChild(i) { return this.children[i]; }
  appendInlineImage(blob) {
    const img = new FakeInlineImage(this.doc, blob);
    img.parent = this;
    img.indexInParagraph = this.children.length;
    this.children.push(img);
    return img;
  }
  insertInlineImage(idx, blob) {
    const img = new FakeInlineImage(this.doc, blob);
    img.parent = this;
    this.children.splice(idx, 0, img);
    return img;
  }
  getParent() { return this.doc.getBody(); }
}

class FakeBody {
  constructor() { this.children = []; }
  getType() { return 'BODY_SECTION'; }
  getNumChildren() { return this.children.length; }
  getChild(i) { return this.children[i]; }
  appendParagraph() {
    const p = new FakeParagraph(this.doc);
    p.parent = this;
    this.children.push(p);
    return p;
  }
}

class FakeDocument {
  constructor() {
    this.body = new FakeBody();
    this.body.doc = this;
    this.cursor = null;
  }
  getBody() { return this.body; }
  getCursor() { return this.cursor; }
  setCursorAtParagraph(p) {
    this.cursor = {
      getElement: () => p,
      getOffset: () => 0,
      insertInlineImage: (blob) => p.appendInlineImage(blob),
    };
  }
}

const doc = new FakeDocument();
const scriptProps = new Map([['EQUATION_SERVICE_URL', SERVICE]]);
const docProps = new Map();
const menuItems = [];
const alerts = [];
let sidebarShown = 0;

const DocumentApp = {
  ElementType: { PARAGRAPH: 'PARAGRAPH', INLINE_IMAGE: 'INLINE_IMAGE', LIST_ITEM: 'LIST_ITEM', TABLE: 'TABLE' },
  getActiveDocument: () => doc,
  getUi: () => ({
    createAddonMenu: () => {
      const menu = {
        addItem(title, fn) { menuItems.push([title, fn]); return menu; },
        addToUi() { return menu; },
      };
      return menu;
    },
    showSidebar: () => { sidebarShown += 1; },
    alert: (msg) => { alerts.push(msg); },
  }),
};

const PropertiesService = {
  getScriptProperties: () => ({ getProperty: (k) => scriptProps.get(k) ?? null }),
  getDocumentProperties: () => ({
    getProperties: () => Object.fromEntries(docProps.entries()),
    getProperty: (k) => docProps.get(k) ?? null,
    setProperty: (k, v) => { docProps.set(k, v); },
    deleteProperty: (k) => { docProps.delete(k); },
  }),
};

const UrlFetchApp = {
  fetch(url, opts = {}) {
    const method = (opts.method || 'get').toUpperCase();
    const args = ['-X', method];
    if (opts.contentType) args.push('-H', `Content-Type: ${opts.contentType}`);
    if (opts.payload) args.push('--data-binary', opts.payload);
    args.push('-w', '\n%{http_code}', url);
    const res = curl(args);
    const raw = res.stdout || Buffer.alloc(0);
    const cut = raw.lastIndexOf(0x0a);
    const code = Number(raw.subarray(cut + 1).toString('utf8').trim());
    const bytes = Buffer.from(raw.subarray(0, cut));
    const text = bytes.toString('utf8');
    return {
      getResponseCode: () => code,
      getContentText: () => text,
      getBlob: () => {
        const blob = { bytes, name: 'download.bin', setName(n) { this.name = n; return this; }, getName() { return this.name; }, getBytes() { return bytes; } };
        return blob;
      },
    };
  },
};

const Utilities = { getUuid: () => crypto.randomUUID() };
const HtmlService = {
  createTemplateFromFile: () => ({ evaluate: () => ({ setTitle() { return this; }, setWidth() { return this; } }) }),
};

const sandbox = {
  console,
  DocumentApp,
  PropertiesService,
  UrlFetchApp,
  Utilities,
  HtmlService,
  Date,
  JSON,
  Object,
  String,
  Number,
  Boolean,
  Array,
  Math,
  Error,
  RegExp,
};
const context = vm.createContext(sandbox);
const codeGs = fs.readFileSync(path.join(ROOT, 'integrations/google-docs/Code.gs'), 'utf8');
const sidebar = fs.readFileSync(path.join(ROOT, 'integrations/google-docs/Sidebar.html'), 'utf8');

try {
  new vm.Script(codeGs, { filename: 'Code.gs' });
  check('Code.gs parses', true);
} catch (err) {
  check('Code.gs parses', false, err.message);
}
try {
  const scripts = [...sidebar.matchAll(/<script(?:\s[^>]*)?>([\s\S]*?)<\/script>/g)].map((m) => m[1]);
  const inline = scripts.filter((s) => s.trim().length > 0);
  inline.forEach((src) => new vm.Script(src, { filename: 'Sidebar.html' }));
  check('Sidebar.html inline script parses', inline.length > 0, `${inline.length} block(s)`);
} catch (err) {
  check('Sidebar.html inline script parses', false, err.message);
}

try {
  vm.runInContext(codeGs, context, { filename: 'Code.gs' });
  check('Code.gs evaluates with Apps Script mock', true);
} catch (err) {
  check('Code.gs evaluates with Apps Script mock', false, err.stack || err.message);
}

if (results.every((r) => r.ok)) {
  try {
    context.onOpen({});
    check('onOpen registers two menu items', menuItems.length === 2, menuItems.map((m) => m[0]).join(', '));
    check('serviceOnline reaches the service', context.serviceOnline() === true);

    // Insert with cursor in a paragraph.
    const p0 = doc.getBody().appendParagraph();
    doc.setCursorAtParagraph(p0);
    const inserted = context.insertEquation({ latex: 'x^2+1', title: 'Equation' });
    check('insertEquation returns ok and id', inserted.ok === true && /^eq_[0-9a-f]{12}$/.test(inserted.id), JSON.stringify(inserted.id));
    const img1 = p0.children[0];
    check('insertEquation inserts inline image', p0.children.length === 1 && img1 && img1.getType() === 'INLINE_IMAGE');
    check('image description carries eqe:v1 id', img1.getDescription() === 'eqe:v1:' + inserted.id, img1.getDescription());
    check('image title and PNG bytes', img1.getTitle() === 'Equation' && img1.blob.bytes.subarray(0, 8).toString('hex') === '89504e470d0a1a0a', `${img1.title} ${img1.blob.bytes.length} bytes`);
    check('document property stores latex', JSON.parse(docProps.get('eqe:' + inserted.id)).latex === 'x^2+1');

    // List and cursor lookup.
    const listed = context.listEquations();
    check('listEquations returns the record', listed.length === 1 && listed[0].id === inserted.id, JSON.stringify(listed.map((e) => e.id)));
    doc.cursor = { getElement: () => img1, getOffset: () => 0 };
    const atCursor = context.equationAtCursor();
    check('equationAtCursor finds the equation', atCursor && atCursor.id === inserted.id, JSON.stringify(atCursor));
    const textRun = { getType: () => 'TEXT', getParent: () => p0 };
    doc.cursor = { getElement: () => textRun, getOffset: () => 0 };
    const atOffset = context.equationAtCursor();
    check('equationAtCursor finds neighbour image by offset', atOffset && atOffset.id === inserted.id, JSON.stringify(atOffset));

    // Update in place.
    const updated = context.updateEquation({ id: inserted.id, latex: '\\frac{a}{b}', title: 'Fraction' });
    check('updateEquation bumps revision', updated.ok === true && updated.entry.rev === 2, JSON.stringify(updated.entry));
    check('updateEquation keeps one image with same id', p0.children.length === 1 && p0.children[0].getDescription() === 'eqe:v1:' + inserted.id && p0.children[0].getTitle() === 'Fraction');
    check('updateEquation stores new latex', JSON.parse(docProps.get('eqe:' + inserted.id)).latex === '\\frac{a}{b}');

    // Insert without cursor appends a paragraph.
    doc.cursor = null;
    const appended = context.insertEquation({ latex: '\\int_0^1 x^2 dx', title: 'Integral' });
    const lastPara = doc.getBody().getChild(doc.getBody().getNumChildren() - 1);
    check('insertEquation without cursor appends paragraph', appended.ok === true && lastPara.children.length === 1 && lastPara.children[0].getDescription() === 'eqe:v1:' + appended.id);

    // Edit at cursor opens the sidebar; alert when nothing is under the cursor.
    doc.cursor = { getElement: () => p0.children[0], getOffset: () => 0 };
    context.editAtCursor();
    check('editAtCursor opens sidebar for an equation', sidebarShown === 1 && alerts.length === 0, `shown=${sidebarShown} alerts=${alerts.length}`);

    // Delete removes the image and the property.
    const before = docProps.size;
    const deleted = context.deleteEquation(inserted.id);
    check('deleteEquation removes record and image', deleted.ok === true && !docProps.has('eqe:' + inserted.id) && p0.children.length === 0, `props ${before} -> ${docProps.size}`);
    check('listEquations after delete', context.listEquations().length === 1);
  } catch (err) {
    check('add-on flow completes', false, err.stack || err.message);
  }
}

const passed = results.filter((r) => r.ok).length;
console.log(`SUMMARY ${passed}/${results.length} ${passed === results.length ? 'OK' : 'FAILED'}`);
process.exit(passed === results.length ? 0 : 1);

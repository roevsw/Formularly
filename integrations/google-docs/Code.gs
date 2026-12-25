/**
 * Formularly — Google Docs add-on.
 *
 * Equations are inserted as inline PNG images rendered by Formularly service
 * (/api/export/png). The canonical LaTeX/AST JSON is stored in Google Docs
 * Document Properties under `eqe:<id>` and the image carries the id in its
 * description (`eqe:v1:<id>`), enabling in-place round-trip editing via the
 * sidebar. Configure Script Property EQUATION_SERVICE_URL (public HTTPS base).
 */
const TAG_PREFIX = 'eqe:v1:';
const PROP_PREFIX = 'eqe:';
const ID_ALPHABET = '0123456789ABCDEFGHJKMNPQRSTVWXYZ';

/** eq_ plus 12 uppercase Crockford base32 characters; UUID hex is a subset. */
function newEquationId_() {
  const hex = Utilities.getUuid().replace(/-/g, '').toUpperCase();
  return 'eq_' + hex.slice(0, 12);
}

function onOpen(e) {
  DocumentApp.getUi()
    .createAddonMenu()
    .addItem('Open equation editor', 'showSidebar')
    .addItem('Edit equation at cursor', 'editAtCursor')
    .addToUi();
}

function onInstall(e) { onOpen(e); }

function showSidebar() {
  const html = HtmlService.createTemplateFromFile('Sidebar').evaluate()
    .setTitle('Formularly for Google Docs')
    .setWidth(340);
  DocumentApp.getUi().showSidebar(html);
}

function getServiceUrl() {
  const url = PropertiesService.getScriptProperties().getProperty('EQUATION_SERVICE_URL');
  if (!url) throw new Error('Set Script Property EQUATION_SERVICE_URL to your public Formularly HTTPS base URL (e.g. https://editor.example.org).');
  return url.replace(/\/+$/, '');
}

function serviceOnline() {
  try {
    const base = getServiceUrl();
    const res = UrlFetchApp.fetch(base + '/api/health', { muteHttpExceptions: true });
    return res.getResponseCode() === 200;
  } catch (err) { return false; }
}

function renderPng_(latex, ast, title) {
  const base = getServiceUrl();
  const res = UrlFetchApp.fetch(base + '/api/export/png', {
    method: 'post',
    contentType: 'application/json',
    payload: JSON.stringify({ latex: latex, ast: ast || null, title: title || 'Equation', font_size: 28 }),
    muteHttpExceptions: true,
  });
  if (res.getResponseCode() !== 200) {
    throw new Error('Render service failed (' + res.getResponseCode() + '): ' + res.getContentText().slice(0, 200));
  }
  return res.getBlob().setName('equation.png');
}

function describe_(entry) {
  return JSON.stringify({ id: entry.id, title: entry.title, latex: entry.latex, ast: entry.ast || null, rev: entry.rev, updatedAt: entry.updatedAt });
}

function listEquations() {
  const all = PropertiesService.getDocumentProperties().getProperties();
  const out = [];
  Object.keys(all).forEach(function (k) {
    if (k.indexOf(PROP_PREFIX) !== 0) return;
    try { out.push(JSON.parse(all[k])); } catch (e) {}
  });
  return out.sort(function (a, b) { return (b.updatedAt || '').localeCompare(a.updatedAt || ''); });
}

function findEquation_(id) {
  const raw = PropertiesService.getDocumentProperties().getProperty(PROP_PREFIX + id);
  return raw ? JSON.parse(raw) : null;
}

function saveEquationRecord_(entry) {
  PropertiesService.getDocumentProperties().setProperty(PROP_PREFIX + entry.id, JSON.stringify(entry));
}

function findImageByTag_(doc, id) {
  const tag = TAG_PREFIX + id;
  let found = null;
  function walk(el) {
    if (found || !el) return;
    const type = el.getType();
    if (type === DocumentApp.ElementType.INLINE_IMAGE) {
      const img = el.asInlineImage();
      if ((img.getDescription() || '').indexOf(tag) >= 0) { found = img; return; }
    }
    if (type === DocumentApp.ElementType.PARAGRAPH) {
      const p = el.asParagraph();
      for (let i = 0; i < p.getNumChildren(); i++) walk(p.getChild(i));
    } else if (type === DocumentApp.ElementType.LIST_ITEM) {
      const li = el.asListItem();
      for (let i = 0; i < li.getNumChildren(); i++) walk(li.getChild(i));
    } else if (type === DocumentApp.ElementType.TABLE) {
      const t = el.asTable();
      for (let r = 0; r < t.getNumRows(); r++) for (let c = 0; c < t.getRow(r).getNumCells(); c++) walk(t.getRow(r).getCell(c));
    }
  }
  const body = doc.getBody();
  for (let i = 0; i < body.getNumChildren(); i++) walk(body.getChild(i));
  return found;
}

function insertEquation(payload) {
  const doc = DocumentApp.getActiveDocument();
  const latex = (payload.latex || '').trim();
  if (!latex) throw new Error('Enter a LaTeX equation first.');
  const id = payload.id || newEquationId_();
  const title = payload.title || 'Equation';
  const blob = renderPng_(latex, payload.ast || null, title);
  const cursor = doc.getCursor();
  let img;
  if (cursor) {
    img = cursor.insertInlineImage(blob);
  } else {
    const body = doc.getBody();
    const p = body.appendParagraph('');
    img = p.appendInlineImage(blob);
  }
  img.setDescription(TAG_PREFIX + id);
  img.setTitle(title);
  const entry = { id: id, title: title, latex: latex, ast: payload.ast || null, rev: 1, updatedAt: new Date().toISOString() };
  saveEquationRecord_(entry);
  return { ok: true, id: id, entry: entry };
}

function updateEquation(payload) {
  const doc = DocumentApp.getActiveDocument();
  const id = payload.id;
  if (!id) throw new Error('Equation id is required.');
  const old = findEquation_(id);
  if (!old) throw new Error('No stored equation record for ' + id);
  const img = findImageByTag_(doc, id);
  if (!img) throw new Error('The equation image was not found in this document (it may have been deleted).');
  const latex = (payload.latex || '').trim();
  const blob = renderPng_(latex, payload.ast || null, payload.title || old.title || 'Equation');
  const parent = img.getParent();
  // Insert new image next to the old one, then remove the old image.
  let newImg;
  if (parent.getType() === DocumentApp.ElementType.PARAGRAPH) {
    const p = parent.asParagraph();
    let idx = -1;
    for (let i = 0; i < p.getNumChildren(); i++) if (p.getChild(i).getType() === DocumentApp.ElementType.INLINE_IMAGE && p.getChild(i).getDescription && p.getChild(i).getDescription().indexOf(TAG_PREFIX + id) >= 0) { idx = i; break; }
    if (idx < 0) throw new Error('Could not locate equation image index.');
    newImg = p.insertInlineImage(idx + 1, blob);
    img.removeFromParent();
  } else {
    throw new Error('Equation image is not inside a paragraph; move it into a paragraph first.');
  }
  newImg.setDescription(TAG_PREFIX + id);
  newImg.setTitle(payload.title || old.title || 'Equation');
  const entry = { id: id, title: payload.title || old.title || 'Equation', latex: latex, ast: payload.ast || null, rev: (old.rev || 0) + 1, updatedAt: new Date().toISOString() };
  saveEquationRecord_(entry);
  return { ok: true, id: id, entry: entry };
}

function deleteEquation(id) {
  const doc = DocumentApp.getActiveDocument();
  const img = findImageByTag_(doc, id);
  if (img) img.removeFromParent();
  PropertiesService.getDocumentProperties().deleteProperty(PROP_PREFIX + id);
  return { ok: true };
}

/** Sidebar helper: find equation under current cursor/selection. */
function equationAtCursor() {
  const doc = DocumentApp.getActiveDocument();
  const cursor = doc.getCursor();
  if (!cursor) return null;
  const el = cursor.getElement();
  let node = el;
  for (let depth = 0; depth < 6 && node; depth++) {
    if (node.getType() === DocumentApp.ElementType.INLINE_IMAGE) {
      const desc = node.asInlineImage().getDescription() || '';
      if (desc.indexOf(TAG_PREFIX) === 0) {
        const id = desc.slice(TAG_PREFIX.length).split(/\s/)[0];
        const entry = findEquation_(id);
        if (entry) return entry;
      }
    }
    node = node.getParent ? node.getParent() : null;
  }
  // Check neighbour element in paragraph around cursor offset
  try {
    const container = el.getParent();
    if (container && container.getType() === DocumentApp.ElementType.PARAGRAPH) {
      const p = container.asParagraph();
      const offset = cursor.getOffset();
      for (const i of [offset, offset - 1, offset + 1]) {
        if (i < 0 || i >= p.getNumChildren()) continue;
        const ch = p.getChild(i);
        if (ch.getType() === DocumentApp.ElementType.INLINE_IMAGE) {
          const desc = ch.asInlineImage().getDescription() || '';
          if (desc.indexOf(TAG_PREFIX) === 0) {
            const id = desc.slice(TAG_PREFIX.length).split(/\s/)[0];
            const entry = findEquation_(id);
            if (entry) return entry;
          }
        }
      }
    }
  } catch (e) {}
  return null;
}

function editAtCursor() {
  const entry = equationAtCursor();
  if (entry) {
    showSidebar();
    // Sidebar reads getCursorEquation() on load.
  } else {
    DocumentApp.getUi().alert('Place the cursor next to an equation created by Formularly, then try again.');
  }
}

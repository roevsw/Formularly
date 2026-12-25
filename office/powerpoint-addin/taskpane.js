// PowerPoint taskpane: preview LaTeX, insert Formularly own equation slides, attach or
// read lossless JSON metadata on selected shapes, open in Formularly, and calculate the selected shape.
import { ensureMetrics, latexToAst, renderPreview, astToLatex } from '../shared/preview.js';
import { getSelectedShapeOrNull, saveEquationMetaOnShape, readEquationMetaFromShape } from '../shared/pptx-addin.js';
import { mintEquationId } from '../shared/equation-meta.js';
import { insertOwnEquationSlide, defaultServiceBase } from '../shared/own-equation.js';
import { openEquationInFormularly } from '../shared/open-link.js';
import { createSelectionCalcPanel } from '../shared/calc-panel.js';
import { readPowerPointSelectionPayload, insertResultSlideInPowerPoint } from '../shared/selection-office.js';

const $ = id => document.getElementById(id);
const state = { ast: null, office: false, busy: false, id: null, rev: null, lastInsert: null };
const dark = window.matchMedia?.('(prefers-color-scheme: dark)').matches;
let calcPanel = null;

function setMsg(text, cls = '') { const el = $('msg'); el.textContent = text; el.className = 'msg ' + cls; }
function setStatus(text, cls = '') { const el = $('status'); el.textContent = text; el.className = 'status ' + cls; }
function setBusy(b) { state.busy = b; ['btn-slide', 'btn-load', 'btn-meta', 'btn-open'].forEach(id => { $(id).disabled = b; }); }

function refreshPreview() {
  const { ast, warnings } = latexToAst($('latex').value, true);
  state.ast = ast;
  renderPreview($('preview'), ast, dark);
  if (warnings?.length) setStatus('LaTeX warning: ' + warnings[0], 'error');
}

function arrayBufferToBase64(buf) {
  let bin = ''; const bytes = new Uint8Array(buf); const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
  return btoa(bin);
}

async function insertSlide() {
  if (state.busy) return;
  if (!state.office) { setMsg('Preview mode — open this taskpane inside PowerPoint to insert.', 'error'); return; }
  setBusy(true); setMsg('Generating Formularly equation slide…');
  try {
    const { ast } = latexToAst($('latex').value, true);
    const res = await PowerPoint.run(async context => insertOwnEquationSlide(context, {
      latex: $('latex').value, ast, title: 'Formularly equation',
    }));
    const latexText = $('latex').value;
    state.id = res.id || state.id;
    state.rev = res.rev || 1;
    state.lastInsert = { id: state.id, rev: state.rev, ast, latex: latexText, display: true };
    setMsg('Inserted a new slide with Formularly\'s own equation (OLE object + vector picture).', 'ok');
    if (res.metadataStored) {
      setStatus('New equation slide inserted after the current slide. On Windows desktop double-click the equation to open it in Formularly; on Mac or the web select the shape and press Load metadata from selected shape to edit here. Equation metadata was stored with the presentation.', 'ok');
    } else if (res.metadataError) {
      setStatus('New equation slide inserted, but the equation metadata was not stored: ' + res.metadataError + '. Select the shape and press Attach JSON metadata to selected shape.', 'error');
    } else if (res.metadataNote) {
      setStatus('New equation slide inserted. ' + res.metadataNote + ': select the shape and press Attach JSON metadata to selected shape, or use the package editor for full fidelity.', 'ok');
    } else {
      setStatus('New equation slide inserted. This host does not support presentation custom XML (PowerPointApi 1.7): select the shape and press Attach JSON metadata to selected shape, or use the package editor for full fidelity.', 'ok');
    }
  } catch (e) { setMsg('Insert failed: ' + (e.message || e), 'error'); }
  finally { setBusy(false); }
}

async function attachMeta() {
  if (state.busy) return;
  if (!state.office) { setMsg('Preview mode — open this taskpane inside PowerPoint.', 'error'); return; }
  setBusy(true); setMsg('Attaching equation metadata to selected shape…');
  try {
    const { ast } = latexToAst($('latex').value, true);
    const latexText = $('latex').value;
    const res = await PowerPoint.run(async context => {
      const shape = await getSelectedShapeOrNull(context);
      if (!shape) throw new Error('Select a shape first');
      let existing = null;
      try { existing = await readEquationMetaFromShape(context, shape); } catch { existing = null; }
      const id = existing && existing.found && existing.id ? existing.id : mintEquationId();
      let previousRev = 0;
      if (existing && existing.found && existing.id === id) {
        previousRev = Number(existing.rev || existing.metadata?.rev || 0) || 0;
      }
      if (state.id === id) previousRev = Math.max(previousRev, Number(state.rev || 0) || 0);
      const rev = previousRev + 1;
      const meta = {
        id, rev, schema: 'eqe.equation/1', host: 'powerpoint', display: true,
        ast, latex: latexText, sourceFormat: 'formularly-equation/1', origin: 'editor',
      };
      const saved = await saveEquationMetaOnShape(context, shape, meta);
      return { ...saved, meta };
    });
    state.id = res.id;
    state.rev = res.meta.rev;
    state.lastInsert = null;
    setMsg(`Metadata stored on shape (${res.stored}) at revision ${res.meta.rev}. ID ${res.id.slice(0, 12)}…`, 'ok');
    const extra = res.presentationStored ? ' The presentation custom XML metadata was updated as well.' : '';
    setStatus('Shape tags and (when PowerPointApi 1.7 is available) a shape customXmlPart hold the equation id, revision and JSON AST.' + extra, 'ok');
  } catch (e) { setMsg('Metadata failed: ' + (e.message || e), 'error'); }
  finally { setBusy(false); }
}

async function loadMeta() {
  if (state.busy) return;
  if (!state.office) { setMsg('Preview mode — open this taskpane inside PowerPoint.', 'error'); return; }
  setBusy(true); setMsg('Reading metadata from selected shape…');
  try {
    const res = await PowerPoint.run(async context => {
      const shape = await getSelectedShapeOrNull(context);
      if (!shape) throw new Error('Select a shape first');
      return readEquationMetaFromShape(context, shape);
    });
    if (!res.found) { setStatus('Selected shape has no equation metadata (no FEQ_ID tag or Formularly shape name).', 'error'); setMsg(res.reason || 'No metadata', 'error'); return; }
    state.id = res.id;
    state.rev = res.rev ?? res.metadata?.rev ?? null;
    let meta = res.metadata || null;
    let source = res.metaSource || '';
    if (!meta && state.lastInsert && state.lastInsert.id === res.id) {
      meta = { ast: state.lastInsert.ast, latex: state.lastInsert.latex, rev: state.lastInsert.rev };
      state.rev = state.rev || state.lastInsert.rev;
      source = 'pane-memory';
    }
    if (meta && (meta.ast || meta.latex)) {
      state.ast = meta.ast || null;
      $('latex').value = meta.latex || astToLatex(meta.ast);
      refreshPreview();
      const where = source === 'shape-customXmlPart' ? 'shape customXmlPart'
        : (source === 'presentation-customXmlPart' ? 'presentation customXmlPart'
          : (source === 'pane-memory' ? 'the current pane session' : 'shape metadata'));
      setStatus(`Loaded equation metadata (rev ${res.rev || meta.rev || state.rev || '?'}) from ${where}.`, 'ok');
      setMsg('Ready to edit. Insert equation slide builds a new own equation from this LaTeX; Attach JSON metadata updates the selected shape and bumps the revision.', 'ok');
    } else {
      setStatus(`Found equation tag ${res.id || ''}, but no JSON AST is stored on this shape or presentation. Use Attach JSON metadata after editing, or the package editor for full fidelity.`, 'error');
    }
  } catch (e) { setMsg('Load failed: ' + (e.message || e), 'error'); }
  finally { setBusy(false); }
}

async function openInFormularly() {
  if (state.busy) return;
  if (!state.office) { setMsg('Preview mode — open this taskpane inside PowerPoint to open an equation.', 'error'); return; }
  setBusy(true); setMsg('Asking Formularly to open the equation…');
  try {
    let found = null;
    try {
      found = await PowerPoint.run(async context => {
        const shape = await getSelectedShapeOrNull(context);
        if (!shape) return null;
        const res = await readEquationMetaFromShape(context, shape);
        if (!res.found) return null;
        return { id: res.id, rev: res.rev || res.metadata?.rev || null, ast: res.metadata?.ast || null, latex: res.metadata?.latex || '' };
      });
    } catch { found = null; }
    const id = found?.id || state.id;
    if (!id) { setMsg('Select a Formularly equation shape first (it carries a FEQ_ID tag or Formularly shape name).', 'error'); return; }
    const ast = found?.ast || state.ast || null;
    const latex = found?.latex || (ast ? astToLatex(ast) : '');
    const payload = ast || latex ? { ast, latex } : null;
    const result = await openEquationInFormularly(fetch.bind(globalThis), {
      baseUrl: defaultServiceBase(),
      host: 'powerpoint', equationId: id, rev: found?.rev ?? null, payload,
      openWindow: url => window.open(url, '_blank', 'noopener'),
    });
    if (result.via === 'instance') setMsg('Formularly is focused with the equation loaded.', 'ok');
    else if (result.via === 'pending' && result.webUrl) setMsg('Formularly is not running here; opened the equation link in a browser tab.', 'ok');
    else setMsg('Asked Formularly to open the equation.', 'ok');
  } catch (e) {
    const message = e && e.message ? e.message : String(e);
    setMsg('Could not open in Formularly: ' + message + ' — keep the local service running at ' + defaultServiceBase() + '.', 'error');
  } finally { setBusy(false); }
}

async function boot() {
  await ensureMetrics();
  refreshPreview();
  $('latex').addEventListener('input', () => { clearTimeout(boot._t); boot._t = setTimeout(refreshPreview, 150); });
  $('btn-slide').addEventListener('click', insertSlide);
  $('btn-meta').addEventListener('click', attachMeta);
  $('btn-load').addEventListener('click', loadMeta);
  $('btn-open').addEventListener('click', openInFormularly);

  calcPanel = createSelectionCalcPanel({
    host: 'powerpoint',
    isOffice: () => state.office,
    readSelection: () => PowerPoint.run(async context => readPowerPointSelectionPayload(context)),
    insertResult: ({ latex, ast }) => PowerPoint.run(async context => insertResultSlideInPowerPoint(context, {
      latex,
      ast,
      title: 'Formularly result',
      fetchImpl: typeof fetch === 'function' ? fetch.bind(globalThis) : null,
    })),
    onStatus: (text, cls) => setStatus(text, cls),
    onUseInEquation: (latex) => {
      $('latex').value = latex || '';
      refreshPreview();
      $('latex').focus();
    },
  });

  let pendingAction = null;
  try {
    pendingAction = new URLSearchParams(location.search).get('action');
  } catch { pendingAction = null; }

  if (typeof Office !== 'undefined' && Office.onReady) {
    try {
      const info = await Office.onReady();
      state.office = !!info?.host;
      $('host-badge').textContent = state.office ? `PowerPoint · ${info.platform || info.host}` : 'preview mode';
      if (state.office) setStatus('Connected to PowerPoint. Insert a new equation slide, attach metadata, or calculate the selected equation.');
    } catch { $('host-badge').textContent = 'preview mode'; }
  } else { $('host-badge').textContent = 'preview mode'; }

  if (pendingAction === 'calculate') {
    setTimeout(() => { calcPanel.runSelection(); }, 120);
  }
}
boot();

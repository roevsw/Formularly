// Word taskpane: edit LaTeX, preview with the core engine, insert/update Formularly
// own equations with JSON persistence via customXmlParts, open in Formularly, and
// calculate the selected equation or a typed expression/reaction.
import { ensureMetrics, latexToAst, renderPreview, astToLatex, A } from '../shared/preview.js';
import { insertEquation, readEquationAtSelection, saveEquation } from '../shared/word-addin.js';
import { openEquationInFormularly } from '../shared/open-link.js';
import { defaultServiceBase } from '../shared/own-equation.js';
import { extractEquationFromFlatOpc } from '../shared/flat-opc.js';
import { parseOmml } from '../shared/omml-adapter.js';
import { createSelectionCalcPanel } from '../shared/calc-panel.js';
import { readWordSelectionPayload, insertAstIntoWord } from '../shared/selection-office.js';

const $ = id => document.getElementById(id);
const state = { ast: null, id: null, tag: null, busy: false, office: false };
const dark = window.matchMedia?.('(prefers-color-scheme: dark)').matches;
let calcPanel = null;

function setMsg(text, cls = '') { const el = $('msg'); el.textContent = text; el.className = 'msg ' + cls; }
function setStatus(text, cls = '') { const el = $('status'); el.textContent = text; el.className = 'status ' + cls; }
function setBusy(b) { state.busy = b; ['btn-insert', 'btn-update', 'btn-load', 'btn-open'].forEach(id => { $(id).disabled = b; }); }

function refreshPreview() {
  const src = $('latex').value;
  const { ast, warnings } = latexToAst(src, $('display').checked);
  state.ast = ast;
  renderPreview($('preview'), ast, dark);
  if (warnings?.length) setStatus('LaTeX warning: ' + warnings[0], 'error');
}

async function doInsert() {
  if (state.busy) return;
  if (!state.office) { setMsg('Preview mode — open this task pane inside Word to insert.', 'error'); return; }
  setBusy(true); setMsg('Inserting Formularly equation…');
  try {
    const { ast } = latexToAst($('latex').value, $('display').checked);
    const res = await Word.run(async context => insertEquation(context, { ast, display: $('display').checked, title: 'Equation' }));
    state.id = res.id; state.tag = res.tag; state.ast = ast;
    $('eq-id').textContent = res.id.slice(0, 12) + '…'; $('rev').textContent = 'rev ' + (res.rev || 1);
    if (res.carrier === 'png-picture') {
      setMsg('Inserted Formularly\'s equation picture (PNG carrier with payload).', 'ok');
      setStatus('Equation picture inserted at the cursor. Word for the web does not embed OLE objects: the PNG picture carries the payload in its text chunks, the picture alt text and the document customXmlPart hold the equation id and data. Click inside it and press Load equation at cursor to edit here.', 'ok');
    } else {
      setMsg('Inserted Formularly\'s own equation (object + vector picture).', 'ok');
      setStatus('Formularly equation inserted at the cursor. On Windows desktop double-click it to open Formularly; on Mac or the web click inside it and press Load equation at cursor to edit here.', 'ok');
    }
  } catch (e) { setMsg('Insert failed: ' + (e.message || e), 'error'); }
  finally { setBusy(false); }
}

async function doUpdate() {
  if (state.busy) return;
  if (!state.office) { setMsg('Preview mode — open this task pane inside Word to update.', 'error'); return; }
  setBusy(true); setMsg('Updating equation in place…');
  try {
    const { ast } = latexToAst($('latex').value, $('display').checked);
    if (state.tag && state.id) {
      const res = await Word.run(async context => saveEquation(context, { id: state.id, tag: state.tag, ast, display: $('display').checked }));
      state.ast = ast; $('rev').textContent = 'rev ' + res.rev;
      setMsg(`Updated in place (rev ${res.rev}).`, 'ok');
      if (res.carrier === 'png-picture') setStatus('The equation picture, alt text and document customXmlPart were updated with the same equation id and revision ' + res.rev + '.', 'ok');
    } else {
      const res = await Word.run(async context => insertEquation(context, { ast, display: $('display').checked, title: 'Equation' }));
      state.id = res.id; state.tag = res.tag; state.ast = ast; $('eq-id').textContent = res.id.slice(0, 12) + '…'; $('rev').textContent = 'rev 1';
      setMsg('No existing equation control selected — inserted a new equation control at the cursor.', 'ok');
    }
  } catch (e) { setMsg('Update failed: ' + (e.message || e), 'error'); }
  finally { setBusy(false); }
}

async function doLoad() {
  if (state.busy) return;
  if (!state.office) { setMsg('Preview mode — open this task pane inside Word to load a selection.', 'error'); return; }
  setBusy(true); setMsg('Reading equation at cursor…');
  try {
    const outcome = await Word.run(async context => {
      const res = await readEquationAtSelection(context);
      if (res.found && !res.error) {
        const ast = res.storedAst || res.astFromOmml || null;
        const note = res.drift ? 'Native Word edit detected (OMML hash changed) — loaded live OMML.' : (res.mode === 'own-equation' ? `Loaded Formularly equation (rev ${res.rev ?? res.metadata?.rev ?? '?'}).` : `Loaded equation (rev ${res.metadata?.rev ?? '?'}).`);
        return { found: true, ast, id: res.id, tag: res.tag, display: res.display, latex: res.latex || '', mode: res.mode || 'word-equation', note, drift: !!res.drift };
      }
      // Fallback: native Word equation without our content control
      const sel = context.document.getSelection();
      const ooxml = sel.getOoxml();
      await context.sync();
      const extracted = extractEquationFromFlatOpc(ooxml.value);
      if (extracted) {
        const ast = parseOmml(extracted.omml);
        return { found: true, ast, id: null, tag: null, display: extracted.display, note: 'Loaded a native Word equation (not created by this editor). Updating will adopt it into a tagged editable control.' };
      }
      return { found: false, note: res.reason || 'No equation found at the cursor. Place the cursor inside an equation and try again.' };
    });
    if (!outcome.found) { setStatus(outcome.note); setMsg(outcome.note); return; }
    state.ast = outcome.ast; state.id = outcome.id; state.tag = outcome.tag;
    $('latex').value = outcome.ast ? astToLatex(outcome.ast) : (outcome.latex || '');
    $('display').checked = outcome.display !== false;
    $('eq-id').textContent = outcome.id ? outcome.id.slice(0, 12) + '…' : 'native';
    $('rev').textContent = '';
    refreshPreview();
    setStatus(outcome.note, outcome.drift ? 'error' : 'ok');
    setMsg('Ready to edit. Click Update in place when finished.', 'ok');
  } catch (e) { setMsg('Load failed: ' + (e.message || e), 'error'); setStatus('Could not read selection: ' + (e.message || e), 'error'); }
  finally { setBusy(false); }
}

async function doOpenInFormularly() {
  if (state.busy) return;
  if (!state.office) { setMsg('Preview mode — open this task pane inside Word to open an equation.', 'error'); return; }
  setBusy(true); setMsg('Asking Formularly to open the equation…');
  try {
    let target = null;
    try {
      target = await Word.run(async context => {
        const res = await readEquationAtSelection(context);
        return res && res.found && res.id ? { id: res.id, rev: res.rev ?? res.metadata?.rev ?? null, ast: res.storedAst || res.astFromOmml || null, latex: res.latex || '' } : null;
      });
    } catch { target = null; }
    const id = target?.id || state.id;
    if (!id) { setMsg('Select a Formularly equation first, or load one with Load equation at cursor.', 'error'); return; }
    const ast = target?.ast || state.ast || null;
    const latex = target?.latex || (ast ? astToLatex(ast) : '');
    const payload = ast || latex ? { ast, latex } : null;
    const result = await openEquationInFormularly(fetch.bind(globalThis), {
      baseUrl: defaultServiceBase(),
      host: 'word', equationId: id, rev: target?.rev ?? null, payload,
      openWindow: url => window.open(url, '_blank', 'noopener'),
    });
    if (result.via === 'instance') setMsg('Formularly is focused with the equation loaded.', 'ok');
    else if (result.via === 'pending' && result.webUrl) setMsg('Formularly is not running here; opened the equation link in a browser tab.', 'ok');
    else setMsg('Asked Formularly to open the equation.', 'ok');
    setStatus('The add-in pane stays available for Load equation at cursor and Update in place.', 'ok');
  } catch (e) {
    const message = e && e.message ? e.message : String(e);
    setMsg('Could not open in Formularly: ' + message + ' — keep the local service running at ' + defaultServiceBase() + '.', 'error');
  } finally { setBusy(false); }
}

async function boot() {
  await ensureMetrics();
  refreshPreview();
  $('latex').addEventListener('input', () => { clearTimeout(boot._t); boot._t = setTimeout(refreshPreview, 150); });
  $('display').addEventListener('change', refreshPreview);
  $('btn-insert').addEventListener('click', doInsert);
  $('btn-update').addEventListener('click', doUpdate);
  $('btn-load').addEventListener('click', doLoad);
  $('btn-open').addEventListener('click', doOpenInFormularly);

  calcPanel = createSelectionCalcPanel({
    host: 'word',
    isOffice: () => state.office,
    readSelection: () => Word.run(async context => readWordSelectionPayload(context)),
    insertResult: ({ ast, latex, display, placement }) => Word.run(async context => insertAstIntoWord(context, { ast, latex, display, placement })),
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
      $('host-badge').textContent = state.office ? `Word · ${info.platform || info.host}` : 'preview mode';
      if (state.office) setStatus('Connected to Word. Place the cursor in the document and insert an equation, load or calculate the selected equation.');
      else setStatus('Preview mode: Office.js did not detect a Word host. Open this page as a Word add-in task pane to edit documents.');
    } catch { $('host-badge').textContent = 'preview mode'; }
  } else { $('host-badge').textContent = 'preview mode'; }

  if (pendingAction === 'calculate') {
    setTimeout(() => { calcPanel.runSelection(); }, 120);
  }
}
boot();

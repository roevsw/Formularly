// Word add-in edit loop. Every operation uses documented Office.js Word API members;
// tests drive the same functions through test/mock-word.js.
//
// Documented APIs used (Microsoft Learn, WordApi 1.1 unless noted):
//   Word.run, context.document.getSelection(), Word.Range.insertOoxml/getOoxml,
//   Range.insertContentControl, ContentControl.tag/title/insertOoxml/getOoxml,
//   ContentControlCollection.getByTag, Document.customXmlParts (WordApi 1.4),
//   CustomXmlPart.getXml/setXml, CustomXmlPartCollection.add/getByNamespace.
import {
  NS, parseXml, parseXmlFragment, serializeXml, escapeAttr, escapeText, elementChildren,
  childByLocal, descendantsByLocal, attr,
} from "./xml.js";
import { astToOmml, parseOmml, hashOmml } from "./omml-adapter.js";
import { buildFlatOpc, parseFlatOpc, extractEquationFromFlatOpc } from "./flat-opc.js";
import {
  TAG_PREFIX, mintEquationId, tagForId, idFromTag, namespaceForId, buildMetaXml, parseMetaXml,
  buildRegistryXml, parseRegistryXml, REGISTRY_NS,
} from "./equation-meta.js";
import {
  insertOwnEquationInWord, replaceOwnEquationInWord, readOwnEquationAtSelection, parseMetaFallback, OWN_MODE,
} from "./own-equation.js";

export const WORD_APP = "eqe.word/1";

function normAst(ast, display) {
  const a = Array.isArray(ast) ? { version: 1, display, nodes: ast } : { version: 1, ...ast };
  a.display = display ?? a.display ?? true;
  return a;
}

export function buildEquationParagraphXml(ast, display, { host = "word" } = {}) {
  const a = normAst(ast, display);
  const omml = astToOmml(a, { host });
  return `<w:p>${omml}</w:p>`;
}

export function buildSdtWrappedBodyXml(ast, { display, tag, title = "Equation" }) {
  const a = normAst(ast, display);
  const omml = astToOmml(a, { host: "word" });
  const sdtPr = `<w:sdtPr><w:alias w:val="${escapeAttr(title)}"/><w:tag w:val="${escapeAttr(tag)}"/><w:id w:val="${Math.floor(Math.random() * 2 ** 31)}"/><w:richText/></w:sdtPr>`;
  if (a.display) {
    return `<w:sdt>${sdtPr}<w:sdtContent><w:p>${omml}</w:p></w:sdtContent></w:sdt>`;
  }
  return `<w:p><w:sdt>${sdtPr}<w:sdtContent>${omml}</w:sdtContent></w:sdt></w:p>`;
}

// Insert a Word equation (OMML) at the current selection. This is the explicit
// "Convert to Word equation" path; the default insert writes Formularly's own
// equation object.
export async function insertWordEquation(context, opts) {
  const { ast, selection = null, wrapWithSdtInOoxml = false, title = "Equation" } = opts;
  const display = opts.display ?? ast?.display ?? true;
  const id = opts.id || mintEquationId();
  const tag = tagForId(id);
  const a = normAst(ast, display);
  const omml = astToOmml(a, { host: "word" });
  const ommlSha256 = await hashOmml(omml);
  const target = selection || context.document.getSelection();
  let cc = null;
  let flat;
  if (wrapWithSdtInOoxml) {
    flat = buildFlatOpc({ bodyXml: buildSdtWrappedBodyXml(a, { display, tag, title }) });
    target.insertOoxml(flat, "Replace");
  } else {
    flat = buildFlatOpc({ bodyXml: buildEquationParagraphXml(a, display) });
    const range = target.insertOoxml(flat, "Replace");
    cc = range.insertContentControl();
    cc.tag = tag;
    cc.title = title;
  }
  const metaObj = {
    id, rev: 1, schema: "eqe.equation/1", host: "word", display,
    ast: a, ommlSha256, sourceFormat: "eqe-json", origin: opts.origin || "editor",
    updatedAt: new Date().toISOString(),
  };
  context.document.customXmlParts.add(buildMetaXml(metaObj));
  await context.sync();
  return { id, tag, display, omml, ommlSha256, meta: metaObj, wrappedWithSdt: wrapWithSdtInOoxml };
}

// Insert Formularly's own equation (OLE object + vector EMF picture + payload)
// at the current selection. Writes no OMML and wraps nothing in a content control.
export async function insertEquation(context, opts = {}) {
  if (opts.legacyWordEquation === true || opts.wordEquation === true) {
    return insertWordEquation(context, opts);
  }
  const result = await insertOwnEquationInWord(context, opts);
  return { ...result, wrappedWithSdt: false };
}

// Web-safe insertion without a content control; own equations never need one.
export async function insertBareEquation(context, opts = {}) {
  if (opts.legacyWordEquation === true || opts.wordEquation === true) {
    return insertBareWordEquation(context, opts);
  }
  const result = await insertOwnEquationInWord(context, opts);
  return { ...result, mode: OWN_MODE };
}

// Explicit Convert to Word equation (OMML) path used by the task pane command.
export async function convertToWordEquation(context, opts = {}) {
  return insertWordEquation(context, { ...opts, legacyWordEquation: true });
}

// Legacy web-safe OMML insertion (kept for reading old documents).
async function insertBareWordEquation(context, opts) {
  const display = opts.display ?? opts.ast?.display ?? true;
  const id = opts.id || mintEquationId();
  const a = normAst(opts.ast, display);
  const omml = astToOmml(a, { host: "word" });
  const ommlSha256 = await hashOmml(omml);
  const target = opts.selection || context.document.getSelection();
  const flat = buildFlatOpc({ bodyXml: buildEquationParagraphXml(a, display) });
  target.insertOoxml(flat, "Replace");
  await context.sync();
  const reg = await readRegistry(context);
  const equations = (reg?.equations || []).concat([{ id, rev: 1, display, ommlSha256, ordinal: (reg?.equations || []).length }]);
  await writeRegistry(context, equations, { docId: reg?.doc || "" });
  return { id, display, omml, ommlSha256, mode: "web-safe-no-sdt" };
}

async function getPartByNamespace(context, ns) {
  const part = context.document.customXmlParts.getByNamespace(ns).getOnlyItemOrNullObject();
  part.load("id,namespaceUri");
  await context.sync();
  return part;
}

export async function readEquationMetaById(context, id) {
  const part = await getPartByNamespace(context, namespaceForId(id));
  if (part.isNullObject) return null;
  const res = part.getXml();
  await context.sync();
  const text = String(res.value || "");
  try { return parseMetaXml(text); } catch { return text ? parseMetaFallback(text) : null; }
}

export async function writeEquationMeta(context, metaObj, { part = null } = {}) {
  const xml = buildMetaXml(metaObj);
  let p = part;
  if (!p) p = await getPartByNamespace(context, namespaceForId(metaObj.id));
  if (p && !p.isNullObject) p.setXml(xml);
  else context.document.customXmlParts.add(xml);
  await context.sync();
  return metaObj;
}

async function readCcEquation(context, cc) {
  const ooxmlRes = cc.getOoxml();
  const id = idFromTag(cc.tag);
  const part = id ? await getPartByNamespace(context, namespaceForId(id)) : null;
  let xmlRes = null;
  if (part && !part.isNullObject) xmlRes = part.getXml();
  await context.sync();
  const extracted = extractEquationFromFlatOpc(ooxmlRes.value);
  if (!extracted) return { found: true, id, tag: cc.tag, cc, error: "no-omml-in-control" };
  const ommlSha256 = await hashOmml(extracted.omml);
  let metadata = null;
  if (xmlRes) { try { metadata = parseMetaXml(xmlRes.value); } catch (e) { metadata = null; } }
  let astFromOmml = null;
  try { astFromOmml = parseOmml(extracted.omml); } catch (e) { astFromOmml = null; }
  const drift = metadata ? metadata.ommlSha256 !== ommlSha256 : null;
  return {
    found: true, id, tag: cc.tag, cc, ccId: cc.id, title: cc.title,
    omml: extracted.omml, display: extracted.display, ommlSha256,
    metadata, drift, astFromOmml, storedAst: metadata?.ast ?? null,
    revisedInWord: drift === true,
  };
}

// Resolve the equation content control that contains the current selection.
export async function readEquationAtSelection(context) {
  const own = await readOwnEquationAtSelection(context);
  if (own.found) {
    return {
      found: true, mode: OWN_MODE, id: own.id, tag: own.tag, title: own.metadata?.title || "Equation",
      latex: own.latex, metadata: own.metadata, storedAst: own.ast, astFromOmml: null,
      display: own.display, revisedInWord: false, rev: own.rev,
    };
  }
  const sel = context.document.getSelection();
  const cc = sel.parentContentControlOrNullObject;
  cc.load("id,tag,title,type");
  await context.sync();
  if (cc.isNullObject) return { found: false, reason: "no-content-control-at-selection" };
  const id = idFromTag(cc.tag);
  if (!id) return { found: false, reason: "content-control-is-not-an-equation", tag: cc.tag, ccId: cc.id };
  return readCcEquation(context, cc);
}

export async function readEquationByTag(context, tag) {
  const id = idFromTag(tag);
  if (!id) throw new Error("not an equation tag: " + tag);
  const ccs = context.document.contentControls.getByTag(tag);
  ccs.load("items/id,items/tag,items/title");
  await context.sync();
  if (ccs.items.length === 0) return { found: false, reason: "tag-not-found", tag };
  if (ccs.items.length > 1) return { found: false, reason: "duplicate-tag", tag, count: ccs.items.length };
  return readCcEquation(context, ccs.items[0]);
}

// Update an existing Formularly own equation in place: the service builds a new
// own object with the same identifier and revision + 1, which replaces the
// selection so both the stored data and the EMF picture change.
export async function saveEquation(context, { id, tag, ast, display, origin = "editor", title = "Equation", latex = null, previousRev = null, fetchImpl = null, baseUrl = "" }) {
  const tid = id || idFromTag(tag);
  if (!tid) throw new Error("saveEquation: id or equation tag required");
  let meta = null;
  try { meta = await readEquationMetaById(context, tid); } catch { meta = null; }
  const rev = previousRev ?? meta?.rev ?? 0;
  return replaceOwnEquationInWord(context, {
    ast, latex, display, id: tid, previousRev: rev, origin, title, fetchImpl, baseUrl,
  });
}

// Explicit "Convert to Word equation" save path (writes OMML).
export async function saveWordEquation(context, { id, tag, ast, display, origin = "editor", title = "Equation" }) {
  const tid = id || idFromTag(tag);
  if (!tid) throw new Error("saveEquation: id or equation tag required");
  const useTag = tag || tagForId(tid);
  const ccs = context.document.contentControls.getByTag(useTag);
  ccs.load("items/id,items/tag,items/title");
  const part = context.document.customXmlParts.getByNamespace(namespaceForId(tid)).getOnlyItemOrNullObject();
  part.load("id,namespaceUri");
  await context.sync();
  if (ccs.items.length === 0) throw new Error("saveEquation: content control not found for tag " + useTag);
  if (ccs.items.length > 1) throw new Error("saveEquation: duplicate tag " + useTag);
  const cc = ccs.items[0];
  let prev = null;
  if (!part.isNullObject) {
    const r = part.getXml();
    await context.sync();
    try { prev = parseMetaXml(r.value); } catch {}
  }
  const disp = display ?? prev?.display ?? ast?.display ?? true;
  const a = normAst(ast, disp);
  const omml = astToOmml(a, { host: "word" });
  const ommlSha256 = await hashOmml(omml);
  const flat = buildFlatOpc({ bodyXml: buildEquationParagraphXml(a, disp) });
  cc.insertOoxml(flat, "Replace");
  cc.title = title;
  const metaObj = {
    id: tid, rev: (prev?.rev || 0) + 1, schema: "eqe.equation/1", host: "word", display: disp,
    ast: a, ommlSha256, sourceFormat: "eqe-json", origin,
    updatedAt: new Date().toISOString(),
  };
  const xml = buildMetaXml(metaObj);
  if (!part.isNullObject) part.setXml(xml);
  else context.document.customXmlParts.add(xml);
  await context.sync();
  return { ...metaObj, tag: useTag, omml };
}

export async function listEquations(context) {
  const ccs = context.document.contentControls;
  ccs.load("items/id,items/tag,items/title,items/type");
  await context.sync();
  const equations = [];
  const counts = new Map();
  for (const cc of ccs.items) {
    const id = idFromTag(cc.tag);
    if (!id) continue;
    counts.set(cc.tag, (counts.get(cc.tag) || 0) + 1);
    equations.push({ ccId: cc.id, tag: cc.tag, id, title: cc.title, type: cc.type });
  }
  const duplicates = [...counts.entries()].filter(([, n]) => n > 1).map(([tag, count]) => ({ tag, count }));
  return { equations, duplicates };
}

// Word copies a content control's tag on copy/paste; two controls then share a tag/id but
// only one document-level customXmlPart exists. Reassign fresh ids to all but the first.
export async function reconcileDuplicateTags(context) {
  const ccs = context.document.contentControls;
  ccs.load("items/id,items/tag,items/title");
  await context.sync();
  const seen = new Set();
  const reassigned = [];
  const queuedMeta = [];
  for (const cc of ccs.items) {
    const id = idFromTag(cc.tag);
    if (!id) continue;
    if (!seen.has(cc.tag)) { seen.add(cc.tag); continue; }
    const oldTag = cc.tag;
    const newId = mintEquationId();
    const newTag = tagForId(newId);
    cc.tag = newTag;
    cc.title = "Equation";
    let oldMeta = null;
    try { oldMeta = await readEquationMetaById(context, id); } catch {}
    if (oldMeta) {
      queuedMeta.push({ ...oldMeta, id: newId, rev: 1, origin: "copy-reassigned", updatedAt: new Date().toISOString() });
    }
    reassigned.push({ ccId: cc.id, oldTag, newTag, oldId: id, newId, copiedMeta: !!oldMeta });
  }
  for (const m of queuedMeta) context.document.customXmlParts.add(buildMetaXml(m));
  await context.sync();
  return { reassigned };
}

// If the user edited the equation with Word's native equation editor, the live OMML hash
// differs from the stored metadata hash. Prefer the live OMML (it is what Word renders),
// reparsing it into the canonical AST and bumping rev. Also heals missing metadata parts.
export async function repairFromNativeEdits(context) {
  const { equations } = await listEquations(context);
  const report = [];
  for (const eq of equations) {
    const ccs = context.document.contentControls.getByTag(eq.tag);
    ccs.load("items/id,items/tag,items/title");
    const part = context.document.customXmlParts.getByNamespace(namespaceForId(eq.id)).getOnlyItemOrNullObject();
    part.load("id,namespaceUri");
    await context.sync();
    if (ccs.items.length !== 1) continue;
    const cc = ccs.items[0];
    const ooxmlRes = cc.getOoxml();
    let metaXml = null;
    if (!part.isNullObject) { const r = part.getXml(); await context.sync(); metaXml = r.value; }
    else await context.sync();
    const extracted = extractEquationFromFlatOpc(ooxmlRes.value);
    if (!extracted) continue;
    const hash = await hashOmml(extracted.omml);
    let metadata = null;
    try { if (metaXml) metadata = parseMetaXml(metaXml); } catch {}
    if (metadata && metadata.ommlSha256 === hash) continue;
    let ast;
    try { ast = parseOmml(extracted.omml); } catch (e) { report.push({ id: eq.id, action: "parse-error", error: String(e) }); continue; }
    const updated = {
      id: eq.id, rev: (metadata?.rev || 0) + 1, schema: "eqe.equation/1", host: "word",
      display: extracted.display, ast, ommlSha256: hash, sourceFormat: "eqe-json",
      origin: metadata ? "word-native-edit" : "recovered-from-omml", updatedAt: new Date().toISOString(),
    };
    const xml = buildMetaXml(updated);
    if (!part.isNullObject) part.setXml(xml); else context.document.customXmlParts.add(xml);
    report.push({ id: eq.id, action: metadata ? "resynced-native-edit" : "recovered-missing-meta", rev: updated.rev, ommlSha256: hash });
  }
  await context.sync();
  return { checked: equations.length, report };
}

// Garbage-collect metadata parts whose content control disappeared.
export async function collectOrphanMetaParts(context) {
  const { equations } = await listEquations(context);
  const live = new Set(equations.map((e) => e.id));
  const parts = context.document.customXmlParts;
  parts.load("items/id,items/namespaceUri");
  await context.sync();
  const removed = [];
  for (const p of parts.items) {
    const ns = p.namespaceUri || "";
    if (!ns.startsWith("urn:eqe:equation:v1:")) continue;
    const id = ns.slice("urn:eqe:equation:v1:".length);
    if (!live.has(id)) { p.delete(); removed.push({ partId: p.id, id }); }
  }
  await context.sync();
  return { removed };
}

// ---------- registry (web-safe mode / batch) ----------
export async function readRegistry(context) {
  const part = await getPartByNamespace(context, REGISTRY_NS);
  if (part.isNullObject) return null;
  const r = part.getXml();
  await context.sync();
  try { return parseRegistryXml(r.value); } catch { return null; }
}

export async function writeRegistry(context, equations, { docId = "" } = {}) {
  const xml = buildRegistryXml(equations, { docId });
  const part = await getPartByNamespace(context, REGISTRY_NS);
  if (!part.isNullObject) part.setXml(xml);
  else context.document.customXmlParts.add(xml);
  await context.sync();
  return { count: equations.length };
}

// Scan the whole document body OOXML for equations (used for import / web-safe reindexing).
export async function scanBodyEquations(context) {
  const res = context.document.body.getOoxml();
  await context.sync();
  const parsed = parseFlatOpc(res.value);
  const dom = parsed.documentDom;
  const paras = descendantsByLocal(dom, "oMathPara", NS.m);
  const out = [];
  for (const p of paras) out.push({ display: true, omml: serializeXml(p) });
  for (const m of descendantsByLocal(dom, "oMath", NS.m)) {
    let inPara = false;
    for (let n = m.parentNode; n; n = n.parentNode) if (n.nodeType === 1 && n.localName === "oMathPara" && n.namespaceURI === NS.m) { inPara = true; break; }
    if (!inPara) out.push({ display: false, omml: serializeXml(m) });
  }
  for (const e of out) e.ommlSha256 = await hashOmml(e.omml);
  return out;
}

// Formularly own-equation support for the Office add-ins.
//
// The add-in asks the local Formularly service to build a small document that
// holds one own equation (OLE object + vector EMF picture + payload) and
// inserts it into Word or PowerPoint with the Office.js file/slide insertion
// APIs. Word equations (OMML) are only produced by the explicit
// "Convert to Word equation" action.
import { toLatex } from '../../app/js/core/latex.js';
import { readPngTextChunks } from '../../app/js/core/eqpicture.js';
import {
  tagForId, namespaceForId, buildMetaXml, parseMetaXml, parseAltTextReference,
  buildAltText, equationIdsFromText, NATIVE_STORE_NS, LEGACY_STORE_NS,
} from './equation-meta.js';

export const OWN_MODE = 'own-equation';

export function arrayBufferToBase64(buffer) {
  const bytes = buffer instanceof Uint8Array ? buffer : new Uint8Array(buffer);
  let binary = '';
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
  }
  return btoa(binary);
}

export function base64ToArrayBuffer(base64) {
  const binary = atob(base64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
  return bytes.buffer;
}

export function defaultServiceBase(opts = {}) {
  if (opts.baseUrl) return String(opts.baseUrl).replace(/\/$/, '');
  if (typeof location !== 'undefined' && typeof location.origin === 'string' && location.origin.startsWith('http')) {
    return location.origin.replace(/\/$/, '');
  }
  return '';
}

/** Pick the picture carrier for the host. Windows desktop reads the vector
 * EMF metafile best; Word for Mac and the web hosts read the PNG carrier,
 * which also carries the sealed payload in its text chunks. */
export function hostPlatform(platform = null) {
  if (platform != null) return String(platform);
  return typeof Office !== 'undefined' && Office.context ? String(Office.context.platform || '') : '';
}

export function isWebOfficeHost(platform = null) {
  return hostPlatform(platform).toLowerCase() === 'officeonline';
}

export function pictureFormatForHost(platform = null) {
  return hostPlatform(platform).toLowerCase() === 'pc' ? 'emf' : 'png';
}

/** Extract the canonical equation payload stored in a PNG text chunk. */
export function parsePngEquationPayload(bytes) {
  if (!bytes || bytes.length === 0) return null;
  let chunks;
  try { chunks = readPngTextChunks(bytes); } catch { return null; }
  const raw = chunks.itxt && chunks.itxt['formularly.equation'] != null
    ? chunks.itxt['formularly.equation']
    : (chunks.text ? chunks.text['formularly.equation'] : null);
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === 'object' ? parsed : null;
  } catch {
    return null;
  }
}

function resolvePictureFormat(opts = {}) {
  const explicit = opts.picture ? String(opts.picture).toLowerCase() : '';
  if (explicit) {
    if (!['emf', 'wmf', 'png'].includes(explicit)) throw new Error(`Unsupported picture format: ${opts.picture}`);
    return explicit;
  }
  return pictureFormatForHost(opts.platform ?? null);
}

function latexOf(ast, latex) {
  if (latex && String(latex).trim()) return String(latex);
  if (ast) {
    try { return toLatex(ast); } catch { /* fall through */ }
  }
  return '';
}

/** Ask the local service for a one-equation document in Formularly's own format. */
export async function exportOwnDocument({
  format = 'docx',
  latex = null,
  ast = null,
  display = true,
  title = '',
  numbered = false,
  id = null,
  rev = null,
  picture = null,
  platform = null,
  fetchImpl = null,
  baseUrl = '',
  timeoutMs = 30000,
} = {}) {
  const text = latexOf(ast, latex);
  if (!text.trim() && !ast) throw new Error('No equation content to insert');
  const fetchFn = fetchImpl || (typeof fetch === 'function' ? fetch.bind(globalThis) : null);
  if (!fetchFn) throw new Error('The local Formularly service is not reachable from this pane');
  const base = defaultServiceBase({ baseUrl });
  const url = `${base}/api/export/${format}`;
  const pictureFormat = resolvePictureFormat({ picture, platform });
  const payload = { title, latex: text || undefined, ast: ast || undefined, inline: display === false, numbered, picture: pictureFormat };
  if (id) payload.id = id;
  if (rev) payload.rev = rev;
  const controller = typeof AbortController === 'function' ? new AbortController() : null;
  const timer = controller ? setTimeout(() => controller.abort(), Math.max(100, Number(timeoutMs) || 30000)) : null;
  let response;
  try {
    response = await fetchFn(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
      signal: controller ? controller.signal : undefined,
    });
  } catch (error) {
    const reason = error && error.message ? error.message : String(error);
    throw new Error(`The local Formularly service at ${url} is not reachable. Start it with "formularly serve --https --port 8443" and try again. (${reason})`);
  } finally {
    if (timer) clearTimeout(timer);
  }
  if (!response.ok) {
    let detail = '';
    try {
      const data = await response.json();
      const err = data && (data.error || data.message);
      detail = typeof err === 'string' ? err : (err && err.message) || '';
    } catch { detail = ''; }
    throw new Error(`The Formularly service could not build the equation document (HTTP ${response.status}${detail ? ': ' + detail : ''})`);
  }
  const buffer = await response.arrayBuffer();
  if (!buffer || buffer.byteLength === 0) throw new Error('The Formularly service returned an empty document');
  const headerId = response.headers && typeof response.headers.get === 'function' ? response.headers.get('X-Equation-Id') : null;
  const headerRev = response.headers && typeof response.headers.get === 'function' ? response.headers.get('X-Equation-Rev') : null;
  return {
    bytes: new Uint8Array(buffer),
    base64: arrayBufferToBase64(buffer),
    id: headerId || id || null,
    rev: Number(headerRev) || Number(rev) || 1,
    latex: text,
    format,
    picture: pictureFormat,
  };
}

/** Ask the local service for one high-DPI PNG picture carrying the payload. */
export async function exportOwnPicture({
  latex = null,
  ast = null,
  display = true,
  title = '',
  numbered = false,
  id = null,
  rev = null,
  platform = null,
  fetchImpl = null,
  baseUrl = '',
  timeoutMs = 30000,
} = {}) {
  const text = latexOf(ast, latex);
  if (!text.trim() && !ast) throw new Error('No equation content to insert');
  const fetchFn = fetchImpl || (typeof fetch === 'function' ? fetch.bind(globalThis) : null);
  if (!fetchFn) throw new Error('The local Formularly service is not reachable from this pane');
  const base = defaultServiceBase({ baseUrl });
  const url = `${base}/api/export/png`;
  const pictureFormat = resolvePictureFormat({ picture: 'png', platform });
  const payload = {
    title, latex: text || undefined, ast: ast || undefined,
    inline: display === false, numbered, picture: pictureFormat,
  };
  if (id) payload.id = id;
  if (rev) payload.rev = rev;
  const controller = typeof AbortController === 'function' ? new AbortController() : null;
  const timer = controller ? setTimeout(() => controller.abort(), Math.max(100, Number(timeoutMs) || 30000)) : null;
  let response;
  try {
    response = await fetchFn(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
      signal: controller ? controller.signal : undefined,
    });
  } catch (error) {
    const reason = error && error.message ? error.message : String(error);
    throw new Error(`The local Formularly service at ${url} is not reachable. Start it with "formularly serve --https --port 8443" and try again. (${reason})`);
  } finally {
    if (timer) clearTimeout(timer);
  }
  if (!response.ok) {
    let detail = '';
    try {
      const data = await response.json();
      const err = data && (data.error || data.message);
      detail = typeof err === 'string' ? err : (err && err.message) || '';
    } catch { detail = ''; }
    throw new Error(`The Formularly service could not build the equation picture (HTTP ${response.status}${detail ? ': ' + detail : ''})`);
  }
  const buffer = await response.arrayBuffer();
  if (!buffer || buffer.byteLength === 0) throw new Error('The Formularly service returned an empty picture');
  const bytes = new Uint8Array(buffer);
  const stored = parsePngEquationPayload(bytes);
  const header = (name) => response.headers && typeof response.headers.get === 'function' ? response.headers.get(name) : null;
  const resolvedId = header('X-Equation-Id') || (stored && stored.id) || id || null;
  const resolvedRev = Number(header('X-Equation-Rev')) || Number(stored && stored.rev) || Number(rev) || 1;
  if (id && resolvedId && resolvedId !== id) {
    throw new Error(`The Formularly service changed the equation id (${id} became ${resolvedId})`);
  }
  return {
    bytes,
    base64: arrayBufferToBase64(buffer),
    id: resolvedId,
    rev: resolvedRev,
    latex: (stored && typeof stored.latex === 'string' && stored.latex) || text,
    ast: (stored && stored.ast) || ast || null,
    display,
    format: 'png',
    picture: 'png',
  };
}

export function powerpointCustomXmlSupported(context, office = typeof Office !== 'undefined' ? Office : null) {
  try {
    const supported = !!(office && office.context && office.context.requirements
      && typeof office.context.requirements.isSetSupported === 'function'
      && office.context.requirements.isSetSupported('PowerPointApi', '1.7'));
    return supported && !!(context && context.presentation && context.presentation.customXmlParts);
  } catch {
    return false;
  }
}

export async function savePresentationEquationMeta(context, meta) {
  if (!powerpointCustomXmlSupported(context)) return { stored: false, reason: 'PowerPointApi 1.7 is not available on this host' };
  const xml = buildMetaXml({ ...meta, host: 'powerpoint' });
  const parts = context.presentation.customXmlParts;
  const scoped = parts.getByNamespace(namespaceForId(meta.id));
  const existing = scoped.getOnlyItemOrNullObject();
  existing.load('id');
  await context.sync();
  if (existing.isNullObject) parts.add(xml);
  else existing.setXml(xml);
  await context.sync();
  return { stored: true, namespace: namespaceForId(meta.id) };
}

export async function readPresentationEquationMeta(context, id) {
  if (!powerpointCustomXmlSupported(context)) return null;
  const parts = context.presentation.customXmlParts;
  const part = parts.getByNamespace(namespaceForId(id)).getOnlyItemOrNullObject();
  part.load('id,namespaceUri');
  await context.sync();
  if (part.isNullObject || typeof part.getXml !== 'function') return null;
  const result = part.getXml();
  await context.sync();
  const text = String(result.value || '');
  if (!text) return null;
  try { return { metadata: parseMetaXml(text), xml: text }; } catch { return null; }
}

/**
 * Find the Formularly equation identity inside Flat OPC OOXML.
 * Reads the native picture description ("Formularly equation <id> rev <n>"),
 * a shape name, an `[eqe:v1:<id>#r<n>]` anchor, a `formularly:eq:` marker or
 * a legacy UUID description.
 */
export function extractOwnReferenceFromOoxml(xml) {
  if (!xml) return null;
  const text = String(xml);
  const direct = parseAltTextReference(text);
  if (direct) return { id: direct.id, rev: direct.rev };
  const quoted = /(?:descr|name|title|alt)="([^"]*(?:Formularly|eqe:v1:|meq:|formularly:eq:)[^"]*)"/i.exec(text);
  if (quoted) {
    const ref = parseAltTextReference(quoted[1]);
    if (ref) return { id: ref.id, rev: ref.rev };
  }
  if (/Formularly\.Equation/.test(text)) {
    const ids = equationIdsFromText(text);
    if (ids.length) return { id: ids[0], rev: null };
  }
  return null;
}

/** Find the Formularly equation identifier inside Flat OPC OOXML. */
export function extractOwnIdFromOoxml(xml) {
  const ref = extractOwnReferenceFromOoxml(xml);
  return ref ? ref.id : null;
}

export function hasOwnEquationOoxml(xml) {
  return /ProgID="Formularly\.Equation"|progid="Formularly\.Equation"/.test(String(xml || ''));
}

export function parseMetaFallback(xml) {
  const get = (name) => {
    const match = new RegExp(name + '="([^"]*)"').exec(xml);
    return match ? match[1] : null;
  };
  const astMatch = /<eqe:ast[^>]*>([\s\S]*?)<\/eqe:ast>/.exec(xml);
  let ast = null;
  if (astMatch) {
    const text = astMatch[1]
      .replace(/&quot;/g, '"').replace(/&apos;/g, "'")
      .replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&');
    try { ast = JSON.parse(text); } catch { ast = null; }
  }
  return {
    id: get('id'),
    rev: Number(get('rev') || 1),
    schema: get('schema') || '',
    host: get('host') || 'word',
    display: (get('display') ?? 'true') === 'true',
    origin: get('origin') || 'editor',
    updatedAt: get('updatedAt') || null,
    ast,
    latex: '',
  };
}

async function readMetaPart(context, id) {
  const parts = context.document && context.document.customXmlParts;
  if (!parts || typeof parts.getByNamespace !== 'function') return null;
  for (const ns of [namespaceForId(id), NATIVE_STORE_NS, LEGACY_STORE_NS]) {
    const part = parts.getByNamespace(ns).getOnlyItemOrNullObject();
    part.load('id,namespaceUri');
    await context.sync();
    if (part.isNullObject || typeof part.getXml !== 'function') continue;
    const result = part.getXml();
    await context.sync();
    const text = String(result.value || '');
    try {
      return ns === namespaceForId(id) ? parseMetaXml(text) : parseMetaXml(text, { eqId: id });
    } catch {
      if (text && ns === namespaceForId(id)) return parseMetaFallback(text);
    }
  }
  return null;
}

/**
 * Insert Formularly's own equation at the current Word selection.
 * opts: { ast, latex, display, id, rev, origin, title, placement, fetchImpl, baseUrl, selection }
 */
async function writeWordEquationMeta(context, meta) {
  if (!context.document || !context.document.customXmlParts) return;
  const parts = context.document.customXmlParts;
  const xml = buildMetaXml(meta);
  let existing = null;
  if (typeof parts.getByNamespace === 'function') {
    existing = parts.getByNamespace(namespaceForId(meta.id)).getOnlyItemOrNullObject();
    existing.load('id,namespaceUri');
    await context.sync();
  }
  if (existing && !existing.isNullObject && typeof existing.setXml === 'function') existing.setXml(xml);
  else parts.add(xml);
}

export async function insertOwnEquationInWord(context, opts = {}) {
  const display = opts.display ?? opts.ast?.display ?? true;
  const placement = opts.placement || 'Replace';
  const platform = opts.platform ?? null;
  const target = opts.selection || context.document.getSelection();
  if (isWebOfficeHost(platform)) {
    const built = await exportOwnPicture({
      latex: opts.latex,
      ast: opts.ast,
      display,
      title: '',
      numbered: opts.numbered === true,
      id: opts.id || null,
      rev: opts.rev || null,
      platform,
      fetchImpl: opts.fetchImpl,
      baseUrl: opts.baseUrl,
    });
    const id = built.id;
    if (!id) throw new Error('The Formularly service did not report an equation id');
    if (typeof target.insertInlinePictureFromBase64 !== 'function') {
      throw new Error('This Word host cannot insert an equation picture (insertInlinePictureFromBase64 is missing)');
    }
    const picture = target.insertInlinePictureFromBase64(built.base64, placement);
    if (picture) {
      picture.altTextDescription = buildAltText(id, built.rev);
      picture.altTextTitle = 'Formularly equation';
    }
    if (display && picture && picture.paragraph && typeof picture.paragraph.load === 'function') {
      try {
        picture.paragraph.load('alignment');
        await context.sync();
        picture.paragraph.alignment = 'Centered';
      } catch { /* paragraph alignment is cosmetic; the picture and metadata are already queued */ }
    }
    const meta = {
      id,
      rev: built.rev,
      schema: 'eqe.equation/1',
      host: 'word',
      display,
      latex: built.latex,
      language: '',
      sourceFormat: 'formularly-equation/1',
      origin: opts.origin || 'editor',
      updatedAt: new Date().toISOString(),
    };
    if (built.ast || opts.ast) meta.ast = opts.ast || built.ast;
    await writeWordEquationMeta(context, meta);
    await context.sync();
    return { ...built, id, display, mode: OWN_MODE, carrier: 'png-picture', tag: tagForId(id), meta, placement };
  }
  const built = await exportOwnDocument({
    format: 'docx',
    latex: opts.latex,
    ast: opts.ast,
    display,
    title: '',
    numbered: opts.numbered === true,
    id: opts.id || null,
    rev: opts.rev || null,
    picture: opts.picture || null,
    platform,
    fetchImpl: opts.fetchImpl,
    baseUrl: opts.baseUrl,
  });
  const id = built.id;
  if (!id) throw new Error('The Formularly service did not report an equation id');
  if (typeof target.insertFileFromBase64 !== 'function') {
    throw new Error('This Word host cannot insert a Formularly equation document (insertFileFromBase64 is missing)');
  }
  target.insertFileFromBase64(built.base64, placement);
  const meta = {
    id,
    rev: built.rev,
    schema: 'eqe.equation/1',
    host: 'word',
    display,
    latex: built.latex,
    language: '',
    sourceFormat: 'formularly-equation/1',
    origin: opts.origin || 'editor',
    updatedAt: new Date().toISOString(),
  };
  if (opts.ast) meta.ast = opts.ast;
  await writeWordEquationMeta(context, meta);
  await context.sync();
  return { ...built, id, display, mode: OWN_MODE, carrier: 'own-docx', tag: tagForId(id), meta, placement };
}

/** Replace an existing own equation in Word, keeping its identifier and bumping rev. */
export async function replaceOwnEquationInWord(context, opts = {}) {
  const previousRev = Number(opts.previousRev || opts.meta?.rev || 0) || 0;
  let target = opts.selection || null;
  if (opts.contentControl && typeof opts.contentControl.delete === 'function') {
    opts.contentControl.delete(false);
    await context.sync();
  }
  if (!target) target = context.document.getSelection();
  return insertOwnEquationInWord(context, { ...opts, selection: target, rev: previousRev + 1 });
}

/** Read an own equation at the Word selection (identifier from the object, data from metadata). */
export async function readOwnEquationAtSelection(context) {
  const selection = context.document.getSelection();
  const ooxml = typeof selection.getOoxml === 'function' ? selection.getOoxml() : null;
  await context.sync();
  const xml = ooxml && ooxml.value ? ooxml.value : '';
  let ref = extractOwnReferenceFromOoxml(xml);
  let picturePayload = null;
  if (!ref && selection.inlinePictures && typeof selection.inlinePictures.load === 'function') {
    try {
      const pictures = selection.inlinePictures;
      pictures.load('items/altTextDescription,items/altTextTitle');
      await context.sync();
      const items = Array.isArray(pictures.items) ? pictures.items : [];
      for (const picture of items) {
        ref = parseAltTextReference(picture.altTextDescription || '')
          || parseAltTextReference(picture.altTextTitle || '');
        if (ref) break;
      }
      if (!ref) {
        for (const picture of items) {
          if (typeof picture.getBase64ImageSrc !== 'function') continue;
          const result = picture.getBase64ImageSrc();
          await context.sync();
          const base64 = result && result.value ? String(result.value) : '';
          if (!base64) continue;
          const bytes = new Uint8Array(base64ToArrayBuffer(base64));
          const payload = parsePngEquationPayload(bytes);
          if (payload && typeof payload.id === 'string' && /^eq_[0-9A-HJKMNP-TV-Z]{12}$/.test(payload.id)) {
            picturePayload = payload;
            ref = { id: payload.id, rev: payload.rev ?? null };
            break;
          }
        }
      }
    } catch { /* picture fallback is optional; the OOXML path above is primary */ }
  }
  if (!ref) return { found: false, reason: 'no-own-equation-at-selection' };
  const id = ref.id;
  let metadata = await readMetaPart(context, id);
  if (!metadata && picturePayload) {
    metadata = {
      id,
      rev: Number(picturePayload.rev) || 1,
      display: picturePayload.kind ? picturePayload.kind !== 'inline' : picturePayload.display !== false,
      ast: picturePayload.ast || null,
      latex: picturePayload.latex || '',
      host: 'word',
      payload: picturePayload,
      metrics: null,
      source: 'png-payload',
    };
  }
  const ast = metadata?.ast || metadata?.payload?.ast || null;
  const latex = metadata?.latex || metadata?.payload?.latex
    || (ast ? toLatex(ast) : '');
  return {
    found: true,
    mode: OWN_MODE,
    id,
    tag: tagForId(id),
    display: metadata?.display ?? true,
    ast,
    latex,
    rev: metadata?.rev ?? ref.rev ?? null,
    metrics: metadata?.metrics || null,
    payload: metadata?.payload || picturePayload || null,
    metadata,
  };
}

/** Insert a slide holding Formularly's own equation in PowerPoint. */
export async function insertOwnEquationSlide(context, opts = {}) {
  const display = opts.display ?? true;
  let targetSlideId = opts.targetSlideId || null;
  if (!targetSlideId && context.presentation && typeof context.presentation.getSelectedSlides === 'function') {
    try {
      const selected = context.presentation.getSelectedSlides();
      if (selected && typeof selected.load === 'function') selected.load('items/id');
      await context.sync();
      if (selected && selected.items && selected.items[0] && selected.items[0].id) {
        targetSlideId = String(selected.items[0].id);
      }
    } catch {
      targetSlideId = null;
    }
  }
  const built = await exportOwnDocument({
    format: 'pptx',
    latex: opts.latex,
    ast: opts.ast,
    display,
    title: opts.title ?? 'Formularly equation',
    id: opts.id || null,
    rev: opts.rev || null,
    picture: opts.picture || null,
    platform: opts.platform ?? null,
    fetchImpl: opts.fetchImpl,
    baseUrl: opts.baseUrl,
  });
  const id = built.id;
  if (!id) throw new Error('The Formularly service did not report an equation id');
  const options = { formatting: 'UseDestinationTheme' };
  if (targetSlideId) options.targetSlideId = targetSlideId;
  context.presentation.insertSlidesFromBase64(built.base64, options);
  await context.sync();
  const meta = {
    id,
    rev: built.rev,
    schema: 'eqe.equation/1',
    host: 'powerpoint',
    display,
    latex: built.latex,
    language: '',
    sourceFormat: 'formularly-equation/1',
    origin: opts.origin || 'editor',
    updatedAt: new Date().toISOString(),
  };
  if (built.ast || opts.ast) meta.ast = opts.ast || built.ast;
  let metadataStored = false;
  let metadataNote = '';
  let metadataError = '';
  try {
    const saved = await savePresentationEquationMeta(context, meta);
    metadataStored = !!saved.stored;
    if (!saved.stored) metadataNote = saved.reason || '';
  } catch (error) {
    metadataError = String((error && error.message) || error);
  }
  return {
    inserted: true, mode: OWN_MODE, id, rev: built.rev, bytes: built.bytes.length,
    targetSlideId, meta, metadataStored, metadataNote, metadataError,
  };
}

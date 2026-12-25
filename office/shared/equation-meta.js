// Equation identity and metadata shared by the Word and PowerPoint add-ins.
//
// One equation has one identity across every host:
//   * id        eq_ followed by 12 Crockford base32 characters (uppercase,
//               alphabet 0123456789ABCDEFGHJKMNPQRSTVWXYZ); UUID identifiers
//               written by earlier add-in builds are accepted on read and
//               never generated.
//   * tag       eqe:v1:<id> (meq:<id> and eqe:<id> are read as legacy tags).
//   * namespace urn:eqe:equation:v1:<id> for the per-equation customXml part.
//   * alt text  "Formularly equation <id> rev <n>" (the picture description
//               written by the native writers) or a readable description
//               ending in "[eqe:v1:<id>#r<n>]"; both forms are parsed here.
//
// The metadata part follows the documented <eqe:equation> layout so the same
// part is readable by the Python Word automation layer and the add-ins, and
// the document-wide <feq:equations> store written by the native writers is
// read as a fallback.
import {
  parseXml, escapeText, escapeAttr, elementChildren, childByLocal, attr,
} from "./xml.js";

export const TAG_PREFIX = "eqe:v1:";
export const LEGACY_TAG_PREFIXES = ["meq:", "eqe:"];
export const NS_PREFIX = "urn:eqe:equation:v1:";
export const REGISTRY_NS = "urn:eqe:registry:v1";
export const NATIVE_STORE_NS = "urn:formularly:equation:1";
export const LEGACY_STORE_NS = "urn:openmath:eq:1";
export const META_SCHEMA = "eqe.equation/1";
export const PAYLOAD_FORMAT = "formularly-equation";
export const PAYLOAD_VERSION = 1;
export const ALT_TEXT_PREFIX = "Formularly equation ";
export const ID_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ";

const CANONICAL_ID_RE = /^eq_[0-9A-HJKMNP-TV-Z]{12}$/;
const LEGACY_UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const ID_PATTERN = "(?:eq_[0-9A-HJKMNP-TV-Z]{12}|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[1-5][0-9a-fA-F]{3}-[89abAB][0-9a-fA-F]{3}-[0-9a-fA-F]{12})";
const ALT_ANCHOR_RE = new RegExp(`\\[?eqe:v1:(${ID_PATTERN})(?:#r(\\d+))?\\]?`);
const LEGACY_ANCHOR_RE = new RegExp(`\\[?meq:(${ID_PATTERN})(?:#r(\\d+))?\\]?`);
const NATIVE_ALT_RE = new RegExp(`Formularly\\s+equation\\s+(${ID_PATTERN})(?:\\s+rev\\s+(\\d+))?`, "i");
const MARKER_RE = new RegExp(`formularly:(?:eq:|(?://)?equation/)(${ID_PATTERN})`, "g");
const SOURCES = new Set(["editor", "word", "powerpoint", "import", "legacy-omml", "clipboard", "orphan"]);

export function isCanonicalEquationId(id) {
  return typeof id === "string" && CANONICAL_ID_RE.test(id);
}
export function isLegacyEquationId(id) {
  return typeof id === "string" && LEGACY_UUID_RE.test(id);
}
/** Canonical ids and the UUID ids read from earlier add-in documents. */
export function isValidEquationId(id) {
  return isCanonicalEquationId(id) || isLegacyEquationId(id);
}
export function isAcceptedEquationId(id) { return isValidEquationId(id); }

export function mintEquationId() {
  const bytes = new Uint8Array(12);
  const webCrypto = globalThis.crypto;
  if (webCrypto && typeof webCrypto.getRandomValues === "function") {
    webCrypto.getRandomValues(bytes);
  } else {
    for (let i = 0; i < 12; i += 1) bytes[i] = Math.floor(Math.random() * 256);
  }
  let id = "eq_";
  for (let i = 0; i < 12; i += 1) id += ID_ALPHABET[bytes[i] % 32];
  return id;
}

export function tagForId(id) {
  const value = String(id || "");
  if (!isValidEquationId(value)) throw new Error("Invalid equation id");
  return TAG_PREFIX + value;
}
export function idFromTag(tag) {
  if (typeof tag !== "string") return null;
  let rest = tag.trim();
  for (const prefix of [TAG_PREFIX, ...LEGACY_TAG_PREFIXES]) {
    if (rest.startsWith(prefix)) {
      rest = rest.slice(prefix.length);
      return isValidEquationId(rest) ? rest : null;
    }
  }
  return null;
}
export function namespaceForId(id) {
  const value = String(id || "");
  if (!isValidEquationId(value)) throw new Error("Invalid equation id");
  return NS_PREFIX + value;
}
export function idFromNamespace(ns) {
  if (typeof ns !== "string" || !ns.startsWith(NS_PREFIX)) return null;
  const id = ns.slice(NS_PREFIX.length);
  return isValidEquationId(id) ? id : null;
}

/** `Formularly equation <id> rev <rev>` (native picture description). */
export function buildAltText(equationId, rev = null) {
  const id = String(equationId || "");
  if (!isValidEquationId(id)) throw new Error("Invalid equation id");
  const number = Number(rev);
  return Number.isInteger(number) && number > 0
    ? `${ALT_TEXT_PREFIX}${id} rev ${number}`
    : `${ALT_TEXT_PREFIX}${id}`;
}

/**
 * Parse the equation identity out of one text carrier: native alt text,
 * an `[eqe:v1:<id>#r<rev>]` or `[meq:...]` anchor, a `formularly:eq:` marker
 * or a bare equation id.
 */
export function parseAltTextReference(value) {
  if (typeof value !== "string" || !value.trim()) return null;
  const text = value.trim();
  let match = ALT_ANCHOR_RE.exec(text);
  if (match && isValidEquationId(match[1])) {
    return { id: match[1], rev: match[2] ? Number(match[2]) : null, legacy: false, format: "anchor", text: value.slice(0, match.index).trim() };
  }
  match = LEGACY_ANCHOR_RE.exec(text);
  if (match && isValidEquationId(match[1])) {
    return { id: match[1], rev: match[2] ? Number(match[2]) : null, legacy: true, format: "anchor", text: value.slice(0, match.index).trim() };
  }
  match = NATIVE_ALT_RE.exec(text);
  if (match && isValidEquationId(match[1])) {
    return { id: match[1], rev: match[2] ? Number(match[2]) : null, legacy: isLegacyEquationId(match[1]), format: "native", text: "" };
  }
  MARKER_RE.lastIndex = 0;
  match = MARKER_RE.exec(text);
  if (match && isValidEquationId(match[1])) {
    return { id: match[1], rev: null, legacy: isLegacyEquationId(match[1]), format: "marker", text: "" };
  }
  if (isValidEquationId(text)) {
    return { id: text, rev: null, legacy: isLegacyEquationId(text), format: "bare", text: "" };
  }
  return null;
}

/** All equation ids mentioned in a text carrier, in order, without duplicates. */
export function equationIdsFromText(value) {
  if (typeof value !== "string" || !value) return [];
  const found = [];
  const add = (id) => { if (isValidEquationId(id) && !found.includes(id)) found.push(id); };
  MARKER_RE.lastIndex = 0;
  for (const match of value.matchAll(MARKER_RE)) add(match[1]);
  for (const re of [ALT_ANCHOR_RE, LEGACY_ANCHOR_RE]) {
    const global = new RegExp(re.source, re.flags.includes("g") ? re.flags : re.flags + "g");
    for (const match of value.matchAll(global)) add(match[1]);
  }
  const nativeRe = new RegExp(NATIVE_ALT_RE.source, NATIVE_ALT_RE.flags.includes("g") ? NATIVE_ALT_RE.flags : NATIVE_ALT_RE.flags + "g");
  for (const match of value.matchAll(nativeRe)) add(match[1]);
  const bare = value.trim();
  if (isValidEquationId(bare)) add(bare);
  return found;
}

// ---------------------------------------------------------------------------
// Canonical JSON and SHA-256 (same encoding as app/js/core/equation-object.js)
// ---------------------------------------------------------------------------

const SHA256_K = new Uint32Array([
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
  0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
  0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
  0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
  0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
  0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
  0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
  0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
]);

function utf8Bytes(text) {
  return new TextEncoder().encode(String(text));
}
function rotr(x, n) { return (x >>> n) | (x << (32 - n)); }

export function sha256Hex(text) {
  const data = utf8Bytes(text);
  const bitLen = data.length * 8;
  const padded = new Uint8Array((((data.length + 9) + 63) >> 6) << 6);
  padded.set(data);
  padded[data.length] = 0x80;
  const view = new DataView(padded.buffer);
  view.setUint32(padded.length - 8, Math.floor(bitLen / 0x100000000));
  view.setUint32(padded.length - 4, bitLen >>> 0);
  const h = new Uint32Array([
    0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
    0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
  ]);
  const w = new Uint32Array(64);
  for (let off = 0; off < padded.length; off += 64) {
    for (let i = 0; i < 16; i += 1) w[i] = view.getUint32(off + i * 4);
    for (let i = 16; i < 64; i += 1) {
      const s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >>> 3);
      const s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >>> 10);
      w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
    }
    let a = h[0], b = h[1], c = h[2], d = h[3], e = h[4], f = h[5], g = h[6], hh = h[7];
    for (let i = 0; i < 64; i += 1) {
      const S1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
      const ch = (e & f) ^ (~e & g);
      const t1 = (hh + S1 + ch + SHA256_K[i] + w[i]) >>> 0;
      const S0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
      const maj = (a & b) ^ (a & c) ^ (b & c);
      const t2 = (S0 + maj) >>> 0;
      hh = g; g = f; f = e; e = (d + t1) >>> 0;
      d = c; c = b; b = a; a = (t1 + t2) >>> 0;
    }
    h[0] = (h[0] + a) >>> 0; h[1] = (h[1] + b) >>> 0; h[2] = (h[2] + c) >>> 0; h[3] = (h[3] + d) >>> 0;
    h[4] = (h[4] + e) >>> 0; h[5] = (h[5] + f) >>> 0; h[6] = (h[6] + g) >>> 0; h[7] = (h[7] + hh) >>> 0;
  }
  let hex = "";
  for (let i = 0; i < 8; i += 1) hex += h[i].toString(16).padStart(8, "0");
  return hex;
}

export function canonicalJson(value) {
  if (value === null) return "null";
  if (value === true) return "true";
  if (value === false) return "false";
  if (typeof value === "number") {
    if (!Number.isFinite(value)) throw new Error("non-finite numbers are not valid in an equation payload");
    if (value === 0) return "0";
    return JSON.stringify(value);
  }
  if (typeof value === "string") {
    if (value.includes("\u0000")) throw new Error("NUL characters are not allowed in payload strings");
    return JSON.stringify(value);
  }
  if (Array.isArray(value)) return "[" + value.map(canonicalJson).join(",") + "]";
  if (typeof value === "object") {
    const keys = Object.keys(value).filter((key) => value[key] !== undefined).sort();
    return "{" + keys.map((key) => {
      if (key.includes("\u0000")) throw new Error("NUL characters are not allowed in object keys");
      return JSON.stringify(key) + ":" + canonicalJson(value[key]);
    }).join(",") + "}";
  }
  throw new Error(`cannot serialise ${typeof value} to canonical JSON`);
}

// ---------------------------------------------------------------------------
// Metadata XML
// ---------------------------------------------------------------------------

function localNameOf(node) { return node.localName || String(node.nodeName).split(":").pop(); }
function textOf(node) { return node ? String(node.textContent || "") : ""; }

function normalizeMetrics(metrics) {
  if (!metrics || typeof metrics !== "object") return null;
  const out = {};
  for (const key of ["width_pt", "height_pt", "baseline_pt", "font_size_pt", "dpi"]) {
    if (metrics[key] != null && Number.isFinite(Number(metrics[key]))) out[key] = Number(metrics[key]);
  }
  for (const key of ["width_pt", "height_pt"]) if (!(key in out)) return null;
  return out;
}

function metaFromCanonicalPayload(payload, defaults = {}) {
  const render = payload.render && typeof payload.render === "object" ? payload.render : null;
  const metadata = payload.metadata && typeof payload.metadata === "object" ? payload.metadata : {};
  const metrics = normalizeMetrics(payload.metrics) || (render ? normalizeMetrics({
    width_pt: render.width_pt,
    height_pt: render.height_pt,
    baseline_pt: render.depth_pt ?? render.baseline_pt ?? 0,
    font_size_pt: render.font_size_pt ?? 12,
    dpi: render.dpi ?? 600,
  }) : null);
  const legacy = isLegacyEquationId(payload.id);
  return {
    id: payload.id,
    rev: Number(payload.rev) || 1,
    schema: META_SCHEMA,
    host: metadata.host || defaults.host || "word",
    display: payload.kind ? payload.kind !== "inline" : payload.display !== false,
    ast: payload.ast ?? null,
    latex: payload.latex == null ? "" : String(payload.latex),
    language: metadata.alt || payload.language || "",
    source: payload.source || defaults.source || "editor",
    origin: metadata.origin || payload.origin || payload.source || defaults.origin || "editor",
    updatedAt: payload.updated || payload.updatedAt || null,
    metrics,
    extra: payload.extra && typeof payload.extra === "object" ? payload.extra : {},
    ommlSha256: payload.ommlSha256 || "",
    sha256: payload.hashes && payload.hashes.ast ? payload.hashes.ast : (payload.sha256 || ""),
    payload: payload,
    legacyId: legacy,
    idInvalid: !isValidEquationId(payload.id),
  };
}

export function fromCanonicalPayload(payload, defaults = {}) {
  if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
    throw new Error("fromCanonicalPayload: payload must be an object");
  }
  return metaFromCanonicalPayload(payload, defaults);
}

/** Build a canonical formularly-equation payload from add-in metadata. */
export function toCanonicalPayload(meta) {
  if (meta && meta.payload && typeof meta.payload === "object" && !Array.isArray(meta.payload)) {
    return JSON.parse(JSON.stringify(meta.payload));
  }
  const m = meta || {};
  const ast = m.ast ?? null;
  const updated = m.updatedAt || new Date().toISOString();
  const source = SOURCES.has(m.source) ? m.source : (SOURCES.has(m.origin) ? m.origin : "word");
  const payload = {
    format: PAYLOAD_FORMAT,
    version: PAYLOAD_VERSION,
    id: m.id,
    rev: Number(m.rev) || 1,
    kind: m.display === false ? "inline" : "display",
    source,
    created: m.created || updated,
    updated,
    ast,
    latex: m.latex ?? "",
  };
  const metrics = normalizeMetrics(m.metrics);
  if (metrics) {
    const width = Number(metrics.width_pt);
    const height = Number(metrics.height_pt);
    const depth = Number(metrics.baseline_pt ?? 0);
    const font = Number(metrics.font_size_pt ?? 12);
    const dpi = Math.round(Number(metrics.dpi ?? 600));
    const round = (v) => Math.round(v);
    payload.render = {
      width_pt: width, height_pt: height, depth_pt: depth, font_size_pt: font, dpi,
      width_twips: round(width * 20), height_twips: round(height * 20), depth_twips: round(depth * 20),
      width_emu: round(width * 12700), height_emu: round(height * 12700), depth_emu: round(depth * 12700),
      baseline_half_points: -round(depth * 2),
      pixel_width: Math.max(1, round(width / 72 * dpi)),
      pixel_height: Math.max(1, round(height / 72 * dpi)),
    };
  }
  if (m.language) payload.metadata = { alt: m.language };
  if (m.extra && typeof m.extra === "object" && Object.keys(m.extra).length) payload.extra = m.extra;
  return payload;
}

export function buildMetaXml(meta) {
  const m = { ...(meta || {}) };
  if (!m.id || !isValidEquationId(m.id)) throw new Error("buildMetaXml: invalid equation id");
  m.rev = Number(m.rev) || 1;
  m.schema = m.schema || META_SCHEMA;
  m.host = m.host || "word";
  m.origin = m.origin || m.source || "editor";
  m.source = m.source || m.origin;
  m.updatedAt = m.updatedAt || new Date().toISOString();
  m.display = m.display !== false;
  m.ommlSha256 = m.ommlSha256 || "";
  m.sha256 = m.sha256 || (m.ast != null ? sha256Hex(canonicalJson(m.ast)) : "");
  const ns = namespaceForId(m.id);
  let xml = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>` +
    `<eqe:equation xmlns:eqe="${ns}" id="${escapeAttr(m.id)}" rev="${m.rev}" schema="${escapeAttr(m.schema)}"` +
    ` host="${escapeAttr(m.host)}" display="${m.display ? "true" : "false"}"` +
    ` source="${escapeAttr(m.source)}" origin="${escapeAttr(m.origin)}" updatedAt="${escapeAttr(m.updatedAt)}">` +
    `<eqe:ast format="eqe-json/1">${escapeText(canonicalJson(m.ast ?? null))}</eqe:ast>`;
  if (m.latex) xml += `<eqe:latex>${escapeText(m.latex)}</eqe:latex>`;
  if (m.language) xml += `<eqe:language>${escapeText(m.language)}</eqe:language>`;
  const metrics = normalizeMetrics(m.metrics);
  if (metrics) xml += `<eqe:metrics format="eqe-metrics/1">${escapeText(canonicalJson(metrics))}</eqe:metrics>`;
  if (m.extra && typeof m.extra === "object" && Object.keys(m.extra).length) {
    xml += `<eqe:extra format="eqe-json/1">${escapeText(canonicalJson(m.extra))}</eqe:extra>`;
  }
  if (m.ommlSha256) xml += `<eqe:ommlSha256>${escapeText(m.ommlSha256)}</eqe:ommlSha256>`;
  if (m.sha256) xml += `<eqe:sha256>${escapeText(m.sha256)}</eqe:sha256>`;
  if (m.payload && typeof m.payload === "object" && !Array.isArray(m.payload)) {
    xml += `<eqe:payload format="formularly-equation/1">${escapeText(canonicalJson(m.payload))}</eqe:payload>`;
  }
  return xml + `</eqe:equation>`;
}

function parseJsonChild(root, local) {
  const node = childByLocal(root, local);
  if (!node) return null;
  const raw = textOf(node);
  if (!raw.trim()) return null;
  try { return JSON.parse(raw); } catch { return null; }
}

function parseEquationElement(root) {
  const ns = root.namespaceURI || "";
  const id = attr(root, "id") || idFromNamespace(ns);
  const out = {
    id,
    rev: Number(attr(root, "rev") || 1),
    schema: attr(root, "schema") || "",
    host: attr(root, "host") || "word",
    display: (attr(root, "display") ?? "true") === "true",
    source: attr(root, "source") || "",
    origin: attr(root, "origin") || attr(root, "source") || "",
    updatedAt: attr(root, "updatedAt") || null,
    namespaceUri: ns,
    ast: null,
    latex: "",
    language: "",
    metrics: null,
    extra: {},
    ommlSha256: "",
    sha256: "",
    payload: null,
  };
  if (out.source === "") delete out.source;
  if (out.origin === "") delete out.origin;
  for (const c of elementChildren(root)) {
    const ln = localNameOf(c);
    if (ln === "ast") {
      const txt = textOf(c);
      try { out.ast = JSON.parse(txt); } catch (e) { out.ast = null; out.astParseError = String(e); }
    } else if (ln === "latex") out.latex = textOf(c);
    else if (ln === "language") out.language = textOf(c);
    else if (ln === "metrics") {
      try { out.metrics = normalizeMetrics(JSON.parse(textOf(c))); } catch { out.metrics = null; }
    } else if (ln === "extra") {
      try {
        const parsed = JSON.parse(textOf(c));
        if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) out.extra = parsed;
      } catch { /* keep empty extra */ }
    } else if (ln === "ommlSha256") out.ommlSha256 = textOf(c).trim();
    else if (ln === "sha256") out.sha256 = textOf(c).trim();
    else if (ln === "payload") {
      try {
        const parsed = JSON.parse(textOf(c));
        if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) out.payload = parsed;
      } catch { out.payload = null; }
    }
  }
  if (out.payload) {
    const fromPayload = metaFromCanonicalPayload(out.payload, { host: out.host });
    if (out.ast == null) out.ast = fromPayload.ast;
    if (!out.latex) out.latex = fromPayload.latex;
    if (!out.language) out.language = fromPayload.language;
    if (!out.metrics) out.metrics = fromPayload.metrics;
    if (!out.sha256) out.sha256 = fromPayload.sha256;
    if (!out.rev || out.rev === 1) out.rev = fromPayload.rev;
  }
  if (!isValidEquationId(out.id)) out.idInvalid = true;
  else if (isLegacyEquationId(out.id)) out.legacyId = true;
  return out;
}

/** Read the document-wide <feq:equations> store written by the native writers. */
export function parseStoreXml(xml, { eqId = null } = {}) {
  const doc = parseXml(xml);
  const root = doc.documentElement;
  if (localNameOf(root) !== "equations") throw new Error("parseStoreXml: root is not equations");
  const ns = root.namespaceURI || "";
  if (ns && ns !== NATIVE_STORE_NS && ns !== LEGACY_STORE_NS) {
    throw new Error("parseStoreXml: not a Formularly equation store");
  }
  const records = [];
  for (const eq of elementChildren(root)) {
    if (localNameOf(eq) !== "equation") continue;
    const id = attr(eq, "id") || "";
    let meta = null;
    const payloadNode = childByLocal(eq, "payload");
    if (payloadNode) {
      try {
        const payload = JSON.parse(textOf(payloadNode));
        if (payload && typeof payload === "object") meta = metaFromCanonicalPayload(payload, { host: "word" });
      } catch { meta = null; }
    }
    if (!meta) {
      const astNode = childByLocal(eq, "ast");
      if (!astNode) continue;
      let ast = null;
      try { ast = JSON.parse(textOf(astNode)); } catch { continue; }
      meta = {
        id,
        rev: Number(attr(eq, "rev") || 1),
        schema: META_SCHEMA,
        host: "word",
        display: (attr(eq, "kind") || "display") !== "inline",
        source: attr(eq, "source") || "word",
        origin: attr(eq, "source") || "word",
        updatedAt: attr(eq, "updated") || null,
        ast,
        latex: textOf(childByLocal(eq, "latex")),
        language: "",
        metrics: null,
        extra: {},
        ommlSha256: "",
        sha256: textOf(childByLocal(eq, "sha256")),
        payload: null,
      };
    }
    if (!meta.id) meta.id = id;
    if (!meta.id) continue;
    if (!isValidEquationId(meta.id)) meta.idInvalid = true;
    records.push(meta);
  }
  if (eqId) {
    const found = records.find((record) => record.id === eqId);
    if (!found) throw new Error(`equation ${eqId} is not in the customXml store`);
    return found;
  }
  return records;
}

export function parseMetaXml(xml, options = {}) {
  const doc = parseXml(xml);
  const root = doc.documentElement;
  const name = localNameOf(root);
  if (name === "equations") return parseStoreXml(xml, options);
  if (name !== "equation") throw new Error("parseMetaXml: root is not eqe:equation");
  return parseEquationElement(root);
}

function cdata(text) {
  return `<![CDATA[${String(text).replace(/]]>/g, "]]]]><![CDATA[>")}]]>`;
}

/** Serialise records into the native <feq:equations> customXml store. */
export function buildStoreXml(equations, { generator = "Formularly 0.4.1.0" } = {}) {
  const payloads = (equations || [])
    .map((entry) => (entry && entry.payload ? entry.payload : entry))
    .filter((entry) => entry && typeof entry === "object")
    .map((entry) => JSON.parse(JSON.stringify(entry)))
    .sort((a, b) => String(a.id || "").localeCompare(String(b.id || "")));
  let xml = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>` +
    `<feq:equations xmlns:feq="${NATIVE_STORE_NS}" version="1" generator="${escapeAttr(generator)}">`;
  for (const payload of payloads) {
    const kind = payload.kind || (payload.display === false ? "inline" : "display");
    const source = SOURCES.has(payload.source) ? payload.source : "editor";
    const hash = payload.hashes && payload.hashes.payload ? payload.hashes.payload : "";
    xml += `<feq:equation id="${escapeAttr(payload.id || "")}" rev="${Number(payload.rev) || 1}" kind="${escapeAttr(kind)}" source="${escapeAttr(source)}"` +
      (hash ? ` hash="${escapeAttr(hash)}"` : "") + `>` +
      `<feq:payload>${cdata(canonicalJson(payload))}</feq:payload></feq:equation>`;
  }
  return xml + `</feq:equations>`;
}

export function bumpMeta(meta, changes = {}) {
  return { ...meta, ...changes, rev: (Number(meta.rev) || 0) + 1, updatedAt: new Date().toISOString() };
}

// Document-level registry (used by Word-web-safe mode without SDT wrappers, and by batch ops).
export function buildRegistryXml(equations, { docId = "", updatedAt = new Date().toISOString() } = {}) {
  const items = equations.map((e) => `<eqe:eq id="${escapeText(e.id)}" rev="${Number(e.rev) || 1}" display="${e.display ? "true" : "false"}" sha256="${escapeText(e.ommlSha256 || "")}" ordinal="${e.ordinal ?? ""}"/>`).join("");
  return `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><eqe:registry xmlns:eqe="${REGISTRY_NS}" doc="${escapeText(docId)}" updatedAt="${escapeText(updatedAt)}">${items}</eqe:registry>`;
}

export function parseRegistryXml(xml) {
  const doc = parseXml(xml);
  const root = doc.documentElement;
  if (localNameOf(root) !== "registry") throw new Error("parseRegistryXml: root is not eqe:registry");
  return {
    doc: attr(root, "doc") || "",
    updatedAt: attr(root, "updatedAt") || null,
    equations: elementChildren(root).filter((e) => localNameOf(e) === "eq").map((e) => ({
      id: attr(e, "id"), rev: Number(attr(e, "rev") || 1), display: attr(e, "display") === "true",
      ommlSha256: attr(e, "sha256") || "", ordinal: attr(e, "ordinal") === "" || attr(e, "ordinal") == null ? null : Number(attr(e, "ordinal")),
    })),
  };
}

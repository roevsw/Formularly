// Real .docx package plumbing used by the mock Word host and by package-level (web/desktop) fallback.
import {
  NS, parseXml, serializeXml, escapeText, escapeAttr, elementChildren, childByLocal, childrenByLocal,
  descendantsByLocal, textContent, attr, utf8Encode, utf8Decode,
} from "./xml.js";
import { readZip, writeZip } from "./zip.js";

const DEC = new TextDecoder("utf-8");
const ENC = new TextEncoder();

export function getEntryText(entries, name) {
  const b = entries.get(name);
  return b === undefined ? undefined : DEC.decode(b);
}
export function setEntryText(entries, name, text) {
  entries.set(name, ENC.encode(text));
}

export function loadDocx(bytes) {
  const entries = readZip(bytes);
  const documentXml = getEntryText(entries, "word/document.xml");
  if (!documentXml) throw new Error("loadDocx: missing word/document.xml");
  const documentDom = parseXml(documentXml);
  return { entries, documentDom };
}

export function saveDocx(pkg) {
  ensureDocumentNamespaces(pkg.documentDom);
  setEntryText(pkg.entries, "word/document.xml", serializeXml(pkg.documentDom));
  const list = [...pkg.entries.entries()].map(([name, data]) => ({ name, data }));
  return writeZip(list);
}

export function ensureDocumentNamespaces(dom) {
  const root = dom.documentElement;
  const want = [["m", NS.m], ["w15", NS.w15], ["mc", NS.mc], ["r", NS.r]];
  for (const [prefix, uri] of want) {
    if (!root.getAttribute(`xmlns:${prefix}`)) root.setAttribute(`xmlns:${prefix}`, uri);
  }
  const ign = root.getAttribute("mc:Ignorable");
  if (!ign) root.setAttribute("mc:Ignorable", "w15");
  else if (!ign.split(/\s+/).includes("w15")) root.setAttribute("mc:Ignorable", `${ign} w15`);
}

export function ensureXmlDecl(xml) {
  return /^\s*<\?xml/i.test(xml) ? xml : `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n${xml}`;
}

// ---------- relationships / content types ----------
export function relsPathFor(partPath) {
  const i = partPath.lastIndexOf("/");
  const dir = partPath.slice(0, i);
  const base = partPath.slice(i + 1);
  return `${dir}/_rels/${base}.rels`;
}

export function parseRels(entries, partPath) {
  const p = relsPathFor(partPath);
  const xml = getEntryText(entries, p);
  if (!xml) return { path: p, exists: false, items: [], dom: null };
  const dom = parseXml(xml);
  const items = elementChildren(dom.documentElement).map((r) => ({ id: attr(r, "Id"), type: attr(r, "Type"), target: attr(r, "Target"), el: r }));
  return { path: p, exists: true, items, dom };
}

export function addRelationship(entries, partPath, type, target) {
  const rels = parseRels(entries, partPath);
  let dom = rels.dom;
  if (!dom) dom = parseXml(`<Relationships xmlns="${NS.rel}"/>`);
  let max = 0;
  for (const it of rels.items) {
    const m = /^rId(\d+)$/.exec(it.id || "");
    if (m) max = Math.max(max, Number(m[1]));
  }
  const id = `rId${Math.max(max + 1, 100)}`;
  const el = dom.createElementNS(NS.rel, "Relationship");
  el.setAttribute("Id", id); el.setAttribute("Type", type); el.setAttribute("Target", target);
  dom.documentElement.appendChild(el);
  setEntryText(entries, rels.path, serializeXml(dom));
  return id;
}

export function removeRelationshipByTarget(entries, partPath, target) {
  const rels = parseRels(entries, partPath);
  if (!rels.dom) return;
  for (const it of rels.items) if (it.target === target) it.el.parentNode?.removeChild(it.el);
  setEntryText(entries, rels.path, serializeXml(rels.dom));
}

export function contentTypesEnsure(entries, { defaults = [], overrides = [] }) {
  const xml = getEntryText(entries, "[Content_Types].xml");
  if (!xml) throw new Error("contentTypesEnsure: missing [Content_Types].xml");
  const dom = parseXml(xml);
  const root = dom.documentElement;
  const haveDefaults = new Set(elementChildren(root).filter((e) => e.localName === "Default").map((e) => (attr(e, "Extension") || "").toLowerCase()));
  const haveOverrides = new Set(elementChildren(root).filter((e) => e.localName === "Override").map((e) => attr(e, "PartName")));
  for (const d of defaults) {
    if (haveDefaults.has(d.extension.toLowerCase())) continue;
    const el = dom.createElementNS(NS.ct, "Default");
    el.setAttribute("Extension", d.extension); el.setAttribute("ContentType", d.contentType);
    root.appendChild(el);
  }
  for (const o of overrides) {
    if (haveOverrides.has(o.partName)) continue;
    const el = dom.createElementNS(NS.ct, "Override");
    el.setAttribute("PartName", o.partName); el.setAttribute("ContentType", o.contentType);
    root.appendChild(el);
  }
  setEntryText(entries, "[Content_Types].xml", serializeXml(dom));
}

export function contentTypesRemoveOverride(entries, partName) {
  const xml = getEntryText(entries, "[Content_Types].xml");
  if (!xml) return;
  const dom = parseXml(xml);
  for (const el of elementChildren(dom.documentElement)) {
    if (el.localName === "Override" && attr(el, "PartName") === partName) el.parentNode.removeChild(el);
  }
  setEntryText(entries, "[Content_Types].xml", serializeXml(dom));
}

// ---------- customXml parts (Word) ----------
const CUSTOM_XML_REL = `${NS.r}/customXml`;
const CUSTOM_XML_PROPS_REL = `${NS.r}/customXmlProps`;

export function listCustomXmlParts(entries) {
  const out = [];
  const names = [...entries.keys()].filter((n) => /^customXml\/item\d+\.xml$/.test(n)).sort();
  for (const name of names) {
    const m = /^customXml\/item(\d+)\.xml$/.exec(name);
    const index = Number(m[1]);
    const xml = getEntryText(entries, name);
    let namespaceUri = null, itemID = null;
    try { namespaceUri = parseXml(xml).documentElement.namespaceURI; } catch {}
    const propsXml = getEntryText(entries, `customXml/itemProps${index}.xml`);
    if (propsXml) {
      const idm = /ds:itemID="([^"]+)"/.exec(propsXml);
      if (idm) itemID = idm[1].replace(/[{}]/g, "");
    }
    out.push({ index, name, path: name, xml, namespaceUri, itemID });
  }
  return out;
}

export function addCustomXmlPart(entries, metaXml, { namespaceUri, sourcePart = "word/document.xml" } = {}) {
  let idx = 1;
  while (entries.has(`customXml/item${idx}.xml`)) idx++;
  const itemID = `{${(globalThis.crypto?.randomUUID ? globalThis.crypto.randomUUID() : String(Math.random()).slice(2)).toUpperCase()}}`;
  const ns = namespaceUri || parseXml(metaXml).documentElement.namespaceURI;
  setEntryText(entries, `customXml/item${idx}.xml`, metaXml);
  const props = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>` +
    `<ds:datastoreItem ds:itemID="${itemID}" xmlns:ds="${NS.ds}"><ds:schemaRefs><ds:schemaRef ds:uri="${escapeAttr(ns)}"/></ds:schemaRefs></ds:datastoreItem>`;
  setEntryText(entries, `customXml/itemProps${idx}.xml`, props);
  setEntryText(entries, `customXml/_rels/item${idx}.xml.rels`,
    `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="${NS.rel}"><Relationship Id="rId1" Type="${CUSTOM_XML_PROPS_REL}" Target="itemProps${idx}.xml"/></Relationships>`);
  contentTypesEnsure(entries, {
    defaults: [{ extension: "xml", contentType: "application/xml" }],
    overrides: [{ partName: `/customXml/itemProps${idx}.xml`, contentType: "application/vnd.openxmlformats-officedocument.customXmlProperties+xml" }],
  });
  const rId = addRelationship(entries, sourcePart, CUSTOM_XML_REL, `../customXml/item${idx}.xml`);
  return { index: idx, partPath: `customXml/item${idx}.xml`, itemID, namespaceUri: ns, rId };
}

export function updateCustomXmlPart(entries, index, metaXml) {
  setEntryText(entries, `customXml/item${index}.xml`, metaXml);
}

export function deleteCustomXmlPart(entries, index) {
  const target = `../customXml/item${index}.xml`;
  entries.delete(`customXml/item${index}.xml`);
  entries.delete(`customXml/itemProps${index}.xml`);
  entries.delete(`customXml/_rels/item${index}.xml.rels`);
  contentTypesRemoveOverride(entries, `/customXml/itemProps${index}.xml`);
  removeRelationshipByTarget(entries, "word/document.xml", target);
}

export function findCustomXmlPartByNamespace(entries, ns) {
  return listCustomXmlParts(entries).find((p) => p.namespaceUri === ns) || null;
}

// ---------- DOM helpers for w:sdt ----------
export function makeSdtPr(doc, { tag, title = "", id = null }) {
  const sdtPr = doc.createElementNS(NS.w, "w:sdtPr");
  const alias = doc.createElementNS(NS.w, "w:alias"); alias.setAttributeNS(NS.w, "w:val", title || `Equation ${String(tag).slice(-8)}`); sdtPr.appendChild(alias);
  const tagEl = doc.createElementNS(NS.w, "w:tag"); tagEl.setAttributeNS(NS.w, "w:val", tag); sdtPr.appendChild(tagEl);
  const idEl = doc.createElementNS(NS.w, "w:id"); idEl.setAttributeNS(NS.w, "w:val", String(id ?? Math.floor(Math.random() * 2 ** 31))); sdtPr.appendChild(idEl);
  sdtPr.appendChild(doc.createElementNS(NS.w, "w:richText"));
  return sdtPr;
}

export function getSdtInfo(sdtEl) {
  const sdtPr = childByLocal(sdtEl, "sdtPr", NS.w);
  const tagEl = sdtPr && childByLocal(sdtPr, "tag", NS.w);
  const aliasEl = sdtPr && childByLocal(sdtPr, "alias", NS.w);
  const idEl = sdtPr && childByLocal(sdtPr, "id", NS.w);
  return {
    tag: tagEl ? attr(tagEl, "val", NS.w) : null,
    title: aliasEl ? attr(aliasEl, "val", NS.w) : null,
    id: idEl ? attr(idEl, "val", NS.w) : null,
  };
}

// Wrap an array of sibling DOM nodes in an inline/block w:sdt (position preserved).
export function wrapNodesInSdt(nodes, { tag, title }) {
  if (!nodes || nodes.length === 0) throw new Error("wrapNodesInSdt: empty range");
  const first = nodes[0];
  const parent = first.parentNode;
  const doc = first.ownerDocument;
  const sdt = doc.createElementNS(NS.w, "w:sdt");
  sdt.appendChild(makeSdtPr(doc, { tag, title }));
  const content = doc.createElementNS(NS.w, "w:sdtContent");
  sdt.appendChild(content);
  parent.insertBefore(sdt, first);
  for (const n of nodes) content.appendChild(n);
  return sdt;
}

export function setSdtProperty(sdtEl, prop, value) {
  const doc = sdtEl.ownerDocument;
  let sdtPr = childByLocal(sdtEl, "sdtPr", NS.w);
  if (!sdtPr) { sdtPr = doc.createElementNS(NS.w, "w:sdtPr"); sdtEl.insertBefore(sdtPr, sdtEl.firstChild); }
  if (prop === "tag" || prop === "title" || prop === "alias") {
    const local = prop === "title" ? "alias" : prop;
    let el = childByLocal(sdtPr, local, NS.w);
    if (!el) {
      el = doc.createElementNS(NS.w, `w:${local}`);
      // CT_SdtPr order: alias, tag, id, lock, ... richText, ...; keep alias before tag before id.
      if (local === "alias") sdtPr.insertBefore(el, sdtPr.firstChild);
      else {
        const alias = childByLocal(sdtPr, "alias", NS.w);
        const tag = childByLocal(sdtPr, "tag", NS.w);
        const id = childByLocal(sdtPr, "id", NS.w);
        if (local === "tag") sdtPr.insertBefore(el, id || (alias ? alias.nextSibling : sdtPr.firstChild));
        else sdtPr.insertBefore(el, alias ? alias.nextSibling : sdtPr.firstChild);
      }
    }
    el.setAttributeNS(NS.w, "w:val", String(value));
  }
}

export function findAllSdt(doc) {
  return descendantsByLocal(doc.documentElement || doc, "sdt", NS.w);
}

export function sdtKind(sdtEl) {
  return sdtEl.parentNode && sdtEl.parentNode.localName === "p" ? "inline" : "block";
}

export function sdtContent(sdtEl) {
  const c = childByLocal(sdtEl, "sdtContent", NS.w);
  if (!c) throw new Error("sdt has no sdtContent");
  return c;
}

export function findSdtByTag(doc, tag) {
  return findAllSdt(doc).find((s) => getSdtInfo(s).tag === tag) || null;
}

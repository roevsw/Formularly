// Flat OPC (pkg:package) builder/parser for Word.Range.insertOoxml / getOoxml.
// Format reference: "Use Office Open XML (OOXML) in Word add-ins" (Microsoft Learn).
import {
  NS, parseXml, serializeXml, escapeText, escapeAttr, elementChildren, childByLocal,
  descendantsByLocal, textContent, attr,
} from "./xml.js";

export const PKG_NS = NS.pkg;
export const CT = {
  rels: "application/vnd.openxmlformats-package.relationships+xml",
  documentMain: "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml",
  png: "image/png",
  svg: "image/svg+xml",
  jpeg: "image/jpeg",
};

export function xmlDecl() { return '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'; }

export function buildFlatOpc({ bodyXml = "", documentXml = null, rels = [], media = [], extraParts = [] } = {}) {
  let doc;
  if (documentXml) {
    doc = documentXml.trim();
  } else {
    doc = xmlDecl() + `<w:document xmlns:w="${NS.w}" xmlns:m="${NS.m}" xmlns:r="${NS.r}" xmlns:w15="${NS.w15}" xmlns:mc="${NS.mc}" mc:Ignorable="w15"><w:body>${bodyXml}</w:body></w:document>`;
  }
  const parts = [];
  parts.push(`<pkg:part pkg:name="/_rels/.rels" pkg:contentType="${CT.rels}" pkg:padding="512"><pkg:xmlData><Relationships xmlns="${NS.rel}"><Relationship Id="rId1" Type="${NS.r}/officeDocument" Target="word/document.xml"/></Relationships></pkg:xmlData></pkg:part>`);
  parts.push(`<pkg:part pkg:name="/word/document.xml" pkg:contentType="${CT.documentMain}"><pkg:xmlData>${stripXmlDecl(doc)}</pkg:xmlData></pkg:part>`);
  if (rels.length > 0) {
    const relXml = rels.map((r) => `<Relationship Id="${escapeAttr(r.id)}" Type="${escapeAttr(r.type)}" Target="${escapeAttr(r.target)}"/>`).join("");
    parts.push(`<pkg:part pkg:name="/word/_rels/document.xml.rels" pkg:contentType="${CT.rels}"><pkg:xmlData><Relationships xmlns="${NS.rel}">${relXml}</Relationships></pkg:xmlData></pkg:part>`);
  }
  for (const m of media) {
    const name = m.name.startsWith("/") ? m.name : `/word/media/${m.name}`;
    parts.push(`<pkg:part pkg:name="${escapeAttr(name)}" pkg:contentType="${escapeAttr(m.contentType)}"><pkg:binaryData>${m.base64}</pkg:binaryData></pkg:part>`);
  }
  for (const p of extraParts) {
    const name = p.name.startsWith("/") ? p.name : `/${p.name}`;
    const data = p.xml != null ? `<pkg:xmlData>${stripXmlDecl(p.xml)}</pkg:xmlData>` : `<pkg:binaryData>${p.base64}</pkg:binaryData>`;
    parts.push(`<pkg:part pkg:name="${escapeAttr(name)}" pkg:contentType="${escapeAttr(p.contentType)}">${data}</pkg:part>`);
  }
  return xmlDecl() + `<pkg:package xmlns:pkg="${PKG_NS}">${parts.join("")}</pkg:package>`;
}

function stripXmlDecl(s) {
  return String(s).replace(/^\s*<\?xml[^?]*\?>\s*/i, "");
}

export function parseFlatOpc(flatXml) {
  const doom = parseXml(flatXml);
  if (doom.documentElement.namespaceURI !== PKG_NS || doom.documentElement.localName !== "package") {
    throw new Error("parseFlatOpc: root is not pkg:package");
  }
  const parts = new Map();
  for (const partEl of elementChildren(doom.documentElement)) {
    if (partEl.localName !== "part") continue;
    const name = attr(partEl, "name", PKG_NS);
    const contentType = attr(partEl, "contentType", PKG_NS);
    const xmlData = childByLocal(partEl, "xmlData", PKG_NS);
    const binData = childByLocal(partEl, "binaryData", PKG_NS);
    if (xmlData) {
      const inner = elementChildren(xmlData)[0];
      parts.set(name, { name, contentType, kind: "xml", xml: inner ? serializeXml(inner) : "", node: inner });
    } else if (binData) {
      parts.set(name, { name, contentType, kind: "binary", base64: (binData.textContent || "").replace(/\s+/g, "") });
    } else {
      parts.set(name, { name, contentType, kind: "empty" });
    }
  }
  const docPart = parts.get("/word/document.xml");
  if (!docPart) throw new Error("parseFlatOpc: missing /word/document.xml");
  const docDom = parseXml(docPart.xml);
  const body = descendantsByLocal(docDom, "body", NS.w)[0] || docDom.documentElement;
  return { parts, documentXml: docPart.xml, documentDom: docDom, body };
}

export function parseFlatOpcRels(parsed) {
  const p = parsed.parts.get("/word/_rels/document.xml.rels");
  if (!p) return [];
  const dom = parseXml(p.xml);
  return elementChildren(dom.documentElement).map((r) => ({
    id: attr(r, "Id"), type: attr(r, "Type"), target: attr(r, "Target"),
  }));
}

// Extract the first equation (m:oMathPara or m:oMath) from the document part of a flat OPC package.
export function extractEquationFromFlatOpc(flatXml) {
  const parsed = typeof flatXml === "string" ? parseFlatOpc(flatXml) : flatXml;
  const { documentDom } = parsed;
  const para = descendantsByLocal(documentDom, "oMathPara", NS.m)[0];
  const math = para ? descendantsByLocal(para, "oMath", NS.m)[0] : descendantsByLocal(documentDom, "oMath", NS.m)[0];
  if (!math) return null;
  let sdt = null;
  for (let n = math; n; n = n.parentNode) {
    if (n.nodeType === 1 && n.localName === "sdt" && n.namespaceURI === NS.w) { sdt = n; break; }
  }
  let sdtTag = null, sdtTitle = null;
  if (sdt) {
    const sdtPr = childByLocal(sdt, "sdtPr", NS.w);
    if (sdtPr) {
      const tagEl = childByLocal(sdtPr, "tag", NS.w);
      const aliasEl = childByLocal(sdtPr, "alias", NS.w);
      if (tagEl) sdtTag = attr(tagEl, "val", NS.w);
      if (aliasEl) sdtTitle = attr(aliasEl, "val", NS.w);
    }
  }
  return {
    display: !!para,
    omml: serializeXml(para || math),
    mathXml: serializeXml(math),
    sdtTag, sdtTitle,
  };
}

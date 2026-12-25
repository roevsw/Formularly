// Minimal XML helpers shared by the add-in prototype (browser DOMParser/XMLSerializer,
// or @xmldom/xmldom injected by the Node test bootstrap).

export const NS = Object.freeze({
  w: "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
  m: "http://schemas.openxmlformats.org/officeDocument/2006/math",
  r: "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
  pkg: "http://schemas.microsoft.com/office/2006/xmlPackage",
  rel: "http://schemas.openxmlformats.org/package/2006/relationships",
  ct: "http://schemas.openxmlformats.org/package/2006/content-types",
  mc: "http://schemas.openxmlformats.org/markup-compatibility/2006",
  a: "http://schemas.openxmlformats.org/drawingml/2006/main",
  p: "http://schemas.openxmlformats.org/presentationml/2006/main",
  a14: "http://schemas.microsoft.com/office/drawing/2010/main",
  w15: "http://schemas.microsoft.com/office/word/2012/wordml",
  ds: "http://schemas.openxmlformats.org/officeDocument/2006/customXml",
  xml: "http://www.w3.org/XML/1998/namespace",
});

export function parseXml(text) {
  if (typeof DOMParser === "undefined") throw new Error("DOMParser is not available; load @xmldom/xmldom in Node tests");
  const doc = new DOMParser().parseFromString(text, "text/xml");
  if (!doc || !doc.documentElement) throw new Error("XML parse failed: empty document");
  if (doc.documentElement.localName === "parsererror") throw new Error("XML parse failed: parsererror");
  return doc;
}

export function serializeXml(node) {
  if (typeof XMLSerializer === "undefined") throw new Error("XMLSerializer is not available");
  return new XMLSerializer().serializeToString(node);
}

export function parseXmlFragment(fragmentXml) {
  // Wrap in a dummy root so we can parse several sibling elements.
  const doc = parseXml(`<root xmlns:w="${NS.w}" xmlns:m="${NS.m}" xmlns:r="${NS.r}" xmlns:wp="${NS.wp || ''}" xmlns:a="${NS.a}" xmlns:p="${NS.p}" xmlns:mc="${NS.mc}" xmlns:a14="${NS.a14}" xmlns:w15="${NS.w15}" xmlns:ds="${NS.ds}">${fragmentXml}</root>`);
  return doc.documentElement;
}

export function escapeText(s) {
  return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

export function unescapeXml(s) {
  return String(s)
    .replace(/&#x([0-9a-fA-F]+);/g, (_, h) => String.fromCodePoint(parseInt(h, 16)))
    .replace(/&#([0-9]+);/g, (_, d) => String.fromCodePoint(parseInt(d, 10)))
    .replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&apos;/g, "'").replace(/&amp;/g, "&");
}

export function escapeAttr(s) {
  return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/\r/g, "&#13;").replace(/\n/g, "&#10;").replace(/\t/g, "&#9;");
}

export function qname(nsUri, local) {
  for (const [prefix, uri] of Object.entries(NS)) if (uri === nsUri && prefix !== "xml") return `${prefix}:${local}`;
  return local;
}

export function elementChildren(node) {
  const out = [];
  if (!node) return out;
  for (let n = node.firstChild; n; n = n.nextSibling) if (n.nodeType === 1) out.push(n);
  return out;
}

export function textContent(node) {
  if (!node) return "";
  return node.textContent ?? "";
}

export function childByLocal(node, local, nsUri = null) {
  for (const c of elementChildren(node)) {
    if (c.localName === local && (nsUri === null || c.namespaceURI === nsUri)) return c;
  }
  return null;
}

export function childrenByLocal(node, local, nsUri = null) {
  return elementChildren(node).filter((c) => c.localName === local && (nsUri === null || c.namespaceURI === nsUri));
}

export function descendantsByLocal(node, local, nsUri = null, out = []) {
  if (!node) return out;
  for (let n = node.firstChild; n; n = n.nextSibling) {
    if (n.nodeType === 1) {
      if (n.localName === local && (nsUri === null || n.namespaceURI === nsUri)) out.push(n);
      descendantsByLocal(n, local, nsUri, out);
    }
  }
  return out;
}

export function attr(node, local, nsUri = null) {
  if (!node || !node.attributes) return null;
  for (let i = 0; i < node.attributes.length; i++) {
    const a = node.attributes[i];
    if (a.localName === local && (nsUri === null || a.namespaceURI === nsUri)) return a.value;
  }
  return null;
}

export function setAttr(node, nsUri, prefix, local, value) {
  const qn = prefix ? `${prefix}:${local}` : local;
  node.setAttributeNS(nsUri, qn, String(value));
}

export function removeNode(node) {
  if (node && node.parentNode) node.parentNode.removeChild(node);
}

export function createElement(doc, nsUri, prefix, local) {
  return prefix ? doc.createElementNS(nsUri, `${prefix}:${local}`) : doc.createElementNS(nsUri, local);
}

// Deterministic canonical serialization of an XML subtree, namespace-prefix independent:
// uses {namespaceURI}localName and sorted attributes; drops xmlns declarations and
// whitespace-only text nodes between elements.
export function canonicalXml(node) {
  if (!node) return "";
  if (node.nodeType === 3 || node.nodeType === 4) return escapeText(node.data);
  if (node.nodeType !== 1) return "";
  const kids = elementChildren(node);
  const attrs = [];
  if (node.attributes) {
    for (let i = 0; i < node.attributes.length; i++) {
      const a = node.attributes[i];
      const name = a.localName || a.name;
      if (name === "xmlns" || a.prefix === "xmlns" || a.name.startsWith("xmlns:")) continue;
      const uri = a.namespaceURI || "";
      attrs.push([`{${uri}}${name}`, a.value]);
    }
  }
  attrs.sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0));
  const attrStr = attrs.map(([k, v]) => ` ${k}="${escapeAttr(v)}"`).join("");
  if (kids.length === 0) {
    const text = node.textContent || "";
    if (text.length === 0) return `<{${node.namespaceURI || ""}}${node.localName}${attrStr}/>`;
    // Preserve significant text exactly (do not trim): run splits are significant for drift.
    return `<{${node.namespaceURI || ""}}${node.localName}${attrStr}>${escapeText(text)}</{${node.namespaceURI || ""}}${node.localName}>`;
  }
  // If a node has mixed text + element children, include the text nodes in order.
  let inner = "";
  for (let n = node.firstChild; n; n = n.nextSibling) {
    if (n.nodeType === 1) inner += canonicalXml(n);
    else if (n.nodeType === 3 || n.nodeType === 4) {
      if (n.data.trim().length > 0) inner += escapeText(n.data);
    }
  }
  return `<{${node.namespaceURI || ""}}${node.localName}${attrStr}>${inner}</{${node.namespaceURI || ""}}${node.localName}>`;
}

export async function sha256Hex(text) {
  const data = new TextEncoder().encode(text);
  const digest = await globalThis.crypto.subtle.digest("SHA-256", data);
  return Array.from(new Uint8Array(digest)).map((b) => b.toString(16).padStart(2, "0")).join("");
}

export function bytesToBase64(bytes) {
  if (typeof Buffer !== "undefined") return Buffer.from(bytes).toString("base64");
  let bin = "";
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) bin += String.fromCharCode(...bytes.subarray(i, i + chunk));
  return btoa(bin);
}

export function base64ToBytes(b64) {
  const s = String(b64).replace(/\s+/g, "");
  if (typeof Buffer !== "undefined") return new Uint8Array(Buffer.from(s, "base64"));
  const bin = atob(s);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

export function utf8Encode(s) { return new TextEncoder().encode(s); }
export function utf8Decode(bytes) { return new TextDecoder("utf-8").decode(bytes); }

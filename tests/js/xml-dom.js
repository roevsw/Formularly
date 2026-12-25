// Minimal DOMParser/XMLSerializer used by the Node tests for the Office shared helpers.
// The browser provides these natively; Node has neither, and the project intentionally
// ships without npm dependencies.

function decodeEntities(s) {
  return String(s ?? '')
    .replace(/&#x([0-9a-fA-F]+);/g, (_, h) => String.fromCodePoint(parseInt(h, 16)))
    .replace(/&#([0-9]+);/g, (_, d) => String.fromCodePoint(parseInt(d, 10)))
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/&apos;/g, "'")
    .replace(/&amp;/g, '&');
}

function escapeText(s) {
  return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

function escapeAttr(s) {
  return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

class XmlNode {
  constructor(nodeType) {
    this.nodeType = nodeType;
    this.childNodes = [];
    this.parentNode = null;
  }

  get firstChild() { return this.childNodes[0] || null; }

  get nextSibling() {
    const parent = this.parentNode;
    if (!parent) return null;
    const idx = parent.childNodes.indexOf(this);
    return idx >= 0 ? parent.childNodes[idx + 1] || null : null;
  }

  get textContent() {
    if (this.nodeType === 3 || this.nodeType === 4) return this.data;
    if (this.nodeType === 9) return this.documentElement ? this.documentElement.textContent : '';
    return this.childNodes.map((c) => c.textContent).join('');
  }

  appendChild(child) {
    child.parentNode = this;
    this.childNodes.push(child);
    return child;
  }

  removeChild(child) {
    const idx = this.childNodes.indexOf(child);
    if (idx >= 0) {
      this.childNodes.splice(idx, 1);
      child.parentNode = null;
    }
    return child;
  }

  setAttributeNS(nsUri, qname, value) {
    if (!this.attributes) this.attributes = [];
    const colon = qname.indexOf(':');
    const prefix = colon >= 0 ? qname.slice(0, colon) : null;
    const localName = colon >= 0 ? qname.slice(colon + 1) : qname;
    const existing = this.attributes.find((a) => a.name === qname);
    if (existing) {
      existing.value = String(value);
      existing.namespaceURI = nsUri || null;
      return;
    }
    this.attributes.push({
      name: qname,
      prefix,
      localName,
      namespaceURI: nsUri || null,
      value: String(value),
    });
  }
}

function textNode(data) {
  const node = new XmlNode(3);
  node.data = data;
  return node;
}

function parseAttributes(raw) {
  const attrs = [];
  const re = /([^\s=/>]+)\s*=\s*(?:"([^"]*)"|'([^']*)')/g;
  let m;
  while ((m = re.exec(raw))) {
    attrs.push({ name: m[1], value: decodeEntities(m[2] !== undefined ? m[2] : m[3]) });
  }
  return attrs;
}

export class MiniDOMParser {
  parseFromString(text) {
    const doc = new XmlNode(9);
    doc.documentElement = null;
    const src = String(text ?? '')
      .replace(/<\?[\s\S]*?\?>/g, '')
      .replace(/<!--[\s\S]*?-->/g, '');
    const stack = [doc];
    const scopes = [{ '': '', xml: 'http://www.w3.org/XML/1998/namespace' }];
    let i = 0;
    while (i < src.length) {
      const lt = src.indexOf('<', i);
      if (lt === -1) {
        const txt = src.slice(i);
        if (txt) stack[stack.length - 1].appendChild(textNode(decodeEntities(txt)));
        break;
      }
      if (lt > i) {
        const txt = src.slice(i, lt);
        if (txt) stack[stack.length - 1].appendChild(textNode(decodeEntities(txt)));
      }
      if (src.startsWith('<![CDATA[', lt)) {
        const end = src.indexOf(']]>', lt + 9);
        const txt = src.slice(lt + 9, end === -1 ? src.length : end);
        stack[stack.length - 1].appendChild(textNode(txt));
        i = end === -1 ? src.length : end + 3;
        continue;
      }
      const gt = src.indexOf('>', lt);
      if (gt === -1) break;
      let raw = src.slice(lt + 1, gt).trim();
      i = gt + 1;
      if (raw.startsWith('!')) continue;
      if (raw.startsWith('/')) {
        const closeName = raw.slice(1).trim();
        for (let k = stack.length - 1; k > 0; k--) {
          if (stack[k].nodeName === closeName || stack[k].localName === closeName.split(':').pop()) {
            stack.length = k;
            scopes.length = k;
            break;
          }
        }
        continue;
      }
      const selfClosing = raw.endsWith('/');
      if (selfClosing) raw = raw.slice(0, -1).trim();
      const m = /^([^\s/>]+)([\s\S]*)$/.exec(raw);
      if (!m) continue;
      const name = m[1];
      const attrList = parseAttributes(m[2] || '');
      const scope = { ...scopes[scopes.length - 1] };
      for (const a of attrList) {
        if (a.name === 'xmlns') scope[''] = a.value;
        else if (a.name.startsWith('xmlns:')) scope[a.name.slice(6)] = a.value;
      }
      const colon = name.indexOf(':');
      const prefix = colon >= 0 ? name.slice(0, colon) : null;
      const localName = colon >= 0 ? name.slice(colon + 1) : name;
      const el = new XmlNode(1);
      el.nodeName = name;
      el.prefix = prefix;
      el.localName = localName;
      el.namespaceURI = prefix ? (scope[prefix] ?? null) : (scope[''] || null);
      el.attributes = attrList.map((a) => {
        const c2 = a.name.indexOf(':');
        const aprefix = c2 >= 0 ? a.name.slice(0, c2) : null;
        const alocal = c2 >= 0 ? a.name.slice(c2 + 1) : a.name;
        const ans = aprefix === 'xmlns'
          ? 'http://www.w3.org/2000/xmlns/'
          : (aprefix ? (scope[aprefix] ?? null) : null);
        return { name: a.name, prefix: aprefix, localName: alocal, namespaceURI: ans, value: a.value };
      });
      stack[stack.length - 1].appendChild(el);
      if (stack.length === 1) doc.documentElement = el;
      if (!selfClosing) {
        stack.push(el);
        scopes.push(scope);
      }
    }
    if (!doc.documentElement) throw new Error('XML parse failed: empty document');
    return doc;
  }
}

function serializeNode(node) {
  if (!node) return '';
  if (node.nodeType === 3 || node.nodeType === 4) return escapeText(node.data ?? '');
  if (node.nodeType === 9) return serializeNode(node.documentElement);
  const attrs = (node.attributes || []).map((a) => ` ${a.name}="${escapeAttr(a.value)}"`).join('');
  const kids = (node.childNodes || []).map(serializeNode).join('');
  return `<${node.nodeName}${attrs}>${kids}</${node.nodeName}>`;
}

export class MiniXMLSerializer {
  serializeToString(node) {
    return serializeNode(node);
  }
}

if (typeof globalThis.DOMParser === 'undefined') globalThis.DOMParser = MiniDOMParser;
if (typeof globalThis.XMLSerializer === 'undefined') globalThis.XMLSerializer = MiniXMLSerializer;

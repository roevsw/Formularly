// Minimal browser globals for the embedded JavaScript runtime.
// QuickJS provides the language and JSON but none of the web APIs the maths
// modules use for text encoding, base64 and logging. The polyfills are
// installed before any other module is evaluated.
const g = globalThis;

if (typeof g.TextEncoder === 'undefined') {
  g.TextEncoder = class TextEncoder {
    get encoding() { return 'utf-8'; }
    encode(input = '') {
      const str = String(input);
      const out = [];
      for (let i = 0; i < str.length; i++) {
        let code = str.charCodeAt(i);
        if (code >= 0xd800 && code <= 0xdbff && i + 1 < str.length) {
          const next = str.charCodeAt(i + 1);
          if (next >= 0xdc00 && next <= 0xdfff) {
            code = 0x10000 + ((code - 0xd800) << 10) + (next - 0xdc00);
            i++;
          }
        }
        if (code < 0x80) out.push(code);
        else if (code < 0x800) out.push(0xc0 | (code >> 6), 0x80 | (code & 63));
        else if (code < 0x10000) out.push(0xe0 | (code >> 12), 0x80 | ((code >> 6) & 63), 0x80 | (code & 63));
        else out.push(0xf0 | (code >> 18), 0x80 | ((code >> 12) & 63), 0x80 | ((code >> 6) & 63), 0x80 | (code & 63));
      }
      return new Uint8Array(out);
    }
    encodeInto(input, destination) {
      const bytes = this.encode(input);
      const written = Math.min(destination.length, bytes.length);
      destination.set(bytes.subarray(0, written));
      return { read: String(input).length, written };
    }
  };
}

if (typeof g.TextDecoder === 'undefined') {
  g.TextDecoder = class TextDecoder {
    constructor(label = 'utf-8', options = {}) {
      this.encoding = String(label).toLowerCase();
      this.fatal = Boolean(options && options.fatal);
    }
    decode(input = new Uint8Array(0)) {
      let bytes;
      if (input instanceof Uint8Array) bytes = input;
      else if (input && input.buffer instanceof ArrayBuffer) bytes = new Uint8Array(input.buffer, input.byteOffset || 0, input.byteLength);
      else bytes = new Uint8Array(input || 0);
      let out = '';
      for (let i = 0; i < bytes.length;) {
        const b0 = bytes[i++];
        if (b0 < 0x80) { out += String.fromCharCode(b0); continue; }
        let cp;
        let need;
        if ((b0 & 0xe0) === 0xc0) { cp = b0 & 0x1f; need = 1; }
        else if ((b0 & 0xf0) === 0xe0) { cp = b0 & 0x0f; need = 2; }
        else if ((b0 & 0xf8) === 0xf0) { cp = b0 & 0x07; need = 3; }
        else { out += '\ufffd'; continue; }
        if (i + need > bytes.length) { out += '\ufffd'; break; }
        let ok = true;
        for (let k = 0; k < need; k++) {
          const b = bytes[i++];
          if ((b & 0xc0) !== 0x80) { ok = false; i--; break; }
          cp = (cp << 6) | (b & 0x3f);
        }
        if (!ok || cp > 0x10ffff || (cp >= 0xd800 && cp <= 0xdfff)) { out += '\ufffd'; continue; }
        out += String.fromCodePoint(cp);
      }
      return out;
    }
  };
}

const B64_ALPHABET = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/';
const B64_LOOKUP = (() => {
  const table = new Int16Array(128).fill(-1);
  for (let i = 0; i < B64_ALPHABET.length; i++) table[B64_ALPHABET.charCodeAt(i)] = i;
  return table;
})();

if (typeof g.atob === 'undefined') {
  g.atob = (input) => {
    const text = String(input).replace(/[\t\n\f\r ]+/g, '').replace(/=+$/, '');
    let out = '';
    let buffer = 0;
    let bits = 0;
    for (let i = 0; i < text.length; i++) {
      const code = text.charCodeAt(i);
      const value = code < 128 ? B64_LOOKUP[code] : -1;
      if (value < 0) throw new Error('Invalid character in base64 input');
      buffer = (buffer << 6) | value;
      bits += 6;
      if (bits >= 8) {
        bits -= 8;
        out += String.fromCharCode((buffer >> bits) & 0xff);
      }
    }
    return out;
  };
}

if (typeof g.btoa === 'undefined') {
  g.btoa = (input) => {
    const text = String(input);
    let out = '';
    for (let i = 0; i < text.length; i += 3) {
      const a = text.charCodeAt(i) & 0xff;
      const b = i + 1 < text.length ? text.charCodeAt(i + 1) & 0xff : 0;
      const c = i + 2 < text.length ? text.charCodeAt(i + 2) & 0xff : 0;
      const chunk = (a << 16) | (b << 8) | c;
      out += B64_ALPHABET[(chunk >> 18) & 63] + B64_ALPHABET[(chunk >> 12) & 63];
      out += i + 1 < text.length ? B64_ALPHABET[(chunk >> 6) & 63] : '=';
      out += i + 2 < text.length ? B64_ALPHABET[chunk & 63] : '=';
    }
    return out;
  };
}

if (typeof g.console === 'undefined') {
  const noop = () => {};
  g.console = { log: noop, info: noop, warn: noop, error: noop, debug: noop, trace: noop };
}

// Node.js host for the bundled Formularly maths engine.
//
// Reads newline-delimited JSON requests on stdin:
//   {"id": 1, "method": "renderEquation", "args": ["x^2", "{}"]}
// and writes one JSON response per line:
//   {"id": 1, "ok": true, "value": {...}}
//   {"id": 1, "ok": false, "error": {"name": "EngineError", "code": "...", "message": "..."}}
import fs from 'node:fs';
import readline from 'node:readline';

const bundlePath = process.env.FORMULARLY_ENGINE_BUNDLE;
if (!bundlePath) {
  process.stdout.write(JSON.stringify({ id: null, ok: false, error: { name: 'EngineError', code: 'engine/no-bundle', message: 'FORMULARLY_ENGINE_BUNDLE is not set' } }) + '\n');
  process.exit(2);
}

let engine;
try {
  const source = fs.readFileSync(bundlePath, 'utf8');
  new Function(source)();
  engine = globalThis.FormularlyEngine;
  if (!engine || typeof engine.invoke !== 'function') {
    throw new Error('engine bundle did not expose FormularlyEngine.invoke');
  }
} catch (err) {
  process.stdout.write(JSON.stringify({ id: null, ok: false, error: { name: String((err && err.name) || 'Error'), code: (err && err.code) || 'engine/load', message: String((err && err.message) || err) } }) + '\n');
  process.exit(1);
}

const input = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });
input.on('line', (line) => {
  if (!line.trim()) return;
  let request;
  try {
    request = JSON.parse(line);
  } catch (err) {
    process.stdout.write(JSON.stringify({ id: null, ok: false, error: { name: 'Error', code: 'protocol/parse', message: String((err && err.message) || err) } }) + '\n');
    return;
  }
  try {
    const args = Array.isArray(request.args) ? request.args : [];
    const envelope = JSON.parse(engine.invoke(String(request.method), JSON.stringify(args)));
    if (envelope && envelope.ok) {
      process.stdout.write(JSON.stringify({ id: request.id, ok: true, value: envelope.value }) + '\n');
    } else {
      process.stdout.write(JSON.stringify({ id: request.id, ok: false, error: (envelope && envelope.error) || { name: 'EngineError', code: 'engine/empty', message: 'engine returned no result' } }) + '\n');
    }
  } catch (err) {
    process.stdout.write(JSON.stringify({ id: request.id, ok: false, error: { name: String((err && err.name) || 'Error'), code: (err && err.code) || 'engine/exception', message: String((err && err.message) || err) } }) + '\n');
  }
});

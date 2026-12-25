// Runs collaboration CRDT actions through the browser module and prints JSON.
import fs from 'node:fs';
import {
  CollabDoc,
  stateFromAST,
  applyOps,
  materialize,
  mergeStates,
  canonicalJson,
} from '../app/js/core/collab.js';

const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const results = (input.cases || []).map((item) => {
  if (item.action === 'roundtrip') {
    const state = stateFromAST(item.doc, 'seed');
    return { doc: materialize(state), canonical: canonicalJson(materialize(state)) };
  }
  if (item.action === 'apply') {
    const state = stateFromAST(item.doc || { version: 1, type: 'math', style: 'display', children: [] });
    const base = item.state || state;
    const working = JSON.parse(JSON.stringify(base));
    applyOps(working, item.ops || []);
    return { doc: materialize(working), canonical: canonicalJson(materialize(working)) };
  }
  if (item.action === 'merge') {
    const merged = mergeStates(item.left, item.right);
    return { doc: materialize(merged), canonical: canonicalJson(materialize(merged)) };
  }
  if (item.action === 'local_edits') {
    const doc = new CollabDoc({ replica: item.replica, doc: item.doc });
    const ops = [];
    for (const target of item.targets || []) ops.push(...doc.applyLocal(target));
    return { ops, doc: doc.getDoc(), canonical: canonicalJson(doc.getDoc()) };
  }
  return { error: 'unknown action' };
});
process.stdout.write(JSON.stringify({ results }));

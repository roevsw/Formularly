/**
 * Mergeable collaboration state for Formularly.
 *
 * The document is a tree CRDT: each node has a stable id, child containers
 * record the left neighbour of every insertion together with a Lamport
 * timestamp, and concurrent insertions are ordered deterministically.  Small
 * JSON operations (insert, update, delete) can arrive in any order and merge
 * without discarding edits made in other parts of the equation.
 *
 * Presence cursors and room permissions are carried by the same protocol.
 */

export const PROTOCOL_VERSION = 2;
export const ROLE_OWNER = 'owner';
export const ROLE_EDITOR = 'editor';
export const ROLE_VIEWER = 'viewer';
export const ROLES = [ROLE_OWNER, ROLE_EDITOR, ROLE_VIEWER];
export const PRESENCE_TTL = 45;

const SLOT_NODE_TYPES = new Set(['template', 'accent', 'overunder', 'fence', 'arrow', 'box', 'strike']);
const PEER_COLORS = ['#2563eb', '#dc2626', '#059669', '#d97706', '#7c3aed', '#0891b2', '#be185d', '#4d7c0f'];

const clone = (value) => {
  if (value === null || typeof value !== 'object') return value;
  if (Array.isArray(value)) return value.map(clone);
  const out = {};
  for (const key of Object.keys(value)) out[key] = clone(value[key]);
  return out;
};

export function canonicalJson(value) {
  if (value === null || value === undefined) return 'null';
  if (value === true) return 'true';
  if (value === false) return 'false';
  if (typeof value === 'number') {
    if (Number.isInteger(value)) return String(value);
    return JSON.stringify(value);
  }
  if (typeof value === 'string') return JSON.stringify(value);
  if (Array.isArray(value)) return '[' + value.map(canonicalJson).join(',') + ']';
  if (typeof value === 'object') {
    const keys = Object.keys(value).filter((key) => value[key] !== undefined).sort();
    return '{' + keys.map((key) => JSON.stringify(key) + ':' + canonicalJson(value[key])).join(',') + '}';
  }
  return JSON.stringify(String(value));
}

export function docHash(doc) {
  const text = canonicalJson(doc);
  const bytes = typeof TextEncoder !== 'undefined' ? new TextEncoder().encode(text) : Uint8Array.from([...text].map((ch) => ch.codePointAt(0) & 0xff));
  let value = 5381;
  for (const byte of bytes) value = (Math.imul(value, 33) + byte) >>> 0;
  return value.toString(16).padStart(8, '0');
}

export function extractNode(node) {
  const source = node && typeof node === 'object' && !Array.isArray(node)
    ? node
    : { type: 'char', value: String(node ?? '') };
  const nodeType = String(source.type || 'char');
  const payload = {};
  for (const key of Object.keys(source)) {
    if (key === 'children' || key === 'slots' || key === 'rows' || key === 'lines') continue;
    if (key.startsWith('$')) continue;
    payload[key] = clone(source[key]);
  }
  payload.type = nodeType;
  const entries = [];
  if (nodeType === 'math' || nodeType === 'row') {
    entries.push(['children', Array.isArray(source.children) ? source.children : []]);
  } else if (SLOT_NODE_TYPES.has(nodeType)) {
    const slots = Array.isArray(source.slots) ? source.slots : [];
    payload.$slots = slots.length;
    slots.forEach((slot, index) => entries.push([`slots/${index}`, Array.isArray(slot) ? slot : []]));
  } else if (nodeType === 'matrix') {
    const rows = Array.isArray(source.rows) ? source.rows : [];
    const counts = [];
    rows.forEach((row, rowIndex) => {
      const cells = Array.isArray(row) ? row : (Array.isArray(row?.cells) ? row.cells : []);
      counts.push(cells.length);
      cells.forEach((cell, colIndex) => entries.push([`rows/${rowIndex}/cells/${colIndex}`, Array.isArray(cell) ? cell : []]));
    });
    payload.$rows = counts;
  } else if (nodeType === 'pile') {
    const rows = Array.isArray(source.rows) ? source.rows : [];
    const counts = [];
    rows.forEach((row, rowIndex) => {
      const cells = Array.isArray(row) ? row : [];
      counts.push(cells.length);
      entries.push([`rows/${rowIndex}`, cells]);
    });
    payload.$rows = counts;
  } else if (nodeType === 'lines') {
    const lines = Array.isArray(source.lines) ? source.lines : [];
    const counts = [];
    lines.forEach((line, lineIndex) => {
      const cells = Array.isArray(line) ? line : [];
      counts.push(cells.length);
      entries.push([`lines/${lineIndex}`, cells]);
    });
    payload.$rows = counts;
  }
  return { payload, entries };
}

export function schemaKeys(payload) {
  const nodeType = payload?.type;
  if (nodeType === 'math' || nodeType === 'row') return ['children'];
  if (SLOT_NODE_TYPES.has(nodeType)) {
    const count = Math.max(0, Number(payload.$slots) || 0);
    return Array.from({ length: count }, (_, index) => `slots/${index}`);
  }
  if (nodeType === 'matrix') {
    const keys = [];
    const rows = Array.isArray(payload.$rows) ? payload.$rows : [];
    rows.forEach((count, rowIndex) => {
      const total = Math.max(0, Number(count) || 0);
      for (let colIndex = 0; colIndex < total; colIndex += 1) keys.push(`rows/${rowIndex}/cells/${colIndex}`);
    });
    return keys;
  }
  if (nodeType === 'pile') {
    const rows = Array.isArray(payload.$rows) ? payload.$rows : [];
    return rows.map((_, rowIndex) => `rows/${rowIndex}`);
  }
  if (nodeType === 'lines') {
    const lines = Array.isArray(payload.$rows) ? payload.$rows : [];
    return lines.map((_, lineIndex) => `lines/${lineIndex}`);
  }
  return [];
}

export function childrenForKey(node, localKey) {
  if (!node || typeof node !== 'object') return [];
  if (localKey === 'children') return Array.isArray(node.children) ? node.children : [];
  if (localKey.startsWith('slots/')) {
    const index = Number(localKey.slice(6));
    const slot = Array.isArray(node.slots) ? node.slots[index] : null;
    return Array.isArray(slot) ? slot : [];
  }
  if (localKey.startsWith('rows/')) {
    const parts = localKey.split('/');
    const rowIndex = Number(parts[1]);
    const rows = Array.isArray(node.rows) ? node.rows : [];
    if (!Number.isInteger(rowIndex) || rowIndex < 0 || rowIndex >= rows.length) return [];
    const row = rows[rowIndex];
    if (parts.length === 2) return Array.isArray(row) ? row : [];
    if (parts.length === 4 && parts[2] === 'cells') {
      const colIndex = Number(parts[3]);
      const cells = Array.isArray(row?.cells) ? row.cells : [];
      const cell = cells[colIndex];
      return Array.isArray(cell) ? cell : [];
    }
  }
  if (localKey.startsWith('lines/')) {
    const parts = localKey.split('/');
    const lineIndex = Number(parts[1]);
    const lines = Array.isArray(node.lines) ? node.lines : [];
    if (!Number.isInteger(lineIndex) || lineIndex < 0 || lineIndex >= lines.length) return [];
    return Array.isArray(lines[lineIndex]) ? lines[lineIndex] : [];
  }
  return [];
}

export function normalizeRoot(doc) {
  if (Array.isArray(doc)) return { version: 1, type: 'math', style: 'display', children: clone(doc) };
  if (doc && typeof doc === 'object') {
    if (doc.type === 'math') {
      const out = {
        version: 1,
        type: 'math',
        style: doc.style === 'inline' ? 'inline' : 'display',
        children: Array.isArray(doc.children) ? clone(doc.children) : [],
      };
      if (doc.metadata && typeof doc.metadata === 'object') out.metadata = clone(doc.metadata);
      return out;
    }
    if (doc.type === 'row' && Array.isArray(doc.children)) {
      return { version: 1, type: 'math', style: 'display', children: clone(doc.children) };
    }
    return { version: 1, type: 'math', style: 'display', children: [clone(doc)] };
  }
  return { version: 1, type: 'math', style: 'display', children: [] };
}

export function emptyState() {
  return {
    v: 1,
    clock: 0,
    nodes: {
      $root: {
        p: { version: 1, type: 'math', style: 'display' },
        v: [0, '', '$root'],
      },
    },
    containers: { '$root#children': {} },
    deleted: [],
  };
}

function versionKey(version) {
  if (!Array.isArray(version) || version.length < 3) return [0, '', ''];
  return [Number(version[0]) || 0, String(version[1] ?? ''), String(version[2] ?? '')];
}

function compareVersion(left, right) {
  const a = versionKey(left);
  const b = versionKey(right);
  if (a[0] !== b[0]) return a[0] - b[0];
  if (a[1] !== b[1]) return a[1] < b[1] ? -1 : 1;
  if (a[2] !== b[2]) return a[2] < b[2] ? -1 : 1;
  return 0;
}

export function stateFromAST(doc, replica = 'seed') {
  const root = normalizeRoot(doc);
  const state = emptyState();
  const rep = String(replica || 'seed');
  const prefix = `seed${docHash(root)}`;
  const rootInfo = extractNode(root);
  state.nodes.$root = { p: rootInfo.payload, v: [0, rep, '$root'] };
  state.containers = { '$root#children': {} };
  let counter = 0;

  const addNode = (node, container, left) => {
    counter += 1;
    const nodeId = `${prefix}:${counter}`;
    const { payload, entries } = extractNode(node);
    state.nodes[nodeId] = { p: payload, v: [0, rep, nodeId] };
    state.containers[container] = state.containers[container] || {};
    state.containers[container][nodeId] = { left, ts: 0, r: rep };
    for (const [localKey, children] of entries) {
      const childContainer = `${nodeId}#${localKey}`;
      state.containers[childContainer] = state.containers[childContainer] || {};
      let previous = null;
      for (const child of children) previous = addNode(child, childContainer, previous);
    }
    return nodeId;
  };

  let previous = null;
  for (const child of childrenForKey(root, 'children')) previous = addNode(child, '$root#children', previous);
  return state;
}

export function orderedIds(state, container) {
  const elements = state?.containers?.[container] || {};
  const ids = Object.keys(elements);
  if (!ids.length) return [];
  const deleted = new Set(state.deleted || []);
  const nodes = state.nodes || {};
  const children = new Map();
  for (const elementId of ids) {
    const meta = elements[elementId] || {};
    let left = meta.left;
    if (left === null || left === undefined || !Object.prototype.hasOwnProperty.call(elements, left)) left = null;
    if (!children.has(left)) children.set(left, []);
    children.get(left).push(elementId);
  }
  for (const siblings of children.values()) {
    siblings.sort((a, b) => {
      const ma = elements[a] || {};
      const mb = elements[b] || {};
      const ta = Number(ma.ts) || 0;
      const tb = Number(mb.ts) || 0;
      if (ta !== tb) return tb - ta;
      const ra = String(ma.r ?? '');
      const rb = String(mb.r ?? '');
      if (ra !== rb) return ra < rb ? 1 : -1;
      return a < b ? 1 : a > b ? -1 : 0;
    });
  }
  const ordered = [];
  const seen = new Set();
  const visit = (elementId) => {
    if (seen.has(elementId)) return;
    seen.add(elementId);
    if (!deleted.has(elementId) && Object.prototype.hasOwnProperty.call(nodes, elementId)) ordered.push(elementId);
    for (const child of children.get(elementId) || []) visit(child);
  };
  for (const elementId of children.get(null) || []) visit(elementId);
  return ordered;
}

function materializeNode(state, nodeId) {
  const record = state?.nodes?.[nodeId];
  if (!record || typeof record !== 'object') return null;
  const payload = record.p || {};
  const out = {};
  for (const key of Object.keys(payload)) {
    if (key.startsWith('$')) continue;
    out[key] = clone(payload[key]);
  }
  const nodeType = out.type || payload.type;
  if (nodeType === 'math' || nodeType === 'row') {
    out.children = orderedIds(state, `${nodeId}#children`)
      .map((childId) => materializeNode(state, childId))
      .filter((child) => child !== null);
  } else if (SLOT_NODE_TYPES.has(nodeType)) {
    const slotCount = Math.max(0, Number(payload.$slots) || 0);
    out.slots = [];
    for (let index = 0; index < slotCount; index += 1) {
      out.slots.push(orderedIds(state, `${nodeId}#slots/${index}`)
        .map((childId) => materializeNode(state, childId))
        .filter((child) => child !== null));
    }
  } else if (nodeType === 'matrix') {
    const rows = [];
    const counts = Array.isArray(payload.$rows) ? payload.$rows : [];
    counts.forEach((count, rowIndex) => {
      const total = Math.max(0, Number(count) || 0);
      const cells = [];
      for (let colIndex = 0; colIndex < total; colIndex += 1) {
        cells.push(orderedIds(state, `${nodeId}#rows/${rowIndex}/cells/${colIndex}`)
          .map((childId) => materializeNode(state, childId))
          .filter((child) => child !== null));
      }
      rows.push({ cells });
    });
    out.rows = rows;
  } else if (nodeType === 'pile') {
    const rows = [];
    const counts = Array.isArray(payload.$rows) ? payload.$rows : [];
    counts.forEach((_, rowIndex) => {
      rows.push(orderedIds(state, `${nodeId}#rows/${rowIndex}`)
        .map((childId) => materializeNode(state, childId))
        .filter((child) => child !== null));
    });
    out.rows = rows;
  } else if (nodeType === 'lines') {
    const lines = [];
    const counts = Array.isArray(payload.$rows) ? payload.$rows : [];
    counts.forEach((_, lineIndex) => {
      lines.push(orderedIds(state, `${nodeId}#lines/${lineIndex}`)
        .map((childId) => materializeNode(state, childId))
        .filter((child) => child !== null));
    });
    out.lines = lines;
  }
  return out;
}

export function materialize(state) {
  return materializeNode(state, '$root') || normalizeRoot([]);
}

function registerTree(state, tree, container, left, stamp, replica) {
  const nodeId = tree?.id;
  if (typeof nodeId !== 'string' || !nodeId) return;
  state.nodes = state.nodes || {};
  const deleted = new Set(state.deleted || []);
  if (Object.prototype.hasOwnProperty.call(state.nodes, nodeId) || deleted.has(nodeId)) return;
  state.nodes[nodeId] = {
    p: tree.p && typeof tree.p === 'object' ? clone(tree.p) : { type: 'char', value: '?' },
    v: [stamp, replica, nodeId],
  };
  state.containers = state.containers || {};
  state.containers[container] = state.containers[container] || {};
  state.containers[container][nodeId] = { left: left ?? null, ts: stamp, r: replica };
  if (tree.ch && typeof tree.ch === 'object') {
    for (const localKey of Object.keys(tree.ch).sort()) {
      const childList = tree.ch[localKey];
      if (!Array.isArray(childList)) continue;
      const childContainer = `${nodeId}#${localKey}`;
      state.containers[childContainer] = state.containers[childContainer] || {};
      let previous = null;
      for (const child of childList) {
        if (!child || typeof child !== 'object') continue;
        registerTree(state, child, childContainer, previous, stamp, replica);
        const childId = child.id;
        if (typeof childId === 'string' && state.containers[childContainer][childId]) previous = childId;
        else if (typeof childId === 'string') previous = childId;
      }
    }
  }
}

export function applyOp(state, op) {
  if (!op || typeof op !== 'object') return false;
  const opType = op.op;
  if (typeof op.id !== 'string' || typeof op.r !== 'string') return false;
  const stamp = Number(op.ts);
  if (!Number.isFinite(stamp)) return false;
  if (stamp > (Number(state.clock) || 0)) state.clock = stamp;

  if (opType === 'insert') {
    const tree = op.tree;
    const container = op.c;
    if (!tree || typeof tree !== 'object' || typeof container !== 'string') return false;
    if (typeof tree.id !== 'string' || !tree.id) return false;
    state.nodes = state.nodes || {};
    const deleted = new Set(state.deleted || []);
    if (Object.prototype.hasOwnProperty.call(state.nodes, tree.id) || deleted.has(tree.id)) return false;
    registerTree(state, tree, container, op.left ?? null, stamp, op.r);
    return Object.prototype.hasOwnProperty.call(state.nodes || {}, tree.id);
  }
  if (opType === 'update') {
    const nodeId = op.node;
    const payload = op.p;
    if (typeof nodeId !== 'string' || !payload || typeof payload !== 'object') return false;
    const record = state.nodes?.[nodeId];
    if (!record || typeof record !== 'object') return false;
    if (nodeId !== '$root' && (state.deleted || []).includes(nodeId)) return false;
    const version = [stamp, op.r, op.id];
    if (compareVersion(version, record.v) <= 0) return false;
    if (canonicalJson(schemaKeys(record.p || {})) !== canonicalJson(schemaKeys(payload))) return false;
    state.nodes[nodeId] = { p: clone(payload), v: version };
    return true;
  }
  if (opType === 'delete') {
    const nodeId = op.node;
    if (typeof nodeId !== 'string' || !nodeId || nodeId === '$root') return false;
    const deleted = new Set(state.deleted || []);
    if (deleted.has(nodeId)) return false;
    deleted.add(nodeId);
    state.deleted = [...deleted].sort();
    return true;
  }
  return false;
}

export function applyOps(state, ops) {
  const applied = [];
  for (const op of ops || []) {
    if (applyOp(state, op)) applied.push(op);
    else if (op && typeof op === 'object') {
      const stamp = Number(op.ts);
      if (Number.isFinite(stamp) && stamp > (Number(state.clock) || 0)) state.clock = stamp;
    }
  }
  return applied;
}

export function mergeStates(left, right) {
  const result = clone(left || emptyState());
  const other = clone(right || emptyState());
  result.v = result.v || 1;
  result.clock = Math.max(Number(result.clock) || 0, Number(other.clock) || 0);
  result.nodes = result.nodes || {};
  for (const [nodeId, record] of Object.entries(other.nodes || {})) {
    if (!record || typeof record !== 'object') continue;
    const current = result.nodes[nodeId];
    if (!current || typeof current !== 'object') { result.nodes[nodeId] = record; continue; }
    const order = compareVersion(record.v, current.v);
    if (order > 0) result.nodes[nodeId] = record;
    else if (order === 0 && canonicalJson(record) !== canonicalJson(current)
      && canonicalJson(record) > canonicalJson(current)) result.nodes[nodeId] = record;
  }
  result.containers = result.containers || {};
  for (const [containerKey, elements] of Object.entries(other.containers || {})) {
    if (!elements || typeof elements !== 'object') continue;
    result.containers[containerKey] = result.containers[containerKey] || {};
    const target = result.containers[containerKey];
    for (const [elementId, meta] of Object.entries(elements)) {
      if (!(elementId in target)) target[elementId] = meta;
      else if (canonicalJson(meta) !== canonicalJson(target[elementId])
        && canonicalJson(meta) < canonicalJson(target[elementId])) target[elementId] = meta;
    }
  }
  result.deleted = [...new Set([...(result.deleted || []), ...(other.deleted || [])])].sort();
  return result;
}

export class CollabDoc {
  constructor(options = {}) {
    const opts = typeof options === 'string' ? { replica: options } : options;
    this.replica = String(opts.replica || 'local');
    this.clock = 0;
    this.seq = 0;
    this._collected = null;
    if (opts.state) {
      this.state = clone(opts.state);
      this.clock = Number(this.state.clock) || 0;
    } else if (opts.doc !== undefined && opts.doc !== null) {
      this.state = stateFromAST(opts.doc, this.replica);
    } else {
      this.state = emptyState();
    }
  }

  getDoc() { return materialize(this.state); }

  exportState() { return clone(this.state); }

  replaceState(state) {
    if (!state || typeof state !== 'object') return;
    this.state = clone(state);
    this.clock = Math.max(this.clock, Number(this.state.clock) || 0);
  }

  replaceFromDoc(doc) {
    this.state = stateFromAST(doc, this.replica);
    this.clock = Math.max(this.clock, Number(this.state.clock) || 0);
  }

  mergeState(state) {
    this.state = mergeStates(this.state, state);
    this.clock = Math.max(this.clock, Number(this.state.clock) || 0);
  }

  applyOps(ops) {
    const applied = applyOps(this.state, ops);
    this.clock = Math.max(this.clock, Number(this.state.clock) || 0);
    return applied;
  }

  _nextStamp() {
    this.clock = Math.max(this.clock, Number(this.state.clock) || 0) + 1;
    return this.clock;
  }

  _nextId(stamp) {
    this.seq += 1;
    return `${stamp}:${this.replica}:${this.seq}`;
  }

  _emit(op) {
    applyOp(this.state, op);
    this.clock = Math.max(this.clock, Number(op.ts) || 0);
    if (this._collected) this._collected.push(op);
  }

  _buildTree(node, opId) {
    const counter = { n: 0 };
    const build = (astNode, nodeId) => {
      const { payload, entries } = extractNode(astNode);
      const children = {};
      for (const [localKey, childNodes] of entries) {
        if (!childNodes.length) continue;
        children[localKey] = childNodes.map((child) => {
          counter.n += 1;
          const childId = `${opId}.${counter.n}`;
          return build(child, childId);
        });
      }
      const tree = { id: nodeId, p: payload };
      if (Object.keys(children).length) tree.ch = children;
      return tree;
    };
    return build(node, opId);
  }

  _insertOp(container, left, node) {
    const stamp = this._nextStamp();
    const opId = this._nextId(stamp);
    const op = { op: 'insert', id: opId, r: this.replica, ts: stamp, c: container, left: left ?? null, tree: this._buildTree(node, opId) };
    this._emit(op);
    return op;
  }

  _updateOp(nodeId, payload) {
    const stamp = this._nextStamp();
    const op = { op: 'update', id: this._nextId(stamp), r: this.replica, ts: stamp, node: nodeId, p: payload };
    this._emit(op);
    return op;
  }

  _deleteOp(nodeId) {
    const stamp = this._nextStamp();
    const op = { op: 'delete', id: this._nextId(stamp), r: this.replica, ts: stamp, node: nodeId };
    this._emit(op);
    return op;
  }

  _diffContainer(container, oldIds, oldChildren, newChildren) {
    const oldLen = oldChildren.length;
    const newLen = newChildren.length;
    if (oldLen === newLen) {
      for (let index = 0; index < oldLen; index += 1) {
        if (canonicalJson(oldChildren[index]) === canonicalJson(newChildren[index])) continue;
        const parentLeft = index > 0 && index - 1 < oldIds.length ? oldIds[index - 1] : null;
        if (index < oldIds.length) this._diffNode(oldIds[index], oldChildren[index], newChildren[index], container, parentLeft);
        else this._insertOp(container, parentLeft, newChildren[index]);
      }
      return;
    }
    const limit = Math.min(oldLen, newLen);
    let prefix = 0;
    while (prefix < limit && canonicalJson(oldChildren[prefix]) === canonicalJson(newChildren[prefix])) prefix += 1;
    let suffix = 0;
    while (suffix < (limit - prefix)
      && canonicalJson(oldChildren[oldLen - 1 - suffix]) === canonicalJson(newChildren[newLen - 1 - suffix])) suffix += 1;
    for (let index = prefix; index < oldLen - suffix; index += 1) {
      if (index < oldIds.length && oldIds[index] !== '$root') this._deleteOp(oldIds[index]);
    }
    let left = prefix > 0 && prefix - 1 < oldIds.length ? oldIds[prefix - 1] : null;
    for (let index = prefix; index < newLen - suffix; index += 1) {
      const op = this._insertOp(container, left, newChildren[index]);
      left = op.id;
    }
    for (let index = 0; index < prefix; index += 1) {
      this._diffNode(oldIds[index], oldChildren[index], newChildren[index], container, index > 0 ? oldIds[index - 1] : null);
    }
    for (let offset = 0; offset < suffix; offset += 1) {
      const oldIndex = oldLen - suffix + offset;
      const newIndex = newLen - suffix + offset;
      if (oldIndex < oldIds.length) {
        this._diffNode(oldIds[oldIndex], oldChildren[oldIndex], newChildren[newIndex], container, oldIndex > 0 ? oldIds[oldIndex - 1] : null);
      }
    }
  }

  _diffNode(nodeId, oldNode, newNode, parentContainer = null, leftId = null) {
    if (canonicalJson(oldNode) === canonicalJson(newNode)) return;
    const { payload: oldPayload } = extractNode(oldNode);
    const { payload: newPayload } = extractNode(newNode);
    const oldSchema = schemaKeys(oldPayload);
    const newSchema = schemaKeys(newPayload);
    if (canonicalJson(oldSchema) === canonicalJson(newSchema) && nodeId !== '$root') {
      if (canonicalJson(oldPayload) !== canonicalJson(newPayload)) this._updateOp(nodeId, newPayload);
      for (const localKey of newSchema) {
        const childContainer = `${nodeId}#${localKey}`;
        const oldIds = orderedIds(this.state, childContainer);
        const oldChildren = childrenForKey(oldNode, localKey);
        const newChildren = childrenForKey(newNode, localKey);
        if (oldIds.length !== oldChildren.length) {
          for (const elementId of oldIds) this._deleteOp(elementId);
          let left = null;
          for (const child of newChildren) left = this._insertOp(childContainer, left, child).id;
          continue;
        }
        this._diffContainer(childContainer, oldIds, oldChildren, newChildren);
      }
      return;
    }
    if (nodeId === '$root') {
      if (canonicalJson(oldPayload) !== canonicalJson(newPayload)) this._updateOp('$root', newPayload);
      const oldIds = orderedIds(this.state, '$root#children');
      const oldChildren = childrenForKey(oldNode, 'children');
      const newChildren = childrenForKey(newNode, 'children');
      if (oldIds.length === oldChildren.length) this._diffContainer('$root#children', oldIds, oldChildren, newChildren);
      return;
    }
    if (!parentContainer) return;
    this._deleteOp(nodeId);
    this._insertOp(parentContainer, leftId, newNode);
  }

  applyLocal(newDoc) {
    const target = normalizeRoot(newDoc);
    const oldDoc = materialize(this.state);
    this._collected = [];
    let ops = [];
    try {
      this._diffNode('$root', oldDoc, target, null, null);
      ops = this._collected;
    } finally {
      this._collected = null;
    }
    return ops;
  }
}

// ---------------------------------------------------------------------------
// Presence and permissions helpers
// ---------------------------------------------------------------------------

export function presenceColor(replica) {
  const total = [...String(replica || '')].reduce((sum, ch) => sum + ch.codePointAt(0), 0);
  return PEER_COLORS[total % PEER_COLORS.length];
}

export function sanitizeCursor(cursor) {
  if (!cursor || typeof cursor !== 'object' || Array.isArray(cursor)) return null;
  const steps = [];
  if (Array.isArray(cursor.steps)) {
    for (const item of cursor.steps.slice(0, 32)) {
      if (!item || typeof item !== 'object') continue;
      const step = {};
      for (const key of ['nodeIndex', 'slot', 'row', 'col']) {
        const value = item[key];
        if (typeof value === 'number' && Number.isFinite(value)) step[key] = Math.trunc(value);
      }
      steps.push(step);
    }
  }
  const offset = typeof cursor.offset === 'number' && Number.isFinite(cursor.offset) ? Math.trunc(cursor.offset) : 0;
  return { steps, offset: Math.max(0, offset) };
}

export function normalizePresence(payload, now = Date.now() / 1000, role = null) {
  const replica = String(payload?.replica || '').trim();
  let name = String(payload?.name || 'Guest').trim().slice(0, 40) || 'Guest';
  let color = String(payload?.color || '').trim().slice(0, 20);
  if (!color.startsWith('#')) color = presenceColor(replica);
  const entry = {
    replica,
    name,
    color,
    cursor: sanitizeCursor(payload?.cursor),
    updated: Number(now),
  };
  if (ROLES.includes(role)) entry.role = role;
  return entry;
}

export function canEditRole(role) { return role === ROLE_OWNER || role === ROLE_EDITOR; }
export function canReadRole(role) { return ROLES.includes(role); }

export function publicPermissions(permissions) {
  const roles = permissions?.roles || {};
  return {
    mode: permissions?.mode || 'open',
    locked: permissions?.mode === 'restricted',
    allowGuests: !!permissions?.allowGuests,
    roleCount: Object.keys(roles).length,
    hasOwner: !!(permissions?.owner || Object.keys(roles).length),
  };
}

export function makeReplicaId(prefix = 'u') {
  try {
    if (globalThis.crypto?.randomUUID) return `${prefix}-${globalThis.crypto.randomUUID().slice(0, 8)}`;
  } catch { /* randomUUID can be unavailable on plain HTTP */ }
  return `${prefix}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
}

// ---------------------------------------------------------------------------
// Session: keeps a local CollabDoc in sync with a room transport
// ---------------------------------------------------------------------------

export class CollabSession {
  constructor(options = {}) {
    this.room = String(options.room || '');
    this.replica = String(options.replica || makeReplicaId());
    this.name = String(options.name || 'Guest');
    this.color = options.color || presenceColor(this.replica);
    this.token = options.token || null;
    this.transport = options.transport;
    this.onDoc = options.onDoc || (() => {});
    this.onPresence = options.onPresence || (() => {});
    this.onStatus = options.onStatus || (() => {});
    this.onPermissions = options.onPermissions || (() => {});
    this.getLocalDoc = options.getLocalDoc || null;
    this.doc = options.collabDoc || new CollabDoc({ replica: this.replica, doc: options.doc, state: options.state });
    this.role = 'editor';
    this.permissions = { mode: 'open' };
    this.peers = new Map();
    this.version = 0;
    this.pendingOps = [];
    this.connected = false;
    this._unsubscribe = null;
    this._presenceTimer = null;
    this._presenceDebounce = null;
    this._publishing = false;
    this._presenceCursor = null;
  }

  get canEdit() { return canEditRole(this.role); }

  _setPresence(list) {
    this.peers.clear();
    for (const entry of list || []) {
      if (entry && entry.replica && entry.replica !== this.replica) this.peers.set(entry.replica, entry);
    }
    this.onPresence([...this.peers.values()]);
  }

  _syncTransportState() {
    try { this.transport?.updateState?.(this.doc.exportState(), this.version); } catch { /* optional */ }
  }

  _captureLocal() {
    if (!this.connected || !this.canEdit || typeof this.getLocalDoc !== 'function') return [];
    let current = null;
    try { current = this.getLocalDoc(); } catch { current = null; }
    if (!current) return [];
    const ops = this.doc.applyLocal(current);
    if (ops.length) this.publishOps(ops);
    return ops;
  }

  async connect() {
    if (!this.transport) throw new Error('A collaboration transport is required');
    this.onStatus({ state: 'connecting', room: this.room });
    let res;
    try {
      res = await this.transport.join({
        room: this.room,
        replica: this.replica,
        name: this.name,
        color: this.color,
        token: this.token,
        doc: this.doc.getDoc(),
        state: this.doc.exportState(),
      });
    } catch (error) {
      this.onStatus({ state: 'error', room: this.room, error: String(error?.message || error) });
      return { ok: false, error: String(error?.message || error) };
    }
    if (!res || res.ok === false) {
      this.role = 'none';
      this.onStatus({ state: 'denied', room: this.room, error: res?.error || 'Room access denied' });
      return res || { ok: false };
    }
    this.role = res.role || ROLE_EDITOR;
    if (res.token) this.token = res.token;
    this.permissions = res.permissions || { mode: 'open' };
    this.version = Number(res.version) || 0;
    if (res.snapshot && typeof res.snapshot === 'object' && res.snapshot.nodes) {
      this.doc.replaceState(res.snapshot);
      this._syncTransportState();
    }
    this._setPresence(res.presence || []);
    this._unsubscribe = this.transport.subscribe({ room: this.room, replica: this.replica, token: this.token }, (event) => this._onEvent(event));
    this.connected = true;
    this.onDoc(this.doc.getDoc());
    this.onPermissions(this.permissions);
    this.onStatus({ state: 'connected', room: this.room, role: this.role, peers: this.peers.size, version: this.version });
    this._presenceTimer = setInterval(() => { this.sendPresence(); }, 10000);
    if (typeof this._presenceTimer?.unref === 'function') this._presenceTimer.unref();
    await this.sendPresence();
    return res;
  }

  updateLocalDoc(newDoc) {
    if (!this.connected) return [];
    if (!this.canEdit) {
      this.onStatus({ state: 'readonly', room: this.room, role: this.role });
      return [];
    }
    const ops = this.doc.applyLocal(newDoc);
    if (ops.length) {
      this._syncTransportState();
      this.publishOps(ops);
    }
    return ops;
  }

  publishOps(ops) {
    if (!ops || !ops.length) return Promise.resolve(null);
    this.pendingOps.push(...ops);
    return this._flush();
  }

  async _flush() {
    if (this._publishing || !this.pendingOps.length) return null;
    if (!this.canEdit) { this.pendingOps.length = 0; return null; }
    this._publishing = true;
    const batch = this.pendingOps.slice(0, 200);
    let result = null;
    try {
      const res = await this.transport.publishOps({
        room: this.room, replica: this.replica, token: this.token, ops: batch,
      });
      result = res;
      if (res && res.ok !== false) {
        this.pendingOps.splice(0, batch.length);
        if (res.version) this.version = Math.max(this.version, Number(res.version) || 0);
        if (res.role) this.role = res.role;
        this._syncTransportState();
      } else if (res) {
        this.onStatus({ state: 'error', room: this.room, error: res.error || 'Publish rejected' });
        this.pendingOps.length = 0;
        if (res.status === 403 || res.code === 'read_only' || res.code === 'access_denied') this.role = ROLE_VIEWER;
      }
    } catch (error) {
      this.onStatus({ state: 'offline', room: this.room, error: String(error?.message || error) });
    } finally {
      this._publishing = false;
      if (this.pendingOps.length && this.canEdit) {
        const timer = setTimeout(() => { this._flush(); }, 500);
        if (typeof timer?.unref === 'function') timer.unref();
      }
    }
    return result;
  }

  _onEvent(event) {
    if (!event || typeof event !== 'object') return;
    if (event.type === 'ops' || event.type === 'snapshot' || (event.type === 'state' && event.doc)) {
      this._captureLocal();
    }
    if (event.type === 'ops') {
      if (event.sender === this.replica) return;
      this.doc.applyOps(event.ops || []);
      if (event.version) this.version = Math.max(this.version, Number(event.version) || 0);
      this._syncTransportState();
      this.onDoc(this.doc.getDoc());
      return;
    }
    if (event.type === 'snapshot') {
      if (!event.state || typeof event.state !== 'object') return;
      if (event.merge) this.doc.mergeState(event.state);
      else this.doc.replaceState(event.state);
      if (event.version) this.version = Math.max(this.version, Number(event.version) || 0);
      if (event.permissions) {
        this.permissions = event.permissions;
        this.onPermissions(this.permissions);
      }
      if (Array.isArray(event.presence)) this._setPresence(event.presence);
      this._syncTransportState();
      this.onDoc(this.doc.getDoc());
      return;
    }
    if (event.type === 'state' && event.doc) {
      this.doc.replaceFromDoc(event.doc);
      if (event.version) this.version = Math.max(this.version, Number(event.version) || 0);
      this._syncTransportState();
      this.onDoc(this.doc.getDoc());
      return;
    }
    if (event.type === 'presence') {
      if (Array.isArray(event.presence)) this._setPresence(event.presence);
      return;
    }
    if (event.type === 'permissions') {
      if (event.permissions) {
        this.permissions = event.permissions;
        this.onPermissions(this.permissions);
      }
      if (event.role && ROLES.includes(event.role)) {
        this.role = event.role;
        this.onStatus({ state: 'connected', room: this.room, role: this.role, peers: this.peers.size });
      }
    }
  }

  updatePresenceCursor(cursor) {
    if (!this.connected) return;
    this._presenceCursor = sanitizeCursor(cursor);
    if (this._presenceDebounce) clearTimeout(this._presenceDebounce);
    this._presenceDebounce = setTimeout(() => { this.sendPresence(); }, 120);
    if (typeof this._presenceDebounce?.unref === 'function') this._presenceDebounce.unref();
  }

  async sendPresence() {
    if (!this.connected) return null;
    const payload = {
      replica: this.replica,
      name: this.name,
      color: this.color,
      cursor: this._presenceCursor,
    };
    try {
      const res = await this.transport.sendPresence?.({ room: this.room, replica: this.replica, token: this.token, presence: payload });
      if (res && Array.isArray(res.presence)) this._setPresence(res.presence);
      return res;
    } catch (error) {
      this.onStatus({ state: 'offline', room: this.room, error: String(error?.message || error) });
      return null;
    }
  }

  async setPermissions(update) {
    if (!this.transport.updatePermissions) return { ok: false, error: 'Permissions are unavailable' };
    const res = await this.transport.updatePermissions({
      room: this.room, replica: this.replica, token: this.token, permissions: update,
    });
    if (res && res.ok !== false) {
      if (res.permissions) {
        this.permissions = res.permissions;
        this.onPermissions(this.permissions);
      }
      if (res.public) {
        this.permissions = { ...this.permissions, ...res.public };
        this.onPermissions(this.permissions);
      }
    }
    return res;
  }

  async disconnect() {
    if (this._presenceTimer) { clearInterval(this._presenceTimer); this._presenceTimer = null; }
    if (this._presenceDebounce) { clearTimeout(this._presenceDebounce); this._presenceDebounce = null; }
    if (this.connected) {
      try { await this.transport.leave?.({ room: this.room, replica: this.replica, token: this.token }); } catch { /* best effort */ }
    }
    this.connected = false;
    if (this._unsubscribe) { this._unsubscribe(); this._unsubscribe = null; }
    this.peers.clear();
    this.onPresence([]);
  }
}

// ---------------------------------------------------------------------------
// Transports
// ---------------------------------------------------------------------------

export function createHttpTransport(options = {}) {
  const baseUrl = options.baseUrl || '';
  const fetchImpl = options.fetchImpl || ((...args) => fetch(...args));
  const EventSourceImpl = options.EventSourceImpl || (typeof globalThis.EventSource !== 'undefined' ? globalThis.EventSource : null);

  const request = async (path, body) => {
    try {
      const response = await fetchImpl(`${baseUrl}${path}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      let data = null;
      try { data = await response.json(); } catch { /* no JSON body */ }
      if (!response.ok) return { ok: false, status: response.status, error: data?.error || `Request failed (${response.status})`, ...(data || {}) };
      return data || { ok: false, error: 'Empty response' };
    } catch (error) {
      return { ok: false, status: 0, error: String(error?.message || error) };
    }
  };

  return {
    join(payload) { return request(`/api/collab/${encodeURIComponent(payload.room)}/join`, payload); },
    publishOps(payload) { return request(`/api/collab/${encodeURIComponent(payload.room)}/ops`, payload); },
    sendPresence(payload) { return request(`/api/collab/${encodeURIComponent(payload.room)}/presence`, payload); },
    leave(payload) { return request(`/api/collab/${encodeURIComponent(payload.room)}/leave`, payload); },
    updatePermissions(payload) { return request(`/api/collab/${encodeURIComponent(payload.room)}/permissions`, payload); },
    subscribe(meta, onEvent) {
      if (!EventSourceImpl) return () => {};
      const tokenQuery = meta.token ? `&token=${encodeURIComponent(meta.token)}` : '';
      const source = new EventSourceImpl(`${baseUrl}/api/collab/${encodeURIComponent(meta.room)}/events?replica=${encodeURIComponent(meta.replica)}${tokenQuery}`);
      source.onmessage = (event) => {
        try { onEvent(JSON.parse(event.data)); } catch { /* ignore malformed events */ }
      };
      return () => { try { source.close(); } catch { /* ignore */ } };
    },
  };
}

export function createBroadcastTransport(roomId, options = {}) {
  const factory = options.channelFactory || ((name) => new BroadcastChannel(name));
  const channel = factory(`eqe-collab-${roomId}`);
  const handlers = new Set();
  const presenceMap = new Map();
  let selfReplica = null;
  let localState = null;
  let localVersion = 0;
  let permissions = { mode: 'open' };

  const emit = (event) => { for (const handler of handlers) handler(event); };

  channel.onmessage = (messageEvent) => {
    const message = messageEvent?.data;
    if (!message || typeof message !== 'object') return;
    if (message.sender === selfReplica || message.replica === selfReplica) return;
    if (message.type === 'hello') {
      if (localState) channel.postMessage({ type: 'snapshot', room: roomId, state: localState, version: localVersion, merge: true, sender: selfReplica, replica: selfReplica });
      channel.postMessage({ type: 'presence', room: roomId, presence: [...presenceMap.values()], sender: selfReplica, replica: selfReplica });
      return;
    }
    if (message.type === 'ops') {
      emit({ type: 'ops', ops: message.ops || [], version: message.version, sender: message.sender || message.replica });
      return;
    }
    if (message.type === 'snapshot') {
      emit({ type: 'snapshot', state: message.state, version: message.version, merge: true, sender: message.sender || message.replica });
      return;
    }
    if (message.type === 'presence') {
      for (const entry of message.presence || []) {
        if (entry?.replica && entry.replica !== selfReplica) presenceMap.set(entry.replica, entry);
      }
      emit({ type: 'presence', presence: [...presenceMap.values()], sender: message.sender || message.replica });
      return;
    }
    if (message.type === 'permissions') {
      permissions = { ...permissions, ...(message.permissions || {}) };
      emit({ type: 'permissions', permissions, sender: message.sender || message.replica });
      return;
    }
    if (message.type === 'leave') {
      presenceMap.delete(message.replica);
      emit({ type: 'presence', presence: [...presenceMap.values()], sender: message.replica });
    }
  };

  return {
    join({ replica, state, presence }) {
      selfReplica = replica;
      localState = state || null;
      if (presence?.replica) presenceMap.set(replica, presence);
      channel.postMessage({ type: 'hello', room: roomId, replica, sender: replica, state: localState, version: localVersion });
      return Promise.resolve({ ok: true, role: ROLE_EDITOR, version: localVersion, snapshot: null, permissions });
    },
    publishOps({ replica, ops }) {
      localVersion += 1;
      channel.postMessage({ type: 'ops', room: roomId, ops, version: localVersion, sender: replica, replica });
      return Promise.resolve({ ok: true, version: localVersion });
    },
    sendPresence({ replica, presence }) {
      if (presence) {
        const entry = { ...presence, replica, updated: Date.now() / 1000 };
        presenceMap.set(replica, entry);
        channel.postMessage({ type: 'presence', room: roomId, presence: [...presenceMap.values()], sender: replica, replica });
      }
      return Promise.resolve({ ok: true, presence: [...presenceMap.values()] });
    },
    updatePermissions({ replica, permissions: next }) {
      permissions = { ...permissions, ...(next || {}) };
      channel.postMessage({ type: 'permissions', room: roomId, permissions, sender: replica, replica });
      return Promise.resolve({ ok: true, permissions });
    },
    leave({ replica }) {
      presenceMap.delete(replica);
      channel.postMessage({ type: 'leave', room: roomId, replica, sender: replica });
      return Promise.resolve({ ok: true });
    },
    updateState(state, version) { localState = state; if (version) localVersion = version; },
    subscribe(_meta, onEvent) { handlers.add(onEvent); return () => handlers.delete(onEvent); },
    close() {
      handlers.clear();
      try { channel.close?.(); } catch { /* ignore */ }
    },
  };
}

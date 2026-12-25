/**
 * SMILES structure parsing, resonance enumeration and reaction schemes.
 *
 * The parser covers the organic subset, bracket atoms with isotope, charge,
 * hydrogen count, tetrahedral chirality and atom-mapping annotations, single,
 * double, triple and aromatic bonds, branches, ring closures, directional
 * bonds, wildcard attachment points and parenthesised repeat units.
 *
 * Graphs returned by parseSmiles carry:
 *   atoms: { id, element, aromatic, charge, hydrogens, isotope, chirality,
 *            mapping, bracketed, wildcard, neighbors, repeatUnit, repeatCount }
 *   bonds: { a, b, order, type, stereo, ring }
 *   repeats: [{ atoms: [id...], count }]
 */

const ORGANIC_SUBSET = new Set(['B', 'C', 'N', 'O', 'P', 'S', 'F', 'Cl', 'Br', 'I']);
const TWO_LETTER_ATOMS = ['Cl', 'Br'];
const AROMATIC_TWO_LETTER = ['se', 'as'];
const VALENCE = { B: 3, C: 4, N: 3, O: 2, P: 3, S: 2, Se: 2, F: 1, Cl: 1, Br: 1, I: 1, H: 1 };

const BRACKET_ATOM = /^(\d+)?(\*|[A-Z][a-z]?|se|as|[bcnops])(@{1,2})?(H\d*)?([+-]\d*|[+-]+)?(?::(\d+))?$/;

export function bondTypeFor(order) {
  if (order === 2) return 'double';
  if (order === 3) return 'triple';
  if (order === 4) return 'aromatic';
  return 'single';
}

export function parseSmiles(smiles) {
  const source = String(smiles ?? '').trim();
  if (!source) throw new Error('Empty SMILES');
  if (source.includes('>') || /<->|↔|⟷/.test(source)) {
    throw new Error('Reaction SMILES need parseSmilesReaction()');
  }

  const atoms = [];
  const bonds = [];
  const repeats = [];
  const stack = [];
  const rings = new Map();
  let prev = null;
  let pendingOrder = null;
  let pendingStereo = null;
  let i = 0;

  const addBond = (a, b, order, extra = {}) => {
    const bond = { a, b, order, type: bondTypeFor(order) };
    if (extra.stereo) bond.stereo = extra.stereo;
    if (extra.ring) bond.ring = true;
    bonds.push(bond);
    return bond;
  };

  const addAtom = (symbol, opts = {}) => {
    const aromatic = !!opts.aromatic;
    const atom = {
      id: atoms.length,
      element: symbol,
      aromatic,
      charge: opts.charge || 0,
      hydrogens: opts.hydrogens ?? null,
      isotope: opts.isotope ?? null,
      chirality: opts.chirality ?? null,
      mapping: opts.mapping ?? null,
      bracketed: !!opts.bracketed,
      wildcard: symbol === '*',
      neighbors: [],
    };
    atoms.push(atom);
    if (prev != null) {
      let order = opts.order;
      if (order == null) order = (aromatic && atoms[prev].aromatic) ? 4 : 1;
      addBond(prev, atom.id, order, { stereo: opts.stereo || null });
      atoms[prev].neighbors.push(atom.id);
      atom.neighbors.push(prev);
    }
    pendingOrder = null;
    pendingStereo = null;
    prev = atom.id;
    return atom.id;
  };

  while (i < source.length) {
    const ch = source[i];

    if (ch === '(') {
      stack.push({ prev, atomStart: atoms.length });
      i++;
      continue;
    }
    if (ch === ')') {
      const frame = stack.pop();
      if (!frame) throw new Error('Unmatched ")" in SMILES');
      if (atoms.length === frame.atomStart) throw new Error('Empty branch in SMILES');
      prev = frame.prev;
      i++;
      // A repeat count directly after a branch marks that branch as a polymer
      // repeat unit: (CC)n, ([CH2][CH2])3, (*CC*)m.
      const rest = source.slice(i);
      const rep = rest.match(/^(n|m|x|\d+)(?=$|[.)>])/);
      if (rep) {
        const ids = [];
        for (let k = frame.atomStart; k < atoms.length; k++) ids.push(k);
        const unitIndex = repeats.length;
        for (const id of ids) {
          atoms[id].repeatUnit = unitIndex;
          atoms[id].repeatCount = rep[1];
        }
        repeats.push({ atoms: ids, count: rep[1] });
        i += rep[1].length;
      }
      continue;
    }
    if (ch === '-' || ch === '=' || ch === '#' || ch === ':') {
      pendingOrder = ch === '-' ? 1 : ch === '=' ? 2 : ch === '#' ? 3 : 4;
      i++;
      continue;
    }
    if (ch === '/' || ch === '\\') {
      pendingStereo = ch;
      i++;
      continue;
    }
    if (ch === '.') {
      prev = null;
      pendingOrder = null;
      pendingStereo = null;
      i++;
      continue;
    }
    if (/[0-9%]/.test(ch)) {
      let label;
      if (ch === '%') {
        label = source.slice(i + 1, i + 3);
        if (!/^\d{2}$/.test(label)) throw new Error('Invalid % ring label in SMILES');
        i += 3;
      } else {
        label = ch;
        i++;
      }
      if (prev == null) throw new Error('Ring closure without an atom');
      if (rings.has(label)) {
        const opening = rings.get(label);
        rings.delete(label);
        const order = pendingOrder ?? opening.order ?? ((atoms[opening.atom].aromatic && atoms[prev].aromatic) ? 4 : 1);
        addBond(opening.atom, prev, order, { ring: true, stereo: pendingStereo || opening.stereo || null });
        atoms[opening.atom].neighbors.push(prev);
        atoms[prev].neighbors.push(opening.atom);
        pendingOrder = null;
        pendingStereo = null;
      } else {
        rings.set(label, { atom: prev, order: pendingOrder, stereo: pendingStereo });
        pendingOrder = null;
        pendingStereo = null;
      }
      continue;
    }

    let symbol = null;
    let aromatic = false;
    const opts = {
      order: pendingOrder == null ? undefined : pendingOrder,
      stereo: pendingStereo || null,
    };

    if (ch === '[') {
      const close = source.indexOf(']', i);
      if (close === -1) throw new Error('Unclosed bracket in SMILES');
      const inner = source.slice(i + 1, close);
      const m = inner.match(BRACKET_ATOM);
      if (!m) throw new Error(`Unsupported bracket atom [${inner}]`);
      if (m[1]) opts.isotope = Number(m[1]);
      symbol = m[2];
      aromatic = symbol === symbol.toLowerCase();
      if (aromatic) {
        symbol = symbol[0].toUpperCase() + symbol.slice(1);
        opts.aromatic = true;
      }
      if (m[3]) opts.chirality = m[3];
      if (m[4]) opts.hydrogens = m[4] === 'H' ? 1 : Number(m[4].slice(1));
      if (m[5]) {
        const sign = m[5][0] === '+' ? 1 : -1;
        const rest = m[5].slice(1);
        const mag = rest ? Number(rest) : m[5].length;
        opts.charge = sign * (Number.isFinite(mag) && mag > 0 ? mag : 1);
      }
      if (m[6]) opts.mapping = Number(m[6]);
      opts.bracketed = true;
      i = close + 1;
    } else if (ch === '*') {
      symbol = '*';
      i++;
    } else if (/[A-Z]/.test(ch)) {
      if (TWO_LETTER_ATOMS.some(el => source.startsWith(el, i))) {
        symbol = source.slice(i, i + 2);
        i += 2;
      } else {
        symbol = ch;
        i++;
      }
    } else if (AROMATIC_TWO_LETTER.some(el => source.startsWith(el, i))) {
      const lower = source.slice(i, i + 2);
      symbol = lower[0].toUpperCase() + lower.slice(1);
      aromatic = true;
      opts.aromatic = true;
      i += 2;
    } else if (/[bcnops]/.test(ch)) {
      symbol = ch.toUpperCase();
      aromatic = true;
      opts.aromatic = true;
      i++;
    } else {
      throw new Error(`Unexpected character '${ch}' in SMILES`);
    }
    addAtom(symbol, opts);
    if (aromatic) atoms[atoms.length - 1].aromatic = true;
  }

  if (stack.length) throw new Error('Unclosed "(" in SMILES');
  if (rings.size) throw new Error('Unclosed ring in SMILES');

  return { atoms, bonds, repeats };
}

/** Split a SMILES reaction with ">>" or ">reagents>" separators into graphs. */
export function isSmilesReaction(text) {
  const s = String(text ?? '').trim();
  return s.includes('>>') || /^[^>]+>[^>]*>[^>]+$/.test(s);
}

export function parseSmilesReaction(text) {
  const s = String(text ?? '').trim();
  if (!s) throw new Error('Empty reaction SMILES');
  let left;
  let middle = null;
  let right;
  if (s.includes('>>')) {
    const parts = s.split('>>');
    if (parts.length !== 2) throw new Error('Reaction SMILES may contain one ">>" separator');
    [left, right] = parts;
  } else if (s.includes('>')) {
    const parts = s.split('>');
    if (parts.length !== 3) throw new Error('Reaction SMILES may contain at most two ">" separators');
    [left, middle, right] = parts;
  } else {
    throw new Error('Reaction SMILES needs a ">>" or ">reagents>" separator');
  }
  const parseSide = side => String(side).split('.')
    .map(part => part.trim())
    .filter(Boolean)
    .map(part => parseSmiles(part));
  const reactants = parseSide(left);
  const products = parseSide(right);
  const reagents = middle != null ? parseSide(middle) : [];
  if (!reactants.length || !products.length) throw new Error('Reaction SMILES needs reactants and products');
  return { reactants, reagents, products, raw: s };
}

export function splitResonanceSmiles(text) {
  return String(text ?? '')
    .split(/(?:<->|↔|⟷)/)
    .map(part => part.trim())
    .filter(Boolean);
}

function emptyGraph() {
  return { atoms: [], bonds: [], repeats: [] };
}

export function cloneGraph(graph) {
  return {
    atoms: graph.atoms.map(a => ({ ...a, neighbors: [...(a.neighbors || [])] })),
    bonds: graph.bonds.map(b => ({ ...b })),
    repeats: (graph.repeats || []).map(r => ({ atoms: [...r.atoms], count: r.count })),
  };
}

/** Bond order sum for an atom; aromatic bonds count as 1.5. */
export function bondOrderSum(graph, atomId, aromaticWeight = 1.5) {
  let sum = 0;
  for (const b of graph.bonds) {
    if (b.a !== atomId && b.b !== atomId) continue;
    sum += b.order === 4 ? aromaticWeight : b.order;
  }
  return sum;
}

/** Explicit or implied hydrogen count for an atom. */
export function hydrogenCount(atom, graph) {
  if (atom.hydrogens != null) return atom.hydrogens;
  if (atom.bracketed) return 0;
  const charge = atom.charge || 0;
  if (atom.aromatic) {
    if (atom.element === 'C') return Math.max(0, 3 - atom.neighbors.length - Math.abs(charge));
    if (atom.element === 'N') return Math.max(0, charge);
    return 0;
  }
  let target = VALENCE[atom.element] ?? 0;
  if (!target) return 0;
  if (atom.element === 'C') target = charge === 0 ? 4 : 3;
  else if (atom.element === 'N' || atom.element === 'P') target = 3 + charge;
  else if (atom.element === 'O' || atom.element === 'S' || atom.element === 'Se') target = 2 + charge;
  else if (atom.element === 'B') target = 3 + charge;
  return Math.max(0, Math.round(target - bondOrderSum(graph, atom.id)));
}

/** Tetrahedral centres with a declared chirality tag. */
export function stereoCenters(smilesOrGraph) {
  const graph = typeof smilesOrGraph === 'string' ? parseSmiles(smilesOrGraph) : smilesOrGraph;
  return graph.atoms.filter(a => a.chirality).map(a => ({
    id: a.id,
    element: a.element,
    chirality: a.chirality,
    hydrogens: hydrogenCount(a, graph),
  }));
}

function ringBondFlags(graph) {
  const n = graph.atoms.length;
  const adj = new Map();
  graph.bonds.forEach((b, idx) => {
    if (!adj.has(b.a)) adj.set(b.a, []);
    if (!adj.has(b.b)) adj.set(b.b, []);
    adj.get(b.a).push({ to: b.b, idx });
    adj.get(b.b).push({ to: b.a, idx });
  });
  const flags = new Array(graph.bonds.length).fill(false);
  for (let idx = 0; idx < graph.bonds.length; idx++) {
    const b = graph.bonds[idx];
    if (b.a === b.b) { flags[idx] = true; continue; }
    const seen = new Set([b.a]);
    const queue = [b.a];
    while (queue.length && !seen.has(b.b)) {
      const u = queue.shift();
      for (const { to, idx: e } of adj.get(u) || []) {
        if (e === idx || seen.has(to)) continue;
        seen.add(to);
        queue.push(to);
      }
    }
    flags[idx] = seen.has(b.b);
  }
  return flags;
}

/** Simple aromatic rings (5 to 7 atoms) made only of aromatic bonds. */
export function findAromaticRings(smilesOrGraph) {
  const graph = typeof smilesOrGraph === 'string' ? parseSmiles(smilesOrGraph) : smilesOrGraph;
  const n = graph.atoms.length;
  const adj = Array.from({ length: n }, () => []);
  graph.bonds.forEach((b, idx) => {
    if (b.order !== 4 && b.type !== 'aromatic') return;
    if (!graph.atoms[b.a]?.aromatic || !graph.atoms[b.b]?.aromatic) return;
    adj[b.a].push({ to: b.b, idx });
    adj[b.b].push({ to: b.a, idx });
  });
  const found = new Map();
  const maxLength = 7;
  const walk = (start, current, path, usedEdges) => {
    if (path.length > maxLength) return;
    for (const { to, idx } of adj[current]) {
      if (usedEdges.has(idx)) continue;
      if (to === start && path.length >= 5) {
        const key = [...path].sort((a, b) => a - b).join(',');
        if (!found.has(key)) found.set(key, [...path]);
        continue;
      }
      if (path.includes(to) || to < start) continue;
      usedEdges.add(idx);
      path.push(to);
      walk(start, to, path, usedEdges);
      path.pop();
      usedEdges.delete(idx);
    }
  };
  for (let start = 0; start < n; start++) {
    if (!graph.atoms[start]?.aromatic) continue;
    walk(start, start, [start], new Set());
  }
  return [...found.values()].map(atoms => ({ atoms }));
}

// ---------------------------------------------------------------------------
// Resonating forms
// ---------------------------------------------------------------------------

function valenceDeficit(graph, atom) {
  const degree = atom.neighbors.length;
  const h = hydrogenCount(atom, graph);
  const charge = atom.charge || 0;
  let target;
  if (atom.element === 'C') target = charge === 0 ? 4 : 3;
  else if (atom.element === 'N' || atom.element === 'P') target = 3 + charge;
  else if (atom.element === 'O' || atom.element === 'S' || atom.element === 'Se') target = 2 + charge;
  else if (atom.element === 'B') target = 3 + charge;
  else return null;
  return target - (degree + h);
}

function perfectMatchings(vertices, adjacency, limit) {
  const results = [];
  const used = new Set();
  const pairs = [];
  const sorted = [...vertices].sort((a, b) => a - b);
  const recurse = () => {
    if (results.length >= limit) return;
    let v = null;
    for (const candidate of sorted) {
      if (!used.has(candidate)) { v = candidate; break; }
    }
    if (v == null) {
      results.push(pairs.map(pair => [...pair]));
      return;
    }
    used.add(v);
    for (const u of adjacency.get(v) || []) {
      if (used.has(u)) continue;
      used.add(u);
      pairs.push([v, u]);
      recurse();
      pairs.pop();
      used.delete(u);
      if (results.length >= limit) break;
    }
    used.delete(v);
  };
  recurse();
  return results;
}

function kekuleGraphs(graph, limit) {
  const deficits = graph.atoms.map(a => valenceDeficit(graph, a));
  if (deficits.some(d => d == null || d < 0 || d > 1)) return [];
  const required = new Set(graph.atoms.filter((_, i) => deficits[i] === 1).map(a => a.id));
  if (!required.size || required.size % 2 === 1) return [];
  const hasAromaticBonds = graph.bonds.some(b => b.order === 4 || b.type === 'aromatic');
  const ringFlags = hasAromaticBonds ? null : ringBondFlags(graph);
  const candidate = new Map();
  for (const id of required) candidate.set(id, []);
  graph.bonds.forEach((b, idx) => {
    if (!required.has(b.a) || !required.has(b.b)) return;
    if (hasAromaticBonds) {
      if (b.order !== 4 && b.type !== 'aromatic') return;
    } else {
      if (!ringFlags[idx]) return;
      if (b.order !== 1 && b.order !== 2) return;
    }
    candidate.get(b.a).push(b.b);
    candidate.get(b.b).push(b.a);
  });
  for (const list of candidate.values()) {
    list.sort((a, b) => a - b);
    if (!list.length) return [];
  }
  const matchings = perfectMatchings(required, candidate, limit);
  if (!matchings.length) return [];
  return matchings.map(pairs => {
    const g = cloneGraph(graph);
    const matched = new Set(pairs.map(([x, y]) => (x < y ? `${x}-${y}` : `${y}-${x}`)));
    g.atoms.forEach(a => { a.aromatic = false; });
    g.bonds.forEach(b => {
      const key = b.a < b.b ? `${b.a}-${b.b}` : `${b.b}-${b.a}`;
      if (!required.has(b.a) || !required.has(b.b)) return;
      if (hasAromaticBonds ? (b.order === 4 || b.type === 'aromatic') : (b.order === 1 || b.order === 2)) {
        if (matched.has(key)) { b.order = 2; b.type = 'double'; }
        else { b.order = 1; b.type = 'single'; }
      }
    });
    return g;
  });
}

function chargeShiftGraphs(graph) {
  const results = [];
  graph.bonds.forEach((bond, idx) => {
    if (bond.order !== 1) return;
    for (const [x, b] of [[bond.a, bond.b], [bond.b, bond.a]]) {
      const atomX = graph.atoms[x];
      if (!atomX || !['C', 'N', 'O', 'P', 'S', 'Se'].includes(atomX.element)) continue;
      if (atomX.charge === 0) continue;
      const pi = graph.bonds.findIndex((other, j) => j !== idx && other.order === 2 && (other.a === b || other.b === b));
      if (pi === -1) continue;
      const bondPi = graph.bonds[pi];
      const c = bondPi.a === b ? bondPi.b : bondPi.a;
      if (c === x) continue;
      const next = cloneGraph(graph);
      const bx = next.bonds[idx];
      const bp = next.bonds[pi];
      if (atomX.charge < 0) {
        bx.order = 2; bx.type = 'double';
        bp.order = 1; bp.type = 'single';
        next.atoms[x].charge += 1;
        next.atoms[c].charge -= 1;
      } else {
        bx.order = 2; bx.type = 'double';
        bp.order = 1; bp.type = 'single';
        next.atoms[x].charge -= 1;
        next.atoms[c].charge += 1;
      }
      results.push(next);
    }
  });
  return results;
}

export function resonanceForms(smiles, opts = {}) {
  const limit = opts.limit ?? 8;
  const graph = typeof smiles === 'string' ? parseSmiles(smiles) : cloneGraph(smiles);
  const forms = [];
  const seen = new Set();
  const addGraph = g => {
    const s = graphToSmiles(g);
    if (!s || seen.has(s) || forms.length >= limit) return null;
    seen.add(s);
    forms.push(s);
    return s;
  };
  const kekules = kekuleGraphs(graph, limit);
  const bases = kekules.length ? kekules : [cloneGraph(graph)];
  for (const g of bases) addGraph(g);
  const queue = bases.map(g => cloneGraph(g));
  while (queue.length && forms.length < limit) {
    const g = queue.shift();
    for (const next of chargeShiftGraphs(g)) {
      if (forms.length >= limit) break;
      if (addGraph(next)) queue.push(next);
    }
  }
  if (!forms.length) addGraph(graph);
  return forms;
}

// ---------------------------------------------------------------------------
// SMILES writer
// ---------------------------------------------------------------------------

function formatCharge(charge) {
  const mag = Math.abs(charge);
  const sign = charge > 0 ? '+' : '-';
  return mag === 1 ? sign : `${sign}${mag}`;
}

function atomToken(atom, graph) {
  if (atom.bracketed || atom.charge || atom.isotope != null || atom.chirality || atom.mapping != null || atom.wildcard) {
    let text = '[';
    if (atom.isotope != null) text += atom.isotope;
    const symbol = atom.wildcard ? '*' : (atom.aromatic ? atom.element.toLowerCase() : atom.element);
    text += symbol;
    if (atom.chirality) text += atom.chirality;
    const h = atom.hydrogens != null ? atom.hydrogens : (atom.bracketed ? 0 : hydrogenCount(atom, graph));
    if (h > 0) text += h === 1 ? 'H' : `H${h}`;
    if (atom.charge) text += formatCharge(atom.charge);
    if (atom.mapping != null) text += `:${atom.mapping}`;
    return `${text}]`;
  }
  if (atom.wildcard) return '*';
  if (atom.aromatic) return atom.element.toLowerCase();
  if (!ORGANIC_SUBSET.has(atom.element)) return `[${atom.element}]`;
  return atom.element;
}

function bondSymbol(bond, atoms) {
  if (bond.order === 1 && bond.stereo) return bond.stereo;
  if (bond.order === 2) return '=';
  if (bond.order === 3) return '#';
  if (bond.order === 4) return '';
  if (bond.order === 1 && atoms[bond.a]?.aromatic && atoms[bond.b]?.aromatic) return '-';
  return '';
}

/** Write a molecular graph back to SMILES. */
export function graphToSmiles(graph) {
  const n = graph.atoms.length;
  if (!n) return '';
  const adj = Array.from({ length: n }, () => []);
  graph.bonds.forEach((b, idx) => {
    adj[b.a].push({ to: b.b, idx });
    adj[b.b].push({ to: b.a, idx });
  });
  for (const list of adj) list.sort((x, y) => x.to - y.to);

  const ringBondSet = new Set();
  const treeChildren = Array.from({ length: n }, () => []);
  const state = new Array(n).fill(0);
  const dfsTree = (u, parentIdx) => {
    state[u] = 1;
    for (const { to, idx } of adj[u]) {
      if (idx === parentIdx) continue;
      if (state[to] === 0) {
        treeChildren[u].push({ to, idx });
        dfsTree(to, idx);
      } else if (state[to] === 1) {
        ringBondSet.add(idx);
      }
    }
    state[u] = 2;
  };

  const components = [];
  for (let i = 0; i < n; i++) {
    if (state[i] !== 0) continue;
    components.push(i);
    dfsTree(i, -1);
  }

  const visitIndex = new Array(n).fill(-1);
  let visitCounter = 0;
  const markVisits = (u) => {
    visitIndex[u] = visitCounter++;
    for (const { to } of treeChildren[u]) markVisits(to);
  };
  for (const root of components) markVisits(root);

  const ringBonds = [];
  graph.bonds.forEach((b, idx) => {
    if (!ringBondSet.has(idx)) return;
    const first = visitIndex[b.a] <= visitIndex[b.b] ? b.a : b.b;
    ringBonds.push({ idx, first, order: visitIndex[b.a] + visitIndex[b.b] });
  });
  ringBonds.sort((a, b) => a.order - b.order || a.idx - b.idx);
  const ringLabels = new Map();
  let nextLabel = 1;
  for (const entry of ringBonds) {
    ringLabels.set(entry.idx, nextLabel <= 9 ? String(nextLabel++) : `%${nextLabel++}`);
  }

  const ringBondsAt = Array.from({ length: n }, () => []);
  for (const entry of ringBonds) {
    const bond = graph.bonds[entry.idx];
    ringBondsAt[bond.a].push({ idx: entry.idx, first: bond.a === entry.first });
    ringBondsAt[bond.b].push({ idx: entry.idx, first: bond.b === entry.first });
  }

  const writeAtom = (u) => {
    const atom = graph.atoms[u];
    let out = atomToken(atom, graph);
    for (const entry of ringBondsAt[u].sort((a, b) => Number(ringLabels.get(a.idx)) - Number(ringLabels.get(b.idx)))) {
      const bond = graph.bonds[entry.idx];
      const symbol = entry.first ? '' : bondSymbol(bond, graph.atoms);
      out += `${symbol}${ringLabels.get(entry.idx)}`;
    }
    const children = treeChildren[u];
    children.forEach(({ to, idx }, childIndex) => {
      const bond = graph.bonds[idx];
      const symbol = bondSymbol(bond, graph.atoms);
      const body = `${symbol}${writeAtom(to)}`;
      if (childIndex === children.length - 1) out += body;
      else out += `(${body})`;
    });
    return out;
  };

  return components.map(root => writeAtom(root)).join('.');
}

/** Summary of a molecule, resonance series or reaction scheme. */
export function smilesSummary(text) {
  const source = String(text ?? '').trim();
  if (!source) throw new Error('Empty SMILES');
  if (isSmilesReaction(source)) {
    const reaction = parseSmilesReaction(source);
    const graphs = [...reaction.reactants, ...reaction.reagents, ...reaction.products];
    const atoms = graphs.reduce((sum, g) => sum + g.atoms.length, 0);
    const bonds = graphs.reduce((sum, g) => sum + g.bonds.length, 0);
    const stereocenters = graphs.reduce((sum, g) => sum + g.atoms.filter(a => a.chirality).length, 0);
    return {
      kind: 'reaction',
      reaction,
      atoms,
      bonds,
      components: graphs.length,
      reactants: reaction.reactants.length,
      products: reaction.products.length,
      reagents: reaction.reagents.length,
      stereocenters,
    };
  }
  const forms = splitResonanceSmiles(source);
  if (forms.length > 1) {
    const graphs = forms.map(parseSmiles);
    return {
      kind: 'resonance',
      forms: forms.length,
      graphs,
      atoms: graphs[0].atoms.length,
      bonds: graphs[0].bonds.length,
      stereocenters: graphs[0].atoms.filter(a => a.chirality).length,
    };
  }
  const graph = parseSmiles(source);
  return {
    kind: 'molecule',
    graph,
    atoms: graph.atoms.length,
    bonds: graph.bonds.length,
    stereocenters: graph.atoms.filter(a => a.chirality).length,
    aromaticRings: findAromaticRings(graph).length,
    repeatUnits: graph.repeats.length,
  };
}

export default {
  parseSmiles, parseSmilesReaction, isSmilesReaction, splitResonanceSmiles,
  resonanceForms, graphToSmiles, smilesSummary, findAromaticRings,
  stereoCenters, hydrogenCount, bondOrderSum, cloneGraph, bondTypeFor,
};

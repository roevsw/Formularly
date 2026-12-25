import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const metrics = JSON.parse(fs.readFileSync(path.join(ROOT, 'app/data/font-metrics.json'), 'utf8'));

import * as A from '../../app/js/core/ast.js';
import { setFontMetrics } from '../../app/js/core/metrics.js';
import * as C from '../../app/js/core/chemistry.js';
import * as S from '../../app/js/core/smiles.js';
import { layoutMath, layoutStructure, boxBounds } from '../../app/js/core/layout.js';
import { renderMathSvg, renderLayoutSvg } from '../../app/js/core/render.js';
import { parseLatex, toLatex } from '../../app/js/core/latex.js';
import { detectChemKind } from '../../app/js/ui/chemistry-panel.js';

setFontMetrics(metrics);

const near = (actual, expected, tolerance = 1e-6) => {
  assert.ok(Math.abs(actual - expected) <= tolerance, `${actual} within ${tolerance} of ${expected}`);
};

function doubleBondCount(graph) {
  return graph.bonds.filter(b => b.order === 2).length;
}

function sideOf(atoms, u, v, p) {
  return Math.sign((v.x - u.x) * (p.y - u.y) - (v.y - u.y) * (p.x - u.x));
}

test('SMILES parser covers atoms, bonds, rings and annotations', () => {
  const ethanol = S.parseSmiles('CCO');
  assert.equal(ethanol.atoms.length, 3);
  assert.equal(ethanol.bonds.length, 2);
  assert.deepEqual(ethanol.bonds.map(b => b.type), ['single', 'single']);
  assert.equal(ethanol.atoms[0].element, 'C');
  assert.equal(ethanol.atoms[2].element, 'O');

  const aceticAcid = S.parseSmiles('CC(=O)O');
  assert.equal(aceticAcid.atoms.length, 4);
  assert.equal(aceticAcid.bonds.length, 3);
  assert.equal(aceticAcid.bonds.filter(b => b.order === 2).length, 1);

  const benzonitrile = S.parseSmiles('c1ccccc1C#N');
  assert.equal(benzonitrile.atoms.length, 8);
  assert.equal(benzonitrile.bonds.filter(b => b.order === 3).length, 1);
  assert.equal(benzonitrile.atoms.filter(a => a.aromatic).length, 6);
  assert.equal(benzonitrile.bonds.filter(b => b.order === 4).length, 6);

  const benzene = S.parseSmiles('C1=CC=CC=C1');
  assert.equal(benzene.atoms.length, 6);
  assert.equal(benzene.bonds.length, 6);
  assert.equal(benzene.bonds.filter(b => b.ring).length, 1);
  assert.equal(benzene.bonds.find(b => b.ring).order, 1);
  assert.equal(doubleBondCount(benzene), 3);

  const ferrate = S.parseSmiles('[Fe+2]');
  assert.equal(ferrate.atoms[0].element, 'Fe');
  assert.equal(ferrate.atoms[0].charge, 2);

  const labelled = S.parseSmiles('[13CH3:1][OH:2]');
  assert.equal(labelled.atoms[0].isotope, 13);
  assert.equal(labelled.atoms[0].hydrogens, 3);
  assert.equal(labelled.atoms[0].mapping, 1);
  assert.equal(labelled.atoms[1].mapping, 2);
  assert.equal(labelled.atoms[1].hydrogens, 1);

  const ammonium = S.parseSmiles('[NH4+]');
  assert.equal(ammonium.atoms[0].charge, 1);
  assert.equal(ammonium.atoms[0].hydrogens, 4);

  const pyrrole = S.parseSmiles('[nH]1cccc1');
  assert.equal(pyrrole.atoms.length, 5);
  assert.equal(pyrrole.atoms[0].element, 'N');
  assert.equal(pyrrole.atoms[0].aromatic, true);
  assert.equal(pyrrole.atoms[0].hydrogens, 1);

  const deuterium = S.parseSmiles('[2H]O[2H]');
  assert.equal(deuterium.atoms.length, 3);
  assert.deepEqual(deuterium.atoms.filter(a => a.isotope === 2).map(a => a.element), ['H', 'H']);

  assert.throws(() => S.parseSmiles(''), /Empty SMILES/);
  assert.throws(() => S.parseSmiles('C1CC'), /Unclosed ring/);
  assert.throws(() => S.parseSmiles('CC('), /Unclosed/);
  assert.throws(() => S.parseSmiles('[C'), /Unclosed bracket/);
  assert.throws(() => S.parseSmiles('C&O'), /Unexpected character/);
  assert.throws(() => S.parseSmiles('CCO>>CC=O'), /parseSmilesReaction/);
});

test('tetrahedral chirality and directional bond markers are preserved', () => {
  const clockwise = S.parseSmiles('[C@H](F)(Cl)Br');
  assert.equal(clockwise.atoms[0].chirality, '@');
  assert.equal(clockwise.atoms[0].hydrogens, 1);
  assert.deepEqual(clockwise.atoms[0].neighbors, [1, 2, 3]);
  const anticlockwise = S.parseSmiles('[C@@H](F)(Cl)Br');
  assert.equal(anticlockwise.atoms[0].chirality, '@@');
  assert.notEqual(clockwise.atoms[0].chirality, anticlockwise.atoms[0].chirality);

  const centres = S.stereoCenters('[C@H](F)(Cl)Br.[C@@](C)(O)N');
  assert.equal(centres.length, 2);
  assert.equal(centres[0].chirality, '@');
  assert.equal(centres[1].chirality, '@@');

  const trans = S.parseSmiles('F/C=C/F');
  assert.equal(trans.bonds[0].stereo, '/');
  assert.equal(trans.bonds[1].stereo, undefined);
  assert.equal(trans.bonds[2].stereo, '/');

  const cis = S.parseSmiles('F/C=C\\F');
  assert.equal(cis.bonds[0].stereo, '/');
  assert.equal(cis.bonds[2].stereo, '\\');

  const branchStereo = S.parseSmiles('C(/F)=C/F');
  assert.equal(branchStereo.bonds[0].stereo, '/');
  assert.equal(branchStereo.bonds[2].stereo, '/');
});

test('wildcard attachment points and repeat units are parsed', () => {
  const repeat = S.parseSmiles('(*CC*)n');
  assert.equal(repeat.atoms.length, 4);
  assert.equal(repeat.atoms[0].wildcard, true);
  assert.equal(repeat.atoms[3].wildcard, true);
  assert.equal(repeat.repeats.length, 1);
  assert.deepEqual(repeat.repeats[0].atoms, [0, 1, 2, 3]);
  assert.equal(repeat.repeats[0].count, 'n');
  assert.ok(repeat.atoms.every(a => a.repeatUnit === 0 && a.repeatCount === 'n'));

  const numeric = S.parseSmiles('(CC)2');
  assert.equal(numeric.repeats.length, 1);
  assert.equal(numeric.repeats[0].count, '2');

  const nested = S.parseSmiles('CC(COC)n');
  assert.equal(nested.repeats.length, 1);
  assert.deepEqual(nested.repeats[0].atoms, [2, 3, 4]);

  const aromaticAfterBranch = S.parseSmiles('C(C)n1ccccc1');
  assert.equal(aromaticAfterBranch.repeats.length, 0);
  assert.equal(aromaticAfterBranch.atoms.length, 8);
  assert.equal(aromaticAfterBranch.atoms[2].element, 'N');
});

test('reaction SMILES split reactants, reagents and products', () => {
  const oxidation = S.parseSmilesReaction('CCO>>CC=O');
  assert.equal(oxidation.reactants.length, 1);
  assert.equal(oxidation.products.length, 1);
  assert.equal(oxidation.reagents.length, 0);
  assert.equal(oxidation.reactants[0].atoms.length, 3);
  assert.equal(oxidation.products[0].atoms.length, 3);

  const withReagents = S.parseSmilesReaction('CCO.O>[H+]>CC=O.O');
  assert.equal(withReagents.reactants.length, 2);
  assert.equal(withReagents.products.length, 2);
  assert.equal(withReagents.reagents.length, 1);
  assert.equal(withReagents.reagents[0].atoms[0].charge, 1);

  const mapped = S.parseSmilesReaction('[CH3:1][OH:2]>>[CH3:1][O:2]');
  assert.equal(mapped.reactants[0].atoms[0].mapping, 1);
  assert.equal(mapped.reactants[0].atoms[1].mapping, 2);
  assert.equal(mapped.products[0].atoms[1].mapping, 2);

  assert.equal(S.isSmilesReaction('CCO>>CC=O'), true);
  assert.equal(S.isSmilesReaction('CCO>CC=O'), false);
  assert.equal(S.isSmilesReaction('CCO'), false);
  assert.throws(() => S.parseSmilesReaction('CCO'), /separator/);
});

test('SMILES writer round-trips molecules and annotations', () => {
  const samples = [
    'CCO',
    'CC(=O)O',
    'C1=CC=CC=C1',
    'c1ccccc1',
    '[C@H](F)(Cl)Br',
    '[C@@](F)(Cl)(Br)I',
    'F/C=C/F',
    'F/C=C\\F',
    'C(/F)=C/F',
    '[O-]C(=O)C',
    '[NH4+]',
    '[13CH3:1][OH:2]',
    'c1ccc2ccccc2c1',
    'c1ccccc1-c2ccccc2',
    '[nH]1cccc1',
    'c1ccncc1',
  ];
  for (const source of samples) {
    const graph = S.parseSmiles(source);
    const written = S.graphToSmiles(graph);
    assert.ok(written.length > 0, source);
    assert.equal(written.includes('undefined'), false, source);
    const again = S.parseSmiles(written);
    assert.equal(again.atoms.length, graph.atoms.length, `${source} -> ${written}`);
    assert.equal(again.bonds.length, graph.bonds.length, `${source} -> ${written}`);
    const atomsKey = g => g.atoms.map(a => `${a.element}:${a.charge}:${a.aromatic}`).sort().join('|');
    assert.equal(atomsKey(again), atomsKey(graph), source);
    assert.equal(S.graphToSmiles(again), written, source);
  }
  assert.equal(S.graphToSmiles(S.parseSmiles('F/C=C/F')), 'F/C=C/F');
  assert.equal(S.graphToSmiles(S.parseSmiles('F/C=C\\F')), 'F/C=C\\F');
  assert.equal(S.graphToSmiles(S.parseSmiles('[C@H](F)(Cl)Br')), '[C@H](F)(Cl)Br');
  assert.equal(S.graphToSmiles(S.parseSmiles('[13CH3:1][OH:2]')), '[13CH3:1][OH:2]');
});

test('resonance forms enumerate Kekule structures for aromatic rings', () => {
  for (const source of ['c1ccccc1', 'C1=CC=CC=C1']) {
    const forms = S.resonanceForms(source);
    assert.equal(forms.length, 2, source);
    assert.equal(new Set(forms).size, 2, source);
    for (const form of forms) {
      const graph = S.parseSmiles(form);
      assert.equal(graph.atoms.length, 6);
      assert.equal(graph.bonds.length, 6);
      assert.equal(doubleBondCount(graph), 3);
      assert.equal(graph.bonds.filter(b => b.order === 1).length, 3);
    }
  }

  const pyridine = S.resonanceForms('c1ccncc1');
  assert.equal(pyridine.length, 2);
  for (const form of pyridine) {
    const graph = S.parseSmiles(form);
    assert.equal(graph.atoms.length, 6);
    assert.equal(doubleBondCount(graph), 3);
    const nitrogen = graph.atoms.find(a => a.element === 'N');
    const nitrogenOrder = graph.bonds
      .filter(b => b.a === nitrogen.id || b.b === nitrogen.id)
      .reduce((sum, b) => sum + b.order, 0);
    assert.equal(nitrogenOrder, 3);
  }

  const naphthalene = S.resonanceForms('c1ccc2ccccc2c1');
  assert.equal(naphthalene.length, 3);
  assert.equal(new Set(naphthalene).size, 3);
  for (const form of naphthalene) {
    const graph = S.parseSmiles(form);
    assert.equal(graph.atoms.length, 10);
    assert.equal(graph.bonds.length, 11);
    assert.equal(doubleBondCount(graph), 5);
  }

  const furan = S.resonanceForms('c1ccoc1');
  assert.equal(furan.length, 1);
  const furanGraph = S.parseSmiles(furan[0]);
  assert.equal(furanGraph.atoms.length, 5);
  assert.equal(doubleBondCount(furanGraph), 2);
});

test('resonance forms cover charge migration in allylic and carboxylate systems', () => {
  const carboxylate = S.resonanceForms('[O-]C(=O)C');
  assert.equal(carboxylate.length, 2);
  assert.equal(new Set(carboxylate).size, 2);
  for (const form of carboxylate) {
    const graph = S.parseSmiles(form);
    assert.equal(graph.atoms.length, 4);
    assert.equal(graph.bonds.length, 3);
    const oxygens = graph.atoms.filter(a => a.element === 'O');
    assert.equal(oxygens.length, 2);
    const negative = oxygens.filter(a => a.charge === -1);
    const neutral = oxygens.filter(a => a.charge === 0);
    assert.equal(negative.length, 1);
    assert.equal(neutral.length, 1);
    const negativeBond = graph.bonds.find(b => b.a === negative[0].id || b.b === negative[0].id);
    const neutralBond = graph.bonds.find(b => b.a === neutral[0].id || b.b === neutral[0].id);
    assert.equal(negativeBond.order, 1);
    assert.equal(neutralBond.order, 2);
  }

  const allylCation = S.resonanceForms('[CH2+]C=C');
  assert.equal(allylCation.length, 2);
  for (const form of allylCation) {
    const graph = S.parseSmiles(form);
    assert.equal(graph.atoms.length, 3);
    assert.equal(doubleBondCount(graph), 1);
    assert.equal(graph.atoms.filter(a => a.charge === 1).length, 1);
    const positive = graph.atoms.find(a => a.charge === 1);
    assert.equal(S.hydrogenCount(positive, graph), 2);
  }

  const allylAnion = S.resonanceForms('[CH2-]C=C');
  assert.equal(allylAnion.length, 2);
  for (const form of allylAnion) {
    const graph = S.parseSmiles(form);
    assert.equal(doubleBondCount(graph), 1);
    assert.equal(graph.atoms.filter(a => a.charge === -1).length, 1);
  }

  assert.deepEqual(S.resonanceForms('CCO'), ['CCO']);
  assert.deepEqual(S.resonanceForms('CC'), ['CC']);
});

test('smilesSummary reports molecules, resonance series and reactions', () => {
  const molecule = S.smilesSummary('[C@H](F)(Cl)Br');
  assert.equal(molecule.kind, 'molecule');
  assert.equal(molecule.atoms, 4);
  assert.equal(molecule.bonds, 3);
  assert.equal(molecule.stereocenters, 1);
  assert.equal(molecule.aromaticRings, 0);
  assert.equal(molecule.repeatUnits, 0);

  const aromatic = S.smilesSummary('c1ccccc1');
  assert.equal(aromatic.kind, 'molecule');
  assert.equal(aromatic.aromaticRings, 1);
  assert.equal(aromatic.atoms, 6);

  const polymer = S.smilesSummary('(*CC*)n');
  assert.equal(polymer.repeatUnits, 1);
  assert.equal(polymer.atoms, 4);

  const reaction = S.smilesSummary('CCO.O>[H+]>CC=O.O');
  assert.equal(reaction.kind, 'reaction');
  assert.equal(reaction.reactants, 2);
  assert.equal(reaction.products, 2);
  assert.equal(reaction.reagents, 1);
  assert.equal(reaction.components, 5);
  assert.equal(reaction.atoms, 3 + 1 + 1 + 3 + 1);

  const resonance = S.smilesSummary('C1=CC=CC=C1<->C1C=CC=CC=1');
  assert.equal(resonance.kind, 'resonance');
  assert.equal(resonance.forms, 2);
  assert.equal(resonance.atoms, 6);
});

test('structure layout draws bonds, atoms and aromatic rings', () => {
  const ethanol = layoutStructure('CCO');
  assert.ok(ethanol.w > 0 && ethanol.h > 0 && ethanol.d > 0);
  assert.equal(ethanol.chem.kind, 'molecule');
  assert.equal(ethanol.chem.atoms.length, 3);
  assert.equal(ethanol.ops.filter(op => op.role === 'bond').length, 2);
  const oxygen = ethanol.ops.find(op => op.role === 'chem' && op.text === 'O');
  assert.ok(oxygen);
  assert.ok(oxygen.atomX > 0);

  const benzene = layoutStructure('c1ccccc1');
  assert.equal(benzene.ops.filter(op => op.role === 'aromatic-ring').length, 1);
  assert.equal(benzene.ops.filter(op => op.role === 'bond').length, 6);
  const ringCircle = benzene.ops.find(op => op.role === 'aromatic-ring');
  assert.equal(ringCircle.t, 'circle');
  assert.equal(ringCircle.fill, 'none');
  assert.ok(ringCircle.r > 0);

  const naphthalene = layoutStructure('c1ccc2ccccc2c1');
  assert.equal(naphthalene.ops.filter(op => op.role === 'aromatic-ring').length, 2);

  const aceticAcid = layoutStructure('CC(=O)O');
  const doubleBondLines = aceticAcid.ops.filter(op => op.role === 'bond' && op.order === 2);
  assert.equal(doubleBondLines.length, 2);

  const triple = layoutStructure('C#N');
  assert.equal(triple.ops.filter(op => op.role === 'bond' && op.order === 3).length, 3);
});

test('structure layout renders wedges, dashes and tetrahedral centres', () => {
  const wedgeForm = layoutStructure('[C@H](F)(Cl)Br');
  const dashForm = layoutStructure('[C@@H](F)(Cl)Br');
  assert.equal(wedgeForm.ops.filter(op => op.role === 'stereo-wedge').length, 1);
  assert.equal(wedgeForm.ops.filter(op => op.role === 'stereo-hash').length, 0);
  assert.equal(dashForm.ops.filter(op => op.role === 'stereo-hash').length, 1);
  assert.equal(dashForm.ops.filter(op => op.role === 'stereo-wedge').length, 0);

  const wedge = wedgeForm.ops.find(op => op.role === 'stereo-wedge');
  assert.ok(wedge.d.trim().endsWith('Z'));
  assert.notEqual(wedge.fill, 'none');
  const dash = dashForm.ops.find(op => op.role === 'stereo-hash');
  assert.equal((dash.d.match(/M /g) || []).length, 6);
  assert.equal(dash.fill, 'none');

  const fourSubstituents = layoutStructure('[C@](F)(Cl)(Br)I');
  assert.equal(fourSubstituents.ops.filter(op => op.role === 'stereo-wedge').length, 1);
  assert.equal(fourSubstituents.ops.filter(op => op.role === 'stereo-hash').length, 1);

  const labels = wedgeForm.ops.filter(op => op.role === 'chem').map(op => op.text);
  for (const label of ['F', 'Cl', 'Br', 'H']) assert.ok(labels.includes(label), label);

  const svg = renderLayoutSvg(wedgeForm, { pxPerEm: 30, padding: 0.2 });
  assert.ok(svg.includes('<svg') && svg.includes('</svg>'));
  assert.ok(svg.includes('<path'));
  assert.ok(svg.includes('fill='));

  const enantiomers = [wedgeForm, dashForm].map(box => box.ops.find(op => op.role === 'stereo-wedge' || op.role === 'stereo-hash').role);
  assert.deepEqual(enantiomers, ['stereo-wedge', 'stereo-hash']);
});

test('double bond layout honours cis and trans directional bonds', () => {
  const cases = [
    ['F/C=C/F', false],
    ['F/C=C\\F', true],
    ['C(/F)=C/F', true],
    ['C(/F)=C\\F', false],
  ];
  for (const [source, expectedCis] of cases) {
    const layout = layoutStructure(source);
    const atoms = layout.chem.atoms;
    const fluorines = atoms.filter(a => a.element === 'F');
    const carbons = atoms.filter(a => a.element === 'C');
    assert.equal(fluorines.length, 2, source);
    assert.equal(carbons.length, 2, source);
    const sx = sideOf(atoms, carbons[0], carbons[1], fluorines[0]);
    const sy = sideOf(atoms, carbons[0], carbons[1], fluorines[1]);
    assert.notEqual(sx, 0, source);
    assert.notEqual(sy, 0, source);
    assert.equal(sx * sy > 0, expectedCis, source);
  }
});

test('polymer repeat units render brackets and count labels', () => {
  const repeat = layoutStructure('(*CC*)n');
  assert.equal(repeat.ops.filter(op => op.role === 'polymer-bracket').length, 2);
  assert.deepEqual(repeat.ops.filter(op => op.role === 'polymer-bracket').map(op => op.side).sort(), ['left', 'right']);
  const count = repeat.ops.find(op => op.repeat === true);
  assert.equal(count.text, 'n');
  assert.ok(repeat.ops.filter(op => op.role === 'chem').some(op => op.text === '*'));
  assert.equal(repeat.chem.repeats.length, 1);
  assert.equal(repeat.chem.atoms.length, 4);

  const numeric = layoutStructure('(CC)2');
  const numericCount = numeric.ops.find(op => op.repeat === true);
  assert.equal(numericCount.text, '2');

  const svg = renderLayoutSvg(repeat, { pxPerEm: 30, padding: 0.2 });
  assert.ok(svg.includes('<svg'));
  assert.ok(svg.includes('<text'));
});

test('reaction schemes and resonance series lay out with arrows', () => {
  const reaction = layoutStructure('CCO>>CC=O');
  assert.equal(reaction.chem.kind, 'reaction');
  assert.equal(reaction.chem.reactants, 1);
  assert.equal(reaction.chem.products, 1);
  assert.equal(reaction.ops.filter(op => op.role === 'reaction-arrow').length, 1);
  assert.equal(reaction.ops.filter(op => op.role === 'stereo-wedge').length, 0);
  assert.ok(reaction.w > layoutStructure('CCO').w);

  const catalysed = layoutStructure('CCO.O>[H+]>CC=O.O');
  assert.equal(catalysed.chem.reagents, 1);
  assert.equal(catalysed.ops.filter(op => op.role === 'reaction-arrow').length, 1);
  assert.equal(catalysed.ops.filter(op => op.role === 'chem' && op.text === '+' && op.atom == null).length, 2);
  const chargeText = catalysed.ops.filter(op => op.role === 'chem' && op.charge === true);
  assert.ok(chargeText.length >= 1);
  assert.ok(catalysed.ops.some(op => op.role === 'chem' && op.text === 'H'));
  assert.ok(catalysed.h > reaction.h);

  const resonance = layoutStructure('C1=CC=CC=C1<->C1C=CC=CC=1');
  assert.equal(resonance.chem.kind, 'resonance');
  assert.equal(resonance.chem.forms, 2);
  assert.equal(resonance.ops.filter(op => op.role === 'resonance-arrow').length, 1);
  assert.ok(resonance.w > layoutStructure('C1=CC=CC=C1').w);

  for (const source of ['CCO>>CC=O', 'CCO.O>[H+]>CC=O.O', 'C1=CC=CC=C1<->C1C=CC=CC=1']) {
    const box = layoutStructure(source);
    const svg = renderLayoutSvg(box, { pxPerEm: 28, padding: 0.2 });
    assert.ok(svg.startsWith('<svg') && svg.includes('</svg>'), source);
    assert.ok(svg.includes('viewBox='), source);
  }
});

test('chem-structure nodes render through layoutMath and fall back on malformed input', () => {
  const samples = [
    'CCO',
    'c1ccccc1',
    '[C@H](F)(Cl)Br',
    'F/C=C/F',
    '(*CC*)n',
    'CCO>>CC=O',
    'C1=CC=CC=C1<->C1C=CC=CC=1',
  ];
  for (const source of samples) {
    const doc = A.createMath([A.chemStructure(source)]);
    const layout = layoutMath(doc, { editing: true });
    assert.ok(layout.w > 0 && layout.h >= 0 && layout.d >= 0, source);
    assert.ok(layout.ops.length > 0, source);
    const svg = renderMathSvg(doc, { fontSize: 24, editing: false }).svg;
    assert.ok(svg.startsWith('<svg') && svg.includes('viewBox=') && svg.includes('</svg>'), source);
    assert.ok(svg.includes('aria-label='), source);
    const bounds = boxBounds(layout, 0.2);
    assert.ok(bounds.width > 0 && bounds.height > 0, source);
  }

  const malformed = layoutStructure('C1CC');
  assert.equal(malformed.ops.filter(op => op.role === 'bond').length, 0);
  const textOps = malformed.ops.filter(op => op.t === 'text').map(op => op.text);
  assert.ok(textOps.includes('C1CC'));
  assert.ok(malformed.w > 0);

  const empty = layoutStructure('');
  assert.equal(empty.w, 0);
});

test('chemistry module re-exports the structure helpers used by the panels', () => {
  assert.equal(typeof C.parseSmiles, 'function');
  assert.equal(typeof C.parseSmilesReaction, 'function');
  assert.equal(typeof C.smilesSummary, 'function');
  assert.equal(typeof C.resonanceForms, 'function');
  assert.equal(typeof C.graphToSmiles, 'function');
  assert.equal(typeof C.findAromaticRings, 'function');
  assert.equal(typeof C.stereoCenters, 'function');
  const summary = C.smilesSummary('CCO>>CC=O');
  assert.equal(summary.kind, 'reaction');
  near(summary.atoms, 6);
});

test('chemfig round-trips structure, reaction and resonance SMILES through the editor', () => {
  const samples = [
    'CCO',
    'c1ccccc1',
    '[C@H](F)(Cl)Br',
    'F/C=C/F',
    '(*CC*)n',
    'CCO>>CC=O',
    'C1=CC=CC=C1<->C1C=CC=CC=1',
  ];
  for (const source of samples) {
    const latex = `\\chemfig{${source}}`;
    const doc = parseLatex(latex).doc;
    assert.equal(toLatex(doc), latex, source);
    const layout = layoutMath(doc, { editing: false });
    assert.ok(layout.w > 0 && layout.ops.length > 0, source);
    const svg = renderMathSvg(doc, { fontSize: 24, editing: false }).svg;
    assert.ok(svg.startsWith('<svg') && svg.includes('</svg>'), source);
  }
  assert.equal(detectChemKind('CCO>>CC=O'), 'smiles');
  assert.equal(detectChemKind('C1=CC=CC=C1<->C1C=CC=CC=1'), 'smiles');
  assert.equal(detectChemKind('[C@H](F)(Cl)Br'), 'smiles');
  assert.equal(detectChemKind('(*CC*)n'), 'smiles');
  assert.equal(detectChemKind('c1ccccc1'), 'smiles');
  assert.equal(detectChemKind('C1=CC=CC=C1'), 'smiles');
  assert.equal(detectChemKind('H2SO4'), 'formula');
  assert.equal(detectChemKind('2H2 + O2 -> 2H2O'), 'reaction');
  assert.equal(detectChemKind('H2 + I2 <-> 2HI'), 'reaction');
});

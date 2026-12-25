import test from 'node:test';
import assert from 'node:assert/strict';
import * as B from '../../app/js/core/balance-core.js';
import * as O from '../../app/js/core/oxidation.js';
import * as C from '../../app/js/core/chemistry.js';
import * as CALC from '../../app/js/core/chem-calculator.js';
import * as RB from '../../app/js/core/reaction-balance.js';
import * as T from '../../app/js/core/thermo.js';
import * as S from '../../app/js/core/stoichiometry/equation.js';

const UNDERDETERMINED = [
  ['Cu + HNO3 -> Cu(NO3)2 + NO + NO2 + H2O', [2, 6, 2, 1, 1, 3], 2],
  ['Fe + O2 -> FeO + Fe2O3 + Fe3O4', [6, 4, 1, 1, 1], 3],
  ['P + O2 -> P2O3 + P2O5 + P4O10', [8, 9, 1, 1, 1], 3],
  ['N2 + O2 -> NO + NO2 + N2O', [2, 2, 1, 1, 1], 3],
  ['HNO3 + P4 + H2O -> H3PO4 + NO + NO2', [8, 1, 2, 4, 6, 2], 2],
  ['FeS + O2 -> Fe2O3 + SO2 + FeO', [3, 5, 1, 3, 1], 2],
  ['C + O2 -> CO + CO2', [3, 2, 2, 1], 2],
  ['S + O2 -> SO2 + SO3', [3, 4, 1, 2], 2],
  ['P + O2 -> P2O3 + P2O5', [4, 4, 1, 1], 2],
  ['Cl2 + NaOH -> NaCl + NaClO + NaClO3 + H2O', [4, 8, 6, 1, 1, 4], 2],
  ['Cu + HNO3 -> Cu(NO3)2 + NO + NO2 + N2O + H2O', [6, 16, 6, 1, 1, 1, 8], 3],
];

function conservation(equation) {
  const parsed = O.parseEquationStrict(equation);
  const totals = {};
  let charge = 0;
  for (const [sign, side] of [[-1, parsed.left], [1, parsed.right]]) {
    for (const sp of side) {
      const coeff = sp.coeff.toNumber();
      for (const [el, count] of Object.entries(sp.parsed.elements)) {
        totals[el] = (totals[el] || 0) + sign * coeff * count;
      }
      charge += sign * coeff * sp.parsed.chargeFraction.toNumber();
    }
  }
  return { totals, charge };
}

test('balance core picks the unique solution and rejects infeasible systems', () => {
  const unique = B.chooseBalance([[1, -2]]);
  assert.equal(unique.ok, true);
  assert.deepEqual(unique.coefficients, [2n, 1n]);
  assert.equal(unique.underdetermined, false);
  assert.equal(unique.degreesOfFreedom, 1);
  assert.deepEqual(unique.alternatives, []);
  assert.equal(B.chooseBalance([[1, 0], [0, 1]]).code, 'no_nullspace');
  const impossible = B.chooseBalance([[1, 1, 1]]);
  assert.equal(impossible.ok, false);
  assert.equal(impossible.code, 'no_positive_solution');
});

test('balance core minimises total formula units and lists alternatives', () => {
  const result = B.chooseBalance([[1, 1, -1, -1]]);
  assert.equal(result.ok, true);
  assert.deepEqual(result.coefficients, [1n, 1n, 1n, 1n]);
  assert.equal(result.underdetermined, true);
  assert.equal(result.degreesOfFreedom, 3);
  assert.equal(result.selectionRule, B.SELECTION_RULE);
  assert.ok(result.alternatives.length > 0);
  for (const alt of result.alternatives) {
    assert.ok(alt.every((v) => v > 0n));
    assert.notDeepEqual(alt, result.coefficients);
  }
});

test('balance core honours a chemically preferred candidate', () => {
  const minimal = B.chooseBalance([[1, 1, -1, -1]]).coefficients;
  const preferred = B.chooseBalance([[1, 1, -1, -1]], { preferred: [[2, 2, 1, 3]] });
  assert.deepEqual(preferred.coefficients, [2n, 2n, 1n, 3n]);
  assert.equal(preferred.selectionRule, B.HALF_REACTION_RULE);
  assert.ok(preferred.alternatives.some((v) => v.every((x, i) => x === minimal[i])));
  const invalid = B.chooseBalance([[1, 1, -1, -1]], { preferred: [[1, 1, 2, 3]] });
  assert.deepEqual(invalid.coefficients, minimal);
  assert.equal(invalid.selectionRule, B.SELECTION_RULE);
});

test('alignPreferred matches species signatures and rejects incomplete candidates', () => {
  const targets = [
    ['left', B.speciesSignature({ H: 2, O: 2 }, 0)],
    ['right', B.speciesSignature({ H: 2, O: 1 }, 0)],
  ];
  const aligned = B.alignPreferred(
    [['left', B.speciesSignature({ O: 2, H: 2 }, 0), 2], ['right', B.speciesSignature({ H: 2, O: 1 }, 0), 1]],
    targets,
  );
  assert.deepEqual(aligned.map((v) => v.toString()), ['2', '1']);
  assert.equal(B.alignPreferred([['left', 'H2|0', 1]], targets), null);
});

test('underdetermined reactions balance deterministically across every engine', () => {
  for (const [equation, expected, degrees] of UNDERDETERMINED) {
    const ox = O.balanceChemicalEquation(equation);
    assert.equal(ox.ok, true, equation);
    assert.deepEqual(ox.coefficients, expected, equation);
    assert.equal(ox.verified, true, equation);
    assert.equal(ox.underdetermined, true, equation);
    assert.equal(ox.degreesOfFreedom, degrees, equation);
    assert.equal(ox.selectionRule, 'smallest-total-coefficients', equation);
    assert.ok(ox.alternatives.length >= 1 && ox.alternatives.length <= 4, equation);
    assert.equal(ox.alternatives.length, ox.alternativeCoefficients.length, equation);
    for (let i = 0; i < ox.alternatives.length; i++) {
      const alt = ox.alternativeCoefficients[i];
      assert.notDeepEqual(alt, expected, equation);
      assert.ok(alt.every((v) => v > 0), equation);
      const { totals, charge } = conservation(ox.alternatives[i]);
      assert.ok(Object.values(totals).every((v) => Math.abs(v) < 1e-9), ox.alternatives[i]);
      assert.ok(Math.abs(charge) < 1e-9, ox.alternatives[i]);
    }
    assert.deepEqual(C.balanceChemicalEquation(equation).coefficients, expected, equation);
    assert.equal(C.balanceChemicalEquation(equation).underdetermined, true, equation);
    assert.deepEqual(CALC.balanceReaction(equation).coefficients, expected, equation);
    assert.equal(CALC.balanceReaction(equation).underdetermined, true, equation);
    assert.deepEqual(RB.balanceEquation(equation).coefficients, expected, equation);
    assert.equal(RB.balanceEquation(equation).underdetermined, true, equation);
    assert.deepEqual(T.balanceReaction(equation).coefficients, expected, equation);
    assert.equal(T.balanceReaction(equation).underdetermined, true, equation);
    assert.deepEqual(S.balanceEquation(equation).coefficients, expected, equation);
    assert.equal(S.balanceEquation(equation).underdetermined, true, equation);
  }
});

test('redox engine prefers the paired half-reactions for a mixed peroxide system', () => {
  const equation = 'H2O2 + MnO4^- + H+ -> Mn^2+ + O2 + H2O';
  const ox = O.balanceChemicalEquation(equation);
  assert.equal(ox.ok, true);
  assert.deepEqual(ox.coefficients, [5, 2, 6, 2, 5, 8]);
  assert.equal(ox.selectionRule, 'half-reaction-preference');
  assert.equal(ox.degreesOfFreedom, 2);
  assert.ok(ox.alternativeCoefficients.some((v) => v.join(',') === '1,2,6,2,3,4'));
  const redox = O.balanceRedoxEquation(equation, { medium: 'acidic' });
  assert.equal(redox.ok, true);
  assert.equal(redox.method, 'half-reactions');
  assert.equal(redox.underdetermined, true);
  assert.equal(redox.equation, '5H2O2 + 2MnO4^- + 6H^+ -> 5O2 + 2Mn^2+ + 8H2O');
  for (const module of [C, CALC, RB, T, S]) {
    const fn = module === C ? C.balanceChemicalEquation
      : module === CALC ? CALC.balanceReaction
      : module === RB ? RB.balanceEquation
      : module === T ? T.balanceReaction
      : S.balanceEquation;
    assert.deepEqual(fn(equation).coefficients, [5, 2, 6, 2, 5, 8]);
  }
});

test('redox balance reports alternatives for underdetermined ionic systems', () => {
  const result = O.balanceRedoxEquation('Cu + HNO3 -> Cu(NO3)2 + NO + NO2 + H2O', { medium: 'acidic' });
  assert.equal(result.ok, true);
  assert.equal(result.method, 'linear-system');
  assert.deepEqual(result.coefficients, [2, 6, 2, 1, 1, 3]);
  assert.equal(result.underdetermined, true);
  assert.equal(result.degreesOfFreedom, 2);
  assert.ok(result.alternatives.length > 0);
});

test('impossible reactions still fail with a clear error', () => {
  assert.equal(O.balanceChemicalEquation('H2 + O2 -> H2O + CO2').ok, false);
  assert.equal(RB.tryBalanceEquation('H2 + O2 -> H2O + CO2').ok, false);
  assert.throws(() => C.balanceChemicalEquation('H2 + O2 -> H2O + CO2'), /positive coefficients/);
  assert.throws(() => S.balanceEquation('H2 + O2 -> H2O + CO2'));
  assert.throws(() => T.balanceReaction('H2 + O2 -> H2O + CO2'));
});

test('balancing half-reactions still rejects two redox couples', () => {
  assert.equal(O.balanceHalfReaction('MnO4^- + Fe^2+ -> Mn^2+ + Fe^3+', { medium: 'acidic' }).ok, false);
});

import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {
  parseNumberLiteral, parseComplexLiteral, formatComplex, canonicalText,
  evaluateExpression, equivalentExpressions, xorshift32, matchResult,
} from '../index.js';

const parity = JSON.parse(fs.readFileSync(new URL('../../fixtures/parity.json', import.meta.url), 'utf8'));

test('number literal parsing matches shared parity cases', () => {
  for (const item of parity.literals) {
    assert.equal(parseNumberLiteral(item.input).toString(), item.value, item.input);
  }
});

test('complex literal parsing matches shared parity cases', () => {
  for (const item of parity.complexLiterals) {
    const value = parseComplexLiteral(item.input);
    assert.equal(value.re.toString(), item.re, item.input);
    assert.equal(value.im.toString(), item.im, item.input);
    const round = parseComplexLiteral(formatComplex(value.re, value.im));
    assert.equal(round.re.toString(), item.re, item.input);
    assert.equal(round.im.toString(), item.im, item.input);
  }
});

test('canonical text normalization matches shared parity cases', () => {
  for (const item of parity.canonicalText) {
    assert.equal(canonicalText(item.input), item.expected, item.input);
  }
});

test('expression evaluator matches shared parity cases', () => {
  for (const item of parity.expressions) {
    const value = evaluateExpression(item.input, item.env);
    const scale = Math.max(1, Math.abs(item.value));
    assert.ok(Math.abs(value - item.value) <= 1e-12 * scale, `${item.input}: expected ${item.value}, got ${value}`);
  }
});

test('deterministic PRNG matches shared parity values', () => {
  const rng = xorshift32(parity.prng.seed);
  const values = parity.prng.values.map(() => rng());
  assert.deepEqual(values, parity.prng.values);
});

test('expression equivalence verdicts match shared parity cases', () => {
  for (const item of parity.equivalenceVerdicts) {
    const result = equivalentExpressions(item.expected, item.actual, item.options);
    assert.equal(result.ok, item.pass, `${item.expected} vs ${item.actual}: ${result.reason ?? ''}`);
  }
});

test('matcher verdicts match shared parity cases', () => {
  for (const item of parity.matcherVerdicts) {
    const result = matchResult(item.actual, item.matcher, {});
    assert.equal(result.pass, item.pass, `${JSON.stringify(item.actual)} against ${JSON.stringify(item.matcher)}: ${(result.failures ?? []).join('; ')}`);
  }
});

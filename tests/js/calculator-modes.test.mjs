import test from 'node:test';
import assert from 'node:assert/strict';

import {
  MODE_IDS, MODE_DEFINITIONS, MODE_STATE_VERSION, MODE_STORAGE_KEY, ModeError,
  ANGLE_UNITS, getAngleUnit, angleToRadians, radiansToAngle,
  getModeDefinition, isModeId, coerceModeValue, modeOption,
  modeShortLabel, modeValueLabel, modeAdjective, modeActionLabel, nextModeValue,
  createModeState, normalizeModes, modesEqual, validateModeState,
  setMode, cycleMode, toggleMode, resetModes, modeSummary,
  serializeModes, parseModes, saveModes, loadModes, createModeStore,
} from '../../app/js/core/calculator/modes.js';

function memoryStorage(initial = {}) {
  const map = new Map(Object.entries(initial));
  return {
    getItem: key => (map.has(key) ? map.get(key) : null),
    setItem: (key, value) => { map.set(key, String(value)); },
    removeItem: key => { map.delete(key); },
    dump: () => Object.fromEntries(map),
  };
}

test('mode schema defines the complete calculator state in a stable order', () => {
  assert.deepEqual(MODE_IDS, [
    'angleUnit', 'resultMode', 'precision', 'numberFormat',
    'complexMode', 'complexFormat', 'baseMode', 'wordSize',
  ]);
  assert.equal(MODE_DEFINITIONS.length, MODE_IDS.length);
  const state = createModeState();
  assert.deepEqual(state, {
    angleUnit: 'deg',
    resultMode: 'exact',
    precision: 12,
    numberFormat: 'normal',
    complexMode: false,
    complexFormat: 'rectangular',
    baseMode: 'dec',
    wordSize: 32,
  });
  assert.ok(Object.isFrozen(state));
  assert.ok(Object.isFrozen(MODE_DEFINITIONS[0].options[0]));
  assert.equal(isModeId('angleUnit'), true);
  assert.equal(isModeId('nope'), false);
  assert.equal(getModeDefinition('baseMode').type, 'enum');
  assert.throws(() => getModeDefinition('nope'), err => err instanceof ModeError && err.code === 'UNKNOWN_MODE');
});

test('angle units convert to and from radians', () => {
  assert.equal(ANGLE_UNITS.deg.short, 'DEG');
  assert.ok(Math.abs(angleToRadians(180, 'deg') - Math.PI) < 1e-15);
  assert.ok(Math.abs(angleToRadians(200, 'grad') - Math.PI) < 1e-15);
  assert.equal(angleToRadians(2, 'rad'), 2);
  assert.ok(Math.abs(radiansToAngle(Math.PI / 2, 'deg') - 90) < 1e-12);
  assert.ok(Math.abs(radiansToAngle(Math.PI / 2, 'grad') - 100) < 1e-12);
  assert.equal(getAngleUnit('rad').plural, 'radians');
  assert.throws(() => getAngleUnit('turn'), err => err.code === 'INVALID_ANGLE_UNIT');
  assert.throws(() => angleToRadians(1, 'turn'), err => err.code === 'INVALID_ANGLE_UNIT');
});

test('mode values coerce canonical names, short labels and numbers', () => {
  assert.equal(coerceModeValue('angleUnit', 'DEG'), 'deg');
  assert.equal(coerceModeValue('angleUnit', ' rad '), 'rad');
  assert.equal(coerceModeValue('numberFormat', 'SCI'), 'scientific');
  assert.equal(coerceModeValue('numberFormat', 'engineering'), 'engineering');
  assert.equal(coerceModeValue('complexFormat', 'POLAR'), 'polar');
  assert.equal(coerceModeValue('baseMode', 'hex'), 'hex');
  assert.equal(coerceModeValue('wordSize', '64'), 64);
  assert.equal(coerceModeValue('wordSize', 8), 8);
  assert.equal(coerceModeValue('precision', '10'), 10);
  assert.equal(coerceModeValue('complexMode', true), true);
  assert.equal(coerceModeValue('complexMode', false), false);
  assert.equal(coerceModeValue('complexMode', 'yes'), true);
  assert.equal(coerceModeValue('complexMode', '0'), false);
  assert.equal(coerceModeValue('complexMode', 1), true);
  for (const [id, value] of [
    ['angleUnit', 'turn'], ['precision', 0], ['precision', 16], ['precision', 2.5],
    ['precision', 'abc'], ['precision', NaN], ['wordSize', 12], ['complexMode', 'sometimes'],
    ['baseMode', 'ternary'],
  ]) {
    assert.throws(() => coerceModeValue(id, value),
      err => err instanceof ModeError && err.code === 'INVALID_MODE_VALUE' && err.id === id,
      `${id}=${String(value)}`);
  }
});

test('mode labels describe current and next values', () => {
  assert.equal(modeShortLabel('angleUnit', 'deg'), 'DEG');
  assert.equal(modeShortLabel('complexMode', false), 'REAL');
  assert.equal(modeShortLabel('complexMode', true), 'COMPLEX');
  assert.equal(modeShortLabel('precision', 8), '8 DIG');
  assert.equal(modeShortLabel('wordSize', 64), '64-BIT');
  assert.equal(modeValueLabel('angleUnit', 'grad'), 'Gradians');
  assert.equal(modeValueLabel('complexMode', false), 'Real');
  assert.equal(modeValueLabel('precision', 10), '10 significant digits');
  assert.equal(modeAdjective('angleUnit', 'rad'), 'radians');
  assert.equal(modeAdjective('complexMode', true), 'complex numbers allowed');
  assert.equal(modeOption('baseMode', 'hex').radix, 16);
  assert.equal(modeOption('precision', 12), null);
  assert.equal(modeActionLabel('angleUnit', 'deg'), 'Angle unit: degrees. Activate for radians.');
  assert.equal(modeActionLabel('numberFormat', 'engineering'), 'Number format: engineering notation. Activate for normal notation.');
  assert.equal(modeActionLabel('complexMode', false), 'Complex numbers: real numbers only. Activate for complex numbers allowed.');
  assert.equal(modeActionLabel('precision', 15), 'Precision: 15 significant digits. Activate for 6 significant digits.');
});

test('mode cycling follows definition order and precision presets', () => {
  assert.equal(nextModeValue('angleUnit', 'deg'), 'rad');
  assert.equal(nextModeValue('angleUnit', 'grad'), 'deg');
  assert.equal(nextModeValue('angleUnit', 'deg', -1), 'grad');
  assert.equal(nextModeValue('baseMode', 'hex'), 'dec');
  assert.equal(nextModeValue('complexMode', false), true);
  assert.equal(nextModeValue('complexMode', true), false);
  assert.equal(nextModeValue('precision', 12), 15);
  assert.equal(nextModeValue('precision', 15), 6);
  assert.equal(nextModeValue('precision', 12, -1), 10);
  assert.equal(nextModeValue('precision', 7), 8);
  assert.equal(nextModeValue('precision', 7, -1), 6);
  assert.equal(nextModeValue('precision', 2), 6);

  let state = createModeState();
  state = cycleMode(state, 'resultMode');
  assert.equal(state.resultMode, 'decimal');
  state = cycleMode(state, 'resultMode');
  assert.equal(state.resultMode, 'exact');
  state = cycleMode(state, 'baseMode', { direction: -1 });
  assert.equal(state.baseMode, 'hex');
  const toggled = toggleMode(createModeState(), 'complexMode');
  assert.equal(toggled.complexMode, true);
  assert.equal(toggleMode(toggled, 'complexMode').complexMode, false);
  assert.throws(() => toggleMode(createModeState(), 'angleUnit'), err => err.code === 'INVALID_MODE_TYPE');
});

test('setMode is immutable and leaves unchanged states untouched', () => {
  const base = createModeState();
  const next = setMode(base, 'angleUnit', 'RAD');
  assert.equal(next.angleUnit, 'rad');
  assert.equal(base.angleUnit, 'deg');
  assert.notEqual(next, base);
  assert.ok(Object.isFrozen(next));
  const same = setMode(base, 'angleUnit', 'deg');
  assert.equal(same, base);
  assert.throws(() => setMode(base, 'precision', 99), err => err.code === 'INVALID_MODE_VALUE');
  assert.throws(() => setMode(base, 'unknown', 1), err => err.code === 'UNKNOWN_MODE');
  assert.equal(modesEqual(base, normalizeModes({ angleUnit: 'deg' })), true);
  assert.equal(modesEqual(base, next), false);
});

test('normalization and validation are forgiving on load and strict on demand', () => {
  const normalized = normalizeModes({ angleUnit: 'rad', precision: 99, complexMode: 'maybe', bogus: true, wordSize: 16 });
  assert.equal(normalized.angleUnit, 'rad');
  assert.equal(normalized.precision, 12);
  assert.equal(normalized.complexMode, false);
  assert.equal(normalized.wordSize, 16);
  assert.equal('bogus' in normalized, false);
  assert.deepEqual(normalizeModes(null), resetModes());
  assert.deepEqual(normalizeModes([]), resetModes());
  assert.equal(validateModeState(createModeState()).ok, true);
  const bad = validateModeState({ angleUnit: 'turn', precision: 12, extra: 1 });
  assert.equal(bad.ok, false);
  assert.ok(bad.errors.some(e => e.id === 'angleUnit'));
  assert.ok(bad.errors.some(e => e.id === 'baseMode'));
  assert.ok(bad.errors.some(e => e.id === 'extra'));
  assert.equal(validateModeState(null).ok, false);
});

test('summary and serialization round-trip canonically', () => {
  const state = cycleMode(createModeState(), 'angleUnit');
  assert.equal(modeSummary(state), 'RAD · EXACT · 12 DIG · NORMAL · REAL · RECT · DEC · 32-BIT');
  assert.equal(modeSummary({ angleUnit: 'bogus' }), 'DEG · EXACT · 12 DIG · NORMAL · REAL · RECT · DEC · 32-BIT');
  const text = serializeModes(state);
  const payload = JSON.parse(text);
  assert.equal(payload.version, MODE_STATE_VERSION);
  assert.deepEqual(Object.keys(payload), ['version', ...MODE_IDS]);
  assert.deepEqual(parseModes(text), state);
  assert.deepEqual(parseModes(payload), state);
  assert.deepEqual(parseModes(''), resetModes());
  assert.deepEqual(parseModes(null), resetModes());
  assert.throws(() => parseModes('{nope'), err => err instanceof ModeError && err.code === 'INVALID_SERIALIZED_STATE');
  assert.throws(() => parseModes('[]'), err => err.code === 'INVALID_SERIALIZED_STATE');
  assert.equal(serializeModes({ ...state, precision: 1000 }), serializeModes(state));
});

test('persistence helpers tolerate missing or failing storage', () => {
  const storage = memoryStorage();
  const state = setMode(createModeState(), 'baseMode', 'hex');
  assert.equal(saveModes(state, storage), true);
  assert.equal(storage.getItem(MODE_STORAGE_KEY), serializeModes(state));
  assert.deepEqual(loadModes(storage), state);
  assert.equal(saveModes(state, null), false);
  assert.deepEqual(loadModes(null), resetModes());
  assert.deepEqual(loadModes(memoryStorage({ [MODE_STORAGE_KEY]: 'not json' })), resetModes());
  const failing = {
    getItem() { throw new Error('denied'); },
    setItem() { throw new Error('denied'); },
  };
  assert.equal(saveModes(state, failing), false);
  assert.deepEqual(loadModes(failing), resetModes());
  assert.equal(saveModes(state, storage, 'custom.key'), true);
  assert.equal(JSON.parse(storage.getItem('custom.key')).baseMode, 'hex');
});

test('observable mode store notifies, persists and resets', () => {
  const storage = memoryStorage();
  const store = createModeStore({ angleUnit: 'rad', precision: 8 }, { storage, persist: true, storageKey: 'test.modes' });
  assert.equal(store.getMode('angleUnit'), 'rad');
  assert.equal(store.getMode('precision'), 8);
  assert.throws(() => store.getMode('nope'), err => err.code === 'UNKNOWN_MODE');
  assert.equal(JSON.parse(storage.getItem('test.modes')).angleUnit, 'rad');

  const events = [];
  const unsubscribe = store.subscribe((state, previous, change) => {
    events.push({ state, previous, change });
  });
  store.set('angleUnit', 'grad');
  assert.equal(events.length, 1);
  assert.deepEqual(events[0].change, { id: 'angleUnit', value: 'grad', previous: 'rad' });
  assert.equal(events[0].previous.angleUnit, 'rad');
  // Setting the same value must not notify.
  store.set('angleUnit', 'grad');
  assert.equal(events.length, 1);
  store.cycle('angleUnit');
  assert.equal(store.getMode('angleUnit'), 'deg');
  store.toggle('complexMode');
  assert.equal(store.getMode('complexMode'), true);
  store.set('complexMode', false);
  assert.equal(events.length, 4);

  store.replace({ baseMode: 'bin', wordSize: 8 }, { silent: true });
  assert.equal(events.length, 4);
  assert.equal(store.getMode('baseMode'), 'bin');
  assert.equal(store.getMode('wordSize'), 8);

  unsubscribe();
  store.set('precision', 10);
  assert.equal(events.length, 4);
  assert.equal(JSON.parse(storage.getItem('test.modes')).precision, 10);

  const reset = store.reset();
  assert.equal(reset.baseMode, 'dec');
  assert.equal(reset.wordSize, 32);
  assert.equal(store.summary(), modeSummary(createModeState()));
  assert.deepEqual(store.toJSON(), createModeState());

  // A fresh store loads what persistence saved.
  storage.setItem('test.modes', serializeModes(setMode(createModeState(), 'numberFormat', 'scientific')));
  const loaded = createModeStore(null, { storage, persist: true, storageKey: 'test.modes' });
  assert.equal(loaded.getMode('numberFormat'), 'scientific');

  const ephemeral = createModeStore(null, { persist: false });
  assert.deepEqual(ephemeral.get(), createModeState());
  assert.throws(() => store.subscribe('nope'), TypeError);
});

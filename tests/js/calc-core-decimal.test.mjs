import test from 'node:test';
import assert from 'node:assert/strict';

import {
  Decimal, DecimalContext, defaultContext, roundDecimal, roundRaw, pow10, digitCount,
  piAt, eAt, ln2At, ln10At, MAX_EXPONENT,
} from '../../app/js/core/calculator/decimal.js';
import { Rational } from '../../app/js/core/calculator/rational.js';
import { CalcError } from '../../app/js/core/calculator/errors.js';

const D = (s) => Decimal.fromString(s);
const ctx20 = new DecimalContext({ precision: 20 });
const ctx60 = new DecimalContext({ precision: 60 });
const ctx80 = new DecimalContext({ precision: 80 });

function significant(s, n) {
  const negative = s.startsWith('-');
  const body = s.replace(/^-/, '');
  const [mantissa, expPart] = body.split(/e/i);
  const digits = mantissa.replace('.', '').replace(/^0+/, '');
  const padded = digits.padEnd(n, '0').slice(0, n);
  return (negative ? '-' : '') + padded;
}

function assertMatches(value, ref, digits = 58) {
  assert.equal(significant(value.toString(), digits), significant(ref, digits),
    `value ${value.toString()} does not match reference ${ref}`);
}

// Reference values from 90-digit arbitrary-precision evaluation.
const REFERENCE = {
  'pi': [(ctx, D) => ctx.pi(), '3.141592653589793238462643383279502884197169399375105820974944592307816406286209'],
  'e': [(ctx, D) => ctx.e(), '2.7182818284590452353602874713526624977572470936999595749669676277240766303535476'],
  'ln2': [(ctx, D) => ctx.ln2(), '0.69314718055994530941723212145817656807550013436025525412068000949339362196969472'],
  'ln10': [(ctx, D) => ctx.ln10(), '2.3025850929940456840179914546843642076011014886287729760333279009675726096773525'],
  'sqrt2': [(ctx, D) => ctx.sqrt(D('2')), '1.414213562373095048801688724209698078569671875376948073176679737990732478462107'],
  'cbrt2': [(ctx, D) => ctx.cbrt(D('2')), '1.2599210498948731647672106072782283505702514647015079800819751121552996765139595'],
  'exp1': [(ctx, D) => ctx.exp(D('1')), '2.7182818284590452353602874713526624977572470936999595749669676277240766303535476'],
  'exp2': [(ctx, D) => ctx.exp(D('2')), '7.3890560989306502272304274605750078131803155705518473240871278225225737960790578'],
  'exp-3': [(ctx, D) => ctx.exp(D('-3')), '0.04978706836786394297934241565006177663169959218842321556762772760606066773019955'],
  'exp0.001': [(ctx, D) => ctx.exp(D('0.001')), '1.0010005001667083416680557539930583115630762005807014602285146744603597482514483'],
  'ln3': [(ctx, D) => ctx.ln(D('3')), '1.098612288668109691395245236922525704647490557822749451734694333637494293218609'],
  'ln0.5': [(ctx, D) => ctx.ln(D('0.5')), '-0.69314718055994530941723212145817656807550013436025525412068000949339362196969472'],
  'ln1000': [(ctx, D) => ctx.ln(D('1000')), '6.9077552789821370520539743640530926228033044658863189280999837029027178290320574'],
  'log10_2': [(ctx, D) => ctx.log10(D('2')), '0.30102999566398119521373889472449302676818988146210854131042746112710818927442451'],
  'sin1': [(ctx, D) => ctx.sin(D('1')), '0.84147098480789650665250232163029899962256306079837106567275170999191040439123967'],
  'cos1': [(ctx, D) => ctx.cos(D('1')), '0.54030230586813971740093660744297660373231042061792222767009725538110039477447176'],
  'tan1': [(ctx, D) => ctx.tan(D('1')), '1.5574077246549022305069748074583601730872507723815200383839466056988613971517273'],
  'sin2': [(ctx, D) => ctx.sin(D('2')), '0.90929742682568169539601986591174484270225497144789026837897301153096730154078354'],
  'cos2': [(ctx, D) => ctx.cos(D('2')), '-0.41614683654714238699756822950076218976600077107554489075514997378196493612407917'],
  'tan2': [(ctx, D) => ctx.tan(D('2')), '-2.1850398632615189916433061023136825434320177462276631645629558699667737472091942'],
  'sin10': [(ctx, D) => ctx.sin(D('10')), '-0.54402111088936981340474766185137728168364301291622389157418401261675720964049343'],
  'cos10': [(ctx, D) => ctx.cos(D('10')), '-0.83907152907645245225886394782406483451993016513316854683595373104879258686627077'],
  'sin0.001': [(ctx, D) => ctx.sin(D('0.001')), '0.00099999983333334166666646825397100970015131473480865841900481451027146735163763655'],
  'sin1000': [(ctx, D) => ctx.sin(D('1000')), '0.82687954053200256025588742910921814121272496784778832090812327581949288116500243'],
  'sin1e10': [(ctx, D) => ctx.sin(D('1e10')), '-0.48750602508751069152779429434810604167644731692278688574525453784515856344707479'],
  'asin0.3': [(ctx, D) => ctx.asin(D('0.3')), '0.30469265401539750797200296122752916695456003170677638739297794874647299251203316'],
  'asin0.9999': [(ctx, D) => ctx.asin(D('0.9999')), '1.5566540733173837416350814658220953363741816334585574808661378481674460282054329'],
  'acos0.3': [(ctx, D) => ctx.acos(D('0.3')), '1.2661036727794991112593187304122222751440246679807765230944943474074352106310713'],
  'acos-0.9': [(ctx, D) => ctx.acos(D('-0.9')), '2.6905658417935308059179987474851510579937468860908557928631541600683457402496378'],
  'atan1': [(ctx, D) => ctx.atan(D('1')), '0.78539816339744830961566084581987572104929234984377645524373614807695410157155225'],
  'atan2': [(ctx, D) => ctx.atan(D('2')), '1.1071487177940905030170654601785370400700476454014326466765392074337103389773628'],
  'atan0.01': [(ctx, D) => ctx.atan(D('0.01')), '0.00999966668666523820634011620927954856136935254437663962793941819645655320405878'],
  'sinh1': [(ctx, D) => ctx.sinh(D('1')), '1.1752011936438014568823818505956008151557179813340958702295654130133075673043239'],
  'cosh1': [(ctx, D) => ctx.cosh(D('1')), '1.5430806348152437784779056207570616826015291123658637047374022147107690630492237'],
  'tanh1': [(ctx, D) => ctx.tanh(D('1')), '0.76159415595576488811945828260479359041276859725793655159681050012195324457663848'],
  'sinh0.3': [(ctx, D) => ctx.sinh(D('0.3')), '0.30452029344714261895843526700509522909802423268017972737730396156575717026109256'],
  'cosh0.3': [(ctx, D) => ctx.cosh(D('0.3')), '1.0453385141288604850253090463229121012802754646791860756726140283738554171384473'],
  'tanh0.3': [(ctx, D) => ctx.tanh(D('0.3')), '0.2913126124515909058182212728237659281535968049176121744143124195981916584078336'],
  'asinh1': [(ctx, D) => ctx.asinh(D('1')), '0.88137358701954302523260932497979230902816032826163541075329560865337718422202609'],
  'asinh0.3': [(ctx, D) => ctx.asinh(D('0.3')), '0.29567304756342243910271052973351708245138101183537057808647381265671470803728582'],
  'asinh10': [(ctx, D) => ctx.asinh(D('10')), '2.9982229502979697388465955375964534766070580548773036557344592627530896573521661'],
  'acosh2': [(ctx, D) => ctx.acosh(D('2')), '1.316957896924816708625046347307968444026981971467516479768472256920460185416444'],
  'acosh1.1': [(ctx, D) => ctx.acosh(D('1.1')), '0.44356825438511518913291106635249808664900116609997546389342095580766881611303472'],
  'atanh0.5': [(ctx, D) => ctx.atanh(D('0.5')), '0.54930614433405484569762261846126285232374527891137472586734716681874714660930448'],
  'atanh0.05': [(ctx, D) => ctx.atanh(D('0.05')), '0.050041729278491268245785274238925948523598013052740910828062123582890726953240473'],
  'pow2_05': [(ctx, D) => ctx.pow(D('2'), D('0.5')), '1.414213562373095048801688724209698078569671875376948073176679737990732478462107'],
  'pow2_03': [(ctx, D) => ctx.pow(D('2'), D('0.3')), '1.2311444133449162844993930691677431098761377611008177943370655382461007197193585'],
  'pow10_05': [(ctx, D) => ctx.pow(D('10'), D('0.5')), '3.1622776601683793319988935444327185337195551393252168268575048527925944386392382'],
  'pow2_1_3': [(ctx, D) => ctx.pow(D('2'), ctx.div(D('1'), D('3'))), '1.2599210498948731647672106072782283505702514647015079800819751121552996765139595'],
  'asin0.5': [(ctx, D) => ctx.asin(D('0.5')), '0.52359877559829887307710723054658381403286156656251763682915743205130273438103483'],
  'acos0.5': [(ctx, D) => ctx.acos(D('0.5')), '1.0471975511965977461542144610931676280657231331250352736583148641026054687620697'],
};

test('parsing and canonical form', () => {
  assert.equal(D('0.1').toString(), '0.1');
  assert.equal(D('0.10').toString(), '0.1');
  assert.equal(D('1.50').toString(), '1.5');
  assert.equal(D('0012.3400').toString(), '12.34');
  assert.equal(D('.5').toString(), '0.5');
  assert.equal(D('-.5').toString(), '-0.5');
  assert.equal(D('1e3').toString(), '1000');
  assert.equal(D('1e-3').toString(), '0.001');
  assert.equal(D('1.5E+3').toString(), '1500');
  assert.equal(D('-0.0').toString(), '0');
  assert.equal(D('0.000').toString(), '0');
  const z = D('-0.000');
  assert.equal(z.sign, 1);
  assert.equal(z.coeff, 0n);
  assert.equal(z.exp, 0);
  assert.equal(D('1.50').coeff, 15n);
  assert.equal(D('1.50').exp, -1);
  assert.equal(Decimal.fromBigInt(-123n).toString(), '-123');
  assert.equal(Decimal.fromInt(42).toString(), '42');
  assert.equal(Decimal.fromNumber(0.1).toString(), '0.1');
  assert.equal(Decimal.fromNumber(1e21).toString(), '1000000000000000000000');
  assert.equal(D('1e100').toString(), '1' + '0'.repeat(100));
  assert.equal(D('1e-8').toString(), '0.00000001');
  assert.equal(D('1e-1200').toString(), '1e-1200');
  assert.throws(() => D('abc'), (e) => e instanceof CalcError && e.code === 'invalid_input');
  assert.throws(() => D('1.2.3'), (e) => e.code === 'invalid_input');
  assert.throws(() => Decimal.fromNumber(NaN), (e) => e.code === 'invalid_input');
  assert.throws(() => Decimal.fromNumber(Infinity), (e) => e.code === 'invalid_input');
  assert.throws(() => D('1e10000000000000000000'), (e) => e.code === 'range_error');
});

test('queries, sign and comparison', () => {
  assert.ok(D('0').isZero());
  assert.ok(D('-2.5').isNegative());
  assert.ok(D('2.5').isPositive());
  assert.equal(D('-2.5').signum(), -1);
  assert.equal(D('0').signum(), 0);
  assert.equal(D('2.5').order(), 0);
  assert.equal(D('0.001').order(), -3);
  assert.equal(D('120').order(), 2);
  assert.equal(D('0').order(), -Infinity);
  assert.equal(D('120').digitCount(), 2);
  assert.notEqual(D('120').exp, 2);
  assert.ok(D('5').isInteger());
  assert.ok(D('5.0').isInteger());
  assert.ok(!D('5.5').isInteger());
  assert.equal(D('2.5').neg().toString(), '-2.5');
  assert.equal(D('-2.5').abs().toString(), '2.5');
  assert.equal(D('2.5').abs().toString(), '2.5');
  assert.equal(D('1.5').withExponentShift(3).toString(), '1500');
  assert.equal(D('1.5').withExponentShift(-3).toString(), '0.0015');

  assert.equal(D('0.1').cmp(D('0.2')), -1);
  assert.equal(D('0.2').cmp(D('0.1')), 1);
  assert.equal(D('0.30').cmp(D('0.3')), 0);
  assert.equal(D('-0.2').cmp(D('-0.1')), -1);
  assert.equal(D('-0.1').cmp(D('0.0')), -1);
  assert.equal(D('0').cmp(D('-0.0')), 0);
  assert.ok(D('1.5').eq(D('1.50')));
  assert.ok(D('1.5').lt(D('1.5000000000000000001')));
  assert.ok(D('1e1000').gt(D('9e999')));
  assert.ok(D('-1e1000').lt(D('0')));
  assert.ok(D('1e-1000').lte(D('2e-1000')));
  assert.ok(D('3').gte(D('3.0')));
});

test('exact decimal addition and subtraction', () => {
  assert.equal(ctx20.add(D('0.1'), D('0.2')).toString(), '0.3');
  assert.equal(ctx20.sub(D('1.005'), D('1')).toString(), '0.005');
  assert.equal(ctx20.add(D('-0.1'), D('-0.2')).toString(), '-0.3');
  assert.equal(ctx20.add(D('1.25'), D('-1.25')).toString(), '0');
  assert.equal(ctx20.add(D('0'), D('0')).toString(), '0');
  assert.equal(ctx20.add(D('0'), D('-1.5')).toString(), '-1.5');
  assert.equal(ctx20.sub(D('0'), D('1.5')).toString(), '-1.5');
  assert.equal(ctx60.add(D('1e50'), D('1')).toString(), '100000000000000000000000000000000000000000000000001');
  // 9.99...95 + tiny rounds up to 1e11 at 30 digits
  const c30 = new DecimalContext({ precision: 30 });
  assert.equal(c30.add(D('9.999999999999999999999999999999e10'), D('1e-1000000')).toString(), '100000000000');
  assert.equal(c30.sub(D('9.999999999999999999e10'), D('1e-1000000')).toString(), '99999999999.99999999');
  assert.equal(c30.add(D('9.999999999999999999e10'), D('1e-1000000')).toString(), '99999999999.99999999');
  // giant exponent gaps use the sticky path
  assert.equal(c30.add(D('1e1000000'), D('1')).toString(), '1e+1000000');
  assert.equal(c30.sub(D('1e1000000'), D('1')).toString(), '1e+1000000');
  assert.equal(c30.add(D('1'), D('1e-1000000')).toString(), '1');
  assert.equal(c30.sub(D('1'), D('1e-1000000')).toString(), '1');
  assert.equal(c30.add(D('-1'), D('-1e-1000000')).toString(), '-1');
  assert.equal(c30.sub(D('-1'), D('1e-1000000')).toString(), '-1');
  // directed rounding with an infinitesimal tail
  const up = new DecimalContext({ precision: 20, rounding: 'up' });
  const down = new DecimalContext({ precision: 20, rounding: 'down' });
  const floorCtx = new DecimalContext({ precision: 20, rounding: 'floor' });
  const ceilCtx = new DecimalContext({ precision: 20, rounding: 'ceiling' });
  assert.equal(up.add(D('1'), D('1e-1000000')).toString(), '1.0000000000000000001');
  assert.equal(down.add(D('1'), D('1e-1000000')).toString(), '1');
  assert.equal(ceilCtx.add(D('-1'), D('-1e-1000000')).toString(), '-1');
  assert.equal(floorCtx.add(D('-1'), D('-1e-1000000')).toString(), '-1.0000000000000000001');
  assert.equal(up.add(D('1'), D('-1e-1000000')).toString(), '1');
  assert.equal(down.add(D('1'), D('-1e-1000000')).toString(), '0.99999999999999999999');
  // near-cancellation with a long decimal tail is exact
  const nines = '0.' + '9'.repeat(120);
  assert.ok(up.sub(D('1'), D(nines)).eq(D('1e-120')));
  assert.ok(up.sub(D('1'), D('0.' + '9'.repeat(150))).eq(D('1e-150')));
});

test('multiplication and division are correctly rounded', () => {
  assert.equal(ctx20.mul(D('0.1'), D('0.2')).toString(), '0.02');
  assert.equal(ctx20.mul(D('-1.5'), D('4')).toString(), '-6');
  assert.equal(ctx20.mul(D('1e500000'), D('1e500000')).toString(), '1e+1000000');
  assert.equal(ctx20.mul(D('1e-500000'), D('1e-500000')).toString(), '1e-1000000');
  assert.equal(ctx20.mul(D('0'), D('1e1000000')).toString(), '0');
  assert.throws(() => ctx20.mul(D('1e900000000000000'), D('1e900000000000000')), (e) => e.code === 'range_error' || e.code === 'overflow');
  assert.equal(ctx20.div(D('1'), D('3')).toString(), '0.33333333333333333333');
  assert.equal(ctx20.div(D('2'), D('3')).toString(), '0.66666666666666666667');
  assert.equal(ctx20.div(D('-2'), D('3')).toString(), '-0.66666666666666666667');
  assert.equal(ctx20.div(D('1'), D('8')).toString(), '0.125');
  assert.equal(ctx20.div(D('0'), D('5')).toString(), '0');
  assert.equal(ctx20.div(D('7'), D('7')).toString(), '1');
  assert.equal(ctx60.div(D('1'), D('7')).toString(), '0.' + '142857'.repeat(10));
  assert.equal(ctx60.div(D('1'), D('6')).toString(), '0.1' + '6'.repeat(58) + '7');
  assert.equal(new DecimalContext({ precision: 10 }).div(D('1'), D('7')).toString(), '0.1428571429');
  assert.equal(new DecimalContext({ precision: 10, rounding: 'up' }).div(D('1'), D('7')).toString(), '0.1428571429');
  assert.equal(new DecimalContext({ precision: 10, rounding: 'down' }).div(D('1'), D('7')).toString(), '0.1428571428');
  assert.equal(new DecimalContext({ precision: 2, rounding: 'half-even' }).div(D('5'), D('4')).toString(), '1.2');
  assert.equal(new DecimalContext({ precision: 2, rounding: 'half-up' }).div(D('5'), D('4')).toString(), '1.3');
  assert.equal(new DecimalContext({ precision: 2, rounding: 'half-down' }).div(D('5'), D('4')).toString(), '1.2');
  assert.equal(new DecimalContext({ precision: 1, rounding: 'half-even' }).div(D('1'), D('6')).toString(), '0.2');
  assert.equal(new DecimalContext({ precision: 2, rounding: 'half-odd' }).div(D('1'), D('8')).toString(), '0.13');
  assert.equal(new DecimalContext({ precision: 2, rounding: 'half-odd' }).div(D('3'), D('8')).toString(), '0.37');
  assert.throws(() => ctx20.div(D('1'), D('0')), (e) => e.code === 'division_by_zero');
  assert.throws(() => ctx20.div(D('0'), D('0')), (e) => e.code === 'division_by_zero');
  // 1/3 + 1/6 is exactly 0.5 at any precision
  for (const prec of [2, 3, 5, 10, 15, 20, 30]) {
    const c = new DecimalContext({ precision: prec });
    const sum = c.add(c.div(D('1'), D('3')), c.div(D('1'), D('6')));
    assert.equal(sum.toString(), '0.5', `precision ${prec}`);
  }
});

test('rounding modes and roundRaw', () => {
  const cases = [
    // value, precision, half-even, half-up, half-down, half-odd, up, down, ceiling, floor
    ['0.25', 1, '0.2', '0.3', '0.2', '0.3', '0.3', '0.2', '0.3', '0.2'],
    ['-0.25', 1, '-0.2', '-0.3', '-0.2', '-0.3', '-0.3', '-0.2', '-0.2', '-0.3'],
    ['0.35', 1, '0.4', '0.4', '0.3', '0.3', '0.4', '0.3', '0.4', '0.3'],
    ['2.5', 1, '2', '3', '2', '3', '3', '2', '3', '2'],
    ['-2.5', 1, '-2', '-3', '-2', '-3', '-3', '-2', '-2', '-3'],
    ['0.21', 1, '0.2', '0.2', '0.2', '0.2', '0.3', '0.2', '0.3', '0.2'],
    ['-0.21', 1, '-0.2', '-0.2', '-0.2', '-0.2', '-0.3', '-0.2', '-0.2', '-0.3'],
    ['9.99', 2, '10', '10', '10', '10', '10', '9.9', '10', '9.9'],
  ];
  const modes = ['half-even', 'half-up', 'half-down', 'half-odd', 'up', 'down', 'ceiling', 'floor'];
  for (const row of cases) {
    const [value, precision, ...expected] = row;
    modes.forEach((mode, i) => {
      assert.equal(roundDecimal(D(value), precision, mode).toString(), expected[i],
        `${value} at ${precision} digits with ${mode}`);
    });
  }
  // rounding carries into a new leading digit
  assert.equal(roundDecimal(D('0.996'), 2, 'half-even').toString(), '1');
  assert.equal(roundDecimal(D('999.5'), 3, 'half-even').toString(), '1000');
  assert.equal(roundDecimal(D('999.5'), 3, 'half-up').toString(), '1000');
  assert.equal(roundDecimal(D('0'), 5, 'up').toString(), '0');
  // sticky tail decides ties
  assert.equal(roundRaw(1, 15n, -1, 0, 1, 'half-even').toString(), '2');
  assert.equal(roundRaw(1, 15n, -1, 0, 1, 'half-up').toString(), '2');
  assert.equal(roundRaw(1, 15n, -1, -1, 1, 'half-up').toString(), '1');
  assert.equal(roundRaw(1, 15n, -1, 1, 1, 'half-down').toString(), '2');
  assert.equal(roundRaw(1, 25n, -2, 0, 1, 'half-odd').toString(), '0.3');
  assert.equal(roundRaw(1, 35n, -2, 0, 1, 'half-odd').toString(), '0.3');
  assert.throws(() => roundDecimal(D('1'), 0), (e) => e.code === 'invalid_precision');
  assert.throws(() => roundDecimal(D('1'), 2, 'bogus'), (e) => e.code === 'invalid_rounding');
});

test('square roots, cube roots and integer radicals', () => {
  assert.equal(ctx20.sqrt(D('4')).toString(), '2');
  assert.equal(ctx20.sqrt(D('0')).toString(), '0');
  assert.ok(ctx20.sqrt(D('1e-100')).eq(D('1e-50')));
  assert.equal(ctx20.sqrt(D('2.25')).toString(), '1.5');
  assert.equal(ctx20.sqrt(D('0.0001')).toString(), '0.01');
  assertMatches(ctx60.sqrt(D('2')), REFERENCE.sqrt2[1]);
  assert.equal(ctx20.cbrt(D('8')).toString(), '2');
  assert.equal(ctx20.cbrt(D('-8')).toString(), '-2');
  assert.equal(ctx20.cbrt(D('0')).toString(), '0');
  assertMatches(ctx60.cbrt(D('2')), REFERENCE.cbrt2[1]);
  assert.equal(ctx20.nthRoot(D('32'), 5).toString(), '2');
  assert.equal(ctx20.nthRoot(D('-32'), 5).toString(), '-2');
  assert.equal(ctx20.nthRoot(D('81'), 4).toString(), '3');
  assert.equal(ctx20.nthRoot(D('2'), 1).toString(), '2');
  assert.throws(() => ctx20.sqrt(D('-1')), (e) => e.code === 'domain_error');
  assert.throws(() => ctx20.nthRoot(D('-4'), 2), (e) => e.code === 'domain_error');
  assert.throws(() => ctx20.nthRoot(D('4'), 0), (e) => e.code === 'invalid_input');
  assert.equal(ctx20.sqrt(D('2')).digitCount(), 20);
});

test('integer and fractional powers', () => {
  assert.equal(ctx20.pow(D('2'), D('10')).toString(), '1024');
  assert.equal(ctx20.pow(D('0.1'), D('2')).toString(), '0.01');
  assert.equal(ctx20.pow(D('-2'), D('3')).toString(), '-8');
  assert.equal(ctx20.pow(D('-2'), D('-3')).toString(), '-0.125');
  assert.equal(ctx20.pow(D('2'), D('0')).toString(), '1');
  assert.equal(ctx20.pow(D('0'), D('0')).toString(), '1');
  assert.equal(ctx20.pow(D('0'), D('5')).toString(), '0');
  assert.equal(ctx20.pow(D('4'), D('0.5')).toString(), '2');
  assert.equal(ctx20.pow(D('8'), ctx20.div(D('1'), D('3'))).toString(), '2');
  assert.equal(ctx20.pow(D('1'), D('0.3')).toString(), '1');
  assert.equal(ctx60.pow(D('2'), D('100')).toString(), '1267650600228229401496703205376');
  assert.equal(ctx20.pow(D('2'), D('100')).toString(), '1267650600228229401500000000000');
  assertMatches(ctx60.pow(D('2'), D('0.5')), REFERENCE.pow2_05[1]);
  assertMatches(ctx60.pow(D('2'), D('0.3')), REFERENCE.pow2_03[1]);
  assertMatches(ctx60.pow(D('10'), D('0.5')), REFERENCE.pow10_05[1]);
  assertMatches(ctx60.pow(D('2'), ctx60.div(D('1'), D('3'))), REFERENCE.pow2_1_3[1]);
  assert.throws(() => ctx20.pow(D('-2'), D('0.5')), (e) => e.code === 'domain_error');
  assert.throws(() => ctx20.pow(D('0'), D('-1')), (e) => e.code === 'division_by_zero');
  assert.throws(() => ctx20.pow(D('2'), D('1e12')), (e) => e.code === 'range_error' || e.code === 'overflow');
  // exponent rounding is guarded even for large exponents
  assert.equal(ctx20.pow(D('1.0001'), D('10000')).toString(), '2.718145926825224864');
});

test('exp, ln and logarithms match 80-digit references', () => {
  for (const precision of [20, 60, 80]) {
    const ctx = new DecimalContext({ precision });
    for (const [key, [evaluate, ref]] of Object.entries(REFERENCE)) {
      if (!/^(exp|ln|log10)/.test(key)) continue;
      const value = evaluate(ctx, D);
      const digits = precision >= 80 ? 70 : precision - 1;
      assertMatches(value, ref, digits);
    }
  }
  const ctx = ctx60;
  assert.equal(ctx.exp(D('0')).toString(), '1');
  assert.equal(ctx.ln(D('1')).toString(), '0');
  assert.equal(ctx.log10(D('1')).toString(), '0');
  assert.equal(ctx.log10(D('1000')).toString(), '3');
  assert.equal(ctx.log10(D('0.001')).toString(), '-3');
  assert.equal(ctx.log10(D('100')).toString(), '2');
  assert.equal(ctx.log(D('8'), D('2')).toString(), '3');
  assert.equal(ctx.log(D('100'), D('10')).toString(), '2');
  assert.equal(ctx.log(D('0.5'), D('2')).toString(), '-1');
  assert.equal(ctx.log(D('4'), D('0.5')).toString(), '-2');
  assert.ok(ctx.sub(ctx.exp(ctx.ln(D('7'))), D('7')).abs().lt(D('1e-50')));
  assert.ok(ctx.sub(ctx.ln(ctx.exp(D('5'))), D('5')).abs().lt(D('1e-50')));
  assert.ok(ctx.sub(ctx.exp(ctx.ln(D('0.001'))), D('0.001')).abs().lt(D('1e-55')));
  assert.throws(() => ctx.ln(D('0')), (e) => e.code === 'domain_error');
  assert.throws(() => ctx.ln(D('-2')), (e) => e.code === 'domain_error');
  assert.throws(() => ctx.log10(D('0')), (e) => e.code === 'domain_error');
  assert.throws(() => ctx.log(D('8'), D('1')), (e) => e.code === 'domain_error');
  assert.throws(() => ctx.log(D('8'), D('-2')), (e) => e.code === 'domain_error');
  assert.throws(() => ctx.log(D('0'), D('2')), (e) => e.code === 'domain_error');
  assert.throws(() => ctx.exp(D('1e16')), (e) => e.code === 'range_error' || e.code === 'overflow');
});

test('constants carry arbitrary digits and agree across precisions', () => {
  const pi100 = '3.141592653589793238462643383279502884197169399375105820974944592307816406286208998628034825342117068';
  const e100 = '2.718281828459045235360287471352662497757247093699959574966967627724076630353547594571382178525166427';
  const ln2_100 = '0.6931471805599453094172321214581765680755001343602552541206800094933936219696947156058633269964186875';
  const sqrt2_100 = '1.414213562373095048801688724209698078569671875376948073176679737990732478462107038850387534327641573';
  const c100 = new DecimalContext({ precision: 100 });
  assert.equal(c100.pi().toString(), pi100);
  assert.equal(c100.e().toString(), e100);
  assert.equal(c100.ln2().toString(), ln2_100);
  assert.equal(c100.sqrt(D('2')).toString(), sqrt2_100);
  const p30 = new DecimalContext({ precision: 30 }).pi().toString();
  const p60 = new DecimalContext({ precision: 60 }).pi().toString();
  assert.ok(c100.pi().toString().startsWith(p30.slice(0, -1)));
  assert.ok(pi100.startsWith(p60.slice(0, -1)));
  assert.ok(e100.startsWith(new DecimalContext({ precision: 40 }).e().toString().slice(0, 30)));
  assert.ok(ln2_100.startsWith(new DecimalContext({ precision: 40 }).ln2().toString().slice(0, 30)));
  assert.equal(piAt(30).toString().slice(0, 20), '3.141592653589793238');
  assert.ok(eAt(30).digitCount() >= 32);
  assert.ok(ln10At(40).digitCount() >= 42);
  assert.ok(ln2At(60).lt(ln10At(60)));
});

test('trigonometric functions match references and identities', () => {
  for (const precision of [20, 60]) {
    const ctx = new DecimalContext({ precision });
    for (const key of ['sin1', 'cos1', 'tan1', 'sin2', 'cos2', 'tan2', 'sin10', 'cos10', 'sin0.001', 'sin1000', 'sin1e10']) {
      const [evaluate, ref] = REFERENCE[key];
      const value = evaluate(ctx, D);
      assertMatches(value, ref, precision === 60 ? 50 : 15);
    }
  }
  const ctx = ctx60;
  assert.equal(ctx.sin(D('0')).toString(), '0');
  assert.equal(ctx.cos(D('0')).toString(), '1');
  assert.equal(ctx.tan(D('0')).toString(), '0');
  assert.equal(ctx.sin(D('30'), 'deg').toString(), '0.5');
  assert.equal(ctx.sin(D('30'), 'degrees').toString(), '0.5');
  assert.equal(ctx.cos(D('60'), 'deg').toString(), '0.5');
  assert.equal(ctx.tan(D('45'), 'deg').toString(), '1');
  assert.equal(ctx.sin(D('100'), 'grad').toString(), '1');
  assert.equal(ctx.cos(D('200'), 'grad').toString(), '-1');
  assert.equal(ctx.sin(D('-90'), 'deg').toString(), '-1');
  assert.equal(ctx.cos(D('180'), 'deg').toString(), '-1');
  assert.ok(ctx.sin(ctx.pi()).abs().lt(D('1e-55')));
  assert.ok(ctx.add(ctx.cos(ctx.pi()), D('1')).abs().lt(D('1e-55')));
  assert.ok(ctx.sub(ctx.sin(ctx.div(ctx.pi(), D('2'))), D('1')).abs().lt(D('1e-55')));
  for (const x of ['0.5', '1', '2', '10', '1000']) {
    const s = ctx.sin(D(x));
    const c = ctx.cos(D(x));
    assert.ok(ctx.sub(ctx.add(ctx.mul(s, s), ctx.mul(c, c)), D('1')).abs().lt(D('1e-52')), `sin^2+cos^2 at ${x}`);
    assert.ok(ctx.add(ctx.sin(D(x).neg()), s).abs().lt(D('1e-55')), `sin odd at ${x}`);
    assert.ok(ctx.sub(ctx.cos(D(x).neg()), c).abs().lt(D('1e-55')), `cos even at ${x}`);
    assert.ok(ctx.sub(ctx.mul(ctx.tan(D(x)), c), s).abs().lt(D('1e-50')), `tan = sin/cos at ${x}`);
  }
  assert.throws(() => ctx.tan(D('90'), 'deg'), (e) => e.code === 'undefined');
  assert.throws(() => ctx.tan(D('270'), 'deg'), (e) => e.code === 'undefined');
  assert.throws(() => ctx.tan(D('100'), 'grad'), (e) => e.code === 'undefined');
  assert.throws(() => ctx.sin(D('1'), 'turns'), (e) => e.code === 'invalid_input');
  assert.throws(() => ctx.sin(D('1e5000')), (e) => e.code === 'range_error');
  // angle conversions
  assert.ok(ctx.sub(ctx.toRadians(D('180'), 'deg'), ctx.pi()).abs().lt(D('1e-55')));
  assert.ok(ctx.sub(ctx.fromRadians(ctx.pi(), 'deg'), D('180')).abs().lt(D('1e-55')));
  assert.ok(ctx.sub(ctx.toRadians(D('200'), 'grad'), ctx.pi()).abs().lt(D('1e-55')));
});

test('inverse trigonometric functions match references', () => {
  for (const precision of [20, 60]) {
    const ctx = new DecimalContext({ precision });
    for (const key of ['asin0.3', 'asin0.9999', 'acos0.3', 'acos-0.9', 'atan1', 'atan2', 'atan0.01', 'asin0.5', 'acos0.5']) {
      const [evaluate, ref] = REFERENCE[key];
      const value = evaluate(ctx, D);
      assertMatches(value, ref, precision === 60 ? 50 : 15);
    }
  }
  const ctx = ctx60;
  assert.equal(ctx.asin(D('0')).toString(), '0');
  assert.equal(ctx.atan(D('0')).toString(), '0');
  assert.equal(ctx.acos(D('1')).toString(), '0');
  assert.ok(ctx.sub(ctx.asin(D('1')), ctx.div(ctx.pi(), D('2'))).abs().lt(D('1e-55')));
  assert.ok(ctx.sub(ctx.acos(D('-1')), ctx.pi()).abs().lt(D('1e-55')));
  assert.ok(ctx.sub(ctx.acos(D('0')), ctx.div(ctx.pi(), D('2'))).abs().lt(D('1e-55')));
  assert.ok(ctx.sub(ctx.atan(D('1')), ctx.div(ctx.pi(), D('4'))).abs().lt(D('1e-55')));
  assert.ok(ctx.add(ctx.asin(D('-0.5')), ctx.div(ctx.pi(), D('6'))).abs().lt(D('1e-55')));
  assert.ok(ctx.sub(ctx.sin(ctx.asin(D('0.3'))), D('0.3')).abs().lt(D('1e-55')));
  assert.ok(ctx.sub(ctx.cos(ctx.acos(D('-0.3'))), D('-0.3')).abs().lt(D('1e-55')));
  assert.ok(ctx.sub(ctx.tan(ctx.atan(D('2'))), D('2')).abs().lt(D('1e-55')));
  assert.throws(() => ctx.asin(D('1.01')), (e) => e.code === 'domain_error');
  assert.throws(() => ctx.acos(D('-2')), (e) => e.code === 'domain_error');
  // atan2 quadrants
  assert.ok(ctx.sub(ctx.atan2(D('1'), D('1')), ctx.div(ctx.pi(), D('4'))).abs().lt(D('1e-55')));
  assert.ok(ctx.sub(ctx.atan2(D('1'), D('-1')), ctx.mul(ctx.pi(), D('0.75'))).abs().lt(D('1e-55')));
  assert.ok(ctx.add(ctx.atan2(D('-1'), D('-1')), ctx.mul(ctx.pi(), D('0.75'))).abs().lt(D('1e-55')));
  assert.ok(ctx.sub(ctx.atan2(D('1'), D('0')), ctx.div(ctx.pi(), D('2'))).abs().lt(D('1e-55')));
  assert.throws(() => ctx.atan2(D('0'), D('0')), (e) => e.code === 'undefined');
});

test('hyperbolic functions match references and identities', () => {
  for (const precision of [20, 60]) {
    const ctx = new DecimalContext({ precision });
    for (const key of ['sinh1', 'cosh1', 'tanh1', 'sinh0.3', 'cosh0.3', 'tanh0.3', 'asinh1', 'asinh0.3', 'asinh10', 'acosh2', 'acosh1.1', 'atanh0.5', 'atanh0.05']) {
      const [evaluate, ref] = REFERENCE[key];
      const value = evaluate(ctx, D);
      assertMatches(value, ref, precision === 60 ? 50 : 15);
    }
  }
  const ctx = ctx60;
  assert.equal(ctx.sinh(D('0')).toString(), '0');
  assert.equal(ctx.cosh(D('0')).toString(), '1');
  assert.equal(ctx.tanh(D('0')).toString(), '0');
  assert.equal(ctx.asinh(D('0')).toString(), '0');
  assert.equal(ctx.acosh(D('1')).toString(), '0');
  assert.equal(ctx.atanh(D('0')).toString(), '0');
  for (const x of ['0.25', '0.5', '1', '3']) {
    const sh = ctx.sinh(D(x));
    const ch = ctx.cosh(D(x));
    assert.ok(ctx.sub(ctx.sub(ctx.mul(ch, ch), ctx.mul(sh, sh)), D('1')).abs().lt(D('1e-50')), `cosh^2-sinh^2 at ${x}`);
    assert.ok(ctx.sub(ctx.tanh(D(x)), ctx.div(sh, ch)).abs().lt(D('1e-52')), `tanh at ${x}`);
  }
  assert.ok(ctx.sub(ctx.asinh(ctx.sinh(D('0.7'))), D('0.7')).abs().lt(D('1e-55')));
  assert.ok(ctx.sub(ctx.acosh(ctx.cosh(D('1.3'))), D('1.3')).abs().lt(D('1e-55')));
  assert.ok(ctx.sub(ctx.atanh(ctx.tanh(D('0.7'))), D('0.7')).abs().lt(D('1e-55')));
  assert.equal(ctx.tanh(D('100')).toString(), '1');
  assert.equal(ctx.tanh(D('-100')).toString(), '-1');
  assert.throws(() => ctx.acosh(D('0.5')), (e) => e.code === 'domain_error');
  assert.throws(() => ctx.atanh(D('1')), (e) => e.code === 'domain_error');
  assert.throws(() => ctx.atanh(D('-1')), (e) => e.code === 'domain_error');
});

test('floor/ceil/trunc/round to BigInt and conversions', () => {
  assert.equal(D('2.7').floorBigInt(), 2n);
  assert.equal(D('-2.7').floorBigInt(), -3n);
  assert.equal(D('2.7').ceilBigInt(), 3n);
  assert.equal(D('-2.7').ceilBigInt(), -2n);
  assert.equal(D('2.7').truncBigInt(), 2n);
  assert.equal(D('-2.7').truncBigInt(), -2n);
  assert.equal(D('5').floorBigInt(), 5n);
  assert.equal(D('-5').ceilBigInt(), -5n);
  assert.equal(D('2.5').roundToBigInt('half-even'), 2n);
  assert.equal(D('3.5').roundToBigInt('half-even'), 4n);
  assert.equal(D('-2.5').roundToBigInt('half-even'), -2n);
  assert.equal(D('-2.5').roundToBigInt('half-up'), -3n);
  assert.equal(D('2.5').roundToBigInt('half-odd'), 3n);
  assert.equal(D('3.5').roundToBigInt('half-odd'), 3n);
  assert.equal(D('1e-100').roundToBigInt('up'), 1n);
  assert.equal(D('1e-100').roundToBigInt('half-even'), 0n);
  assert.equal(D('-1e-100').roundToBigInt('floor'), -1n);
  assert.equal(D('123').toBigIntExact(), 123n);
  assert.equal(D('-123').toBigIntExact(), -123n);
  assert.equal(D('1.5').toBigIntExact(), null);
  assert.equal(D('0.1').toNumber(), 0.1);
  assert.equal(D('1e400').toNumber(), Infinity);
  assert.equal(D('1e-400').toNumber(), 0);
  assert.equal(D('-2.5').toNumber(), -2.5);
  assert.equal(D('123.456').toRational().toString(), '15432/125');
  assert.equal(Decimal.fromRational(Rational.fromString('1/3'), 5, 'half-even').toString(), '0.33333');
  assert.equal(Decimal.fromRational(Rational.fromString('2/3'), 5, 'half-even').toString(), '0.66667');
  assert.equal(Decimal.fromRational(Rational.fromString('2/3'), 5, 'half-up').toString(), '0.66667');
  assert.equal(Decimal.fromRational(Rational.fromString('1/2'), 5, 'half-even').toString(), '0.5');
  assert.equal(Decimal.fromRational(Rational.fromString('-1/8'), 2, 'half-even').toString(), '-0.12');
  assert.equal(Decimal.fromRational(Rational.fromString('-1/8'), 2, 'half-up').toString(), '-0.13');
  assert.equal(Decimal.fromRational(Rational.ZERO, 5).toString(), '0');
  // JSON round trip
  const back = Decimal.fromJSON(D('-12.340').toJSON());
  assert.ok(back.eq(D('-12.34')));
  // standalone wrappers use the default context
  assert.equal(defaultContext.precision, 20);
  assert.equal(pow10(3), 1000n);
  assert.equal(digitCount(1000n), 4);
  assert.equal(MAX_EXPONENT, 1e15);
});

test('exact rounded division agrees with rational references', () => {
  // Compare correctly rounded quotients against exact rational rounding.
  const pairs = [['1', '7'], ['22', '7'], ['355', '113'], ['-5', '3'], ['1', '999'], ['999', '1000'], ['123456789', '987654321']];
  for (const [a, b] of pairs) {
    for (const precision of [1, 2, 5, 10, 25]) {
      for (const mode of ['half-even', 'half-up', 'down', 'up']) {
        const c = new DecimalContext({ precision, rounding: mode });
        const got = c.div(D(a), D(b));
        const expected = Decimal.fromRational(Rational.fromString(`${a}/${b}`), precision, mode);
        assert.equal(got.toString(), expected.toString(), `${a}/${b} p=${precision} ${mode}`);
      }
    }
  }
});

test('performance stays interactive at high precision', () => {
  const t0 = Date.now();
  const c200 = new DecimalContext({ precision: 200 });
  const p = c200.pi();
  const s = c200.sin(D('1'));
  const l = c200.ln(D('2'));
  const e = c200.exp(D('1'));
  const elapsed = Date.now() - t0;
  assert.equal(p.order(), 0);
  assert.ok(p.digitCount() >= 199);
  assert.ok(s.digitCount() >= 198);
  assert.ok(l.digitCount() >= 198);
  assert.ok(e.digitCount() >= 198);
  assert.ok(elapsed < 5000, `200-digit batch took ${elapsed}ms`);
});

test('randomised division and addition agree with an independent BigInt reference', () => {
  // Deterministic LCG so failures are reproducible.
  let seed = 0x123456789abcdefn;
  const nextBig = (maxDigits) => {
    seed = (seed * 6364136223846793005n + 1442695040888963407n) & ((1n << 64n) - 1n);
    const digits = 1 + Number(seed % BigInt(maxDigits));
    let value = 0n;
    for (let i = 0; i < digits; i += 1) {
      seed = (seed * 6364136223846793005n + 1442695040888963407n) & ((1n << 64n) - 1n);
      value = value * 10n + (seed % 10n);
    }
    return value === 0n ? 1n : value;
  };
  const pow10 = (n) => 10n ** BigInt(n);

  // Independent positive-number rounder for num/den to `precision` digits.
  const refRound = (num, den, precision, mode) => {
    let order = num.toString().length - den.toString().length;
    const ge = (o) => (o >= 0 ? num >= den * pow10(o) : num * pow10(-o) >= den);
    while (!ge(order)) order -= 1;
    while (ge(order + 1)) order += 1;
    const shift = precision - order;
    let q;
    let r;
    if (shift >= 0) {
      const n = num * pow10(shift);
      q = n / den;
      r = n % den;
    } else {
      const d = den * pow10(-shift);
      q = num / d;
      r = num % d;
    }
    const high = q / 10n;
    const dropped = q % 10n;
    const cmpHalf = dropped > 5n ? 1 : dropped < 5n ? -1 : (r !== 0n ? 1 : 0);
    const anyRem = dropped !== 0n || r !== 0n;
    const last = Number(high % 2n);
    let inc = false;
    switch (mode) {
      case 'half-even': inc = cmpHalf > 0 || (cmpHalf === 0 && last === 1); break;
      case 'half-up': inc = cmpHalf >= 0; break;
      case 'half-down': inc = cmpHalf > 0; break;
      case 'half-odd': inc = cmpHalf > 0 || (cmpHalf === 0 && last === 0); break;
      case 'up': inc = anyRem; break;
      case 'ceiling': inc = anyRem; break;
      default: inc = false; break;
    }
    return new Decimal(1, high + (inc ? 1n : 0n), order - precision + 1).toString();
  };

  const modes = ['half-even', 'half-up', 'half-down', 'half-odd', 'up', 'down', 'floor', 'ceiling'];
  for (let trial = 0; trial < 60; trial += 1) {
    const num = nextBig(12);
    const den = nextBig(12);
    const precision = 1 + (trial % 12);
    const a = Decimal.fromBigInt(num);
    const b = Decimal.fromBigInt(den);
    // exact product and sum against the reference rounder
    const product = num * den;
    const sum = num + den;
    for (const mode of modes) {
      const ctx = new DecimalContext({ precision, rounding: mode });
      const negative = trial % 2 === 1;
      if (!negative) {
        assert.equal(ctx.div(a, b).toString(), refRound(num, den, precision, mode), `div ${num}/${den} p=${precision} ${mode}`);
        assert.equal(ctx.mul(a, b).toString(), refRound(product, 1n, precision, mode), `mul p=${precision} ${mode}`);
        assert.equal(ctx.add(a, b).toString(), refRound(sum, 1n, precision, mode), `add p=${precision} ${mode}`);
      } else {
        // For a negative value the magnitude rounds identically; ceiling/floor swap roles.
        const swapped = mode === 'ceiling' ? 'floor' : mode === 'floor' ? 'ceiling' : mode;
        assert.equal(ctx.div(a.neg(), b).toString(), '-' + refRound(num, den, precision, swapped), `div -${num}/${den} p=${precision} ${mode}`);
        assert.equal(ctx.add(a.neg(), b.neg()).toString(), '-' + refRound(sum, 1n, precision, swapped), `add neg p=${precision} ${mode}`);
      }
    }
  }
});

test('randomised identities hold within the guard margin', () => {
  let seed = 0x9e3779b97f4a7c15n;
  const next = () => {
    seed = (seed * 6364136223846793005n + 1442695040888963407n) & ((1n << 64n) - 1n);
    return seed;
  };
  const ctx = new DecimalContext({ precision: 30 });
  for (let i = 0; i < 25; i += 1) {
    const r = next();
    const x = new Decimal(1, (r % 900000n) + 100000n, -5); // 1.00000 .. 9.99999
    const y = new Decimal(1, (next() % 900000n) + 100000n, -5);
    const tol = D('1e-24');
    assert.ok(ctx.sub(ctx.sub(ctx.add(x, y), x), y).abs().lt(tol), `(x+y)-y ~ x for ${x} ${y}`);
    assert.ok(ctx.sub(ctx.mul(x, y), ctx.mul(y, x)).abs().lt(tol), `xy = yx for ${x} ${y}`);
    assert.ok(ctx.sub(ctx.exp(ctx.ln(x)), x).abs().lt(tol), `exp(ln x) ~ x for ${x}`);
    const s = ctx.sin(x);
    const c = ctx.cos(x);
    assert.ok(ctx.sub(ctx.add(ctx.mul(s, s), ctx.mul(c, c)), D('1')).abs().lt(tol), `sin^2+cos^2 for ${x}`);
    const t = ctx.tan(x);
    assert.ok(ctx.sub(ctx.mul(t, c), s).abs().lt(tol), `tan = sin/cos for ${x}`);
    assert.ok(ctx.sub(ctx.sinh(ctx.asinh(x)), x).abs().lt(tol), `sinh(asinh x) ~ x for ${x}`);
  }
});

test('extreme magnitudes and near-boundary arguments match reference values', () => {
  // Each case exercises a different reduction or asymptote: huge trig
  // arguments, logarithms of extreme powers, arguments close to +-1 and
  // values far from 1. References were computed at 90 digits.
  const cases = [
  ['exp(-100)', (ctx, D) => ctx.exp(D('-100')), '3.7200759760208359629596958038631183373588922923767819671206138766632904758958157e-44'],
  ['exp(50)', (ctx, D) => ctx.exp(D('50')), '5184705528587072464087.4533229334853848274691005838464019040569338068568847937954'],
  ['ln(1e-100)', (ctx, D) => ctx.ln(D('1e-100')), '-230.25850929940456840179914546843642076011014886287729760333279009675726096773525'],
  ['ln(1e100)', (ctx, D) => ctx.ln(D('1e100')), '230.25850929940456840179914546843642076011014886287729760333279009675726096773525'],
  ['log10(1e-50)', (ctx, D) => ctx.log10(D('1e-50')), '-50.0'],
  ['sin(1e50)', (ctx, D) => ctx.sin(D('1e50')), '-0.78967249342931008271028953991740775396008340462140271914578087362218999698006099'],
  ['cos(-1e30)', (ctx, D) => ctx.cos(D('-1e30')), '-0.99593119440539570239424858799704864113024773495504827134680041799377213640062222'],
  ['tan(1e20)', (ctx, D) => ctx.tan(D('1e20')), '-0.84460246301988425418409323400055358116535547279258431245425813826798357656383091'],
  ['asin(0.999999999)', (ctx, D) => ctx.asin(D('0.999999999')), '1.5707516054353428966574301699913909893021335603981975233526551535852064695243312'],
  ['atan(-1e20)', (ctx, D) => ctx.atan(D('-1e20')), '-1.5707963267948966192213216916397514420985846996875529104874726294872415364764378'],
  ['sinh(-5)', (ctx, D) => ctx.sinh(D('-5')), '-74.203210577788758977009471996064565599619409004425816980661269789669690649221486'],
  ['cosh(100)', (ctx, D) => ctx.cosh(D('100')), '13440585709080677242063127757900067936805559.386870961207595804307640143517454782'],
  ['tanh(0.0001)', (ctx, D) => ctx.tanh(D('0.0001')), '0.000099999999666666667999999994603174625044091622126022485234928223539742667524380306'],
  ['asinh(1e-100)', (ctx, D) => ctx.asinh(D('1e-100')), '1.0e-100'],
  ['acosh(1e10)', (ctx, D) => ctx.acosh(D('1e10')), '23.718998110500402149594646668301818644086505645647985014453958967085786385409886'],
  ['atanh(-0.999)', (ctx, D) => ctx.atanh(D('-0.999')), '-3.8002011672502000317759672678090044622636756952304998909216320098234108819060521'],
  ['cbrt(1e-6)', (ctx, D) => ctx.cbrt(D('1e-6')), '0.01'],
  ['exp(2.5e-10)', (ctx, D) => ctx.exp(D('2.5e-10')), '1.0000000002500000000312500000026041666668294270833414713541670057508680676657056'],  ];
  const ctx = new DecimalContext({ precision: 60 });
  for (const [name, evaluate, ref] of cases) {
    const value = evaluate(ctx, D);
    assertMatches(value, ref, 50);
  }
});

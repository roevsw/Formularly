import test from 'node:test';
import assert from 'node:assert/strict';

import {
  anchorFromPoints,
  centreOffsetEmu,
  centreOffsetTwips,
  computeAnchor,
  displayGeometry,
  displayPlan,
  fitPreserveAspect,
  pngSizePx,
  ptToEmu,
  ptToHalfpoints,
  ptToTwips,
  resolveFontSizePt,
  roundHalfAway,
  tableCellGeometry,
  validateAnchor,
  vmlSizeStyle,
  wAttributes,
} from '../../../app/js/core/eqmetrics.js';

test('measured quadratic formula anchor', () => {
  const anchor = anchorFromPoints(96, 23, 12, 12);
  assert.equal(anchor.positionHalfpoints, -24);
  assert.equal(anchor.padBottomPt, 0);
  assert.equal(anchor.widthEmu, 1219200);
  assert.equal(anchor.heightEmu, 444500);
  assert.equal(anchor.dxaOrig, 1920);
  assert.equal(anchor.dyaOrig, 700);
  assert.equal(anchor.baseline16ths, 192);
  assert.equal(anchor.residualPt, 0);
  assert.equal(anchor.vmlStyle, 'width:96pt;height:35pt');
  assert.deepEqual(validateAnchor(anchor), []);
});

test('fractional depth is padded to a half-point', () => {
  const anchor = anchorFromPoints(100, 20, 6.804, 12);
  assert.equal(anchor.positionHalfpoints, -14);
  assert.ok(Math.abs(anchor.padBottomPt - 0.196) < 1e-9);
  assert.ok(Math.abs(anchor.baselineOffsetPt - 7) < 1e-9);
  assert.ok(Math.abs(anchor.residualPt) < 1e-9);
  assert.equal(anchor.baseline16ths, 112);
  assert.equal(anchor.ascentPt, 20);
  assert.equal(anchor.descentPt, 7);
  assert.equal(anchor.exactBaseline, true);
});

test('layout adapter and picture padding', () => {
  const layout = { w: 8.678444444444445, h: 1.8517000000000001, d: 0.5670000000000001 };
  const anchor = computeAnchor(layout, 12);
  assert.equal(anchor.positionHalfpoints, -14);
  assert.equal(anchor.widthEmu, 1322595);
  assert.equal(anchor.heightEmu, 371099);
  assert.equal(anchor.dxaOrig, 2083);
  assert.equal(anchor.dyaOrig, 584);

  const padded = computeAnchor({ w: 2, h: 1, d: 0.5 }, 12, {
    leftPadEm: 0.2, rightPadEm: 0.2, topPadEm: 0.2, bottomPadEm: 0.2,
  });
  assert.equal(padded.positionHalfpoints, -17);
  assert.ok(Math.abs(padded.padBottomPt - 0.1) < 1e-9);
  assert.ok(Math.abs(padded.widthPt - 28.8) < 1e-9);
  assert.ok(Math.abs(padded.heightPt - 14.4) < 1e-9);
  assert.ok(Math.abs(padded.residualPt) < 1e-9);
});

test('nearest mode reports the residual', () => {
  const anchor = anchorFromPoints(100, 20, 6.804, 12, { quantize: 'nearest' });
  assert.equal(anchor.positionHalfpoints, -14);
  assert.ok(Math.abs(anchor.residualPt + 0.196) < 1e-9);
  assert.equal(anchor.padBottomPt, 0);
});

test('unit conversions round half away from zero', () => {
  assert.equal(roundHalfAway(-2.5), -3);
  assert.equal(roundHalfAway(2.5), 3);
  assert.equal(ptToEmu(96.3), 1223010);
  assert.equal(ptToTwips(96.3), 1926);
  assert.equal(ptToHalfpoints(6.804), 14);
  assert.equal(vmlSizeStyle(96.3, 34.6), 'width:96.3pt;height:34.6pt');
  assert.deepEqual(wAttributes(anchorFromPoints(96, 23, 12)),
    { position: '-24', dxaOrig: '1920', dyaOrig: '700' });
  assert.deepEqual(pngSizePx(anchorFromPoints(96, 23, 12), 600), { width: 800, height: 292 });
});

test('display geometry and tab plans', () => {
  const geometry = displayGeometry({});
  assert.equal(geometry.contentWidthTwips, 9360);
  assert.equal(geometry.centreTwips, 4680);
  assert.equal(geometry.rightTwips, 9360);
  assert.deepEqual(displayPlan(geometry).runs, ['tab', 'equation']);
  assert.deepEqual(displayPlan(geometry, { numbered: true, side: 'right' }).runs,
    ['tab', 'equation', 'tab', 'number']);
  assert.deepEqual(displayPlan(geometry, { numbered: true, side: 'left' }).runs,
    ['number', 'tab', 'equation']);
  assert.equal(displayPlan(geometry, { method: 'center' }).jc, 'center');

  const columned = displayGeometry({
    pageWidthTwips: 12240, marginLeftTwips: 1440, marginRightTwips: 1440,
    gutterTwips: 720, columns: 2, columnSpaceTwips: 720,
  }, { indentLeftTwips: 360, indentRightTwips: 180 });
  assert.equal(columned.contentWidthTwips, 3420);
  assert.equal(columned.centreTwips, 360 + 1710);

  const cell = tableCellGeometry(4320);
  assert.equal(cell.contentWidthTwips, 4104);
  assert.equal(cell.centreTwips, 2052);
  const narrow = tableCellGeometry(600);
  assert.deepEqual(displayPlan(narrow, { numbered: true, side: 'right' }).runs,
    ['equation', 'space', 'number']);
  assert.equal(displayPlan(narrow).jc, 'center');
});

test('helpers', () => {
  assert.equal(centreOffsetTwips(9360, 3072), 3144);
  assert.equal(centreOffsetEmu(1000, 1201), -101);
  assert.deepEqual(fitPreserveAspect(1920, 700, 1000, 1000), { width: 1000, height: 365 });
  assert.equal(resolveFontSizePt(24, 22, 20), 12);
  assert.equal(resolveFontSizePt(null, null, null), 11);
});

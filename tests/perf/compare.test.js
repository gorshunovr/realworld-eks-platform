const assert = require('node:assert');
const test = require('node:test');
const { compare } = require('./compare');

const config = (mode, baseline = { p95: 100, errorRate: 0 }) => ({
  mode, baseline, allowedRegressionPercent: 25, allowedErrorRateIncrease: 0.01,
});
const runs = (p95, errorRate = 0) => p95.map((value) => ({ p95: value, errorRate, requests: 100 }));

test('good runs pass', () => {
  assert.strictEqual(compare(config('block'), runs([90, 110, 120])).code, 0);
});
test('one slow run does not move the median', () => {
  assert.match(compare(config('block'), runs([100, 101, 900])).message, /^OK/);
});
test('slow runs block, or only warn', () => {
  assert.strictEqual(compare(config('block'), runs([130, 140, 150])).code, 1);
  const warned = compare(config('warn'), runs([130, 140, 150]));
  assert.strictEqual(warned.code, 0);
  assert.match(warned.message, /^WARNING/);
});
test('errors block', () => {
  assert.match(compare(config('block'), runs([100, 100, 100], 0.05)).message, /error rate/);
});
test('no baseline passes and says so', () => {
  const result = compare(config('block', null), runs([100]));
  assert.strictEqual(result.code, 0);
  assert.match(result.message, /No baseline/);
});
test('an empty or broken run is an error', () => {
  assert.throws(() => compare(config('warn'), []));
  assert.throws(() => compare(config('warn'), [{ p95: 1, errorRate: 0, requests: 0 }]));
});

// Usage: node compare.js <baseline.json> <result.json>...
// Compares the medians of the runs with the baseline. Exit 1 only in mode "block".
const fs = require('node:fs');

function median(values) {
  const s = [...values].sort((a, b) => a - b);
  const mid = Math.floor(s.length / 2);
  return s.length % 2 ? s[mid] : (s[mid - 1] + s[mid]) / 2;
}

function compare(config, results) {
  if (!['warn', 'block'].includes(config.mode)) throw new Error(`mode must be warn or block, got ${config.mode}`);
  if (!results.length || results.some((r) => !Number.isFinite(r.p95) || !Number.isFinite(r.errorRate) || !r.requests)) {
    throw new Error('a run has no usable result');
  }
  const current = { p95: median(results.map((r) => r.p95)), errorRate: median(results.map((r) => r.errorRate)) };
  const measured = `median p95 ${current.p95.toFixed(1)} ms, error rate ${(current.errorRate * 100).toFixed(2)} %`;
  const base = config.baseline;
  if (!base) {
    return { code: 0, message: `No baseline yet, nothing compared. Measured: ${measured}. To set it, put ${JSON.stringify(current)} in "baseline".` };
  }
  const problems = [];
  const limit = base.p95 * (1 + config.allowedRegressionPercent / 100);
  if (current.p95 > limit) problems.push(`p95 is above the limit of ${limit.toFixed(1)} ms`);
  if (current.errorRate > base.errorRate + config.allowedErrorRateIncrease) problems.push('error rate went up');
  if (!problems.length) return { code: 0, message: `OK: ${measured}` };
  const block = config.mode === 'block';
  return { code: block ? 1 : 0, message: `${block ? 'REGRESSION' : 'WARNING'}: ${problems.join(', ')}. Measured: ${measured}` };
}

if (require.main === module) {
  const [baseline, ...runs] = process.argv.slice(2);
  const read = (file) => JSON.parse(fs.readFileSync(file, 'utf8'));
  const config = fs.existsSync(baseline) ? read(baseline) : { mode: 'warn', baseline: null };
  const { code, message } = compare(config, runs.map(read));
  console.log(message);
  if (/^(WARNING|REGRESSION)/.test(message)) console.log(`::${code ? 'error' : 'warning'}::${message}`);
  if (process.env.GITHUB_STEP_SUMMARY) fs.appendFileSync(process.env.GITHUB_STEP_SUMMARY, `### k6\n${message}\n`);
  process.exitCode = code;
}

module.exports = { compare };

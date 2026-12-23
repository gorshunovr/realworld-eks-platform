// Read-heavy mix against one deployment: about 95 % reads, 5 % comments.
import { check, fail, sleep } from 'k6';
import http from 'k6/http';

const BASE = __ENV.BASE_URL || 'http://localhost:8080';
const PREFIX = `perf-${Date.now().toString(36)}-${Math.floor(Math.random() * 1e6)}`;

export const options = {
  vus: Number(__ENV.VUS || 10),
  duration: __ENV.DURATION || '60s',
  summaryTrendStats: ['med', 'p(95)', 'max'],
};

const params = (name, token) => ({
  headers: { 'Content-Type': 'application/json', ...(token && { Authorization: `Token ${token}` }) },
  tags: { name },
});

export function setup() {
  const user = { username: PREFIX, email: `${PREFIX}@example.com`, password: `${PREFIX}-secret` };
  const reg = http.post(`${BASE}/api/users`, JSON.stringify({ user }), params('register'));
  if (reg.status !== 201) fail(`register: ${reg.status}`);
  const token = reg.json('user.token');
  const slugs = [];
  for (let i = 0; i < 10; i++) {
    const article = { title: `${PREFIX} ${i}`, description: 'load test', body: 'x'.repeat(2000), tagList: ['perf'] };
    const res = http.post(`${BASE}/api/articles`, JSON.stringify({ article }), params('create', token));
    if (res.status !== 201) fail(`create article: ${res.status}`);
    slugs.push(res.json('article.slug'));
  }
  return { token, slugs };
}

export default function ({ token, slugs }) {
  const slug = slugs[Math.floor(Math.random() * slugs.length)];
  const dice = Math.random();
  let res;
  if (dice < 0.4) res = http.get(`${BASE}/api/articles?limit=10`, params('list'));
  else if (dice < 0.7) res = http.get(`${BASE}/api/articles/${slug}`, params('article'));
  else if (dice < 0.8) res = http.get(`${BASE}/api/tags`, params('tags'));
  else if (dice < 0.9) res = http.get(`${BASE}/api/articles/${slug}/comments`, params('comments'));
  else if (dice < 0.95) res = http.get(`${BASE}/api/articles/feed`, params('feed', token));
  else res = http.post(`${BASE}/api/articles/${slug}/comments`, JSON.stringify({ comment: { body: PREFIX } }), params('comment', token));
  check(res, { '2xx': (r) => r.status >= 200 && r.status < 300 });
  sleep(0.2);
}

export function teardown({ token, slugs }) {
  for (const slug of slugs) http.del(`${BASE}/api/articles/${slug}`, null, params('delete', token));
}

export function handleSummary(data) {
  const result = {
    p95: data.metrics.http_req_duration.values['p(95)'],
    errorRate: data.metrics.http_req_failed.values.rate,
    requests: data.metrics.http_reqs.values.count,
  };
  return { [__ENV.OUT || 'result.json']: JSON.stringify(result), stdout: `${JSON.stringify(result)}\n` };
}

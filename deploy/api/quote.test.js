"use strict";
const test = require("node:test");
const assert = require("node:assert");
const { handler, parseChart, sessionState } = require("./quote.js");

const NOW = 1790967600; // 固定时间
const period = { pre: { start: NOW - 7200, end: NOW - 3600 }, regular: { start: NOW - 3600, end: NOW + 3600 }, post: { start: NOW + 3600, end: NOW + 7200 } };
const chart = (over = {}) => ({ chart: { result: [{ meta: { regularMarketPrice: 110, previousClose: 100, chartPreviousClose: 99, regularMarketTime: NOW - 5,
  regularMarketDayHigh: 111, regularMarketDayLow: 98, regularMarketVolume: 12345, currentTradingPeriod: period, ...over },
  timestamp: [NOW - 120, NOW - 60], indicators: { quote: [{ close: [109.5, null] }] } }] } });

function run(url, fetchImpl, headers = {}) {
  return new Promise((resolve) => {
    const res = { headers: {}, statusCode: 0, setHeader(k, v) { this.headers[k] = v; }, end(body) { resolve({ status: this.statusCode, headers: this.headers, body: JSON.parse(body) }); } };
    handler({ url, headers }, res, { fetch: fetchImpl, now: NOW * 1000 });
  });
}
const okFetch = (payload) => async () => ({ ok: true, status: 200, json: async () => payload });

test("parseChart：涨跌按前收盘计算，时段按交易时段判断", () => {
  const q = parseChart(chart(), NOW);
  assert.strictEqual(q.price, 110); assert.strictEqual(q.prev, 100); assert.strictEqual(q.chg, 10);
  assert.ok(Math.abs(q.pct - 10) < 1e-9); assert.strictEqual(q.state, "regular"); assert.strictEqual(q.ext, undefined);
  assert.strictEqual(parseChart(chart({ previousClose: undefined }), NOW).prev, 99);   // 退而用 chartPreviousClose
});

test("盘后会带上延长交易时段价格", () => {
  const post = chart({ currentTradingPeriod: { ...period, regular: { start: NOW - 9000, end: NOW - 5000 }, post: { start: NOW - 5000, end: NOW + 5000 } } });
  const q = parseChart(post, NOW);
  assert.strictEqual(q.state, "post"); assert.strictEqual(q.ext, 109.5); assert.ok(q.extPct < 0);
  assert.strictEqual(sessionState({ currentTradingPeriod: { regular: { start: 1, end: 2 } } }, NOW), "closed");
  assert.strictEqual(sessionState({}, NOW), "regular");                              // 24 小时品种
});

test("缺价格或空结果会报错", () => {
  assert.throws(() => parseChart({ chart: { result: [] } }, NOW));
  assert.throws(() => parseChart(chart({ regularMarketPrice: null }), NOW));
});

test("接口：成功、部分失败、参数校验、跨站拒绝、缓存头", async () => {
  const r = await run("/api/quote?s=AAPL,%5EVIX,AAPL", okFetch(chart()));
  assert.strictEqual(r.status, 200); assert.deepStrictEqual(Object.keys(r.body.quotes), ["AAPL", "^VIX"]);
  assert.match(r.headers["Cache-Control"], /s-maxage=10/);
  let calls = 0;
  const flaky = async (u) => { calls++; if (u.includes("BAD")) return { ok: false, status: 404 }; return { ok: true, json: async () => chart() }; };
  const m = await run("/api/quote?s=AAPL,BAD", flaky);
  assert.strictEqual(m.body.quotes.AAPL.ok, true); assert.strictEqual(m.body.quotes.BAD.ok, false); assert.match(m.body.quotes.BAD.error, /404/);
  const all = await run("/api/quote?s=BAD", flaky);
  assert.strictEqual(all.headers["Cache-Control"], "no-store");                       // 全失败不缓存
  for (const bad of ["/api/quote", "/api/quote?s=", "/api/quote?s=A;B", "/api/quote?s=" + Array.from({ length: 91 }, (_, i) => "S" + i).join(",")])
    assert.strictEqual((await run(bad, okFetch(chart()))).status, 400, bad);
  assert.strictEqual((await run("/api/quote?s=AAPL", okFetch(chart()), { "sec-fetch-site": "cross-site" })).status, 403);
  assert.strictEqual((await run("/api/quote?s=AAPL", okFetch(chart()), { "sec-fetch-site": "same-origin" })).status, 200);
});

test("上游抛异常时回退到第二个主机", async () => {
  const hosts = [];
  const f = async (u) => { hosts.push(new URL(u).host); if (hosts.length === 1) throw new Error("boom"); return { ok: true, json: async () => chart() }; };
  const r = await run("/api/quote?s=AAPL", f);
  assert.strictEqual(r.body.quotes.AAPL.ok, true); assert.deepStrictEqual(hosts, ["query1.finance.yahoo.com", "query2.finance.yahoo.com"]);
});

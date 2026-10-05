/**
 * 准实时行情代理（Vercel Function）：浏览器不能直接请求 Yahoo（没有 CORS 头），所以由这里在服务端取，
 * 再用边缘缓存（10 秒）合并所有访客的请求——不管多少人在看，对 Yahoo 的请求都是每 10 秒一轮。
 *
 * GET /api/quote?s=AAPL,MSFT,^VIX   →   { t, quotes: { AAPL: { ok, price, prev, chg, pct, time, state, hi, lo, vol, ext, extPct }, ... } }
 *
 * 数据来自 Yahoo Finance 的免费图表接口：美股通常接近实时，但没有任何延迟或可用性承诺，请勿当作交易依据。
 */
"use strict";

const HOSTS = ["query1.finance.yahoo.com", "query2.finance.yahoo.com"];
const SYMBOL = /^[A-Za-z0-9.^=\-]{1,14}$/;
const MAX_SYMBOLS = 90;
const TIMEOUT_MS = 6000;

function num(x) { return typeof x === "number" && Number.isFinite(x) ? x : null; }

/** 交易时段：根据 Yahoo 返回的 currentTradingPeriod 与当前时间判断（加密货币等 24 小时品种没有这个字段，当作盘中）。 */
function sessionState(meta, nowSec) {
  const p = meta && meta.currentTradingPeriod;
  if (!p || !p.regular) return "regular";
  const within = (w) => w && num(w.start) !== null && nowSec >= w.start && nowSec < w.end;
  if (within(p.regular)) return "regular";
  if (within(p.pre)) return "pre";
  if (within(p.post)) return "post";
  return "closed";
}

/** 把 Yahoo 的图表接口 JSON 变成一条精简行情。解析失败时抛错，由调用方记为该代码失败。 */
function parseChart(payload, nowSec) {
  const res = payload && payload.chart && payload.chart.result && payload.chart.result[0];
  if (!res) throw new Error("没有数据");
  const meta = res.meta || {};
  const price = num(meta.regularMarketPrice);
  const prev = num(meta.previousClose) ?? num(meta.chartPreviousClose);
  if (price === null) throw new Error("缺少价格");
  const state = sessionState(meta, nowSec);
  // 盘前盘后：用分钟线里最新的一根作为“延长交易时段价格”
  const closes = (res.indicators && res.indicators.quote && res.indicators.quote[0] && res.indicators.quote[0].close) || [];
  const stamps = res.timestamp || [];
  let ext = null;
  for (let i = closes.length - 1; i >= 0; i--) { if (num(closes[i]) !== null) { ext = { price: closes[i], time: stamps[i] || null }; break; } }
  const out = {
    ok: true, price, prev,
    chg: prev !== null ? price - prev : null,
    pct: prev ? (price / prev - 1) * 100 : null,
    time: num(meta.regularMarketTime), state,
    hi: num(meta.regularMarketDayHigh), lo: num(meta.regularMarketDayLow), vol: num(meta.regularMarketVolume),
  };
  if ((state === "pre" || state === "post") && ext && Math.abs(ext.price - price) > 1e-9) {
    out.ext = ext.price; out.extPct = (ext.price / price - 1) * 100;
  }
  return out;
}

async function fetchOne(symbol, fetchImpl, nowSec) {
  let lastErr = "未知错误";
  for (const host of HOSTS) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), TIMEOUT_MS);
    try {
      const url = `https://${host}/v8/finance/chart/${encodeURIComponent(symbol)}?range=1d&interval=1m&includePrePost=true`;
      const r = await fetchImpl(url, { signal: ctrl.signal, headers: { "User-Agent": "Mozilla/5.0 (compatible; stock-monitor)", Accept: "application/json" } });
      if (!r.ok) { lastErr = `HTTP ${r.status}`; continue; }
      return parseChart(await r.json(), nowSec);
    } catch (e) {
      lastErr = e && e.name === "AbortError" ? "超时" : String((e && e.message) || e);
    } finally { clearTimeout(timer); }
  }
  return { ok: false, error: lastErr };
}

async function handler(req, res, deps) {
  const fetchImpl = (deps && deps.fetch) || fetch;
  const nowSec = Math.floor(((deps && deps.now) || Date.now()) / 1000);
  // 只给本站页面用：拒绝别的网站跨站调用，避免被当成免费的 Yahoo 代理
  const site = req.headers["sec-fetch-site"];
  if (site && !["same-origin", "same-site", "none"].includes(site)) { res.statusCode = 403; res.end(JSON.stringify({ error: "forbidden" })); return; }
  const url = new URL(req.url, "http://localhost");
  const symbols = [...new Set((url.searchParams.get("s") || "").split(",").map((x) => x.trim()).filter(Boolean))];
  res.setHeader("Content-Type", "application/json; charset=utf-8");
  if (!symbols.length || symbols.length > MAX_SYMBOLS || !symbols.every((x) => SYMBOL.test(x))) {
    res.statusCode = 400; res.end(JSON.stringify({ error: `参数 s 需要 1~${MAX_SYMBOLS} 个合法代码，用逗号分隔` })); return;
  }
  const results = await Promise.all(symbols.map((s) => fetchOne(s, fetchImpl, nowSec)));
  const quotes = {};
  symbols.forEach((s, i) => { quotes[s] = results[i]; });
  const anyOk = results.some((r) => r.ok);
  // 边缘缓存 10 秒；全部失败时不缓存，免得把一次故障钉在缓存里
  res.setHeader("Cache-Control", anyOk ? "public, s-maxage=10, stale-while-revalidate=20" : "no-store");
  res.statusCode = 200;
  res.end(JSON.stringify({ t: nowSec, quotes }));
}

module.exports = (req, res) => handler(req, res);
module.exports.handler = handler;
module.exports.parseChart = parseChart;
module.exports.sessionState = sessionState;

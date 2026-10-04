"""数据源解析器与 HTTP 客户端的测试。样本数据按各接口的公开格式构造（沙箱无法联网，真实接口在 Actions 里验证）。"""
from __future__ import annotations

import gzip
import json
from datetime import date, datetime, timezone

import pytest
import requests

from stockmonitor.models import Bar, Series
from stockmonitor.providers import buzz, cnn, fred, news, yahoo
from stockmonitor.providers.cache import PriceCache
from stockmonitor.providers.http import FetchError, Http


# ---------------------------------------------------------------- HTTP 客户端

class FakeResp:
    def __init__(self, status=200, text="", json_data=None, headers=None):
        self.status_code, self.text, self._json, self.headers = status, text, json_data, headers or {}

    def json(self):
        if self._json is None:
            raise ValueError("no json")
        return self._json


class FakeSession:
    def __init__(self, script):
        self.script, self.calls = list(script), []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append((url, params, headers))
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def make_http(script, **kw):
    sleeps: list[float] = []
    clock = {"t": 0.0}
    http = Http(FakeSession(script), sleep=lambda s: (sleeps.append(s), clock.__setitem__("t", clock["t"] + s)),
                clock=lambda: clock["t"], min_interval=kw.pop("min_interval", 0.0), **kw)
    return http, sleeps


def test_http_retries_429_then_succeeds():
    http, sleeps = make_http([FakeResp(429), FakeResp(429), FakeResp(200, "ok")])
    assert http.get("https://x.test/a").text == "ok"
    assert len(sleeps) == 2 and sleeps[1] > sleeps[0]  # 指数退避


def test_http_respects_retry_after_and_caps_it():
    http, sleeps = make_http([FakeResp(429, headers={"Retry-After": "3"}), FakeResp(429, headers={"Retry-After": "999"}), FakeResp(200, "ok")])
    http.get("https://x.test/a")
    assert sleeps == [3.0, 30.0]


def test_http_does_not_retry_404():
    http, sleeps = make_http([FakeResp(404)])
    with pytest.raises(FetchError) as ei:
        http.get("https://x.test/a")
    assert ei.value.status == 404 and sleeps == []


def test_http_gives_up_after_retries_with_clear_message():
    http, _ = make_http([FakeResp(503)] * 4, retries=3)
    with pytest.raises(FetchError, match=r"HTTP 503.*重试 3 次"):
        http.get("https://x.test/a")


def test_http_network_errors_are_retried():
    http, _ = make_http([requests.ConnectionError("boom"), FakeResp(200, "ok")])
    assert http.get("https://x.test/a").text == "ok"


def test_http_throttles_same_host():
    http, sleeps = make_http([FakeResp(200, "a"), FakeResp(200, "b")], min_interval=0.5)
    http.get("https://x.test/1")
    http.get("https://x.test/2")
    assert sleeps == [0.5]


def test_http_get_json_rejects_non_json():
    http, _ = make_http([FakeResp(200, "<html>")])
    with pytest.raises(FetchError, match="JSON"):
        http.get_json("https://x.test/a")


# ---------------------------------------------------------------- Yahoo

def _ts(y, m, d, hh=13, mm=30):
    return int(datetime(y, m, d, hh, mm, tzinfo=timezone.utc).timestamp())


def chart_payload(**over):
    # 9 条时间戳：9/30 全是 null（停牌/缺数据），10/2 出现两根（日线 + 收盘后的实时一根）
    base = {
        "chart": {"error": None, "result": [{
            "meta": {"currency": "USD", "symbol": "SPY", "exchangeTimezoneName": "America/New_York", "gmtoffset": -14400,
                     "regularMarketPrice": 105.0, "instrumentType": "ETF", "longName": "SPDR S&P 500 ETF"},
            "timestamp": [_ts(2026, 9, 23), _ts(2026, 9, 24), _ts(2026, 9, 25), _ts(2026, 9, 28), _ts(2026, 9, 29),
                          _ts(2026, 9, 30), _ts(2026, 10, 1), _ts(2026, 10, 2), _ts(2026, 10, 2, 20, 0)],
            "indicators": {"quote": [{
                "open":   [100, 100.5, 101, 101.5, 101.8, None, 103, 104, 104],
                "high":   [101, 101.5, 102, 102.5, 103, None, 105, 106, 106.5],
                "low":    [99, 100, 100.5, 101, 101.2, None, 102, 103, 103],
                "close":  [100.5, 101, 101.5, 101.8, 102, None, 104, 105, 105.5],
                "volume": [900, 950, 1000, 1050, 1100, None, 1300, 1400, 1450],
            }]},
        }]},
    }
    base["chart"]["result"][0].update(over)
    return base


def test_yahoo_parse_skips_null_bars_and_dedupes_same_day():
    s = yahoo.parse_chart("SPY", chart_payload())
    assert [b.d for b in s.bars] == [date(2026, 9, 23), date(2026, 9, 24), date(2026, 9, 25), date(2026, 9, 28),
                                     date(2026, 9, 29), date(2026, 10, 1), date(2026, 10, 2)]
    assert s.bars[-1].c == 105.5 and s.bars[-1].v == 1450  # 同一天两根，保留后一根
    assert s.source == "yahoo" and s.meta["instrumentType"] == "ETF"


def test_yahoo_timestamp_uses_exchange_timezone():
    # 美东 09:30 对应 13:30 UTC，日期应仍是当天；若按 UTC+8 转换会错成次日
    s = yahoo.parse_chart("SPY", chart_payload())
    assert s.bars[0].d == date(2026, 9, 23)


def test_yahoo_repairs_inconsistent_high_low():
    p = chart_payload()
    q = p["chart"]["result"][0]["indicators"]["quote"][0]
    q["high"][0], q["low"][0] = 100.0, 102.0  # 高 < 收，低 > 收
    b = yahoo.parse_chart("SPY", p).bars[0]
    assert b.h >= max(b.o, b.c) and b.l <= min(b.o, b.c)


def test_yahoo_error_payload_and_empty_result():
    with pytest.raises(FetchError, match="No data found"):
        yahoo.parse_chart("ZZZ", {"chart": {"result": None, "error": {"code": "Not Found", "description": "No data found, symbol may be delisted"}}})
    with pytest.raises(FetchError, match="没有返回数据"):
        yahoo.parse_chart("ZZZ", {"chart": {"result": [], "error": None}})
    with pytest.raises(FetchError, match="有效日线只有"):
        yahoo.parse_chart("ZZZ", chart_payload(timestamp=[_ts(2026, 9, 28)], indicators={"quote": [{"open": [1], "high": [1], "low": [1], "close": [1], "volume": [1]}]}))


def test_yahoo_rejects_nan_and_nonpositive_close():
    p = chart_payload()
    q = p["chart"]["result"][0]["indicators"]["quote"][0]
    q["close"][2] = float("nan")   # 9/25
    q["close"][4] = 0              # 9/29
    dates = [b.d for b in yahoo.parse_chart("SPY", p).bars]
    assert date(2026, 9, 25) not in dates and date(2026, 9, 29) not in dates and len(dates) == 5


def test_yahoo_fetch_falls_back_to_second_host_and_quotes_symbol():
    http, _ = make_http([FakeResp(403), FakeResp(200, json_data=chart_payload())])
    s = yahoo.fetch_series(http, "^GSPC")
    urls = [c[0] for c in http.session.calls]
    assert "query1" in urls[0] and "query2" in urls[1]
    assert "%5EGSPC" in urls[0]  # ^ 必须被转义
    assert len(s.bars) == 7


def test_yahoo_fetch_404_is_reported_as_unknown_symbol():
    http, _ = make_http([FakeResp(404)])
    with pytest.raises(FetchError, match="找不到代码 ZZZZ"):
        yahoo.fetch_series(http, "ZZZZ")


# ---------------------------------------------------------------- FRED

def test_fred_parse_csv_handles_headers_and_missing_values():
    text = "observation_date,DGS10\n2026-09-29,4.15\n2026-09-30,.\n2026-10-01,4.20\n2026-10-02,\n"
    assert fred.parse_csv(text) == [(date(2026, 9, 29), 4.15), (date(2026, 10, 1), 4.20)]
    assert fred.parse_csv("DATE,X\n2026-01-02,1\r\n2026-01-01,2\r\n")[0][0] == date(2026, 1, 1)  # 排序 + CRLF
    with pytest.raises(FetchError):
        fred.parse_csv("observation_date,DGS10\n")


# ---------------------------------------------------------------- 新闻

RSS = """<?xml version="1.0"?><rss><channel>
<item><title>Apple beats estimates as iPhone demand surges - Reuters</title><link>https://example.com/a</link>
<pubDate>Sat, 03 Oct 2026 10:00:00 GMT</pubDate><source url="https://reuters.com">Reuters</source></item>
<item><title>Apple beats estimates as iPhone demand surges - Reuters</title><link>https://example.com/dup</link>
<pubDate>Sat, 03 Oct 2026 09:00:00 GMT</pubDate></item>
<item><title>Old story</title><link>https://example.com/old</link><pubDate>Mon, 01 Jan 2024 00:00:00 GMT</pubDate></item>
<item><title>Evil link</title><link>javascript:alert(1)</link><pubDate>Fri, 02 Oct 2026 12:00:00 GMT</pubDate></item>
<item><title></title><link>https://example.com/empty</link></item>
</channel></rss>"""
NOW = datetime(2026, 10, 4, 12, 0, tzinfo=timezone.utc)


def test_rss_parse_strips_source_suffix_and_sanitizes_links():
    items = news.parse_rss(RSS, strip_source_suffix=True)
    assert items[0].title == "Apple beats estimates as iPhone demand surges" and items[0].source == "Reuters"
    evil = next(h for h in items if h.title == "Evil link")
    assert evil.link == ""
    assert all(h.title for h in items)


def test_rss_select_dedupes_filters_old_and_scores():
    picked = news.select(news.parse_rss(RSS, strip_source_suffix=True), NOW, limit=8, max_age_hours=96)
    titles = [h.title for h in picked]
    assert "Old story" not in titles
    assert len([t for t in titles if t.startswith("Apple beats")]) == 1
    assert picked[0].score > 0.15  # 正面标题已打分
    assert picked[0].published >= picked[-1].published  # 新的在前


def test_rss_rejects_entity_bombs_and_garbage():
    bomb = '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><rss><channel><item><title>&a;</title></item></channel></rss>'
    with pytest.raises(FetchError, match="DOCTYPE"):
        news.parse_rss(bomb)
    with pytest.raises(FetchError, match="解析失败"):
        news.parse_rss("<rss><channel>")


def test_rss_title_dash_without_source_tag_only_stripped_when_tail_is_short():
    xml = "<rss><channel><item><title>Fed holds rates - markets rally - Bloomberg</title></item></channel></rss>"
    assert news.parse_rss(xml, strip_source_suffix=True)[0].title == "Fed holds rates - markets rally"
    long_tail = "<rss><channel><item><title>A - " + "x" * 60 + "</title></item></channel></rss>"
    assert news.parse_rss(long_tail, strip_source_suffix=True)[0].title.startswith("A - xxx")


# ---------------------------------------------------------------- CNN / 热度

CNN_PAYLOAD = {
    "fear_and_greed": {"score": 41.7, "rating": "fear", "timestamp": "2026-10-02T23:59:53+00:00",
                       "previous_close": 44.0, "previous_1_week": 55.2, "previous_1_month": 61.0, "previous_1_year": 30.5},
    "market_momentum_sp500": {"score": 60.1, "rating": "greed"}, "put_call_options": {"score": 12.0, "rating": "extreme fear"},
    "market_volatility_vix": {"score": None, "rating": "neutral"},
}


def test_cnn_parse():
    r = cnn.parse(CNN_PAYLOAD)
    assert r["score"] == 41.7 and r["label"] == "恐惧" and r["prev"]["1w"] == 55.2
    names = {c["name"]: c["score"] for c in r["components"]}
    assert names == {"市场动量": 60.1, "看跌/看涨期权比": 12.0}  # 缺分数的分项被忽略
    assert cnn.parse({}) is None and cnn.parse({"fear_and_greed": {"score": "x"}}) is None


def test_cnn_fetch_sends_browser_headers_and_raises_on_bad_payload():
    http, _ = make_http([FakeResp(200, json_data=CNN_PAYLOAD)])
    cnn.fetch(http, date(2026, 10, 4))
    url, _, headers = http.session.calls[0]
    assert url.endswith("/graphdata/2026-10-04") and "Mozilla" in headers["User-Agent"] and headers["Referer"].startswith("https://edition.cnn.com")
    http2, _ = make_http([FakeResp(200, json_data={"x": 1})])
    with pytest.raises(FetchError):
        cnn.fetch(http2, date(2026, 10, 4))


def test_buzz_parse_normalizes_tickers():
    rows = buzz.parse({"results": [
        {"rank": 2, "ticker": "brk.b", "name": "Berkshire", "mentions": "15", "upvotes": 40, "rank_24h_ago": 5, "mentions_24h_ago": 9},
        {"rank": 1, "ticker": "NVDA", "name": "Nvidia", "mentions": 99, "upvotes": 300, "rank_24h_ago": None, "mentions_24h_ago": None},
        {"ticker": "", "rank": 3}, {"rank": "x", "ticker": "BAD"},
    ]})
    assert [r["ticker"] for r in rows] == ["NVDA", "BRK-B"]
    assert rows[1]["mentions"] == 15 and rows[0]["rank_24h_ago"] is None


# ---------------------------------------------------------------- 缓存

def sample_series(symbol="AAPL", n=5):
    bars = [Bar(date(2026, 9, 28 + i) if i < 3 else date(2026, 10, i - 2), 1 + i, 2 + i, 0.5 + i, 1.5 + i, 100 * i) for i in range(n)]
    return Series(symbol, bars, source="yahoo", meta={"currency": "USD", "weird": object()})


def test_cache_roundtrip_marks_stale(tmp_path):
    cache = PriceCache(tmp_path)
    s = sample_series("BRK-B")
    cache.save(s, NOW)
    got = cache.load("BRK-B")
    assert got.stale and got.source == "cache" and got.bars == s.bars
    assert got.meta["currency"] == "USD" and "weird" not in got.meta
    assert cache.load("NOPE") is None


def test_cache_handles_special_symbols_and_corruption(tmp_path):
    cache = PriceCache(tmp_path)
    cache.save(sample_series("^GSPC"), NOW)
    assert cache.load("^GSPC") is not None
    (tmp_path / "BAD.json.gz").write_bytes(b"not gzip")
    assert cache.load("BAD") is None
    (tmp_path / "BAD2.json.gz").write_bytes(gzip.compress(b'{"bars": [["x"]]}'))
    assert cache.load("BAD2") is None


def test_cache_never_stores_demo_data(tmp_path):
    s = sample_series("DEMO")
    s.source = "demo"
    cache = PriceCache(tmp_path)
    cache.save(s, NOW)
    assert cache.load("DEMO") is None

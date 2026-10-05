"""实时页面：数据包读写、分钟线拼日线、并入基线、整页重新分析与降级。全部不联网。"""
from __future__ import annotations

import importlib.util
import json
import shutil
from dataclasses import replace
from datetime import date, datetime, timezone

import pytest

from stockmonitor import bundle as bm
from stockmonitor import livepage as lp
from stockmonitor.models import Bar, Headline
from stockmonitor.providers import yahoo
from stockmonitor.providers.http import FetchError, Http

from .conftest import NOW, ROOT

OPEN_NOW = datetime(2026, 10, 5, 15, 0, tzinfo=timezone.utc)      # 周一 11:00 美东，盘中


# ---------------------------------------------------------------- 数据包

def test_bundle_roundtrip_is_lossless(bundle, tmp_path):
    path = tmp_path / "b.json.gz"
    bm.save(bundle, path)
    back = bm.load(path)
    assert back.series.keys() == bundle.series.keys() and back.fred == bundle.fred and back.quality == bundle.quality
    s0, s1 = bundle.series["AAPL"], back.series["AAPL"]
    assert s1.bars == s0.bars and s1.source == s0.source and s1.meta == s0.meta
    assert back.news["AAPL"][0] == bundle.news["AAPL"][0] and back.market_news == bundle.market_news
    assert back.demo == bundle.demo and back.fetched_at == bundle.fetched_at and path.stat().st_size < 4_000_000


def test_bundle_rejects_unknown_version():
    with pytest.raises(ValueError, match="版本"):
        bm.from_dict({"version": 99})


# ---------------------------------------------------------------- 分钟线拼日线

def minute_payload(**meta_over):
    t0 = 1_790_000_000
    meta = {"regularMarketPrice": 105.0, "regularMarketDayHigh": 106.0, "regularMarketDayLow": 99.5, "regularMarketVolume": 5000,
            "exchangeTimezoneName": "America/New_York", "currentTradingPeriod": {"regular": {"start": t0, "end": t0 + 600}}}
    meta.update(meta_over)
    return {"chart": {"result": [{"meta": meta, "timestamp": [t0 - 60, t0, t0 + 60, t0 + 120, t0 + 700],
            "indicators": {"quote": [{"open": [90, 100, 101, 104, 120], "high": [91, 101, 103, 105, 121], "low": [89, 99.5, 100, 103, 119],
                                       "close": [90.5, 100.5, 102, 105, 120.5], "volume": [10, 100, 200, 300, 400]}]}}]}}


def test_parse_today_uses_only_the_regular_session_and_official_readings():
    bar = yahoo.parse_today(minute_payload())
    assert (bar.o, bar.h, bar.l, bar.c, bar.v) == (100, 106.0, 99.5, 105.0, 5000)      # 盘前(90)与盘后(120)的分钟线不算
    assert bar.d == datetime.fromtimestamp(1_790_000_120, tz=timezone.utc).astimezone(__import__("zoneinfo").ZoneInfo("America/New_York")).date()


def test_parse_today_falls_back_to_minute_aggregates_and_handles_no_session_yet():
    bar = yahoo.parse_today(minute_payload(regularMarketPrice=None, regularMarketDayHigh=None, regularMarketDayLow=None, regularMarketVolume=None))
    assert (bar.o, bar.h, bar.l, bar.c, bar.v) == (100, 105, 99.5, 105, 600)
    pre = minute_payload(currentTradingPeriod={"regular": {"start": 1_790_100_000, "end": 1_790_103_600}})
    assert yahoo.parse_today(pre) is None                                              # 还没开盘：沿用基线
    with pytest.raises(FetchError):
        yahoo.parse_today({"chart": {"result": []}})


def test_merge_today_replaces_appends_or_ignores(bundle):
    s = bundle.series["AAPL"]
    last = s.bars[-1]
    same = lp.merge_today(s, Bar(last.d, 1, 9, 1, 5, 7))
    assert same.bars[-1].c == 5 and len(same.bars) == len(s.bars) and same.source == "yahoo-live"
    nxt = lp.merge_today(s, Bar(date.fromordinal(last.d.toordinal() + 1), 1, 9, 1, 5, 7))
    assert len(nxt.bars) == len(s.bars) + 1
    assert lp.merge_today(s, Bar(date.fromordinal(last.d.toordinal() - 3), 1, 9, 1, 5, 7)) is s
    assert lp.merge_today(s, None) is s and len(s.bars) == len(bundle.series["AAPL"].bars)   # 不改动基线


# ---------------------------------------------------------------- 整页重新分析

class Fakes:
    """假抓取函数：今天这根日线在基线收盘价上乘一个系数，并记录调用次数。"""

    def __init__(self, bundle, factor=1.05, fail_bars=(), fail_news=False, fail_cnn=False):
        self.bundle, self.factor, self.fail_bars, self.fail_news, self.fail_cnn = bundle, factor, set(fail_bars), fail_news, fail_cnn
        self.calls = {"bar": 0, "news": 0, "cnn": 0}

    def fetchers(self):
        def today_bar(http, sym):
            self.calls["bar"] += 1
            if sym in self.fail_bars:
                raise FetchError("HTTP 429")
            last = self.bundle.series[sym].bars[-1]
            nd = date.fromordinal(last.d.toordinal() + 1)
            c = round(last.c * self.factor, 2)
            return Bar(nd, last.c, max(last.c, c) * 1.002, min(last.c, c) * 0.998, c, last.v * 0.6)

        def yahoo_news(http, sym):
            self.calls["news"] += 1
            if self.fail_news:
                raise FetchError("HTTP 503")
            return [Headline(f"{sym} shares jump on strong demand", "https://example.com/n", "测试", OPEN_NOW)]

        def google_news(http, q):
            if self.fail_news:
                raise FetchError("HTTP 503")
            return [Headline(f"{q} rally continues", "https://example.com/g", "测试", OPEN_NOW)]

        def cnn(http, today):
            self.calls["cnn"] += 1
            if self.fail_cnn:
                raise FetchError("HTTP 418")
            return {"score": 61.0, "label": "贪婪", "asof": "", "prev": {"1d": 50.0, "1w": 40.0, "1m": 30.0, "1y": 20.0}, "components": []}

        return lp.Fetchers(today_bar=today_bar, yahoo_news=yahoo_news, google_news=google_news, cnn=cnn,
                           buzz=lambda http: [{"rank": 1, "ticker": "AAPL", "name": "Apple", "mentions": 9, "upvotes": 1, "rank_24h_ago": 2, "mentions_24h_ago": 3}],
                           treasury=lambda http, today: {"DGS10": [(date(2026, 10, 2), 5.5)], "DGS2": [(date(2026, 10, 2), 4.9)], "T10Y2Y": [(date(2026, 10, 2), 0.6)]})


@pytest.fixture()
def root(tmp_path, bundle):
    (tmp_path / "_live").mkdir()
    bm.save(replace(bundle, demo=False), tmp_path / "_live" / "bundle.json.gz")
    shutil.copy(ROOT / "config.toml", tmp_path / "config.toml")
    shutil.copytree(ROOT / "content", tmp_path / "content")
    (tmp_path / "data").mkdir()
    lp._STATE.clear()
    yield tmp_path
    lp._STATE.clear()


def test_render_live_reanalyses_with_the_fresh_bar(root, bundle):
    fk = Fakes(bundle, factor=1.05)
    html = lp.render_live(root, OPEN_NOW, fk.fetchers())
    assert 'data-live="1"' in html and "盘中快照" in html
    # 页面里 AAPL 的价格已经是“今天这根日线”的收盘价，而不是基线的收盘价
    base_close = bundle.series["AAPL"].bars[-1].c
    fresh = round(base_close * 1.05, 2)
    assert f"{fresh:,.2f}" in html and f"{base_close:,.2f}" not in html.split('id="watchlist"')[1].split("</tbody>")[0]
    assert "shares jump on strong demand" in html and "贪婪" in html and "5.50" in html     # 新闻、CNN、财政部利率都是新取的
    assert fk.calls["bar"] == len(bundle.series)


def test_ttl_cache_avoids_refetching_within_the_window_and_refetches_after(root, bundle):
    fk = Fakes(bundle)
    clock = {"t": 0.0}
    st = lp._load(root)
    st["cache"] = lp.TTLCache(clock=lambda: clock["t"])
    lp.render_live(root, OPEN_NOW, fk.fetchers())
    first = dict(fk.calls)
    clock["t"] = 5.0
    lp.render_live(root, OPEN_NOW, fk.fetchers())
    assert fk.calls == first                                    # 12 秒内：全部命中缓存
    clock["t"] = 20.0
    lp.render_live(root, OPEN_NOW, fk.fetchers())
    assert fk.calls["bar"] == 2 * first["bar"] and fk.calls["news"] == first["news"]    # 行情过期重取，新闻（5 分钟）还在缓存里


def test_partial_failures_degrade_with_notes(root, bundle):
    fk = Fakes(bundle, fail_bars={"AAPL", "MSFT"}, fail_news=True, fail_cnn=True)
    html = lp.render_live(root, OPEN_NOW, fk.fetchers())
    assert "2 个代码这次没取到" in html and "CNN 恐惧与贪婪" in html and "新闻：" in html
    assert "AAPL" in html                                           # 没取到行情的代码仍用基线数据显示


def test_everything_failing_raises_so_the_caller_can_serve_the_snapshot(root, bundle):
    fk = Fakes(bundle, fail_bars=set(bundle.series))
    with pytest.raises(FetchError, match="所有代码"):
        lp.render_live(root, OPEN_NOW, fk.fetchers())
    assert lp.read_snapshot(root) is None
    (root / "_live" / "snapshot.html").write_text("<html>snap</html>", encoding="utf-8")
    assert lp.read_snapshot(root) == "<html>snap</html>"


# ---------------------------------------------------------------- Vercel 入口

def load_module(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "deploy" / "api" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def call_handler(mod):
    import io

    class Req(mod.handler):
        def __init__(self):
            self.wfile, self.status, self.hdrs = io.BytesIO(), None, {}

        def send_response(self, code, message=None): self.status = code
        def send_header(self, k, v): self.hdrs[k] = v
        def end_headers(self): pass

    r = Req()
    r.do_GET()
    return r.status, r.hdrs, r.wfile.getvalue().decode("utf-8")


def test_page_function_serves_live_html_and_falls_back_to_the_snapshot(root, bundle, monkeypatch):
    mod = load_module("page")
    monkeypatch.setattr(mod, "ROOT", str(root))
    fk = Fakes(bundle)
    monkeypatch.setattr(lp, "render_live", lambda r, **k: "<html>LIVE</html>")
    status, hdrs, body = call_handler(mod)
    assert status == 200 and hdrs["X-Live"] == "ok" and "s-maxage=15" in hdrs["Cache-Control"] and body == "<html>LIVE</html>"
    (root / "_live" / "snapshot.html").write_text("<html>SNAP</html>", encoding="utf-8")
    monkeypatch.setattr(lp, "render_live", lambda r, **k: (_ for _ in ()).throw(FetchError("boom")))
    status, hdrs, body = call_handler(mod)
    assert status == 200 and hdrs["X-Live"] == "fallback-snapshot" and hdrs["Cache-Control"] == "no-store" and body == "<html>SNAP</html>"
    (root / "_live" / "snapshot.html").unlink()
    status, hdrs, body = call_handler(mod)
    assert status == 500 and hdrs["X-Live"] == "error"


def test_health_function_reports_import_and_bundle(root, monkeypatch):
    mod = load_module("health")
    monkeypatch.setattr(mod, "ROOT", str(root))
    status, _, body = call_handler(mod)
    info = json.loads(body)
    assert status == 200 and info["import"] == "ok" and info["bundle_mb"] > 0


def test_vercel_config_routes_live_and_includes_the_files_the_function_needs():
    cfg = json.loads((ROOT / "deploy" / "vercel.json").read_text(encoding="utf-8"))
    assert {"source": "/live", "destination": "/api/page"} in cfg["rewrites"]
    inc = cfg["functions"]["api/page.py"]["includeFiles"]
    assert all(x in inc for x in ("stockmonitor", "content", "_live", "config.toml"))

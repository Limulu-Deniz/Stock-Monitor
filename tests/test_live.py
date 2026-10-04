"""live.fetch_all 的降级逻辑：用注入的假抓取函数模拟各种故障。"""
from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest

from stockmonitor.models import Headline
from stockmonitor.providers import live
from stockmonitor.providers.cache import PriceCache
from stockmonitor.providers.http import FetchError, Http

from .conftest import NOW


def headline(title="Stock rallies on strong demand", hours=3):
    return Headline(title, "https://example.com/x", "测试源", NOW - timedelta(hours=hours))


class Script:
    """记录调用并按配置制造故障的假抓取函数集合。"""

    def __init__(self, bundle, *, series_fail=(), yahoo_news_empty=False, google_fail=False, cnn_fail=False, buzz_fail=False,
                 fred_fail=False, treasury_fail=False, fred_http_error=()):
        self.bundle, self.series_fail = bundle, set(series_fail)
        self.yahoo_news_empty, self.google_fail, self.cnn_fail, self.buzz_fail, self.fred_fail = (
            yahoo_news_empty, google_fail, cnn_fail, buzz_fail, fred_fail)
        self.treasury_fail, self.fred_http_error = treasury_fail, set(fred_http_error)
        self.series_calls: list[str] = []
        self.fred_calls: list[str] = []
        self.treasury_calls = 0

    def fetchers(self):
        def series(http, sym, rng):
            self.series_calls.append(sym)
            if sym in self.series_fail:
                raise FetchError("HTTP 429（已重试 3 次）")
            return replace(self.bundle.series[sym], source="yahoo")  # 演示数据不入缓存，所以改标成真实来源

        def treasury(http, today):
            self.treasury_calls += 1
            if self.treasury_fail:
                raise FetchError("HTTP 503（已重试 1 次）")
            return {sid: self.bundle.fred[sid] for sid in ("DGS10", "DGS2", "T10Y2Y")}

        def fred(http, sid, today):
            self.fred_calls.append(sid)
            if sid in self.fred_http_error:
                raise FetchError("HTTP 404", 404)
            if self.fred_fail:
                raise FetchError("网络错误：ReadTimeout（已重试 1 次）")   # 没有状态码 = 网络层失败
            return self.bundle.fred.get(sid, [(today, 1.0)] * 3)

        def yahoo_news(http, sym):
            if self.yahoo_news_empty:
                return []
            return [headline(f"{sym} stock rallies on strong demand")]

        def google_news(http, q):
            if self.google_fail:
                raise FetchError("HTTP 503")
            return [headline(f"Google: {q} beats estimates")]

        def cnn(http, today):
            if self.cnn_fail:
                raise FetchError("HTTP 418")
            return {"score": 50.0, "label": "中性"}

        def buzz(http):
            if self.buzz_fail:
                raise FetchError("HTTP 502")
            return [{"rank": 1, "ticker": "NVDA"}]

        return live.Fetchers(series=series, treasury=treasury, fred=fred, yahoo_news=yahoo_news, google_news=google_news,
                             cnn=cnn, buzz=buzz)


@pytest.fixture
def http():
    return Http(session=object())  # 假抓取函数不会真的用到它


def run(cfg, bundle, tmp_path, http, script=None, **kw):
    script = script or Script(bundle)
    cache = kw.pop("cache", PriceCache(tmp_path))
    out = live.fetch_all(cfg, http=http, cache=cache, now=NOW, fetchers=script.fetchers(), **kw)
    return out, script, cache


def test_priority_order_starts_with_benchmark_and_vix(cfg):
    order = live.priority_order(cfg)
    assert order[:2] == ["SPY", "^VIX"]
    assert len(order) == len(set(order)) and set(cfg.all_symbols()) <= set(order)
    assert order[2] == cfg.watchlist[0].symbol  # 然后是自选股


def test_happy_path_loads_everything_and_writes_cache(cfg, bundle, tmp_path, http):
    out, script, cache = run(cfg, bundle, tmp_path, http)
    assert set(out.series) == set(cfg.all_symbols())
    assert out.quality == [] and out.cnn and out.buzz and out.market_news
    assert set(out.news) == {i.symbol for i in cfg.watchlist}
    assert all(h.score != 0 for h in out.news["AAPL"])  # 已打情绪分
    assert cache.load("AAPL") is not None


def test_failed_symbol_falls_back_to_stale_cache_and_says_so(cfg, bundle, tmp_path, http):
    run(cfg, bundle, tmp_path, http)                        # 先成功一次，填满缓存
    out, _, _ = run(cfg, bundle, tmp_path, http, Script(bundle, series_fail={"AAPL"}))
    s = out.series["AAPL"]
    assert s.stale and s.source == "cache"
    assert any("AAPL" in q and "缓存" in q for q in out.quality)


def test_failed_symbol_without_cache_is_skipped_but_run_continues(cfg, bundle, tmp_path, http):
    out, _, _ = run(cfg, bundle, tmp_path, http, Script(bundle, series_fail={"MSFT"}))
    assert "MSFT" not in out.series and "AAPL" in out.series
    assert any("MSFT" in q and "没有缓存" in q for q in out.quality)


def test_missing_benchmark_is_fatal(cfg, bundle, tmp_path, http):
    with pytest.raises(FetchError, match="基准 SPY"):
        run(cfg, bundle, tmp_path, http, Script(bundle, series_fail={"SPY"}))


def test_all_watchlist_missing_is_fatal(cfg, bundle, tmp_path, http):
    with pytest.raises(FetchError, match="自选股一只都没有"):
        run(cfg, bundle, tmp_path, http, Script(bundle, series_fail={i.symbol for i in cfg.watchlist}))


def test_news_falls_back_to_google_then_counts_total_failures(cfg, bundle, tmp_path, http):
    out, _, _ = run(cfg, bundle, tmp_path, http, Script(bundle, yahoo_news_empty=True))
    assert out.news["AAPL"][0].title.startswith("Google:")
    out2, _, _ = run(cfg, bundle, tmp_path, http, Script(bundle, yahoo_news_empty=True, google_fail=True))
    assert out2.news["AAPL"] == [] and any("两个来源都没抓到" in q for q in out2.quality)
    assert out2.market_news == []


def test_optional_sources_fail_softly(cfg, bundle, tmp_path, http):
    out, _, _ = run(cfg, bundle, tmp_path, http, Script(bundle, cnn_fail=True, buzz_fail=True, fred_fail=True, treasury_fail=True))
    assert out.cnn is None and out.buzz == [] and out.fred == {}
    text = "\n".join(out.quality)
    assert "CNN" in text and "Reddit" in text and "FRED" in text and "财政部" in text


def test_treasury_supplies_rates_and_fred_only_fills_the_credit_spread(cfg, bundle, tmp_path, http):
    out, script, _ = run(cfg, bundle, tmp_path, http)
    assert {"DGS10", "DGS2", "T10Y2Y", "BAMLH0A0HYM2"} <= set(out.fred)
    assert script.treasury_calls == 1
    assert script.fred_calls == ["BAMLH0A0HYM2"]       # 财政部已有的序列不再去 FRED 取；^VIX 在，所以也不取 VIXCLS
    assert out.quality == []


def test_fred_network_failure_stops_further_fred_attempts(cfg, bundle, tmp_path, http):
    """FRED 网站在 GitHub 运行器上会超时：第一次网络层失败后不再逐个重试剩下的序列，只留一条说明。"""
    out, script, _ = run(cfg, bundle, tmp_path, http, Script(bundle, fred_fail=True, treasury_fail=True))
    assert script.fred_calls == ["BAMLH0A0HYM2"]
    notes = [q for q in out.quality if q.startswith("FRED")]
    assert len(notes) == 1 and "高收益债利差缺失" in notes[0] and "HYG" in notes[0]


def test_fred_http_error_for_one_series_does_not_stop_the_others(cfg, bundle, tmp_path, http):
    out, script, _ = run(cfg, bundle, tmp_path, http, Script(bundle, treasury_fail=True, fred_http_error={"DGS10"}))
    assert script.fred_calls == ["BAMLH0A0HYM2", "DGS10", "DGS2", "T10Y2Y"]
    assert "DGS10" not in out.fred and {"DGS2", "T10Y2Y", "BAMLH0A0HYM2"} <= set(out.fred)
    assert any("FRED DGS10" in q for q in out.quality) and any("财政部" in q for q in out.quality)


def test_fred_vix_is_only_fetched_when_yahoo_vix_is_missing(cfg, bundle, tmp_path, http):
    out, script, _ = run(cfg, bundle, tmp_path, http, Script(bundle, series_fail={"^VIX"}))
    assert "VIXCLS" in script.fred_calls and "^VIX" not in out.series


def test_news_can_be_disabled_by_config(cfg, bundle, tmp_path, http):
    off = replace(cfg, news=False, cnn_fear_greed=False, reddit_buzz=False)
    out, _, _ = run(off, bundle, tmp_path, http)
    assert out.news == {} and out.market_news == [] and out.cnn is None and out.buzz == []


def test_time_budget_exhaustion_degrades_to_cache_and_skips_optional_sources(cfg, bundle, tmp_path, http):
    run(cfg, bundle, tmp_path, http)  # 填缓存
    ticks = iter(range(10_000))
    clock_calls = {"n": 0}

    def clock():
        clock_calls["n"] += 1
        return 0.0 if clock_calls["n"] <= 6 else 10_000.0  # 抓了几只之后“时间用完”

    out, script, _ = run(cfg, bundle, tmp_path, http, budget_s=100.0, clock=clock)
    assert len(script.series_calls) < len(cfg.all_symbols())
    assert any(s.stale for s in out.series.values())
    assert out.news == {} and out.cnn is None  # 可选源被跳过
    assert any("时间预算" in q for q in out.quality)


def test_quality_lines_are_capped(cfg, bundle, tmp_path, http):
    many = {s for s in cfg.all_symbols() if s not in ("SPY", "^VIX", "AAPL")}
    out, _, _ = run(cfg, bundle, tmp_path, http, Script(bundle, series_fail=many))
    assert len(out.quality) == live.MAX_QUALITY_LINES + 1 and "另有" in out.quality[-1]


def test_unexpected_parser_errors_degrade_instead_of_crashing(cfg, bundle, tmp_path, http):
    """非官方接口改了格式时，解析器可能抛 KeyError/TypeError 之类，而不是 FetchError：同样要降级并记录。"""
    class Odd(Script):
        def fetchers(self):
            f = super().fetchers()

            def series(http_, sym, rng):
                if sym == "MSFT":
                    raise TypeError("'NoneType' object is not subscriptable")
                return f.series(http_, sym, rng)

            def boom(*a, **k):
                raise KeyError("fng")

            return live.Fetchers(series=series, treasury=boom, fred=boom, yahoo_news=boom, google_news=boom, cnn=boom, buzz=boom)

    out, _, _ = run(cfg, bundle, tmp_path, http, Odd(bundle))
    assert "MSFT" not in out.series and "AAPL" in out.series
    text = "\n".join(out.quality)
    assert "意料之外的数据格式" in text and "TypeError" in text and "KeyError" in text
    assert out.cnn is None and out.buzz == [] and out.fred == {} and out.market_news == []


def test_unexpected_error_on_a_cached_symbol_uses_the_cache(cfg, bundle, tmp_path, http):
    run(cfg, bundle, tmp_path, http)

    class Odd(Script):
        def fetchers(self):
            f = super().fetchers()

            def series(http_, sym, rng):
                if sym == "AAPL":
                    raise AttributeError("'list' object has no attribute 'get'")
                return f.series(http_, sym, rng)
            return live.Fetchers(series=series, treasury=f.treasury, fred=f.fred, yahoo_news=f.yahoo_news,
                                 google_news=f.google_news, cnn=f.cnn, buzz=f.buzz)

    out, _, _ = run(cfg, bundle, tmp_path, http, Odd(bundle))
    assert out.series["AAPL"].stale and any("AAPL" in q and "AttributeError" in q and "缓存" in q for q in out.quality)

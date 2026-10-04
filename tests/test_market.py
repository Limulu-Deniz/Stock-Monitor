from __future__ import annotations

import json
from datetime import date

import pytest

from stockmonitor import market as mk
from stockmonitor import sentiment as st
from stockmonitor.config import Instrument
from stockmonitor.models import Bar, Series

from .helpers import make_bars, series_of, trend_bars


def test_tile_basic_change_and_spark():
    s = series_of("X", [Bar(date(2026, 10, 1), 100, 101, 99, 100, 1), Bar(date(2026, 10, 2), 100, 106, 99, 105, 1)])
    t = mk.tile(s, "测试", "X")
    assert t["ok"] and t["last"] == 105 and t["chg"] == 5 and t["chg_pct"] == 0.05
    assert t["spark"] == [100, 105]


def test_tile_missing_or_too_short_series():
    assert mk.tile(None, "无", "Z")["ok"] is False
    one = series_of("Z", [Bar(date(2026, 10, 1), 1, 1, 1, 1, 1)])
    assert mk.tile(one, "无", "Z")["ok"] is False


def test_yield_tile_in_basis_points_and_legacy_scale_guard():
    mk_series = lambda a, b: series_of("^TNX", [Bar(date(2026, 10, 1), a, a, a, a, 0), Bar(date(2026, 10, 2), b, b, b, b, 0)])
    t = mk.tile(mk_series(4.20, 4.25), "10Y", "^TNX", kind="yield")
    assert t["last"] == 4.25 and t["chg_bp"] == 5.0
    legacy = mk.tile(mk_series(42.0, 42.5), "10Y", "^TNX", kind="yield")  # 旧口径放大 10 倍
    assert legacy["last"] == 4.25 and legacy["chg_bp"] == 5.0


def test_vix_zones_and_term_structure():
    def vix_series(level):
        bars = [Bar(d, level, level, level, level, 0) for d in make_bars(80)[0:80] and [b.d for b in make_bars(80)]]
        return Series("^VIX", bars)

    calm = {"^VIX": vix_series(14.0), "^VIX3M": vix_series(17.0)}
    v = mk.vix_block(calm)
    assert v["zone"]["key"] == "low" and v["term"]["key"] == "contango" and v["term"]["ratio"] < 1
    stress = {"^VIX": vix_series(32.0), "^VIX3M": vix_series(28.0)}
    v = mk.vix_block(stress)
    assert v["zone"]["key"] == "extreme" and v["term"]["key"] == "backwardation"
    assert mk.vix_block({})["ok"] is False


def test_rates_block_changes():
    pairs = [(date(2026, 9, 1 + i), 4.0 + 0.01 * i) for i in range(30)]
    rows = mk.rates_block({"DGS10": pairs, "T10Y2Y": pairs[:2]})
    assert len(rows) == 1  # 观测不足 3 个的序列被丢弃
    r = rows[0]
    assert r["value"] == 4.29 and r["chg_5"] == 0.05 and r["chg_21"] == 0.21


def test_regime_bull_bear_choppy():
    up = {"SPY": series_of("SPY", trend_bars(300, 0.002)), "QQQ": series_of("QQQ", trend_bars(300, 0.002, seed=3))}
    bull = mk.market_regime(up, "SPY", {"n": 60, "pct_above_50": 80, "pct_above_200": 85, "n_hi": 10, "n_lo": 1})
    assert bull["key"] == "bull" and bull["passed"] == bull["total"]

    down = {"SPY": series_of("SPY", trend_bars(300, -0.002, start_price=300)),
            "QQQ": series_of("QQQ", trend_bars(300, -0.002, start_price=300, seed=3))}
    bear = mk.market_regime(down, "SPY", {"n": 60, "pct_above_50": 15, "pct_above_200": 20, "n_hi": 0, "n_lo": 12})
    assert bear["key"] == "bear"

    # 指数趋势向上，但广度很差 → 不是多头；也未破位 → 震荡
    mixed = mk.market_regime(up, "SPY", {"n": 60, "pct_above_50": 30, "pct_above_200": 60, "n_hi": 1, "n_lo": 8})
    assert mixed["key"] == "choppy"
    assert mk.market_regime({}, "SPY", None)["ok"] is False


def test_sector_table_flags(bundle, cfg):
    rows = mk.sector_table(bundle.series, cfg.sectors, cfg.benchmark)
    assert len(rows) == 11 and all(r["ok"] for r in rows)
    assert all(set(r["ret"]) == {"1d", "5d", "1m", "3m"} for r in rows)
    assert all(isinstance(r["above50"], bool) for r in rows)


def test_build_market_with_demo_is_json_safe(bundle, cfg):
    fg = st.fear_greed(bundle.series, bundle.fred, cfg.universe(), cfg.benchmark)
    m = mk.build_market(cfg, bundle.series, bundle.fred, fg["universe"])
    assert m["regime"]["ok"] and m["vix"]["ok"] and m["rates"]
    assert any(t["symbol"] == "^TNX" and t["kind"] == "yield" for t in m["macro"])
    json.dumps(m, allow_nan=False)

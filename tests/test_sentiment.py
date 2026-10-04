from __future__ import annotations

import json
import random
from datetime import date

import pytest

from stockmonitor import sentiment as st
from stockmonitor.models import Bar, Series

from .helpers import weekdays

N = 420


@pytest.mark.parametrize("score,label", [
    (0, "极度恐惧"), (24.4, "极度恐惧"), (24.6, "恐惧"), (44.4, "恐惧"), (44.5, "中性"), (55.4, "中性"),
    (55.5, "贪婪"), (75.4, "贪婪"), (75.5, "极度贪婪"), (100, "极度贪婪"), (None, "数据不足"),
])
def test_fg_band_follows_cnn_integer_buckets(score, label):
    assert st.fg_band(score)[0] == label


def test_align_values_forward_fills_and_leaves_leading_none():
    pairs = [(date(2026, 1, 5), 1.0), (date(2026, 1, 7), 3.0)]
    dates = [date(2026, 1, d) for d in (2, 5, 6, 7, 8)]
    assert st.align_values(pairs, dates) == [None, 1.0, 1.0, 3.0, 3.0]


def test_rolling_percentiles_monotonic_series_is_near_top():
    x = [float(i) for i in range(300)]
    out = st.rolling_percentiles(x, window=252, min_obs=60)
    assert out[58] is None and out[59] is not None
    assert out[-1] > 99
    assert st.rolling_percentiles([5.0] * 100)[-1] == pytest.approx(50.0)


# ---- 构造场景：样本池、SPY、VIX、债券、信用利差 ----------------------------------

def _path(rets, start=100.0):
    out, p = [], start
    for r in rets:
        p *= 1 + r
        out.append(p)
    return out


def _series(symbol, closes, start=date(2024, 1, 2)):
    bars = [Bar(d, c, c * 1.003, c * 0.997, c, 1e6) for d, c in zip(weekdays(start, len(closes)), closes)]
    return Series(symbol, bars, source="demo")


def scenario(kind: str):
    """kind = crash | meltup。前 N-40 天温和上涨，最后 40 天走极端。"""
    rng = random.Random(4)
    calm = [rng.gauss(0.0004, 0.006) for _ in range(N - 40)]
    tail = {"crash": -0.012, "meltup": 0.006}[kind]
    market = calm + [tail + rng.gauss(0, 0.002) for _ in range(40)]
    series = {"SPY": _series("SPY", _path(market, 400))}
    universe = []
    for i in range(30):
        r = random.Random(100 + i)
        rets = [m * r.uniform(0.9, 1.3) + r.gauss(0, 0.004) for m in market]
        series[f"S{i}"] = _series(f"S{i}", _path(rets, 50 + i))
        universe.append(f"S{i}")
    # VIX：平静时 15 上下；最后 40 天崩盘涨到 45、暴涨降到 11
    vix = [15 + rng.gauss(0, 0.8) for _ in range(N - 40)]
    end = {"crash": 45.0, "meltup": 11.0}[kind]
    vix += [vix[-1] + (end - vix[-1]) * (i + 1) / 40 for i in range(40)]
    series["^VIX"] = _series("^VIX", vix)
    bond_tail = {"crash": 0.003, "meltup": -0.001}[kind]
    series["TLT"] = _series("TLT", _path([rng.gauss(0, 0.004) for _ in range(N - 40)] + [bond_tail] * 40, 90))
    hy_tail = {"crash": -0.006, "meltup": 0.0015}[kind]
    series["HYG"] = _series("HYG", _path([rng.gauss(0.0001, 0.002) for _ in range(N - 40)] + [hy_tail] * 40, 75))
    series["IEF"] = _series("IEF", _path([rng.gauss(0, 0.002) for _ in range(N)], 95))
    dates = series["SPY"].dates()
    oas_end = {"crash": 7.5, "meltup": 2.5}[kind]
    oas = [3.5 + rng.gauss(0, 0.05) for _ in range(N - 40)]
    oas += [oas[-1] + (oas_end - oas[-1]) * (i + 1) / 40 for i in range(40)]
    fred = {"BAMLH0A0HYM2": list(zip(dates, oas))}
    return series, fred, universe


def test_crash_scenario_is_extreme_fear():
    series, fred, universe = scenario("crash")
    fg = st.fear_greed(series, fred, universe)
    assert fg["available"] and fg["n_components"] == 6
    assert fg["score"] < 25 and fg["key"] == "extreme_fear"
    assert all(c["score"] < 40 for c in fg["components"]), [(c["key"], c["score"]) for c in fg["components"]]


def test_meltup_scenario_is_extreme_greed():
    series, fred, universe = scenario("meltup")
    fg = st.fear_greed(series, fred, universe)
    assert fg["score"] > 75 and fg["key"] == "extreme_greed"
    assert fg["prev"]["1m"] is not None


def test_composite_is_mean_of_available_components():
    series, fred, universe = scenario("meltup")
    fg = st.fear_greed(series, fred, universe)
    mean = sum(c["score"] for c in fg["components"] if c["available"]) / fg["n_components"]
    assert fg["score"] == pytest.approx(mean, abs=0.15)


def test_missing_components_degrade_gracefully():
    series, fred, universe = scenario("meltup")
    del series["TLT"]            # 避险需求不可用
    series.pop("IEF")
    fg = st.fear_greed(series, fred, universe)
    assert fg["available"] and fg["n_components"] == 5
    sh = next(c for c in fg["components"] if c["key"] == "safe_haven")
    assert sh["available"] is False and "缺少" in sh["detail"]


def test_too_few_components_reports_unavailable():
    series, fred, universe = scenario("meltup")
    fg = st.fear_greed({"SPY": series["SPY"]}, {}, [])
    assert fg["available"] is False and "不足" in fg["why"]


def test_missing_benchmark():
    fg = st.fear_greed({}, {}, [])
    assert fg["available"] is False


def test_credit_spread_falls_back_to_etf_when_fred_missing():
    series, _, universe = scenario("meltup")
    fg = st.fear_greed(series, {}, universe)
    junk = next(c for c in fg["components"] if c["key"] == "junk_bond")
    assert junk["available"] and "HYG" in junk["detail"]


def test_universe_needs_enough_history_and_members():
    series, fred, universe = scenario("meltup")
    fg = st.fear_greed(series, fred, universe[:10])  # 样本不足 20 只
    keys = {c["key"]: c["available"] for c in fg["components"]}
    assert keys["strength"] is False and keys["breadth"] is False
    assert fg["available"]  # 其余 4 项仍可合成


def test_demo_bundle_end_to_end_and_json_safe(bundle, cfg):
    fg = st.fear_greed(bundle.series, bundle.fred, cfg.universe(), cfg.benchmark)
    assert fg["available"] and fg["n_components"] == 6
    assert len(fg["history"]["dates"]) == len(fg["history"]["score"]) == st.HISTORY_DAYS
    assert fg["asof"] == fg["history"]["dates"][-1]
    assert fg["universe"]["n"] >= 50
    json.dumps(fg, allow_nan=False)

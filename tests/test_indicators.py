"""指标的手算校验：每个断言的期望值都能用笔算出来。"""
from __future__ import annotations

import math
from datetime import date

import pytest

from stockmonitor import indicators as ind
from stockmonitor.models import Bar

from .helpers import make_bars


def approx(x, rel=1e-9, abs_=1e-9):
    return pytest.approx(x, rel=rel, abs=abs_)


def test_sma_basic():
    assert ind.sma([1, 2, 3, 4, 5], 3) == [None, None, 2.0, 3.0, 4.0]


def test_sma_too_short():
    assert ind.sma([1, 2], 3) == [None, None]


def test_ema_seed_and_recursion():
    # n=3 → α=0.5；种子 = (1+2+3)/3 = 2；之后 3、4、5…（线性序列的 EMA 恒落后 (n-1)/2 = 1）
    out = ind.ema(list(range(1, 11)), 3)
    assert out[:2] == [None, None]
    assert out[2:6] == approx([2.0, 3.0, 4.0, 5.0])
    assert out[9] == approx(9.0)


def test_ema_skips_leading_none():
    out = ind.ema([None, None, 1, 2, 3, 4], 3)
    assert out[:4] == [None, None, None, None]
    assert out[4] == approx(2.0)
    assert out[5] == approx(3.0)


def test_rma_wilder():
    # n=2：种子 (1+2)/2 = 1.5；然后 (1.5·1+3)/2 = 2.25；(2.25·1+4)/2 = 3.125
    assert ind.rma([1, 2, 3, 4], 2) == [None, 1.5, approx(2.25), approx(3.125)]


def test_rsi_all_up_is_100_all_down_is_0():
    up = ind.rsi([float(i) for i in range(1, 40)], 14)
    dn = ind.rsi([float(i) for i in range(40, 1, -1)], 14)
    assert up[-1] == 100.0
    assert dn[-1] == 0.0
    assert up[13] is None and up[14] == 100.0


def test_rsi_classic_wilder_example():
    # StockCharts 教程里的 14 日 RSI 示例（用原始 4 位小数；取整到 2 位会让读数偏 0.07）
    closes = [
        44.3389, 44.0902, 44.1497, 43.6124, 44.3278, 44.8264, 45.0955, 45.4245, 45.8433, 46.0826,
        45.8931, 46.0328, 45.6140, 46.2820, 46.2820, 46.0028, 46.0328, 46.4116, 46.2222, 45.6439,
        46.2122, 46.2521, 45.7137, 46.4515, 45.7835,
    ]
    out = ind.rsi(closes, 14)
    expected = [70.53, 66.32, 66.55, 69.41, 66.36, 57.97, 62.93, 63.26, 56.06, 62.38]
    assert out[14:24] == pytest.approx(expected, abs=0.006)


def test_macd_constant_series_is_zero():
    line, sig, hist = ind.macd([50.0] * 80)
    assert line[-1] == approx(0.0)
    assert sig[-1] == approx(0.0)
    assert hist[-1] == approx(0.0)
    # 起算位置：DIF 从第 26 根开始，信号线再晚 8 根
    assert line[24] is None and line[25] is not None
    assert sig[32] is None and sig[33] is not None


def test_macd_uptrend_positive():
    line, sig, hist = ind.macd([100 + i for i in range(120)])
    assert line[-1] > 0
    assert hist[-1] is not None


def test_bollinger_known_window():
    mid, up, lo = ind.bollinger([1, 2, 3, 4, 5], n=5, k=2.0)
    sd = math.sqrt(2.0)  # 总体标准差
    assert mid[-1] == approx(3.0)
    assert up[-1] == approx(3.0 + 2 * sd)
    assert lo[-1] == approx(3.0 - 2 * sd)
    assert mid[3] is None


def test_true_range_and_atr():
    highs = [10.0, 12.0, 11.0]
    lows = [8.0, 9.0, 7.0]
    closes = [9.0, 11.0, 8.0]
    tr = ind.true_range(highs, lows, closes)
    # 首根 = 10-8 = 2；第二根 max(12-9, |12-9|, |9-9|) = 3；第三根 max(11-7, |11-11|, |7-11|) = 4
    assert tr == [2.0, 3.0, 4.0]
    assert ind.atr(highs, lows, closes, 2) == [None, approx(2.5), approx((2.5 * 1 + 4) / 2)]


def test_pivot_points_classic():
    p = ind.pivot_points(110, 100, 105)
    assert p["P"] == approx(105.0)
    assert (p["R1"], p["S1"]) == (approx(110.0), approx(100.0))
    assert (p["R2"], p["S2"]) == (approx(115.0), approx(95.0))
    assert (p["R3"], p["S3"]) == (approx(120.0), approx(90.0))


def test_percentile_rank_ties_count_half():
    assert ind.percentile_rank([1, 2, 3, 4], 3) == approx(62.5)
    assert ind.percentile_rank([5, 5, 5, 5], 5) == approx(50.0)
    assert ind.percentile_rank([], 1) is None


def test_relative_volume_excludes_today():
    vols = [100.0] * 20 + [300.0]
    assert ind.relative_volume(vols, 20) == approx(3.0)
    assert ind.relative_volume([1.0] * 5, 20) is None


def test_up_down_volume_ratio():
    closes = [10, 11, 10.5, 11.5, 11.0]
    vols = [0, 100, 50, 200, 100]
    # 涨日：11(100)、11.5(200)=300；跌日：10.5(50)、11.0(100)=150
    assert ind.up_down_volume_ratio(closes, vols, 4) == approx(2.0)


def test_obv():
    assert ind.obv([10, 11, 10, 10, 12], [5, 100, 40, 30, 70]) == [0.0, 100.0, 60.0, 60.0, 130.0]


def test_stochastic_monotonic_up_is_100():
    highs = [float(i + 1) for i in range(30)]
    lows = [float(i) for i in range(30)]
    closes = [float(i + 1) for i in range(30)]
    k, d = ind.stochastic(highs, lows, closes)
    assert k[-1] == approx(100.0)
    assert d[-1] == approx(100.0)


def test_adx_strong_trend_vs_chop():
    up_h = [100 + i * 1.0 + 0.5 for i in range(80)]
    up_l = [100 + i * 1.0 - 0.5 for i in range(80)]
    up_c = [100 + i * 1.0 for i in range(80)]
    a, pdi, mdi = ind.adx(up_h, up_l, up_c)
    assert a[-1] > 60
    assert pdi[-1] > mdi[-1]
    assert a[26] is None and a[27] is not None  # 2n-1 起算

    chop_c = [100 + (1 if i % 2 else -1) * 0.5 for i in range(80)]
    a2, _, _ = ind.adx([c + 0.3 for c in chop_c], [c - 0.3 for c in chop_c], chop_c)
    assert a2[-1] < 20


def test_hist_vol_constant_growth_is_zero():
    closes = [100 * (1.01 ** i) for i in range(40)]
    assert ind.hist_vol(closes, 20)[-1] == approx(0.0, abs_=1e-9)


def test_pct_change():
    assert ind.pct_change([100, 110, 121], 1) == [None, approx(0.1), approx(0.1)]


def test_rolling_max_min():
    assert ind.rolling_max([1, 3, 2, 5, 4], 3) == [None, None, 3, 5, 5]
    assert ind.rolling_min([1, 3, 2, 5, 4], 3) == [None, None, 1, 2, 2]


def test_resample_weekly_ohlcv():
    bars = [
        Bar(date(2026, 9, 28), 10, 12, 9, 11, 100),   # 周一
        Bar(date(2026, 9, 29), 11, 13, 10, 12, 200),
        Bar(date(2026, 10, 2), 12, 14, 11, 13, 300),  # 周五
        Bar(date(2026, 10, 5), 13, 15, 12, 14, 400),  # 下周一
    ]
    weeks = ind.resample_weekly(bars)
    assert len(weeks) == 2
    w1 = weeks[0]
    assert (w1.o, w1.h, w1.l, w1.c, w1.v) == (10, 14, 9, 13, 600)
    assert w1.d == date(2026, 10, 2)
    assert weeks[1].c == 14


def test_resample_weekly_handles_year_boundary():
    # 2025-12-29（周一）与 2026-01-02（周五）同属 ISO 2026 年第 1 周
    bars = [Bar(date(2025, 12, 29), 1, 2, 1, 2, 1), Bar(date(2026, 1, 2), 2, 3, 2, 3, 1)]
    assert len(ind.resample_weekly(bars)) == 1


def test_last_valid_and_value_at():
    assert ind.last_valid([1, None, 3, None]) == 3
    assert ind.last_valid([None, None]) is None
    assert ind.value_at([1, 2, 3], 0) == 3
    assert ind.value_at([1, 2, 3], 2) == 1
    assert ind.value_at([1, 2, 3], 3) is None


def test_indicators_on_random_walk_are_bounded():
    bars = make_bars(300, seed=3)
    c = [b.c for b in bars]
    r = [x for x in ind.rsi(c) if x is not None]
    assert all(0 <= x <= 100 for x in r)
    mid, up, lo = ind.bollinger(c)
    assert all(u > m > l_ for u, m, l_ in zip(up[19:], mid[19:], lo[19:]))

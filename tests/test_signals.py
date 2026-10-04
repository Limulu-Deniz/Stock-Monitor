from __future__ import annotations

import json
import math
from datetime import date

import pytest

from stockmonitor import indicators as ind
from stockmonitor import signals as sg
from stockmonitor.models import Bar

from .helpers import make_bars, series_of, trend_bars, weekdays


def flat_bars(n: int, price: float = 100.0, vol: float = 1_000_000, start: date = date(2024, 1, 2)) -> list[Bar]:
    return [Bar(d, price, price + 1, price - 1, price, vol) for d in weekdays(start, n)]


def with_last(bars: list[Bar], **kw) -> list[Bar]:
    """用新的最后一根替换最后一根日线。"""
    last = bars[-1]
    data = {"o": last.o, "h": last.h, "l": last.l, "c": last.c, "v": last.v}
    data.update(kw)
    return bars[:-1] + [Bar(last.d, data["o"], data["h"], data["l"], data["c"], data["v"])]


def analyze(bars, bench_bars=None, symbol="TEST"):
    bench = series_of("BENCH", bench_bars) if bench_bars else None
    return sg.analyze_series(series_of(symbol, bars), bench, name="测试")


def event_ids(res) -> set[str]:
    return {e["id"] for e in res["events"]}


# ---------------------------------------------------------------- 趋势方向

def test_steady_uptrend_scores_bullish():
    bars = trend_bars(420, 0.003)
    res = analyze(bars, flat_bars(420))
    assert res["ok"]
    assert res["trend"]["key"] in ("up", "strong_up")
    assert res["trend"]["stage"] == 2
    assert res["scores"]["swing"]["score"] >= 15
    assert res["scores"]["long"]["score"] >= 45
    assert res["scores"]["long"]["label"] == "强多头"
    assert res["template"]["available"] and res["template"]["qualifies"]
    assert res["trend"]["weekly"]["dir"] == "up"


def test_steady_downtrend_scores_bearish():
    bars = trend_bars(420, -0.003, start_price=300)
    res = analyze(bars, flat_bars(420))
    assert res["trend"]["key"] in ("down", "strong_down")
    assert res["trend"]["stage"] == 4
    assert res["scores"]["long"]["score"] <= -45
    assert res["scores"]["swing"]["score"] <= -15
    assert not res["template"]["qualifies"]
    assert res["template"]["passed"] <= 2


def test_range_bound_is_not_strongly_directional():
    bars = []
    for i, d in enumerate(weekdays(date(2024, 1, 2), 420)):
        price = 100 + 3 * math.sin(i / 8)
        bars.append(Bar(d, price, price + 0.8, price - 0.8, price, 1_000_000))
    res = analyze(bars, flat_bars(420))
    assert abs(res["scores"]["long"]["score"]) < 45
    assert res["trend"]["stage"] in (1, 3)


# ---------------------------------------------------------------- 事件

def test_breakout_with_volume_spike_events():
    bars = with_last(flat_bars(130), o=100, h=106, l=100, c=105, v=3_000_000)
    res = analyze(bars)
    ids = event_ids(res)
    assert {"breakout_20d", "volume_spike", "big_move", "new_52w_high"} <= ids
    bo = next(e for e in res["events"] if e["id"] == "breakout_20d")
    assert bo["sev"] == 3 and "放量" in bo["text"]
    assert res["price"]["rvol"] == 3.0


def test_gap_up_held_event_and_day_score_positive():
    bars = with_last(flat_bars(60), o=103, h=105, l=102.5, c=104.5, v=2_500_000)
    res = analyze(bars)
    assert "gap_up" in event_ids(res)
    gap = next(e for e in res["events"] if e["id"] == "gap_up")
    assert "收盘顺势" in gap["text"]
    assert res["scores"]["day"]["score"] > 40


def test_gap_up_faded_is_penalized():
    bars = with_last(flat_bars(60), o=103, h=103.5, l=98.5, c=99, v=2_500_000)
    res = analyze(bars)
    gap = next(e for e in res["events"] if e["id"].startswith("gap"))
    assert "回补" in gap["text"]
    assert res["scores"]["day"]["score"] < 0


def test_rsi_oversold_enter_event_appears_during_selloff():
    base = flat_bars(60)
    price = 100.0
    seen: set[str] = set()
    bars = list(base)
    for d in weekdays(date(2024, 4, 1), 20):
        o = price
        price *= 0.98
        bars.append(Bar(d, o, o * 1.001, price * 0.998, price, 1_000_000))
        seen |= event_ids(analyze(bars))
    assert "rsi_oversold_enter" in seen


def test_inside_day_event():
    bars = flat_bars(40)
    bars[-2] = Bar(bars[-2].d, 100, 104, 96, 100, 1_000_000)
    bars[-1] = Bar(bars[-1].d, 100, 102, 98, 100.5, 1_000_000)
    assert "inside_day" in event_ids(analyze(bars))


def test_bollinger_squeeze_event_after_volatility_contraction():
    wide = make_bars(120, seed=5, vol=0.03, drift=0.0)
    last_close = wide[-1].c
    narrow = [Bar(d, last_close, last_close + 0.05, last_close - 0.05, last_close, 1_000_000)
              for d in weekdays(date(2025, 1, 1), 40)]
    assert "bb_squeeze" in event_ids(analyze(wide + narrow))


# ---------------------------------------------------------------- 数据不足 / 序列化

def test_too_few_bars_is_reported_not_crashed():
    res = analyze(flat_bars(20))
    assert res["ok"] is False and "不足" in res["why"]


def test_long_score_requires_221_bars():
    res = analyze(trend_bars(150, 0.003))
    assert res["scores"]["long"]["score"] is None
    assert res["scores"]["long"]["label"] == "数据不足"
    assert not res["template"]["available"]
    assert res["scores"]["swing"]["score"] is not None


def test_result_is_strict_json_serializable():
    for bars in (trend_bars(420, 0.003), trend_bars(420, -0.004), flat_bars(300), make_bars(500, seed=9)):
        res = analyze(bars, flat_bars(len(bars)))
        json.dumps(res, allow_nan=False)  # 不能含 NaN/Infinity


def test_zero_volume_does_not_crash():
    bars = [Bar(b.d, b.o, b.h, b.l, b.c, 0.0) for b in make_bars(300, seed=2)]
    res = analyze(bars)
    assert res["ok"]
    json.dumps(res, allow_nan=False)


def test_chart_arrays_are_aligned():
    res = analyze(trend_bars(420, 0.002))
    ch = res["chart"]
    lengths = {len(v) for v in ch.values()}
    assert lengths == {sg.CHART_BARS}
    assert ch["dates"][-1] == res["asof"]


# ---------------------------------------------------------------- 纯函数

@pytest.mark.parametrize("score,label", [(60, "强多头"), (45, "强多头"), (20, "偏多"), (0, "中性"),
                                          (-20, "偏空"), (-60, "强空头"), (None, "数据不足")])
def test_band_labels(score, label):
    assert sg.band(score)[0] == label


def test_classify_trend_cases():
    f = sg.classify_trend
    assert f(110, 108, 105, 100, 0.01, 30)[1] == "strong_up"
    assert f(110, 108, 105, 100, 0.01, 15)[1] == "up"
    assert f(90, 92, 95, 100, -0.01, 30)[1] == "strong_down"
    assert f(98, 100, 102, 90, 0.01, 20)[1] == "pullback"   # 低于 50 日线、高于 200 日线
    assert f(96, 94, 92, 100, -0.01, 20)[1] == "bounce"      # 高于 50 日线、低于 200 日线
    assert f(100, None, None, None, None, None)[1] == "na"


def test_classify_stage_four_regimes():
    def stage_of(closes):
        return sg.classify_stage(closes, ind.sma(closes, 150))

    up = [100 * 1.003 ** i for i in range(300)]
    down = [100 * 0.997 ** i for i in range(300)]
    # 横盘要足够久，150 日均线才会真正走平
    top = up + [up[-1] * (1 + 0.01 * math.sin(i / 3)) for i in range(220)]            # 先涨后横盘 → 筑顶
    base = down + [down[-1] * (1 + 0.01 * math.sin(i / 3)) for i in range(220)]       # 先跌后横盘 → 筑底
    assert stage_of(up) == 2
    assert stage_of(down) == 4
    assert stage_of(top) == 3
    assert stage_of(base) == 1
    assert stage_of(up[:100]) is None


def test_stage_two_tolerates_shallow_pullback_below_rising_ma():
    up = [100 * 1.003 ** i for i in range(300)]
    ma = ind.sma(up, 150)
    dipped = up[:-1] + [ma[-1] * 0.98]  # 收在上升均线下方 2%
    assert sg.classify_stage(dipped, ind.sma(dipped, 150)) == 2
    broken = up[:-1] + [ma[-1] * 0.90]  # 明显跌破
    assert sg.classify_stage(broken, ind.sma(broken, 150)) == 3


def test_weekly_view_needs_history():
    assert sg.weekly_view(trend_bars(100, 0.003)) is None
    wv = sg.weekly_view(trend_bars(420, 0.003))
    assert wv and wv["label"] == "周线多头" and wv["rsi"] is not None


def test_score_day_levels_use_prior_day_extremes():
    bars = with_last(flat_bars(40), o=100, h=102.5, l=100, c=102.2, v=1_000_000)
    res = analyze(bars)
    texts = " ".join(r["text"] for r in res["scores"]["day"]["reasons"])
    assert "站上前一日最高点" in texts


def test_reasons_points_sum_matches_score():
    res = analyze(trend_bars(420, 0.003), flat_bars(420))
    for key in ("swing", "long"):
        total = sum(r["pts"] for r in res["scores"][key]["reasons"])
        assert abs(total - res["scores"][key]["score"]) <= 1.5  # 各项四舍五入的累计误差


# ---------------------------------------------------------------- 事件短标签（自选股表格里用）

def test_dynamic_short_labels_carry_the_numbers():
    res = analyze(with_last(flat_bars(130), o=100, h=106, l=100, c=105, v=3_000_000))
    short = {e["id"]: e["short"] for e in res["events"]}
    assert short["volume_spike"] == "放量3.0×" and short["big_move"] == "大涨5.0%"
    gap = analyze(with_last(flat_bars(60), o=103, h=105, l=102.5, c=104.5, v=2_500_000))
    assert {e["id"]: e["short"] for e in gap["events"]}["gap_up"] == "跳空+3.0%"


def test_every_event_has_a_short_label_and_the_table_is_complete():
    import re
    from pathlib import Path

    res = analyze(with_last(flat_bars(130), o=100, h=106, l=100, c=105, v=3_000_000))
    assert res["events"] and all(0 < len(e["short"]) <= 10 for e in res["events"])
    # 新增事件时必须同步登记短标签，否则表格里会出现被截断的半句话
    src = (Path(sg.__file__)).read_text(encoding="utf-8")
    static_ids = set(re.findall(r'add\("([a-z_0-9]+)"', src)) - {"volume_spike", "big_move", "gap_up", "gap_down"}
    assert static_ids <= set(sg.EVENT_SHORT), static_ids - set(sg.EVENT_SHORT)
    assert all(len(v) <= 10 for v in sg.EVENT_SHORT.values())

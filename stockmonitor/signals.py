"""单只股票的技术面分析：日内 / 短线 / 长线三套视角 + 事件 + SEPA 趋势模板。

设计原则
  1. 每个分数都拆成若干“因子 × 权重”，并把每个因子的读数和加减分写进 reasons，
     你能一眼看出“为什么是 +32”——这也是学习指标的最好办法。
  2. 分数范围 -100..+100，只描述“当前价格行为偏多还是偏空”，不是预测，更不是买卖建议。
  3. 数据不足就明说“数据不足”，不拿 0 分冒充“中性”（缺失 ≠ 中性）。
  4. 长线分数只反映价格趋势，不含基本面/估值——长线决策请结合基本面研究。
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import date
from typing import Any

from . import indicators as ind
from .models import Bar, Series

CHART_BARS = 260  # 详情图保留的日线根数（约一年）

HORIZON_LABELS = {"day": "日内", "swing": "短线", "long": "长线"}

# 评分文字档位
SCORE_BANDS: list[tuple[float, str, str]] = [
    (45, "强多头", "strong_up"),
    (15, "偏多", "up"),
    (-15, "中性", "flat"),
    (-45, "偏空", "down"),
    (-1000, "强空头", "strong_down"),
]

STAGE_LABELS = {1: "第1阶段·筑底", 2: "第2阶段·上升", 3: "第3阶段·筑顶", 4: "第4阶段·下降"}


# ---------------------------------------------------------------- 小工具

def clip(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def sgn(x: float | None, eps: float = 0.0) -> int:
    if x is None:
        return 0
    return 1 if x > eps else (-1 if x < -eps else 0)


def rnd(x: float | None, nd: int = 2) -> float | None:
    if x is None or (isinstance(x, float) and (math.isnan(x) or math.isinf(x))):
        return None
    return round(x, nd)


def band(score: float | None) -> tuple[str, str]:
    """分数 → (中文档位, 机器可读档位)。"""
    if score is None:
        return "数据不足", "na"
    for threshold, label, key in SCORE_BANDS:
        if score >= threshold:
            return label, key
    return SCORE_BANDS[-1][1], SCORE_BANDS[-1][2]


def _price_nd(price: float) -> int:
    return 4 if price < 1 else (3 if price < 10 else 2)


def _pct(x: float | None, nd: int = 1, sign: bool = True) -> str:
    if x is None:
        return "—"
    return f"{x * 100:+.{nd}f}%" if sign else f"{x * 100:.{nd}f}%"


def _slope(values: Sequence[float | None], k: int) -> float | None:
    """最近 k 根的相对斜率：现值 / k 根前的值 - 1。"""
    now, then = ind.value_at(values, 0), ind.value_at(values, k)
    if now is None or then is None or then == 0:
        return None
    return now / then - 1.0


def _reason(text: str, pts: float, tag: str = "") -> dict[str, Any]:
    return {"text": text, "pts": round(pts, 1), "tag": tag}


# ---------------------------------------------------------------- 阶段 / 趋势

def classify_stage(closes: Sequence[float], sma150: Sequence[float | None]) -> int | None:
    """Weinstein 四阶段（用 150 日均线≈30 周线）的规则化近似。

    第2阶段：150 日线明显上行，且价格没有明显跌到均线下方（回踩 3% 以内仍算上升期）；
    第4阶段：150 日线明显下行，且价格没有明显涨到均线上方；
    其余情况（均线走平，或价格已明显偏离均线方向）看均线相对 250 根前的水平——
    横盘之前是涨过来的 → 第3阶段筑顶，否则 → 第1阶段筑底。历史不足 400 根时退而用 120 根前。
    """
    now = ind.value_at(sma150, 0)
    if now is None or len(closes) < 180:
        return None
    slope = _slope(sma150, 20)
    if slope is None:
        return None
    price = closes[-1]
    if slope > 0.003 and price >= now * 0.97:
        return 2
    if slope < -0.003 and price <= now * 1.03:
        return 4
    prior = _slope(sma150, 250) if len(closes) >= 400 else _slope(sma150, 120)
    return 3 if prior is not None and prior > 0.05 else 1


def classify_trend(
    price: float, sma20: float | None, sma50: float | None, sma200: float | None,
    sma200_slope: float | None, adx_v: float | None,
) -> tuple[str, str]:
    """日线趋势标签 → (中文, 机器可读)。优先用 200 日线，数据不足时退回 50/20 日线。"""
    long_ma = sma200 if sma200 is not None else sma50
    mid_ma = sma50 if sma50 is not None else sma20
    if long_ma is None or mid_ma is None:
        return "数据不足", "na"
    strong = adx_v is not None and adx_v >= 25
    rising = sma200_slope is not None and sma200_slope > 0
    if price > mid_ma > long_ma:
        return ("强势上升" if strong and rising else "上升趋势"), ("strong_up" if strong and rising else "up")
    if price < mid_ma < long_ma:
        return ("强势下降" if strong and not rising else "下降趋势"), ("strong_down" if strong and not rising else "down")
    if price < mid_ma and price > long_ma:
        return "上升趋势中的回调", "pullback"
    if price > mid_ma and price < long_ma:
        return "下降趋势中的反弹", "bounce"
    return "震荡整理", "range"


def weekly_view(bars: Sequence[Bar]) -> dict[str, Any] | None:
    """周线确认：收盘 vs 10/30 周均线、周线 RSI 与 MACD 柱，用来检验日线判断有没有“大周期撑腰”。"""
    weeks = ind.resample_weekly(bars)
    if len(weeks) < 35:
        return None
    wc = [w.c for w in weeks]
    s10, s30 = ind.sma(wc, 10), ind.sma(wc, 30)
    rs = ind.rsi(wc, 14)
    _, _, hist = ind.macd(wc)
    price, m10, m30 = wc[-1], s10[-1], s30[-1]
    slope30 = _slope(s30, 4)
    if m30 is None or m10 is None:
        return None
    if price > m30 and (slope30 or 0) > 0:
        direction = "up"
        label = "周线多头"
    elif price < m30 and (slope30 or 0) < 0:
        direction = "down"
        label = "周线空头"
    else:
        direction = "flat"
        label = "周线震荡"
    return {
        "label": label, "dir": direction,
        "vs_sma30": rnd(price / m30 - 1, 4), "vs_sma10": rnd(price / m10 - 1, 4),
        "rsi": rnd(ind.last_valid(rs), 1), "macd_hist": rnd(ind.last_valid(hist), 3),
        "weeks": len(weeks), "alignment": "",
    }


# ---------------------------------------------------------------- 三个视角的评分

def score_day(ctx: dict[str, Any]) -> dict[str, Any]:
    """日内视角：最近一个交易日的“力度”与次日关注的价位。

    这个分数回答：“昨天这根日线是强是弱？收在什么位置？有没有量能确认？”
    它更像一份盘前计划的素材，而不是预测。
    """
    o, h, l_, c, pc = ctx["o"], ctx["h"], ctx["l"], ctx["c"], ctx["pc"]
    atr_v, rvol = ctx["atr"], ctx["rvol"]
    pdh, pdl = ctx["pdh"], ctx["pdl"]
    reasons: list[dict[str, Any]] = []
    total = 0.0

    rng = h - l_
    clv = (2 * c - h - l_) / rng if rng > 0 else 0.0
    pts = 25 * clv
    total += pts
    where = "收在当日区间上部" if clv > 0.3 else ("收在当日区间下部" if clv < -0.3 else "收在当日区间中部")
    reasons.append(_reason(f"{where}（收盘位置 {clv:+.2f}，+1 为收在最高点）", pts, "candlestick"))

    if atr_v:
        z = (c - pc) / atr_v
        pts = 25 * clip(z / 2, -1, 1)
        total += pts
        reasons.append(_reason(f"当日涨跌 {_pct(c / pc - 1, 2)}，相当于 {z:+.1f} 倍 ATR", pts, "atr"))

    if rvol is not None:
        direction = sgn(c - pc)
        if rvol >= 1.5 and direction != 0:
            pts = 20 * direction * clip((rvol - 1) / 2, 0, 1)
            total += pts
            reasons.append(_reason(f"放量 {rvol:.1f} 倍均量，量能确认了{'上涨' if direction > 0 else '下跌'}", pts, "volume"))
        elif rvol < 0.7:
            reasons.append(_reason(f"缩量（{rvol:.1f} 倍均量），当日方向可信度偏低", 0.0, "volume"))
        else:
            reasons.append(_reason(f"成交量正常（{rvol:.1f} 倍均量）", 0.0, "volume"))

    if atr_v:
        gap = o - pc
        gap_atr = gap / atr_v
        if abs(gap_atr) >= 0.5:
            follow = sgn(c - o)
            same = follow == sgn(gap)
            pts = 15 * sgn(gap) * (1 if same else -1)
            total += pts
            kind = "向上" if gap > 0 else "向下"
            result = "收盘守住缺口方向（顺势）" if same else "盘中回补，缺口方向失败"
            reasons.append(_reason(f"{kind}跳空 {_pct(gap / pc, 2)}（{abs(gap_atr):.1f} 倍 ATR），{result}", pts, "gap"))

    if pdh is not None and pdl is not None:
        if c > pdh:
            total += 15
            reasons.append(_reason(f"收盘站上前一日最高点 {pdh:.2f}", 15, "breakout"))
        elif c < pdl:
            total -= 15
            reasons.append(_reason(f"收盘跌破前一日最低点 {pdl:.2f}", -15, "breakout"))
        else:
            reasons.append(_reason("收盘仍在前一日高低点区间内（内部运行）", 0.0, "breakout"))

    score = round(clip(total, -100, 100))
    label, key = band(score)
    return {"score": score, "label": label, "key": key, "reasons": reasons}


def score_swing(ctx: dict[str, Any]) -> dict[str, Any]:
    """短线（波段，数天到数周）：趋势 35 + 动量 25 + 延伸度 15 + 结构 15 + 量能 10。"""
    c = ctx["c"]
    ema8, ema21, sma50 = ctx["ema8"], ctx["ema21"], ctx["sma50"]
    atr_v, rsi_v = ctx["atr"], ctx["rsi"]
    reasons: list[dict[str, Any]] = []
    parts: dict[str, float] = {}

    # 1) 趋势 35
    if ema8 is None or ema21 is None:
        return {"score": None, "label": "数据不足", "key": "na", "reasons": [_reason("日线不足 21 根，无法计算短线趋势", 0)]}
    a = sgn(ema8 - ema21)
    b = sgn(c - sma50) if sma50 is not None else 0
    cslope = sgn(_slope(ctx["ema21_series"], 5), 0.0005)
    s_trend = 0.5 * a + 0.3 * b + 0.2 * cslope
    parts["trend"] = 35 * s_trend
    txt = f"EMA8 {'高于' if a > 0 else '低于'} EMA21、价格{'高于' if b > 0 else '低于'} 50 日线、EMA21 {'上行' if cslope > 0 else ('下行' if cslope < 0 else '走平')}"
    reasons.append(_reason(txt, parts["trend"], "moving-average"))

    # 2) 动量 25
    hist, hist_prev = ctx["macd_hist"], ctx["macd_hist_prev"]
    macd_part = 0.0
    if hist is not None and hist_prev is not None:
        if hist > 0:
            macd_part = 1.0 if hist > hist_prev else 0.4
        else:
            macd_part = -0.4 if hist > hist_prev else -1.0
    rsi_part = 0.0
    if rsi_v is not None:
        rsi_part = 0.6 if rsi_v >= 60 else (0.3 if rsi_v >= 50 else (-0.3 if rsi_v >= 40 else -0.6))
    parts["momentum"] = 25 * (0.6 * macd_part + 0.4 * rsi_part)
    if hist is not None and rsi_v is not None:
        trend_word = "扩张" if (hist > hist_prev) else "收缩"
        side = "正" if hist > 0 else "负"
        reasons.append(_reason(f"MACD 柱为{side}且{trend_word}，RSI(14)={rsi_v:.0f}", parts["momentum"], "macd"))

    # 3) 延伸度 15：离 EMA21 多少个 ATR；顺势回踩加分，过度延伸扣分
    s_ext = 0.0
    ext_txt = "价格与 EMA21 的距离正常"
    if atr_v and ema21:
        d = (c - ema21) / atr_v
        up_trend, down_trend = a > 0 and b > 0, a < 0 and b < 0
        if up_trend:
            if -1.0 <= d <= 1.0:
                s_ext, ext_txt = 0.5, f"上升趋势中贴近 EMA21（{d:+.1f} ATR），属于较低风险的位置"
            elif d > 3:
                s_ext, ext_txt = -1.0, f"远离 EMA21（{d:+.1f} ATR），短线过度延伸，追高风险大"
            elif d > 2:
                s_ext, ext_txt = -0.5, f"偏离 EMA21 较多（{d:+.1f} ATR），延伸偏大"
            elif d < -1.0:
                s_ext, ext_txt = 0.2, f"回踩到 EMA21 下方（{d:+.1f} ATR），观察能否收复"
        elif down_trend:
            if -1.0 <= d <= 1.0:
                s_ext, ext_txt = -0.5, f"下降趋势中贴近 EMA21（{d:+.1f} ATR），反弹遇阻区"
            elif d < -3:
                s_ext, ext_txt = 1.0, f"下跌过度延伸（{d:+.1f} ATR），存在超跌反弹的可能"
            elif d < -2:
                s_ext, ext_txt = 0.5, f"偏离 EMA21 较多（{d:+.1f} ATR），超跌迹象"
            elif d > 1.0:
                s_ext, ext_txt = -0.2, f"反弹到 EMA21 上方（{d:+.1f} ATR），观察能否站稳"
        elif rsi_v is not None:
            if rsi_v > 75:
                s_ext, ext_txt = -0.5, f"RSI={rsi_v:.0f} 过热，震荡中的回落风险"
            elif rsi_v < 25:
                s_ext, ext_txt = 0.5, f"RSI={rsi_v:.0f} 超卖，震荡中的反弹机会"
    parts["extension"] = 15 * s_ext
    reasons.append(_reason(ext_txt, parts["extension"], "mean-reversion"))

    # 4) 结构 15：20 日通道
    hi20, lo20 = ctx["hi20"], ctx["lo20"]
    s_struct = 0.0
    if hi20 is not None and lo20 is not None and hi20 > lo20:
        if c > hi20:
            s_struct, st_txt = 1.0, f"收盘突破前 20 日高点 {hi20:.2f}"
        elif c < lo20:
            s_struct, st_txt = -1.0, f"收盘跌破前 20 日低点 {lo20:.2f}"
        else:
            p = (c - lo20) / (hi20 - lo20)
            s_struct = p - 0.5
            st_txt = f"处于 20 日通道的 {p * 100:.0f}% 位置（0%=低点，100%=高点）"
        parts["structure"] = 15 * s_struct
        reasons.append(_reason(st_txt, parts["structure"], "breakout"))

    # 5) 量能 10：上涨日 / 下跌日成交量比
    udv = ctx["udv"]
    if udv is not None:
        s_vol = clip(math.log(max(udv, 1e-6)) / math.log(1.5), -1, 1)
        parts["volume"] = 10 * s_vol
        reasons.append(_reason(f"近 20 日上涨日/下跌日成交量比 {min(udv, 99):.2f}（>1 偏吸筹，<1 偏派发）", parts["volume"], "volume"))

    score = round(clip(sum(parts.values()), -100, 100))
    label, key = band(score)
    return {"score": score, "label": label, "key": key, "reasons": reasons}


def score_long(ctx: dict[str, Any]) -> dict[str, Any]:
    """长线（数月到数年）：趋势/阶段 35 + 动量 25 + 相对强度 20 + 回撤位置 20。仅价格，不含基本面。"""
    c = ctx["c"]
    sma50, sma200 = ctx["sma50"], ctx["sma200"]
    if sma200 is None or ctx["n"] < 221:
        return {
            "score": None, "label": "数据不足", "key": "na",
            "reasons": [_reason("上市/数据不足 200 个交易日，无法计算长线趋势", 0)],
        }
    reasons: list[dict[str, Any]] = []
    parts: dict[str, float] = {}

    a = sgn(c - sma200)
    b = sgn((sma50 or sma200) - sma200)
    cs = sgn(ctx["sma200_slope"], 0.001)
    stage = ctx["stage"]
    d = {2: 1.0, 1: 0.0, 3: -0.3, 4: -1.0}.get(stage, 0.0) if stage else 0.0
    s_trend = 0.3 * a + 0.2 * b + 0.2 * cs + 0.3 * d
    parts["trend"] = 35 * s_trend
    stage_txt = STAGE_LABELS.get(stage, "阶段未知") if stage else "阶段未知"
    reasons.append(_reason(
        f"价格{'高于' if a > 0 else '低于'} 200 日线（{_pct(c / sma200 - 1)}），"
        f"50 日线{'高于' if b > 0 else '低于'} 200 日线，200 日线{'上行' if cs > 0 else ('下行' if cs < 0 else '走平')}；{stage_txt}",
        parts["trend"], "stage"))

    m121, m6 = ctx["mom_12_1"], ctx["ret"].get("6m")
    if m121 is not None and m6 is not None:
        s_mom = 0.6 * clip(m121 / 0.30, -1, 1) + 0.4 * clip(m6 / 0.20, -1, 1)
        txt = f"12-1 个月动量 {_pct(m121)}（跳过最近一个月）、6 个月 {_pct(m6)}"
    elif m6 is not None:
        s_mom = clip(m6 / 0.20, -1, 1)
        txt = f"6 个月涨幅 {_pct(m6)}（历史不足 12 个月）"
    else:
        s_mom, txt = 0.0, "动量数据不足"
    parts["momentum"] = 25 * s_mom
    reasons.append(_reason(txt, parts["momentum"], "momentum"))

    ex12, rs_slope = ctx["excess_12m"], ctx["rs_slope_3m"]
    if ex12 is not None or rs_slope is not None:
        s_rs = 0.0
        pieces = []
        if ex12 is not None:
            s_rs += 0.6 * clip(ex12 / 0.20, -1, 1)
            pieces.append(f"12 个月相对大盘 {_pct(ex12)}")
        if rs_slope is not None:
            s_rs += 0.4 * clip(rs_slope / 0.10, -1, 1)
            pieces.append(f"近 3 个月相对强度线 {_pct(rs_slope)}")
        parts["relative"] = 20 * s_rs
        reasons.append(_reason("，".join(pieces), parts["relative"], "relative-strength"))

    dd = ctx["pct_from_hi52"]
    if dd is not None:
        s_pos = 0.8 if dd >= -0.05 else 0.4 if dd >= -0.10 else 0.0 if dd >= -0.20 else -0.5 if dd >= -0.30 else -1.0
        parts["position"] = 20 * s_pos
        reasons.append(_reason(f"距 52 周高点 {_pct(dd)}", parts["position"], "risk"))

    score = round(clip(sum(parts.values()), -100, 100))
    label, key = band(score)
    return {"score": score, "label": label, "key": key, "reasons": reasons}


# ---------------------------------------------------------------- SEPA 趋势模板

def trend_template(ctx: dict[str, Any]) -> dict[str, Any]:
    """Minervini 趋势模板的 8 条标准（来自 SEPA 方法论），逐条给出通过/未通过与读数。

    第 8 条真正的“RS Rating”需要全市场排名，这里用“12 个月是否跑赢大盘”近似，并明确标注。
    """
    c, n = ctx["c"], ctx["n"]
    sma50, sma150, sma200 = ctx["sma50"], ctx["sma150"], ctx["sma200"]
    if n < 221 or sma200 is None or sma150 is None or sma50 is None:
        return {"available": False, "passed": 0, "total": 8, "qualifies": False, "items": []}
    lo52, hi52 = ctx["lo52"], ctx["hi52"]
    slope_1m, slope_5m = ctx["sma200_slope"], ctx["sma200_slope_5m"]
    ex12 = ctx["excess_12m"]
    items = [
        {"n": 1, "text": "价格 > 150 日线 且 > 200 日线", "ok": c > sma150 and c > sma200,
         "value": f"价 {c:.2f} / 150日 {sma150:.2f} / 200日 {sma200:.2f}"},
        {"n": 2, "text": "150 日线 > 200 日线", "ok": sma150 > sma200, "value": f"{sma150:.2f} vs {sma200:.2f}"},
        {"n": 3, "text": "200 日线上行 ≥ 1 个月（理想 4-5 个月）", "ok": slope_1m is not None and slope_1m > 0,
         "value": f"近1月 {_pct(slope_1m)}；近5月 {_pct(slope_5m)}"},
        {"n": 4, "text": "50 日线 > 150 日线 且 > 200 日线", "ok": sma50 > sma150 and sma50 > sma200,
         "value": f"50日 {sma50:.2f}"},
        {"n": 5, "text": "价格 > 50 日线", "ok": c > sma50, "value": f"{_pct(c / sma50 - 1)}"},
        {"n": 6, "text": "价格 ≥ 52 周低点之上 30%", "ok": c >= lo52 * 1.30, "value": f"高于低点 {_pct(c / lo52 - 1, 0)}"},
        {"n": 7, "text": "价格距 52 周高点 ≤ 25%", "ok": c >= hi52 * 0.75, "value": f"距高点 {_pct(c / hi52 - 1)}"},
        {"n": 8, "text": "相对强度：12 个月跑赢大盘（RS Rating 的近似）",
         "ok": None if ex12 is None else ex12 > 0, "value": "无基准数据" if ex12 is None else f"相对大盘 {_pct(ex12)}"},
    ]
    passed = sum(1 for it in items if it["ok"] is True)
    qualifies = all(it["ok"] is True for it in items)
    return {"available": True, "passed": passed, "total": 8, "qualifies": qualifies, "items": items}


# ---------------------------------------------------------------- 事件检测

# 表格里放不下完整句子，给每类事件一个 8 字以内的短标签（完整描述仍在 text 里）
EVENT_SHORT = {
    "breakout_20d": "突破20日高", "breakdown_20d": "跌破20日低", "new_52w_high": "52周新高", "new_52w_low": "52周新低",
    "cross_up_sma50": "上穿50日线", "cross_down_sma50": "跌破50日线", "cross_up_sma200": "上穿200日线",
    "cross_down_sma200": "跌破200日线", "golden_cross": "金叉", "death_cross": "死叉", "ema_cross_up": "EMA8上穿21",
    "ema_cross_down": "EMA8下穿21", "rsi_oversold_exit": "RSI脱离超卖", "rsi_oversold_enter": "RSI超卖",
    "rsi_overbought_enter": "RSI超买", "rsi_overbought_exit": "RSI脱离超买", "macd_cross_up": "MACD转强",
    "macd_cross_down": "MACD转弱", "bb_squeeze": "波动压缩", "bb_break_upper": "破布林上轨", "bb_break_lower": "破布林下轨",
    "engulfing_bull": "看涨吞没", "engulfing_bear": "看跌吞没", "hammer": "锤子线", "shooting_star": "射击之星",
    "inside_day": "内包日",
}


def detect_events(ctx: dict[str, Any]) -> list[dict[str, Any]]:
    """当日值得注意的“事件”。severity 1 = 背景信息，2 = 值得看，3 = 重要。"""
    ev: list[dict[str, Any]] = []

    def add(eid: str, text: str, sev: int, direction: int, horizons: list[str], tags: list[str]) -> None:
        ev.append({"id": eid, "text": text, "sev": sev, "dir": direction, "horizons": horizons, "tags": tags})

    c, pc, o, h, l_ = ctx["c"], ctx["pc"], ctx["o"], ctx["h"], ctx["l"]
    atr_v, rvol, n = ctx["atr"], ctx["rvol"], ctx["n"]
    closes, rsi_s = ctx["closes"], ctx["rsi_series"]
    chg = c / pc - 1 if pc else 0.0

    # 突破 / 跌破
    hi20, lo20 = ctx["hi20"], ctx["lo20"]
    vol_note = f"，放量 {rvol:.1f} 倍" if rvol is not None and rvol >= 1.5 else ""
    if hi20 is not None and c > hi20:
        add("breakout_20d", f"收盘突破 20 日新高 {hi20:.2f}{vol_note}", 3 if vol_note else 2, 1, ["swing"], ["breakout", "volume"])
    if lo20 is not None and c < lo20:
        add("breakdown_20d", f"收盘跌破 20 日新低 {lo20:.2f}{vol_note}", 3 if vol_note else 2, -1, ["swing"], ["breakout", "volume"])
    hi_prev, lo_prev = ctx["hi52_prev"], ctx["lo52_prev"]
    if n >= 120 and hi_prev is not None and c > hi_prev:
        add("new_52w_high", "创 52 周新高", 3, 1, ["swing", "long"], ["breakout", "relative-strength"])
    if n >= 120 and lo_prev is not None and c < lo_prev:
        add("new_52w_low", "创 52 周新低", 3, -1, ["swing", "long"], ["breakout", "risk"])

    # 均线穿越
    for name, series in (("50", ctx["sma50_series"]), ("200", ctx["sma200_series"])):
        now, prev = ind.value_at(series, 0), ind.value_at(series, 1)
        if now is not None and prev is not None:
            if pc <= prev and c > now:
                add(f"cross_up_sma{name}", f"收盘重新站上 {name} 日线", 2 if name == "50" else 3, 1, ["swing", "long"], ["moving-average"])
            elif pc >= prev and c < now:
                add(f"cross_down_sma{name}", f"收盘跌破 {name} 日线", 2 if name == "50" else 3, -1, ["swing", "long"], ["moving-average"])
    s50, s200 = ctx["sma50_series"], ctx["sma200_series"]
    for k in range(0, 3):  # 近 3 根内是否发生过金叉/死叉
        a0, b0, a1, b1 = ind.value_at(s50, k), ind.value_at(s200, k), ind.value_at(s50, k + 1), ind.value_at(s200, k + 1)
        if None in (a0, b0, a1, b1):
            continue
        if a1 <= b1 and a0 > b0:  # type: ignore[operator]
            add("golden_cross", "50 日线上穿 200 日线（金叉）", 3, 1, ["long"], ["moving-average", "trend"])
            break
        if a1 >= b1 and a0 < b0:  # type: ignore[operator]
            add("death_cross", "50 日线下穿 200 日线（死叉）", 3, -1, ["long"], ["moving-average", "trend"])
            break
    e8, e21 = ctx["ema8_series"], ctx["ema21_series"]
    a0, b0, a1, b1 = ind.value_at(e8, 0), ind.value_at(e21, 0), ind.value_at(e8, 1), ind.value_at(e21, 1)
    if None not in (a0, b0, a1, b1):
        if a1 <= b1 and a0 > b0:  # type: ignore[operator]
            add("ema_cross_up", "EMA8 上穿 EMA21", 1, 1, ["swing"], ["moving-average"])
        elif a1 >= b1 and a0 < b0:  # type: ignore[operator]
            add("ema_cross_down", "EMA8 下穿 EMA21", 1, -1, ["swing"], ["moving-average"])

    # RSI / MACD
    r0, r1 = ind.value_at(rsi_s, 0), ind.value_at(rsi_s, 1)
    if r0 is not None and r1 is not None:
        if r1 < 30 <= r0:
            add("rsi_oversold_exit", f"RSI 从超卖区回升（{r0:.0f}）", 2, 1, ["swing"], ["rsi", "mean-reversion"])
        elif r0 < 30 <= r1:
            add("rsi_oversold_enter", f"RSI 跌入超卖区（{r0:.0f}）", 2, 1, ["swing"], ["rsi", "mean-reversion"])
        elif r1 < 70 <= r0:
            add("rsi_overbought_enter", f"RSI 升入超买区（{r0:.0f}）", 1, -1, ["swing"], ["rsi"])
        elif r0 < 70 <= r1:
            add("rsi_overbought_exit", f"RSI 从超买区回落（{r0:.0f}）", 1, -1, ["swing"], ["rsi"])
    h0, h1 = ctx["macd_hist"], ctx["macd_hist_prev"]
    if h0 is not None and h1 is not None:
        if h1 <= 0 < h0:
            add("macd_cross_up", "MACD 柱由负转正", 1, 1, ["swing"], ["macd"])
        elif h1 >= 0 > h0:
            add("macd_cross_down", "MACD 柱由正转负", 1, -1, ["swing"], ["macd"])

    # 布林带
    bw_pct = ctx["bb_bw_pctile"]
    if bw_pct is not None and bw_pct <= 10:
        add("bb_squeeze", f"布林带宽处于近半年最窄的 {bw_pct:.0f}% 分位（波动压缩，常见于大波动前）", 2, 0, ["swing"], ["bollinger", "volatility"])
    up_b, lo_b = ctx["bb_up"], ctx["bb_lo"]
    if up_b is not None and c > up_b:
        add("bb_break_upper", "收盘在布林上轨之外", 1, 1, ["swing", "day"], ["bollinger"])
    if lo_b is not None and c < lo_b:
        add("bb_break_lower", "收盘在布林下轨之外", 1, -1, ["swing", "day"], ["bollinger"])

    # 缺口 / 放量 / 大波动
    if atr_v and pc:
        gap = o - pc
        if abs(gap / pc) >= 0.015 and abs(gap) >= 0.8 * atr_v:
            held = sgn(c - o) == sgn(gap)
            add("gap_up" if gap > 0 else "gap_down",
                f"{'向上' if gap > 0 else '向下'}跳空 {_pct(gap / pc, 1)}，{'收盘顺势' if held else '盘中回补'}",
                2, 1 if gap > 0 else -1, ["day"], ["gap"])
    if rvol is not None and rvol >= 2.0:
        add("volume_spike", f"成交量 {rvol:.1f} 倍于 20 日均量", 3 if rvol >= 3 else 2, 0, ["day", "swing"], ["volume"])
    if atr_v and pc:
        move_atr = abs(c - pc) / atr_v
        if abs(chg) >= 0.05 or move_atr >= 2.5:
            add("big_move", f"单日{'大涨' if chg > 0 else '大跌'} {_pct(chg, 1)}（{move_atr:.1f} 倍 ATR）", 3 if abs(chg) >= 0.08 else 2,
                1 if chg > 0 else -1, ["day", "swing"], ["atr", "volatility"])

    # K 线形态（带趋势背景，避免满屏噪声）
    po, pcl, ph, pl = ctx["po"], pc, ctx["ph"], ctx["pl"]
    body, rng = abs(c - o), h - l_
    prior_down = ctx["sma10"] is not None and pc < ctx["sma10"]
    prior_up = ctx["sma10"] is not None and pc > ctx["sma10"]
    if rng > 0 and po is not None:
        if prior_down and pcl < po and c > o and o <= pcl and c >= po:
            add("engulfing_bull", "看涨吞没形态（下跌后）", 1, 1, ["day", "swing"], ["candlestick"])
        if prior_up and pcl > po and c < o and o >= pcl and c <= po:
            add("engulfing_bear", "看跌吞没形态（上涨后）", 1, -1, ["day", "swing"], ["candlestick"])
        lower, upper = min(o, c) - l_, h - max(o, c)
        if prior_down and body > 0 and lower >= 2 * body and upper <= 0.5 * body and (c - l_) / rng > 0.6:
            add("hammer", "锤子线（下跌后长下影）", 1, 1, ["day", "swing"], ["candlestick"])
        if prior_up and body > 0 and upper >= 2 * body and lower <= 0.5 * body and (h - c) / rng > 0.6:
            add("shooting_star", "射击之星（上涨后长上影）", 1, -1, ["day", "swing"], ["candlestick"])
        if h <= ph and l_ >= pl:
            add("inside_day", "内包日（波动收缩，等待方向选择）", 1, 0, ["day", "swing"], ["candlestick", "breakout"])
    for e in ev:
        if e["id"] == "volume_spike":
            e["short"] = f"放量{rvol:.1f}×"
        elif e["id"] == "big_move":
            e["short"] = f"{'大涨' if chg > 0 else '大跌'}{abs(chg) * 100:.1f}%"
        elif e["id"] in ("gap_up", "gap_down"):
            e["short"] = f"跳空{(o / pc - 1) * 100:+.1f}%"
        else:
            e["short"] = EVENT_SHORT.get(e["id"], e["text"][:8])
    return ev


# ---------------------------------------------------------------- 总入口

def analyze_series(
    series: Series,
    bench: Series | None = None,
    *,
    name: str = "",
    group: str = "",
    chart_bars: int = CHART_BARS,
) -> dict[str, Any]:
    """分析单只股票，返回可直接 JSON 化的字典（详见模块文档）。"""
    bars = series.bars
    base: dict[str, Any] = {"symbol": series.symbol, "name": name, "group": group, "source": series.source,
                            "stale": series.stale}
    if len(bars) < 30:
        base.update({"ok": False, "why": f"日线只有 {len(bars)} 根，不足以分析（至少需要 30 根）"})
        return base

    o_, h_, l_, c_, v_ = series.opens(), series.highs(), series.lows(), series.closes(), series.volumes()
    n = len(bars)
    c, pc = c_[-1], c_[-2]
    asof = bars[-1].d

    sma10, sma20, sma50 = ind.sma(c_, 10), ind.sma(c_, 20), ind.sma(c_, 50)
    sma150, sma200 = ind.sma(c_, 150), ind.sma(c_, 200)
    ema8, ema21 = ind.ema(c_, 8), ind.ema(c_, 21)
    rsi_s = ind.rsi(c_, 14)
    macd_l, macd_s, macd_h = ind.macd(c_)
    bb_m, bb_u, bb_l = ind.bollinger(c_, 20, 2.0)
    atr_s = ind.atr(h_, l_, c_, 14)
    adx_s, pdi_s, mdi_s = ind.adx(h_, l_, c_, 14)
    stoch_k, stoch_d = ind.stochastic(h_, l_, c_)
    hv20, hv60 = ind.hist_vol(c_, 20), ind.hist_vol(c_, 60)

    atr_v = ind.last_valid(atr_s)
    rvol = ind.relative_volume(v_, 20)
    udv = ind.up_down_volume_ratio(c_, v_, 20)
    window52 = min(252, n)
    hi52, lo52 = max(h_[-window52:]), min(l_[-window52:])
    prior52 = min(252, n - 1)
    hi52_prev, lo52_prev = max(h_[-prior52 - 1 : -1]), min(l_[-prior52 - 1 : -1])
    hi20 = max(h_[-21:-1]) if n >= 21 else None
    lo20 = min(l_[-21:-1]) if n >= 21 else None

    ret = {
        k: rnd(ind.value_at(ind.pct_change(c_, d), 0), 4)
        for k, d in (("1d", 1), ("5d", 5), ("1m", 21), ("3m", 63), ("6m", 126), ("12m", 252))
    }
    # YTD：以去年最后一根收盘为基准
    ytd = None
    prev_year_idx = [i for i, b in enumerate(bars) if b.d.year < asof.year]
    if prev_year_idx:
        ytd = c / c_[prev_year_idx[-1]] - 1
    mom_12_1 = (c_[-22] / c_[-253] - 1) if n >= 253 else None

    # 相对强度（对基准）
    excess_12m = rs_slope_3m = None
    ratio_series: list[float] = []
    if bench is not None and len(bench.bars) > 63:
        bmap = {b.d: b.c for b in bench.bars}
        ratio_series = [b.c / bmap[b.d] for b in bars if b.d in bmap and bmap[b.d] > 0]
        bc = [b.c for b in bench.bars]
        if len(bc) > 252 and n > 252:
            excess_12m = (c_[-1] / c_[-253] - 1) - (bc[-1] / bc[-253] - 1)
        if len(ratio_series) > 64:
            rs_slope_3m = ratio_series[-1] / ratio_series[-64] - 1

    sma200_slope = _slope(sma200, 21)
    sma200_slope_5m = _slope(sma200, 105)
    stage = classify_stage(c_, sma150)
    trend_label, trend_key = classify_trend(
        c, ind.last_valid(sma20), ind.last_valid(sma50), ind.last_valid(sma200), sma200_slope, ind.last_valid(adx_s))

    # 布林带宽分位（近 120 根）
    bw_series = [(u - l2) / m for u, l2, m in zip(bb_u, bb_l, bb_m) if u is not None and l2 is not None and m]
    bw_pctile = None
    if len(bw_series) >= 60:
        window = bw_series[-120:]
        bw_pctile = ind.percentile_rank(window, bw_series[-1])
    bb_up_v, bb_lo_v = ind.last_valid(bb_u), ind.last_valid(bb_l)
    pct_b = None
    if bb_up_v is not None and bb_lo_v is not None and bb_up_v > bb_lo_v:
        pct_b = (c - bb_lo_v) / (bb_up_v - bb_lo_v)

    pivots = ind.pivot_points(h_[-1], l_[-1], c)  # 用最近一根日线，给下一交易日用

    ctx: dict[str, Any] = {
        "n": n, "o": o_[-1], "h": h_[-1], "l": l_[-1], "c": c, "pc": pc, "po": o_[-2], "ph": h_[-2], "pl": l_[-2],
        "closes": c_, "atr": atr_v, "rvol": rvol, "udv": udv,
        "pdh": h_[-2], "pdl": l_[-2], "hi20": hi20, "lo20": lo20, "hi52": hi52, "lo52": lo52,
        "hi52_prev": hi52_prev, "lo52_prev": lo52_prev,
        "sma10": ind.last_valid(sma10), "sma50": ind.last_valid(sma50), "sma150": ind.last_valid(sma150),
        "sma200": ind.last_valid(sma200), "sma200_slope": sma200_slope, "sma200_slope_5m": sma200_slope_5m,
        "ema8": ind.last_valid(ema8), "ema21": ind.last_valid(ema21),
        "sma50_series": sma50, "sma200_series": sma200, "ema8_series": ema8, "ema21_series": ema21,
        "rsi": ind.last_valid(rsi_s), "rsi_series": rsi_s,
        "macd_hist": ind.value_at(macd_h, 0), "macd_hist_prev": ind.value_at(macd_h, 1),
        "bb_bw_pctile": bw_pctile, "bb_up": bb_up_v, "bb_lo": bb_lo_v,
        "ret": ret, "mom_12_1": mom_12_1, "excess_12m": excess_12m, "rs_slope_3m": rs_slope_3m,
        "pct_from_hi52": c / hi52 - 1, "stage": stage,
    }

    day, swing, long_ = score_day(ctx), score_swing(ctx), score_long(ctx)
    template = trend_template(ctx)
    events = detect_events(ctx)
    weekly = weekly_view(bars)
    if weekly is not None and trend_key in ("up", "strong_up", "down", "strong_down"):
        daily_dir = "up" if trend_key in ("up", "strong_up") else "down"
        weekly["alignment"] = "日周共振" if weekly["dir"] == daily_dir else ("日周背离" if weekly["dir"] != "flat" else "周线未表态")

    nd = _price_nd(c)
    tail = slice(-chart_bars, None)

    def arr(values: Sequence[float | None], digits: int = nd) -> list[float | None]:
        return [rnd(x, digits) for x in values[tail]]

    extra_tags = []
    if rvol is not None and rvol < 0.7:
        extra_tags.append("缩量")
    atr_pct = (atr_v / c) if atr_v else None

    base.update({
        "ok": True,
        "asof": asof.isoformat(),
        "bars": n,
        "price": {
            "close": rnd(c, nd), "prev_close": rnd(pc, nd), "open": rnd(o_[-1], nd), "high": rnd(h_[-1], nd),
            "low": rnd(l_[-1], nd), "volume": int(v_[-1]), "chg": rnd(c - pc, nd), "chg_pct": rnd(c / pc - 1, 4),
            "rvol": rnd(rvol, 2), "gap_pct": rnd(o_[-1] / pc - 1, 4),
            "ret": {**ret, "ytd": rnd(ytd, 4), "mom_12_1": rnd(mom_12_1, 4)},
            "hi52": rnd(hi52, nd), "lo52": rnd(lo52, nd),
            "pct_from_hi52": rnd(c / hi52 - 1, 4), "pct_above_lo52": rnd(c / lo52 - 1, 4),
            "atr": rnd(atr_v, nd), "atr_pct": rnd(atr_pct, 4),
            "hv20": rnd(ind.last_valid(hv20), 4), "hv60": rnd(ind.last_valid(hv60), 4),
            "excess_12m": rnd(excess_12m, 4),
        },
        "ind": {
            "rsi": rnd(ind.last_valid(rsi_s), 1), "rsi_prev": rnd(ind.value_at(rsi_s, 1), 1),
            "macd": rnd(ind.last_valid(macd_l), 3), "macd_signal": rnd(ind.last_valid(macd_s), 3),
            "macd_hist": rnd(ind.last_valid(macd_h), 3),
            "stoch_k": rnd(ind.last_valid(stoch_k), 1), "stoch_d": rnd(ind.last_valid(stoch_d), 1),
            "adx": rnd(ind.last_valid(adx_s), 1), "pdi": rnd(ind.last_valid(pdi_s), 1), "mdi": rnd(ind.last_valid(mdi_s), 1),
            "sma20": rnd(ind.last_valid(sma20), nd), "sma50": rnd(ind.last_valid(sma50), nd),
            "sma150": rnd(ind.last_valid(sma150), nd), "sma200": rnd(ind.last_valid(sma200), nd),
            "ema8": rnd(ind.last_valid(ema8), nd), "ema21": rnd(ind.last_valid(ema21), nd),
            "bb_pct_b": rnd(pct_b, 3), "bb_bw_pctile": rnd(bw_pctile, 0),
            "vs_sma50": rnd(c / ind.last_valid(sma50) - 1, 4) if ind.last_valid(sma50) else None,
            "vs_sma200": rnd(c / ind.last_valid(sma200) - 1, 4) if ind.last_valid(sma200) else None,
            "udv": rnd(min(udv, 99), 2) if udv is not None else None,
        },
        "trend": {"label": trend_label, "key": trend_key, "stage": stage,
                  "stage_label": STAGE_LABELS.get(stage, "—") if stage else "—", "weekly": weekly},
        "levels": {
            "pivot": {k: rnd(v, nd) for k, v in pivots.items()},
            "pdh": rnd(h_[-1], nd), "pdl": rnd(l_[-1], nd), "pdc": rnd(c, nd),
            "hi20": rnd(hi20, nd), "lo20": rnd(lo20, nd), "hi52": rnd(hi52, nd), "lo52": rnd(lo52, nd),
        },
        "scores": {"day": day, "swing": swing, "long": long_},
        "template": template,
        "events": events,
        "tags": extra_tags,
        "spark": [rnd(x, nd) for x in c_[-60:]],
        "chart": {
            "dates": [b.d.isoformat() for b in bars[tail]],
            "o": arr(o_), "h": arr(h_), "l": arr(l_), "c": arr(c_), "v": [int(x) for x in v_[tail]],
            "sma20": arr(sma20), "sma50": arr(sma50), "sma200": arr(sma200),
            "bb_u": arr(bb_u), "bb_l": arr(bb_l),
            "rsi": arr(rsi_s, 1), "macd": arr(macd_l, 3), "sig": arr(macd_s, 3), "hist": arr(macd_h, 3),
        },
    })
    return base

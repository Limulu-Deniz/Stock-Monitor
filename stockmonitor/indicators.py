"""技术指标（纯 Python 实现，无第三方依赖）。

约定与 TradingView / TA-Lib 一致，方便你拿图表软件里的读数来对照：
  * EMA 用前 n 个值的 SMA 作种子；RSI / ATR / ADX 用 Wilder 平滑（RMA，种子同样是 SMA）
  * 布林带的标准差是总体标准差（ddof=0）
  * 数据不足的位置一律填 None，调用方必须处理

这个文件也是学习材料：每个函数的 docstring 都写了公式和读法。
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import date

from .models import Bar

Opt = float | None


# ---------------------------------------------------------------- 基础工具

def last_valid(values: Sequence[Opt]) -> Opt:
    """最后一个非 None 的值。"""
    for v in reversed(values):
        if v is not None:
            return v
    return None


def value_at(values: Sequence[Opt], offset: int) -> Opt:
    """倒数第 offset+1 个值：offset=0 是最新，1 是前一根……越界返回 None。"""
    idx = len(values) - 1 - offset
    return values[idx] if 0 <= idx < len(values) else None


def _std(window: Sequence[float], ddof: int = 0) -> float:
    """两遍法标准差。比 statistics.stdev 快一个数量级（后者用 Fraction 做精确运算，逐窗口调用会成为瓶颈）。"""
    n = len(window)
    mean = math.fsum(window) / n
    return math.sqrt(math.fsum((x - mean) ** 2 for x in window) / (n - ddof))


def _seed_index(values: Sequence[Opt], n: int) -> int | None:
    """第一个“从此处起连续 n 个非 None”的起点下标。"""
    run = 0
    for i, v in enumerate(values):
        run = run + 1 if v is not None else 0
        if run == n:
            return i - n + 1
    return None


def sma(values: Sequence[Opt], n: int) -> list[Opt]:
    """简单移动平均：最近 n 个值的算术平均。"""
    out: list[Opt] = [None] * len(values)
    if n <= 0:
        return out
    for i in range(n - 1, len(values)):
        window = values[i - n + 1 : i + 1]
        if any(v is None for v in window):
            continue
        out[i] = math.fsum(window) / n  # type: ignore[arg-type]
    return out


def ema(values: Sequence[Opt], n: int) -> list[Opt]:
    """指数移动平均：EMA_t = α·x_t + (1-α)·EMA_{t-1}，α = 2/(n+1)，种子为前 n 个值的 SMA。"""
    out: list[Opt] = [None] * len(values)
    start = _seed_index(values, n)
    if start is None:
        return out
    alpha = 2.0 / (n + 1)
    prev = math.fsum(values[start : start + n]) / n  # type: ignore[arg-type]
    out[start + n - 1] = prev
    for i in range(start + n, len(values)):
        v = values[i]
        if v is None:
            break
        prev = alpha * v + (1.0 - alpha) * prev
        out[i] = prev
    return out


def rma(values: Sequence[Opt], n: int) -> list[Opt]:
    """Wilder 平滑（RMA）：RMA_t = (RMA_{t-1}·(n-1) + x_t) / n，种子为前 n 个值的 SMA。"""
    out: list[Opt] = [None] * len(values)
    start = _seed_index(values, n)
    if start is None:
        return out
    prev = math.fsum(values[start : start + n]) / n  # type: ignore[arg-type]
    out[start + n - 1] = prev
    for i in range(start + n, len(values)):
        v = values[i]
        if v is None:
            break
        prev = (prev * (n - 1) + v) / n
        out[i] = prev
    return out


def rolling_max(values: Sequence[float], n: int) -> list[Opt]:
    out: list[Opt] = [None] * len(values)
    for i in range(n - 1, len(values)):
        out[i] = max(values[i - n + 1 : i + 1])
    return out


def rolling_min(values: Sequence[float], n: int) -> list[Opt]:
    out: list[Opt] = [None] * len(values)
    for i in range(n - 1, len(values)):
        out[i] = min(values[i - n + 1 : i + 1])
    return out


def pct_change(values: Sequence[float], k: int) -> list[Opt]:
    """k 根之前到现在的涨跌幅（小数，0.05 = +5%）。"""
    out: list[Opt] = [None] * len(values)
    for i in range(k, len(values)):
        base = values[i - k]
        out[i] = (values[i] / base - 1.0) if base else None
    return out


def percentile_rank(window: Sequence[float], x: float) -> float | None:
    """x 在 window 中的百分位（0-100）；相等的值各算一半，避免平台期偏高/偏低。"""
    n = len(window)
    if n == 0:
        return None
    below = sum(1 for w in window if w < x)
    equal = sum(1 for w in window if w == x)
    return 100.0 * (below + 0.5 * equal) / n


# ---------------------------------------------------------------- 动量 / 趋势

def rsi(closes: Sequence[float], n: int = 14) -> list[Opt]:
    """相对强弱指数 RSI（Wilder）。

    RS = 平均涨幅 / 平均跌幅；RSI = 100 - 100/(1+RS)。
    读法：>70 偏超买、<30 偏超卖，但强趋势里可以长期停留在超买/超卖区——
    它衡量的是“涨跌力量对比”，不是“该买还是该卖”。
    """
    out: list[Opt] = [None] * len(closes)
    if len(closes) <= n:
        return out
    gains = losses = 0.0
    for i in range(1, n + 1):
        ch = closes[i] - closes[i - 1]
        gains += max(ch, 0.0)
        losses += max(-ch, 0.0)
    avg_g, avg_l = gains / n, losses / n
    out[n] = _rsi_value(avg_g, avg_l)
    for i in range(n + 1, len(closes)):
        ch = closes[i] - closes[i - 1]
        avg_g = (avg_g * (n - 1) + max(ch, 0.0)) / n
        avg_l = (avg_l * (n - 1) + max(-ch, 0.0)) / n
        out[i] = _rsi_value(avg_g, avg_l)
    return out


def _rsi_value(avg_gain: float, avg_loss: float) -> float:
    if avg_loss == 0:
        return 100.0
    if avg_gain == 0:
        return 0.0
    return 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)


def macd(
    closes: Sequence[float], fast: int = 12, slow: int = 26, signal: int = 9
) -> tuple[list[Opt], list[Opt], list[Opt]]:
    """MACD：返回 (DIF 快慢线差, DEA 信号线, 柱状体)。

    DIF = EMA(fast) - EMA(slow)；DEA = DIF 的 EMA(signal)；柱 = DIF - DEA。
    读法：柱由负转正 = 上行动能转强；DIF 上穿 0 轴 = 中期趋势转多。
    """
    ef, es = ema(closes, fast), ema(closes, slow)
    line: list[Opt] = [a - b if a is not None and b is not None else None for a, b in zip(ef, es)]
    sig = ema(line, signal)
    hist: list[Opt] = [m - s if m is not None and s is not None else None for m, s in zip(line, sig)]
    return line, sig, hist


def stochastic(
    highs: Sequence[float], lows: Sequence[float], closes: Sequence[float],
    n: int = 14, smooth_k: int = 3, smooth_d: int = 3,
) -> tuple[list[Opt], list[Opt]]:
    """慢速随机指标 KD：原始 %K = (收盘-N日最低)/(N日最高-N日最低)·100，再做 smooth_k / smooth_d 次均线。"""
    hh, ll = rolling_max(highs, n), rolling_min(lows, n)
    raw: list[Opt] = []
    for c, h, l_ in zip(closes, hh, ll):
        if h is None or l_ is None:
            raw.append(None)
        elif h == l_:
            raw.append(50.0)
        else:
            raw.append(100.0 * (c - l_) / (h - l_))
    k = sma(raw, smooth_k)
    d = sma(k, smooth_d)
    return k, d


def adx(
    highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], n: int = 14
) -> tuple[list[Opt], list[Opt], list[Opt]]:
    """ADX 趋势强度：返回 (ADX, +DI, -DI)。

    +DM/-DM 取当日“向上/向下突破前一日高低点”的幅度（只取较大的一边），
    用 Wilder 平滑后除以 ATR 得 +DI/-DI；DX = |+DI - -DI| / (+DI + -DI)·100；ADX = DX 的 Wilder 平滑。
    读法：ADX 只衡量“趋势强不强”，不分多空；>25 通常认为有趋势，<20 偏震荡。
    """
    m = len(closes)
    tr = true_range(highs, lows, closes)
    plus_dm: list[Opt] = [None] * m
    minus_dm: list[Opt] = [None] * m
    for i in range(1, m):
        up = highs[i] - highs[i - 1]
        down = lows[i - 1] - lows[i]
        plus_dm[i] = up if (up > down and up > 0) else 0.0
        minus_dm[i] = down if (down > up and down > 0) else 0.0
    atr_n, p, q = rma(tr, n), rma(plus_dm, n), rma(minus_dm, n)
    plus_di: list[Opt] = []
    minus_di: list[Opt] = []
    dx: list[Opt] = []
    for a, pp, qq in zip(atr_n, p, q):
        if a is None or pp is None or qq is None or a == 0:
            plus_di.append(None)
            minus_di.append(None)
            dx.append(None)
            continue
        pdi, mdi = 100.0 * pp / a, 100.0 * qq / a
        plus_di.append(pdi)
        minus_di.append(mdi)
        s = pdi + mdi
        dx.append(0.0 if s == 0 else 100.0 * abs(pdi - mdi) / s)
    return rma(dx, n), plus_di, minus_di


# ---------------------------------------------------------------- 波动 / 通道

def bollinger(
    closes: Sequence[float], n: int = 20, k: float = 2.0
) -> tuple[list[Opt], list[Opt], list[Opt]]:
    """布林带：返回 (中轨, 上轨, 下轨)。中轨 = SMA(n)，上下轨 = 中轨 ± k·总体标准差。

    读法：带宽收窄（挤压）常出现在大波动之前；贴着上轨走不等于“该卖”，强趋势里很常见。
    """
    mid: list[Opt] = [None] * len(closes)
    up: list[Opt] = [None] * len(closes)
    lo: list[Opt] = [None] * len(closes)
    for i in range(n - 1, len(closes)):
        window = closes[i - n + 1 : i + 1]
        mean = math.fsum(window) / n
        sd = _std(window)
        mid[i], up[i], lo[i] = mean, mean + k * sd, mean - k * sd
    return mid, up, lo


def true_range(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float]) -> list[float]:
    """真实波幅 TR = max(高-低, |高-昨收|, |低-昨收|)，首根只用 高-低。"""
    out: list[float] = []
    for i in range(len(closes)):
        if i == 0:
            out.append(highs[0] - lows[0])
        else:
            pc = closes[i - 1]
            out.append(max(highs[i] - lows[i], abs(highs[i] - pc), abs(lows[i] - pc)))
    return out


def atr(
    highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], n: int = 14
) -> list[Opt]:
    """平均真实波幅 ATR = TR 的 Wilder 平滑。读法：一个“典型一天”能走多远（用来定止损距离、仓位大小）。"""
    return rma(true_range(highs, lows, closes), n)


def hist_vol(closes: Sequence[float], n: int = 20, trading_days: int = 252) -> list[Opt]:
    """历史波动率（年化）：最近 n 个对数收益的样本标准差 × √252。返回小数（0.25 = 25%）。"""
    out: list[Opt] = [None] * len(closes)
    rets = [math.log(closes[i] / closes[i - 1]) if closes[i - 1] > 0 and closes[i] > 0 else 0.0
            for i in range(1, len(closes))]
    for i in range(n, len(closes)):
        out[i] = _std(rets[i - n : i], ddof=1) * math.sqrt(trading_days)
    return out


# ---------------------------------------------------------------- 成交量

def obv(closes: Sequence[float], volumes: Sequence[float]) -> list[float]:
    """能量潮 OBV：涨日加成交量、跌日减成交量的累计值。读法：看它的方向是否与价格一致（背离）。"""
    out = [0.0]
    for i in range(1, len(closes)):
        if closes[i] > closes[i - 1]:
            out.append(out[-1] + volumes[i])
        elif closes[i] < closes[i - 1]:
            out.append(out[-1] - volumes[i])
        else:
            out.append(out[-1])
    return out


def up_down_volume_ratio(closes: Sequence[float], volumes: Sequence[float], n: int = 20) -> float | None:
    """最近 n 日 上涨日成交量合计 / 下跌日成交量合计。>1 说明资金更多出现在上涨日（吸筹迹象）。"""
    if len(closes) <= n:
        return None
    up = down = 0.0
    for i in range(len(closes) - n, len(closes)):
        if closes[i] > closes[i - 1]:
            up += volumes[i]
        elif closes[i] < closes[i - 1]:
            down += volumes[i]
    if down == 0:
        return None if up == 0 else float("inf")
    return up / down


def relative_volume(volumes: Sequence[float], n: int = 20) -> float | None:
    """相对成交量 RVOL = 今日量 / 此前 n 日平均量（不含今日）。>1.5 算明显放量。"""
    if len(volumes) <= n:
        return None
    base = math.fsum(volumes[-n - 1 : -1]) / n
    return volumes[-1] / base if base > 0 else None


# ---------------------------------------------------------------- 价位

def pivot_points(high: float, low: float, close: float) -> dict[str, float]:
    """经典枢轴点（用上一交易日的高低收，给下一个交易日用）。

    P = (H+L+C)/3；R1 = 2P-L；S1 = 2P-H；R2 = P+(H-L)；S2 = P-(H-L)；R3 = H+2(P-L)；S3 = L-2(H-P)。
    读法：P 是“多空分水岭”，R/S 是日内常被关注的压力/支撑——它们是很多人共同盯着的价位，而不是魔法。
    """
    p = (high + low + close) / 3.0
    rng = high - low
    return {
        "P": p,
        "R1": 2 * p - low, "S1": 2 * p - high,
        "R2": p + rng, "S2": p - rng,
        "R3": high + 2 * (p - low), "S3": low - 2 * (high - p),
    }


# ---------------------------------------------------------------- 周线

def resample_weekly(bars: Sequence[Bar]) -> list[Bar]:
    """日线合成周线（按 ISO 周分组）：开=周首开、高=周内最高、低=周内最低、收=周末收、量=周内总量。

    最后一根可能是“本周尚未走完”的周线，趋势判断时按当前收盘价计。
    """
    out: list[Bar] = []
    group: list[Bar] = []
    key: tuple[int, int] | None = None

    def flush() -> None:
        if group:
            out.append(
                Bar(
                    d=group[-1].d, o=group[0].o,
                    h=max(b.h for b in group), l=min(b.l for b in group),
                    c=group[-1].c, v=math.fsum(b.v for b in group),
                )
            )

    for b in bars:
        iso = b.d.isocalendar()
        k = (iso.year, iso.week)
        if k != key:
            flush()
            group = []
            key = k
        group.append(b)
    flush()
    return out


def trading_year_start(dates: Sequence[date], today: date) -> int | None:
    """今年第一根日线的下标（用于 YTD）；今年没有数据返回 None。"""
    for i, d in enumerate(dates):
        if d.year == today.year:
            return i
    return None

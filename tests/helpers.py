"""测试用的合成行情生成器（确定性，不联网）。"""
from __future__ import annotations

import math
import random
from datetime import date, timedelta

from stockmonitor.models import Bar, Series


def weekdays(start: date, n: int) -> list[date]:
    out: list[date] = []
    d = start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def make_bars(
    n: int = 400,
    *,
    seed: int = 1,
    start_price: float = 100.0,
    drift: float = 0.0005,
    vol: float = 0.015,
    start: date = date(2024, 1, 2),
    base_volume: float = 1_000_000,
) -> list[Bar]:
    """带漂移的随机游走日线；高低价围绕开收价随机外扩，保证 high>=max(o,c)、low<=min(o,c)。"""
    rng = random.Random(seed)
    price = start_price
    bars: list[Bar] = []
    for d in weekdays(start, n):
        ret = rng.gauss(drift, vol)
        o = price
        c = max(0.5, o * math.exp(ret))
        hi = max(o, c) * (1 + abs(rng.gauss(0, vol / 2)))
        lo = min(o, c) * (1 - abs(rng.gauss(0, vol / 2)))
        v = base_volume * (1 + 0.4 * rng.random()) * (1 + 3 * abs(ret) / max(vol, 1e-9) * 0.1)
        bars.append(Bar(d, round(o, 4), round(hi, 4), round(lo, 4), round(c, 4), round(v)))
        price = c
    return bars


def trend_bars(n: int, daily_ret: float, *, start_price: float = 100.0, start: date = date(2024, 1, 2),
               noise: float = 0.004, seed: int = 7) -> list[Bar]:
    """近似匀速趋势（带一点噪声），用来测试多空判断。"""
    return make_bars(n, seed=seed, start_price=start_price, drift=daily_ret, vol=noise, start=start)


def series_of(symbol: str, bars: list[Bar], source: str = "demo") -> Series:
    return Series(symbol=symbol, bars=bars, source=source)

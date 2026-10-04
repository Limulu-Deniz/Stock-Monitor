"""演示数据：确定性的模拟行情（完全不联网）。

用途：① 没网络时预览页面；② 自动化测试；③ 截图。
所有价格、成交量、新闻都是随机生成的，与真实行情无关——页面上会用醒目的横幅标明“演示数据”。
为了让演示页面“有东西可看”，自选股会轮流分配不同的走势类型（龙头上涨、回踩、破位、横盘、压缩、放量突破……）。
"""
from __future__ import annotations

import math
import random
import zlib
from datetime import date, datetime, timedelta, timezone

from .. import lexicon, marketcal
from ..config import Config
from ..models import Bar, DataBundle, Headline, Series

N_DAYS = 1300  # 约 5 年

# 市场整体的“剧本”：(结束下标, 日漂移, 日波动)；中间带一次急跌 + 反弹，让情绪曲线有起伏
REGIMES: list[tuple[int, float, float]] = [
    (300, 0.0005, 0.009), (420, -0.0012, 0.015), (800, 0.0008, 0.009), (1000, 0.0, 0.010),
    (1150, 0.0010, 0.008), (1215, -0.0025, 0.016), (1300, 0.0015, 0.010),
]

PROFILES = ["steady", "leader", "pullback", "range", "breakdown", "squeeze", "leader", "event", "steady",
            "bounce", "leader", "range", "steady", "pullback", "leader", "steady", "breakdown", "leader",
            "range", "event"]

# 品种 → (相对市场的 beta, 日特质波动, 日漂移)
ETF_PARAMS: dict[str, tuple[float, float, float]] = {
    "SPY": (1.0, 0.0015, 0.0), "^GSPC": (1.0, 0.0010, 0.0), "QQQ": (1.25, 0.0030, 0.0002),
    "^IXIC": (1.25, 0.0030, 0.0002), "IWM": (1.15, 0.0050, -0.0001), "^RUT": (1.15, 0.0050, -0.0001),
    "^DJI": (0.85, 0.0030, 0.0), "RSP": (0.95, 0.0030, 0.0), "ES=F": (1.0, 0.0012, 0.0),
    "NQ=F": (1.25, 0.0030, 0.0002), "YM=F": (0.85, 0.0030, 0.0), "RTY=F": (1.15, 0.0050, -0.0001),
    "TLT": (-0.15, 0.0080, -0.0001), "IEF": (-0.08, 0.0035, 0.0), "HYG": (0.25, 0.0030, 0.0001),
    "LQD": (0.10, 0.0040, 0.0),
}
INDEX_LEVEL = {"^GSPC": 5000.0, "^IXIC": 16000.0, "^DJI": 38000.0, "^RUT": 2000.0, "ES=F": 5000.0,
               "NQ=F": 18000.0, "YM=F": 38000.0, "RTY=F": 2000.0}


def _seed_for(symbol: str, seed: int) -> int:
    return (zlib.crc32(symbol.encode()) ^ seed) & 0xFFFFFFFF


def trading_days(asof: date, n: int) -> list[date]:
    days = [asof]
    while len(days) < n:
        days.append(marketcal.prev_trading_day(days[-1]))
    return days[::-1]


def market_returns(n: int, rng: random.Random) -> list[float]:
    out: list[float] = []
    scale = n / N_DAYS
    for t in range(n):
        for end, drift, vol in REGIMES:
            if t < end * scale:
                out.append(rng.gauss(drift, vol))
                break
        else:
            out.append(rng.gauss(0.0, 0.01))
    return out


def _bars(days: list[date], closes: list[float], rng: random.Random, vol: float, base_volume: float,
          decimals: int = 2) -> list[Bar]:
    bars: list[Bar] = []
    for i, (d, c) in enumerate(zip(days, closes)):
        pc = closes[i - 1] if i else c / (1 + vol)
        o = pc * (1 + rng.gauss(0, vol * 0.25))
        hi = max(o, c) * (1 + abs(rng.gauss(0, vol * 0.4)))
        lo = min(o, c) * (1 - abs(rng.gauss(0, vol * 0.4)))
        move = abs(c / pc - 1)
        v = base_volume * math.exp(rng.gauss(0, 0.25)) * (1 + 6 * move / max(vol, 1e-6) * 0.15) if base_volume else 0.0
        bars.append(Bar(d, round(o, decimals), round(hi, decimals), round(lo, decimals), round(c, decimals), round(v)))
    return bars


def _path(start: float, rets: list[float]) -> list[float]:
    out, p = [], start
    for r in rets:
        p *= math.exp(r)
        out.append(p)
    return out


def _stock_returns(profile: str, mkt: list[float], rng: random.Random, beta: float, idio: float) -> list[float]:
    n = len(mkt)
    base = {"leader": 0.0010, "steady": 0.0003, "range": 0.0, "pullback": 0.0008, "breakdown": 0.0006,
            "squeeze": 0.0005, "event": 0.0004, "bounce": -0.0008}[profile]
    rets: list[float] = []
    log_dev = 0.0
    for t in range(n):
        drift, vol, b = base, idio, beta
        if profile == "pullback" and t >= n - 25:
            drift = -0.0065
        elif profile == "breakdown" and t >= n - 130:
            drift = -0.0035
        elif profile == "bounce":
            drift = -0.0010 if t < n - 35 else 0.0045
        elif profile == "squeeze" and t >= n - 40:
            vol, b = idio * 0.22, beta * 0.25
        r = b * mkt[t] + rng.gauss(drift, vol)
        if profile == "range":
            r = 0.3 * beta * mkt[t] + rng.gauss(0, vol) - 0.03 * log_dev
            log_dev += r
        rets.append(r)
    return rets


def _stock_series(symbol: str, profile: str, mkt: list[float], days: list[date], seed: int) -> Series:
    rng = random.Random(_seed_for(symbol, seed))
    beta = rng.uniform(0.8, 1.4)
    idio = rng.uniform(0.008, 0.016)
    start = rng.uniform(40, 420)
    closes = _path(start, _stock_returns(profile, mkt, rng, beta, idio))
    base_vol = rng.uniform(3e6, 6e7)
    bars = _bars(days, closes, rng, idio, base_vol)
    if profile == "event":  # 最后一天：向上跳空 + 放量突破，用来展示事件检测
        last, prev = bars[-1], bars[-2]
        o, c = prev.c * 1.025, prev.c * 1.047
        bars[-1] = Bar(last.d, round(o, 2), round(c * 1.004, 2), round(o * 0.997, 2), round(c, 2), round(last.v * 3.4))
    return Series(symbol=symbol, bars=bars, source="demo", meta={"profile": profile})


def _vix_path(mkt: list[float], rng: random.Random) -> list[float]:
    v, out = 17.0, []
    for r in mkt:
        v += 0.07 * (17.0 - v) - 150 * r + rng.gauss(0, 0.55)
        v = min(max(v, 9.5), 75.0)
        out.append(v)
    return out


def _simple_series(symbol: str, days: list[date], values: list[float], rng: random.Random, vol: float,
                   decimals: int = 2, volume: float = 0.0) -> Series:
    return Series(symbol=symbol, bars=_bars(days, values, rng, vol, volume, decimals), source="demo")


def _headlines(name: str, ret20: float, rng: random.Random, now: datetime, n: int) -> list[Headline]:
    pos = [f"{name} beats earnings estimates as demand surges [示例]", f"{name} raises full-year guidance after record quarter [示例]",
           f"Analyst upgrades {name} to buy, lifts price target [示例]", f"{name} stock rallies on strong product launch [示例]"]
    neg = [f"{name} misses revenue estimates, shares slump [示例]", f"{name} faces regulatory probe as concerns mount [示例]",
           f"Analyst downgrades {name} on weak demand outlook [示例]", f"{name} warns of supply chain headwinds [示例]"]
    neu = [f"{name} to present at upcoming industry conference [示例]", f"{name} announces date for quarterly earnings call [示例]",
           f"{name} names new chief financial officer [示例]"]
    p_pos = min(max(0.35 + 2.5 * ret20, 0.15), 0.65)
    p_neg = min(max(0.30 - 2.5 * ret20, 0.15), 0.60)
    out: list[Headline] = []
    for i in range(n):
        x = rng.random()
        title = rng.choice(pos) if x < p_pos else (rng.choice(neg) if x < p_pos + p_neg else rng.choice(neu))
        out.append(Headline(title=title, link="", source="示例", published=now - timedelta(hours=3 + 5 * i),
                            score=lexicon.score_headline(title)))
    return out


def generate(cfg: Config, now: datetime | None = None, seed: int = 20261004) -> DataBundle:
    now = now or datetime.now(timezone.utc)
    today = marketcal.eastern_date(now)
    asof = today if marketcal.is_trading_day(today) else marketcal.prev_trading_day(today)
    days = trading_days(asof, N_DAYS)
    rng = random.Random(seed)
    mkt = market_returns(N_DAYS, rng)
    series: dict[str, Series] = {}

    vix = _vix_path(mkt, random.Random(seed + 1))
    v3, target = [], 20.0
    cur = 18.0
    for x in vix:
        cur = 0.85 * cur + 0.15 * (target + 0.55 * (x - target))
        v3.append(cur)
    series["^VIX"] = _simple_series("^VIX", days, vix, random.Random(seed + 2), 0.03)
    series["^VIX3M"] = _simple_series("^VIX3M", days, v3, random.Random(seed + 3), 0.015)

    for sym, (beta, idio, drift) in ETF_PARAMS.items():
        r = random.Random(_seed_for(sym, seed))
        start = INDEX_LEVEL.get(sym, r.uniform(60, 450))
        rets = [beta * m + r.gauss(drift, idio) for m in mkt]
        series[sym] = _simple_series(sym, days, _path(start, rets), r, idio + 0.004,
                                     decimals=2, volume=0.0 if sym.startswith("^") else r.uniform(2e7, 9e7))

    for inst in cfg.sectors:
        r = random.Random(_seed_for(inst.symbol, seed))
        beta, idio, drift = r.uniform(0.7, 1.3), r.uniform(0.003, 0.006), r.uniform(-0.0002, 0.0004)
        rets = [beta * m + r.gauss(drift, idio) for m in mkt]
        series[inst.symbol] = _simple_series(inst.symbol, days, _path(r.uniform(40, 200), rets), r, idio + 0.004,
                                             volume=r.uniform(5e6, 6e7))

    # 宏观品种
    r = random.Random(seed + 11)
    y, ys = 4.2, []
    for m in mkt:
        y = min(max(y + r.gauss(0, 0.035) - 0.15 * m, 2.8), 5.6)
        ys.append(y)
    series["^TNX"] = _simple_series("^TNX", days, ys, r, 0.01, decimals=3)
    for sym, level, vol, drift in (("DX-Y.NYB", 103.0, 0.0045, 0.0), ("GC=F", 2300.0, 0.009, 0.0004),
                                   ("CL=F", 78.0, 0.017, 0.0), ("BTC-USD", 45000.0, 0.03, 0.0008)):
        rr = random.Random(_seed_for(sym, seed))
        series[sym] = _simple_series(sym, days, _path(level, [rr.gauss(drift, vol) for _ in mkt]), rr, vol)

    # 自选股与广度样本
    for i, inst in enumerate(cfg.watchlist):
        series[inst.symbol] = _stock_series(inst.symbol, PROFILES[i % len(PROFILES)], mkt, days, seed)
    for sym in cfg.breadth_extra:
        if sym not in series:
            series[sym] = _stock_series(sym, ["steady", "leader", "range", "pullback", "steady"][zlib.crc32(sym.encode()) % 5],
                                        mkt, days, seed)
    for sym in cfg.all_symbols():  # 用户在 [market] 里自定义的其他品种
        if sym not in series:
            series[sym] = _stock_series(sym, "steady", mkt, days, seed)

    # FRED（信用利差只保留近 3 年，和真实数据一致）
    keep = 780
    oas_rng = random.Random(seed + 21)
    oas = [min(max(3.1 + 0.10 * (v - 16) + oas_rng.gauss(0, 0.04), 2.3), 9.0) for v in vix]
    y2 = [max(y_ - (0.25 + 0.35 * math.sin(i / 160)), 0.5) for i, y_ in enumerate(ys)]
    fred = {
        "BAMLH0A0HYM2": list(zip(days[-keep:], [round(x, 2) for x in oas[-keep:]])),
        "DGS10": list(zip(days, [round(x, 2) for x in ys])),
        "DGS2": list(zip(days, [round(x, 2) for x in y2])),
        "T10Y2Y": list(zip(days, [round(a - b, 2) for a, b in zip(ys, y2)])),
        "VIXCLS": list(zip(days, [round(x, 2) for x in vix])),
    }

    # 新闻
    nrng = random.Random(seed + 31)
    news: dict[str, list[Headline]] = {}
    for inst in cfg.watchlist:
        closes = series[inst.symbol].closes()
        ret20 = closes[-1] / closes[-21] - 1
        news[inst.symbol] = _headlines(inst.label, ret20, nrng, now, nrng.randint(4, 8))
    market_titles = ["Stocks rally as inflation cools and yields fall [示例]", "Wall Street slides on growth fears and tariff worries [示例]",
                     "Fed officials signal patience on rate cuts [示例]", "Tech shares lead gains as earnings season begins [示例]",
                     "Oil prices tumble on demand concerns [示例]", "Investors weigh jobs data ahead of Fed meeting [示例]"]
    market_news = [Headline(t, "", "示例", now - timedelta(hours=2 + 4 * i), lexicon.score_headline(t)) for i, t in enumerate(market_titles)]

    buzz = []
    picks = list(cfg.watchlist)[:12]
    for i, inst in enumerate(picks):
        m = max(5, int(900 / (i + 1) * nrng.uniform(0.7, 1.3)))
        buzz.append({"rank": i + 1, "ticker": inst.symbol, "name": inst.label, "mentions": m, "upvotes": m * nrng.randint(3, 9),
                     "rank_24h_ago": i + 1 + nrng.randint(-2, 3), "mentions_24h_ago": int(m * nrng.uniform(0.6, 1.4))})

    return DataBundle(series=series, fred=fred, news=news, market_news=market_news, cnn=None, buzz=buzz,
                      quality=[], demo=True, fetched_at=now)

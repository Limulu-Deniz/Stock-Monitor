"""恐惧与贪婪合成指数（0 = 极度恐惧，100 = 极度贪婪）。

结构参照 CNN Fear & Greed 的公开方法：多个分项各自换算成“在自己过去一年里的百分位”，等权平均。
CNN 用 7 项；其中“看跌/看涨期权比”没有免费且稳定的程序化数据源，这里用 6 项，并在页面上并列展示 CNN 官方读数做对照。

  1. 市场动量   SPY 相对 125 日均线的偏离（越高越贪婪）
  2. 价格强度   样本池里“创 52 周新高 − 创 52 周新低”的占比（CNN 用纽交所全市场，这里用你的自选股 + 板块 + 大盘股样本）
  3. 市场广度   样本池里站上 50 日线的比例
  4. 波动率     VIX 相对其 50 日均线的偏离（越高越恐惧，所以反向）
  5. 避险需求   近 20 日股票对长债的超额收益（股强于债偏贪婪）
  6. 垃圾债需求 高收益债信用利差（越窄越贪婪；缺数据时退而用 HYG 对 IEF 的 20 日相对表现）

历史曲线用同一套价格数据逐日回算，所以第一次运行就有完整的一年走势，不需要等数据慢慢积累。
"""
from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from datetime import date
from typing import Any

from . import indicators as ind
from .models import Series

# 与 CNN 一致的整数分档：0-24 极度恐惧 / 25-44 恐惧 / 45-55 中性 / 56-75 贪婪 / 76-100 极度贪婪
FG_ZONES: list[tuple[int, int, str, str]] = [
    (0, 25, "极度恐惧", "extreme_fear"),
    (25, 45, "恐惧", "fear"),
    (45, 56, "中性", "neutral"),
    (56, 76, "贪婪", "greed"),
    (76, 101, "极度贪婪", "extreme_greed"),
]
MIN_COMPONENTS = 4
# 天然噪声大的分项先做短均线再算百分位（实测可把指数的日变动 p95 从约 24 点降到约 15 点，同时保持灵敏）
SMOOTHING = {"strength": 5, "breadth": 3, "junk_bond": 3}
PCT_WINDOW = 252
PCT_MIN_OBS = 60
UNIVERSE_MIN = 20  # 某天样本池有效股票少于这个数，就不统计强度/广度
HISTORY_DAYS = 260


def fg_band(score: float | None) -> tuple[str, str]:
    """分数 → (中文档位, 机器可读档位)。先四舍五入到整数再分档，和 CNN 页面显示的口径一致。"""
    if score is None:
        return "数据不足", "na"
    s = math.floor(score + 0.5)  # 固定“四舍五入”，不用 round()（它是银行家舍入，44.5 与 45.5 会往不同方向）
    for lo, hi, label, key in FG_ZONES:
        if lo <= s < hi:
            return label, key
    return FG_ZONES[-1][2], FG_ZONES[-1][3]


def align_values(pairs: Sequence[tuple[date, float]], dates: Sequence[date]) -> list[float | None]:
    """把 (日期, 值) 序列对齐到主日历：向前填充，首个观测之前为 None。"""
    out: list[float | None] = []
    i, last = 0, None
    for d in dates:
        while i < len(pairs) and pairs[i][0] <= d:
            last = pairs[i][1]
            i += 1
        out.append(last)
    return out


def rolling_percentiles(x: Sequence[float | None], window: int = PCT_WINDOW, min_obs: int = PCT_MIN_OBS) -> list[float | None]:
    """每个时点：x[t] 在“截至 t 的最近 window 个有效值”中的百分位。"""
    out: list[float | None] = [None] * len(x)
    for t, v in enumerate(x):
        if v is None:
            continue
        w = [u for u in x[max(0, t - window + 1) : t + 1] if u is not None]
        if len(w) >= min_obs:
            out[t] = ind.percentile_rank(w, v)
    return out


def universe_stats(series_map: dict[str, Series], symbols: Iterable[str], dates: Sequence[date]) -> dict[str, list[Any]]:
    """样本池逐日统计：有效只数、站上 50/200 日线只数、创 52 周新高/新低只数。需要 ≥260 根日线的股票才计入。"""
    idx = {d: i for i, d in enumerate(dates)}
    size = len(dates)
    n_valid, n50, n200, n_hi, n_lo = ([0] * size for _ in range(5))
    used = 0
    for sym in symbols:
        s = series_map.get(sym)
        if s is None or len(s.bars) < 260:
            continue
        used += 1
        closes = s.closes()
        sma50, sma200 = ind.sma(closes, 50), ind.sma(closes, 200)
        rmax, rmin = ind.rolling_max(closes, 252), ind.rolling_min(closes, 252)
        for i, b in enumerate(s.bars):
            j = idx.get(b.d)
            if j is None or rmax[i] is None or sma50[i] is None or sma200[i] is None:
                continue
            n_valid[j] += 1
            n50[j] += closes[i] > sma50[i]
            n200[j] += closes[i] > sma200[i]
            n_hi[j] += closes[i] >= rmax[i]
            n_lo[j] += closes[i] <= rmin[i]
    strength = [(h - lo) / n if n >= UNIVERSE_MIN else None for h, lo, n in zip(n_hi, n_lo, n_valid)]
    breadth50 = [a / n if n >= UNIVERSE_MIN else None for a, n in zip(n50, n_valid)]
    breadth200 = [a / n if n >= UNIVERSE_MIN else None for a, n in zip(n200, n_valid)]
    return {"n": n_valid, "n_hi": n_hi, "n_lo": n_lo, "strength": strength, "breadth50": breadth50,
            "breadth200": breadth200, "used": used}


def _returns(values: Sequence[float | None], k: int) -> list[float | None]:
    out: list[float | None] = [None] * len(values)
    for i in range(k, len(values)):
        a, b = values[i], values[i - k]
        if a is not None and b:
            out[i] = a / b - 1
    return out


def _closes_on(series_map: dict[str, Series], symbol: str, dates: Sequence[date]) -> list[float | None] | None:
    s = series_map.get(symbol)
    if s is None or not s.bars:
        return None
    return align_values([(b.d, b.c) for b in s.bars], dates)


def _last(x: Sequence[float | None]) -> float | None:
    return ind.last_valid(x)


def fear_greed(
    series_map: dict[str, Series],
    fred: dict[str, list[tuple[date, float]]],
    universe: Iterable[str],
    benchmark: str = "SPY",
) -> dict[str, Any]:
    """计算合成指数与分项。任何分项缺数据只会让它显示“不可用”，不会让整个指数失败。"""
    bench = series_map.get(benchmark)
    if bench is None or len(bench.bars) < 200:
        return {"available": False, "why": f"缺少 {benchmark} 的日线，无法计算"}
    dates = bench.dates()
    spy = [b.c for b in bench.bars]
    comps: list[dict[str, Any]] = []

    def add(key: str, name: str, x: Sequence[float | None] | None, invert: bool, detail: str, raw: str,
            why: str = "", smooth: int = 1) -> None:
        if x is not None and smooth > 1:
            x = ind.sma(x, smooth)  # 天然噪声大的分项先做短均线，再换算百分位
        if x is None or _last(x) is None:
            comps.append({"key": key, "name": name, "available": False, "score": None, "series": [],
                          "detail": why or "数据不可用", "raw": "—", "band": "na"})
            return
        pct = rolling_percentiles(x)
        score_series = [None if p is None else (100 - p if invert else p) for p in pct]
        latest = _last(score_series)
        label, key_band = fg_band(latest)
        comps.append({"key": key, "name": name, "available": latest is not None, "score": ind_round(latest),
                      "series": score_series, "detail": detail, "raw": raw, "band": key_band, "label": label})

    # 1) 动量
    sma125 = ind.sma(spy, 125)
    mom = [(c / m - 1) if m else None for c, m in zip(spy, sma125)]
    mom_last = _last(mom)
    add("momentum", "市场动量", mom,
        invert=False,
        raw=f"{mom_last:+.1%}" if mom_last is not None else "—",
        detail=f"{benchmark} 收盘较 125 日均线 {mom_last:+.1%}（越高越贪婪）" if mom_last is not None else "")

    # 2、3) 强度与广度
    stats = universe_stats(series_map, universe, dates)
    n_last = stats["n"][-1]
    if stats["used"] >= UNIVERSE_MIN and n_last >= UNIVERSE_MIN:
        add("strength", "价格强度", stats["strength"], invert=False, smooth=SMOOTHING["strength"],
            raw=f"新高{stats['n_hi'][-1]}/新低{stats['n_lo'][-1]}",
            detail=f"样本 {n_last} 只中创 52 周新高 {stats['n_hi'][-1]} 只、新低 {stats['n_lo'][-1]} 只（取 {SMOOTHING['strength']} 日均值降噪）")
        b50 = stats["breadth50"][-1]
        add("breadth", "市场广度", stats["breadth50"], invert=False, smooth=SMOOTHING["breadth"],
            raw=f"{b50:.0%}" if b50 is not None else "—",
            detail=f"样本 {n_last} 只中 {b50:.0%} 站上 50 日线（取 {SMOOTHING['breadth']} 日均值降噪）" if b50 is not None else "")
    else:
        why = f"样本池有效股票不足 {UNIVERSE_MIN} 只（需要 ≥260 根日线）"
        add("strength", "价格强度", None, False, "", "", why)
        add("breadth", "市场广度", None, False, "", "", why)

    # 4) 波动率（反向）
    vix = _closes_on(series_map, "^VIX", dates)
    if vix is None:
        vix_pairs = fred.get("VIXCLS")
        vix = align_values(vix_pairs, dates) if vix_pairs else None
    if vix is not None:
        vsma = ind.sma(vix, 50)
        vx = [(v / m - 1) if (v is not None and m) else None for v, m in zip(vix, vsma)]
        vl, vxl = _last(vix), _last(vx)
        add("volatility", "市场波动率", vx, invert=True,
            raw=f"VIX {vl:.1f}" if vl is not None else "—",
            detail=f"VIX {vl:.1f}，较其 50 日均线 {vxl:+.0%}（高于均线 = 恐惧）" if vl is not None and vxl is not None else "")
    else:
        add("volatility", "市场波动率", None, True, "", "", "缺少 VIX 数据")

    # 5) 避险需求
    bond_sym = "TLT" if "TLT" in series_map else ("IEF" if "IEF" in series_map else None)
    bond = _closes_on(series_map, bond_sym, dates) if bond_sym else None
    if bond is not None:
        rs, rb = _returns(spy, 20), _returns(bond, 20)
        diff = [(a - b) if (a is not None and b is not None) else None for a, b in zip(rs, rb)]
        add("safe_haven", "避险需求", diff, invert=False,
            raw=f"{_last(diff):+.1%}" if _last(diff) is not None else "—",
            detail=f"近 20 日 {benchmark} {_last(rs):+.1%}、{bond_sym} {_last(rb):+.1%}（股票跑赢债券偏贪婪）"
            if _last(rs) is not None and _last(rb) is not None else "")
    else:
        add("safe_haven", "避险需求", None, False, "", "", "缺少 TLT/IEF 数据")

    # 6) 垃圾债需求
    oas_pairs = fred.get("BAMLH0A0HYM2")
    hyg, ief = _closes_on(series_map, "HYG", dates), _closes_on(series_map, "IEF", dates)
    if oas_pairs and len(oas_pairs) >= PCT_MIN_OBS:
        oas = align_values(oas_pairs, dates)
        neg = [(-v if v is not None else None) for v in oas]
        add("junk_bond", "垃圾债需求", neg, invert=False, smooth=SMOOTHING["junk_bond"],
            raw=f"{_last(oas):.2f}%" if _last(oas) is not None else "—",
            detail=f"高收益债信用利差 {_last(oas):.2f}%（越窄越贪婪；FRED 数据，通常滞后一个交易日）" if _last(oas) is not None else "")
    elif hyg is not None and ief is not None:
        rh, ri = _returns(hyg, 20), _returns(ief, 20)
        diff = [(a - b) if (a is not None and b is not None) else None for a, b in zip(rh, ri)]
        add("junk_bond", "垃圾债需求", diff, invert=False, smooth=SMOOTHING["junk_bond"],
            raw=f"{_last(diff):+.1%}" if _last(diff) is not None else "—",
            detail="信用利差数据缺失，改用近 20 日 HYG 相对 IEF 的表现作近似（高收益债跑赢国债偏贪婪）")
    else:
        add("junk_bond", "垃圾债需求", None, False, "", "", "缺少信用利差与 HYG/IEF 数据")

    # 合成
    composite: list[float | None] = []
    for t in range(len(dates)):
        vals = [c["series"][t] for c in comps if c["available"] and c["series"][t] is not None]
        composite.append(sum(vals) / len(vals) if len(vals) >= MIN_COMPONENTS else None)
    while composite and composite[-1] is None:  # 最新几天若分项不齐，以最后一个有效日为准
        composite.pop()
    if not composite:
        return {"available": False, "why": f"可用分项不足 {MIN_COMPONENTS} 个", "components": _public_components(comps)}
    dates = list(dates[: len(composite)])
    score = composite[-1]
    assert score is not None
    label, key = fg_band(score)

    def at(offset: int) -> float | None:
        v = ind.value_at(composite, offset)
        return ind_round(v)

    tail = slice(-HISTORY_DAYS, None)
    return {
        "available": True,
        "score": ind_round(score), "label": label, "key": key,
        "asof": dates[-1].isoformat(),
        "prev": {"1d": at(1), "1w": at(5), "1m": at(21), "1y": at(252)},
        "components": _public_components(comps),
        "n_components": sum(1 for c in comps if c["available"]),
        "universe": {"n": n_last, "pct_above_50": ind_round(stats["breadth50"][-1] * 100 if stats["breadth50"][-1] is not None else None, 0),
                     "pct_above_200": ind_round(stats["breadth200"][-1] * 100 if stats["breadth200"][-1] is not None else None, 0),
                     "n_hi": stats["n_hi"][-1], "n_lo": stats["n_lo"][-1]},
        "history": {"dates": [d.isoformat() for d in dates[tail]], "score": [ind_round(v) for v in composite[tail]]},
    }


def ind_round(x: float | None, nd: int = 1) -> float | None:
    return None if x is None else round(x, nd)


def _public_components(comps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for c in comps:
        row = {k: v for k, v in c.items() if k != "series"}
        row["spark"] = [ind_round(v) for v in (c.get("series") or [])[-60:]]
        out.append(row)
    return out

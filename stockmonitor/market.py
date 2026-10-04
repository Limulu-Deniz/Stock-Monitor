"""市场总览：指数/期货/宏观卡片、行业板块、VIX 与期限结构、利率与信用、市场环境（多头/震荡/空头）。"""
from __future__ import annotations

from datetime import date
from typing import Any

from . import indicators as ind
from .config import Config, Instrument
from .models import Series
from .signals import rnd

VIX_ZONES: list[tuple[float, str, str]] = [
    (15, "低波动", "low"), (20, "正常", "normal"), (25, "偏高", "elevated"), (30, "紧张", "high"),
    (1e9, "恐慌", "extreme"),
]

REGIME_LABELS = {
    "bull": ("多头 · 进攻", "指数与多数股票处于上升趋势。SEPA 框架示例：单笔风险约 1–2%，同时持仓 6–8 只。"),
    "choppy": ("震荡 · 谨慎", "信号混杂、突破容易失败。SEPA 框架示例：单笔风险降到 0.5–1%，同时持仓 2–3 只。"),
    "bear": ("空头 · 防守", "指数跌破长期均线且多数股票走弱。SEPA 框架示例：不开新仓，以现金为主。"),
}


def tile(series: Series | None, name: str, symbol: str, *, kind: str = "price") -> dict[str, Any]:
    """一张行情卡片：最新价、涨跌、迷你走势。kind='yield' 时涨跌以基点(bp)表示。"""
    if series is None or len(series.bars) < 2:
        return {"symbol": symbol, "name": name, "ok": False}
    c, pc = series.bars[-1].c, series.bars[-2].c
    if kind == "yield" and c > 20:  # 个别数据源把收益率放大 10 倍报价
        c, pc = c / 10, pc / 10
    closes = [b.c / (10 if kind == "yield" and series.bars[-1].c > 20 else 1) for b in series.bars[-45:]]
    decimals = 3 if kind == "yield" else (4 if c < 1 else 2)
    out = {
        "symbol": symbol, "name": name, "ok": True, "kind": kind,
        "last": rnd(c, decimals), "prev": rnd(pc, decimals),
        "chg": rnd(c - pc, decimals), "chg_pct": rnd(c / pc - 1, 4) if pc else None,
        "asof": series.bars[-1].d.isoformat(), "stale": series.stale, "source": series.source,
        "spark": [rnd(x, decimals) for x in closes],
    }
    if kind == "yield":
        out["chg_bp"] = rnd((c - pc) * 100, 1)
    return out


def tiles(series_map: dict[str, Series], group: tuple[Instrument, ...], kind_of: dict[str, str] | None = None) -> list[dict[str, Any]]:
    kind_of = kind_of or {}
    return [tile(series_map.get(i.symbol), i.label, i.symbol, kind=kind_of.get(i.symbol, "price")) for i in group]


def sector_table(series_map: dict[str, Series], sectors: tuple[Instrument, ...], bench: str) -> list[dict[str, Any]]:
    """行业 ETF 的多周期表现、相对大盘强弱与趋势位置。"""
    bser = series_map.get(bench)
    bret = _returns(bser.closes()) if bser else {}
    rows: list[dict[str, Any]] = []
    for inst in sectors:
        s = series_map.get(inst.symbol)
        if s is None or len(s.bars) < 70:
            rows.append({"symbol": inst.symbol, "name": inst.label, "ok": False})
            continue
        c = s.closes()
        r = _returns(c)
        sma50, sma200 = ind.sma(c, 50), ind.sma(c, 200)
        rows.append({
            "symbol": inst.symbol, "name": inst.label, "ok": True,
            "ret": {k: rnd(v, 4) for k, v in r.items()},
            "rel_1m": rnd(r["1m"] - bret["1m"], 4) if r.get("1m") is not None and bret.get("1m") is not None else None,
            "above50": c[-1] > sma50[-1] if sma50[-1] is not None else None,
            "above200": c[-1] > sma200[-1] if sma200[-1] is not None else None,
        })
    return rows


def _returns(closes: list[float]) -> dict[str, float | None]:
    out: dict[str, float | None] = {}
    for key, k in (("1d", 1), ("5d", 5), ("1m", 21), ("3m", 63)):
        out[key] = (closes[-1] / closes[-1 - k] - 1) if len(closes) > k and closes[-1 - k] else None
    return out


def vix_block(series_map: dict[str, Series]) -> dict[str, Any]:
    vix, vix3m = series_map.get("^VIX"), series_map.get("^VIX3M")
    if vix is None or len(vix.bars) < 60:
        return {"ok": False}
    c = vix.closes()
    level = c[-1]
    window = c[-252:]
    zone = next((z for z in VIX_ZONES if level < z[0]), VIX_ZONES[-1])
    sma50 = ind.last_valid(ind.sma(c, 50))
    out: dict[str, Any] = {
        "ok": True, "level": rnd(level, 2), "chg": rnd(level - c[-2], 2), "asof": vix.bars[-1].d.isoformat(),
        "pctile_1y": rnd(ind.percentile_rank(window, level), 0),
        "vs_sma50": rnd(level / sma50 - 1, 3) if sma50 else None,
        "zone": {"label": zone[1], "key": zone[2]}, "spark": [rnd(x, 2) for x in c[-60:]],
    }
    if vix3m is not None and vix3m.bars:
        r3 = vix3m.bars[-1].c
        ratio = level / r3 if r3 else None
        if ratio is not None:
            backward = ratio > 1.0
            out["term"] = {
                "vix3m": rnd(r3, 2), "ratio": rnd(ratio, 3),
                "state": "近端倒挂（短期紧张）" if backward else "正常升水（市场平静）",
                "key": "backwardation" if backward else "contango",
            }
    return out


def rates_block(fred: dict[str, list[tuple[date, float]]]) -> list[dict[str, Any]]:
    """利率与信用读数（财政部 / FRED，序列沿用 FRED 的代号）：最新值、较 5 个/21 个观测前的变化。"""
    spec = [("DGS10", "10 年期美债收益率", "%", 2), ("DGS2", "2 年期美债收益率", "%", 2),
            ("T10Y2Y", "10Y-2Y 利差", "%", 2), ("BAMLH0A0HYM2", "高收益债信用利差", "%", 2)]
    out: list[dict[str, Any]] = []
    for sid, name, unit, nd in spec:
        pairs = fred.get(sid)
        if not pairs or len(pairs) < 3:
            continue
        d, v = pairs[-1]
        def back(k: int) -> float | None:
            return pairs[-1 - k][1] if len(pairs) > k else None
        b5, b21 = back(5), back(21)
        out.append({"id": sid, "name": name, "unit": unit, "value": rnd(v, nd), "asof": d.isoformat(),
                    "chg_5": rnd(v - b5, nd) if b5 is not None else None,
                    "chg_21": rnd(v - b21, nd) if b21 is not None else None})
    return out


def market_regime(series_map: dict[str, Series], bench: str, universe_info: dict[str, Any] | None) -> dict[str, Any]:
    """市场环境（SEPA 框架的“总开关”）：指数趋势 + 广度 + 新高新低。"""
    spy = series_map.get(bench)
    if spy is None or len(spy.bars) < 221:
        return {"ok": False, "why": f"{bench} 日线不足 221 根"}
    qqq = series_map.get("QQQ")
    sc = spy.closes()
    sma50, sma200 = ind.last_valid(ind.sma(sc, 50)), ind.last_valid(ind.sma(sc, 200))
    s200 = ind.sma(sc, 200)
    slope = (s200[-1] / s200[-22] - 1) if s200[-22] else None
    checks: list[dict[str, Any]] = [
        {"text": f"{bench} 站上 200 日线", "ok": sc[-1] > sma200, "value": f"{sc[-1] / sma200 - 1:+.1%}"},
        {"text": f"{bench} 站上 50 日线", "ok": sc[-1] > sma50, "value": f"{sc[-1] / sma50 - 1:+.1%}"},
        {"text": f"{bench} 的 200 日线向上（近 1 个月）", "ok": slope is not None and slope > 0,
         "value": f"{slope:+.2%}" if slope is not None else "—"},
    ]
    qqq_above200: bool | None = None
    if qqq is not None and len(qqq.bars) >= 200:
        qc = qqq.closes()
        q200 = ind.last_valid(ind.sma(qc, 200))
        qqq_above200 = bool(q200 and qc[-1] > q200)
        checks.append({"text": "QQQ（纳指 100）站上 200 日线", "ok": qqq_above200, "value": f"{qc[-1] / q200 - 1:+.1%}"})
    p50 = p200 = None
    if universe_info and universe_info.get("n"):
        p50, p200 = universe_info.get("pct_above_50"), universe_info.get("pct_above_200")
        n_hi, n_lo = universe_info.get("n_hi", 0), universe_info.get("n_lo", 0)
        if p50 is not None:
            checks.append({"text": "样本中 ≥50% 的股票站上 50 日线", "ok": p50 >= 50, "value": f"{p50:.0f}%"})
        checks.append({"text": "创 52 周新高的家数 ≥ 新低家数", "ok": n_hi >= n_lo, "value": f"{n_hi} vs {n_lo}"})

    above200, above50 = sc[-1] > sma200, sc[-1] > sma50
    if above200 and above50 and qqq_above200 is not False and (p50 is None or p50 >= 50) \
            and (universe_info is None or universe_info.get("n_hi", 0) >= universe_info.get("n_lo", 0)):
        key = "bull"
    elif (not above200) and qqq_above200 is not True and (p200 is None or p200 < 50):
        key = "bear"
    else:
        key = "choppy"
    label, advice = REGIME_LABELS[key]
    return {"ok": True, "key": key, "label": label, "advice": advice, "checks": checks,
            "passed": sum(1 for c in checks if c["ok"]), "total": len(checks)}


def build_market(cfg: Config, series_map: dict[str, Series], fred: dict[str, list[tuple[date, float]]],
                 universe_info: dict[str, Any] | None) -> dict[str, Any]:
    return {
        "indices": tiles(series_map, cfg.indices),
        "futures": tiles(series_map, cfg.futures),
        "macro": tiles(series_map, cfg.macro, {"^TNX": "yield"}),
        "sectors": sector_table(series_map, cfg.sectors, cfg.benchmark),
        "vix": vix_block(series_map),
        "rates": rates_block(fred),
        "regime": market_regime(series_map, cfg.benchmark, universe_info),
    }

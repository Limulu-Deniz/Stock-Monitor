"""报告装配：把原始数据 + 各分析引擎的输出，装成页面与日报摘要共用的一个字典（可严格 JSON 化）。"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from . import __version__, history as hist_mod, learning, lexicon, marketcal, sentiment
from . import market as market_mod
from . import signals as sg
from .config import Config
from .models import DataBundle, Headline

PHASE_NOTE = {
    "pre": "盘前简报：数据为上一交易日收盘，今天的开盘缺口和盘前消息请对照行情软件。",
    "open": "盘中快照：最后一根日线尚未收盘，指标会随价格变化，收盘后以复盘为准。",
    "post": "收盘复盘：数据为今天收盘。",
    "closed": "休市日：展示的是上一个交易日的数据。",
}

LIST_RULES: list[tuple[str, str, set[str]]] = [
    ("breakouts", "突破 / 新高", {"breakout_20d", "new_52w_high"}),
    ("breakdowns", "破位 / 新低", {"breakdown_20d", "new_52w_low"}),
    ("volume", "异常放量", {"volume_spike"}),
    ("gaps", "跳空缺口", {"gap_up", "gap_down"}),
    ("squeezes", "波动压缩", {"bb_squeeze"}),
]


def _safe_link(url: str) -> str:
    """只放行 http(s) 链接。解析层已经过滤过一次，这里再兜一道底，避免 javascript: 之类的地址进到页面。"""
    return url if url.lower().startswith(("http://", "https://")) else ""


def headline_dict(h: Headline) -> dict[str, Any]:
    label, key = lexicon.label_for(h.score)
    pub = h.published.astimezone(timezone.utc) if h.published else None
    return {
        "title": h.title, "link": _safe_link(h.link), "source": h.source, "score": round(h.score, 2), "label": label, "key": key,
        "pub": pub.isoformat() if pub else "", "pub_text": pub.strftime("%m-%d %H:%M UTC") if pub else "",
    }


def _tone(headlines: list[Headline]) -> dict[str, Any]:
    return lexicon.summarize([h.score for h in headlines])


def _analyze_watchlist(cfg: Config, bundle: DataBundle) -> list[dict[str, Any]]:
    bench = bundle.series.get(cfg.benchmark)
    buzz_by = {b["ticker"]: b for b in bundle.buzz}
    out: list[dict[str, Any]] = []
    for inst in cfg.watchlist:
        series = bundle.series.get(inst.symbol)
        if series is None:
            out.append({"symbol": inst.symbol, "name": inst.label, "group": inst.group, "style": inst.style, "ok": False,
                        "why": "没有抓到该代码的行情（见页面底部“数据质量”）"})
            continue
        res = sg.analyze_series(series, bench, name=inst.label, group=inst.group)
        res["style"] = inst.style
        news = bundle.news.get(inst.symbol, [])
        res["news"] = [headline_dict(h) for h in news]
        res["news_tone"] = _tone(news)
        res["buzz"] = buzz_by.get(inst.symbol)
        out.append(res)
    return out


def _signals(items: list[dict[str, Any]]) -> dict[str, Any]:
    events: list[dict[str, Any]] = []
    lists: dict[str, list[dict[str, Any]]] = {key: [] for key, _, _ in LIST_RULES}
    lists.update({"overbought": [], "oversold": [], "qualifiers": []})
    movers: list[dict[str, Any]] = []
    for it in items:
        if not it.get("ok"):
            continue
        chg = it["price"]["chg_pct"]
        movers.append({"symbol": it["symbol"], "name": it["name"], "chg_pct": chg})
        for e in it["events"]:
            events.append({**e, "symbol": it["symbol"], "name": it["name"], "chg_pct": chg})
            for key, _, ids in LIST_RULES:
                if e["id"] in ids:
                    lists[key].append({"symbol": it["symbol"], "name": it["name"], "detail": e["text"]})
        rsi = it["ind"]["rsi"]
        if rsi is not None and rsi >= 70:
            lists["overbought"].append({"symbol": it["symbol"], "name": it["name"], "detail": f"RSI {rsi:.0f}"})
        if rsi is not None and rsi <= 30:
            lists["oversold"].append({"symbol": it["symbol"], "name": it["name"], "detail": f"RSI {rsi:.0f}"})
        if it["template"].get("qualifies"):
            lists["qualifiers"].append({"symbol": it["symbol"], "name": it["name"], "detail": "趋势模板 8/8"})
    events.sort(key=lambda e: (-e["sev"], -abs(e["chg_pct"] or 0), e["symbol"]))
    movers.sort(key=lambda m: m["chg_pct"] or 0)
    by_symbol: dict[str, dict[str, Any]] = {}
    for e in events:  # events 已排序，所以每只股票内部也是重要的在前
        g = by_symbol.setdefault(e["symbol"], {"symbol": e["symbol"], "name": e["name"], "chg_pct": e["chg_pct"], "events": []})
        g["events"].append(e)
    groups = sorted(by_symbol.values(), key=lambda g: (-max(x["sev"] for x in g["events"]), -abs(g["chg_pct"] or 0), g["symbol"]))
    for g in groups:
        g["max_sev"] = max(x["sev"] for x in g["events"])
    return {
        "events": events,
        "by_symbol": groups,
        "lists": lists,
        "list_titles": {**{k: t for k, t, _ in LIST_RULES}, "overbought": "RSI 超买（≥70）", "oversold": "RSI 超卖（≤30）",
                        "qualifiers": "通过趋势模板 8/8"},
        "movers": {"up": [m for m in reversed(movers[-5:]) if (m["chg_pct"] or 0) > 0],
                   "down": [m for m in movers[:5] if (m["chg_pct"] or 0) < 0]},
    }


def _learning_inputs(events: list[dict[str, Any]], market: dict[str, Any], fg: dict[str, Any],
                     cal: list[dict[str, Any]]) -> tuple[dict[str, float], dict[str, str]]:
    """把当天的信号变成“标签权重”，并为每个标签准备一句“为什么推荐这个”。"""
    weights = learning.tag_weights_from_events(events)
    reasons: dict[str, str] = {}
    for e in events:  # events 已按重要性排序，先写入的原因优先
        for tag in e["tags"]:
            reasons.setdefault(tag, f"今天 {e['name']}（{e['symbol']}）：{e['text']}")

    def bump(tag: str, value: float, why: str) -> None:
        weights[tag] = weights.get(tag, 0) + value
        reasons.setdefault(tag, why)

    vix = market.get("vix") or {}
    if vix.get("ok"):
        zone = vix["zone"]
        if zone["key"] in ("high", "extreme"):
            bump("vix", 3, f"VIX {vix['level']}，处于“{zone['label']}”区间")
            bump("volatility", 2, f"VIX {vix['level']}，波动率偏高")
        elif zone["key"] == "elevated":
            bump("vix", 1.5, f"VIX {vix['level']}，处于“{zone['label']}”区间")
    if fg.get("available"):
        s = fg["score"]
        if s <= 24 or s >= 76:
            bump("fear-greed", 3, f"恐惧与贪婪指数 {s:.0f}（{fg['label']}），处在极端区域")
        elif s <= 44 or s >= 56:
            bump("fear-greed", 1, f"恐惧与贪婪指数 {s:.0f}（{fg['label']}）")
    regime = market.get("regime") or {}
    if regime.get("ok") and regime["key"] != "bull":
        bump("risk", 2, f"市场环境是“{regime['label']}”，风控比选股更重要")
        bump("position-sizing", 1, f"市场环境是“{regime['label']}”，仓位应该相应收缩")
    for ev in cal:
        if ev["kind"] == "fomc" and ev["days"] <= 3:
            bump("macro", 3, f"FOMC 利率决议还有 {ev['days']} 天")
            bump("credit", 1, f"FOMC 利率决议还有 {ev['days']} 天")
        if ev["kind"] == "opex" and ev["days"] <= 3:
            bump("options", 2, f"{ev['label']}还有 {ev['days']} 天")
            bump("volatility", 1, f"{ev['label']}还有 {ev['days']} 天")
    return weights, reasons


def build_report(
    cfg: Config, bundle: DataBundle, catalog: learning.Catalog, history: dict[str, Any], now: datetime,
) -> dict[str, Any]:
    bench = bundle.series.get(cfg.benchmark)
    if bench is None or bench.last_date is None:
        raise ValueError(f"缺少基准 {cfg.benchmark} 的行情，无法生成报告")
    today = marketcal.eastern_date(now)
    phase, phase_zh = marketcal.session_phase(now)

    fg = sentiment.fear_greed(bundle.series, bundle.fred, cfg.universe(), cfg.benchmark)
    market = market_mod.build_market(cfg, bundle.series, bundle.fred, fg.get("universe") if fg.get("available") else None)
    items = _analyze_watchlist(cfg, bundle)
    signals = _signals(items)
    cal = marketcal.upcoming_events(today, 45)
    weights, reasons = _learning_inputs(signals["events"], market, fg, cal)

    all_news = [h for hs in bundle.news.values() for h in hs]
    stale = sorted(s.symbol for s in bundle.series.values() if s.stale)
    groups: list[dict[str, Any]] = []
    for inst in cfg.watchlist:
        name = inst.group or "未分组"
        g = next((g for g in groups if g["name"] == name), None)
        if g is None:
            g = {"name": name, "symbols": []}
            groups.append(g)
        g["symbols"].append(inst.symbol)

    report: dict[str, Any] = {
        "meta": {
            "title": cfg.title, "version": __version__, "demo": bundle.demo,
            "generated_at": now.astimezone(timezone.utc).isoformat(), "asof": bench.last_date.isoformat(),
            "phase": phase, "phase_zh": phase_zh, "phase_note": PHASE_NOTE[phase], "live": False,
            "styles": list(cfg.styles), "price_colors": cfg.price_colors, "benchmark": cfg.benchmark,
            "quality": list(bundle.quality), "stale_symbols": stale,
            "universe_size": len(cfg.universe()), "watchlist_size": len(cfg.watchlist),
        },
        "calendar": {"events": cal, "payload": marketcal.holiday_payload(today), "fomc_url": marketcal.FOMC_URL},
        "market": market,
        "sentiment": {
            "fear_greed": fg,
            "cnn": bundle.cnn,
            "news": {"market": _tone(bundle.market_news), "watchlist": _tone(all_news),
                     "market_items": [headline_dict(h) for h in bundle.market_news[:8]]},
            "buzz": {"top": bundle.buzz[:10], "available": bool(bundle.buzz)},
        },
        "watchlist": items,
        "groups": groups,
        "signals": signals,
    }

    snap = hist_mod.snapshot_of(report)
    changes = hist_mod.compare(history, snap)
    for it in items:
        if it.get("ok"):
            it["changes"] = changes.get(it["symbol"])
    report["changes"] = {
        "prev_asof": next((c["prev_asof"] for c in changes.values() if c["prev_asof"]), None),
        "flips": [{"symbol": s, "text": c["flip"]} for s, c in changes.items() if c["flip"]],
        "streaks": [{"symbol": s, "text": c["streak_label"]} for s, c in changes.items() if c["streak"] >= 3],
    }

    daily = learning.daily_lesson(catalog, today, weights, reasons)
    report["learning"] = {
        "paths": learning.track_paths(catalog),
        "recommend": learning.recommend(catalog, weights, cfg.styles, limit=6),
        "recommend_lessons": learning.recommend_lessons(catalog, weights, cfg.styles, limit=3),
        "daily": daily,
        "concepts": [learning.concept_dict(c) for c in catalog.concepts],
        "tags": [{"id": k, "name": v} for k, v in learning.TAGS.items()],
        "weights": {k: round(v, 1) for k, v in sorted(weights.items(), key=lambda kv: -kv[1])[:8]},
    }
    report["_snapshot"] = snap  # 供 CLI 写入 data/history.json；渲染时会被丢弃
    return report


def strip_private(report: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in report.items() if not k.startswith("_")}

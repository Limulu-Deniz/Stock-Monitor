"""每日快照历史（data/history.json）：用来回答“和上一个交易日比，什么变了”。

每个交易日存一份很小的快照（情绪读数、市场环境、每只自选股的三个分数和事件），最多保留 400 天。
同一个交易日重复运行（盘前简报再跑一次、手动重跑）会覆盖当天的快照，而不是追加重复。
这是 alphaear-signal-tracker 思路的简化版：信号走强、走弱、翻转，一目了然。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

VERSION = 1
KEEP_DAYS = 400
DIRECTION = {"strong_up": 1, "up": 1, "flat": 0, "down": -1, "strong_down": -1}


def load(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        days = data["days"]
        if data.get("version") != VERSION or not isinstance(days, list):
            raise ValueError
        return {"version": VERSION, "days": [d for d in days if isinstance(d, dict) and "asof" in d]}
    except (OSError, ValueError, KeyError, TypeError):
        return {"version": VERSION, "days": []}


def save(path: str | Path, history: dict[str, Any]) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(history, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n", encoding="utf-8")


def snapshot_of(report: dict[str, Any]) -> dict[str, Any]:
    """从完整报告里抽出最小快照。"""
    fg = (report.get("sentiment") or {}).get("fear_greed") or {}
    market = report.get("market") or {}
    tickers: dict[str, Any] = {}
    for item in report.get("watchlist", []):
        if not item.get("ok"):
            continue
        sc = item["scores"]
        tickers[item["symbol"]] = {
            "d": sc["day"]["score"], "s": sc["swing"]["score"], "l": sc["long"]["score"],
            "sl": sc["swing"]["label"], "sk": sc["swing"]["key"], "ll": sc["long"]["label"], "lk": sc["long"]["key"],
            "c": item["price"]["close"], "ev": [e["id"] for e in item["events"] if e["sev"] >= 2],
        }
    return {
        "asof": report["meta"]["asof"],
        "fg": fg.get("score"), "fg_label": fg.get("label"),
        "regime": (market.get("regime") or {}).get("key"),
        "vix": (market.get("vix") or {}).get("level"),
        "tickers": tickers,
    }


def merge(history: dict[str, Any], snap: dict[str, Any]) -> dict[str, Any]:
    days = [d for d in history["days"] if d["asof"] != snap["asof"]]
    days.append(snap)
    days.sort(key=lambda d: d["asof"])
    return {"version": VERSION, "days": days[-KEEP_DAYS:]}


def compare(history: dict[str, Any], snap: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """每只股票与“上一个交易日快照”的差异，以及短线信号的连续天数。"""
    earlier = [d for d in history["days"] if d["asof"] < snap["asof"]]
    prev = earlier[-1] if earlier else None
    out: dict[str, dict[str, Any]] = {}
    for sym, cur in snap["tickers"].items():
        info: dict[str, Any] = {"prev_asof": prev["asof"] if prev else None, "delta": None, "flip": None}
        before = prev["tickers"].get(sym) if prev else None
        if before:
            info["delta"] = {
                k: (cur[k] - before[k]) if cur.get(k) is not None and before.get(k) is not None else None
                for k in ("d", "s", "l")
            }
            if DIRECTION.get(cur["sk"], 0) != DIRECTION.get(before.get("sk"), 0):
                info["flip"] = f"短线 {before.get('sl', '—')} → {cur['sl']}"
        # 连续天数：从最新往回数，短线方向与今天相同（且非中性）的连续快照数
        direction = DIRECTION.get(cur["sk"], 0)
        streak = 1 if direction != 0 else 0
        if direction != 0:
            for d in reversed(earlier):
                t = d["tickers"].get(sym)
                if t is None or DIRECTION.get(t.get("sk"), 0) != direction:
                    break
                streak += 1
        info["streak"] = streak
        info["streak_label"] = f"短线连续 {streak} 个交易日{'偏多' if direction > 0 else '偏空'}" if streak >= 2 else ""
        out[sym] = info
    return out

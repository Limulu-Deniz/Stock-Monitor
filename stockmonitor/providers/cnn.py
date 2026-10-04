"""CNN 官方“恐惧与贪婪指数”（非官方公开接口，仅作对照；失败时整块忽略）。

接口：https://production.dataviz.cnn.io/index/fearandgreed/graphdata/{YYYY-MM-DD}
需要浏览器式 User-Agent，否则会被拒。返回的 fear_and_greed 含当前分数、评级和历史对比；
另有 7 个分项各自的 score/rating。数据版权属 CNN，页面上会标注来源。
"""
from __future__ import annotations

import math
from datetime import date
from typing import Any

from .http import FetchError, Http

URL = "https://production.dataviz.cnn.io/index/fearandgreed/graphdata/{day}"
REFERER = "https://edition.cnn.com/markets/fear-and-greed"

RATING_ZH = {"extreme fear": "极度恐惧", "fear": "恐惧", "neutral": "中性", "greed": "贪婪", "extreme greed": "极度贪婪"}
COMPONENTS = [
    ("market_momentum_sp500", "市场动量"),
    ("stock_price_strength", "价格强度"),
    ("stock_price_breadth", "市场广度"),
    ("put_call_options", "看跌/看涨期权比"),
    ("market_volatility_vix", "市场波动率"),
    ("junk_bond_demand", "垃圾债需求"),
    ("safe_haven_demand", "避险需求"),
]


def _num(x: Any) -> float | None:
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) else None


def _rating(raw: Any) -> str:
    return RATING_ZH.get(str(raw or "").strip().lower(), "—")


def parse(payload: dict[str, Any]) -> dict[str, Any] | None:
    fg = (payload or {}).get("fear_and_greed") or {}
    score = _num(fg.get("score"))
    if score is None:
        return None
    comps = []
    for key, name in COMPONENTS:
        block = payload.get(key) or {}
        s = _num(block.get("score"))
        if s is not None:
            comps.append({"key": key, "name": name, "score": round(s, 1), "label": _rating(block.get("rating"))})
    return {
        "score": round(score, 1), "label": _rating(fg.get("rating")), "asof": str(fg.get("timestamp") or ""),
        "prev": {"1d": _num(fg.get("previous_close")), "1w": _num(fg.get("previous_1_week")),
                 "1m": _num(fg.get("previous_1_month")), "1y": _num(fg.get("previous_1_year"))},
        "components": comps,
    }


def fetch(http: Http, today: date) -> dict[str, Any]:
    payload = http.get_json(URL.format(day=today.isoformat()),
                            headers={"Referer": REFERER, "Origin": "https://edition.cnn.com", "Accept": "application/json"})
    parsed = parse(payload)
    if parsed is None:
        raise FetchError("CNN 返回的数据里没有 fear_and_greed.score")
    return parsed

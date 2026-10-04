"""Reddit 讨论热度榜（ApeWisdom 免费接口，无需密钥）。

返回的是“被提及次数”的排名（r/wallstreetbets、r/stocks 等），反映散户关注度，
**不代表看多或看空**——热度飙升既可能出现在暴涨时，也可能出现在暴跌时。
"""
from __future__ import annotations

from typing import Any

from .http import FetchError, Http

URL = "https://apewisdom.io/api/v1.0/filter/all-stocks/page/1"


def _int(x: Any) -> int | None:
    try:
        return int(float(x))
    except (TypeError, ValueError):
        return None


def parse(payload: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for r in (payload or {}).get("results") or []:
        ticker = str(r.get("ticker") or "").strip().upper().replace(".", "-")
        rank = _int(r.get("rank"))
        if not ticker or rank is None:
            continue
        out.append({
            "rank": rank, "ticker": ticker, "name": str(r.get("name") or ""),
            "mentions": _int(r.get("mentions")) or 0, "upvotes": _int(r.get("upvotes")) or 0,
            "rank_24h_ago": _int(r.get("rank_24h_ago")), "mentions_24h_ago": _int(r.get("mentions_24h_ago")),
        })
    out.sort(key=lambda x: x["rank"])
    return out


def fetch(http: Http) -> list[dict[str, Any]]:
    rows = parse(http.get_json(URL))
    if not rows:
        raise FetchError("热度榜为空")
    return rows

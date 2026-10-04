"""FRED（美联储圣路易斯分行）经济数据：无需密钥的 CSV 下载接口。

用到的序列：DGS10（10 年期美债收益率）、DGS2、T10Y2Y（10Y-2Y 利差）、
BAMLH0A0HYM2（高收益债信用利差，FRED 目前只提供滚动 3 年）、VIXCLS（VIX 备用源）。
这些数据通常滞后一个交易日。
"""
from __future__ import annotations

from datetime import date, timedelta

from .http import FetchError, Http

URL = "https://fred.stlouisfed.org/graph/fredgraph.csv"
SERIES = ("DGS10", "DGS2", "T10Y2Y", "BAMLH0A0HYM2", "VIXCLS")


def parse_csv(text: str) -> list[tuple[date, float]]:
    """第一列日期、第二列数值；表头、空值（"." 或空串）一律跳过，不依赖表头文字（FRED 改过表头命名）。"""
    rows: list[tuple[date, float]] = []
    for line in text.splitlines():
        parts = line.strip().split(",")
        if len(parts) < 2:
            continue
        try:
            d = date.fromisoformat(parts[0].strip())
            v = float(parts[1].strip())
        except ValueError:
            continue
        rows.append((d, v))
    if not rows:
        raise FetchError("FRED 返回了空序列")
    rows.sort()
    return rows


def fetch_series(http: Http, series_id: str, today: date) -> list[tuple[date, float]]:
    start = today - timedelta(days=365 * 5 + 10)
    resp = http.get(URL, params={"id": series_id, "cosd": start.isoformat()})
    return parse_csv(resp.text)

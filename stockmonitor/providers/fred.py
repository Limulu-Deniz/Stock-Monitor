"""FRED（美联储圣路易斯分行）经济数据。

用到的序列：BAMLH0A0HYM2（高收益债信用利差，FRED 目前只提供滚动 3 年）；DGS10 / DGS2 / T10Y2Y 默认由财政部直连提供，
这里只在财政部取不到时兜底；VIXCLS（VIX）只在 Yahoo 的 ^VIX 缺失时才用。数据通常滞后一个交易日。

两种取法：
  * 设置了环境变量 FRED_API_KEY（免费申请）→ 走官方 API（api.stlouisfed.org）。GitHub 运行器能连上它；
  * 没有 key → 走网页的 CSV 下载接口。本机通常可用，但 FRED 网站在 GitHub 运行器上会超时，所以这里用短超时、少重试，
    失败了由调用方降级，不拖慢整个任务。
"""
from __future__ import annotations

import os
from datetime import date, timedelta
from typing import Any

from .http import FetchError, Http

URL = "https://fred.stlouisfed.org/graph/fredgraph.csv"
API_URL = "https://api.stlouisfed.org/fred/series/observations"
SERIES = ("BAMLH0A0HYM2", "DGS10", "DGS2", "T10Y2Y", "VIXCLS")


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


def parse_api(payload: Any, secret: str = "") -> list[tuple[date, float]]:
    """官方 API 的 JSON：{"observations": [{"date": "2026-10-02", "value": "2.75"}, ...]}，缺失值是 "."。"""
    if not isinstance(payload, dict):
        raise FetchError("FRED API 返回的不是 JSON 对象")
    if payload.get("error_message"):
        msg = str(payload["error_message"])
        raise FetchError("FRED API 报错：" + (msg.replace(secret, "***") if secret else msg)[:160])
    rows: list[tuple[date, float]] = []
    for obs in payload.get("observations") or []:
        try:
            rows.append((date.fromisoformat(str(obs["date"])), float(obs["value"])))
        except (KeyError, TypeError, ValueError):
            continue
    if not rows:
        raise FetchError("FRED 返回了空序列")
    rows.sort()
    return rows


def fetch_series(http: Http, series_id: str, today: date) -> list[tuple[date, float]]:
    start = today - timedelta(days=365 * 5 + 10)
    key = os.environ.get("FRED_API_KEY", "").strip()
    if key:
        payload = http.get_json(API_URL, params={"series_id": series_id, "api_key": key, "file_type": "json",
                                                 "observation_start": start.isoformat()}, timeout=15, retries=1)
        return parse_api(payload, key)
    resp = http.get(URL, params={"id": series_id, "cosd": start.isoformat()}, timeout=12, retries=1)
    return parse_csv(resp.text)

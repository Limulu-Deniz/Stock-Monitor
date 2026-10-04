"""Yahoo Finance 日线（非官方 chart 接口，无需密钥）。

接口：https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?range=5y&interval=1d
返回 chart.result[0] = { meta{...}, timestamp[...], indicators{ quote[0]{open,high,low,close,volume} } }。
这里用“未复权的收盘价”（只含拆股调整，不含分红调整），和看盘软件上的 K 线一致。
这是未公开承诺的接口，可能随时变化：解析器对缺字段/空值都做了容错，出错时抛 FetchError 由调用方降级。
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote

from ..models import Bar, Series
from .http import FetchError, Http

HOSTS = ("query1.finance.yahoo.com", "query2.finance.yahoo.com")
MIN_BARS = 5


def _tz(meta: dict[str, Any]) -> timezone | Any:
    name = meta.get("exchangeTimezoneName")
    if isinstance(name, str):
        try:
            from zoneinfo import ZoneInfo

            return ZoneInfo(name)
        except Exception:  # noqa: BLE001  (没有 tzdata 时退回固定偏移)
            pass
    offset = meta.get("gmtoffset")
    return timezone(timedelta(seconds=int(offset))) if isinstance(offset, (int, float)) else timezone.utc


def _num(x: Any) -> float | None:
    if isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x):
        return float(x)
    return None


def parse_chart(symbol: str, payload: dict[str, Any]) -> Series:
    """把 chart 接口的 JSON 变成 Series。纯函数，便于用样本数据测试。"""
    chart = (payload or {}).get("chart") or {}
    if chart.get("error"):
        err = chart["error"]
        desc = err.get("description") if isinstance(err, dict) else str(err)
        raise FetchError(f"Yahoo 返回错误：{desc}")
    results = chart.get("result") or []
    if not results:
        raise FetchError("Yahoo 没有返回数据")
    res = results[0]
    meta = res.get("meta") or {}
    stamps = res.get("timestamp") or []
    quote_block = ((res.get("indicators") or {}).get("quote") or [{}])[0]
    opens, highs, lows = quote_block.get("open") or [], quote_block.get("high") or [], quote_block.get("low") or []
    closes, vols = quote_block.get("close") or [], quote_block.get("volume") or []
    tz = _tz(meta)

    by_date: dict[date, Bar] = {}
    for i, ts in enumerate(stamps):
        c = _num(closes[i]) if i < len(closes) else None
        if c is None or c <= 0:
            continue
        o = _num(opens[i]) if i < len(opens) else None
        h = _num(highs[i]) if i < len(highs) else None
        lo = _num(lows[i]) if i < len(lows) else None
        v = _num(vols[i]) if i < len(vols) else None
        o = o if o and o > 0 else c
        h = max(h if h and h > 0 else c, o, c)       # 修正偶发的 高<收/开 脏数据
        lo = min(lo if lo and lo > 0 else c, o, c)
        d = datetime.fromtimestamp(ts, tz=timezone.utc).astimezone(tz).date()
        by_date[d] = Bar(d, o, h, lo, c, v or 0.0)  # 同一天出现两根（日线 + 实时）时，保留后一根
    bars = [by_date[d] for d in sorted(by_date)]
    if len(bars) < MIN_BARS:
        raise FetchError(f"有效日线只有 {len(bars)} 根")
    keep = ("currency", "symbol", "exchangeName", "fullExchangeName", "instrumentType", "longName", "shortName",
            "exchangeTimezoneName", "regularMarketPrice", "regularMarketTime", "chartPreviousClose", "previousClose")
    return Series(symbol=symbol, bars=bars, source="yahoo", meta={k: meta[k] for k in keep if k in meta})


def fetch_series(http: Http, symbol: str, range_: str = "5y") -> Series:
    """依次尝试 query1 / query2；限流等可重试错误由 Http 内部退避，404 立即判定代码无效。"""
    last: FetchError | None = None
    for host in HOSTS:
        url = f"https://{host}/v8/finance/chart/{quote(symbol, safe='')}"
        try:
            payload = http.get_json(url, params={"range": range_, "interval": "1d", "includePrePost": "false"})
            return parse_chart(symbol, payload)
        except FetchError as exc:
            last = exc
            if exc.status == 404:
                raise FetchError(f"Yahoo 找不到代码 {symbol}（404）", 404) from exc
    raise FetchError(f"Yahoo 抓取 {symbol} 失败：{last}") from last

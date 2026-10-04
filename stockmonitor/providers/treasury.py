"""美国财政部“日收益率曲线”（Daily Treasury Par Yield Curve Rates）：官方、免密钥的 CSV。

FRED 上的 DGS10 / DGS2 本来就是这份数据；而 FRED 的网站在 GitHub 运行器上经常连不上（实测整站超时），
所以利率直接从财政部取。CSV 表头形如  Date,"1 Mo",...,"2 Yr",...,"10 Yr",...，日期是 MM/DD/YYYY；
2025 年之后新增的期限列（如 "1.5 Month"）在更早的年份是空的，解析时按列名取值，不依赖列的位置。
输出沿用 FRED 的序列代号，下游（利率卡片、情绪指数）不用区分来源：DGS10、DGS2，以及 T10Y2Y = 10Y − 2Y。
"""
from __future__ import annotations

import csv
import io
from datetime import date, datetime

from .http import FetchError, Http

URL = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/"
       "{year}/all?type=daily_treasury_yield_curve&field_tdr_date_value={year}&page&_format=csv")
COLUMNS = {"DGS2": "2 yr", "DGS10": "10 yr"}


def _parse_day(text: str) -> date | None:
    for fmt in ("%m/%d/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text.strip(), fmt).date()
        except ValueError:
            continue
    return None


def _num(text: str | None) -> float | None:
    try:
        v = float((text or "").strip())
    except ValueError:
        return None
    return v if v == v and abs(v) < 100 else None  # 排除 NaN 和离谱的量级


def parse_csv(text: str) -> dict[str, list[tuple[date, float]]]:
    """一年的 CSV → {DGS2: [...], DGS10: [...], T10Y2Y: [...]}（日期升序）。只有表头、没有数据行时返回空列表。"""
    reader = csv.reader(io.StringIO(text.lstrip("﻿")))
    header = next(reader, None)
    if not header:
        raise FetchError("财政部 CSV 是空的")
    names = [h.strip().lower() for h in header]
    if not names or names[0] != "date":
        raise FetchError("财政部 CSV 的第一列不是 Date，格式可能变了")
    idx = {}
    for sid, col in COLUMNS.items():
        if col not in names:
            raise FetchError(f"财政部 CSV 里找不到“{col.upper().replace('YR', 'Yr')}”这一列，格式可能变了")
        idx[sid] = names.index(col)
    out: dict[str, list[tuple[date, float]]] = {"DGS2": [], "DGS10": [], "T10Y2Y": []}
    for row in reader:
        if not row:
            continue
        d = _parse_day(row[0])
        if d is None:
            continue
        vals = {sid: _num(row[i]) if i < len(row) else None for sid, i in idx.items()}
        for sid, v in vals.items():
            if v is not None:
                out[sid].append((d, v))
        if vals["DGS10"] is not None and vals["DGS2"] is not None:
            out["T10Y2Y"].append((d, round(vals["DGS10"] - vals["DGS2"], 2)))
    for pairs in out.values():
        pairs.sort()
    return out


def fetch(http: Http, today: date) -> dict[str, list[tuple[date, float]]]:
    """取今年和去年（年初时今年的数据行还很少，需要去年的补足“5 个/21 个观测前”的对比）。今年那份必须成功。"""
    merged: dict[str, dict[date, float]] = {"DGS2": {}, "DGS10": {}, "T10Y2Y": {}}
    for year in (today.year - 1, today.year):
        try:
            resp = http.get(URL.format(year=year), timeout=15, retries=1)
            parsed = parse_csv(resp.text)
        except FetchError:
            if year == today.year:
                raise
            continue  # 去年那份取不到不影响大局
        for sid, pairs in parsed.items():
            merged[sid].update(dict(pairs))
    out = {sid: sorted(m.items()) for sid, m in merged.items() if m}
    if not out.get("DGS10"):
        raise FetchError("财政部 CSV 里没有 10 年期收益率的数据行")
    return out

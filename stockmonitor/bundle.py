"""把一次抓取的原始数据（DataBundle）存成压缩 JSON / 读回来。

用途：每次定时构建时把“基线数据”（5 年日线、利率、新闻……）随页面一起部署；
实时页面（见 livepage.py）在每次请求时只需要补抓“今天这一根日线”和少量快变化的数据，不必重新下载 5 年历史。
"""
from __future__ import annotations

import gzip
import json
from datetime import date, datetime
from pathlib import Path
from typing import Any

from .models import Bar, DataBundle, Headline, Series

VERSION = 1


def _headline(h: Headline) -> dict[str, Any]:
    return {"t": h.title, "l": h.link, "s": h.source, "p": h.published.isoformat() if h.published else None, "x": h.score}


def to_dict(b: DataBundle) -> dict[str, Any]:
    return {
        "version": VERSION, "demo": b.demo, "fetched_at": b.fetched_at.isoformat() if b.fetched_at else None,
        "series": {k: {"src": s.source, "stale": s.stale, "meta": s.meta,
                       "bars": [[x.d.toordinal(), x.o, x.h, x.l, x.c, x.v] for x in s.bars]} for k, s in b.series.items()},
        "fred": {k: [[d.toordinal(), v] for d, v in pairs] for k, pairs in b.fred.items()},
        "news": {k: [_headline(h) for h in hs] for k, hs in b.news.items()},
        "market_news": [_headline(h) for h in b.market_news],
        "cnn": b.cnn, "buzz": b.buzz, "quality": b.quality,
    }


def from_dict(d: dict[str, Any]) -> DataBundle:
    if d.get("version") != VERSION:
        raise ValueError(f"数据包版本不对：{d.get('version')!r}")

    def headline(x: dict[str, Any]) -> Headline:
        return Headline(x["t"], x["l"], x["s"], datetime.fromisoformat(x["p"]) if x["p"] else None, x["x"])

    return DataBundle(
        series={k: Series(symbol=k, source=v["src"], stale=v["stale"], meta=v["meta"],
                          bars=[Bar(date.fromordinal(r[0]), r[1], r[2], r[3], r[4], r[5]) for r in v["bars"]])
                for k, v in d["series"].items()},
        fred={k: [(date.fromordinal(o), v) for o, v in pairs] for k, pairs in d["fred"].items()},
        news={k: [headline(x) for x in hs] for k, hs in d["news"].items()},
        market_news=[headline(x) for x in d["market_news"]], cnn=d["cnn"], buzz=d["buzz"], quality=list(d["quality"]),
        demo=d["demo"], fetched_at=datetime.fromisoformat(d["fetched_at"]) if d["fetched_at"] else None)


def save(b: DataBundle, path: str | Path) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(p, "wt", encoding="utf-8", compresslevel=6) as fh:
        json.dump(to_dict(b), fh, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def load(path: str | Path) -> DataBundle:
    with gzip.open(Path(path), "rt", encoding="utf-8") as fh:
        return from_dict(json.load(fh))

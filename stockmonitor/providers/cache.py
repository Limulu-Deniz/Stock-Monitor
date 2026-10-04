"""价格缓存：每次抓取成功就落盘；某个代码这次抓失败时，用最近一次成功的数据兜底并标记 stale。

在 GitHub Actions 里用 actions/cache 在两次运行之间保留这个目录，
这样 Yahoo 临时限流时，页面仍然能用“几天前的数据”渲染出来，并明确提示“数据可能不是最新”。
"""
from __future__ import annotations

import gzip
import json
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import quote

from ..models import Bar, Series


class PriceCache:
    def __init__(self, directory: str | Path):
        self.dir = Path(directory)

    def _path(self, symbol: str) -> Path:
        return self.dir / f"{quote(symbol, safe='')}.json.gz"

    def save(self, series: Series, now: datetime | None = None) -> None:
        if not series.bars or series.source == "demo":
            return
        self.dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "symbol": series.symbol,
            "saved": (now or datetime.now(timezone.utc)).isoformat(),
            "meta": {k: v for k, v in series.meta.items() if isinstance(v, (str, int, float, bool, type(None)))},
            "bars": [[b.d.isoformat(), b.o, b.h, b.l, b.c, b.v] for b in series.bars],
        }
        tmp = self._path(series.symbol).with_suffix(".tmp")
        tmp.write_bytes(gzip.compress(json.dumps(payload, separators=(",", ":")).encode()))
        tmp.replace(self._path(series.symbol))

    def load(self, symbol: str) -> Series | None:
        path = self._path(symbol)
        if not path.exists():
            return None
        try:
            payload = json.loads(gzip.decompress(path.read_bytes()))
            bars = [Bar(date.fromisoformat(d), o, h, lo, c, v) for d, o, h, lo, c, v in payload["bars"]]
        except (OSError, ValueError, KeyError, TypeError):
            return None  # 缓存损坏就当没有，下次成功抓取会覆盖
        if not bars:
            return None
        meta = dict(payload.get("meta") or {})
        meta["cached_at"] = payload.get("saved")
        return Series(symbol=symbol, bars=bars, source="cache", stale=True, meta=meta)

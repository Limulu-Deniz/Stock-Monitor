"""核心数据结构：日线、序列、新闻标题、抓取结果包。"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any


@dataclass(frozen=True)
class Bar:
    d: date
    o: float
    h: float
    l: float  # noqa: E741  (沿用 OHLC 的通用写法)
    c: float
    v: float


@dataclass
class Series:
    """某个代码的日线序列（按日期升序）。"""

    symbol: str
    bars: list[Bar]
    source: str = "yahoo"  # yahoo | cache | demo
    stale: bool = False
    meta: dict[str, Any] = field(default_factory=dict)

    def __len__(self) -> int:
        return len(self.bars)

    @property
    def last_date(self) -> date | None:
        return self.bars[-1].d if self.bars else None

    def closes(self) -> list[float]:
        return [b.c for b in self.bars]

    def highs(self) -> list[float]:
        return [b.h for b in self.bars]

    def lows(self) -> list[float]:
        return [b.l for b in self.bars]

    def opens(self) -> list[float]:
        return [b.o for b in self.bars]

    def volumes(self) -> list[float]:
        return [b.v for b in self.bars]

    def dates(self) -> list[date]:
        return [b.d for b in self.bars]


@dataclass(frozen=True)
class Headline:
    title: str
    link: str
    source: str
    published: datetime | None
    score: float = 0.0  # -1..+1，情绪词典打分


@dataclass
class DataBundle:
    """一次运行抓到的全部原始数据。live 与 demo 两种来源产出同样的结构。"""

    series: dict[str, Series] = field(default_factory=dict)
    fred: dict[str, list[tuple[date, float]]] = field(default_factory=dict)
    news: dict[str, list[Headline]] = field(default_factory=dict)  # 代码 → 标题
    market_news: list[Headline] = field(default_factory=list)
    cnn: dict[str, Any] | None = None
    buzz: list[dict[str, Any]] = field(default_factory=list)
    quality: list[str] = field(default_factory=list)  # 抓取/降级过程中的提示
    demo: bool = False
    fetched_at: datetime | None = None

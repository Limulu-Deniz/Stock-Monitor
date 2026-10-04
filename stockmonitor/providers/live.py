"""真实数据编排：把各数据源串起来，产出 DataBundle。

失败策略（原则：能降级就降级，但绝不假装成功）
  * 某只股票 Yahoo 抓取失败 → 用缓存兜底并标记 stale，并在“数据质量”里写明是几天前的数据；没有缓存才跳过；
  * 基准指数（SPY）或全部自选股都拿不到 → 直接抛错（此时生成页面没有意义，让 Actions 变红提醒你）；
  * FRED / 新闻 / CNN / Reddit 热度都是“锦上添花”，失败只在数据质量里记一笔；
  * 有整体时间预算，超时后剩下的品种只走缓存，避免被限流拖死整个任务。
"""
from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from ..config import Config
from ..marketcal import eastern_date
from ..models import DataBundle, Headline, Series
from . import buzz as buzz_mod
from . import cnn as cnn_mod
from . import fred as fred_mod
from . import news as news_mod
from . import yahoo as yahoo_mod
from .cache import PriceCache
from .http import FetchError, Http

log = logging.getLogger("stockmonitor.live")

MARKET_NEWS_QUERIES = ["stock market", "Federal Reserve interest rates", "S&P 500 Nasdaq Wall Street"]
MAX_QUALITY_LINES = 10

# 这些接口都是非官方的，格式随时可能变。解析器出了“意料之外”的错（缺字段、类型不对……）时，
# 和网络失败一样处理：降级并如实记录，而不是让一个数据源的意外拖垮整页。
SOURCE_ERRORS = (FetchError, ValueError, KeyError, TypeError, AttributeError, IndexError, OverflowError)


def _why(exc: Exception) -> str:
    return str(exc) if isinstance(exc, FetchError) else f"返回了意料之外的数据格式（{type(exc).__name__}：{exc}）"


@dataclass
class Fetchers:
    """可替换的抓取函数，测试里注入假实现。"""

    series: Callable[[Http, str, str], Series] = yahoo_mod.fetch_series
    fred: Callable[[Http, str, date], list[tuple[date, float]]] = fred_mod.fetch_series
    yahoo_news: Callable[[Http, str], list[Headline]] = news_mod.fetch_yahoo
    google_news: Callable[[Http, str], list[Headline]] = news_mod.fetch_google
    cnn: Callable[[Http, date], dict[str, Any]] = cnn_mod.fetch
    buzz: Callable[[Http], list[dict[str, Any]]] = buzz_mod.fetch


@dataclass
class _Notes:
    lines: list[str] = field(default_factory=list)

    def add(self, text: str) -> None:
        log.warning(text)
        self.lines.append(text)

    def capped(self) -> list[str]:
        if len(self.lines) <= MAX_QUALITY_LINES:
            return list(self.lines)
        return self.lines[:MAX_QUALITY_LINES] + [f"……另有 {len(self.lines) - MAX_QUALITY_LINES} 条提示，见运行日志"]


def priority_order(cfg: Config) -> list[str]:
    """抓取顺序：基准与 VIX 最先（缺了就没法做情绪），然后自选股，最后是其他品种。"""
    first = [cfg.benchmark, "^VIX"]
    watch = [i.symbol for i in cfg.watchlist]
    seen: dict[str, None] = {}
    for sym in [*first, *watch, *cfg.all_symbols()]:
        seen.setdefault(sym, None)
    return list(seen)


def fetch_all(
    cfg: Config,
    *,
    http: Http,
    cache: PriceCache,
    now: datetime,
    fetchers: Fetchers | None = None,
    budget_s: float = 900.0,
    clock: Callable[[], float] = time.monotonic,
) -> DataBundle:
    f = fetchers or Fetchers()
    notes = _Notes()
    today = eastern_date(now)
    bundle = DataBundle(fetched_at=now)
    deadline = clock() + budget_s

    # ---- 日线
    for sym in priority_order(cfg):
        try:
            if clock() > deadline:
                raise FetchError("超出整体时间预算")
            s = f.series(http, sym, cfg.price_range)
            cache.save(s, now)
            bundle.series[sym] = s
            log.info("%s：%d 根日线（截至 %s）", sym, len(s.bars), s.last_date)
        except SOURCE_ERRORS as exc:
            cached = cache.load(sym)
            if cached is not None and cached.last_date is not None:
                bundle.series[sym] = cached
                age = (today - cached.last_date).days
                notes.add(f"{sym}：{_why(exc)}；改用缓存数据（最后一根日线是 {age} 天前）")
            else:
                notes.add(f"{sym}：{_why(exc)}，且没有缓存，已跳过")

    if cfg.benchmark not in bundle.series:
        raise FetchError(f"无法获取基准 {cfg.benchmark} 的行情（也没有缓存），无法生成页面。\n" + "\n".join(notes.lines[:5]))
    if not any(i.symbol in bundle.series for i in cfg.watchlist):
        raise FetchError("自选股一只都没有拿到数据（也没有缓存），无法生成页面。\n" + "\n".join(notes.lines[:5]))

    # ---- FRED
    for sid in fred_mod.SERIES:
        if clock() > deadline:
            break
        try:
            bundle.fred[sid] = f.fred(http, sid, today)
        except SOURCE_ERRORS as exc:
            notes.add(f"FRED {sid}：{_why(exc)}")

    # ---- 新闻
    if cfg.news and clock() <= deadline:
        failures = 0
        for inst in cfg.watchlist:
            if clock() > deadline:
                break
            got: list[Headline] = []
            try:
                got = f.yahoo_news(http, inst.symbol)
            except SOURCE_ERRORS:
                got = []
            if not got:
                try:
                    got = f.google_news(http, news_mod.google_query_for(inst.symbol, inst.query))
                except SOURCE_ERRORS:
                    failures += 1
            bundle.news[inst.symbol] = news_mod.select(got, now, limit=8)
        if failures:
            notes.add(f"新闻：{failures} 只股票的标题两个来源都没抓到")
        market: list[Headline] = []
        for q in MARKET_NEWS_QUERIES:
            try:
                market += f.google_news(http, q)
            except SOURCE_ERRORS as exc:
                notes.add(f"大盘新闻“{q}”：{_why(exc)}")
        bundle.market_news = news_mod.select(market, now, limit=12)

    # ---- CNN 官方指数 / Reddit 热度
    if cfg.cnn_fear_greed and clock() <= deadline:
        try:
            bundle.cnn = f.cnn(http, today)
        except SOURCE_ERRORS as exc:
            notes.add(f"CNN 恐惧贪婪指数：{_why(exc)}（不影响自算指数）")
    if cfg.reddit_buzz and clock() <= deadline:
        try:
            bundle.buzz = f.buzz(http)
        except SOURCE_ERRORS as exc:
            notes.add(f"Reddit 热度榜：{_why(exc)}")

    bundle.quality = notes.capped()
    return bundle

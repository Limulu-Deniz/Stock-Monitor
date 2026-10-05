"""实时页面：每次请求时，在“基线数据包”上补抓最新数据，重新做完整分析并渲染整页。

基线（构建时随部署带上）：5 年日线、利率、新闻、CNN、Reddit。每次请求补抓：
  * 今天这根日线（1 分钟线拼成）——评分、指标、事件、恐惧与贪婪、市场环境都会基于它重新计算；
  * 新闻标题（5 分钟缓存）、CNN / Reddit（5 分钟缓存）、财政部收益率（1 小时缓存）。
任何一项抓不到都沿用基线里的旧值并在“数据质量提示”里写明；整体失败时调用方应退回静态快照。
所有抓取并发进行，并带进程内缓存：同一个函数实例里重复请求不会重复打上游。
"""
from __future__ import annotations

import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import bundle as bundle_mod
from . import history as hist_mod
from . import learning, marketcal, render
from . import report as report_mod
from .config import Config, load_config
from .models import Bar, DataBundle, Headline, Series
from .providers import buzz as buzz_mod
from .providers import cnn as cnn_mod
from .providers import news as news_mod
from .providers import treasury as treasury_mod
from .providers import yahoo as yahoo_mod
from .providers.http import FetchError, Http

TTL_QUOTES, TTL_NEWS, TTL_SENTIMENT, TTL_RATES = 12.0, 300.0, 300.0, 3600.0
WORKERS = 16


@dataclass
class Fetchers:
    today_bar: Callable[[Http, str], Bar | None] = yahoo_mod.fetch_today
    yahoo_news: Callable[[Http, str], list[Headline]] = news_mod.fetch_yahoo
    google_news: Callable[[Http, str], list[Headline]] = news_mod.fetch_google
    cnn: Callable[[Http, Any], dict[str, Any]] = cnn_mod.fetch
    buzz: Callable[[Http], list[dict[str, Any]]] = buzz_mod.fetch
    treasury: Callable[[Http, Any], dict[str, list[tuple[Any, float]]]] = treasury_mod.fetch


class TTLCache:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock, self._data = clock, {}

    def get(self, key: str, ttl: float, produce: Callable[[], Any]) -> Any:
        hit = self._data.get(key)
        now = self._clock()
        if hit is not None and now - hit[0] < ttl:
            return hit[1]
        value = produce()
        self._data[key] = (now, value)
        return value


def merge_today(series: Series, bar: Bar | None) -> Series:
    """把今天这根日线并进基线：同一天覆盖，更新的一天追加，比基线更旧的丢弃。"""
    if bar is None or not series.bars:
        return series
    last = series.bars[-1]
    if bar.d < last.d:
        return series
    bars = series.bars[:-1] + [bar] if bar.d == last.d else series.bars + [bar]
    return replace(series, bars=bars, source="yahoo-live", stale=False)


def _safe(fn: Callable[[], Any], notes: list[str], label: str, fallback: Any) -> Any:
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001  任何数据源的意外都降级，不拖垮整页
        notes.append(f"{label}：{exc if isinstance(exc, FetchError) else type(exc).__name__ + '：' + str(exc)}，沿用上一次构建的数据")
        return fallback


def build_live_bundle(base: DataBundle, cfg: Config, now: datetime, http: Http, cache: TTLCache,
                      f: Fetchers | None = None) -> DataBundle:
    f = f or Fetchers()
    notes: list[str] = []
    today = marketcal.eastern_date(now)

    # ---- 今天这根日线（并发）
    def one(sym: str) -> tuple[str, Bar | None, str]:
        try:
            return sym, cache.get(f"bar:{sym}", TTL_QUOTES, lambda: f.today_bar(http, sym)), ""
        except Exception as exc:  # noqa: BLE001
            return sym, None, str(exc)
    series: dict[str, Series] = {}
    failed = []
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for sym, bar, err in pool.map(one, list(base.series)):
            series[sym] = merge_today(base.series[sym], bar)
            if err:
                failed.append(sym)
    if failed:
        notes.append(f"实时行情：{len(failed)} 个代码这次没取到（{', '.join(failed[:6])}{'…' if len(failed) > 6 else ''}），沿用最近一次的日线")
    if len(failed) == len(base.series):
        raise FetchError("所有代码的实时行情都没取到")

    # ---- 新闻（并发，5 分钟缓存）
    def news_for(inst_symbol: str, query: str) -> list[Headline]:
        def produce() -> list[Headline]:
            got: list[Headline] = []
            try:
                got = f.yahoo_news(http, inst_symbol)
            except Exception:  # noqa: BLE001
                got = []
            if not got:
                got = f.google_news(http, news_mod.google_query_for(inst_symbol, query))
            return news_mod.select(got, now, limit=8)
        return cache.get(f"news:{inst_symbol}", TTL_NEWS, produce)

    news = dict(base.news)
    if cfg.news:
        def one_news(inst) -> tuple[str, list[Headline] | None]:
            try:
                return inst.symbol, news_for(inst.symbol, inst.query)
            except Exception:  # noqa: BLE001
                return inst.symbol, None
        bad = 0
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            for sym, got in pool.map(one_news, cfg.watchlist):
                if got is None:
                    bad += 1
                else:
                    news[sym] = got
        if bad:
            notes.append(f"新闻：{bad} 只股票这次没取到标题，沿用上一次构建的")

        def market_news() -> list[Headline]:
            out: list[Headline] = []
            for q in ("stock market", "Federal Reserve interest rates", "S&P 500 Nasdaq Wall Street"):
                out += f.google_news(http, q)
            return news_mod.select(out, now, limit=12)
        market = _safe(lambda: cache.get("news:market", TTL_NEWS, market_news), notes, "大盘新闻", base.market_news)
    else:
        market = base.market_news

    # ---- 情绪与利率
    cnn = _safe(lambda: cache.get("cnn", TTL_SENTIMENT, lambda: f.cnn(http, today)), notes, "CNN 恐惧与贪婪", base.cnn) if cfg.cnn_fear_greed else base.cnn
    buzz = _safe(lambda: cache.get("buzz", TTL_SENTIMENT, lambda: f.buzz(http)), notes, "Reddit 热度榜", base.buzz) if cfg.reddit_buzz else base.buzz
    fred = dict(base.fred)
    fred.update(_safe(lambda: cache.get("treasury", TTL_RATES, lambda: f.treasury(http, today)), notes, "财政部收益率曲线", {}))

    return replace(base, series=series, news=news, market_news=market, cnn=cnn, buzz=buzz, fred=fred, demo=False,
                   fetched_at=now, quality=[q for q in base.quality if not q.startswith("FRED")] + notes)


# ---------------------------------------------------------------- 入口

_STATE: dict[str, Any] = {}


def _load(root: Path) -> dict[str, Any]:
    if _STATE.get("root") != str(root):
        _STATE.clear()
        _STATE.update(root=str(root), cfg=load_config(root / "config.toml"), catalog=learning.load_catalog(root / "content"),
                      base=bundle_mod.load(root / "_live" / "bundle.json.gz"), history=hist_mod.load(root / "data" / "history.json"),
                      cache=TTLCache(), http=Http(timeout=8.0, retries=0, min_interval=0.0))
    return _STATE


def render_live(root: str | Path, now: datetime | None = None, fetchers: Fetchers | None = None) -> str:
    st = _load(Path(root))
    now = now or datetime.now(timezone.utc)
    bundle = build_live_bundle(st["base"], st["cfg"], now, st["http"], st["cache"], fetchers)
    rep = report_mod.build_report(st["cfg"], bundle, st["catalog"], st["history"], now)
    rep["meta"]["live"] = True
    return render.render_html(report_mod.strip_private(rep))


def read_snapshot(root: str | Path) -> str | None:
    p = Path(root) / "_live" / "snapshot.html"
    return p.read_text(encoding="utf-8") if p.exists() else None

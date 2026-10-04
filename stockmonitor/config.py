"""配置加载：config.toml → Config（带默认值与校验）。

用户只需要编辑 config.toml 里的自选股；市场总览所用的指数、板块、宏观品种
都有内置默认值，需要时可在 [market] 里覆盖。
"""
from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

STYLES = ("day", "swing", "long")
PRICE_COLOR_SCHEMES = ("us", "cn", "cb")
_SYMBOL_RE = re.compile(r"^[A-Za-z0-9.^=\-]{1,15}$")
MAX_WATCHLIST = 80


class ConfigError(ValueError):
    """配置有误；消息面向最终用户，直接说明改哪里。"""


@dataclass(frozen=True)
class Instrument:
    symbol: str
    name: str = ""
    group: str = ""
    query: str = ""  # 新闻搜索词；留空则用 “代码 stock”
    style: str = ""  # 主要关注风格 day/swing/long，可留空

    @property
    def label(self) -> str:
        return self.name or self.symbol


@dataclass(frozen=True)
class Config:
    title: str
    styles: tuple[str, ...]
    watchlist: tuple[Instrument, ...]
    benchmark: str
    indices: tuple[Instrument, ...]
    futures: tuple[Instrument, ...]
    macro: tuple[Instrument, ...]
    sectors: tuple[Instrument, ...]
    credit: tuple[Instrument, ...]
    breadth_extra: tuple[str, ...]
    news: bool
    cnn_fear_greed: bool
    reddit_buzz: bool
    price_colors: str
    price_range: str

    def universe(self) -> list[str]:
        """市场广度/强度的统计样本：自选股 + 行业 ETF + 额外大盘股（去重、保持顺序）。"""
        seen: dict[str, None] = {}
        for inst in (*self.watchlist, *self.sectors):
            seen.setdefault(inst.symbol, None)
        for sym in self.breadth_extra:
            seen.setdefault(sym, None)
        return list(seen)

    def all_symbols(self) -> list[str]:
        """需要抓取日线的全部代码（去重、保持顺序）。"""
        seen: dict[str, None] = {}
        groups: list[tuple[Any, ...]] = [
            self.indices, self.futures, self.macro, self.sectors, self.credit, self.watchlist,
        ]
        for group in groups:
            for inst in group:
                seen.setdefault(inst.symbol, None)
        seen.setdefault(self.benchmark, None)
        for sym in self.breadth_extra:
            seen.setdefault(sym, None)
        return list(seen)


def _inst(sym: str, name: str = "", group: str = "") -> dict[str, str]:
    return {"symbol": sym, "name": name, "group": group}


DEFAULT_MARKET: dict[str, Any] = {
    "benchmark": "SPY",
    "indices": [
        _inst("^GSPC", "标普500"), _inst("^IXIC", "纳斯达克综指"), _inst("^DJI", "道琼斯"),
        _inst("^RUT", "罗素2000"), _inst("^VIX", "VIX 恐慌指数"), _inst("^VIX3M", "VIX 3个月"),
        _inst("SPY", "SPY"), _inst("QQQ", "QQQ"), _inst("IWM", "IWM"),
    ],
    "futures": [
        _inst("ES=F", "标普期货"), _inst("NQ=F", "纳指期货"),
        _inst("YM=F", "道指期货"), _inst("RTY=F", "罗素期货"),
    ],
    "macro": [
        _inst("^TNX", "10年美债收益率"), _inst("DX-Y.NYB", "美元指数"),
        _inst("GC=F", "黄金"), _inst("CL=F", "原油"), _inst("BTC-USD", "比特币"),
    ],
    "sectors": [
        _inst("XLK", "科技"), _inst("XLF", "金融"), _inst("XLE", "能源"), _inst("XLV", "医疗保健"),
        _inst("XLY", "可选消费"), _inst("XLP", "必需消费"), _inst("XLI", "工业"),
        _inst("XLU", "公用事业"), _inst("XLB", "材料"), _inst("XLRE", "房地产"),
        _inst("XLC", "通信服务"),
    ],
    "credit": [
        _inst("TLT", "20年+美债"), _inst("IEF", "7-10年美债"), _inst("HYG", "高收益债"),
        _inst("LQD", "投资级债"), _inst("RSP", "标普等权"),
    ],
    # 额外的大盘股样本，只用于市场广度/强度统计，不会出现在自选股表里
    "breadth_extra": [
        "ORCL", "CRM", "ADBE", "CSCO", "INTC", "QCOM", "TXN", "IBM", "BAC", "WFC", "GS", "MS",
        "PG", "KO", "PEP", "MRK", "PFE", "ABBV", "TMO", "UNH", "HD", "LOW", "MCD", "NKE", "DIS",
        "CAT", "DE", "BA", "GE", "HON",
    ],
}


def _parse_instruments(raw: Any, where: str, *, allow_empty: bool = False) -> tuple[Instrument, ...]:
    if raw is None:
        raw = []
    if not isinstance(raw, list):
        raise ConfigError(f"{where} 必须是列表，例如 [{{ symbol = \"AAPL\", name = \"苹果\" }}]")
    out: list[Instrument] = []
    seen: set[str] = set()
    for i, item in enumerate(raw, 1):
        if isinstance(item, str):
            item = {"symbol": item}
        if not isinstance(item, dict) or "symbol" not in item:
            raise ConfigError(f"{where} 第 {i} 项缺少 symbol 字段")
        symbol = str(item["symbol"]).strip().upper()
        if not _SYMBOL_RE.match(symbol):
            raise ConfigError(f"{where} 第 {i} 项的代码 {symbol!r} 不合法（只允许字母数字和 . ^ = -）")
        if symbol in seen:
            continue
        seen.add(symbol)
        style = str(item.get("style", "")).strip().lower()
        if style and style not in STYLES:
            raise ConfigError(f"{where} 里 {symbol} 的 style={style!r} 不合法，可选 {', '.join(STYLES)}")
        out.append(
            Instrument(
                symbol=symbol,
                name=str(item.get("name", "")).strip(),
                group=str(item.get("group", "")).strip(),
                query=str(item.get("query", "")).strip(),
                style=style,
            )
        )
    if not out and not allow_empty:
        raise ConfigError(f"{where} 不能为空")
    return tuple(out)


def _symbols(raw: Any, where: str) -> tuple[str, ...]:
    if not isinstance(raw, list):
        raise ConfigError(f"{where} 必须是代码列表")
    out: list[str] = []
    for item in raw:
        symbol = str(item).strip().upper()
        if not _SYMBOL_RE.match(symbol):
            raise ConfigError(f"{where} 里的代码 {symbol!r} 不合法")
        if symbol not in out:
            out.append(symbol)
    return tuple(out)


def parse_config(data: dict[str, Any]) -> Config:
    general = data.get("general", {}) or {}
    sources = data.get("sources", {}) or {}
    display = data.get("display", {}) or {}
    market_raw = {**DEFAULT_MARKET, **(data.get("market", {}) or {})}

    styles = tuple(str(s).lower() for s in general.get("styles", list(STYLES)))
    bad = [s for s in styles if s not in STYLES]
    if bad:
        raise ConfigError(f"[general] styles 里有不认识的风格 {bad}，可选 {', '.join(STYLES)}")
    if not styles:
        styles = STYLES

    if "watchlist" not in data:
        # TOML 的坑：写在 [某个表头] 之后的键属于那张表。常见错误是把 watchlist 放到了 [general] 等下面
        for table, content in data.items():
            if isinstance(content, dict) and "watchlist" in content:
                raise ConfigError(
                    f"watchlist 被写进了 [{table}] 里。它必须放在文件最前面、第一个 [表头] 之前，"
                    f"请把整段 watchlist = [ ... ] 挪到 [{table}] 的上方。"
                )
    watchlist = _parse_instruments(data.get("watchlist"), "watchlist")
    if len(watchlist) > MAX_WATCHLIST:
        raise ConfigError(f"自选股最多 {MAX_WATCHLIST} 只（当前 {len(watchlist)}），以免被数据源限流")

    price_colors = str(display.get("price_colors", "us")).lower()
    if price_colors not in PRICE_COLOR_SCHEMES:
        raise ConfigError(f"[display] price_colors 只能是 {', '.join(PRICE_COLOR_SCHEMES)}")

    benchmark = str(market_raw["benchmark"]).strip().upper()
    if not _SYMBOL_RE.match(benchmark):
        raise ConfigError(f"[market] benchmark {benchmark!r} 不合法")

    return Config(
        title=str(general.get("title", "我的美股监控台")),
        styles=styles,
        watchlist=watchlist,
        benchmark=benchmark,
        indices=_parse_instruments(market_raw["indices"], "[market] indices"),
        futures=_parse_instruments(market_raw["futures"], "[market] futures", allow_empty=True),
        macro=_parse_instruments(market_raw["macro"], "[market] macro", allow_empty=True),
        sectors=_parse_instruments(market_raw["sectors"], "[market] sectors"),
        credit=_parse_instruments(market_raw["credit"], "[market] credit", allow_empty=True),
        breadth_extra=_symbols(market_raw["breadth_extra"], "[market] breadth_extra"),
        news=bool(sources.get("news", True)),
        cnn_fear_greed=bool(sources.get("cnn_fear_greed", True)),
        reddit_buzz=bool(sources.get("reddit_buzz", True)),
        price_colors=price_colors,
        price_range=str(general.get("history_range", "5y")),
    )


def load_config(path: str | Path = "config.toml") -> Config:
    p = Path(path)
    if not p.exists():
        raise ConfigError(f"找不到配置文件 {p}")
    try:
        data = tomllib.loads(p.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{p} 语法错误：{exc}") from exc
    return parse_config(data)

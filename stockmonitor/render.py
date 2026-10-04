"""把报告渲染成静态站点：index.html（单文件，样式与脚本内联）、report.json、digest.md。"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from markupsafe import Markup

from . import charts, digest, learning
from . import report as report_mod

PKG = Path(__file__).resolve().parent

# 深色令牌：同一套色相换成适合深色背景的亮度台阶（不是自动反色）。构建时同时填进“跟随系统”和“手动深色”两处
DARK_TOKENS = """
  color-scheme: dark;
  --bg:#0d0d0d; --surface:#1a1a19; --surface-2:#242422; --ink:#ffffff; --ink-2:#c3c2b7; --muted:#898781;
  --grid:#2c2c2a; --axis:#383835; --border:rgba(255,255,255,.10); --focus:#3987e5;
  --s1:#3987e5; --s2:#d95926; --s3:#199e70; --s4:#c98500; --s5:#d55181; --s7:#9085e9; --s8:#e66767;
  --good-text:#0ca30c; --crit-text:#e66767; --blue-text:#6da7ec;
  --z1:#3987e5; --z2:#385f8d; --z3:#4a4a46; --z4:#8f4f4e; --z5:#e66767;
  --shadow:none;
"""

# 评分理由/事件的标签 → 词典里对应的概念 id（用来给 ⓘ 按钮挂链接）
TAG_CONCEPT = {
    "moving-average": "ema", "trend": "mean-vs-trend", "rsi": "rsi", "macd": "macd", "bollinger": "bollinger",
    "atr": "atr", "adx": "adx", "volume": "rvol", "breakout": "breakout", "gap": "gap", "pivot": "pivot",
    "candlestick": "candles", "momentum": "mom121", "relative-strength": "rs", "stage": "stage",
    "trend-template": "trend-template", "volatility": "squeeze", "mean-reversion": "mean-vs-trend",
    "position-sizing": "position-sizing", "risk": "drawdown", "psychology": "r-multiple", "vix": "vix",
    "fear-greed": "fear-greed", "breadth": "breadth", "macro": "fomc", "credit": "credit-spread", "options": "opex",
}
STYLE_TRACK = {"day": "day", "swing": "swing", "long": "long"}


def build_css() -> str:
    css = (PKG / "assets" / "style.css").read_text(encoding="utf-8")
    dark = (
        "@media (prefers-color-scheme: dark) {\n  :root:where(:not([data-theme=\"light\"])) {" + DARK_TOKENS + "}\n}\n"
        ":root[data-theme=\"dark\"] {" + DARK_TOKENS + "}\n"
    )
    return css.replace("/*@DARK@*/", dark)


def _sid(symbol: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", symbol)


def _score0(x: float | None) -> str:
    return "—" if x is None else str(int(x + 0.5 if x >= 0 else x - 0.5))


def make_env() -> Environment:
    env = Environment(loader=FileSystemLoader(PKG / "templates"), autoescape=True, undefined=StrictUndefined,
                      trim_blocks=True, lstrip_blocks=True)
    env.filters.update({
        "pct": charts.fmt_pct, "price": charts.fmt_price, "signed": charts.fmt_signed, "arrow": charts.arrow,
        "dirc": charts.direction_class, "compact": charts.compact, "sid": _sid, "score0": _score0,
        "spark": lambda v, w=96, h=28, neutral=False: Markup(charts.sparkline(v, w=w, h=h, neutral=neutral)),
        "meter": lambda s, label="": Markup(charts.meter(s, label)),
        "fg_chart": _fg_chart,
        "ladder": _ladder,
    })
    env.globals.update({"tag_concept": TAG_CONCEPT, "tag_names": learning.TAGS})
    return env


def _fg_chart(fg: dict[str, Any]) -> Markup:
    """宽屏、窄屏各出一版，由 CSS 二选一（窄屏用小画布，文字才不会被缩得看不清）。"""
    h = fg["history"]
    kw = {"title": "恐惧与贪婪指数近一年走势", "unit": "", "zones": True}
    return Markup(charts.line_chart(h["dates"], h["score"], **kw) + charts.line_chart(h["dates"], h["score"], compact=True, **kw))


def _ladder(item: dict[str, Any]) -> list[dict[str, Any]]:
    lv = item["levels"]
    levels = dict(lv["pivot"])
    levels.update({k: lv.get(k) for k in ("pdh", "pdl", "hi20", "lo20", "hi52", "lo52")})
    price = item["price"]["close"]
    return charts.level_ladder(price, levels, 2 if price >= 10 else 3)


def default_track(styles: list[str]) -> str:
    for s in styles:
        if s in STYLE_TRACK:
            return STYLE_TRACK[s]
    return "foundations"


def render_html(report: dict[str, Any]) -> str:
    env = make_env()
    ctx = {
        "meta": report["meta"], "market": report["market"], "sent": report["sentiment"], "watch": report["watchlist"],
        "groups": report["groups"], "sig": report["signals"], "lrn": report["learning"], "cal": report["calendar"],
        "changes": report["changes"], "css": build_css(), "js": (PKG / "assets" / "app.js").read_text(encoding="utf-8"),
        "app_data": {**report["calendar"]["payload"], "defaultTrack": default_track(report["meta"]["styles"])},
    }
    return env.get_template("index.html.j2").render(**ctx)


def write_site(report: dict[str, Any], out_dir: str | Path) -> dict[str, Path]:
    clean = report_mod.strip_private(report)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths = {
        "index": out / "index.html", "report": out / "report.json", "digest": out / "digest.md", "nojekyll": out / ".nojekyll",
    }
    paths["index"].write_text(render_html(clean), encoding="utf-8")
    paths["report"].write_text(json.dumps(clean, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    paths["digest"].write_text(digest.render_digest(clean), encoding="utf-8")
    paths["nojekyll"].write_text("", encoding="utf-8")
    return paths

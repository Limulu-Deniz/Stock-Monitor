"""服务端生成的 SVG 小图表与格式化工具。

图表规范（来自 dataviz 方法）：线 2px 圆头；终点圆点带 2px 表面色描边；网格与坐标轴用 1px 实线发丝；
只给终点做直接标注，其余数值由悬停提示与表格视图承载；颜色一律走 CSS 令牌（深浅色自动切换），这里不写死十六进制。
所有输出里的动态文本都经过转义，数值都限定为有限浮点数。
"""
from __future__ import annotations

import json
import math
from collections.abc import Sequence
from datetime import date
from html import escape
from typing import Any

from .sentiment import FG_ZONES


def _f(x: float) -> str:
    s = f"{x:.1f}"
    return s[:-2] if s.endswith(".0") else s


def _finite(values: Sequence[float | None]) -> list[float]:
    return [v for v in values if v is not None and math.isfinite(v)]


# ---------------------------------------------------------------- 格式化

def fmt_price(x: float | None, nd: int = 2) -> str:
    return "—" if x is None else f"{x:,.{nd}f}"


def fmt_pct(x: float | None, nd: int = 2, sign: bool = True) -> str:
    """小数 → 百分比文本：0.0123 → +1.23%。"""
    if x is None or not math.isfinite(x):
        return "—"
    return f"{x * 100:+.{nd}f}%" if sign else f"{x * 100:.{nd}f}%"


def fmt_signed(x: float | None, nd: int = 2) -> str:
    return "—" if x is None else f"{x:+,.{nd}f}"


def arrow(x: float | None) -> str:
    """涨跌符号：颜色之外的第二通道（色盲友好）。"""
    if x is None or x == 0:
        return "•"
    return "▲" if x > 0 else "▼"


def direction_class(x: float | None) -> str:
    return "flat" if x is None or x == 0 else ("up" if x > 0 else "down")


def compact(x: float | None) -> str:
    if x is None:
        return "—"
    n = abs(x)
    for unit, div in (("B", 1e9), ("M", 1e6), ("K", 1e3)):
        if n >= div:
            return f"{x / div:.1f}{unit}"
    return f"{x:.0f}"


# ---------------------------------------------------------------- 迷你走势

def sparkline(values: Sequence[float | None], *, w: int = 96, h: int = 28, pad: int = 3, tail: int = 8,
              neutral: bool = False) -> str:
    """整体用弱化色，最近 tail 根用强调色标出，终点带圆点；强调色随最新一天的涨跌方向。

    neutral=True 用于“涨跌没有好坏之分”的序列（比如 VIX：下降不等于利好个股），统一用中性色。
    """
    pts = _finite(values)
    if len(pts) < 2:
        return f'<svg class="spark" viewBox="0 0 {w} {h}" aria-hidden="true"></svg>'
    lo, hi = min(pts), max(pts)
    span = (hi - lo) or 1.0
    n = len(pts)
    coords = [(pad + i * (w - 2 * pad) / (n - 1), h - pad - (v - lo) / span * (h - 2 * pad)) for i, v in enumerate(pts)]
    k = min(tail, n - 1)
    base = "M" + " L".join(f"{_f(x)},{_f(y)}" for x, y in coords)
    tail_d = "M" + " L".join(f"{_f(x)},{_f(y)}" for x, y in coords[n - 1 - k:])
    # 强调色与卡片上的“当日涨跌”保持一致（最后一个点 vs 前一个点），避免红点配绿字
    cls = "flat" if neutral else ("up" if pts[-1] > pts[-2] else ("down" if pts[-1] < pts[-2] else "flat"))
    ex, ey = coords[-1]
    return (
        f'<svg class="spark" viewBox="0 0 {w} {h}" preserveAspectRatio="none" aria-hidden="true">'
        f'<path class="base" d="{base}"/><path class="tail {cls}" d="{tail_d}"/>'
        f'<circle class="end {cls}" cx="{_f(ex)}" cy="{_f(ey)}" r="2.6"/></svg>'
    )


# ---------------------------------------------------------------- 恐惧贪婪：仪表条

def meter(score: float | None, label: str = "") -> str:
    """5 档分区条 + 指针。分区之间留 2px 表面色缝隙；区名放在条下方，颜色之外有文字。"""
    W, H, bar_y, bar_h = 300, 44, 12, 12
    segs = []
    for i, (lo, hi, name, _key) in enumerate(FG_ZONES):
        x0, x1 = lo / 100 * W, min(hi, 100) / 100 * W
        segs.append(f'<rect class="mz mz{i + 1}" x="{_f(x0 + (1 if i else 0))}" y="{bar_y}" width="{_f(x1 - x0 - (1 if i else 0) - (1 if i < 4 else 0))}" '
                    f'height="{bar_h}" rx="2"/>')
        segs.append(f'<text class="mzl" x="{_f((x0 + x1) / 2)}" y="{H - 4}" text-anchor="middle">{escape(name)}</text>')
    marker = ""
    aria = "恐惧与贪婪指数不可用"
    if score is not None and math.isfinite(score):
        s = max(0.0, min(100.0, score))
        x = s / 100 * W
        marker = (f'<path class="mk" d="M{_f(x - 5)},1 L{_f(x + 5)},1 L{_f(x)},9 Z"/>'
                  f'<circle class="mdot" cx="{_f(x)}" cy="{bar_y + bar_h / 2}" r="5"/>')
        aria = f"恐惧与贪婪指数 {score:.0f}" + (f"，{escape(label)}" if label else "")
    return f'<svg class="meter" viewBox="0 0 {W} {H}" role="img" aria-label="{aria}">{"".join(segs)}{marker}</svg>'


# ---------------------------------------------------------------- 折线图（带悬停数据）

def line_chart(
    dates: Sequence[str], values: Sequence[float | None], *, title: str, unit: str = "",
    y_min: float = 0, y_max: float = 100, ticks: Sequence[float] = (0, 25, 50, 75, 100),
    zones: bool = False, decimals: int = 0, compact: bool = False,
) -> str:
    """单序列折线 + 10% 面积淡染 + 终点直标；悬停十字线由 app.js 读取 .lc-data 实现。

    SVG 里的字号随 viewBox 缩放，宽图（640 宽）放到手机上文字会缩到 5px 左右；
    所以窄屏另出一版画布更小的 compact（360 宽），两版都输出，由 CSS 按屏宽二选一。
    """
    if compact:
        W, H, L, R, T, B = 360, 220, 30, 40, 8, 22
        x_ticks = 4
    else:
        W, H, L, R, T, B = 640, 232, 36, 46, 10, 24
        x_ticks = 6
    pts = [(d, v) for d, v in zip(dates, values)]
    n = len(pts)
    if len(_finite(values)) < 2:
        return '<div class="empty">历史数据不足，暂时画不出走势。</div>'
    pw, ph = W - L - R, H - T - B

    def X(i: int) -> float:
        return L + i * pw / max(n - 1, 1)

    def Y(v: float) -> float:
        return T + ph - (v - y_min) / (y_max - y_min) * ph

    parts: list[str] = []
    if zones:
        for i, (lo, hi, _name, _key) in enumerate(FG_ZONES):
            top, bottom = Y(min(hi, y_max)), Y(max(lo, y_min))
            parts.append(f'<rect class="zb zb{i + 1}" x="{L}" y="{_f(top)}" width="{pw}" height="{_f(bottom - top)}"/>')
    for t in ticks:
        y = Y(t)
        parts.append(f'<line class="grid" x1="{L}" x2="{L + pw}" y1="{_f(y)}" y2="{_f(y)}"/>')
        parts.append(f'<text class="tick" x="{L - 6}" y="{_f(y + 4)}" text-anchor="end">{_f(t)}</text>')
    parts.append(f'<line class="axis" x1="{L}" x2="{L + pw}" y1="{T + ph}" y2="{T + ph}"/>')

    # x 轴刻度：宽图约 6 个、窄图约 4 个，标成 年/月
    step = max(1, n // x_ticks)
    for i in range(0, n, step):
        try:
            d = date.fromisoformat(pts[i][0])
            label = f"{d.year % 100:02d}/{d.month:02d}"
        except ValueError:
            continue
        parts.append(f'<text class="tick" x="{_f(X(i))}" y="{H - 6}" text-anchor="middle">{label}</text>')

    # 线（遇到缺失值断开）与面积
    seg: list[tuple[float, float]] = []
    segments: list[list[tuple[float, float]]] = []
    for i, (_, v) in enumerate(pts):
        if v is None or not math.isfinite(v):
            if seg:
                segments.append(seg)
                seg = []
        else:
            seg.append((X(i), Y(max(y_min, min(y_max, v)))))
    if seg:
        segments.append(seg)
    base_y = T + ph
    for s in segments:
        if len(s) < 2:
            continue
        d_line = "M" + " L".join(f"{_f(x)},{_f(y)}" for x, y in s)
        d_area = d_line + f" L{_f(s[-1][0])},{base_y} L{_f(s[0][0])},{base_y} Z"
        parts.append(f'<path class="area" d="{d_area}"/><path class="line" d="{d_line}"/>')
    last_i = max(i for i, (_, v) in enumerate(pts) if v is not None and math.isfinite(v))
    lx, ly = X(last_i), Y(max(y_min, min(y_max, pts[last_i][1])))  # type: ignore[arg-type]
    parts.append(f'<circle class="end" cx="{_f(lx)}" cy="{_f(ly)}" r="4"/>')
    parts.append(f'<text class="endlabel" x="{_f(lx + 8)}" y="{_f(ly + 4)}">{pts[last_i][1]:.{decimals}f}</text>')
    parts.append(f'<line class="xh" x1="0" x2="0" y1="{T}" y2="{T + ph}" visibility="hidden"/>'
                 f'<circle class="xd" r="4" visibility="hidden"/>'
                 f'<rect class="hit" x="{L}" y="{T}" width="{pw}" height="{ph}" fill="transparent"/>')
    payload = json.dumps({"x": list(dates), "y": [None if (v is None or not math.isfinite(v)) else round(v, 2) for v in values],
                          "left": L, "right": L + pw, "top": T, "bottom": T + ph, "ymin": y_min, "ymax": y_max,
                          "unit": unit, "decimals": decimals}, ensure_ascii=False).replace("<", "\\u003c")
    variant = "compact" if compact else "wide"
    return (
        f'<div class="lc {variant}"><svg viewBox="0 0 {W} {H}" role="img" aria-label="{escape(title)}" tabindex="0">{"".join(parts)}</svg>'
        f'<div class="tip" hidden></div><script type="application/json" class="lc-data">{payload}</script></div>'
    )


# ---------------------------------------------------------------- 日内价位梯

def level_ladder(price: float, levels: dict[str, float | None], decimals: int = 2) -> list[dict[str, Any]]:
    """把枢轴点、昨日高低、20 日通道、52 周高低排成一列（由高到低），并把“现价”插进去。"""
    labels = {
        "R3": "压力 R3", "R2": "压力 R2", "R1": "压力 R1", "P": "枢轴 P", "S1": "支撑 S1", "S2": "支撑 S2", "S3": "支撑 S3",
        "pdh": "最近日线高点", "pdl": "最近日线低点", "hi20": "20 日高点", "lo20": "20 日低点", "hi52": "52 周高点", "lo52": "52 周低点",
    }
    rows = [{"key": k, "label": labels[k], "value": v} for k, v in levels.items() if k in labels and v is not None]
    rows.append({"key": "price", "label": "现价", "value": price})
    rows.sort(key=lambda r: (-r["value"], r["key"] == "price"))
    for r in rows:
        r["dist"] = None if r["key"] == "price" or not price else r["value"] / price - 1
        r["text"] = f"{r['value']:,.{decimals}f}"
    return rows

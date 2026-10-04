"""日报摘要（Markdown）：写进 digest.md，并显示在 GitHub Actions 的运行摘要页里。"""
from __future__ import annotations

from typing import Any


def _pct(x: float | None, nd: int = 1) -> str:
    return "—" if x is None else f"{x * 100:+.{nd}f}%"


def render_digest(report: dict[str, Any]) -> str:
    meta, market = report["meta"], report["market"]
    fg = report["sentiment"]["fear_greed"]
    lines: list[str] = []
    demo = "（演示数据，非真实行情）" if meta["demo"] else ""
    lines.append(f"# {meta['title']} · {meta['asof']} {meta['phase_zh']}{demo}")
    lines.append(f"> {meta['phase_note']}  \n> 生成于 {meta['generated_at'][:16].replace('T', ' ')} UTC。仅供学习研究，不构成投资建议。")
    lines.append("")

    regime = market.get("regime") or {}
    if regime.get("ok"):
        lines.append(f"- **市场环境**：{regime['label']}（{regime['passed']}/{regime['total']} 项检查通过）")
    if fg.get("available"):
        prev = fg["prev"]
        lines.append(f"- **恐惧与贪婪**：{fg['score']:.0f}（{fg['label']}）｜昨日 {prev['1d'] if prev['1d'] is not None else '—'}、"
                     f"一周前 {prev['1w'] if prev['1w'] is not None else '—'}、一月前 {prev['1m'] if prev['1m'] is not None else '—'}")
    cnn = report["sentiment"].get("cnn")
    if cnn:
        lines.append(f"- **CNN 官方对照**：{cnn['score']:.0f}（{cnn['label']}）")
    vix = market.get("vix") or {}
    if vix.get("ok"):
        term = vix.get("term")
        lines.append(f"- **VIX**：{vix['level']}（{vix['zone']['label']}）" + (f"，期限结构：{term['state']}" if term else ""))
    sectors = [s for s in market.get("sectors", []) if s.get("ok") and s["ret"].get("1d") is not None]
    if sectors:
        sectors.sort(key=lambda s: s["ret"]["1d"])
        lines.append(f"- **板块（近 1 日）**：领涨 {sectors[-1]['name']} {_pct(sectors[-1]['ret']['1d'])}，领跌 {sectors[0]['name']} {_pct(sectors[0]['ret']['1d'])}")
    lines.append("")

    lines.append("## 自选股异动")
    shown = 0
    for g in report["signals"]["by_symbol"]:
        important = [e["text"] for e in g["events"] if e["sev"] >= 2]
        if important and shown < 8:
            lines.append(f"- **{g['symbol']}**（{g['name']}，{_pct(g['chg_pct'])}）：{'；'.join(important)}")
            shown += 1
    if not shown:
        lines.append("- 今天自选股没有重要事件。")
    flips = report["changes"]["flips"]
    if flips:
        lines.append("")
        lines.append("## 信号翻转（对比上一交易日）")
        lines += [f"- **{f['symbol']}**：{f['text']}" for f in flips]
    lines.append("")

    cal = [c for c in report["calendar"]["events"] if c["kind"] in ("fomc", "opex", "closed")][:4]
    if cal:
        lines.append("## 接下来")
        lines += [f"- {c['date']}（{c['days']} 天后）：{c['label']}" for c in cal]
        lines.append("")

    daily = report["learning"]["daily"]
    c = daily["concept"]
    lines.append("## 今日一课")
    lines.append(f"**{c['term']}** —— {c['summary']}  ")
    lines.append(f"_为什么今天学它：{daily['reason']}_")
    if daily.get("resource"):
        r = daily["resource"]
        lines.append(f"延伸：[{r['title']}]({r['url']})（{r['provider']}，{r['cost']}）")
    lines.append("")

    if meta["quality"]:
        lines.append("## 数据质量提示")
        lines += [f"- {q}" for q in meta["quality"]]
    return "\n".join(lines).rstrip() + "\n"

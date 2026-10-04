"""命令行：python -m stockmonitor build | check-links"""
from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import __version__, history as hist_mod, learning, links, render
from . import report as report_mod
from .config import ConfigError, load_config
from .providers import demo as demo_mod
from .providers import live
from .providers.cache import PriceCache
from .providers.http import FetchError, Http

log = logging.getLogger("stockmonitor")


def _parse_now(text: str | None) -> datetime:
    if not text:
        return datetime.now(timezone.utc)
    dt = datetime.fromisoformat(text)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _mark_dead_links(rep: dict, status: dict) -> None:
    """把“链接体检”里确认失效（404/410）的资源在页面上标出来。"""
    states = links.state_by_url(status)
    if not states:
        return
    for path in rep["learning"]["paths"]:
        for stage in path["stages"]:
            for item in stage["items"]:
                item["link_state"] = states.get(item["url"], "")
    for item in rep["learning"]["recommend"]:
        item["link_state"] = states.get(item["url"], "")
    res = rep["learning"]["daily"].get("resource")
    if res:
        res["link_state"] = states.get(res["url"], "")


def cmd_build(args: argparse.Namespace) -> int:
    try:
        cfg = load_config(args.config)
        catalog = learning.load_catalog(args.content)
    except (ConfigError, learning.CatalogError) as exc:
        print(f"配置有误：{exc}", file=sys.stderr)
        return 2
    now = _parse_now(args.now)

    if args.demo:
        bundle = demo_mod.generate(cfg, now)
        history = {"version": hist_mod.VERSION, "days": []}
    else:
        try:
            bundle = live.fetch_all(cfg, http=Http(), cache=PriceCache(args.cache), now=now)
        except FetchError as exc:
            print(f"数据抓取失败：{exc}", file=sys.stderr)
            return 3
        history = hist_mod.load(args.history)

    rep = report_mod.build_report(cfg, bundle, catalog, history, now)
    _mark_dead_links(rep, links.load(args.link_status))
    paths = render.write_site(rep, args.out)
    log.info("已生成 %s（%.0f KB）", paths["index"], paths["index"].stat().st_size / 1024)

    if args.write_history and not args.demo:
        merged = hist_mod.merge(history, rep["_snapshot"])
        hist_mod.save(args.history, merged)
        log.info("历史快照已更新：%s（共 %d 天）", args.history, len(merged["days"]))

    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        with open(summary_file, "a", encoding="utf-8") as fh:
            fh.write(paths["digest"].read_text(encoding="utf-8") + "\n")
    ok = sum(1 for i in rep["watchlist"] if i.get("ok"))
    log.info("自选股 %d/%d 可分析；数据质量提示 %d 条；asof=%s", ok, len(rep["watchlist"]), len(rep["meta"]["quality"]), rep["meta"]["asof"])
    return 0


def cmd_check_links(args: argparse.Namespace) -> int:
    try:
        catalog = learning.load_catalog(args.content)
    except learning.CatalogError as exc:
        print(f"内容有误：{exc}", file=sys.stderr)
        return 2
    urls = links.collect(catalog)
    log.info("检查 %d 个链接……", len(urls))
    status = links.check(Http(min_interval=0.5, retries=1), urls)
    links.save(args.link_status, status)
    counts = links.summary(status)
    for url, r in sorted(status["results"].items(), key=lambda kv: kv[1]["state"]):
        if r["state"] != "ok":
            log.warning("%-8s %s  %s", r["state"], url, r["note"])
    log.info("结果：%s", "，".join(f"{k} {v}" for k, v in counts.items()))
    return 1 if counts["dead"] else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="stockmonitor", description="每日更新的美股监控台")
    parser.add_argument("--version", action="version", version=f"stockmonitor {__version__}")
    parser.add_argument("-v", "--verbose", action="store_true", help="显示详细日志")
    sub = parser.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build", help="抓取数据、分析并生成静态站点")
    b.add_argument("--config", default="config.toml")
    b.add_argument("--content", default="content", help="学习内容目录")
    b.add_argument("--out", default="site", help="输出目录")
    b.add_argument("--cache", default=".cache/prices", help="价格缓存目录")
    b.add_argument("--history", default="data/history.json", help="每日快照历史文件")
    b.add_argument("--link-status", default="data/link_status.json")
    b.add_argument("--demo", action="store_true", help="用模拟数据生成（不联网，页面会标注演示）")
    b.add_argument("--write-history", action="store_true", help="把今天的快照写入历史文件（定时任务使用）")
    b.add_argument("--now", help="覆盖“当前时间”（ISO 格式，测试用）")
    b.set_defaults(func=cmd_build)

    c = sub.add_parser("check-links", help="检查学习资源的链接是否还能打开")
    c.add_argument("--content", default="content")
    c.add_argument("--link-status", default="data/link_status.json")
    c.set_defaults(func=cmd_check_links)

    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(message)s", stream=sys.stdout)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())

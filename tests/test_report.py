from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime, timezone

import pytest

from stockmonitor import digest, history, learning, report as rp
from stockmonitor.models import Headline

from .conftest import NOW, ROOT


@pytest.fixture(scope="module")
def catalog():
    return learning.load_catalog(ROOT / "content")


@pytest.fixture(scope="module")
def rep(cfg, bundle, catalog):
    return rp.build_report(cfg, bundle, catalog, {"version": 1, "days": []}, NOW)


def test_report_is_strictly_json_serializable(rep):
    json.dumps(rp.strip_private(rep), allow_nan=False)


def test_meta_and_session(rep, cfg):
    m = rep["meta"]
    assert m["demo"] is True and m["asof"] == "2026-10-02" and m["benchmark"] == "SPY"
    assert m["phase"] == "closed" and "休市" in m["phase_note"]  # NOW 是 2026-10-04 周日
    assert m["watchlist_size"] == len(cfg.watchlist) and m["universe_size"] >= 60


def test_watchlist_items_follow_config_order_and_have_news(rep, cfg):
    assert [i["symbol"] for i in rep["watchlist"]] == [i.symbol for i in cfg.watchlist]
    ok = [i for i in rep["watchlist"] if i["ok"]]
    assert len(ok) == len(cfg.watchlist)
    assert all(i["news"] for i in ok) and all(i["news_tone"]["n"] == len(i["news"]) for i in ok)
    assert {g["name"] for g in rep["groups"]} == {"大型科技", "AI 与半导体", "成长与消费", "金融与价值", "医疗与能源"}
    assert sum(len(g["symbols"]) for g in rep["groups"]) == len(cfg.watchlist)


def test_missing_symbol_becomes_placeholder_not_crash(cfg, bundle, catalog):
    series = {k: v for k, v in bundle.series.items() if k != "NVDA"}
    r = rp.build_report(cfg, replace(bundle, series=series), catalog, {"version": 1, "days": []}, NOW)
    nv = next(i for i in r["watchlist"] if i["symbol"] == "NVDA")
    assert nv["ok"] is False and "没有抓到" in nv["why"]
    json.dumps(rp.strip_private(r), allow_nan=False)


def test_missing_benchmark_raises(cfg, bundle, catalog):
    series = {k: v for k, v in bundle.series.items() if k != "SPY"}
    with pytest.raises(ValueError, match="SPY"):
        rp.build_report(cfg, replace(bundle, series=series), catalog, {"version": 1, "days": []}, NOW)


def test_signals_are_sorted_by_importance_and_lists_are_consistent(rep):
    ev = rep["signals"]["events"]
    assert ev == sorted(ev, key=lambda e: (-e["sev"], -abs(e["chg_pct"] or 0), e["symbol"]))
    assert ev and all({"symbol", "name", "id", "text", "sev", "tags"} <= set(e) for e in ev)
    lists = rep["signals"]["lists"]
    assert set(lists) >= {"breakouts", "breakdowns", "volume", "gaps", "squeezes", "overbought", "oversold", "qualifiers"}
    # 演示数据里有“放量突破”的剧本股票（AMD / XOM）
    assert {"AMD", "XOM"} <= {x["symbol"] for x in lists["breakouts"]}
    movers = rep["signals"]["movers"]
    assert all(m["chg_pct"] > 0 for m in movers["up"]) and all(m["chg_pct"] < 0 for m in movers["down"])


def test_learning_is_driven_by_todays_signals(rep):
    lrn = rep["learning"]
    assert lrn["recommend"] and lrn["daily"]["concept"]["id"]
    assert lrn["weights"]  # 当天的标签权重
    top_tags = set(lrn["weights"])
    assert top_tags & {"breakout", "volume", "gap", "rsi", "atr", "volatility"}
    assert len(lrn["paths"]) == 9 and len(lrn["concepts"]) >= 35
    # 日常一课的原因是人话，包含具体股票或具体读数
    assert len(lrn["daily"]["reason"]) > 8


def test_vix_and_regime_feed_into_learning_weights(cfg, bundle, catalog):
    r = rp.build_report(cfg, bundle, catalog, {"version": 1, "days": []}, NOW)
    regime = r["market"]["regime"]
    if regime["key"] != "bull":
        assert "risk" in r["learning"]["weights"]


def test_learning_inputs_cover_market_level_triggers():
    market = {"vix": {"ok": True, "level": 33.0, "zone": {"label": "恐慌", "key": "extreme"}},
              "regime": {"ok": True, "key": "bear", "label": "空头 · 防守"}}
    fg = {"available": True, "score": 12.0, "label": "极度恐惧"}
    cal = [{"kind": "fomc", "days": 2, "label": "FOMC 利率决议"}, {"kind": "opex", "days": 1, "label": "月度期权到期"}]
    w, why = rp._learning_inputs([], market, fg, cal)
    assert {"vix", "volatility", "fear-greed", "risk", "position-sizing", "macro", "credit", "options"} <= set(w)
    assert "VIX 33.0" in why["vix"] and "极度恐惧" in why["fear-greed"] and "2 天" in why["macro"]


def test_history_comparison_flows_into_changes(cfg, bundle, catalog):
    first = rp.build_report(cfg, bundle, catalog, {"version": 1, "days": []}, NOW)
    snap = first["_snapshot"]
    # 构造“昨天”的快照：把 AMD 的短线方向设成相反
    yesterday = json.loads(json.dumps(snap))
    yesterday["asof"] = "2026-10-01"
    yesterday["tickers"]["AMD"].update(s=-40, sk="down", sl="偏空")
    second = rp.build_report(cfg, bundle, catalog, history.merge({"version": 1, "days": []}, yesterday), NOW)
    assert second["changes"]["prev_asof"] == "2026-10-01"
    flips = {f["symbol"]: f["text"] for f in second["changes"]["flips"]}
    assert "AMD" in flips and "偏空" in flips["AMD"]
    amd = next(i for i in second["watchlist"] if i["symbol"] == "AMD")
    assert amd["changes"]["delta"]["s"] is not None


def test_stale_and_quality_are_surfaced(cfg, bundle, catalog):
    series = dict(bundle.series)
    series["AAPL"] = replace(series["AAPL"], stale=True, source="cache")
    r = rp.build_report(cfg, replace(bundle, series=series, quality=["AAPL：HTTP 429；改用缓存数据（最后一根日线是 3 天前）"]), catalog,
                        {"version": 1, "days": []}, NOW)
    assert r["meta"]["stale_symbols"] == ["AAPL"] and r["meta"]["quality"]


def test_headline_dict_sanitizes_and_labels():
    h = Headline("Stock plunges", "https://example.com/x", "测试", datetime(2026, 10, 3, 14, 20, tzinfo=timezone.utc), -0.8)
    d = rp.headline_dict(h)
    assert d["label"] == "负面" and d["key"] == "neg" and d["pub_text"] == "10-03 14:20 UTC"
    assert rp.headline_dict(Headline("x", "", "", None))["pub"] == ""
    # 非 http(s) 的链接（javascript:、data: 等）一律清空，页面上就只显示标题文字
    for bad in ("javascript:alert(1)", "data:text/html,<b>x</b>", "ftp://x.test/a", "//evil.test/x", "  https://sneaky.test"):
        assert rp.headline_dict(Headline("x", bad, "", None))["link"] == "", bad
    assert rp.headline_dict(Headline("x", "HTTPS://Example.com/a", "", None))["link"] == "HTTPS://Example.com/a"


def test_digest_markdown_has_all_sections(rep):
    md = digest.render_digest(rp.strip_private(rep))
    for needle in ("# 我的美股监控台", "演示数据", "市场环境", "恐惧与贪婪", "VIX", "自选股异动", "今日一课", "仅供学习研究"):
        assert needle in md, needle
    assert md.endswith("\n")
    # 恐惧与贪婪的对比读数取整显示（不要出现 33.6 这样的小数）
    import re
    line = next(ln for ln in md.splitlines() if "恐惧与贪婪" in ln)
    assert not re.search(r"\d+\.\d+", line.split("｜")[1] if "｜" in line else line), line


def test_signals_are_grouped_by_symbol_with_most_important_first(rep):
    sig = rep["signals"]
    groups = sig["by_symbol"]
    assert groups, "演示数据里应当有事件"
    # 每个事件恰好出现在它所属股票的分组里，没有丢也没有重
    assert sum(len(g["events"]) for g in groups) == len(sig["events"])
    assert len({g["symbol"] for g in groups}) == len(groups)
    for g in groups:
        assert g["max_sev"] == max(e["sev"] for e in g["events"])
        assert all(e["symbol"] == g["symbol"] for e in g["events"])
        sevs = [e["sev"] for e in g["events"]]
        assert sevs == sorted(sevs, reverse=True)
    keys = [(-g["max_sev"], -abs(g["chg_pct"] or 0), g["symbol"]) for g in groups]
    assert keys == sorted(keys)


def test_digest_lists_only_important_events_grouped_by_symbol(rep):
    clean = rp.strip_private(rep)
    md = digest.render_digest(clean)
    section = md.split("## 自选股异动")[1].split("\n## ")[0]
    lines = [ln for ln in section.splitlines() if ln.startswith("- **")]
    assert 1 <= len(lines) <= 8
    syms = [ln.split("**")[1] for ln in lines]
    assert len(set(syms)) == len(syms)  # 一只股票一行
    for ln in lines:
        sym = ln.split("**")[1]
        g = next(x for x in clean["signals"]["by_symbol"] if x["symbol"] == sym)
        assert any(e["sev"] >= 2 and e["text"] in ln for e in g["events"])

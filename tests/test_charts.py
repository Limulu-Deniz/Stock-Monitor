from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET

import pytest

from stockmonitor import charts as ch


def parse(svg: str) -> ET.Element:
    return ET.fromstring(svg)  # 必须是合法 XML（浏览器内联 SVG 同样要求）


def test_format_helpers():
    assert ch.fmt_pct(0.01234) == "+1.23%" and ch.fmt_pct(-0.005, 1) == "-0.5%" and ch.fmt_pct(None) == "—"
    assert ch.fmt_pct(float("nan")) == "—" and ch.fmt_pct(0.5, 0, sign=False) == "50%"
    assert ch.fmt_price(1234.5) == "1,234.50" and ch.fmt_signed(-1.5) == "-1.50"
    assert [ch.arrow(x) for x in (1, -1, 0, None)] == ["▲", "▼", "•", "•"]
    assert [ch.direction_class(x) for x in (1, -1, 0, None)] == ["up", "down", "flat", "flat"]
    assert [ch.compact(x) for x in (999, 1500, 2_300_000, 4_100_000_000, None)] == ["999", "1.5K", "2.3M", "4.1B", "—"]


def test_sparkline_geometry_and_direction():
    svg = ch.sparkline([1, 2, 3, 2, 4, 5, 6, 7, 8, 9], w=96, h=28)
    root = parse(svg)
    assert root.attrib["viewBox"] == "0 0 96 28"
    assert root.find(".//circle").attrib["class"] == "end up"
    nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", " ".join(p.attrib["d"] for p in root.findall(".//path")))]
    assert all(0 <= v <= 96 for v in nums)
    down = ch.sparkline([9, 8, 7, 6, 5, 4, 3, 2, 1])
    assert 'class="end down"' in down


def test_sparkline_neutral_ignores_direction():
    assert 'class="end flat"' in ch.sparkline([9, 8, 7, 6, 5, 4, 3, 2, 1], neutral=True)
    assert 'class="end flat"' in ch.sparkline([1, 2, 3, 4, 5, 6, 7, 8, 9], neutral=True)


def test_sparkline_degenerate_inputs_do_not_crash():
    assert "path" not in ch.sparkline([])
    assert "path" not in ch.sparkline([5.0])
    assert "path" not in ch.sparkline([None, None])
    flat = ch.sparkline([3, 3, 3, 3])
    parse(flat)
    assert "nan" not in flat.lower()


def test_meter_marker_position_and_labels():
    svg = ch.meter(57.2, "贪婪")
    root = parse(svg)
    assert "恐惧与贪婪指数 57，贪婪" in root.attrib["aria-label"]
    assert len(root.findall(".//rect")) == 5
    dot = root.find(".//circle")
    assert float(dot.attrib["cx"]) == pytest.approx(0.572 * 300, abs=0.1)
    texts = [t.text for t in root.findall(".//text")]
    assert texts == ["极度恐惧", "恐惧", "中性", "贪婪", "极度贪婪"]
    assert "不可用" in parse(ch.meter(None)).attrib["aria-label"]
    # 越界分数被钳制在条内
    assert float(parse(ch.meter(250)).find(".//circle").attrib["cx"]) == 300


def test_line_chart_structure_payload_and_escaping():
    dates = [f"2026-{m:02d}-{d:02d}" for m in range(1, 10) for d in (1, 15)]
    vals = [30 + i for i in range(len(dates))]
    html = ch.line_chart(dates, vals, title='情绪 <b>"x"</b>', unit="分", zones=True)
    svg = re.search(r"<svg.*?</svg>", html, re.S).group(0)
    root = parse(svg)
    assert root.attrib["role"] == "img"
    assert "&lt;b&gt;" in html and "<b>" not in html  # 标题里的标签被转义，不会注入
    payload = json.loads(re.search(r'<script type="application/json" class="lc-data">(.*?)</script>', html, re.S).group(1))
    assert payload["x"] == dates and payload["y"][-1] == vals[-1] and payload["ymax"] == 100
    assert len(root.findall(".//rect[@class='zb zb1']")) == 1
    assert root.find(".//circle[@class='end']") is not None
    assert str(vals[-1]) in "".join(t.text for t in root.findall(".//text[@class='endlabel']"))
    assert "<script" not in svg


def test_line_chart_compact_variant_is_smaller_and_tagged():
    dates = [f"2026-{m:02d}-{d:02d}" for m in range(1, 10) for d in (1, 15)]
    vals = [30 + i for i in range(len(dates))]
    wide = ch.line_chart(dates, vals, title="t", zones=True)
    small = ch.line_chart(dates, vals, title="t", zones=True, compact=True)
    assert 'class="lc wide"' in wide and 'class="lc compact"' in small
    assert 'viewBox="0 0 640 232"' in wide and 'viewBox="0 0 360 220"' in small
    # 窄版的横轴刻度更少，终点标注与悬停数据仍在
    ticks = lambda html: len(parse(re.search(r"<svg.*?</svg>", html, re.S).group(0)).findall(".//text[@class='tick']"))
    assert ticks(small) < ticks(wide)
    payload = json.loads(re.search(r'class="lc-data">(.*?)</script>', small, re.S).group(1))
    assert payload["right"] <= 360 and payload["x"] == dates and payload["left"] < payload["right"]
    assert 'class="endlabel"' in small and 'class="hit"' in small


def test_line_chart_breaks_line_on_missing_values_and_handles_short_data():
    dates = [f"2026-01-{d:02d}" for d in range(1, 11)]
    vals = [10, 20, None, None, 30, 40, 50, 60, None, 70]
    html = ch.line_chart(dates, vals, title="t")
    assert html.count('class="line"') == 2  # 缺失处断成两段（末尾单点不成线）
    assert "empty" in ch.line_chart(["2026-01-01"], [1], title="t")
    assert "empty" in ch.line_chart([], [], title="t")


def test_line_chart_never_emits_nan_and_clamps_range():
    html = ch.line_chart([f"2026-01-{d:02d}" for d in range(1, 6)], [-50, 20, 150, float("nan"), 60], title="t")
    assert "nan" not in html.lower().replace("nanosecond", "") and "inf" not in html.lower().split("<script")[0].replace("info", "")


def test_level_ladder_sorted_with_price_inserted():
    rows = ch.level_ladder(100.0, {"R1": 105.0, "P": 102.0, "S1": 97.0, "pdh": 104.0, "pdl": None, "bogus": 1.0})
    assert [r["key"] for r in rows] == ["R1", "pdh", "P", "price", "S1"]
    assert rows[0]["dist"] == pytest.approx(0.05) and next(r for r in rows if r["key"] == "price")["dist"] is None
    assert rows[0]["label"] == "压力 R1"

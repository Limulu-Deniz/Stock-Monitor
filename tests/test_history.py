from __future__ import annotations

import json
from datetime import date, timedelta

from stockmonitor import history as hs


def snap(asof, swing, key, label, sym="AAPL", fg=50.0):
    return {"asof": asof, "fg": fg, "fg_label": "中性", "regime": "bull", "vix": 15.0,
            "tickers": {sym: {"d": 10, "s": swing, "l": 50, "sl": label, "sk": key, "ll": "偏多", "lk": "up", "c": 100.0, "ev": []}}}


def hist(*snaps):
    return {"version": hs.VERSION, "days": list(snaps)}


def test_merge_replaces_same_day_and_keeps_order_and_limit():
    h = hist(snap("2026-10-01", 20, "up", "偏多"), snap("2026-10-02", 30, "up", "偏多"))
    merged = hs.merge(h, snap("2026-10-02", 99, "strong_up", "强多头"))
    assert [d["asof"] for d in merged["days"]] == ["2026-10-01", "2026-10-02"]
    assert merged["days"][-1]["tickers"]["AAPL"]["s"] == 99
    start = date(2024, 1, 1)
    big = hist(*[snap((start + timedelta(days=i)).isoformat(), 1, "flat", "中性") for i in range(450)])
    merged_big = hs.merge(big, snap("2026-01-05", 1, "flat", "中性"))
    assert len(merged_big["days"]) == hs.KEEP_DAYS
    assert merged_big["days"][-1]["asof"] == "2026-01-05" and merged_big["days"][0]["asof"] > "2024-01-01"


def test_compare_delta_flip_and_streak():
    h = hist(snap("2026-09-29", 20, "up", "偏多"), snap("2026-09-30", 25, "up", "偏多"), snap("2026-10-01", 30, "up", "偏多"))
    cur = snap("2026-10-02", 50, "strong_up", "强多头")
    info = hs.compare(h, cur)["AAPL"]
    assert info["prev_asof"] == "2026-10-01"
    assert info["delta"]["s"] == 20 and info["flip"] is None      # 偏多 → 强多头 方向没变
    assert info["streak"] == 4 and "连续 4 个交易日偏多" in info["streak_label"]


def test_compare_flip_to_opposite_direction_resets_streak():
    h = hist(snap("2026-10-01", 30, "up", "偏多"))
    info = hs.compare(h, snap("2026-10-02", -30, "down", "偏空"))["AAPL"]
    assert info["flip"] == "短线 偏多 → 偏空" and info["streak"] == 1 and info["streak_label"] == ""


def test_compare_with_no_history_or_new_ticker():
    cur = snap("2026-10-02", 10, "flat", "中性")
    info = hs.compare(hist(), cur)["AAPL"]
    assert info["prev_asof"] is None and info["delta"] is None and info["streak"] == 0
    other = hist(snap("2026-10-01", 30, "up", "偏多", sym="MSFT"))
    assert hs.compare(other, cur)["AAPL"]["delta"] is None


def test_load_is_tolerant_and_save_roundtrips(tmp_path):
    p = tmp_path / "data" / "history.json"
    assert hs.load(p) == {"version": hs.VERSION, "days": []}
    p.parent.mkdir()
    p.write_text("{not json", encoding="utf-8")
    assert hs.load(p)["days"] == []
    p.write_text(json.dumps({"version": 99, "days": [snap("2026-10-01", 1, "flat", "中性")]}), encoding="utf-8")
    assert hs.load(p)["days"] == []        # 版本不符就忽略，不崩
    h = hist(snap("2026-10-01", 1, "flat", "中性"))
    hs.save(p, h)
    assert hs.load(p) == h

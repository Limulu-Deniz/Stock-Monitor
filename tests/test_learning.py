from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from stockmonitor import learning as lr
from stockmonitor import signals as sg

from .conftest import ROOT


@pytest.fixture(scope="module")
def cat():
    return lr.load_catalog(ROOT / "content")


def write_content(tmp_path: Path, tracks: str, courses: str, glossary: str) -> Path:
    (tmp_path / "tracks.toml").write_text(tracks, encoding="utf-8")
    (tmp_path / "courses.toml").write_text(courses, encoding="utf-8")
    (tmp_path / "glossary.toml").write_text(glossary, encoding="utf-8")
    return tmp_path


TRACK = '[[track]]\nid="t"\nname="N"\ntagline="x"\nhorizon="h"\ndifficulty="d"\nblurb="b"\nlearn=["a"]\n'
RES = ('[[resource]]\nid="r"\ntitle="T"\nprovider="P"\nkind="course"\nurl="https://x.test"\ntracks=["t"]\n'
       'level="入门"\ncost="免费"\ntags=["rsi"]\nwhy="w"\n')
CON = '[[concept]]\nid="c"\nterm="T"\nsummary="s"\nread="r"\npitfall="p"\ntags=["rsi"]\n'


def test_shipped_catalog_is_consistent(cat):
    assert {t.id for t in cat.tracks} == {"foundations", "day", "swing", "long", "options", "risk", "sentiment", "quant", "macro"}
    assert len(cat.resources) >= 55 and len(cat.concepts) >= 35
    # 每个板块都有入门资源和至少 5 条内容
    for t in cat.tracks:
        items = [r for r in cat.resources if t.id in r.tracks]
        assert len(items) >= 5, t.id
        assert any(r.level == "入门" for r in items), t.id
    # 用户要求的三类来源都覆盖：YouTube、课程平台、名校公开课
    providers = " ".join(r.provider for r in cat.resources)
    assert "MIT" in providers and "耶鲁" in providers and "Coursera" in providers and "edX" in providers
    assert any("youtube.com" in r.url for r in cat.resources)


def test_every_link_is_https_and_unique(cat):
    urls = [r.url for r in cat.resources if r.url]
    assert all(u.startswith("https://") for u in urls)
    assert len(urls) == len(set(urls)), "同一个链接被登记了两次"


def test_verified_entries_have_dates(cat):
    for r in cat.resources:
        if r.verified:
            date.fromisoformat(r.verified)
    assert sum(1 for r in cat.resources if r.verified) >= 30


def test_books_without_url_are_marked_as_purchase(cat):
    for r in cat.resources:
        if not r.url and r.kind == "book":
            assert r.cost == "需购买"


def test_actual_event_and_reason_tags_are_registered(bundle, cfg):
    emitted: set[str] = set()
    for inst in cfg.watchlist:
        res = sg.analyze_series(bundle.series[inst.symbol], bundle.series["SPY"])
        for e in res["events"]:
            emitted |= set(e["tags"])
        for h in ("day", "swing", "long"):
            for r in res["scores"][h]["reasons"]:
                if r["tag"]:
                    emitted.add(r["tag"])
    assert emitted, "演示数据里没有产出任何标签？"
    assert emitted <= set(lr.TAGS), emitted - set(lr.TAGS)


def test_track_paths_are_staged_in_order(cat):
    paths = lr.track_paths(cat)
    for p in paths:
        levels = [s["level"] for s in p["stages"]]
        assert levels == sorted(levels, key=lr.LEVELS.index)
        assert p["count"] == sum(len(s["items"]) for s in p["stages"])
    json.dumps(paths, allow_nan=False)


def test_recommend_matches_tags_and_prefers_free_beginner_and_style(cat):
    rec = lr.recommend(cat, {"options": 3.0, "volatility": 2.0}, ("swing",), limit=5)
    assert rec and all(any(m["id"] in ("options", "volatility") for m in r["matched"]) for r in rec)
    assert rec[0]["score"] >= rec[-1]["score"]
    assert lr.recommend(cat, {}, ("swing",)) == []
    # 书（需购买）会被轻微降权：同等匹配下免费资源在前
    rsi = lr.recommend(cat, {"rsi": 3.0}, (), limit=3)
    assert rsi[0]["cost"] != "需购买"


def test_recommend_style_bonus(cat):
    day_first = lr.recommend(cat, {"psychology": 2.0}, ("day",), limit=1)[0]
    long_first = lr.recommend(cat, {"psychology": 2.0}, ("long",), limit=1)[0]
    assert "day" in day_first["tracks"] and "long" in long_first["tracks"]


def test_tag_weights_from_events():
    events = [{"sev": 3, "tags": ["breakout", "volume"]}, {"sev": 1, "tags": ["volume"]}]
    w = lr.tag_weights_from_events(events, {"vix": 3})
    assert w == {"breakout": 3, "volume": 4, "vix": 3}


def test_daily_lesson_follows_signal_and_falls_back_to_rotation(cat):
    d = lr.daily_lesson(cat, date(2026, 10, 4), {"breakout": 5.0, "volume": 2.0}, {"breakout": "今天出现了放量突破"})
    assert "breakout" in [t["id"] for t in d["concept"]["tags"]]
    assert d["reason"] == "今天出现了放量突破" and d["trigger"] == "breakout"
    assert d["resource"] and d["resource"]["cost"] in ("免费", "免费旁听") and d["resource"]["kind"] != "book"

    a = lr.daily_lesson(cat, date(2026, 10, 4), {})
    b = lr.daily_lesson(cat, date(2026, 10, 5), {})
    assert a["trigger"] == "" and a["concept"]["id"] != b["concept"]["id"]  # 按日期轮换


# ---- 校验：内容写错时给出可读的错误 ----------------------------------------

def test_valid_minimal_content_loads(tmp_path):
    assert lr.load_catalog(write_content(tmp_path, TRACK, RES, CON)).resources[0].id == "r"


@pytest.mark.parametrize("patch,message", [
    (('tags=["rsi"]', 'tags=["nonsense"]'), "未登记的标签"),
    (('tracks=["t"]', 'tracks=["nope"]'), "不存在的板块"),
    (('level="入门"', 'level="专家"'), "level"),
    (('cost="免费"', 'cost="白送"'), "cost"),
    (('kind="course"', 'kind="podcast"'), "kind"),
    (('url="https://x.test"', 'url="javascript:alert(1)"'), "http"),
    (('url="https://x.test"', 'url=""'), "缺少 url"),
])
def test_invalid_resources_are_rejected(tmp_path, patch, message):
    bad = RES.replace(*patch)
    with pytest.raises(lr.CatalogError, match=message):
        lr.load_catalog(write_content(tmp_path, TRACK, bad, CON))


def test_duplicate_ids_rejected(tmp_path):
    with pytest.raises(lr.CatalogError, match="id 重复"):
        lr.load_catalog(write_content(tmp_path, TRACK, RES + "\n" + RES, CON))
    with pytest.raises(lr.CatalogError, match="id 重复"):
        lr.load_catalog(write_content(tmp_path, TRACK + "\n" + TRACK, RES, CON))


def test_within_a_stage_free_non_book_items_come_first(cat):
    """学习路径里同一难度内：免费的课程/文章/视频在前，要花钱买的书排在最后。"""
    for p in lr.track_paths(cat):
        for stage in p["stages"]:
            keys = [(it["kind"] == "book", it["cost"] not in ("免费", "免费旁听")) for it in stage["items"]]
            assert keys == sorted(keys), (p["id"], stage["level"], keys)


def test_recommend_penalties_for_books_and_paid_resources(tmp_path):
    """同样的标签匹配度下，免费的线上内容排第一；收费资源（-0.9）和书（-1.0）各自按固定幅度降权。"""
    def res(rid, kind, cost):
        return (f'[[resource]]\nid="{rid}"\ntitle="{rid}"\nprovider="P"\nkind="{kind}"\nurl="https://x.test/{rid}"\n'
                f'tracks=["t"]\nlevel="入门"\ncost="{cost}"\ntags=["rsi"]\nwhy="w"\n')
    courses = res("free-course", "course", "免费") + res("free-book", "book", "免费") + res("paid-course", "course", "需购买")
    small = lr.load_catalog(write_content(tmp_path, TRACK, courses, CON))
    rec = lr.recommend(small, {"rsi": 2.0}, (), limit=5)
    assert rec[0]["id"] == "free-course" and len(rec) == 3
    scores = {r["id"]: r["score"] for r in rec}
    assert scores["free-course"] - scores["free-book"] == pytest.approx(1.0, abs=0.11)
    assert scores["free-course"] - scores["paid-course"] == pytest.approx(0.9, abs=0.11)

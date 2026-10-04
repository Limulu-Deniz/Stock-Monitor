"""链接体检：分类规则、结果文件读写、用替身 HTTP 跑一遍。"""
from __future__ import annotations

import json

import pytest

from stockmonitor import learning, links
from stockmonitor.providers.http import FetchError

from .conftest import ROOT


@pytest.fixture(scope="module")
def cat():
    return learning.load_catalog(ROOT / "content")


class StubHttp:
    """按网址返回预设结果：数字 → 抛对应状态码的 FetchError；字符串 → 抛无状态码的错误；None → 成功。"""

    def __init__(self, plan):
        self.plan, self.seen = plan, []

    def get(self, url):
        self.seen.append(url)
        outcome = self.plan.get(url)
        if isinstance(outcome, int):
            raise FetchError(f"HTTP {outcome}", outcome)
        if isinstance(outcome, str):
            raise FetchError(outcome)

        class Resp:
            status_code = 200
        return Resp()


def test_collect_lists_every_resource_and_concept_link_once(cat):
    urls = links.collect(cat)
    assert urls and all(u.startswith("https://") for u in urls)
    assert sum(1 for r in cat.resources if r.url) == sum(1 for u, ids in urls.items() for i in ids if not i.startswith("concept:"))
    assert any(i.startswith("concept:") for ids in urls.values() for i in ids)


@pytest.mark.parametrize("status,ok,expected", [
    (200, True, "ok"), (404, False, "dead"), (410, False, "dead"),
    (403, False, "blocked"), (429, False, "blocked"), (999, False, "blocked"),
    (500, False, "error"), (None, False, "error"),
])
def test_classify(status, ok, expected):
    assert links.classify(status, ok) == expected


def test_check_records_state_and_referencing_ids():
    urls = {"https://a.test": ["r1"], "https://b.test": ["r2", "concept:c"], "https://c.test": ["r3"], "https://d.test": ["r4"]}
    http = StubHttp({"https://b.test": 404, "https://c.test": 403, "https://d.test": "超时"})
    status = links.check(http, urls)
    res = status["results"]
    assert [res[u]["state"] for u in urls] == ["ok", "dead", "blocked", "error"]
    assert res["https://b.test"]["ids"] == ["r2", "concept:c"] and res["https://d.test"]["note"] == "超时"
    assert links.summary(status) == {"ok": 1, "dead": 1, "blocked": 1, "error": 1}
    assert links.state_by_url(status)["https://b.test"] == "dead"
    assert http.seen == list(urls)


def test_save_load_roundtrip_and_tolerance(tmp_path):
    status = links.check(StubHttp({}), {"https://a.test": ["r1"]})
    path = tmp_path / "sub" / "ls.json"
    links.save(path, status)
    assert links.load(path) == json.loads(path.read_text(encoding="utf-8")) == status
    assert path.read_text(encoding="utf-8").endswith("\n")
    # 缺文件、坏 JSON、结构不对：都当作“还没体检过”
    assert links.load(tmp_path / "missing.json") == {}
    (tmp_path / "bad.json").write_text("{oops", encoding="utf-8")
    assert links.load(tmp_path / "bad.json") == {}
    (tmp_path / "odd.json").write_text('{"results": []}', encoding="utf-8")
    assert links.load(tmp_path / "odd.json") == {}
    assert links.state_by_url({}) == {} and links.summary({}) == {"ok": 0, "dead": 0, "blocked": 0, "error": 0}

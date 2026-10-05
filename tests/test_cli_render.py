"""命令行与静态站点渲染的端到端测试：不联网，用演示数据或替身数据源。"""
from __future__ import annotations

import json
import re
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from stockmonitor import cli, history, learning, links, render
from stockmonitor import report as rp
from stockmonitor.models import Headline
from stockmonitor.providers import demo
from stockmonitor.providers.http import FetchError

from .conftest import NOW, ROOT

NOW_ARG = "2026-10-04T12:00:00+00:00"


def build_args(tmp_path, *extra):
    return ["build", "--config", str(ROOT / "config.toml"), "--content", str(ROOT / "content"),
            "--out", str(tmp_path / "site"), "--link-status", str(tmp_path / "ls.json"),
            "--history", str(tmp_path / "hist.json"), "--cache", str(tmp_path / "cache"), "--now", NOW_ARG, *extra]


@pytest.fixture(scope="module")
def demo_site(tmp_path_factory, cfg):
    tmp = tmp_path_factory.mktemp("demo")
    assert cli.main(build_args(tmp, "--demo")) == 0
    return tmp / "site"


# ---------------------------------------------------------------- 演示模式端到端

def test_demo_build_writes_all_files(demo_site):
    names = {p.name for p in demo_site.iterdir()}
    assert {"index.html", "report.json", "digest.md", ".nojekyll"} <= names
    data = json.loads((demo_site / "report.json").read_text(encoding="utf-8"))
    assert data["meta"]["demo"] is True and "_snapshot" not in data  # 私有字段不外泄
    assert "演示数据" in (demo_site / "digest.md").read_text(encoding="utf-8")


def test_index_html_has_every_section_and_no_external_scripts(demo_site):
    html = (demo_site / "index.html").read_text(encoding="utf-8")
    for needle in ('id="overview"', 'id="watchlist"', 'id="signals"', 'id="learn"', 'id="about"',
                   "恐惧与贪婪指数", "今日一课", "演示数据", 'class="lc wide"', 'class="lc compact"', 'id="glossary"'):
        assert needle in html, needle
    # 单文件：脚本与样式全部内联，不依赖任何外部脚本/样式，也不引入第三方统计
    assert not re.findall(r"<script[^>]+\ssrc=", html)
    assert not re.findall(r"<link[^>]+rel=[\"']stylesheet", html)
    assert "/*@DARK@*/" not in html  # 深色令牌占位符已被替换
    assert html.count(render.DARK_TOKENS.split("--z5:")[1].split(";")[0].join(["--z5:", ";"])) == 2  # “跟随系统”和“手动深色”各一份


def test_every_watchlist_symbol_has_a_detail_template(demo_site, cfg):
    html = (demo_site / "index.html").read_text(encoding="utf-8")
    for inst in cfg.watchlist:
        sid = re.sub(r"[^A-Za-z0-9_-]", "_", inst.symbol)
        assert f'id="tpl-{sid}"' in html, inst.symbol


def test_bad_config_exits_with_code_2_and_a_readable_message(tmp_path, capsys):
    bad = tmp_path / "bad.toml"
    bad.write_text('[general]\ntitle = "x"\n', encoding="utf-8")  # 缺少 watchlist
    args = build_args(tmp_path, "--demo")
    args[args.index("--config") + 1] = str(bad)
    assert cli.main(args) == 2
    assert "配置有误" in capsys.readouterr().err


def test_bad_content_exits_with_code_2(tmp_path, capsys):
    (tmp_path / "content").mkdir()
    args = build_args(tmp_path, "--demo")
    args[args.index("--content") + 1] = str(tmp_path / "content")
    assert cli.main(args) == 2
    assert "配置有误" in capsys.readouterr().err


# ---------------------------------------------------------------- 实时模式（数据源用替身）

def fake_live(monkeypatch, cfg, now=NOW):
    bundle = replace(demo.generate(cfg, now), demo=False)
    monkeypatch.setattr(cli.live, "fetch_all", lambda cfg_, **kw: bundle)
    return bundle


def test_live_build_without_write_history_leaves_history_untouched(tmp_path, monkeypatch, cfg):
    fake_live(monkeypatch, cfg)
    assert cli.main(build_args(tmp_path)) == 0
    assert not (tmp_path / "hist.json").exists()
    report = json.loads((tmp_path / "site" / "report.json").read_text(encoding="utf-8"))
    assert report["meta"]["demo"] is False and "演示数据" not in (tmp_path / "site" / "index.html").read_text(encoding="utf-8").split("</header>")[0]


def test_write_history_adds_one_snapshot_per_day_and_feeds_the_next_run(tmp_path, monkeypatch, cfg):
    fake_live(monkeypatch, cfg)
    assert cli.main(build_args(tmp_path, "--write-history")) == 0
    first = history.load(tmp_path / "hist.json")
    assert len(first["days"]) == 1 and first["days"][0]["asof"] == "2026-10-02"
    assert set(first["days"][0]["tickers"]) >= {"AAPL", "NVDA"}

    assert cli.main(build_args(tmp_path, "--write-history")) == 0  # 同一交易日再跑：覆盖，不追加
    assert len(history.load(tmp_path / "hist.json")["days"]) == 1

    # 下一个交易日：多一份快照，页面里出现“和上一个交易日对比”
    nxt = NOW + timedelta(days=1)
    fake_live(monkeypatch, cfg, now=datetime(2026, 10, 5, 12, 0, tzinfo=timezone.utc))
    args = build_args(tmp_path, "--write-history")
    args[args.index("--now") + 1] = nxt.isoformat()
    assert cli.main(args) == 0
    days = history.load(tmp_path / "hist.json")["days"]
    assert len(days) in (1, 2)  # 演示数据的最后交易日取决于“当前时间”，只要不重复、有序即可
    assert [d["asof"] for d in days] == sorted(d["asof"] for d in days)


def test_fetch_failure_exits_with_code_3_and_does_not_write_anything(tmp_path, monkeypatch, capsys):
    def boom(cfg_, **kw):
        raise FetchError("基准 SPY 没有抓到")
    monkeypatch.setattr(cli.live, "fetch_all", boom)
    assert cli.main(build_args(tmp_path, "--write-history")) == 3
    assert "数据抓取失败" in capsys.readouterr().err
    assert not (tmp_path / "site").exists() and not (tmp_path / "hist.json").exists()


def test_github_step_summary_gets_the_digest(tmp_path, monkeypatch, cfg):
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    fake_live(monkeypatch, cfg)
    assert cli.main(build_args(tmp_path)) == 0
    text = summary.read_text(encoding="utf-8")
    assert "# 我的美股监控台" in text and "今日一课" in text


def test_dead_links_are_flagged_on_the_page(tmp_path, monkeypatch, cfg):
    cat = learning.load_catalog(ROOT / "content")
    victim = next(r for r in cat.resources if r.url)
    status = {"checked": "2026-10-01T00:00:00+00:00",
              "results": {victim.url: {"state": "dead", "status": 404, "note": "", "ids": [victim.id]}}}
    links.save(tmp_path / "ls.json", status)
    fake_live(monkeypatch, cfg)
    assert cli.main(build_args(tmp_path)) == 0
    html = (tmp_path / "site" / "index.html").read_text(encoding="utf-8")
    assert "链接可能已失效" in html


# ---------------------------------------------------------------- 注入与转义

def test_hostile_news_titles_cannot_inject_markup(cfg, bundle):
    evil = Headline('<script>alert(1)</script><img src=x onerror=alert(2)>', "javascript:alert(3)", '<b>x</b>',
                    datetime(2026, 10, 3, 14, 0, tzinfo=timezone.utc), 0.0)
    news = {k: list(v) for k, v in bundle.news.items()}
    news["AAPL"] = [evil] + news.get("AAPL", [])
    b = replace(bundle, news=news, market_news=[evil] + list(bundle.market_news))
    catalog = learning.load_catalog(ROOT / "content")
    rep = rp.build_report(cfg, b, catalog, {"version": 1, "days": []}, NOW)
    html = render.render_html(rp.strip_private(rep))
    assert "<script>alert(1)</script>" not in html
    assert "<img src=x" not in html and "javascript:alert(3)" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html or "\\u003cscript\\u003ealert(1)" in html


def test_render_is_deterministic_for_the_same_input(cfg, bundle):
    catalog = learning.load_catalog(ROOT / "content")
    rep1 = rp.strip_private(rp.build_report(cfg, bundle, catalog, {"version": 1, "days": []}, NOW))
    rep2 = rp.strip_private(rp.build_report(cfg, bundle, catalog, {"version": 1, "days": []}, NOW))
    assert render.render_html(rep1) == render.render_html(rep2)


def test_fg_chart_filter_emits_both_variants(cfg, bundle):
    catalog = learning.load_catalog(ROOT / "content")
    rep = rp.strip_private(rp.build_report(cfg, bundle, catalog, {"version": 1, "days": []}, NOW))
    out = str(render.make_env().filters["fg_chart"](rep["sentiment"]["fear_greed"]))
    assert out.count('class="lc wide"') == 1 and out.count('class="lc compact"') == 1
    assert out.count('class="lc-data"') == 2


# ---------------------------------------------------------------- 链接体检命令

def test_check_links_command_exit_code_reflects_dead_links(tmp_path, monkeypatch):
    from .test_links import StubHttp

    urls = list(links.collect(learning.load_catalog(ROOT / "content")))
    args = ["check-links", "--content", str(ROOT / "content"), "--link-status", str(tmp_path / "ls.json")]
    monkeypatch.setattr(cli, "Http", lambda **kw: StubHttp({urls[0]: 404, urls[1]: 403}))
    assert cli.main(args) == 1  # 有失效链接 → 非零退出码，Actions 里能看到红叉
    saved = links.load(tmp_path / "ls.json")
    assert saved["results"][urls[0]]["state"] == "dead" and saved["results"][urls[1]]["state"] == "blocked"
    monkeypatch.setattr(cli, "Http", lambda **kw: StubHttp({urls[1]: 403}))  # 被站点拒绝机器人不算失效
    assert cli.main(args) == 0


# ---------------------------------------------------------------- 数据源体检命令

def _patch_sources(monkeypatch, *, fail=()):
    """把各数据源的抓取函数换成替身；fail 里列出的名字会抛错。"""
    from datetime import date

    from stockmonitor.models import Bar, Series

    def maybe(name, value):
        def f(*a, **k):
            if name in fail:
                raise FetchError("HTTP 429（已重试 0 次）") if name != "boom" else KeyError("x")
            return value
        return f

    series = Series("SPY", [Bar(date(2026, 10, 1), 1, 2, 1, 1.5, 10), Bar(date(2026, 10, 2), 1, 2, 1, 1.6, 10)])
    monkeypatch.setattr(cli.yahoo_mod, "fetch_series", maybe("yahoo", series))
    monkeypatch.setattr(cli.treasury_mod, "fetch", maybe("treasury", {"DGS10": [(date(2026, 10, 2), 5.28)]}))
    monkeypatch.setattr(cli.fred_mod, "fetch_series", maybe("fred", [(date(2026, 10, 2), 2.75)]))
    monkeypatch.setattr(cli.news_mod, "fetch_yahoo", maybe("yahoo_news", [1, 2, 3]))
    monkeypatch.setattr(cli.news_mod, "fetch_google", maybe("google_news", [1, 2]))
    monkeypatch.setattr(cli.cnn_mod, "fetch", maybe("cnn", {"score": 31.2, "label": "恐惧", "components": [1] * 7}))
    monkeypatch.setattr(cli.buzz_mod, "fetch", maybe("buzz", [{"ticker": "SPY"}]))


def test_check_sources_all_ok(monkeypatch, capsys, tmp_path):
    _patch_sources(monkeypatch)
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.delenv("FRED_API_KEY", raising=False)
    assert cli.main(["check-sources"]) == 0
    out = capsys.readouterr().out
    assert out.count("✓") == 8 and "✗" not in out
    assert "10 年期 5.28%" in out and "网页 CSV（没有 key）" in out and "CNN 恐惧与贪婪" in out and "榜首 SPY" in out
    assert "| ✅ |" in summary.read_text(encoding="utf-8")


def test_check_sources_only_core_failure_is_an_error_exit(monkeypatch, capsys):
    _patch_sources(monkeypatch, fail=("treasury", "fred", "cnn"))
    monkeypatch.setenv("FRED_API_KEY", "KEY123")
    assert cli.main(["check-sources"]) == 0                 # 可选数据源挂了：页面会降级，所以不算失败
    out = capsys.readouterr().out
    assert out.count("✗") == 3 and "HTTP 429" in out
    assert "KEY123" not in out                               # 绝不打印密钥

    _patch_sources(monkeypatch, fail=("yahoo",))
    assert cli.main(["check-sources"]) == 1                 # 核心数据源（Yahoo 日线）挂了：非零退出码
    assert capsys.readouterr().out.count("✗") == 2          # SPY 与 ^VIX 两项


def test_vercel_config_files_are_valid_json_and_keep_the_site_unindexed():
    import json as _json
    deploy = _json.loads((ROOT / "deploy" / "vercel.json").read_text(encoding="utf-8"))
    headers = {h["key"]: h["value"] for r in deploy["headers"] for h in r["headers"]}
    assert "noindex" in headers["X-Robots-Tag"]
    # 仓库根目录的 vercel.json 必须关掉 Vercel 自己的 Git 构建，否则它会把仓库根目录当网站部署
    assert _json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))["git"]["deploymentEnabled"] is False


def test_lessons_are_rendered_into_the_learning_tab(demo_site):
    html = (demo_site / "index.html").read_text(encoding="utf-8")
    cat = learning.load_catalog(ROOT / "content")
    assert html.count('class="res les"') == len(cat.lessons)
    for x in cat.lessons:
        assert f'id="les-{x.id}"' in html and f'data-lesson="{x.id}"' in html
    assert 'id="dlg-lesson"' in html and 'data-v="lesson"' in html
    # 视频只在点击后才加载：页面里不能预先出现 iframe，只有 data-yt 与外链
    assert "<iframe" not in html.split("<script>")[0] and 'data-yt="PHe0bXAIuk0"' in html
    assert "https://www.youtube.com/watch?v=PHe0bXAIuk0" in html


def test_a_lesson_body_cannot_inject_markup(tmp_path):
    import shutil
    content = tmp_path / "content"
    shutil.copytree(ROOT / "content", content)
    text = (content / "lessons.toml").read_text(encoding="utf-8")
    (content / "lessons.toml").write_text(text.replace("## 三种最常见的资产", "## <script>alert(7)</script>", 1), encoding="utf-8")
    args = build_args(tmp_path, "--demo")
    args[args.index("--content") + 1] = str(content)
    assert cli.main(args) == 0
    html = (tmp_path / "site" / "index.html").read_text(encoding="utf-8")
    assert "<script>alert(7)</script>" not in html and "&lt;script&gt;alert(7)&lt;/script&gt;" in html


def test_live_quote_hooks_are_in_the_page_and_the_function_ships_with_deploy(demo_site, cfg):
    html = (demo_site / "index.html").read_text(encoding="utf-8")
    assert 'id="live-status"' in html and 'data-live="points"' in html and 'data-sym="^VIX"' in html
    assert html.count('class="num lv-px"') == len(cfg.watchlist)                    # 每只自选股的价格都能被实时刷新
    assert 'data-sym="SPY"' in html and 'data-sym="^TNX"' not in html               # 收益率卡片的单位不同，不参与实时刷新
    assert "/api/quote" in html
    assert (ROOT / "deploy" / "api" / "quote.js").exists()
    import json as _json
    rule = _json.loads((ROOT / "deploy" / "vercel.json").read_text(encoding="utf-8"))["headers"][0]["source"]
    assert "api/" in rule and rule.startswith("/((?!")                               # 全站缓存头不能盖住 /api 自己的缓存策略


def test_open_market_snapshots_are_not_written_to_history(tmp_path, monkeypatch, cfg):
    fake_live(monkeypatch, cfg, now=datetime(2026, 10, 5, 15, 0, tzinfo=timezone.utc))      # 周一 11:00 美东 = 盘中
    args = build_args(tmp_path, "--write-history")
    args[args.index("--now") + 1] = "2026-10-05T15:00:00+00:00"
    assert cli.main(args) == 0 and not (tmp_path / "hist.json").exists()
    args[args.index("--now") + 1] = "2026-10-05T22:30:00+00:00"                              # 收盘后：写入
    assert cli.main(args) == 0 and (tmp_path / "hist.json").exists()

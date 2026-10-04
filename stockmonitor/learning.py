"""学习中心：加载并校验 content/*.toml，按“当天的行情信号”推荐学习内容。

content/tracks.toml    学习板块（日内 / 短线 / 长线 / 期权 / 风控 / 情绪 / 量化 / 宏观 / 基础）
content/courses.toml   资源目录（名校公开课、权威机构资料、频道、书）
content/glossary.toml  概念词典（页面上每个指标旁的 ⓘ）

标签（TAGS）是三方共用的“词汇表”：行情信号、资源、概念都用它挂钩，
所以今天出现“放量突破”，就能推荐到讲“突破”和“成交量”的内容。
"""
from __future__ import annotations

import tomllib
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

TAGS: dict[str, str] = {
    "moving-average": "均线", "trend": "趋势", "rsi": "RSI", "macd": "MACD", "bollinger": "布林带",
    "atr": "ATR/波幅", "adx": "ADX", "volume": "量价", "breakout": "突破", "gap": "缺口", "pivot": "关键价位",
    "candlestick": "K线形态", "momentum": "动量", "relative-strength": "相对强度", "stage": "趋势阶段",
    "trend-template": "趋势模板", "volatility": "波动率", "mean-reversion": "均值回归",
    "position-sizing": "仓位管理", "risk": "风险管理", "psychology": "交易心理", "behavioral": "行为金融",
    "vix": "VIX", "fear-greed": "恐惧贪婪", "breadth": "市场广度", "macro": "宏观", "credit": "信用与利率",
    "options": "期权", "fundamentals": "基本面", "valuation": "估值", "backtest": "回测",
    "market-structure": "市场结构", "etf": "ETF/指数投资", "portfolio": "组合配置", "regulation": "规则与监管",
    "technical-analysis": "技术分析", "day-trading": "日内交易", "swing-trading": "波段交易",
}
KINDS = {"course": "课程", "video": "视频", "article": "文章", "tool": "工具", "book": "书"}
LEVELS = ("入门", "进阶", "高级")
COSTS = ("免费", "免费旁听", "部分付费", "需购买")
STYLE_TRACK = {"day": "day", "swing": "swing", "long": "long"}


class CatalogError(ValueError):
    """内容文件有误；消息指明是哪个文件的哪一条。"""


@dataclass(frozen=True)
class Track:
    id: str
    name: str
    icon: str
    tagline: str
    horizon: str
    difficulty: str
    blurb: str
    learn: tuple[str, ...]
    reality: str = ""
    rules: str = ""


@dataclass(frozen=True)
class Resource:
    id: str
    title: str
    provider: str
    kind: str
    url: str
    tracks: tuple[str, ...]
    level: str
    cost: str
    lang: str
    tags: tuple[str, ...]
    why: str
    duration: str = ""
    caution: str = ""
    verified: str = ""
    order: int = 0


@dataclass(frozen=True)
class Concept:
    id: str
    term: str
    en: str
    summary: str
    read: str
    pitfall: str
    tags: tuple[str, ...]
    formula: str = ""
    link: str = ""


@dataclass
class Catalog:
    tracks: list[Track] = field(default_factory=list)
    resources: list[Resource] = field(default_factory=list)
    concepts: list[Concept] = field(default_factory=list)

    def track(self, track_id: str) -> Track:
        return next(t for t in self.tracks if t.id == track_id)

    def resource(self, rid: str) -> Resource | None:
        return next((r for r in self.resources if r.id == rid), None)

    def concept(self, cid: str) -> Concept | None:
        return next((c for c in self.concepts if c.id == cid), None)


def _req(d: dict[str, Any], key: str, where: str) -> Any:
    if key not in d or d[key] in ("", None):
        raise CatalogError(f"{where} 缺少字段 {key}")
    return d[key]


def _check_url(url: str, where: str) -> None:
    if url and not url.startswith(("http://", "https://")):
        raise CatalogError(f"{where} 的链接必须以 http:// 或 https:// 开头：{url!r}")


def _check_tags(tags: list[str], where: str) -> tuple[str, ...]:
    bad = [t for t in tags if t not in TAGS]
    if bad:
        raise CatalogError(f"{where} 用了未登记的标签 {bad}（登记在 stockmonitor/learning.py 的 TAGS）")
    return tuple(tags)


def load_catalog(content_dir: str | Path = "content") -> Catalog:
    base = Path(content_dir)

    def read(name: str) -> dict[str, Any]:
        try:
            return tomllib.loads((base / name).read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError) as exc:
            raise CatalogError(f"读取 {base / name} 失败：{exc}") from exc

    cat = Catalog()
    seen: set[str] = set()
    for raw in read("tracks.toml").get("track", []):
        tid = _req(raw, "id", "tracks.toml")
        where = f"tracks.toml · {tid}"
        if tid in seen:
            raise CatalogError(f"{where} id 重复")
        seen.add(tid)
        cat.tracks.append(Track(
            id=tid, name=_req(raw, "name", where), icon=raw.get("icon", ""), tagline=_req(raw, "tagline", where),
            horizon=_req(raw, "horizon", where), difficulty=_req(raw, "difficulty", where), blurb=_req(raw, "blurb", where),
            learn=tuple(_req(raw, "learn", where)), reality=raw.get("reality", ""), rules=raw.get("rules", "")))
    track_ids = {t.id for t in cat.tracks}

    seen = set()
    for i, raw in enumerate(read("courses.toml").get("resource", [])):
        rid = _req(raw, "id", "courses.toml")
        where = f"courses.toml · {rid}"
        if rid in seen:
            raise CatalogError(f"{where} id 重复")
        seen.add(rid)
        kind, level, cost = _req(raw, "kind", where), _req(raw, "level", where), _req(raw, "cost", where)
        if kind not in KINDS:
            raise CatalogError(f"{where} 的 kind={kind!r} 不合法，可选 {list(KINDS)}")
        if level not in LEVELS:
            raise CatalogError(f"{where} 的 level={level!r} 不合法，可选 {list(LEVELS)}")
        if cost not in COSTS:
            raise CatalogError(f"{where} 的 cost={cost!r} 不合法，可选 {list(COSTS)}")
        url = raw.get("url", "")
        _check_url(url, where)
        if not url and kind != "book" and raw.get("provider") != "本仓库":
            raise CatalogError(f"{where} 缺少 url（只有图书和本仓库内容可以留空）")
        tracks = tuple(_req(raw, "tracks", where))
        missing = [t for t in tracks if t not in track_ids]
        if missing:
            raise CatalogError(f"{where} 挂靠了不存在的板块 {missing}")
        cat.resources.append(Resource(
            id=rid, title=_req(raw, "title", where), provider=_req(raw, "provider", where), kind=kind, url=url,
            tracks=tracks, level=level, cost=cost, lang=raw.get("lang", "en"),
            tags=_check_tags(list(_req(raw, "tags", where)), where), why=_req(raw, "why", where),
            duration=raw.get("duration", ""), caution=raw.get("caution", ""), verified=raw.get("verified", ""), order=i))

    seen = set()
    for raw in read("glossary.toml").get("concept", []):
        cid = _req(raw, "id", "glossary.toml")
        where = f"glossary.toml · {cid}"
        if cid in seen:
            raise CatalogError(f"{where} id 重复")
        seen.add(cid)
        link = raw.get("link", "")
        _check_url(link, where)
        cat.concepts.append(Concept(
            id=cid, term=_req(raw, "term", where), en=raw.get("en", ""), summary=_req(raw, "summary", where),
            read=_req(raw, "read", where), pitfall=_req(raw, "pitfall", where),
            tags=_check_tags(list(_req(raw, "tags", where)), where), formula=raw.get("formula", ""), link=link))
    return cat


# ---------------------------------------------------------------- 输出给页面

def resource_dict(r: Resource) -> dict[str, Any]:
    return {
        "id": r.id, "title": r.title, "provider": r.provider, "kind": r.kind, "kind_zh": KINDS[r.kind], "url": r.url,
        "tracks": list(r.tracks), "level": r.level, "cost": r.cost, "lang": r.lang, "duration": r.duration,
        "tags": [{"id": t, "name": TAGS[t]} for t in r.tags], "why": r.why, "caution": r.caution, "verified": r.verified,
    }


def concept_dict(c: Concept) -> dict[str, Any]:
    return {"id": c.id, "term": c.term, "en": c.en, "summary": c.summary, "formula": c.formula, "read": c.read,
            "pitfall": c.pitfall, "link": c.link, "tags": [{"id": t, "name": TAGS[t]} for t in c.tags]}


def track_paths(cat: Catalog) -> list[dict[str, Any]]:
    """每个板块的学习路径：按 入门 → 进阶 → 高级 分阶段，阶段内保持目录里的顺序。"""
    out = []
    for t in cat.tracks:
        items = [r for r in cat.resources if t.id in r.tracks]
        stages = []
        for level in LEVELS:
            # 阶段内：免费的线上资源在前，需要购买的书放后面；同类保持目录里的顺序
            ranked = sorted((r for r in items if r.level == level),
                            key=lambda r: (r.kind == "book", r.cost not in ("免费", "免费旁听"), r.order))
            group = [resource_dict(r) for r in ranked]
            if group:
                stages.append({"level": level, "items": group})
        out.append({
            "id": t.id, "name": t.name, "icon": t.icon, "tagline": t.tagline, "horizon": t.horizon,
            "difficulty": t.difficulty, "blurb": t.blurb, "learn": list(t.learn), "reality": t.reality, "rules": t.rules,
            "stages": stages, "count": len(items),
        })
    return out


# ---------------------------------------------------------------- 推荐

def tag_weights_from_events(events: list[dict[str, Any]], extra: dict[str, float] | None = None) -> dict[str, float]:
    """把当天各股票的事件汇总成“标签权重”：严重度越高、出现次数越多，权重越大。"""
    w: Counter[str] = Counter()
    for e in events:
        for tag in e.get("tags", []):
            w[tag] += float(e.get("sev", 1))
    for tag, v in (extra or {}).items():
        w[tag] += v
    return dict(w)


def recommend(cat: Catalog, weights: dict[str, float], styles: tuple[str, ...], *, limit: int = 6) -> list[dict[str, Any]]:
    """给当天的信号推荐资源：标签匹配度为主，兼顾你关注的风格、难度（偏入门）、成本与核实状态。"""
    style_tracks = {STYLE_TRACK[s] for s in styles if s in STYLE_TRACK}
    scored: list[tuple[float, int, Resource, list[str]]] = []
    for r in cat.resources:
        hits = [t for t in r.tags if weights.get(t, 0) > 0]
        match = sum(weights[t] for t in hits)
        if match <= 0:
            continue
        score = match
        score += 1.0 * len(style_tracks & set(r.tracks))
        score += 0.4 if r.level == "入门" else (0.2 if r.level == "进阶" else 0.0)
        score += 0.3 if r.cost in ("免费", "免费旁听") else -0.6
        score -= 1.0 if r.kind == "book" else 0.0   # 日常推荐优先免费的线上内容，书留给学习路径
        score += 0.2 if r.verified else 0.0
        scored.append((score, -r.order, r, hits))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    out = []
    for score, _, r, hits in scored[:limit]:
        d = resource_dict(r)
        d["matched"] = [{"id": t, "name": TAGS[t]} for t in hits]
        d["score"] = round(score, 1)
        out.append(d)
    return out


def daily_lesson(cat: Catalog, today: date, weights: dict[str, float], reason_for: dict[str, str] | None = None) -> dict[str, Any]:
    """每日一课：挑出与当天信号最相关的概念；没有信号时按日期轮换，保证每天都有内容。"""
    reason_for = reason_for or {}
    best: tuple[float, Concept] | None = None
    for c in cat.concepts:
        score = sum(weights.get(t, 0) for t in c.tags)
        if score > 0 and (best is None or score > best[0]):
            best = (score, c)
    if best is not None:
        concept, trigger = best[1], max((t for t in best[1].tags if weights.get(t, 0) > 0), key=lambda t: weights[t])
        reason = reason_for.get(trigger, f"今天的信号里“{TAGS[trigger]}”出现得最多")
    else:
        concept = cat.concepts[today.toordinal() % len(cat.concepts)]
        trigger, reason = "", "今天没有突出的信号，按日期轮换一个概念"
    related = [
        r for r in cat.resources if set(r.tags) & set(concept.tags) and r.cost in ("免费", "免费旁听") and r.kind != "book"
    ]
    related.sort(key=lambda r: (-len(set(r.tags) & set(concept.tags)), bool(r.verified) is False, r.order))
    return {
        "concept": concept_dict(concept), "reason": reason, "trigger": trigger,
        "resource": resource_dict(related[0]) if related else None,
    }

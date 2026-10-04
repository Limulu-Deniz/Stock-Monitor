"""新闻标题（RSS）：Yahoo Finance 个股 RSS 为主，Google News 搜索 RSS 兜底。

只取标题、来源、时间和链接，不抓正文。每条标题用 lexicon 打情绪分。
安全：RSS 来自第三方，当不可信输入处理——拒绝带 DOCTYPE/ENTITY 的 XML（防实体膨胀攻击），
链接只接受 http/https（防 javascript: 注入），页面渲染时再由模板转义。
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

from .. import lexicon
from ..models import Headline
from .http import FetchError, Http

YAHOO_RSS = "https://feeds.finance.yahoo.com/rss/2.0/headline"
GOOGLE_RSS = "https://news.google.com/rss/search"


def safe_link(url: str) -> str:
    try:
        return url if urlsplit(url).scheme in ("http", "https") else ""
    except ValueError:
        return ""


def _norm_title(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", title.lower())


def parse_rss(xml_text: str, *, strip_source_suffix: bool = False) -> list[Headline]:
    if "<!ENTITY" in xml_text or "<!DOCTYPE" in xml_text:
        raise FetchError("RSS 含有 DOCTYPE/ENTITY，已拒绝解析")
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise FetchError(f"RSS 解析失败：{exc}") from exc
    out: list[Headline] = []
    for item in root.iter("item"):
        title = " ".join((item.findtext("title") or "").split())
        if not title:
            continue
        source_el = item.find("source")
        source = " ".join((source_el.text or "").split()) if source_el is not None and source_el.text else ""
        if strip_source_suffix:
            if source and title.endswith(f" - {source}"):
                title = title[: -len(source) - 3]
            elif not source and " - " in title:
                head, tail = title.rsplit(" - ", 1)
                if 0 < len(tail) <= 40:
                    title, source = head, tail
        published = None
        raw = item.findtext("pubDate")
        if raw:
            try:
                published = parsedate_to_datetime(raw)
                if published.tzinfo is None:
                    published = published.replace(tzinfo=timezone.utc)
            except (TypeError, ValueError):
                published = None
        out.append(Headline(title=title, link=safe_link((item.findtext("link") or "").strip()),
                            source=source, published=published))
    return out


def select(headlines: list[Headline], now: datetime, *, limit: int = 8, max_age_hours: int = 96) -> list[Headline]:
    """去重、剔除过旧的、按时间倒序取前 limit 条，并打情绪分。"""
    cutoff = now - timedelta(hours=max_age_hours)
    seen: set[str] = set()
    fresh: list[Headline] = []
    for h in headlines:
        if h.published is not None and h.published < cutoff:
            continue
        key = _norm_title(h.title)
        if not key or key in seen:
            continue
        seen.add(key)
        fresh.append(h)
    fresh.sort(key=lambda h: h.published or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    return [replace(h, score=round(lexicon.score_headline(h.title), 3)) for h in fresh[:limit]]


def fetch_yahoo(http: Http, symbol: str) -> list[Headline]:
    resp = http.get(YAHOO_RSS, params={"s": symbol, "region": "US", "lang": "en-US"})
    return parse_rss(resp.text)


def fetch_google(http: Http, query: str) -> list[Headline]:
    q = f"{query} when:3d" if "when:" not in query else query
    resp = http.get(GOOGLE_RSS, params={"q": q, "hl": "en-US", "gl": "US", "ceid": "US:en"})
    return parse_rss(resp.text, strip_source_suffix=True)


def google_query_for(symbol: str, query: str = "") -> str:
    return query or f"{symbol} stock"


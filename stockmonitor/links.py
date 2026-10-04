"""学习资源的“链接体检”：定期检查目录里每个网址还能不能打开，结果写进 data/link_status.json。

状态：ok（200）· dead（404/410，页面已不存在）· blocked（401/403/405/429 等，站点拒绝机器人，不代表失效）· error（超时/5xx）。
页面上只对 dead 的资源亮出“链接可能已失效”，其余不打扰。
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .learning import Catalog
from .providers.http import FetchError, Http

BLOCKED = {401, 403, 405, 406, 429, 451, 999}
DEAD = {404, 410}


def collect(cat: Catalog) -> dict[str, list[str]]:
    """url → 引用它的资源/概念 id。"""
    out: dict[str, list[str]] = {}
    for r in cat.resources:
        if r.url:
            out.setdefault(r.url, []).append(r.id)
    for c in cat.concepts:
        if c.link:
            out.setdefault(c.link, []).append(f"concept:{c.id}")
    return out


def classify(status: int | None, ok: bool) -> str:
    if ok:
        return "ok"
    if status in DEAD:
        return "dead"
    if status in BLOCKED:
        return "blocked"
    return "error"


def check(http: Http, urls: dict[str, list[str]], now: datetime | None = None) -> dict[str, Any]:
    results: dict[str, dict[str, Any]] = {}
    for url, ids in urls.items():
        try:
            resp = http.get(url)
            state, status, note = classify(resp.status_code, True), resp.status_code, ""
        except FetchError as exc:
            state, status, note = classify(exc.status, False), exc.status, str(exc)
        results[url] = {"state": state, "status": status, "note": note, "ids": ids}
    return {"checked": (now or datetime.now(timezone.utc)).isoformat(), "results": results}


def save(path: str | Path, status: dict[str, Any]) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(status, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def load(path: str | Path) -> dict[str, Any]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data.get("results"), dict) else {}
    except (OSError, ValueError, AttributeError):
        return {}


def state_by_url(status: dict[str, Any]) -> dict[str, str]:
    return {u: r.get("state", "") for u, r in (status.get("results") or {}).items()}


def summary(status: dict[str, Any]) -> dict[str, int]:
    counts = {"ok": 0, "dead": 0, "blocked": 0, "error": 0}
    for r in (status.get("results") or {}).values():
        counts[r.get("state", "error")] = counts.get(r.get("state", "error"), 0) + 1
    return counts

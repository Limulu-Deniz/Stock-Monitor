"""财经新闻标题的词典情绪打分（-1..+1）。

这是一个刻意保持简单、可解释的基线：短语优先、单词其次、带否定翻转，
得分 = tanh(命中权重之和 / 3)。优点是零依赖、结果可复现、你能看懂每一分从哪来；
缺点是不懂语境和反讽——所以页面上始终展示原标题，让你自己判断。
需要更高精度时，可以把 score_headline 换成 FinBERT 之类的模型（接口不变）。
"""
from __future__ import annotations

import math
import re

POS_THRESHOLD = 0.15
NEG_THRESHOLD = -0.15

# 短语：优先匹配，匹配后从文本里剔除，避免被单词规则重复计分
PHRASES: dict[str, float] = {
    # 正面
    "beats estimates": 2, "beat estimates": 2, "beats expectations": 2, "beat expectations": 2,
    "tops estimates": 2, "top estimates": 2, "better-than-expected": 2, "better than expected": 2,
    "above expectations": 2, "raises guidance": 2.5, "raises forecast": 2.5, "raises outlook": 2.5,
    "lifts guidance": 2.5, "lifts outlook": 2.5, "raises its forecast": 2.5, "record high": 2,
    "all-time high": 2, "52-week high": 1.5, "price target raised": 1.5, "raises price target": 1.5,
    "upgraded to buy": 2, "upgraded to outperform": 2, "share buyback": 1.5, "stock buyback": 1.5,
    "share repurchase": 1.5, "dividend increase": 1.5, "dividend hike": 1.5, "raises dividend": 1.5,
    "rate cut": 1, "rate cuts": 1, "fda approval": 2, "approved by fda": 2, "wins contract": 1.5,
    "strong demand": 1.5, "record revenue": 2, "record profit": 2, "record earnings": 2,
    # 负面
    "misses estimates": -2, "missed estimates": -2, "miss estimates": -2, "misses expectations": -2,
    "falls short": -2, "worse-than-expected": -2, "worse than expected": -2, "below expectations": -2,
    "cuts guidance": -2.5, "lowers guidance": -2.5, "cuts forecast": -2.5, "lowers forecast": -2.5,
    "cuts outlook": -2.5, "lowers outlook": -2.5, "slashes forecast": -2.5, "profit warning": -2.5,
    "job cuts": -2, "price cuts": -1, "record low": -2, "52-week low": -1.5, "price target cut": -1.5,
    "lowers price target": -1.5, "cuts price target": -1.5, "downgraded to sell": -2,
    "downgraded to underperform": -2, "sec investigation": -2.5, "class action": -1.5,
    "data breach": -2, "short seller": -1, "going concern": -3, "rate hike": -1, "rate hikes": -1,
    "trade war": -1.5, "supply chain disruption": -1.5, "sell-off": -1.5, "weak demand": -1.5,
}

WORDS: dict[str, float] = {
    # 正面
    "surge": 2, "surges": 2, "surged": 2, "soar": 2, "soars": 2, "soared": 2, "rally": 1.5, "rallies": 1.5,
    "rallied": 1.5, "jump": 1.5, "jumps": 1.5, "jumped": 1.5, "gain": 1, "gains": 1, "gained": 1, "rise": 1,
    "rises": 1, "rose": 1, "rising": 1, "climb": 1, "climbs": 1, "climbed": 1, "advance": 1, "advances": 1,
    "rebound": 1.5, "rebounds": 1.5, "rebounded": 1.5, "recover": 1, "recovers": 1, "recovery": 1,
    "strong": 1, "stronger": 1, "strength": 1, "robust": 1.5, "growth": 1, "grows": 1, "growing": 1,
    "profit": 1, "profits": 1, "profitable": 1.5, "upbeat": 1.5, "optimism": 1.5, "optimistic": 1.5,
    "bullish": 2, "outperform": 2, "outperforms": 2, "upgrade": 2, "upgrades": 2, "upgraded": 2,
    "boost": 1.5, "boosts": 1.5, "boosted": 1.5, "win": 1, "wins": 1, "won": 1, "beat": 1.5, "beats": 1.5,
    "tops": 1.5, "record": 1, "expands": 1, "expansion": 1, "approval": 1.5, "approves": 1.5, "approved": 1.5,
    "breakthrough": 2, "partnership": 1, "launches": 0.5, "innovative": 1, "accelerates": 1.5,
    "momentum": 1, "demand": 0.5, "buyback": 1.5, "dividend": 0.5, "tailwind": 1.5,
    # 负面
    "fall": -1, "falls": -1, "fell": -1, "falling": -1, "drop": -1, "drops": -1, "dropped": -1,
    "decline": -1, "declines": -1, "declined": -1, "slump": -2, "slumps": -2, "slumped": -2,
    "plunge": -2.5, "plunges": -2.5, "plunged": -2.5, "tumble": -2, "tumbles": -2, "tumbled": -2,
    "sink": -2, "sinks": -2, "sank": -2, "slide": -1.5, "slides": -1.5, "slid": -1.5, "selloff": -1.5,
    "crash": -3, "crashes": -3, "crashed": -3, "loss": -1.5, "losses": -1.5, "lose": -1, "loses": -1,
    "lost": -1, "weak": -1.5, "weaker": -1.5, "weakness": -1.5, "miss": -2, "misses": -2, "missed": -2,
    "cut": -1, "cuts": -1, "slash": -2, "slashes": -2, "downgrade": -2, "downgrades": -2, "downgraded": -2,
    "bearish": -2, "underperform": -2, "underperforms": -2, "concern": -1, "concerns": -1, "fear": -1.5,
    "fears": -1.5, "worry": -1, "worries": -1, "warn": -1.5, "warns": -1.5, "warning": -1.5, "warned": -1.5,
    "probe": -1.5, "investigation": -1.5, "investigate": -1.5, "lawsuit": -1.5, "sue": -1, "sues": -1,
    "sued": -1.5, "fine": -1, "fined": -1.5, "recall": -2, "recalls": -2, "delay": -1, "delays": -1,
    "delayed": -1, "halt": -1.5, "halts": -1.5, "halted": -1.5, "ban": -1.5, "bans": -1.5, "banned": -1.5,
    "tariff": -1, "tariffs": -1, "slowdown": -1.5, "recession": -2, "layoff": -2, "layoffs": -2,
    "bankruptcy": -3, "bankrupt": -3, "default": -2.5, "uncertainty": -1, "shortfall": -1.5, "resigns": -1,
    "resignation": -1, "scandal": -2, "hack": -1.5, "hacked": -1.5, "breach": -1.5, "fraud": -3,
    "headwind": -1.5, "headwinds": -1.5, "volatile": -0.5, "turmoil": -1.5, "struggle": -1.5,
    "struggles": -1.5, "plummet": -2.5, "plummets": -2.5, "dive": -1.5, "dives": -1.5, "tank": -2,
    "tanks": -2, "sinking": -2, "pressure": -0.5, "overvalued": -1,
}

NEGATORS = {"not", "no", "never", "without", "fails", "failed", "fail", "unable", "isn't", "wasn't",
            "won't", "doesn't", "didn't", "hasn't", "haven't", "cannot", "can't", "unlikely"}

_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9'’\-]*")


def _normalize(text: str) -> str:
    return text.lower().replace("’", "'")


def _negated(tokens_before: list[str]) -> bool:
    return any(w in NEGATORS for w in tokens_before[-3:])


def raw_score(text: str) -> float:
    """命中权重之和（未归一化）。短语和单词都支持“前 3 个词内出现否定词则翻转”。"""
    s = _normalize(text)
    total = 0.0
    # 短语：长的优先；命中后用等长空格抹掉（保持位置不变），避免被单词规则重复计分
    for phrase in sorted(PHRASES, key=len, reverse=True):
        start = 0
        while (idx := s.find(phrase, start)) >= 0:
            weight = PHRASES[phrase]
            if _negated(_TOKEN_RE.findall(s[:idx])):
                weight = -0.7 * weight
            total += weight
            s = s[:idx] + " " * len(phrase) + s[idx + len(phrase) :]
            start = idx + len(phrase)
    tokens = _TOKEN_RE.findall(s)
    for i, tok in enumerate(tokens):
        weight = WORDS.get(tok)
        if weight is None:
            continue
        if _negated(tokens[max(0, i - 3) : i]):
            weight = -0.7 * weight  # 否定翻转并略微减弱
        total += weight
    return total


def score_headline(text: str) -> float:
    """标题情绪分，范围 (-1, +1)：tanh(权重和 / 3)。"""
    return math.tanh(raw_score(text) / 3.0)


def label_for(score: float) -> tuple[str, str]:
    if score >= POS_THRESHOLD:
        return "正面", "pos"
    if score <= NEG_THRESHOLD:
        return "负面", "neg"
    return "中性", "neu"


def summarize(scores: list[float]) -> dict[str, object]:
    """一组标题的汇总：正/中/负条数、平均分、档位。条数为 0 时明确标 n=0，而不是当作中性。"""
    n = len(scores)
    if n == 0:
        return {"n": 0, "pos": 0, "neu": 0, "neg": 0, "mean": None, "label": "无数据", "key": "na"}
    pos = sum(1 for s in scores if s >= POS_THRESHOLD)
    neg = sum(1 for s in scores if s <= NEG_THRESHOLD)
    mean = sum(scores) / n
    label, key = label_for(mean)
    return {"n": n, "pos": pos, "neu": n - pos - neg, "neg": neg, "mean": round(mean, 3), "label": label, "key": key}

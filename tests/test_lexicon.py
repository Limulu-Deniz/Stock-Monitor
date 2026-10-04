from __future__ import annotations

import pytest

from stockmonitor import lexicon as lx

POSITIVE = [
    "Apple beats estimates as iPhone demand surges",
    "Nvidia raises guidance after record revenue",
    "Tesla stock soars to all-time high on strong deliveries",
    "Analyst upgrades Microsoft to buy, lifts price target",
    "Amazon shares jump after FDA approval of pharmacy unit expansion",
    "Fed signals rate cuts, stocks rally",
]
NEGATIVE = [
    "Intel misses estimates, cuts guidance",
    "Boeing plunges as SEC investigation widens",
    "Meta faces class action lawsuit over data breach",
    "Stock tumbles after profit warning and layoffs",
    "Analyst downgrades Netflix, lowers price target",
    "Retailer files for bankruptcy amid weak demand",
]
NEUTRAL = [
    "Apple to hold product event on Tuesday",
    "Microsoft announces new board member",
    "Tesla opens new showroom in Texas",
]


@pytest.mark.parametrize("headline", POSITIVE)
def test_positive_headlines(headline):
    assert lx.score_headline(headline) >= lx.POS_THRESHOLD, headline


@pytest.mark.parametrize("headline", NEGATIVE)
def test_negative_headlines(headline):
    assert lx.score_headline(headline) <= lx.NEG_THRESHOLD, headline


@pytest.mark.parametrize("headline", NEUTRAL)
def test_neutral_headlines(headline):
    assert lx.NEG_THRESHOLD < lx.score_headline(headline) < lx.POS_THRESHOLD, headline


def test_negation_flips_sign():
    assert lx.score_headline("Stock fails to rally") < 0
    assert lx.score_headline("Company does not beat estimates") < 0
    assert lx.score_headline("Stock rallies") > 0


def test_phrase_is_not_double_counted():
    # “beats estimates” 作为短语只计一次，不会再叠加单词 beats
    assert lx.raw_score("beats estimates") == pytest.approx(2.0)


def test_score_is_bounded_and_symmetric():
    big = "surge soar rally jump surge soar rally jump"
    assert 0.9 < lx.score_headline(big) < 1.0
    assert lx.score_headline("") == 0.0


def test_summarize_counts_and_empty():
    s = lx.summarize([0.8, 0.5, 0.0, -0.4])
    assert (s["n"], s["pos"], s["neu"], s["neg"]) == (4, 2, 1, 1)
    assert s["key"] == "pos"
    empty = lx.summarize([])
    assert empty["n"] == 0 and empty["mean"] is None and empty["key"] == "na"

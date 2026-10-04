from __future__ import annotations

import pytest

from stockmonitor.config import ConfigError, parse_config


def base(**extra):
    data = {"watchlist": [{"symbol": "aapl", "name": "苹果"}, "MSFT"]}
    data.update(extra)
    return data


def test_shipped_config_is_valid(cfg):
    assert len(cfg.watchlist) == 20
    assert cfg.benchmark == "SPY"
    assert {"^VIX", "SPY", "TLT", "HYG", "XLK"} <= set(cfg.all_symbols())
    assert cfg.watchlist[0].symbol == "AAPL"  # 统一成大写


def test_defaults_and_normalization():
    c = parse_config(base())
    assert [i.symbol for i in c.watchlist] == ["AAPL", "MSFT"]
    assert c.styles == ("day", "swing", "long")
    assert c.price_colors == "us" and c.news and c.cnn_fear_greed


def test_universe_dedupes_and_excludes_non_equities(cfg):
    u = cfg.universe()
    assert len(u) == len(set(u))
    assert "^VIX" not in u and "TLT" not in u and "AAPL" in u and "XLK" in u


def test_duplicate_symbols_are_collapsed():
    c = parse_config(base(watchlist=["AAPL", "aapl", {"symbol": "AAPL"}]))
    assert len(c.watchlist) == 1


@pytest.mark.parametrize("bad", ["AA PL", "", "A" * 20, "AAPL;rm", "../x"])
def test_invalid_symbols_rejected(bad):
    with pytest.raises(ConfigError):
        parse_config({"watchlist": [{"symbol": bad}]})


def test_watchlist_under_a_table_header_gets_a_helpful_error(tmp_path):
    from stockmonitor.config import load_config

    p = tmp_path / "bad.toml"
    p.write_text('[general]\ntitle = "x"\nwatchlist = [{ symbol = "AAPL" }]\n', encoding="utf-8")
    with pytest.raises(ConfigError, match=r"\[general\].*最前面"):
        load_config(p)


def test_toml_syntax_error_is_reported_in_chinese(tmp_path):
    from stockmonitor.config import load_config

    p = tmp_path / "broken.toml"
    p.write_text("watchlist = [", encoding="utf-8")
    with pytest.raises(ConfigError, match="语法错误"):
        load_config(p)


def test_empty_watchlist_rejected():
    with pytest.raises(ConfigError, match="watchlist"):
        parse_config({"watchlist": []})


def test_bad_style_and_color_rejected():
    with pytest.raises(ConfigError, match="style"):
        parse_config(base(watchlist=[{"symbol": "AAPL", "style": "hodl"}]))
    with pytest.raises(ConfigError, match="price_colors"):
        parse_config(base(display={"price_colors": "rainbow"}))
    with pytest.raises(ConfigError, match="styles"):
        parse_config(base(general={"styles": ["day", "yolo"]}))


def test_watchlist_size_limit():
    with pytest.raises(ConfigError, match="最多"):
        parse_config({"watchlist": [f"T{i}" for i in range(81)]})


def test_market_override_merges_with_defaults():
    c = parse_config(base(market={"benchmark": "qqq"}))
    assert c.benchmark == "QQQ"
    assert len(c.sectors) == 11

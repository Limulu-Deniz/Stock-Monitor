from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from stockmonitor.config import load_config
from stockmonitor.providers import demo

ROOT = Path(__file__).resolve().parent.parent
NOW = datetime(2026, 10, 4, 12, 0, tzinfo=timezone.utc)  # 一个固定的“当前时间”，保证测试可复现


@pytest.fixture(scope="session")
def cfg():
    return load_config(ROOT / "config.toml")


@pytest.fixture(scope="session")
def bundle(cfg):
    """整套演示数据只生成一次，所有测试共用。"""
    return demo.generate(cfg, NOW)

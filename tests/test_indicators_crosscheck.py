"""与第三方库 `ta`（bukosabino/ta）做独立交叉验证。

两边种子/起算约定略有不同（比如 EMA 的种子），所以只比较“预热”之后的读数——
递推指标的差异会按 (1-α)^k 指数衰减，几百根之后应该在小数点后很多位一致。
没装 pandas/ta 时整个文件自动跳过。
"""
from __future__ import annotations

import pytest

pd = pytest.importorskip("pandas")
ta = pytest.importorskip("ta")

from stockmonitor import indicators as ind  # noqa: E402

from .helpers import make_bars  # noqa: E402

WARMUP = 250


@pytest.fixture(scope="module")
def frame():
    bars = make_bars(700, seed=11, vol=0.02)
    df = pd.DataFrame(
        {
            "open": [b.o for b in bars], "high": [b.h for b in bars], "low": [b.l for b in bars],
            "close": [b.c for b in bars], "volume": [b.v for b in bars],
        }
    )
    return bars, df


def _tail(values, k=50):
    return [v for v in values[-k:]]


def test_sma_matches(frame):
    bars, df = frame
    mine = ind.sma([b.c for b in bars], 50)
    ref = ta.trend.SMAIndicator(df["close"], 50).sma_indicator().tolist()
    assert _tail(mine) == pytest.approx(_tail(ref), rel=1e-9)


def test_ema_matches_after_warmup(frame):
    bars, df = frame
    mine = ind.ema([b.c for b in bars], 21)
    ref = ta.trend.EMAIndicator(df["close"], 21).ema_indicator().tolist()
    assert _tail(mine) == pytest.approx(_tail(ref), rel=1e-7)


def test_rsi_matches_after_warmup(frame):
    bars, df = frame
    mine = ind.rsi([b.c for b in bars], 14)
    ref = ta.momentum.RSIIndicator(df["close"], 14).rsi().tolist()
    assert _tail(mine) == pytest.approx(_tail(ref), abs=1e-4)


def test_macd_matches_after_warmup(frame):
    bars, df = frame
    line, sig, hist = ind.macd([b.c for b in bars])
    m = ta.trend.MACD(df["close"])
    assert _tail(line) == pytest.approx(_tail(m.macd().tolist()), abs=1e-5)
    assert _tail(sig) == pytest.approx(_tail(m.macd_signal().tolist()), abs=1e-5)
    assert _tail(hist) == pytest.approx(_tail(m.macd_diff().tolist()), abs=1e-5)


def test_bollinger_matches(frame):
    bars, df = frame
    mid, up, lo = ind.bollinger([b.c for b in bars], 20, 2.0)
    bb = ta.volatility.BollingerBands(df["close"], 20, 2)
    assert _tail(mid) == pytest.approx(_tail(bb.bollinger_mavg().tolist()), rel=1e-9)
    assert _tail(up) == pytest.approx(_tail(bb.bollinger_hband().tolist()), rel=1e-9)
    assert _tail(lo) == pytest.approx(_tail(bb.bollinger_lband().tolist()), rel=1e-9)


def test_atr_matches_after_warmup(frame):
    bars, df = frame
    mine = ind.atr([b.h for b in bars], [b.l for b in bars], [b.c for b in bars], 14)
    ref = ta.volatility.AverageTrueRange(df["high"], df["low"], df["close"], 14).average_true_range().tolist()
    assert _tail(mine) == pytest.approx(_tail(ref), rel=1e-4)


def test_adx_matches_after_warmup(frame):
    bars, df = frame
    a, pdi, mdi = ind.adx([b.h for b in bars], [b.l for b in bars], [b.c for b in bars], 14)
    ref = ta.trend.ADXIndicator(df["high"], df["low"], df["close"], 14)
    assert _tail(a) == pytest.approx(_tail(ref.adx().tolist()), abs=0.05)
    assert _tail(pdi) == pytest.approx(_tail(ref.adx_pos().tolist()), abs=0.05)
    assert _tail(mdi) == pytest.approx(_tail(ref.adx_neg().tolist()), abs=0.05)


def test_stochastic_matches(frame):
    bars, df = frame
    k, d = ind.stochastic([b.h for b in bars], [b.l for b in bars], [b.c for b in bars], 14, 3, 3)
    st = ta.momentum.StochasticOscillator(df["high"], df["low"], df["close"], 14, 3)
    # ta 的 stoch() 是未平滑的原始 %K；这里比较 “慢速 %D = 3 日均线(慢速 K)” 的第一层平滑
    raw = st.stoch().tolist()
    mine_slow_k = ind.sma(raw, 3)
    assert _tail(k) == pytest.approx(_tail(mine_slow_k), rel=1e-9)
    assert _tail(d) == pytest.approx(_tail(ind.sma(mine_slow_k, 3)), rel=1e-9)


def test_obv_matches(frame):
    bars, df = frame
    mine = ind.obv([b.c for b in bars], [b.v for b in bars])
    ref = ta.volume.OnBalanceVolumeIndicator(df["close"], df["volume"]).on_balance_volume().tolist()
    # ta 的 OBV 起点约定不同（首根计入成交量），差值应为常数
    diffs = {round(a - b, 3) for a, b in zip(mine[-100:], ref[-100:])}
    assert len(diffs) == 1

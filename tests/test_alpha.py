import numpy as np
import pandas as pd

from quant.alpha.price_vol import Momentum, Reversal, Volatility


def _bars(n: int = 60) -> pd.DataFrame:
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    close = pd.Series(np.linspace(100, 160, n), index=idx)
    return pd.DataFrame(
        {"ts": idx, "open": close, "high": close, "low": close, "close": close, "volume": 1.0}
    ).reset_index(drop=True)


def test_momentum_positive_trend() -> None:
    f = Momentum(window=10)
    s = f(_bars())
    assert s.name == "momentum_10"
    assert s.dropna().iloc[-1] > 0


def test_reversal_sign() -> None:
    f = Reversal(window=5)
    s = f(_bars())
    assert s.dropna().iloc[-1] < 0  # uptrend -> reversal factor is negative


def test_volatility_nonneg() -> None:
    f = Volatility(window=10)
    s = f(_bars())
    assert (s.dropna() >= 0).all()

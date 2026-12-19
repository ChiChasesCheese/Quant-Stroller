"""Top-detection states (top escape qs-tp1/tp2/tp3): market-level [0,1] risk scalars.

Each state maps its axis primitive into the ``TopOverlay`` contract: a
``(dates,)`` scalar in [0,1], 0 = risk-on, 1 = top/stand-down, emitted
contemporaneous, PIT death line inherited from the primitive.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.top_states.funding_saturation import funding_saturation_state
from quant.alpha.top_states.issuance_supply import issuance_supply_state
from quant.alpha.top_states.news_elasticity import news_elasticity_state
from quant.data.issuance.source import empty_records


def _dates(n: int) -> pd.DatetimeIndex:
    return pd.date_range("2018-01-01", periods=n, freq="B", tz="UTC")


def _records(filing_dates: list[pd.Timestamp]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "accession": [f"acc-{i}" for i in range(len(filing_dates))],
            "form_type": "S-1",
            "company": "X CORP",
            "cik": "1",
            "filing_date": filing_dates,
            "file_name": "x.txt",
        },
        columns=empty_records().columns,
    )


def test_no_records_reads_zero_everywhere() -> None:
    dates = _dates(300)
    state = issuance_supply_state(empty_records(), dates)
    assert state.between(0.0, 0.0).all()
    assert state.index.equals(dates)


def test_state_bounded_in_unit_interval_and_hot_cluster_tops_out() -> None:
    dates = _dates(900)
    # quiet baseline: one filing a week for ~3 years, then a blitz of 30/day
    quiet = [d for i, d in enumerate(dates[:850]) if i % 5 == 0]
    blitz = [d for d in dates[850:] for _ in range(30)]
    state = issuance_supply_state(_records(quiet + blitz), dates)
    assert state.between(0.0, 1.0).all()
    assert state.iloc[:840].max() < 0.5  # quiet regime stays near risk-on
    assert state.iloc[-1] == 1.0  # supply blitz saturates the state


def test_same_day_filings_do_not_move_same_day_state() -> None:
    dates = _dates(600)
    quiet = [d for i, d in enumerate(dates) if i % 5 == 0]
    base = issuance_supply_state(_records(quiet), dates)
    spiked = issuance_supply_state(
        _records(quiet + [dates[-1]] * 500), dates
    )  # 500 filings dated t
    assert spiked.iloc[-1] == base.iloc[-1]  # PIT death line: visible only after t


def _elasticity_world(
    n: int = 600, n_codes: int = 40, break_at: int = 300, seed: int = 7
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Sentiment predicts next-day returns before ``break_at``, pure noise after."""
    dates = _dates(n)
    rng = np.random.default_rng(seed)
    sent = pd.DataFrame(
        rng.normal(0, 1, (n, n_codes)), index=dates, columns=[f"C{i}" for i in range(n_codes)]
    )
    noise = rng.normal(0, 0.01, (n, n_codes))
    rets = noise.copy()
    rets[1:break_at] += 0.02 * sent.to_numpy()[: break_at - 1]  # ret_{s+1} tracks sent_s
    close = pd.DataFrame(100 * np.cumprod(1 + rets, axis=0), index=dates, columns=sent.columns)
    return sent, close


def test_news_elasticity_state_rises_when_market_stops_responding() -> None:
    sent, close = _elasticity_world()
    state = news_elasticity_state(sent, close, ic_window=40, baseline_days=200)
    assert state.between(0.0, 1.0).all()
    assert state.iloc[260:300].max() < 0.5  # responding regime -> risk-on
    # the state fires in the transition window while the collapse is fresh news;
    # once no-elasticity IS the trailing norm it may relax again (top signals
    # are transitional, not permanent bear flags)
    assert state.iloc[300:440].max() > 0.7


def test_news_elasticity_state_is_causal_on_the_last_day() -> None:
    sent, close = _elasticity_world(n=400, break_at=400)
    base = news_elasticity_state(sent, close, ic_window=40, baseline_days=200)
    sent2 = sent.copy()
    close2 = close.copy()
    sent2.iloc[-1] = 5.0
    close2.iloc[-1] *= 0.5
    perturbed = news_elasticity_state(sent2, close2, ic_window=40, baseline_days=200)
    pd.testing.assert_series_equal(base.iloc[:-1], perturbed.iloc[:-1])


def test_funding_saturation_state_fires_on_a_leverage_blitz() -> None:
    dates = _dates(700)
    rng = np.random.default_rng(11)
    calm = rng.normal(0.08, 0.02, (700, 4))  # ~8% annualized, the perp norm
    calm[-30:] += 1.5  # crowded-long blitz: funding explodes in the last month
    ann = pd.DataFrame(calm, index=dates, columns=["BTC", "ETH", "SOL", "XRP"])
    state = funding_saturation_state(ann, baseline_days=365)
    assert state.between(0.0, 1.0).all()
    assert state.iloc[300:660].max() < 0.5  # calm regime -> risk-on
    assert state.iloc[-1] == 1.0  # blitz saturates


def test_funding_saturation_state_is_causal_on_the_last_day() -> None:
    dates = _dates(500)
    rng = np.random.default_rng(12)
    ann = pd.DataFrame(rng.normal(0.08, 0.02, (500, 3)), index=dates, columns=["A", "B", "C"])
    base = funding_saturation_state(ann, baseline_days=365)
    spiked = ann.copy()
    spiked.iloc[-1] = 5.0
    perturbed = funding_saturation_state(spiked, baseline_days=365)
    pd.testing.assert_series_equal(base.iloc[:-1], perturbed.iloc[:-1])

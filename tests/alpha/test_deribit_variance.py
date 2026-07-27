"""Deribit adapter into the existing variance-harvest simulator (qs-cob4). Hermetic."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quant.alpha.cn_option_variance import short_option_margin
from quant.alpha.deribit_variance import (
    DERIBIT_MARGIN,
    HARVEST_CHAIN_COLUMNS,
    deribit_harvest_chain,
    measure_spread_tier,
)
from quant.data.options.deribit_chain import parse_chain_snapshot

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "deribit"


@pytest.fixture(scope="module")
def snapshot() -> pd.DataFrame:
    summary = json.loads((FIXTURES / "btc_book_summary.json").read_text())
    instruments = json.loads((FIXTURES / "btc_instruments.json").read_text())
    ts = pd.to_datetime(
        min(s["creation_timestamp"] for s in summary), unit="ms", utc=True
    ).to_pydatetime()
    return parse_chain_snapshot(summary, instruments, currency="BTC", ts=ts)


def test_adapter_emits_the_simulator_chain_contract(snapshot: pd.DataFrame) -> None:
    chain = deribit_harvest_chain(snapshot)
    assert set(HARVEST_CHAIN_COLUMNS) <= set(chain.columns)
    assert not chain.empty
    assert chain["right"].isin(["C", "P"]).all()
    assert (chain["ttm"] > 0).all()
    assert (chain["unit"] > 0).all()


def test_settle_is_converted_from_coin_to_quote_currency(snapshot: pd.DataFrame) -> None:
    """Deribit quotes premium in BTC; a USD-denominated book must see USD.

    Getting this wrong understates premium by ~5 orders of magnitude and would make any
    backtest look like the seller collects nothing.
    """
    chain = deribit_harvest_chain(snapshot)
    row = chain.iloc[0]
    src = snapshot.set_index("instrument").loc[row["code"]]
    assert row["settle"] == pytest.approx(float(src["mark_price"]) * float(src["underlying_price"]))
    assert row["settle"] > 1.0  # dollars, not coin fractions


def test_delta_is_signed_by_right(snapshot: pd.DataFrame) -> None:
    chain = deribit_harvest_chain(snapshot)
    calls, puts = chain[chain["right"] == "C"], chain[chain["right"] == "P"]
    assert (calls["delta"] >= 0).all() and (calls["delta"] <= 1).all()
    assert (puts["delta"] <= 0).all() and (puts["delta"] >= -1).all()


def test_iv_is_a_fraction_not_percent(snapshot: pd.DataFrame) -> None:
    """The venue ships percent; the simulator's pricing math wants a fraction."""
    chain = deribit_harvest_chain(snapshot)
    assert (chain["iv"] > 0.01).all() and (chain["iv"] < 5.0).all()
    src = snapshot.set_index("instrument")
    assert chain.iloc[0]["iv"] == pytest.approx(
        float(src.loc[chain.iloc[0]["code"], "mark_iv"]) / 100
    )


def test_one_row_per_contract_per_day(snapshot: pd.DataFrame) -> None:
    """Several snapshots land per day; the daily simulator wants the last per contract."""
    twice = pd.concat(
        [snapshot, snapshot.assign(ts=snapshot["ts"] + pd.Timedelta(hours=1), mark_price=0.5)],
        ignore_index=True,
    )
    chain = deribit_harvest_chain(twice)
    assert not chain.duplicated(subset=["date", "code"]).any()
    # the LAST observation of the day wins
    assert chain.iloc[0]["settle"] == pytest.approx(
        0.5 * float(snapshot["underlying_price"].iloc[0])
    )


def test_deribit_margin_matches_the_venue_formula() -> None:
    """Deribit BTC options: IM = premium + max(15% - OTM/underlying, 10%) x underlying.

    Worked example (independent of the implementation): spot 60000, short 66000 call,
    premium $500. OTM = 6000, OTM/underlying = 0.10, so the bracket is
    max(0.15 - 0.10, 0.10) = 0.10 -> 0.10 x 60000 = 6000, plus premium = 6500.
    """
    im = short_option_margin(500.0, 60000.0, 66000.0, is_call=True, unit=1.0, rule=DERIBIT_MARGIN)
    assert float(np.asarray(im).ravel()[0]) == pytest.approx(6500.0)


def test_spread_tier_is_measured_from_real_quotes(snapshot: pd.DataFrame) -> None:
    """The cost tier is calibrated off real bid/ask, never hardcoded from a story."""
    tier = measure_spread_tier(snapshot, name="deribit_measured")
    assert 0.0 < tier.atm_spread_pct < 1.0
    assert tier.max_spread_pct >= tier.atm_spread_pct
    assert tier.moneyness_slope >= 0.0
    # far-OTM strikes are the wide ones — the slope must reflect that, not flatten it
    assert tier.spread_pct(0.30) >= tier.spread_pct(0.0)


def test_spread_tier_ignores_contracts_with_no_two_sided_quote(snapshot: pd.DataFrame) -> None:
    """A missing bid is not a zero spread; those rows must not deflate the estimate."""
    assert snapshot["bid"].isna().any(), "fixture must contain a no-bid contract"
    quoted = snapshot.dropna(subset=["bid", "ask"])
    assert measure_spread_tier(snapshot).atm_spread_pct == pytest.approx(
        measure_spread_tier(quoted).atm_spread_pct
    )

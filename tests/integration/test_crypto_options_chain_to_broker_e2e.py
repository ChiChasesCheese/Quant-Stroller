"""Crypto options stack, composed end to end on a REAL Deribit chain slice.

The pieces of the sell-vol book landed in separate PRs — chain raw zone (#492), option-code
grammar + `crypto.option` market (#477/#536), Black-76 greeks and the `mark_iv`
reconciliation (#477/#537), the option order path (#540). Each shipped green on its own.
The v0.5 book-drill lesson is that *individually green gates can still be dead together*
(three lane-A tickets each passed while the protection they composed into was inert), so
this test walks one real chain snapshot through every seam in sequence and asserts the
handoffs actually line up.

Seams under test (public boundaries only — no internals):
  1. ``parse_chain_snapshot``      — vendor payloads -> canonical chain (qs-cob1)
  2. ``parse_option_code``         — instrument-name grammar (qs-cob0)
  3. ``chain_implied_vol`` / ``black_scholes_greeks`` — pricing + greeks (qs-cob2)
  4. ``MarketStructure.from_market("crypto.option")`` — market constraints (qs-cob0)
  5. ``PaperOptionsBroker``        — order path incl. expiry settlement (qs-cob3)

Data: ``tests/fixtures/deribit/*.json`` are **verbatim payloads captured from the live
venue** (the repo already commits real vendor payloads this way — see
``tests/fixtures/polymarket``). Real numbers, but pinned, so this runs hermetically in CI
with no network and no fornax.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quant.broker.paper_options import PaperOptionsBroker
from quant.core.market_structure import MarketStructure
from quant.core.types import Order, OrderSide, OrderType
from quant.data.options.black_scholes import black_scholes_greeks
from quant.data.options.deribit_chain import parse_chain_snapshot
from quant.data.options.instrument import parse_option_code

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "deribit"


@pytest.fixture(scope="module")
def chain() -> pd.DataFrame:
    """The real captured chain slice, parsed through the qs-cob1 seam."""
    summary = json.loads((FIXTURES / "btc_book_summary.json").read_text())
    instruments = json.loads((FIXTURES / "btc_instruments.json").read_text())
    # Snapshot ts must precede the expiries in the captured payload for T>0; derive it from
    # the venue's own creation timestamps rather than "now" so the fixture never goes stale.
    created = min(s["creation_timestamp"] for s in summary)
    ts = pd.to_datetime(created, unit="ms", utc=True).to_pydatetime()
    return parse_chain_snapshot(summary, instruments, currency="BTC", ts=ts)


def test_real_payloads_parse_into_a_usable_chain(chain: pd.DataFrame) -> None:
    assert not chain.empty
    assert chain["expiry"].nunique() >= 2
    assert {"C", "P"} <= set(chain["right"])
    # a real chain always has some strikes with no bid — they must survive as NaN
    assert chain["bid"].isna().any()
    assert (chain["mark_iv"] > 0).all()


def test_every_instrument_name_agrees_with_venue_metadata(chain: pd.DataFrame) -> None:
    """Seam 1 -> 2: the grammar parser and the venue's own fields must not disagree."""
    for _, row in chain.iterrows():
        parsed = parse_option_code(str(row["instrument"]))
        assert parsed.strike == row["strike"]
        assert parsed.right == row["right"]
        assert parsed.expiry == pd.Timestamp(row["expiry"]).date()


def test_greeks_from_venue_iv_are_physically_sane(chain: pd.DataFrame) -> None:
    """Seam 3: Black-76 over the venue's own mark_iv produces coherent greeks."""
    t = (chain["expiry"] - chain["ts"]).dt.total_seconds() / (365 * 24 * 3600)
    assert (t > 0).all(), "fixture snapshot must precede its expiries"
    g = black_scholes_greeks(
        chain["underlying_price"].to_numpy(),
        chain["strike"].to_numpy(),
        t.to_numpy(),
        (chain["mark_iv"] / 100.0).to_numpy(),
        is_call=(chain["right"] == "C").to_numpy(),
        r=0.0,
    )
    calls = (chain["right"] == "C").to_numpy()
    assert np.all(g.delta[calls] >= 0) and np.all(g.delta[calls] <= 1)
    assert np.all(g.delta[~calls] >= -1) and np.all(g.delta[~calls] <= 0)
    assert np.all(g.gamma >= 0) and np.all(g.vega >= 0)


def test_short_straddle_is_permitted_by_crypto_option_market_structure() -> None:
    """Seam 4: writing an option needs no borrow — the market must allow the short."""
    ms = MarketStructure.from_market("crypto.option")
    assert ms.allow_short is True


def test_selling_the_atm_straddle_routes_through_the_broker_and_settles(
    chain: pd.DataFrame,
) -> None:
    """Seams 1-5 composed: pick the real ATM pair, sell it at the real bid, hold to expiry.

    This is the whole point of the file — the tradable structure the research log named
    (short ATM straddle) has to survive every handoff, not just each seam in isolation.
    """
    near = chain[chain["expiry"] == chain["expiry"].min()].copy()
    spot = float(near["underlying_price"].iloc[0])
    near["moneyness"] = (near["strike"] - spot).abs()
    atm_strike = float(near.sort_values("moneyness")["strike"].iloc[0])
    pair = near[near["strike"] == atm_strike]
    assert set(pair["right"]) == {"C", "P"}, "ATM strike must quote both legs"

    ts = pd.Timestamp(near["ts"].iloc[0]).to_pydatetime()
    broker = PaperOptionsBroker(now=ts)
    broker.set_underlying("BTC", spot, ts=ts)

    premium = 0.0
    for _, leg in pair.iterrows():
        contract = parse_option_code(str(leg["instrument"]))
        symbol = contract.to_symbol()
        bid, ask = float(leg["bid"]), float(leg["ask"])
        assert not np.isnan(ask), "ATM leg must have a live ask"
        broker.set_quote(symbol, bid=bid, ask=ask, ts=ts)
        # sell to open: a seller lifts nothing, they hit the bid
        order = broker.submit(
            Order(
                client_id=f"e2e-{contract.right}",
                symbol=symbol,
                side=OrderSide.SELL,
                type=OrderType.MARKET,
                qty=1.0,
            )
        )
        assert order.filled_qty == 1.0, f"{symbol} short did not fill"
        premium += bid

    assert premium > 0, "selling a real ATM straddle must collect premium"

    # hold to settlement: the venue settles at 08:00 UTC on the expiry date
    expiry = pd.Timestamp(pair["expiry"].iloc[0]).to_pydatetime()
    settlements = broker.set_time(expiry + timedelta(hours=1))
    assert len(settlements) == 2, "both legs must settle at expiry, not linger"


def test_atm_straddle_is_not_delta_neutral_at_inception(chain: pd.DataFrame) -> None:
    """The hedge is not optional — pinned on real quotes.

    "Sell the ATM straddle" sounds delta-neutral, and on a listed chain it is not: the
    strike grid is discrete, so the nearest strike sits some way off spot, and near expiry
    that small moneyness gap maps to a large delta split (in this real slice the call is
    OTM at +0.27 and the put ITM at -0.73, netting -0.47 on a strike only 0.35% above
    spot). A sell-vol book that skips the delta hedge is therefore running a directional
    position, not a variance position — which is exactly why qs-cob4 backtests
    *straddle + hedge* rather than the variance carry.
    """
    near = chain[chain["expiry"] == chain["expiry"].min()].copy()
    spot = float(near["underlying_price"].iloc[0])
    near["moneyness"] = (near["strike"] - spot).abs()
    atm_strike = float(near.sort_values("moneyness")["strike"].iloc[0])
    pair = near[near["strike"] == atm_strike]

    t = (pair["expiry"] - pair["ts"]).dt.total_seconds() / (365 * 24 * 3600)
    g = black_scholes_greeks(
        pair["underlying_price"].to_numpy(),
        pair["strike"].to_numpy(),
        t.to_numpy(),
        (pair["mark_iv"] / 100.0).to_numpy(),
        is_call=(pair["right"] == "C").to_numpy(),
        r=0.0,
    )
    # call delta - |put delta| = net; put/call parity forces the pair to span 1.0 of delta
    assert float(np.sum(np.abs(g.delta))) == pytest.approx(1.0, abs=1e-6)
    residual = abs(float(np.sum(g.delta)))
    assert residual > 0.01, "a discrete strike grid leaves real delta to hedge"


def test_pinned_fixture_stays_in_the_past() -> None:
    """Guard: the captured payload is historical, so T>0 assertions can never flip."""
    summary = json.loads((FIXTURES / "btc_book_summary.json").read_text())
    created = min(s["creation_timestamp"] for s in summary)
    assert pd.to_datetime(created, unit="ms", utc=True) < datetime.now(tz=UTC)

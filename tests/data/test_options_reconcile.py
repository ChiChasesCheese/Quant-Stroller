"""Our Black-76 IV vs Deribit's published ``mark_iv``: reconciliation contract. Hermetic.

The fixture is a synthetic chain built the way Deribit publishes one — a smile of "true"
vols, premia priced off the forward in COIN units and quantized to the venue tick, and the
true vol republished as ``mark_iv`` in percent. A correct pricing core must invert the
quantized premium back to the published vol; anything the venue could not have meant (premium
through the no-arbitrage boundary, a wing whose tick is worth tens of vol points) must be
excluded and reported, never silently compared. No network, no fornax.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.core.audit import Severity
from quant.data.options.black_scholes import black_scholes_price
from quant.data.options.deribit_chain import CHAIN_COLUMNS
from quant.data.options.reconcile import (
    DIAGNOSTIC_COLUMNS,
    ChainReconcileReport,
    chain_implied_vol,
    chain_year_fraction,
    greeks_sanity_counts,
    reconcile_chain_iv,
    reconcile_enriched_chain,
)

# Every test here inverts a chain, which routes through the [options] extra (vollib).
pytest.importorskip("vollib", reason="[options] extra absent — `uv sync --extra options`")

TS = pd.Timestamp("2026-07-23 08:00", tz="UTC")
EXPIRY = pd.Timestamp("2026-08-22 08:00", tz="UTC")  # 30d
FORWARD = 65000.0
TICK = 1e-4


def _smile(log_moneyness: np.ndarray) -> np.ndarray:
    """A plausible crypto smile: 60% ATM vol, convex in log-moneyness."""
    return 0.60 + 0.35 * log_moneyness**2


def synthetic_chain(
    *,
    strikes: np.ndarray | None = None,
    expiry: pd.Timestamp = EXPIRY,
    forward: float = FORWARD,
    quantize: bool = True,
) -> pd.DataFrame:
    """A Deribit-shaped chain snapshot whose ``mark_iv`` is the vol its ``mark_price`` was
    priced at — the identity the reconciliation must recover."""
    if strikes is None:
        strikes = np.arange(45000.0, 95001.0, 1000.0)
    rows = []
    t = (expiry - TS).total_seconds() / (365.0 * 24.0 * 3600.0)
    for k in strikes:
        for right in ("C", "P"):
            sigma = float(_smile(np.log(np.array([k / forward])))[0])
            px_usd = float(black_scholes_price(forward, k, t, sigma, is_call=right == "C", r=0.0))
            px_coin = px_usd / forward
            if quantize:
                px_coin = round(px_coin / TICK) * TICK
            rows.append(
                {
                    "ts": TS,
                    "currency": "BTC",
                    "instrument": f"BTC-22AUG26-{int(k)}-{right}",
                    "right": right,
                    "strike": float(k),
                    "expiry": expiry,
                    "bid": np.nan,
                    "ask": np.nan,
                    "mid": np.nan,
                    "mark_price": px_coin,
                    "mark_iv": sigma * 100.0,
                    "underlying_price": forward,
                    "underlying_index": "btc_usd",
                    "open_interest": 10.0,
                    "volume": 1.0,
                    "volume_usd": 1000.0,
                    "interest_rate": 0.0,
                    "contract_size": 1.0,
                    "tick_size": TICK,
                }
            )
    return pd.DataFrame(rows)[CHAIN_COLUMNS]


def test_fixture_matches_the_raw_chain_contract() -> None:
    # the reconciler consumes exactly what DeribitOptionChainStore emits
    assert list(synthetic_chain().columns) == CHAIN_COLUMNS


def test_enrichment_appends_the_declared_diagnostic_columns_and_nothing_else() -> None:
    # raw stays verbatim; every derived column is declared (schema-on-read contract)
    for chain in (synthetic_chain(), pd.DataFrame(columns=CHAIN_COLUMNS)):
        assert list(chain_implied_vol(chain).columns) == CHAIN_COLUMNS + DIAGNOSTIC_COLUMNS


def test_year_fraction_is_act_365_to_the_settlement_instant() -> None:
    t = chain_year_fraction(synthetic_chain())
    assert float(t.iloc[0]) == pytest.approx(30.0 / 365.0, rel=1e-12)


def test_clean_chain_reconciles_and_verdict_is_ok() -> None:
    rep = reconcile_chain_iv(synthetic_chain())
    assert isinstance(rep, ChainReconcileReport)
    assert rep.verdict is Severity.OK, rep.message
    # quantization to a 1e-4 tick is the only source of error on a clean chain
    assert rep.median_abs_diff_resolvable < 0.05
    assert rep.divergences == []


def test_unquantized_chain_recovers_mark_iv_to_solver_precision() -> None:
    # remove the tick grid and the two computations must agree to the Newton tolerance
    rep = reconcile_chain_iv(synthetic_chain(quantize=False))
    assert rep.verdict is Severity.OK
    assert rep.max_abs_diff_resolvable < 1e-3


def test_a_wrong_mark_iv_becomes_a_structured_finding() -> None:
    # one contract's published vol is 12 points off what its premium implies
    chain = synthetic_chain()
    victim = chain.index[(chain["strike"] == 65000.0) & (chain["right"] == "C")][0]
    chain.loc[victim, "mark_iv"] = float(chain.loc[victim, "mark_iv"]) + 12.0

    rep = reconcile_chain_iv(chain)
    assert [d.instrument for d in rep.divergences] == ["BTC-22AUG26-65000-C"]
    finding = rep.divergences[0]
    assert finding.diff_pts == pytest.approx(-12.0, abs=0.05)
    assert finding.to_dict()["diff_pts"] == pytest.approx(-12.0, abs=0.05)
    assert rep.max_abs_diff_resolvable > 11.0


def test_a_systematically_wrong_core_fails_not_warns() -> None:
    # every published vol shifted: this is the "model or data bug" the gate must catch
    chain = synthetic_chain()
    chain["mark_iv"] = chain["mark_iv"] + 3.0
    rep = reconcile_chain_iv(chain)
    assert rep.verdict is Severity.FAIL
    assert "data or model bug" in rep.message
    assert rep.median_abs_diff_resolvable == pytest.approx(3.0, abs=0.1)


def test_small_drift_warns_before_it_fails() -> None:
    chain = synthetic_chain()
    chain["mark_iv"] = chain["mark_iv"] + 0.25
    rep = reconcile_chain_iv(chain)
    assert rep.verdict is Severity.WARN
    assert "drifts" in rep.message


def test_greeks_sanity_holds_on_the_whole_chain() -> None:
    enriched = chain_implied_vol(synthetic_chain())
    assert enriched["delta"].between(-1.0, 1.0).all()
    assert (enriched["vega"] >= 0.0).all()
    rep = reconcile_chain_iv(synthetic_chain())
    assert rep.n_delta_out_of_range == 0 and rep.n_vega_negative == 0


def test_broken_greeks_are_a_hard_fail_not_a_tolerance() -> None:
    # valid inputs cannot manufacture a negative vega, so inject one into the enriched frame:
    # a broken identity outranks any distribution stat, however tight the IV agreement is
    enriched = chain_implied_vol(synthetic_chain())
    enriched.loc[enriched.index[0], "vega"] = -1.0
    enriched.loc[enriched.index[1], "delta"] = 1.4
    assert greeks_sanity_counts(enriched) == (1, 1)

    rep = reconcile_enriched_chain(enriched)
    assert rep.verdict is Severity.FAIL
    assert "greeks identity violated" in rep.message
    assert rep.n_vega_negative == 1 and rep.n_delta_out_of_range == 1


def test_premium_through_the_no_arbitrage_boundary_is_excluded_not_compared() -> None:
    # a call marked BELOW intrinsic has no implied vol; it must not be compared to mark_iv
    chain = synthetic_chain()
    victim = chain.index[(chain["strike"] == 45000.0) & (chain["right"] == "C")][0]
    chain.loc[victim, "mark_price"] = (FORWARD - 45000.0) / FORWARD * 0.5  # half of intrinsic

    enriched = chain_implied_vol(chain)
    assert not bool(enriched.loc[victim, "invertible"])
    assert pd.isna(enriched.loc[victim, "our_iv"])
    rep = reconcile_chain_iv(chain)
    assert rep.n_invertible == len(chain) - 1
    assert rep.verdict is Severity.OK  # one unpriceable row does not poison the population


def test_tick_quantized_wings_are_reported_but_not_resolvable() -> None:
    # a far wing whose whole premium is a few ticks: one tick is worth many vol points, so
    # the venue's mark_iv and ours cannot agree — attributed to quote resolution, not hidden
    chain = synthetic_chain(strikes=np.arange(45000.0, 200001.0, 5000.0))
    enriched = chain_implied_vol(chain)
    wings = enriched[enriched["log_moneyness"] > 1.0]
    assert len(wings) > 0
    assert (wings["tick_vol_pts"] > 0.5).any()
    assert not wings.loc[wings["tick_vol_pts"] > 0.5, "resolvable"].any()
    rep = reconcile_chain_iv(chain)
    # the unconditional tail is still reported — never suppressed
    assert rep.max_abs_diff_all >= rep.max_abs_diff_resolvable
    assert rep.n_resolvable < rep.n_invertible


def test_too_few_resolvable_contracts_warns_instead_of_silently_passing() -> None:
    rep = reconcile_chain_iv(synthetic_chain(strikes=np.array([64000.0, 65000.0, 66000.0])))
    assert rep.verdict is Severity.WARN
    assert "cannot verify" in rep.message


def test_empty_chain_degrades_to_warn_never_raises() -> None:
    empty = pd.DataFrame(columns=CHAIN_COLUMNS)
    rep = reconcile_chain_iv(empty)
    assert rep.verdict is Severity.WARN
    assert rep.n_rows == 0 and rep.n_invertible == 0
    assert np.isnan(rep.median_abs_diff_all)
    assert chain_implied_vol(empty).empty


def test_report_to_dict_is_json_shaped_for_the_monitor() -> None:
    chain = synthetic_chain()
    chain["mark_iv"] = chain["mark_iv"] + 3.0
    d = reconcile_chain_iv(chain).to_dict()
    assert d["verdict"] == "fail"
    assert d["currency"] == "BTC" and d["ts_first"] == d["ts_last"]
    assert d["n_divergences"] == len(d["divergences"]) > 0
    assert set(d["divergences"][0]) >= {"instrument", "diff_pts", "tick_vol_pts", "mark_iv"}

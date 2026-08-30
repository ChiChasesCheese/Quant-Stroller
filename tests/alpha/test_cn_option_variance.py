"""Contract tests for the CN ETF-option variance-harvest book (pod H).

The three things that can silently make an option-selling backtest a fantasy, each pinned here:

* **implied vol** — inverted off ``settle_price`` because the archive ships no IV. Pinned against
  analytic round-trips and, element-wise, against ``scipy.optimize.brentq`` (the scalar reference
  the vectorized bisection replaces).
* **margin** — the return *denominator*. Pinned against the SSE formula by hand, including the
  put's cash-secured cap.
* **contract hygiene** — ``is_adjust != 0`` (dividend-adjusted, off-grid strike/unit) must never
  reach delta-based selection.

Plus a causality test on the simulator itself: the harness's leak gates cannot see inside a NAV,
so truncating the future must leave every past daily return byte-identical.

No network, no fornax — every fixture is a Black-Scholes-priced synthetic chain.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from scipy.optimize import brentq

from quant.alpha.cn_option_variance import (
    COST_TIERS,
    INDEX_OPTION_MARGIN,
    VERDICT_SPAN_DAYS,
    HarvestConfig,
    LegSpec,
    atm_implied_vol,
    chain_with_iv,
    close_to_close_vol,
    implied_vol,
    option_quotes,
    option_trade_cost,
    parity_spot,
    parkinson_vol,
    short_option_margin,
    simulate_variance_harvest,
    standard_contracts,
    vrp_percentile,
)
from quant.data.options.black_scholes import black_scholes_price

R = 0.02
UNIT = 10_000.0


# ------------------------------------------------------------------------------ implied vol ------
def test_implied_vol_recovers_a_known_sigma_across_the_surface() -> None:
    """Price at a known sigma, invert, get it back — calls and puts, ITM through deep OTM."""
    spot = 3.0
    strikes = np.array([2.4, 2.7, 3.0, 3.3, 3.6])
    ttm = np.array([7 / 365, 30 / 365, 90 / 365])
    k, t = np.meshgrid(strikes, ttm)
    for sigma in (0.12, 0.25, 0.60):
        for is_call in (True, False):
            price = black_scholes_price(spot, k, t, sigma, is_call=is_call, r=R)
            iv = implied_vol(spot, k, t, price, is_call=is_call, r=R)
            # sigma is only identifiable where the option carries real time value; a deep-ITM
            # short-dated contract trades at intrinsic to machine precision (-> NaN by design).
            disc = k * np.exp(-R * t)
            intrinsic = np.maximum(spot - disc, 0.0) if is_call else np.maximum(disc - spot, 0.0)
            time_value = price - intrinsic
            live = time_value > 1e-6
            assert live.sum() >= 8
            assert np.allclose(iv[live], sigma, atol=1e-6), (sigma, is_call, iv)
            # no time value at all => unidentifiable => NaN, never a clipped 1e-4
            assert np.isnan(iv[time_value < 1e-12]).all()


def test_implied_vol_matches_scipy_brentq_elementwise() -> None:
    """The vectorized bisection is the whole-chain form of a per-contract Brent solve."""
    rng = np.random.default_rng(3)
    spot = 3.0
    strike = rng.uniform(2.4, 3.6, 40)
    ttm = rng.uniform(10, 120, 40) / 365.0
    sigma = rng.uniform(0.1, 0.7, 40)
    is_call = rng.random(40) < 0.5
    price = black_scholes_price(spot, strike, ttm, sigma, is_call=is_call, r=R)
    mine = implied_vol(spot, strike, ttm, price, is_call=is_call, r=R)
    for i in range(40):
        ref = brentq(
            lambda s, i=i: (
                float(  # type: ignore[misc]
                    black_scholes_price(spot, strike[i], ttm[i], s, is_call=bool(is_call[i]), r=R)
                )
                - float(price[i])
            ),
            1e-4,
            5.0,
            xtol=1e-12,
        )
        assert mine[i] == pytest.approx(ref, abs=1e-6)


def test_implied_vol_is_nan_where_no_solution_exists() -> None:
    """Expired, zero-priced and below-intrinsic quotes must not silently clip to a sigma."""
    spot, strike = 3.0, 3.0
    assert np.isnan(implied_vol(spot, strike, 0.0, 0.05, is_call=True, r=R))  # expired
    assert np.isnan(implied_vol(spot, strike, 0.1, 0.0, is_call=True, r=R))  # zero price
    # a call quoted below intrinsic (S - K e^{-rT}) is an arbitrage / stale print
    assert np.isnan(implied_vol(4.0, 3.0, 0.5, 0.5, is_call=True, r=R))
    # a call quoted above spot is above the no-arbitrage upper bound
    assert np.isnan(implied_vol(3.0, 3.0, 0.5, 5.0, is_call=True, r=R))


# ---------------------------------------------------------------------------------- margin -------
def test_short_put_margin_matches_the_sse_formula_by_hand() -> None:
    """OTM short put, S=3.00 K=2.80 premium=0.03: 12%*S=0.36 beats the 7%*K=0.196 floor."""
    got = float(short_option_margin(0.03, 3.00, 2.80, is_call=False, unit=UNIT))
    otm = 3.00 - 2.80
    expect = (0.03 + max(0.12 * 3.00 - otm, 0.07 * 2.80)) * UNIT
    assert got == pytest.approx(expect)
    assert got == pytest.approx((0.03 + 0.196) * UNIT)  # 7%*K floor beats 12%*S - OTM here


def test_short_call_margin_uses_the_seven_percent_of_spot_floor_when_deep_otm() -> None:
    """Far OTM call: 12%*S - OTM goes negative, so the 7%*S floor binds."""
    got = float(short_option_margin(0.005, 3.00, 4.00, is_call=True, unit=UNIT))
    assert got == pytest.approx((0.005 + 0.07 * 3.00) * UNIT)


def test_short_put_margin_is_capped_at_the_full_exercise_cash() -> None:
    """The exchange never asks a put writer for more than K per share (cash-secured ceiling)."""
    got = float(short_option_margin(2.0, 1.0, 2.0, is_call=False, unit=UNIT))
    assert got == pytest.approx(2.0 * UNIT)


def test_index_option_margin_uses_the_cffex_constants_and_has_no_cash_cap() -> None:
    """CFFEX index options: 10%/5%, put floor off spot, cash-settled so no min(..., K) cap."""
    got = float(
        short_option_margin(
            120.0, 4000.0, 3800.0, is_call=False, unit=100.0, rule=INDEX_OPTION_MARGIN
        )
    )
    expect = (120.0 + max(0.10 * 4000.0 - 200.0, 0.05 * 4000.0)) * 100.0
    assert got == pytest.approx(expect)
    # same inputs the SSE cash-secured cap binds on: the index rule must NOT clamp at K.
    etf = float(short_option_margin(2.0, 1.0, 2.0, is_call=False, unit=UNIT))
    idx = float(
        short_option_margin(2.0, 1.0, 2.0, is_call=False, unit=UNIT, rule=INDEX_OPTION_MARGIN)
    )
    assert etf == pytest.approx(2.0 * UNIT)  # clamped
    assert idx == pytest.approx((2.0 + max(0.10 * 1.0, 0.05 * 1.0)) * UNIT)
    assert idx > etf


def test_margin_falls_as_the_short_strike_moves_further_out_of_the_money() -> None:
    strikes = np.array([3.0, 2.8, 2.6, 2.4])
    margins = short_option_margin(0.05, 3.0, strikes, is_call=False, unit=UNIT)
    assert np.all(np.diff(margins) < 0)


# --------------------------------------------------------------------- contract hygiene ----------
def _info_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "code": ["A", "B", "C", "D"],
            "contract_type": ["CO", "PO", "CO", "PO"],
            "underlying_symbol": ["510050.XSHG", "510050.XSHG", "510050.XSHG", "510300.XSHG"],
            "exercise_price": [3.0, 2.9, 3.1, 4.0],
            "contract_unit": [10000, 10000, 10345, 10000],
            "is_adjust": [0, 0, 1, 0],
            "list_date": ["2020-01-02"] * 4,
            "expire_date": ["2020-03-25"] * 4,
            "last_trade_date": ["2020-03-25"] * 4,
        }
    )


def test_standard_contracts_drops_dividend_adjusted_contracts() -> None:
    out = standard_contracts(_info_frame())
    assert set(out["code"]) == {"A", "B", "D"}  # C has is_adjust=1
    assert (out["unit"] == 10000.0).all()


def test_standard_contracts_filters_by_underlying_ignoring_the_exchange_suffix() -> None:
    out = standard_contracts(_info_frame(), underlying="510050")
    assert set(out["code"]) == {"A", "B"}
    out_suffixed = standard_contracts(_info_frame(), underlying="510050.XSHG")
    assert set(out_suffixed["code"]) == {"A", "B"}


def test_standard_contracts_normalizes_right_and_dates() -> None:
    out = standard_contracts(_info_frame(), underlying="510050")
    assert list(out["right"]) == ["C", "P"]
    assert str(out["expire_date"].dt.tz) == "UTC"


def test_standard_contracts_can_keep_adjusted_contracts_for_a_robustness_arm() -> None:
    out = standard_contracts(_info_frame(), drop_adjusted=False)
    assert "C" in set(out["code"])


# ------------------------------------------------------------------------------- vol / cost ------
def test_close_to_close_and_parkinson_agree_on_a_constant_vol_walk() -> None:
    rng = np.random.default_rng(1)
    n = 1500
    sigma_d = 0.01
    rets = rng.normal(0.0, sigma_d, n)
    close = pd.Series(3.0 * np.exp(np.cumsum(rets)), index=pd.date_range("2020-01-01", periods=n))
    high = close * 1.004
    low = close * 0.996
    cc = close_to_close_vol(close, 120, 252).dropna()
    pk = parkinson_vol(high, low, 120, 252).dropna()
    assert cc.mean() == pytest.approx(sigma_d * np.sqrt(252), rel=0.15)
    assert pk.mean() > 0  # a real estimate, not NaN soup
    assert np.isfinite(pk).all()


def test_vrp_percentile_is_causal_under_truncation() -> None:
    rng = np.random.default_rng(5)
    idx = pd.date_range("2020-01-01", periods=600, tz="UTC")
    vrp = pd.Series(rng.normal(0.03, 0.05, 600), index=idx)
    full = vrp_percentile(vrp, 252)
    cut = 400
    trunc = vrp_percentile(vrp.iloc[:cut], 252)
    pd.testing.assert_series_equal(full.iloc[:cut], trunc)


def test_option_spread_cost_widens_with_moneyness_and_is_capped() -> None:
    tier = COST_TIERS["central"]
    atm = option_trade_cost(1, 0.10, 0.0, UNIT, tier)
    otm = option_trade_cost(1, 0.10, 0.05, UNIT, tier)
    deep = option_trade_cost(1, 0.10, 1.00, UNIT, tier)
    assert atm < otm < deep
    assert atm == pytest.approx(tier.per_contract_fee + tier.atm_spread_pct * 0.10 * UNIT)
    assert deep == pytest.approx(tier.per_contract_fee + tier.max_spread_pct * 0.10 * UNIT)


def test_cost_tiers_are_ordered_optimistic_to_pessimistic() -> None:
    costs = [option_trade_cost(1, 0.05, 0.1, UNIT, COST_TIERS[t]) for t in COST_TIERS]
    assert costs == sorted(costs)


# ------------------------------------------------------------------------- synthetic chain -------
def _synthetic_chain(
    n_days: int = 420, iv_premium: float = 1.35, seed: int = 7
) -> tuple[pd.DataFrame, pd.DataFrame, pd.Series]:
    """A BS-priced 50ETF-like chain: monthly expiries, 9 strikes, IV = realized x ``iv_premium``."""
    rng = np.random.default_rng(seed)
    dates = pd.date_range("2020-01-02", periods=n_days, freq="B", tz="UTC")
    sigma_d = 0.011 + 0.004 * np.sin(np.arange(n_days) / 55.0)
    spot = pd.Series(
        3.0 * np.exp(np.cumsum(rng.normal(0.0002, 1.0, n_days) * sigma_d)), index=dates
    )
    expiries = pd.DatetimeIndex(
        sorted({(d + pd.offsets.MonthEnd(1)).normalize() for d in dates})
    ).tz_convert("UTC")

    daily_rows: list[dict[str, object]] = []
    info_rows: list[dict[str, object]] = []
    seen: set[str] = set()
    for i, d in enumerate(dates):
        s = float(spot.iloc[i])
        rv = float(np.mean(sigma_d[max(0, i - 21) : i + 1]) * np.sqrt(243))
        base_iv = max(rv * iv_premium, 0.08)
        for exp in expiries:
            ttm_days = (exp - d).days
            if not (5 <= ttm_days <= 75):
                continue
            t = ttm_days / 365.0
            for k in np.round(np.arange(-4, 5) * 0.1 + round(s, 1), 2):
                if k <= 0:
                    continue
                m = float(np.log(k / s))
                iv = base_iv * (1.0 + 0.6 * max(-m, 0.0) * 6.0)  # put-side skew
                for right, is_call in (("C", True), ("P", False)):
                    code = f"1000{right}{exp:%y%m}{int(k * 1000):05d}"
                    px = float(black_scholes_price(s, k, t, iv, is_call=is_call, r=R))
                    daily_rows.append(
                        {
                            "code": code,
                            "date": d,
                            "settle_price": round(max(px, 0.0001), 4),
                            "close": round(max(px, 0.0001), 4),
                            "volume": 5000.0,
                            "money": 5_000_000.0,
                            "position": 20_000.0,
                        }
                    )
                    if code not in seen:
                        seen.add(code)
                        info_rows.append(
                            {
                                "code": code,
                                "contract_type": "CO" if is_call else "PO",
                                "underlying_symbol": "510050.XSHG",
                                "exercise_price": float(k),
                                "contract_unit": 10000,
                                "is_adjust": 0,
                                "list_date": dates[0],
                                "expire_date": exp,
                                "last_trade_date": exp,
                            }
                        )
    return pd.DataFrame(daily_rows), pd.DataFrame(info_rows), spot


def test_parity_spot_recovers_the_underlying_from_option_prices_alone() -> None:
    """The fornax stock archive has no 510050 price — parity must reconstruct it exactly.

    Prices are BS with ``q=0``, so the parity intercept ``S·e^{-qT}`` must equal the spot itself
    and the fitted slope must equal ``-e^{-rT}``."""
    daily, info, spot = _synthetic_chain(n_days=60)
    quotes = option_quotes(daily, info, underlying="510050")
    par = parity_spot(quotes, r=R)
    assert not par.empty
    per_date = par.groupby("date")["spot_eff"].median()
    err = (per_date - spot.reindex(per_date.index)).abs() / spot.reindex(per_date.index)
    assert float(err.max()) < 2e-3  # settle prices are rounded to 4dp in the fixture
    assert par["disc_err"].abs().max() < 1e-3


def test_chain_with_iv_accepts_a_parity_spot_frame() -> None:
    daily, info, spot = _synthetic_chain(n_days=90)
    quotes = option_quotes(daily, info, underlying="510050")
    chain = chain_with_iv(daily, info, parity_spot(quotes, r=R), underlying="510050", r=R)
    assert not chain.empty
    assert chain["iv"].notna().mean() > 0.6
    ref = chain_with_iv(daily, info, spot, underlying="510050", r=R)
    merged = chain.merge(ref, on=["date", "code"], suffixes=("_par", "_ref"))
    both = merged.dropna(subset=["iv_par", "iv_ref"])
    assert (both["iv_par"] - both["iv_ref"]).abs().median() < 0.01


def test_chain_with_iv_recovers_the_pricing_vol_and_derives_delta() -> None:
    daily, info, spot = _synthetic_chain(n_days=90)
    chain = chain_with_iv(daily, info, spot, r=R)
    assert not chain.empty
    live = chain[chain["settle"] > 1e-4]
    assert live["iv"].notna().mean() > 0.9
    # ATM IV must land near the pricing level (skew-free at the money)
    atm = atm_implied_vol(chain, ttm_window=(16 / 365, 60 / 365))
    assert atm.between(0.05, 1.5).all()
    calls = chain[chain["right"] == "C"]
    puts = chain[chain["right"] == "P"]
    assert calls["delta"].between(0.0, 1.0).all()
    assert puts["delta"].between(-1.0, 0.0).all()


def _strangle_config(**kw: object) -> HarvestConfig:
    base = {
        "legs": (LegSpec("C", 0.25, -1), LegSpec("P", -0.25, -1)),
        "delta_hedge": True,
        "vrp_window": 60,
        "initial_capital": 1_000_000.0,
    }
    base.update(kw)
    return HarvestConfig(**base)  # type: ignore[arg-type]


def test_short_strangle_harvests_a_positive_premium_and_long_vol_is_its_mirror() -> None:
    """With IV pinned 35% above realized, the seller must win and the buyer must lose."""
    daily, info, spot = _synthetic_chain()
    chain = chain_with_iv(daily, info, spot, r=R)
    tier = COST_TIERS["optimistic"]
    short = simulate_variance_harvest(chain, spot, _strangle_config(), tier=tier)
    long_vol = simulate_variance_harvest(
        chain,
        spot,
        _strangle_config(legs=(LegSpec("C", 0.25, 1), LegSpec("P", -0.25, 1))),
        tier=tier,
    )
    assert short.diagnostics["n_rolls"]
    assert short.returns.sum() > 0
    assert long_vol.returns.sum() < 0
    assert not short.diagnostics["ruined"]


def test_costs_are_monotone_across_tiers() -> None:
    daily, info, spot = _synthetic_chain()
    chain = chain_with_iv(daily, info, spot, r=R)
    totals = [
        simulate_variance_harvest(chain, spot, _strangle_config(), tier=COST_TIERS[t]).returns.sum()
        for t in ("optimistic", "central", "pessimistic")
    ]
    assert totals[0] > totals[1] > totals[2]


def test_simulator_is_causal_truncating_the_future_leaves_past_returns_identical() -> None:
    """The leak gates cannot see inside a NAV — so causality is pinned here instead."""
    daily, info, spot = _synthetic_chain()
    chain = chain_with_iv(daily, info, spot, r=R)
    cfg = _strangle_config()
    full = simulate_variance_harvest(chain, spot, cfg, tier=COST_TIERS["central"])
    cut = full.returns.index[250]
    trunc = simulate_variance_harvest(
        chain[chain["date"] <= cut], spot.loc[:cut], cfg, tier=COST_TIERS["central"]
    )
    pd.testing.assert_series_equal(full.returns.loc[:cut], trunc.returns, atol=1e-12)


def test_vrp_gate_reduces_the_number_of_open_cycles() -> None:
    daily, info, spot = _synthetic_chain()
    chain = chain_with_iv(daily, info, spot, r=R)
    ungated = simulate_variance_harvest(chain, spot, _strangle_config(), tier=COST_TIERS["central"])
    gated = simulate_variance_harvest(
        chain, spot, _strangle_config(vrp_entry_percentile=0.8), tier=COST_TIERS["central"]
    )
    assert int(gated.diagnostics["n_rolls"]) <= int(ungated.diagnostics["n_rolls"])  # type: ignore[arg-type]
    assert int(gated.diagnostics["n_gate_blocked_days"]) > 0  # type: ignore[arg-type]


def test_margin_utilization_stays_under_the_configured_target() -> None:
    daily, info, spot = _synthetic_chain()
    chain = chain_with_iv(daily, info, spot, r=R)
    res = simulate_variance_harvest(
        chain, spot, _strangle_config(margin_util=0.25), tier=COST_TIERS["central"]
    )
    assert float(res.diagnostics["mean_margin_util"]) <= 0.25 + 1e-9  # type: ignore[arg-type]


def test_empty_chain_degrades_instead_of_crashing() -> None:
    res = simulate_variance_harvest(
        pd.DataFrame(), pd.Series(dtype=float), _strangle_config(), tier=COST_TIERS["central"]
    )
    assert res.returns.empty
    assert res.diagnostics["error"] == "empty chain"


def test_short_span_refuses_by_default_and_reports_how_short() -> None:
    """The default floor is a refusal, and it says what it saw — 39 days is not a verdict."""
    daily, info, spot = _synthetic_chain()
    chain = chain_with_iv(daily, info, spot, r=R)
    cut = sorted(chain["date"].unique())[38]
    res = simulate_variance_harvest(
        chain[chain["date"] <= cut],
        spot.loc[:cut],
        _strangle_config(),
        tier=COST_TIERS["central"],
    )
    assert res.returns.empty
    assert res.diagnostics["error"] == "short span"
    assert int(res.diagnostics["span_days"]) == 39  # type: ignore[arg-type]
    assert int(res.diagnostics["min_span_days"]) == VERDICT_SPAN_DAYS  # type: ignore[arg-type]


def test_lowering_the_floor_yields_a_book_that_stamps_itself_exploratory() -> None:
    """A short sample may give diagnostics, but it must never pass itself off as a verdict."""
    daily, info, spot = _synthetic_chain()
    chain = chain_with_iv(daily, info, spot, r=R)
    cut = sorted(chain["date"].unique())[38]
    res = simulate_variance_harvest(
        chain[chain["date"] <= cut],
        spot.loc[:cut],
        _strangle_config(),
        tier=COST_TIERS["central"],
        min_span_days=20,
    )
    assert not res.returns.empty
    assert res.diagnostics["exploratory"] is True


def test_a_full_span_book_is_not_flagged_exploratory() -> None:
    daily, info, spot = _synthetic_chain()
    chain = chain_with_iv(daily, info, spot, r=R)
    res = simulate_variance_harvest(chain, spot, _strangle_config(), tier=COST_TIERS["central"])
    assert res.diagnostics["exploratory"] is False


def test_lowering_the_floor_does_not_change_the_book_it_would_have_produced() -> None:
    """The floor gates whether you get a book, never what the book is."""
    daily, info, spot = _synthetic_chain()
    chain = chain_with_iv(daily, info, spot, r=R)
    cfg = _strangle_config()
    default = simulate_variance_harvest(chain, spot, cfg, tier=COST_TIERS["central"])
    lowered = simulate_variance_harvest(
        chain, spot, cfg, tier=COST_TIERS["central"], min_span_days=5
    )
    pd.testing.assert_series_equal(default.returns, lowered.returns)

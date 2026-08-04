"""Spec for the crisis/bubble-turn states.

The two properties that actually matter are asserted here, because both are ways
this kind of research silently goes wrong:

* **causality** — truncating the future must not change a single past value. A
  percentile "against history" is trivially easy to write with an accidental
  lookahead, and such a bug produces a beautiful backtest.
* **orientation** — a top state must be higher in a bubble than in a calm
  market, and a bottom state higher in a bust. A state with the sign flipped
  still passes a causality check and still produces a plausible-looking equity
  curve, just an inverted one; the prior campaign found exactly that on the
  crypto funding axis.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.crisis import (
    CrisisComponents,
    absorption_state,
    acceleration_state,
    complacency_state,
    concentration_state,
    contagion_breadth_state,
    correlation_state,
    credit_stress_state,
    crisis_state,
    drawdown_maturity_state,
    fragility_state,
    gate_on_deterioration,
    latched_state,
    leverage_state,
    liquidity_state,
    nonus_lead_state,
    oversold_state,
    term_spread_state,
)
from quant.alpha.crisis.composite import cash_ratio
from quant.alpha.crisis.exposure import METRIC_KEYS, apply_exposure, compare, metrics
from quant.alpha.crisis.forensics import conditional_forward, find_events, lead_times, pain_lift
from quant.alpha.crisis.states import expanding_rank, extremeness, ramp

CALM, BOOM, BUST, RECOVERY = 1500, 500, 250, 500


@pytest.fixture(scope="module")
def path() -> pd.Series:
    """Calm drift -> low-volatility melt-up -> violent bust -> recovery."""
    rng = np.random.default_rng(11)
    returns = np.concatenate(
        [
            rng.normal(0.0003, 0.008, CALM),
            rng.normal(0.0028, 0.004, BOOM),  # faster *and* calmer: the bubble signature
            rng.normal(-0.006, 0.030, BUST),
            rng.normal(0.0009, 0.012, RECOVERY),
        ]
    )
    index = pd.bdate_range("2000-01-03", periods=len(returns))
    return pd.Series(100.0 * np.exp(np.cumsum(returns)), index=index, name="close")


def _phase(state: pd.Series, start: int, stop: int) -> float:
    return float(state.iloc[start:stop].mean())


PRICE_ONLY_STATES = [
    complacency_state,
    acceleration_state,
    fragility_state,
    oversold_state,
    drawdown_maturity_state,
]


@pytest.mark.parametrize("fn", PRICE_ONLY_STATES, ids=lambda f: f.__name__)
def test_state_is_strictly_causal(path: pd.Series, fn) -> None:
    """Values computed on the full path must equal those computed on its prefix."""
    half = len(path) // 2
    full = fn(path).iloc[:half]
    truncated = fn(path.iloc[:half])
    pd.testing.assert_series_equal(full, truncated, check_names=False)


@pytest.mark.parametrize("fn", PRICE_ONLY_STATES, ids=lambda f: f.__name__)
def test_state_stays_in_unit_interval(path: pd.Series, fn) -> None:
    values = fn(path).dropna()
    assert not values.empty
    assert values.between(0.0, 1.0).all()


def test_complacency_is_highest_in_the_melt_up(path: pd.Series) -> None:
    """The bubble is the calm part. That is the whole point of the axis."""
    state = complacency_state(path)
    assert _phase(state, CALM, CALM + BOOM) > _phase(state, 800, CALM)
    assert _phase(state, CALM, CALM + BOOM) > _phase(state, CALM + BOOM, CALM + BOOM + BUST)


def test_bottom_states_fire_in_the_bust_not_the_boom(path: pd.Series) -> None:
    bust = slice(CALM + BOOM, CALM + BOOM + BUST)
    for fn in (oversold_state, drawdown_maturity_state):
        state = fn(path)
        assert float(state.iloc[bust].max()) > 0.0, f"{fn.__name__} never fired in the bust"
        assert _phase(state, CALM, CALM + BOOM) == pytest.approx(0.0, abs=1e-9), (
            f"{fn.__name__} fired during the melt-up"
        )


def test_extremeness_scores_zero_for_an_ordinary_reading() -> None:
    """A median observation is not an extreme, and must not de-risk anything."""
    # NOT a monotone ramp: on one of those every point is its own running maximum
    # and every expanding rank is 1.0, which would make this test vacuous.
    series = pd.Series(np.random.default_rng(17).normal(size=2000))
    scored = extremeness(series, min_periods=100).dropna()
    ranks = expanding_rank(series, min_periods=100).dropna()
    assert float(scored[ranks < 0.5].max()) == 0.0
    assert float(scored[ranks > 0.99].min()) == 1.0


def test_ramp_endpoints_and_rejection_of_degenerate_bounds() -> None:
    values = pd.Series([-1.0, 0.0, 0.5, 1.0, 2.0])
    assert list(ramp(values, 0.0, 1.0)) == [0.0, 0.0, 0.5, 1.0, 1.0]
    with pytest.raises(ValueError):
        ramp(values, 1.0, 1.0)


def test_deterioration_gate_suppresses_a_stable_extreme() -> None:
    """An extreme level that is not getting worse must not trigger."""
    index = pd.bdate_range("2020-01-01", periods=300)
    level = pd.Series(1.0, index=index)
    flat = pd.Series(np.ones(300), index=index)
    worsening = pd.Series(np.linspace(0.0, 5.0, 300), index=index)
    assert float(gate_on_deterioration(level, flat).dropna().max()) == 0.0
    assert float(gate_on_deterioration(level, worsening).dropna().min()) == 1.0


def test_term_spread_state_survives_the_inversion_it_saw_last_year() -> None:
    """Inversion leads by quarters; a state that forgets it by the peak is useless."""
    index = pd.bdate_range("2000-01-03", periods=800)
    short = pd.Series(5.0, index=index)
    long = pd.Series(5.0, index=index)
    long.iloc[100:150] = 4.0  # a 1pp inversion, then the curve normalizes
    state = term_spread_state(long, short, index)
    assert float(state.iloc[149]) == pytest.approx(1.0)
    assert float(state.iloc[400]) == pytest.approx(1.0), "forgot an inversion inside the lookback"
    assert float(state.iloc[700]) == pytest.approx(0.0), "remembered one outside the lookback"


def test_leverage_state_respects_the_publication_lag() -> None:
    """FINRA publishes month M in month M+1; using it inside M is lookahead."""
    months = pd.date_range("2000-01-31", periods=180, freq="ME")
    debt = pd.Series(np.linspace(100.0, 400.0, len(months)), index=months)
    dates = pd.bdate_range("2000-01-03", "2015-12-31")
    lagged = leverage_state(debt, dates, publication_lag_days=45)
    immediate = leverage_state(debt, dates, publication_lag_days=0)
    # the lagged read must trail the unlagged one, never lead it
    overlap = lagged.dropna().index.intersection(immediate.dropna().index)
    assert (lagged[overlap].values <= immediate[overlap].values + 1e-12).all()


def test_liquidity_state_reads_real_money_growth() -> None:
    months = pd.date_range("2000-01-31", periods=120, freq="ME")
    dates = pd.bdate_range("2001-06-01", "2009-12-31")
    prices = pd.Series(np.exp(np.linspace(0.0, 0.2, len(months))), index=months)  # ~2%/yr
    fast_money = pd.Series(np.exp(np.linspace(0.0, 0.9, len(months))), index=months)  # ~9%/yr
    tight_money = pd.Series(np.exp(np.linspace(0.0, 0.1, len(months))), index=months)  # ~1%/yr
    assert float(liquidity_state(fast_money, prices, dates).dropna().mean()) > 0.9
    assert float(liquidity_state(tight_money, prices, dates).dropna().mean()) == pytest.approx(0.0)


def test_concentration_state_rises_when_the_index_beats_the_average_stock() -> None:
    index = pd.bdate_range("2000-01-03", periods=1600)
    rng = np.random.default_rng(3)
    equal = pd.Series(rng.normal(0.0003, 0.01, len(index)), index=index)
    cap = equal.copy()
    cap.iloc[1200:] += 0.0025  # mega-caps pull away from the average stock
    state = concentration_state(cap, equal, index)
    assert float(state.iloc[1500:].mean()) > float(state.iloc[900:1100].mean())


def test_nonus_lead_only_arms_inside_a_drawdown() -> None:
    index = pd.bdate_range("2000-01-03", periods=600)
    home = pd.Series(100.0 * np.exp(np.linspace(0.0, 0.5, len(index))), index=index)
    foreign = pd.Series(100.0 * np.exp(np.linspace(0.0, 1.5, len(index))), index=index)
    # foreign massively outperforms, but home is at all-time highs: not a bottom signal
    assert float(nonus_lead_state(home, foreign).max()) == 0.0


def test_composite_needs_enough_axes_before_it_speaks(path: pd.Series) -> None:
    one_axis = CrisisComponents(top={"complacency": complacency_state(path)})
    assert crisis_state(one_axis, path.index).dropna().empty

    three = CrisisComponents(
        top={
            "complacency": complacency_state(path),
            "acceleration": acceleration_state(path),
            "fragility": fragility_state(path),
        }
    )
    assert not crisis_state(three, path.index).dropna().empty


def test_cash_ratio_never_de_risks_on_a_data_gap() -> None:
    state = pd.Series([np.nan, 0.0, 0.5, 1.0])
    ratio = cash_ratio(state, cap=0.6)
    assert list(ratio) == [0.0, 0.0, 0.3, 0.6]
    with pytest.raises(ValueError):
        cash_ratio(state, floor=0.5, cap=0.1)


def test_exposure_is_lagged_and_turnover_is_charged() -> None:
    index = pd.bdate_range("2020-01-01", periods=5)
    returns = pd.Series([0.0, 0.10, 0.0, 0.0, 0.0], index=index)
    # exposure switches on at the same bar as the +10% move; the lag must miss it
    exposure = pd.Series([0.0, 1.0, 1.0, 0.0, 0.0], index=index)
    net = apply_exposure(returns, exposure, cost_bps=10.0)
    assert float(net.iloc[1]) == pytest.approx(0.0), "acted on same-bar information"
    assert float(net.iloc[2]) == pytest.approx(-10.0 / 1e4), "turnover was not charged"


def test_find_events_recovers_a_planted_crash() -> None:
    index = pd.bdate_range("2000-01-03", periods=1000)
    prices = np.concatenate(
        [np.linspace(100, 200, 400), np.linspace(200, 90, 200), np.linspace(90, 260, 400)]
    )
    close = pd.Series(prices, index=index)
    events = find_events(close, "test", min_depth=0.20)
    assert len(events) == 1
    assert events[0].depth == pytest.approx(-0.55, abs=0.01)
    assert events[0].peak < events[0].trough


def test_pain_lift_of_a_random_state_is_about_one(path: pd.Series) -> None:
    """The null this gate exists to reject: a state unrelated to when losses happen."""
    rng = np.random.default_rng(5)
    returns = path.pct_change(fill_method=None)
    noise = pd.Series(rng.random(len(path)) > 0.7, index=path.index).astype(float)
    _, lift = pain_lift(noise, returns)
    assert 0.6 < lift < 1.6


def test_oracle_state_scores_a_high_pain_lift(path: pd.Series) -> None:
    """Sanity-check the instrument itself with a deliberately clairvoyant state."""
    returns = path.pct_change(fill_method=None)
    oracle = pd.Series(0.0, index=path.index)
    oracle.iloc[CALM + BOOM : CALM + BOOM + BUST] = 1.0
    _, lift = pain_lift(oracle, returns, basis="loss")
    assert lift > 3.0


def test_the_two_pain_bases_disagree_about_a_perfect_call(path: pd.Series) -> None:
    """Why the loss basis is the default, stated as an executable claim.

    A state that is on for exactly the crash and off through the rebound is the
    best a cash allocation can possibly do. It scores strongly on the loss basis
    and near the null on the drawdown basis — because most days spent deep below
    the high-water mark are recovery days, when being in cash is a cost, not a
    saving. Any gate scored only on the drawdown basis rewards lateness.
    """
    returns = path.pct_change(fill_method=None)
    oracle = pd.Series(0.0, index=path.index)
    oracle.iloc[CALM + BOOM : CALM + BOOM + BUST] = 1.0
    _, by_loss = pain_lift(oracle, returns, basis="loss")
    _, by_drawdown = pain_lift(oracle, returns, basis="drawdown")
    assert by_loss > 3.0 > by_drawdown
    with pytest.raises(ValueError):
        pain_lift(oracle, returns, basis="nonsense")


def test_lead_times_report_the_sign_of_the_call(path: pd.Series) -> None:
    events = find_events(path, "synthetic", min_depth=0.20)
    assert events, "the synthetic path must contain a crash"
    early = pd.Series(0.0, index=path.index)
    early.iloc[CALM + BOOM - 60 :] = 1.0  # fires 60 bars before the peak
    frame = lead_times(early, events)
    assert bool(frame["fired_before_peak"].iloc[0])
    assert float(frame["lead_days"].iloc[0]) < 0


def test_conditional_forward_separates_tail_from_median(path: pd.Series) -> None:
    returns = path.pct_change(fill_method=None)
    state = complacency_state(path)
    frame = conditional_forward(state, returns, horizons=(63,))
    assert set(frame["state"]) == {"on", "off"}
    assert frame["n"].min() > 0
    assert {"mean", "median", "p05"} <= set(frame.columns)


def test_compare_reports_deltas_against_buy_and_hold(path: pd.Series) -> None:
    state = complacency_state(path)
    frame = compare(path, 1.0 - state.fillna(0.0))
    assert {"buy_and_hold", "ma200", "vol_target", "near_high", "crisis_state"} == set(frame.index)
    assert float(frame.loc["buy_and_hold", "d_max_dd"]) == pytest.approx(0.0)
    # the baselines are not free wins, but they must at least not deepen the drawdown here
    assert float(frame.loc["ma200", "d_max_dd"]) > 0.0


def test_metrics_are_empty_safe() -> None:
    empty = metrics(pd.Series(dtype="float64"))
    assert set(empty) == set(METRIC_KEYS)
    assert all(np.isnan(v) for v in empty.values())


def test_metrics_report_both_directions_together() -> None:
    """Return and risk come out of one call so neither can be quoted alone.

    This is a guard against the failure this campaign actually committed: an
    overlay was reported on drawdown, where every exposure cut looks good, while
    the Sharpe and Sortino it cost went unmentioned. Any caller that gets one
    number now gets all of them.
    """
    rng = np.random.default_rng(29)
    returns = pd.Series(
        rng.normal(0.0004, 0.011, 3000), index=pd.bdate_range("2005-01-03", periods=3000)
    )
    stats = metrics(returns)
    assert set(stats) == set(METRIC_KEYS)
    assert all(np.isfinite(v) for v in stats.values())
    # Sortino divides by downside deviation only, so on a symmetric-ish series it
    # sits above Sharpe; if this ever inverts, the downside branch is wrong.
    assert stats["downside_vol"] < stats["vol"]
    assert stats["sortino"] > stats["sharpe"]
    assert stats["max_dd"] < 0.0 and stats["ulcer"] > 0.0


def test_graded_latch_carries_signal_strength(path: pd.Series) -> None:
    """The binary latch is invariant to curvature; the graded one is not.

    This is not a style preference. ``0 ** k == 0`` and ``1 ** k == 1``, so a
    binary state passed through any power mapping comes out unchanged — which
    makes the question "should the cash mapping be convex" unanswerable rather
    than merely unanswered. The graded form is what makes that test possible.
    """
    components = CrisisComponents(
        top={
            "complacency": complacency_state(path),
            "acceleration": acceleration_state(path),
            "fragility": fragility_state(path),
        },
        bottom={"oversold": oversold_state(path), "dd_maturity": drawdown_maturity_state(path)},
    )
    binary = latched_state(components, path.index)
    graded = latched_state(components, path.index, graded=True)

    assert set(binary.dropna().unique()) <= {0.0, 1.0}
    assert graded.dropna().gt(0).any(), "graded latch never armed"
    assert graded.dropna().between(0.0, 1.0).all()
    # same episodes, different magnitudes
    pd.testing.assert_series_equal(
        (binary > 0).astype("float64"), (graded > 0).astype("float64"), check_names=False
    )
    assert not graded.dropna().isin({0.0, 1.0}).all(), "graded latch is still effectively binary"

    # curvature bites on the graded state and cannot bite on the binary one
    assert cash_ratio(binary, curvature=3.0).equals(cash_ratio(binary, curvature=1.0))
    assert not cash_ratio(graded, curvature=3.0).equals(cash_ratio(graded, curvature=1.0))


def test_cash_ratio_curvature_is_monotone_and_validated() -> None:
    state = pd.Series([0.0, 0.25, 0.5, 0.75, 1.0])
    linear = cash_ratio(state, cap=1.0, curvature=1.0)
    convex = cash_ratio(state, cap=1.0, curvature=2.0)
    concave = cash_ratio(state, cap=1.0, curvature=0.5)
    # convex de-risks less in the middle, concave more; endpoints are pinned
    assert (convex <= linear + 1e-12).all() and (concave >= linear - 1e-12).all()
    assert float(convex.iloc[0]) == 0.0 and float(convex.iloc[-1]) == pytest.approx(1.0)
    with pytest.raises(ValueError):
        cash_ratio(state, curvature=0.0)


def test_latch_releases_on_the_bear_duration_deadman() -> None:
    """A bottom signal that never arrives must not hold the latch forever."""
    index = pd.bdate_range("2000-01-03", periods=1500)
    top = pd.Series(1.0, index=index)  # permanently screaming "top"
    bottom = pd.Series(0.0, index=index)  # and never confirming a bottom
    components = CrisisComponents(
        top={"a": top, "b": top, "c": top}, bottom={"d": bottom, "e": bottom}
    )
    state = latched_state(components, index, max_hold_days=252)
    runs = state.groupby((state != state.shift()).cumsum()).size()
    assert float(state.max()) == 1.0
    assert int(runs[state.groupby((state != state.shift()).cumsum()).first() == 1.0].max()) <= 252


def test_term_spread_and_credit_states_are_causal() -> None:
    """Exogenous axes must not peek either, and both are ranked against history."""
    months = pd.date_range("1960-01-31", periods=700, freq="ME")
    rng = np.random.default_rng(23)
    long_yield = pd.Series(5.0 + rng.normal(0, 0.5, len(months)).cumsum() * 0.02, index=months)
    short_yield = pd.Series(4.5 + rng.normal(0, 0.5, len(months)).cumsum() * 0.02, index=months)
    dates = pd.bdate_range("1965-01-01", "2015-12-31")
    half = len(dates) // 2

    full = term_spread_state(long_yield, short_yield, dates).iloc[:half]
    trunc = term_spread_state(
        long_yield[long_yield.index <= dates[half]],
        short_yield[short_yield.index <= dates[half]],
        dates[:half],
    )
    pd.testing.assert_series_equal(full, trunc, check_names=False)

    spread = (long_yield - short_yield).abs() + 0.5
    credit = credit_stress_state(spread, dates, change_window=6, min_periods=120)
    assert credit.dropna().between(0.0, 1.0).all()


def test_correlation_state_rises_when_markets_move_together() -> None:
    """The one axis family that is not a function of a single market's prices."""
    index = pd.bdate_range("2000-01-03", periods=2600)
    rng = np.random.default_rng(41)
    common = rng.normal(0.0, 0.01, len(index))
    panel = pd.DataFrame(
        {f"m{i}": rng.normal(0.0, 0.01, len(index)) for i in range(5)}, index=index
    )
    coupled = panel.copy()
    coupled.iloc[2000:] = coupled.iloc[2000:].add(common[2000:] * 3, axis=0)
    state = correlation_state(coupled, index, min_periods=500)
    assert float(state.iloc[2300:].mean()) > float(state.iloc[1000:1800].mean())
    assert state.dropna().between(0.0, 1.0).all()


def test_absorption_state_detects_one_factor_collapse() -> None:
    index = pd.bdate_range("2000-01-03", periods=2600)
    rng = np.random.default_rng(43)
    independent = pd.DataFrame(
        {f"m{i}": rng.normal(0.0, 0.01, len(index)) for i in range(6)}, index=index
    )
    one_factor = independent.copy()
    shock = rng.normal(0.0, 0.03, len(index))
    one_factor.iloc[1800:] = one_factor.iloc[1800:].add(shock[1800:], axis=0)
    state = absorption_state(one_factor, index, min_periods=300)
    assert float(state.iloc[2200:].mean()) > float(state.iloc[900:1500].mean())
    assert state.dropna().between(0.0, 1.0).all()


def test_contagion_breadth_is_a_level_not_a_rank() -> None:
    """Interpretable units on purpose: 'two thirds of the world is down 10%'."""
    index = pd.bdate_range("2000-01-03", periods=600)
    rising = pd.Series(np.linspace(100.0, 200.0, len(index)), index=index)
    falling = pd.Series(np.linspace(200.0, 100.0, len(index)), index=index)
    panel = pd.DataFrame({"a": rising, "b": rising, "c": falling, "d": falling}, index=index)
    state = contagion_breadth_state(panel, index, min_drawdown=0.10)
    assert float(state.iloc[-1]) == pytest.approx(0.5)
    assert float(state.iloc[0]) == pytest.approx(0.0)


def test_resonance_axes_are_causal() -> None:
    index = pd.bdate_range("2000-01-03", periods=2200)
    rng = np.random.default_rng(47)
    panel = pd.DataFrame(
        {f"m{i}": rng.normal(0.0, 0.01, len(index)) for i in range(5)}, index=index
    )
    half = len(index) // 2
    full = correlation_state(panel, index, min_periods=400).iloc[:half]
    trunc = correlation_state(panel.iloc[:half], index[:half], min_periods=400)
    pd.testing.assert_series_equal(full, trunc, check_names=False)

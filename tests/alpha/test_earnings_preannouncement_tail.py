"""Spec for the v3 tail-risk layers on the CN pre-announcement drift book.

Two contracts every layer here must honour, and both are load-bearing for the research verdict:

1. **Causal / truncation-invariant** — cutting future bars off the panel may never change what a
   layer said about earlier bars. ``run_experiment``'s truncation gate enforces the same thing on
   the composed signal; these tests pin it at unit level so a failure names the culprit.
2. **De-risking only** — a tail layer may shrink or delay exposure, never add it. That is what
   makes the third pass honest: a layer that cannot manufacture exposure cannot manufacture alpha.

No network, no fixtures on disk: every panel is built inline.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.earnings_preannouncement_tail import (
    apply_drawdown_guard,
    apply_position_stop,
    apply_regime_gate,
    apply_vol_target,
    as_construct,
    compose,
    confirmed_surprise,
    event_age,
    market_index,
    regime_scale,
    since_event_return,
)


def _idx(n: int) -> pd.DatetimeIndex:
    return pd.date_range("2020-01-02", periods=n, freq="B", tz="UTC")


def _panels(n: int = 40) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """(close, surprise, weights) — A trends up with a live event, B is a flat filler name."""
    idx = _idx(n)
    rng = np.random.default_rng(7)
    a = 10.0 * np.exp(np.cumsum(rng.normal(0.002, 0.02, n)))
    b = 10.0 * np.exp(np.cumsum(rng.normal(0.000, 0.02, n)))
    close = pd.DataFrame({"A": a, "B": b}, index=idx)
    surprise = pd.DataFrame(np.nan, index=idx, columns=["A", "B"])
    surprise.iloc[5:25, 0] = 40.0
    surprise.iloc[10:30, 1] = -30.0
    weights = pd.DataFrame(0.5, index=idx, columns=["A", "B"])
    return close, surprise, weights


# ------------------------------------------------------------------------------ event bookkeeping --
def test_event_age_counts_bars_since_pub_date_and_is_nan_off_event() -> None:
    _, surprise, _ = _panels()
    age = event_age(surprise)
    assert np.isnan(age.iloc[4, 0])  # before the event is visible
    assert age.iloc[5, 0] == 0.0  # the pub_date bar itself
    assert age.iloc[9, 0] == 4.0
    assert np.isnan(age.iloc[25, 0])  # stale again


def test_since_event_return_is_measured_from_the_pub_date_close() -> None:
    close, surprise, _ = _panels()
    move = since_event_return(surprise, close)
    assert move.iloc[5, 0] == pytest.approx(0.0)
    expected = close.iloc[9, 0] / close.iloc[5, 0] - 1.0
    assert move.iloc[9, 0] == pytest.approx(expected)


def test_confirmed_surprise_drops_names_the_price_disagrees_with() -> None:
    idx = _idx(12)
    close = pd.DataFrame({"A": np.linspace(10.0, 8.0, 12)}, index=idx)  # falls after the good news
    surprise = pd.DataFrame(np.nan, index=idx, columns=["A"])
    surprise.iloc[2:10, 0] = 50.0
    assert confirmed_surprise(surprise, close, confirm_days=3)["A"].notna().sum() == 0


def test_confirmed_surprise_waits_confirm_days_then_keeps_agreeing_names() -> None:
    idx = _idx(12)
    close = pd.DataFrame({"A": np.linspace(10.0, 14.0, 12)}, index=idx)  # rises after the good news
    surprise = pd.DataFrame(np.nan, index=idx, columns=["A"])
    surprise.iloc[2:10, 0] = 50.0
    kept = confirmed_surprise(surprise, close, confirm_days=3)["A"]
    assert kept.iloc[2:5].isna().all()  # inside the confirmation window: not yet tradable
    assert (kept.iloc[5:10] == 50.0).all()  # confirmed and still live
    assert kept.iloc[10:].isna().all()  # stale


def test_confirmed_surprise_keeps_a_negative_surprise_the_price_also_agrees_with() -> None:
    idx = _idx(12)
    close = pd.DataFrame({"A": np.linspace(10.0, 6.0, 12)}, index=idx)
    surprise = pd.DataFrame(np.nan, index=idx, columns=["A"])
    surprise.iloc[2:10, 0] = -50.0
    assert (confirmed_surprise(surprise, close, confirm_days=1)["A"].iloc[3:10] == -50.0).all()


# ---------------------------------------------------------------------------------- regime filter --
def test_regime_scale_is_binary_lagged_and_defaults_to_invested_during_warmup() -> None:
    close, _, _ = _panels(60)
    scale = regime_scale(close, window=10)
    assert set(np.unique(scale.to_numpy())) <= {0.0, 1.0}
    assert scale.iloc[:10].eq(1.0).all()  # no moving average yet -> no opinion -> stay invested
    idx = market_index(close)
    ma = idx.rolling(10, min_periods=10).mean()
    # the decision on bar t reflects the index/MA relation as of t-1, never t
    assert scale.iloc[20] == float(idx.iloc[19] > ma.iloc[19])


def test_apply_regime_gate_only_ever_removes_exposure() -> None:
    close, _, weights = _panels(60)
    gated = apply_regime_gate(weights, close, window=10)
    assert (gated.abs() <= weights.abs() + 1e-12).all().all()


def test_regime_scale_rejects_a_degenerate_window() -> None:
    close, _, _ = _panels(10)
    with pytest.raises(ValueError, match="window"):
        regime_scale(close, window=1)


# ------------------------------------------------------------------------------- per-name stop -----
def test_position_stop_flattens_a_leg_after_its_entry_price_breaches_the_stop() -> None:
    idx = _idx(8)
    close = pd.DataFrame({"A": [10.0, 9.5, 9.0, 7.5, 7.0, 7.0, 7.0, 7.0]}, index=idx)
    weights = pd.DataFrame(1.0, index=idx, columns=["A"])
    stopped = apply_position_stop(weights, close, stop=0.20)["A"]
    assert (stopped.iloc[:3] == 1.0).all()  # -10% at bar 2: still inside the stop
    assert (stopped.iloc[3:] == 0.0).all()  # -25% at bar 3: flat for the rest of the leg


def test_position_stop_resets_on_a_new_leg_and_never_re_enters_within_one() -> None:
    idx = _idx(8)
    close = pd.DataFrame({"A": [10.0, 7.0, 9.9, 10.0, 10.0, 10.0, 10.0, 10.0]}, index=idx)
    weights = pd.DataFrame({"A": [1.0, 1.0, 1.0, 0.0, 1.0, 1.0, 1.0, 1.0]}, index=idx)
    stopped = apply_position_stop(weights, close, stop=0.20)["A"]
    assert stopped.iloc[1] == 0.0  # -30% -> stopped
    assert stopped.iloc[2] == 0.0  # price recovered, but the leg stays flat (no re-entry)
    assert (stopped.iloc[4:] == 1.0).all()  # the signal dropped it at bar 3 -> a fresh leg


def test_position_stop_rejects_an_out_of_range_threshold() -> None:
    close, _, weights = _panels(10)
    with pytest.raises(ValueError, match="stop"):
        apply_position_stop(weights, close, stop=1.5)


# ------------------------------------------------------------------------------ vol target / guard --
def test_vol_target_never_levers_the_book_above_max_gross() -> None:
    close, _, weights = _panels(200)
    out = apply_vol_target(weights, close, target_vol=0.12, window=63, max_gross=1.0)
    assert out.abs().sum(axis=1).max() <= 1.0 + 1e-9
    assert np.isfinite(out.to_numpy()).all()


def test_vol_target_leaves_a_permanently_flat_book_flat_instead_of_dividing_by_zero() -> None:
    close, _, _ = _panels(120)
    flat = pd.DataFrame(0.0, index=close.index, columns=close.columns)
    out = apply_vol_target(flat, close, window=20)
    assert np.isfinite(out.to_numpy()).all()
    assert out.to_numpy().sum() == pytest.approx(0.0)


def test_drawdown_guard_stands_the_book_aside_after_a_deep_loss() -> None:
    idx = _idx(10)
    close = pd.DataFrame({"A": [10.0, 9.0, 8.0, 7.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0]}, index=idx)
    weights = pd.DataFrame(1.0, index=idx, columns=["A"])
    guarded = apply_drawdown_guard(weights, close, threshold=0.20)["A"]
    assert guarded.iloc[0] == 1.0
    assert guarded.iloc[-1] == 0.0
    assert (guarded <= 1.0).all()


# ------------------------------------------------------------------------ composition / construct ---
def test_compose_chains_layers_in_order() -> None:
    close, _, weights = _panels(60)
    chained = compose(
        lambda w, c: apply_regime_gate(w, c, window=10),
        lambda w, c: apply_position_stop(w, c, stop=0.10),
    )(weights, close)
    separate = apply_position_stop(apply_regime_gate(weights, close, window=10), close, stop=0.10)
    pd.testing.assert_frame_equal(chained, separate)


def test_as_construct_reapplies_market_structure_so_a_custom_layer_cannot_short_a_shares() -> None:
    close, _, weights = _panels(30)
    construct = as_construct(lambda w, _c: -w, market="cn.stock")
    out = construct(weights, {"close": close})
    assert (out.to_numpy() >= 0.0).all()  # cn.stock forbids single-name shorts


def test_as_construct_without_a_market_is_a_bare_layer() -> None:
    close, _, weights = _panels(30)
    out = as_construct(lambda w, _c: w * 0.5)(weights, {"close": close})
    pd.testing.assert_frame_equal(out, weights * 0.5)


# --------------------------------------------------------------------------------- causality --------
@pytest.mark.parametrize(
    "layer",
    [
        pytest.param(lambda w, c: apply_regime_gate(w, c, window=10), id="regime_gate"),
        pytest.param(lambda w, c: apply_vol_target(w, c, window=10), id="vol_target"),
        pytest.param(lambda w, c: apply_drawdown_guard(w, c, threshold=0.10), id="drawdown_guard"),
        pytest.param(lambda w, c: apply_position_stop(w, c, stop=0.10), id="position_stop"),
    ],
)
def test_weight_layers_are_truncation_invariant(layer: object) -> None:
    close, _, weights = _panels(120)
    cut = 90
    full = layer(weights, close)  # type: ignore[operator]
    trunc = layer(weights.iloc[:cut], close.iloc[:cut])  # type: ignore[operator]
    pd.testing.assert_frame_equal(full.iloc[:cut], trunc)


def test_confirmed_surprise_is_truncation_invariant() -> None:
    close, surprise, _ = _panels(120)
    cut = 90
    full = confirmed_surprise(surprise, close, confirm_days=5)
    trunc = confirmed_surprise(surprise.iloc[:cut], close.iloc[:cut], confirm_days=5)
    pd.testing.assert_frame_equal(full.iloc[:cut], trunc)


def test_confirmed_surprise_is_a_subset_of_the_raw_surprise() -> None:
    close, surprise, _ = _panels(120)
    kept = confirmed_surprise(surprise, close, confirm_days=5)
    live = kept.notna()
    assert surprise.notna()[live].all().all()  # never invents an event
    pd.testing.assert_frame_equal(kept[live], surprise[live])  # never changes its value
    assert live.to_numpy().sum() < surprise.notna().to_numpy().sum()  # strictly a filter

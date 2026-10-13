from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.portfolio.sizing import (
    OrderRule,
    cap_gross,
    cap_position,
    max_positions,
    scale_to_gross,
)


def _weights(rows: list[list[float]], cols: list[str] | None = None) -> pd.DataFrame:
    """(dates x tickers) weight panel from a list of rows, deterministic B-day index."""
    idx = pd.date_range("2020-01-01", periods=len(rows), freq="B", tz="UTC")
    columns = cols if cols is not None else [f"S{i}" for i in range(len(rows[0]))]
    return pd.DataFrame(rows, index=idx, columns=columns, dtype=float)


# --------------------------------------------------------------------------- cap_position


def test_cap_position_clips_large_keeps_small() -> None:
    w = _weights([[0.4, 0.05]])
    out = cap_position(w, max_weight=0.1)
    assert out.iloc[0, 0] == 0.1  # 0.4 clipped to the per-name cap
    assert out.iloc[0, 1] == 0.05  # already under the cap -> untouched


def test_cap_position_preserves_sign() -> None:
    w = _weights([[-0.4, 0.4]])
    out = cap_position(w, max_weight=0.1)
    assert out.iloc[0, 0] == -0.1  # short leg clipped in magnitude, sign kept
    assert out.iloc[0, 1] == 0.1


def test_cap_position_nan_safe() -> None:
    w = _weights([[np.nan, 0.4]])
    out = cap_position(w, max_weight=0.1)
    assert not np.isnan(out.to_numpy()).any()
    assert out.iloc[0, 0] == 0.0  # missing name -> flat


def test_cap_position_idempotent() -> None:
    w = _weights([[0.4, -0.3, 0.05]])
    once = cap_position(w, max_weight=0.1)
    twice = cap_position(once, max_weight=0.1)
    assert np.allclose(once.to_numpy(), twice.to_numpy())


def test_cap_position_preserves_shape_and_labels() -> None:
    w = _weights([[0.4, 0.05], [0.2, 0.2]])
    out = cap_position(w, max_weight=0.1)
    assert list(out.index) == list(w.index)
    assert list(out.columns) == list(w.columns)


# --------------------------------------------------------------------------- cap_gross


def test_cap_gross_scales_down_over_budget() -> None:
    w = _weights([[1.0, -1.0]])  # gross = 2.0
    out = cap_gross(w, max_gross=1.0)
    assert np.isclose(out.abs().sum(axis=1).iloc[0], 1.0)
    assert np.allclose(out.iloc[0].to_numpy(), [0.5, -0.5])  # pro-rata 0.5x


def test_cap_gross_leaves_under_budget_unchanged() -> None:
    w = _weights([[0.3, -0.2]])  # gross = 0.5 < 1.0
    out = cap_gross(w, max_gross=1.0)
    assert np.allclose(out.iloc[0].to_numpy(), [0.3, -0.2])


def test_cap_gross_is_per_date() -> None:
    w = _weights([[1.0, -1.0], [0.3, -0.2]])  # gross 2.0 then 0.5
    out = cap_gross(w, max_gross=1.0)
    assert np.allclose(out.iloc[0].to_numpy(), [0.5, -0.5])  # over-budget date scaled
    assert np.allclose(out.iloc[1].to_numpy(), [0.3, -0.2])  # under-budget date untouched


def test_cap_gross_zero_row_stays_zero() -> None:
    w = _weights([[0.0, 0.0]])
    out = cap_gross(w, max_gross=1.0)
    assert np.allclose(out.iloc[0].to_numpy(), [0.0, 0.0])


def test_cap_gross_nan_safe_and_idempotent() -> None:
    w = _weights([[np.nan, 1.5]])  # NaN -> 0, gross 1.5 > 1.0
    out = cap_gross(w, max_gross=1.0)
    assert not np.isnan(out.to_numpy()).any()
    assert np.isclose(out.abs().sum(axis=1).iloc[0], 1.0)
    assert np.allclose(cap_gross(out, max_gross=1.0).to_numpy(), out.to_numpy())


# --------------------------------------------------------------------------- scale_to_gross


def test_scale_to_gross_hits_target_l1() -> None:
    w = _weights([[0.4, -0.4], [0.1, 0.1]])  # gross 0.8 then 0.2
    out = scale_to_gross(w, gross=1.0)
    assert np.allclose(out.abs().sum(axis=1).to_numpy(), [1.0, 1.0])


def test_scale_to_gross_zero_row_stays_zero() -> None:
    w = _weights([[0.0, 0.0], [0.5, 0.5]])
    out = scale_to_gross(w, gross=1.0)
    assert np.allclose(out.iloc[0].to_numpy(), [0.0, 0.0])  # all-zero stays zero
    assert np.isclose(out.abs().sum(axis=1).iloc[1], 1.0)


def test_scale_to_gross_custom_target() -> None:
    w = _weights([[0.4, -0.4]])
    out = scale_to_gross(w, gross=2.0)
    assert np.isclose(out.abs().sum(axis=1).iloc[0], 2.0)
    assert np.allclose(out.iloc[0].to_numpy(), [1.0, -1.0])  # direction preserved


def test_scale_to_gross_nan_safe_and_idempotent() -> None:
    w = _weights([[np.nan, 0.5]])
    out = scale_to_gross(w, gross=1.0)
    assert not np.isnan(out.to_numpy()).any()
    assert np.isclose(out.abs().sum(axis=1).iloc[0], 1.0)
    assert np.allclose(scale_to_gross(out, gross=1.0).to_numpy(), out.to_numpy())


# --------------------------------------------------------------------------- max_positions


def test_max_positions_keeps_top_k() -> None:
    w = _weights([[0.5, 0.3, 0.1, 0.05]])
    out = max_positions(w, k=2)
    assert np.allclose(out.iloc[0].to_numpy(), [0.5, 0.3, 0.0, 0.0])  # only top-2 by |w|


def test_max_positions_uses_magnitude_not_sign() -> None:
    w = _weights([[0.1, -0.9, 0.2]])
    out = max_positions(w, k=1)
    assert np.allclose(out.iloc[0].to_numpy(), [0.0, -0.9, 0.0])  # biggest |w| is the short


def test_max_positions_ties_deterministic() -> None:
    # two names tie on |weight|; column order breaks the tie reproducibly
    w = _weights([[0.5, 0.5, 0.3]])
    out = max_positions(w, k=2)
    assert np.allclose(out.iloc[0].to_numpy(), [0.5, 0.5, 0.0])
    # idempotent / stable: re-running on a relabeled-but-equal panel gives same survivors
    again = max_positions(out, k=2)
    assert np.allclose(again.to_numpy(), out.to_numpy())


def test_max_positions_fewer_than_k_all_survive() -> None:
    w = _weights([[0.5, 0.3]])
    out = max_positions(w, k=10)
    assert np.allclose(out.iloc[0].to_numpy(), [0.5, 0.3])


def test_max_positions_is_per_date() -> None:
    w = _weights([[0.5, 0.3, 0.1], [0.1, 0.6, 0.2]])
    out = max_positions(w, k=1)
    assert np.allclose(out.iloc[0].to_numpy(), [0.5, 0.0, 0.0])
    assert np.allclose(out.iloc[1].to_numpy(), [0.0, 0.6, 0.0])  # each date ranked alone


def test_max_positions_nan_safe() -> None:
    w = _weights([[np.nan, 0.4, 0.1]])
    out = max_positions(w, k=1)
    assert not np.isnan(out.to_numpy()).any()
    assert np.allclose(out.iloc[0].to_numpy(), [0.0, 0.4, 0.0])


# --------------------------------------------------------------------------- causality


def test_all_sizers_are_causal() -> None:
    # bump a LATE row hard; every per-date sizer must leave EARLIER rows untouched.
    base = _weights([[0.4, -0.3, 0.2], [0.1, 0.5, 0.05], [0.6, 0.2, 0.1]])
    bumped = base.copy()
    bumped.iloc[-1] = [9.0, -9.0, 9.0]
    for fn in (cap_position, cap_gross, scale_to_gross, max_positions):
        b = fn(base)
        u = fn(bumped)
        assert np.allclose(b.iloc[:-1].to_numpy(), u.iloc[:-1].to_numpy()), fn.__name__


def test_usable_as_construct_hook() -> None:
    # the documented composition: (weights, bundle) -> weights, bundle ignored.
    construct = lambda w, b: cap_position(max_positions(w, k=2), max_weight=0.15)  # noqa: E731
    w = _weights([[0.4, 0.3, 0.2, 0.1], [0.05, 0.5, 0.2, 0.25]])
    out = construct(w, {"close": pd.DataFrame()})
    assert (out.abs() <= 0.15 + 1e-12).to_numpy().all()  # per-name cap holds
    assert (out != 0).sum(axis=1).max() <= 2  # at most k names held per date


# --- OrderRule: share-space order filter at order-sizing time (qs-2ytu.10) -------------------


def test_order_rule_default_is_identity() -> None:
    rule = OrderRule()
    assert rule.order_qty(1_100.0, 1_000.0, 6.0, lot=100.0) == 100.0
    assert rule.order_qty(1_000.0, 1_000.0, 6.0, lot=100.0) == 0.0


def test_order_rule_band_skips_resize_within_b_lots() -> None:
    rule = OrderRule(band_lots=1.0)
    assert rule.order_qty(1_100.0, 1_000.0, 6.0, lot=100.0) == 0.0  # one-lot residue: skipped
    assert rule.order_qty(900.0, 1_000.0, 6.0, lot=100.0) == 0.0
    assert rule.order_qty(1_200.0, 1_000.0, 6.0, lot=100.0) == 200.0  # two lots: sent


def test_order_rule_min_ticket_skips_small_resize_only() -> None:
    rule = OrderRule(min_ticket=10_000.0)
    assert rule.order_qty(1_500.0, 1_000.0, 6.0, lot=100.0) == 0.0  # CNY 3,000 resize
    assert rule.order_qty(3_000.0, 1_000.0, 6.0, lot=100.0) == 2_000.0  # CNY 12,000


def test_order_rule_never_blocks_entries_exits_or_flips() -> None:
    rule = OrderRule(min_ticket=1e9, band_lots=1e6)
    assert rule.order_qty(100.0, 0.0, 6.0, lot=100.0) == 100.0  # entry
    assert rule.order_qty(0.0, 100.0, 6.0, lot=100.0) == -100.0  # full exit
    assert rule.order_qty(-100.0, 100.0, 6.0, lot=100.0) == -200.0  # flip


def test_order_rule_rejects_negative_knobs() -> None:
    with pytest.raises(ValueError):
        OrderRule(min_ticket=-1.0)

from __future__ import annotations

import pandas as pd
import pytest

from quant.portfolio.construction import expectancy_weight


def _frame(rows: dict[str, list[float]], start: str = "2020-01-01") -> pd.DataFrame:
    n = len(next(iter(rows.values())))
    idx = pd.date_range(start, periods=n, freq="B", tz="UTC")
    return pd.DataFrame(rows, index=idx)


def _closed_trades_then_probe(
    pnls: list[float], *, probe_weight: float = 1.0, pad: int = 10
) -> tuple[list[float], list[float]]:
    """One 1-bar trade per pnl (separated by a flat bar, so `trades_from_weights` never merges
    two into one segment), a flat gap, then a final PROBE bar holding `probe_weight` — an
    open (not yet closed) position whose OWN return can't matter, only used to read the scale
    `expectancy_weight` assigns given every earlier trade already closed."""
    weights: list[float] = []
    returns: list[float] = []
    for pnl in pnls:
        weights += [1.0, 0.0]
        returns += [pnl, 0.0]
    weights += [0.0] * pad
    returns += [0.0] * pad
    weights += [probe_weight]
    returns += [0.0]
    return weights, returns


def test_untested_ticker_scales_to_floor() -> None:
    # fewer than min_trades closed trades anywhere in the window -> not enough history to
    # trust an edge estimate, so the raw weight is scaled all the way down to `floor`.
    w, r = _closed_trades_then_probe([0.02, 0.02])  # only 2 trades, min_trades default is 5
    weights = _frame({"A": w})
    returns = _frame({"A": r})

    out = expectancy_weight(weights, returns, window=252, min_trades=5, floor=0.0, cap=2.0)

    assert out["A"].iloc[-1] == 0.0


def test_positive_edge_scales_up_negative_edge_scales_down() -> None:
    win_pnls = [0.02] * 8 + [-0.01] * 2  # win_rate=0.8, risk_reward=2.0 -> strong positive edge
    lose_pnls = [0.01] * 2 + [-0.02] * 8  # win_rate=0.2, risk_reward=0.5 -> negative edge
    win_w, win_r = _closed_trades_then_probe(win_pnls)
    lose_w, lose_r = _closed_trades_then_probe(lose_pnls)
    weights = _frame({"WIN": win_w, "LOSE": lose_w})
    returns = _frame({"WIN": win_r, "LOSE": lose_r})

    out = expectancy_weight(weights, returns, window=252, min_trades=5, floor=0.0, cap=2.0)

    assert out["WIN"].iloc[-1] == pytest.approx(2.0)  # maxed-out edge -> scale == cap
    assert out["LOSE"].iloc[-1] == pytest.approx(0.0)  # negative edge -> scale == floor


def test_scale_never_flips_the_raw_weight_sign() -> None:
    # a short (negative raw weight) probe with a positive edge scales UP in magnitude but
    # stays short: flipping the sign of BOTH weight and return leaves each trade's pnl (and
    # therefore the edge score) unchanged, but the probe's held sign is negative.
    pnls = [0.02] * 8 + [-0.01] * 2
    w, r = _closed_trades_then_probe(pnls, probe_weight=-1.0)
    weights = _frame({"A": [-x for x in w[:-1]] + [w[-1]]})
    returns = _frame({"A": [-x for x in r]})

    out = expectancy_weight(weights, returns, window=252, min_trades=5, floor=0.0, cap=2.0)

    assert out["A"].iloc[-1] == pytest.approx(-2.0)


def test_causal_truncation_invariance() -> None:
    # date t's scale must depend only on trades closed strictly before t — appending brand
    # new (and oppositely-signed) trades after the evaluation date must not move it.
    win_pnls = [0.02] * 8 + [-0.01] * 2
    w, r = _closed_trades_then_probe(win_pnls)
    weights_short = _frame({"A": w})
    returns_short = _frame({"A": r})
    eval_pos = len(w) - 1  # the probe bar

    extra_pnls = [-0.05] * 8  # a run of fresh losses appended AFTER the evaluation bar
    tail_w: list[float] = []
    tail_r: list[float] = []
    for pnl in extra_pnls:
        tail_w += [1.0, 0.0]
        tail_r += [pnl, 0.0]
    weights_long = _frame({"A": w + tail_w})
    returns_long = _frame({"A": r + tail_r})

    short_out = expectancy_weight(weights_short, returns_short, window=252, min_trades=5)
    long_out = expectancy_weight(weights_long, returns_long, window=252, min_trades=5)

    assert short_out["A"].iloc[eval_pos] == pytest.approx(long_out["A"].iloc[eval_pos])


def test_no_trades_anywhere_returns_floor() -> None:
    weights = _frame({"A": [0.0] * 10})
    returns = _frame({"A": [0.0] * 10})

    out = expectancy_weight(weights, returns, floor=0.0)

    assert (out["A"] == 0.0).all()

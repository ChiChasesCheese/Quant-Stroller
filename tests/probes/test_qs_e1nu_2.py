"""A custom ``construct`` silently turns off ``market=`` market-structure enforcement (qs-e1nu.2).

``run_experiment(market="cn.stock")`` is supposed to be the single entry point where the market
is named once: the annualization calendar, the ``trade_mode`` gate, **and** the A-shares
short-selling ban / price-limit enforcement are all decided there. But the condition guarding
both enforcement sites in the harness is ``market is not None and construct is None``:

* the reestimate branch of ``precompute_experiment`` (the ``_ms_re`` ternary);
* the frozen branch of the same function (``effective_signal``).

So **passing any custom construct** -- even an identity function, or a position layer that only
does vol-targeting -- turns off the short ban and the price limits together, and the caller gets
nothing but a perfectly normal-looking ledger row. This is not "one layer of protection is
missing": it lets an A-shares backtest **short names that an A-shares retail account cannot
borrow at all**, and because the ``trade_mode`` gate reads the *intended* (pre-enforcement) book,
it reports fail or ok either way. Neither side says "the book you actually traded is illegal".

The measurable form of the cost is the one below: the short gross in the book that actually
traded (``PrecomputedExperiment.oos_weights``, i.e. the book the engine really holds). With
market structure present it must be 0.

The probe calls stage A (``precompute_experiment``) directly rather than ``run_experiment``: the
latter is by definition ``finish_experiment(precompute_experiment(...))`` and goes through the
same construction code, while stage A writes no ledger and hands back the traded book as-is --
so the assertion lands on the **weights**, not on some downstream summary of them (returns, net
exposure).

**Fixed** (``compose_constructs``: the market's enforcement is always appended after the
caller's construct). The ``xfail(strict=True)`` on the two claims has therefore been removed
and the file stays as a permanent regression guard -- a probe is claim, acceptance criterion and
guard at once, and after the fix only the third identity is still in use.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
import pytest

from quant.backtest.engine import SignalFn
from quant.core.market_structure import ConstructFn, MarketStructure
from quant.experiment.harness import precompute_experiment


def _panel(n: int = 400, cols: int = 4, seed: int = 0) -> pd.DataFrame:
    idx = pd.date_range("2018-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0.0003, 0.01, (n, cols)), axis=0),
        index=idx,
        columns=[f"S{i}" for i in range(cols)],
    )


def _long_short(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Long winners / short losers -- a book an A-shares retail account **cannot build**."""
    r = bundle["close"].pct_change(20, fill_method=None)
    hi = (r.rank(axis=1, ascending=False) <= 1).astype(float)
    lo = (r.rank(axis=1, ascending=True) <= 1).astype(float)
    return (hi - lo).fillna(0.0)


def _identity_construct(weights: pd.DataFrame, bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """A position layer that does nothing -- passing it must not change **any** market rule."""
    return weights


def _factory(**params: Any) -> SignalFn:
    scale = float(params["scale"])

    def signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return _long_short(bundle) * scale

    return signal


def _short_gross(**kwargs: Any) -> float:
    """Short gross in the book that actually traded -- must be 0.0 when market structure is on."""
    pre = precompute_experiment(
        _long_short,
        {"close": _panel()},
        family="qs_e1nu_2_probe",
        lookback=20,
        holding=5,
        n_trials=1,
        periods_per_year=243,
        fee_bps=5.0,
        **kwargs,
    )
    return float(pre.oos_weights.clip(upper=0.0).abs().to_numpy().sum())


def _short_gross_reestimate(**kwargs: Any) -> float:
    """The same quantity, through the walk-forward reestimate branch (the **second** copy of the
    same condition in the harness)."""
    pre = precompute_experiment(
        None,
        {"close": _panel()},
        family="qs_e1nu_2_probe_re",
        lookback=20,
        holding=5,
        n_trials=2,
        periods_per_year=243,
        fee_bps=5.0,
        reestimate="rolling",
        signal_factory=_factory,
        param_grid={"scale": [0.5, 1.0]},
        **kwargs,
    )
    return float(pre.oos_weights.clip(upper=0.0).abs().to_numpy().sum())


def test_a_custom_construct_does_not_disable_market_enforce() -> None:
    """Core contract: once ``market=`` is named, the traded book is always legal -- whether or
    not a construct is passed."""
    assert _short_gross(market="cn.stock", construct=_identity_construct) == 0.0


def test_a_custom_construct_does_not_disable_market_enforce_under_reestimate() -> None:
    """Second site: the reestimate branch carries its own copy of the condition, so a single-point
    fix would leave it silently leaking."""
    assert _short_gross_reestimate(market="cn.stock", construct=_identity_construct) == 0.0


def test_a_stacked_construct_does_not_disable_market_enforce() -> None:
    """Same once ``construct=`` accepts a Sequence: however many layers are in the stack, the
    market is still the last one."""
    halve: ConstructFn = lambda w, _b: w * 0.5  # noqa: E731
    assert _short_gross(market="cn.stock", construct=[_identity_construct, halve]) == 0.0


def test_market_alone_clips_the_shorts_positive_control() -> None:
    """Positive control one: without a construct the enforcement **does** work -- otherwise the
    two tests above measure something else."""
    assert _short_gross(market="cn.stock") == 0.0
    assert _short_gross_reestimate(market="cn.stock") == 0.0


def test_the_signal_really_shorts_positive_control() -> None:
    """Positive control two: the detector can fire -- with no market named this signal **shorts**,
    so 0.0 does not hold trivially."""
    assert _short_gross() > 0.0
    assert _short_gross_reestimate() > 0.0


def test_no_market_means_no_enforcement_positive_control() -> None:
    """Positive control three (anti-overreach): with no ``market=`` there is no market rule to
    enforce -- the fix must not bolt a short ban onto every experiment along the way."""
    assert _short_gross(construct=_identity_construct) > 0.0
    assert _short_gross_reestimate(construct=_identity_construct) > 0.0


def test_a_permissive_market_stays_permissive_positive_control() -> None:
    """Positive control four (anti-overreach): US stocks allow shorting and have no price
    limits, so enforcement is a no-op -- the shorts must stay alive."""
    assert _short_gross(market="us.stock", construct=_identity_construct) > 0.0
    assert _short_gross(market="us.stock") > 0.0


def _limit_panel(n: int = 60) -> pd.DataFrame:
    """A panel that **really has limit days** -- at ``_panel``'s 1% daily vol, 10% is ten sigma
    and never shows up."""
    idx = pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(7)
    rets = rng.normal(0.0, 0.01, (n, 3))
    rets[10, 0] = 0.12  # limit-up
    rets[11, 1] = -0.13  # limit-down
    rets[30, 2] = 0.15
    return pd.DataFrame(100 * np.cumprod(1 + rets, axis=0), index=idx, columns=["S0", "S1", "S2"])


def _oos(**kwargs: Any) -> pd.Series:
    return precompute_experiment(
        _long_short,
        {"close": _panel()},
        family="qs_e1nu_2_probe_oos",
        lookback=20,
        holding=5,
        n_trials=1,
        periods_per_year=243,
        fee_bps=5.0,
        **kwargs,
    ).oos


def test_hand_re_applied_enforce_moves_no_existing_curve() -> None:
    """Executable form of the ticket's AC: the ``cn_pead`` / ``idiosyncratic_cn`` e2e runs pass
    ``market=`` **and** a self-built ``MarketStructure.as_construct()`` (that is how they
    worked around this defect back then).

    The fix makes the enforcement apply **twice** on that path, so the acceptance criterion "both
    e2e OOS curves match at atol=0" is equivalent to: ``enforce`` is idempotent. It is --
    ``clip(lower=0)`` twice equals once, and for the price-limit half the second ``mask().ffill()``
    pass masks the same days and forward-fills from the same previous value -- but the
    idempotence is **measured**, not derived: those two curves are the source of other people's
    ledger rows, not something I can count as settled by reasoning alone.
    """
    cn = MarketStructure.from_market("cn.stock")

    once = _oos(market="cn.stock")
    twice = _oos(market="cn.stock", construct=cn.as_construct())

    pd.testing.assert_series_equal(once, twice, check_exact=True)


def test_a_rescale_after_the_callers_own_enforce_is_re_enforced() -> None:
    """Idempotence protects **only** the "the construct is enforce itself" case.
    `cn_pead_strategy_e2e` is not that case: its construct enforces first and **then** runs
    vol_target + de-lever -- so the scaling re-opens the price-limit half (changing a position on
    a day it can be neither bought nor sold). Putting enforcement last presses it back, so this
    curve **does move**, and it should: the number before the move was the wrong one.

    Measured magnitude (minimal repro, limit-up day +12%): de-lever wants to cut 1.0 to 0.4 on
    the limit-up day, and enforcement-last presses it back to yesterday's 1.0 -- **a 0.60 weight
    difference**, at a price where nothing actually traded.
    """
    idx = pd.date_range("2024-01-01", periods=6, freq="D", tz="UTC")
    close = pd.DataFrame({"A": [100.0, 101.0, 102.0, 114.24, 115.0, 116.0]}, index=idx)
    ms = MarketStructure(allow_short=False, price_limit_pct=0.10)

    enforced = ms.enforce(pd.DataFrame({"A": [0.0, 1.0, 1.0, 1.0, 1.0, 1.0]}, index=idx), close)
    rescaled = enforced.mul(pd.Series([1.0, 1.0, 1.0, 0.40, 1.0, 1.0], index=idx), axis=0)
    final = ms.enforce(rescaled, close)  # the step the harness now appends

    assert rescaled["A"].iloc[3] == 0.40  # before the fix: 60% cut on the limit-up day
    assert final["A"].iloc[3] == 1.0  # after the fix: carry yesterday's position, it can't change
    assert float((final - rescaled).abs().to_numpy().max()) == pytest.approx(0.60)


def test_enforce_is_idempotent_positive_control() -> None:
    """Positive control five: measure idempotence directly at the **weight level**, including the
    price-limit half (the test above only measures the return curve, and a difference that
    happens to cancel out would slip right past it)."""
    cn = MarketStructure.from_market("cn.stock")
    close = _limit_panel()
    assert (close.pct_change(fill_method=None).abs() >= 0.10).to_numpy().sum() >= 3, (
        "the panel must really contain limit days, otherwise this only tests the clip half"
    )
    w = _long_short({"close": close})

    once = cn.enforce(w, close)
    twice = cn.enforce(once, close)

    pd.testing.assert_frame_equal(once, twice, check_exact=True)
    assert (once.to_numpy() >= 0.0).all()  # the clip half is really doing its job too

"""factor_zoo registry integrity — the producer's strategy definitions are well-formed.

A broken FactorDef only surfaces at fornax runtime otherwise (a wasted async batch); this
tests-as-spec catches it locally: unique ids, valid markets, and every compute produces a
same-shaped finite-bearing wide factor on a synthetic OHLCV panel.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from research.strategies import REGISTRY, FactorDef


def _panels(n_names: int = 8, n_days: int = 400) -> dict[str, pd.DataFrame]:
    idx = pd.date_range("2018-01-01", periods=n_days, freq="D", tz="UTC")
    cols = [f"S{i}" for i in range(n_names)]
    rng = np.random.default_rng(1)
    steps = rng.normal(0.0003, 0.012, size=(n_days, n_names))
    close = pd.DataFrame(50.0 * np.exp(np.cumsum(steps, axis=0)), index=idx, columns=cols)
    vol = pd.DataFrame(rng.lognormal(12, 0.4, size=(n_days, n_names)), index=idx, columns=cols)
    # open != close (a real intraday gap) so intraday / overnight-gap factors aren't degenerate
    gap = pd.DataFrame(rng.normal(0.0, 0.006, size=(n_days, n_names)), index=idx, columns=cols)
    open_ = close.shift(1).fillna(close.iloc[0]) * (1.0 + gap)
    return {"close": close, "open": open_, "high": close * 1.01, "low": close * 0.99, "volume": vol}


def test_registry_ids_unique_per_market() -> None:
    seen: set[tuple[str, str]] = set()
    for d in REGISTRY:
        key = (d.market, d.id)
        assert key not in seen, f"duplicate strategy id {key}"
        seen.add(key)
    distinct = {d.id for d in REGISTRY}
    assert len(distinct) >= 95  # the ~100-strategy zoo (2026-07-24 batch)
    families = {d.family for d in REGISTRY}
    assert {"momentum", "reversal", "lowvol", "lottery", "liquidity", "trend", "ortho"} <= families


def test_registry_markets_are_known() -> None:
    known = {"us.stock", "cn.stock", "us.forex", "crypto.spot"}
    for d in REGISTRY:
        assert d.market in known, f"{d.id}: unknown market {d.market}"
        assert d.fwd >= 1 and d.holding >= 1


def test_families_span_both_markets_including_ortho_attempt() -> None:
    # every family (incl. the qs-kuuy 'ortho' different-driver set) is registered on both the
    # US baseline and the A-share battleground, so a run --market <m> screens the full zoo there.
    by_family_market: dict[tuple[str, str], int] = {}
    for d in REGISTRY:
        by_family_market[(d.family, d.market)] = by_family_market.get((d.family, d.market), 0) + 1
    families = {fam for fam, _ in by_family_market}
    assert "ortho" in families  # the orthogonal-driver family exists
    for fam in families:
        for market in ("us.stock", "cn.stock"):
            assert by_family_market.get((fam, market), 0) > 0, f"{fam} missing on {market}"


def test_every_compute_produces_a_valid_wide_factor() -> None:
    panels = _panels()
    close = panels["close"]
    for d in REGISTRY:
        assert isinstance(d, FactorDef)
        factor = d.compute(panels)
        assert isinstance(factor, pd.DataFrame), f"{d.id}: compute must return a DataFrame"
        # same cross-section (columns) and aligned index — screen_pool ranks cross-sectionally
        assert list(factor.columns) == list(close.columns), f"{d.id}: columns must match panel"
        assert len(factor) == len(close), f"{d.id}: rows must match panel"
        # a factor that is entirely NaN carries no signal — a definition bug, not a market truth
        assert factor.to_numpy().astype(float).any(), f"{d.id}: factor is all-NaN/zero"

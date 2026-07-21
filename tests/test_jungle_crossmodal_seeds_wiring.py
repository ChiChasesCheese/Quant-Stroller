"""CROSSMODAL_SEEDS → proposer few-shot priors (qs-qg3).

Seeds were catalog-only: tests evaluated them, production ``mine`` never put them in
``RefineRequest.zoo_examples``. These tests pin the wiring — when the bundle carries a seed's
panel fields, its formula is a few-shot prior from iteration 0; OHLCV-only stays unchanged.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.jungle.mcts import mine
from quant.alpha.jungle.proposer import MutationProposer, RefineRequest
from quant.alpha.jungle.seeds_crossmodal import CROSSMODAL_SEEDS


def _panels(*, extra: tuple[str, ...] = (), n_days: int = 200, n_names: int = 10, seed: int = 0):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2020-01-01", periods=n_days, freq="B", tz="UTC")
    cols = [f"S{i}" for i in range(n_names)]
    close = pd.DataFrame(
        100 + np.cumsum(rng.normal(0, 1, (n_days, n_names)), axis=0), index=idx, columns=cols
    )
    b = {
        "open": close.shift(1).bfill(),
        "high": close + 1.0,
        "low": close - 1.0,
        "close": close,
        "volume": pd.DataFrame(rng.uniform(1e6, 5e6, (n_days, n_names)), index=idx, columns=cols),
    }
    for f in extra:
        b[f] = pd.DataFrame(rng.uniform(1, 100, (n_days, n_names)), index=idx, columns=cols)
    return b


def _fwd(panels: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return panels["close"].pct_change(5, fill_method=None).shift(-5)


def test_mine_injects_applicable_crossmodal_seeds_into_zoo_examples() -> None:
    seen: list[RefineRequest] = []

    class _Spy(MutationProposer):
        def propose(self, request: RefineRequest) -> str:
            seen.append(request)
            return super().propose(request)

    panels = _panels(extra=("net_income", "equity", "revenue", "assets", "roe"))
    mine(
        panels,
        _fwd(panels),
        proposer=_Spy(seed=0),
        iterations=3,
        min_ic_tstat=0.0,
        min_effectiveness=0.0,
    )
    assert seen, "proposer never called"
    # first proposal (empty zoo) must already carry literature priors
    first = seen[0].zoo_examples
    assert CROSSMODAL_SEEDS["earnings_yield"].formula in first
    assert CROSSMODAL_SEEDS["roe_quality"].formula in first
    assert CROSSMODAL_SEEDS["value_x_momentum"].formula in first


def test_mine_ohlcv_only_does_not_inject_crossmodal_seeds() -> None:
    """Back-compat: price-only search must not pretend fundamental priors are available."""
    seen: list[RefineRequest] = []

    class _Spy(MutationProposer):
        def propose(self, request: RefineRequest) -> str:
            seen.append(request)
            return super().propose(request)

    panels = _panels()
    mine(
        panels,
        _fwd(panels),
        proposer=_Spy(seed=0),
        iterations=3,
        min_ic_tstat=0.0,
        min_effectiveness=0.0,
    )
    seed_formulas = {s.formula for s in CROSSMODAL_SEEDS.values()}
    for r in seen:
        assert seed_formulas.isdisjoint(r.zoo_examples)

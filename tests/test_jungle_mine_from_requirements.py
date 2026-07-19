"""Spec for the declarative mining entry point (quant.alpha.jungle.mine_from_requirements).

``mine_from_requirements`` wires the existing provider seam (``resolve_bundle``) to the MCTS
search so a caller declares data *requirements* — ``("ohlcv", "fundamental")`` — instead of
hand-building panels. These tests pin the wiring: the resolved multi-key bundle drives the
search, and an unmet requirement fails loud rather than silently degrading to price-only.
Offline (``MutationProposer``), synthetic panels, zero network.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.jungle import MineResult, mine_from_requirements
from quant.alpha.jungle.proposer import MutationProposer


def _panels(n_days: int = 200, n_names: int = 10, seed: int = 0) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2020-01-01", periods=n_days, freq="B", tz="UTC")
    cols = [f"S{i}" for i in range(n_names)]
    close = pd.DataFrame(
        100 + np.cumsum(rng.normal(0, 1, (n_days, n_names)), axis=0), index=idx, columns=cols
    )
    return {
        "open": close.shift(1).bfill(),
        "high": close + 1.0,
        "low": close - 1.0,
        "close": close,
        "volume": pd.DataFrame(rng.uniform(1e6, 5e6, (n_days, n_names)), index=idx, columns=cols),
    }


def _fwd(panels: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return panels["close"].pct_change(5, fill_method=None).shift(-5)


class _StubOHLCV:
    """Minimal DataProvider serving a prebuilt OHLCV bundle."""

    provides = ("ohlcv",)

    def __init__(self, panels: dict[str, pd.DataFrame]) -> None:
        self._panels = panels

    def panels(self, market: str, **kwargs: object) -> dict[str, pd.DataFrame]:
        return dict(self._panels)


class _StubFundamental:
    """Minimal DataProvider serving one fundamental panel keyed ``pe``. Records that it was
    asked, so we can prove the bundle actually pulled the non-price axis."""

    provides = ("fundamental",)

    def __init__(self, pe: pd.DataFrame) -> None:
        self._pe = pe
        self.called = False

    def panels(self, market: str, **kwargs: object) -> dict[str, pd.DataFrame]:
        self.called = True
        return {"pe": self._pe}


def test_resolves_multi_key_bundle_and_runs_the_search() -> None:
    p = _panels()
    fund = _StubFundamental(pe=p["close"] / 5.0)
    proposer = MutationProposer(seed=1)
    res = mine_from_requirements(
        ("ohlcv", "fundamental"),
        "us.stock",
        [_StubOHLCV(p), fund],
        _fwd(p),
        proposer=proposer,
        iterations=8,
        min_ic_tstat=0.0,
        min_effectiveness=0.0,
    )
    assert isinstance(res, MineResult)
    # every iteration ran on the resolved bundle (each either evaluated or failed-and-skipped)
    assert res.evaluated + res.failed_proposals == 8
    # the fundamental axis was actually pulled into the bundle, not dropped
    assert fund.called
    # cross-modal fields must be searchable — not merely present in panels
    assert "pe" in proposer._fields


def test_apply_field_vocab_widens_llm_proposer_and_system_prompt() -> None:
    """Claude/OpenAI proposers must not stay OHLCV-only when the bundle is cross-modal."""
    from quant.alpha.jungle.mcts import _apply_field_vocab

    class _FakeLLM:
        def __init__(self) -> None:
            self._fields = ("close", "volume")
            self._system = "BASE"

    fake = _FakeLLM()
    out = _apply_field_vocab(fake, ("close", "pe", "short_interest"))
    assert out is fake
    assert "pe" in fake._fields and "short_interest" in fake._fields
    assert "EXTRA FIELDS" in fake._system
    assert "pe:" in fake._system


def test_crossmodal_formula_evaluates_on_resolved_bundle() -> None:
    """Hermetic DoD slice: a non-price field from the resolved bundle is formula-legal."""
    from quant.alpha.jungle.dsl import evaluate

    p = _panels(n_days=60, n_names=5)
    pe = p["close"] / 5.0
    fund = _StubFundamental(pe=pe)
    from quant.alpha.providers import resolve_bundle

    bundle = resolve_bundle(("ohlcv", "fundamental"), "us.stock", [_StubOHLCV(p), fund])
    out = evaluate("Rank(pe)", bundle)
    assert out.shape == pe.shape
    assert not out.isna().all().all()


def test_unmet_requirement_fails_loud() -> None:
    """A declared axis with no provider must raise, never silently search price-only."""
    p = _panels()
    with pytest.raises(LookupError):
        mine_from_requirements(
            ("ohlcv", "short"),
            "us.stock",
            [_StubOHLCV(p)],  # no provider covers "short"
            _fwd(p),
            proposer=MutationProposer(seed=1),
            iterations=3,
        )

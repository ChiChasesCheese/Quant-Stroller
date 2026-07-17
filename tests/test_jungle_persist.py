"""Spec for the miner -> vault seam (quant.alpha.jungle.persist).

The repo's documented funnel is miner -> vault.save_factor -> gate_vault_factor -> ledger,
implemented twice before (qlab/mine.py, alpha_factory.py). Our first jungle run bypassed it:
the zoo evaporated with the process and the multiple-testing count lived in an argparse flag.
These tests pin the seam: a mined zoo persists as vault factors whose meta CARRIES the
n_candidates bill, so the gate can charge the honest DSR without anyone re-typing it.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant import vault
from quant.alpha.jungle import evaluate, with_vwap
from quant.alpha.jungle.persist import save_zoo
from quant.alpha.jungle.zoo import AlphaZoo


def _panels(n_days: int = 120, n_names: int = 8, seed: int = 0):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2020-01-01", periods=n_days, freq="B", tz="UTC")
    cols = [f"S{i}" for i in range(n_names)]
    close = pd.DataFrame(
        100 + np.cumsum(rng.normal(0, 1, (n_days, n_names)), axis=0), index=idx, columns=cols
    )
    return {
        "open": close.shift(1).bfill(),
        "high": close + 1,
        "low": close - 1,
        "close": close,
        "volume": pd.DataFrame(rng.uniform(1e6, 5e6, (n_days, n_names)), index=idx, columns=cols),
    }


def _zoo() -> AlphaZoo:
    zoo = AlphaZoo()
    zoo.add("Ma(close, 5)", effectiveness=0.4)
    zoo.add("Std(volume, 10)", effectiveness=0.3)
    return zoo


def test_save_zoo_persists_each_formula_as_a_vault_factor(tmp_path) -> None:
    panels = _panels()
    fwd = panels["close"].pct_change(5, fill_method=None).shift(-5)
    ids = save_zoo(_zoo(), panels, fwd, n_candidates=150, vault_root=tmp_path)
    assert len(ids) == 2
    for fid in ids:
        _, meta = vault.load_factor(fid, root=tmp_path)
        assert meta.source == "jungle"
        assert meta.recipe in {"Ma(close, 5)", "Std(volume, 10)"}


def test_saved_meta_carries_the_multiple_testing_bill(tmp_path) -> None:
    """THE point of the seam: n_candidates lives on the artifact, so gate_vault_factor
    charges the whole search's DSR without a human re-typing --iterations correctly."""
    panels = _panels()
    fwd = panels["close"].pct_change(5, fill_method=None).shift(-5)
    ids = save_zoo(_zoo(), panels, fwd, n_candidates=150, vault_root=tmp_path)
    for fid in ids:
        _, meta = vault.load_factor(fid, root=tmp_path)
        assert meta.extra["n_candidates"] == 150


def test_saved_panel_round_trips_exactly(tmp_path) -> None:
    """gate_vault_factor gates what load_factor_panel returns — it must be the same panel
    the miner scored, or the verdict is about a different object."""
    panels = _panels()
    fwd = panels["close"].pct_change(5, fill_method=None).shift(-5)
    ids = save_zoo(_zoo(), panels, fwd, n_candidates=10, vault_root=tmp_path)
    resolved = with_vwap(panels)
    for fid in ids:
        _, meta = vault.load_factor(fid, root=tmp_path)
        original = evaluate(meta.recipe, resolved)
        stored = vault.load_factor_panel(fid, root=tmp_path)
        # long-format storage drops all-NaN rows; compare on the stored grid
        aligned = original.reindex(index=stored.index, columns=stored.columns)
        pd.testing.assert_frame_equal(stored, aligned, check_names=False, check_freq=False)


def test_signed_rank_ic_is_recorded_for_trade_direction(tmp_path) -> None:
    """The zoo scores |IC| (a model learns the sign) but a directional book must pick one.
    The signed IC is provenance the gate needs — gate_vault_factor's ascending= — so it
    belongs on the artifact, not recomputed ad hoc in a script."""
    panels = _panels()
    fwd = panels["close"].pct_change(5, fill_method=None).shift(-5)
    ids = save_zoo(_zoo(), panels, fwd, n_candidates=10, vault_root=tmp_path)
    for fid in ids:
        _, meta = vault.load_factor(fid, root=tmp_path)
        assert "rank_ic" in meta.metrics  # signed — sign(rank_ic) is the trade direction
        assert "effectiveness" in meta.metrics


def test_factor_ids_are_deterministic_for_a_formula(tmp_path) -> None:
    """Re-running a mine must overwrite the same artifact, not accumulate near-duplicates."""
    panels = _panels()
    fwd = panels["close"].pct_change(5, fill_method=None).shift(-5)
    a = save_zoo(_zoo(), panels, fwd, n_candidates=10, vault_root=tmp_path)
    b = save_zoo(_zoo(), panels, fwd, n_candidates=10, vault_root=tmp_path)
    assert a == b

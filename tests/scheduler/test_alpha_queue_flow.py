"""Smoke for the alpha-queue Prefect flow (qs-1xb) — thin wrap over run_queue."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from quant.alpha.spec import AlphaDef


@pytest.mark.filterwarnings("ignore::DeprecationWarning")
def test_alpha_queue_flow_delegates_to_run_queue(tmp_path: Path) -> None:
    # Import the module first so patch.object does not walk an unloaded submodule path.
    import quant.scheduler.flows.alpha_queue as aq_mod

    alphas = [
        AlphaDef(name="rev", formula="-(close/close.shift(20)-1).rank(axis=1)", family="rev"),
    ]
    providers: list[object] = [MagicMock()]
    sentinel = [MagicMock(verdict="REJECT")]
    with patch.object(aq_mod, "run_queue", return_value=sentinel) as rq:
        out = aq_mod.alpha_queue_flow(
            alphas,
            providers=providers,  # type: ignore[arg-type]
            ledger_root=tmp_path,
            n_jobs=2,
        )
    # Prefect may wrap/rebox return values — equality, not identity
    assert out == sentinel
    rq.assert_called_once()
    kwargs = rq.call_args.kwargs
    assert kwargs["n_jobs"] == 2
    assert kwargs["ledger_root"] == tmp_path
    assert list(rq.call_args.args[0]) == alphas or rq.call_args.args[0] == alphas

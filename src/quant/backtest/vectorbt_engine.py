"""VectorbtEngine — vectorbt's portfolio simulation behind the BacktestEngine seam.

A *shadow* / differential engine for the vectorized research gate: it runs the same
``(signal, bars)`` contract as :class:`~quant.backtest.engine.VectorEngine` through
vectorbt's battle-tested, numba-accelerated ``Portfolio`` simulation and returns a
:class:`~quant.backtest.metrics.BacktestResult` like the other engines.

Its value is **not a third gate** but a *cross-check*: running one signal through both
``VectorEngine`` and ``VectorbtEngine`` and comparing equity/metrics is a differential
test of our hand-rolled ~80-line engine against a mass-validated library — the honest
way to buy confidence in ``VectorEngine`` (or to justify replacing it). The signal /
cost contract is single-sourced with the vectorized path so a comparison shares one
cost basis; where the two diverge is the finding, not noise to paper over.

Requires the optional ``[vectorbt]`` extra. Reconciled 2026-07 against the actually-installed
modern vectorbt (1.1.0) in an isolated uv env: it resolves cleanly against numpy 2.4 / numba
0.66 (the retirement-era ``numpy<2`` pin is gone), and ``Portfolio.from_orders`` is *API-
compatible* with the 0.x call below — ``close`` / ``size`` / ``size_type="targetpercent"`` /
``direction="both"`` / ``fees`` / ``init_cash`` / ``cash_sharing`` / ``freq`` are all still
accepted with unchanged semantics, and ``pf.value()`` still returns the portfolio value curve
(a fully-invested target-percent book tracks close returns exactly). The three shadow-engine
tests pass unmodified under 1.1.0.

**The extra must run isolated (qlib_lab-style), NOT in the main env.** vectorbt 1.1.0 forces
**pandas 3.x**, and a full co-install (project + ``[vectorbt]``) resolves to pandas 3.0.3 —
which is *not* a small migration: it regresses ~18 tests of the main suite (tz-aware panels
raising ``incompatible with 'tz=None'``, copy-on-write read-only arrays, ``StringDtype`` where
``object`` is asserted, drifted golden hashes). So this adapter stays behind the ``[vectorbt]``
extra with a lazy import guard; exercise it in a throwaway env, never by adding pandas 3 to the
repo's pinned deps.
"""

from __future__ import annotations

import pandas as pd

from quant.backtest.metrics import BacktestResult, compute_metrics

_INSTALL_HINT = (
    "VectorbtEngine needs the optional [vectorbt] extra — install with "
    "`uv sync --extra vectorbt` (pulls in vectorbt + numba)."
)


class VectorbtEngine:
    """Run a ``(signal, bars)`` pair through vectorbt's ``Portfolio`` simulation.

    Mirrors :class:`~quant.backtest.engine.VectorEngine`'s interface exactly —
    ``run(signal, bars) -> BacktestResult`` — so it is a drop-in shadow engine.
    ``fee_bps`` is charged on traded turnover (the weight delta), single-sourced with
    the vectorized path so a differential comparison shares one cost basis.
    """

    def __init__(self, *, fee_bps: float = 0.0, init_cash: float = 100.0) -> None:
        self.fee_bps = fee_bps
        self.init_cash = init_cash

    def run(
        self,
        signal: pd.Series,
        bars: pd.DataFrame,
        *,
        periods_per_year: int = 252,
    ) -> BacktestResult:
        """Simulate ``signal`` (target weight per bar) on ``bars`` via vectorbt.

        The position decided at bar ``t`` (from information up to ``t``) is executed at
        ``t``'s close and earns the next bar's return — the same causal alignment as
        ``VectorEngine``. Costs are charged on the traded weight delta. Returns a
        ``BacktestResult`` whose metrics are computed by our own ``compute_metrics`` on
        vectorbt's portfolio value curve, so annualisation matches the other engines.
        """
        try:
            import vectorbt as vbt
        except ImportError as exc:  # pragma: no cover - only without the extra
            raise ImportError(_INSTALL_HINT) from exc

        close = bars["close"].astype(float)
        weight = signal.reindex(close.index).fillna(0.0).astype(float)

        pf = vbt.Portfolio.from_orders(
            close=close,
            size=weight,
            size_type="targetpercent",
            direction="both",
            fees=self.fee_bps / 1e4,
            init_cash=self.init_cash,
            freq="1D",
            cash_sharing=False,
        )
        equity = pd.Series(pf.value(), name="equity")
        return compute_metrics(equity, periods_per_year=periods_per_year)

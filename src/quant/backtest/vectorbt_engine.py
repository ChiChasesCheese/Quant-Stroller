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

Requires the optional ``[vectorbt]`` extra. ``Portfolio.from_orders`` is *API-compatible* with
the 0.x call below (verified 2026-07 in an isolated uv env) — ``close`` / ``size`` /
``size_type="targetpercent"`` / ``direction="both"`` / ``fees`` / ``init_cash`` /
``cash_sharing`` / ``freq`` are all still accepted with unchanged semantics and ``pf.value()``
still returns the portfolio value curve. The three shadow-engine tests pass unmodified.

**Version boundary (the honest, precise version).** Under the repo's pandas pin, ``uv.lock``
resolves the ``[vectorbt]`` extra to **vectorbt 1.0.0 + pandas 2.3.3** (numpy 2.4.6 / numba
0.66) — *main-env compatible*, so ``uv sync --extra vectorbt`` installs cleanly and the
differential (``research/shadow_differential_compare.py``) runs against the same pandas the
suite uses. The pandas-3 break is a red herring from an **unconstrained** install: bare
``pip install vectorbt`` grabs **1.1.0**, which forces pandas 3.0.3 and regresses ~18 main-suite
tests (tz-aware panels, copy-on-write, ``StringDtype``, golden hashes). The lock correctly holds
vectorbt at **1.0.0** to preserve pandas 2.3.3 — do **not** bump it past the pandas-2.3 ceiling
until a deliberate pandas-3 migration is done. The shadow engine stays an optional extra with a
lazy import guard (skip-if-absent in the main suite) regardless; the differential agrees with
``VectorEngine`` on 5/6 universal fixtures, diverging only on halt/NaN bars.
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

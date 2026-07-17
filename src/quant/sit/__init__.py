"""SIT — Signature-Informed Transformer for asset allocation (reproduction).

Implements Hwang & Zohren, *Signature-Informed Transformer for Asset Allocation*
(arXiv:2510.03129), ported faithfully from the authors' released code
(github.com/Yoontae6719/Signature-Informed-Transformer-For-Asset-Allocation, MIT).
The paper's pitch: skip the forecast-then-optimise split and learn portfolio
weights end-to-end — path-signature features summarise each asset's recent path
geometry, cross-signatures (discrete Levy-area terms) bias the asset-axis
attention toward lead-lag structure, and the training loss is the CVaR of the
portfolio return itself, not a prediction error.

The package splits along the paper's seams, torch kept behind a boundary so the
feature/backtest layers stay importable without the ``ml`` extra:

* :mod:`~quant.sit.signature` — depth-2 path-signature and cross-signature window
  features, vectorised numpy (equivalent to the official per-sample loops, computed
  once per window instead of once per (sample, horizon-step)).
* :mod:`~quant.sit.dataset` — rolling-window sample construction, the official
  per-flattened-position feature scaler, and the close-panel adapter for
  ``ohlcv_panels`` output.
* :mod:`~quant.sit.model` — the factored (time-axis then asset-axis) transformer
  with the signature-informed attention bias (``ml`` extra).
* :mod:`~quant.sit.loss` — decision-focused CVaR loss over softmax weights.
* :mod:`~quant.sit.train` — the official training loop (Adam, halving LR schedule,
  early stopping on validation CVaR).
* :mod:`~quant.sit.backtest` — the paper's evaluation protocol (first-occurrence
  weight table, ~monthly rebalance schedule, turnover cost, metrics table) plus a
  daily-weights frame for the repo's ``run_experiment`` research gate.

Division of labour with the rest of the repo: SIT proposes weights; verdicts come
from ``run_experiment`` (purged-CV / DSR / PBO), never from the paper's own metrics.
"""

from quant.sit.backtest import BacktestResult, rebalance_schedule, run_paper_backtest
from quant.sit.dataset import SigScaler, SitSamples, build_samples, prices_from_panels
from quant.sit.signature import window_signatures

__all__ = [
    "BacktestResult",
    "SigScaler",
    "SitSamples",
    "build_samples",
    "prices_from_panels",
    "rebalance_schedule",
    "run_paper_backtest",
    "window_signatures",
]

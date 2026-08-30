"""End-to-end: exposure-constraint constructors on real committed OHLCV.

Runs ONE cross-sectional momentum signal through the mandatory ``run_experiment``
chokepoint twice — once raw, once with a sizing constructor wired into the
``construct=`` hook::

    construct=lambda w, b: cap_position(max_positions(w, k=10), max_weight=0.15)

i.e. hold at most 10 names per date (freqtrade ``max_open_trades``) and cap each
name at 15% (stake sizing). Prints both verdicts, OOS Sharpe, MaxDD and the
trade stats, and the truncation-invariance gate status — the constraints are
purely causal, so truncation must stay OK through the gated pipeline.

    uv run python research/sizing_e2e.py
"""

from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pandas as pd

from quant.data.provision import baseline_close_panel
from quant.experiment.harness import ConstructFn, ExperimentResult, run_experiment
from quant.experiment.ledger import LedgerRoot
from quant.portfolio.sizing import cap_position, max_positions

UNIVERSE = [
    "AAPL",
    "MSFT",
    "AMZN",
    "GOOGL",
    "JPM",
    "XOM",
    "JNJ",
    "PG",
    "CVX",
    "KO",
    "AXP",
    "BAC",
    "CAT",
    "CSCO",
    "DIS",
    "HD",
    "IBM",
    "INTC",
    "MCD",
    "WMT",
]
START = datetime(2010, 1, 1, tzinfo=UTC)
END = datetime(2024, 12, 31, tzinfo=UTC)
LEDGER = LedgerRoot.canonical()


def _baseline_subset(codes: list[str]) -> pd.DataFrame:
    """基线面板裁到本脚本自己的名单(qs-q3dn)。

    旧代码逐个 ``store.read_bars`` 读退役的 ``market_data`` 根,2026-07-11 之后一律
    FileNotFoundError。改读单一取数入口,但**保留本脚本原有的宇宙** —— 直接换成整个
    90 名基线会静默改变这个实验测的是什么,而静默改变宇宙正是这一轮在消灭的错误类型。

    缺名**大声失败**:悄悄少几只等于换了个宇宙还不告诉你。
    """
    panel = baseline_close_panel()
    missing = [c for c in codes if c not in panel.columns]
    if missing:
        raise RuntimeError(f"baseline panel missing {missing} — universe would silently shrink")
    return panel[codes]


def load_close_panel(symbols: list[str]) -> pd.DataFrame:
    """(dates x tickers) close panel from the committed CSV baseline — no network."""
    # qs-q3dn: 旧代码逐个读退役的 market_data 根,2026-07-11 起一律 FileNotFoundError。
    panel = _baseline_subset(list(symbols))
    if START is not None or END is not None:
        panel = panel.loc[(panel.index >= START) & (panel.index <= END)]
    return panel.dropna(how="any")


def momentum_signal(bundle: dict[str, pd.DataFrame], *, window: int = 126) -> pd.DataFrame:
    """Long-only 6-month momentum TILT: weight ∝ positive trailing return, L1-normalised.

    This deliberately holds every positive-momentum name (up to the whole 20-name
    universe) and concentrates weight on the strongest movers — so the raw book
    routinely breaches both a 10-name cap and a 15% per-name cap, giving the sizing
    constructor something to actually bite on. Causal (only past closes via a trailing
    pct_change), so it — and any causal sizing constructor composed onto it — passes the
    truncation-invariance gate.
    """
    close = bundle["close"]
    past_ret = close.pct_change(window, fill_method=None)
    tilt = past_ret.clip(lower=0.0)  # long-only: drop the losers, keep winners' strength
    gross = tilt.sum(axis=1).replace(0, np.nan)
    return tilt.div(gross, axis=0).fillna(0.0)


def sizer(k: int, max_weight: float) -> ConstructFn:
    """Adapt the sizing transforms to the ``(weights, bundle) -> weights`` hook shape."""

    def _construct(weights: pd.DataFrame, bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return cap_position(max_positions(weights, k=k), max_weight=max_weight)

    return _construct


def _truncation(res: ExperimentResult) -> str:
    g = next(g for g in res.gates if g.name == "truncation_invariance")
    return g.severity.value


def _report(tag: str, res: ExperimentResult) -> None:
    trades = res.detail["trades"]
    print(
        f"{tag:16} verdict={res.verdict:7} "
        f"sharpe={res.sharpe:6.2f} "
        f"maxDD={res.detail['max_dd']:7.2%} "
        f"truncation={_truncation(res):3} "
        f"n_trades={trades['n_trades']:.0f} "
        f"avg_bars={trades['avg_bars']:.2f} "
        f"profit_factor={trades['profit_factor']:.2f}"
    )


def main() -> None:
    close = load_close_panel(UNIVERSE)
    print(
        f"committed close panel {close.shape}  "
        f"{close.index[0].date()} .. {close.index[-1].date()}\n"
    )
    bundle = {"close": close}
    common = dict(
        family="xs_momentum_sized",
        lookback=126,
        holding=21,
        n_trials=4,
        periods_per_year=252,
    )

    raw = run_experiment(momentum_signal, bundle, ledger_root=LEDGER, exp_id="sizing_raw", **common)
    sized = run_experiment(
        momentum_signal,
        bundle,
        ledger_root=LEDGER,
        exp_id="sizing_capped",
        construct=sizer(k=10, max_weight=0.15),
        **common,
    )

    _report("raw", raw)
    _report("max10_cap0.15", sized)

    # Independently confirm the constraints actually bite on the real signal panel:
    raw_w = momentum_signal(bundle)
    sized_w = cap_position(max_positions(raw_w, k=10), max_weight=0.15)
    held = (sized_w != 0).sum(axis=1)
    print(
        f"\nconstraints on real data: raw holds up to {int((raw_w != 0).sum(axis=1).max())} "
        f"names/date with max |w|={raw_w.abs().to_numpy().max():.3f}; "
        f"after sizing <= {int(held.max())} names/date and max |w|={sized_w.abs().to_numpy().max():.3f} "
        f"(cap 0.15)."
    )
    print(
        f"truncation gate: raw={_truncation(raw)}, sized={_truncation(sized)} "
        "— causal sizing keeps the pipeline leak-free."
    )


if __name__ == "__main__":
    main()

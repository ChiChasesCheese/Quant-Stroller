"""Cross-sectional crypto funding carry (backlog qs-m2w) — gated, crypto = satellite.

PREREGISTERED HYPOTHESIS (before running): perp funding is a crowding/leverage
price; persistently HIGH funding marks over-long crowded names (short them),
persistently LOW/NEGATIVE funding marks shorted-out names (long them). Weekly
rebalance, quintile-style L/S on the liquidity top ~30 USDT perps, judged on
Binance perp closes. Grid preregistered as trailing-funding lookback ∈ {3, 7, 14}
days, frac=0.25 — 3 trials total, charged cumulatively via the ledger (each run
records its own n_trials=1). REJECT is a valid, expected outcome: funding carry
is a known short-vol-flavored trade and crypto is only a satellite here.

Crisis-window report (mandatory): 2021-05 liquidation cascade, 2022 full year
(LUNA May, FTX Nov) — a funding-carry book is exactly the thing that dies in
those windows, so the verdict is not honest without them. NOTE the harness's
purged walk-forward tests only the BACK HALF of the sample (2023-04→), so those
windows are reported from a full-sample causal replication (same signal, one-bar
shift, same fee) and labeled as such — they are diagnostics, not OOS.

Universe note (repo precedent, research/crypto_xs_e2e.py): symbols with any
>80% daily close move are dropped up front (DOGE's WSB pump, MANA's Meta-rename
day are REAL, but the data-quality gate rightly refuses a panel where such bars
dominate). The cut is a deliberate, documented universe choice made ONCE — it
does peek at full history, which is acceptable for exclusion hygiene, not for
selection.

Data: Binance Vision raw archive (scripts/funding_archive.py -> data/funding/).
Funding panel is annualized per event by its own interval_hours (8h/4h mixed
regimes — never 3x365). Causality: the harness engine shifts the signal one bar,
so weights formed on day D's settled funding earn D+1 returns.

Run:  uv run python research/crypto_funding_carry_e2e.py
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from quant.backtest.report import format_report
from quant.core.cost_model import cost_bps
from quant.data.funding import annualized_funding, load_funding, load_klines_close
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

ROOT = Path("data/funding")
LEDGER = LedgerRoot.canonical()
FAMILY = "crypto_funding_carry"
LOOKBACKS = (3, 7, 14)  # preregistered grid — the ONLY sweep
FRAC = 0.25
HOLD = 7  # weekly

CRISIS_WINDOWS = {
    "2021-05 cascade": ("2021-05-01", "2021-06-30"),
    "2022 full (LUNA+FTX)": ("2022-01-01", "2022-12-31"),
    "2022-05 LUNA": ("2022-05-01", "2022-05-31"),
    "2022-11 FTX": ("2022-11-01", "2022-11-30"),
}


def make_signal(lookback: int) -> object:
    def signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        close, fund = bundle["close"], bundle["funding_ann"]
        # trailing mean annualized funding, known through today (engine shifts 1 bar)
        exp_funding = fund.rolling(lookback, min_periods=max(2, lookback // 2)).mean()
        score = -exp_funding.where(close.notna())  # long LOW funding, short HIGH
        n = score.notna().sum(axis=1)
        k = (n * FRAC).clip(lower=1).astype(int)
        long = score.rank(axis=1, ascending=False).le(k, axis=0).astype(float)
        short = score.rank(axis=1, ascending=True).le(k, axis=0).astype(float)
        w = long.div(long.sum(axis=1).replace(0, np.nan), axis=0) - short.div(
            short.sum(axis=1).replace(0, np.nan), axis=0
        )
        w = w.fillna(0.0)
        keep = pd.Series(np.arange(len(w)) % HOLD == 0, index=w.index)
        return w.where(keep, np.nan).ffill().fillna(0.0)

    return signal


def full_sample_pnl(
    signal_fn: object, bundle: dict[str, pd.DataFrame], fee_bps: float
) -> pd.Series:
    """Full-sample causal replication for crisis-window diagnostics (NOT OOS):
    signal shifted one bar, weights x returns minus turnover x fee — the same
    accounting as the vector engine, over the whole history."""
    w = signal_fn(bundle).shift(1).fillna(0.0)  # type: ignore[operator]
    rets = bundle["close"].pct_change(fill_method=None)
    costs = w.diff().abs().sum(axis=1) * fee_bps / 1e4
    return ((w * rets).sum(axis=1) - costs).dropna()


def crisis_report(pnl: pd.Series) -> str:
    parts = []
    for name, (a, b) in CRISIS_WINDOWS.items():
        seg = pnl.loc[a:b]
        if len(seg) == 0:
            parts.append(f"{name}: no data")
            continue
        parts.append(f"{name}: {100 * ((1 + seg).prod() - 1):+.1f}% ({len(seg)}d)")
    return "\n    ".join(parts)


def main() -> None:
    funding = load_funding(ROOT)
    perp = load_klines_close(ROOT, plane="um")
    # deliberate universe cut (see docstring): drop names with any >80%/day move
    wild = perp.pct_change(fill_method=None).abs().max() > 0.8
    print(f"dropped (>80%/day at least once): {sorted(perp.columns[wild])}")
    perp = perp.loc[:, ~wild]
    fund_ann = annualized_funding(funding).reindex(perp.index).astype(float)
    # drop symbols without funding history overlap
    cols = [c for c in perp.columns if c in fund_ann.columns]
    perp, fund_ann = perp[cols], fund_ann[cols]
    print(
        f"panel: {perp.shape[0]} days x {perp.shape[1]} symbols "
        f"({perp.index.min().date()} -> {perp.index.max().date()})"
    )

    for lb in LOOKBACKS:
        res = run_experiment(
            make_signal(lb),
            {"close": perp, "funding_ann": fund_ann},
            family=FAMILY,
            lookback=lb,
            holding=HOLD,
            n_trials=1,  # per-run budget; the 3-point grid accumulates via the ledger
            ledger_root=LEDGER,
            market="crypto.spot",  # 365d annualization + permissive structure
            cost_scenario="central",  # measured crypto cost profile (taker 10 + spread 2 bps)
            exp_id=f"crypto_funding_carry_lb{lb}",
        )
        print(f"\n=== lookback={lb} ===")
        print(format_report(res))
        diag = full_sample_pnl(
            make_signal(lb),
            {"close": perp, "funding_ann": fund_ann},
            cost_bps("crypto.spot", "central"),
        )
        print(
            f"    crisis windows (full-sample causal replication, NOT OOS):\n    {crisis_report(diag)}"
        )


if __name__ == "__main__":
    main()

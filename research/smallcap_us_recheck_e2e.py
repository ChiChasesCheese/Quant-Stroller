"""US small-cap recheck: the factors that go flat/negative on the S&P 500, re-run on the
survivorship-free small-cap universe — the FIRST time the US alpha stack is tested off-index.

Large caps are where short-term reversal, low-vol/BAB, the illiquidity premium and size are
*supposed* to be weakest; small caps are their native habitat. This runs each through the same
four gates (`run_experiment`, market="us.stock") on `quant.data.smallcap.smallcap_ohlcv_panels`
— a dynamic, causal-ADV, PIT small-cap panel (S&P 500 members excluded, deep-OTC dropped,
delisted names held while alive). Cost is the US **conservative** cost profile (small-cap spreads
are wider — never relaxed). n_trials accrues honestly in the ledger; REJECT is a valid delivery.

    scripts/fornax 'python research/smallcap_us_recheck_e2e.py'        # full 2005-> panel
    scripts/fornax 'python research/smallcap_us_recheck_e2e.py 2010'   # start year override

Capacity (F4) is intentionally NOT run as a cull here — per the propshop doctrine it is an
upper-bound report, and a $0.5M book lives inside any small-cap ADV floor by construction.
"""

from __future__ import annotations

import random
import sys

import pandas as pd

from quant.alpha.cross_section import (
    high_52w_score,
    illiquidity_score,
    low_vol_long,
    momentum_score,
    monthly_long,
    monthly_long_short,
    reversal_score,
)
from quant.data.quality import audit_universe
from quant.data.smallcap import smallcap_ohlcv_panels
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

LEDGER = LedgerRoot.canonical()
COST = "conservative"  # US small-cap: wider spreads — the honest (never-relaxed) cost档
ADV_WINDOW, ADV_FLOOR, PRICE_FLOOR, BOTTOM_FRAC = 63, 5.0e5, 2.0, 0.5
HOLD = 21  # monthly rebalance


def _bundle(start: str, end: str) -> dict[str, pd.DataFrame]:
    return smallcap_ohlcv_panels(
        pd.Timestamp(start).to_pydatetime(),
        pd.Timestamp(end).to_pydatetime(),
        adv_window=ADV_WINDOW,
        adv_floor=ADV_FLOOR,
        price_floor=PRICE_FLOOR,
        bottom_frac=BOTTOM_FRAC,
    )


# ---- factor signal builders (weight panels; the engine shifts by one bar for returns) --------


def sig_reversal_1w(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return monthly_long_short(reversal_score(b["close"], lookback=5), frac=0.2)


def sig_reversal_1m(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return monthly_long_short(reversal_score(b["close"], lookback=21), frac=0.2)


def sig_lowvol_long(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return low_vol_long(b["close"], lookback=60, frac=0.2)


def sig_bab(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
    # BAB-style: long low trailing vol, short high — the low-vol anomaly's both-legs form.
    vol = b["close"].pct_change(fill_method=None).rolling(60).std()
    return monthly_long_short(vol, frac=0.2, ascending=True)


def sig_momentum(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return monthly_long_short(momentum_score(b["close"], lookback=252, gap=21), frac=0.2)


def sig_high52w(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return monthly_long(high_52w_score(b["close"], lookback=252), frac=0.2)


def sig_illiquidity(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
    # long the most-illiquid tail (illiquidity premium's native small-cap habitat)
    return monthly_long(illiquidity_score(b["close"], b["volume"], lookback=21), frac=0.2)


def sig_size(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
    # size within small: long the smallest names by lagged dollar volume (ADV proxy)
    adv = (b["close"] * b["volume"]).rolling(ADV_WINDOW).mean().shift(1)
    return monthly_long(adv, frac=0.2, ascending=True)


# family, signal, lookback, honest n_trials (design DoF spent this direction)
BATTERY = [
    ("smallcap_reversal_1w", sig_reversal_1w, 5, 4),
    ("smallcap_reversal_1m", sig_reversal_1m, 21, 4),
    ("smallcap_lowvol_long", sig_lowvol_long, 60, 3),
    ("smallcap_bab", sig_bab, 60, 3),
    ("smallcap_momentum_12_1", sig_momentum, 252, 3),
    ("smallcap_high52w", sig_high52w, 252, 3),
    ("smallcap_illiquidity", sig_illiquidity, 21, 3),
    ("smallcap_size", sig_size, 63, 3),
]


def _universe_report(close: pd.DataFrame) -> None:
    per_day = close.notna().sum(axis=1)
    print(
        f"\nSMALL-CAP PANEL: {close.shape[1]} names x {close.shape[0]} days "
        f"({close.index.min().date()}..{close.index.max().date()})"
    )
    print(
        f"  members/day: median {per_day.median():.0f}  min {per_day.min():.0f}  "
        f"max {per_day.max():.0f}  mean {per_day.mean():.0f}"
    )
    # survivorship: sample names into audit_universe; the survivorship Check must PASS
    cols = list(close.columns)
    random.seed(0)
    sample = random.sample(cols, min(400, len(cols)))
    frames = {
        c: close[c].dropna().rename("close").reset_index().rename(columns={"index": "ts"})
        for c in sample
    }
    frames = {
        c: pd.DataFrame(
            {
                "ts": f["ts"],
                "open": f["close"],
                "high": f["close"],
                "low": f["close"],
                "close": f["close"],
                "volume": 1.0,
            }
        )
        for c, f in frames.items()
        if len(f) > 1
    }
    _reports, uni = audit_universe(frames)
    for chk in uni:
        if chk.name == "survivorship":
            print(
                f"  survivorship audit ({len(sample)}-name sample): {chk.severity.value.upper()} — {chk.message}"
            )


def main() -> None:
    start = f"{sys.argv[1]}-01-01" if len(sys.argv) > 1 else "2005-01-01"
    end = "2026-06-30"
    bundle = _bundle(start, end)
    close = bundle["close"]
    if close.empty:
        print("EMPTY PANEL — run on fornax (raw store is host-resident).")
        return
    _universe_report(close)

    print(f"\n{'family':<26}{'Sharpe':>8}{'CAGR':>8}{'MaxDD':>8}  verdict  blocked_by  n_trials")
    print("-" * 84)
    for family, sig, lb, nt in BATTERY:
        res = run_experiment(
            sig,
            bundle,
            family=family,
            lookback=lb,
            holding=HOLD,
            n_trials=nt,
            ledger_root=LEDGER,
            market="us.stock",
            cost_scenario=COST,
            exp_id=family,
        )
        m = res.detail["metrics"]
        blocked = [g.name for g in res.gates if g.severity.value == "fail"] or ["-"]
        neff = next(
            (g.detail.get("n_trials", nt) for g in res.gates if g.name == "deflated_sharpe"),
            nt,
        )
        print(
            f"{family:<26}{res.sharpe:>8.2f}{100 * m.get('cagr', 0):>7.1f}%"
            f"{100 * res.detail['max_dd']:>7.1f}%  {res.verdict:<8} {','.join(blocked):<11} {neff}"
        )


if __name__ == "__main__":
    main()

"""New OHLCV / volume / range microstructure signals — does any survive net of cost?

Static close-only factors all REJECTed. Using the FULL daily bar (open/high/low/volume,
not just close), two known signals are gross-positive but die net of 5bps: intraday
reversal and Amihud illiquidity (handled elsewhere). This file EXPLORES genuinely new
cross-sectional microstructure signals derived from where the price travelled *inside*
the bar and how volume/range behaved — dimensions a close-only factor cannot see.

Each signal is causal (past bars only), traded as a dollar-neutral quintile long/short
through `run_experiment` (harness shifts by 1, charges 5bps x turnover, 5-fold
purged/embargo OOS, Deflated-Sharpe haircut). Signals are oriented so HIGH score =
expected outperformance (long leg). Economic priors:

  1. tug_of_war        Lou-Polk-Skouras: overnight & intraday clienteles disagree. Long
                       names with strong OVERNIGHT but weak INTRADAY returns (and v.v.).
  2. clv_reversal      Close location (close-low)/(high-low): closing near the high =
                       end-of-day buying pressure / overreaction -> next-day reversal.
  3. vol_confirmed_rev High-volume short-term moves are overreaction -> reverse harder
                       than low-volume moves (return x volume-shock, sign flipped).
  4. range_aversion    Recent range EXPANSION (vol-of-vol spike) -> instability -> short;
                       calm, contracting-range names -> long (low-vol premium, intra-bar).
  5. gap_fill          Overnight GAPS tend to fill: short up-gappers, long down-gappers.
  6. donchian_breakout Close near the trailing 21d high-low channel top = range breakout
                       momentum -> long (continuation of the channel position).

We tried ~6 distinct ideas here, so n_trials=6 feeds the Deflated-Sharpe multiple-testing
haircut honestly.

    uv run python research/ohlcv_microstructure.py
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.core.symbols import Symbol
from quant.data.provision import baseline_close_panel, resolve_baseline_root
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

STORE = CsvBarStore(root=resolve_baseline_root())
LEDGER = LedgerRoot.canonical()
N_TRIALS = 6  # distinct signals explored in this file -> Deflated-Sharpe haircut


def _panel(field: str, names: list[str]) -> pd.DataFrame:
    cols = {}
    for t in names:
        df = STORE.read_bars(Symbol(market="us", kind="stock", code=t), "1d")
        if not df.empty:
            cols[t] = df.set_index("ts")[field]
    return pd.DataFrame(cols).sort_index()


def _quintile_weights(score: pd.DataFrame, frac: float = 0.2) -> pd.DataFrame:
    """Dollar-neutral long-top / short-bottom quintile weights from a score panel."""
    valid = score.notna().any(axis=1)
    k = max(2, int(score.notna().any().sum() * frac))
    top = (score.rank(axis=1, ascending=False) <= k).astype(float)
    bot = (score.rank(axis=1, ascending=True) <= k).astype(float)
    return (top / k - bot / k).where(valid, 0.0).fillna(0.0)


# --- signal score builders (each returns a HIGH=long score panel from the bundle) ------


def _tug_of_war(b: dict[str, pd.DataFrame], lookback: int = 21) -> pd.DataFrame:
    on = b["open"] / b["close"].shift(1) - 1.0
    intra = b["close"] / b["open"] - 1.0
    on = on.replace([np.inf, -np.inf], np.nan)
    intra = intra.replace([np.inf, -np.inf], np.nan)
    return on.rolling(lookback).sum() - intra.rolling(lookback).sum()


def _clv_reversal(b: dict[str, pd.DataFrame], lookback: int = 5) -> pd.DataFrame:
    rng = (b["high"] - b["low"]).replace(0, np.nan)
    clv = (b["close"] - b["low"]) / rng  # 1 = closed on the high, 0 = on the low
    return -clv.rolling(lookback).mean()  # high close-location -> short (reversal)


def _vol_confirmed_rev(b: dict[str, pd.DataFrame], lookback: int = 5) -> pd.DataFrame:
    ret = b["close"].pct_change(fill_method=None)
    volshock = b["volume"] / b["volume"].rolling(21).mean()
    move = (ret * volshock).rolling(lookback).sum()  # volume-weighted recent move
    return -move  # high-volume moves overreact -> reverse


def _range_aversion(b: dict[str, pd.DataFrame], lookback: int = 21) -> pd.DataFrame:
    rng = (b["high"] - b["low"]) / b["close"]
    expansion = rng.rolling(5).mean() / rng.rolling(63).mean()  # recent vs baseline range
    return -expansion  # range-expanders short, calm names long


def _gap_fill(b: dict[str, pd.DataFrame], lookback: int = 3) -> pd.DataFrame:
    gap = (b["open"] / b["close"].shift(1) - 1.0).replace([np.inf, -np.inf], np.nan)
    return -gap.rolling(lookback).sum()  # up-gaps fill (short), down-gaps fill (long)


def _donchian_breakout(b: dict[str, pd.DataFrame], lookback: int = 21) -> pd.DataFrame:
    hh = b["high"].rolling(lookback).max()
    ll = b["low"].rolling(lookback).min()
    pos = (b["close"] - ll) / (hh - ll).replace(0, np.nan)  # 1 = at channel high
    return pos  # near-high = breakout momentum -> long


SIGNALS: dict[str, tuple[Callable[[dict[str, pd.DataFrame]], pd.DataFrame], int, int]] = {
    # name -> (score builder, lookback, holding)
    "tug_of_war": (_tug_of_war, 21, 5),
    "clv_reversal": (_clv_reversal, 5, 3),
    "vol_confirmed_rev": (_vol_confirmed_rev, 5, 3),
    "range_aversion": (_range_aversion, 21, 5),
    "gap_fill": (_gap_fill, 3, 2),
    "donchian_breakout": (_donchian_breakout, 21, 5),
}


def _make_signal_fn(
    builder: Callable[[dict[str, pd.DataFrame]], pd.DataFrame],
) -> Callable[[dict[str, pd.DataFrame]], pd.DataFrame]:
    def signal_fn(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return _quintile_weights(builder(bundle))

    return signal_fn


def _gross_sharpe(score: pd.DataFrame, ret: pd.DataFrame) -> float:
    """Full-sample, cost-free long/short Sharpe — diagnostic only, NOT the gated verdict."""
    w = _quintile_weights(score).shift(1)
    port = (w * ret).sum(axis=1)
    return float(compute_metrics((1 + port).cumprod()).sharpe)


def main() -> None:
    # qs-q3dn: 手抄的读盘循环换成单一取数入口。旧目录 market_data/us/stock 于
    # 2026-07-11 退役,列出来的 90 个名字与 config/baseline_universe.yaml 逐字一致,
    # 所以这次替换是**等价**的,不是换了个宇宙。
    names = list(baseline_close_panel().columns)
    bundle = {f: _panel(f, names) for f in ("open", "high", "low", "close", "volume")}
    close = bundle["close"]
    ret = close.pct_change(fill_method=None)
    print(f"OHLCV panel: {close.shape} ({close.shape[1]} names)\n")

    print("[diagnostic] gross (cost-free) full-sample quintile L/S Sharpe per signal:")
    for name, (builder, _lb, _hd) in SIGNALS.items():
        print(f"  {name:20} {_gross_sharpe(builder(bundle), ret):+.2f}")

    print(f"\n[gated] each signal via run_experiment (n_trials={N_TRIALS}, 5bps cost):")
    rows = []
    for name, (builder, lb, hd) in SIGNALS.items():
        res = run_experiment(
            _make_signal_fn(builder),
            bundle,
            family="ohlcv_microstructure",
            lookback=lb,
            holding=hd,
            n_trials=N_TRIALS,
            ledger_root=LEDGER,
            exp_id=f"ohlcv_micro_{name}",
        )
        fail = next((g.name for g in res.gates if g.severity.value == "fail"), "-")
        rows.append((name, res.verdict, res.sharpe, res.detail["max_dd"], fail))
        print(f"\n  === {name} ===")
        print(
            f"  [verdict] {res.verdict}  net OOS Sharpe {res.sharpe:+.2f}  "
            f"MaxDD {res.detail['max_dd']:.1%}"
        )
        for g in res.gates:
            print(f"    {g.severity.value.upper():4} {g.name}: {g.message}")

    print("\n[summary] signal | verdict | net OOS Sharpe | MaxDD | first failing gate")
    for name, verdict, sharpe, dd, fail in rows:
        print(f"  {name:20} {verdict:7} {sharpe:+.2f}   {dd:6.1%}   {fail}")


if __name__ == "__main__":
    main()

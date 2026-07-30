"""Cross-asset time-series momentum on FORTY-SIX years of global indices — pre-registered.

    scripts/fornax 'PYTHONPATH=src python research/deep_macro_trend_e2e.py'

Why re-open a REJECTed family
-----------------------------
``multiasset_tsmom`` is already in the ledger at Sharpe 0.139 (REJECT). This is not a second
sweep of it — it is the weak-lead protocol's step 3, "fix the known measurement bias before
re-testing", and the bias here is the sample:

* the prior run used **12 Yahoo ETFs over 2007-2025** (19 years, and the OOS slice of that);
* the raw lake has held **global equity indices back to 1927** (`GSPC`), 1965 (`N225`),
  1970 (`SPGSCI`, `TWII`), 1980 (`GDAXI`) — archived and never once used for research.

That matters because the binding constraint on this whole research programme is *evidence per
unit of search*, not signal. Inverting ``deflated_sharpe_gate`` for sample length
(:func:`quant.experiment.stats.minimum_gate_length`) prices it exactly:

===========  ==============  ===========  ==========
history      1 trial         12 trials    30 trials
===========  ==============  ===========  ==========
13 years     SR 0.60         SR 0.92      SR 1.03
19 years     SR 0.50         SR 0.76      SR 0.85
46 years     SR 0.32         SR 0.44      SR 0.49
===========  ==============  ===========  ==========

A 19-year window demands Sharpe 0.76 from a single sleeve at a modest 12-trial charge. The
documented cross-asset trend premium is a 0.3-0.6 Sharpe effect. **It was never testable on the
sample it was tested on** — the REJECT said nothing about the signal. Forty-six years is the
first sample on which this family's own effect size is inside the gate's reach.

The pre-registration (fixed before the first run; no sweep)
----------------------------------------------------------
**Universe** — one headline index per country/asset from ``raw/eodhd/eod/INDX``, chosen by
*longest history*, subject to >=35 years. The country mapping is declared in :data:`UNIVERSE`
below from the tickers' known identity, so the selection uses external knowledge and never a
return. Redundant US large-cap variants (``DJI``/``SP100``/``OEX``/``MID``/``DJA``/``NYA``) are
excluded by the one-per-country rule, not by performance.

**Signal** — Moskowitz-Ooi-Pedersen (2012) as published, one specification, no parameters
searched: sign of the trailing 12-month return, position scaled by inverse realized volatility
so each market carries equal risk, rebalanced monthly. ``n_trials=1``; the family's prior
charge is added on top by ``family_history`` (``use_ledger_trials=True``).

**Costs** — 3 bps per unit turnover, the round-trip commission+slippage of a liquid index
future. Deliberately not the 1 bp a large fund would pay.

What the numbers are NOT
-----------------------
1. ``INDX`` series are **price indices, not instruments**. A fully-collateralized long futures
   position earns roughly ``price return + (dividend yield - financing rate)``; those two
   roughly cancel for equity indices over this era, so a price-return series is a fair proxy for
   the *shape* of a futures return but understates its level by that spread. This experiment
   therefore measures **whether the premium exists**, and the tradable-window ETF test is what
   measures whether we can harvest it. Both are required; the project had only ever run the
   second.
2. Local currency throughout — i.e. the FX-hedged futures equivalent, not a USD investor's
   unhedged return.
3. Closed-market days are held flat (zero return), never forward-filled *into* a volatility
   estimate: each market's vol is measured on its own trading days, because a panel of
   non-overlapping holiday calendars otherwise reports a spuriously low volatility and hence a
   spuriously large position.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.data.quality import Severity, audit_bars
from quant.data.raw import raw_bars, raw_has_exchange
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot, family_history
from quant.experiment.stats import breakeven_sharpe, minimum_gate_length

FAMILY = "multiasset_tsmom"
LEDGER = LedgerRoot.canonical()
OUT_JSON = Path("research/deep_macro_trend_results.json")

#: One headline series per country / asset, longest history wins. Declared from the tickers'
#: known identity — never from a return — so the universe is not a hidden search dimension.
UNIVERSE: dict[str, str] = {
    "GSPC": "US equity",
    "N225": "Japan equity",
    "GDAXI": "Germany equity",
    "HSI": "Hong Kong equity",
    "KS11": "Korea equity",
    "TWII": "Taiwan equity",
    "AORD": "Australia equity",
    "GSPTSE": "Canada equity",
    "AEX": "Netherlands equity",
    "SPGSCI": "Commodities",
    "NYICDX": "US dollar",
}
MIN_YEARS = 35.0
LOOKBACK = 252  # 12-month trend
VOL_WINDOW = 63  # ~3-month realized vol
HOLDING = 21  # monthly rebalance
FEE_BPS = 3.0  # liquid index future, round trip


def _load() -> tuple[pd.DataFrame, pd.DataFrame, dict[str, dict[str, object]]]:
    """``(close, traded, audit)`` on the union calendar.

    ``close`` is forward-filled across other markets' holidays (a shut market's price does not
    move); ``traded`` marks each series' own sessions so volatility is measured only where the
    market was actually open.
    """
    if not raw_has_exchange("INDX"):
        raise SystemExit(
            "raw/eodhd/eod/INDX is absent — this study reads the fornax raw zone "
            "(scripts/fornax 'PYTHONPATH=src python research/deep_macro_trend_e2e.py')"
        )
    raw: dict[str, pd.Series] = {}
    audit: dict[str, dict[str, object]] = {}
    for code in UNIVERSE:
        bars = raw_bars("INDX", code)
        if bars.empty:
            print(f"  {code:8} MISSING — dropped")
            continue
        years = len(bars) / 252.0
        # The data audit is mandatory (docs/for-agents.md rule 3), so read the report's real
        # field — `DataQualityReport.worst`, not a guessed `.severity` behind a hasattr. The
        # first version of this script guessed, the guess was wrong, and every series printed
        # "data-audit n/a": a required check that silently degrades to "n/a" is not a check.
        rep = audit_bars(bars)
        audit[code] = {
            "bars": len(bars),
            "years": round(years, 1),
            "start": str(bars["ts"].iloc[0])[:10],
            "audit": rep.worst.value,
            "failed_checks": [c.name for c in rep.checks if c.severity is Severity.FAIL],
        }
        # FAIL-grade data is unusable, not a warning to scroll past.
        rep.raise_if_failed()
        if years < MIN_YEARS:
            print(
                f"  {code:8} {years:5.1f}y  < {MIN_YEARS:.0f}y — dropped by the pre-registered rule"
            )
            continue
        raw[code] = bars.set_index("ts")["close"].astype(float)
        print(
            f"  {code:8} {years:5.1f}y  {audit[code]['start']} -> data-audit {audit[code]['audit']}"
        )
    if len(raw) < 5:
        raise SystemExit(f"only {len(raw)} series cleared the 35y rule — not a cross-asset study")
    close = pd.DataFrame(raw).sort_index()
    traded = close.notna()
    return close.ffill(), traded, audit


def tsmom(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """MOP-2012 time-series momentum: 12-month trend sign, inverse-vol scaled, gross-normalized.

    Causal by construction: the trend at ``t`` compares ``close[t-1]`` with ``close[t-1-252]``
    and the vol uses returns through ``t-1``, so nothing in the weight for ``t`` was unknown at
    the close of ``t-1``; the engine then lags the whole book one more bar.
    """
    close = bundle["close"]
    traded = bundle["traded"].astype(bool)
    rets = close.pct_change(fill_method=None)
    # Volatility on each market's own sessions only — a holiday's inserted zero is not a
    # realized observation, and counting it deflates vol and inflates the position.
    own = rets.where(traded)
    vol = own.rolling(VOL_WINDOW, min_periods=VOL_WINDOW // 2).std().shift(1)
    trend = np.sign(close.shift(1) / close.shift(1 + LOOKBACK) - 1.0)
    w = trend / vol.replace(0.0, np.nan)
    w = w.where(np.isfinite(w))
    gross = w.abs().sum(axis=1).replace(0.0, np.nan)
    return w.div(gross, axis=0).fillna(0.0)


def _decade_table(returns: pd.Series) -> pd.DataFrame:
    """Sharpe by decade — the decay question a 46-year sample exists to answer.

    A premium that is real in 1980-2000 and gone after 2010 is a finding, not a strategy: the
    full-sample verdict would then be carried by an era we cannot trade.
    """
    rows = []
    for decade, grp in returns.groupby((returns.index.year // 10) * 10):
        sd = float(grp.std())
        rows.append(
            {
                "decade": f"{int(decade)}s",
                "n_days": len(grp),
                "sharpe": float(grp.mean() / sd * np.sqrt(252)) if sd > 0 else float("nan"),
                "total_return": float((1 + grp).prod() - 1),
            }
        )
    return pd.DataFrame(rows)


def main() -> None:
    print("=== universe (pre-registered: one index per country/asset, >=35y, longest wins) ===")
    close, traded, audit = _load()
    print(
        f"\npanel {close.shape}  {close.index[0].date()} -> {close.index[-1].date()}  "
        f"({len(close) / 252:.1f}y union calendar)"
    )

    prior, sr_std = family_history(LEDGER, FAMILY)
    print(f"family {FAMILY!r} prior charge: {prior} trials (realized SR std {sr_std})")
    charged = prior + 1
    need = breakeven_sharpe(charged, len(close))
    print(
        f"at {charged} cumulative trials and {len(close) / 252:.1f}y the gate needs Sharpe "
        f"{need:.3f}\n"
    )

    res = run_experiment(
        tsmom,
        {"close": close, "traded": traded.astype(float)},
        family=FAMILY,
        arm="strategy",
        lookback=LOOKBACK + VOL_WINDOW,
        holding=HOLDING,
        n_trials=1,  # ONE pre-registered specification; prior charge added by family_history
        fee_bps=FEE_BPS,
        periods_per_year=252,
        ledger_root=LEDGER,
        exp_id="deep_macro_trend_mop2012",
        use_ledger_trials=True,
    )
    print(f"verdict {res.verdict}  Sharpe {res.sharpe:+.3f}  MaxDD {res.detail['max_dd']:+.1%}")
    for g in res.gates:
        print(f"  {g.name:26} {g.severity.value:5} {g.message}")

    oos = res.detail["oos_returns"]
    print(f"\nOOS record: {len(oos)} obs ({len(oos) / 252:.1f}y)")
    print(
        f"gate-required length at Sharpe {res.sharpe:.3f}: "
        f"{minimum_gate_length(charged, res.sharpe) / 252:.1f}y"
    )
    print("\n=== Sharpe by decade (the decay question) ===")
    table = _decade_table(oos)
    print(table.to_string(index=False))

    metrics = compute_metrics((1 + oos).cumprod(), periods_per_year=252)
    payload = {
        "generated": datetime.now(tz=UTC).isoformat(),
        "universe": {k: v for k, v in UNIVERSE.items() if k in close.columns},
        "audit": audit,
        "panel": {
            "start": str(close.index[0].date()),
            "end": str(close.index[-1].date()),
            "n_bars": len(close),
            "n_series": int(close.shape[1]),
        },
        "charge": {"prior_trials": int(prior), "charged": int(charged), "required_sharpe": need},
        "verdict": res.verdict,
        "sharpe": float(res.sharpe),
        "max_dd": float(res.detail["max_dd"]),
        "cagr": float(metrics.cagr),
        "gates": {g.name: g.severity.value for g in res.gates},
        "decades": table.to_dict(orient="records"),
    }
    OUT_JSON.write_text(json.dumps(payload, indent=2, default=str))
    print(f"\nwrote {OUT_JSON}")


if __name__ == "__main__":
    main()

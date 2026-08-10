"""Does the linear-regression-slope rule survive outside the chart it was drawn on?

The claim making the rounds on 小红书: fit a straight line through the last N closes
(TA-Lib ``LINEARREG_SLOPE``), hold long while the slope is positive, flip/flatten when it
turns negative. The demo is always ONE instrument on ONE frequency over ONE window — the
three degrees of freedom that make a trend rule look like a discovery.

So this script runs the SAME rule, unchanged, over a pre-registered grid of
**8 asset-class buckets x 4 bar frequencies**, every cell through ``run_experiment``'s
gates (purged/embargo CV, truncation-invariance, deflated Sharpe with the family's
cumulative trial count, conservative costs). Nothing here picks a winner after the fact:
the grid is declared in ``BUCKETS`` / ``FREQS`` below, every cell is recorded in the
ledger under one family, and the DSR bar rises mechanically as the battery runs.

    # the SOT run — on fornax, where the raw store lives (daily EOD zone: 1d/1w/1mo)
    scripts/fornax 'uv run python research/linreg_slope_e2e.py --variant breakout --source raw'

    # off-host fallback (Yahoo v8), and the sign-rule variant
    uv run python research/linreg_slope_e2e.py --variant breakout   # note's confirmed rule
    uv run python research/linreg_slope_e2e.py --variant sign       # plain sign-of-slope
    uv run python research/linreg_slope_e2e.py --quick              # daily only, no sweeps

Windows are pinned to ``ASOF`` (not wall clock), so a rerun is the *same* experiment and, once
the cache is warm, needs no network at all.

Four questions, in order:

1. **matrix**   — bucket x frequency, the pre-registered ``WINDOW``-bar long/short rule.
   Where (if anywhere) does the slope sign carry information after costs?
2. **arms**     — long/short vs long/flat, and the R² fit-quality filter on/off. The
   filter is the part practitioners swear by; it is testable.
3. **sweep**    — the window itself, ``sweep_and_pbo`` over {5,10,20,40,60,120} on the two
   deepest cells. Charged ``n_trials = grid size + family history``, plus the probability
   of backtest overfitting for the grid as a whole.
4. **costs**    — the same matrix gross vs net, because a slope rule's turnover scales with
   frequency and that is exactly where an intraday demo hides its bill.

Data: Yahoo v8 (``YahooChartSource``) through ``load_bars`` into the gitignored baseline
cache. The fornax raw store is the repo's SOT but is unreachable off-host, and this
container's EODHD key is rate-limited out (HTTP 401), so the vendor is named explicitly
here rather than silently defaulted — see the module's ``_close_panel``. Prices are
dividend-adjusted for equities (total return), which matters for the long/flat arm.

Receipts land in ``research/logs/linreg_slope_matrix_sign_yahoo.json``.
"""

from __future__ import annotations

import argparse
import json
import warnings
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import numpy as np
import pandas as pd

from quant.alpha.linreg_slope import linreg_r2, linreg_slope, slope_breakout_state
from quant.backtest.engine import VectorEngine
from quant.core.symbols import Symbol
from quant.data.base import DataSource
from quant.data.ingest import load_bars
from quant.data.provision import resolve_baseline_root
from quant.data.quality import Severity, audit_bars
from quant.data.sources.raw_src import RawSource, RawUnavailableError
from quant.data.sources.yahoo_chart_src import YahooChartSource
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot
from quant.experiment.search import sweep_and_pbo

FAMILY = "linreg_slope"
LEDGER = LedgerRoot.canonical()
LOG_DIR = Path("research/logs")

#: The pre-registered headline window. 20 bars is the value the source note uses and the
#: TA-Lib default everyone copies — declared BEFORE the matrix runs so the matrix cannot
#: quietly become a window search.
WINDOW = 20
#: The window grid for step 3. Declared here so ``n_trials`` is the grid size, not 1.
WINDOW_GRID = [5, 10, 20, 40, 60, 120]

Mode = Literal["ls", "lo"]
#: ``sign`` = long/short on the sign of the slope (what most write-ups show). ``breakout`` = the
#: source note's actual rule: a slope flip only ARMS a level and price has to break it.
Variant = Literal["sign", "breakout"]


@dataclass(frozen=True)
class Bucket:
    """One asset-class basket: the cross-section a single experiment cell trades."""

    market: str  # cost/structure tier (config/markets/*.yaml)
    kind: str  # Symbol kind
    symbols: tuple[str, ...]  # vendor tickers, used verbatim in the Yahoo URL


BUCKETS: dict[str, Bucket] = {
    "us_equity_index": Bucket("us.stock", "stock", ("SPY", "QQQ", "IWM", "DIA", "MDY")),
    "us_sectors": Bucket(
        "us.stock", "stock", ("XLK", "XLF", "XLE", "XLV", "XLI", "XLY", "XLP", "XLU")
    ),
    "us_single_names": Bucket(
        "us.stock",
        "stock",
        ("AAPL", "MSFT", "AMZN", "JPM", "XOM", "JNJ", "KO", "PG", "WMT", "CVX"),
    ),
    "intl_equity": Bucket("us.stock", "stock", ("EFA", "EEM", "EWJ", "EWG", "EWU", "FXI")),
    "bonds": Bucket("us.stock", "stock", ("TLT", "IEF", "LQD", "HYG", "SHY")),
    "commodities": Bucket("us.stock", "stock", ("GLD", "SLV", "USO", "DBA", "DBC")),
    "fx_majors": Bucket(
        "fx.spot",
        "spot",
        ("EURUSD", "USDJPY", "GBPUSD", "AUDUSD", "USDCHF", "USDCAD"),
    ),
    "crypto": Bucket(
        "crypto.spot", "spot", ("BTC/USDT", "ETH/USDT", "LTC/USDT", "XRP/USDT", "BCH/USDT")
    ),
}


@dataclass(frozen=True)
class Freq:
    """One bar frequency. ``source_tf`` is what the vendor serves; ``resample`` is applied
    afterwards for frequencies Yahoo has no interval token for (monthly)."""

    source_tf: str
    years: float
    resample: str | None = None
    session_aware: bool = False


FREQS: dict[str, Freq] = {
    # Yahoo caps 60m history at ~730 days — the honest ceiling for the intraday cell, and
    # the reason its DSR bar is brutal (short sample = wide null). NOT available from the
    # fornax raw store at all: raw is a daily EOD zone (``RawSource`` refuses any other
    # timeframe), so ``--source raw`` drops this row rather than pretending to serve it.
    "1h": Freq("1h", 1.9, session_aware=True),
    "1d": Freq("1d", 20.0),
    "1w": Freq("1w", 20.0),
    "1mo": Freq("1d", 20.0, resample="ME"),
}


# --------------------------------------------------------------------------------- data


#: Which vendor the battery reads. ``raw`` is the repo SOT (fornax ``~/workspace/zc/data_lake``)
#: and is the one to prefer — it is archived, adjusted and survivorship-free, and it raises
#: ``RawUnavailableError`` off-host instead of silently degrading. ``yahoo`` is the fallback for
#: hosts without the lake; both take the SAME canonical Symbol codes (``yahoo_code`` translates).
Source = Literal["raw", "yahoo"]

#: Pinned end of every window, so the study is reproducible and, once the cache is warm, runs
#: with zero network. A wall-clock ``now()`` silently moved every window on every rerun and made
#: two runs of "the same" battery not the same experiment.
ASOF = datetime(2026, 8, 10, tzinfo=UTC)


def _source(kind: Source) -> DataSource:
    return RawSource() if kind == "raw" else YahooChartSource(adjusted=True)


def _store(kind: Source) -> CsvBarStore:
    """A SEPARATE bar cache per vendor — not a tidiness preference, a correctness one.

    ``load_bars`` is cache-first and keys on ``(Symbol, timeframe)``, not on which source was
    passed. Sharing one root therefore means a ``--source raw`` run silently serves whatever
    Yahoo left in the cache for the same symbol and only calls ``RawSource`` for the gaps —
    a "SOT rerun" that is actually a blend of two vendors with different adjustment bases.
    Observed directly: a raw run reached ``HYG`` before raising, i.e. every earlier symbol had
    been answered from the Yahoo cache. Yahoo keeps the existing (already warm) root; raw gets
    its own subtree.
    """
    return CsvBarStore() if kind == "yahoo" else CsvBarStore(root=resolve_baseline_root() / "_raw")


def _bars(
    bucket: Bucket,
    code: str,
    tf: str,
    start: datetime,
    end: datetime,
    source: DataSource,
    store: CsvBarStore,
) -> pd.DataFrame:
    """One symbol's bars, cache-first, vendor named explicitly (rule 1: never a bare fetch)."""
    return load_bars(
        Symbol(market=bucket.market.split(".")[0], kind=bucket.kind, code=code),
        start=start,
        end=end,
        timeframe=tf,
        source=source,
        store=store,
    )


def _close_panel(
    bucket: Bucket, freq: Freq, source: DataSource, store: CsvBarStore
) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    """Aligned close panel for one (bucket, frequency) + the per-symbol audit findings.

    Audits run on the *bars as fetched* (rule 3). Thresholds are relaxed only where the
    frequency makes the daily-equity default meaningless — an hourly cell cannot have 5
    years of history, and crypto's honest daily move exceeds the equity 50% log-return
    tripwire — never to make a failing series pass.
    """
    end = ASOF
    days = int(freq.years * 365.25)
    if freq.source_tf == "1h":
        # Yahoo answers a 60m request older than ~730 days with HTTP 422, not with a
        # short frame — so the intraday cell's depth is a vendor fact, not a choice.
        days = min(days, 725)
    else:
        days += 400  # warmup so the first tradable bar already has a full window
    start = end - timedelta(days=days)
    cols: dict[str, pd.Series] = {}
    findings: list[dict[str, Any]] = []
    for code in bucket.symbols:
        df = _bars(bucket, code, freq.source_tf, start, end, source, store)
        if df.empty:
            findings.append({"symbol": code, "severity": "FAIL", "check": "empty", "message": ""})
            continue
        report = audit_bars(
            df,
            timeframe=freq.source_tf,
            min_years_fail=0.9 if freq.source_tf == "1h" else 2.0,
            min_years_warn=1.5 if freq.source_tf == "1h" else 5.0,
            max_abs_logret=1.0 if bucket.market == "crypto.spot" else 0.5,
            max_weekend_share=1.0 if bucket.market != "us.stock" else 0.05,
        )
        for check in report.checks:
            if check.severity is not Severity.OK:
                findings.append(
                    {
                        "symbol": code,
                        "severity": check.severity.name,
                        "check": check.name,
                        "message": check.message[:160],
                    }
                )
        cols[code] = df.set_index("ts")["close"].astype(float)

    panel = pd.DataFrame(cols).sort_index()
    if freq.resample:
        panel = panel.resample(freq.resample).last()
    # A column that never gets a full window contributes nothing but NaN; drop it here
    # rather than letting it dilute the cross-sectional gross normalization.
    keep = [c for c in panel.columns if panel[c].notna().sum() > 4 * WINDOW]
    return panel[keep].dropna(how="all"), findings


def _periods_per_year(index: pd.DatetimeIndex) -> int:
    """Annualization from the bars themselves, not from a hardcoded 252.

    The whole point of the frequency axis is that the same rule sees a different number of
    bars per year in each cell; reading that off the index keeps 1h-equity (~1.7k),
    1d-crypto (365) and 1mo (12) on one honest footing.
    """
    span = (index[-1] - index[0]).total_seconds() / (365.25 * 86400)
    return max(1, round(len(index) / max(span, 1e-9)))


# ------------------------------------------------------------------------------ signal


def slope_weights(
    close: pd.DataFrame,
    window: int = WINDOW,
    *,
    mode: Mode = "ls",
    r2_min: float = 0.0,
    variant: Variant = "sign",
) -> pd.DataFrame:
    """The rule, as a gross-1 weight panel. Strictly causal (bar t uses bars ≤ t).

    ``mode="ls"`` is the sign of the slope (long/short); ``mode="lo"`` is long/flat, which
    is what a cash account can actually do. ``r2_min`` gates on fit quality: a window the
    line does not explain contributes no position at all (rather than a flipped one).
    ``variant="breakout"`` swaps the sign rule for the note's price-confirmed state machine.
    """
    if variant == "breakout":
        brk = slope_breakout_state(close, window, allow_short=mode == "ls")
        assert isinstance(brk, pd.DataFrame)
        state = brk
    else:
        slope = linreg_slope(close, window, normalize="price")
        assert isinstance(slope, pd.DataFrame)
        state = np.sign(slope) if mode == "ls" else (slope > 0).astype(float).where(slope.notna())
    if r2_min > 0.0:
        r2 = linreg_r2(close, window)
        assert isinstance(r2, pd.DataFrame)
        state = state.where(r2 >= r2_min, 0.0)
    pos = pd.DataFrame(state, index=close.index, columns=close.columns).fillna(0.0)
    gross = pos.abs().sum(axis=1).replace(0.0, np.nan)
    return pos.div(gross, axis=0).fillna(0.0)


def _signal(  # type: ignore[no-untyped-def]
    window: int, mode: Mode = "ls", r2_min: float = 0.0, variant: Variant = "sign"
):
    def fn(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return slope_weights(bundle["close"], window, mode=mode, r2_min=r2_min, variant=variant)

    return fn


# ------------------------------------------------------------------------------ running


def _buy_hold(panel: pd.DataFrame, ppy: int, oos_index: pd.Index | None) -> dict[str, float]:
    """Equal-weight buy-and-hold of the SAME basket over the SAME **scored** bars.

    Not an experiment and not charged a trial — it is the yardstick the rule has to be read
    against. A long-biased timing rule that scores +0.5 where simply owning the basket scores
    +0.6 has not found anything; it has found the market and paid commissions for it.

    Restricted to ``oos_index`` on purpose: the strategy's headline is the purged/embargo OOS
    series, which tiles the back half of the panel. Scoring the benchmark over the *full* panel
    compares two different periods — and in equities the back half is the stronger one, so the
    full-sample yardstick is systematically too easy to beat. Aligning them removes a free pass
    the strategy never earned.

    Max drawdown comes back too, because Sharpe alone cannot answer the question a trend rule
    actually claims to answer: it is supposed to buy a *smaller drawdown* with some of the
    return, so the pair has to be read together.
    """
    rets = panel.pct_change(fill_method=None).mean(axis=1)
    if oos_index is not None:
        rets = rets.reindex(oos_index)
    rets = rets.dropna()
    if rets.empty:
        return {"sharpe": float("nan"), "max_dd": float("nan")}
    sd = float(rets.std())
    equity = (1.0 + rets).cumprod()
    dd = float((equity / equity.cummax() - 1.0).min())
    return {
        "sharpe": float(rets.mean() / sd * np.sqrt(ppy)) if sd > 0 else float("nan"),
        "max_dd": dd,
    }


def _run_cell(
    name: str,
    panel: pd.DataFrame,
    bucket: Bucket,
    freq: Freq,
    *,
    window: int = WINDOW,
    mode: Mode = "ls",
    r2_min: float = 0.0,
    variant: Variant = "sign",
    fee_bps: float | None = None,
    exp_suffix: str = "",
) -> dict[str, Any]:
    """One matrix cell through the mandatory chokepoint. Returns a receipt row."""
    ppy = _periods_per_year(pd.DatetimeIndex(panel.index))
    res = run_experiment(
        _signal(window, mode, r2_min, variant),
        {"close": panel},
        family=FAMILY,
        lookback=window,
        holding=1,
        n_trials=1,  # the ledger accumulates the family's true cumulative count
        ledger_root=LEDGER,
        exp_id=f"{FAMILY}_{variant}_{name}{exp_suffix}",
        periods_per_year=ppy,
        market=bucket.market,
        cost_scenario="conservative",
        fee_bps=fee_bps,
        engine=VectorEngine(session_aware=freq.session_aware),
    )
    failing = [g.name for g in res.gates if g.severity is Severity.FAIL]
    metrics = res.detail.get("metrics", {})
    trades = res.detail.get("trades", {})
    # Full-sample turnover of the rule itself (gross traded per bar). Descriptive, not the
    # OOS-fold number — the harness does not hand back the weight panel — but it is what
    # makes the frequency axis legible: the same rule trades ~n times more often per year
    # as the bar shrinks, and the cost bill follows it linearly.
    w = slope_weights(panel, window, mode=mode, r2_min=r2_min, variant=variant)
    turnover = float(w.diff().abs().sum(axis=1).mean())
    bh = _buy_hold(panel, ppy, res.detail.get("oos_returns", pd.Series(dtype=float)).index)
    return {
        "buy_hold_sharpe": bh["sharpe"],
        "buy_hold_max_dd": bh["max_dd"],
        "cell": name,
        "n_bars": len(panel),
        "n_assets": int(panel.shape[1]),
        "start": str(panel.index.min().date()),
        "end": str(panel.index.max().date()),
        "periods_per_year": ppy,
        "verdict": res.verdict,
        "sharpe": float(res.sharpe),
        "cagr": float(metrics.get("cagr", float("nan"))),
        "max_dd": float(metrics.get("max_drawdown", float("nan"))),
        "turnover": turnover,
        "turnover_per_year": turnover * ppy,
        "n_trades": float(trades.get("n_trades", float("nan"))),
        "win_rate": float(trades.get("win_rate", float("nan"))),
        "failing_gates": failing,
    }


def _fmt(rows: list[dict[str, Any]]) -> str:
    head = (
        f"{'cell':<28}{'bars':>6}{'n':>4}{'ppy':>6}{'sharpe':>8}"
        f"{'cagr':>8}{'maxdd':>8}{'trn/yr':>8}{'win':>7}{'b&h':>7}{'bhDD':>8}  {'verdict':<9} failing"
    )
    lines = [head, "-" * len(head)]
    for r in rows:
        lines.append(
            f"{r['cell']:<28}{r['n_bars']:>6}{r['n_assets']:>4}{r['periods_per_year']:>6}"
            f"{r['sharpe']:>8.2f}{r['cagr']:>8.1%}{r['max_dd']:>8.1%}"
            f"{r.get('turnover_per_year', float('nan')):>8.0f}{r.get('win_rate', float('nan')):>7.2f}"
            f"{r.get('buy_hold_sharpe', float('nan')):>7.2f}"
            f"{r.get('buy_hold_max_dd', float('nan')):>8.1%}"
            f"  {r['verdict']:<9} {','.join(r['failing_gates'])}"
        )
    return "\n".join(lines)


def run_matrix(
    freq_keys: list[str], *, variant: Variant, source: DataSource, store: CsvBarStore
) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, pd.DataFrame]]:
    """Step 1 — the pre-registered bucket x frequency matrix."""
    rows: list[dict[str, Any]] = []
    audits: dict[str, Any] = {}
    panels: dict[str, pd.DataFrame] = {}
    for fkey in freq_keys:
        freq = FREQS[fkey]
        for bname, bucket in BUCKETS.items():
            cell = f"{bname}@{fkey}"
            panel, findings = _close_panel(bucket, freq, source, store)
            if findings:
                audits[cell] = findings
            if panel.empty or len(panel) < 12 * WINDOW or panel.shape[1] < 2:
                print(f"  SKIP {cell}: {len(panel)} bars x {panel.shape[1]} assets (too thin)")
                rows.append(
                    {
                        "cell": cell,
                        "n_bars": len(panel),
                        "n_assets": int(panel.shape[1]),
                        "periods_per_year": 0,
                        "verdict": "SKIP",
                        "sharpe": float("nan"),
                        "cagr": float("nan"),
                        "max_dd": float("nan"),
                        "turnover": float("nan"),
                        "turnover_per_year": float("nan"),
                        "n_trades": float("nan"),
                        "win_rate": float("nan"),
                        "buy_hold_sharpe": float("nan"),
                        "buy_hold_max_dd": float("nan"),
                        "failing_gates": ["sample_too_short"],
                        "start": "",
                        "end": "",
                    }
                )
                continue
            panels[cell] = panel
            rows.append(_run_cell(cell, panel, bucket, freq, variant=variant))
            print(
                f"  {rows[-1]['cell']:<28} sharpe={rows[-1]['sharpe']:+.2f} {rows[-1]['verdict']}"
            )
    return rows, audits, panels


def run_arms(
    panels: dict[str, pd.DataFrame], cells: list[str], *, variant: Variant
) -> list[dict[str, Any]]:
    """Step 2 — long/short vs long/flat, and the R² filter, on the same panels."""
    rows: list[dict[str, Any]] = []
    for cell in cells:
        if cell not in panels:
            continue
        bname, fkey = cell.split("@")
        bucket, freq = BUCKETS[bname], FREQS[fkey]
        for mode, r2_min in (("lo", 0.0), ("ls", 0.5), ("lo", 0.5)):
            tag = f"{cell}:{mode}{'+r2' if r2_min else ''}"
            row = _run_cell(
                cell,
                panels[cell],
                bucket,
                freq,
                mode=mode,  # type: ignore[arg-type]
                r2_min=r2_min,
                variant=variant,
                exp_suffix=f"_{mode}{'_r2' if r2_min else ''}",
            )
            row["cell"] = tag
            rows.append(row)
            print(f"  {tag:<28} sharpe={row['sharpe']:+.2f} {row['verdict']}")
    return rows


def run_cost_split(
    panels: dict[str, pd.DataFrame], cells: list[str], *, variant: Variant
) -> list[dict[str, Any]]:
    """Step 4 — the same cell with costs switched off, to size the bill the demos omit."""
    rows: list[dict[str, Any]] = []
    for cell in cells:
        if cell not in panels:
            continue
        bname, fkey = cell.split("@")
        row = _run_cell(
            cell,
            panels[cell],
            BUCKETS[bname],
            FREQS[fkey],
            variant=variant,
            fee_bps=0.0,
            exp_suffix="_gross",
        )
        row["cell"] = f"{cell}:gross"
        rows.append(row)
        print(f"  {row['cell']:<28} sharpe={row['sharpe']:+.2f} {row['verdict']}")
    return rows


def run_sweep(
    panels: dict[str, pd.DataFrame], cells: list[str], *, variant: Variant
) -> dict[str, Any]:
    """Step 3 — the window grid, charged as a search, with PBO for the grid as a whole.

    ONE cell only, and deliberately so: ``sweep`` names its rows ``<family>_<i>``, so two
    sweeps under the same family would overwrite each other's ledger rows and *undercount*
    the family's cumulative trials. Splitting them into two families would be worse — it
    would reset the DSR charge. So the sweep runs on the single deepest cell, declared in
    ``main`` before any result is read, and the market axis stays the matrix's job.
    """
    out: dict[str, Any] = {}
    for cell in cells:
        if cell not in panels:
            continue
        bname, fkey = cell.split("@")
        bucket, freq = BUCKETS[bname], FREQS[fkey]
        panel = panels[cell]
        frame, pbo = sweep_and_pbo(
            lambda window, _v=variant: _signal(int(window), variant=_v),
            {"close": panel},
            grid={"window": WINDOW_GRID},
            family=FAMILY,
            lookback=max(WINDOW_GRID),
            holding=1,
            ledger_root=LEDGER,
            periods_per_year=_periods_per_year(pd.DatetimeIndex(panel.index)),
            market=bucket.market,
            cost_scenario="conservative",
            engine=VectorEngine(session_aware=freq.session_aware),
        )
        print(f"\n[sweep] {cell}")
        print(frame.to_string(index=False))
        print(f"  PBO: {pbo}")
        out[cell] = {
            "table": frame.to_dict("records"),
            "pbo": {
                k: (float(v) if isinstance(v, (int, float)) else str(v)) for k, v in pbo.items()
            },
        }
    return out


def _explain_raw_unavailable(exc: Exception) -> None:
    print(
        "\n[raw unavailable] the fornax raw store is not on this host.\n"
        f"  {exc}\n"
        "  Run the SOT version where the lake lives:\n"
        "    scripts/fornax 'uv run python research/linreg_slope_e2e.py "
        "--variant breakout --source raw'\n"
        "  or re-run here with --source yahoo (off-host fallback, different vendor)."
    )


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--quick", action="store_true", help="daily frequency only, no sweeps")
    ap.add_argument(
        "--variant",
        choices=("sign", "breakout"),
        default="sign",
        help="sign = long/short on the slope's sign; breakout = the note's confirmed rule",
    )
    ap.add_argument(
        "--source",
        choices=("raw", "yahoo"),
        default="yahoo",
        help="raw = fornax SOT (daily EOD only, raises off-host); yahoo = off-host fallback",
    )
    ap.add_argument("--asof", default=None, help="pin the window end (YYYY-MM-DD); default ASOF")
    args = ap.parse_args()

    global ASOF
    if args.asof:
        ASOF = datetime.fromisoformat(args.asof).replace(tzinfo=UTC)
    variant: Variant = args.variant
    src_kind: Source = args.source
    source = _source(src_kind)

    warnings.filterwarnings("ignore", category=FutureWarning)
    freq_keys = ["1d"] if args.quick else list(FREQS)
    if src_kind == "raw":
        # raw is a daily EOD zone; RawSource refuses anything else. Drop the row instead of
        # letting it raise 40 symbols in — and SAY it was dropped (no silent narrowing).
        dropped = [k for k in freq_keys if FREQS[k].source_tf != "1d"]
        if dropped:
            print(f"  note: --source raw drops {dropped} (raw is daily EOD only)")
        freq_keys = [k for k in freq_keys if FREQS[k].source_tf == "1d"]

    print("=" * 96)
    print(
        f"LINREG SLOPE BATTERY — variant={variant}, source={src_kind}, window={WINDOW}, "
        f"asof={ASOF:%Y-%m-%d}, {len(BUCKETS)} buckets x {len(freq_keys)} freqs"
    )
    print("=" * 96)

    print("\n[1] matrix: bucket x frequency, long/short, conservative costs")
    try:
        rows, audits, panels = run_matrix(
            freq_keys, variant=variant, source=source, store=_store(src_kind)
        )
    except RawUnavailableError as exc:
        _explain_raw_unavailable(exc)
        raise SystemExit(2) from None
    print("\n" + _fmt(rows))

    receipt: dict[str, Any] = {
        "generated_utc": datetime.now(tz=UTC).isoformat(timespec="seconds"),
        "family": FAMILY,
        "window": WINDOW,
        "variant": variant,
        "source": src_kind,
        "asof": ASOF.date().isoformat(),
        "matrix": rows,
        "audit_findings": audits,
    }

    # The deepest, most liquid cells — chosen by SAMPLE SIZE (declared here, before any
    # result is read), not by which cell happened to score best. ``focus[0]`` (the widest
    # history of the two) is also the single cell the window sweep runs on; see run_sweep.
    focus = [c for c in ("us_equity_index@1d", "crypto@1d") if c in panels]

    if not args.quick:
        print("\n[2] arms: long/flat vs long/short, R2 fit-quality filter")
        receipt["arms"] = run_arms(panels, focus, variant=variant)

        print("\n[3] window sweep (n_trials = grid size + family history) + PBO")
        receipt["sweep"] = run_sweep(panels, focus[:1], variant=variant)

        print("\n[4] cost split: same cells, fees off")
        cost_cells = [c for c in [*focus, "us_equity_index@1h"] if c in panels]
        receipt["cost_split"] = run_cost_split(panels, cost_cells, variant=variant)

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    out = LOG_DIR / f"linreg_slope_matrix_{variant}_{src_kind}.json"
    out.write_text(json.dumps(receipt, indent=2, default=str))
    print(f"\nreceipt -> {out}")

    passes = [r for r in rows if r["verdict"] == "PASS"]
    print(f"\nVERDICT: {len(passes)}/{len(rows)} matrix cells PASS all gates")


if __name__ == "__main__":
    main()

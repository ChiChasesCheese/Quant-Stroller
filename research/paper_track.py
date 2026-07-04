"""PaperTrack — a committed, reproducible, forward-extending paper trading track record.

The research gates answer "is the edge statistically real". This answers the LAST honest
question: **does the promoted book survive the real execution loop, and does the edge decay?**
It replays the confirmed book through the FULL live path — `LiveEngine.tick` → `BrokerRouter`
→ `RiskManager` → `PaperBroker` (slippage, min-trade bands, sizing off live equity) — NOT the
frictionless vectorized `oos_returns`. Then it `reconcile()`s that realized "live" stream against
the promoted (vectorized-backtest) "paper" stream: tracking error, mean drift (the unmodeled-cost
tell), and Sharpe decay.

Design: the track is a DETERMINISTIC replay from START to `end` (today), so re-running it every
real trading day regenerates the past identically and appends the new day — a real forward track
record that accumulates in committed CSVs (`research/paper_track/<book>/`), git-friendly, inherited
across sessions like `market_data/`. First run stands it up (seeded over history); each later run
extends it as `market_data/` is refreshed.

This first instance is the US-tradeable core of the multi-asset book: an equal blend of two
low-correlation long-only sleeves (60d low-vol + 12-1 momentum), monthly, on the committed
baseline — fully offline. The zz1000 A-share sleeve plugs into the same harness on fornax
(`research/zz1000_positions.py` is its broker-ready emitter).

    uv run --extra dev --extra backtest python research/paper_track.py
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.broker.paper import PaperBroker
from quant.core.cost_model import cost_bps
from quant.core.symbols import Symbol
from quant.data.ingest import load_bars
from quant.data.storage.csv_store import CsvBarStore
from quant.execution.engine import LiveEngine
from quant.execution.risk import RiskManager
from quant.execution.router import BrokerRouter
from quant.experiment.reconcile import reconcile

BOOK = "us_diversified"
OUT = Path("research/paper_track") / BOOK
START = datetime(2010, 1, 1, tzinfo=UTC)
# END sits inside the committed baseline so load_bars never fetches a gap (no network, no
# market_data churn). Refreshing market_data + bumping this date is what extends the track forward.
END = datetime(2026, 6, 25, tzinfo=UTC)
US_SYMS = [
    "SPY",
    "QQQ",
    "IWM",
    "DIA",
    "XLB",
    "XLE",
    "XLF",
    "XLI",
    "XLK",
    "XLP",
    "XLU",
    "XLV",
    "XLY",
    "AAPL",
    "MSFT",
    "JPM",
    "NVDA",
    "GOOGL",
    "AMZN",
    "META",
    "XOM",
    "JNJ",
    "V",
    "TLT",
    "GLD",
]
INITIAL_CASH = 1_000_000.0
GROSS = 0.90
FRAC = 0.30  # top fraction each sleeve holds
VOL_LB = 60  # low-vol lookback (days)
MOM_LB, MOM_SKIP = 220, 20  # 12-1 momentum
MIN_TRADE = 500.0


def close_panel() -> pd.DataFrame:
    store = CsvBarStore()
    cols: dict[str, pd.Series] = {}
    for code in US_SYMS:
        df = load_bars(Symbol.parse(f"us.stock.{code}"), START, END, store=store)
        if not df.empty:
            cols[code] = df.set_index("ts")["close"].sort_index()
    return pd.DataFrame(cols).sort_index().dropna(how="all")


def target_weights(panel: pd.DataFrame, asof: pd.Timestamp) -> dict[str, float]:
    """Equal blend of two long-only sleeves, causal (only data <= asof), gross = GROSS."""
    hist = panel.loc[:asof].dropna(axis=1, how="any")
    if len(hist) <= MOM_LB + MOM_SKIP:
        return {}
    # low-vol sleeve: lowest trailing 60d vol
    vol = hist.pct_change().rolling(VOL_LB).std().iloc[-1]
    lowvol = set(vol.nsmallest(max(1, int(len(vol) * FRAC))).index)
    # momentum sleeve: highest 12-1 return
    mom = hist.iloc[-MOM_SKIP - 1] / hist.iloc[-(MOM_LB + MOM_SKIP) - 1] - 1.0
    winners = set(mom.nlargest(max(1, int(len(mom) * FRAC))).index)
    blend: dict[str, float] = {}
    for code in lowvol:
        blend[code] = blend.get(code, 0.0) + 0.5 / len(lowvol)
    for code in winners:
        blend[code] = blend.get(code, 0.0) + 0.5 / len(winners)
    s = sum(blend.values())
    return {c: GROSS * w / s for c, w in blend.items()}


def replay(panel: pd.DataFrame) -> tuple[pd.Series, pd.DataFrame]:
    """Drive LiveEngine day-by-day; return (realized equity, monthly target-weight panel)."""
    broker = PaperBroker(initial_cash=INITIAL_CASH, slippage_bps=2.0)
    router = BrokerRouter([broker])
    risk = RiskManager(max_position_pct=0.25, max_gross_exposure=0.95)
    engine = LiveEngine(router, risk, dry_run=True, min_trade_notional=MIN_TRADE)

    tw: dict[Symbol, float] = {}
    last_month: tuple[int, int] | None = None
    eq: list[tuple[pd.Timestamp, float]] = []
    wrows: dict[pd.Timestamp, dict[str, float]] = {}
    for asof in panel.index:
        mk = (asof.year, asof.month)
        if mk != last_month:
            new = target_weights(panel, asof)
            if new:
                tw = {Symbol.parse(f"us.stock.{c}"): w for c, w in new.items()}
                wrows[asof] = new
            last_month = mk
        row = panel.loc[asof]
        held = {p.symbol.code for p in router.positions()}
        marks = {
            Symbol.parse(f"us.stock.{c}"): float(row[c])
            for c in held | {s.code for s in tw}
            if c in row.index and pd.notna(row[c])
        }
        engine.tick(marks, tw)
        eq.append((asof, router.account().equity))
    equity = pd.Series([e for _, e in eq], index=[d for d, _ in eq], name="equity")
    wpanel = pd.DataFrame(wrows).T.reindex(columns=panel.columns).fillna(0.0)
    return equity, wpanel


def backtest_expected(panel: pd.DataFrame, wpanel: pd.DataFrame) -> pd.Series:
    """The promoted (frictionless-ish vectorized) stream: same monthly weights, central cost."""
    w = wpanel.reindex(panel.index).ffill().fillna(0.0)
    rets = panel.pct_change(fill_method=None)
    fee = cost_bps("us.stock", "central") / 1e4
    cost = w.diff().abs().sum(axis=1) * fee
    return ((w.shift(1) * rets).sum(axis=1) - cost).dropna()


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    panel = close_panel()
    print(
        f"panel {panel.shape[1]} names x {panel.shape[0]} days "
        f"({panel.index[0].date()} -> {panel.index[-1].date()})"
    )

    equity, wpanel = replay(panel)
    live_ret = equity.pct_change().dropna()
    paper_ret = backtest_expected(panel, wpanel)
    rc = reconcile(live_ret, paper_ret)
    m = compute_metrics(equity)

    # persist the track (committed, git-friendly; re-running regenerates + extends)
    eq_df = pd.DataFrame({"equity": equity, "ret": equity.pct_change()})
    eq_df.index.name = "date"
    eq_df.to_csv(OUT / "equity.csv")
    latest = wpanel.iloc[-1]
    latest = latest[latest > 0].rename("weight")
    latest.index.name = "symbol"
    latest.to_csv(OUT / f"target_{wpanel.index[-1].date()}.csv")
    with (OUT / "reconcile.txt").open("w") as f:
        f.write(f"as_of={panel.index[-1].date()}  book={BOOK}\n")
        f.write(
            f"paper-track (LiveEngine execution path): Sharpe {m.sharpe:.2f}  "
            f"CAGR {m.cagr:+.2%}  MaxDD {m.max_drawdown:.2%}  final ${equity.iloc[-1]:,.0f}\n"
        )
        for k, v in rc.summary().items():
            f.write(f"reconcile.{k}={v:.4f}\n")

    print(f"\n=== paper-track: {BOOK} (LiveEngine execution path) ===")
    print(
        f"  Sharpe {m.sharpe:.2f}  CAGR {m.cagr:+.2%}  MaxDD {m.max_drawdown:.2%}  "
        f"final ${equity.iloc[-1]:,.0f}"
    )
    print("\n=== reconcile: live execution path vs promoted backtest ===")
    print(f"  correlation     {rc.correlation:+.3f}")
    print(f"  tracking error  {rc.tracking_error:.2%} / yr")
    print(f"  mean drift      {rc.mean_drift:+.2%} / yr  (negative = execution path earns less)")
    print(
        f"  paper Sharpe    {rc.paper_sharpe:.2f}   live Sharpe {rc.live_sharpe:.2f}   "
        f"decay {rc.sharpe_decay:+.2f}"
    )
    print(f"  hit rate        {rc.hit_rate:.1%}")
    print(f"\nwrote {OUT}/equity.csv, target_{wpanel.index[-1].date()}.csv, reconcile.txt")


if __name__ == "__main__":
    main()

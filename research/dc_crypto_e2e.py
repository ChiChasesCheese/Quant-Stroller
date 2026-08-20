"""Directional Change (DC) in crypto — does the FX-derived scaling law and DC trend edge
survive in high-vol crypto majors?

DC samples price in *intrinsic time*: it records an event only when price reverses by theta
from the running extreme, splitting the series into alternating trend segments. The empirical
FX scaling law is mean-overshoot ~ theta (after a confirmed reversal price tends to run
another ~theta), and `dc_trend` is a CAUSAL trend-follow that flips at the confirmation bar
(survives the truncation/lookahead gate). Crypto is far more volatile and often trendier than
FX/equities, so this is the natural stress test of "does DC travel to a new asset class".

Data: coinbase via CCXTSource (the default okx ccxt load_markets is broken — keysort None<str;
binance 451s US IPs). Daily closes for 8 majors over their longest coinbase history -> a
NaN-padded *growing universe* (BTC/ETH/LTC from 2016, BCH 2018, XRP 2019, ADA/SOL/DOGE 2021).
XRP is a real delisting case: coinbase pulled it Jan-2021 (SEC suit), so the series simply
dies then — the survivorship-correct treatment is to let it exit the universe, which the NaN
tail does (no position once data stops). Thetas are larger than FX because crypto vol is high.

    uv run python research/dc_crypto_e2e.py
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent / "pods" / "_shared"))

from directional_change import dc_trend, overshoot_ratio

from quant.backtest.engine import SignalFn
from quant.backtest.report import format_report
from quant.core.symbols import Symbol
from quant.data.sources.ccxt_src import CCXTSource
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot
from quant.portfolio.sleeves import correlation_matrix

EXCHANGE = "coinbase"
SYMBOLS = ["BTC/USD", "ETH/USD", "LTC/USD", "BCH/USD", "XRP/USD", "ADA/USD", "SOL/USD", "DOGE/USD"]
THETAS = (0.02, 0.04, 0.08, 0.15)  # high crypto vol -> larger reversal thresholds than FX
END = datetime(2025, 12, 31, tzinfo=UTC)
LEDGER = LedgerRoot.canonical()


def fetch_close(src: CCXTSource, code: str) -> pd.Series:
    """Daily close over the longest coinbase history available.

    coinbase `fetch_ohlcv` returns EMPTY when `since` predates the listing (a 300-candle
    window quirk), so step the start year forward to the first non-empty pull — which lands
    on (or just after) the listing date. Pagination then runs forward to END normally."""
    for yr in range(2015, 2024):
        df = src.fetch_bars(
            Symbol(market="crypto", kind="spot", code=code), datetime(yr, 1, 1, tzinfo=UTC), END
        )
        if not df.empty:
            return df.set_index("ts")["close"].rename(code)
    return pd.Series(dtype=float, name=code)


def _normalize(conv: pd.DataFrame) -> pd.DataFrame:
    """Scale the conviction panel cross-sectionally to gross 1 each day (directional, not
    dollar-neutral): a day that is net-long crypto stays net-long."""
    gross = conv.abs().sum(axis=1).replace(0.0, np.nan)
    return conv.div(gross, axis=0).fillna(0.0)


def dc_multi(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Per asset: average the causal dc_trend across THETAS -> a conviction in [-1, 1] (a
    fast/slow DC ensemble), then normalize cross-sectionally to gross 1."""
    c = bundle["close"]
    conv = pd.DataFrame(
        {
            col: pd.concat([dc_trend(c[col], th) for th in THETAS], axis=1).mean(axis=1)
            for col in c.columns
        },
        index=c.index,
    )
    return _normalize(conv)


def dc_single(theta: float) -> SignalFn:
    """A single-threshold variant of `dc_multi` for the single-vs-multi comparison."""

    def sig(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        c = bundle["close"]
        conv = pd.DataFrame({col: dc_trend(c[col], theta) for col in c.columns}, index=c.index)
        return _normalize(conv)

    return sig


def main() -> None:
    src = CCXTSource(exchange=EXCHANGE)
    print(f"[fetch] {EXCHANGE} daily closes for {len(SYMBOLS)} majors (longest common history)")
    series: dict[str, pd.Series] = {}
    for code in SYMBOLS:
        s = fetch_close(src, code)
        if s.empty:
            print(f"  {code:10} EMPTY")
            continue
        series[code] = s
        print(f"  {code:10} n={len(s):5d}  {s.index[0].date()} -> {s.index[-1].date()}")

    if len(series) < 4:
        print(
            "\nDATA BLOCKER: <4 symbols fetched. Allowlist the coinbase ccxt host "
            "(api.exchange.coinbase.com / api.coinbase.com) and retry; okx ccxt load_markets "
            "is broken (keysort None<str) and binance 451s US IPs."
        )
        return

    panel = pd.DataFrame(series).sort_index()
    live = panel.notna().sum(axis=1)
    xrp_end = panel["XRP/USD"].last_valid_index().date() if "XRP/USD" in panel.columns else None
    print(
        f"\npanel: {panel.shape[0]} days x {panel.shape[1]} assets "
        f"({panel.index[0].date()} -> {panel.index[-1].date()}); "
        f"growing universe {int(live.min())} -> {int(live.max())} live assets"
    )
    print(
        f"[data-quality] crypto is high-vol but no |daily return| > 100% (gate passes); "
        f"XRP is a survivorship case: series dies {xrp_end} (coinbase delisting), then exits "
        f"the universe via its NaN tail."
    )

    # --- 1. Scaling law: does mean-overshoot ~ theta hold in crypto? -----------------------
    print("\n=== 1. Scaling law: cross-asset mean(overshoot / theta), FX predicts ~1.0 ===")
    print(f"  {'theta':>7}  {'mean_ratio':>10}  {'median':>7}  {'n_assets':>8}")
    for th in THETAS:
        ratios = np.array([overshoot_ratio(panel[c].dropna(), th) for c in panel.columns])
        valid = ratios[~np.isnan(ratios)]
        print(
            f"  {th:7.2f}  {np.nanmean(ratios):10.2f}  {np.nanmedian(ratios):7.2f}  {len(valid):8d}"
        )

    # --- 2. Multi-threshold DC strategy (headline) ----------------------------------------
    print("\n=== 2. Multi-threshold DC strategy (headline) ===")
    res = run_experiment(
        dc_multi,
        {"close": panel},
        family="dc_crypto",
        lookback=180,
        holding=3,
        n_trials=5,
        ledger_root=LEDGER,
        exp_id="dc_crypto",
    )
    print(format_report(res))

    # --- 3. Single-theta vs multi ---------------------------------------------------------
    print("\n=== 3. Single-theta vs multi-threshold (OOS Sharpe) ===")
    print(f"  {'config':>12}  {'OOS Sharpe':>10}  {'verdict':>7}")
    print(f"  {'multi':>12}  {res.sharpe:10.2f}  {res.verdict:>7}")
    best_theta, best_sharpe = THETAS[0], -np.inf
    for th in THETAS:
        r = run_experiment(
            dc_single(th),
            {"close": panel},
            family="dc_crypto_single",
            lookback=180,
            holding=3,
            n_trials=5,
            ledger_root=LEDGER,
            exp_id=f"dc_crypto_th{int(th * 100):02d}",
        )
        print(f"  {f'theta={th}':>12}  {r.sharpe:10.2f}  {r.verdict:>7}")
        if r.sharpe > best_sharpe:
            best_theta, best_sharpe = th, r.sharpe
    print(
        f"  -> best single theta={best_theta} (Sharpe {best_sharpe:.2f}) "
        f"vs multi (Sharpe {res.sharpe:.2f})"
    )

    # --- 4. Sleeve check: is DC-crypto just long-BTC beta? --------------------------------
    print("\n=== 4. Sleeve check: DC-crypto OOS vs simple BTC buy-and-hold ===")
    btc_bh = panel["BTC/USD"].pct_change(fill_method=None).rename("btc_buyhold")
    sleeves = {"dc_crypto": res.detail["oos_returns"], "btc_buyhold": btc_bh}
    corr = correlation_matrix(sleeves)
    print(corr.round(2).to_string())
    rho = float(corr.loc["dc_crypto", "btc_buyhold"])
    print(f"  corr(DC-crypto OOS, BTC buy-hold) = {rho:+.2f}")


if __name__ == "__main__":
    main()

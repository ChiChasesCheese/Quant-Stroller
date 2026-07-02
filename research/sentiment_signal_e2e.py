"""Is the contrarian sentiment signal real? Cross-market test through the gates.

Two sentiment sources, one contrarian thesis (fade greed / lean into fear):

* **BTC** timed by the *real* Alternative.me crypto Fear & Greed (2018->).
* **SPX / EEM / EUR-USD** timed by the *derived* equity Fear & Greed rebuilt
  from the macro layer we already own (``fear_greed_from_macro``). Applying the
  US-risk-appetite gauge to EEM / EUR-USD is the cross-market consistency probe
  (same signal, different market) that the macro study used.

Every variant runs through ``run_experiment`` (truncation / deflated-Sharpe with
honest ``n_trials``) and is decomposed over the 2008 / 2020 / 2022 stress windows
vs buy-and-hold. Weights are returned *contemporaneous* — the engine applies the
one-bar lag, so the signal is strictly causal. The verdict is whatever the gates
say, reported honestly pass or reject.

    uv run python research/sentiment_signal_e2e.py
"""

from __future__ import annotations

import tempfile
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from quant.backtest.regime import regime_breakdown
from quant.data.macro.ingest import macro_panel
from quant.data.macro.store import MacroStore
from quant.data.sentiment.ingest import load_sentiment
from quant.data.sentiment.store import SentimentStore
from quant.experiment.harness import run_experiment
from quant.sentiment.indicators import fear_greed_from_macro

START = datetime(2004, 1, 1, tzinfo=UTC)
LEDGER = Path(tempfile.mkdtemp(prefix="sentiment_ledger_"))
GREED_HI = 75.0  # >= extreme greed -> de-risk


def _macro() -> pd.DataFrame:
    store = MacroStore(root="market_data/macro")
    cols = ["SPX", "VIX", "HYG", "LQD", "EEM", "EURUSD", "BTC"]
    return macro_panel(cols, START, datetime.now(tz=UTC), store=store).ffill()


def _crypto_fng() -> pd.Series:
    df = load_sentiment(["CRYPTO_FNG"], datetime(2018, 1, 1, tzinfo=UTC), store=SentimentStore())
    return df.set_index("date")["value"].astype(float)


def _derisk_greed(fng: pd.Series) -> pd.Series:
    """1.0 (hold) unless sentiment is in extreme greed (>= GREED_HI) -> 0.0 (cash)."""
    return (fng < GREED_HI).astype(float)


def _contrarian_tilt(fng: pd.Series) -> pd.Series:
    """Continuous inverse-greed exposure in [0, 1]: full in fear, shrinking into greed."""
    return ((100.0 - fng) / 50.0).clip(0.0, 1.0)


def _run_market(
    name: str,
    asset: str,
    close: pd.Series,
    fng: pd.Series,
    ppy: int,
) -> None:
    close = close.dropna()
    fng = fng.reindex(close.index).ffill()
    valid = fng.notna()
    close, fng = close[valid], fng[valid]
    bundle = {"close": close.to_frame(asset)}

    def _weights(sig: pd.Series) -> object:
        def fn(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
            return pd.DataFrame({asset: sig}).reindex(b["close"].index).fillna(0.0)

        return fn

    variants = {
        "derisk_greed": _derisk_greed(fng),
        "contrarian_tilt": _contrarian_tilt(fng),
        "buy_hold": pd.Series(1.0, index=close.index),
    }
    print(
        f"\n=== {name} [{asset}] {close.index[0].date()}->{close.index[-1].date()} "
        f"({len(close)}d, ppy={ppy}) ==="
    )
    results = {}
    for tag, sig in variants.items():
        res = run_experiment(
            _weights(sig),
            bundle,
            family=f"sentiment_{name}",
            lookback=1,
            holding=1,
            n_trials=2,  # two genuine contrarian rules; buy_hold is the benchmark
            periods_per_year=ppy,
            ledger_root=LEDGER,
            exp_id=f"e2e_sent_{name}_{tag}",
        )
        results[tag] = res
        bd = regime_breakdown(res.detail["oos_returns"])
        line = f"  {tag:16} {res.verdict:7} Sharpe {res.sharpe:+.2f}  MaxDD {res.detail['max_dd']:+.1%}"
        crisis = []
        for rg in ("gfc_2008", "covid_2020", "hike_2022"):
            if rg in bd.index and not np.isnan(bd.loc[rg, "total_return"]):
                crisis.append(f"{rg.split('_')[0]} {bd.loc[rg, 'total_return']:+.0%}")
        print(line + ("   [" + " ".join(crisis) + "]" if crisis else ""))

    # correlation of the overlay's return stream to plain buy-hold: a de-risk overlay
    # that just is buy-hold (corr ~1) with lower DD is the honest "win" shape.
    bh = results["buy_hold"].detail["oos_returns"]
    for tag in ("derisk_greed", "contrarian_tilt"):
        r = results[tag].detail["oos_returns"].reindex(bh.index)
        corr = float(pd.concat([r, bh], axis=1).dropna().corr().iloc[0, 1])
        print(f"    corr({tag}, buy_hold) = {corr:+.2f}")


def main() -> None:
    m = _macro()
    fng_eq = fear_greed_from_macro(m[["SPX", "VIX", "HYG", "LQD"]])
    fng_btc = _crypto_fng()

    print("Sentiment contrarian signal — cross-market gated test")
    print(
        f"derived equity F&G coverage: {fng_eq.dropna().index[0].date()}"
        f"->{fng_eq.dropna().index[-1].date()}"
    )
    print(f"crypto F&G coverage:         {fng_btc.index[0].date()}->{fng_btc.index[-1].date()}")

    _run_market("BTC", "BTC", m["BTC"], fng_btc, ppy=365)
    _run_market("SPX", "SPX", m["SPX"], fng_eq, ppy=252)
    _run_market("EEM", "EEM", m["EEM"], fng_eq, ppy=252)
    _run_market("EURUSD", "EURUSD", m["EURUSD"], fng_eq, ppy=252)

    print(
        "\n(Contrarian sentiment earns its keep only if it beats buy-hold risk-adjusted "
        "or cuts crisis drawdown without killing return. Verdict = gates.)"
    )


if __name__ == "__main__":
    main()

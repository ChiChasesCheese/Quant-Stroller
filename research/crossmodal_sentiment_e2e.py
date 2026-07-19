"""qs-byn — crossmodal sentiment/dividend e2e smoke on the real liquid US panel.

Consumes the newly-archived EODHD news-sentiment (t3) and dividend (t2) axes through the
new readers (`quant.data.raw.raw_sentiments/raw_dividends`) and DataProviders
(`SentimentProvider`/`DividendProvider`), assembles a bundle, and runs four honest AlphaDefs
(n_trials=4, no cherry-pick) through the REAL VectorEngine gate (`run_alpha` -> `run_experiment`).

Purpose is a *consumability* proof, not an alpha hunt: it shows the sentiment axis is wired
end-to-end (reader -> provider -> bundle -> compile_formula -> gate). REJECT is the expected,
honest outcome — the prior (docs/concepts/market-sentiment-factors.md) is that single-name
sentiment timing is a known REJECT; sentiment belongs in the cross-section as a weak diversifier.

Run (off-host reads QUANT_RAW_ROOT; on fornax it defaults to the data_lake):
    QUANT_RAW_ROOT=~/workspace/zc/data_lake PYTHONPATH=src python research/crossmodal_sentiment_e2e.py

2026-07-19 result (543 liquid names, 2016-2026, local pull): S1 sent-contrarian Sharpe 0.42,
S2 change-mom 0.27, S3 attention-gated -0.16, S4 div-yield -0.25 — all four REJECT.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from quant.alpha.providers import DividendProvider, SentimentProvider
from quant.alpha.spec import AlphaDef
from quant.data.raw import raw_ohlcv_panels, raw_root
from quant.experiment.alpha_queue import run_alpha

ROOT = str(raw_root())  # QUANT_RAW_ROOT, else fornax default
LEDGER = Path(os.environ.get("SMOKE_LEDGER", "research/ledger/crossmodal_sentiment_smoke"))
LEDGER.mkdir(parents=True, exist_ok=True)


def main() -> None:
    eod_dir = Path(ROOT) / "raw" / "eodhd" / "eod" / "US"
    codes = sorted(p.stem for p in eod_dir.glob("*.parquet"))
    if not codes:
        raise SystemExit(f"no US eod under {eod_dir} — set QUANT_RAW_ROOT to the archive root")
    px = raw_ohlcv_panels("US", codes, root=ROOT, start=datetime(2016, 1, 1, tzinfo=UTC))
    close = px["close"].dropna(how="all")
    dates = pd.DatetimeIndex(close.index)
    print(
        f"universe {len(codes)} | close {close.shape[0]}d x {close.shape[1]} names "
        f"{close.index.min().date()}->{close.index.max().date()}"
    )

    sent = SentimentProvider("us.stock", codes=codes, dates=dates, window=5, root=ROOT).panels(
        "us.stock"
    )
    divp = DividendProvider("us.stock", codes=codes, dates=dates, root=ROOT).panels("us.stock")
    bundle = {
        "close": close,
        "open_": px["open"],
        "high": px["high"],
        "low": px["low"],
        "volume": px["volume"],
        "sentiment_norm": sent["sentiment_norm"],
        "sentiment_count": sent["sentiment_count"],
        "div_ttm": divp["div_ttm"],
    }

    alphas = [
        AlphaDef(
            name="S1_sent_contrarian",
            formula="-sentiment_norm.rank(axis=1)",
            market="us.stock",
            data_requirements=("ohlcv", "sentiment"),
            horizon=5,
            long_short=True,
            frac=0.2,
            n_trials=4,
            family="sentiment_smoke",
        ),
        AlphaDef(
            name="S2_sent_change_mom",
            formula="(sentiment_norm - sentiment_norm.shift(5)).rank(axis=1)",
            market="us.stock",
            data_requirements=("ohlcv", "sentiment"),
            horizon=5,
            long_short=True,
            frac=0.2,
            n_trials=4,
            family="sentiment_smoke",
        ),
        AlphaDef(
            name="S3_attention_gated",
            formula="(np.sign(sentiment_norm) * (sentiment_count / "
            "sentiment_count.rolling(20).mean())).rank(axis=1)",
            market="us.stock",
            data_requirements=("ohlcv", "sentiment"),
            horizon=3,
            long_short=True,
            frac=0.2,
            n_trials=4,
            family="sentiment_smoke",
        ),
        AlphaDef(
            name="S4_div_yield_control",
            formula="(div_ttm / close).rank(axis=1)",
            market="us.stock",
            data_requirements=("ohlcv", "dividend"),
            horizon=21,
            long_short=True,
            frac=0.2,
            n_trials=4,
            family="sentiment_smoke",
        ),
    ]

    print("\n=== VectorEngine gate verdicts (honest n_trials=4) ===")
    for a in alphas:
        res = run_alpha(a, bundle=bundle, ledger_root=LEDGER)
        if res is None:
            print(f"  {a.name:22s}  SKIPPED")
            continue
        print(f"  {a.name:22s}  {res.verdict:8s}  sharpe={res.sharpe:+.3f}")


if __name__ == "__main__":
    main()

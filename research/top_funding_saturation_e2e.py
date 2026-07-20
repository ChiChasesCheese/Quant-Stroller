"""逃顶 crypto analog — funding leverage-saturation state through the overlay gate.

Cross-market leg of qs-tpx: in crypto, retail euphoria (signal #2) prints
directly as perp funding running persistently hot. State:
:func:`quant.alpha.top_states.funding_saturation_state` on the Binance-vision
funding archive (``scripts/funding_archive.py``, interval-regime aware). Book:
the same committed 12-1 momentum long-only top-quartile shape, on the local
DuckDB daily spot panel (19 liquid USDT pairs, 2020→). Costs: measured crypto
central scenario; 365d annualization via ``market="crypto.spot"``.

Same overlay net-gain gate, same naive baselines as the US runs — REJECT is an
acceptable, honest outcome. Coverage starts 2020: the graded sample holds the
2021 double top and the 2024/25 cycle; earlier cycles are out of sample.

    uv run python research/top_funding_saturation_e2e.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

import duckdb
from top_overlay_e2e import baseline_constructs, evaluate_top_state, report

from quant.alpha.top_states import funding_saturation_state
from quant.config import PROJECT_ROOT
from quant.data.funding import annualized_funding, load_funding

FUNDING_ROOT = PROJECT_ROOT / "data" / "funding"
DUCKDB_PATH = PROJECT_ROOT / "data" / "quant.duckdb"


def spot_close_panel(min_days: int = 400) -> pd.DataFrame:
    con = duckdb.connect(str(DUCKDB_PATH), read_only=True)
    bars = con.execute(
        "SELECT symbol, ts, close FROM bars WHERE timeframe = '1d' AND symbol LIKE 'crypto.spot.%'"
    ).df()
    con.close()
    bars["code"] = bars["symbol"].str.removeprefix("crypto.spot.").str.replace("/USDT", "USDT")
    panel = bars.pivot_table(index="ts", columns="code", values="close").sort_index()
    panel = panel.loc[:, panel.notna().sum() > min_days]
    # deliberate universe cut (crypto_funding_carry_e2e precedent): drop names with
    # any >80%/day move — meme blowoffs and listing artifacts the equity-calibrated
    # data_quality gate rightly refuses to grade.
    wild = panel.pct_change(fill_method=None).abs().max() > 0.8
    if wild.any():
        print(f"dropped (>80%/day at least once): {sorted(panel.columns[wild])}")
    panel = panel.loc[:, ~wild]
    panel.index = pd.DatetimeIndex(pd.to_datetime(panel.index.date), tz="UTC")
    return panel


def main() -> None:
    close = spot_close_panel()
    funding = load_funding(FUNDING_ROOT)
    ann = annualized_funding(funding)
    ann.index = pd.DatetimeIndex(ann.index, tz="UTC")
    shared = [c for c in close.columns if c in ann.columns]
    close, ann = close[shared], ann.reindex(close.index)[shared]
    print(
        f"spot panel {close.shape} ({close.index[0].date()} -> {close.index[-1].date()}); "
        f"funding cover {len(shared)} symbols\n"
    )
    state = funding_saturation_state(ann)
    hot = int((state > 0).sum())
    print(
        f"state>0 on {hot} of {len(state)} days ({hot / len(state):.0%}); max {state.max():.2f}\n"
    )
    results = evaluate_top_state(
        state,
        family="top_funding_saturation",
        close=close,
        n_trials=2,  # this run: derisk 0.5, derisk 1.0
        extra_constructs=baseline_constructs(close),
        market="crypto.spot",
        lookback=365,
    )
    report(results)
    print(
        "\n(Crypto leg of the 逃顶 family: the derisk rows must beat the base_* naive "
        "de-risk rows on the same gate; sample is 2020→ only, said honestly.)"
    )


if __name__ == "__main__":
    main()

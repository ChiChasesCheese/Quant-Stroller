"""guidance-PEAD 市场中性决定性测试 —— 0.5 的 Sharpe 是选股 alpha 还是净多头 beta?

全 session 唯一 lead(业绩预告惊喜 x 动量,long-only ~0.55/dsr 0.57@n7,BACKLOG 2026-07-07)
硬化后确认"真实但弱、单独过不了 DSR"。下一问是决定性的:long-only 的收益里多少是选股,多少
是 A股不能剥离的净多头 beta?残差反转就栽在这——long-only 0.31、市场中性化后塌到 0.11(是 beta)。

同法:把 PEAD V1 多头篮子用**合成等权指数空头**做美元中性对冲(`hedge_book`/`market_index_close`,
和 idiosyncratic_study(market_hedge=True) 一致的机制;hedge 在 cn.stock 无做空 construct 之后追加,
豁免 no-short gate)。对照 long-only vs hedged 的 Sharpe/dsr/上下半场:
  - 若 hedged 保住 ~0.5 → 真选股 alpha,值得上真 IF/IC 期货做可部署市场中性(下一步)。
  - 若 hedged 塌到 ~0 → 那 0.5 主要是 beta,PEAD 单独线诚实关闭。

fornax: CN_DATASET=~/dataset/cn_stock PYTHONPATH=src conda run -n zc python research/pead_hedged_probe.py
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

from quant.alpha.providers import OHLCVProvider
from quant.core.market_structure import MarketStructure
from quant.data.cn_ashare import cn_fin_forecast
from quant.experiment.harness import run_experiment
from quant.experiment.idiosyncratic import MARKET_HEDGE_COL, hedge_book, market_index_close
from quant.experiment.vault_gate import panel_signal

MARKET = "cn.stock"
WINDOW = 60
N_TRIALS = 2  # long vs hedged, 预注册决定性对照(PEAD 战役累计 N≈9,见 research-log)


def _events(root: str | None = None) -> pd.DataFrame:
    df = cn_fin_forecast(root)
    s = (
        pd.to_numeric(df["profit_ratio_min"], errors="coerce")
        + pd.to_numeric(df["profit_ratio_max"], errors="coerce")
    ) / 2.0
    return (
        pd.DataFrame({"pub": pd.to_datetime(df["pub_date"], utc=True), "code": df["code"], "s": s})
        .dropna(subset=["pub", "s"])
        .sort_values("pub")
        .reset_index(drop=True)
    )


def _event_panel(ev: pd.DataFrame, value: str) -> pd.DataFrame:
    wide = ev.dropna(subset=[value]).pivot_table(
        index="pub", columns="code", values=value, aggfunc="last"
    )
    end = wide.index.max() + pd.tseries.offsets.BDay(WINDOW)
    grid = pd.date_range(wide.index.min(), end, freq="B", tz="UTC")
    return wide.reindex(grid).ffill(limit=WINDOW).shift(1)


def _mom_rank(close: pd.DataFrame) -> pd.DataFrame:
    return (close.shift(1) / close.shift(21) - 1).rank(axis=1)


def _halves(oos: pd.Series, ppy: float = 243.0) -> tuple[float, float]:
    mid = len(oos) // 2
    out = []
    for part in (oos.iloc[:mid], oos.iloc[mid:]):
        sd = float(part.std())
        out.append(float(part.mean()) / sd * float(np.sqrt(ppy)) if sd > 0 else float("nan"))
    return out[0], out[1]


def _futures_hedge_price(close_index: pd.DatetimeIndex, code: str = "IF8888.CCFX") -> pd.Series:
    """Real index-futures main-continuous close as the hedge-leg price (embeds roll+basis/贴水).
    IF8888 = 沪深300 主力连续 from 2010-04; tracks the index within ~-0.3% (no roll blowups)."""
    fp = os.path.expanduser(f"~/dataset/cn_futures/continuous/{code}.parquet")
    s = pd.read_parquet(fp).set_index("date")["close"]
    s = s[s > 0]
    idx = pd.to_datetime(s.index)
    s.index = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
    return s.reindex(close_index).ffill().rename(MARKET_HEDGE_COL)


def _dsr(res) -> float:  # type: ignore[no-untyped-def]
    return next(
        (g.detail.get("prob", float("nan")) for g in res.gates if g.name == "deflated_sharpe"),
        float("nan"),
    )


def main() -> None:
    print("building bundle (hs300+zz500) + guidance events...", flush=True)
    bundle = OHLCVProvider(start="2010-01-01", cn_universe="hs300+zz500").panels(MARKET)
    close = bundle["close"]
    ev = _events()
    raw_p = _event_panel(ev, "s")
    mom = _mom_rank(close)
    factor = raw_p.rank(axis=1) + mom  # V1 raw_x_mom (the lead)
    sig = panel_signal(factor, long_short=False)

    base = MarketStructure.from_market(MARKET).as_construct()

    close_synth = close.copy()
    close_synth[MARKET_HEDGE_COL] = market_index_close(close.pct_change(fill_method=None))

    close_if = close.copy()
    close_if[MARKET_HEDGE_COL] = _futures_hedge_price(close.index, "IF8888.CCFX")

    def hedged_construct(w: pd.DataFrame, b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return hedge_book(base(w, b))

    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        cfgs = [
            ("long_only", {"close": close}, base, ()),
            ("synth_hedged", {"close": close_synth}, hedged_construct, (MARKET_HEDGE_COL,)),
            ("IF8888_hedged", {"close": close_if}, hedged_construct, (MARKET_HEDGE_COL,)),
        ]
        for name, bnd, construct, hedges in cfgs:
            res = run_experiment(
                sig,
                bnd,
                family=f"pead_hedge_{name}",
                lookback=21,
                holding=21,
                n_trials=N_TRIALS,
                ledger_root=Path(tmp),
                market=MARKET,
                construct=construct,
                hedge_cols=hedges,
                use_ledger_trials=False,
            )
            oos = res.detail["oos_returns"]
            h1, h2 = _halves(oos)
            rows.append(
                {
                    "book": name,
                    "sharpe": round(float(res.sharpe), 3),
                    "dsr_prob": round(_dsr(res), 3),
                    "max_dd": round(float(res.detail["max_dd"]), 3),
                    "half1": round(h1, 2),
                    "half2": round(h2, 2),
                    "verdict": res.verdict,
                }
            )
            print(f"  done: {name}", flush=True)

    tbl = pd.DataFrame(rows)
    print("\n=== guidance-PEAD 市场中性决定性测试(V1 raw_x_mom,@实测成本)===", flush=True)
    print(tbl.to_string(index=False), flush=True)
    lo = tbl[tbl.book == "long_only"]["sharpe"].iloc[0]
    hd = tbl[tbl.book == "synth_hedged"]["sharpe"].iloc[0]
    verdict = "ALPHA 存活" if hd >= 0.75 * lo and hd > 0.3 else "多为 BETA(hedged 塌陷)"
    print(f"\nread: long_only={lo} -> synth_hedged={hd} => {verdict}", flush=True)


if __name__ == "__main__":
    main()

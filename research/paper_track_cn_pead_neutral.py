"""guidance-PEAD 市场中性可部署判别 + PaperTrack — 0.556 是真选股还是净多头 beta?

全 session 最强 lead(业绩预告惊喜 x 动量,hs300+zz500 V1 raw_x_mom,月频,long-only
Sharpe~0.556/dsr 0.575@n7,MEMORY project_cn_ashare)的可部署卡点:A股禁个股做空,一个市场
中性 book 只能靠**股指期货空腿**(IF=沪深300 主力连续 IF8888,2010-04 起,覆盖全 PEAD 样本)
中和多头 book 的市场 beta。`hedge_cols=(...)` 让期指腿豁免个股禁空 enforce(它在另一个可做空的
市场);判别就一句话:对冲掉 beta 后 Sharpe/DSR 还剩多少。

预注册,诚实判决 —— **不调对冲比例、不挑窗口、不降成本**:
  · 多头 book = 已冻结的 V1 raw_x_mom(不再挑形态),cn 实测成本三档硬约束。
  · 对冲比例 = 美元中性(短一单位指数/单位 gross long),`hedge_book`;另报实测 beta 作对照
    (美元中性≈beta 中性吗),不扫 hedge ratio 挑 DSR。
  · 判别:裸多头 vs 期指对冲 vs 合成等权指数对冲,同一四闸(purged-CV/DSR/成本/A股结构)。
    对冲后保住大部分 = 真选股 alpha = 项目第一个可部署 CN 市场中性 lead;塌陷 = 主要是 beta。

Part 2:若对冲扛得住 —— 用 quant.papertrack 给这个市场中性 book 挂冻结跟踪:多头股腿走完整
LiveEngine 执行环(T+1/涨跌停/手数/live-NAV sizing + reconcile 拆执行机制漂移),期指空腿是单一
深流动性合约,作 beta overlay 叠在实现的股腿收益上 —— 输出市场中性 book 的第一个冻结 paper-track
数字。

数据均走数据层 accessor(guidance 事件 cn_fin_forecast、期指连续 cn_futures_continuous),不直接
开 vendor 文件(layer discipline)。fornax(A股/期指数据所在)独立部署目录跑,勿在主工作树 commit::

    scripts/fornax 'python research/paper_track_cn_pead_neutral.py'
"""

from __future__ import annotations

import json
import tempfile
from collections.abc import Mapping
from pathlib import Path

import pandas as pd

from quant.alpha.providers import OHLCVProvider
from quant.backtest.metrics import compute_metrics
from quant.core.market_structure import MarketStructure
from quant.data.cn_ashare import cn_fin_forecast
from quant.data.crossasset import cn_futures_continuous
from quant.execution.protections import default_live_protections
from quant.experiment.gates import deflated_sharpe_gate
from quant.experiment.harness import run_experiment
from quant.experiment.idiosyncratic import MARKET_HEDGE_COL, hedge_book, market_index_close
from quant.experiment.market_neutral import ann_sharpe, beta_decompose
from quant.experiment.vault_gate import panel_signal
from quant.papertrack import BookSpec, Schedule, run_track

MARKET = "cn.stock"
UNIVERSE = "hs300+zz500"
WINDOW = 60  # 业绩预告漂移窗口(交易日)
PPY = 243  # A股实测交易日/年
N_TRIALS = 9  # guidance PEAD 战役累计预注册 N(硬化探针 7 + 本轮多空对照 2),不装失忆
GROSS = 0.95
HEDGE = MARKET_HEDGE_COL
OUT = Path("research/paper_track") / "cn_pead_neutral"
IF_CODE = "IF8888.CCFX"  # 沪深300 主力连续,2010-04 起——覆盖全 PEAD 样本的期指空腿


# ---------------------------------------------------------------- 冻结的 V1 多头信号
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


def _event_panel(ev: pd.DataFrame) -> pd.DataFrame:
    """裸惊喜事件 -> (bday x code):pub 落值、ffill<=WINDOW、shift(1) 保次日可交易。"""
    wide = ev.pivot_table(index="pub", columns="code", values="s", aggfunc="last")
    end = wide.index.max() + pd.tseries.offsets.BDay(WINDOW)
    grid = pd.date_range(wide.index.min(), end, freq="B", tz="UTC")
    return wide.reindex(grid).ffill(limit=WINDOW).shift(1)


def _v1_factor(close: pd.DataFrame) -> pd.DataFrame:
    """V1 raw_x_mom = 裸惊喜 rank + 21d 动量 rank(冻结形态,不再调)。"""
    raw_p = _event_panel(_events())
    mom = (close.shift(1) / close.shift(21) - 1).rank(axis=1)
    return raw_p.reindex_like(close).rank(axis=1) + mom


def _if_price(index: pd.DatetimeIndex) -> pd.Series:
    """IF8888 主力连续 close(内含 roll + 基差/贴水)作期指空腿价格,经数据层 accessor 读取。"""
    s = cn_futures_continuous(IF_CODE)
    return s.reindex(index).ffill().rename(HEDGE)


def _hedged_signal(long_sig, hedge_col: str):  # type: ignore[no-untyped-def]
    """把 long-only 股腿包成美元中性对冲 book:追加 hedge_col = -多头总权重(预注册,不扫比例)。"""

    def sig(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        w = long_sig(bundle).copy()
        stock = [c for c in w.columns if c != hedge_col]
        return hedge_book(w[stock]).reindex(columns=w.columns).fillna(0.0)

    return sig


def _dsr(res) -> float:  # type: ignore[no-untyped-def]
    return next(
        (g.detail.get("prob", float("nan")) for g in res.gates if g.name == "deflated_sharpe"),
        float("nan"),
    )


def _halves(oos: pd.Series) -> tuple[float, float]:
    mid = len(oos) // 2
    return ann_sharpe(oos.iloc[:mid], PPY), ann_sharpe(oos.iloc[mid:], PPY)


# --------------------------------------------------------------------- Part 1 判别
def discriminant() -> dict:
    print(f"building bundle (ohlcv {UNIVERSE}) + guidance events...", flush=True)
    bundle = OHLCVProvider(start="2010-01-01", cn_universe=UNIVERSE).panels(MARKET)
    close = bundle["close"]
    factor = _v1_factor(close)
    long_sig = panel_signal(factor, long_short=False, frac=0.2)
    print(
        f"close {close.shape}  {close.index.min().date()} -> {close.index.max().date()}", flush=True
    )

    close_if = close.copy()
    close_if[HEDGE] = _if_price(close.index)
    close_synth = close.copy()
    close_synth[HEDGE] = market_index_close(close.pct_change(fill_method=None))

    hedged_sig = _hedged_signal(long_sig, HEDGE)
    cfgs = [
        ("long_only", long_sig, {"close": close}, ()),
        ("IF8888_hedged", hedged_sig, {"close": close_if}, (HEDGE,)),
        ("synth_hedged", hedged_sig, {"close": close_synth}, (HEDGE,)),
    ]

    rows, streams = [], {}
    with tempfile.TemporaryDirectory() as tmp:
        for name, sig, bnd, hedges in cfgs:
            res = run_experiment(
                sig,
                bnd,
                family=f"cn_pead_neutral_{name}",
                lookback=21,
                holding=21,
                n_trials=N_TRIALS,
                ledger_root=Path(tmp),
                market=MARKET,
                hedge_cols=hedges,
                periods_per_year=PPY,
                use_ledger_trials=False,
            )
            oos = res.detail["oos_returns"]
            streams[name] = oos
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
            print(f"  done: {name}  sharpe={res.sharpe:.3f}", flush=True)

    # beta 分解:裸多头收益回归到市场(IF 与合成等权指数)—— beta / alpha / R2 / 剥离后 Sharpe
    lo = streams["long_only"]
    if_ret = _if_price(close.index).pct_change(fill_method=None)
    mkt_ret = market_index_close(close.pct_change(fill_method=None)).pct_change(fill_method=None)
    beta_if = beta_decompose(lo, if_ret, PPY)
    beta_synth = beta_decompose(lo, mkt_ret, PPY)
    corr_if = float(lo.corr(streams["IF8888_hedged"]))
    corr_synth = float(lo.corr(streams["synth_hedged"]))

    tbl = pd.DataFrame(rows)
    print("\n=== guidance-PEAD 市场中性判别(V1 raw_x_mom,@cn 实测成本,n=9)===", flush=True)
    print(tbl.to_string(index=False), flush=True)
    print(
        f"\nbeta(long_only ~ IF8888)  = {beta_if['beta']:+.3f}  R2={beta_if['r2']:.2f}  "
        f"alpha_ann={beta_if['alpha_ann']:+.2%}  resid_sharpe(beta-stripped)={beta_if['resid_sharpe']:.3f}",
        flush=True,
    )
    print(
        f"beta(long_only ~ synth) = {beta_synth['beta']:+.3f}  R2={beta_synth['r2']:.2f}  "
        f"resid_sharpe={beta_synth['resid_sharpe']:.3f}",
        flush=True,
    )
    print(
        f"corr(long_only, IF_hedged)={corr_if:+.3f}  corr(long_only, synth_hedged)={corr_synth:+.3f}",
        flush=True,
    )

    lo_s = tbl[tbl.book == "long_only"]["sharpe"].iloc[0]
    if_s = tbl[tbl.book == "IF8888_hedged"]["sharpe"].iloc[0]
    keep = if_s / lo_s if lo_s else float("nan")
    verdict = (
        "真选股 ALPHA(可部署市场中性)"
        if if_s >= 0.6 * lo_s and if_s > 0.3
        else "多为净多 BETA(对冲后塌陷)"
    )
    print(
        f"\nread: long_only={lo_s} -> IF_hedged={if_s}  保住 {keep:.0%}  => {verdict}", flush=True
    )
    return {
        "table": rows,
        "beta_if": beta_if,
        "beta_synth": beta_synth,
        "corr_if": corr_if,
        "corr_synth": corr_synth,
        "keep_frac": keep,
        "verdict": verdict,
    }


# ------------------------------------------------------- Part 2 市场中性 PaperTrack
def paper_track() -> dict:
    """多头股腿走 LiveEngine 冻结执行环,期指空腿作 beta overlay —— 市场中性 book 首个冻结数字。"""
    bundle = OHLCVProvider(start="2010-01-01", cn_universe=UNIVERSE).panels(MARKET)
    close = bundle["close"]
    factor = _v1_factor(close)
    w = panel_signal(factor, long_short=False, frac=0.2)({"close": close}) * GROSS
    ms = MarketStructure.from_market(MARKET)
    w = ms.enforce(w, close)  # T+1/涨跌停/禁空(已 long-only,禁空 no-op)因果生效
    start = w.abs().sum(axis=1).gt(0).idxmax()
    w, close = w.loc[start:], close.loc[start:]
    close.index = pd.DatetimeIndex(close.index).tz_localize(None)
    w.index = pd.DatetimeIndex(w.index).tz_localize(None)

    def follow_panel(
        panel: Mapping[str, pd.DataFrame], asof: pd.Timestamp, field: str
    ) -> dict[str, float] | None:
        row = w.loc[asof]
        return {c: float(v) for c, v in row.items() if v > 0}

    spec = BookSpec(
        name="cn_pead_neutral",
        market=MARKET,
        universe=tuple(w.columns),
        target_weights=follow_panel,
        schedule=Schedule.daily(),
        initial_cash=400_000.0,  # propshop AUM < $0.5M
        max_position_pct=0.05,
        max_gross_exposure=1.0,
        min_trade_notional=300.0,
        cost_scenario="central",  # cn 实测中位成本(印花税/点差/佣金全额)
    )
    print(f"\npaper-track panel {close.shape[1]} names x {close.shape[0]} days", flush=True)
    # qs-jl1: production entrypoint (no separate flow wrapper) — same protection
    # default daily_flow's book path now injects.
    res = run_track(
        spec, panel={"close": close}, out_root=OUT.parent, manager=default_live_protections()
    )
    live = res.live_returns.droplevel("mark")  # 多头股腿实现日收益(执行环后)
    live = live.groupby(live.index).last()

    # 期指空腿 overlay:美元中性——短 IF 名义 = 当日多头 gross;实现股腿收益 - gross*IF收益
    if_ret = _if_price(pd.DatetimeIndex(close.index).tz_localize("UTC")).pct_change(
        fill_method=None
    )
    if_ret.index = pd.DatetimeIndex(if_ret.index).tz_localize(None)
    gross = w.sum(axis=1).reindex(live.index).fillna(GROSS)
    hedged = (live - gross * if_ret.reindex(live.index).fillna(0.0)).dropna()

    eq = (1 + hedged).cumprod()
    m = compute_metrics(eq, periods_per_year=PPY)
    dsr = deflated_sharpe_gate(hedged, N_TRIALS, periods_per_year=PPY)
    lm = res.metrics
    rc = res.reconcile

    print(
        "\n=== 市场中性 PaperTrack(多头股腿 LiveEngine 执行环 + IF8888 beta overlay)===", flush=True
    )
    print(
        f"  多头股腿(裸,执行环): Sharpe {lm.sharpe:.2f}  CAGR {lm.cagr:+.2%}  MaxDD {lm.max_drawdown:.2%}",
        flush=True,
    )
    print(
        f"  执行机制 reconcile(vs 向量同成本): corr {rc.correlation:+.3f}  "
        f"tracking-err {rc.tracking_error:.2%}/yr  mean-drift {rc.mean_drift:+.2%}/yr  Sharpe decay {rc.sharpe_decay:+.2f}",
        flush=True,
    )
    print(
        f"  ★市场中性(IF 对冲后)冻结数字: Sharpe {m.sharpe:.3f}  CAGR {m.cagr:+.2%}  "
        f"MaxDD {m.max_drawdown:.2%}  DSR {dsr.detail.get('prob', float('nan')):.3f}  final ${eq.iloc[-1]:,.0f}",
        flush=True,
    )
    OUT.mkdir(parents=True, exist_ok=True)
    hedged_out = {
        "market_neutral_sharpe": round(float(m.sharpe), 3),
        "market_neutral_cagr": round(float(m.cagr), 4),
        "market_neutral_maxdd": round(float(m.max_drawdown), 4),
        "market_neutral_dsr": round(float(dsr.detail.get("prob", float("nan"))), 3),
        "long_leg_sharpe": round(float(lm.sharpe), 3),
        "exec_reconcile_corr": round(float(rc.correlation), 3),
        "exec_mean_drift": round(float(rc.mean_drift), 4),
        "n_days": len(hedged),
        "first": str(hedged.index.min().date()),
        "last": str(hedged.index.max().date()),
    }
    eq.to_frame("equity").to_csv(OUT / "market_neutral_equity.csv")
    return hedged_out


def main() -> None:
    disc = discriminant()
    track = paper_track()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "results.json").write_text(
        json.dumps({"discriminant": disc, "paper_track": track}, indent=2)
    )
    print(f"\nwrote {OUT / 'results.json'}", flush=True)


if __name__ == "__main__":
    main()

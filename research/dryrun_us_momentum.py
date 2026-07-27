"""dry-run:美股横截面动量 sleeve,走完整 papertrack 链(qs-lve.13 / dryrun 阶段)。

真数据(`.baseline_cache` 的 survivorship-free 日线),真撮合(`LiveEngine` + `PaperBroker`),
真成本(`BookSpec.slippage_bps`),真对账(`reconcile`)与**真归因**(`TrackResult.drift`)。

**这不是 alpha 主张。** 12-1 动量是教科书基线,这里的作用是让整条 dry-run 链在真数据上跑一遍
并交出可读的归因。判决由闸门给,不由本脚本给。

**2026-07-27 首跑(20 名 · 2022-07 → 2026-07 · 1003 bars),三档交叉验证自洽:**

============  =======  =======  ==========  ===========  ==========
slippage      Sharpe   CAGR     gap(ann)    trading 桶   residual
============  =======  =======  ==========  ===========  ==========
0 bps         +0.471   +6.09%   +0.00841    0            +0.00841
5 bps         +0.453   +5.81%   +0.00570    -0.00295     +0.00865
15 bps        +0.416   +5.23%   +0.00021    -0.00875     +0.00896
============  =======  =======  ==========  ===========  ==========

最强的一条验证是最后一列:**residual 对滑点几乎不变**。滑点是纯成本,不该进 residual ——
它稳定在 +0.0086 说明归因确实把成本与非成本分开了。`trading` 桶 5→15bps 恰好 2.97 倍(线性),
Sharpe / CAGR / gap 全部随成本单调下降。

那个稳定的 +0.86%/年 residual 是**整手取整 vs 向量化连续权重**的差异,不是 alpha —— 正是
residual 桶该装的东西。三档 ``delay_is_measured=False``:broker 没盖 arrival,延迟未测,
所以 residual 是上界(见 FillTCA arrival 哨兵票)。

**数据注意**:`.baseline_cache` 里 ``close`` 是**复权后**的而 ``open/high/low`` **未复权**
(CMCSA 2004-01-02:open 32.91 / close 6.81)。混用会算出荒谬的日内收益。本脚本只用 close。
"""

from __future__ import annotations

import sys
from collections.abc import Mapping
from pathlib import Path

import pandas as pd

from quant.papertrack import BookSpec, Schedule, run_track

CACHE = Path(__file__).resolve().parents[1] / ".baseline_cache" / "us" / "stock"
LOOKBACK, SKIP, N_LONG = 252, 21, 5
#: 规模刻意小:本脚本证的是**链路**在真数据上闭合,不是覆盖度。
#: 引擎每个 bar 都 tick,成本 O(bars x names),扩规模前先看 qs-vjlk/qs-u201 的并行结论。
N_NAMES, N_YEARS = 20, 4


def _load(codes: list[str]) -> pd.DataFrame:
    cols = {}
    for c in codes:
        f = CACHE / c / "1d" / "bars.csv"
        if not f.exists():
            continue
        df = pd.read_csv(f, parse_dates=["ts"])
        cols[c] = df.set_index("ts")["close"]
    out = pd.DataFrame(cols).sort_index()
    return out.loc[out.notna().sum(axis=1) >= max(5, len(cols) // 2)]


def _momentum(panel: Mapping[str, pd.DataFrame], asof: pd.Timestamp, field: str):
    close = panel[field].loc[:asof]
    if len(close) < LOOKBACK + SKIP:
        return None  # warm-up: keep current targets
    mom = close.iloc[-SKIP] / close.iloc[-(LOOKBACK + SKIP)] - 1
    mom = mom.dropna()
    if len(mom) < N_LONG:
        return None
    win = mom.nlargest(N_LONG).index
    return {c: (1.0 / N_LONG if c in win else 0.0) for c in close.columns}


def main() -> int:
    codes = sorted(p.name for p in CACHE.iterdir() if (p / "1d" / "bars.csv").exists())[:N_NAMES]
    close = _load(codes)
    if not close.empty:
        close = close.loc[close.index >= close.index[-1] - pd.DateOffset(years=N_YEARS)]
    if close.empty:
        print("no baseline data", file=sys.stderr)
        return 1
    universe = tuple(close.columns)
    print(
        f"universe {len(universe)} 名 · {close.index[0].date()} -> {close.index[-1].date()} "
        f"· {len(close)} bars"
    )

    for slip in (0.0, 5.0, 15.0):
        spec = BookSpec(
            name=f"dryrun_us_mom_{int(slip)}bps",
            market="us.stock",
            universe=universe,
            target_weights=_momentum,
            schedule=Schedule.monthly(),
            initial_cash=500_000.0,
            max_position_pct=0.20,
            max_gross_exposure=1.0,
            slippage_bps=slip,
            min_trade_notional=100.0,
            expected_fee_bps=0.0,
        )
        r = run_track(spec, panel={"close": close}, out_root=None)
        d = r.drift
        print(f"\n=== slippage {slip:.0f} bps ===")
        print(
            f"  Sharpe {r.metrics.sharpe:+.3f}  CAGR {r.metrics.cagr:+.2%}  "
            f"MaxDD {r.metrics.max_drawdown:.2%}"
        )
        print(
            f"  gap (live-paper, ann) {r.reconcile.mean_drift:+.5f}  "
            f"tracking-err {r.reconcile.tracking_error:.5f}"
        )
        if d:
            print(
                f"  归因 delay={d.delay:+.5f} trading={d.trading:+.5f} "
                f"unfilled={d.unfilled:+.5f} residual={d.residual:+.5f}  → {d.dominant_cause}"
            )
            print(f"  fills={d.n_fills}  delay_measured={d.delay_is_measured}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Streamlit research console — every major capability of the framework on one page.

Tabs: 行情与回测(DuckDB + NautilusEngine)· 因子风险实验室(F1/F3/F4/F5)· 信号集成与优化器
(F2 + constrained optimizer)· 研究记分板(experiment ledger)· 宏观(committed macro layer)·
研究结论(the honest record). All research tabs run OFFLINE on the local bars-baseline
cache (provision once via quant.data.provision); every number comes from the tested pure
layer :mod:`quant.reports`.

Run:
  uv run streamlit run src/quant/app/dashboard.py
"""

from __future__ import annotations

from typing import Any

import pandas as pd
import streamlit as st

st.set_page_config(page_title="quant", layout="wide")
st.title("Quant 研究面板")


@st.cache_data(show_spinner="加载基线缓存(.baseline_cache/,零网络)…")
def _baseline() -> dict[str, pd.DataFrame]:
    from quant.data.baseline import load_us_stock_panels

    return load_us_stock_panels()


@st.cache_data(show_spinner="因子风险实验室:拟合风险模型 + 中性化 + 归因 …")
def _factor(fit: str, lookback: int) -> dict[str, Any]:
    from quant.reports import factor_lab

    p = _baseline()
    return factor_lab(p["close"], volume=p["volume"], fit=fit, lookback=lookback)


@st.cache_data(show_spinner="信号集成:因果 min-variance 合成 + 约束优化 …")
def _ensemble(lookback: int, window: int) -> dict[str, Any]:
    from quant.reports import ensemble_lab

    p = _baseline()
    return ensemble_lab(p["close"], volume=p["volume"], lookback=lookback, window=window)


(
    tab_market,
    tab_factor,
    tab_ensemble,
    tab_scoreboard,
    tab_macro,
    tab_findings,
    tab_changelog,
) = st.tabs(
    [
        "行情与回测",
        "因子风险实验室 (F1/F3/F4/F5)",
        "信号集成与优化器 (F2)",
        "研究记分板",
        "宏观层",
        "研究结论(诚实记录)",
        "更新日志",
    ]
)

# ---------------------------------------------------------------- 行情与回测
with tab_market:
    from pathlib import Path as _Path

    from quant.core.symbols import Symbol
    from quant.data.storage.csv_store import CsvBarStore
    from quant.data.storage.duckdb_store import DuckDBStore

    store = DuckDBStore()
    symbols = store.symbols()
    use_duckdb = bool(symbols)
    if not use_duckdb:
        # no DuckDB yet: fall back to the provisioned daily baseline cache.
        _cstore = CsvBarStore()
        _stock_dir = _Path(_cstore.root) / "us" / "stock"
        if _stock_dir.is_dir():
            symbols = [f"us.stock.{p.name}" for p in sorted(_stock_dir.iterdir()) if p.is_dir()]

    if not symbols:
        st.info(
            "本地 DuckDB 和基线缓存都没有数据。先配 EODHD_API_KEY 供给基线缓存"
            "(quant.data.provision),或跑 "
            "`uv run quant ingest -s us.stock.AAPL --start 2023-01-01`。"
        )
    else:
        if not use_duckdb:
            st.caption(
                "数据源:基线缓存(`.baseline_cache/`,美股日线 2004→,EODHD 供给)。"
                "本地 ingest 到 DuckDB 后会优先显示 DuckDB。"
            )
        c1, c2, c3 = st.columns(3)
        with c1:
            sym_str = st.selectbox("Symbol", symbols)
        with c2:
            fast = st.slider("SMA fast", 5, 60, 20)
        with c3:
            slow = st.slider("SMA slow", 10, 200, 50)

        sym = Symbol.parse(sym_str)
        _src = store if use_duckdb else CsvBarStore()
        bars = _src.read_bars(sym, "1d").sort_values("ts").reset_index(drop=True)
        bars["ts"] = pd.to_datetime(bars["ts"], utc=True)
        st.caption(f"{len(bars)} bars  {bars['ts'].min().date()} → {bars['ts'].max().date()}")

        try:
            import plotly.graph_objects as go
        except ModuleNotFoundError:
            # stale cloud env without plotly must degrade to a line chart, not kill the app.
            st.line_chart(bars.set_index("ts")["close"].rename(sym_str), height=420)
            st.caption("plotly 未安装 —— K 线图降级为收盘价折线(重建部署环境后恢复)。")
        else:
            fig = go.Figure(
                go.Candlestick(
                    x=bars["ts"],
                    open=bars["open"],
                    high=bars["high"],
                    low=bars["low"],
                    close=bars["close"],
                    name=sym_str,
                )
            )
            fig.update_layout(
                height=420, xaxis_rangeslider_visible=False, margin=dict(l=0, r=0, t=10, b=0)
            )
            st.plotly_chart(fig, width="stretch")

        if fast >= slow:
            st.error("fast 必须 < slow")
        elif st.button("跑 SMA 交叉回测"):
            ppy = 365 if sym.market == "crypto" else 252
            try:
                from quant.backtest.nautilus_engine import NautilusEngine
                from quant.strategy.sma_crossover import SmaCrossover

                res = NautilusEngine(starting_balance=100_000).run(
                    bars, SmaCrossover(fast=fast, slow=slow), symbol=sym_str, periods_per_year=ppy
                )
                st.caption("引擎:NautilusEngine(执行现实口径:真实撮合/滑点/佣金)")
                summary = {
                    "Total return": f"{res.total_return:.2%}",
                    "CAGR": f"{res.cagr:.2%}",
                    "Sharpe": f"{res.sharpe:.2f}",
                    "Sortino": f"{res.sortino:.2f}",
                    "Max DD": f"{res.max_drawdown:.2%}",
                }
                equity = res.equity
            except ModuleNotFoundError:
                # cloud installs only [app]; degrade to the vectorized research-grade backtest.
                from typing import cast

                from quant.reports import sma_backtest

                bt = sma_backtest(bars, fast=fast, slow=slow, periods_per_year=ppy)
                s = cast("dict[str, float]", bt["summary"])
                st.caption(
                    "引擎:向量化研究口径(次日收盘成交、零成本近似)。执行现实口径需本地 "
                    "`uv sync --extra nautilus` 后用 NautilusEngine / `quant backtest`。"
                )
                summary = {
                    "Total return": f"{s['total_return']:.2%}",
                    "CAGR": f"{s.get('cagr', float('nan')):.2%}",
                    "Sharpe": f"{s['sharpe']:.2f}",
                    "Sortino": f"{s.get('sortino', float('nan')):.2f}",
                    "Max DD": f"{s['max_drawdown']:.2%}",
                }
                equity = cast("pd.Series", bt["equity"])
            cols = st.columns(5)
            for col, (k, v) in zip(cols, summary.items(), strict=True):
                col.metric(k, v)
            if len(equity):
                st.line_chart(equity, height=260)

    st.divider()
    st.markdown(
        "**数据健康(L1→L2 质量审计)**:对基线缓存逐 symbol 跑完整"
        " `audit_bars` + schema/scale 漂移检查(MO spinoff 类污染就是这类审计逮到的)。"
    )
    if st.button("跑数据健康审计(基线缓存,零网络)"):

        @st.cache_data(show_spinner="逐 symbol 审计基线缓存 …")
        def _health() -> pd.DataFrame:
            from quant.reports import data_health_table

            return data_health_table()

        try:
            health = _health()
            n_ok = int((health["verdict"] == "ok").sum()) if "verdict" in health.columns else 0
            st.caption(f"{len(health)} symbols · {n_ok} ok")
            st.dataframe(health, width="stretch")
        except Exception as exc:  # a dashboard tab must not kill the app
            st.warning(f"数据健康审计失败:{exc}")

# ---------------------------------------------------------- 因子风险实验室
with tab_factor:
    st.markdown(
        "**F1 风险模型 → 中性化 → F3 归因 → F4 容量/衰减 → F5 瞬态因子**,跑在"
        " us.stock 基线缓存上(零网络)。CLI 等价:`uv run quant factor-report`。"
    )
    c1, c2 = st.columns(2)
    with c1:
        fit = st.radio("风险模型拟合", ["ols", "gls"], horizontal=True)
    with c2:
        lb = st.select_slider("动量 lookback(bars)", [63, 126, 252], value=252)

    lab = _factor(str(fit), int(lb))
    st.caption(
        f"universe {lab['n_names']} names, {lab['start'].date()} → {lab['end'].date()}  ·"
        f" 因子:{', '.join(lab['factor_names'])}"
    )

    dep = lab["deployability"]
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("因子 PnL 占比", f"{lab['summary']['factor_share']:.1%}", help="越低越纯选股")
    m2.metric("年化单边换手", f"{dep['annual_turnover']:.1f}x")
    if "capacity_usd" in dep:
        m3.metric("容量 @10% ADV", f"${dep['capacity_usd'] / 1e6:,.0f}M")
    m4.metric("衰减闸", lab["decay_gate"].upper())

    st.subheader("累计 PnL 归因:total = factor + specific(按构造精确)")
    st.line_chart(lab["attribution_cum"])

    c1, c2 = st.columns(2)
    with c1:
        st.subheader("每因子累计 PnL")
        st.line_chart(lab["by_factor"])
    with c2:
        st.subheader("因子协方差 F")
        st.dataframe(lab["factor_cov"].map(lambda v: f"{v:.2e}"))

    tf = lab["transient"]
    if tf is None:
        st.info("F5 瞬态因子:未 admit(残差里没有 OOS 站得住的共同驱动)。")
    else:
        st.success(
            f"F5 瞬态因子 '{tf['name']}':样本外解释 {tf['oos_explained']:.1%}"
            f" vs 随机基准 {tf['baseline']:.1%} —— 残差里仍有一个真实共同驱动。"
        )

# ------------------------------------------------------ 信号集成与优化器
with tab_ensemble:
    st.markdown(
        "**F2:多个弱信号按收益流协方差(Ledoit-Wolf 收缩)去相关合成一个 book;**"
        "再用 F1 约束优化器给出因子/美元中性的目标持仓。合成权重因果(t 日只用 t 之前)。"
    )
    c1, c2 = st.columns(2)
    with c1:
        lb2 = st.select_slider("动量 lookback", [63, 126, 252], value=252, key="ens_lb")
    with c2:
        win = st.select_slider("合成协方差窗口", [126, 252, 504], value=252)

    ens = _ensemble(int(lb2), int(win))

    st.subheader("累计净值:单信号 vs 集成 combo")
    st.line_chart(ens["equity"])

    c1, c2 = st.columns(2)
    with c1:
        st.subheader("跨信号合成权重(因果)")
        st.area_chart(ens["blend_weights"])
    with c2:
        st.subheader("优化器目标持仓(最新一天,±5% 上限)")
        tw = ens["target_weights"]
        top = tw.reindex(tw.abs().sort_values(ascending=False).head(15).index)
        st.bar_chart(top)
        st.caption(f"Σw = {tw.sum():+.4f}(美元中性)· gross = {tw.abs().sum():.2f}")

# ------------------------------------------------------------ 研究记分板
with tab_scoreboard:
    st.markdown("**experiment ledger 的诚实记录**:每个家族最好的 Sharpe、被哪道闸拦下。")
    ledger_root = st.text_input("Ledger 目录", "research/ledger")
    try:
        from pathlib import Path

        from quant.experiment.ledger import load_ledger, scoreboard

        # Display seam (qs-e1nu.23) — see quant.experiment.ledger.load_ledger.
        df = load_ledger(Path(ledger_root), tolerate_unreadable=True)
        if df.empty:
            st.info(f"{ledger_root} 下没有实验记录。")
        else:
            sb = scoreboard(df)
            st.dataframe(sb, width="stretch")
            n_pass = int((sb["verdict"] == "PASS").sum())
            st.caption(
                f"{int(sb['n_runs'].sum())} runs / {len(sb)} families →"
                f" {n_pass} 全闸通过({n_pass / len(sb):.0%})——多重检验的现实。"
            )
            with st.expander("分阶段报告(alpha 流水线:覆盖 → 判决 → 可部署 lead,按市场分组)"):
                from quant.experiment.report import staged_alpha_report

                st.markdown(staged_alpha_report(df))
    except Exception as exc:  # a dashboard tab must not kill the app
        st.warning(f"读取 ledger 失败:{exc}")

    st.divider()
    st.markdown(
        "### qlib 挖矿 vault(committed showcase)\n"
        "`qlib_lab` 表达式扫描的幸存者 + 过闸后的策略级表现,源数据在 git"
        "(`research/vault/`,`research/qlib_vault_showcase.py` 可复现)。"
        "**2026-07-04 首轮结论:vol 家族(20/60/120 全窗口存活)是真信号,L/S 净 Sharpe"
        " 0.71-0.82,但 P(real|31 trials) 最高 0.74 < 0.95 —— 74 只的宽度不够,"
        "诚实 REJECT;同样的 IC 上 fornax 千名面板是设计好的下一步(IR = IC x sqrt(Breadth))。**"
    )
    try:
        from pathlib import Path

        from quant.reports import vault_equity_curves, vault_factor_table, vault_strategy_table

        vault_root = Path("research/vault")
        factors_df = vault_factor_table(vault_root)
        if factors_df.empty:
            st.info("research/vault 为空——先跑 qlib_lab 扫描 + research/qlib_vault_showcase.py。")
        else:
            st.markdown("**因子层**(挖矿 eval 窗口的日频横截面 rank IC):")
            st.dataframe(factors_df, width="stretch")
            st.markdown("**策略层**(月度分位 book,purged/embargo OOS、net of cost):")
            st.dataframe(vault_strategy_table(vault_root), width="stretch")
            curves = vault_equity_curves(vault_root)
            if not curves.empty:
                picked_curves = st.multiselect(
                    "OOS 净值曲线", list(curves.columns), default=list(curves.columns[:3])
                )
                if picked_curves:
                    st.line_chart(curves[picked_curves])
    except Exception as exc:  # a dashboard tab must not kill the app
        st.warning(f"读取 vault 失败:{exc}")

# ------------------------------------------------------------------ 宏观层
with tab_macro:
    st.markdown(
        "**committed 宏观层**(`market_data/macro/`,2004→):收益率曲线 / VIX / DXY / 信用 /"
        " 跨市场参照。**关键结论:宏观状态是跨市场的波动率定律,用于仓位 sizing,"
        "不是牛熊择时信号**(`research/macro_indicators.md`)。"
    )
    try:
        from quant.data.macro.store import MacroStore

        mstore = MacroStore(root="market_data/macro")
        choices = ["VIX", "UST10Y", "UST3M", "DXY", "HYG", "LQD", "SPX"]
        picked = st.multiselect("序列", choices, default=["VIX", "UST10Y", "UST3M"])
        if picked:
            long = mstore.read(list(picked))
            panel = (
                long.pivot(index="date", columns="series_id", values="value").sort_index()
                if not long.empty
                else pd.DataFrame(columns=picked)
            )
            st.line_chart(panel)
            if {"UST10Y", "UST3M"} <= set(panel.columns):
                st.subheader("期限利差 10Y - 3M(倒挂 = 衰退前瞻)")
                st.line_chart((panel["UST10Y"] - panel["UST3M"]).rename("term_spread"))
    except Exception as exc:  # a dashboard tab must not kill the app
        st.warning(f"读取宏观层失败:{exc}")

# ------------------------------------------------------------ 研究结论
with tab_findings:
    st.markdown("### 诚实研究记录(全部穿过双闸;数字是 purged/embargo OOS、net of cost)")
    findings = pd.DataFrame(
        [
            (
                "跨截面动量 L/S",
                "US/A股/crypto 全被套利掉",
                "REJECT(DSR)",
                "US 0.04 / CN-LS 0.52 但不可做空 / crypto 0.21",
            ),
            (
                "剥头皮的核心差异",
                "活不活全看站在价差哪一边",
                "已量化",
                "同一信号 maker +0.30 → taker -0.39;盈亏平衡 1.30bps",
            ),
            (
                "TSMOM + vol-target",
                "唯一稳健的是 sizing 而非选股",
                "可用",
                "crypto maxDD -55% → -20%",
            ),
            (
                "A股 zz1000 微盘月频 sleeve",
                "两闸 confirmed",
                "CONFIRMED",
                "超额 1.39 @10bps;中大盘 2017 后死",
            ),
            (
                "宏观状态",
                "跨市场波动率定律,非收益择时",
                "用于 sizing",
                "VRP>0 是唯一能用的降险 overlay",
            ),
            ("因子中性化 (F1)", "把因子赌注精确抠掉", "机器已验证", "中性化后 factor share ≈ 0%"),
            ("瞬态因子 (F5)", "大盘残差里仍有共同驱动", "已探测", "OOS 解释 46% vs 基准 1.1%"),
            ("日内 per-minute", "样本饥饿 + 成本墙", "REJECT", "别做 per-minute;1m 数据栈已就绪"),
        ],
        columns=["方向", "结论", "状态", "关键数字"],
    )
    st.dataframe(findings, width="stretch", hide_index=True)
    st.markdown(
        "延伸阅读:文档站 **深入理解 quant > 因子、风险,与只押特异赌注**、"
        "**架构剖析 > Citadel 风险层接缝**;端到端:`research/citadel_pipeline_demo.py`、"
        "`research/maker_taker_costwall.py`;CLI:`quant factor-report` / `quant scoreboard`。"
    )

# ------------------------------------------------------------------ 更新日志
with tab_changelog:
    from pathlib import Path as _CPath

    _changelog = _CPath("docs/changelog.md")
    if _changelog.is_file():
        st.caption(
            "同步自 committed `docs/changelog.md`(能力与基础设施演进的单一事实来源);"
            "带内链的完整版见文档站 changelog 页。"
        )
        st.markdown(_changelog.read_text(encoding="utf-8"))
    else:
        st.info("docs/changelog.md 不在此部署里——见文档站 changelog 页。")

# SCOUT_INBOX — fresh alpha candidates (scout pass 2026-06-23)

This file is the **scout → execution handoff**. The 12h execution routine cold-starts and
picks the top untaken item; this inbox exists so it stops re-deriving the same three ideas.

## Why this pass exists

The last ~50 PR rounds collapsed onto three buckets:

- ~30 × pairs / cointegration
- ~16 × time-series momentum (TSMOM)
- ~11 × turn-of-month / calendar seasonality

Plus the 12 strategies already on `main` are **almost all procyclical** (cross-sectional
momentum, dual momentum, risk-parity, Donchian trend, momentum-tilted RP) with exactly one
counter-trend sleeve (`BBReversion`). The structural gaps are therefore:

1. **Cross-sectional, non-momentum** equity factors (low-vol, value-of-trend, mean reversion across names).
2. **Risk-premium harvesting** that is *not* a directional bet (variance risk premium, carry).
3. **FX** as a primary anchor — the repo has touched it essentially zero times, yet FX daily
   close data is reachable and the academic factor zoo (carry / value / momentum-everywhere)
   is well documented.

All candidates below are scored against those gaps, **not** against "is this a clever idea."

---

## DATA AVAILABILITY — read this before scoring feasibility

Hard sandbox constraint (confirmed in `research/meta/2026-05-07-bottlenecks.md` and re-verified
this pass): **only `raw.githubusercontent.com` is on the allowlist.** yfinance / ccxt / Yahoo /
Stooq / Alpaca all 403. What is *actually* reachable (HTTP 200, verified 2026-06-23):

| Asset | Repo / path (raw.githubusercontent.com/...) | Fields | Coverage | Notes |
|---|---|---|---|---|
| **US equity index** | `vijinho/sp500/master/csv/sp500.csv` | id, Date, **Open, High, Low, Close, Adj Close, Volume** | 1950-01 → 2018-12 (daily) | **THE equity anchor.** Real daily OHLC + volume. Lets us do open→close, overnight gap, and ADV-style work at the index level. Ends 2018 — fine for robustness, just note no COVID/2022 in this series. |
| **VIX** | `datasets/finance-vix/master/data/vix-daily.csv` | OHLC | 1990 → present | already used by repo; the implied-vol leg for any VRP idea. |
| **FX (close)** | `datasets/exchange-rates/main/data/daily.csv` | Date, Country, **Exchange rate** (vs USD, single column) | 1971 → 2026 (daily) | ~23 currencies incl. **Euro, Japan, United Kingdom, Switzerland, Canada, Australia, New Zealand, Sweden, Norway**. CLOSE ONLY — no OHLC, no bid/ask. Good enough for close-to-close FX strategies (carry proxy, value, cross-sectional reversal). |
| **US 10y yield** | `datasets/bond-yields-us-10y/main/data/monthly.csv` | monthly | long | macro overlay / regime only (monthly, not daily). |
| **Gold** | `datasets/gold-prices/main/data/monthly.csv` | monthly | long | macro/carry diversifier (monthly). |
| **Crypto** | `coinmetrics/data/master/csv/<coin>.csv` (PriceUSD) | close-only | 2018 → present | **CROSS-VALIDATION ONLY** per project rule — never a primary anchor. |

**Two recurring gaps that gate several ideas below:** (a) no per-ticker / sector-ETF OHLC (XLK,
XLF, SPY, single names) committed to any GitHub raw mirror I could find — so genuine
*cross-sectional* equity factors (BAB, 52-week-high, residual reversal across names) need an
allowlist extension or a new DataSource. (b) FX data is close-only and vs-USD, so FX strategies
must be close-to-close and cross-rates are synthetic (EUR/JPY = EURUSD ÷ JPYUSD).

> Quick unblock for the cross-sectional equity ideas: `datasets/exchange-rates` proves the
> `datasets/*` org publishes clean daily CSVs; a future scout pass should hunt for a similar
> committed per-ticker equity mirror, or the execution routine should request adding
> `query1.finance.yahoo.com` (broadest fix) or `stooq.com` to the allowlist.

---

## CANDIDATES (priority-sorted)

### C1 · FX cross-sectional carry (interest-rate carry, close-to-close) — **P0**
- **ABC**: `Strategy` (multi-asset panel over currencies).
- **Mechanism / economics**: Long high-yield currencies, short low-yield. The carry trader is
  paid for bearing crash/liquidity risk — the other side is hedgers and funding-constrained
  investors who pay to avoid carry drawdowns (Koijen-Moskowitz-Pedersen "Carry", AMP "Value and
  Momentum Everywhere"). This is a *premium-harvest*, not a trend bet — orthogonal to every
  procyclical sleeve on `main`.
- **Implementation under our data**: We don't have rate sheets, but **carry ≈ trailing FX
  appreciation drift is wrong** — instead proxy the rate differential from the *forward-vs-spot*
  is also unavailable, so use the **realized-carry proxy**: rank currencies by their trailing
  multi-month *excess drift vs USD* combined with a vol penalty (the well-known empirical fact
  that high-carry currencies have positive average spot drift in calm regimes). Cleaner option:
  add `datasets/`-hosted policy-rate series as a future data task and do true rate-differential
  carry. Flag the proxy explicitly in the research note.
- **Distinct from old work**: not pairs (no cointegration, no spread z-score), not TSMOM (ranking
  is *cross-sectional across currencies*, sign comes from carry not own-trend), not calendar.
  Repo has ~zero FX exposure.
- **Data feasibility**: YES for a cross-sectional close-to-close version on `datasets/exchange-rates`
  (EUR, JPY, GBP, CHF, CAD, AUD, NZD, SEK, NOK). True-rate carry needs one more macro CSV (flag).
- **Overfit / artifact risk**: **MUST exclude EUR/CHF Sep-2011→Jan-2015 SNB peg** (artificial
  zero-vol band, then the Jan-2015 break) — either drop CHF in that window or treat the 2015 jump
  as an outlier. Also USD-pegged / managed currencies in the dataset (China, Hong Kong, some
  others) must be dropped — they're not free-floating and will fake "low vol high carry."
- **Priority**: **P0** — clear premium mechanism, true diversification (FX, premium-harvest), data
  reachable. The carry-proxy caveat is the only blemish.
- **Refs**: Koijen, Moskowitz, Pedersen — *Carry* (Wharton/Jacobs-Levy PDF);
  Asness, Moskowitz, Pedersen — *Value and Momentum Everywhere* (SSRN 2174501).

### C2 · Variance Risk Premium (VRP) market timing — VIX² minus realized var — **P0**
- **ABC**: `Strategy` (single-asset, trades the equity index) with a `Factor` (the VRP signal).
- **Mechanism / economics**: Implied variance (VIX²) systematically exceeds subsequent realized
  variance — investors overpay for downside insurance. A *large positive VRP* predicts high
  forward equity returns (you're paid the insurance premium); a *collapsing/negative VRP*
  precedes drawdowns. The loser is the option buyer / insurance demander. This is the single
  cleanest "who's on the other side" story in the inbox.
- **Implementation under our data**: VRP_t = VIX_t² − RV_t, where RV_t = annualized trailing
  realized variance of S&P 500 daily returns (from `vijinho/sp500`). Both legs are reachable.
  Signal scales equity exposure (0..1, or long/flat) — a *timing overlay*, conceptually a hedge
  to the procyclical book.
- **Distinct from old work**: not momentum (no past-return ranking), not pairs, not calendar.
  Uses the implied-vs-realized *wedge*, a data source (VIX) the repo has but never traded on.
  Note: `regime.py` uses MA filters and `BBReversion` uses bands — neither uses the VRP wedge.
- **Data feasibility**: YES, fully — VIX OHLC + S&P500 daily both confirmed reachable. Both end
  ranges overlap 1990→2018.
- **Overfit / artifact risk**: VIX and SPX RV are mechanically linked, so beware look-ahead — RV
  must be *trailing only* and the predicted return must be *strictly forward*. Avoid fitting the
  exposure threshold on the 2008 spike alone; validate across calm + crisis subperiods.
- **Priority**: **P0** — mechanism crystal-clear, data 100% reachable today, genuinely
  diversifying (vol-premium harvest + implicit hedge). Strongest "ship it now" candidate.
- **Refs**: Bollerslev-Tauchen-Zhou style VRP literature; "Variance risk premium and equity
  returns" (ScienceDirect S0275531917308516).

### C3 · Index low-volatility / volatility-managed exposure — **P0**
- **ABC**: `Strategy` (single-asset timing) + `Factor` (realized-vol estimate).
- **Mechanism / economics**: The **volatility-managed portfolio** (Moreira-Muir) — scale exposure
  inversely to recent realized variance. Works because vol is persistent but expected returns are
  *not* proportional to vol, so de-levering in high-vol regimes raises Sharpe and cuts drawdown.
  Same leverage-constraint / lottery-demand root as Betting-Against-Beta, but expressible at the
  *index* level with only the data we have. Counter-cyclical by construction.
- **Implementation under our data**: target_weight_t = σ_target / σ̂_t (trailing realized vol of
  S&P 500), capped. Pure `vijinho/sp500` — no second asset needed.
- **Distinct from old work**: the repo's RP sleeves do inverse-vol *across assets* in a basket;
  this is inverse-vol *across time* on a single index (vol-targeting the market itself), which
  none of the current strategies do as a standalone timing rule. Not TSMOM (no return sign), not
  pairs, not calendar.
- **Data feasibility**: YES, fully — single reachable series.
- **Overfit / artifact risk**: low — one parameter family (lookback, σ_target). Main caveat:
  transaction-cost drag from frequent re-levering; report turnover. Ends-2018 series misses
  2020/2022 vol spikes, so cross-validate on VIX-implied vol regimes and on crypto for the tail.
- **Priority**: **P0** — trivial data, robust documented effect, fills the "across-time vol
  targeting" gap, low overfit surface. Good *fast* win to break the rut.
- **Refs**: Moreira & Muir — *Volatility-Managed Portfolios* (JF 2017); Frazzini-Pedersen
  *Betting Against Beta* (the low-risk-anomaly root cause).

### C4 · Overnight vs. intraday return decomposition (close→open drift) — **P1**
- **ABC**: `Strategy` (single-asset) + `Factor` (overnight vs intraday components).
- **Mechanism / economics**: A robust, much-replicated anomaly — **overnight (close→open) returns
  are strongly positive while intraday (open→close) returns are flat/negative** for the index and
  most stocks. Drivers debated (overnight risk premium, dealer inventory, retail flow timing).
  Trade: hold overnight, flatten or fade intraday. The other side is intraday liquidity providers
  and forced daytime sellers.
- **Implementation under our data**: `vijinho/sp500` has both Open and Close, so we can build the
  overnight return r_on = Open_t / Close_{t-1} − 1 and intraday r_id = Close_t / Open_t − 1 at the
  index level and test the asymmetry directly.
- **Distinct from old work**: completely orthogonal to momentum/pairs/calendar — it's a
  *microstructure / session-timing* effect, a category the repo has never touched.
- **Data feasibility**: PARTIAL→YES at index level (we have O and C). Caveats: (a) index-level
  open is a stale/print artifact in older data — the effect is cleaner on tradable ETFs, which we
  *don't* have, so flag that an ETF (SPY) OHLC source would strengthen it; (b) you cannot literally
  trade the index, only via SPY — so this is a *signal-validation* candidate until ETF data is added.
- **Overfit / artifact risk**: index open prints pre-2000 are unreliable; restrict to a clean
  modern subsample. Beware that the raw "buy overnight" gross return ignores that you can't
  costlessly capture index opens.
- **Priority**: **P1** — mechanism strong and novel-for-repo, but tradability hinges on ETF data
  we lack; ship as signal study now, full strategy after allowlist/ETF source.
- **Refs**: "Strikingly Suspicious Overnight and Intraday Returns" (arXiv 2010.01727); Elm Wealth
  "Night Moves: overnight drift."

### C5 · FX cross-sectional short-horizon reversal — **P1**
- **ABC**: `Strategy` (multi-asset FX panel).
- **Mechanism / economics**: Over 1–2 week horizons, the *biggest recent movers* among major
  currencies tend to partially revert (liquidity provision / overreaction to flow). Distinct from
  the long-horizon currency momentum effect. You're paid for providing liquidity to FX
  overreaction.
- **Implementation**: rank the ~9 free-floating majors by trailing 5–10d return, short winners /
  long losers, hold 1–2 weeks, close-to-close on `datasets/exchange-rates`.
- **Distinct from old work**: not TSMOM (this is *reversal* and *cross-sectional across FX*), not
  pairs (no fixed pair / cointegration, it's a rotating rank), not calendar. New asset class.
- **Data feasibility**: YES (close-to-close FX). Synthetic cross-rates fine.
- **Overfit / artifact risk**: short-horizon reversal is the effect most contaminated by
  bid-ask bounce — but FX majors have tiny spreads, so it's *more* credible here than in equities.
  Still: exclude pegged/managed currencies and the EUR/CHF 2011–2015 band; impose a realistic
  per-trade cost (a few bp) and show it survives.
- **Priority**: **P1** — diversifying and data-clean, but reversal effects are fragile to costs;
  needs the cost-sensitivity table to earn P0.
- **Refs**: AMP *Value and Momentum Everywhere*; short-horizon reversal literature (Lo-MacKinlay).

### C6 · FX "value" — real-exchange-rate / long-run-mean reversion (PPP anchor) — **P1**
- **ABC**: `Strategy` (multi-asset FX panel) + `Factor` (deviation from long-run mean).
- **Mechanism / economics**: Currencies revert toward long-run fair value (PPP-style). Cheap
  currencies (far below their multi-year average real rate) outperform expensive ones over
  months-to-years. The "value everywhere" premium; the other side is momentum-chasing flow that
  overshoots fair value.
- **Implementation under our data**: true PPP needs CPI; as a tractable proxy use the **5-year
  z-score of the spot rate vs USD** (deviation from its own long-run mean) and rank cross-
  sectionally. Long the most-undervalued, short the most-overvalued majors. Flag the proxy.
- **Distinct from old work**: low-frequency *value* mean-reversion across currencies — not pairs
  (no two-leg spread), not TSMOM (opposite sign, value not trend), not calendar.
- **Data feasibility**: YES for the spot-zscore proxy on `datasets/exchange-rates` (long history
  back to 1971 gives real out-of-sample room). True PPP value needs a CPI CSV (flag as data task).
- **Overfit / artifact risk**: secular trends (e.g. long USD bull/bear cycles) can masquerade as
  reversion; use a long, slow z-score and demonstrate the effect *across multiple decades*, not
  one cycle. Exclude managed pegs and the SNB band.
- **Priority**: **P1** — clean mechanism, long history, low-correlation; demoted from P0 only
  because the spot-proxy is a weaker stand-in for true PPP value.
- **Refs**: AMP *Value and Momentum Everywhere* (value-everywhere component).

### C7 · Betting-Against-Beta (low-beta long / high-beta short), cross-sectional — **P2 (data-gated)**
- **ABC**: `Strategy` (cross-sectional equity panel) + `Factor` (rolling beta vs market).
- **Mechanism / economics**: Leverage-constrained investors overpay for high-beta names; low-beta
  names are underpriced. Long-low-beta / short-high-beta, beta-neutralized, earns a premium
  (Frazzini-Pedersen). The single most-cited "non-momentum cross-sectional equity" factor and a
  glaring gap in the repo.
- **Distinct from old work**: cross-sectional but on *beta*, not past return — orthogonal to
  `cs_momentum` / `topk_momentum_rp`. Not pairs, not TSMOM, not calendar.
- **Data feasibility**: **NO under current allowlist** — requires a cross-section of single-name or
  sector-ETF OHLC, none of which is on a GitHub raw mirror. **Needs allowlist extension or a new
  per-ticker DataSource.** Listed here so the execution routine doesn't "discover" it cold and
  then hit the data wall again.
- **Overfit / artifact risk**: beta estimation noise; survivorship if the ticker universe isn't
  point-in-time. Use shrunk betas, a liquid universe.
- **Priority**: **P2** — top-tier mechanism, but blocked on data. Promote to P0 the moment a
  multi-name equity OHLC source lands.
- **Refs**: Frazzini & Pedersen — *Betting Against Beta* (SSRN 1723048); "Betting Against (Bad)
  Beta" (arXiv 2409.00416).

### C8 · 52-week-high proximity factor — **P2 (data-gated)**
- **ABC**: `Strategy` (cross-sectional) + `Factor` (price / trailing-252d-high).
- **Mechanism / economics**: Stocks near their 52-week high outperform; anchoring causes traders
  to under-react to good news at the high (George & Hwang). Crucially, the authors show these
  returns **do not reverse long-run**, so it's a *separate* phenomenon from price momentum — i.e.
  genuinely different from the 16 TSMOM clones.
- **Distinct from old work**: the signal is *nearness to a 252-day high*, not trailing return —
  empirically dominates and out-forecasts past-return momentum. Different mechanism (anchoring),
  different long-run behavior (no reversal). That's the "explicit new mechanism" the brief asks
  for to justify a momentum-adjacent idea.
- **Data feasibility**: cross-sectional version is **data-gated** (needs multi-name OHLC). BUT a
  *single-asset* index version (S&P 500 distance-to-52w-high as a timing/regime filter) is doable
  on `vijinho/sp500` today — propose that as the shippable v1.
- **Overfit / artifact risk**: at index level it's close to a slow trend filter; keep it honest by
  comparing against a plain MA filter and showing incremental value.
- **Priority**: **P2** cross-sectional (data-gated); the index-timing variant is **P1** and
  buildable now.
- **Refs**: George & Hwang — *The 52-Week High and Momentum Investing* (JF 2004).

### C9 · VIX term-structure / VRP regime-conditioned hedge overlay — **P2**
- **ABC**: `Strategy` (overlay that toggles a hedge on the index book).
- **Mechanism / economics**: When the VRP collapses / short-dated implied vol spikes relative to
  realized, equity drawdown risk is elevated — de-risk or add a hedge. Complements C2 by acting as
  a *risk-off switch* rather than a return-timing dial. The other side: those selling crash
  protection cheap right before it matters.
- **Distinct from old work**: `regime.py` toggles on moving-average filters; this toggles on the
  *vol-premium / term-structure* state — a different regime variable entirely.
- **Data feasibility**: YES for the VRP-state version (VIX + SPX RV). True VIX *term structure*
  (VIX vs VIX3M / VX futures) needs an extra series not yet confirmed reachable — flag.
- **Overfit / artifact risk**: regime thresholds are easy to overfit to 2008/2020; require the
  switch to help in *multiple* distinct stress episodes.
- **Priority**: **P2** — overlaps C2 conceptually; build C2 first, then this as the hedge sibling.
- **Refs**: VRP literature as in C2; equity volatility term-premia (NY Fed SR867).

### C10 · Trend-quality / efficiency-ratio trend (KAMA-style), single index — **P2**
- **ABC**: `Strategy` (single-asset) + `Factor` (Kaufman efficiency ratio).
- **Mechanism / economics**: Standard trend rules whipsaw in choppy regimes. The **efficiency
  ratio** (net move ÷ sum of absolute moves) gates trend exposure to only *high-quality* trends,
  adapting smoothing speed to noise. It's a trend *filter on trend-quality*, not raw price trend.
- **Distinct from old work**: the brief explicitly allows non-standard trend variants with a *new
  mechanism*. The repo's `trend_following` is Donchian breakout and the RP sleeves use MA filters;
  none use a noise-adaptive efficiency gate. The novelty is the *path-efficiency* conditioning, not
  another lookback on TSMOM.
- **Data feasibility**: YES — single `vijinho/sp500` series (or any FX close series).
- **Overfit / artifact risk**: it *is* in the trend family, so the main risk is that it's TSMOM in
  disguise. Mitigate by reporting correlation to the existing trend sleeve and requiring it to add
  value *in chop regimes specifically* (where ER is low) — otherwise reject.
- **Priority**: **P2** — only ships if it demonstrably decorrelates from the existing trend book;
  otherwise it's the 17th TSMOM. Kept in inbox as the *acceptable* trend variant so the routine
  stops proposing vanilla TSMOM.
- **Refs**: Kaufman — *Adaptive Moving Average / Efficiency Ratio* (Smarter Trading).

---

## Quick triage for the execution routine

| ID | Idea | Anchor | Data ready today? | Priority |
|---|---|---|---|---|
| C2 | Variance risk premium timing | US equity index | **Yes** | **P0** |
| C3 | Vol-managed (across-time inverse-vol) | US equity index | **Yes** | **P0** |
| C1 | FX cross-sectional carry | FX majors | Yes (proxy) | **P0** |
| C5 | FX short-horizon reversal | FX majors | Yes | P1 |
| C6 | FX value (spot z-score / PPP) | FX majors | Yes (proxy) | P1 |
| C4 | Overnight vs intraday drift | US equity index | Partial (index O/C) | P1 |
| C8b | 52w-high index timing | US equity index | Yes | P1 |
| C7 | Betting-against-beta | equity cross-section | **No — needs data** | P2 |
| C8 | 52w-high cross-sectional | equity cross-section | **No — needs data** | P2 |
| C9 | VRP/term-structure hedge overlay | US equity index | Yes (VRP part) | P2 |
| C10 | Efficiency-ratio trend | index / FX | Yes | P2 |

**Recommended next 3 builds (in order): C2, C3, C1.** All P0, all data-ready, each opens a new
category (vol-premium / across-time vol-targeting / FX carry) the repo has never shipped.

---

## 周度 scout routine 草稿

> 目的：把"找题"从 12h 执行 routine 里剥离出来。执行 routine 冷启动时只会从写死的菜单顶部挑题，
> 导致 50 轮里 pairs/TSMOM/TOM 重复了 ~57 次。scout routine 每周扫一次全网，把**新鲜、经过初步
> 甄别、明确区别于已做题**的候选灌进 backlog；执行 routine 只负责**消费** backlog，不再自己想题。
> 两者通过 `research/SCOUT_INBOX.md` 解耦。

### 触发与节奏
- 频率：**每周一次**（与 12h 执行 routine 完全解耦；scout 写，执行读）。
- 输出：**只增量 append** 到 `research/SCOUT_INBOX.md` 的候选清单，不改其它文件、不动 routine.md。

### 可复用 prompt 草稿

```
你是 quant 项目的"选题侦察兵"。每周运行一次。你的产物是写进 research/SCOUT_INBOX.md 的
新策略候选；你不实现、不回测——实现交给 12h 执行 routine。

第 0 步 · 去重（必做，否则等于白跑）
  - 读 src/quant/strategy/ 和 src/quant/alpha/ 下所有现有策略/因子的 docstring，列出"已占用机制"。
  - 读 research/SCOUT_INBOX.md 现有候选 + git log 最近 ~50 个 PR 标题，统计哪些套路已被重复
    （当前已知重灾区：pairs/cointegration、TSMOM、turn-of-month/日历）。
  - 任何与"已占用机制"重合度高的新点子，除非有明确的新机制（如 52周高点的锚定效应 vs 普通动量），
    否则直接丢弃。

第 1 步 · 全网扫题（WebSearch / WebFetch）
  - arXiv q-fin 近 3 个月的 q-fin.TR / q-fin.PM / q-fin.ST 列表，挑"日线可实现、机制清晰"的。
  - 知名 repo 近期更新：stefan-jansen/machine-learning-for-trading、hudson-and-thames/mlfinlab、
    QuantConnect/Lean、各 awesome-quant。看新 alpha 思路，不抄代码。
  - 经典但本项目未碰的对冲基金套路（每周轮换关注一类）：低波动/BAB、VRP、carry(FX/商品)、
    residual momentum、52周高点、overnight/intraday、quality/value composite……

第 2 步 · 数据可达性硬过滤（最容易翻车的一步）
  - 沙箱网络只放行 raw.githubusercontent.com。先确认数据能否用 GitHub raw 镜像取到，再写候选。
  - 已验证可达（见 SCOUT_INBOX 顶部 DATA AVAILABILITY 表）：vijinho/sp500（S&P500 日线 OHLC）、
    datasets/finance-vix（VIX）、datasets/exchange-rates（FX 日收盘，~9 个自由浮动主流币种）。
  - 每周尝试新增 1 个数据源探测（curl -o /dev/null -w "%{http_code}" 试 raw 路径），尤其找
    缺口最大的"多只个股/板块 ETF 日线 OHLC"镜像——它会一次性解锁 BAB、52周高点横截面、残差反转等
    一批 P2→P0 的题。探测结果更新进 DATA AVAILABILITY 表。
  - 数据取不到的题：仍写进 backlog 但标 "P2 · data-gated" 并写清需要扩什么 allowlist / 加什么源，
    避免执行 routine 冷启动时又一次撞到数据墙。

第 3 步 · 甄别打分（每个候选必须给全）
  机制/经济学解释（谁在另一边亏钱）；与现有策略+已做老题的区别点；数据可行性（能否今天就跑）；
  过拟合/数据假象风险（点名具体陷阱，如 EUR/CHF 2011-2015 SNB 硬顶、index open 旧数据失真、
  reversal 对买卖价差敏感、regime 阈值别只 fit 2008/2020）；优先级 P0/P1/P2；1-2 个参考链接。
  约束：主验证市场必须是美股或外汇，crypto 只能交叉验证。

第 4 步 · 写回（只 append，不破坏）
  - 把新候选 append 到 research/SCOUT_INBOX.md 的候选区，按优先级插入；更新"Quick triage"表。
  - 不要碰 routine.md、research/BACKLOG.md 或任何已有策略文件。
  - 末尾留一条本周 changelog：本周扫了哪些来源、新增/淘汰了哪些题、探测了哪个新数据源、结果如何。

输出一句话总结：本周新增的最高优先级（P0）候选是什么，一句话理由。
```

### scout ↔ 执行 routine 的契约
- **scout 只写不做**：产出候选 + 优先级 + 数据可达性标注，是 backlog 的唯一写入者之一。
- **执行 routine 只做不(乱)想**：每 12h 冷启动后，**先读 SCOUT_INBOX 的 P0 区**，挑最高优先级
  且 `Data ready today = Yes` 的未实现项去实现+验证；实现完在该候选下标记 `[done @ <PR#>]`。
  仅当 P0/P1 全部清空或全部 data-gated 时，才允许回退到自带菜单——这就从根上掐断了重复。
- **去重责任在 scout**：执行 routine 不负责判断"这题是不是又重复了"，scout 在第 0 步已过滤。

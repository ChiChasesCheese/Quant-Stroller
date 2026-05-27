# Meta note — equity stat-arb stalls on universe breadth, not data reachability (2026-05-27)

**Trigger**: two research directions evaluated and both rejected on the only
traditional-market data reachable from the sandbox. Per the round mandate this
is the "两个方向连续不达标" case → meta note on a research branch, **no PR, no
strategy shipped**. No `src/` code was changed.

This note deliberately does *not* repeat the previous round's findings; it
records what is **new** this round and where the bottleneck actually moved to.

---

## 1 · What changed since 2026-05-07: traditional equity data *is* now reachable

The 2026-05-07 note concluded "no SPY / AAPL / QQQ daily OHLC is available within
the allowlist". That is too pessimistic. The allowlist still blocks yfinance,
ccxt, `query1.finance.yahoo.com`, and `stooq.com` (all 403), but
`raw.githubusercontent.com` hosts redistributable per-ticker daily OHLC for a
set of US large caps:

- Source: `kalilurrahman/<Company>Stockdata` repos, file `*_stock_history.csv`,
  columns `Date,Adj Close,Close,High,Low,Open,Volume`.
- **Auto-adjusted** (`Close == Adj Close` throughout → split/dividend clean, so
  `Close` is a valid return series with no artificial jumps).
- Daily, IPO → ~2026-04-13.

A reusable fetch+cache loader for this universe now lives at
**`research/equity_universe.py`** (`load_panel()` returns a wide ts×ticker
adjusted-close panel; parquets cache under `research/data/`, which is
`.gitignore`-d). Future rounds should import it instead of re-discovering the
source. The 14 confirmed names:

```
AAPL MSFT NVDA META NFLX CRM PLTR ACN SBUX KO MA BRK UNH DELL
```

So the binding constraint is **no longer reachability** — it is **universe
quality** (next section).

Also reachable and confirmed this round: `hackingthemarkets/datasets/spy.csv`
(SPY OHLCV 2010→~2020 only; ends before the 2022 regime, so unusable for the
mandated regime decomposition) and `datasets/finance-vix` (VIX, as before).

## 2 · The binding bottleneck: 14 co-trending tech-heavy names

The reachable universe is liquid but pathological for *new* alpha research:

- **Too narrow** (14 names) for breadth-dependent cross-sectional anomalies,
  which need dozens–hundreds of names to diversify idiosyncratic noise.
- **Too co-trending**: NVDA, META, AAPL, MSFT, CRM, NFLX all compounded
  enormously 2018→2026. This is the **tech-rocket analogue of the crypto-rocket
  bias** the mandate warns about — any long-biased strategy posts a great Sharpe
  for an illegitimate reason (riding mega-cap tech beta), not real alpha.
- Consequently the only *honest* tests are **market-neutral**, where the shared
  beta cancels — and a small, correlated cross-section is exactly the regime in
  which classic market-neutral equity anomalies are weakest.

## 3 · Direction 1 — cross-sectional short-horizon reversal — REJECTED

Lehmann/Jegadeesh (1990) contrarian: rank by trailing `lookback`-day return,
long the loser tercile / short the winner tercile, dollar-neutral, hold
`hold` days, 5 bps/side. Reproduced by `research/equity_statarb_screen.py`:

```
lookback= 3  h=3:(-0.23,-19.7,-0.9)  h=5:(-0.39,-23.2,-1.5)  h=10:(-0.25,-19.2,-0.9)
lookback= 5  h=3:(-0.16,-19.2,-0.7)  h=5:(-0.29,-20.9,-1.1)  h=10:(-0.17,-17.5,-0.6)
lookback=10  h=3:(-1.70,-64.5,-6.4)  h=5:(-1.26,-52.5,-4.6)  h=10:(-0.71,-35.8,-2.4)
lookback=21  h=3:(-0.43,-24.1,-1.6)  h=5:(-0.39,-23.8,-1.4)  h=10:(-0.50,-26.8,-1.7)
```

(Sharpe, MaxDD%, CAGR%, net). **Every cell is negative.** The signal is the
wrong sign: short-horizon *continuation*, not reversal, dominates this
cross-section — buying recent losers loses money. Short-term reversal has long
been arbitraged out of liquid large caps; on 14 co-moving tech names there is
nothing left and the residual sign is momentum. No tuning rescues it (the sign
is consistent across the grid, so this is a structural absence of edge, not a
parameter miss). Distinct from `cs_momentum` (long-horizon, buy winners), but
distinctness is moot when the edge is absent.

## 4 · Direction 2 — pairs trading / cointegration — REJECTED

Engle-Granger: OLS hedge ratio on the in-sample window (2018-2022), ADF t-stat
and half-life on the residual spread. A hand-rolled ADF (statsmodels is not
installed) was used; t-stats are directionally reliable for ranking.

```
KO  /BRK   ADF_t=-3.17  half_life=45.4
ACN /DELL  ADF_t=-3.11  half_life=48.6
KO  /UNH   ADF_t=-3.10  half_life=45.4
MSFT/ACN   ADF_t=-3.08  half_life=49.6
PLTR/KO    ADF_t=-3.06  half_life=33.3
```

- **No pair clears the ~-3.34 Engle-Granger 5% cointegration critical value.**
  The "best" residuals are also economically meaningless (Coca-Cola vs
  Berkshire, Accenture vs Dell) — i.e. spurious, not structural.
- Half-lives of 33–55 days mean any reversion is slow and fragile.

Fixed-parameter IS/OOS spread-reversion (win=60, entry=2.0σ, exit=0.5σ; **no
per-pair tuning**, to avoid data-snooping):

```
pair       IS (Sharpe,DD%,CAGR%)   OOS (Sharpe,DD%,CAGR%)
MSFT/CRM   (0.40,-8.7, 2.6)        (0.05,-17.7,-0.0)
ACN /CRM   (0.45,-12.2,4.1)        (-0.05,-18.6,-1.3)
AAPL/MSFT  (-0.11,-15.9,-1.0)      (-0.03,-16.3,-0.6)
ACN /AAPL  (0.21,-12.2,1.4)        (1.06,-9.9,11.7)
KO  /BRK   (-0.03,-17.0,-0.3)      (-0.31,-12.9,-1.8)
ACN /DELL  (-0.47,-26.7,-5.4)      (0.42,-31.4,6.5)
```

No pair is consistent across the IS/OOS boundary. The single strong OOS line
(ACN/AAPL, OOS Sharpe 1.06) has an **IS Sharpe of only 0.21** — its OOS strength
is *not predicted* by its IS behaviour, which is the textbook signature of a
lucky draw, not a stable edge. Shipping it would be exactly the
"in-sample tune then cherry-pick the window" the mandate forbids. Several pairs
flip sign across the split (ACN/DELL -0.47→+0.42; MSFT/ACN -0.70→+0.23),
confirming noise.

## 5 · Why not ship a long-biased strategy anyway?

Two independent reasons:
1. **Spirit of the mandate.** A long tech basket 2018-2026 has a high Sharpe for
   the same illegitimate reason as a long BTC position — survivorship on a
   rocket. That is explicitly disallowed as a primary justification.
2. **Distinctness.** Every defensible long-only overlay on this basket is
   already in the repo: `regime.py` ships `apply_vol_target` (volatility
   targeting) + MA-crossover regime filters + a risk-on/off hedge switcher;
   `trend_following` (Donchian TSM), `dual_momentum`, `risk_parity`, and
   `universal_rp` cover trend / absolute-momentum / inverse-vol weighting. A new
   vol-managed or trend-timed basket would duplicate existing machinery.

## 6 · Recommendations (priority order)

1. **Broaden the universe — this is the unlock.** Cross-sectional reversal,
   low-volatility/BAB, residual momentum, and dispersion all need breadth.
   Concretely, find or commit a *broad, recent* daily panel:
   - Hunt `raw.githubusercontent.com` for an S&P-100/500 daily OHLC dataset
     extending past 2023 (the bulk repos found this round, e.g.
     `*/SP500-Data-Puller`, are yfinance *downloaders* — blocked — not committed
     CSVs). A committed multi-ticker panel through 2024+ would change the
     conclusion.
   - Or commit a curated ~50-name diversified daily panel into the repo so it is
     reproducible offline.
2. **Get a diversified multi-asset ETF panel** (SPY, QQQ, IWM, TLT, IEF, GLD,
   sector SPDRs) through 2024+. This enables a genuinely distinct **cross-asset
   stat-arb pair** (e.g. GLD/GDX, TLT/IEF) or a multi-asset TSMOM that is not a
   single-equity rocket. Not found on the allowlist this round.
3. **Add `statsmodels` to the `backtest` extra.** Proper `coint` / `adfuller` /
   Johansen would replace the hand-rolled ADF here and make any future pairs
   work rigorous and auditable.
4. **Allowlist extension** (carries over from 2026-05-07): one equity-OHLC host
   (`query1.finance.yahoo.com` for yfinance, or Alpaca REST with `.env` keys)
   would remove the data scramble entirely and let `quant ingest` work as
   documented.
5. **Shared OOS / regime / correlation utilities** (carries over): every
   research script still re-implements walk-forward splits, regime breakdowns,
   and strategy-vs-strategy correlation. `quant.backtest.walkforward` +
   `evaluation.regime_breakdown` + `evaluation.correlation_matrix` would pay for
   themselves immediately.

## 7 · Retry conditions

Revisit these two directions **only** with a materially broader universe
(≥ ~50 diversified names, or a real cross-asset ETF set). On a thin, co-trending
14-name tech block they are structurally dead, and no amount of parameter search
changes that honestly. Reproduce anytime with:

```
uv run python research/equity_statarb_screen.py
```

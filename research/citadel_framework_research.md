# Citadel-style framework — sourced research brief

> Inputs for `docs/architecture/citadel-framework-prd.md`. Facts tagged
> **[Citadel]** (Citadel-specific), **[MM]** (Millennium — closest documented
> comparable, used where Citadel's equivalent is negotiated/undisclosed), or
> **[Industry]** (general / corroborated across elite quant funds). The
> *architecture* is consistently corroborated; the *exact numbers* (5%/7.5%
> drawdown rule, 50k positions, 1M cores) come from secondary/vendor write-ups
> and should be treated as directional, not audited.

## 1. Organizational architecture — the multi-pod platform

- **Five strategy businesses**: Equities, Fixed Income & Macro, Commodities,
  Credit & Convertibles, Global Quantitative Strategies. Each holds many PMs
  running their own books. **[Citadel]**
- Equities is sub-divided into semi-independent units — **Surveyor Capital**
  (2008), **Ashler Capital** (2018, market-neutral sector-focused), **Global
  Equities**, **Citadel International Equities**; **Aptigon** closed 2019. The
  span-of-control is *deliberate* — multiple unit heads "to reduce correlation"
  (three heads overseeing ~20 PMs each, not one over 60). **[Citadel]**
- A **pod** = 1 PM + 1–3 analysts (quant pods 3–6). Senior Citadel equities PMs
  can run high-single-digit-billion books (Millennium pods $100–200M). **[Citadel/MM]**
- **Autonomy vs control**: PMs own day-to-day book construction; the firm
  centrally provides technology, risk, operations, capital. Citadel's central
  risk is "more active" in sizing/hedging than Millennium's. **[Citadel]**

## 2. Central risk — independent, two-tier, superordinate to PMs

- **Portfolio Construction & Risk Group (PCG)** operates independently of the
  desks and reports **directly to the CEO** — so risk can challenge PMs without
  political pressure. **[Citadel]**
- **Drawdown stop-out culture**: per-PM thresholds trigger capital cuts or
  closure. Citadel's are negotiated per-PM and undisclosed; the documented
  canonical pattern is **Millennium's algorithmic ~5% → 50% capital cut,
  ~7.5% → pod terminated** (automatic, drives 15–20% annual PM turnover). Use
  the 5%/7.5% two-step as the model. **[Citadel (negotiated) + MM (numbers)]**
- **Factor neutrality enforced centrally**: central risk tracks each pod's
  exposure to systematic factors (market beta, sector, size, momentum, value,
  quality), sector concentration, and **cross-pod correlation / crowding** in
  real time. Goal = maximize idiosyncratic risk, minimize factor risk. **[Industry]**
- **Exposure**: market-neutral L/S pods run net −20%…+20%, gross 4×–8×; beta
  hedged via pairs / index / ETF / futures overlays; VaR at pod + book level.
  Risk runs **two tiers simultaneously** — per-pod limits AND firm-aggregate —
  enabling real-time firm de-risking. **[Industry]**
- **24/7 risk monitoring**: ~50,000 positions, 500+ daily stress tests
  (1987-style crash, liquidity freeze, correlation breakdown). **[Citadel,
  vendor-sourced — directional]**

## 3. Capital allocation — dynamic, Sharpe/drawdown-keyed

- Central allocation office sizes books off **rolling Sharpe and drawdowns**;
  capital flows to high-Sharpe contributors, away from underperformers; limit
  breaches force fast resizing; weak pods are resized or shut. **[Citadel/Industry]**
- **Diversification is the product**: the firm return *is* the blend of many
  low-correlation pods; the sub-unit structure deliberately manufactures
  decorrelation. **[Citadel]**
- **Pass-through ("no-limit") fee model**: ~3–6% mgmt fee + 100% of operating
  expenses reimbursed; funds the shared tech/data/risk infra directly. **[Citadel]**

## 4. Separation of concerns (the organizing principle)

> "The firm provides infrastructure, capital, and risk oversight. The pod
> provides the alpha. Everything flows from that division."

| Function | Owner |
|---|---|
| Alpha generation | Pods / PMs (autonomous) |
| Risk | Central PCG, CEO-reporting, independent veto |
| Execution | Centralized, shared across pods |
| Data / Tech | Centralized platform team, outside pods by design |
| Operations / Capital | Central allocation, financing |

- **Citadel Securities** (market maker, ~25–35% of US equity volume) is a
  *separate* company from the multi-strat hedge fund; shares some infra, distinct
  culture. Keep mentally distinct. **[Citadel]**

## 5. Research infrastructure — the iteration-speed obsession

- **Citadel Securities cloud research platform** (Google Cloud, primary): hundreds
  of researchers share ONE unified platform spinning up **>1M cores** concurrently;
  jobs that took hours now take seconds; centralized data lakes, multi-tier
  auto-tiered storage, **Python SDK** for researchers, scheduling/orchestration.
  Design question was "what gives the most productive research platform?", not
  "how do we lift-and-shift on-prem?" **[Citadel]**
- Dedicated **platform / data-engineering org** treats researchers as internal
  customers; a data-curation function feeds the shared platform. **[Citadel]**
- **Treat data as code** (Two Sigma): versioned datasets + versioned processing,
  dbt-tested transforms, **data contracts**, statistical anomaly detection
  ("data observability"), 10,000+ sources/day. **[Industry]**
- **Immutable, fully-versioned time-series store** (Man Group ArcticDB): stores
  every version ever written, time-travel / rollback-to-last-known-good →
  directly enables point-in-time reproducible research. Man AHL rewrote its
  USD30bn platform on the Python scientific stack for research velocity. **[Industry]**
- **Point-in-time / survivorship-free is the non-negotiable correctness layer**:
  survivorship inflates equity backtests ~1–2%/yr (HF 2–4%/yr); PIT constituents
  can *flip the sign* of a low-vol result vs today's-index universes. **[Industry]**
- **Research vs production separation** with "same code research→live" goals
  (Jane Street OCaml-prod/Python-research; QuantConnect notebook→backtest→live).
  Iteration speed — not raw alpha generation — is the real bottleneck. **[Industry]**

## 6. Execution & microstructure

- **Almgren–Chriss (2000)**: optimal execution minimizes E(shortfall) + λ·Var;
  permanent vs temporary impact modeled separately; trade-off slow (low impact)
  vs fast (low timing risk). Basis of arrival-price algos. **[Industry, foundational]**
- **Square-root impact law**: impact ∝ volatility × √(size / ADV); largely
  mechanical, decays slowly ("markets never forget"); holds for options too.
  Practitioner finding: a frictionless 1.5-Sharpe strategy can fall below 0.5
  after realistic fill modeling — directly motivates the repo's two-gate design. **[Industry]**
- **Flow toxicity / adverse selection**: VPIN (Easley–López de Prado–O'Hara),
  Kyle's λ (price impact per unit flow), Glosten–Milgrom (spread = adverse-selection
  compensation). Market makers earn the spread on uninformed flow, lose to informed. **[Industry]**

## Sources (selected)

Risk / pod / capital:
- youngandcalculated.substack.com/p/how-multi-manager-hedge-funds-actually
- navnoorbawa.substack.com/p/how-millennium-citadel-and-point72
- citadel.com/what-we-do/equities/ (+ /ashler-capital/)
- quartr.com/insights/company-research/citadel-relentless-optimization-at-global-scale
- hedgeweek.com/hedge-funds-charging-billions-in-no-limit-passthrough-fees/
- en.wikipedia.org/wiki/Citadel_LLC , /wiki/Citadel_Securities

Research infrastructure:
- cloud.google.com/transform/citadel-securities-reimagine-quantitative-reseach-cloud-scale-speed
- citadelsecurities.com/careers/details/research-platform-data-platform-engineer/
- twosigma.com/articles/treating-data-as-code-at-two-sigma/
- github.com/man-group/ArcticDB , man.com/why-we-rewrote-our-platform-in-python
- janestreet.com/technology/ , signalsandthreads.com/python-ocaml-and-machine-learning/
- sharpely.in/blogs/bias-free-backtesting-explained... , susanpotter.net/quant/backtest-bias-taxonomy/

Execution / microstructure:
- smallake.kr/wp-content/uploads/2016/03/optliq.pdf (Almgren–Chriss)
- risk.net/cutting-edge/views/7963090/markets-never-forget-the-lasting-impression-of-square-root-impact
- arxiv.org/pdf/1602.03043 (square-root law in options)
- quantresearch.org/From%20PIN%20to%20VPIN.pdf , stern.nyu.edu/.../con_035928.pdf (VPIN)
- en.wikipedia.org/wiki/Citadel_Securities , hedgeweek.com/griffins-citadel-securities-reports-record-9-7bn-trading-revenue/

## 7. Alpha discovery & the "is the edge real" bar (the published toolkit)

The elite-fund anti-overfitting toolkit is *public* — and the repo already implements
most of it (purged/embargo CV, DSR, crowding) in `VectorEngine`/`run_experiment`.

- **Deflated Sharpe Ratio (DSR)** (Bailey & López de Prado 2014): deflates an observed
  Sharpe for multiple testing, sample length, skew/kurtosis — returns P(true Sharpe > 0).
  Needs the trial count N. Builds on the **Probabilistic Sharpe Ratio**. **[Industry]**
- **Probability of Backtest Overfitting (PBO)** via **CSCV** (Bailey/Borwein/LdP/Zhu):
  P(in-sample-best underperforms OOS median). Headline: after ~7 configs you expect a
  2-yr backtest with Sharpe > 1 even when true OOS Sharpe = 0. **[Industry]**
- **Harvey–Liu haircut** — the 50% rule-of-thumb is *wrong*; the correct haircut is
  nonlinear (≤25% for SR>1). **Harvey–Liu–Zhu factor zoo**: 316+ factors, so a new factor
  needs **t-stat > ~3.0**, not 2.0. **[Industry]**
- **Purged K-fold + embargo** (LdP, AFML ch.7): purge train labels overlapping test
  labels; embargo the observations immediately after each test fold. **[Industry]**
- **Meta-Strategy Paradigm** (LdP, "10 reasons ML funds fail"): don't silo one quant per
  strategy (Sisyphus); **divide research into subtasks** — data curation, feature analysis,
  backtesting, execution — each independently quality-measured. Theory FIRST, backtest as a
  sanity check (not a research tool). **[Industry — maps to our agent-fanout research model]**
- **Citadel EQR**: signals must be "idiosyncratic, grounded in economic practicality";
  QRs pair with quant developers; alt-data vetted for quality/coverage/relevance. **[Citadel]**

## 8. Signal combination & portfolio construction (breadth + optimizer)

- **Fundamental Law of Active Management** (Grinold–Kahn): **IR = IC × √Breadth**, full form
  **IR = TC × IC × √Breadth**. The math case for combining many low-correlation alphas; TC
  (transfer coefficient) < 1 quantifies alpha lost to constraints (long-only, turnover). **[Industry]**
- **WorldQuant**: ~4M alphas in an "Alpha Factory"; 101 published alphas average **15.9%
  pairwise correlation** (deliberately near-orthogonal); returns scale with volatility, not
  turnover (R ~ V^0.8). Edge is breadth of weak, low-corr signals. **[Industry/WorldQuant]**
- **Combining alphas via bounded regression** (Kakushadze): regress on principal components
  of the alpha covariance (too many alphas for a full SCM), **bound each alpha's weight**,
  enforce factor-neutrality. **[Industry]**
- **Optimizer choice**: **HRP** (LdP 2016) — tree-cluster → quasi-diagonalize → recursive
  bisection; no covariance inversion, lower OOS variance than mean-variance/CLA. **ERC /
  risk parity** (Maillard–Roncalli–Teiletche): equal risk contribution, unique, sits between
  min-var and equal-weight. Repo already has `risk_parity` + `mean_variance`. **[Industry]**
- **Cost-aware trading**: Almgren–Chriss efficient frontier; **Gârleanu–Pedersen** trade
  partially toward a moving "aim" portfolio, discount fast-decaying signals; **no-trade
  region** + L1 turnover penalty (Boyd et al.). Repo has `turnover_blend` (a no-trade-ish
  smoother) + Corwin–Schultz costs. **[Industry]**

## 9. Culture / process principles (the philosophy)

- **Investing-as-science**: hypothesis → rigorous test → iterate (RenTech, Two Sigma "the
  innovation equation: curiosity × scientific method", D.E. Shaw). **[Industry]**
- **Griffin**: "We formulate the ideas, trading is how we monetize that research" — a
  research shop first. "I want tension… I am never satisfied"; "what would a startup do to
  beat us?" (adversarial self-review). Merit-over-hierarchy promotion. **[Citadel]**
- **Peer review as ritual** (RenTech weekly code review; D.E. Shaw reproducibility),
  **intellectual honesty as a named value** (AQR Asness hedge-statements, "if it's in the
  data, write the paper"; D.E. Shaw penalizes bluffing, rewards acknowledged uncertainty). **[Industry]**
- **Kill bad ideas fast — two mechanisms**: Millennium kills via *automatic risk stops*
  (5%/7.5% drawdown); research firms kill via *statistical gates* (PBO/DSR/t>3). The repo
  encodes BOTH — `run_experiment` gates (statistical) + protections/drawdown-guard (risk). **[Industry]**
- **Trust the system over the individual** (RenTech: edge is 50.75% aggregate, one monolithic
  model, shared source). **[Industry]**

Methodology / construction / culture sources:
- davidhbailey.com/dhbpapers/deflated-sharpe.pdf ; papers.ssrn.com/sol3/papers.cfm?abstract_id=2326253 (PBO)
- people.duke.edu/~charvey/Research/Published_Papers/P120_Backtesting.PDF (haircut) ; nber.org/system/files/working_papers/w20592/w20592.pdf (t>3 factor zoo)
- en.wikipedia.org/wiki/Purged_cross-validation ; garp.org/hubfs/Whitepapers/a1Z1W0000054x6lUAA.pdf (10 reasons ML funds fail)
- arxiv.org/abs/1601.00991 (101 alphas) ; arxiv.org/abs/1501.05381 (bounded regression)
- papers.ssrn.com/sol3/papers.cfm?abstract_id=2708678 (HRP) ; papers.ssrn.com/sol3/papers.cfm?abstract_id=1271972 (ERC)
- researchgate.net/publication/228141114 (Gârleanu–Pedersen) ; web.stanford.edu/~boyd/papers/pdf/portfolio_submitted.pdf (tx-cost opt)
- citadel.com/what-we-do/equities/equity-quantitative-research-eqr/ ; citadel.com/what-we-do/global-quantitative-strategies/
- gsb.stanford.edu/insights/ken-griffin-investing-winning-why-hes-focused-future ; aqr.com/Insights/Perspectives/Lies-Damned-Lies-and-Data-Mining
- twosigma.com/articles/the-innovation-equation-curiosity-x-the-scientific-method-at-two-sigma/ ; techinterview.org/companies/de-shaw/

# qs-ero3 · Perp liquidation-cascade branching ratio — design note

**P3. DATA-BLOCKED, and blocked in a way that gets *worse with time*. Not implemented.**

## The claim

Forced liquidations on perpetual futures are self-exciting: each liquidation moves the price,
which triggers the next. Model the stream as a Hawkes process; its **branching ratio** `lam`
is the expected number of liquidations directly caused by one liquidation. `lam < 1` is
subcritical (cascades die out), `lam -> 1` is the edge of a runaway. The paper finds two
independent estimators agreeing at `lam ~ 0.1-0.2` across seven major 2022-2025 events. The
proposed use: a risk/timing signal that de-risks as `lam` approaches 1.

## Why no code, and why this one is urgent even though it is P3

The estimator is buildable and testable on simulated Hawkes paths. The blocker is the data,
and it has an unusual property: **liquidation streams are not retroactively obtainable.**
Binance's `!forceOrder@arr` and OKX's liquidation-order endpoints are **real-time or
short-window**; there is no free historical archive. Every day this is not being recorded is
a day permanently missing from the sample.

So the correct first action is not code and not analysis. It is: **decide whether to start a
recorder.** A cheap always-on websocket archiver would cost near nothing to run and would
make the ticket answerable in a year. Not starting one means that in a year the ticket will
be exactly as unanswerable as it is today — and the paper's seven events will still be the
only evidence.

That is the recommendation this note exists to deliver. **It is a decision for the
supervisor, not something an agent should start unilaterally** (it is a standing process on
someone else's machine).

## Data contract

| Field | Requirement |
| --- | --- |
| **Axis** | liquidation event stream: `(ts, symbol, side, price, quantity)` per forced order |
| **Vendor — free, forward-only** | Binance futures websocket `!forceOrder@arr` (all symbols, real-time, **no history**); OKX `GET /api/v5/public/liquidation-orders` (short lookback). Cost: 0, but the clock starts when you start recording |
| **Vendor — historical, paid** | Coinglass / Coinalyze aggregate liquidation history (order **$30-700/mo**, verify); Amberdata (institutional). Aggregated feeds usually give **bucketed totals per interval, not individual events** — which is fatal here: a branching ratio needs the event times, and a 1-minute bucket destroys exactly the microsecond clustering the estimator reads |
| **Resolution** | millisecond timestamps, individual events. This is the requirement that rules out most affordable vendors |
| **PIT** | trivially satisfied for a recorded stream. The trap is the opposite one: an *aggregated* vendor feed backfilled and restated later is not PIT and must not be mixed with a live recording |
| **Cross-check axis** | open interest and funding rate at matching resolution, for the second ("amplification accounting") estimator the paper uses — both free from the same venues |
| **Reachable from here?** | **No.** Nothing is archived in this repo, the container has no persistent process, and the historical data does not exist for free at any price this desk should pay |

## Pre-registered decision rule

* **Sequencing (this is the actual deliverable):**
  1. **Decision:** start a liquidation recorder, or accept the ticket is unanswerable.
  2. If recording: revisit after **>= 2 stress events** with `lam` estimable. Not on a date —
     on an event count. A calendar trigger would guarantee a study of a quiet period.
  3. Only then write the estimator.
* **Family:** `perp_liquidation_branching`. **Stack: `overlay`** — this is a de-risking rule
  on an existing crypto book, so it is judged against the un-overlaid book and can never
  appear on the alpha leaderboard.
* **Validation before any trading use** (doable on simulated Hawkes paths today, no market
  data needed): the estimator must recover a known `lam` within 15% on simulated paths at
  `lam` in {0.1, 0.3, 0.6, 0.9}, and must **not** report `lam > 1` on a subcritical path.
  An estimator that cannot pass this is not worth pointing at real events.
* **Primary criterion:** the overlay must reduce realised drawdown across the recorded stress
  events **without** costing more than a naive volatility-target overlay would. As with
  qs-g6ri, the vol-target arm is mandatory: `lam` spikes when volatility spikes, so the null
  hypothesis is "this is vol-target with extra steps".
* **Sample-size honesty:** with fewer than ~5 independent cascade events, **no verdict is
  possible** and the honest report is "underpowered", not a Sharpe. This must be stated in
  advance so a two-event study is not written up as evidence.

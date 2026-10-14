# Pod AF — one NAV per rebalance in the whole-book replay (B0 twin-vs-Nautilus order gap)

Ticket **qs-2ytu.18** (bug, P1), follow-up of **qs-2ytu.10** (podAA, #745 FAIL on P3) · family
**`cn_ew_bench`** (cheap500 = podI2's benchmark basket; execution side only) · PM = Alpha Fleet.
**Engine measurement and fix, 0 alpha trials** (charter exemption). No `run_experiment` call, and
no ledger row is written.

> **Pre-registration.** This file is committed before `eval.py` runs on fornax data. The
> mechanism, the measurement, the criterion and the trial charge are fixed here and in
> `eval.py`'s constants. After the run only the "Result" section is appended.

## Why

podAA's cheap500 **B0** control (no order rule; 500 names, CNY 3.6M, OOS 2022-04-01 → 2026-07-31)
sent **48,100** orders through `BookNautilusEngine`. Its close-fill twin `share_ledger` sent
**43,051** (+11.7%). Under the CNY 5 per-order floor that became a **15.1 bps/yr** min-fee drag
gap, above the pre-registered 10 bps, and podAA failed P3.

## Mechanism (confirmed with a probe before any code change)

`_BookReplay.on_bar` recomputed `nav = cash + Σ pos × last_close` on **every** bar. Nautilus
delivers the bars of one timestamp one instrument at a time. So the NAV a name was sized off marked
the names whose bar had not arrived yet at the **previous** close, and it already included the
fees of names sized earlier on the same bar. Each name of one rebalance was sized off a different
NAV. On a book of cheap names (~14 lots each) with a common market factor, that NAV error is a
large part of a lot. Under B0 every flipped lot rounding becomes an order, and the next rebalance
usually reverses it. The twin sizes the whole row off **one** NAV marked at that row's closes.

* **Probe** `tests/probes/test_qs_2ytu_18.py`: 60 correlated cheap A-shares (1.5%/day common
  factor), rebalanced every 5 sessions. **Red on main**: order-count gap **5.7%**. The positive
  control shows the comparator flags a 1% NAV disagreement.
* **Fix** (`src/quant/backtest/book_engine.py`): the replay marks the book **once per rebalance
  timestamp**, at the first bar of that timestamp and before any of its orders, at every name's
  close at that timestamp, carried forward over a name's missing bars. All of those closes print
  at the same instant, so this has no look-ahead. It is the twin's NAV. After the fix the probe is
  exact (0 differing trades) and stays as a permanent regression guard. With 100 names and 250
  sessions the local synthetic goes from +3.2% orders and 584 / 1,940 differing (day, name) trades
  to 0 / 1,642.

## Measurement (re-run of podAA's books, unchanged)

Books, weights, bars, capital and cost are **exactly podAA's**. `eval.py` imports podAA's
`eval.py` (which imports podS's builders) and calls its `twin_view` / `nautilus_view`, so nothing
is re-implemented. The only difference from podAA's clean run (`results_zz1000.json`, fornax
`3c61d89d`) is the engine fix.

* Min-fee drag = Σ over orders of `max(0, 5 − 5 bps × order notional)`, in bps/yr of mean NAV.
  This is podAA's definition. Orders are grouped by Nautilus order id.
* Order count = podAA's `order_stats(...)["orders"]` (orders with notional > CNY 1).

## Criterion (fixed)

On **cheap500 B0**:

* **C1** `|drag_twin − drag_nautilus| ≤ 10 bps/yr`;
* **C2** `|orders_nautilus − orders_twin| / orders_twin ≤ 2%`.

**PASS** iff C1 and C2 both hold. Otherwise **FAIL**, and the death cause is the first failing
criterion.

**Reported, not judged** (declared now so they cannot be picked afterwards): cheap500 L1 / T10k
and sleeve B0 / L1 / T10k, the same two statistics. These let the PM re-read podAA's P3 on the
fixed engine. This pod does **not** re-adjudicate podAA's verdict.

## Trial charge

**0.** This is an engine-fidelity fix and measurement. Nothing is selected by outcome, and there
is no `run_experiment` call and no ledger row.

## Run

```bash
uv run python research/pods/podAF_b0_order_count/eval.py --synthetic     # offline smoke

# fornax (data lives there; the zz1000 score cache is symlinked like podAA's run)
FORNAX_DIR=workspace/zc/pods-run-podAF scripts/pod_fleet.sh deploy
FORNAX_DIR=workspace/zc/pods-run-podAF scripts/pod_fleet.sh run podAF_b0_order_count
FORNAX_DIR=workspace/zc/pods-run-podAF scripts/pod_fleet.sh collect podAF_b0_order_count
```

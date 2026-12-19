## 2026-10-14 · Whole-book engine sizes each rebalance with a single NAV (qs-2ytu.18, #755)

- **Fix (qs-2ytu.18)**: `_BookReplay.on_bar` of `BookNautilusEngine` (the `book_e2e` execution gate)
  used to recompute `nav = cash + sum(pos x last_close)` on **every bar**. Nautilus delivers the bars
  of different instruments sharing one timestamp one at a time, so an instrument whose bar had not
  yet arrived was valued at its **previous** close, and the fees of instruments sized earlier were
  already included: within one rebalance every name used a different NAV, and on a low-price,
  many-name book every whole-lot rounding flip became a superfluous order. Now each rebalance
  timestamp **freezes one NAV** at its first bar, before any order, valued at that moment's close of
  all names (forward-filled where a bar is missing), consistent with the row-by-row NAV of the
  close-fill twin `share_ledger`, with no look-ahead. **Impact**: this is the source of podAA (#745)
  cheap500 B0 having 11.7% more Nautilus orders than the twin and a 15.1 bps/yr gap in min-fee drag
  (P3 failed); re-measurement in `research/pods/podAF_b0_order_count/`. The `book_e2e` order-count /
  fee numbers of every low-price wide book need rechecking against the new engine. Probe
  `tests/probes/test_qs_2ytu_18.py` was red on main (order-count gap 5.7%) and matches fill for fill
  after the fix, so its xfail was removed and it is now a regression guard; the order-count
  tolerance of `TestOrderRuleEngineAgreement` is tightened from +/-1 to equality.

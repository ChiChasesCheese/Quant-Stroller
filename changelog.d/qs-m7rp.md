## 2026-10-13 · Whole-book execution-gate engine no longer rejects orders past the 100th on a single bar (qs-m7rp, #745)

- **Fix (qs-m7rp)**: `BookNautilusEngine` (the `book_e2e` execution gate) used Nautilus's default
  `RiskEngine`, with `max_order_submit_rate=100/00:00:01`. All orders of one rebalance of a book are
  submitted on the same bar, so from the 101st order on everything was rejected with `Exceeded
  MAX_ORDER_SUBMIT_RATE` (recorded in `skipped` only as `reason="denied"`). Only the order-submit
  rate cap is now raised, to `book_engine.BOOK_ORDER_SUBMIT_RATE` (`1000000/00:00:01`); the pre-trade
  checks (no `bypass`) and the notional cap (still unset) are unchanged. **Impact**: every
  `book_e2e` number for books wider than 100 names was measuring a book that could not express its
  own target: podAA (#745) cheap500 B0 had 28,389 orders rejected and zz1000 sleeve B0 3,756; the
  e2e numbers of podI2 (#729) and podS (#732) are affected the same way and need rechecking. Probe
  `tests/probes/test_qs_m7rp.py` went XPASS, so its xfail was removed and it is now a regression
  guard (300 names opened on a single bar, all filled, 0 rejections; positive control with 50 names
  retained).

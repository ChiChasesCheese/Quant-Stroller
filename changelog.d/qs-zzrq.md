## 2026-08-02 · Panel audit gate pushed down into the assemblers, no entry point can bypass it (qs-zzrq, #629)

- **Fix**: new `quant.data.panel.gate_assembled_panels`, which `us_ohlcv_panels` and
  `smallcap_ohlcv_panels` must pass before returning; the `ohlcv_panels` dispatcher backstops only
  the private path it assembles inline (`_raw_basket_panels`). Both assemblers gain `audit: bool =
  True`, and raw diagnostics can still switch it off explicitly.
- **While fixing, the defect turned out wider than the ticket said**: the ticket named only
  smallcap, but in fact **three** assemblers are public, directly importable functions, and
  research/ uses them that way in **16 places** (us 1 / cn 9 / smallcap 6). A hard gate installed at
  only one entry point is not a hard gate, it is that entry point's courtesy.
- **Why this one matters most**: `smallcap_ohlcv_panels` serves exactly micro-caps + a long delisting
  tail, the universe with the densest adjustment artifacts, and it previously had no gate at all.
- **Not done yet**: the four assembly tails (repair/clean each apply a different subset) are still
  four copies; that is the refactor flagged "Worth exploring" in the review, a separate matter from
  this defect (bypassing the gate), and out of scope here.

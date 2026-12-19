## 2026-08-02 · CLI regression thin shell: factor_report delegates to reports.factor_lab (qs-zadr, #629)

- **Fix**: the roughly 110 lines of F1/F3/F4/F5 that `cli.factor_report` re-wrote inline are
  replaced by one `factor_lab(close, ..., exposures=...)` call plus pure rendering, honouring the
  contract written at the top of `reports.py` ("the CLI is a THIN rendering shell, every number it
  shows is produced here").
- **The fix goes the opposite way to what the review said**: the review said the CLI "re-implemented
  the same risk model", which is inaccurate. The CLI uses `market_exposures("us.stock", ...)`, with
  real market cap + industry (a capability from #202), while `factor_lab` uses the style-only
  `style_exposures`. **The CLI version is richer**, and making it call `factor_lab` directly would be
  a **downgrade**. So `factor_lab` gains an injectable `exposures` parameter: the CLI passes in the
  richer yardstick, and **the default behaviour of the web layer is unchanged by a single word**.
- **Lesson**: "removing duplication" does not mean "delete one of the copies": first ask whether the
  two copies are the same thing.

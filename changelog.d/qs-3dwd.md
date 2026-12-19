## 2026-08-02 · Yahoo price source now defaults to total-return basis (qs-3dwd, #629)

- **Fix**: the default of `adjusted` in `YahooChartSource.__init__` flips from `False` to `True`, and
  `_SOURCE_BUILDERS["yahoo"]` now reads the `data.adjusted` config key (previously it was
  `lambda c: YahooChartSource()`, which neither adjusted by default **nor read that key**).
- **Why**: the "adjustment basis" entry of `CONTEXT.md` states that return-type research **must** be
  adjusted (the lesson of the WMT split fake crash), and both the `raw` and `eodhd` builders comply;
  Yahoo did the opposite, so all **28** construction sites in research/ were measuring price return
  while believing they measured total return, which systematically **understates total return**. And
  the same `data.adjusted: true` meaning opposite things on two vendors is a trap in itself.
- **Not one of the 28 call sites was changed.** That is the payoff of pinning the probe to the
  **default** rather than the call sites: changing the default once fixes everything downstream,
  whereas editing call sites one by one would miss the 29th.
- **The review report was inaccurate on two points here**, corrected to the facts: there are 28
  construction sites, not 32, and **0** pass `adjusted=`, not 2 (those 2 are `EODHDEODSource`);
  Yahoo **is** in `_SOURCE_BUILDERS`, so the argument that "being 'excluded' is not a gate" does not
  hold.
- The raw as-traded print is still available, but you must say `adjusted=False` **explicitly**; it
  is for auditing, the rarer side.

# fornax data cache — clean, framework-ready panels

`research/fornax_data_prep.py` turns the raw, read-only vendor data under fornax
`~/dataset` into **18 cleaned, audited, framework-ready close panels** cached at
`~/workspace/zc/quant/research/data_cache/*.parquet` (~332 MB, gitignored — big binary,
stays on fornax; regenerate rather than commit).

Regenerate (on fornax, `zc` env):

```bash
conda run -n zc python research/fornax_data_prep.py             # all markets
conda run -n zc python research/fornax_data_prep.py us fx cn    # a subset (restartable: skips existing)
```

## Cleaning rules (清洗)

The `.npz` markets (12 equity countries, FX, crypto — no framework reader existed) are
loaded as `(tickers x times)` numpy matrices and filtered **before** any DataFrame is
built (US is 51 687 x 16 778), then cached `columns=tickers, index=dates`:

- **min history** ≥ 750 valid trading days (drop names too short to test);
- **degenerate drop** — non-positive / all-NaN / zero series removed;
- **liquidity rank** — keep the top-N by median dollar volume (`close × volume`):
  US 3000, each intl country 1200, crypto 150;
- **sparse early history** — NaN cells outside a name's quoted history are preserved rather
  than forward-filled, so density < 100% is correct, not a defect.

> **The `.npz` universes are survivor-biased, and severely so.** Measured 2026-08-02 on
> `~/dataset/stock_data/us`: of the 46 657 names with >= 250 observations the last-observation
> year takes only six distinct values, all >= 2021 — no delisting in 64 years; ENRN / LEH /
> WCOM / TWTR / ATVI / SIVB / FRC are absent outright. The ticker list is the vendor's
> currently-listed snapshot back-filled through history. The preserved NaNs above are a *fill*
> rule and were previously misread as *coverage*. Usable for hedge legs and mechanism
> prototypes; **not** admissible for a cross-sectional stock-selection verdict, where the bias
> inflates results (qs-5kkj). CN A-share below is unaffected — it comes from PIT index
> membership, not from these matrices.

CN A-share reuses `cn_panel` (pre_close-adjusted, paused-dropped, PIT index-member
masked); commodities reuse the existing World-Bank parquet reader. Every panel is
sampled through `audit_bars` — **0 FAIL across all 18** (WARNs are sample-size/regime
flags on names with short membership windows, expected for universes with sparse early
history).

## Coverage (2026-07-01)

| panel | tickers | days | span | density | audit sample |
|---|--:|--:|---|--:|---|
| `cn_hs300_zz500_close` | 2006 | 5138 | 2005→2026 | 37% | OK9/WARN15/FAIL0 |
| `cn_zz1000_close` | 2781 | 2831 | 2014→2026 | 35% | OK14/WARN10/FAIL0 |
| `cn_sz50_close` | 198 | 5215 | 2005→2026 | 25% | OK10/WARN14/FAIL0 |
| `us_close` | 3000 | 16546 | 1962→2026 | 36% | OK5/WARN19/FAIL0 |
| `intl_uk_close` | 1200 | 14929 | 1968→2026 | 25% | OK9/WARN15/FAIL0 |
| `intl_de_close` | 1200 | 9910 | 1991→2026 | 39% | OK16/WARN8/FAIL0 |
| `intl_hk_close` | 1200 | 12270 | 1980→2026 | 41% | OK3/WARN21/FAIL0 |
| `intl_ca_close` | 1200 | 12007 | 1980→2026 | 33% | OK5/WARN19/FAIL0 |
| `intl_fr_close` | 1062 | 12054 | 1985→2026 | 33% | OK10/WARN14/FAIL0 |
| `intl_kr_close` | 1200 | 11970 | 1983→2026 | 40% | OK7/WARN17/FAIL0 |
| `intl_au_close` | 1200 | 11223 | 1982→2026 | 40% | OK2/WARN22/FAIL0 |
| `intl_ch_close` | 1141 | 10341 | 1987→2026 | 28% | OK12/WARN12/FAIL0 |
| `intl_nl_close` | 383 | 10642 | 1985→2026 | 31% | OK15/WARN9/FAIL0 |
| `intl_za_close` | 440 | 9754 | 1988→2026 | 40% | OK5/WARN19/FAIL0 |
| `intl_hu_close` | 43 | 7885 | 1995→2026 | 51% | OK9/WARN15/FAIL0 |
| `fx_g10_close` | 90 | 7121 | 1999→2026 | 98% | OK20/WARN4/FAIL0 |
| `crypto_liquid_close` | 150 | 6167 | 2008→2026 | 59% | OK0/WARN24/FAIL0 |
| `commodities_close` | 21 | 2187 | 1992→2026 | 29% | OK11/WARN10/FAIL0 |

Notes:
- **crypto** trips every audit WARN — the equity-tuned thresholds (`max_abs_logret=0.5`,
  staleness) flag crypto's fat tails and non-trading days; tune per-market before use, not
  a data defect.
- **us / intl** density ≈ 25–40% because full history back to the 1960s is kept while
  most liquid-today names listed later — the triangular fill is the late-listing signature,
  not missing data. It is *not* evidence of delisting coverage: see the survivor-bias warning
  above.
- panels are **adjusted close only**; OHLCV matrices exist in `~/dataset` and the loader
  can be extended to emit them (a follow-up: promote `_clean_npz_*` into a proper
  `NpzMatrixSource` DataSource adapter with tests).

## Using a panel

```python
import pandas as pd
us = pd.read_parquet("research/data_cache/us_close.parquet")  # dates x tickers, adjusted
# feed straight into a cross-sectional factor, e.g.:
from quant.alpha.cross_section import low_vol_long
weights = low_vol_long(us, lookback=60, frac=0.3)
```

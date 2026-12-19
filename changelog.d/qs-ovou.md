## 2026-10-18 · Alpaca SIP 1-minute bar event-driven archive (qs-ovou, #772)

- **New**: `quant.data.alpaca_bars` + `scripts/alpaca_archive.py` + contract
  `us.intraday_1m_alpaca`: SIP 1-minute bars for the whole US market (including small caps and
  delisted names) from 2016 (#772), pulled per (trading day, ticker) pair as research needs
  (`asof=<that day>` handles renamed/reused tickers, `adjustment=raw`), landing in
  `raw/alpaca/bars_1m/US/<yyyy>/<date>.parquet` + a `.requested.json` manifest, idempotent and
  resumable. Before this, minute bars existed only in EODHD's own lake, ~545 large caps (1m only
  ~4 months).

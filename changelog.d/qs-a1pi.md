## 2026-08-17 · IBKR FX raw-zone reader + archive (qs-a1pi, #700)

- **New**: `quant.data.raw_ib`, the IBKR raw-zone reader
  (`raw/ib/forex/<PAIR>/<1d|1h>/<MIDPOINT|BID|ASK>.parquet`): `ib_forex_bars` gives `[ts,ohlcv]` UTC
  bars (FX has no traded volume; IB's `volume=-1` sentinel is zeroed), `ib_forex_spread` gives
  per-bar `spread_bps` from BID/ASK (an input the FX cost model has been missing), and
  `ib_forex_pairs`; `IbForexSource` (`ib_fx`) is its `DataSource` shell. Archiver
  `research/ib_archive.py --tier fx`: 14 IDEALPRO spot pairs, daily bars fetched in one `30 Y`
  request, hourly bars paged by `2 Y`, resumable. (#700)
- **Note**: the fornax LAN egress lets through only overseas :443, so the IB gateway on 4000/4001 is
  unreachable (root cause recorded in `docs/reference/fornax-environments.md`); IBKR execution moved
  to chi-mini, with fornax for research/backtest only, so nothing here hooks into fornax egress.

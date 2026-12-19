## 2026-10-18 · us.intraday_1h_shared reader (qs-a1kv, #775)

- **New**: `quant.data.shared_intraday` (`shared_eodhd_root` / `shared_intraday_1h_bars` /
  `shared_intraday_1h_panels`): the xch shared EODHD hourly mirror (23.5k US stocks, from 2020-10)
  previously had a contract but no reader. Unifies UTC `ts` + New York `session_date`, drops the
  16:00 closing-quote bar, and with `adjust=True` undoes splits using the daily vendor scale
  (`raw_adjustment_scale`) of the trading day; bars without a daily reference are dropped, not
  guessed. First consumer: the Martin Luk hourly intraday-execution re-test
  (`research/martin_luk_hourly_e2e.py`, #775).

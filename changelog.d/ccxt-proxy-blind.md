## 2026-08-30 · ccxt's Session ignores HTTPS_PROXY: the crypto data and order planes go entirely blind behind a proxy (no ticket, #712)

- **Fix**: `quant.data.sources.ccxt_src.CCXTSource` and `quant.broker.ccxt_broker.CCXTBroker` now
  pass `requests_trust_env=True` when constructing the ccxt exchange. ccxt's `Exchange.trust_env`
  defaults to `False` (`ccxt/base/exchange.py:183`), and `:476` uses `requests_trust_env` to seed
  `session.trust_env`, so the `requests.Session` it builds itself **does not read**
  `HTTPS_PROXY`/`NO_PROXY`. In any environment that reaches the internet through an egress proxy
  (this repo's cloud container, CI runners, corporate networks), every call fails with
  `NetworkError`, and that error **reads like the exchange is down**, pointing the diagnosis the
  wrong way. `config/markets/crypto_perp.yaml` states that ccxt is the **only** data plane for
  `crypto.perp`, so this one break leaves the whole market without data.
- **Worth recording on its own**: it must be `requests_trust_env`, **not** `trust_env`. Lines
  `:413-414` compute the former **before** the config dict is applied, so `{"trust_env": True}`
  makes `ex.trust_env` True while `ex.session.trust_env` stays False: a spelling that looks fixed
  and is not. Measured three arms (2026-08-30, okx `fetch_ohlcv('BTC/USDT','1d',limit=3)`): bare
  construction -> NetworkError; `trust_env=True` -> **still** NetworkError;
  `requests_trust_env=True` -> OK, 3 bars. The original recon note only said "`trust_env=True` ->
  200": right direction, wrong mechanism, and following it would not have fixed anything.
- **New**: probe `tests/probes/test_ccxt_proxy_blind.py`. Its criterion is pinned to
  `session.trust_env`, which is what actually decides behaviour; zero network (repo rule: tests do
  not touch the network); includes a positive control: bare ccxt and the "looks right"
  `trust_env=True` spelling must **both still** be proxy-blind, otherwise upstream changed the
  default and this gate no longer guards anything.
- **Known gaps (honest)**: this container can only show that going through the proxy no longer
  raises NetworkError and that 3 bars come back. It **cannot** show the returned bars are correct;
  okx's timestamp convention is owned by the existing `_OPEN_STAMPED_VERIFIED_EXCHANGES` and
  `audit_bars`, unrelated to this change.

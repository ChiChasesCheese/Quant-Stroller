"""ccxt's requests Session ignores HTTPS_PROXY -- behind a proxy the whole crypto data plane goes
blind.

ADR-0012 probe. Defect: the ``ccxt.Exchange`` class attribute is ``trust_env = False``
(``ccxt/base/exchange.py:183``), and ``:476`` uses ``self.requests_trust_env`` to seed
``self.session.trust_env``. So the ``requests.Session`` that ccxt builds itself **does not read**
``HTTPS_PROXY``/``NO_PROXY``, and in any environment that reaches the internet through an egress
proxy (this repo's cloud containers, CI runners, corporate networks) every call fails with
``NetworkError`` -- an error that reads like **the exchange is down**, not like a local
configuration problem. ``config/markets/crypto_perp.yaml`` states that ccxt is the **only** data
plane of ``crypto.perp``, so when this chain breaks the whole market has no data, and the
attribution points the wrong way.

Why the criterion pins ``session.trust_env`` and not ``exchange.trust_env``: the two are **not**
the same switch, which is exactly where this probe is easiest to get wrong. ``:413-414`` computes
``requests_trust_env`` **before the config dict is applied**, so ``klass({"trust_env": True})``
makes ``ex.trust_env`` True but leaves ``ex.session.trust_env`` False -- it looks fixed and is
not. Three arms measured (2026-08-30, okx ``fetch_ohlcv('BTC/USDT','1d',limit=3)``, with
``HTTPS_PROXY`` set in the container):

===============================  ==================  ==============
construction                     session.trust_env   result
===============================  ==================  ==============
``{}`` (in-repo form pre-fix)    False               NetworkError
``{"trust_env": True}``          False               NetworkError
``{"requests_trust_env": True}`` True                OK, 3 bars
===============================  ==================  ==============

The criterion therefore measures **the attribute that actually decides behaviour**, and needs no
network (repo rule: no network in tests) -- whether the constructed Session will read the proxy
environment variables is a purely local, assertable fact.
"""

from __future__ import annotations

# `ccxt>=4.3` is a **core** dependency in pyproject, not an extra -- so no importorskip here:
# a probe that can decide on its own "I can't run today" is a permanent exemption nobody signed
# off on (ADR-0012). If ccxt cannot be installed it should be red.


def _session_trust_env(obj: object) -> bool:
    session = obj._ex.session  # type: ignore[attr-defined]
    return bool(session.trust_env)


def test_ccxt_source_session_honours_proxy_env() -> None:
    """The Session built by CCXTSource must read HTTPS_PROXY -- otherwise crypto.perp behind a proxy
    is entirely dead.
    """
    from quant.data.sources.ccxt_src import CCXTSource

    assert _session_trust_env(CCXTSource(exchange="okx")), (
        "The CCXTSource requests Session does not read proxy environment variables: behind a "
        "proxy every fetch fails with NetworkError and looks like an exchange outage. The fix is "
        "the constructor argument requests_trust_env=True (not trust_env=True -- that one does "
        "not reach the session)."
    )


def test_ccxt_broker_session_honours_proxy_env() -> None:
    """Same for the order path. Data plane up while the order plane silently fails behind a proxy is
    more dangerous than both broken together.
    """
    from quant.broker.ccxt_broker import CCXTBroker

    broker = CCXTBroker(exchange="okx", api_key="k", api_secret="s", sandbox=True)
    assert _session_trust_env(broker), (
        "The CCXTBroker requests Session does not read proxy environment variables -- see the same criterion for CCXTSource."
    )


def test_positive_control_ccxt_default_really_is_proxy_blind() -> None:
    """Positive control: the criterion must be able to catch the defect itself.

    Bare ccxt (and the "looks right" form that passes only ``trust_env``) must **still** be
    proxy-blind. If ccxt upstream ever changes the default this fails -- then the two tests above
    no longer guard anything and should be re-evaluated together with this file, rather than
    silently keeping a gate that measures nothing.
    """
    import ccxt

    assert ccxt.okx({"enableRateLimit": True}).session.trust_env is False
    assert ccxt.okx({"enableRateLimit": True, "trust_env": True}).session.trust_env is False

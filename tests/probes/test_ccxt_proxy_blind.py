"""ccxt 的 requests Session 忽略 HTTPS_PROXY —— 走代理的环境里 crypto 数据面整体失明。

ADR-0012 探针。缺陷:``ccxt.Exchange`` 的类属性 ``trust_env = False``
(``ccxt/base/exchange.py:183``),而 ``:476`` 用 ``self.requests_trust_env`` 去种
``self.session.trust_env``。于是 ccxt 自建的 ``requests.Session`` **不读**
``HTTPS_PROXY``/``NO_PROXY``,在任何靠出口代理上网的环境(本仓的云容器、CI runner、
公司网)里每一次调用都以 ``NetworkError`` 失败 —— 而那个错误读起来像是**交易所挂了**,
不像是本地配置问题。``config/markets/crypto_perp.yaml`` 写明 ccxt 是 ``crypto.perp``
**唯一**的数据面,所以这条链一断,整个市场就没有数据了,且归因方向是错的。

为什么判据钉的是 ``session.trust_env`` 而不是 ``exchange.trust_env``:两者**不是**同一个
开关,这正是这张探针最容易被写错的地方。``:413-414`` 在**配置字典被应用之前**就算好了
``requests_trust_env``,所以 ``klass({"trust_env": True})`` 会让 ``ex.trust_env`` 变 True 却
让 ``ex.session.trust_env`` 留在 False —— 看起来修好了,实际没修。实测三臂(2026-08-30,
okx ``fetch_ohlcv('BTC/USDT','1d',limit=3)``,容器内 ``HTTPS_PROXY`` 已设):

===============================  ==================  ==============
构造                             session.trust_env   结果
===============================  ==================  ==============
``{}``(修复前的仓内写法)         False               NetworkError
``{"trust_env": True}``          False               NetworkError
``{"requests_trust_env": True}`` True                OK, 3 bars
===============================  ==================  ==============

判据因此量的是**真正决定行为的那个属性**,而且不联网(仓规:测试里不许有网络)——
构造出来的 Session 是否会去读代理环境变量,是一个纯本地、可断言的事实。
"""

from __future__ import annotations

# `ccxt>=4.3` 是 pyproject 的**核心**依赖,不是 extra —— 所以这里不设 importorskip:
# 一条能自行判定「我今天跑不了」的探针,就是一张没人签过字的永久豁免(ADR-0012)。
# ccxt 装不上就该红。


def _session_trust_env(obj: object) -> bool:
    session = obj._ex.session  # type: ignore[attr-defined]
    return bool(session.trust_env)


def test_ccxt_source_session_honours_proxy_env() -> None:
    """CCXTSource 造出来的 Session 必须读 HTTPS_PROXY —— 否则代理后的 crypto.perp 全灭。"""
    from quant.data.sources.ccxt_src import CCXTSource

    assert _session_trust_env(CCXTSource(exchange="okx")), (
        "CCXTSource 的 requests Session 不读代理环境变量:走代理时每次取数都会以 "
        "NetworkError 失败,而且看起来像交易所故障。修法是构造参数 requests_trust_env=True "
        "(不是 trust_env=True —— 后者不会传到 session 上)。"
    )


def test_ccxt_broker_session_honours_proxy_env() -> None:
    """下单路径同理。数据面通而下单面在代理后静默失败,比两边一起坏更危险。"""
    from quant.broker.ccxt_broker import CCXTBroker

    broker = CCXTBroker(exchange="okx", api_key="k", api_secret="s", sandbox=True)
    assert _session_trust_env(broker), (
        "CCXTBroker 的 requests Session 不读代理环境变量 —— 见 CCXTSource 的同款判据。"
    )


def test_positive_control_ccxt_default_really_is_proxy_blind() -> None:
    """阳性对照:判据必须能抓到缺陷本身。

    裸 ccxt(以及只传 ``trust_env`` 的那种「看起来对」的写法)必须**仍然**是代理盲的。
    若哪天 ccxt 上游改了默认值,这条会失败 —— 那时上面两条就不再是在守任何东西,
    应当连同本文件一起重新评估,而不是默默留着一道量不到东西的闸。
    """
    import ccxt

    assert ccxt.okx({"enableRateLimit": True}).session.trust_env is False
    assert ccxt.okx({"enableRateLimit": True, "trust_env": True}).session.trust_env is False

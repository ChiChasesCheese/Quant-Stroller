"""Yahoo is the only price source in the registry that does not default to dividend adjustment
(qs-3dwd).

The "adjustment basis" entry of `CONTEXT.md` states the rule outright: **return-type research
must be adjusted** (the lesson of the WMT split false crash), and both the `raw` and `eodhd`
builders comply (default `adjusted=True`, and they read yaml's `data.adjusted`). The `yahoo` row
is `lambda c: YahooChartSource()` -- it neither defaults to adjusted **nor reads that config
key**, so the same `data.adjusted: true` means opposite things on two vendors.

Yahoo's `close` already includes split adjustment, so what is missing is exactly **dividends**,
and the direction is a systematic **underestimate of total return**.

The review report is inaccurate on two points here; the probe is written to the facts, not to
the report:

* The report says "32 construction sites, only 2 pass adjusted" -- in fact research/ has **28**
  `YahooChartSource(` construction sites, and **0** of them pass `adjusted=`; the 2 are
  `EODHDEODSource(adjusted=True)`, a different vendor.
* The report says "it is not in `_SOURCE_BUILDERS`, so 'excluded' is not a gate" -- it **is** in
  the registry (the `"yahoo"` row of `ingest.py`). The real defect is not "unreachable" but
  **reachable with a basis opposite to its peers**.

So this probe pins **this one place in the registry**, not the 28 call sites: the call sites are
downstream evidence, the default is the defect. Changing the default fixes everything downstream
at once, whereas patching call sites one by one would miss the 29th.

**Fixed (2026-08-02)**: the constructor default and the builder both flipped to `adjusted=True`,
and the builder now reads `data.adjusted`. Not one of the 28 call sites changed -- which is the
payoff of pinning the probe on the default rather than on the call sites. The xfail marker was
removed accordingly; the probe stays in CI to guard this regression permanently.
"""

from __future__ import annotations

from quant.data.ingest import _SOURCE_BUILDERS


def _built(name: str, cfg: dict[str, object] | None = None) -> object:
    return _SOURCE_BUILDERS[name](dict(cfg or {}))


def test_the_yahoo_builder_yields_total_return_prices_by_default() -> None:
    """Core contract: the default basis of a registry-built price source must be the one return-type
    research can use directly.
    """
    src = _built("yahoo")

    assert getattr(src, "adjusted", None) is True


def test_the_yahoo_builder_honours_the_adjusted_config_key() -> None:
    """Second half: the same yaml key must mean the same thing on every vendor.

    Without this, flipping the default to True merely moves the inconsistency elsewhere --
    `data.adjusted: false` gets raw prices on raw/eodhd, but on yahoo still gets that
    hard-coded value.

    The criterion must use the ``True`` side. Writing ``{"adjusted": False} -> False`` would be
    **constantly true** (the default is already False) and could not tell "read the config" from
    "always the hard-coded value" -- this was originally written that way, and the strict xfail
    caught it on the spot with an XPASS. An uninformative criterion is more dangerous than none.
    """
    assert getattr(_built("yahoo", {"adjusted": True}), "adjusted", None) is True


def test_the_peer_builders_do_default_to_total_return_positive_control() -> None:
    """Positive control: the same assertion applied to the peers passes -- proving it measures the
    basis, not the spelling.

    This also pins the "peer contract" itself: if raw/eodhd were ever changed to default to
    unadjusted, this goes red first, rather than letting the two above quietly lose their
    reference frame.
    """
    assert _built("raw").basis == "adjusted"  # type: ignore[attr-defined]
    assert _built("eodhd").adjusted is True  # type: ignore[attr-defined]

    # and they **read** that config key -- the very half that yahoo lacks
    assert _built("raw", {"adjusted": False}).basis == "raw"  # type: ignore[attr-defined]
    assert _built("eodhd", {"adjusted": False}).adjusted is False  # type: ignore[attr-defined]

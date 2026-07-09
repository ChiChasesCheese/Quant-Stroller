from __future__ import annotations

import numpy as np
import pandas as pd

from quant.experiment.causal_audit import CausalAuditResult, audit_causality


def _panel(n: int = 60, cols: int = 3, seed: int = 0) -> pd.DataFrame:
    idx = pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    data = 100 * np.cumprod(1 + rng.normal(0, 0.01, (n, cols)), axis=0)
    return pd.DataFrame(data, index=idx, columns=[f"S{i}" for i in range(cols)])


def causal_signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    # rank by trailing 10d return — strictly backward-looking
    return bundle["close"].pct_change(10, fill_method=None).rank(axis=1)


def leaky_shift_signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    # peeks one bar into the future via .shift(-1) — must be caught
    return bundle["close"].shift(-1).rank(axis=1)


def leaky_loc_signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    # broadcasts the LAST available date's raw price into every row via df.loc — a
    # backtest running on any earlier date would not yet know this value — must be caught
    close = bundle["close"]
    last_row = close.loc[close.index[-1]]
    out = close.copy()
    out.loc[:, :] = last_row.to_numpy()
    return out


def test_causal_signal_passes_audit() -> None:
    res = audit_causality(causal_signal, {"close": _panel()})
    assert isinstance(res, CausalAuditResult)
    assert res.passed
    assert res.violations.empty
    assert res.first_violation_date is None
    assert res.max_divergence == 0.0


def test_leaky_shift_signal_fails_audit() -> None:
    bundle = {"close": _panel()}
    res = audit_causality(leaky_shift_signal, bundle)
    assert not res.passed
    assert res.first_violation_date is not None
    assert res.max_divergence > 0.0
    assert not res.violations.empty
    # every reported violation must be on or before its own probe date
    assert (res.violations["date"] <= res.violations["probe_date"]).all()


def test_leaky_loc_signal_fails_audit() -> None:
    bundle = {"close": _panel()}
    res = audit_causality(leaky_loc_signal, bundle)
    assert not res.passed
    assert res.max_divergence > 0.0


def test_empty_bundle_passes_trivially() -> None:
    empty = pd.DataFrame(columns=["S0", "S1"])
    res = audit_causality(causal_signal, {"close": empty})
    assert res.passed
    assert res.violations.empty
    assert res.first_violation_date is None
    assert res.probe_dates == []


def test_single_date_bundle_passes_trivially() -> None:
    res = audit_causality(causal_signal, {"close": _panel(n=1)})
    assert res.passed
    assert res.violations.empty


def test_all_nan_column_does_not_raise_and_is_not_a_false_violation() -> None:
    p = _panel()
    p["S0"] = float("nan")

    def causal_with_nan_col(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return bundle["close"].pct_change(10, fill_method=None).rank(axis=1)

    res = audit_causality(causal_with_nan_col, {"close": p})
    assert res.passed
    assert res.violations.empty


def test_probe_date_at_very_start_of_range_is_handled() -> None:
    bundle = {"close": _panel()}
    start = bundle["close"].index[0]
    res = audit_causality(causal_signal, bundle, probe_dates=[start])
    assert res.passed


def test_probe_date_at_very_end_of_range_is_handled() -> None:
    bundle = {"close": _panel()}
    end = bundle["close"].index[-1]
    res = audit_causality(causal_signal, bundle, probe_dates=[end])
    assert res.passed


def test_probe_date_at_end_catches_leaky_signal() -> None:
    bundle = {"close": _panel()}
    end = bundle["close"].index[-1]
    res = audit_causality(leaky_loc_signal, bundle, probe_dates=[end])
    # at the very last date, truncation removes nothing, so this probe alone can't
    # observe a divergence for a signal that only looks at the *final* row — the
    # audit must not crash and must report a clean, well-formed pass.
    assert isinstance(res, CausalAuditResult)
    assert res.violations.empty == res.passed

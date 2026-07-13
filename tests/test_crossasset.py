"""quant.data.crossasset —— fornax 跨资产 L1->L2 loaders 的可本地测部分 + 契约。

真数据 loaders(cn_futures/options/commodities/global/fx/crypto)是 fornax-gated(读 ~/dataset),
在 fornax 上自检(``python -m quant.data.crossasset``)。这里只测不依赖 fornax 的纯逻辑
(``_npz_panel`` 的方向自适应 + 正价过滤)与模块契约。
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.data import crossasset


def _write_npz(tmp_path, arr, pairs, ts):  # type: ignore[no-untyped-def]
    np.savez(tmp_path / "a.npz", data=arr)
    (tmp_path / "pairs.txt").write_text("\n".join(pairs))
    np.save(tmp_path / "ts.npy", ts)
    return (str(tmp_path / "a.npz"), str(tmp_path / "pairs.txt"), str(tmp_path / "ts.npy"))


def test_npz_panel_dates_on_rows(tmp_path) -> None:  # type: ignore[no-untyped-def]
    ts = np.array([1_600_000_000, 1_600_086_400, 1_600_172_800])  # 3 dates (unix s)
    arr = np.array([[10.0, 20.0], [11.0, 21.0], [12.0, 22.0]])  # (dates x names)
    p, pf, tf = _write_npz(tmp_path, arr, ["AAA", "BBB"], ts)
    df = crossasset._npz_panel(p, pf, tf)
    assert df.shape == (3, 2)
    assert list(df.columns) == ["AAA", "BBB"]
    assert df.iloc[0, 0] == 10.0


def test_npz_panel_transposes_when_names_on_rows(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # array is (names x dates): loader must transpose so dates end up on the index
    ts = np.array([1_600_000_000, 1_600_086_400, 1_600_172_800])
    arr = np.array([[10.0, 11.0, 12.0], [20.0, 21.0, 22.0]])  # (2 names x 3 dates)
    p, pf, tf = _write_npz(tmp_path, arr, ["AAA", "BBB"], ts)
    df = crossasset._npz_panel(p, pf, tf)
    assert df.shape == (3, 2)  # dates x names
    assert list(df.columns) == ["AAA", "BBB"]


def test_npz_panel_filters_nonpositive(tmp_path) -> None:  # type: ignore[no-untyped-def]
    ts = np.array([1_600_000_000, 1_600_086_400])
    arr = np.array([[10.0, 0.0], [-5.0, 22.0]])  # zeros/negatives -> NaN
    p, pf, tf = _write_npz(tmp_path, arr, ["AAA", "BBB"], ts)
    df = crossasset._npz_panel(p, pf, tf)
    assert bool(np.isnan(df.iloc[0, 1]))  # 0 -> NaN
    assert bool(np.isnan(df.iloc[1, 0]))  # -5 -> NaN
    assert df.iloc[0, 0] == 10.0


def test_module_exposes_six_loaders() -> None:
    for fn in (
        "cn_futures_panel",
        "cn_options_iv_panel",
        "commodities_panel",
        "global_equity_panel",
        "fx_panel",
        "crypto_panel",
    ):
        assert callable(getattr(crossasset, fn))


def test_truncate_at_discontinuity_drops_pre_respec_history() -> None:
    """报价单位改制(单日 |ret|>100% 断点)的品种只保留最后断点之后的段。

    真实案例:FB(纤维板)2019-12-03 报价从 96.5 跳到 1412.58(+1364%,大商所改
    交易单位)——改制前的历史是另一条计价序列,直接 pct_change 会喂给闸门一根
    不可能收益。干净列必须原样保留。
    """
    from quant.data.crossasset import _truncate_at_discontinuity

    idx = pd.date_range("2019-11-28", periods=6, freq="B", tz="UTC")
    panel = pd.DataFrame(
        {
            "FB": [96.75, 96.5, 1412.58, 1373.68, 1380.0, 1390.0],
            "OK": [100.0, 101.0, 102.0, 101.5, 103.0, 104.0],
        },
        index=idx,
    )
    out = _truncate_at_discontinuity(panel)
    assert out["OK"].notna().all()  # 干净列不动
    assert out["FB"].iloc[:2].isna().all()  # 改制前 NaN
    assert out["FB"].iloc[2:].notna().all()  # 改制后保留
    rets = out.pct_change(fill_method=None)
    assert not (rets.abs() > 1.0).to_numpy().any()  # 不再有不可能收益
    assert np.isclose(out["FB"].iloc[2], 1412.58)

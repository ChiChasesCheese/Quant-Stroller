"""PIT Shenwan industry neutralization + is_st universe filter (qs-pkp)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from quant.data.cn_ashare import (
    apply_st_filter,
    cn_is_st_mask,
    cn_sw_l1_panel,
    sw_l1_sector_exposures,
)
from quant.risk.neutralize import neutralize_panel


def _idx() -> pd.DatetimeIndex:
    return pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-04"], utc=True)


def _write_industry(root: Path) -> None:
    d = root / "industry_pit"
    d.mkdir(parents=True)
    # code A switches industry on 01-03 — PIT must not leak 01-02
    pd.DataFrame(
        {
            "date": pd.to_datetime(
                [
                    "2024-01-02",
                    "2024-01-02",
                    "2024-01-03",
                    "2024-01-03",
                    "2024-01-04",
                    "2024-01-04",
                ],
                utc=True,
            ),
            "code": ["A", "B", "A", "B", "A", "B"],
            "sw_l1": ["801010", "801020", "801030", "801020", "801030", "801020"],
        }
    ).to_parquet(d / "industry_pit.parquet")


def _write_st(root: Path) -> None:
    d = root / "is_st"
    d.mkdir(parents=True)
    pd.DataFrame(
        {
            "date": pd.to_datetime(["2024-01-03", "2024-01-04"], utc=True),
            "code": ["B", "B"],
            "is_st": [True, True],
        }
    ).to_parquet(d / "is_st_2024.parquet")


def test_sw_l1_panel_is_pit(tmp_path: Path) -> None:
    _write_industry(tmp_path)
    panel = cn_sw_l1_panel(_idx(), ["A", "B"], root=tmp_path)
    assert panel.loc[_idx()[0], "A"] == "801010"
    assert panel.loc[_idx()[1], "A"] == "801030"  # switched on 01-03
    assert panel.loc[_idx()[0], "B"] == "801020"


def test_sw_l1_exposures_date_varying_and_neutralize(tmp_path: Path) -> None:
    _write_industry(tmp_path)
    industry = cn_sw_l1_panel(_idx(), ["A", "B", "C"], root=tmp_path)
    # fill C as same as B so we have 2 names per sector for OLS
    industry["C"] = industry["B"]
    expo = sw_l1_sector_exposures(industry)
    assert "sector_801010" in expo
    score = pd.DataFrame(
        {"A": [1.0, 2.0, 3.0], "B": [1.0, 1.0, 1.0], "C": [1.0, 1.0, 1.0]},
        index=_idx(),
    )
    resid = neutralize_panel(score, expo, add_intercept=True)
    # after sector+intercept residualization, cross-section mean exposure to each sector ~0
    for ts in _idx():
        if resid.loc[ts].notna().sum() < 3:
            continue
        for name, panel in expo.items():
            w = resid.loc[ts].fillna(0.0)
            e = panel.loc[ts].fillna(0.0)
            assert abs(float((w * e).sum())) < 1e-6, (ts, name)


def test_is_st_mask_and_filter(tmp_path: Path) -> None:
    _write_st(tmp_path)
    close = pd.DataFrame(
        {"A": [10.0, 11.0, 12.0], "B": [20.0, 21.0, 22.0]},
        index=_idx(),
    )
    st = cn_is_st_mask(_idx(), close.columns, root=tmp_path)
    assert not bool(st.loc[_idx()[0], "B"])
    assert bool(st.loc[_idx()[1], "B"])
    cleaned = apply_st_filter(close, st)
    assert pd.notna(cleaned.loc[_idx()[0], "B"])
    assert pd.isna(cleaned.loc[_idx()[1], "B"])
    assert pd.notna(cleaned.loc[_idx()[2], "A"])


def test_apply_st_filter_preserves_shape() -> None:
    idx = _idx()
    panel = pd.DataFrame(np.ones((3, 2)), index=idx, columns=["A", "B"])
    st = pd.DataFrame(False, index=idx, columns=["A", "B"])
    out = apply_st_filter(panel, st)
    assert out.shape == panel.shape
    assert (out == 1.0).all().all()

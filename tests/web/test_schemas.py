"""Spec for the web response schemas."""

from __future__ import annotations

from quant.web.schemas import FactorLabResponse, SeriesFrame


def test_series_frame_accepts_none_cells() -> None:
    sf = SeriesFrame(index=["2020-01-02"], series={"x": [None]})
    assert sf.series["x"] == [None]


def test_factor_lab_response_round_trips() -> None:
    payload = {
        "n_names": 3,
        "start": "2004-01-02",
        "end": "2026-06-30",
        "factor_names": ["mom", "value"],
        "summary": {"total": 1.0, "factor": 0.4, "specific": 0.6, "factor_share": 0.4},
        "deployability": {"annual_turnover": 5.0, "capacity_usd": 1.0e7},
        "decay_gate": "pass",
        "attribution_cum": {"index": ["2004-01-02"], "series": {"total": [0.0]}},
        "attribution_cum_raw": {"index": ["2004-01-02"], "series": {"total": [0.1]}},
        "by_factor": {"index": ["2004-01-02"], "series": {"mom": [0.0]}},
        "by_factor_raw": {"index": ["2004-01-02"], "series": {"mom": [0.1]}},
        "factor_cov": {"labels": ["mom", "value"], "matrix": [[1.0, 0.0], [0.0, 1.0]]},
        "factor_corr": {"labels": ["mom", "value"], "matrix": [[1.0, 0.0], [0.0, 1.0]]},
        "transient": None,
    }
    resp = FactorLabResponse.model_validate(payload)
    assert resp.n_names == 3
    assert resp.deployability.capacity_usd == 1.0e7
    assert resp.transient is None
    assert resp.factor_corr.matrix[0][0] == 1.0
    assert resp.attribution_cum_raw.series["total"] == [0.1]

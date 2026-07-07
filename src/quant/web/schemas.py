"""Typed wire contract for the web reports — source of the OpenAPI schema."""

from __future__ import annotations

from pydantic import BaseModel


class SeriesFrame(BaseModel):
    """A time-indexed set of aligned series for a line chart."""

    index: list[str]
    series: dict[str, list[float | None]]


class Heatmap(BaseModel):
    """A square labelled matrix for a heatmap."""

    labels: list[str]
    matrix: list[list[float]]


class FactorSummary(BaseModel):
    total: float
    factor: float
    specific: float
    factor_share: float | None


class Deployability(BaseModel):
    annual_turnover: float
    capacity_usd: float | None = None


class Transient(BaseModel):
    name: str
    oos_explained: float
    baseline: float


class FactorLabResponse(BaseModel):
    """The full 因子风险实验室 payload."""

    n_names: int
    start: str
    end: str
    factor_names: list[str]
    summary: FactorSummary
    deployability: Deployability
    decay_gate: str
    attribution_cum: SeriesFrame
    by_factor: SeriesFrame
    factor_cov: Heatmap
    transient: Transient | None

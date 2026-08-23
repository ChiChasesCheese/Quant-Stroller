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


class BarData(BaseModel):
    """Labelled scalars for a bar chart (e.g. the optimizer's largest-|w| names)."""

    labels: list[str]
    values: list[float]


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


class DatasetInfo(BaseModel):
    """One explorable dataset and whether this host can actually serve it."""

    id: str
    title: str
    kind: str  # "bars" | "panel" | "macro"
    available: bool
    unavailable_reason: str | None = None
    market: str | None = None


class DataCatalogResponse(BaseModel):
    datasets: list[DatasetInfo]


class SymbolEntry(BaseModel):
    symbol: str
    start: str | None = None
    end: str | None = None


class SymbolsResponse(BaseModel):
    symbols: list[SymbolEntry]


class Bar(BaseModel):
    time: str
    open: float
    high: float
    low: float
    close: float
    volume: float


class BarsJsonResponse(BaseModel):
    symbol: str
    timeframe: str
    bars: list[Bar]


class MacroResponse(BaseModel):
    """The 宏观层 payload: catalog choices + the selected-series panel + term spread."""

    available: list[str]
    panel: SeriesFrame
    term_spread: SeriesFrame | None


class MacroflowPanel(BaseModel):
    """Global liquidity monitor: the grouped feature catalog + the selected feature frame."""

    groups: dict[str, list[str]]
    panel: SeriesFrame


class MacroflowState(BaseModel):
    """Descriptive flow state: gauge readings with trailing percentile + realized flow legs.

    This is the honest half of the monitor — the predictive study is REJECT, so the page's
    job is 'where is money now / which way did it actually move', never a forecast.
    """

    asof: str
    gauges: dict[str, dict[str, object]]
    realized: list[dict[str, object]]


class MacroflowLatest(BaseModel):
    """The published rolling-OOS snapshot (empty-but-200 when nothing has been trained)."""

    run_id: str | None
    generated_at: str | None
    latest_date: str | None
    sample: dict[str, object]
    n_trials: int
    models: list[str]
    metrics: list[dict[str, object]]
    yearly_ic: dict[str, dict[str, float | None]]
    importance: dict[str, dict[str, float]]
    latest_features: dict[str, object]
    latest_predictions: dict[str, object]
    target_names: dict[str, str]
    corr: dict[str, object] | None


class Table(BaseModel):
    """A generic non-time-indexed table (``frame_to_table`` output, native JSON scalars)."""

    columns: list[str]
    rows: list[list[str | float | int | bool | None]]


class Counts(BaseModel):
    """Whole-ledger headline counts; ``passes`` spans all stacks — not attributable to
    alpha alone (see ADR-0001)."""

    runs: int
    families: int
    passes: int


class ScoreboardResponse(BaseModel):
    """The 研究记分板 payload: stack-segmented ledger + staged report + vault overview.

    ``scoreboard`` carries the ``stack`` column (alpha/overlay/book) as its first column —
    the frontend segments rows by it into three headed tables; this schema never collapses
    that into one pass count (see CONTEXT.md / ADR-0001)."""

    scoreboard: Table
    counts: Counts
    staged_report_md: str
    vault_factors: Table
    vault_strategies: Table
    vault_curves: SeriesFrame


class FindingsResponse(BaseModel):
    """The 研究结论 payload: the 8 static honest-findings rows + trailing reading-list note."""

    table: Table
    notes_md: str


class ChangelogResponse(BaseModel):
    """The 更新日志 payload: the committed ``docs/changelog.md`` verbatim, if present."""

    markdown: str
    present: bool


class EnsembleResponse(BaseModel):
    """The 信号集成优化器 payload: per-signal equity, blend weights, target book."""

    equity: SeriesFrame
    blend_weights: SeriesFrame
    target_top: BarData
    sum_w: float
    gross: float


class BacktestSummary(BaseModel):
    """Headline metrics for the SMA-crossover backtest (mirrors the Streamlit market tab)."""

    total_return: float
    cagr: float | None
    sharpe: float
    sortino: float | None
    max_drawdown: float


class BacktestResponse(BaseModel):
    """The 行情回测 payload: equity curve + summary metrics for one symbol/fast/slow."""

    equity: SeriesFrame
    summary: BacktestSummary


class DataHealthResponse(BaseModel):
    """The 数据健康 payload: one row per committed-baseline symbol + the ok count."""

    table: Table
    n_ok: int


class InsightCategory(BaseModel):
    """一个洞见分档 = 方法论的一条:找什么、为什么、值多少(tier 1 高 / 3 存档)。"""

    key: str
    label: str
    tier: int
    what_to_look_for: str
    rationale: str


class InsightsResponse(BaseModel):
    """Scout 洞见流:按日归档的分档洞见(auto:arxiv/auto:github/curated)+ 方法论本体。

    ``categories`` 是编码进 quant.scout.insights 的六档方法论——前端原样展示,
    洞见生成与人的检查读同一份定价。"""

    table: Table
    categories: list[InsightCategory]
    days: list[str]


class CatalogCounts(BaseModel):
    """Headline counts for the factor catalog; ``tested + untested == total``."""

    total: int
    tested: int
    untested: int
    passes: int
    origins: dict[str, int]


class FactorCatalogResponse(BaseModel):
    """The 因子库 payload: every factor from every loadable source, normalized + tagged,
    joined with the committed ledger's best run per family. ``skipped_sources`` reports
    sources that could not load on this host (e.g. the ta_cn ``alphas`` extra missing) —
    degraded coverage is stated, never silent."""

    table: Table
    counts: CatalogCounts
    skipped_sources: dict[str, str]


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
    attribution_cum_raw: SeriesFrame
    by_factor: SeriesFrame
    by_factor_raw: SeriesFrame
    factor_cov: Heatmap
    factor_corr: Heatmap
    transient: Transient | None


class DeskHealthResponse(BaseModel):
    """24h research-desk health bar over decay + calibration + routine alert JSONL trails."""

    hours: int
    total: int
    by_kind: dict[str, int]
    by_level: dict[str, int]
    decay_path: str
    routine_path: str
    calibration_path: str = "research/ops/calibration_alerts.jsonl"


class DecayReportView(BaseModel):
    """Wire projection of DecayReport for the desk middle column (evidence)."""

    book_id: str
    verdict: str
    who_loses: str
    next_action: str
    blocked_by: list[str] = []
    decay_ratio: float | None = None
    source: str = "decay_alerts"


class CalibrationReportView(BaseModel):
    """Wire projection of CalibrationReport for desk risk column (evidence)."""

    book_id: str
    verdict: str
    who_loses: str
    next_action: str
    blocked_by: list[str] = []
    median_ratio: float | None = None
    frac_outside_band: float | None = None
    n_periods: int = 0
    family: str | None = None
    source: str = "calibration_alerts"


class ReportCardView(BaseModel):
    """Ledger → summary card; fields aligned with DecayReport (spec §5)."""

    family: str
    verdict: str
    mechanism: str
    who_loses: str
    n_trials: int
    blocked_by: list[str]
    next_action: str


class TriageDepthView(BaseModel):
    """派生投影:triage-queue 深度 = raw - verdicts(ADR-0005 读模型)。"""

    queue_depth: int
    raw_count: int
    verdict_count: int
    verdicts_by_decision: dict[str, int]


class RecentRunView(BaseModel):
    """One jungle JSON artifact or alpha-queue ledger row (read-only)."""

    kind: str  # "jungle" | "queue"
    label: str
    family: str = ""
    verdict: str = ""
    pass_count: int = 0
    reject_count: int = 0
    path: str = ""


class PromoteFunnelView(BaseModel):
    """promote() dual-gate funnel counts projected from ledger rows (no re-run)."""

    candidates: int
    research_pass: int
    research_reject: int
    confirmed: int


class ResearchOsResponse(BaseModel):
    """研究 OS 漏斗只读投影:triage 深度 + jungle/queue 最近跑 + promote 计数。"""

    triage: TriageDepthView
    recent_runs: list[RecentRunView]
    promote: PromoteFunnelView

// Shared Recharts theming for TimeSeriesChart / AreaChart / BarChart — defined once so the
// three chart components don't each carry their own copy of the palette/grid/tooltip styling.
export type Frame = { index: string[]; series: Record<string, (number | null)[]> };

// Calm fintech ramp, blurple-led (Stripe protocol accent first).
export const CHART_COLORS: string[] = [
  "#635BFF",
  "#0EA5E9",
  "#10B981",
  "#F59E0B",
  "#8B5CF6",
  "#64748B",
];

export const CHART_GRID_STROKE = "#E3E8EE";

export const CHART_AXIS_TICK = { fontSize: 11, fill: "#6A7383" };
export const CHART_AXIS_LINE = { stroke: CHART_GRID_STROKE };

export const CHART_TOOLTIP_CONTENT_STYLE = {
  background: "#fff",
  border: "1px solid #E3E8EE",
  borderRadius: 8,
  boxShadow: "0 4px 6px rgba(50, 50, 93, 0.11), 0 1px 3px rgba(0, 0, 0, 0.08)",
  fontSize: 12,
  padding: "8px 12px",
};

export const CHART_TOOLTIP_LABEL_STYLE = {
  color: "#30313D",
  fontWeight: 600,
  marginBottom: 4,
};

export const CHART_LEGEND_STYLE = {
  fontSize: 12,
  color: "#6A7383",
};

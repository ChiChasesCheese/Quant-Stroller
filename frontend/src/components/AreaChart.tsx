import {
  Area,
  CartesianGrid,
  Legend,
  AreaChart as RechartsAreaChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  CHART_AXIS_LINE,
  CHART_AXIS_TICK,
  CHART_COLORS,
  CHART_GRID_STROKE,
  CHART_LEGEND_STYLE,
  CHART_TOOLTIP_CONTENT_STYLE,
  CHART_TOOLTIP_LABEL_STYLE,
  type Frame,
} from "./chart-theme";

export function AreaChart({ frame, height = 320 }: { frame: Frame; height?: number }) {
  const keys = Object.keys(frame.series);
  const data = frame.index.map((date, i) => {
    const row: Record<string, string | number | null> = { date };
    for (const k of keys) row[k] = frame.series[k][i];
    return row;
  });
  return (
    <ResponsiveContainer width="100%" height={height}>
      <RechartsAreaChart data={data} margin={{ top: 8, right: 16, bottom: 8, left: 0 }}>
        <CartesianGrid stroke={CHART_GRID_STROKE} vertical={false} />
        <XAxis
          dataKey="date"
          minTickGap={48}
          tick={CHART_AXIS_TICK}
          axisLine={CHART_AXIS_LINE}
          tickLine={CHART_AXIS_LINE}
        />
        <YAxis
          width={56}
          tick={CHART_AXIS_TICK}
          axisLine={CHART_AXIS_LINE}
          tickLine={CHART_AXIS_LINE}
        />
        <Tooltip
          contentStyle={CHART_TOOLTIP_CONTENT_STYLE}
          labelStyle={CHART_TOOLTIP_LABEL_STYLE}
        />
        <Legend wrapperStyle={CHART_LEGEND_STYLE} />
        {keys.map((k, i) => (
          <Area
            key={k}
            type="monotone"
            dataKey={k}
            stackId="1"
            stroke={CHART_COLORS[i % CHART_COLORS.length]}
            fill={CHART_COLORS[i % CHART_COLORS.length]}
            fillOpacity={0.16}
          />
        ))}
      </RechartsAreaChart>
    </ResponsiveContainer>
  );
}

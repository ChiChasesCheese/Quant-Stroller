import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

type Frame = { index: string[]; series: Record<string, (number | null)[]> };
const COLORS = ["#2563eb", "#dc2626", "#059669", "#d97706", "#7c3aed", "#0891b2"];

export function TimeSeriesChart({ frame, height = 320 }: { frame: Frame; height?: number }) {
  const keys = Object.keys(frame.series);
  const data = frame.index.map((date, i) => {
    const row: Record<string, string | number | null> = { date };
    for (const k of keys) row[k] = frame.series[k][i];
    return row;
  });
  return (
    <ResponsiveContainer width="100%" height={height}>
      <LineChart data={data} margin={{ top: 8, right: 16, bottom: 8, left: 0 }}>
        <CartesianGrid strokeDasharray="3 3" />
        <XAxis dataKey="date" minTickGap={48} />
        <YAxis width={56} />
        <Tooltip />
        <Legend />
        {keys.map((k, i) => (
          <Line
            key={k}
            type="monotone"
            dataKey={k}
            stroke={COLORS[i % COLORS.length]}
            dot={false}
          />
        ))}
      </LineChart>
    </ResponsiveContainer>
  );
}

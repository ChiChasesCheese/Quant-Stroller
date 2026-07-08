import {
  Bar,
  CartesianGrid,
  BarChart as RechartsBarChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

export function BarChart({
  labels,
  values,
  height = 320,
}: {
  labels: string[];
  values: number[];
  height?: number;
}) {
  const data = labels.map((l, i) => ({ name: l, value: values[i] }));
  return (
    <ResponsiveContainer width="100%" height={height}>
      <RechartsBarChart data={data} margin={{ top: 8, right: 16, bottom: 8, left: 0 }}>
        <CartesianGrid strokeDasharray="3 3" />
        <XAxis dataKey="name" minTickGap={48} />
        <YAxis width={56} />
        <Tooltip />
        <Bar dataKey="value" fill="#2563eb" />
      </RechartsBarChart>
    </ResponsiveContainer>
  );
}

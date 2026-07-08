import { Card, CardContent } from "@/components/ui/card";

export function MetricCard({
  label,
  value,
  hint,
}: {
  label: string;
  value: string;
  hint?: string;
}) {
  return (
    <Card
      title={hint}
      className="min-w-[140px] gap-1 rounded-card border border-stripe-border py-3 shadow-stripe transition-all duration-200 ease-in-out"
    >
      <CardContent className="flex flex-col gap-1 px-4">
        <div className="text-xs text-stripe-gray">{label}</div>
        <div className="tnum text-[22px] font-semibold text-stripe-slate">{value}</div>
      </CardContent>
    </Card>
  );
}

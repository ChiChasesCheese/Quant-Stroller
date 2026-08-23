import type { MacroflowStateResponse } from "../../api/client";
import { Card, CardContent, CardHeader, CardTitle } from "../../components/ui/card";

const SECTION_CARD = "rounded-card border border-stripe-border shadow-stripe";
const SECTION_TITLE = "text-sm font-semibold text-stripe-slate";

const GROUP_LABELS: Record<string, string> = {
  liquidity: "流动性水位",
  money: "货币存量",
  funding: "融资条件",
  stress: "市场压力",
};
const GROUP_ORDER = ["liquidity", "money", "funding", "stress"];

type Gauge = {
  label?: unknown;
  group?: unknown;
  unit?: unknown;
  value?: unknown;
  percentile?: unknown;
  change?: unknown;
  change_days?: unknown;
  easier?: unknown;
};

function n(v: unknown): number | null {
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

/** Compact human scale — a raw 308507849087 tells the reader nothing. */
function human(v: number | null, unit: string): string {
  if (v === null) return "—";
  const abs = Math.abs(v);
  if (unit === "pp" || unit === "index") return v.toFixed(2);
  if (abs >= 1e12) return `${(v / 1e12).toFixed(2)}T`;
  if (abs >= 1e9) return `${(v / 1e9).toFixed(2)}B`;
  if (abs >= 1e6) return `${(v / 1e6).toFixed(2)}M`;
  if (abs >= 1e3) return `${(v / 1e3).toFixed(1)}K`;
  return v.toFixed(2);
}

function signed(v: number | null, unit: string): string {
  if (v === null) return "—";
  const s = human(Math.abs(v), unit);
  return v >= 0 ? `+${s}` : `-${s}`;
}

function pct(v: number | null): string {
  return v === null ? "—" : `${Math.round(v * 100)}%`;
}

function rel(v: unknown): string {
  const x = n(v);
  if (x === null) return "—";
  return `${x >= 0 ? "+" : ""}${(x * 100).toFixed(1)}%`;
}

export function FlowState({ state }: { state: MacroflowStateResponse }) {
  const gauges = Object.entries(state.gauges ?? {}) as [string, Gauge][];
  const realized = state.realized ?? [];

  return (
    <>
      <Card className={SECTION_CARD}>
        <CardHeader>
          <CardTitle className={SECTION_TITLE}>资金现状</CardTitle>
        </CardHeader>
        <CardContent>
          <p className="mb-4 text-xs text-stripe-gray">
            截至 <span>{state.asof}</span> · 本节<strong>不预测</strong>,只描述已公布的读数;
            百分位是过去三年的滚动排名(回答"这个数算不算极端")。
          </p>
          {GROUP_ORDER.filter((grp) => gauges.some(([, g]) => g.group === grp)).map((grp) => (
            <div key={grp} className="mb-5">
              <h3 className="mb-2 text-xs font-semibold text-stripe-gray">{GROUP_LABELS[grp]}</h3>
              <div className="grid grid-cols-1 gap-x-6 gap-y-1 md:grid-cols-2 xl:grid-cols-3">
                {gauges
                  .filter(([, g]) => g.group === grp)
                  .map(([key, g]) => {
                    const easier = g.easier === null || g.easier === undefined ? null : !!g.easier;
                    const unit = String(g.unit ?? "");
                    return (
                      <div
                        key={key}
                        data-testid={`gauge-${key}`}
                        data-easier={easier === null ? "" : String(easier)}
                        className="flex items-baseline justify-between gap-2 border-b border-stripe-border py-1.5 text-sm"
                      >
                        <span className="text-stripe-gray">{String(g.label ?? key)}</span>
                        <span className="flex items-baseline gap-2 font-mono">
                          <span>{human(n(g.value), unit)}</span>
                          <span className="text-xs text-stripe-gray">{pct(n(g.percentile))}</span>
                          <span
                            className={
                              easier === null
                                ? "text-xs text-stripe-gray"
                                : easier
                                  ? "text-xs text-emerald-600"
                                  : "text-xs text-amber-600"
                            }
                          >
                            {signed(n(g.change), unit)}
                            <span className="text-stripe-gray">
                              {" "}
                              /{String(g.change_days ?? "")}d
                            </span>
                          </span>
                        </span>
                      </div>
                    );
                  })}
              </div>
            </div>
          ))}
        </CardContent>
      </Card>

      <Card className={SECTION_CARD}>
        <CardHeader>
          <CardTitle className={SECTION_TITLE}>已实现流向</CardTitle>
        </CardHeader>
        <CardContent>
          <p className="mb-3 text-xs text-stripe-gray">
            两条腿的相对收益 —— 不是流向的代理,它<strong>就是</strong>边际资金已经做出的选择,
            按价格结算。正数 = 前者赢。
          </p>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-xs text-stripe-gray">
                  <th className="py-1 pr-3">配对</th>
                  <th className="py-1 pr-3 text-right">1 个月</th>
                  <th className="py-1 pr-3 text-right">3 个月</th>
                  <th className="py-1 pr-3 text-right">12 个月</th>
                  <th className="py-1">含义</th>
                </tr>
              </thead>
              <tbody>
                {realized.map((r) => {
                  const row = r as Record<string, unknown>;
                  const key = String(row.key);
                  return (
                    <tr key={key} data-testid={`flow-${key}`}>
                      <td className="py-1 pr-3">
                        {String(row.label)}
                        <span className="ml-1 text-xs text-stripe-gray">
                          ({String(row.long_leg)}−{String(row.short_leg)})
                        </span>
                      </td>
                      <td className="py-1 pr-3 text-right font-mono">{rel(row.r_1m)}</td>
                      <td className="py-1 pr-3 text-right font-mono">{rel(row.r_3m)}</td>
                      <td className="py-1 pr-3 text-right font-mono">{rel(row.r_12m)}</td>
                      <td className="py-1 text-xs text-stripe-gray">{String(row.note ?? "")}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </CardContent>
      </Card>
    </>
  );
}

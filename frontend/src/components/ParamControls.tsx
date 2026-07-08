import type { Fit } from "../api/client";

const LOOKBACKS = [63, 126, 252];

const SELECT_CLASS =
  "rounded-card border border-stripe-border bg-white px-2 py-1 text-sm text-stripe-slate transition-all duration-200 ease-in-out focus:border-stripe-blurple focus:outline-none focus:ring-2 focus:ring-stripe-blurple/40";

export function ParamControls({
  fit,
  lookback,
  onFit,
  onLookback,
}: {
  fit: Fit;
  lookback: number;
  onFit: (f: Fit) => void;
  onLookback: (n: number) => void;
}) {
  return (
    <div className="mb-4 flex items-center gap-6">
      <label className="flex items-center gap-2 text-sm text-stripe-gray">
        风险模型拟合:
        <select className={SELECT_CLASS} value={fit} onChange={(e) => onFit(e.target.value as Fit)}>
          <option value="ols">ols</option>
          <option value="gls">gls</option>
        </select>
      </label>
      <label className="flex items-center gap-2 text-sm text-stripe-gray">
        动量 lookback:
        <select
          className={SELECT_CLASS}
          value={lookback}
          onChange={(e) => onLookback(Number(e.target.value))}
        >
          {LOOKBACKS.map((n) => (
            <option key={n} value={n}>
              {n}
            </option>
          ))}
        </select>
      </label>
    </div>
  );
}

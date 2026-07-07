import type { Fit } from "../api/client";

const LOOKBACKS = [63, 126, 252];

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
    <div style={{ display: "flex", gap: 24, alignItems: "center", marginBottom: 16 }}>
      <label>
        风险模型拟合:{" "}
        <select value={fit} onChange={(e) => onFit(e.target.value as Fit)}>
          <option value="ols">ols</option>
          <option value="gls">gls</option>
        </select>
      </label>
      <label>
        动量 lookback:{" "}
        <select value={lookback} onChange={(e) => onLookback(Number(e.target.value))}>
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

export function Heatmap({ labels, matrix }: { labels: string[]; matrix: number[][] }) {
  const maxAbs = Math.max(1e-12, ...matrix.flat().map((v) => Math.abs(v)));

  return (
    <table className="border-collapse text-xs">
      <thead>
        <tr>
          <th />
          {labels.map((l) => (
            <th
              key={l}
              className="border-b border-stripe-border px-2 py-1 text-[11px] font-medium text-stripe-gray"
            >
              {l}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {matrix.map((row, r) => (
          <tr key={labels[r]}>
            <th className="border-b border-stripe-border px-2 py-1 text-right text-[11px] font-medium text-stripe-gray">
              {labels[r]}
            </th>
            {row.map((v, c) => {
              const intensity = Math.abs(v) / maxAbs;
              const alpha = (0.06 + intensity * 0.34).toFixed(3);
              return (
                <td
                  key={labels[c]}
                  className="tnum border-b border-stripe-border px-2 py-1 text-right text-stripe-slate"
                  style={{ backgroundColor: `rgba(99, 91, 255, ${alpha})` }}
                >
                  {v.toExponential(2)}
                </td>
              );
            })}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

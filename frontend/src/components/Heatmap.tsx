export function Heatmap({ labels, matrix }: { labels: string[]; matrix: number[][] }) {
  return (
    <table style={{ borderCollapse: "collapse", fontSize: 12 }}>
      <thead>
        <tr>
          <th />
          {labels.map((l) => (
            <th key={l} style={{ padding: 4 }}>
              {l}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {matrix.map((row, r) => (
          <tr key={labels[r]}>
            <th style={{ padding: 4, textAlign: "right" }}>{labels[r]}</th>
            {row.map((v, c) => (
              <td
                key={labels[c]}
                style={{ padding: 4, textAlign: "right", fontVariantNumeric: "tabular-nums" }}
              >
                {v.toExponential(2)}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

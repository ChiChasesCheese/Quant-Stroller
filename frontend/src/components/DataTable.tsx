type Cell = string | number | boolean | null;

function formatCell(cell: Cell): string | number {
  if (cell === null) return "—";
  if (typeof cell === "boolean") return cell ? "true" : "false";
  return cell;
}

export function DataTable({ columns, rows }: { columns: string[]; rows: Cell[][] }) {
  return (
    <table style={{ borderCollapse: "collapse", fontSize: 13, width: "100%" }}>
      <thead>
        <tr>
          {columns.map((c) => (
            <th
              key={c}
              style={{ textAlign: "left", borderBottom: "1px solid #e5e7eb", padding: 6 }}
            >
              {c}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map((row, i) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: rows are plain value tuples with no stable id
          <tr key={i}>
            {row.map((cell, j) => (
              // biome-ignore lint/suspicious/noArrayIndexKey: cells are plain values with no stable id
              <td key={j} style={{ padding: 6, borderBottom: "1px solid #f3f4f6" }}>
                {formatCell(cell)}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

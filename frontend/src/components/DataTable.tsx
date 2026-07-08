import {
  type ColumnDef,
  flexRender,
  getCoreRowModel,
  type SortingState,
  useReactTable,
} from "@tanstack/react-table";
import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";
import { useMemo, useState } from "react";
import { cn } from "@/lib/utils";

type Cell = string | number | boolean | null;
type Row = Cell[];

function formatCell(cell: Cell): string {
  if (cell === null) return "—";
  if (typeof cell === "boolean") return cell ? "true" : "false";
  return String(cell);
}

// "Numeric column" = every non-null value in it is a number; drives right-align + tabular-nums.
function isNumericColumn(rows: Row[], colIndex: number): boolean {
  return rows.every((row) => {
    const value = row[colIndex];
    return value === null || typeof value === "number";
  });
}

// Plain ascending comparator, nulls unordered relative to each other.
function compareNonNull(a: Exclude<Cell, null>, b: Exclude<Cell, null>): number {
  if (typeof a === "number" && typeof b === "number") return a - b;
  return String(a).localeCompare(String(b));
}

// Sort rows by one column, nulls always pinned last regardless of direction — a null is
// "no data", not a low or high value, so it shouldn't flip to the top on a desc click.
function sortRows(rows: Row[], colIndex: number, desc: boolean): Row[] {
  return [...rows].sort((rowA, rowB) => {
    const a = rowA[colIndex];
    const b = rowB[colIndex];
    if (a === null && b === null) return 0;
    if (a === null) return 1;
    if (b === null) return -1;
    const cmp = compareNonNull(a, b);
    return desc ? -cmp : cmp;
  });
}

export function DataTable({ columns, rows }: { columns: string[]; rows: Row[] }) {
  const [sorting, setSorting] = useState<SortingState>([]);

  const sortedRows = useMemo(() => {
    const sort = sorting[0];
    if (!sort) return rows;
    return sortRows(rows, Number(sort.id), sort.desc);
  }, [rows, sorting]);

  const columnDefs = useMemo<ColumnDef<Row>[]>(
    () =>
      columns.map((label, colIndex) => ({
        id: String(colIndex),
        header: label,
        accessorFn: (row) => row[colIndex],
        sortDescFirst: false,
        meta: { numeric: isNumericColumn(rows, colIndex) },
      })),
    [columns, rows],
  );

  // Sorting is computed ourselves in sortedRows above (nulls-last needs direction-aware
  // handling TanStack's built-in comparators don't give us) — getCoreRowModel just renders
  // whatever `data` we hand it, so no getSortedRowModel is wired in.
  const table = useReactTable({
    data: sortedRows,
    columns: columnDefs,
    state: { sorting },
    onSortingChange: setSorting,
    manualSorting: true,
    getCoreRowModel: getCoreRowModel(),
  });

  return (
    <table className="w-full border-collapse text-[13px]">
      <thead>
        {table.getHeaderGroups().map((headerGroup) => (
          <tr key={headerGroup.id}>
            {headerGroup.headers.map((header) => {
              const numeric = (header.column.columnDef.meta as { numeric?: boolean } | undefined)
                ?.numeric;
              const sortDir = header.column.getIsSorted();
              const Icon =
                sortDir === "asc" ? ArrowUp : sortDir === "desc" ? ArrowDown : ArrowUpDown;
              const ariaSort =
                sortDir === "asc" ? "ascending" : sortDir === "desc" ? "descending" : "none";
              return (
                <th
                  key={header.id}
                  aria-sort={ariaSort}
                  className={cn(
                    "border-b border-stripe-border px-2 py-1.5 text-xs font-medium text-stripe-gray",
                    numeric ? "text-right" : "text-left",
                  )}
                >
                  <button
                    type="button"
                    onClick={header.column.getToggleSortingHandler()}
                    className={cn(
                      "inline-flex items-center gap-1 transition-colors duration-200 hover:text-stripe-slate",
                      numeric && "flex-row-reverse",
                    )}
                  >
                    {flexRender(header.column.columnDef.header, header.getContext())}
                    <Icon aria-hidden className="size-3.5" />
                  </button>
                </th>
              );
            })}
          </tr>
        ))}
      </thead>
      <tbody>
        {table.getRowModel().rows.map((row) => (
          <tr key={row.id} className="transition-colors duration-200 hover:bg-stripe-bg">
            {row.getVisibleCells().map((cell) => {
              const numeric = (cell.column.columnDef.meta as { numeric?: boolean } | undefined)
                ?.numeric;
              return (
                <td
                  key={cell.id}
                  className={cn(
                    "border-b border-stripe-border px-2 py-1.5 text-stripe-slate",
                    numeric && "text-right tabular-nums",
                  )}
                >
                  {formatCell(cell.getValue() as Cell)}
                </td>
              );
            })}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

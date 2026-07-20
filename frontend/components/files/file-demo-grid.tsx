import type { FileDemoResponse } from "@/lib/types";

// Read-only rendering of a file's p1 extraction (docs/frontend/specs.md's
// Files action + the reconciliation file pane) — one block per sheet/table,
// rows = table rows, columns = the union of value labels seen across rows.
// `source_cell` rides as a title tooltip since it's provenance, not content.
export function FileDemoGrid({ demo }: { demo: FileDemoResponse }) {
  if (demo.sheets.length === 0) {
    return <p className="p-4 text-sm text-muted-foreground">No sheets extracted for this file.</p>;
  }

  return (
    <div className="space-y-6">
      {demo.sheets.map((sheet, sheetIdx) => (
        <div key={sheet.sheet ?? sheetIdx}>
          <div className="mb-2 text-sm font-medium text-foreground">{sheet.sheet ?? "(sheet)"}</div>
          {sheet.tables.length === 0 ? (
            <p className="text-sm text-muted-foreground">No tables in this sheet.</p>
          ) : (
            <div className="space-y-4">
              {sheet.tables.map((table, tableIdx) => (
                <div key={tableIdx} className="overflow-auto rounded-lg border border-border">
                  {table.table_title && (
                    <div className="border-b border-border bg-muted px-2 py-1 text-xs font-medium text-muted-foreground">
                      {table.table_title}
                    </div>
                  )}
                  <table className="w-full border-collapse text-xs">
                    <thead>
                      <tr>
                        <th className="sticky left-0 border-b border-border bg-background px-2 py-1.5 text-left font-medium text-muted-foreground">
                          &nbsp;
                        </th>
                        {table.columns.map((col) => (
                          <th
                            key={col}
                            className="border-b border-border px-2 py-1.5 text-right font-medium text-muted-foreground"
                          >
                            {col}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {table.rows.map((row, rowIdx) => (
                        <tr key={row.key ?? rowIdx} className="border-b border-border/40">
                          <td className="sticky left-0 bg-background px-2 py-1 text-muted-foreground">
                            {row.key ?? "—"}
                          </td>
                          {table.columns.map((col) => {
                            const cell = row.cells[col];
                            return (
                              <td
                                key={col}
                                className="px-2 py-1 text-right tabular-nums"
                                title={cell?.source_cell ?? undefined}
                              >
                                {cell ? (cell.value_formatted ?? cell.value ?? "—") : "—"}
                              </td>
                            );
                          })}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ))}
            </div>
          )}
        </div>
      ))}
    </div>
  );
}

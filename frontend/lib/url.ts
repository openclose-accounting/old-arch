// Pure helpers for building filter links — all filter state lives in the
// URL (client-task.md Phase ②), not component state.

export type QueryParams = Record<string, string | undefined>;

function toSearchParams(params: QueryParams): URLSearchParams {
  const sp = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value) sp.set(key, value);
  }
  return sp;
}

export function hrefWithTab(params: QueryParams, tab: string): string {
  const sp = toSearchParams(params);
  sp.set("tab", tab);
  return `?${sp.toString()}`;
}

export function activeStatuses(params: QueryParams): Set<string> {
  return new Set((params.status ?? "").split(",").filter(Boolean));
}

// status is multi-select (comma-separated) per p3-spec's Case Summary segments
export function hrefTogglingStatus(params: QueryParams, value: string): string {
  const sp = toSearchParams(params);
  const current = activeStatuses(params);
  if (current.has(value)) {
    current.delete(value);
  } else {
    current.add(value);
  }
  if (current.size > 0) {
    sp.set("status", Array.from(current).join(","));
  } else {
    sp.delete("status");
  }
  return `?${sp.toString()}`;
}

// file is single-select — clicking the active file row clears it
export function hrefTogglingFile(params: QueryParams, value: string): string {
  const sp = toSearchParams(params);
  if (params.file === value) {
    sp.delete("file");
  } else {
    sp.set("file", value);
  }
  return `?${sp.toString()}`;
}

// generic single-value setter/clearer — value undefined or "" clears the key
export function hrefSettingParam(params: QueryParams, key: string, value: string | undefined): string {
  const sp = toSearchParams(params);
  if (value) {
    sp.set(key, value);
  } else {
    sp.delete(key);
  }
  return `?${sp.toString()}`;
}

// Screen 1 <-> 1b toggle ("Group by: Pattern | Measure")
export function hrefSettingGroup(params: QueryParams, group: "pattern" | "measure"): string {
  return hrefSettingParam(params, "group", group === "pattern" ? undefined : group);
}

// opens Transaction Template Information (Screen 2) for a given pattern —
// independent of Source File Demo (a permanent fixture, see hrefOpeningGrid,
// with no open/close lifecycle of its own); opening one never touches the
// other's params. Also sets `column`, the shared "currently selected
// template" signal Data List and Source File Demo both read to highlight
// their matching row/column — clicking a template anywhere keeps both in
// sync without moving Source File Demo's own file+tab selection.
export function hrefOpeningPattern(params: QueryParams, patternId: string): string {
  const sp = toSearchParams(params);
  sp.set("pattern", patternId);
  sp.set("column", patternId);
  return `?${sp.toString()}`;
}

// switches Source File Demo (Screen 2c's grid, always on screen — see
// lib/p3.ts's defaultFileTab) to a different file+tab, with a column
// pre-selected purely for highlighting — see mainSiblingGroup for why the
// grid's actual columns are derived from fileName+tab alone, never from this
// pattern. Also opens Transaction Template Information for that column when
// one is given, since selecting a template in Data List (this helper's
// caller) should show its detail sheet the same way selecting one inside
// Source File Demo does — see hrefSelectingTemplate.
export function hrefOpeningGrid(
  params: QueryParams,
  gridFile: string,
  gridTab: string,
  column?: string,
): string {
  const sp = toSearchParams(params);
  sp.set("grid_file", gridFile);
  sp.set("grid_tab", gridTab);
  if (column) {
    sp.set("column", column);
    sp.set("pattern", column);
  } else {
    sp.delete("column");
  }
  return `?${sp.toString()}`;
}

// selects a template from *within* Source File Demo (column header click) —
// opens Transaction Template Information and updates the shared `column`
// sync signal (highlight only), but never touches grid_file/grid_tab: this
// is a highlight/detail action, not a "switch which file+tab is demoed" one
// (that's hrefOpeningGrid, used only by Data List row links).
export function hrefSelectingTemplate(params: QueryParams, patternId: string): string {
  const sp = toSearchParams(params);
  sp.set("pattern", patternId);
  sp.set("column", patternId);
  return `?${sp.toString()}`;
}

// selects a specific cell within Source File Demo's grid — opens both
// Transaction Template Information (for the column's pattern) and
// Transaction Information (for that exact transaction) together in one
// detail sheet (see components/shell/detail-sheet.tsx), replacing the
// inline column/cell previews the grid used to render itself. Still never
// touches grid_file/grid_tab.
export function hrefSelectingCell(params: QueryParams, patternId: string, txnId: string): string {
  const sp = toSearchParams(params);
  sp.set("pattern", patternId);
  sp.set("column", patternId);
  sp.set("txn", txnId);
  return `?${sp.toString()}`;
}

// closes the whole combined detail sheet (both Transaction Template
// Information and Transaction Information at once) — used by both the
// sheet's backdrop click and its sticky [x close] link; neither section has
// its own close control anymore.
export function hrefClosingDetailSheet(params: QueryParams): string {
  const sp = toSearchParams(params);
  sp.delete("pattern");
  sp.delete("txn");
  return `?${sp.toString()}`;
}

// --- Phase ④: p4 recon ---
// Own param names (tie_status, not status) so switching tabs never leaves
// the other tab's filter silently applied to a value space it doesn't share.

export function activeTieStatuses(params: QueryParams): Set<string> {
  return new Set((params.tie_status ?? "").split(",").filter(Boolean));
}

export function hrefTogglingTieStatus(params: QueryParams, value: string): string {
  const sp = toSearchParams(params);
  const current = activeTieStatuses(params);
  if (current.has(value)) {
    current.delete(value);
  } else {
    current.add(value);
  }
  if (current.size > 0) {
    sp.set("tie_status", Array.from(current).join(","));
  } else {
    sp.delete("tie_status");
  }
  return `?${sp.toString()}`;
}

export function hrefOpeningTie(params: QueryParams, tieId: string): string {
  const sp = toSearchParams(params);
  sp.set("tie", tieId);
  return `?${sp.toString()}`;
}

export function hrefClosingTie(params: QueryParams): string {
  const sp = toSearchParams(params);
  sp.delete("tie");
  return `?${sp.toString()}`;
}

// --- Phase ⑤: Transaction Journey — the shared drill-down terminus,
// reachable as an overlay from any tab (not tab-scoped like pattern/tie).

export function hrefOpeningTxn(params: QueryParams, txnId: string): string {
  const sp = toSearchParams(params);
  sp.set("txn", txnId);
  return `?${sp.toString()}`;
}

// --- Phase ⑦: findings panel — like the journey overlay, reachable from
// any tab (the badge lives in the shell's tab row).

export function hrefOpeningFindings(params: QueryParams): string {
  return hrefSettingParam(params, "findings", "1");
}

export function hrefClosingFindings(params: QueryParams): string {
  return hrefSettingParam(params, "findings", undefined);
}

// --- Reconciliation tab (docs/frontend/specs.md): the file pane's file
// switcher, and the file pane's / chat column's show/hide toggles. Both are
// plain conditionally-rendered columns (not overlays), so opening/closing
// either just changes how many columns share the row — no special
// positioning.

export function hrefSelectingReconFile(params: QueryParams, file: string): string {
  return hrefSettingParam(params, "recon_file", file);
}

// file pane defaults to open (it's always been on screen), so its param is
// the inverse of chat's: absent/anything-but-"0" means open, "0" means
// closed.
export function hrefTogglingFilePane(params: QueryParams): string {
  return hrefSettingParam(params, "file_pane", params.file_pane === "0" ? undefined : "0");
}

export function hrefTogglingChat(params: QueryParams): string {
  return hrefSettingParam(params, "chat", params.chat === "1" ? undefined : "1");
}

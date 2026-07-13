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

// opens Pattern Detail (Screen 2) for a given pattern, closing any open grid
export function hrefOpeningPattern(params: QueryParams, patternId: string): string {
  const sp = toSearchParams(params);
  sp.set("pattern", patternId);
  sp.delete("grid");
  return `?${sp.toString()}`;
}

export function hrefClosingPattern(params: QueryParams): string {
  const sp = toSearchParams(params);
  sp.delete("pattern");
  return `?${sp.toString()}`;
}

// opens Screen 2c's grid, scoped to one file+tab, with a column pre-selected
export function hrefOpeningGrid(
  params: QueryParams,
  gridFile: string,
  gridTab: string,
  column?: string,
): string {
  const sp = toSearchParams(params);
  sp.set("grid_file", gridFile);
  sp.set("grid_tab", gridTab);
  if (column) sp.set("column", column);
  else sp.delete("column");
  sp.delete("pattern");
  return `?${sp.toString()}`;
}

export function hrefClosingGrid(params: QueryParams): string {
  const sp = toSearchParams(params);
  sp.delete("grid_file");
  sp.delete("grid_tab");
  sp.delete("column");
  return `?${sp.toString()}`;
}

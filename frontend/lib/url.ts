// Every sub-surface of the workspace is a URL parameter, not a route
// (spec2.md § Principles). These are the only writers of that state — a pane
// that owns its selection in component state is one that cannot be linked to,
// shared, or reached with the back button.
//
// The param set, in full:
//
//   file      which file the left pane shows
//   session   which conversation the chat pane shows
//   recon     the open ReconSheet
//   txn       the open TransactionSheet
//   audit     the open AuditSheet, as "<ref_type>:<ref_id>"
//   findings  "1" while the findings feed is expanded
//   chat      "0" collapses the chat pane (it defaults to open)
//   files     "0" collapses the file pane (it defaults to open)
//
// The old p3/p4 params (pattern, column, tie, grid_file, grid_tab, tie_status,
// recon_file) went with their components — see archive/frontend/lib/.

export type QueryParams = Record<string, string | undefined>;

function toSearchParams(params: QueryParams): URLSearchParams {
  const sp = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value) sp.set(key, value);
  }
  return sp;
}

/** Generic single-value setter/clearer — an undefined or empty value clears. */
export function hrefSettingParam(
  params: QueryParams,
  key: string,
  value: string | undefined,
): string {
  const sp = toSearchParams(params);
  if (value) sp.set(key, value);
  else sp.delete(key);
  return `?${sp.toString()}`;
}

function hrefSettingMany(params: QueryParams, next: QueryParams): string {
  const sp = toSearchParams(params);
  for (const [key, value] of Object.entries(next)) {
    if (value) sp.set(key, value);
    else sp.delete(key);
  }
  return `?${sp.toString()}`;
}

// --- panes ------------------------------------------------------------------

export function hrefSelectingFile(params: QueryParams, fileId: string): string {
  return hrefSettingParam(params, "file", fileId);
}

export function hrefSelectingSession(params: QueryParams, sessionId: string): string {
  return hrefSettingParam(params, "session", sessionId);
}

/** The chat pane defaults to open, so its param is the inverse of an overlay's:
 *  absent means visible, "0" means collapsed. */
export function hrefTogglingChat(params: QueryParams): string {
  return hrefSettingParam(params, "chat", params.chat === "0" ? undefined : "0");
}

export function isChatOpen(params: QueryParams): boolean {
  return params.chat !== "0";
}

/** Same inverse-of-an-overlay rule as chat: the file pane is the evidence, so it is
 *  visible unless explicitly collapsed. Collapsing it is what gives the workspace and
 *  chat the full width — the reason to hide a grid is to read something else. */
export function hrefTogglingFiles(params: QueryParams): string {
  return hrefSettingParam(params, "files", params.files === "0" ? undefined : "0");
}

export function isFilePaneOpen(params: QueryParams): boolean {
  return params.files !== "0";
}

// --- overlays ---------------------------------------------------------------
// At most one is open at a time, so opening any clears the others. Two stacked
// slide-overs is a state with no close affordance for the one underneath.

const OVERLAY_KEYS = { recon: undefined, txn: undefined, audit: undefined };

export function hrefOpeningRecon(params: QueryParams, reconId: string): string {
  return hrefSettingMany(params, { ...OVERLAY_KEYS, recon: reconId });
}

export function hrefOpeningTxn(params: QueryParams, txnId: string): string {
  return hrefSettingMany(params, { ...OVERLAY_KEYS, txn: txnId });
}

export function hrefOpeningAudit(params: QueryParams, refType: string, refId: string): string {
  return hrefSettingMany(params, { ...OVERLAY_KEYS, audit: `${refType}:${refId}` });
}

export function hrefClosingOverlays(params: QueryParams): string {
  return hrefSettingMany(params, OVERLAY_KEYS);
}

export function parseAuditParam(
  value: string | undefined,
): { ref_type: string; ref_id: string } | null {
  if (!value) return null;
  const idx = value.indexOf(":");
  if (idx < 1) return null;
  return { ref_type: value.slice(0, idx), ref_id: value.slice(idx + 1) };
}

/** Resolve a Reference to whichever overlay renders that kind. Returns null for
 *  ref types with no viewer yet — the caller renders a plain chip rather than a
 *  dead link. */
export function hrefForReference(
  params: QueryParams,
  ref: { ref_type: string; ref_id: string },
): string | null {
  switch (ref.ref_type) {
    case "recon":
    case "recon-plan":
      return hrefOpeningRecon(params, ref.ref_id);
    case "transaction":
      return hrefOpeningTxn(params, ref.ref_id);
    case "file":
      return hrefSelectingFile(params, ref.ref_id);
    default:
      return hrefOpeningAudit(params, ref.ref_type, ref.ref_id);
  }
}

// --- findings ---------------------------------------------------------------

export function hrefTogglingFindings(params: QueryParams): string {
  return hrefSettingParam(params, "findings", params.findings === "1" ? undefined : "1");
}

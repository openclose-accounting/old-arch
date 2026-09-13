// Every sub-surface of the workspace is a URL parameter, not a route
// (spec2.md § Principles). These are the only writers of that state — a pane
// that owns its selection in component state is one that cannot be linked to
// or shared.
//
// Params are linkable, but they are NOT history. Every href below changes
// search params on the same route, and each one is navigated with `replace`
// (see `components/workspace/param-link.tsx`) rather than pushed. Otherwise
// opening the nav, picking a chat, selecting a file and opening a sheet is
// four history entries, and Back walks backwards through pane states instead
// of leaving the case. From a case, Back returns to the case list; overlays
// are dismissed by their own close control, never by Back.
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
//   view      "data" switches the whole page to Case Data; absent is chat
//   nav       "1" opens the left nav sheet (case name, New Chat, Chats, Case Data)
//   flist     "0" collapses Case Data's file navigator (it defaults to open)
//   grid      "0" collapses Case Data's File View (it defaults to open)
//   autonav   "0" turns off hover-scroll between All Transactions and File View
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
    case "file-relationship":
      return hrefOpeningRecon(params, ref.ref_id);
    case "transaction":
      return hrefOpeningTxn(params, ref.ref_id);
    case "file":
      return hrefSelectingFile(params, ref.ref_id);
    default:
      return hrefOpeningAudit(params, ref.ref_type, ref.ref_id);
  }
}

// --- view ---------------------------------------------------------------
// The workspace has two top-level views, chosen by `view`: absent (not
// "chat") is the existing chat workspace, "data" is Case Data. Absent rather
// than an explicit default value so every link minted before this existed —
// a plain `/case/<id>` — still lands on the view it always did.

export function isCaseDataView(params: QueryParams): boolean {
  return params.view === "data";
}

/** Also closes the nav sheet — picking a destination inside it should not
 *  leave it open over whatever it just linked to. */
export function hrefOpeningCaseData(params: QueryParams): string {
  return hrefSettingMany(params, { view: "data", nav: undefined });
}

/** Back to chat, optionally switching conversation in the same step — "New
 *  Chat" and picking a session from "Chats" both land here, since either one
 *  needs `view` cleared AND `session` set, and doing that as two navigations
 *  would flash the Case Data layout between them. Also closes the nav sheet,
 *  same reasoning as `hrefOpeningCaseData`. */
export function hrefOpeningChat(params: QueryParams, sessionId?: string): string {
  return hrefSettingMany(params, { view: undefined, session: sessionId, nav: undefined });
}

// --- nav sheet ----------------------------------------------------------
// The left slide-over: case name, New Chat, Chats, Case Data up top, Case
// Settings at the bottom (spec: workspace nav). One more independent toggle
// alongside `chat`/`files` — it can be open in either top-level view.

export function isNavOpen(params: QueryParams): boolean {
  return params.nav === "1";
}

export function hrefTogglingNav(params: QueryParams): string {
  return hrefSettingParam(params, "nav", params.nav === "1" ? undefined : "1");
}

// --- case data panes ---------------------------------------------------------
// Case Data's own two collapsible edges — `flist` (the file navigator,
// `CaseDataFileList`) and `grid` (File View, the raw sheet). Same
// absent-means-open convention as `chat`/`files`: both default visible, "0"
// collapses. Named separately from `chat`/`files` on purpose, even though the
// idea is the same — those are chat-view panes, these are Case Data's, and a
// case that leaves one view with a pane hidden should not silently affect
// the other's layout too.

export function isCaseFileListOpen(params: QueryParams): boolean {
  return params.flist !== "0";
}

export function hrefTogglingCaseFileList(params: QueryParams): string {
  return hrefSettingParam(params, "flist", params.flist === "0" ? undefined : "0");
}

export function isFileViewOpen(params: QueryParams): boolean {
  return params.grid !== "0";
}

export function hrefTogglingFileView(params: QueryParams): string {
  return hrefSettingParam(params, "grid", params.grid === "0" ? undefined : "0");
}

/** Whether hovering a transaction (or a File View cell) scrolls and
 *  highlights its match on the other side. Same on-by-default convention —
 *  "0" turns it off. A reader tracing one row by hand can find the constant
 *  scrolling more distracting than helpful; this is their way out without
 *  losing the local hover cross-hair, which stays on regardless (it never
 *  moves anything, just colors the cell/row/column already under the
 *  pointer). */
export function isAutoNavOn(params: QueryParams): boolean {
  return params.autonav !== "0";
}

export function hrefTogglingAutoNav(params: QueryParams): string {
  return hrefSettingParam(params, "autonav", params.autonav === "0" ? undefined : "0");
}

// --- findings ---------------------------------------------------------------

export function hrefTogglingFindings(params: QueryParams): string {
  return hrefSettingParam(params, "findings", params.findings === "1" ? undefined : "1");
}

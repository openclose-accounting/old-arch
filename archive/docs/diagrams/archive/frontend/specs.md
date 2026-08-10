# Frontend build — nav restructure, Files action, p3-recon reconciliation tab

**Status:** proposal, not built. Companions: `docs/client/audit-ui-shared.md` (app
shell, Transaction Journey, findings feed — mostly unchanged by this doc),
`docs/p3-recon/p3-recon-spec.md` (§6 owns the three-pane reconciliation contract
this doc implements in the frontend).

## Problem

The case page (`frontend/app/case/[id]/page.tsx`) has four tabs — Overview,
Categorization, Reconciliation, Bugs — where Reconciliation renders the OLD
p4-reconciliation tie-board/exceptions/coverage UI (pre pN-vocabulary-flip
routes). Separately, the NEW p3-recon session (the live, event-driven
reconciliation agent in `docs/p3-recon/p3-recon-spec.md`) already has a working
backend (`backend/agents/orchestrator.py`, `cases/<id>/recon/`) and platform-api
routes (`/cases/{id}/p3recon/*`), with a partial, deliberately-separate frontend
route at `/case/[id]/p3recon` (plan strip + tie cards + pending questions) whose
own code comments flag the file pane and chat sheet as tracked follow-up work.
Meanwhile there's no way to just browse a client's source files and see what p1
actually extracted from one.

## Decisions

1. Tab order becomes **Overview → Reconciliation → Categorization**. Bugs is
   dropped from the nav bar; its route/component stay in the codebase, just
   unlinked.
2. Overview gets an **Actions** section; the first action is **Files** — click
   through to a list of the case's source files, click a file to see its p1
   extraction rendered as a read-only spreadsheet.
3. Reconciliation becomes the three-pane p3-recon session view spec'd in
   `p3-recon-spec.md` §6: **file pane** (left, read-only spreadsheet) ·
   **workspace** (right, plan status + tie cards) · **chat sheet** (collapsible
   overlay). This *replaces* the old tab's content; the standalone
   `/case/[id]/p3recon` route is retired (its components are reused, not
   rewritten) and the old p4 tie-board/exceptions/coverage components become
   dead code, removed.
4. Categorization tab is untouched — out of scope for this pass.

No backend endpoint currently serves a whole file's extracted content (only
per-transaction lookups exist via `journey.py`), so this also adds two small
FastAPI routes reused by both the Files action and the reconciliation file pane.

---

## Backend changes

**New `backend/client-api/clientapi/files.py`**:

| Function | Behavior |
|---|---|
| `list_case_files(case_dir) -> list[dict]` | reads `resolve_artifact(case_dir, "case")` (`p2a2/0_case.json`, confirmed byte-identical to the top-level `case.json`) for `files[]`; returns `{file, outlet, prepped}` per entry, `prepped` = whether `resolve_p1_result(case_dir, file)` exists |
| `build_file_demo(case_dir, file_name) -> dict \| None` | resolves the file's `p1/r_<stem>/3_result.json` via the existing `resolve_p1_result` (already used by `journey.py`); reshapes `sheets[].tables[].rows[]` (`{key, values: {label: {value, value_formatted, source_cell}}}`) into `{sheet, tables: [{table_title, columns, rows: [{key, cells}]}]}`, `columns` = first-seen label order, unioned across rows. Pure reshape, no new data — verified on disk that `3_result.json` already carries `value`/`value_formatted`/`source_cell` per cell, i.e. exactly the "read-only spreadsheet" shape §6 asks for. Returns `None` if the file isn't prepped. |

**`backend/client-api/clientapi/api.py`** — two new routes, following the
existing `_case_dir` / `HTTPException(404)` conventions used throughout the file:

```
GET /cases/{case_id}/files                    -> {files: [...], token}
GET /cases/{case_id}/files/{file_name}/demo    -> {file, sheets: [...], token}  (404 if not prepped)
```

---

## Frontend changes

**Types** (`frontend/lib/types.ts`): add `CaseFileRow`, `CaseFilesResponse`,
`FileDemoCell`, `FileDemoRow`, `FileDemoTable`, `FileDemoSheet`,
`FileDemoResponse` mirroring the new backend shapes (matching the file's
existing "mirrors backend response shapes" convention).

**URL helpers** (`frontend/lib/url.ts`): add `hrefSelectingReconFile` and
`hrefTogglingChat`, thin named wrappers over the existing generic
`hrefSettingParam` (matching the pattern `hrefOpeningFindings`/
`hrefClosingFindings` already use) for the reconciliation tab's `recon_file`
and `chat` params.

**Nav** (`frontend/components/shell/tab-nav.tsx`): reorder `TABS` to Overview,
Reconciliation, Categorization; remove the Bugs entry.

### Files feature (new)

- `frontend/components/files/file-demo-grid.tsx` — presentational: renders a
  `FileDemoResponse`'s sheets/tables as read-only tables (one block per
  `table_title`), cell shows `value_formatted ?? value`, `title` attribute
  carries `source_cell`. Reused by both the Files pages and the reconciliation
  file pane.
- `frontend/app/case/[id]/files/page.tsx` — server component: fetch
  `/cases/{id}/files`, list rows (file name, outlet, prepped badge), each
  linking to `/case/{id}/files/{encodeURIComponent(file)}`.
- `frontend/app/case/[id]/files/[file]/page.tsx` — server component: fetch
  `/cases/{id}/files/{file}/demo`, render via `FileDemoGrid`, back-link to the
  files list and to Overview.
- `frontend/components/overview/actions-panel.tsx` (new) — small "Actions"
  card with a "Files" link to `/case/{id}/files`; rendered in the Overview tab
  section of `case/[id]/page.tsx` alongside the existing
  `CaseSummary`/`ReconSummary`.

### Reconciliation tab rebuild

- `frontend/components/p3recon/file-pane.tsx` (new) — left pane: file-switcher
  chips (`Link`s using `hrefSelectingReconFile`, one per case file) above a
  `FileDemoGrid` for the selected file.
- `frontend/components/p3recon/chat-sheet.tsx` (new, client component) — the
  collapsible chat overlay, modeled on `components/shell/detail-sheet.tsx`'s
  slide-over shell + `freshness-banner.tsx`'s polling pattern: renders the
  initial chat tail (server-fetched `GET /p3recon/chat`), polls
  `GET /p3recon/chat?since=` every ~5s for new rows, and a text input that
  `POST`s to `/p3recon/chat` (`{event_id, ts, raw_text}`) — appends to
  `events_inbox.jsonl`; the reply/echo shows up once the orchestrator drains
  it into `chat.jsonl` on its next cycle (that lag is inherent to the
  single-writer design, not a bug to work around). Open/close state lives in
  the URL (`chat=1`), matching every other overlay in this app.
- `frontend/components/p3recon/no-recon-session.tsx` (new, tiny) — the
  existing "No p3-recon session for {id}" fallback message, moved out of the
  old page.
- `frontend/app/case/[id]/page.tsx` — reconciliation tab block:
  - fetch `session` from `/p3recon/session` (catch 404 → `NoReconSession`)
  - if present: fetch `plan`, `followups`, `/cases/{id}/files` in parallel,
    then each confirmed tie's detail (mirrors the old p3recon page's
    `Promise.all`)
  - resolve `reconFile = sp.recon_file ?? files[0]?.file`, fetch its demo
    (catch failure → `null`, `FilePane` renders an empty state)
  - fetch the chat tail once for the sheet's initial render
  - layout: `PlanStrip` header, then a two-column grid — `FilePane` (left) and
    a workspace column (right: `TieCard` list + an aside with
    `PendingQuestions` and `FindingsPanel`, both already built) — plus a
    "Chat" toggle button (`hrefTogglingChat`) in the tab header
  - `sp.chat === "1"` renders `<ChatSheet>` as a page-level overlay, same tier
    as the existing `DetailSheet`/`FindingsPanel` conditionals
  - the Overview tab's `ReconSummary` fetch/render condition narrows from
    `tab === "overview" || tab === "reconciliation"` to `tab === "overview"`
    only (it's part of the old p4 summary, kept for Overview per
    audit-ui-shared.md's "Overview = Case Summary + Recon Summary stacked",
    but no longer relevant to the rebuilt Reconciliation tab)
  - remove the reconciliation tab's usage of `TieBoard`, `ExceptionsBoard`,
    `CoverageBoard`, `TieDetail`, `applyTieFilters`, and the now-unused
    `TiesResponse`/`ExceptionsResponse`/`CoverageResponse`/`TieDetailData`
    imports
- Delete `frontend/app/case/[id]/p3recon/` (the standalone route —
  superseded)
- Delete now-dead components: `components/p4/tie-board.tsx`,
  `exceptions-board.tsx`, `coverage-board.tsx`, `tie-detail.tsx`,
  `tie-filter-chips.tsx`, `transcript-link.tsx`, `instance-value-cell.tsx`,
  and `lib/p4.ts` (verified via grep: only referenced from
  `case/[id]/page.tsx` and each other; `components/p4/recon-summary.tsx` is
  kept — still used by Overview). `lib/types.ts` is left as-is (some p4
  response types become technically unused, but `ExceptionRow`/`TieType`/
  `TieStatus`/`ResolvedFact` etc. are still load-bearing for the Transaction
  Journey panel, which is unrelated to this tab and out of scope to untangle
  here).

---

## Non-goals

- Categorization tab changes.
- Write-path actions on ties (confirm / grant-budget / scoped question
  buttons) — the chat sheet is the interactive surface for this pass;
  answering questions rides through chat's `focused_entity`/`question_id`,
  not new dedicated buttons.
- Deleting old `/recon/*` backend routes or their `lib/types.ts` shapes —
  left in place since `ReconSummary` (Overview) and the Transaction Journey
  panel still depend on adjacent types.

## Verification

- `cd frontend && npm run build` (or `npx tsc --noEmit`) to catch type errors
  from the deletions/renames.
- Start the backend and `next dev`; check against `chua-a-2026-02` (closed
  recon session, 7 confirmed ties, 2 pending questions, all 4 files prepped):
  - tab bar shows Overview / Reconciliation / Categorization, no Bugs
  - Overview → Actions → Files → file list → a file shows its p1 grid
  - Reconciliation tab renders plan strip, file pane (switch between the 4
    files), tie cards, pending questions/findings aside, and the chat sheet
    opens/closes and can send a message (202 accepted; tail may not reflect
    it without the orchestrator running — expected, not a bug)
- Also check `mike-a-2024` (no recon session) renders the `NoReconSession`
  fallback cleanly on the Reconciliation tab, and its one file still opens in
  Files.

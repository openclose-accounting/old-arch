# Frontend — the route set

**Status:** proposal. `/onboarding` is built; everything else here is not.

Supersedes `docs/frontend/specs.md`, which specs a four-tab case page against
disk-backed pipeline output. Both premises are gone: the tabs collapse to one
page, and the data moves to the per-organization Postgres described in
`notes/table2.md`.

**Scope discipline:**

- **This doc** — which routes exist, and what components each one holds. High
  level: a component's *job* and *where its data comes from*, not its props.
- `notes/table2.md` — the tables and views. **Every data source named here lives
  there**; this doc never restates a shape.
- `notes/routing.md` — tenancy. Which database a request lands in is settled
  before any component renders.
- `notes/assembler.md` — how a `Reference` becomes a record. The chat pane and
  every detail overlay are consumers of that, not re-implementations of it.
- `docs/frontend/specs.md` — **archive.** Kept for the file-pane and
  three-pane contract it worked out, which this doc carries forward.

> **Legend.** ✅ = decided · 🚩 = open, each carries an ID (`F-nn`) — index at the end.

---

## Principles

Three, and they decide most of what follows.

**One page per case.** ✅ No tabs. A case is one workspace — file on the left,
work in the middle, conversation on the right — and everything else is an
overlay or a URL parameter on that page. The old Overview / Categorization /
Reconciliation / Bugs split described four pipeline stages to a user who does
not think in pipeline stages.

**Sub-surfaces are URL parameters, not routes.** ✅ `?file=`, `?txn=`, `?recon=`,
`?chat=`, `?findings=`. This is the convention `lib/url.ts` already implements
(`hrefSettingParam`), and it is what makes every pane state shareable and
back-button-correct without a route per drill-down.

**References, not payloads.** ✅ `assembler.md`'s governing principle applies to
the frontend unchanged: a chat reply carries `{ref_type, ref_id}`, and the UI
resolves it to a card. A component that renders a reference must fetch the
record, never read a copy embedded in the message.

---

## Routes

| Route | What it is | Status |
| ----- | ---------- | ------ |
| `/` | dashboard — every case in the organization | rebuild (disk → DB) |
| `/case/[id]` | the workspace — file · work · chat | rebuild |
| `/case/new` | create a case: upload workbooks, set period and mode | **new** |
| `/settings` | organization profile, members, workspace health | **new** |
| `/onboarding` | first run — you, your organization, welcome | ✅ built |
| `/sign-in/[[...sign-in]]` · `/sign-up/[[...sign-up]]` | Clerk | **new** |
| `/api/webhooks/clerk` | route handler, not a page — keeps `users` in sync | **new** |

Seven entries, of which two are pages a user navigates between (`/` and
`/case/[id]`), three are one-time or occasional (`/case/new`, `/settings`,
`/onboarding`), and two are plumbing.

**What is deliberately absent:** any route under `/case/[id]/*`. Files,
transactions, patterns, ties, and findings were all separate routes and are all
parameters now.

---

## `/` — dashboard

The organization's cases. The first thing a signed-in user sees, and — for a
freshly onboarded organization — an empty one.

| Component | Job | Data |
| --------- | --- | ---- |
| `CaseGrid` | one card per case, the whole page body | `case_metadata` |
| `CaseCard` | case id, period, mode, and the counts that say whether it needs attention | `case_overview` view |
| `NewCaseButton` | to `/case/new` | — |
| `EmptyState` | what a brand-new organization sees. **Load-bearing**: onboarding ends here, and without a route out of it the product dead-ends | — |

`CaseCard`'s counts come from `case_overview` rather than a bespoke summary
endpoint. That view exists to be exactly this — "every non-zero count is a
pointer to something worth fetching; a zero says don't bother" — so the card
surfaces open questions, recons by phase, and defect count, and nothing that
isn't a count.

🚩 **`F-01`** — `GET /cases` currently returns directory names off disk
(`clientapi/resolve.py: list_cases`). It must become a query against
`case_metadata`, scoped by the organization resolved from the Clerk session.
Until it does, this route shows another organization's local test cases.

---

## `/case/[id]` — the workspace

The whole product. Three panes, fixed layout, no tabs.

```
┌──────────────────── CaseHeader ─────────────────────┐
├──────────────┬────────────────────┬─────────────────┤
│  FilePane    │     Workspace      │    ChatPane     │
│  (left)      │     (centre)       │    (right)      │
│              │                    │                 │
│  the source  │  what the system   │  what you and   │
│  workbook    │  has concluded     │  it said        │
└──────────────┴────────────────────┴─────────────────┘
```

The reason this layout survives the rewrite: it puts evidence, conclusion, and
conversation in view at once, so a claim in the chat can be checked against the
cell it came from without navigating. That property is what is being kept — not
the fact that reconciliation happened to be the first thing rendered in it.

### Header

| Component | Job | Data |
| --------- | --- | ---- |
| `CaseHeader` | case id, period, mode; the counts strip | `case_metadata`, `case_overview` |
| `CaseSwitcher` | move between cases without going back to `/` | `case_metadata` |
| `SessionSwitcher` | a case has **many** sessions; this picks which conversation is open | `session_metadata` |

`SessionSwitcher` is new and easy to miss: `session_metadata` is a real table
with a `phase` (`active-last-24-hr` / `inactive` / `deleted`), and Bucket 4 is
scoped to one session. Without a switcher the UI silently pins to one and the
rest are unreachable.

### Left — `FilePane`

| Component | Job | Data |
| --------- | --- | ---- |
| `FileSwitcher` | one chip per file; sets `?file=` | `file_profiles` |
| `FileDemoGrid` | the file as a read-only spreadsheet — value, formatted value, source cell | `case_all_transactions` |
| `CellHighlight` | highlight the cells a selected recon or reference points at | the selection in `?recon=` / `?txn=` |

`FileDemoGrid` is the one component carried over from `specs.md` intact. Its
shape was verified against real extraction output and it already renders
`value` / `value_formatted` / `source_cell` per cell — which is what makes
`CellHighlight` possible at all.

🚩 **`F-04`** — `CellHighlight` is blocked. `dashboard.md` `P-01` records that
nothing mints `file_id`, so `column_ref` and `cell_ref` cannot be resolved, and
a reference to a cell has nothing to point at. The pane works without it; the
highlight is what waits.

### Centre — `Workspace`

Where the system's conclusions live. **Not recon-specific**, though
reconciliation is the only kind of work that exists today.

| Component | Job | Data |
| --------- | --- | ---- |
| `PlanStrip` | the plan and its phase, across the case | `recon_plan` |
| `ReconCard` | one reconciliation: what it compares, the verdict, the residual days | `recon_data`, `recon_data_results`, `recon_data_report` view |
| `QuestionCard` | an open question the agent needs answered before it can proceed; answering routes through chat | `questions` where `status = 'open'` |
| `FindingsFeed` | the chronological "what has been concluded" feed | `orch_findings_log` view |
| `NoteList` | corrections and user input appended to a record | `append_note_accrued` |

`FindingsFeed` reads `orch_findings_log` rather than assembling its own history.
That view already unions recon results, working notes, and append notes into one
ordered feed with a `restates` pointer — a later reading of the same reference.
Rebuilding that client-side would be a second implementation of "what changed",
and the view's own note is explicit that a contradiction between rounds *is*
information, not something to collapse.

`QuestionCard` has no answer form. Answering is a chat turn with
`answers_question` set, because that is how the schema models it — a `turns` row,
not a mutation on `questions`. The card links into the composer.

### Right — `ChatPane`

| Component | Job | Data |
| --------- | --- | ---- |
| `TurnList` | the conversation, oldest to newest | `turns` |
| `ReplyBubble` | an assistant turn's prose | `orch_submitTo_user.reply` |
| `StreamingReply` | the reply as it arrives, rendered progressively | `orch_submitTo_user_streamingchunks` |
| `ReferenceChips` | the reply's `references[]` as clickable chips → the matching overlay | `orch_submitTo_user."references"` |
| `MentionComposer` | write a turn; `@` a record to attach a reference | writes `turns` (`type = 'user'`) |
| `CompactionBanner` | marks where the verbatim tail begins | `chat_compaction` |

`StreamingReply` and `ReplyBubble` are the same content at two lifecycles —
the chunks table is the append-only source and `reply` is its stored fold. The
pane renders chunks while a reply is open and the folded `reply` once it closes;
it must not concatenate chunks for a closed reply, since the fold is what the
critic passed.

🚩 **`F-03`** — the transport is unchosen. `routing.md` `T-05` rules out
`LISTEN`/`NOTIFY` on Neon (scale-to-zero kills listeners, pooled connections
can't do session features), so progressive rendering is polling or SSE over the
chunks table. ~200 chunks in ten seconds for one reply is the number to design
against.

### Overlays

Same tier as each other, all URL-driven, at most one open.

| Overlay | Opened by | Data |
| ------- | --------- | ---- |
| `TransactionSheet` | `?txn=` — a transaction chip anywhere | `case_all_transactions`, `transaction_group` |
| `ReconSheet` | `?recon=` — a `ReconCard` or a reference chip | `recon_data`, `recon_data_results` |
| `AuditSheet` | `?audit=` — "how do you know that" on any record | `audit_trail` view |

`AuditSheet` is new and cheap: `audit_trail` is already a view unioning every
`created_at` + `by_entity` in the schema, precisely so that "who did what when"
needs no separate log. Exposing it is a table render.

---

## `/case/new` — create a case

**The gap that matters most.** The database ships empty, no backfill is planned,
and nothing else in the product creates a case. Onboarding currently ends on a
dashboard with nothing on it.

| Component | Job | Data |
| --------- | --- | ---- |
| `UploadDropzone` | the workbooks | writes `file_profiles` |
| `CaseDetailsForm` | case id, mode (`accounting` \| `tax`), period start/end | writes `case_metadata` |
| `FileOutletTable` | per-file outlet assignment — nullable, CCR has none | `file_profiles.outlet` |
| `ExtractionProgress` | p1 running over each uploaded file | `file_profiles` presence per file |

🚩 **`F-02`** — this route is blocked on the backend refactor, not on design.
p1 extraction is a CLI script today; it has to become a function the API can
call before `ExtractionProgress` has anything to report. That is step 1 of the
backend work already agreed.

---

## `/settings`

| Component | Job | Data |
| --------- | --- | ---- |
| `OrganizationForm` | the name | control plane `organizations.name` |
| `OrganizationProfileForm` | entity type, country, client notes | `organization_metadata` |
| `MemberList` | who is in this organization | `users` + Clerk |
| `WorkspaceHealth` | schema version, provisioning status — read-only | control plane `organization_databases` |

Note the split: the organization's **name** lives in the control plane, and its
**profile** lives in the tenant database. `organization_metadata` has no name
column, by design — one is routing metadata, the other is case metadata, and
they are written through different paths. Two forms, not one, so the boundary
stays visible.

`MemberList` is read-only until invites exist. `users` is a projection of Clerk
and nothing here writes it.

---

## `/sign-in` · `/sign-up`

Clerk's catch-all components, nothing else. They exist because `proxy.ts` must
start protecting routes once onboarding is live, and a protected route needs a
destination to bounce to. Today `clerkMiddleware()` gates nothing and the header
buttons open modals.

---

## `/api/webhooks/clerk`

A route handler, not a page. Clerk owns identity; `users` is a projection of it
(`table2.md` B1), and `PgStore.ingest_raw` is the seam that projection arrives
through.

| Event | Effect |
| ----- | ------ |
| `user.created` · `user.updated` | upsert `users` |
| `organizationMembership.created` | mint the `usr-NNN` id, insert `users` |
| `user.deleted` | tombstone — never a hard delete |

Without this, a name changed in Clerk never reaches the tenant database and a
second member invited to an organization has no row to be attributed to.

---

## Deleted

Removed outright, not archived — these are components, and the pipeline output
they render is going away with them.

| Path | Why |
| ---- | --- |
| `app/case/[id]/files/` · `files/[file]/` | `FilePane` + `?file=` |
| `app/case/[id]/txn/[txnId]/` | `TransactionSheet` + `?txn=` |
| `components/shell/tab-nav.tsx` | no tabs |
| `components/bugs/*` | defects are findings in the feed, not a board |
| `components/p4/recon-summary.tsx` | last of the old p4 summary; `CaseHeader` replaces it |
| `components/overview/actions-panel.tsx` | existed only to reach the deleted files route |

**Archived, not migrated** — moved under `archive/frontend/` with their
structure intact:

| Path | Why |
| ---- | --- |
| `components/p3/*` | categorization was never built under the new architecture. The registry work it referenced stays; this UI does not follow it. |
| `components/journey/*` | depends on `components/p3`, and the journey panel's job is now split between `TransactionSheet` and `AuditSheet` |
| `docs/frontend/specs.md` | superseded by this doc |

**Kept, load-bearing:** `components/files/file-demo-grid.tsx` (what `FilePane`
renders), `components/shell/case-switcher.tsx`, `components/shell/detail-sheet.tsx`
(the overlay shell every sheet above reuses), and `lib/url.ts`.

---

## Backend contract

The frontend is built; most of what it calls is not. `lib/api/*` is the
specification of these endpoints — a mismatch is a backend bug, not a frontend
one, because the frontend's shapes come from `table2.md` and the backend's
current ones come from disk.

**Exists and correct:**

| Endpoint | Serves |
| -------- | ------ |
| `POST /onboarding/organizations` · `GET /onboarding/status` | the wizard |

**Exists, wrong shape** — these serve disk-backed pipeline output and must be
re-pointed at the tenant database:

| Endpoint | Was | Must become |
| -------- | --- | ----------- |
| `GET /cases` | `{cases: string[]}` from directory names | `{cases: CaseRow[]}` from `case_metadata` + `case_overview` |
| `GET /cases/{id}/files` | `{file, outlet, prepped}` from `case.json` | `file_profiles` rows, keyed by `file_id` |
| `GET /cases/{id}/files/{file}/demo` | reshaped `3_result.json` | same shape, from `case_all_transactions` |
| `GET /cases/{id}/transactions/{txn}` | journey join over disk artifacts | `case_all_transactions` + its notes |

**Missing entirely:**

| Endpoint | Reads / writes |
| -------- | -------------- |
| `GET /cases/{id}` | `case_metadata` + `case_overview` |
| `POST /cases` | `case_metadata` + `file_profiles`, then kicks p1 (`F-02`) |
| `GET /cases/{id}/sessions` · `POST` | `session_metadata` |
| `GET /cases/{id}/workspace` | `recon_plan` + `recon_data_report` |
| `GET /cases/{id}/recons/{id}` | `recon_data` + `recon_data_results` |
| `GET /cases/{id}/questions` | `questions` |
| `GET /cases/{id}/findings` | `orch_findings_log` |
| `GET /cases/{id}/notes` | `append_note_accrued` |
| `GET /cases/{id}/audit` | `audit_trail` |
| `GET /…/sessions/{sid}/chat` | `turns` + `orch_submitTo_user` + `chat_compaction` |
| `GET /…/sessions/{sid}/chat/streaming` | `orch_submitTo_user_streamingchunks` |
| `POST /…/sessions/{sid}/turns` | writes `turns` (`type='user'`), then enqueues |
| `GET /settings` · `PATCH /settings/organization` | control plane + `organization_metadata` + `users` |
| `POST /webhooks/clerk` | `users` via `PgStore.ingest_raw` |

Every case-scoped call carries `X-Clerk-Organization-Id`. The backend resolves it
through `routing.store_for()` and fails closed — there is no default
organization, and an unscoped case query is the one failure `T-01` exists to make
structurally impossible.

## Flag index — open items only

| ID | Where | Open question |
| -- | ----- | ------------- |
| `F-01` | `/` | `GET /cases` still lists directories off disk; must query `case_metadata` scoped to the resolved organization |
| `F-02` | `/case/new` | blocked on p1 becoming a callable function rather than a CLI script |
| `F-03` | `ChatPane` | streaming transport — polling or SSE, given `T-05` rules out `LISTEN`/`NOTIFY` |
| `F-04` | `FilePane` | `CellHighlight` blocked by `dashboard.md` `P-01` — nothing mints `file_id`, so cell references don't resolve |
| `F-05` | `Workspace` | the centre pane is specified around reconciliation because that is the only work that exists. What a second kind of work does to this layout is untested |

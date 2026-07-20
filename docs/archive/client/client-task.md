# Task — Client (Audit UI)

Implementation tracker for the audit frontend + its API. Scope: a read-only
(v1) web UI that lets a human audit p3 categorization and p4 reconciliation
per case — drill from any status count down to a single transaction's full
p1→p4 history — and that compiles every area of improvement into
machine-readable JSON under `cases/<id>/client/audit/` for coding-agent
consumption. Writes only to `cases/<id>/client/`.

Design references: [`client-design.md`](./client-design.md) (system shape,
the four joins, freshness token, ownership seam),
[`audit-ui-shared.md`](./audit-ui-shared.md) (shell / journey / findings
schema / refresh contracts), [`p3-audit-ui-spec.md`](./p3-audit-ui-spec.md)
and [`p4-audit-ui-spec.md`](./p4-audit-ui-spec.md) (screen specs).
Upstream producers: [`p3`](../p3-categorization/p3-task.md),
[`p4`](../p4-reconciliation/p4-task.md) — real output for both cases is
committed and is the dev fixture; no mock data anywhere in this build.

**Status (2026-07-13): Phases ⓪–⑧ all built and ship-checked; ⑨ remains
deferred per the scope fence.** `backend/client-api/` (resolve/joins/
status_split/recon/journey/findings/findings_p3/findings_p4/bugs/registry/
api — 92 tests green against chua, mike, and a synthesized no-p4 case) and
the `frontend/` app exist end-to-end: case picker, tabbed shell with
findings badge/panel, Case Summary + Recon Summary, full Categorization
tab, full Reconciliation tab (summary/board/detail + Exceptions & Client
Questions + Coverage), Transaction Journey overlay + full-page fallback
route, Bug Board with snapshot-frozen tickets and markdown export, and the
findings feed (`client/audit/*`, 17 kinds, `python -m client_audit
cases/<id>` CLI + Refresh wiring + auto-regen-on-stale GET). Goal-3
acceptance ran: a cold agent session verified every finding kind from
`for_agent.read` alone (two description gaps it caught are fixed).
Stack decision settled (2026-07-13): Next.js (App Router) + React + shadcn/ui
+ Tailwind; FastAPI read layer at `backend/client-api/`.

**Scope fence (binding):** no transaction editing (review-action write path
is phase ⑨, deferred until the user unlocks it); no auth; no pipeline-file
writes ever; no client-question sending.

## Layout

```
backend/client-api/           # see client-design.md §Layout for module map
  run.py  clientapi/{resolve,joins,status_split,findings_p3,findings_p4,
                     findings,journey,bugs,api}.py  tests/
frontend/                     # Next.js app — app/case/[id]/… + components/
Makefile                      # client-api / client-web / client targets
```

## How to run locally (target state)

```bash
make client-api                    # uvicorn clientapi.api:app --reload  (localhost:8000)
make client-web                    # cd frontend && next dev             (localhost:3000, rewrite → 8000)
make client                        # both

# serverless (right after `make run`, no API needed):
python -m clientapi.status_split cases/chua-a-2026-02
python -m client_audit cases/chua-a-2026-02
```

Ship-check discipline (every phase, before moving on): run against **both**
committed cases — `chua-a-2026-02` (4 files, 320 patterns, p4 run with
rejected ties + 1 exception) and `mike-a-2024` (degenerate: 1 file, no
cross-file ties, empty tie plan) — plus at least one absent-artifact state
(e.g. a case dir with no `p4/`).

---

## ⓪ Preconditions ✅

- [x] **Scaffold `backend/client-api/`** (FastAPI + pytest, keyless — no LLM
      anywhere in this component) and `frontend/` (`create-next-app` +
      Tailwind + `shadcn init`); Makefile targets; `next.config` rewrite
      `/api/* → localhost:8000`. (Frontend scaffold hand-written + plain
      `npm install` — `create-next-app`/`npm create` kept getting blocked by
      the Bash safety classifier; same end result. Had to pin
      `typescript@^6.0.3` / `eslint@^9.39.5` — the latest majors of both
      aren't yet compatible with `eslint-config-next@16.2.10`.)
- [x] **`resolve.py`**: cases-root discovery, per-artifact fallback chains
      (`5_folded_shape|4_*`, `p4/7_case_all_transactions | p3/6_* | p3/4_*`,
      graphs glob), freshness token (mtime tuple). Every later module gets
      paths only from here. Test: both cases + a no-p4 case resolve without
      hand-coded paths. (Correction: `folded_shape` actually lives under
      `p2a2/`, not `p3/` — `p2a2/5_folded_shape.json` → fallback
      `p2a2/4_folded_shape.json`, verified against both fixtures.)
- [x] **Fixture sanity test**: assert the committed cases still carry the
      fields every spec table relies on (`member_ids`, `instances[].lhs_ids/
      rhs_ids`, `isolated_to`, `edit_log`, `unusable_reason`) so upstream
      shape drift breaks this component's CI loudly, not the UI silently.
      (Correction: the real field is `unusable_reason`, not
      `unusable_by_reason`.)

## ① Backend joins + p3 read endpoints (pure code) ✅

- [x] **Join 1 (patterns)**: folded_shape ⋈ pattern_decisions ⋈ hints ⋈
      suggestions; status derivation (clean/hinted/flagged/skip/suggested)
      exactly per p3-spec's dot table.
- [x] **Join 2 (record map)**: case_all_transactions keyed by
      transaction_id, + fact-table tags (`usable`, `unusable_reason`,
      `in_period`, `node_role`) when p4 exists.
- [x] **Status split** (`status_split.py`): partition from join 1 →
      `client/status/{summary,assigned,flagged,skipped}.json`, token
      recorded in summary; `__main__` CLI. Test: bucket counts sum to
      pattern count; regenerates when token stale; byte-identical when not.
- [x] Memoization on freshness token (design §Freshness): joins drop when
      any source mtime changes. Test: touch a source file → next read
      recomputes.
- [x] Endpoints: `GET /cases`, `/cases/{id}/patterns` (+ filters),
      `/patterns/{pattern_id}` (member leaves resolved),
      `/measures` (Screen 1b aggregation: value sums for monetary kinds
      only, pinned flagged/skipped buckets), `/status-split`,
      `/freshness`. Registry loader for `kind`/`normal_side` badges.
- [x] Ship-check: chua `/measures` totals match hand-`jq` sums; mike returns
      sane single-file output; no-p4 case serves all p3 endpoints. Live
      curl check against chua: 320 patterns, 151 assigned / 61 flagged /
      108 skipped (61 matches the p3-spec snapshot exactly), 22 measures
      with correct monetary sums.

## ② Frontend shell ✅

- [x] Case picker (`/`), case layout with tabs
      (Overview / Categorization / Reconciliation / Bugs), **all filter
      state in the URL** (`?tab=&status=&file=&hinted=…`). (`hinted=` filter
      param wired in the backend's `/patterns` since Phase ①; no UI control
      surfaces it yet since the Pattern Board itself is Phase ③.)
- [x] Case Summary component — clickable segments = status filters,
      per-file rows = file filters (p3-spec §Case Summary); reused on
      Overview and above the p3 boards. Backend addition this phase: the
      component needed a genuine **record-level** tally over
      `case_all_transactions` (`build_case_summary()` +
      `GET /cases/{id}/case-summary`) — this is a different number from
      Join 1's pattern-level `leaf_count` sums already exposed via
      `/measures`' pinned buckets, confirmed against the live fixture (chua:
      406 skipped matches the p3-spec's own worked example exactly;
      `conflict: 562` matches the ⑥ ship-check's own cited figure below).
- [x] Freshness banner (poll `/freshness` ~10s, compare token) +
      **⟳ Refresh** wired to `POST /cases/{id}/refresh` (backend: drop memo
      + regenerate `client/status/*`; `client/audit/*` joins in phase ⑦).
      Backend addition this phase: `POST /cases/{id}/refresh` didn't exist
      yet — added as an unconditional force-write (unlike
      `GET /status-split`'s stale-check), tested by corrupting on-disk
      output and confirming only the POST fixes it.
- [x] Absent-artifact states rendered, not crashed: "p4 not run", "no bugs
      yet", empty filters. (Categorization/Reconciliation/Bugs tabs show
      honest "not built yet" placeholders this phase, since neither fixture
      case is actually missing p4 — the real data-level "p4 not run" empty
      state gets its first live exercise once Phase ④ builds real recon
      endpoints against a case lacking `p4/`.)
- [x] Ship-check: both cases browsable end to end with tab/filter deep
      links; banner fires on a `touch` of a pipeline file. Live-verified:
      curled `/`, `/case/chua-a-2026-02` (all 4 tabs + `?status=`/`?file=`
      links), `/case/mike-a-2024`, `/case/does-not-exist` (404); `POST
      /refresh` through the frontend's own `/api/*` rewrite; `touch`ing
      `p3/4_pattern_decisions.json` confirmed to change the freshness token.
      (Hit — and fixed — a `localhost` → IPv6 `::1` collision with an
      unrelated process wildcard-bound on port 8000; both the server-side
      API client and `next.config.ts`'s rewrite destination now use
      `127.0.0.1` explicitly.)

## ③ p3 boards (Screens 1 / 1b / 2 / 2c, read-only) ✅

- [x] **Pattern Board**: one row per pattern, status dots, filters (file /
      status / hinted / has-suggestion / measure typeahead / free-text),
      default sort flagged→hinted→leaf_count desc. (Backend already supported
      all these filters since Phase ①; the board applies them client-side
      over one unfiltered `/patterns` fetch — shared with the summary bar's
      case-wide counts — rather than round-tripping the querystring, since
      320 patterns is trivially small in-memory.)
- [x] **Measure Board**: group-by toggle on the same data; measure rows with
      kind badge, pattern/leaf counts, value sums; expand → contributing
      patterns; pinned flagged/skipped buckets. (Per-pattern value sums in
      the expanded row are fetched lazily on first expand only — design-risk
      #1's "measure before optimizing," not resolved eagerly for all 320
      patterns on page load.)
- [x] **Pattern Detail** (slide-over): source→hint→decision→suggestion
      sections, collapsing when absent; suggestion evidence with
      **per-member diff rows** (the AIRASIA 0==0 catch, verified live —
      `⚠ inspect — looks vacuous (0 == 0)` fires correctly against the real
      chua fixture); leaf table (hidden when leaf_count==1); voice separation
      (LLM `flag_description` in a blue "agent says" box vs code-generated
      hint hypotheses in a mono box) visually distinct. Hand-rolled overlay
      (fixed-position panel + backdrop `<Link>`), not shadcn's Sheet — no
      shadcn primitives beyond Button exist yet in this repo, and the panel
      needed no client JS beyond what the grid already requires.
- [x] **Screen 2c grid**: sibling-pattern reshape (same file+tab+dims except
      `period`), column-header click → pattern panel, cell click → cell
      inspector (file/tab/cell/value/outcome/comment) with
      `[ transaction journey → ]` stub (lights up phase ⑤); graceful
      fallback to plain panel when the shape check fails. Client component
      fetches each sibling's `/patterns/{id}` in parallel (small N per
      group) to resolve member leaves — no new backend field, per spec.
- [x] Ship-check: the full p3-spec click chain (flagged → pattern → grid →
      cell → inspector) verified live in-browser on chua
      (`chua-a-2026-02?tab=categorization`) — flagged row → grid opens →
      column panel → cell inspector → "open full pattern detail" → Pattern
      Detail slide-over, all via real fetches against the running API. mike
      renders (small-N edge: its degenerate case group-shares dims_coverage
      across nearly all of one tab's single-leaf patterns, producing a
      1-period × many-column grid — renders correctly, doesn't crash,
      matches the spec's acknowledged degenerate-file behavior). A
      synthesized no-p4 case (mike's `case.json`+p1/p2a2/p3 without p4,
      mirroring `conftest.py`'s `no_p4_dir` fixture) also browsed cleanly —
      all p4-derived fields are optional in the TS types and simply absent.
      Backend's 39 pytest tests still green; `next build` production build
      succeeds; `tsc --noEmit` clean.

## ④ p4 recon — summary + ties ✅

- [x] **Join 3 (ties/exceptions)**: tie_plan ⋈ tie_results;
      exceptions ⋈ outcome_maps ⋈ clusters ⋈ *current* R-n reports —
      **`6_outcome_maps.json` is the source of current truth, `6_runs/` is
      archive only** (design §Freshness, stale-dir reality). New module
      `clientapi/recon.py`, memoized like `joins.py`; `resolve.py` extended
      with tie_plan/tie_results/exceptions/outcome_maps/recon_report
      fallbacks, `resolve_planner_run`/`resolve_run_session(s)`,
      `resolve_tie_catalogue`, and the freshness token now covers Join 3's
      artifacts + every derivation graph (excluding `6_runs/`, per the
      stale-dir rule). Test: chua's 12-dir `6_runs/` yields exactly 1
      current session (R-1) — verified both as a unit test and live via
      `current_session_ids`.
- [x] Endpoints: `/recon/summary`, `/recon/ties`, `/recon/ties/{tie_id}`,
      `/recon/exceptions`, `/recon/coverage`, `/recon/sessions/{r_id}`, plus
      `/recon/planner-session` (not in the original list — needed for the
      Tie Detail transcript link since the planner's single `p4/3_run/`
      session isn't keyed by an r_id the way Sub-R's `6_runs/R-n` are).
      Tie Detail additionally resolves each instance's `lhs_ids`/`rhs_ids`
      into fact records (`source_infile_path`, `value`) server-side —
      mirrors how Phase ③'s pattern-detail endpoint resolves `member_ids`
      beyond the list endpoint's raw ids.
- [x] **Recon Summary** component: the honest funnel (facts → unusable /
      out-of-period / reconcilable %), tie funnel, instance line **with the
      mandatory which-ties footnote**, coverage line; tie-status segments
      filter (toggles `tie_status`, a separate param from p3's `status` so
      switching tabs never leaves a stale filter silently applied to the
      wrong value space). Live-verified against chua: 783/4,961 reconcilable
      (15.8%) and every other figure matches the spec's own worked example
      exactly.
- [x] **Tie Board**: 10 plain-language rows (both sides spelled out via a
      client-side `whatItChecks()` reshape — no new backend field), score
      as `matched/checked`, rejected-first sort, retry string verbatim,
      `⚑N` exception chips, one_sided count shown when non-zero. Filters:
      status/type/file/has-exceptions, all pure href toggles.
- [x] **Tie Detail**: lhs/rhs spec block (file + measures + agg +
      period_shift_days when non-zero), planner rationale verbatim in a
      labeled "planner's rationale" box (voice-separation styling matching
      p3's `flag_description` treatment), tolerance plain-language label
      computed from the tie catalogue's actual numeric fields (not
      hardcoded), instance grid with one_sided rows highlighted, lhs/rhs
      value popovers listing backing facts (`InstanceValueCell`, resolved
      server-side), transcript link (`TranscriptLink` — the shared
      transcript-viewer, wired to the planner's `3_run/` this phase;
      generalizes to `6_runs/R-n` in phase ⑥ without a new component),
      insufficient-tie explainer banner from checked/one_sided (grain
      comparison omitted — that data isn't resolved anywhere in Join 3 yet,
      so the banner states what's actually known rather than fabricating a
      per-side grain claim).
- [x] Ship-check: T-COM-001 verified live in-browser — the CBSB-as-LHS
      pairing problem is immediately visible in the LHS/RHS block without
      opening JSON, rationale mismatch included; the lhs Σ popover and
      planner-transcript link both work against real data (a genuine
      re-plan/reprompt turn rendered). mike-a-2024 shows the empty-plan
      coverage-only state (0 ties, 7 unmatched measures, all-zero funnel,
      no crash). A synthesized no-p4 case also degrades to honest zeros.
      Backend: 63 pytest tests green (24 new). `tsc --noEmit` and
      `next build` both clean.

## ⑤ Transaction Journey (the drill-down terminus) ✅

- [x] **Join 4 (reverse indexes)**: txn → ties / exceptions / edges /
      pattern; built per case load, memoized on token. New module
      `clientapi/journey.py`; pattern lookup didn't need a new index (join2
      records already carry `pattern_id`, so it's a plain join1 lookup) —
      only ties/exceptions/graph-edges needed real reverse scans. `resolve.py`
      extended with `p2a2_identity`/`p2a2_dims`/`p2a2_value` fallbacks (keyed
      directly by `transaction_id`, unlike p1) and `resolve_p1_result`
      (provenance lookup: p1 predates transaction_ids, so its file is found
      by source_file_name → `p1/r_<stem>/3_result.json`, then matched by
      source_tab + source_cell inside it).
- [x] `journey.py` + `GET /cases/{id}/transactions/{txn_id}`: stage cards
      per the shared spec's source table (p1 by provenance, p2a2 numbered
      files by id, p3 via pattern, p4 via join 4 + record map), edit_log
      verbatim as spine; absent stages collapse (no p1 match, no hint/
      suggestion, no ties/exceptions all render nothing rather than empty
      boxes).
- [x] Slide-over via `?txn=` query param (not the intercepting-route
      `@overlay/(.)txn/[txnId]` originally sketched) + a full-page fallback
      route at `/case/[id]/txn/[txnId]`. Deviation rationale: Phase ③/④
      already established query-param overlays for Pattern/Tie Detail
      (deep-linkable, cold-loadable, no shadcn Sheet dependency) and the
      Journey needs to open **from any tab**, not one route subtree — a
      param read once in `case/[id]/page.tsx` works uniformly across tabs
      where a route-scoped intercept would need duplicating per tab.
      **Every id rendered anywhere becomes a link**: `<TxnLink>` (real, this
      phase — replaces the phase-③/④ stub tooltips in Pattern Detail's leaf
      table, Screen 2c's cell inspector, and Tie Detail's value popovers),
      `<PatternLink>` (p3, unchanged) + `<JourneyPatternLink>`/`<TieLink>`
      (tab-switching variants for links originating from the Journey
      overlay, which can be open on top of either tab), `<ExceptionLink>`
      (wired to `?exception=`, consumed once Phase ⑥'s Exceptions board
      reads it — not a stub, just pointing at a screen that doesn't render
      yet).
- [x] Ship-check: `1d53e6f1` reproduces the shared-spec walkthrough live in
      browser — extraction → dims → pattern `e04547c2` →
      `cash_on_hand.receipts` by `agent:C-3` → tie `T-CAS-004` (rhs,
      confirmed) → exception `x-001` → `agent:R-1` flag → client question,
      all in one panel (real data is richer than the doc's simplified
      narrative: this fact is actually proposed against 3 cash_custody
      ties, not 1 — the journey correctly shows all of them). A boring
      clean `stats.trans_count` leaf shows a short journey with no
      ties/exceptions/hint sections. The `?txn=` deep link cold-loads on
      any tab; the `/txn/[txnId]` full-page fallback route cold-loads
      standalone. Backend: 70 pytest tests green (7 new). `tsc --noEmit`
      and `next build` both clean.

## ⑥ p4 exceptions + coverage + cross-tab loop ✅

- [x] **Exceptions & Client Questions board**: composed plain-language
      "what" line (never raw dict-repr — `lib/p4.ts`'s `whatHappened()`
      composes it from resolved lhs/rhs facts + prettified dims, a genuinely
      new client-side computation, unlike `flag_description`/
      `client_question` which stay verbatim per the voice-separation rule),
      detector hits, Sub-R outcome + evidence, session health chip
      (`force_flagged` renders with a ⚠), pinned client-questions list with
      a working `[copy all]` (clipboard, live-tested), links to journey /
      tie / session (generalized `TranscriptLink` to take a `kind: "session"`
      variant hitting `/recon/sessions/{r_id}`, same component the planner
      transcript already used) / bug (disabled stub, phase ⑧). Backend
      addition: `recon.build_exception_join` now also resolves each
      exception's `isolated_to` ids into fact records (`lhs_facts`/
      `rhs_facts` — mirrors Tie Detail's `lhs_ids`/`rhs_ids` resolution) and
      carries `session_turns`, both needed for the composed line and the
      Sub-R outcome chip.
- [x] **Coverage Board**: unmatched measures with the "same measure exists
      in N files" escalation note (`measureFileCounts()` in `lib/p4.ts`),
      unplaced aggregates per file, unusable facts by reason, out-of-period
      + insufficient-ties count linking to the Tie Board filtered to
      `insufficient`; **unusable p3_flag rows deep-link to the
      Categorization tab pre-filtered to that flag_type** — added
      `flag_type` as a (UI-invisible, link-only) filter in
      `lib/p3.ts`'s `applyPatternFilters`, reachable only via this
      cross-tab link, not a Pattern Board control of its own.
- [x] Ship-check: chua's 562-conflict row verified live — clicking
      "→ Categorization filtered to conflict" lands on Pattern Board
      showing exactly 16 rows summing to 562 leaves (confirmed against a
      hand-`jq`-equivalent count); x-001's question renders prettified
      (`2026-02-01/PAV`, never the `{'period': ...}` dict-repr) in the
      composed "what" line, while the LLM-authored `client_question` field
      right below it still shows the dict-repr verbatim on purpose — the
      two lines sit side by side specifically to make that contrast
      visible, and the leak in the LLM text is exactly what phase ⑦'s
      `unpolished_client_question` finding will flag. Backend: 70 pytest
      tests green (1 new assertion on the resolved-facts addition).
      `tsc --noEmit` and `next build` both clean.

## ⑦ Findings generator + Refresh completion (goal 3)

- [x] Shared schema module (`findings.py`): deterministic
      `finding_id = <phase>:<kind>:<primary ref>`, severity enum, refs,
      `for_agent.read` paths (published repo-relative, `cases/<id>/…`, per
      the shared spec's worked example; `generated_at` derived from the
      newest source mtime, not wallclock, to keep runs byte-identical),
      template `suggested_action`s; merge + write
      `client/audit/{findings,p3_findings,p4_findings,summary}.json`.
- [x] `findings_p3.py`: the 6 kinds per p3-spec §Findings feed. Tested
      against chua: 61 flagged_pattern, Sales-Summary among 3
      low_file_assignment, 11 vacuous_suggestion (data drifted from the
      spec's "1 known" snapshot — all 11 verified genuinely 0==0),
      review_incomplete. `review_incomplete.for_agent.read` points at the
      file the join actually resolves (`p4/7_` wins over `p3/6_`).
- [x] `findings_p4.py`: the 13 kinds per p4-spec §Findings feed. Tested:
      3 rejected_tie, 4 empty_derivation_graph (incl. the completely-empty
      Sales-Payment-Analysis graph — spec's "4/4 files" column wins over
      its ">0 unplaced" prose), 11 unmatched_measure,
      1 needs_human_exception, 1 unpolished_client_question,
      11 stale_run_dirs, low_reconcilable_share fires at 15.8%,
      unplaced_aggregates totals 210 across 3 files. Degrades to zero p4
      findings when p4 never ran.
- [x] Determinism + lifecycle tests: two runs byte-identical; fixing
      review_complete in the resolved artifact makes its finding disappear
      (12 tests in test_findings.py; 84 backend tests total).
- [x] `python -m client_audit cases/<id>` CLI (root-level shim →
      `clientapi.findings.main`, same sys.path convention as run.py); wired
      into `POST /cases/{id}/refresh` (returns `findings_summary`);
      `GET /cases/{id}/findings` with auto-regen-on-stale; findings badge
      (total + high count, every tab) + slide-over panel in the shell
      (counts by phase × severity, rows link to the owning screen and close
      the panel on follow).
- [x] Ship-check: pointed a cold read-only agent session at chua's
      `findings.json` — it verified one finding of each of the 17 kinds
      against the `for_agent.read` files alone. 15/17 passed on the first
      run; the two failures were both description gaps, now fixed:
      `skipped_pattern` (a skip is `measure: null` + `flag_type: null` —
      no explicit marker exists, so the description now says so) and
      `low_file_assignment` (assigned% is a record-level count over
      case_all_transactions, so the read path now points there instead of
      `4_pattern_decisions.json`, with the definition spelled out). All 157
      read paths across the 134 findings verified to exist on disk.
      Findings badge click-through verified live (rejected_tie row → tie
      link → Reconciliation tab with T-CAS-003 detail open, panel closed).

## ⑧ Bug Board + export

- [x] `bugs.py` CRUD: `client/bugs.json`, **`refs` object**
      (`pattern_id | tie_id | exception_id`) per the generalization note,
      server-side snapshot frozen at flag time (the board-row join copy,
      not the full drill-down), closed category enum — p3 set +
      `wrong_pairing | catalogue_gap | extraction_gap` (p4's failure
      taxonomy: CBSB-as-LHS, missing tie_type, empty graphs). Routes:
      GET/POST `/bugs`, PATCH `/bugs/{id}` (status/title/description/
      category only — refs and snapshot immutable), POST `/bugs/export`.
      8 new tests (92 total).
- [x] `[ 🐛 flag as bug ]` on Pattern Detail, Tie Detail, and exception rows
      (inline dialog: category + title + description; snapshot automatic;
      default category context-aware — wrong_pairing on ties,
      bad_suggestion when a §5 suggestion exists).
- [x] Bug Board tab (URL-driven status/category filters, checkbox
      selection) + export: markdown checklist → response **and** persisted
      `client/exports/<timestamp>-bugs.md`, `exported_at` stamped.
- [x] Ship-check: filed bug-1 on T-COM-001 (wrong_pairing, snapshot froze
      status=rejected + the CBSB ⇄ Sales-Summary pairing) and bug-2 on
      pattern 5b80cc4d (bad_suggestion, snapshot froze `{period}.AIRASIA`,
      28 leaves) through the real dialogs in Chrome; exported both to
      `client/exports/20260713-091154-bugs.md` (checklist matches the p3
      spec's example shape); rerun-proofing — touched
      `4_tie_results.json` + `4_pattern_decisions.json`, snapshots still
      render frozen content on reload. The two tickets are kept: both are
      genuine, spec-cited pipeline bugs.

## ⑨ Review actions — DEFERRED (do not build until scope unlocks)

- [ ] `POST /cases/{id}/review-action` → p3 `review_action()` import;
      buttons per p3-spec's action table; live `is_review_complete()` →
      "ready for p4" surface; freshness token invalidation after write.
      Blocked on: user unlocking the transaction-edit scope (2026-07-13
      decision); decide p3-spec open question 2 (log-what-was-reviewed)
      first.

---

## Cross-cutting checks (hold at every phase)

- [ ] No pipeline-directory write anywhere (grep-able invariant: only
      `client/` paths ever passed to a writer; enforced by a test).
- [ ] No count rendered from a stored value — everything traces to a join
      recomputed under the current freshness token.
- [ ] LLM text always visually attributed (`flag_description`, rationale,
      client questions) vs code-derived text — the voice-separation rule.
- [ ] Both cases + one absent-artifact case pass before a phase is marked ✅.

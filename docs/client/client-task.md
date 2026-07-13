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

**Status: not started — specs and design approved as proposals, nothing
built.** Stack decision settled (2026-07-13): Next.js (App Router) + React +
shadcn/ui + Tailwind; FastAPI read layer at `backend/client-api/`.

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

## ⓪ Preconditions

- [ ] **Scaffold `backend/client-api/`** (FastAPI + pytest, keyless — no LLM
      anywhere in this component) and `frontend/` (`create-next-app` +
      Tailwind + `shadcn init`); Makefile targets; `next.config` rewrite
      `/api/* → localhost:8000`.
- [ ] **`resolve.py`**: cases-root discovery, per-artifact fallback chains
      (`5_folded_shape|4_*`, `p4/7_case_all_transactions | p3/6_* | p3/4_*`,
      graphs glob), freshness token (mtime tuple). Every later module gets
      paths only from here. Test: both cases + a no-p4 case resolve without
      hand-coded paths.
- [ ] **Fixture sanity test**: assert the committed cases still carry the
      fields every spec table relies on (`member_ids`, `instances[].lhs_ids/
      rhs_ids`, `isolated_to`, `edit_log`, `unusable_by_reason`) so upstream
      shape drift breaks this component's CI loudly, not the UI silently.

## ① Backend joins + p3 read endpoints (pure code)

- [ ] **Join 1 (patterns)**: folded_shape ⋈ pattern_decisions ⋈ hints ⋈
      suggestions; status derivation (clean/hinted/flagged/skip/suggested)
      exactly per p3-spec's dot table.
- [ ] **Join 2 (record map)**: case_all_transactions keyed by
      transaction_id, + fact-table tags (`usable`, `unusable_reason`,
      `in_period`, `node_role`) when p4 exists.
- [ ] **Status split** (`status_split.py`): partition from join 1 →
      `client/status/{summary,assigned,flagged,skipped}.json`, token
      recorded in summary; `__main__` CLI. Test: bucket counts sum to
      pattern count; regenerates when token stale; byte-identical when not.
- [ ] Memoization on freshness token (design §Freshness): joins drop when
      any source mtime changes. Test: touch a source file → next read
      recomputes.
- [ ] Endpoints: `GET /cases`, `/cases/{id}/patterns` (+ filters),
      `/patterns/{pattern_id}` (member leaves resolved),
      `/measures` (Screen 1b aggregation: value sums for monetary kinds
      only, pinned flagged/skipped buckets), `/status-split`,
      `/freshness`. Registry loader for `kind`/`normal_side` badges.
- [ ] Ship-check: chua `/measures` totals match hand-`jq` sums; mike returns
      sane single-file output; no-p4 case serves all p3 endpoints.

## ② Frontend shell

- [ ] Case picker (`/`), case layout with tabs
      (Overview / Categorization / Reconciliation / Bugs), **all filter
      state in the URL** (`?tab=&status=&file=&hinted=…`).
- [ ] Case Summary component — clickable segments = status filters,
      per-file rows = file filters (p3-spec §Case Summary); reused on
      Overview and above the p3 boards.
- [ ] Freshness banner (poll `/freshness` ~10s, compare token) +
      **⟳ Refresh** wired to `POST /cases/{id}/refresh` (backend: drop memo
      + regenerate `client/status/*`; `client/audit/*` joins in phase ⑦).
- [ ] Absent-artifact states rendered, not crashed: "p4 not run", "no bugs
      yet", empty filters.
- [ ] Ship-check: both cases browsable end to end with tab/filter deep
      links; banner fires on a `touch` of a pipeline file.

## ③ p3 boards (Screens 1 / 1b / 2 / 2c, read-only)

- [ ] **Pattern Board**: one row per pattern, status dots, filters (file /
      status / hinted / has-suggestion / measure typeahead / free-text),
      default sort flagged→hinted→leaf_count desc.
- [ ] **Measure Board**: group-by toggle on the same data; measure rows with
      kind badge, pattern/leaf counts, value sums; expand → contributing
      patterns; pinned flagged/skipped buckets.
- [ ] **Pattern Detail** (Sheet): source→hint→decision→suggestion sections,
      collapsing when absent; suggestion evidence with **per-member diff
      rows** (the AIRASIA 0==0 catch); leaf table (hidden when
      leaf_count==1); voice separation (LLM text vs code-generated hints)
      visually distinct.
- [ ] **Screen 2c grid**: sibling-pattern reshape (same file+tab+dims except
      `period`), column-header click → pattern panel, cell click → cell
      inspector (file/tab/cell/value/outcome/comment) with
      `[ transaction journey → ]` stub (lights up phase ⑤); graceful
      fallback to plain panel when the shape check fails.
- [ ] Ship-check: the full p3-spec click chain (flagged → pattern → grid →
      cell → inspector) works on chua; mike renders (small-N edge).

## ④ p4 recon — summary + ties

- [ ] **Join 3 (ties/exceptions)**: tie_plan ⋈ tie_results;
      exceptions ⋈ outcome_maps ⋈ clusters ⋈ *current* R-n reports —
      **`6_outcome_maps.json` is the source of current truth, `6_runs/` is
      archive only** (design §Freshness, stale-dir reality). Test: chua's
      12-dir `6_runs/` yields exactly 1 current session.
- [ ] Endpoints: `/recon/summary`, `/recon/ties`, `/recon/ties/{tie_id}`,
      `/recon/exceptions`, `/recon/coverage`, `/recon/sessions/{r_id}`.
- [ ] **Recon Summary** component: the honest funnel (facts → unusable /
      out-of-period / reconcilable %), tie funnel, instance line **with the
      mandatory which-ties footnote**, coverage line; segments filter.
- [ ] **Tie Board**: 10 plain-language rows (both sides spelled out),
      score as `matched/checked`, rejected-first sort, retry string
      verbatim, exception chips.
- [ ] **Tie Detail**: lhs/rhs spec block, planner rationale verbatim
      (labeled as model's words), tolerance plain-language dictionary,
      instance grid with one_sided rows prominent, lhs/rhs value popovers
      listing backing ids, transcript link (`transcript-viewer` component —
      works for `3_run` and `6_runs` alike), insufficient-tie explainer
      banner composed from checked/one_sided/grains.
- [ ] Ship-check: T-COM-001 renders so the CBSB-as-LHS pairing problem is
      visible without opening JSON; mike shows empty-plan coverage-only
      state.

## ⑤ Transaction Journey (the drill-down terminus)

- [ ] **Join 4 (reverse indexes)**: txn → ties / exceptions / edges /
      pattern; built per case load, memoized on token.
- [ ] `journey.py` + `GET /cases/{id}/transactions/{txn_id}`: stage cards
      per the shared spec's source table (p1 by provenance, p2a2 numbered
      files by id, p3 via pattern, p4 via join 4 + record map), edit_log
      verbatim as spine; absent stages collapse.
- [ ] Slide-over via intercepting route `@overlay/(.)txn/[txnId]` +
      full-page fallback route; **every id rendered anywhere becomes a
      link** (`<TxnLink>`/`<PatternLink>`/`<TieLink>`/`<ExceptionLink>`
      components — the click-through invariant).
- [ ] Ship-check: `1d53e6f1` reproduces the shared-spec walkthrough
      (extraction → dims → e04547c2 → cash_on_hand.receipts by C-3 →
      T-CAS-004 → x-001 → R-1 flag → client question) in one panel; a
      boring assigned leaf shows a short clean journey; deep-link URL
      cold-loads.

## ⑥ p4 exceptions + coverage + cross-tab loop

- [ ] **Exceptions & Client Questions board**: composed plain-language
      "what" line (never raw dict-repr), detector hits, Sub-R outcome +
      evidence, session health chip (`force_flagged` warning), pinned
      client-questions list with `[copy all]`; links to journey / tie /
      session / bug.
- [ ] **Coverage Board**: unmatched measures (with the "same measure exists
      in N files" escalation note), unplaced aggregates per file, unusable
      facts by reason, out-of-period; **unusable p3_flag rows deep-link to
      the Categorization tab pre-filtered to that flag_type** — the
      p4→p3 loop.
- [ ] Ship-check: chua's 562-conflict row lands on Pattern Board filtered to
      conflict; x-001's question renders prettified.

## ⑦ Findings generator + Refresh completion (goal 3)

- [ ] Shared schema module (`findings.py`): deterministic
      `finding_id = <phase>:<kind>:<primary ref>`, severity enum, refs,
      `for_agent.read` paths, template `suggested_action`s; merge + write
      `client/audit/{findings,p3_findings,p4_findings,summary}.json`.
- [ ] `findings_p3.py`: the 6 kinds per p3-spec §Findings feed. Test
      against chua snapshot expectations (61 flagged_pattern, Sales-Summary
      low_file_assignment, ≥1 vacuous_suggestion, review_incomplete).
- [ ] `findings_p4.py`: the 13 kinds per p4-spec §Findings feed. Test:
      3 rejected_tie, 4 empty_derivation_graph, 11 unmatched_measure,
      1 needs_human_exception, 1 unpolished_client_question,
      11 stale_run_dirs, low_reconcilable_share fires at 15.8%.
- [ ] Determinism + lifecycle tests: two runs byte-identical; fixing a
      source condition makes its finding disappear.
- [ ] `python -m client_audit cases/<id>` CLI; wire into
      `POST /cases/{id}/refresh`; `GET /cases/{id}/findings` with
      auto-regen-on-stale; findings badge/panel in the shell (counts by
      phase × severity, rows link to the owning screen).
- [ ] Ship-check: point a Claude Code session at chua's `findings.json`
      cold — confirm every finding is actionable from `for_agent.read`
      alone (the goal-3 acceptance test).

## ⑧ Bug Board + export

- [ ] `bugs.py` CRUD: `client/bugs.json`, **`refs` object**
      (`pattern_id | tie_id | exception_id`) per the generalization note,
      server-side snapshot frozen at flag time, closed category enum
      (p3 set + p4 additions).
- [ ] `[ 🐛 flag as bug ]` on Pattern Detail, Tie Detail, and exception rows
      (dialog: category + title + description; snapshot automatic).
- [ ] Bug Board tab (filter status/category) + export: markdown checklist →
      response **and** persisted `client/exports/<timestamp>-bugs.md`.
- [ ] Ship-check: file a bug on T-COM-001 and one on a p3 pattern; rerun-
      proofing — snapshot still renders after touching pipeline files.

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

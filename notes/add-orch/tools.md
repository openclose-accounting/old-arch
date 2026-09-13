# Tools

Every tool the orchestrator can call: what it reaches, what it writes, what it returns.

**Scope discipline:**

- **This doc** — the tool catalogue. One definition per tool.
- `orch-memory.md` — the orch's own artifacts (what they hold).
- `database.md` — case/session data. Facts live there; never redefined here.
- `reAct.md` — which tools are available in which loop phase.
- `assembler.md` — resolution. **§ 2 below *is* the orch's PULL resolver**; that doc says why.
- `dashboard.md` — provisioning; every read tool here assumes it already ran.

> **Legend.** ✅ = decided · 🚩 = open. Flags keep their original **`M-nn`** ids from when this
> content lived in `orch-memory.md § D`, so existing references still resolve. Index at the end.

---

## Principles

✅ **Schemas are hot, payloads are not.** The `tools` array is always in context, so the orch always
knows *what it could fetch* — it never has the contents until it asks. That asymmetry is what makes
"index, not dump" work at the tool layer: the schema says a fetch is *possible*,
[`case_overview()`](#1--navigation) says whether it is *worth it*.

✅ **The array is static across all loop phases.** `tools` is the **first** prompt-cache block, so
swapping it per phase invalidates the entire prefix — system prompt included — at every transition.
Keep every tool in the array for every phase, and enforce phase order at the dispatch layer instead:
when the model calls `synthesize_and_reply` before the gate has fired and the critic has passed, the
dispatcher rejects the call and returns an error as the tool result. The schema list never changes; only
what the dispatcher accepts does.

✅ **`M-12` — schemas live only in the `tools` array.** Never restated in the system prompt. Per-tool
*usage rules* go in that tool's own `description`; *cross-tool policy* (phase order, dispatch-vs-inline,
prohibitions) goes in the system prompt. Never both.

✅ **Descriptions carry *static* routing guidance, never live data.** "Use this when you need a
recon's full residual history" is free — it never changes, so the `tools` block stays cacheable.
Counts and tallies belong in `case_overview()`, not here.

✅ **Every read appends to the retrieval ledger** — `orch_state.json` → `fetched[]`
(`orch-memory.md` M-11). That is what stops re-fetching and lets the close-out check distinguish
*never fetched* from *fetched and considered*.

---

## 1 · Navigation

### `case_overview()` ✅ `M-21`

**Counts only.** Computed on call, never stored, never injected. This is the navigation layer: every
number is a *"there is something here worth fetching"* signal and nothing more. It replaces the
deleted `case_navigation.md` (`orch-memory.md` M-06) with no artifact to maintain or regenerate.

```jsonc
// case_overview() — computed at call time
{
  "case_id": "chua-a-2026-02",
  "recons":        { "total": 12, "by_phase": { "tied": 7, "tied_with_open_exception": 2,
                                                "open_exception": 2, "waived": 1 } },
  "files":         { "total": 4, "with_append_note": 2, "superseded": 0 },
  "questions":     { "open": 2, "answered": 9 },
  "append_notes":  { "total": 14, "corrections": 3 },
  "software_defects":       { "total": 1 },
  "transactions":  { "rows": 1284, "with_append_note": 3 },
  "prior_replies": 4
}
```

Why a tool and not a hot artifact:

- **No cache cost.** Live counts inside tool *descriptions* would sit in the `tools` array — the
  first cache block — so every case edit would invalidate the whole prefix. Worst possible placement
  for the most volatile data. A tool *result* lands at the tail, append-only.
- **Cannot go stale.** Computed per call, so there is no projection to regenerate and nothing to
  drift out of sync with the records it counts.
- **Better than injecting even though the orch calls it every run.** Same bytes, better position: at
  the tail it costs one cache write instead of invalidating everything above it.

Counts are what make it affordable. Rows were why `case_navigation.md` was too heavy; a count is one
integer, and `software_defects: 1` is exactly the signal that would otherwise be missing.

✅ **Ship the current count set; no `section` argument for now.** The whole response is ~15 integers —
cheaper than the tool call carrying it — and a `section` argument would require the model to name what
it wants *before* it knows what is there, which is the thing it called an orientation tool to find out.

Note for later: on a relational store the count set is a handful of aggregate queries, so adding
counts or a `section` filter is cheap and non-breaking. Revisit if the set grows large enough that
returning all of it stops being free.

---

## 2 · Read tools — the database

✅ **`M-13` — confirmed.** The database read-tool set, mapped to `database.md` buckets. This table is
also the orch's PULL resolver (`assembler.md` § 1), so it must stay **closed** over the `ref_type`
table — a reference the orch is handed with no tool to follow it is a dead pointer.

| Tool                                                                        | Reaches                              | Bucket |
| --------------------------------------------------------------------------- | ------------------------------------ | ------ |
| `query_relationships()` / `get_relationship(id)`                            | `file_relationship`, `file_relationship_report` | 2 |
| `query_transactions` / `get_transaction(id)`                                | `case_all_transactions`              | 2      |
| `query_matches(relationship_id, status?, review?, reason?, by_entity?)`     | `recon_data`                          | 2      |
| `query_files()` / `get_file_profile(file_id)`                               | `file_profiles/`                     | 2      |
| `get_append_notes(ref)`                                                     | `append_note_accrued`                | 2      |
| `get_case_metadata` / `get_client_metadata`                                 | `case_metadata`, `client_metadata`   | 2      |
| `get_recon_plan`                                                            | `recon_plan`                         | 3      |
| `get_working_notes`                                                         | `case_state_working_notes`           | 3      |
| `get_open_questions()` / `get_question(id)`                                 | `questions`                          | 3      |
| `get_chat_compaction`                                                       | `chat_compaction`                    | 4      |
| `get_orch_findings_log(from_seq?, ref?)`                                         | `orch_findings_log` view — entries before the cursor | 2, 3 |
| `get_software_defects`                                                               | `software_defects`                            | 6      |
| `get_prior_session_reports`                                                 | prior `orch_submitTo_user` / session history | 4, 6   |

Every result carries `created_at` + `by_entity`, so anything the orch asserts traces to a record it
actually read.

✅ **This table is the orch's resolver.** Every `get_*(id)` above is `resolve(ref)` for one `ref_type`
(`assembler.md` § 1), and `fetched[]` is the ledger of what has been resolved. The orch is a **PULL**
consumer — an LLM loop with a read budget — so nothing is resolved *for* it (`assembler.md` § 2).
Two consequences that belong here: the set must stay **closed** over the `ref_type` table, or a
reference the orch is handed cannot be followed; and results land at the **tail**, never in the hot
render, which is what keeps `M-21`'s cache argument true for resolution as well as navigation.

✅ **`get_open_questions()` filters on `status = open` ONLY — never on `by_entity`.** The
orchestrator is the only entity that speaks to the user, so it must surface **every** outstanding
question regardless of who raised it: a profiler data-quality question needs an answer just as much
as one the orch asked itself. Filtering by entity would strand those forever. It also prevents
re-asking — the orch needs to see what *everyone* has already asked. `by_entity` comes back as a
**field** on each result, which is what it is for.

✅ **`get_orch_findings_log()` exists to resolve `restates` pointers.** Each round injects only the entries
after the cursor, but an entry's `restates` field can name a `seq` from an earlier round — possibly one
that `chat_compaction` has since dropped. Without a way to fetch it, the orch would see "this restates
seq 9" and have no way to find seq 9. Filter by `ref` to get every reading of one record in order,
which is what makes a disagreement inspectable (`reAct.md` R-31).

❌ **`query_label_patterns` was Bucket 7's door and is WITHDRAWN from this catalogue.** It shipped
because `p2a2_5_folded_shape` was written on every run and read by nothing, leaving the orch to infer
file shape from filenames. It never leaked Bucket 1 — a `template` and its `dims_coverage` are labels,
not cells, and `test_label_patterns_carry_no_cells` still holds that line.

The quarantine was never the problem; ALTITUDE was. Per-file, per-day, per-tender label templates are
exactly what "which column anchors which measure" is answered from, so an orch holding this tool can
plan recons — and on a case where a dispatch returned nothing, one did: four calls, one per file,
reasoning about anchors. That is agent-recon's job (`reAct.md` §14), and it reaches the same ground
through its own measure inventory, so nothing below lost a door.

The prompt already forbade this in spirit — *"You plan and delegate. You do not read spreadsheets."*
A label is not a spreadsheet, so the tool kept the letter of that sentence while defeating its point.
A prompt cannot hold a line the tool surface leaves open. The method survives on `ReadTools` as a
plain read path; it is simply no longer callable by the orchestrator's model.

✅ **Latest-by-default** (`reAct.md` R-30). `file_relationship.runs[]` is an append-only time series, so a
read returns its **newest** entry; history is opt-in via `include_history`. No caller gets a stale
result by accident.

---

## 3 · Read tools — the orch's own state

✅ **`M-20` — confirmed.** The orch's memory is tool-gated too, not just the database. The hot plan render is
*recitation* and must stay terse, so the detail behind it is fetched on demand.

| Tool                              | Reaches                                                | Defined in            |
| --------------------------------- | ------------------------------------------------------ | --------------------- |
| `get_orch_plan(gap_id)`           | one gap in full — `resolution_plan`, all `resolved_by`  | `orch-memory.md` § A1 |
| `get_orch_working_notes(round?)`  | notes older than the last few injected                 | `orch-memory.md` § A1 |
| `get_round_history(round?)`       | prior rounds — verdicts, dispatches, `state_hash`       | `orch-memory.md` § A2 |

**What stays hot** (never a tool): the terse plan render, `orch_gate`, `orch_findings_log` since the cursor,
`fetched[]`, convergence + budget. Those are the recitation and the round's news — the loop cannot run
without them.

---

## 4 · Action tools

✅ **`M-17` — confirmed.** These fetch nothing. They are effects, not data access, which is why the catalogue is
larger than the set of things that can be read.

| Tool                   | Effect                                                                              | Writes                             |
| ---------------------- | ----------------------------------------------------------------------------------- | ---------------------------------- |
| `set_objectives`       | decompose the query into `obj-*` (round 1)                                          | `orch_state.json` → `goal`         |
| `amend_gaps`           | add / edit / remove / **merge** gaps, set `depends_on`                               | `orch_state.json` → `orch_plan`    |
| `update_gap`           | set `status` / `resolved_by` / `blocked_on`                                          | `orch_state.json` → `orch_plan`    |
| `assign_task`          | dispatch agent-recon for a scoped task                                              | `orch_state.json` → `tasks`        |
| `cancel_task`          | supersede a queued/assigned task after a re-plan                                    | `orch_state.json` → `tasks`        |
| `ask_user`             | queue a question, mark the gap blocked *(state-setter, not a pause — `reAct.md` R-17)* | `questions` (B3) + `orch_plan`  |
| `submit_to_critic`     | the verify-phase gate                                                               | —                                  |
| `synthesize_and_reply` | terminal; **code-gated** (`reAct.md` R-14)                                           | `orch_submitTo_user` (B6)                  |

---

## 5 · Deliberately absent ✅

- **No `declare_goal_achieved`** — code computes the gate (`reAct.md § GATE`). A model-set done flag
  is the self-graded exam this design exists to avoid.
- **No `subA_recon`, no raw-cell access** — the quarantine below.
- **No mid-loop `reply`** — all user prose is emitted once, at close-out.

## Quarantine ✅

**Bucket 1 (raw workbook cells) is unreachable by the orch** — no tool, no exception. Raw access is
`subA`-only, enforced by construction rather than by instruction. This is the capability boundary
that justifies the second agent layer at all.

---

## Flag index

**All flags in this doc are now decided** — `M-12` `M-13` `M-17` `M-20` `M-21` are marked ✅ inline at
the point they apply. Nothing open here.

The one standing constraint, restated because it is easy to break: `M-13`'s read-tool set and
`database.md`'s `ref_type` table must stay closed over each other (`assembler.md` § 1). Adding a
`ref_type` without a tool to resolve it creates a reference nobody can follow.

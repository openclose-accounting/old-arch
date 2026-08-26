# Recon architecture: what changed, and where the quality went

Written 2026-08-26. Comparing `origin/demo-bfor-orch` (3d072b6) against `main` (b8c7dda).
Merge base: 98ab732.

---

## 0. The short answer

**You did not lose quality by swapping chained agents for ReAct agents.** The planner
is not what made the old runs good either — the old planner was *more* hardcoded than
the current one.

What you actually lost is three specific things, none of which are about the
chain-vs-ReAct question:

1. **Coverage collapsed from 7 ties + 1 cross-tie to 4 ties.** Three of the seven tie
   kinds (`per_tender`, `lag`, `internal_consistency`) and the entire cross-family
   escalation have no dispatch path on `main`. They are skipped at seed time and
   force `INVALID_OUTCOME` if dispatched.
2. **Cross-family residual netting is dead code.** `net_residuals` / `suba_crosstie`
   had live callers on the old branch; on `main` the only references are a test and a
   name-map string. That is the mechanism that produced the "Feb 5/11 escalated to
   TAXONOMY_GAP with a scoped client question" moment — the single most impressive
   thing the demo did.
3. **The guidance that reached each worker got thinner.** The old branch ran a
   dedicated `agent_recon.wake()` step that saw the whole findings tail and the active
   hypotheses, and *then* appended hand-written, family-specific hints. On `main`, the
   worker's `guidance` is whatever free text the orch model typed into
   `assign_task(dispatch=...)`, plus one surviving static hint.

And one thing you did **not** lose, contrary to the framing: hypothesis discovery is
now *better*. The old branch injected literal sibling `diffs_by_day` dicts into the
prompt string by hand; `main` computes the swap-netting hypothesis deterministically
in prework and passes it as a structured `active_hypotheses` entry
([recon_adapter.py:452](backend/harness/agents/recon_adapter.py:452)).

---

## 1. There are three generations, not two

This is the main source of confusion. "Old arch" means different things depending on
which artifact you are remembering.

| Gen | Where it lives | Plan comes from | Status |
|---|---|---|---|
| **G1 — symbolic planner** | `backend/p4-reconciliation/` (old branch only) | **LLM**, over a *measure inventory* | Already dead on `demo-bfor-orch` — ran off frozen p3 output, never in the live path |
| **G2 — chained battery** | `backend/agents/` (old branch) | **Hardcoded** `known_families` dict + hardcoded `Tie` objects | This is the demo you remember |
| **G3 — ReAct orch** | `backend/harness/orch/` + `backend/harness/agents/` (`main`) | **Hardcoded** `TIE_CATALOG`, seeded by `run_p3_for_case` | Current |

The old branch's own Makefile says it outright:

> `p3 is archived, its historical cases/*/p3 case output is left in place since p4 reads it`

So on `demo-bfor-orch`, G1's planner was reading a **frozen JSON file** of measure
assignments that no live stage produced any more. The live recon demo (G2) did not
call G1 at all — `backend/agents/recon_runtime.py` imports `suba_tie`, `suba_tie_ai`,
`agent_recon`, `verifier`; it never imports `recon.planner`.

**Consequence for the decision in §6:** "go back to how the old arch planned" cannot
mean G2 (it was a hardcoded dict) and cannot mean G1 (it was already offline). The
symbolic layer has never run end-to-end on live uploads. Restoring it is *new work*,
not a revert.

---

## 2. G1 — the symbolic planner (what you were actually asking about)

### The chain that fed it

```
p2a2/0_case.json  +  p2a2/5_formula_edges.json  +  p2a2/5_case_shape.json
                  +  p3/6_case_all_transactions.json   (carries `measure` per record)
        │
        ├─ §1  assemble_facts()          → fact_table
        ├─ §2  build_graph(formula_edges) + apply_node_roles()   → leaf / parent
        ├─ §3  build_measure_inventory(facts)   ← pure code, NO VALUES
        └─ §3  plan_and_validate(inventory, catalogue, case)     ← the LLM call
```

`backend/p4-reconciliation/recon/pipeline.py:34-52` on `demo-bfor-orch`.

`build_measure_inventory` keeps only facts where `usable` **and**
`node_role == "leaf"`, and drops `stats.*` prefixes. Subtotals are excluded *by
construction* — that is why it never proposed a tie against a total row.

### The exact prompt input

Verified against the archived capture at
`tests/fixtures/cases/chua-a-2026-02/archive/p4/3_run/2.1_llm_in.json` (82 KB).
Six keys, nothing else:

```
case              {case_id, client_id, entity_type, country, mode, period{start,end}}
outlets           ["PAV"]
measure_inventory 35 entries · 20 distinct measures · 4 files
tie_catalogue     6 tie_types + 4 tolerance_policies
client_notes      []
user_notes        []
```

- `tie_types`: `completeness`, `cash_custody`, `balance_roll`, `banking`,
  `settlement`, `aggregation`
- `tolerance_policies`: `exact`, `cash_rounding`, `lag_window`, `lag_and_fee`

One inventory entry — note there is **not a single number from the books** in it:

```json
{"source_file_name": "chua-a-CASH-IN-HAND-REPORT-(PAV)-022026.xlsx",
 "measure": "cash_on_hand.balance_cf",
 "dim_coverage": {"period_min": "2026-02-01", "period_max": "2026-02-28",
                  "grains": ["day"], "n_instances": 28},
 "outlets": ["PAV"], "outlet_ever_null": false, "count": 30}
```

The purity is enforced by a test named `test_prompt_purity_planner_inventory_has_no_values`.

### What it produced

`archive/p4/3_tie_plan.json`: **17 tie instances, 16 unmatched measures each with a
written reason, `rejected_at_validation: []`.**

A plan entry is **symbolic** — it names measures, not cells:

```json
{"tie_id": "tie1", "tie_type": "completeness",
 "lhs": {"source_file_name": "…Sales-Summary…", "measures": ["clearing.card.amex", "clearing.card.debit", …]},
 "rhs": {"source_file_name": "…Sales-Summary…", "measures": ["sales.net", "sales.service_charges"]},
 "align_on": ["period", "outlet"], "tolerance": {"policy": "cash_rounding"},
 "rationale": "All payment tenders should sum to net sales plus service charges per completeness principle."}
```

### Why the design worked

Three properties, all of which are load-bearing and all of which are absent today:

- **Propose freely, validate hard.** The system prompt tells the model a wrong pairing
  costs one rejected tie, never a wrong conclusion. Execution is the filter.
- **Two re-prompt loops.** §3-internal (static validation errors) and §4→§3 (ties that
  executed cleanly but scored too low, carrying scores + sample diffs so the model can
  try a *different pairing*). `planner.py:152` and `pipeline.py:51`.
- **Silence is not allowed.** Every measure must appear in a tie or in
  `unmatched_measures` with a reason. That is what makes the 16 unmatched entries
  auditable instead of invisible.

---

## 3. G2 — what the "amazing" demo actually was

`backend/agents/recon_runtime.py` on `demo-bfor-orch`, 861 lines, class `_Battery`.

Be clear-eyed about this: **the demo's quality was authored, not derived.**

Hardcoded into the module or the battery:

- `CASE_ID = "chua-a-2026-02"` and the four exact `FILE_NAMES`
- the tender→column map, 25 entries, as a space-separated string literal
  (`"AIRASIA:P ALIPAY:Q AMEX:R …"`)
- `known_families` — 9 hand-written plan entries with source, counterpart, and
  `claims_tenders`, including the judgement calls (`cv50` waived as "internal RM50
  cash-voucher scheme, not a settlement instrument"; `online` flagged
  `missing_document`)
- every `Tie` with literal columns and row ranges (`Selector(["AL","Z"], row_start=9, row_end=36)`)
- `composite_day_match_min=0.9`
- the fixed wave order: baselines → card family → wallet → cross-tie → E22 park

And the guidance itself was assembled in three layers:

```python
guidance_1 = agent_recon.wake(                      # ① LLM, sees findings + hypotheses
    batch=[…], findings_tail=self.findings.read_all(),
    active_hypotheses=[], case_id=self.case_id)

guidance = (guidance_1.get("tie-003", "")           # ② hand-written domain hint
    + " Note: MBB!C703 (dated 2026-03-01) holds Feb's total, corroborated by "
      "SUMMARY!J16 + SPA!C38=20 — a label/date shift, not a real mismatch…")

guidance = (guidance_2.get("tie-004", "")           # ③ literal computed evidence
    + f" sibling card-debit diffs_by_day …: {diffs_debit}.")
```

`agent_recon.wake()` ([old agent_recon.py:103](backend/agents/agent_recon.py)) is one
LLM call whose input is `{batch, recent_findings[-20:], active_hypotheses}` and whose
output is `{tie_id: guidance_string}`. It is a *dedicated guidance-authoring step*
that runs immediately before each wave, with the accumulated findings in hand.

`agent_intent` (72 lines) routed chat vs recon. `session_loop` drained the inbox.
Neither was a ReAct loop — the sequencing was the script.

---

## 4. G3 — what runs now, and exactly where it diverges

### The path

```
POST /turns  →  worker.py drain  →  orch/run.py ReAct loop
                                        │  (reads via 14 tools, then one action)
                                        └─ assign_task(gap_id, recon_ids, dispatch)
                                              │
                                              └─ recon_adapter.run_task
                                                    └─ live_worker.worker(recon_id, definition,
                                                                          guidance=task.dispatch, budgets)
                                                          ├─ TIE_CATALOG[legacy] → Tie coordinates
                                                          ├─ _prework_hypotheses()  ← deterministic
                                                          └─ run_subA(suba_tie_ai.diagnose_tie_llm)
```

Seeding of the recon rows: [db_runner.py:263 `run_p3_for_case`](backend/pipeline/db_runner.py:263),
fired after each extraction. 54 lines, no LLM.

### Divergence table

| Mechanism | G2 (`demo-bfor-orch`) | G3 (`main`) | Verdict |
|---|---|---|---|
| Plan source | hardcoded `known_families` (9 entries) | hardcoded `TIE_CATALOG` (7 entries) | ~same |
| Ties with a live dispatch path | 7 + 1 cross-tie | **4** | **LOST** |
| `per_tender` (SS↔SPA, 8 tenders) | ran inline via `verify_tie` | skipped at seed; `INVALID_OUTCOME` if dispatched | **LOST** |
| `lag` (TNG↔SINOPAY, Alipay-lag hyp) | `diagnose_lag_tie` + hypothesis | skipped | **LOST** |
| `internal_consistency` (SUMMARY E13/E22) | ran, PARKed, asked human, re-dispatched with answer | skipped | **LOST** |
| Cross-family netting | `net_residuals` + `suba_crosstie.run` live | **no live caller** — test + name-map only | **LOST** |
| Per-tie guidance | `agent_recon.wake()` over findings tail + hypotheses, then hand hints | orch model's free-text `dispatch` + `guidance_hint` | **THINNER** |
| Swap-netting hypothesis | hand-computed, injected as a dict inside a prompt string | `_prework_hypotheses()`, structured `active_hypotheses` | **BETTER** |
| Re-execution check | `reexecute_fn=None` — never once ran | wired (R-56) | **BETTER** |
| Hypothesis persistence | session-local `HypothesisStore` | promoted to `case_state_working_notes` | **BETTER** |
| Wave ordering | fixed script | model's choice | neutral / riskier |
| Case scope | one hardcoded case | any case with 4 matching filenames | **BETTER** |

### The recon-002 gap you noticed

`_recon_id` maps `tie-00N → recon-00N` preserving the number
([project.py:167](backend/store/project.py:167)). `run_p3_for_case` skips any catalogue
entry with no `Tie` object (`if side_a is None: continue`). `tie-002` is `per_tender`
and carries no `Tie`, so `recon-002` is never written and the sequence reads
001 → 003 → 004 → 005. Not a bug in itself — but it is the visible fingerprint of the
coverage loss above.

### A smaller regression worth fixing

The one-off migration `store/project.py:485` writes `kind` and `sheets` onto each
`recon_data_definition`. The live seeder `run_p3_for_case` writes only
`{id, recon_type, about, side_a, side_b}`. So a case seeded through the live upload
path gives the orch a **thinner** `get_recon()` result than the migrated demo case
does. If you have been comparing the demo case against a fresh upload, some of the
difference is this, not the model.

---

## 5. Is p3 the problem? — answering the three tasks directly

### 5.1 "If p3 only makes the deterministic plan, delete it"

**Do not delete `backend/services/p3-reconciliation/`.** The name is covering two
different things and only one of them is a planner.

`backend/services/p3-reconciliation/` is the **execution library**, not a stage:

| file | role | imported by |
|---|---|---|
| `cellstore.py` | reads workbook cells | `recon_runtime` |
| `verifier.py` | `resolve_side` / `verify_tie` / `reexecute` | `suba_tie`, `suba_tie_ai`, `recon_adapter` |
| `residuals.py` | residual netting | `suba_crosstie` |
| `profiler_scan.py`, `build_profiles.py` | file profiling | `build_profiles` |

`backend/pipeline/__init__.py:14` says it: *"a library the agent harness imports, not
a stage."* Delete it and recon execution stops.

The thing you are actually annoyed at is **`run_p3_for_case()`** —
[db_runner.py:263](backend/pipeline/db_runner.py:263), 54 lines, one caller
([files.py:334](backend/services/client-api/clientapi/routers/files.py:334)) — plus
`match_file_roles` (filename keyword matching) and `TIE_CATALOG`.

### 5.2 The bind: `TIE_CATALOG` is both the plan and the executable spec

You cannot delete `TIE_CATALOG` today, and this is the real architectural problem.

`live_worker` needs `catalog["tie"]` (literal `Selector(["AL","Z"], row_start=9,
row_end=36)`), `["sheets"]`, `["pair"]`, `["guidance_hint"]`. There is nothing else to
execute against.

Compare the two plan-entry shapes:

```
G1:  {"source_file_name": "…", "measures": ["clearing.card.visa"]}     ← symbolic
G3:  Selector(["AL", "Z"], row_start=9, row_end=36)                    ← coordinates
```

G1's execution resolved a side by *filtering facts on `measure`*. G3's execution
resolves *cells*. So G3's plan **has to** be deterministic: proposing a plan entry
requires knowing exact spreadsheet coordinates, and the model is forbidden from seeing
raw cells (enforced by `test_no_cellstore_import`, and stated in the system prompt:
*"You do not read spreadsheets — you cannot; there is no tool that reaches a raw cell,
and that is deliberate."*).

**So `run_p3_for_case` is not a bad planner that should be replaced by a good one. It
is a fixture standing in for a symbolic layer that was never built on this side of the
rewrite.** Swap it for an LLM call today and the model has nothing to plan *over*.

### 5.3 Is the pipeline routing getting in the prompt's way? — yes, precisely here

Almost every G1 input is still produced. Two judgement steps in the middle are gone,
and the artifacts that survive are written into a bucket the orch has no door into.

| G1 input | produced on `main`? | reaches a planner / the orch? |
|---|---|---|
| `patterns` (label shapes) | yes — `p2a2_5_folded_shape` | **no** |
| `formula_edges` | yes — `p2a2_5_formula_edges` | **no** |
| `case_shape` | yes — `p2a2_5_case_shape` | **no** |
| measure registry (30) | yes — `case_metadata.measures` | only via `get_case_metadata`, described as an archival snapshot |
| tie catalogue (6 types) | yes — `case_metadata.tie_types` | same |
| `measure` per record | **no** — declared `models.py:37`, emitted `emit.py:74`, **never assigned** | — |
| `measure_inventory` | **no** — cannot exist without measures | — |

Verified: `grep` for anything that assigns `measure` across `backend/` returns only
the declaration and the emit. `store/project.py:449` even has an
`if r.get("measure") is None:` branch — the code already knows it is always None.

**The routing answer, exactly:** p2a2 writes into Bucket 7
(`p2a2_*` in [store/layout.py:245-250](backend/store/layout.py:245)), and **no read
tool in the orch's catalogue touches Bucket 7.** The 14 artifacts `tools_read.py` can
reach are:

```
append_note_accrued   case_all_transactions   case_metadata      case_state_working_notes
chat_compaction       client_metadata          defects            file_profiles
questions             recon_data_definition    recon_data_report  recon_data_results
recon_plan            transaction_group
```

None is `p2a2_*`. So even after you assign measures, the orch still cannot see them.
The pipeline is not routing them *wrongly* — it is routing them into a bucket with no
door.

(`recon_plan` is in the list and is a read tool, but the table is empty for both
cases — nothing writes it.)

---

## 6. The architectural decision

### Reframe first

"Chained agents vs ReAct agents" does not survive contact with the code. Both
generations agree on the part that matters: **planning is a separate, narrow,
schema-constrained step, not something you do conversationally.** G1 was not a chain of
agents at that point either — it was *one* constrained call with a validator and a
scorer behind it. G2's chain was a hardcoded script, not an agent chain.

So the real question is not chain-vs-ReAct. It is: **does a symbolic layer exist for a
planner to plan over?** Right now, no.

### Recommendation

Keep ReAct where it is genuinely good — conversation, re-planning, follow-ups,
deciding what to dispatch and when. Rebuild the symbolic layer underneath it, in this
order. **Order matters:** step 3 is impossible before 1–2.

1. **Assign measures.** The G1 Sub-C equivalent: one narrow LLM call, labels only
   (`template` / `samples` / `dims_coverage`), returning
   `{pattern_id: {measure, flag_type, flag_description}}`. Inputs already exist in
   `p2a2_5_folded_shape` + `case_metadata.measures`.
2. **Build `measure_inventory` in code.** Pure function, port
   `build_measure_inventory` near-verbatim from `planner.py:84`. Needs `node_role`,
   so port `build_graph` + `apply_node_roles` with it.
3. **Replace `run_p3_for_case` with one planner call** over inventory + tie catalogue,
   plus the static validator and the §4→§3 re-prompt. Only then can `TIE_CATALOG` be
   deleted, because only then does execution resolve by measure instead of by cell.

### Do these first — independent, cheaper, and where the quality actually went

- **A. Restore coverage.** Give `per_tender`, `lag`, `internal_consistency` a dispatch
  path, or at minimum stop them from being silently skipped at seed time. This is 3 of
  7 ties.
- **B. Re-wire cross-family netting.** `net_residuals` + `suba_crosstie` still exist
  and still have passing tests. They need a caller that runs after a family's ties
  return. This is the TAXONOMY_GAP escalation.
- **C. Restore a guidance-authoring step.** Either give the orch a `wake`-equivalent
  before dispatch, or make `assign_task`'s `dispatch` field explicitly require the
  findings tail to have been read. Right now nothing forces the orch to look at prior
  findings before writing guidance for the next tie.
- **D. Make the live seeder write `kind` and `sheets`,** matching what the migration
  writes.

A, B, C and D together would recover most of what the demo did, on any case, without
touching the planner question at all. Then 1–2–3 is the answer to *"and it should
work on a case we have never seen."*

### Explicitly rejected

- **Delete `services/p3-reconciliation/`** — it is the execution library. Deleting it
  stops recon.
- **Make the orch plan the recons conversationally** — it cannot see cells, by design
  and by test, and coordinates are what execution needs. It would hallucinate ranges.
- **Revert to `demo-bfor-orch`** — it is a single-case hardcoded script. It cannot run
  case-002 at all.

---

## Appendix — evidence index

| Claim | Where |
|---|---|
| G1 planner prompt shape, 6 keys | `tests/fixtures/cases/chua-a-2026-02/archive/p4/3_run/2.1_llm_in.json` |
| G1 output: 17 ties / 16 unmatched / 0 rejected | `…/archive/p4/3_tie_plan.json` |
| `build_measure_inventory`, leaf-only filter | `demo-bfor-orch:backend/p4-reconciliation/recon/planner.py:84` |
| Two re-prompt loops | `…/recon/planner.py:152`, `…/recon/pipeline.py:51` |
| G1 was already offline on the old branch | `demo-bfor-orch:Makefile` (`clean` target comment) |
| G2 hardcoded battery + 3-layer guidance | `demo-bfor-orch:backend/agents/recon_runtime.py:322-460` |
| `agent_recon.wake()` inputs | `demo-bfor-orch:backend/agents/agent_recon.py:103` |
| G2 cross-tie escalation live | `demo-bfor-orch:backend/agents/recon_runtime.py:495-512` |
| G3 cross-tie has no live caller | `grep -rn "net_residuals\|suba_crosstie" backend --include='*.py'` |
| `TIE_CATALOG` = plan + executable spec | [recon_runtime.py:197](backend/harness/agents/recon_runtime.py:197) |
| `run_p3_for_case` skips tie-less kinds | [db_runner.py:263](backend/pipeline/db_runner.py:263) |
| `INVALID_OUTCOME` for tie-less kinds | [recon_adapter.py:516](backend/harness/agents/recon_adapter.py:516) |
| `dispatch` → `guidance` | [recon_adapter.py:285](backend/harness/agents/recon_adapter.py:285) |
| Prework hypotheses (the improvement) | [recon_adapter.py:452](backend/harness/agents/recon_adapter.py:452) |
| `measure` declared, never assigned | [models.py:37](backend/services/p2a2-case-prep/case_prep/models.py:37), [emit.py:74](backend/services/p2a2-case-prep/case_prep/emit.py:74) |
| Bucket 7 artifacts | [store/layout.py:245](backend/store/layout.py:245) |
| 14 readable artifacts, none `p2a2_*` | [tools_read.py](backend/harness/orch/tools_read.py) |
| Raw-cell ban | [prompts.py:18](backend/harness/orch/prompts.py:18), `test_no_cellstore_import` |
| Live seeder writes fewer fields than migration | [db_runner.py:306](backend/pipeline/db_runner.py:306) vs [project.py:485](backend/store/project.py:485) |

# Recon architecture: what changed, and where the quality went

Written 2026-08-26. Comparing `origin/demo-bfor-orch` (3d072b6) against `main` (b8c7dda).
Merge base: 98ab732.

**Status update:** §7 below is a work plan that has since been executed in full, on
branch `feat/tie-007-internal-consistency`. Items 1–4 (restore coverage) are done —
7 of 7 tie kinds now dispatch, plus the cross-family escalation. The diagnosis in
§§0–6 describes `main` as it stood *before* that work; read it as the "why", and §7 as
the "what was done about it".

---

## 0. The short answer

**You did not lose quality by swapping chained agents for ReAct agents.** The planner
is not what made the old runs good either — the old planner was *more* hardcoded than
the current one.

What you actually lost is three specific things, none of which are about the
chain-vs-ReAct question — **all three are now fixed; see §7**:

1. **Coverage collapsed from 7 ties + 1 cross-tie to 4 ties.** Three of the seven tie
   kinds (`per_tender`, `lag`, `internal_consistency`) and the entire cross-family
   escalation had no dispatch path on `main`. They were skipped at seed time and
   forced `INVALID_OUTCOME` if dispatched. ✅ **Fixed — §7 items 1–4.**
2. **Cross-family residual netting had no caller.** `net_residuals` /
   `suba_crosstie` / `diagnose_cross_tie` were all still *present and intact* on
   `main` — `suba_crosstie.py` simply had **zero importers**. That is the mechanism
   that produced the "Feb 5/11 escalated to TAXONOMY_GAP with a scoped client
   question" moment. ✅ **Fixed — §7 item 3**, reproduces the exact demo totals
   (-1736.00 / -2051.00) against the real workbooks.
3. **The guidance that reached each worker got thinner.** The old branch ran a
   dedicated `agent_recon.wake()` step that saw the whole findings tail and the active
   hypotheses, and *then* appended hand-written, family-specific hints. On `main`, the
   worker's `guidance` is whatever free text the orch model typed into
   `assign_task(dispatch=...)`, plus one surviving static hint. **Still open — §7
   item 8.**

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

### Correction (added after checking the session logs)

An earlier draft of this section said "the demo's quality was authored, not derived."
**That is wrong for v2 and only true of v1.** The on-disk evidence:

`demo-bfor-orch` carries **17 real sessions** (`p3/session-8` … `session-27`), each
with an `llm_calls.jsonl`. Session-27 alone logged **25 real LLM calls** —
`suba_tie_ai`×20, `agent_recon`×2, `agent_intent`×2, `agent_chat`×1. And the outcomes
**vary run to run**, which a replayed result cannot do:

| session | tie-004 | tie-005 | xtie-001 fired? |
|---|---|---|---|
| 20 | **PARKED** | 22/28, residuals Feb 5/11/**14** | **no** |
| 23 | 22/28, residuals Feb 5/11/**14** | 22/28, residuals Feb 5/11/**18** | yes |
| 25 | 22/28, residuals Feb 5/11 | 22/28, residuals Feb 5/11/**14** | yes |
| 26 | 22/28, residuals Feb 5/11 | **25/28**, residuals Feb 5/11/14 | yes |
| 27 | 22/28, residuals Feb 5/11 | 22/28, residuals **[]** | **no** |

Session-20's tie-004 *parked* — the worker hit a wall and asked rather than concluding.
Sessions 20 and 27 produced **no cross-tie at all**, because `escalation_candidates`
returned empty and the code guards with `if candidates:`. Match rates and residual days
both differ across runs.

**The correct line:**

- **v1 — `orchestrator.py`, the frozen `p3/session-0/`:** substantially authored.
  `force_verdict="LABEL_MISMATCH_RESOLVED"` passed in by the caller; a hand-typed
  `answer_text = "Copy-paste bug — E13/E22 should reference…"` standing in for a human;
  an `Outcome_stub` dict written straight to disk without passing through `run_subA`;
  `exception_block = {"days": ["2026-02-05", "2026-02-11"], …}` as a literal.
  (`force_verdict` is less bad than it sounds — `diagnose_simple_tie` only honours it
  when `result.mismatched == 0 and result.one_sided == 0`, so it relabels a genuine
  clean match rather than fabricating one.)
- **v2 — `recon_runtime.py`, `p3/session-8..27/`:** the diagnosis was **real**. Real
  cell reads, real per-tie LLM calls through the gate, residuals computed per run,
  escalation conditional on `net_residuals` actually finding candidates. v2's own
  comments draw the contrast explicitly: *"the exact days vary run to run now (the
  LLM's residuals aren't the same every time), so this can't be a fixed guess the way
  the heuristic version's hardcoded dates were."*

So the honest boundary is: **the plan was authored; everything downstream of it was
real.** And the plan is *still* authored today — `TIE_CATALOG` is that same mapping,
extracted verbatim. The plan layer did not regress between G2 and G3.

### What was hardcoded in the module or the battery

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

*This table describes `main` as it stood at the start of this document. §7 below tracks
what has since been fixed on `feat/tie-007-internal-consistency` — as of the latest
update, three of the four **LOST** rows (`lag`, `internal_consistency`, cross-family
netting) are done; only `per_tender` (§7 item 4) is still open.*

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
| `patterns` (label shapes) | yes — `p2a2_5_folded_shape` | **yes, since §7 #7** — `query_label_patterns` |
| `formula_edges` | yes — `p2a2_5_formula_edges` | **no** |
| `case_shape` | yes — `p2a2_5_case_shape` | **no** |
| measure registry (30) | yes — `case_metadata.measures` | only via `get_case_metadata`, described as an archival snapshot |
| tie catalogue (6 types) | yes — `case_metadata.tie_types` | same |
| `measure` per record | **yes, since §7 #10 step 1** — `pipeline/measures.py` assigns it | via `query_transactions` |
| `measure_inventory` | **yes, since §7 #10 step 2** — `measures.build_measure_inventory` | not yet — nothing consumes it until the planner exists |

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

Restoring coverage and cross-family netting recovers most of what the demo did,
without touching the planner question at all. Steps 1–3 above are the separate answer
to *"and it should work on a case we have never seen."*

**The itemised, ordered version is §7 below.** Do not work from this paragraph — §7
carries the actual file locations, the two guards that block each item, and the
dependency order.

### Explicitly rejected

- **Delete `services/p3-reconciliation/`** — it is the execution library. Deleting it
  stops recon.
- **Make the orch plan the recons conversationally** — it cannot see cells, by design
  and by test, and coordinates are what execution needs. It would hallucinate ranges.
- **Revert to `demo-bfor-orch`** — its *diagnosis* was real (see §3's correction), but
  `CASE_ID`, `FILE_NAMES`, the tender map and every `Tie` are module constants. It
  cannot run case-002 at all. Salvage the mechanisms (§7), not the branch.

---

## 7. Work plan

Ordered by dependency, then by drama-per-line. Items 1–4 recover demo-quality output
and are days, not weeks — **most of the machinery is still in the tree, it just has no
caller.** Item 10 is the only one that removes the hand-built plan.

### The two guards that block everything in Tier 1

Every skipped tie kind is fenced off in **two** places. Both must be opened:

```python
# backend/pipeline/db_runner.py:301  — no recon_data_definition row is ever written,
# so the recon_id does not exist at all
if side_a is None:
    continue

# backend/harness/agents/recon_adapter.py:519 — even given a row, dispatch refuses
if catalog is None or catalog.get("tie") is None:
    return {"verdict": "INVALID_OUTCOME", ...}
```

`_sides()` returns `(None, None)` whenever `cat.get("tie") is None`, which is exactly
the `per_tender` / `lag` / `internal_consistency` kinds. Same guard also at
`store/project.py:483`.

---

### Tier 1 — restore lost coverage

*All four items — 1, 2, 3 and 4 — are done on branch `feat/tie-007-internal-consistency`.
Coverage is 7 of 7 ties, plus the cross-family escalation. Nothing left in
`TIE_CATALOG` is skipped.*

#### 1. `internal_consistency` / tie-007 — ✅ DONE

**Cheapest win by a wide margin: the path was fully built and merely fenced off.**

Already present on `main`:

- `suba_tie_ai` explicitly supports the `internal_consistency` objective —
  `_task_json` serializes `packet.targets`, the tool list carries `read_cell` and
  `resolve_formula`, and `resolve_side` returns a *helpful* error pointing at them:
  `"invalid side, or this packet has no tie (internal_consistency objective — use
  read_cell/resolve_formula instead)"`
- `assemble_internal_consistency_packet()` in `assembler.py`
- `harness.run_subA` accepts `NOT_APPLICABLE` for `reexecute_fn` on tie-less kinds
- `TIE_CATALOG["tie-007"]` already carries its `targets`
  (`[("E22","D5-D21","SUMMARY "), ("E13","D5-D12","SUMMARY ")]`)

**What shipped:**

| change | file |
|---|---|
| `_target_sides()` — parse `targets` into side_a/side_b (`E13:E22` vs `D5:D21`) | `store/project.py` |
| seed `recon-007` via that fallback instead of skipping | `pipeline/db_runner.py` |
| `_dispatch_internal_consistency()` — build the targets packet, `NOT_APPLICABLE` gate | `harness/agents/recon_adapter.py` |
| promote a PARKED outcome's `question` as a `user_question` working note | `harness/agents/recon_adapter.py` |
| `_gate_detail(..., reexecuted=)` — report a skipped check as `not_applicable`, not `pass` | `harness/agents/recon_runtime.py` |

**Two things found while doing it that were not in the original estimate:**

1. **A PARKED question had nowhere to land.** `recon_data_results` has no column for
   `question` or `state_digest`, so the append stores the verdict and silently drops
   both. The orch could see *that* a dispatch parked but never *what it asked* — which
   makes the entire ask-a-human path unreachable from above. Fixed by promoting it as
   a `user_question` working note (`working_note_type` already has that member, and
   `get_working_notes` is already in the orch's read catalogue). This is in `run_task`,
   so it covers **every** dispatch kind, not just tie-007.
2. **`_gate_detail` would have reported a check that never ran as `"pass"`.** It infers
   the re-execution result from the transcript, which records only that the gate
   accepted — not which checks ran. With `NOT_APPLICABLE` passed, a
   `STRUCTURAL_MISPARSE_RESOLVED` verdict would have carried
   `{"check": "reexecution", "result": "pass", "note": "re-executed against source
   cells"}` into the audit record. That is precisely the failure R-56 was raised to
   kill, so the caller now states which it passed.

Restores the SUMMARY!E13/E22 park → ask-the-human flow — the behaviour that made the
demo read as genuinely reasoning rather than checking.

#### 2. `lag` / tie-006 (TNG ↔ SINOPAY, Alipay-lag) — ✅ DONE

`suba_tie.diagnose_lag_tie` was intact and unreferenced. Deterministic — no LLM call.

**What shipped:**

| change | file |
|---|---|
| `diagnose_lag_tie` now READS `date_col`, and classifies each day matched / explained / residual | `harness/agents/suba_tie.py` |
| `TIE_CATALOG["tie-006"]["lag"]` — the lhs/rhs coordinates and the three offsets | `harness/agents/recon_runtime.py` |
| `_lag_sides()` — derive side_a/side_b from that spec | `store/project.py` |
| seed `recon-006` | `pipeline/db_runner.py` |
| `_dispatch_lag()` — run the rule, build a real `Outcome`, gate it, promote the hypothesis | `harness/agents/recon_adapter.py` |

**Verified against the real workbooks — it reproduces the demo exactly:**

```
naive matched : 15/28        <- the rule is doing real work, not restating a match
lag   matched : 26/28        <- the v2 sessions' number
residuals     : 2026-02-05 (-962.00), 2026-02-11 (-829.00)
```

Those are the two days the demo escalated cross-family. They stay residual on this tie
*on purpose* — that is what #3 picks up.

**Three things found while doing it:**

1. **`date_col` was declared and never read.** It has been in `diagnose_lag_tie`'s
   signature since it was written, and the body never touched it — every row came back
   identified only by its sheet row number. The one historical caller then turned that
   into a day with `f"2026-02-{row - 8:02d}"`: a literal month, literal year, literal
   offset, wrong for any other period. **This mattered more than it looks** —
   cross-family netting aligns on `day`, and a row number from a different sheet
   aligns with nothing. #3 could not have worked on top of the old return shape.
2. **The demo's hand-built outcome would fail the gate.** It set
   `MATCHED_WITH_EXPLANATIONS` while carrying only `match` and `residuals` — and
   `VERDICT_REQUIRED_FIELDS` for that verdict is `("match", "explained")`. Confirmed:
   `gate_schema_check` on the old shape returns
   `["verdict 'MATCHED_WITH_EXPLANATIONS' requires 'explained'"]`. It never fired
   because that path bypassed `run_subA` entirely and wrote a dict straight to disk.
   The new dispatch goes through the harness, so this kind is now held to the same
   contract as the LLM kinds.
3. **`MATCHED_WITH_EXPLANATIONS` may carry residuals.** It means "the hypothesis fired
   on some days", not "every day is closed" — matching `diagnose_composite_tie`'s
   existing rule (`MATCHED` only when there is nothing in either bucket). Getting this
   backwards would have labelled tie-006 `GENUINE_VARIANCE` and buried the Feb 5/11
   hand-off to the cross-family stage.

#### 3. Cross-tie / cross-family netting — ✅ DONE

All three pieces were intact and unreferenced: `suba_crosstie.run` →
`escalation_candidates` (via `net_residuals`, `min_families=3`) →
`suba_tie.diagnose_cross_tie` (`suba_tie.py:225`). What was missing was structural:
nothing minted an `xtie-*` id, and nothing ran *after* a family's ties returned to
collect their residuals and net them.

**What shipped:**

| change | file |
|---|---|
| `CROSS_TIE_CATALOG["xtie-001"]` — its three members, `min_families=3` | `harness/agents/recon_runtime.py` |
| `_xtie_sides()` — both sides carry the full member list (see decision below) | `store/project.py` |
| seed `recon-x01` in a second pass, once its members exist | `pipeline/db_runner.py` |
| `_dispatch_cross_tie()` — read members' latest residuals, net, escalate or not | `harness/agents/recon_adapter.py` |
| widened `DispatchPacket`'s tie/targets invariant for `cross_tie_resolve` | `contracts/dispatch.py` |
| `assemble_cross_tie_packet()` — the third packet shape (neither `tie` nor `targets`) | `harness/agents/assembler.py` |
| promote `TAXONOMY_GAP`'s `scoped_question` as a `user_question` note | `harness/agents/recon_adapter.py` |
| fixed the migration path (`_project_recons`) to use the same fallback chain live seeding uses | `store/project.py` |

**Verified end to end against the real seeded fixture (`p3/session-9`) — no faking
anywhere in the path, including a real `reverse_lookup` against real workbook bytes:**

```
-521 (tie-004) + -253 (tie-005) + -962 (tie-006) = -1736.00   Feb 5
-947 (tie-004) + -275 (tie-005) + -829 (tie-006) = -2051.00   Feb 11
```

`_dispatch_cross_tie` reproduces `TAXONOMY_GAP` with exactly those two totals and the
session's own scoped question, word for word.

**Three things found doing this one:**

1. **`DispatchPacket` had no shape for `cross_tie_resolve` to actually use.**
   `suba_tie_ai.py`'s own docstring already says cross-tie is "pattern-mining across
   the whole pool, not a single dispatch's verdict" — but `__post_init__` required
   `cross_tie_resolve` to carry a `tie`, and there is no non-arbitrary lhs/rhs split
   across three families. Also found in passing: `assemble_tie_packet`'s existing
   `"cross" in tie_id` objective check would never have matched `"xtie-001"` anyway
   (no `"cross"` substring) — dormant since it was written on the old branch, never
   exercised because the old orchestrator called `suba_crosstie.run` directly and
   never went through a packet at all. Left as a flagged comment rather than fixed,
   since nothing calls that branch now.
2. **The design docs flag this exact gap as unresolved, not as a bug to silently
   paper over.** `table2.md`'s "Still open" section: *"3/7 recons on disk have both
   sides null... for x01 the cross-recon side shape is simply never populated... this
   needs a decision, not a note."* The shape `database.md` illustrates
   (`{recon_ids[], measure, days[]}`) is demonstrated there with a strictly
   two-sided example (swap-netting: side_a=[recon-004], side_b=[recon-005]) —
   `xtie-001` is genuinely three-way, so there is no split the schema's two sides can
   honestly represent. **Decision made here:** both sides carry the FULL member list.
   Schema-valid, doesn't invent an unsupported split, documented at `_xtie_sides`
   with the tradeoff spelled out. Revisit if a real two-sided cross-recon (the
   swap-netting case, formalized) is ever built — it would want the narrower shape.
3. **The historical migration (`_project_recons`) never got items #1/#2's fix.**
   Fixing the LIVE seeder's fallback chain didn't touch the SEPARATE migration path
   that imports old `p3/session-N/` trees into the database — it was still calling
   only `_sides`, so recon-006/007/x01 kept null sides there even after the live path
   started populating them. Wired the same fallback chain into both, closing the
   design doc's flagged 3/7 gap for the historical data too, not just fresh uploads.

A latent bug also surfaced and got fixed: `_xtie_sides`' first draft returned
`dict(side), dict(side)` — two dict copies sharing the SAME `recon_ids` LIST object,
so mutating one side's list silently mutated the other's. Both sides now get
independent lists; caught by a mutation-checked regression test.

**The `if candidates:` guard is preserved** — sessions 20 and 27 in the real session
history legitimately produced no escalation, and `_dispatch_cross_tie`'s `MATCHED`
branch (with `lhs_sum=rhs_sum=0.0`, since `MATCHED` still requires those fields)
covers exactly that case rather than forcing an escalation every run.

#### 4. `per_tender` / tie-002 (SS ↔ SPA, 8 tenders) — ✅ DONE

**Coverage is now 7 of 7 ties, plus the cross-tie escalation. Nothing in `TIE_CATALOG`
is skipped any more.**

**What shipped:**

| change | file |
|---|---|
| `TIE_CATALOG["tie-002"]["per_tender"]` — the 8-tender map, row ranges, date columns | `harness/agents/recon_runtime.py` |
| `_per_tender_sides()` — both sides carry the full column set (8 columns each) | `store/project.py` |
| seed `recon-002` (closes the numbering gap) | `pipeline/db_runner.py` + migration path |
| `_dispatch_per_tender()` — 8x `verify_tie`, rolled up into one `Outcome` | `harness/agents/recon_adapter.py` |

**Verified against the real workbooks — reproduces the old inline loop's 224/224
(8 tenders × 28 days), but now genuinely checked rather than asserted:**

```
AMEX  R↔D  28/28   CASH  T↔F  28/28   MASTER  Z↔H  28/28   MYDEBIT  AA↔J  28/28
ONLINETRANSFER AC↔L 28/28   TNG AH↔N 28/28   VISA AL↔P 28/28   CV50 V↔R 28/28
TOTAL: 224/224
```

**The one thing worth flagging:** the old code's inline loop **always reported
`verdict: "MATCHED"`, unconditionally** — it summed `total_matched`/`total_checked`
into a match string but never once branched on whether they were equal. The 224/224
you saw in the demo happened to be real, but the code had no way to have told you if
it weren't. `_dispatch_per_tender` actually checks: `MATCHED` only when every
tender agrees on every day, `GENUINE_VARIANCE` otherwise — verified with a synthetic
one-tender mismatch (`223/224`, correctly flagged).

**One schema constraint shaped the design:** `recon_results_j_residuals` is
`additionalProperties: false`, `{day, diff}` only — there is nowhere to record
*which tender* a residual belongs to. That breakdown goes into `narrative`
(`"223/224 tender-day pairs matched... Diverged: AMEX."`) rather than being silently
dropped. Same tradeoff `xtie-001`'s `_xtie_sides` hit, same resolution: the audit
trail survives in the field built for prose, because the structured field has no room
for it.

**Design note, same shape as `lag`:** `per_tender` has genuinely two real files, so
its packet carries a `tie` — but that `Tie` is descriptive only, listing all 8 columns
on each side with no `Transform.combine`. Combining would be the exact bug this kind
exists to avoid: an AMEX overstatement summed against a CASH understatement inside one
column would net to zero and hide both. Execution runs 8 separate `verify_tie` calls
against `catalog["per_tender"]["tenders"]`, never against the packet's `Tie`.

**A gap found and fixed in items #1/#2's own work while doing this one:**
`test_run_p3_matches_real_filenames_that_diverge_from_the_demo_fixture`
(`test_db_runner.py`) still asserted the OLD four-recon written set from before any of
#1–#3 shipped — Postgres-gated, so it had been silently stale through both previous
sessions without failing anything. Updated alongside tie-002's own tests.

---

### Tier 2 — the orch is flying blind on data it should already have

#### 5. `recon_data_report` drops the residual *amounts* — ✅ DONE

Highest-value item after the cross-tie work.

```sql
-- backend/store/migrations/organization/001_init.sql:1081
(select jsonb_agg(d.value -> 'day')
   from jsonb_array_elements(coalesce(r.residuals, '[]'::jsonb)) d) as residual_days
```

`query_recons` hands the orch residual **days** but not the **diffs**. So even as a
stopgap while #3 is unbuilt, the orch *structurally cannot* spot a cross-family
correlation conversationally — netting needs signed amounts. It would have to call
`get_recon` on every recon individually to reassemble what one view could return.

Fix: add `residual_amounts`, or return the full residual objects.

**What shipped** — the full objects, beside `residual_days` rather than instead of it
(the day list is what the recon cards render, and `read_model.get_workspace` hands the
view straight to them):

| change | file |
|---|---|
| `residuals` added to the view — the signed `{day, diff}` objects | `notes/add-orch/table2.md`, regenerated into `migrations/organization/001_init.sql` |
| catch-up for an already-provisioned database (`create or replace view`) | `migrations/adhoc/2026-08-26_recon_report_residuals.sql` |
| `build_recon_report()` — the view as a function, for the stores that have none | `store/recon_report.py` (new) |
| `query_recons` derives the directory when there is no view to read | `harness/orch/tools_read.py` |

**Two things found while doing it:**

1. **The disk path returned nothing at all.** `recon_data_report` is registered
   `read_only=True` for *every* store (`layout.py:96`), so `_project_recon_report`'s
   own `if spec_for(...).read_only: skip` fired on `JsonStore` too — the projection
   never wrote the document, and `query_recons` caught the `NotFound` and answered
   `[]`. Any JSON-backed run saw a case with no recons on it. `build_recon_report` is
   the same pattern `findings.build_findings_log` already uses: a view Postgres
   computes in SQL is a pure function everywhere else.
2. **`generate_from_table2.py` pointed at a file that no longer exists**
   (`notes/table2.md`; it moved to `notes/add-orch/`), and `001_init.sql` had been
   hand-edited since — the `orch_activity` table and its domain existed only in the
   generated file. Regenerating would have silently deleted the live activity feed's
   schema. Path fixed, and both blocks moved back into `table2.md`, so the generator
   is faithful again.

The arithmetic this unblocks, from the real case: Feb 5 is off by −521 on recon-004,
−253 on recon-005 and −962 on recon-006 — which is the −1736 the cross-recon escalates.
From the directory alone, in one call.

#### 6. ~~Live seeder writes a thinner definition than the migration~~ — WRONG, withdrawn

An earlier draft claimed `run_p3_for_case` gives the orch less than the migration
because it omits `kind` and `sheets`. **`recon_data` has no `kind` or `sheets`
column** (`001_init.sql:1000`) — the migration passes them and Postgres drops them,
exactly as `recon_adapter.py:379` documents for `_legacy_id`:

> `_legacy_id` is NOT a column on `recon_data` — the projection puts it in the dict it
> writes, but nothing persists it

So the two paths produce identical rows on Postgres, and the difference exists only in
a `JsonStore`. There is nothing to fix here. **If case-002 feels thinner than
case-001, look elsewhere** — most likely at the coverage gap (items 1–4) and at #5.

#### 7. Bucket 7 has no door — ✅ DONE (one door, over `folded_shape`)

`p2a2_5_folded_shape`, `p2a2_5_formula_edges`, `p2a2_5_case_shape` are written every
run and read by nothing (`store/layout.py:245-250`). None of `tools_read.py`'s 14
artifacts is a `p2a2_*`. Even one read tool over `folded_shape` would give the orch
label structure it currently has no access to at all.

**What shipped:** `query_label_patterns(source_file_name?, contains?, pattern_id?)` —
one entry per label template, with `dims_coverage`, `leaf_count` and two sample labels;
`member_ids` only when a single `pattern_id` is asked for, because 28 transaction ids
per daily column is the point of that query and noise in a listing. `contains` is
case-insensitive on purpose: the same tender is `ALIPAY` in one workbook and
`Alipay+ - Wallet (EDC)` in another, and that is exactly the pair the orch is looking
for. Catalogue is now 24 read tools; `tools.md` §2 and the two count assertions
updated with it — including `query_files`, which had been added to the code without
ever reaching the doc or the test (both were asserting 22 against a 23-tool array, and
had been failing on `main` before any of this).

**Not a quarantine breach, and the test says so:** a pattern is a template, its samples
and its dims — never a value, never a cell address. `test_label_patterns_carry_no_cells`
holds that.

`p2a2_5_formula_edges` and `p2a2_5_case_shape` still have no door. `formula_edges` is
`[]` on this case (these workbooks arrive as values, not formulas), and nothing has
asked for `case_shape` yet — one door was the item.

---

### Tier 3 — guidance quality

#### 8. There is no `wake` equivalent — ✅ DONE (assembled in code, not restored as a call)

- **Old:** `agent_recon.wake(batch, findings_tail, active_hypotheses)` — a dedicated
  LLM step, run immediately before each wave, that saw everything found so far and
  authored per-tie guidance from it.
- **New:** guidance is whatever the orch model typed into `assign_task(dispatch=...)`,
  with nothing forcing it to have called `get_findings_log` first.

Either restore the wake step, or have the dispatch path assemble findings and
hypotheses into the packet mechanically rather than trusting the model to have done
its reading.

**Took the second option.** Code cannot forget to read, it costs no model call, and a
packet is already a record — so what a sub-agent was shown stays auditable.

| change | file |
|---|---|
| `_wake_context(recon_id, related)` — every other recon's verdict and SIGNED residuals, plus the case's working notes | `harness/agents/recon_adapter.py` |
| `findings=` on all three packet assemblers, landing in `context["findings"]` | `harness/agents/assembler.py` |
| the sub-agent's prompt names it, and the system prompt says what to do with it | `harness/agents/suba_tie_ai.py` |

Sibling recons sort to the front (the other half of a `pair`, a cross-tie's members) —
an equal-and-opposite residual only means anything against the tie that carries it.
Capped at 12 recons and 12 notes: a packet is a prompt, and a case with fifty recons
must not turn every dispatch into a directory listing.

This is where item #5 pays off twice — the wake context carries `residuals`, not
`residual_days`, so "my sibling is off by the equal and opposite amount on this day" is
a fact in the packet rather than something a worker would have to go and derive.

#### 9. Hypotheses do not come back — ✅ DONE

`_prework_hypotheses` only forms the swap-netting hypothesis from a tie's `pair`.
A hypothesis already promoted to `case_state_working_notes` is never fed back into a
later packet's `active_hypotheses`. The old `HypothesisStore` had an explicit
`apply_to` step for exactly this.

**What shipped:** `_promoted_hypotheses()` reads them back out and `_active_hypotheses()`
merges them with this run's prework, deduped by id — **prework wins a collision**,
because it was computed against this dispatch's own cells minutes ago and carries the
days, where the promoted copy is a sentence an earlier run wrote. Every dispatch kind
gets them now, including `internal_consistency` and the deterministic ones, which were
passing `active_hypotheses=[]` literally.

Parsed back out of the note text (`"{id} ({support}): {statement}"`) because that is the
shape `promote_notes` writes. A note that does not parse is still handed over, as a
statement under the working-note id: losing case knowledge because a string missed a
regex is the worse failure. And reading one back does **not** re-promote it — only what
a dispatch computed itself is a new finding, or every re-dispatch would write another
copy of every note the case already carries.

---

### Tier 4 — the symbolic layer

#### 10. measures → inventory → planner — ⬤ STEPS 1 AND 2 DONE, STEP 3 OPEN

Per §6: assign `measure` (Sub-C equivalent), build `measure_inventory` in code, then
replace `run_p3_for_case` with the constrained planner call + validator + re-prompt
loops. Only then can `TIE_CATALOG` be deleted.

**Do not start here.** Items 1–4 are what recover demo-quality *output*; item 10 is
what makes it work on a case nobody has hand-mapped. Different goals, and the first is
much cheaper.

**Step 1 — assign measures. ✅** `pipeline/measures.py`, wired as a stage
(`python -m pipeline --stage measures`, and part of `--stage all`; deliberately NOT on
the upload path, which would re-run it on every file). One schema-constrained call per
batch of 40 patterns, over LABELS ONLY — a whitelist of seven pattern fields is what
enforces that, so a field added to `Pattern` later does not silently start travelling
to a model. 4993 transactions fold into 352 patterns, so the real case is labelled in
nine calls rather than per row.

Code validates, the model proposes: an assignment naming a measure the case's own
registry snapshot does not carry is rejected, itemised, and sent back **once** — G1's
own §3 step-3 re-prompt. What is still invalid after that is dropped and reported,
because a pattern with no measure is a gap you can see and a wrong one is not.
`{measure, flag_type, flag_description}`, exactly the §6 shape.

**Step 2 — `build_measure_inventory`. ✅** Ported field-for-field from
`demo-bfor-orch:…/recon/planner.py:84`, so a plan produced against it means what it
meant there. **One forced deviation:** G1 filtered on `node_role == "leaf"`, derived
from the formula graph, and `p2a2_5_formula_edges` is `edges: []` on this case — these
workbooks arrive as values, not formulas. The roll-ups are in the labels instead
(`Subtotal.ALIPAY`, `Grand Total.ALIPAY`), which is what `flag_type` is for and why
step 1 asks for it. Summing a column and its own subtotal is double the side.

What it produces on the real case, with measures assigned: one entry per
(file, measure) with period min/max, grains, outlets and `outlet_ever_null` — including
that SPA carries no VISA row on Feb 1, where the Sales Summary covers all 28 days. That
asymmetry is the kind of thing a planner has to see and a filename cannot tell it.

**Step 3 — the planner. ✗ NOT DONE, and deliberately.** Two things are still missing,
and neither is a day's work:

1. **A measure → coordinate compiler.** §5.2 is still true: a plan entry naming
   `clearing.card.visa` in two files is not executable against a `CellStore`, which
   resolves `Selector(["AL","Z"], row_start=9, row_end=36)`. The path now exists —
   measure → patterns → member transactions → `source_cell` — but 42.5% of the real
   case's transactions have a **null** `source_cell` (`001_init.sql:977` documents
   exactly this), so compiling a side is its own problem with its own failure modes.
2. **Nothing to validate the planner against offline.** The planner is one more
   non-deterministic call, and the only acceptance criterion that means anything is
   "does it reproduce the seven catalogue ties on chua-a-2026-02". That needs real
   model runs of both new calls; it cannot be asserted from fixtures.

Shipping a planner on those terms, and deleting `TIE_CATALOG` behind it, would put the
7-of-7 coverage items 1–4 just restored at risk to remove a hand-written file that is
currently working. The prerequisite it was blocked on is gone — there is a symbolic
layer to plan over now — but step 3 is its own piece of work with its own validation
budget.

---

### Suggested order

```
1                ✅ done — internal_consistency / tie-007
2                ✅ done — lag / tie-006
3                ✅ done — cross-tie / xtie-001
4                ✅ done — per_tender / tie-002  (coverage now 7 of 7 ties + the escalation)
5                ✅ done — signed residuals in the directory (+ the disk path returned nothing at all)
8                ✅ done — wake context assembled in code, not restored as a model call
7                ✅ done — query_label_patterns, Bucket 7's first door
9                ✅ done — promoted hypotheses come back as active ones
10               ⬤ steps 1–2 done (measures + inventory); step 3 (planner) open
```

(6 is withdrawn — it was based on a wrong reading of the schema.)

**Found while doing 5–10, unrelated to any of them:** `store/project.py` wrote
`case_metadata` and then `client_metadata`, which is a `DEPRECATED_ALIAS` of the *same*
artifact — so on a `JsonStore`, where a singleton is one document, the second write
REPLACED the first. `period`, `measures`, `tolerance_policies` and `tie_types` were
gone on every disk-projected case, and present on Postgres, where an upsert only
touches the columns it names. Two tests had been failing on `main` because of it. Now
one merged write. `backend/pipeline/tests` also joined `make test`, which had never run
them.

### Beyond the ten — agent-recon exists now

Not one of the items above: those were about recovering the demo's *output*.
This is the layer `reAct.md` §8 specifies and the code did not have — the
middle of orch → agent-recon → subA was an adapter with no decision in it, so
§14's three agent-recon decisions had gone up (which recons, in what order, to
the orch picking ids off `TIE_CATALOG`'s seeded list) and down (how to read a
residual, to `suba_tie_ai`, the layer §14 says decides nothing).

| phase (§8) | what shipped |
|---|---|
| 1 OBSERVE | `_observe()` — the task, each recon's definition, plan phase, attempts and residuals. `R-43` resolved here, once |
| 2 THINK / 3 ACT | `agent_recon.run()` — a real tool-calling loop. Reads: `get_recon`, `query_recons`, `get_recon_plan`, `get_working_notes`, `get_file_profile`. Actions: `amend_plan`, `ensure_file_profiled`, `subA_recon`, `subA_crosstie` |
| 4 GATE | `agent_recon_gate()` — pure function: did every requested recon return a valid Outcome, and what did the subA gate below say |
| 5 SUBMIT | unchanged — promote, then the `recon_agent_submitTo_orch` write that is the upward trigger |

**Schemas here, implementations there.** `agent_recon.py` never imports
`cellstore` and never receives one; `recon_adapter._task_tools` owns the store,
the worker and the harness. `R-42` by construction, not by prompt.

**`R-21` is enforced**: an assistant message carrying tool calls with no
`content` is rejected and re-asked. **`R-44`**: `_MAX_READS = 15` as a
sub-budget of `_MAX_TOOL_CALLS = 48`, and exhausting it redirects rather than
ending the task. **§11.1's warning** fires before the cap bites.

**The plan is real.** `recon_plan` is writable by `agent-recon` and was written
by nothing — `get_recon_plan` returned an empty table on every case.
`draft_plan_entries` seeds one entry per recon (additive, idempotent); the gate
moves `phase` from the verdict; `amend_plan` lets the decider confirm, waive or
mark a document missing — and **refuses** `tied` / `open_exception`, which
report an outcome. Same rule as the orch having no `declare_goal_achieved`.

**The gate chain is joined up.** `gate.py` now refuses to count a resolved gap
as evidence when the task serving it failed the agent-recon-gate (superseded by
a later returned task, per `R-45`). That is §13's "composes task gates", which
was the one link not actually wired.

**Still open here:** concurrent dispatch (`R-50/51/52`, §10.2) — several
`subA_recon` calls in one assistant message still run one after another; and
the `suba_tie.py` → `suba_recon.py` filename ripple §10.1 records as "docs
updated; code not yet". Neither changes what a task decides.

---

### Salvage inventory — what is still in the tree

| Function | Location on `main` | Callers |
|---|---|---|
| `diagnose_lag_tie` | `suba_tie.py:166` | ✅ `recon_adapter` |
| `diagnose_cross_tie` | `suba_tie.py:225` | ✅ `suba_crosstie` (still the only direct caller — by design) |
| `escalation_candidates` | `suba_crosstie.py:31` | ✅ `recon_adapter` |
| `suba_crosstie.run` | `suba_crosstie.py:44` | ✅ `recon_adapter` |
| `net_residuals` | `services/p3-reconciliation/residuals.py:34` | ✅ `suba_crosstie` (via escalation_candidates) |
| `merge_day_pair` | `residuals.py:58` | tests only |
| `assemble_internal_consistency_packet` | `assembler.py:43` | ✅ `recon_adapter` |
| `internal_consistency` objective | `suba_tie_ai.py` (`read_cell`, `resolve_formula`) | ✅ `recon_adapter` |

Nothing in this table needs to be written. It needs to be **called**.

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
| `recon_data` has no `kind`/`sheets`/`_legacy_id` column | `001_init.sql:1000`, [recon_adapter.py:379](backend/harness/agents/recon_adapter.py:379) |
| 17 real v2 sessions with LLM call logs | `demo-bfor-orch:cases/chua-a-2026-02/sessions/session-{8..27}/llm_calls.jsonl` |
| Outcomes vary run to run (not replayed) | `…/p3/session-{20,23,25,26,27}/work/tie/tie-00{4,5}/a1/3_outcome.json` |
| xtie-001 absent in sessions 20 and 27 | `git ls-tree -r origin/demo-bfor-orch -- cases/chua-a-2026-02/p3/session-27/work/tie/` |
| `force_verdict` only relabels a real clean match | `demo-bfor-orch:backend/agents/suba_tie.py:52` |
| `suba_crosstie.py` has zero importers on `main` | `grep -rln "import suba_crosstie" backend --include='*.py'` → empty |
| `internal_consistency` fully supported by `suba_tie_ai` | [suba_tie_ai.py:183](backend/harness/agents/suba_tie_ai.py:183) (`read_cell` / `resolve_formula`) |
| `diagnose_lag_tie` / `diagnose_cross_tie` intact | [suba_tie.py:166](backend/harness/agents/suba_tie.py:166), [suba_tie.py:225](backend/harness/agents/suba_tie.py:225) |
| Report view drops residual amounts, keeps days | `backend/store/migrations/organization/001_init.sql:1081` |
| `escalation_candidates` / `suba_crosstie.run` intact | [suba_crosstie.py:31](backend/harness/agents/suba_crosstie.py:31), [suba_crosstie.py:44](backend/harness/agents/suba_crosstie.py:44) |
| session-9 fixture: -1736.00 (Feb 5) / -2051.00 (Feb 11), TAXONOMY_GAP | `tests/fixtures/cases/chua-a-2026-02/p3/session-9/work/tie/xtie-001.json` |
| design docs flag recon-x01's null sides as "needs a decision, not a note" | `notes/add-orch/table2.md:2388` ("Still open" section) |
| database.md's cross-recon side example is two-sided (swap-netting), not the 3-way escalation | `notes/add-orch/database.md:252-258` |
| `DispatchPacket` required a `tie` for every objective except `internal_consistency` | [contracts/dispatch.py](backend/contracts/dispatch.py) `__post_init__`, pre-fix |

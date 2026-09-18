## Dashboard

**What is not yet true.** The other five docs say what the system *should* be; this one says where
reality differs, what has no design home yet, and what was deferred on purpose — with the trigger for
each, so nothing is rediscovered by accident.

**Scope discipline:**

- **This doc** — gaps, divergences, deferrals. Nothing here is a design decision.
- **Design decisions live in their own doc and are never restated here** — `database.md` (artifacts) ·
  `reAct.md` (loops) · `orch-memory.md` (orch artifacts) · `tools.md` (tool catalogue) ·
  `assembler.md` (resolution). This doc points; it does not copy.
- **Except § 1**, which owns provisioning outright, because no design doc covers it.

> **Legend.** ✅ = decided · 🚩 = open, **each carries an ID** (`P-nn`) — index at the end.
> Every deferred item carries a **trigger**: the thing that should make us revisit it.

---

## 1 · Provisioning — the layer with no design doc

Everything that must exist before an agent can do anything. No agent appears here except as a
consumer.

✅ **No agent creates a case.** The orch's first act is `case_overview()`, which counts over Bucket 2.
If Bucket 2 is empty the orch has nothing to orient on and no tool to fix that. The only agent-facing
hook into this layer is `ensure_file_profiled` (`reAct.md` § 10.1.1) — a **refresh**, not a create.

| Tier | Scope | Cadence | Owner |
| ---- | ----- | ------- | ----- |
| **Config** — `input/registry/`, `input/tie_catalogue/` | not case-scoped | versioned, rarely | human |
| **Case bootstrap** — `case_metadata` + `client_metadata` | one case | once, at creation | human |
| **Derivation** — p1 → p2a2 | one file | every upload, and on refresh | code (**p1 is an LLM**) |

**Config** is the domain model — measures, tolerance policies, tie types. A case *snapshots* it at
creation (`registry_version`, `catalogue_version`), which is what lets a reconciliation run months
later be read against the rules in force when it ran.

**Derivation**, as it exists:

| Stage | Nature | Per | Writes |
| ----- | ------ | --- | ------ |
| **p1** sheet extractor | **LLM — one full-sheet snapshot call per sheet**; no no-API-key path | file | `cases/<id>/p1/r_<stem>/{1_fidelity, 2_schema, 3_result, 4_clean, 5_llm_in, 5_llm_out}.json` |
| **p2a** shape & board | deterministic | file | shape / position_map / board |
| **p2a2** case prep | deterministic | **case** | `cases/<id>/p2a2/{0_case … 5_case_all_transactions, 5_case_shape, 5_formula_edges}.json` |

Driven by `run-config.txt` + `make run`; `process = p1, p2a2, p2a, p3, p4` selects stages, and a
skipped stage reads back its last output from disk. p1's cost is why `reAct.md` `R-59` gives profiling
its own budget pool.

### The gaps

**Read against `database.md`, not against what is on disk.** `case.json`, `p1/r_<stem>/` and the
`p2a2/*` stage files are the **old architecture** — `database.md` already names their replacements
(*"case_metadata.json (Previously case.json)"*, *"file_profiles/ (Previously profiles/)"*). Their
existence is migration debt (§ 2), not an open question. What follows is only what the canonical spec
does **not** answer.

🚩 **`P-01` — nothing mints a `file_id`. Start here.** `database.md` specifies a **stable `file_id`**
on every file, precisely because a mnemonic is a label: a re-sent corrected workbook inherits key `SS`
and every historical reference silently retargets. `column` / `cell` ref_ids now depend on it
(`file-001!Sheet1!AL`), and `file_profiles/` is keyed by it. **The reference format the design settled
on has no producer.**

🚩 **`P-02` — the disk is organised by pipeline *stage*; `database.md` is organised by *bucket*; nothing
maps between them.** The missing **projection step** is the real gap and it stands. What was wrong was
the producer column — ✅ **corrected 2026-08-05 by an audit of `chua-a-2026-02`**
(`agent-task.md ⓪`, reproducible via `notes/audit_sources.py`). Two artifacts have producers this
table said they lacked, and one is blocked deeper than "nothing produces it".

| Canonical artifact (`database.md` B2) | Produced by | Status |
| ------------------------------------- | ----------- | ------ |
| `file_profiles/<file_id>.json` | ✅ **`profiler_scan`**, as `p3/case-memory/profiles/<filename>.json` — **not p1** | **no projection step**. p1's `r_<stem>/*` carries none of the specified fields; the profiler's records carry most of them |
| `case_all_transactions.json` | p2a2, as `5_case_all_transactions.json` | a numbered stage output, not the artifact. `measure` and `number_format` are null on all 4993 rows |
| `transaction_group.json` | — | **blocked on `measure`**, one level deeper than "no producer": `input/registry` defines the measures, but **nothing assigns one to a transaction**. Building the group producer alone would not help |
| `recon_data_report.json` | — | a projection over `recon_data` + `recon_plan`; the projection step produces it |
| `append_note_accrued.json` | ✅ **`profiler_scan`**, as per-sheet `anomaly_notes` | **no projection step**. `database.md` B3 already routes these here (*"profiler data-quality findings (E22 bug) → append-notes"*); 6 exist on this case today |

✅ **`content_hash` is not missing — it is `sha256` on the profiler's record**, and on
`chua-a-2026-02` all four match a fresh hash of the current `input/*.xlsx`. So
`ensure_file_profiled`'s staleness check has both sides of its comparison already. What is missing is
only the **name**, which the projection step maps.

✅ **`P-03` — closed. All four fields have a source; only their destination was open.** The flag was
written as *"has no home"*, which was wrong in the direction that matters: the **intake manifest
already carries every one of them**. `cases/chua-a-2026-02/case.json` holds `period: {start, end}`,
`entity_type: "sdn_bhd"`, `country: "Malaysia"`, and a per-file `outlet`. So this was never a missing
producer — it was an unmade routing decision, now made:

| Field | Home | Why |
| ----- | ---- | --- |
| `period` — `{start, end}` | **`case_metadata`** — extend the canonical shape | Every recon is period-scoped; the domain model is meaningless without knowing which period it governs |
| `entity_type` · `country` | **`client_metadata`** | Facts about the entity, which is what that artifact is for. This is also what settles `P-04` |
| file → `outlet` | **`file_profiles`**, per file | `case_all_transactions.dims` already carries `outlet` per row, so the mapping must resolve per file |

(`client_notes` / `user_notes` need no home — the append-note and working-note patterns supersede them.)

✅ **`P-04` — closed, and `client_metadata` survives.** It was flagged as *"specified and nothing
writes it"*, with its fate resting on `P-03`. `P-03` resolved in its favour: `entity_type` and
`country` land here, so it holds real content rather than one field and a timestamp. `client_id` comes
from the same manifest. The projection step writes it.

🚩 **`P-05` — is p2a in the accounting path at all?** Its CLI takes `--client --year --entity --state`
and writes shape / position_map / board — tax vocabulary. This case is `mode: accounting`,
`country: Malaysia`. Possibly `process = p1, p2a2` is the whole accounting chain, and p2a is the tax
branch only.

🚩 **`P-06` — case creation has no owner and no trigger.** Today a case begins because a human writes a
manifest and runs `make run`. Hosted, something must accept an upload, mint `case_id` and `file_id`s,
snapshot the config, run derivation, then wake the orch. Under `reAct.md` § 2.3 the natural shape is
the one used everywhere else — **the upload is a write, and the write wakes the profiler** — making
this **boundary 0**, upstream of the six already charted.

---

## 2 · Code behind spec

Decisions are made and recorded; the code has not caught up. None of these is an open question.

| Area | Spec says | Code does |
| ---- | --------- | --------- |
| **the orch** | `reAct.md` §§ 3–7 — a five-phase loop | `orchestrator.py` is a **simulation**: hardcoded chat rows, *"simulate the human answering"*, a fixed script |
| `subA_recon` | the layer name (`R-49`) | still `subA_tie` / `suba_tie.py` / Entity `subA-tie` |
| gate re-execution | runs on both LLM paths (`R-56`) | `reexecute_fn=None` at both call sites — **has never executed once** |
| gate result | `recon_data.results[].gate` | an undocumented `2.5_gate` stage inside `work/tie/*.json` |
| retry continuity | packet carries `prior_attempt` (`R-57`) | the parameter exists and is **never passed** — every retry is a fresh run |
| worker fuses | one fuse, tool calls only | two, and `_MAX_TURNS` never binds (`tie-007` died at 19 calls on turn 6 of 14) |
| dispatch | emit independent ties **together** (`R-50a`) | prompt says *"one dispatch call after another"* — kills the fan-out |
| findings | `orch_findings_log` is a recomputed **view** | a stored, denormalised `findings.jsonl` |
| tie storage | `recon_data.json` | `TIE_CATALOG` + `work/tie/*.json` |
| case config | `case_metadata.json` | `case.json` — *"Previously case.json"* is already in the spec |
| file profiles | `file_profiles/<file_id>.json` | `p1/r_<stem>/` — *"Previously profiles/"* |
| hypotheses | working notes, `note_type: hypothesis` | `hypotheses.jsonl`, `hyp-*` ids |
| answers | `answer_ids` (`R-55`) | `answers: [{question_id, text}]` — **the model retypes the human's words** |

**Not built at all:** the change feed and its relational store (`R-48`) · the resolver registry
(`assembler.md` `R-53`) · concurrent dispatch (`R-50/51/52`) · `A1 = fold(A2)` (`M-15`).

✅ **The test suite was 9 failed / 108 errors on `main`; it is now 316 passed, 0 failed.** Resolved
2026-09-18. One root cause: the value-recon rewrite (`3bb610e`) removed `recon_data_definition`,
`recon_data_results` and `transaction_group` from `store/layout.py`, but the legacy projection
`store/project.py` still wrote them, and every orch test fixture was that projection. What was done:

- **Removed — tested a superseded concept:** `store/tests/test_project.py` (the projection itself),
  `pipeline/tests/test_measures.py` (measures/roles, superseded per `agent_recon.py`'s own docstring),
  five SINOPAY lag tests in `p3-reconciliation/tests/test_pipeline.py` (they import the archived
  `suba_tie`), nine `run_p3_*` tests in `test_db_runner.py` (the tie seeder; hidden behind the Docker
  skip, so they would have failed the moment Postgres was available), and `test_acceptance.py` with
  its golden manifest (tie ids, day residuals, and the archived `recon_adapter.live_worker`).
- **Kept — tested live behaviour behind a dead fixture:** ~80 orch tests (the R-19 nudge, R-14
  synthesize gate, OBSERVE cursors, close-out, entry routing, session titling). Their fixture is now
  `orch/tests/case_seed.py`, a current-world case written through the live writers. About 20 needed a
  real id or tool name (`recon-004` → `recon-001`, `query_recons` → `query_relationships`).
- **The stale fixture was hiding live bugs, because it certified readers against a shape no
  production writer produces.** Fixed, each pinned by a test verified to fail on the old line:
  - `append_note_accrued` read as `pointed_at` / `note_type` / `note_content` (live: `appended_to`,
    `type`, `message`) in `tools_read`, `findings.py`, `gate.py` and `run._run_notes`. **Net effect on
    every real case: the orch-gate's `flags` was always empty, so the reply's "Worth flagging" never
    reported a data-quality finding (R-15)** — the E22 copy-paste bug included — and `case_overview`,
    `get_append_notes` and `cell` refs never found a note.
  - `file_profiles.sheets` read as a dict (it is `text[]`) — **every orch `get_file_profile` raised**,
    and a `column` ref crashed the resolver.
  - A working note's `residual_gap` read from the top level (it lives on each `note_content` entry) —
    every working note reached the orch with `residual_gap: None`.
  - `test_entry.py` made one **real** model call per `trigger` through the unstubbed session titler —
    minutes of 429 backoff with no credits, real spend with them. Now stubbed (autouse).

✅ **The dead code is deleted, and `make test` now covers `value_recon`.** 2026-09-18.
`store/project.py`, `store/fresh_case.py`, `harness/agents/recon_runtime.py`, `pipeline/measures.py`,
`pipeline/recon_specs.py`, `store/recon_report.py`, `contracts/recon_spec.py`, the
`tests/fixtures/recon_specs/` pack, and `db_runner.run_p3_for_case` / `run_measures_for_case`. Every
live importer of each sat inside that same cluster. The `measures` stage is gone from `run_case` and
`python -m pipeline`: it was **on by default** and persisted nothing, so every `make pipeline` paid for a
model call with no effect. `tests/fixtures/cases/chua-a-2026-02` stays — the p2a2 tests, `test_db_runner`,
`test_rows` and `clientapi/resolve.py` still read it.

`backend/value_recon/tests` was not in `make test`; it is now. It took **164s** because two
`test_phase0.py` tests called the real `run.trigger()` unstubbed and swallowed whatever `drive()` raised
— it raised only because the model call failed, so with credits it would have run a real, billed orch
round. Now stubbed at the model boundary: 0.3s. `make test-acceptance` collects nothing and exits 5 until
a value-recon golden case exists.

✅ **No relationship or match had ever been created on Postgres.** Found 2026-09-18 from the worker log
(`KeyError: 0` on a plan approval). The application's pools are opened with `row_factory=dict_row`
(`routing.py`), and `PgReconRepo` read three scalars positionally — `_next_ref` (every relationship and
match id), `open_run` and `add_combinations` — so every plan approval, run and match crashed. Fixed by
asking for `tuple_row` explicitly, as `PgStore` already did. Verified on both live organizations: plan-01
on `case-001` then approved and wrote `relationship-001`, the first relationship either database has held.

🚩 **The Postgres test pool does not match production.** `store/tests/conftest.py` opens its pool with the
default tuple rows; production uses `dict_row`. That mismatch is exactly what let the bug above pass every
test. Switching the fixture to `dict_row` is the fix, but those tests need Docker and could not be run
when this was found, so it is recorded rather than changed blind.

🚩 **Still outside `make test`:** `backend/services/client-api/tests`.

---

## 3 · Deferred by decision — and what should trigger a revisit

Each of these was decided *not* to do. The trigger is the condition that makes it wrong to keep
deferring.

| Item | Deferred because | **Trigger** |
| ---- | ---------------- | ----------- |
| `R-47` — collapse partial-answer sections in the UI | presentational only; no backend artifact depends on it | a frontend exists to collapse them in |
| `R-58a` — atomic claim for simultaneous last-task wakes | impossible while a round dispatches one task | the orch dispatches **more than one task per round** |
| `R-58b` — a lease, for a silently dead invocation | visible with one process | **more than one orch process** runs |
| `R-25` — subA as sub-agents | answered by evidence, not argument | `R-50` lands and the speedup is measured |
| `case_overview(section=…)` | ~15 integers is cheaper than the call carrying them | the count set grows enough that returning all of it stops being free |
| `R-11` — the stored per-round verdict | kept **only** until a replay can recompute it | `M-15`'s fold lands — then delete it, a replay always wins over a stored copy |
| `_MAX_PROFILE_RUNS = 2` | a guess | first time it binds in normal operation |
| `_MAX_READS` 40 / 15, `_MAX_TOOL_CALLS` ~30 | fuses, not optimisers; guesses without telemetry | any of them binds in a run that was otherwise healthy |

---

## 4 · Watch list — not flags, but things that will bite

- **`R-53`'s closure test is the only mechanism that catches drift** between `database.md`'s Reference
  table and what the code names. Until it exists, every id-vs-artifact mismatch is found by reading.
- **`M-23` depends on `R-53`.** Replay fidelity is one line inside `resolve()` — but only once
  `resolve()` exists. Until then a replay silently resolves against today's records.
- **`P-01` blocks an approved tool; `P-02` no longer does.** `column` / `cell` refs still cannot
  resolve without `file_id`. But `ensure_file_profiled`'s staleness check is **unblocked** — the
  profiler already writes `sha256`, which is `content_hash` under another name.
- **The profiler is a first-class Entity with a half-charted boundary.** It writes case data and raises
  questions the orch must surface, boundary 4/4′ covers agent-recon triggering it, but `P-07` — how a
  case starts at all — is still open.

---

## Flag index — open items only

| ID     | Where | Open question                                                                     |
| ------ | ----- | --------------------------------------------------------------------------------- |
| `P-01` | § 1   | **Nothing mints `file_id`** — `column` / `cell` refs and `file_profiles/` need it. `agent-task.md ②` mints it for the sandbox; the **hosted** answer is `P-06` |
| `P-02` | § 1   | **Narrowed** — the missing projection step stands; producers corrected. Genuinely unproduced: `transaction_group`, blocked on `measure` |
| `P-05` | § 1   | Is p2a in the accounting path at all, or only tax?                                |
| `P-06` | § 1   | Case creation has no owner and no trigger — the un-charted **boundary 0**         |

**Closed 2026-08-05** by the `chua-a-2026-02` source audit (`agent-task.md ⓪`): `P-03` (all four
fields are in the intake manifest — a routing decision, not a missing producer) and `P-04`
(`client_metadata` survives and gains real content). Both are marked ✅ inline in § 1.

🚩 **New, from the same audit — `measure` has no producer.** `input/registry/acct-1.0.json` defines
the measure vocabulary and `case_all_transactions` carries a `measure` field, but **no stage assigns
one**: all 4993 rows on this case are null. This is what blocks `transaction_group`, and it is a
finding in its own right rather than a sub-point of `P-02` — a measure is how a transaction is
*classified*, which is a judgement, and no stage currently owns it. **Trigger:** a recon needs to cite
a traceable subtotal rather than a sheet range.

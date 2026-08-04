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
maps between them.** This is one gap, not several:

| Canonical artifact (`database.md` B2) | Produced by | Status |
| ------------------------------------- | ----------- | ------ |
| `file_profiles/<file_id>.json` | p1, as `r_<stem>/{1_fidelity … 5_llm_out}.json` | **no projection step**; and none of `content_hash`, `uploaded_at`, `supersedes`, `superseded_by` is produced at all |
| `case_all_transactions.json` | p2a2, as `5_case_all_transactions.json` | a numbered stage output, not the artifact |
| `transaction_group.json` | — | **nothing produces it** |
| `recon_data_report.json` | — | **nothing produces it** (spec: regenerated on change) |
| `append_note_accrued.json` | — | **nothing produces it** |

`content_hash` is the sharp end: it is what `ensure_file_profiled` reads to decide staleness, so an
approved agent tool depends on a field no stage writes.

🚩 **`P-03` — `case_metadata` has no `period`, and three fields have no home.** The canonical shape is
`case_id`, `mode`, `registry_version`, `catalogue_version`, `measures[]`, `tolerance_policies`,
`tie_types[]` — the **domain model**. It carries nothing about *which* case this is:

| Field | Needs a home |
| ----- | ------------ |
| `period` — `{start, end}` | **the important one.** Every recon is scoped to a period; a case without one is undefined |
| `entity_type` (`sdn_bhd`) · `country` (`Malaysia`) | facts about the entity — but `client_metadata` is specified as *"identity metadata only"*, i.e. `{client_id, updated_at}` |
| file → `outlet` mapping | `case_all_transactions` carries `dims: {period, outlet}`, so outlet must be derivable per file. `file_profiles` does not list it |

(`client_notes` / `user_notes` need no home — the append-note and working-note patterns supersede them.)

🚩 **`P-04` — `client_metadata.json` is specified and nothing writes it.** `{client_id, updated_at}`,
listed in the orch's non-overlap ledger as readable. No such file exists, no stage produces one.
Whether it survives depends on `P-03`: if `entity_type` and `country` land there it earns its keep; if
not, it holds one field and a timestamp.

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
| findings | `findings_log` is a recomputed **view** | a stored, denormalised `findings.jsonl` |
| tie storage | `recon_data.json` | `TIE_CATALOG` + `work/tie/*.json` |
| case config | `case_metadata.json` | `case.json` — *"Previously case.json"* is already in the spec |
| file profiles | `file_profiles/<file_id>.json` | `p1/r_<stem>/` — *"Previously profiles/"* |
| hypotheses | working notes, `note_type: hypothesis` | `hypotheses.jsonl`, `hyp-*` ids |
| answers | `answer_ids` (`R-55`) | `answers: [{question_id, text}]` — **the model retypes the human's words** |

**Not built at all:** the change feed and its relational store (`R-48`) · the resolver registry
(`assembler.md` `R-53`) · concurrent dispatch (`R-50/51/52`) · `A1 = fold(A2)` (`M-15`).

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
- **`P-01` and `P-02` block an approved tool.** `ensure_file_profiled` cannot decide staleness without
  `content_hash`, and `column` / `cell` refs cannot resolve without `file_id`.
- **The profiler is a first-class Entity with a half-charted boundary.** It writes case data and raises
  questions the orch must surface, boundary 4/4′ covers agent-recon triggering it, but `P-07` — how a
  case starts at all — is still open.

---

## Flag index — open items only

| ID     | Where | Open question                                                                     |
| ------ | ----- | --------------------------------------------------------------------------------- |
| `P-01` | § 1   | **Nothing mints `file_id`** — `column` / `cell` refs and `file_profiles/` need it  |
| `P-02` | § 1   | Stage outputs vs canonical artifacts — no projection; 3 B2 artifacts have no producer |
| `P-03` | § 1   | `case_metadata` has no `period`; `entity_type` / `country` / file→outlet homeless  |
| `P-04` | § 1   | `client_metadata.json` is specified and nothing writes it                         |
| `P-05` | § 1   | Is p2a in the accounting path at all, or only tax?                                |
| `P-06` | § 1   | Case creation has no owner and no trigger — the un-charted **boundary 0**         |

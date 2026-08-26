# Task — Agent v1 (orch + agent-recon, no frontend, no database)

Implementation tracker for the **agent harness and the reconciliation process**, built against the
new architecture in `notes/`. Scope is deliberately one layer: the orch loop, the recon layer beneath
it, and the store port they both read through. **No dashboard, no frontend, no users, no auth, no
relational database.**

Design references: [`reAct.md`](./reAct.md) (loops) · [`orch-memory.md`](./orch-memory.md) (orch
artifacts) · [`tools.md`](./tools.md) (tool catalogue) · [`database.md`](./database.md) (artifacts) ·
[`assembler.md`](./assembler.md) (resolution) · [`dashboard.md`](./dashboard.md) (gaps + deferrals).

> **Legend.** `[ ]` todo · `[x]` done · **⏭** deliberately out of scope for v1, with its trigger.

---

## Status — as of 2026-08-05

**⓪ complete. ①–⑩ not started. No harness code exists yet** — `backend/store/`, `backend/harness/orch/` and
`sandbox/` are all still absent, so an executor picking this up starts at ① with a clean tree.

| Item | State | Note |
| ---- | ----- | ---- |
| ⓪ Preconditions | ✅ **complete** | LLM path live · golden case confirmed from records · every B2/B3 source audited · **no pipeline re-run needed** |
| ① Store port + JSON adapter | ⬜ not started | **next** — nothing above it can be built first |
| ② Projection | ⬜ not started | sources fully mapped by ⓪; the three non-obvious mappings are written out in ②.1 |
| ③ Orch state | ⬜ not started | |
| ④ Read tools | ⬜ not started | |
| ⑤ THINK + COMMIT | ⬜ not started | carries the one `# OPEN:` in the build |
| ⑥ OBSERVE + orch_findings_log | ⬜ not started | |
| ⑦ orch-gate | ⬜ not started | |
| ⑧ recon adapter | ⬜ not started | expect `INVALID_OUTCOME` on first run — see its Done-when |
| ⑨ CLOSE-OUT | ⬜ not started | |
| ⑩ Entry point + acceptance | ⬜ not started | |

**Done alongside ⓪, and not on the build list:**

- `notes/audit_sources.py` — makes ⓪'s audit reproducible rather than a remembered result. Re-run it
  if any source file changes; it is the check that `sha256` still matches `input/*.xlsx`.
- `dashboard.md` corrected — `P-03` and `P-04` **closed**, `P-02` **narrowed** (producer for
  `file_profiles` was wrong: the profiler, not p1). ② depends on that correction, so a reader working
  from the pre-2026-08-05 text would build the wrong source mapping.
- This document rewritten for handoff — every item now carries files, a *Done when* command, and its
  tests.

**Nothing is committed.** `notes/agent-task.md`, `notes/audit_sources.py` and the `dashboard.md` edit
are staged but unmade; `cases/…/session-12/llm_calls.jsonl` is dirty from ⓪'s two smoke calls.

**Start here:** ① `layout.py` — the artifact registry table is already written out in ①.1 and is
transcription, not design.

---

## Hard constraints — these override everything below

1. **No real database. A fake one that follows `database.md` exactly.** The *engine* is JSON files;
   the *artifacts, field names, bucket placement and Reference shapes* are `database.md` verbatim.
   Where the two disagree, `database.md` wins and the adapter changes. The point of faking the engine
   is to skip DDL, not to skip the schema — an artifact that does not match its spec here is a bug,
   not a shortcut.
2. **Real OpenAI, always.** Every LLM call goes through `llm_client` against the real
   `OPENAI_*` credentials. **No mock model, no heuristic backend, no recorded-response mode anywhere
   in the agent path** — the existing `agent_recon.draft_coverage_plan` / `suba_tie` heuristic
   branches are legacy and must not be what the harness exercises. `suba_tie_ai` / `complete_with_tools`
   is the path.
3. **The full harness, not a slice.** Both loops complete — orch's five phases and agent-recon's
   five — every tool in `tools.md`, all three gates, close-out with the critic. No simulation, no
   scripted rounds, no hardcoded chat rows. `orchestrator.py`'s scripted narrative is what this
   replaces, not what it extends. When it is run, it runs for real against the real case.
4. **Chua's existing p1/p2a2 output is the input.** Do not re-derive by hand and do not hand-patch
   stage files. If what is on disk does not match what `database.md` expects, **re-run the pipeline**
   (`make run` with `process = p1,p2a2`, `case = chua-a-2026-02`) until it does. A projection step
   reshapes; it never invents or repairs.

---

## Scope decisions taken at kickoff

Three forks were settled before this list existed. They are recorded here because the rest of the
document assumes them.

| Decision | Chosen | Consequence |
| -------- | ------ | ----------- |
| **Storage** | a `Store` **port** with a **JSON-file adapter** | no engine or DDL work now — **shapes still follow `database.md` exactly**; the relational store (`R-48`) implements the same port later. The change feed becomes an in-process notify |
| **Recon layer** | an **adapter** over the existing `backend/harness/agents/` recon code | boundary 2/2′ is real from day one; agent-recon is not rewritten to spec in v1 |
| **Close-out** | **full** — draft → critic → assemble → emit | `R-12`/`R-13` ship whole, including critic-rejection reopening a gap. Costs 2 LLM calls per run |

**What "no database" means precisely.** The agents still read and write every artifact
`database.md` specifies — they must, because `R-26` deleted pre-fetch and the orch learns nothing
about the case except through tools. What is deferred is the *engine*: no DDL, no migrations, no
change-feed infrastructure. **The schema is not deferred** — the JSON adapter stores exactly the
shapes `database.md` defines, so the later relational build is a translation of known shapes rather
than a redesign. The port is the seam that makes that cheap.

---

## Layout

```
backend/store/
  port.py              # Store protocol: read / write / append / subscribe
  json_store.py        # JSON-file adapter over sandbox/ — root is a constructor arg
  project.py           # one-shot: pipeline stage files -> canonical B2/B3 artifacts
  refs.py              # Reference type + resolver registry (assembler.md R-53)

backend/harness/orch/
  run.py               # CLI: turn / answer / show
  loop.py              # the five-phase driver
  observe.py           # phase 1 — context assembly, round 1 vs round N
  tools_read.py        # case_overview() + database reads + orch-state reads
  tools_action.py      # the 8 action tools
  state.py             # A1/A2 read-modify-write, the plan render
  findings.py          # orch_findings_log as a VIEW over three sources
  gate.py              # orch-gate: manifest -> verdict
  closeout.py          # draft -> critic -> assemble -> emit
  prompts.py           # system prompt (C1) + close-out/critic prompts
  tests/

backend/harness/agents/
  recon_adapter.py     # NEW — recon_id in, recon_agent_submitTo_orch out
  (existing recon_runtime / suba_* / harness / verifier, minimally touched)
```

Run target:

```bash
python3 backend/harness/orch/run.py turn --root sandbox --case chua-a-2026-02 "reconcile the card family for February"
```

---

## Artifact root — `sandbox/`, grouped by bucket

**Every artifact the harness writes lands under one configurable root.** `cases/` at the repo root
becomes **read-only input** — the legacy `p3/session-N/` tree is never written to again, which is
what makes a run repeatable instead of a one-shot that refuses to clobber itself.

Directories are **bucket-first and named for their bucket**, so `database.md`'s placement test
(*"ask in order: raw? derived? state? session? audit? deliverable? config?"*) maps one-to-one onto a
path. Putting an artifact in the wrong place becomes visible rather than arguable.

```
sandbox/
  config/                                     # outside the buckets — not case-scoped
    registry/<version>/
    tie_catalogue/<version>/

  cases/<case_id>/
    b1-raw/
      input/                                  # the 4 workbooks, copied — self-contained
      case_manifest.json                      # the intake manifest (today's case.json)

    b2-derived/
      case_metadata.json
      client_metadata.json
      case_all_transactions.json
      recon_data_report.json                  # projection — regenerated whole, never edited
      file_profiles/<file_id>.json
      recon_data/<recon_id>/definition.json   # immutable
      recon_data/<recon_id>/results.jsonl     # append-only time series
      transaction_group/<tg_id>.json
      append_note_accrued.jsonl

    b3-state/
      recon_plan/<plan_id>.json
      questions/<q_id>.json
      case_state_working_notes/<wn_id>.jsonl  # one file per note; note_content appends

    b4-session/session-<n>/
      session_metadata.json
      turns.jsonl
      chat_compaction.json
      recon_agent_submitTo_orch/<task_id>.json
      orch/threads/<answers_turn>/orch_state.json          # A1 — current projection
      orch/threads/<answers_turn>/orch_state_accrued.jsonl # A2 — append-only truth

    b5-audit/session-<n>/
      llm_calls.jsonl
      software_improvements.jsonl

    b6-deliverables/
      software_defects/<def_id>.json
      orch_submitTo_user/<turn_id>.json
      orch_submitTo_user_assembler_details/<turn_id>.json

  runs/<run_id>/                              # NOT canonical — see below
    round-<n>/observe.md                      # the hot block exactly as assembled
    round-<n>/think-<i>.json                  # full messages array per THINK iteration
    round-<n>/commit.json                     # the action calls and their results
    round-<n>/gate.json                       # the manifest computation, with inputs
    timings.json

  golden/<case_id>/expected_manifest.json     # ⑩'s acceptance target
```

**Two deliberate divergences from `database.md`, both recorded so they are not mistaken for drift:**

- **B5 is a sibling of B4, not nested inside it.** The doc writes it as `sessions/session-<n>/audit/`.
  Bucket-first grouping hoists it out. The placement test treats them as different buckets, so this
  is arguably the more honest layout — but it is a divergence, and the relational build should follow
  the doc, not this tree.
- **`orch_state` is under `b4-session/…/orch/`**, not a top-level `orch-memory/`. Both files are
  Bucket 4 (`orch-memory.md § A`: *"Both belong to `database.md` Bucket 4"*). Giving them a root of
  their own would put a B4 artifact outside the database and force the store port to grow a second
  adapter. The `orch/` subdirectory gives the same at-a-glance separation with none of that.

### File granularity — the rule, and why it is not cosmetic

| Shape | Use when | Examples |
| ----- | -------- | -------- |
| **one file per record**, `<id>.json` | the record has a stable id and is written independently | `recon_data/<recon_id>/`, `questions/<q_id>`, `software_defects/<def_id>` |
| **one append-only `.jsonl`** | entries are only ever appended and read as a stream | `turns`, `results`, `orch_state_accrued`, `append_note_accrued` |
| **one `.json` singleton** | there is exactly one per scope | `case_metadata`, `chat_compaction`, `orch_state` |

**This is `R-51` bought for free.** Items 3–6 of `reAct.md § 10.2`'s table are the same bug five
times — load a whole file, mutate in memory, write it back, with no lock. Splitting collections into
per-record files and per-stream logs means a write touches one record, so the read-modify-write
mostly stops existing. What remains needing a single-writer commit path is the small set of true
singletons — `orch_state` above all — which is a much smaller surface than the current design has.

### `runs/` is not a bucket

It holds the **rendered context**: what OBSERVE actually assembled, the plan render the model saw,
the messages array per THINK iteration, the gate's computation with its inputs. `database.md` has no
home for this and correctly so — it is not case data. But it is what you read when the orch does
something stupid, and without it an agent harness is debugged by inference.

Keep it **strictly non-canonical**: nothing reads it back, no `ref_type` resolves into it, deleting it
changes no behaviour. The moment something reads from `runs/`, it has become a bucket and needs a home
in the spec. `llm_calls.jsonl` stays in B5 where it is specified — `runs/` holds what B5 does not, the
assembled context *upstream* of the call.

### One root, passed in — never a module constant

`Store(root=…)`, `--root`, or `SANDBOX_ROOT`. **No path constants at module scope anywhere.**
`orchestrator.py:44` is the counter-example to avoid: `RECON_ROOT = CASE_ROOT / "p3" / "session-0"`,
hardcoded, which is why it can only ever run once and refuses to clobber itself. With the root as a
parameter: `cp -r sandbox sandbox-before-fix` is a snapshot, two cases run side by side, and the
relational adapter later swaps a root for a connection string against the same port.

### Reset levels

Cheap to expensive. Only the last one costs money, which is the whole reason the buckets are split.

| Wipe | Costs | Gets you |
| ---- | ----- | -------- |
| `runs/` + `b4-session/` + `b5-audit/` | nothing | fresh conversation, same case data — **the iteration loop** |
| `+ b3-state/` | nothing | re-plan from scratch, recon results kept |
| `+ b2-derived/` | re-run ②'s projection, seconds | rebuild from the pipeline's stage files |
| `+ p1/p2a2` | **LLM — one call per sheet** | only when ⓪'s audit finds a real mismatch |

- [ ] `sandbox/` is gitignored except `golden/`, which is committed — it is the acceptance contract.
- [ ] `run.py reset --level <session|state|derived>` implements the table above, so a wipe is one
      command and cannot take out more than intended by a stray `rm -rf`. **Built in ⑩**, which owns
      `run.py` — it is listed here because the table is what it implements.

---

## How to execute this document

**Read before writing any code:** `database.md` (the artifact shapes and the `Data Struct` enums at
the end), `tools.md` (the tool catalogue), `reAct.md §§ 3–12` (the loops). Every item below cites the
flag it implements — when this doc and a design doc disagree, **the design doc wins and this doc is
the bug**.

**The rules that matter more than speed:**

1. **Do not invent a field, an enum value, an id prefix, or a tool name.** All of them are enumerated
   in `database.md § Data Struct`. If something you need is not there, stop and ask — a new row is a
   design decision, not an implementation detail.
2. **Do not add a fallback.** No mock LLM, no heuristic branch, no "if the store is missing, use
   defaults", no `except: pass`. If a precondition is absent the code should raise. Silent degradation
   in an audit product is worse than a crash.
3. **Every item has a *Done when* line.** It is a command that either passes or fails. Run it before
   moving on. Do not batch several items and test at the end.
4. **Write the test in the same commit as the code it tests.** The tests listed per item are not
   optional extras; several of them (the closure tests especially) are the only mechanism that catches
   an entire class of drift.
5. **When a spec is silent, say so rather than choosing.** Add a `# OPEN:` comment naming the
   question, and raise it. Guessing produces code that looks decided.

**Vocabulary that is easy to get wrong** (from `database.md § Shared enums & naming`):

- Timestamps are `created_at`. **Never** `ts`, `timestamp`, `added_at`. The legacy files on disk use
  `ts` — that is migration debt, and the projection renames it.
- Attribution is `by_entity`, drawn from the Entity enum. **Never** `updated_by`, `author`, `source`.
- Entity values, exactly: `intent-classifier` `chat` `orchestrator` `agent-recon` `subA-recon`
  `subA-crosstie` `critic` `human` `system` `profiler`. Instances append a number where more than one
  can exist: `agent-recon-001`.
- **`tie-NNN` and `hyp-<slug>` are legacy ids and must not appear in new code.** They map to
  `recon-NNN` and `wn-NNN`. A code id with no row in `database.md`'s Reference table means the code
  has not migrated — the fix is always the migration, never a new row.

---

## Build order — and the slice that proves it

`⓪ → ① → ② → ③ → ④ → ⑤ → ⑥ → ⑦ → ⑧ → ⑨ → ⑩`, with one deviation: ③–⑦ can run against a **stubbed**
recon adapter returning a fixture result, so the orch loop is debuggable before ⑧ lands. The real
adapter still ships in v1 — this is build order, not scope.

**Do the thinnest end-to-end slice before deepening any layer.** One turn · one objective · one gap ·
one `assign_task` · one recon · straight to close-out:

```
turn written → orch wakes on the id → case_overview() → one read → set_objectives + amend_gaps
  → assign_task → recon adapter returns → gate → close-out → orch_submitTo_user + assistant turn
```

Every boundary in `reAct.md § 2.3` is crossed once. When that runs, the remaining work is filling in
depth at each phase rather than discovering that a boundary was wrong — which is the failure mode a
build this size actually has.

---

## ⓪ Preconditions

**Status: complete, 2026-08-05. No pipeline re-run needed** — see the audit result below.

- [x] **LLM path verified live.** `OPENAI_BASE_URL=https://api.openai.com/v1`, `OPENAI_MODEL=gpt-4.1`,
      openai SDK 2.43.0. Both `llm_client.complete` and `complete_with_tools` return correctly and
      `llm_calls.jsonl` receives the row. `llm_client` is the **only** wrapper — do not construct a
      second client, and do not add a mock or offline branch to it.
      **Observation worth keeping:** the tool-calling smoke test returned `content: None` alongside a
      tool call, on the first try, from a system prompt that explicitly asked for reasoning first.
      That is `R-19`'s failure mode reproduced before a single line of harness exists — the
      think-before-commit check in ⑤ is load-bearing, not defensive.
- [x] **Golden case confirmed on disk**, not just remembered. `p3/session-0/snapshot/session.json`
      holds `plan-04`/`plan-05` at `tied_with_open_exception` on Feb 5/11 → `q-02` (open, origin
      `xtie-001`), `q-01` answered (the `SUMMARY!E22` copy-paste bug, origin `tie-007`), and
      `confirmed: [tie-001 … tie-007]`. The acceptance target in ⑩ is reproducible from records.
- [x] **Audited every B2/B3 artifact against `database.md`.** Full table in the ⓪ audit result
      below. Nothing on disk contradicts the spec; the gaps are all *absence*, not *disagreement*.
- [x] **No re-run required, and no p1 change.** The one item that would have forced it — p1's
      missing `number_format` / per-cell formula text — turns out not to block v1. See the audit
      result for why, and for the two corrections it forces on ②.
- [x] **Nothing needs archiving.** The harness writes only under `sandbox/`, so `cases/` stays as it
      is and `make reset-recon` is not part of this loop.

### ⓪ audit result — sources vs `database.md`

| Artifact | Bkt | Source on disk | Cannot supply |
| -------- | --- | -------------- | ------------- |
| `case_metadata` | B2 | `case.json` | `measures`, `tolerance_policies`, `tie_types`, `catalogue_version` — **not a gap**: these are a *snapshot of `input/registry/acct-1.0.json` + `input/tie_catalogue/1.0.json`*, exactly as B2 specifies. A copy step, not a producer |
| `client_metadata` | B2 | `case.json:client_id` | — derivable in full |
| `file_profiles/` | B2 | **`p3/case-memory/profiles/*.json`** | `file_id`, `key`, `uploaded_at`, `by_entity`, `supersedes`/`superseded_by` — all mintable. `content_hash` **already exists** as `sha256` |
| `case_all_transactions` | B2 | `p2a2/5_case_all_transactions.json` | 4993 rows, `transaction_id` / `dims{period,outlet}` / `note` / `edit_log` all present. `number_format` and **`measure` are null on every row** |
| `recon_data` | B2 | `work/tie/*.json` (7) + `TIE_CATALOG` | `recon_type`, `side_a`/`side_b` live in `TIE_CATALOG` not the tie file; `results[].gate.checks` is **empty on every historical round** (migrated, only the exit name was persisted) |
| `recon_data_report` | B2 | — | regenerated projection, ② produces it |
| `transaction_group` | B2 | — | **blocked on `measure`** — see below |
| `append_note_accrued` | B2 | **profiler `anomaly_notes`** | has a producer after all — see below |
| `recon_plan` | B3 | `p3/session-9/plan.json:approved[-1].entries` | `recon_id`, `created_at`, `by_entity`, `rationale`, `exception`; `status` → `phase` enum rename |
| `case_state_working_notes` | B3 | `hypotheses.jsonl` + `notes.jsonl` + `findings.jsonl` | `wn-*` ids, `session_id`, `pointed_id`, `note_type`, `residual_gap` |
| `questions` | B3 | `session.json:pending_questions` | `created_at`, `by_entity`, `session_id`, `kind`, `asked_at`, `blocks[]`, `answer{}` |

**Hash drift: none.** All four profile `sha256` values match a fresh hash of the current
`input/*.xlsx`. The derived data on disk is consistent with the raw files it came from, so ② projects
what is there rather than rebuilding it.

**Why p1's formula gap does not block v1** — the deciding evidence. `SUMMARY!E22` is a *formula*
defect, so the obvious reading is that it needs p1 to emit formula text. It does not:
`profiler_scan` reads the workbook directly and has already recorded it, formula inline —
`E22 = '=D5-D21'`, `defect_class: suspect_cross_period_formula` — along with five siblings (`E13`,
`A17`, `B19`, `T38`, `L40 = '=#REF!'`). The `flags` half of the acceptance target is therefore
reachable from records that exist today. `formula_edges` stays empty, which costs `transaction_group`
provenance — and v1 emits `transaction_group` empty regardless. **Trigger to revisit:**
`transaction_group` becomes load-bearing, at which point p1 needs the additive change
`p2a2-task.md ⓪` already describes.

---

## ① Store port + JSON adapter

The seam that lets the relational decision stay deferred. **Nothing above this layer may open a file
or know a path.** If any module in `backend/harness/orch/` contains `open(`, `Path(`, or a directory name,
that is a bug in ①'s API, not a convenience.

**Files to create:**

```
backend/store/__init__.py
backend/store/layout.py          # the artifact registry — the single source of path/bucket truth
backend/store/port.py            # the Store Protocol
backend/store/json_store.py      # JsonStore(root) implements Store
backend/store/refs.py            # Reference, REF_TYPES, resolver registry
backend/store/tests/test_store.py
```

### ①.1 `layout.py` — the artifact registry

One `ArtifactSpec` per artifact. This table is what makes bucket placement mechanical instead of
conventional; every other module names an **artifact**, never a path.

```python
@dataclass(frozen=True)
class ArtifactSpec:
    name: str                    # what callers pass, e.g. "recon_data_results"
    bucket: int                  # 1..6
    kind: str                    # "singleton" | "record" | "log"
    path: str                    # format template: {case_id} {session} {thread} {id}
    id_field: str | None         # the record's own id key, e.g. "id", "append_note_id"
    writable_by: frozenset[str]  # Entity values allowed to write; empty frozenset = nothing may
```

- [ ] Register every artifact below. `path` is relative to `<root>/cases/{case_id}/`.

| `name` | bkt | kind | path | `id_field` | `writable_by` |
| ------ | --- | ---- | ---- | ---------- | ------------- |
| `case_manifest` | 1 | singleton | `b1-raw/case_manifest.json` | — | *(none)* |
| `case_metadata` | 2 | singleton | `b2-derived/case_metadata.json` | — | `system` |
| `client_metadata` | 2 | singleton | `b2-derived/client_metadata.json` | — | `system` |
| `case_all_transactions` | 2 | singleton | `b2-derived/case_all_transactions.json` | `transaction_id` | `system` |
| `recon_data_report` | 2 | singleton | `b2-derived/recon_data_report.json` | — | `system` |
| `file_profiles` | 2 | record | `b2-derived/file_profiles/{id}.json` | `file_id` | `system` `profiler` |
| `recon_data_definition` | 2 | record | `b2-derived/recon_data/{id}/definition.json` | `id` | `system` |
| `recon_data_results` | 2 | log | `b2-derived/recon_data/{id}/results.jsonl` | — | `subA-recon` `subA-crosstie` `system` |
| `transaction_group` | 2 | record | `b2-derived/transaction_group/{id}.json` | `id` | `system` |
| `append_note_accrued` | 2 | log | `b2-derived/append_note_accrued.jsonl` | `append_note_id` | `profiler` `human` `orchestrator` `agent-recon` `system` |
| `recon_plan` | 3 | record | `b3-state/recon_plan/{id}.json` | `id` | `orchestrator` `agent-recon` |
| `questions` | 3 | record | `b3-state/questions/{id}.json` | `id` | `orchestrator` `agent-recon` `profiler` `human` |
| `case_state_working_notes` | 3 | log | `b3-state/case_state_working_notes/{id}.jsonl` | `id` | `agent-recon` `profiler` `orchestrator` |
| `turns` | 4 | log | `b4-session/{session}/turns.jsonl` | — | `human` `orchestrator` `intent-classifier` |
| `session_metadata` | 4 | singleton | `b4-session/{session}/session_metadata.json` | — | `system` |
| `chat_compaction` | 4 | singleton | `b4-session/{session}/chat_compaction.json` | — | `system` |
| `recon_agent_submitTo_orch` | 4 | record | `b4-session/{session}/recon_agent_submitTo_orch/{id}.json` | `task_id` | `agent-recon` |
| `orch_state` | 4 | singleton | `b4-session/{session}/orch/threads/{thread}/orch_state.json` | — | `orchestrator` `system` |
| `orch_state_accrued` | 4 | log | `b4-session/{session}/orch/threads/{thread}/orch_state_accrued.jsonl` | — | `system` |
| `llm_calls` | 5 | log | `b5-audit/{session}/llm_calls.jsonl` | — | *(any)* |
| `software_improvements` | 5 | log | `b5-audit/{session}/software_improvements.jsonl` | `id` | *(any)* |
| `software_defects` | 6 | record | `b6-deliverables/defects/{id}.json` | `id` | `orchestrator` `system` |
| `orch_submitTo_user` | 6 | record | `b6-deliverables/orch_submitTo_user/{id}.json` | `id` | `orchestrator` |
| `orch_submitTo_user_assembler_details` | 6 | record | `b6-deliverables/orch_submitTo_user_assembler_details/{id}.json` | `id` | `system` |

- [ ] **`recon_data` is two artifacts, deliberately** — `_definition` (immutable, `system` only) and
      `_results` (append-only, written by the subA entities). That split is `database.md`'s own
      sentence — *"Definition immutable; `results` is an append-only time series"* — made
      unbreakable. A caller that wants both calls `get_recon`, which is ④'s job, not the store's.
- [ ] **`writable_by` is enforced on every write.** `by_entity` is a **required** keyword argument on
      `write()` and `append()`; a value outside the set raises `BucketViolation`. This is what stops
      the orchestrator writing case data — the quarantine as code, not as a comment.

### ①.2 `port.py` — the protocol

```python
class Store(Protocol):
    def read(self, artifact: str, *, case_id: str, id: str | None = None,
             session: str | None = None, thread: str | None = None,
             since: int = 0) -> Any: ...
    def list_ids(self, artifact: str, *, case_id: str,
                 session: str | None = None, thread: str | None = None) -> list[str]: ...
    def write(self, artifact: str, record: dict, *, case_id: str, by_entity: str,
              id: str | None = None, session: str | None = None,
              thread: str | None = None) -> "Reference": ...
    def append(self, artifact: str, entry: dict, *, case_id: str, by_entity: str,
               id: str | None = None, session: str | None = None,
               thread: str | None = None) -> int: ...     # returns the allocated seq
    def subscribe(self, fn: Callable[[str, "Reference | None"], None], *,
                  artifact: str | None = None, case_id: str | None = None,
                  thread: str | None = None) -> None: ...
```

- [ ] No paths, cursors, file handles or `Path` objects appear in any signature. `since` is a **seq**,
      not a byte offset — that is what keeps it implementable on SQL later.
- [ ] `read` on a `log` returns entries with `seq > since`; on a `record`/`singleton` it returns the
      parsed object. **Missing record raises `NotFound`; it does not return `None`.** A `None` that
      means "absent" gets confused with a `None` that means "null field" within one call site.

### ①.3 `json_store.py` — the adapter

- [ ] Constructor is `JsonStore(root: Path)`. **No module-level path constant anywhere in the file.**
- [ ] **Singleton writes are atomic** — write `<path>.tmp`, `os.replace()` onto the target. A crash
      mid-write must never leave a half-parsed `orch_state.json`, which is the one file the whole loop
      resumes from.
- [ ] **`append()` allocates `seq` inside the store, under a lock.** One `threading.Lock` per
      resolved path, held across *read-tail → allocate → write*. Returns the seq it allocated.
      Every appended entry gets `seq` and `created_at` stamped by the store if absent.
      **Why:** `services/p3-reconciliation/orch_findings_log.py:28-32` does `seq = _last_seq() + 1` then
      `open("a")` with no lock — two appends read the same tail and collide. `R-51` needs this and it
      is nearly free now; retrofitting it after ⑧ means auditing every call site instead of one.
- [ ] **`subscribe` is a synchronous in-process notify.** A write calls every matching subscriber
      **before returning**, so "the write is the trigger" (`R-48`, `reAct.md § 2.3`) holds with no
      message bus. A subscriber raising must not corrupt the write — the write has already landed;
      log and re-raise after all subscribers have run.
- [ ] **Only `record` events. Do not implement `chunk`** (`R-41`) — chunks exist for a frontend that
      does not exist, and 200 chunk events per reply would drown the orch's own wake signal.

### ①.4 `refs.py` — Reference and the resolver registry

- [ ] `Reference` is a **frozen dataclass** `(ref_type: str, ref_id: str)` — hashable, comparable,
      usable as a dict key. `database.md` is explicit that it must be *"comparable and hashable as a
      unit"*, which is why `ref_id` stays a delimited string (`file-001!Sheet1!AL`) rather than
      becoming a nested object.
- [ ] `REF_TYPES` — exactly these 18, no more: `recon` `recon-plan` `transaction` `transaction-group`
      `working-note` `append-note` `defect` `file` `column` `cell` `objective` `gap` `task` `question`
      `turn` `reply` `software-improvement` `case`.
- [ ] `TAG_TYPES` — `date` `tender` `measure`. Same shape, but they are **typed values, not records**:
      the id *is* the value, there is nothing to fetch, and they are **exempt from the closure test**.
- [ ] `RESOLVERS: dict[str, Callable]` — a registry, populated in ④ by the read tools. ① ships the
      registry and its test; ④ fills it.
- [ ] `resolve(ref, *, store, ctx)` — looks up the resolver, calls it, and **writes the `fetched[]`
      entry itself** (`M-23`), so it cannot be forgotten at a call site. `value_hash` only for B2
      (immutable — the record is its own value); full `value` captured for B3 (mutable state).

**Tests — `backend/store/tests/test_store.py`:**

- [ ] `test_ref_types_closed` — `REF_TYPES` equals the literal 18-item list, spelled out in the test.
      Two copies that must be edited together is the point: editing one and not the other fails.
- [ ] `test_every_ref_type_has_a_resolver` — **expected to fail until ④**, so mark it
      `xfail(strict=True)` now and delete the marker in ④. This is `R-53`'s closure test and
      `dashboard.md § 4` names it the only mechanism that catches Reference drift.
- [ ] `test_bucket_enforcement` — `write("case_all_transactions", …, by_entity="orchestrator")`
      raises `BucketViolation`; the same write with `by_entity="system"` succeeds.
- [ ] `test_artifact_registry_closed_over_database_md` — every artifact named in `database.md`'s
      bucket tables has an `ArtifactSpec`, and every `ArtifactSpec` has a `database.md` entry. The
      **container** closure test, and the same discipline `test_every_ref_type_has_a_resolver`
      applies to references. It exists because the two docs disagreed physically while agreeing
      logically: `database.md` showed wrapper arrays (`{"questions": [ … ]}`) for collections the
      registry stores as per-id records — and a wrapper array **is** the load-whole-file →
      mutate-in-memory → write-back race from `reAct.md § 10.2`, so the disagreement was not
      cosmetic. `database.md` is now annotated `container: …` per block; the registry stays
      authoritative because `Store`'s signatures are built around `kind` and `read(since:)` takes a
      **seq** a wrapper array cannot produce.
- [ ] `test_llm_calls_row_schema` — every row in `llm_calls.jsonl` carries `created_at`,
      `by_entity`, `session_id`, `thread`, `round`, `phase`, `model`, `request`, `response`. The
      producer already exists and works, so this pins what may be **relied on** rather than
      specifying the writer. Needed because no `ref_type` resolves into this file — reference
      closure can never reach it, so nothing else would notice drift, while
      `test_zero_open_questions_makes_no_llm_call` and the `by_entity: "intent-classifier"`
      expectation already read it. `thread`/`round`/`phase` is the correlation key that lines a row
      up with the context `runs/` captured upstream of the same call.
- [ ] `test_seq_monotonic_under_threads` — 8 threads × 50 appends to one log ⇒ seqs are exactly
      `1..400`, no gaps, no duplicates.
- [ ] `test_singleton_write_is_atomic` — no `.tmp` survives; a re-read returns the second write.
- [ ] `test_notify_fires_before_write_returns` — a subscriber that records call order proves it.
- [ ] `test_unknown_artifact_raises` — a typo'd artifact name is a `KeyError`, never a created file.
- [ ] `test_read_missing_raises_notfound` — not `None`.

**Done when:**

```bash
python3 -m pytest backend/store/tests -q
```

is green with one `xfail`, and `grep -rn "open(\|Path(" backend/harness/orch/` returns nothing (once ⑤ exists).

**⏭ Deferred:** real change feed, typed event scopes, `chunk` events, any SQL. **Trigger:** a second
process, or a frontend subscribing.

---

## ② Projection — stage files → canonical artifacts

`P-01` and `P-02` from `dashboard.md`. One-shot script, deterministic, no LLM. This is the plumbing
that exists regardless of storage engine, and it blocks every read tool.

**It reshapes; it never invents.** Every field in the output traces to a field in a stage file or is
computed deterministically from one. If a required field has no source, that is a ⓪ re-run, not a
default value quietly filled in here. **When a source field is absent, write `null` and count it** —
never substitute a plausible value, and never drop the row.

**Files to create:**

```
backend/store/project.py         # run(src_case_root, store, case_id) -> ProjectionReport
backend/store/tests/test_project.py
```

Runs as `python3 backend/store/project.py --case chua-a-2026-02 --root sandbox`. Reads from
`cases/<case_id>/` (read-only) and `input/`; writes only through the `Store` from ①, always with
`by_entity="system"` except where a row below says otherwise.

**Id minting — the rules, because ids are forever:**

- [ ] `file_id` = `file-001` … `file-004`, assigned in **manifest order** (`case.json:files[]`), not
      directory order — directory order varies by filesystem and would make the projection
      non-reproducible. Never reused, never renumbered (`P-01`).
- [ ] `recon-NNN` from the legacy `tie-NNN`, **number preserved** (`tie-004` → `recon-004`);
      `xtie-NNN` → `recon-xNN`. Keeping the number is what lets a human read the legacy session
      alongside the new records during ⑩'s debugging.
- [ ] `wn-NNN` and `note-NNN` are assigned in `created_at` order across all sources, so a re-run
      produces identical ids.
- [ ] **A `_legacy_id` field on each projected record** records where it came from (`tie-004`,
      `hyp-card-swap-netting`). Traceability without letting the legacy id into a `ref_id`, which
      `database.md § Data Struct` forbids.

**Emit a `ProjectionReport`** — counts written per artifact, plus every field it had to write `null`.
Print it and write it to `runs/projection-<ts>.json`. Silence is the failure mode here: a projection
that quietly drops half the residuals looks identical to one that worked.

- [ ] **Mint `file_id`** per case file, stable, never reused (`P-01`). Keep `key` (`SS`/`SPA`/`CIH`/
      `CCR`) as a label. Emit `content_hash`, `uploaded_at`, `supersedes`/`superseded_by: null`.
      The rule is `database.md` B2's, and it is **idempotent on `content_hash`**: a matching hash
      reuses the existing `file_id` (byte-identical re-upload); a matching *key* with a different
      hash mints a new one and links the pair via `supersedes` / `superseded_by`; `file_profiles`
      itself is the counter (`list_ids()` → `max + 1`). Backfill the existing four **in manifest
      order** so `file-001…004` are reproducible across a rebuild — ⑩'s acceptance compares against
      ids, so a nondeterministic mint moves the target.
- [ ] `test_file_id_mint_is_idempotent` — projecting twice yields the same four ids; re-projecting
      with one workbook's bytes changed yields a fifth id with `supersedes` set and the fourth's
      `superseded_by` filled in. Until this passes, **no valid `column` or `cell` ref_id exists** —
      both are `file_id!sheet!…`, so two rows of the Reference table have no producible id.
- [ ] **`p3/case-memory/profiles/*.json` → `b2-derived/file_profiles/<file_id>.json`** — the
      profiler's output, **not p1's `r_<stem>/`**. ⓪'s audit corrects both this doc's earlier
      assumption and `dashboard.md P-02`, which names p1 as the producer. The profiler's records are
      what the spec actually describes: `sha256` **is** `content_hash`, plus per-sheet `header_row`,
      `data_row_start/end`, `date_axis` and `anomaly_notes`. p1's artifacts carry none of it.
      `money_columns` is the one field neither source names — derive it from `TIE_CATALOG`'s column
      references (`SS.VISA(AL)`, `MASTER(Z)`, `MYDEBIT(AA)`, `AMEX(R)`, `CASH(T)`).
- [ ] **Emit `file_profiles.columns[]` from the same derivation** — `{column, column_header,
      measure}`. One extra field off a parse already being done, and it is what closes the loop
      `database.md` opened: a resolved `column` ref is **already specified** to return `measure`,
      and nothing produced it. A column outside the catalogue gets `measure: null`.
- [ ] `p2a2/5_case_all_transactions.json` → `b2-derived/case_all_transactions.json`, **assigning
      `measure` from the row's source column** via `file_profiles.columns[]`. A measure is a
      property of the column, not of the row, so this is a lookup and not a per-row decision — and
      it is the step `transaction_group` is blocked behind (a group is transactions grouped *by
      measure*, so building the group producer without it would not help). Emit
      `recon_data_report.measure_coverage` so the unassigned set is a number rather than a silence.
      `number_format` has no downstream consumer — leave it null, do not build for it.
- [ ] `test_measure_assigned_for_catalogued_columns` — the five catalogued columns yield non-null
      `measure` on their transactions; an uncatalogued column stays null **and** appears in
      `measure_coverage.unassigned`.
- [ ] `TIE_CATALOG` + `work/tie/*.json` → `b2-derived/recon_data/<recon_id>/definition.json` +
      `results.jsonl`, `gate` inline on each result (`R-56`). The split is the doc's own distinction
      made physical — definition immutable, results an append-only time series.
- [ ] `coverage_plan.json` → `b3-state/recon_plan/<plan_id>.json`; existing `hypotheses.jsonl` +
      notes → `b3-state/case_state_working_notes/<wn_id>.jsonl`; existing questions →
      `b3-state/questions/<q_id>.json`.
- [ ] `case.json` → `b2-derived/case_metadata.json` + `client_metadata.json` (`P-04`), and copied
      verbatim to `b1-raw/case_manifest.json`.
- [ ] **Snapshot the config into `case_metadata`** — `measures`, `tolerance_policies`, `tie_types`,
      `catalogue_version` come from `input/registry/acct-1.0.json` + `input/tie_catalogue/1.0.json`,
      copied to `sandbox/config/` and snapshotted by version. B2 already specifies this ("*a case
      snapshots it at creation*"); ⓪'s audit confirms both files exist. This is what lets a run read
      against the rules in force when it ran.
- [ ] **`results[].gate` on migrated rounds carries a sentinel, not an empty list** — historical
      `2.5_gate` entries persisted only the exit name, with an explicit note saying the checks were
      not available. Do **not** synthesise a passing check; a fabricated `reexecution: pass` on a
      round that was never re-executed is the invented audit record the numbers-only-from-code rule
      exists to prevent. But `checks: []` was the wrong projection: it made *"the gate ran and its
      checks were not recorded"* and *"nothing ever entered the harness"* share one shape. Write the
      difference **structurally**, using a result value the enum already has:
      ```jsonc
      "gate": { "exit": "accepted", "exit_code": 1,
                "checks": [ { "check": "migrated", "result": "not_applicable",
                              "note": "historical round — only the exit name was persisted" } ] }
      ```
- [ ] `test_empty_checks_means_not_gated` — the invariant, asserted over every projected result:
      `exit == "not_gated"` ⟺ `checks == []`. No schema change, and after it `checks: []` means
      exactly one thing.
- [ ] `b2-derived/recon_data_report.json` — regenerate on change; a projection, never hand-edited.
- [ ] **`append_note_accrued.jsonl` has a producer — the profiler.** ⓪'s audit found six
      `anomaly_notes` across the four profiles (`E22`, `E13`, `A17`, `B19`, `T38`, `L40`), which is
      exactly what `database.md` B3 describes: *"profiler data-quality findings (E22 bug) →
      append-notes (`correction` / `general_note`) on the case-data artifact."* Project them, keyed
      to what they point at, `by_entity: profiler`. **Do not emit this one empty** — it is the source
      of the `flags` half of ⑩'s acceptance target, so an empty file silently makes the test
      unpassable.
- [ ] `transaction_group/` — create **empty but present**, so `case_overview()` returns a real zero
      rather than failing. It is **blocked on `measure`**, which is null on all 4993 transaction rows:
      `input/registry/acct-1.0.json` defines the measures but nothing assigns one to a transaction.
      That producer does not exist at any stage and is **out of scope for v1** — `transaction_group`
      is not on any path the acceptance target runs through. **Trigger:** a recon needs to cite a
      traceable subtotal rather than a sheet range.
- [ ] `period`, `entity_type`, `country`, file→`outlet` (`P-03`) — **the manifest already has all
      four.** `cases/chua-a-2026-02/case.json` carries `period: {start, end}`, `entity_type:
      "sdn_bhd"`, `country: "Malaysia"`, and a per-file `outlet`. So this is a routing decision, not
      a missing source: `period` → `case_metadata` (extend the spec's shape, it is load-bearing —
      every recon is period-scoped); `entity_type` / `country` → `client_metadata`, which then earns
      its keep and settles `P-04`; `outlet` → per-file on `file_profiles`, which is what
      `case_all_transactions.dims` needs it for. Copy the manifest itself to `b1-raw/` unchanged.

- [ ] Emit `content_hash` in a form `ensure_file_profiled` (⑧) can compare against — staleness is
      *the file's current hash vs its profile's*, so both sides of that comparison originate here.

### ②.1 The three mappings that are not obvious

Everything else is a rename. These three change shape, and getting them wrong is silent.

**`recon_data` — two legacy sources, one artifact.** The definition lives in `TIE_CATALOG`
(`backend/harness/agents/recon_runtime.py:381`, built by `_build_tie_catalog()`); the results live in
`cases/<id>/p3/session-9/work/tie/<tie_id>.json` as a **list of rounds**, each with `1_dispatch`,
`2.5_gate`, `3_outcome`.

| Canonical field | Comes from |
| --------------- | ---------- |
| `id` | `tie-NNN` → `recon-NNN` |
| `recon_type` | `primary-recon` for `tie-*`, `cross-recon` for `xtie-*` |
| `about` | the catalogue's family string (`"cash <-> cash book"`) |
| `side_a` / `side_b` | the catalogue's source/counterpart, parsed to `{file, sheet, columns[], rows}`. **`file` becomes a `file_id`**, not the `SS` mnemonic |
| `results[].attempt` | the round's `1_dispatch.attempt` |
| `results[].verdict` | `3_outcome.verdict` — already a valid enum value |
| `results[].matched` | `3_outcome.match` — **note the rename**, `match` → `matched` |
| `results[].lhs_sum` / `rhs_sum` / `residuals` / `cell_refs` / `day_grid` | same-named fields on `3_outcome` |
| `results[].by_entity` | `3_outcome.produced_by`: `suba_tie_ai` → **`subA-recon`**, `suba_crosstie` → `subA-crosstie` |
| `results[].session_id` | the session directory the round was read from |
| `results[].gate` | `2.5_gate`, preserving `exit` and the migration `note`; `checks: []` |
| `results[].created_at` | the round's `ts` — **renamed** |

- [ ] `3_outcome.narrative` has **no canonical home** and is dropped. Prose does not cross a layer
      boundary (`R-22`), and a result record is a measurement.

**`case_state_working_notes` — three legacy logs, one typed log.** `hypotheses.jsonl` →
`note_type: "hypothesis"`, with `statement` → `note_content[].hypothesis`, `support`/`days` →
`findings[]`, and `residual_gap` from the matching `findings.jsonl` row where one exists.
`notes.jsonl` is run narrative (*"Battery complete. Open questions: q-02."*) and **does not promote** —
that is `R-46`'s filter applied retroactively; it belongs to a run that is over.
`findings.jsonl` rows of `type: tie_outcome` are **already** `recon_data.results` and must not be
duplicated here — project only what is not already a measurement.

**`questions` — from a session snapshot, not a log.** Source is
`p3/session-0/snapshot/session.json:pending_questions[]`, which carries `question_id`, `text`,
`status`, `origin`. Map `origin` (`tie-007`, `xtie-001`) to `blocks: [{ref_type: "recon", ref_id:
"recon-007"}]` — **`blocks` points at the recon, never at a gap**, because `questions` is case-scoped
and outlives the thread-scoped gap that would dangle. `kind` is not in the source: infer `fact` unless
the text asks for a choice, and record the inference in the report.

**Done when:**

```bash
python3 backend/store/project.py --case chua-a-2026-02 --root sandbox
python3 -m pytest backend/store/tests/test_project.py -q
```

- [ ] `test_projection_is_idempotent` — run twice, assert byte-identical output for every artifact.
      Non-negotiable: if this fails, ids are being assigned from something unstable.
- [ ] `test_no_legacy_ids_leak` — grep every written record for `tie-`, `xtie-`, `hyp-` in any
      `ref_id` or id field. `_legacy_id` is the only permitted home.
- [ ] `test_counts` — 4 file_profiles · 4993 transactions · 7 recons · ≥6 append-notes · 2 questions.
      Hard-coded, from ⓪'s audit. A count that moves means a source changed and the projection needs
      re-reading, which is exactly when you want to be told.
- [ ] `test_every_recon_result_has_a_gate` — even if `checks` is empty. A missing `gate` key and an
      empty `checks` list mean different things and ⑦ will read them differently.

---

## ③ Orch state — A1, A2, and the plan render

**File:** `backend/harness/orch/state.py` (+ `backend/harness/orch/tests/test_state.py`).

The **whole point of this module** is that the model never sees `orch_state.json` and never rewrites
it. It emits typed patches; code applies them; code renders a terse plan back. If you find yourself
serialising the state into a prompt, stop — that is the pattern this design replaced
(`orch-memory.md § A`).

- [ ] `load(store, case_id, session, thread) -> OrchState` / `save(...)`. Thread key is
      **`answers_turn`** — the originating turn, which is what makes a blocked run resumable
      (`M-03`). A1 is a **singleton per thread**, rewritten each round.
- [ ] Model the A1 shape from `orch-memory.md § A1` exactly: `goal{user_intent, objectives[]}`,
      `orch_plan[]`, `tasks[]`, `orch_working_notes[]`, `convergence`, `budget`, `fetched[]`,
      `synthesis`. Field names verbatim — `orch_plan`, **not** `gaps` (`R-33`).
- [ ] **`objectives[].status` is COMPUTED, never model-set.** An objective is `met` when every gap
      serving it is `resolved`. If a tool lets the model write it, the gate is grading its own exam.
- [ ] Gap statuses, exactly: `queued` `assigned` `resolved` `blocked_on_user` `abandoned`.
      Task statuses: `queued` `dispatched` `returned` `failed`.
- [ ] **No `result_ref` on a task.** `recon_agent_submitTo_orch` is keyed by `task_id`, so the result
      is found from the task's own id; `status` says whether it has landed.
- [ ] `append_round(...)` writes A2 — one entry per round with `round`, `created_at`, `session_id`,
      `answers_turn`, `verdict`, `manifest`, `gaps_snapshot` (**status only**), `tasks_dispatched`,
      `notes_added`, `state_hash`.
- [ ] **`state_hash` covers gap ids + statuses + the set of dispatched task ids. Nothing else.**
      Include a timestamp or a counter and it never matches, so the stall detector never fires
      (`M-14`). An identical hash two rounds running means the loop produced records but changed
      nothing — which is ReAct's documented failure mode, and the convergence guard alone misses it.
- [ ] `render_plan(state) -> str` — the terse recitation injected each round: goal, objectives with
      computed status, each gap as one line (`gap-01 · assigned · tie between SS.VISA and MBB!L`).
      **Detail is fetched, not injected** (`R-35`) — no `resolution_plan`, no full `resolved_by`, no
      working-note bodies. Keep it under ~40 lines for a 12-gap case; if it grows past that, something
      that should be a read tool is being injected.
- [ ] `R-11`'s stored per-round verdict: store it, and put `# EXPIRES: delete when M-15's fold lands`
      on the line. A decision with an expiry is worth marking as one.

**Tests:**

- [ ] `test_objective_status_is_computed` — writing it directly is impossible through the API.
- [ ] `test_state_hash_ignores_time` — same gaps, different timestamps ⇒ same hash. Same gaps,
      one status changed ⇒ different hash.
- [ ] `test_thread_resume` — save with a gap `blocked_on_user`, reload by the same `answers_turn`,
      assert the plan and `resolved_by` evidence survive intact. This is `M-03`, and ⑩ depends on it.
- [ ] `test_render_plan_omits_detail` — the render contains no `resolution_plan` text.

**Done when:** `python3 -m pytest backend/harness/orch/tests/test_state.py -q` is green.

**⏭ Deferred:** `A1 = fold(A2)` (`M-15`). **Trigger:** replay or state recovery is needed for real.

---

## ④ Read tools

**Files:** `backend/harness/orch/tools_read.py`, `backend/harness/orch/tests/test_tools_read.py`.

`tools.md § 1–3` is the catalogue — implement exactly those names, no more and no fewer. The tool
array is **static across every phase**; it is the first prompt-cache block, so swapping it per phase
invalidates the entire prefix including the system prompt at every transition.

- [ ] Each tool is a Python function **plus** an OpenAI tool schema. Keep them adjacent in the file so
      they cannot drift, and build the `tools` array from the same registry the dispatcher uses.
- [ ] **Descriptions carry static routing guidance only** — *"use this when you need a recon's full
      residual history"*. **Never counts, never live data**: the array is cached, and a count in a
      description invalidates the whole prefix on every case edit (`M-12`).

**`case_overview()` — the navigation tool, and the first call of every run.**

- [ ] Returns **counts only**, computed per call, never stored, never injected. Shape per
      `tools.md § 1`: `recons{total, by_phase{}}`, `files{total, with_append_note, superseded}`,
      `questions{open, answered}`, `append_notes{total, corrections}`, `software_defects{total}`,
      `transactions{rows, with_append_note}`, `prior_replies`.
- [ ] **No `section` argument.** The whole response is ~15 integers — cheaper than the call carrying
      it — and a `section` argument would make the model name what it wants before it knows what is
      there, which is the thing it called an orientation tool to find out.
- [ ] Every non-zero count is a *"there is something here worth fetching"* signal and nothing more.
      `software_defects: 1` is precisely the signal that would otherwise be invisible.

**The 13 database read tools** (`tools.md § 2`) and **3 orch-state read tools** (`tools.md § 3`):

- [ ] Implement each as a resolver registration in ①'s `RESOLVERS`, so the read-tool set and the
      resolver registry are **the same object** rather than two lists that can disagree.
- [ ] `get_open_questions()` filters on `status = "open"` **only, never on `by_entity`.** The orch is
      the only entity that speaks to the user, so it must surface every outstanding question whoever
      raised it — a profiler data-quality question needs an answer as much as one the orch asked
      itself. Filtering by entity strands those forever, and it also prevents re-asking.
      `by_entity` comes back as a **field**, which is what it is for.
- [ ] **Latest-by-default** (`R-30`): `get_recon(id)` returns the newest `results[]` entry; history
      only via `include_history=True`. No caller gets a stale result by accident.
- [ ] `get_orch_findings_log(from_seq?, ref?)` exists specifically to resolve `restates` pointers into
      rounds that `chat_compaction` has already dropped. Filtering by `ref` returns every reading of
      one record in order, which is what makes a disagreement inspectable.
- [ ] Every result carries `created_at` + `by_entity`, so anything the orch asserts traces to a record
      it actually read.
- [ ] Every read appends to `fetched[]` (`M-11`) — via ①'s `resolve()`, not at the call site.
- [ ] **Deliberately absent, and each absence is load-bearing:** no raw-cell tool (Bucket 1 is
      unreachable by the orch — this is the capability boundary that justifies the second agent layer
      at all); no `declare_goal_achieved` (code computes the gate); no mid-loop `reply` (all user
      prose is emitted once, at close-out).

**Tests:**

- [ ] **Delete the `xfail` on ①'s `test_every_ref_type_has_a_resolver` and make it pass.** Every one
      of the 18 `ref_type`s resolves. A Reference the orch is handed with no tool to follow it is a
      dead pointer, and this test is the only thing that catches one.
- [ ] `test_case_overview_matches_projection` — counts equal ②'s `ProjectionReport`.
- [ ] `test_get_recon_latest_by_default` — two results, the newest comes back without `include_history`.
- [ ] `test_open_questions_unfiltered_by_entity` — a `profiler` question and an `orchestrator`
      question both appear.
- [ ] `test_no_raw_cell_tool` — assert no tool name in the schema array touches cells or the
      cellstore. Cheap, and it fails loudly if someone helpfully adds one later.

**Done when:**

```bash
python3 -m pytest backend/harness/orch/tests/test_tools_read.py backend/store/tests -q
```

is green **with no `xfail` remaining** — ①'s marker is deleted here, and that deletion is the signal
that ④ is actually finished.

---

## ⑤ THINK + COMMIT

**Files:** `backend/harness/orch/loop.py`, `backend/harness/orch/tools_action.py`, `backend/harness/orch/prompts.py`,
`backend/harness/orch/tests/test_loop.py`.

A round is **one code step + N LLM calls (N ≥ 1) + one code step**. THINK and COMMIT are *not* two API
calls — they are one loop that transitions.

```python
# the shape loop.py implements, per R-39
messages = observe(...)                      # ⑥, code, no LLM call
reads = 0
while True:
    turn = llm_client.complete_with_tools(messages, TOOLS, case_id=..., actor="orchestrator")
    if turn["tool_calls"] and not turn["content"]:
        messages.append(NUDGE)               # R-19 — see below
        continue
    if all_read_tools(turn["tool_calls"]):
        ... append results; reads += n; continue      # still THINK
    break                                    # first action tool ⇒ COMMIT ⇒ round ends
```

- [ ] **The phase boundary is the tool class, not a signal.** Read tools keep you in THINK; the first
      action tool moves you to COMMIT. Code detects the transition with no extra machinery and no
      model-set flag — the same principle as the gate.
- [ ] **Nothing in THINK mutates state.** That is what makes an extra iteration cost tokens and
      nothing else. If a read tool writes anything other than `fetched[]`, it is misfiled.
- [ ] `_MAX_READS = 40` per round (`R-40`). **Exhaustion forces COMMIT; it does not abort the round** —
      aborting throws away reads already paid for. Return the budget message *as the tool result*,
      following the existing pattern at `agent_recon.py:283`:
      `{"error": "read budget exhausted for this round — commit with what you have"}`.
      It is a **fuse, not an optimiser**: it should never bind in normal operation.
- [ ] **Think-before-commit, enforced mechanically** (`R-19`) — invert the check
      `agent_recon.py:268` already performs:

      ```python
      if turn["tool_calls"] and not turn.get("content"):
          messages.append({"role": "user", "content":
              "State what changed and why before mutating state — a bare tool call is invalid."})
          continue
      ```

      **This is not defensive.** ⓪'s smoke test produced exactly this — `content: None` beside a tool
      call, first try, from a prompt that asked for reasoning — so the check will fire in real runs.
- [ ] The **8** action tools from `tools.md § 4`, exactly these names and no others:
      `set_objectives` `amend_gaps` `update_gap` `assign_task` `cancel_task` `ask_user`
      `submit_to_critic` `synthesize_and_reply`. Each is schema-validated; **malformed output is
      rejected and retried at the tool layer**, never silently coerced.
- [ ] `# OPEN:` **nothing in `tools.md § 4` writes `orch_working_notes`.** The field exists on A1
      (`orch-memory.md § A1`) and there is a *read* tool for it (`get_orch_working_notes(round?)`,
      `tools.md § 3`), but no writer is catalogued. Two readings: the orch's per-round narrative is
      captured by code at COMMIT (no tool needed), or a ninth action tool is missing from the
      catalogue. **Do not invent the tool** — implement the code-capture reading, mark it
      `# OPEN:`, and raise it. Guessing here adds a tool name that no design doc contains, which is
      precisely what rule 1 of *How to execute this document* forbids.
- [ ] `synthesize_and_reply` stays in the static array but is **gated at the dispatcher**: rejected
      unless the gate has fired *and* the critic passed (`R-14`). Reject **as a tool result**, not as
      an exception — the model needs to see the refusal and continue, and the schema list must never
      churn. This tool is the exact shape of the original bug (`agent_recon`'s
      `closed_with_core_text`), which is why it is guarded in code rather than by instruction.
- [ ] `ask_user` is a **state-setter, not a pause** (`R-17`) — writes a `questions` record, marks the
      gap `blocked_on_user`, and the run **continues to close-out**. There is no pause primitive, no
      suspended process, no timeout to manage. If you find yourself writing a wait, re-read `R-17`.
- [ ] `amend_gaps` supports **merge**, not just add/edit/remove — a re-plan that discovers two gaps are
      one needs to say so, and the merged-away gap becomes `abandoned`, not deleted.
- [ ] System prompt in `prompts.py` per `orch-memory.md C1`. **Schemas live only in the tools array**
      (`M-12`): per-tool usage rules go in that tool's own `description`, cross-tool policy (phase
      order, dispatch-vs-inline, prohibitions) goes in the system prompt, **never both**.

**Tests:**

- [ ] `test_bare_tool_call_is_nudged` — a stubbed LLM returning `content: None` gets the correction
      appended and is called again. (Stub the LLM **in tests only** — never in the runtime path.)
- [ ] `test_read_tools_stay_in_think` — three read calls ⇒ three iterations, no COMMIT.
- [ ] `test_first_action_tool_ends_think`.
- [ ] `test_read_budget_forces_commit` — at 40 reads the next tool result is the budget error and the
      round still commits and records.
- [ ] `test_synthesize_before_gate_is_rejected` — returns a tool-result error, does **not** raise, and
      writes no `orch_submitTo_user`.
- [ ] `test_ask_user_does_not_block` — after `ask_user` the run reaches close-out in the same
      invocation.

**Done when:**

```bash
python3 -m pytest backend/harness/orch/tests/test_loop.py -q
```

is green, **and** one real round runs end-to-end against the stub adapter: `runs/<run_id>/round-1/`
contains `think-*.json` and `commit.json`, and `llm_calls.jsonl` has the round's calls. A green unit
suite with no round on disk means the loop has never actually executed.

---

## ⑥ OBSERVE + orch_findings_log

**Files:** `backend/harness/orch/observe.py`, `backend/harness/orch/findings.py`, `backend/harness/orch/tests/test_observe.py`.

`observe(...)` is **pure and deterministic**: same state ⇒ same messages array. No LLM call, no
fetching on the model's behalf. That is what makes a round debuggable and replayable, and it is why
`runs/<run_id>/round-<n>/observe.md` (the sandbox's non-canonical dump) is worth writing.

**What is hot in round 1** — and nothing else (`R-26`): system prompt, `user_query` (the most recent
turn, verbatim), `chat_compaction`, the inherited plan render, `fetched[]`, tool schemas.
**No case data at all.** The orch opens knowing what kinds of thing exist (the schemas) and nothing
about what *is* there; `case_overview()` is how it finds out.

**What is hot in round N**: questions answered since the cursor · `orch_findings_log` entries since the
cursor · plan render, `fetched[]`, convergence, budget · `orch_gate` from the previous round.
System prompt and tools are **never re-sent**.

- [ ] Round 1 orients, rounds 2+ deliver **deltas** (`R-04`). Never re-dump.
- [ ] Round 1 injects **nothing about the case** (`R-26`) — prompt, `user_query`, `chat_compaction`,
      the inherited plan, `fetched[]`, tool schemas. That is all.
- [ ] `orch_findings_log` as a **view**, recomputed at OBSERVE from three append-only sources; nobody
      writes to it (`M-08`, `M-22`). This replaces the stored `findings.jsonl`, which can disagree
      with `recon_data`.
- [ ] `restates` is a **factual pointer** to an earlier `seq` for the same ref — never `superseded`,
      never a correctness claim (`R-31`). Two disagreeing readings are a finding; say so.
- [ ] The cursor is a **per-source tuple**, not a single `seq` (`R-05`). A timestamp cursor is
      explicitly rejected. `entries.length == 0` is the convergence signal, so a wrong cursor either
      never converges or converges early and calls an incomplete answer complete.
- [ ] A dispatched task's result is **hot** (`R-29`) — headline only; `day_grid` / `cell_refs` stay
      behind `get_recon`.
- [ ] The gate verdict from the previous round is injected as the round's Observation, **with its
      reasons** (`R-03`). A bare `false` teaches the model nothing.
- [ ] **`chat_compaction` (B4)** — a read-time projection over `turns.jsonl`, re-derived from the raw
      log and **never from the previous compaction** (recursive summaries cascade and the loss is
      invisible). Structured into buckets — decisions, open threads — not prose. `user_query` is the
      most recent turn verbatim; everything earlier is in here.

**The cursor, in detail — this is the subtlest thing in ⑥.**

```jsonc
// orch_state.convergence.last_seen — a tuple PER SOURCE, not one seq
"last_seen": { "recon_data.results":       { "recon-004": 3, "recon-005": 1 },
               "case_state_working_notes": "wn-014",
               "append_note_accrued":      "note-007" }
```

`orch_findings_log` is a **view** rebuilt every round, so a `seq` assigned at build time is not durable
across rebuilds — which is why the cursor records a position in each underlying source instead
(`R-05`). A timestamp cursor is **explicitly rejected**: clocks skew across processes and several
results can commit in the same instant.

**Why this matters more than it looks:** `entries.length == 0` *is* the convergence signal that ends
the loop. A cursor that is too far forward converges early and reports an incomplete answer as
complete; too far back and it never converges at all.

**Tests:**

- [ ] `test_observe_is_deterministic` — same state twice ⇒ identical messages array.
- [ ] `test_round1_contains_no_case_data` — assert no recon id, transaction id or file name appears
      anywhere in round 1's messages. This is `R-26` and it is easy to violate by "helpfully"
      including a summary.
- [ ] `test_cursor_survives_view_rebuild` — build the view, advance the cursor, rebuild, assert the
      same entries are considered seen.
- [ ] `test_orch_findings_log_has_no_writer` — `findings.py` exposes no write path at all.
- [ ] `test_restates_is_set_for_repeat_ref` — two results for `recon-004` ⇒ the later entry carries
      `restates` pointing at the earlier seq, and **neither is marked superseded**.

**Done when:**

```bash
python3 -m pytest backend/harness/orch/tests/test_observe.py -q
```

is green, **and** `runs/<run_id>/round-1/observe.md` is readable prose you can check by eye — that
dump is the point of the module, and if it is unreadable the round is undebuggable no matter what
the tests say.

---

## ⑦ orch-gate

**Files:** `backend/harness/orch/gate.py`, `backend/harness/orch/tests/test_gate.py`.

**Pure function, no I/O, no LLM:** `gate(state: OrchState, defects, notes) -> GateResult`. That is
what makes it testable exhaustively, and testability is the point — this is the oracle the entire
design rests on (`reAct.md § 13`).

```python
@dataclass(frozen=True)
class GateResult:
    verdict: str            # goal_met | goal_met_with_exceptions | converged | budget_hit
    manifest: Manifest      # require_user_action | remaining_require_user_action | flags
    reasons: list[str]      # what OBSERVE injects next round — see R-03
```

- [ ] Code, not the model. A **router**, not an exit — both destinations produce output. The
      invariant (`reAct.md § 6.1`): **no silent exit**, every terminating path emits an
      `orch_submitTo_user`. The original bug was answering too early; the opposite failure is working
      and saying nothing.
- [ ] Manifest **derived mechanically from `gap.status`** — `blocked_on_user` →
      `require_user_action`; `queued`/`assigned` → `remaining_require_user_action`; `resolved` →
      cited as evidence; `abandoned` → dropped.
- [ ] `flags` comes from `software_defects` / append-notes written during the run, **not** from gap statuses.
      That is the structural reason it is a third field (`R-15`).
- [ ] Verdict as a projection of the manifest: `goal_met` · `goal_met_with_exceptions` · `converged` ·
      `budget_hit` (`R-08`). Two axes, never collapsed into one field.
- [ ] The gate also checks **every `Reference` in a resolved gap's `resolved_by` actually resolves**
      (`M-02b`) — this is where ①'s registry earns its keep.
- [ ] Convergence guard + `max_rounds = 8` fuse. Always ≥2 exits: one semantic, one fuse.
- [ ] The **wake guard** as a counting barrier — on wake, if any task this round has not returned,
      exit; another wake is coming. No TTL, no clock.
- [ ] **`reasons` is not decoration.** A bare `false` teaches the model nothing and forces it to
      re-derive the deficit by rescanning the plan. Emit the grounded form (`R-03`):

      ```
      verdict = converged
        require_user_action:            gap-05 → q-02
        remaining_require_user_action:  gap-03 (no task resolved it)
        satisfied:                      obj-01 (2/2 gaps resolved)
      ```

      Second-order benefit: every round then has a **recorded reason for continuing**, so a loop that
      will not terminate is diagnosable afterwards rather than only observable while it spins.

**Tests — this module deserves the most tests in the build:**

- [ ] One test **per row** of the status→manifest table. Five statuses, five assertions.
- [ ] `test_verdicts_are_exhaustive` — every reachable combination of statuses yields exactly one
      verdict; no state produces two, and none produces none.
- [ ] `test_converged_can_carry_all_three_manifest_fields` — 2 resolved, 1 blocked, 1 unresolved,
      1 defect. This is the case that proves the two axes must stay separate: one verdict column
      cannot express it, which is what produced the earlier duplicate `goal_met` row.
- [ ] `test_flags_come_from_defects_not_gaps` — a defect with every gap resolved still populates
      `flags`, and `goal_met_with_exceptions` is the verdict.
- [ ] `test_unresolvable_reference_fails_the_gate` — a `resolved_by` pointing at a nonexistent
      `recon-999` must not pass. ①'s registry is what makes this checkable.
- [ ] `test_gate_is_pure` — call it twice, assert no store writes.

**Done when:**

```bash
python3 -m pytest backend/harness/orch/tests/test_gate.py -q
```

is green and `grep -n "store\|open(\|llm" backend/harness/orch/gate.py` returns nothing. The purity of this
module is checkable by grep, so check it by grep — it is the oracle the whole design rests on.

---

## ⑧ agent-recon adapter — boundary 2/2′

**Files:** `backend/harness/agents/recon_adapter.py` (new) + minimal edits to `harness.py`,
`recon_runtime.py`, `agent_recon.py`, and the `suba_tie*.py` renames.
**Tests:** `backend/harness/agents/tests/test_recon_adapter.py`.

Adapter, not rewrite. The existing loop keeps working; what changes is what crosses the boundary.

**Read `agent_recon.py` and `recon_runtime.py` before editing either.** The raw-file ban is enforced
*by construction* — `agent_recon.py` never imports `cellstore` and never receives a `CellStore`
instance (see its module docstring). Preserve that: the adapter must not become the place where
raw access leaks up.

- [ ] `recon_adapter.py` — takes a **`recon_id`**, never a copy of the recon definition (`R-43`).
      agent-recon fetches the definition itself, so a re-dispatch reads what is current.
- [ ] Writes `recon_agent_submitTo_orch` on completion: `produced[]` (code-assembled References) +
      the `agent-recon-gate` verdict. **No prose** (`R-22`), no expanded payloads — the orch is a
      PULL consumer.
- [ ] **The write is the upward trigger.** No separate signal.
- [ ] `agent-recon-gate`: did every requested recon return a valid `Outcome`? Not "do the numbers
      match" — that is one level down, and `GENUINE_VARIANCE` is a perfectly good completion.
- [ ] `R-45` routing: `BUDGET_EXHAUSTED` → **one** re-dispatch with a larger budget carrying
      `partial_call_log`; `INVALID_OUTCOME` → **fail up immediately**, no local retry. Attach
      `gate_errors` to the task so the orch knows *why* before it re-plans.
- [ ] Warn before the cap bites — inject a wrap-up notice so `BUDGET_EXHAUSTED` means "I stopped on
      purpose, here is where I was" rather than "I was guillotined".
- [ ] **`R-56` — make `reexecute_fn` required.** Delete the `None` default in `harness.py:55`; the two
      LLM paths pass the real check, the deterministic kinds pass an explicit not-applicable.
      Forgetting becomes a `TypeError`. ⚠️ **This check has never executed once** — expect a burst of
      `INVALID_OUTCOME` on the first run against the known-good case. Run it deliberately, not
      mid-session.
- [ ] Fold in the cheap renames while these files are open: `subA_tie` → `subA_recon` (`R-49`),
      Entity enum, `suba_tie.py` → `suba_recon.py`.
- [ ] One fuse, not two: drop `_MAX_TURNS`, raise `_MAX_TOOL_CALLS` to ~30 (`tie-007` died at 19 calls
      on turn 6 of 14 — the turn cap never bound).
- [ ] `recon_working_notes` + **mandatory promotion at SUBMIT** (`R-46`). Promotion is a **filter**:
      case knowledge promotes to `case_state_working_notes`, run narrative is discarded.
- [ ] **`ensure_file_profiled(file_id)`** (`R-59`, `reAct.md § 10.1.1`) — one idempotent tool, not
      two. Freshness is a deterministic hash comparison, so **code decides and the model only asks**.
      Returns a **status, never cell data**, which is what keeps it inside the quarantine. Writes
      land under `by_entity: profiler`, not `agent-recon`. Its own budget pool,
      `_MAX_PROFILE_RUNS = 2`, **not drawn from `_MAX_TOOL_CALLS`** — p1 is one LLM call per sheet,
      so sharing the pool would make the budget depend on whether a file happened to be stale.
      Exhaustion returns "profiling budget spent" and reports upward; it does not abort.
- [ ] **No heuristic fallbacks in the agent path.** `agent_recon`'s `draft_coverage_plan` / `wake`
      heuristics and `suba_tie`'s non-AI branch are legacy. Whatever the harness exercises is the
      real-LLM path, so if a heuristic branch is still reachable from the adapter, cut it out of the
      reachable set rather than leaving it as a silent fallback.

**Tests — `backend/harness/agents/tests/test_recon_adapter.py`:**

- [ ] `test_adapter_takes_an_id_not_a_definition` — assert the signature; a definition passed in is
      a `TypeError` (`R-43`).
- [ ] `test_submit_record_has_no_prose` — `recon_agent_submitTo_orch` contains References and a
      verdict, and **no narrative field** (`R-22`).
- [ ] `test_write_is_the_trigger` — the orch's subscriber fires on the write, with no separate signal.
- [ ] `test_budget_exhausted_redispatches_once` — exactly one re-dispatch, carrying
      `partial_call_log`; a second exhaustion fails up.
- [ ] `test_invalid_outcome_fails_up_immediately` — no local retry, and `gate_errors` reaches the task.
- [ ] `test_reexecute_fn_is_required` — omitting it raises `TypeError` (`R-56`).
- [ ] `test_promotion_filters` — a run-narrative note does **not** reach `case_state_working_notes`;
      a case-knowledge note does (`R-46`).
- [ ] `test_ensure_file_profiled_returns_status_only` — assert the return contains no cell values,
      and that a second call on a fresh file is a no-op.
- [ ] `test_profile_budget_is_separate` — exhausting `_MAX_PROFILE_RUNS` leaves `_MAX_TOOL_CALLS`
      untouched.
- [ ] `test_no_cellstore_import` — `grep` `agent_recon.py` and the adapter for `cellstore`. The
      raw-file ban is enforced by construction; this test is what keeps it that way.

**Done when:**

```bash
python3 -m pytest backend/harness/agents/tests -q
```

is green, **and** one real recon runs end-to-end through the adapter against `chua-a-2026-02`,
writing a `recon_agent_submitTo_orch` record the orch picks up. ⚠️ Expect `INVALID_OUTCOME` on the
first attempt — `R-56`'s check has never executed. That is the check working, not the adapter
failing; budget a session for it.

**⏭ Deferred:** `R-50/51/52` concurrent dispatch, and the `R-50a` prompt rewrite that unlocks it.
**Trigger:** v1 runs correctly end-to-end — then `R-25` closes on measured evidence rather than
argument. **Why it is the one harness item still out:** `R-50` restructures dispatch into
ADMIT / EXECUTE / COMMIT / EPILOGUE inside `recon_runtime`, which is a rewrite of exactly the module
the adapter decision keeps intact. It is a wall-clock optimisation, not a capability — the harness is
complete without it. Also deferred: one task per round, which keeps `R-58a` correctly deferred.

---

## ⑨ CLOSE-OUT — full, including critic

**Files:** `backend/harness/orch/closeout.py`, additions to `backend/harness/orch/prompts.py`,
`backend/harness/orch/tests/test_closeout.py`.

Phase 5 is **the only phase that speaks** (`reAct.md § 7.1`). It is reached only via the gate, and it
is five stages in a fixed order. The order is not stylistic — three of the four bugs this design
exists to prevent are ordering bugs.

```python
# closeout.py — the whole contract, in order (R-12)
def close_out(state, store, *, case_id, session, thread) -> Reference:
    draft   = think_and_draft(state, store)        # LLM  — prose + claims[] bound to evidence
    verdict = critic(draft, state, store)          # LLM  — one refute-it pass, structured out
    if not verdict.passed:
        reopen_gaps(verdict, state, store)         # code — amend_gaps; NO reply is emitted
        return None                                # → gate flips → back to phase 1
    write_missing_defects(draft, store)            # code — BEFORE assemble; see the ordering trap
    refs    = assemble(draft, state, store)        # code — deterministic, never LLM-authored
    return emit(draft, refs, state, store)         # code — 3 records, see below
```

### ⑨.1 THINK + `draft_reply`

- [ ] Same THINK→COMMIT discipline as ⑤, different job: the tools available are `submit_to_critic`
      and `synthesize_and_reply` plus the read tools. The model may still read — a close-out that
      needs one more `get_recon` to phrase a number correctly should take it.
- [ ] The draft lands in **`orch_state.synthesis`**, whose shape is fixed by `orch-memory.md § A1`:

      ```jsonc
      "synthesis": {
        "draft_reply": "markdown prose",
        "claims": [ { "text": "card family ties except Feb 5/11",
                      "evidence": [ { "ref_type": "recon", "ref_id": "recon-004" } ] } ]
      }
      ```

- [ ] **Every claim carries `evidence[]` of References, and the tool schema makes it required.** A
      claim with an empty `evidence` array is rejected at the tool layer, before the critic ever sees
      it — the critic is the second line of defence, not the first.
- [ ] Reply shape per `R-18`: **the answer first**, then up to three labelled sections drawn from the
      manifest — *I need from you* (`require_user_action`) · *Left unresolved*
      (`remaining_require_user_action`) · *Worth flagging* (`flags`). A section is present **only when
      its manifest list is non-empty**. `reAct.md § 7.1` has a worked example against this exact case;
      match it.
- [ ] **Never in the reply:** rounds used, hypotheses tested, tools called, which gate fired, why the
      loop stopped. All of it is in `orch_state_accrued` for audit and none of it is the user's
      problem. This is a prompt rule *and* a test.

### ⑨.2 CRITIC — one pass, structured, no control flow of its own

- [ ] **One LLM call. Not a loop, not a conversation.** Its prompt asks it to *refute*, and it answers
      two questions only: is every claim evidence-bound, and is the reply responsive to the query?

      ```jsonc
      // the critic's structured return — a tool schema, not free prose
      { "passed": false,
        "unsupported_claims": [ { "claim_index": 1, "why": "no evidence resolves to Feb 11" } ],
        "unresponsive": false,
        "reason": "one sentence, injected as the next round's Observation" }
      ```

- [ ] **The critic verifies bindings; code verifies resolution.** Before the critic runs, resolve
      every `evidence[]` Reference through ①'s registry — a claim citing `recon-999` is a code-level
      failure and must not consume an LLM call to discover. Reuse ⑦'s check; do not write a second one.
- [ ] **A rejection re-opens a gap; it does not spawn a revision loop** (`R-13`). `amend_gaps` → the
      verdict flips → back to phase 1. There is **no `revise_reply` tool and no retry counter** — if
      you find yourself writing "critic attempt 2", re-read `R-13`. The critic cannot approve its way
      to done, only add work.
- [ ] **A rejection emits nothing.** No `orch_submitTo_user`, no assistant turn, no partial reply.
      The user must never see a draft the critic refused.
- [ ] **Re-opening is idempotent.** A second rejection naming the same claim must update the existing
      gap, not mint a duplicate — key the reopened gap on the claim it came from. Without this, a
      critic that dislikes one sentence twice produces two identical gaps and the plan render grows
      garbage.
- [ ] **The fuse is `max_rounds`, not a critic-local counter.** A rejection costs a round like any
      other, so an unsatisfiable critic terminates at `budget_hit` with a manifest — which is
      `reAct.md § 6.1`'s no-silent-exit invariant doing its job. Do not add a second fuse.

### ⑨.3 ASSEMBLE — code's job, everywhere

`assembler.md R-55`: an LLM emits **new prose**; **resolution is code's job**. The user is a PUSH
consumer who cannot fetch, which is the entire reason `orch_submitTo_user_assembler_details` exists
(`R-54`).

- [ ] `references[]` is built **from what changed in the buckets this turn** — resolved gaps'
      `resolved_by`, defects in `flags`, questions in `require_user_action` — **never** from the
      prose, and never written by the model. Anything the model "cited" that is not in that set is a
      claim without a record, which is what the critic was for.
- [ ] Deterministic and stable: **dedupe by `(ref_type, ref_id)`, then sort** by `ref_type` in
      `REF_TYPES` order and `ref_id` within it. Two runs over the same state must produce the same
      list in the same order, or ⑩'s acceptance test compares against a moving target.
- [ ] Every reference **must resolve** before it is written. An unresolvable reference at this point
      is a bug in ④'s registry, not a reason to drop the entry silently.
- [ ] `orch_submitTo_user_assembler_details` — **one block per reference**, tagged by `kind`, shapes
      per `database.md` B6 (`reconciliation` · `file_explanation` · …). Each block carries `ref`,
      `data`, and `source`. This is a projection: regenerate it whole, never patch it.

**The ordering trap, stated because it is easy to get backwards.** If the reply flags something that
has **no `defect` record yet**, close-out writes the `software_defects` record **before** `assemble` runs —
otherwise the reference it needs to cite does not resolve and the assemble step fails on work it
just did. This is the one place prose becomes a deliverable record, and it happens in code, from the
manifest's `flags`, not from the model's say-so.

### ⑨.4 EMIT — three records, all of them

- [ ] `orch_submitTo_user` (B6) — `reply_id` (`reply-NNN`), `created_at`, **`answers_turn`** (the
      query it answers, which is also the thread key), `reply` prose, assembled `references[]`.
      No `critic_checked` flag: the assembler only runs after the critic passes, so the flag is moot.
- [ ] `orch_submitTo_user_assembler_details` (B6), keyed by the same `reply_id`.
- [ ] **An assistant-type turn in `turns.jsonl`** (B4). Without it the next query's `chat_compaction`
      sees questions and no answers, and the conversation reads as if the orch never replied.
- [ ] All three, or none. If emit fails halfway the run has spoken to the user without a record of it
      — write the turn **last**, so the worst case is a reply on disk that the conversation has not
      picked up yet, rather than a conversation citing a reply that does not exist.

**Tests — `backend/harness/orch/tests/test_closeout.py`:**

- [ ] `test_critic_rejection_emits_nothing` — stubbed critic returns `passed: false`; assert **zero**
      `orch_submitTo_user`, zero assistant turns, and one gap re-opened.
- [ ] `test_critic_rejection_is_idempotent` — reject the same claim twice ⇒ one gap, not two.
- [ ] `test_no_revision_loop` — assert `closeout.py` exposes no retry path: the rejection branch
      returns, it does not call `think_and_draft` again.
- [ ] `test_claim_without_evidence_is_rejected_at_tool_layer` — before any LLM critic call.
- [ ] `test_references_are_code_assembled` — a draft whose prose names `recon-004` while the state
      has no such resolved gap ⇒ `recon-004` does **not** appear in `references[]`.
- [ ] `test_references_are_stable` — assemble twice from the same state ⇒ identical list, identical
      order.
- [ ] `test_defect_written_before_assemble` — a flag with no prior `defect` record ends with both the
      record written and the reference resolving. **Close-out writes the append-note first and
      projects the defect from it** — not a hand-written defect record — so the artifact keeps one
      origin and stays regenerable (`database.md` B6).
- [ ] `test_every_referenceable_type_has_an_assembler_kind` — every `ref_type` that can appear in
      `orch_submitTo_user.references[]` has a `kind` in `orch_submitTo_user_assembler_details`. The
      companion to `test_every_ref_type_has_a_resolver`: resolution proves a reference **can be
      followed**, this proves the followed record **can be rendered**. It exists because `defect`
      was absent from the `kind` enum while `database.md`'s own `references[]` example cited
      `def-002` — one side of the pair present, the other missing, exactly the `q-NN` dangling-id
      failure. Expect it to also flag whether `question` needs its own kind: `user_question`
      currently points at a **working-note**, not a question.
- [ ] `test_reply_has_no_machinery` — assert the prose contains none of: `round`, `tool`, `gate`,
      `hypothes`, `budget`. Crude, and it catches the regression it is aimed at.
- [ ] `test_sections_present_only_when_nonempty` — empty `flags` ⇒ no *Worth flagging* heading.
- [ ] `test_all_three_records_written` — and that the assistant turn is written last.

**Done when:**

```bash
python3 -m pytest backend/harness/orch/tests/test_closeout.py -q
```

**⏭ Deferred:** token-level streaming into `reply_chunks[]` (`R-41`), and `R-47`'s UI collapsing.
**Trigger:** a frontend.

---

## ⑩ Entry point, turn routing, acceptance

**Files:** `backend/harness/orch/run.py`, `backend/harness/orch/intent.py`,
`backend/harness/orch/tests/test_entry.py`, `backend/harness/orch/tests/test_acceptance.py`.

There is no user and no UI, so turns are injected at the CLI — but **everything downstream of the
write is the real harness**, including the router above the orch. The CLI is an input device, not a
simulation: it writes a record and triggers on an id, exactly as a frontend would.

### ⑩.1 The four commands

```bash
python3 backend/harness/orch/run.py turn   --root sandbox --case chua-a-2026-02 "<text>"
python3 backend/harness/orch/run.py answer --root sandbox --case chua-a-2026-02 <q-id> "<text>"
python3 backend/harness/orch/run.py show   --root sandbox --case chua-a-2026-02 [--thread <turn-id>]
python3 backend/harness/orch/run.py reset  --root sandbox --case chua-a-2026-02 --level <session|state|derived>
```

- [ ] **`turn`** — writes to `turns.jsonl` **first**, then triggers the orch with the turn **id**,
      never the text (`R-36`). This is the whole database-first rule in one command: get it right
      here and it is right everywhere. The turn record carries `turn_id` (`turn-NNN`), `created_at`,
      `type: "user"`, `by_entity: "human"`, the text, and `handled_by` / `handled_at` (both null on
      write) — full shape in `database.md` B4, all three `type`s.
- [ ] **The assistant turn carries `reply_id`, not the prose** — a Reference into B6, per
      references-not-payloads. `chat_compaction` is a projection over this log, so it resolves the
      id rather than copying a figure forward that a later correction would invalidate.
- [ ] **`answer`** — the explicit form, which **bypasses classification**: it binds to the named
      `q-id` directly. Still writes a turn first and still triggers on the id. Both paths must reach
      the same place, and a test asserts they do.
- [ ] **`show`** — dumps A1, the computed manifest, and the last reply for eyeballing. Read-only,
      no LLM, safe to run mid-debug. `--thread` selects one of several live threads.
- [ ] **`reset`** — implements the reset table in *Layout* above. Three levels, each strictly wider
      than the last, and **none of them touches `b1-raw/` or `input/`**. Refuse to run without an
      explicit `--level`; a bare `reset` that guesses is how a case gets wiped.

### ⑩.2 `intent-classifier` — the router above the orchestrator

Not a CLI flag and **not the orch's job** (`reAct.md § 2.2`). Given a turn, it answers one question:
*is this an answer to an open question, or a new ask?*

- [ ] **Code decides first; the LLM is only called when code genuinely cannot.** The deterministic
      cases are the majority and must not cost a call:

      | Situation | Route | LLM call? |
      | --------- | ----- | --------- |
      | explicit `answer <q-id>` | bind to that question | no |
      | **zero** open questions on the case | new query | no |
      | exactly one open question | classify: answer vs new ask | **yes** — this is the ambiguous case |
      | more than one open question, free text | classify, and if *answer*, ask **which** | yes |

- [ ] The LLM form is **one `complete_with_tools` call** with a tiny schema —
      `{intent: "answer" | "new_query", question_id?: str, confidence: str}` — logged to
      `llm_calls.jsonl` with `by_entity: "intent-classifier"`, which is why that Entity value exists.
- [ ] **Ambiguity resolves to asking, never to guessing.** Two open questions and an unbound "yes,
      it's a copy-paste bug" ⇒ write a question asking which, do not pick the newer one. A
      misrouted answer corrupts a thread's evidence and is invisible afterwards.
- [ ] **Thread routing, which is the part that is easy to get wrong:**

      | Turn | Thread |
      | ---- | ------ |
      | answer to `q-02`, raised by thread `turn-042` | **resume** `turn-042` — its `orch_state` is found by `answers_turn` |
      | new query while `turn-042` is blocked | **new thread**, own `orch_state`, own `answers_turn` |
      | new query, nothing blocked | new thread |

      A new query must **never** be folded into a blocked thread's plan. Two threads over one case is
      the normal state of this system, not an edge case.
- [ ] An answer arriving for an **abandoned** gap withdraws the question if no live gap blocks on it —
      `withdrawn` already exists in the `questions` status enum for exactly this. It does **not** wake
      the thread.
- [ ] At-least-once delivery is safe by construction (`R-37`): triggering the same turn id twice
      **resumes** the thread, it does not duplicate work. The turn's `handled_by` marker is what
      makes the second trigger a no-op — set it after the round completes, not before it starts.
      **It holds the claiming thread id, not a bool** (`database.md` B4): `reAct.md` describes
      unhandled rows as a work queue any worker can pick up, and two workers both read `false`. An
      id makes the claim a compare-and-set. v1 is single-worker, so a bool would function — the id
      costs nothing and the queue argument is already in the design.

### ⑩.3 Acceptance — assert on the manifest, never on the prose

- [ ] **The manifest is the oracle.** Verdict enum, the three manifest lists, and that every
      `resolved_by` Reference resolves. Prose is LLM-variable and asserting on it produces a test that
      fails on a synonym; the manifest is code-derived from gap statuses and is deterministic given
      the same recon results.
- [ ] Golden-case expectations for `chua-a-2026-02`, each traceable to ⓪'s confirmed records:

      | Expectation | Where it shows up | Source of truth |
      | ----------- | ----------------- | --------------- |
      | card family ties except **Feb 5 / Feb 11** | `recon-004`/`recon-005` residuals | `p3/session-0/snapshot/session.json` |
      | swap-netting explains **Feb 6 / 7 / 16** | a working note cited in `resolved_by` | `hypotheses.jsonl` |
      | `SUMMARY!E22` surfaces in **`flags`** as a defect | manifest `flags` + a `software_defects` record | profiler `anomaly_notes` |
      | ≥1 **`require_user_action`** entry carrying its `q-` id | manifest `require_user_action` | `q-02`, open, origin `xtie-001` |
      | all **7 recons** reach a verdict | `recon_data/*/results.jsonl` | `confirmed: [tie-001 … tie-007]` |

- [ ] Write the expectations to **`sandbox/golden/chua-a-2026-02/expected_manifest.json`** and assert
      against that file, not against literals in the test. It is committed while the rest of
      `sandbox/` is gitignored, because it is the acceptance contract — a change to it should show up
      in a diff and be argued about.
- [ ] **The verdict will be `goal_met_with_exceptions` or `converged`, not `goal_met`** — `q-02` is
      open and `SUMMARY!E22` is a live defect. A run that reports `goal_met` on this case has a bug
      in ⑦, and that is the single most valuable assertion in the suite: it is the original bug,
      caught by machine.

**Tests — `backend/harness/orch/tests/test_entry.py`:**

- [ ] `test_turn_is_written_before_trigger` — assert the record exists at trigger time, and that the
      trigger receives an **id**, not the text.
- [ ] `test_answer_resumes_thread` — **the most important test in v1.** Run to a
      `blocked_on_user` stop, answer, assert the same `orch_state` is loaded (same `answers_turn`),
      the plan and `resolved_by` evidence survive, and **no second thread is created** (`M-03`).
- [ ] `test_new_query_while_blocked_makes_a_new_thread` — the converse, and the one a naive
      implementation gets wrong.
- [ ] `test_both_answer_paths_converge` — explicit `answer q-02` and a classified free-text answer
      produce the same `questions` record state.
- [ ] `test_zero_open_questions_makes_no_llm_call` — assert `llm_calls.jsonl` gained no
      `intent-classifier` row.
- [ ] `test_ambiguous_answer_asks_which` — two open questions ⇒ a new question record, no binding.
- [ ] `test_retrigger_is_idempotent` — trigger the same turn twice ⇒ one reply, one thread (`R-37`).
- [ ] `test_reset_levels_are_nested` — `session` ⊂ `state` ⊂ `derived`, and none of the three removes
      anything under `b1-raw/`.

**Tests — `backend/harness/orch/tests/test_acceptance.py`** (the real end-to-end, real LLM, one per run):

- [ ] `test_golden_case_manifest` — full run, compare against `expected_manifest.json`.
- [ ] `test_every_resolved_by_resolves` — over the final state.
- [ ] `test_projection_is_idempotent` — ②'s test re-asserted at the top level, because a drift here
      invalidates every expectation above it.
- [ ] Mark it `@pytest.mark.acceptance` and **exclude it from the default `make test`** — it costs
      real LLM spend. `make test-acceptance` runs it deliberately.

**Done when:**

```bash
python3 backend/harness/orch/run.py turn --root sandbox --case chua-a-2026-02 "reconcile the card family for February"
python3 -m pytest backend/harness/orch/tests -q
python3 -m pytest -m acceptance -q
```

- [ ] Wire the first two into `make test`, the third into `make test-acceptance`.

**Iteration note.** ③–⑦ can be built and run against a **stubbed** recon adapter returning a fixture
result, then ⑧ swapped in. That is a build-order convenience, not a scope change — the real adapter
ships in v1.

---

## ⑪ Explicitly out of scope for v1

Everything here is *decided*, not forgotten. `dashboard.md § 3` owns the pre-existing deferrals; these
are the ones this build adds.

**The harness itself is not on this list.** Both loops, every tool, all three gates and close-out ship
whole. What is deferred is infrastructure around it, one optimisation, and one design future the
source docs already mark as future.

| Item | Kind | Trigger to revisit |
| ---- | ---- | ------------------ |
| Relational store + real change feed (`R-48`) | infrastructure | a second process, or a frontend subscribing |
| `chunk` events / streaming (`R-41`) | frontend | a frontend exists |
| `R-50/51/52` concurrent subA dispatch, and `R-50a` | optimisation | v1 runs correctly; then measure — and `R-25` closes on that evidence |
| Orch-level parallelism (>1 task per round) | optimisation | after v1 — it drags in `R-58a`'s atomic claim |
| `A1 = fold(A2)` (`M-15`) | design future | replay or state recovery needed for real; retires `R-11`'s stored verdict when it lands |
| `R-47` — collapsing partial-answer sections | presentational | a frontend to collapse them in |
| Dashboard, frontend, users, auth, `client-api` | not this build | out entirely |

**Moved into scope by the "full harness" constraint**, having initially been cut: `chat_compaction`
(⑥), `intent-classifier` routing (⑩), `ensure_file_profiled` (⑧).

---

## Open questions carried in, not resolved by this task

These are `dashboard.md`'s flags that this build **touches** and must therefore answer, at least
locally. Answering them here is fine; leaving them unanswered is not, because ② cannot be written
without a position on each.

- `P-01` — who mints `file_id`. ② mints it; the hosted answer (`P-06`, boundary 0) stays open.
- `P-03` / `P-04` — ✅ **closed 2026-08-05 and already updated in `dashboard.md`.** Both were written
  as *"has no home"*; ⓪'s audit found all four fields in the intake manifest, making it a routing
  decision (②) rather than a missing producer. `client_metadata` survives, which is what closed
  `P-04`. Nothing further is owed here — ② implements the routing.
- `P-02` — **narrowed, not closed.** The missing projection step stands (② is it), but the producer
  was wrong: `file_profiles` comes from the profiler, not p1. What is genuinely unproduced is
  `transaction_group`, blocked on `measure` — out of scope for v1 with a trigger recorded in ②.
- `P-05` — is p2a in the accounting path at all? If not, ② ignores it.
- `M-02(a)` — is `answers_turn` the right thread anchor? ⑩'s resume test is the evidence that settles
  it.

### Found while writing this document — not in any flag list yet

- **No catalogued writer for `orch_working_notes`.** The field is on A1 and `tools.md § 3` reads it,
  but `tools.md § 4` has no tool that writes it. ⑤ carries the `# OPEN:` and implements the
  code-capture reading in the meantime. Needs a line in `tools.md` either way — the current state is
  a field with a reader and no documented producer.
- **`dashboard.md P-02` names the wrong producer for `file_profiles`** (p1, not the profiler).
  Corrected in `dashboard.md` on 2026-08-05 following ⓪'s audit; noted here because ②'s source
  mapping depends on the correction and a reader of the old text would build the wrong thing.

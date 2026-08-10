# Design — p3 Categorization

Companion to [`p3-spec.md`](./p3-spec.md). The spec defines the six sections
(§1 registry → §2 repair hints → §3 Sub-C agent → §4 expansion/Operator →
§5 residual repair → §6 human review) and their artifact contracts. This
document shows **how those sections gel into one flow**, **how p3's input
exactly matches p2a2's output**, and **what is ported from the archived p2b
build versus rebuilt** — p3 replaces p2b, but p2b's harness machinery is
working, tested code and most of it survives the move to pattern grain.

```
p2a2 ──case_all_transactions.json──▶  p3  ──case_all_transactions.json (final,──▶  p4
     ──folded_shape.json───────────▶       measures filled, review-complete)
   + case.json (pass-through fields) + registry (input/registry/<mode-version>.json)
```

p3 does **meaning only**: every p2a2 pattern gets a canonical measure from a
closed registry, or a typed flag. One LLM role (Sub-C, one session per source
file), everything around it deterministic. The LLM never sees a value; code
never decides a meaning.

**Scope (what this design does NOT cover):** no structural work (identity,
dims, values, folding — all arrive done from p2a2, read-only here), no
reconciliation (p4), no posting (p5), no registry growth by agents, no UI
build (§6 is a write-path contract, not a frontend).

---

## What ports from p2b, what changes

The archived build at `backend/archive/p2b-transaction-categorization/`
implements the same architectural pattern (dumb orchestrator → harness →
LLM → single-writer Operator) at leaf grain against a board. Porting map:

| p2b module | Fate in p3 | What changes |
| ---------- | ---------- | ------------ |
| `registry.py` (`load_registry`, `is_leaf`, `as_prompt_text`) | **Ports nearly as-is** | Registry file shape gains `kind`/`normal_side`; loaded by `(mode, registry_version)` from `input/registry/` instead of a fixed tax file |
| `harness.py` (validate / completion check / turn cap / force-flag / persist) | **Ports as the skeleton** | Ledger tracks **pattern_ids, not transaction_ids**; scope comes from the dispatch packet (patterns of one file), not `derive_scope()` filtering on `source_tab`; no shape paging — a file's pattern list is small by construction (folding already compressed 2k leaves to ~26 patterns) |
| `agent.py` (`ai` / `openai` / `heuristic` backends, `agent_fn` test hook) | **Ports as-is** | Prompt content changes (patterns + hints + measures); the backend plumbing, `.env` key loading, and keyless-test discipline are exactly what p3 needs |
| `operator.py` (single writer, per-turn drain, edit_log) | **Rewritten around case_all_transactions** | No board to move ids through; writes stamp measure/flags onto member records via `member_ids` expansion; clean-skip convention (`measure: null, flags null`) carries over |
| `orchestrator.py` | **Rewritten (smaller)** | One Sub-C per `case.files[]` entry (`C-n`), packet carries that file's patterns + hints; no registry slicing |
| `memory.py` (working memory) | **Dropped** | Sessions are per-file and pattern-grain — small enough to not need it; revisit only if a real file overflows a session |
| `pipeline.py` / `run.py` | **Rewritten** | Case-scoped I/O under `cases/<case_id>/p3/`; adds §2 hints and §5 residual repair stages, which have no p2b ancestor |

§2 (repair hints) and §5 (residual repair) are **new code with no p2b
ancestor** — they exist because p2a2's fold + value-carrying record store
make numeric/structural evidence computable, which the p2b world couldn't do.

---

## The seam p3 owns — p2a2 → p3 (input contract)

p3's inputs are p2a2's artifacts, unchanged, plus one registry file. The
invariants p3 *relies on* p2a2 having guaranteed:

| From p2a2 | p3 uses it as | Relied-on invariant |
| --------- | ------------- | ------------------- |
| `folded_shape.json` | The decision units — Sub-C decides per pattern; §2 scans sibling patterns' `dims_coverage` | `member_ids` partition the case's transaction_ids; `dims_coverage` present per pattern |
| `case_all_transactions.json` | The skeleton to fill; §2/§5's value source (code-only) | One record per leaf, `pattern_id` stamped, p3-owned fields (`measure`, flags, `note`) null, `edit_log: []`; values present on records |
| `case.json` pass-throughs | `mode` + `registry_version` select the registry; client context + notes fill the Sub-C packet | Fields verbatim from intake — nothing invented downstream of the manifest |
| `input/registry/<mode-version>.json` | Sub-C's closed vocabulary (§3) + the Operator's validation set (§4) | Checked-in config, never generated, never agent-writable |

`formula_edges.json` and `case_shape.json` pass through **untouched** — p4
inputs, not p3's. Because p2a2 already minted identity and folded structure,
p3 **never walks a p1 file and never mints anything** — it only decides and
writes through one code path.

p3 writes exactly three things onto a case_all_transactions record:
`measure`, `flag_type`/`flag_description` (+`note`), and `edit_log` entries.
Everything else is read-only p2a2 data — the Operator validates `pattern_id`
matches before writing and never rewrites it.

---

## Roles as a data flow

The one architectural rule, inherited from p2b and unchanged: **only the
Operator writes**. Sub-C proposes outcome maps; §2/§5 propose hints and
suggestions; humans act through §6 — every mutation of
`case_all_transactions.json` funnels through the same Operator write path with
an attributed, append-only `edit_log` entry.

```
                     ┌─ §1 load_registry(mode, version) ────────────┐
                     │                                              ▼
folded_shape ──▶ §2 repair_hints (code) ──hints──▶ §3 Orchestrator ──packet──▶ Sub-C Harness
case_all_txns ──▶   (values read here,                (one per file,           │ assemble → LLM turn(s)
                     never forwarded raw)              C-1…C-n)                │ validate → completion check
                                                                               │ turn cap → force-flag
                                                                               ▼
                                                             validated outcome maps (per pattern_id)
                                                                               │
                     ┌─────────────────────────────────────────────────────────┘
                     ▼
                §4 Operator: expand member_ids → stamp measure/flags/edit_log
                     │        coverage check (every record terminal) → pattern_decisions.json
                     ▼
                §5 residual repair (code): still-flagged patterns vs measure×dims sums
                     │        → repair_suggestions.json (proposed only)
                     ▼
                §6 review write path: accept / override / resolve / accept-suggestion
                     │        (same Operator path, by: "<human>")
                     ▼
                case_all_transactions.json — review_complete: true ──▶ p4
```

### §2 — repair hints run *between* the fold and the agent, and that ordering is the design

Both hint signals are only computable *after* p2a2:

- **Complementary coverage** needs `dims_coverage` per pattern — a fold
  product. Junk candidate `SUMMARY.{period}.(J16)` (Feb-26 only) sits at the
  same structural position as sibling `SUMMARY.{period}.AMEX` (covers Jan-26 +
  Feb-25, missing exactly Feb-26): the fold itself hands over the merge
  hypothesis.
- **Numeric identity** needs values keyed by transaction_id — a
  case_all_transactions product. `(J16)`'s member value is matched against
  other patterns' members and per-dim sums (exact 0.01, then Malaysian
  RM0.05 `cash_rounding`), and an identity counts only if **no member
  contradicts it** across ≥ `min_instances`.

Junk detection itself is charset heuristics on the template's final segment
(paren-wrapped, ≤4 chars, non-alphabetic core) — chua's real junk population
is `(C2) (C3) (C4) (C19) (J16) (J17) (J18) (J19)`, all extraction artifacts
of merged/unlabeled cells, and all matched by the signature.

The trust boundary survives because the hint handed to the agent is a
**code-generated evidence string naming patterns/labels/periods — never raw
amounts**. The agent gets "member value equals the Feb-2026 sum of the AMEX
Local-Tender column, exact; no contradiction", not `1478.60`.

### §3 — Sub-C harness: what's mechanical around the one judgment

Per `case.files[]` entry, one session (`C-n`, ascending per case, never
reused). The packet is the *only* thing that reaches the prompt — full
pattern list for that file (siblings under one tab are signal), that file's
hints verbatim, full registry `as_prompt_text()`, case context pass-throughs,
client/user notes. **No values, no member_ids, no other files' patterns.**

The harness loop, ported from p2b and re-keyed to patterns:

1. **Validate** every outcome-map entry: key ∈ this dispatch's pattern_ids;
   `measure` ∈ registry leaves; flag vocabulary enforced; `flag_description`
   null iff `flag_type` null. Invalid → rejected back with the specific error.
2. **Completion check** against the harness's own pattern ledger — never the
   agent's self-report. Missing ids → re-prompt with exactly those ids.
3. **Turn cap** → leftovers force-flagged
   `{measure: null, flag_type: "other", flag_description: "turn cap hit"}` —
   the ledger always closes.
4. **Persist everything**: dispatch packet, per-turn transcript, raw
   wire-level `2.1_llm_in.json` / `2.2_llm_out.json` (captured independently
   of the parsed view — a harness-rejection bug and a model-garbage bug must
   be distinguishable), mechanical coverage report.

Outcome encoding (uniform, one entry per pattern): clean assignment /
deliberate skip (`measure` null, flags null — the p2b clean-skip convention,
carried over) / `requires_more_information` / `conflict` / `other`.

### §4 — expansion is where the correctness loop closes

The Operator stamps each pattern outcome onto every `member_id`'s record
(five fields: `measure`, `flag_type`, `flag_description`, `edit_log` append
`{"by": "agent:C-n"}`, `updated_at`) and then runs the **coverage check**:
every record in the case has a terminal state, else hard fail — nothing
partial ships. Fold correctness makes uniform stamping safe by construction
(members differ only by dims). `pattern_decisions.json` is emitted here with
`hinted` derived **mechanically** (pattern_id ∈ §2's hint set) — never
agent-reported — so review can visually separate hint-assisted decisions.

### §5 — residual repair needs §4 to have happened

The second chance for still-flagged patterns matches member values against
**measure×dims group sums** — groups that exist only after §4 wrote measures.
This is why it can't fold into §2 (no measures yet) or defer to p4 (an
unmapped pattern has no measure, joins no tie, dies silently in p4's coverage
report). Output is always `status: "proposed"` — §6's human accepts or
rejects; the repair pass itself never writes a measure.

### §6 — one write path for humans too

Review is at **pattern grain** (26 rows for chua, not 2,114) listing §4's
decisions (flagged first, `hinted` marked), §5's suggestions, and p2a2's
dim-flagged records. Every action — override, resolve, accept-suggestion —
goes through `review_action()` → the same Operator cascade, `edit_log`
`{"by": "<user>"}`. Case is review-complete when no record has a non-null
`flag_type`; that final `case_all_transactions.json` is the p3 → p4 seam.

---

## Phase outputs on disk

Case-scoped root: **`cases/<case_id>/p3/`** (same `cases/` tree p2a2 writes —
see [p2a2-design](../p2a2-case-prep/p2a2-design.md#phase-outputs-on-disk)).

```
cases/chua-a-2026-02/p3/
  1_registry_used.json            ← §1 {mode, registry_version} of this run
  2_repair_hints.json             ← §2 hints + unhinted list
  3_runs/C-1/ … C-4/              ← §3 one folder per Sub-C session
    1_dispatch.json                    exact packet
    2_transcript.json                  parsed per-turn view (append-only)
    2.1_llm_in.json                    raw wire prompts, per turn
    2.2_llm_out.json                   raw completions, per turn, pre-validation
    3_report.json                      mechanical coverage report
  3_outcome_maps.json             ← §3 aggregated validated maps
  4_case_all_transactions.json    ← §4 after expansion write
  4_pattern_decisions.json        ← §4 review input, pattern grain
  5_repair_suggestions.json       ← §5 proposed-only suggestions
  6_case_all_transactions.json    ← §6 FINAL — review-complete, p3 → p4 seam
```

`0_registry.json` is an *input* (the checked-in
[`input/registry/acct-1.0.json`](../../input/registry/acct-1.0.json) — 30
measures, exists today), not generated. File `N_*` = section §N's output,
same tracing discipline as p1/p2a2.

---

## Worked example — the `(J16)` journey, end-to-end

Grounded in the real CC-recon file (values from the committed p1 output).
`SUMMARY` tab month columns: `Dec-25 → {(C2),(C3),(C4),Total}`,
`Jan-26 → {AMEX,DCARD,CCARD,TNG,Total,Difference}`,
`Feb-25 → {AMEX,DCARD,(C19),TNG,Total,Difference}`,
`Feb-26 → {(J16),(J17),(J18),(J19)}` — February's rows lost their labels to
merged cells; p1 emitted positional junk.

| Stage | What happens |
| ----- | ------------ |
| p2a2 ④ | `SUMMARY.{period}.(J16)` folds to singleton `p-j16x`, coverage {2026-02}; sibling `SUMMARY.{period}.AMEX` (`p-sum-amex`) covers {2026-01, 2025-02} |
| §2 detect | `(J16)` matches junk signature (`paren_wrapped`, `no_alpha_core`) |
| §2 structural | `p-sum-amex`'s coverage is missing exactly `p-j16x`'s period → `complementary_coverage` hypothesis |
| §2 numeric | `(J16)` member value (1478.60) equals the Feb-2026 sum of Payment-Analysis' AMEX tender column, exact → `numeric_identity`, no contradiction |
| §3 packet | C-3 (CC-recon's session) receives the pattern + both hypotheses as evidence strings — labels and periods, no amounts |
| §3 outcome | `"p-j16x": {"measure": "bank.settlements.card.amex", "flag_type": null}` — one clean decision instead of a flag |
| §4 | stamped onto member `t-j16f26`; `pattern_decisions` row carries `hinted: true`, `decided_by: "agent:C-3"` |
| §6 | reviewer sees a hinted decision with its evidence — one glance, accept |

Contrast `(C2)` (Dec-25, no surviving hypothesis — its period has no labeled
sibling series and Dec sums live in no other file): reaches C-3 bare, gets
`flag_type: "other"`, lands in §5. If §5's measure-level sweep finds a
consistent identity it becomes a proposed suggestion; if not, it stays in
`unrepaired` and the reviewer decides. **Every junk label ends somewhere
attributable — hint → agent, suggestion → human, or explicit unrepaired.**

**mike-a regression:** all-singleton patterns → one Sub-C session, one
decision per leaf against `registry/tax-1.0.json` — the same pipe p2b ran,
degraded gracefully; expected assignments are p2b's known-good mike-a results.
(Built as `tax-1.0.json`, not the placeholder `tax-2024.json` named earlier in
this doc — `mike-a-2024/p2a2/0_case.json` already declares
`registry_version: "tax-1.0"`, parallel to `acct-1.0`'s versioning.)

---

## What p3 deliberately does not do (scope fence)

- **No structural work** — consumes p2a2 read-only; never mints, never folds.
- **No values into the agent** — §2/§5 read values in code; agent-facing
  evidence strings carry no raw amounts.
- **No silent repair** — hinted decisions marked `hinted`; §5 suggestions
  always pass a human.
- **No registry growth by agents** — a gap is `flag_type: "other"`; humans
  version the registry.
- **No reconciliation / posting** — p4 / p5.

---

## Edge cases (test fixtures)

All 15 covered by `backend/p3-categorization/tests/test_pipeline.py` (30
tests total, `backend="heuristic"`, no API key):

- [x] Hinted junk pattern → clean assignment, `hinted: true` derived mechanically
- [x] Unhinted junk pattern → flagged by agent, flows to §5, then `unrepaired` or suggestion
- [x] Agent returns pattern_id outside dispatch scope → rejected with specific error, re-prompted
- [x] Agent returns non-leaf / unknown measure → rejected, re-prompted
- [x] Agent self-reports done with ledger gaps → completion check re-prompts exactly the missing ids
- [x] Turn cap hit → leftovers force-flagged, ledger closes, run persists
- [x] `flag_description` present with null `flag_type` (and inverse) → validation error
- [x] Deliberate skip (`measure` null, flags null) → terminal, passes coverage check
- [x] §4 coverage gap (any record non-terminal) → hard fail, nothing partial written
- [x] Record whose `pattern_id` mismatches the fold → Operator error, no write
- [x] §5 suggestion accepted in §6 → measure written via Operator path, `edit_log` by human
- [x] §5 suggestion rejected → `status: "rejected"`, pattern stays flagged
- [x] `kind: "count"` measure (stats.trans_count) → valid assignment, never treated as monetary
- [x] mike-a through `tax-1.0` registry → known p2b assignments reproduced
      (registry built as `tax-1.0.json`, not the `tax-2024` name used elsewhere
      in this doc — see the mike-a regression note above)
- [x] Review-complete condition: exactly when no record has non-null `flag_type`

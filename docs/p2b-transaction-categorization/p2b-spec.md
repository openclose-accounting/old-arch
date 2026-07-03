# p2b — Transaction Categorization

## Purpose

Read `shape.json` and `board.json` from p2a, reason about tax treatment for each transaction, and populate the board by moving paths from `unassigned` into the correct category columns. Output a filled `board.json` and a derived `position_map.json`.

Categorization is not a single agent walking the whole shape — it's dispatched across possibly many Sub-Agent A (`Sub-A`, `A-n`) instances, each scoped to exactly one sheet (`source_tab`) of the shape, coordinated by an orchestrator, with each Sub-A wrapped by its own harness, and a single Operator as the only writer to the actual board/position_map. Work happens at the category level, not the value level — no Sub-A ever sees transaction amounts.

> **Simplified from an earlier design.** There is no `input_range.transactions`
> list and no per-dispatch `output_range` anymore. The Orchestrator just assigns
> one Sub-A per sheet and hands over the full Position Registry every time; the
> Sub-A Harness derives its own transaction scope from `position_map.json`
> (every record whose `source_tab` matches the assigned sheet).

---

## Inputs

- `shape.json` — compact path tree (from p2a)
- `position_map.json` — skeleton with all paths present, fields null (from p2a)
- `board.json` — initialized workspace with all paths in `unassigned` (from p2a)
- Context: `client_id`, `tax_year`, `entity_type`, `state`

---

## Architecture / Roles


| Role                       | Responsibility                                                                                                                                                                                                                                                                                                                                       |
| -------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Orchestrator**           | Dumb dispatcher. One Sub-Agent A per **sheet** (`source_tab`) present in the shape — no splitting math, no relevance judgment. Hands each Sub-A the **entire** shape as context every time, and the **entire** Position Registry — no per-dispatch narrowing of either. |
| **Sub-A Harness**          | Per-Sub-A wrapper — one harness instance per dispatched Sub-A, not a shared/orchestrator-level component. Owns *Assemble* — builds that Sub-A's session from its dispatch packet, branching on shape size (see [Sub-A Harness: Assemble](#sub-a-harness-assemble)). **Derives its own scope** — every `position_map` record whose `source_tab` matches the assigned sheet — since the Orchestrator no longer enumerates transaction ids. Validates Sub-A's output against that scope, enforces the step/turn cap, runs the completion check, and persists every run permanently. |
| **Sub-Agent A (`Sub-A`, `A-n`)** | Does 100% of the categorization thinking. No tool calls with side effects — outputs a single flat JSON map from `source_infile_path` to tax position.                                                                                                                                                                                                |
| **Operator**      | The only thing that touches `position_map.json` / `board.json`. Resolves each Sub-A output key (`source_infile_path`) to a `transaction_id`, writes `board_position`, moves the board column, appends `edit_log`, stamps timestamps. Owns clash-holding when two concurrent Sub-A instances' writes collide.                                              |


---

## Identity & Lifecycle

- `agent_id`: `A-{n}`, ascending per client, **never reused**.
- Every run — dispatch packet, full session transcript, and completion report — is persisted permanently. No overwrites. This is what makes `edit_log` entries traceable to `{ "by": "agent:A-3", "at": ... }` instead of a bare `"agent"`.

---

## Dispatch Packet (Input Contract)

```json
{
  "sub_agent_id": "A-3",
  "client_background": {
    "client_id": "mike-a",
    "entity_type": "individual",
    "tax_year": 2024,
    "state": "ID",
    "country": "United States"
  },
  "input_range": {
    "shape": "... full shape.json tree, every time — not a pre-filtered subtree ...",
    "sheet": "Expenses"
  },
  "orchestrator_instructions": ["..."],
  "client_notes": [
    { "note_id": "n-042", "applies_to": "e5f6g7h8", "info": "80% business use confirmed.", "source": "intake", "created_at": "2024-11-02" }
  ],
  "user_notes": ["Flag anything under 85% confidence this season."]
}
```

Field notes:

- `input_range.shape` — the **whole** shape tree, every time. The orchestrator does not judge relevance; that happens inside the Sub-A Harness / Sub-A (see [Sub-A Harness: Assemble](#sub-a-harness-assemble)).
- `input_range.sheet` — the one sheet (`source_tab`) this Sub-A is responsible for. The Orchestrator does not enumerate transaction ids; the Sub-A Harness resolves them from `position_map.json` (every record whose `source_tab` matches).
- **No `output_range`.** Sub-A always sees the entire [Position Registry](#position-registry) — nothing is pre-narrowed per dispatch.
- `client_notes` — notes tied to specific transactions (`applies_to`), sourced from intake or prior years.
- `user_notes` — free-form instructions from the preparer for this run.

---

## Sub-A Harness: Assemble

Before assembling context, the Harness resolves **scope**: every `position_map`
record whose `source_tab` equals `input_range.sheet`. That list becomes the
`scope_ledger` the completion check runs against — the Orchestrator only names
the sheet, it never enumerates ids.

The Harness then measures the size of the full shape and branches:

- **Small shape** → dump the whole shape into the Sub-A's context, one pass, full categorization output in one go.
- **Large shape** → **skim, then page**:
  1. Sub-A does a high-level pass over the whole shape's top-level sections to mark what's relevant to its assigned scope.
  2. The Harness then **pages** the relevant shape into size-capped chunks and feeds one page per turn — mechanical truncation at section boundaries, not a relevance or meaning judgment.

**Working memory as a per-turn input.** On **every** turn — each page above, *and* every completion-check re-prompt — the Harness feeds Sub-A its working-memory file (`p2b-memory.md`, per-agent) as input, and writes back the updated memory Sub-A returns so it becomes the next turn's input. It's Sub-A's own read→update→carry-forward loop: notes-to-future-self about settled patterns, so a later turn reuses a decision instead of re-reasoning it. The Harness only threads the file; it never authors it. Memory is a hint scratchpad only — never a writer of `board.json`/`position_map.json`. A genuinely single-turn run never needs it.

This keeps context proportional to a single page — never the sheet's leaf count — without asking the orchestrator to pre-judge relevance. Division of labor: the Harness assembles, pages, and threads memory; Sub-A thinks and owns the memory.

---

## Sub-Agent A (Sub-A) Behavior

Sub-A works top-down through whatever slice of the shape it's been given. Parent groupings carry strong signal — if the parent says `RENTAL_PROPERTY_EXPENSES`, every child in that group is presumptively a Schedule E expense unless there's a reason to deviate (personal-use signal, capital expenditure, etc.).

For every transaction in its scope, Sub-A emits **one uniform outcome object** —
always the same three fields, `{ position, flag_type, flag_description }`:

- **`position`** — a [Position Registry](#position-registry) dot-path (the full registry, not a scoped slice), or `null` when Sub-A can't commit to one.
- **`flag_type`** — `null` for a clean position, otherwise **exactly one of three**:
  - **`conflict`** — more than one registry position is defensible, or two resolvers disagree (also what the Operator's clash-holding raises). Human picks.
  - **`requires_more_information`** — a missing client fact would settle it (e.g. personal/business split %). Goes to human review to gather it.
  - **`other`** — anything else, **including the old "escalation"**: nothing in the entire registry fits — a genuine taxonomy gap (→ registry update / `lookup_tax_rule`/p2c) — not back to the Orchestrator, which has nothing broader to hand over.
- **`flag_description`** — plain-English detail; `null` exactly when `flag_type` is `null`.

There is **no separate "escalation" outcome** — a taxonomy gap is a flag with `flag_type: "other"`. Two outcomes total: a clean position, or a typed flag (which may still carry a best-guess `position`).

`lookup_tax_rule` (p2c) is **deferred** — not part of this version. It will be added once there's a clear heuristic for when a citation would change the answer (treatment ambiguity) versus when only a client fact would (factual ambiguity).

---

## Sub-Agent A Output Format

Sub-A's entire output is one flat JSON map, one uniform outcome object per key — no side-effecting tool calls:

```json
{
  "RENTAL_PROPERTY_EXPENSES.Internet_and_TV": { "position": "schedule_e.expenses.utilities", "flag_type": "requires_more_information", "flag_description": "Personal/business split unknown — confirm % with client" },
  "RENTAL_PROPERTY_EXPENSES.Insurance":       { "position": "schedule_e.expenses.insurance", "flag_type": null, "flag_description": null }
}
```

- **Key** — `source_infile_path` only, no tab/file/client prefix (the Operator already knows tab/file/client from the dispatch context).
- **Value** — the `{ position, flag_type, flag_description }` object (see [Sub-Agent A Behavior](#sub-agent-a-sub-a-behavior)); `position` is a full dot-path from the [Position Registry](#position-registry).
- Batching is implicit: multiple keys sharing one identical value object in the same blob is the group decision. There is no separate `assign_group` call or `exclude` param — the old `assign` / `assign_group` tool split is dropped entirely.

Confidence is the one field still unsettled — see [Open Questions](#open-questions).

---

## Sub-A Harness Responsibilities

- **Validate** every Sub-A output key resolves to a `transaction_id` within this dispatch's scope (the sheet-derived `scope_ledger`), and every value is a leaf in the Position Registry.
- **Step/turn cap** — backstop against a runaway session. On hit, force-flag whatever's left unresolved rather than letting it spin.
- **Completion check** — against the Sub-A Harness's own record of scope coverage, not Sub-A's self-report. Before closing a session, the Sub-A Harness checks: does every transaction in scope have a resolved terminal outcome (a position, or a typed flag)? If not, it re-prompts with exactly the missing ids — doesn't trust "I'm done."
- **Persist** the full run (dispatch packet + session transcript + completion report + `memory.md` snapshot on any multi-turn run) permanently, keyed by `agent_id`. The transcript is an **append-only array, one entry per turn** — each entry keeps the ids it was asked to resolve that turn, why a re-prompt happened, and `memory_after` (the working-memory text after that turn = the next turn's input, so its growth is visible in the log), not just the Sub-A's raw output — so a multi-turn session is fully reconstructable, not just its final state.
- **Completion report**, derived mechanically from scope coverage:

```json
{
  "agent_id": "A-3",
  "status": "complete",
  "assigned": 20,
  "flagged": [{ "id": "e5f6g7h8", "flag_type": "requires_more_information" }],
  "positions_used": ["schedule_e.expenses.repairs", "schedule_e.expenses.utilities"],
  "unresolved": []
}
```

---

## Operator

A single deterministic queue consumer, not a Sub-A. Drains validated outputs from every concurrently-running Sub-A and, for each entry:

1. Matches the `source_infile_path` key against `position_map.json` (tab/file/client already known from dispatch context) → resolves `transaction_id`.
2. Writes `board_position`, moves the `transaction_id` between board columns.
3. Appends `{ "by": "agent:A-3", "at": ... }` to `edit_log`, stamps `updated_at`.
4. On a clash — the same `transaction_id` already resolved by a different concurrent Sub-A — holds it for a conflict check instead of overwriting or crashing.

"Merge conflict" resolution is the Operator's job, not Sub-A's.

---

## Output 1: `board.json` (filled)

Same structure as p2a's initialized board, with columns now populated:

```json
{
  "source_file_name": "mike-a.xlsx",
  "client_id": "mike-a",
  "tax_year": 2024,
  "status": "agent_complete",
  "columns": {
    "unassigned": [],
    "schedule_e_income": [
      "Income.INCOME.RENTAL_INCOME",
      "Income.INCOME.REAL_ESTATE_1099"
    ],
    "form_1040_other": [
      "Income.INCOME.SOCIAL_SECURITY"
    ],
    "schedule_e_expenses": [
      "Expenses.RENTAL_PROPERTY_EXPENSES.Repairs_tools_parts",
      "Expenses.RENTAL_PROPERTY_EXPENSES.Idaho_Power",
      "Expenses.RENTAL_PROPERTY_EXPENSES.Intermountain_Gas",
      "Expenses.RENTAL_PROPERTY_EXPENSES.Lawn_Maint",
      "Expenses.RENTAL_PROPERTY_EXPENSES.Cleaning",
      "Expenses.RENTAL_PROPERTY_EXPENSES.Other_Maint",
      "Expenses.RENTAL_PROPERTY_EXPENSES.Irrigation",
      "Expenses.RENTAL_PROPERTY_EXPENSES.Supplies",
      "Expenses.RENTAL_PROPERTY_EXPENSES.Insurance",
      "Expenses.RENTAL_PROPERTY_EXPENSES.Property_Taxes"
    ],
    "flagged": [
      "Expenses.RENTAL_PROPERTY_EXPENSES.Internet_and_TV"
    ],
    "skip": [
      "Income.INCOME.TOTAL"
    ],
    "schedule_c_income": [],
    "schedule_c_expenses": [],
    "non_deductible": []
  },
  "generated_at": "2026-06-30T10:05:00Z"
}
```

---

## Output 2: `position_map.json` (filled)

The skeleton from p2a, now fully populated. Every path that was null is now assigned. This is what downstream steps (human review, p4 Drake entry) actually consume. `edit_log` attributes each write to the specific Sub-A that made it.

```json
[
  {
    "transaction_id": "a1b2c3d4",
    "client_id": "mike-a",
    "source_file_name": "mike-a.xlsx",
    "source_tab": "Income",
    "source_infile_path": "INCOME.RENTAL_INCOME",
    "board_position": "schedule_e.income.gross_rents",
    "flag_type": null,
    "flag_description": null,
    "edit_log": [{ "by": "agent:A-1", "at": "2026-06-30T10:05:00Z" }],
    "confidence": 0.97,
    "note": null,
    "created_at": "2026-06-30T10:00:00Z",
    "updated_at": "2026-06-30T10:05:00Z"
  },
  {
    "transaction_id": "e5f6g7h8",
    "client_id": "mike-a",
    "source_file_name": "mike-a.xlsx",
    "source_tab": "Expenses",
    "source_infile_path": "RENTAL_PROPERTY_EXPENSES.Internet_and_TV",
    "board_position": "schedule_e.expenses.utilities",
    "flag_type": "requires_more_information",
    "flag_description": "Personal/business split unknown — confirm % with client",
    "edit_log": [{ "by": "agent:A-3", "at": "2026-06-30T10:05:00Z" }],
    "confidence": 0.55,
    "note": null,
    "created_at": "2026-06-30T10:00:00Z",
    "updated_at": "2026-06-30T10:05:00Z"
  },
  {
    "transaction_id": "i9j0k1l2",
    "client_id": "mike-a",
    "source_file_name": "mike-a.xlsx",
    "source_tab": "Income",
    "source_infile_path": "INCOME.TOTAL",
    "board_position": null,
    "flag_type": null,
    "flag_description": null,
    "edit_log": [{ "by": "agent:A-1", "at": "2026-06-30T10:05:00Z" }],
    "confidence": 1.0,
    "note": "Computed total — no direct tax entry",
    "created_at": "2026-06-30T10:00:00Z",
    "updated_at": "2026-06-30T10:05:00Z"
  }
]
```

### Field notes


| Field            | Description                                                                       |
| ---------------- | --------------------------------------------------------------------------------- |
| `board_position`  | Tax form position (e.g. `schedule_e.expenses.utilities`). Null for skipped items. |
| `flag_type`       | `null` (no issue) or one of `conflict` / `requires_more_information` / `other`.    |
| `flag_description`| Plain-English detail of the flag. Null exactly when `flag_type` is null.           |
| `edit_log`        | Ordered list of edits — each entry is `{ "by": "agent:A-{n}"                       |
| `note`            | Additional context that isn't a flag — e.g. why an item was skipped                |


---

## Position Registry

Positions use dot-path notation: `<form>.<section>.<line>`.


| Position                           | Form line      | Description               |
| ---------------------------------- | -------------- | ------------------------- |
| `schedule_e.income.gross_rents`    | Sch E, line 3  | Gross rents received      |
| `schedule_e.expenses.advertising`  | Sch E, line 5  | Advertising               |
| `schedule_e.expenses.insurance`    | Sch E, line 9  | Insurance                 |
| `schedule_e.expenses.legal`        | Sch E, line 10 | Legal / professional fees |
| `schedule_e.expenses.repairs`      | Sch E, line 14 | Repairs                   |
| `schedule_e.expenses.supplies`     | Sch E, line 15 | Supplies                  |
| `schedule_e.expenses.taxes`        | Sch E, line 16 | Taxes                     |
| `schedule_e.expenses.utilities`    | Sch E, line 17 | Utilities                 |
| `schedule_e.expenses.depreciation` | Sch E, line 18 | Depreciation              |
| `schedule_e.expenses.other`        | Sch E, line 19 | Other expenses            |
| `schedule_c.income.gross_receipts` | Sch C, line 1  | Gross receipts            |
| `schedule_c.expenses.advertising`  | Sch C, line 8  | Advertising               |
| `schedule_c.expenses.utilities`    | Sch C, line 25 | Utilities                 |
| `form_1040.line_6a`                | 1040, line 6a  | Social Security benefits  |


The registry lives in a versioned JSON file. Every Sub-A sees the entire registry, every dispatch — no per-dispatch narrowing; if no entry fits, Sub-A flags `flag_type: "other"` rather than inventing a leaf (see [Sub-Agent A (Sub-A) Behavior](#sub-agent-a-sub-a-behavior)).

---

## Human Review

After p2b runs, a human reviews `position_map.json` via the UI. For each item they can:

- **Accept** — no change to `edit_log`
- **Override position** — update `board_position`; append `{ "by": "shannon", "at": "..." }` to `edit_log`
- **Resolve a flag** — clear `flag_type` + `flag_description`; append to `edit_log`

Confirmed human assignments carry forward to next year via prior-year pre-fill in p2a.

---

## Interface

```python
def dispatch(
    shape: dict,              # full shape.json from p2a
    board: dict,              # board.json from p2a
    position_map: list,       # position_map.json skeleton from p2a
    client_id: str,
    tax_year: int,
    entity_type: str,
    state: str | None,
) -> list[DispatchPacket]:    # orchestrator: one packet per sheet (source_tab), assigns ascending A-n

def assemble(packet: DispatchPacket) -> AgentSession:
    # Sub-A Harness: small/large branch, returns a ready-to-run Sub-A session

def run_agent(session: AgentSession) -> dict:
    # Sub-A (A-n): returns flat {source_infile_path: {position, flag_type, flag_description}} map

def apply(
    agent_output: dict,
    agent_id: str,
    board: dict,
    position_map: list,
) -> tuple[dict, list]:        # operator: resolve + write, returns updated (board, position_map)
```

---

## Build Sequence

1. **Dispatch packet schema + `agent_id` issuance** — orchestrator emits one packet per sheet (`source_tab`), assigns ascending `A-n`
2. **Sub-A Harness Assemble** — resolve scope from `position_map` by sheet, then small/large branch; for large shapes skim for relevance, then page the shape one chunk per turn with `p2b-memory.md` threaded across pages
3. **Sub-A prompt + flat-map output parsing** — no tool-call side effects
4. **Operator** — resolve `source_infile_path` → `transaction_id`, write, move columns, append `edit_log`, clash-holding for concurrent writes
5. **Step/turn cap + completion check** — mechanical, against scope coverage, not Sub-A self-report
6. **Run persistence** — packet + session transcript + completion report, permanent, keyed by `agent_id`
7. **Position registry JSON** — static file, Schedule E + C lines to start
8. **Human override write-back** — update `position_map` + client memory on human edits
9. `**lookup_tax_rule` integration** — deferred; added once the treatment-vs-fact ambiguity heuristic is defined

---

## Open Questions

Remaining unknowns (the flag/escalation encoding is now **decided** — see below):

1. **Confidence encoding** — the value object is `{ position, flag_type, flag_description }` and carries no confidence; `position_map` still has a `confidence` column from p2a. Open: does Sub-A emit a 4th field, or does confidence stay a p2a/human-derived column p2b leaves untouched?
2. **Flag/escalation encoding — DECIDED.** The map value is a uniform `{ position, flag_type, flag_description }` object; `flag_type ∈ {conflict, requires_more_information, other}` or `null`. Escalation is folded in as `flag_type: "other"` — no separate outcome. (Kept here for traceability; no longer open.)
3. **Streaming vs. single blob** — the prior tool-call-based harness streamed validated writes to the Operator as they happened, so a crash mid-session lost nothing. Unclear whether the flat-map output is still incremental (partial map per turn) or one full blob at session end.
4. **Flag terminal routing** — a `flag_type: "other"` (taxonomy gap) goes to human review for a registry update; which *queue* it lands in (registry maintainer vs auto-opened `lookup_tax_rule`/p2c ticket vs ordinary review) is the only piece still open — the encoding is settled.

---

## Non-Goals

- No value access — Sub-A never reads amounts from `4_clean.json`
- No UI — UI consumes `position_map.json` as input
- No Drake entry — that is p4
- No splitting math — if a split is needed (e.g. 80/20 personal/business), it is flagged and resolved in human review; p2b only notes that a split is required
- No `lookup_tax_rule` in this version — deferred (see [Build Sequence](#build-sequence))
- No rubric-based confidence derivation — Sub-A self-reports, Sub-A Harness does only mechanical accept/reject
- No cross-Sub-A memory mid-run — Sub-A instances don't see each other's in-flight decisions during the same run


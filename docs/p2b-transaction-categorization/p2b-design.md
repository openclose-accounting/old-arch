# Design — p2b Transaction Categorization

Companion to `[p2b-spec.md](./p2b-spec.md)`. The spec defines the roles
(Orchestrator, Sub-A Harness, Sub-Agent A, Operator), the dispatch packet, and
the output contracts. This document shows **how those parts gel into one flow**
and **how p2b's input exactly matches p2a's output** — it consumes the three
artifacts p2a emitted, category-labels them, and writes them back filled.

```
p2a  ──shape.json──────────▶  p2b  ──board.json (filled)────────▶  human review / p4
     ──position_map.json────▶       ──position_map.json (filled)──▶
     ──board.json───────────▶
   + client_id, tax_year, entity_type, state
```

**Scope (what this design does NOT cover):** no value access (Sub-A never reads
amounts — those stayed in p1's `4_clean.json`), no UI, no Drake entry (p4), no
splitting math, no `lookup_tax_rule` (p2c, deferred). p2b's single job is:
*resolve each transaction to one tax position (or a typed flag) and write it
back*. Extraction is p1; restructure + identity + init is p2a.

> **Simplified from an earlier design.** The Orchestrator no longer splits
> transactions into arbitrary scoped ranges or picks a per-dispatch
> `output_range` slice of the Position Registry. It assigns exactly one Sub-A
> per **sheet** (`source_tab`) and hands over the full registry every time. The
> Sub-A Harness derives its own transaction scope from `position_map.json` by
> filtering on `source_tab` — see [Sub-A Harness — one per Sub-A](#sub-a-harness--one-per-sub-a-owns-assemble--gatekeeping).

---

## Implementation status — this design is built

Everything below is implemented at `backend/p2b-transaction-categorization/`,
not just designed. Role → module, one file per role (mirrors p2a's plain
dataclass / pure-function style, no framework):

| Role                 | Module                            | Key entry points |
| -------------------- | ---------------------------------- | ----------------- |
| Position Registry    | `categorize/registry.py`           | `load_registry()`, `Registry.is_leaf()`, `.as_prompt_text()` |
| Orchestrator         | `categorize/orchestrator.py`       | `dispatch()` |
| Sub-A Harness        | `categorize/harness.py`             | `derive_scope()`, `assemble()`, `page_shape()`, `validate_output()`, `completion_check()`, `cap_hit()`, `force_flag_remaining()`, `build_report()`, `persist_run()` |
| Sub-Agent A          | `categorize/agent.py`               | `run_agent()` — dispatches to `ai_agent()` / `openai_agent()` / `heuristic_agent()` by `backend=` |
| Working memory       | `categorize/memory.py`             | `read_memory()`, `write_memory()`, `snapshot_memory()` |
| Operator             | `categorize/operator.py`           | `apply()`, `finalize()` |
| Orchestration spine  | `categorize/pipeline.py`           | `run()` (in-memory), `run_and_persist()` (+ disk) |
| CLI                  | `run.py`                           | `--shape/--map/--board --client --year --entity --state --backend` |

**The four spec Open Questions are resolved** (see
[Open questions carried from the spec](#open-questions-carried-from-the-spec)
for the per-question detail):

1. **Confidence** — Sub-A's value object stays the 3-field
   `{position, flag_type, flag_description}`; `position_map`'s `confidence`
   column is left untouched by p2b (null unless a human sets it).
2. **Flag/escalation encoding** — already decided pre-build, unchanged.
3. **Streaming granularity** — the Operator drains and writes **once per
   Sub-A turn** (not per-key, not once at the very end of the whole run) —
   turn-level crash safety, matching `3_transcript.json`'s per-turn `output`.
4. **Escalation terminal state** — moot; folded into `flag_type: "other"`.

**One convention added during the build, not in the original spec text:**
Sub-A's 3-field outcome object has no room for a `note` (e.g. "Computed total
— no direct tax entry" from the worked example below). Rather than the
Operator pattern-matching label suffixes like `.TOTAL` (fragile — a different
client's sheet may name a computed row anything), **the Operator treats
`position: null, flag_type: null` as a self-describing clean-skip signal**
and writes a generic `note: "Agent-determined skip — no tax position
applies"`. See `operator.py`'s `_write_record()`.

**Backends.** `agent.py` supports three, selected via `backend=`:
`ai` (real Anthropic call, `ANTHROPIC_API_KEY` from the repo-root `.env`),
`openai` (any OpenAI-compatible endpoint, stdlib `urllib` only), and
`heuristic` (deterministic, no network — implements the worked example's
label-matching patterns). **Every unit test runs against `backend="heuristic"`**,
plus an `agent_fn` override hook on `pipeline.run()` for the handful of
scenarios the heuristic can't naturally produce (e.g. a self-report-done-but-
unresolved turn) — no test ever needs an API key.

**Output location differs from the tree below.** The persistence layout
further down (`## Phase outputs on disk`) matches this doc's original
`output/<client_id>/<tax_year>/p2b/` framing, but the actual build instead
mirrors **p1's** local convention: `run_and_persist()`'s default `OUTPUT` is
`backend/p2b-transaction-categorization/tests/output/`, and each run's folder
is named `r_<client_id>` (e.g. `tests/output/r_mike-a/`) — same as p1's
`tests/output/r_<file-stem>/`. A real, committed example generated from p1's
actual `mike-a` fixture (chained through p1 → p2a → p2b) lives at
`backend/p2b-transaction-categorization/tests/output/r_mike-a/`. Swap
`output/<client_id>/<tax_year>/p2b/` for `tests/output/r_<client_id>/`
wherever it appears below.

---

## The seam p2b owns — p2a → p2b (input contract)

p2b's inputs **are** p2a's three outputs, unchanged, plus the four context
fields the caller threads through (they originated as p2a `run()` params, not from
p1). The contract p2b relies on p2a having guaranteed:


| From p2a                            | p2b uses it as                                                                 | Relied-on invariant                                                               |
| ----------------------------------- | ------------------------------------------------------------------------------ | --------------------------------------------------------------------------------- |
| `shape.json` (labels only)          | `input_range.shape` — the **whole** tree handed to every Sub-A, every dispatch | Zero values present, so Sub-A structurally *cannot* see amounts                   |
| `position_map.json` (null skeleton) | The record set the Operator resolves keys against and fills                    | One record per leaf, keyed by stable `transaction_id`, all assignment fields null |
| `board.json` (ids in `unassigned`)  | The workspace ids get moved through                                            | Only inception columns (`unassigned`/`flagged`/`skip`); ids only, never paths     |


Because p2a already assigned every `transaction_id`, p2b **never mints identity** —
it only moves and fills. The binding key across the seam is `transaction_id`; the
Sub-A-facing key is `source_infile_path` (which the Operator maps back to an id).

> **Canonical id set (shared with [p2a-design](../p2a-shape-board/p2a-design.md)).**
> This doc reuses p2a's exact worked-example ids so the two gel leaf-for-leaf —
> see the [worked example](#worked-example--mike-a-end-to-end).

---

## Roles as a data flow

The spec lists four roles; here is how a transaction actually moves through them.
The key architectural rule: **only the Operator writes** to `board.json` /
`position_map.json`. Everything else produces proposals.

```
                    full shape + full registry (every time)
Orchestrator ──dispatch packet(s)──▶ Sub-A Harness ──assembled session──▶ Sub-Agent A
   one Sub-A per sheet,                 derive scope from                  pure reasoning,
   assign A-n                           position_map, Assemble /           flat JSON map out
                                         validate / cap / completion             │
                                                │                                │
                                                │ validated {path: position}     │
                                                ▼                                │
                                          Operator ◀───────────────────────────┘
                                    resolve path→id, move column,
                                    append edit_log, hold clashes
                                          │
                                          ▼
                            board.json + position_map.json (filled)
```

### Orchestrator — dumb dispatcher (no relevance judgment)

One **Sub-Agent A** (`A-n`, ascending, never reused) per **sheet** (`source_tab`)
present in the shape — no splitting math, no scope computation. It hands each
Sub-A the **entire** shape — **no pre-filtering** — and the **entire**
[Position Registry](./p2b-spec.md#position-registry) — no per-dispatch slice.
That's the whole of its intelligence: *enumerate the sheets, assign ascending
`A-n`*. It does **not** decide what shape sections are relevant, and it does
**not** narrow the registry — both are pushed downstream (relevance into the
Sub-A Harness's Assemble, registry vocabulary onto Sub-A itself), so the
Orchestrator stays trivially correct.

### Sub-A Harness — one per Sub-A, owns *Assemble* + gatekeeping

A **per-Sub-A** wrapper (not a shared component). It:

1. **Derives scope** — the Orchestrator only names a sheet, so the Harness reads
  `position_map.json` and collects every record whose `source_tab` matches. That
   set becomes the `scope_ledger` the completion check runs against.
2. **Assembles** the session, branching on shape size:
  - **Small shape** → dump the whole shape in, one pass, full output.
  - **Large shape** → **skim, then page**: (1) hand Sub-A the whole shape *once* so
  *it* marks which top-level sections are relevant to its scope (e.g. chua-a — only
  the `TOTAL` section matters for extraction); (2) the Harness then mechanically
  **pages** the relevant shape into size-capped chunks (`part 1…N`) and feeds one
  page per turn. On **every** turn (here, and on completion-check re-prompts) the
  Harness also feeds in the agent's [working memory](#sub-agent-a--100-of-the-thinking-0-of-the-writing)
  as input and writes back the memory Sub-A returns, so the next turn starts from it.
  The Harness's job stays dumb — *skim the boundaries, truncate at the cap, carry the
  memory* — it never judges relevance or meaning or authors the memory; Sub-A judges
  relevance and carries decided patterns forward in its own memory. Context stays
  proportional to a single page, not to the sheet's leaf count. **This is Harness-level paging, not
  Orchestrator scope-splitting** — the Orchestrator still assigns exactly one Sub-A per
  sheet; the Harness just meters that sheet in.
3. **Validates** every output key resolves to an id **in this Sub-A's scope** and
  every value is a leaf in the Position Registry (the full registry — nothing
   pre-narrowed).
4. **Caps** steps/turns; on hit, force-flags whatever's unresolved rather than
  spinning.
5. **Completion-checks** against its *own* record of scope coverage — not Sub-A's
  "I'm done." If any scoped id lacks a terminal outcome, it re-prompts with
   exactly the missing ids.
6. **Persists** the full run (packet + transcript + completion report), keyed by
  `agent_id`, permanently — this is what makes `edit_log` entries traceable to a
   specific `agent:A-n`.

### Sub-Agent A — 100% of the thinking, 0% of the writing

Works top-down through its shape slice. Parent grouping is strong signal (under
`RENTAL_PROPERTY_EXPENSES`, every child is presumptively Schedule E unless a
deviation signal appears). Every transaction resolves to **one uniform outcome
object — always the same three fields**, `{ position, flag_type, flag_description }`:

- **`position`** — a Position Registry dot-path (the *full* registry, not a scoped
  slice), or `null` when Sub-A can't commit to one.
- **`flag_type`** — `null` when the position is clean, otherwise **exactly one of
  three values**:
  - **`conflict`** — more than one registry position is defensible, or two resolvers
    disagree. (This is also what the Operator's clash-holding raises when two
    concurrent Sub-As land the same id differently.) The system can't pick without a
    human.
  - **`requires_more_information`** — a missing client fact would settle it (e.g. the
    personal/business split % on Internet/TV). Goes to human review to gather it.
  - **`other`** — anything that is neither of the above. **This absorbs the old
    "escalation"**: nothing in the entire registry fits — a genuine taxonomy gap
    (→ registry update / `lookup_tax_rule`/p2c) — plus any residual reason.
- **`flag_description`** — plain-English detail; `null` exactly when `flag_type` is `null`.

There is **no separate "escalation" outcome anymore** — a taxonomy gap is just a flag
with `flag_type: "other"`. Two outcomes total: a clean position, or a typed flag. A
flag may still carry a best-guess `position` (the flagged item in the worked example
does) — the flag says "don't trust this without review," not "no idea at all."

**Working memory (`p2b-memory.md`).** Sub-A carries a running memory — a plain
markdown file under `backend/p2b-transaction-categorization/workspace/` — that is **fed
back to it as an input on every turn**. The loop is Sub-A's own: each turn it *receives*
the current memory in its prompt, *reasons*, then *returns an updated memory* (appended
or edited) alongside its output; the Harness writes that back to the file so it becomes
the **next turn's input**. The Harness only threads the file turn→turn — it never
authors it. Sub-A is writing to itself: notes-to-future-self about the patterns it has
settled *in this sheet* (e.g. `RENTAL_PROPERTY_EXPENSES.* → schedule_e.expenses.*`,
`*.TOTAL → skip`, "Internet/TV needs a client-% flag").

This is what makes multi-turn work cheap instead of N independent passes — the next turn
reuses a decided pattern rather than re-reasoning it. It applies to **any multi-turn
session**, not just paged large shapes: a completion-check re-prompt is also a turn, so
the memory the re-prompt sees already carries turn 1's conclusions. (A genuinely
single-turn run reads an empty memory and needn't write one — hence `memory_after: null`
only when Sub-A wrote nothing.)

Memory is the agent's **own** scratchpad — it is emphatically *not* `board.json` /
`position_map.json` (the Operator stays the only writer of those; memory carries no
authority, just hints). For concurrent Sub-As the file is namespaced per agent
(`workspace/A-n/p2b-memory.md`) so runs never clash, and its final state is snapshotted
into the run trace (`runs/A-n/memory.md`) on completion.

Output is **one flat JSON map**, one uniform outcome object per key, no
side-effecting tool calls:

```json
{
  "RENTAL_PROPERTY_EXPENSES.Insurance":     { "position": "schedule_e.expenses.insurance", "flag_type": null, "flag_description": null },
  "RENTAL_PROPERTY_EXPENSES.Property_Taxes": { "position": "schedule_e.expenses.taxes",     "flag_type": null, "flag_description": null }
}
```

Key = `source_infile_path` only (Operator knows tab/file/client from dispatch
context). Value = the `{ position, flag_type, flag_description }` object above —
`position` is a full-registry dot-path (not a per-dispatch slice). Batching is a
**reasoning** shortcut, not an **encoding** one: an identical value object records a
group decision, but Sub-A still emits one key per transaction — there's no
wildcard/prefix syntax in the map. So at n=1000 the output map has 1000 keys even if
950 carry the same object.

> **Scaling note — where n=1000 does and doesn't cost.** Two separate things
> scale with transaction count, and only one is a real concern:
> - **Scope is derived, never hand-listed.** `scope_transactions` / `scope_ledger`
>   are produced *mechanically* by the Harness filtering `position_map.json` on
>   `source_tab` — see [Sub-A Harness](#sub-a-harness--one-per-sub-a-owns-assemble--gatekeeping).
>   1000 ids is just a 1000-element array nobody types. And *input* context stays
>   proportional to a single page — never the raw leaf count — via the large-shape
>   [skim-then-page Assemble](#sub-a-harness--one-per-sub-a-owns-assemble--gatekeeping)
>   (Sub-A skims for relevance, the Harness pages the rest, agent memory carries
>   patterns across pages so later pages don't re-reason).
> - **Output is one key per transaction — this is the real cost.** Because the
>   flat map has no group syntax, a 1000-leaf sheet yields a 1000-key output even
>   when almost all share a value, spending `max_steps`/turns proportional to leaf
>   count rather than to the number of *distinct decisions*. If that proves too
>   verbose on a real large-shape client, the natural lever is an Operator-expanded
>   group-value convention (e.g. `"RENTAL_PROPERTY_EXPENSES.*": "…"` with per-child
>   overrides for deviations) — cheap to add since the Operator already resolves
>   path→id. Deferred until a real large sheet forces the decision; not adopted here.

### Operator — the only writer, deterministic queue consumer

Drains validated outputs from every concurrent Sub-A. Per entry:

1. Match `source_infile_path` → resolve `transaction_id` via `position_map`.
2. Write `board_position`, move the id between board columns (creating tax-form
  columns as needed — p2a only laid down inception columns).
3. Append `{ "by": "agent:A-n", "at": … }` to `edit_log`, stamp `updated_at`.
4. On a **clash** (same id already resolved by another concurrent Sub-A), hold it
  for a conflict check — never overwrite or crash. Merge-conflict resolution is
   the Operator's job, not Sub-A's.

---

## How the seam closes — p2b → downstream (output contract)

p2b writes the **same two artifacts back, filled**. It does not invent a new
schema; it populates the nulls p2a left.

- `**board.json`** — ids moved out of `unassigned` into tax-form / `flagged` /
`skip` columns; `status: "agent_complete"`.
- `**position_map.json**` — every record's `board_position`, `flag_type`,
`flag_description`, `confidence`, `note`, `edit_log` filled. This is what human
review and p4 (Drake) consume.

**edit_log attribution refines p2a's contract.** p2a wrote `edit_log: []` and
described `by` as `"agent" | human`. p2b makes the agent form specific:
`"agent:A-3"` — traceable to the persisted run of that exact Sub-A. Human review
later appends `{ "by": "shannon", … }`.

---

## Worked example — mike-a, end to end

Reusing p2a's canonical id set (the seam gels leaf-for-leaf):


| transaction_id | source_infile_path                         | Sub-A outcome                              | Operator lands it in  |
| -------------- | ------------------------------------------ | ------------------------------------------ | --------------------- |
| `a1b2c3d4`     | `INCOME.RENTAL_INCOME`                     | `schedule_e.income.gross_rents`            | `schedule_e_income`   |
| `b2c3d4e5`     | `INCOME.REAL_ESTATE_1099`                  | `schedule_e.income.gross_rents`            | `schedule_e_income`   |
| `c3d4e5f6`     | `INCOME.SOCIAL_SECURITY`                   | `form_1040.line_6a`                        | `form_1040_other`     |
| `d4e5f6g7`     | `INCOME.TOTAL`                             | *skip* (computed total, no tax entry)      | `skip`                |
| `e5f6g7h8`     | `RENTAL_PROPERTY_EXPENSES.Internet_and_TV` | **flag** · `requires_more_information` (personal/business split unknown) | `flagged`             |
| `f6g7h8i9`     | `RENTAL_PROPERTY_EXPENSES.Insurance`       | `schedule_e.expenses.insurance`            | `schedule_e_expenses` |
| `g7h8i9j0`     | `RENTAL_PROPERTY_EXPENSES.Property_Taxes`  | `schedule_e.expenses.taxes`                | `schedule_e_expenses` |


Filled `board.json` (ids only — the ids-vs-paths reconciliation lives in
[p2a-design](../p2a-shape-board/p2a-design.md#identity-the-load-bearing-decision);
stored values are always ids, a path view is a `position_map` lookup):

```json
{
  "source_file_name": "mike-a.xlsx", "client_id": "mike-a", "tax_year": 2024,
  "status": "agent_complete",
  "columns": {
    "unassigned": [],
    "schedule_e_income":  ["a1b2c3d4","b2c3d4e5"],
    "form_1040_other":    ["c3d4e5f6"],
    "schedule_e_expenses":["f6g7h8i9","g7h8i9j0"],
    "flagged":            ["e5f6g7h8"],
    "skip":               ["d4e5f6g7"]
  },
  "generated_at": "2026-06-30T10:05:00Z"
}
```

Filled `position_map.json` (one record shown — the flagged one):

```json
{
  "transaction_id": "e5f6g7h8",
  "client_id": "mike-a", "source_file_name": "mike-a.xlsx",
  "source_tab": "Expenses",
  "source_infile_path": "RENTAL_PROPERTY_EXPENSES.Internet_and_TV",
  "board_position": "schedule_e.expenses.utilities",
  "flag_type": "requires_more_information",
  "flag_description": "Personal/business split unknown — confirm % with client",
  "edit_log": [{ "by": "agent:A-2", "at": "2026-06-30T10:05:00Z" }],
  "confidence": 0.55, "note": null,
  "created_at": "2026-06-30T10:00:00Z", "updated_at": "2026-06-30T10:05:00Z"
}
```

Every id p2a placed in `unassigned` now has a terminal home; every null field p2a
left is now written or intentionally null (`board_position: null` for skips).
Nothing p2a produced had to be re-derived — p2b only moved and filled.

---

## Phase outputs on disk (persistence layout)

The spec requires every run — dispatch packet, full session transcript,
completion report — persisted **permanently, keyed by `agent_id`** (that's what
makes `edit_log` attribution traceable). Like p1's numbered phase outputs, p2b
writes an ordered set of artifacts, and the **Operator's two files are last**.
As built, the folder is `tests/output/r_<client_id>/` (p1's own convention —
see [Implementation status](#implementation-status--this-design-is-built));
`A-1`/`A-2` below are p2b's two Sub-Agent A instances for mike-a, one per sheet
(`A-1` = `Income`, `A-2` = `Expenses` — see the Orchestrator trace further
down, ["① Orchestrator"](#full-role-output-trace-mike-a)):

```
tests/output/r_mike-a/
  1_dispatch.json              ← Orchestrator's one output for the whole run: every
                                  DispatchPacket issued (sub_agent_id, sheet, shape,
                                  notes) — the record of who was assigned what.
  runs/A-1/2_session.json      ← Sub-A Harness's Assemble output for A-1 (Income):
                                  the ready-to-run session — assembled_context, mode
                                  (small/large), caps, and the scope_ledger the
                                  completion check runs against.
  runs/A-1/3_transcript.json   ← Sub-Agent A's (A-1's) own turn-by-turn output: an
                                  append-only array, one entry per turn — input_ids,
                                  reprompt_reason (null unless the Harness had to
                                  re-prompt), the raw categorization output, and
                                  memory_after (null unless A-1 wrote memory that turn).
  runs/A-1/4_report.json       ← Sub-A Harness's completion report for A-1, derived
                                  mechanically from scope coverage (never from A-1's
                                  self-report of "done").
  runs/A-1/memory.md           ← Sub-Agent A's (A-1's) working-memory snapshot — only
                                  written if A-1 ever wrote to workspace/A-1/p2b-memory.md
                                  (i.e. any turn resolved a flag/exception worth a note
                                  to its future self); absent for an all-clean single turn.
  runs/A-2/2_session.json      ← same as above, for A-2 (Expenses).
  runs/A-2/3_transcript.json
  runs/A-2/4_report.json
  runs/A-2/memory.md
  5_board.json                 ← Operator's filled board (FINAL) — every transaction_id
                                  moved out of unassigned into its tax-form/flagged/skip
                                  column; status: "agent_complete".
  5_position_map.json          ← Operator's filled position_map (FINAL) — every record's
                                  board_position/flag_type/flag_description/note/edit_log
                                  written; what human review and p4 (Drake) consume next.
```

The **live** memory each agent reads/writes every turn lives under
`backend/p2b-transaction-categorization/workspace/A-n/p2b-memory.md`; `runs/A-n/memory.md`
above is its immutable end-of-run snapshot, kept for the trace.

| #   | Written by    | Artifact                                          | One per     | What it captures |
| --- | ------------- | -------------------------------------------------- | ----------- | ----------------- |
| 1   | Orchestrator  | `1_dispatch.json`                                  | run         | Every packet issued this run — who (`agent_id`) got which sheet, with what notes/instructions. |
| 2   | Sub-A Harness | `2_session.json`                                   | Sub-A       | That agent's assembled session — Assemble's output (mode, context, caps, scope). |
| 3   | Sub-Agent A   | `3_transcript.json` — turns, append-only, each with `memory_after` | Sub-A | That agent's own turn-by-turn log — what it was asked, what it returned, and why a re-prompt happened (if it did). |
| —   | Sub-Agent A   | `memory.md` — end-of-run memory snapshot (multi-turn runs) | Sub-A | That agent's working-memory scratchpad at run end — settled patterns it carried across turns. |
| 4   | Sub-A Harness | `4_report.json`                                    | Sub-A       | The Harness's own mechanical completion report — coverage-derived, not self-reported. |
| 5   | Operator      | `5_board.json` + `5_position_map.json`             | run (final) | The only two files anything downstream (human review, p4) actually reads. |

The full trace below walks these artifacts for mike-a, in order.

---

## Full role-output trace (mike-a)

One run, two Sub-As — one per sheet: **A-1** = `Income` sheet (single clean
turn), **A-2** = `Expenses` sheet (**two turns** — demonstrates the completion
check re-prompting a Sub-A that left an id unresolved). Every role's output is
shown; the Operator's is last.

### ① Orchestrator → `1_dispatch.json`

Enumerates the two sheets, assigns `A-1`/`A-2`, hands each the **whole** shape
(elided below — it's identical to p2a's `shape.json` every time) and the
**entire** Position Registry — no per-dispatch narrowing of either:

```json
{
  "run_id": "mike-a-2024-r1",
  "packets": [
    {
      "sub_agent_id": "A-1",
      "client_background": { "client_id": "mike-a", "entity_type": "individual",
                             "tax_year": 2024, "state": "ID", "country": "United States" },
      "input_range": {
        "shape": "… full shape.json tree …",
        "sheet": "Income"
      },
      "orchestrator_instructions": ["Computed TOTAL rows carry no tax entry — skip."],
      "client_notes": [],
      "user_notes": ["Flag anything under 85% confidence this season."]
    },
    {
      "sub_agent_id": "A-2",
      "client_background": { "client_id": "mike-a", "entity_type": "individual",
                             "tax_year": 2024, "state": "ID", "country": "United States" },
      "input_range": {
        "shape": "… full shape.json tree …",
        "sheet": "Expenses"
      },
      "orchestrator_instructions": ["RENTAL_PROPERTY_EXPENSES → presumptively Schedule E."],
      "client_notes": [
        { "note_id": "n-042", "applies_to": "e5f6g7h8",
          "info": "Internet/TV — business vs personal % not confirmed.",
          "source": "intake", "created_at": "2024-11-02" }
      ],
      "user_notes": ["Flag anything under 85% confidence this season."]
    }
  ]
}
```

### ② Sub-A Harness (A-2) → `runs/A-2/2_session.json` (Assemble output)

First the Harness derives scope: it filters `position_map.json` for every record
with `source_tab: "Expenses"`, giving it the three ids below — the Orchestrator
only said `"sheet": "Expenses"`. Then it measures the shape. mike-a is **small**,
so it takes the one-pass branch: whole shape in, ready to run, with the full
Position Registry as vocabulary. (For a large shape it would instead emit a
**skim-then-page** session — a section-skim prompt first, then the relevant shape
paged into size-capped chunks fed one per turn with `p2b-memory.md` threaded
between them; noted here, not exercised by mike-a.)

```json
{
  "sub_agent_id": "A-2",
  "assemble_mode": "small_shape_single_pass",
  "assembled_context": {
    "shape": "… full shape.json tree …",
    "scope_transactions": ["e5f6g7h8", "f6g7h8i9", "g7h8i9j0"],
    "client_notes": [{ "note_id": "n-042", "applies_to": "e5f6g7h8", "info": "Internet/TV — business vs personal % not confirmed." }],
    "user_notes": ["Flag anything under 85% confidence this season."]
  },
  "caps": { "max_turns": 6, "max_steps": 40 },
  "scope_ledger": { "e5f6g7h8": "pending", "f6g7h8i9": "pending", "g7h8i9j0": "pending" }
}
```

`scope_transactions` / `scope_ledger` here are the Harness's own derivation — not
something the Orchestrator handed down — and the Sub-A implicitly has the
entire Position Registry to choose a position from.

### ③ Sub-Agent A-2 → `runs/A-2/3_transcript.json` (all turns, append-only)

`3_transcript.json` is **one JSON array, one entry per turn** — turn 2 is
appended, never overwrites turn 1. Each entry records not just the Sub-A's raw
output but *why that turn happened*: which ids it was asked to resolve and, for
any turn after the first, the Harness's completion-check result that triggered
the re-prompt. This is the "in-between" record — without it, `4_report.json`
tells you A-2 took 2 turns, but not what happened in between.

**Memory is logged per turn, not just at the end.** Every entry carries
`memory_after` — the full text of `p2b-memory.md` as it stood *after* that turn, i.e.
exactly what the **next** turn receives as input — so the trace shows the memory
**growing turn by turn**, not just its final state. You can read the transcript
top-to-bottom and watch which pattern got learned on which turn (whether the turns are
pages of a large shape or a completion-check re-prompt). `runs/A-n/memory.md` is the
same content's end-of-run snapshot for convenience; the per-turn history lives in the
transcript. `memory_after` is `null` only when Sub-A wrote nothing that turn.

**Turn 1** — A-2 is given all three scoped ids. It resolves the two clean
expenses but omits `e5f6g7h8` (the client note flags an unconfirmed split;
Sub-A leaves it rather than guessing).

Note A-2 is itself a **multi-turn** session (a re-prompt), so the memory loop is
live even though the shape is small: turn 1 records in `memory_after` that
`Internet_and_TV` is still pending and *why*, and turn 2 receives that same text as
input before acting on it.

**Turn 2** — the Harness's completion check finds `e5f6g7h8` still `pending`
against `scope_ledger`; it does **not** trust "I'm done" and re-prompts A-2 with
exactly that missing id. Reading its own turn-1 memory (which already flagged the
split as unconfirmed), A-2 declines to guess a clean position and emits a
`requires_more_information` flag instead — the `{ position, flag_type,
flag_description }` object decided in [Sub-Agent A](#sub-agent-a--100-of-the-thinking-0-of-the-writing).

The full file:

```json
[
  {
    "turn": 1,
    "input_ids": ["e5f6g7h8", "f6g7h8i9", "g7h8i9j0"],
    "reprompt_reason": null,
    "memory_after": "## Expenses — RENTAL_PROPERTY_EXPENSES\n- children default → schedule_e.expenses.* (Insurance, Property_Taxes confirmed)\n- Internet_and_TV: PENDING — personal/business split unconfirmed → likely requires_more_information, do not assign clean",
    "output": {
      "RENTAL_PROPERTY_EXPENSES.Insurance":     { "position": "schedule_e.expenses.insurance", "flag_type": null, "flag_description": null },
      "RENTAL_PROPERTY_EXPENSES.Property_Taxes": { "position": "schedule_e.expenses.taxes",     "flag_type": null, "flag_description": null }
    }
  },
  {
    "turn": 2,
    "input_ids": ["e5f6g7h8"],
    "reprompt_reason": "completion check: e5f6g7h8 still pending after turn 1",
    "memory_after": "## Expenses — RENTAL_PROPERTY_EXPENSES\n- children default → schedule_e.expenses.* (Insurance, Property_Taxes confirmed)\n- Internet_and_TV: RESOLVED → flag requires_more_information (split unconfirmed), best-guess position schedule_e.expenses.utilities",
    "output": {
      "RENTAL_PROPERTY_EXPENSES.Internet_and_TV": {
        "position": "schedule_e.expenses.utilities",
        "flag_type": "requires_more_information",
        "flag_description": "Personal/business split unknown — confirm % with client"
      }
    }
  }
]
```

A-1's transcript is analogous but a single one-entry array (`turn: 1`,
`reprompt_reason: null`) — all four Income items resolve cleanly in one pass
(`INCOME.TOTAL` → skip per the orchestrator instruction).

> **Taxonomy-gap shape (not hit here).** Had nothing in the *entire* Position
> Registry fit, A-2 would emit `{ "…path…": { "position": null, "flag_type": "other", "flag_description": "no expenses leaf covers HOA capital assessment" } }`
> as that turn's `output`. There's no separate "escalation" outcome — a registry gap
> is just a flag with `flag_type: "other"`; it goes to human review for a registry
> update, not back to the Orchestrator (there's no broader slice to hand over).

### ④ Sub-A Harness (A-2) → `runs/A-2/4_report.json` (completion report)

Derived **mechanically from scope coverage**, not from Sub-A's self-report:

```json
{
  "agent_id": "A-2",
  "status": "complete",
  "assigned": 3,
  "turns": 2,
  "flagged": [{ "id": "e5f6g7h8", "flag_type": "requires_more_information" }],
  "positions_used": ["schedule_e.expenses.insurance", "schedule_e.expenses.taxes"],
  "unresolved": []
}
```

`flagged` carries each id's `flag_type` (there's no separate `escalations` list — a
former escalation is a `flag_type: "other"` entry here). A-1's report:
`{ "agent_id": "A-1", "status": "complete", "assigned": 4, "turns": 1, "flagged": [], "positions_used": ["schedule_e.income.gross_rents", "form_1040.line_6a"], "unresolved": [] }`.

### ⑤ Operator → `5_board.json` + `5_position_map.json` (FINAL)

The Operator drains both Sub-As' validated outputs, resolves each
`source_infile_path` → `transaction_id`, moves ids between columns (creating the
tax-form columns), and appends `edit_log`. This is the **last** output of p2b.

`5_board.json`:

```json
{
  "source_file_name": "mike-a.xlsx", "client_id": "mike-a", "tax_year": 2024,
  "status": "agent_complete",
  "columns": {
    "unassigned": [],
    "schedule_e_income":  ["a1b2c3d4","b2c3d4e5"],
    "form_1040_other":    ["c3d4e5f6"],
    "schedule_e_expenses":["f6g7h8i9","g7h8i9j0"],
    "flagged":            ["e5f6g7h8"],
    "skip":               ["d4e5f6g7"]
  },
  "generated_at": "2026-06-30T10:05:00Z"
}
```

`5_position_map.json` (all seven records filled; three shown — a clean income, the
flagged expense, and the skipped total):

```json
[
  {
    "transaction_id": "a1b2c3d4", "client_id": "mike-a", "source_file_name": "mike-a.xlsx",
    "source_tab": "Income", "source_infile_path": "INCOME.RENTAL_INCOME",
    "board_position": "schedule_e.income.gross_rents",
    "flag_type": null, "flag_description": null, "confidence": 0.97, "note": null,
    "edit_log": [{ "by": "agent:A-1", "at": "2026-06-30T10:05:00Z" }],
    "created_at": "2026-06-30T10:00:00Z", "updated_at": "2026-06-30T10:05:00Z"
  },
  {
    "transaction_id": "e5f6g7h8", "client_id": "mike-a", "source_file_name": "mike-a.xlsx",
    "source_tab": "Expenses", "source_infile_path": "RENTAL_PROPERTY_EXPENSES.Internet_and_TV",
    "board_position": "schedule_e.expenses.utilities",
    "flag_type": "requires_more_information",
    "flag_description": "Personal/business split unknown — confirm % with client",
    "confidence": 0.55, "note": null,
    "edit_log": [{ "by": "agent:A-2", "at": "2026-06-30T10:05:00Z" }],
    "created_at": "2026-06-30T10:00:00Z", "updated_at": "2026-06-30T10:05:00Z"
  },
  {
    "transaction_id": "d4e5f6g7", "client_id": "mike-a", "source_file_name": "mike-a.xlsx",
    "source_tab": "Income", "source_infile_path": "INCOME.TOTAL",
    "board_position": null,
    "flag_type": null, "flag_description": null, "confidence": 1.0, "note": "Computed total — no direct tax entry",
    "edit_log": [{ "by": "agent:A-1", "at": "2026-06-30T10:05:00Z" }],
    "created_at": "2026-06-30T10:00:00Z", "updated_at": "2026-06-30T10:05:00Z"
  }
]
```

This pair is what human review and p4 consume — the end of the p1 → p2a → p2b
chain.

---

## What p2b deliberately does not do (scope fence)

- **Read values** — Sub-A works from `shape.json` (label-only); amounts never
enter. A split (80/20 personal/business) is *flagged*, never *computed* — the
math is human review's, downstream.
- **Mint identity** — `transaction_id`s come from p2a; p2b only resolves against
them.
- **Invent taxonomy** — no entry in the (full) Position Registry fits →
**flag `flag_type: "other"`**, never add a new registry leaf outright.
- **Cite regulation** — `lookup_tax_rule` (p2c) is deferred until the
treatment-vs-fact ambiguity heuristic exists.
- **Present / enter** — the UI consumes `position_map.json`; Drake entry is p4.

---

## Open questions carried from the spec

All four are now resolved (see
[Implementation status](#implementation-status--this-design-is-built));
#5 (memory scope & lifetime) remains genuinely open. Kept here for
traceability against [spec Open Questions](./p2b-spec.md#open-questions):

1. **Confidence encoding — RESOLVED: left untouched.** `position_map` keeps
  its `confidence` slot from p2a; the Sub-A value object stays the 3-field
   `{ position, flag_type, flag_description }` and never carries confidence.
   p2b does not write this column — it stays null unless a human sets it in
   review. No rubric-based derivation was added (matches the spec's
   Non-Goals). Implemented as-is in `operator.py` (never touches `confidence`).
2. **Flag/escalation encoding — DECIDED.** The map value is a uniform object
  `{ position, flag_type, flag_description }`; `flag_type ∈ {conflict,
   requires_more_information, other}` or `null`. Escalation is no longer a distinct
   outcome — a taxonomy gap is `flag_type: "other"`. See
   [Sub-Agent A](#sub-agent-a--100-of-the-thinking-0-of-the-writing).
3. **Streaming vs. single blob — RESOLVED: per-turn, not per-key or
  end-of-run.** The Operator drains and applies **once per Sub-A turn** — a
   turn's whole output map is validated and written together, then the next
   turn starts. This gives turn-level crash safety (matches
   `3_transcript.json`'s one-entry-per-turn shape) without building real
   token/key-level streaming machinery. Implemented in `pipeline.py`'s
   `_run_one_agent()` loop: `operator.apply()` is called once per iteration
   of the `while True:`, right after that turn's `validate_output()`.
4. **Escalation terminal state — folded in.** Escalation is gone as a separate
  outcome (now `flag_type: "other"`); a taxonomy-gap flag routes to human review for
   a registry update (or `lookup_tax_rule`/p2c). The only residual question is *which*
   review queue, not how it's encoded.
5. **Memory scope & lifetime — still open.** `p2b-memory.md` is per-Sub-A
  (per sheet) and discarded after the run's snapshot (as built:
   `workspace/A-n/p2b-memory.md`, snapshotted to `runs/A-n/memory.md`). Open:
   should learned patterns ever outlive a single Sub-A — shared across sheets
   of the same client, or seeded from a prior client's run as a starting
   heuristic — or does cross-run reuse belong to the Position Registry /
   orchestrator instructions instead, keeping memory strictly a within-run
   scratchpad? (Defaulting to within-run only until there's a reason not to
   — nothing in the current build reads memory across agents or runs.)

---

## Edge cases (test fixtures)

- [ ] Whole-group batch (all `RENTAL_PROPERTY_EXPENSES` children → Schedule E) via shared value
- [ ] Every clean assignment still emits the full uniform object `{ position, flag_type: null, flag_description: null }`
- [ ] One child deviates from its parent group (personal-use signal) → flag `requires_more_information`, siblings still batch
- [ ] Position not in the Position Registry at all → flag `flag_type: "other"` (taxonomy gap) to human review — no separate escalation outcome, not back to Orchestrator
- [ ] Two concurrent Sub-As resolve the same id → Operator holds and raises `flag_type: "conflict"`
- [ ] Sub-A self-reports "done" but leaves a scoped id unresolved → Harness re-prompts missing ids
- [ ] Step/turn cap hit mid-run → remaining ids force-flagged, not spun
- [ ] Large shape → skim-then-page Assemble (skim relevant sections, then page the rest one chunk per turn)
- [ ] Pattern settled on one turn (`RENTAL_PROPERTY_EXPENSES.* → schedule_e`) fed back via `p2b-memory.md` and reused on a later turn (page N or a re-prompt), not re-reasoned
- [ ] Concurrent Sub-As keep separate `workspace/A-n/p2b-memory.md` — no cross-run clobber
- [ ] Computed total (`INCOME.TOTAL`) → `skip` column, `board_position: null`
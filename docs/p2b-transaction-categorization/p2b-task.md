# Task — p2b Transaction Categorization

Implementation tracker for the p2b backend. p2b takes p2a's three artifacts,
dispatches categorization across one-or-many **Sub-Agent A** (`A-n`) instances
each wrapped by its own harness, and has a single **Operator** write the results
back. Work happens at the category level — **no Sub-A ever sees an amount**.

Design references: [`p2b-spec.md`](./p2b-spec.md), [`p2b-design.md`](./p2b-design.md).
Upstream contract: [`p2a`](../p2a-shape-board/p2a-design.md). p2b **consumes p2a's
output unchanged** and mints no identity of its own.

> **Simplified from an earlier design.** No `input_range.transactions` list, no
> per-dispatch `output_range`. The Orchestrator assigns exactly one Sub-A per
> **sheet** (`source_tab`) and hands over the full Position Registry every time;
> the Sub-A Harness derives its own transaction scope from `position_map.json`
> (filter by `source_tab`).

## Layout

```
backend/p2b-transaction-categorization/
  run.py                       # CLI entry: shape + position_map + board + context → filled artifacts
  categorize/
    models.py                  # DispatchPacket, AgentSession, CompletionReport (shared contract)
    orchestrator.py            # enumerate sheets, assign A-n
    harness.py                 # Assemble (small/large), validate, cap, completion check, persist
    agent.py                   # Sub-Agent A prompt + flat-map output parsing
    operator.py                # resolve path→id, move columns, edit_log, clash-holding
    registry.py                # Position Registry (versioned JSON)
    memory.py                  # read/append p2b-memory.md, per-agent namespacing, end-of-run snapshot
    pipeline.py                # dispatch → run agents → operator → persist
  workspace/
    A-n/p2b-memory.md          # live per-Sub-A working memory, input+output every turn (any multi-turn run); snapshotted to runs/A-n/memory.md
  tests/
```

## How to run locally (target)

```bash
cd backend/p2b-transaction-categorization
python run.py --shape <shape.json> --map <position_map.json> --board <board.json> \
              --client mike-a --year 2024 --entity individual --state ID
```

---

## 0 — Decide the open questions first  ⬜ blocking

Some conventions still gate `agent.py` / `operator.py` (spec
[Open Questions](./p2b-spec.md#open-questions)):

- [x] **Flag/escalation encoding — DECIDED.** Map value is a uniform object
      `{ position, flag_type, flag_description }`. `flag_type` is `null` or exactly one
      of `conflict` / `requires_more_information` / `other`; escalation is folded in as
      `flag_type: "other"` (no separate outcome). `flag_description` is null exactly when
      `flag_type` is null. Mirrored into p2a's `position_map` skeleton (`flag` field
      split into `flag_type` + `flag_description`).
- [ ] **Confidence encoding** — value object carries no confidence; `position_map` keeps
      a `confidence` column from p2a. Decide: Sub-A emits a 4th field, or confidence stays
      a p2a/human column p2b leaves untouched
- [ ] **Streaming vs. single blob** — incremental per-turn map (crash-safe) vs one
      blob at session end
- [ ] **Escalation retry bound** — terminal state if a broader slice still doesn't fit

## 1 — Orchestrator: dispatch + `agent_id` issuance  ⬜ not built

- [ ] `DispatchPacket` schema (spec Dispatch Packet)
- [ ] Enumerate the sheets (`source_tab`) present in the shape; **one Sub-A per sheet**
- [ ] Assign `agent_id` `A-{n}`, ascending per client, **never reused**
- [ ] Hand each Sub-A the **entire** shape every time — **no relevance pre-filtering**
- [ ] Hand each Sub-A the **entire** Position Registry every time — **no per-dispatch narrowing**
- [ ] Attach `client_notes` (by `applies_to`) + `user_notes`
- [ ] Emit `1_dispatch.json`

## 2 — Sub-A Harness: Assemble + gatekeeping  ⬜ not built

One harness instance **per dispatched Sub-A** (not shared).

- [ ] **Derive scope** — filter `position_map.json` for every record whose
      `source_tab` matches the dispatch's assigned sheet; this becomes the
      `scope_ledger` (the Orchestrator does not enumerate ids)
- [ ] **Assemble — small shape**: whole shape in, one pass
- [ ] **Assemble — large shape (skim, then page)**:
      - [ ] Hand Sub-A the whole shape once so *it* marks the relevant top-level
            sections (Harness makes no relevance judgment)
      - [ ] **Page** the relevant shape into size-capped chunks (`part 1…N`); feed
            one page per turn — mechanical truncation at boundaries, not scope-splitting
- [ ] **Thread working memory every turn** — on each turn (each page *and* every
      completion-check re-prompt) inject `p2b-memory.md` as input, then write back the
      updated memory Sub-A returns so it becomes the next turn's input; the Harness
      only carries it, never authors it. Single-turn runs never need it.
- [ ] **Validate** every output key resolves to an id **in this Sub-A's scope** and
      every value is a leaf in the (full) Position Registry
- [ ] **Step/turn cap** — on hit, force-flag whatever's unresolved (no spin)
- [ ] **Completion check** against the harness's **own** scope-coverage ledger, not
      Sub-A's self-report; re-prompt with exactly the missing ids
- [ ] **Persist** run: `2_session.json` + `3_transcript.json` + `4_report.json`
      (+ `memory.md` snapshot when memory was written — any multi-turn run), keyed by `agent_id`, permanent, no overwrites
- [ ] `3_transcript.json` is an **append-only array, one entry per turn** — each
      entry records `input_ids`, `reprompt_reason` (null on turn 1, the
      completion-check gap on later turns), the Sub-A's raw `output`, and
      `memory_after` (the `p2b-memory.md` text after that turn = the next turn's input,
      `null` only when Sub-A wrote nothing) — so the memory's turn-by-turn growth is
      visible in the log, not just the final snapshot
- [ ] **Completion report** derived mechanically from coverage

## 3 — Sub-Agent A: reasoning + flat-map output  ⬜ not built

100% of the thinking, 0% of the writing. **No side-effecting tool calls.**

- [ ] Prompt: top-down over the given shape slice; parent grouping = strong signal
- [ ] Resolve each scoped transaction to a uniform `{ position, flag_type,
      flag_description }` object: **position** (from the full Position Registry, or
      null) plus **`flag_type`** ∈ `null` / `conflict` / `requires_more_information` /
      `other`. `other` = nothing in the registry fits (taxonomy gap → human review /
      registry update, not back to Orchestrator); no separate escalation outcome
- [ ] Output = one flat JSON map, key = `source_infile_path` only, value = the
      `{ position, flag_type, flag_description }` object; implicit batching via identical
      value object (reasoning shortcut, not encoding — still one key per transaction)
- [ ] Parse + shape-validate output (per the §0 encoding decision)
- [ ] **Never read a value** — works from label-only `shape.json`
- [ ] **Working memory (every turn)**: receive `p2b-memory.md` as input each turn,
      return an updated memory (append/edit newly-settled patterns —
      `RENTAL_PROPERTY_EXPENSES.* → …`, `*.TOTAL → skip`) for the next turn to read, so
      any later turn (page or re-prompt) reuses decisions instead of re-reasoning
- [ ] Memory is a **hint scratchpad only** — carries no write authority; never stands
      in for `board.json`/`position_map.json` (Operator remains sole writer)

## 4 — Operator: the only writer  ⬜ not built

Deterministic queue consumer, drains every concurrent Sub-A.

- [ ] Resolve `source_infile_path` key → `transaction_id` via `position_map`
- [ ] Write `board_position`; move id between board columns
- [ ] **Create tax-form columns on demand** (p2a laid down only inception columns)
- [ ] Append `{ "by": "agent:A-n", "at": … }` to `edit_log`; stamp `updated_at`
- [ ] Write `flag_type` + `flag_description` from the Sub-A value object (not the old single `flag`)
- [ ] **Clash-holding** — same id resolved by another concurrent Sub-A → hold and
      raise `flag_type: "conflict"`, never overwrite/crash
- [ ] Emit **final** `5_board.json` (`status: "agent_complete"`) + `5_position_map.json`

## 5 — Position Registry  ⬜ not built

- [ ] Versioned JSON file (`registry.py`) — Schedule E + Schedule C lines to start
      (plus `form_1040.line_6a`)
- [ ] Every Sub-A gets the whole registry, every dispatch — no per-dispatch slicing
- [ ] No leaf invention — Sub-A flags `flag_type: "other"` when nothing fits

## 6 — Human override write-back  ⬜ not built

- [ ] Accept / override position / resolve flag (clear `flag_type` + `flag_description`) from review UI
- [ ] Append `{ "by": "<human>", … }` to `edit_log` on override/resolve (accept = no change)

## 7 — `lookup_tax_rule` (p2c) integration  ⬜ deferred

- [ ] **Deferred** — add once the treatment-vs-fact ambiguity heuristic is defined
      (when a citation would change the answer vs. when only a client fact would)

## Tests  ⬜ not built

- [ ] Whole-group batch (all `RENTAL_PROPERTY_EXPENSES` children) via identical value object
- [ ] Clean assignment still emits full `{ position, flag_type: null, flag_description: null }`
- [ ] One child deviates from parent group → flag `requires_more_information`, siblings still batch
- [ ] Position not in the (full) Position Registry at all → flag `flag_type: "other"`
      (taxonomy gap) to human review, not a separate escalation, not back to Orchestrator
- [ ] Two concurrent Sub-As resolve same id → Operator holds, raises `flag_type: "conflict"`
- [ ] Sub-A self-reports done but leaves a scoped id unresolved → harness re-prompts
- [ ] Step/turn cap hit → remaining ids force-flagged
- [ ] Large shape → skim-then-page Assemble (skim relevant sections, then page the rest)
- [ ] Pattern settled on one turn fed back via `p2b-memory.md`, reused on a later turn (page or re-prompt; assert not re-reasoned)
- [ ] Concurrent Sub-As keep separate `workspace/A-n/p2b-memory.md` — no clobber
- [ ] `memory.md` snapshot lands in `runs/A-n/` on completion (any multi-turn run)
- [ ] Memory fed as input on a re-prompt turn (small shape, 2 turns) → turn 2 reads turn 1's `memory_after`
- [ ] Each `3_transcript.json` turn carries `memory_after` — memory growth readable turn-by-turn in the log
- [ ] Computed total (`INCOME.TOTAL`) → `skip`, `board_position: null`
- [ ] **No amount ever enters a Sub-A session** (assert across fixtures)

---

## Suggested order

1. **§0 encoding decisions** — unblocks the agent/operator contract
2. Position Registry (§5) + `DispatchPacket` model — the vocabulary and the contract
3. Orchestrator (§1) — enumerate sheets + assign `A-n`
4. Sub-A Harness Assemble small-shape path (§2) + agent prompt/parse (§3) — the happy path end to end
5. Operator (§4) — resolve + write + column creation; **clash-holding last**
6. Completion check + step/turn cap + run persistence (§2 remainder)
7. Large-shape skim-then-page Assemble + agent working memory (`memory.py`) (§2/§3)
8. Human override write-back (§6)
9. `lookup_tax_rule` (§7) — deferred

## Scope fence (do NOT build here)

- No value access — Sub-A never reads amounts (`4_clean.json` stays behind)
- No identity minting — `transaction_id`s come from p2a
- No taxonomy invention — flag `flag_type: "other"` instead of adding a registry leaf
- No splitting math — a split is flagged, resolved in human review
- No UI, no Drake entry (p4), no `lookup_tax_rule` (p2c) this version

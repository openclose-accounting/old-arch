# Task — p2b Transaction Categorization

Implementation tracker for the p2b backend. p2b takes p2a's three artifacts,
dispatches categorization across one-or-many **Sub-Agent A** (`A-n`) instances
each wrapped by its own harness, and has a single **Operator** write the results
back. Work happens at the category level — **no Sub-A ever sees an amount**.

Design references: [`p2b-spec.md`](./p2b-spec.md), [`p2b-design.md`](./p2b-design.md).
Upstream contract: [`p2a`](../p2a-shape-board/p2a-design.md). p2b **consumes p2a's
output unchanged** and mints no identity of its own.

## Layout

```
backend/p2b-transaction-categorization/
  run.py                       # CLI entry: shape + position_map + board + context → filled artifacts
  categorize/
    models.py                  # DispatchPacket, AgentSession, CompletionReport (shared contract)
    orchestrator.py            # split scope, assign A-n, pick output_range
    harness.py                 # Assemble (small/large), validate, cap, completion check, persist
    agent.py                   # Sub-Agent A prompt + flat-map output parsing
    operator.py                # resolve path→id, move columns, edit_log, clash-holding
    registry.py                # Position Registry (versioned JSON)
    pipeline.py                # dispatch → run agents → operator → persist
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

The flat-map output shape can't encode confidence / flag / escalation as written.
**Pick conventions before building `agent.py` / `operator.py`** (spec
[Open Questions](./p2b-spec.md#open-questions); design uses a sidecar-object
placeholder — not yet decided):

- [ ] **Confidence encoding** — bare `path: position` vs `{ position, confidence }`
- [ ] **Flag/escalation encoding** — sentinel value / sidecar object / separate list
- [ ] **Streaming vs. single blob** — incremental per-turn map (crash-safe) vs one
      blob at session end
- [ ] **Escalation retry bound** — terminal state if a broader slice still doesn't fit

## 1 — Orchestrator: dispatch + `agent_id` issuance  ⬜ not built

- [ ] `DispatchPacket` schema (spec Dispatch Packet)
- [ ] Split transaction set into scoped ranges; **one Sub-A per range**
- [ ] Assign `agent_id` `A-{n}`, ascending per client, **never reused**
- [ ] Hand each Sub-A the **entire** shape every time — **no relevance pre-filtering**
- [ ] Pick `output_range` (relevant Position Registry slice) per scope from the preset
- [ ] Attach `client_notes` (by `applies_to`) + `user_notes`
- [ ] Emit `1_dispatch.json`

## 2 — Sub-A Harness: Assemble + gatekeeping  ⬜ not built

One harness instance **per dispatched Sub-A** (not shared).

- [ ] **Assemble — small shape**: whole shape in, one pass
- [ ] **Assemble — large shape**: two-phase (skim top-level sections → categorize on
      selected sections only)
- [ ] **Validate** every output key resolves to an id **in this Sub-A's scope** and
      every value is a leaf in `output_range`
- [ ] **Step/turn cap** — on hit, force-flag whatever's unresolved (no spin)
- [ ] **Completion check** against the harness's **own** scope-coverage ledger, not
      Sub-A's self-report; re-prompt with exactly the missing ids
- [ ] **Persist** run: `2_session.json` + `3_transcript.json` (all turns) + `4_report.json`,
      keyed by `agent_id`, permanent, no overwrites
- [ ] **Completion report** derived mechanically from coverage

## 3 — Sub-Agent A: reasoning + flat-map output  ⬜ not built

100% of the thinking, 0% of the writing. **No side-effecting tool calls.**

- [ ] Prompt: top-down over the given shape slice; parent grouping = strong signal
- [ ] Resolve each scoped transaction to exactly one of: **position** (from
      `output_range`) / **flag** (ambiguity within menu → human review) /
      **escalation** (nothing fits → back to Orchestrator, not human review)
- [ ] Output = one flat JSON map, key = `source_infile_path` only, value = registry
      dot-path; implicit batching via shared value
- [ ] Parse + shape-validate output (per the §0 encoding decision)
- [ ] **Never read a value** — works from label-only `shape.json`

## 4 — Operator: the only writer  ⬜ not built

Deterministic queue consumer, drains every concurrent Sub-A.

- [ ] Resolve `source_infile_path` key → `transaction_id` via `position_map`
- [ ] Write `board_position`; move id between board columns
- [ ] **Create tax-form columns on demand** (p2a laid down only inception columns)
- [ ] Append `{ "by": "agent:A-n", "at": … }` to `edit_log`; stamp `updated_at`
- [ ] **Clash-holding** — same id resolved by another concurrent Sub-A → hold for
      conflict check, never overwrite/crash
- [ ] Emit **final** `5_board.json` (`status: "agent_complete"`) + `5_position_map.json`

## 5 — Position Registry  ⬜ not built

- [ ] Versioned JSON file (`registry.py`) — Schedule E + Schedule C lines to start
      (plus `form_1040.line_6a`)
- [ ] Orchestrator selects the `output_range` slice from it per dispatch
- [ ] No leaf invention — Sub-A escalates when nothing fits

## 6 — Human override write-back  ⬜ not built

- [ ] Accept / override position / resolve flag from review UI
- [ ] Append `{ "by": "<human>", … }` to `edit_log` on override/resolve (accept = no change)

## 7 — `lookup_tax_rule` (p2c) integration  ⬜ deferred

- [ ] **Deferred** — add once the treatment-vs-fact ambiguity heuristic is defined
      (when a citation would change the answer vs. when only a client fact would)

## Tests  ⬜ not built

- [ ] Whole-group batch (all `RENTAL_PROPERTY_EXPENSES` children) via shared value
- [ ] One child deviates from parent group → flag, siblings still batch
- [ ] Position not in `output_range` → escalation to Orchestrator (not human review)
- [ ] Two concurrent Sub-As resolve same id → Operator holds for conflict check
- [ ] Sub-A self-reports done but leaves a scoped id unresolved → harness re-prompts
- [ ] Step/turn cap hit → remaining ids force-flagged
- [ ] Large shape → two-phase Assemble
- [ ] Computed total (`INCOME.TOTAL`) → `skip`, `board_position: null`
- [ ] **No amount ever enters a Sub-A session** (assert across fixtures)

---

## Suggested order

1. **§0 encoding decisions** — unblocks the agent/operator contract
2. Position Registry (§5) + `DispatchPacket` model — the vocabulary and the contract
3. Orchestrator (§1) — split + assign + `output_range`
4. Sub-A Harness Assemble small-shape path (§2) + agent prompt/parse (§3) — the happy path end to end
5. Operator (§4) — resolve + write + column creation; **clash-holding last**
6. Completion check + step/turn cap + run persistence (§2 remainder)
7. Large-shape two-phase Assemble (§2)
8. Human override write-back (§6)
9. `lookup_tax_rule` (§7) — deferred

## Scope fence (do NOT build here)

- No value access — Sub-A never reads amounts (`4_clean.json` stays behind)
- No identity minting — `transaction_id`s come from p2a
- No taxonomy invention — escalate instead of adding a registry leaf
- No splitting math — a split is flagged, resolved in human review
- No UI, no Drake entry (p4), no `lookup_tax_rule` (p2c) this version

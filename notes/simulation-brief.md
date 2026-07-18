# P3 Recon Architecture — Simulation Brief

**Audience: a fresh Claude agent with no memory of the conversation that produced the design docs.** Everything you need is either in this brief or in the files it points you to. Read this whole brief before touching any tool.

## 0. What you're doing, and why

`notes/design.md` (in this repo, `/Users/shannon.chu/Code/tax/`) is a technical architecture for **p3 — the reconciliation agent system** — for an accounting-automation product. None of it is implemented yet; it exists only as design docs. Your job is to **hand-execute the design end-to-end against a real client case** (`chua-a-2026-02`, four real Malaysian POS/bank workbooks) and produce two things:

1. **Real on-disk artifacts** matching the file tree design.md §5/§5.1 specifies — actual `session.json`, `coverage_plan.json`, `findings_log.jsonl`, `runs/<id>/a<n>/*`, etc., with real JSON content grounded in real cell values from the actual workbooks. Not a narrative pretending files exist — you actually `Write` them.
2. **A narrative report** walking through what happened, cross-referencing the files you wrote and specific cell addresses.

This is simultaneously a functional simulation *and* a design review. You are the first thing to ever exercise this design against real data. Where the design is ambiguous, under-specified, or produces an awkward result when you actually try to do what it says, **say so explicitly** in a findings section at the end — that feedback is as valuable as the simulation itself.

A prior version of this exercise (informal, narrative-only, no file artifacts, done before the architecture existed) is preserved in `notes/notes2.md` §7. Its numbers are already scripted-and-verified (34/34 assertions) — you may use it as a fast sanity cross-check, but **re-derive the figures yourself independently** via your own scripts. The point this time is testing whether the *design's components and file shapes* are actually sufficient for an agent to do this work, and copying old numbers without re-deriving them would defeat that.

## 1. Required reading, in this order

1. **`notes/design.md`** — authoritative. This is what you are simulating. Read all of it before starting.
2. **`notes/notes2.md`** §7 and §9 — rationale, the vulnerability mitigations (V1–V8) design.md's components implement, and the informal precursor simulation with its ground-truth cell values.
3. **`notes/design3.md`** — only if design.md references something you need more mechanical detail on (e.g. the exact wake-trigger reasoning, or the Assembler rationale). design.md already consolidates the load-bearing parts; design3 is historical detail.

Do not read `notes/notes-design.md` — it's the superseded first draft; design.md replaced it.

## 2. Source materials — what's real, what's not migrated yet, and one landmine

**Real, on disk, use directly:**
- `/Users/shannon.chu/Code/tax/input/chua-a-Sales-Summary-Feb'26.xlsx`
- `/Users/shannon.chu/Code/tax/input/chua-a-Sales-Payment-Analysis-Feb'26.xlsx`
- `/Users/shannon.chu/Code/tax/input/chua-a-CASH-IN-HAND-REPORT-(PAV)-022026.xlsx`
- `/Users/shannon.chu/Code/tax/input/chua-a-CREDIT-CARD-RECONCILITION-2026-CBSB.xlsx`
- `/Users/shannon.chu/Code/tax/cases/chua-a-2026-02/case.json` — the manifest
- `/Users/shannon.chu/Code/tax/cases/chua-a-2026-02/p1/` and `/p2a2/` — real P1/P2 extraction output, usable as the "already prepped" starting state (design.md's prep ledger concept isn't physically implemented — just treat these files as if the ledger says `status: done` for all four)

**Not yet migrated — do not expect to find these; note them as future-state, not missing:**
- `clients/<client_id>/files/` (the client file repo) doesn't exist yet — the files are still flat under `input/`. Proceed as if the client repo *contains* these four files; don't try to create the repo structure.
- The prep ledger (`manifest.json`, content-hash keyed) doesn't exist. Just state "prep ledger would show: done" where relevant.

**Landmine — old `p4` is NOT the new `p4`:** `/Users/shannon.chu/Code/tax/cases/chua-a-2026-02/p4/` contains output from the **old, pre-redesign** reconciliation pipeline (`ties.py`-based: `tie_plan`, `tie_results`, etc.). Under design.md's **locked** new vocabulary — p3 = reconciliation, p4 = categorization, always — this old directory is confusingly named; it is what the new p3 design *supersedes*, not an input to your simulation. You may peek at it once as a sanity check on tie-result shape, but do not treat its contents as ground truth or as part of the new architecture. Likewise `cases/chua-a-2026-02/p3/` (old) is the old categorization pipeline's output — irrelevant here.

## 3. What "simulate" means, precisely

You are one agent standing in for every role in the design. Since no orchestrator process exists, **you play all of them, sequentially, and must clearly label which hat you're wearing at each step**: deterministic service (cellstore, verifier, profiler_scan, residuals) vs. a specific LLM role (agent_recon, agent_chat, agent_intent, suba_tie, suba_crosstie, the profiler's annotation pass, the coverage planner). Never blur these — a step that design.md says is deterministic code must actually be done by you running arithmetic/logic, not by "deciding" the answer as if you were an LLM guessing.

**Grounding bar (non-negotiable):** every numeric claim must be checked against real cell values. Write small Python scripts using `openpyxl` (check availability with `python3 -c "import openpyxl"`, `pip install` if missing) to pull real cell contents, formulas, and number formats, and to actually re-execute `verify_tie`-equivalent sums/comparisons. This mirrors notes2 §7's methodology (scripted assertions) — anything you assert must be reproducible by re-running your script.

**Produce real files, not descriptions of files.** For every artifact design.md §5/§5.1 lists for a step you execute, actually call `Write` with real, valid JSON/JSONL/Markdown content — schemas from design.md §7–§9, cross-referenced by real `seq`/`question_id`/`proposal_id` values you invent consistently.

**LLM capture files (`llm_in`/`llm_out`) must be genuine, not stubs.** Since you *are* the LLM at each role, when design.md calls for e.g. `wakes/<n>/1.1_llm_in.json` + `1.2_llm_out.json`, write the actual context you assembled (as if you were the Assembler) as `llm_in`, and your actual reasoning/output at that step as `llm_out`. This is the real test of whether the packet shapes in design.md §7.5 and §7.1 are sufficient for an agent to do its job with — if you find yourself needing information the spec didn't give you, that's a finding.

## 4. Output location

Do **not** write into the live `cases/chua-a-2026-02/recon/` path (reserved for a real future run). Create a parallel simulation directory:

```
/Users/shannon.chu/Code/tax/cases/chua-a-2026-02/recon-SIM/
```

and build the entire tree from design.md §5 inside it (`session.json`, `events_inbox.jsonl`, `audit_log.jsonl`, `chat.jsonl`, `findings_log.jsonl`, `notes.md` + `notes_history.jsonl`, `hypotheses.json`, `coverage_plan.json` + `plan/`, `profiles/` + `profiles/_llm/`, `value_index.json`, `wakes/<n>/`, `intents/`, `chat_turns/`, `runs/<proposal_id>/a<attempt>/`).

## 5. Required components to exercise (checklist derived from design.md)

Go deep on these; don't give every step equal verbosity once the pattern is established (see §6 on scope):

- [ ] **Profiling** (§4 step 3 / §9 profiler_scan + annotation): build a real profile per file with the actual anomaly notes — text-stored dates in Cash In Hand and Sales Payment Analysis, the `A703` stored-date-vs-displayed-label trap in the MBB tab, text-stored numbers in Sales Summary row 38. Use the `parse_confidence` schema from design.md §4 step 3 / notes2 §4.2.
- [ ] **Coverage plan** (§4 step 4, §7.1, §7.5): draft real plan entries for the known tie families (cash↔CIH, SS↔SPA cross-check, AMEX↔MBB, card-family↔MBB, TNG↔SINOPAY) **plus the `missing_document` flag on ONLINETRANSFER** (column AC — no bank statement was uploaded). Present it as a chat card in `chat.jsonl`; simulate the human accepting it; write the approval into `coverage_plan.json` and `audit_log.jsonl`.
- [ ] **agent_recon wakes** (§7.1): actually narrate specific wakes tied to specific named triggers (`hypothesis_proposed`, `residual_correlation`, `batch_done`, `question_for_recon`/`user_answer`, pool-empty) in a plausible order given cap-4 parallelism. Write a `wakes/<n>/` dir per wake with real `1_input.json` (log tail + digest + notes reference), the llm_in/out pair, `2_actions.json`, `3_commit_report.json`.
- [ ] **suba_tie dispatches** (§7.4, §7.5): for at least 3–4 tie families, build a real Assembler packet (`runs/<id>/a1/1_dispatch.json`), run the actual 6-exit harness loop (write `2_transcript.json` turn by turn), and **actually perform the gate's re-execution check** (`2_gate.json`... — note: design.md names this `2.5_gate.json`; use that) by literally re-running your verify script against the claimed outcome. The card-family tie (VISA+MASTER vs MBB credit column) is a natural case where the raw match rate is below the 0.9 composite threshold (notes2 V1) and should force continued diagnosis rather than a premature pass — use it to test that the threshold logic actually works as specified.
- [ ] **Hypothesis mechanics** (§6, §8): the Alipay-wallet-lag pattern (TNG↔SINOPAY) and the card-swap netting (MYDEBIT↔credit) are the natural cases. Write real `hypotheses.json` entries with `test_spec`, propose → commit → support counter → (if applicable) demonstrate turn-boundary refresh reaching an in-flight dispatch.
- [ ] **residual_correlation auto-emission** (§8): the Feb 5 / Feb 11 cross-family residuals are the natural trigger — show the deterministic `net_residuals` code (not an LLM) emitting the `residual_correlation` findings-log entry, and the resulting `suba_crosstie` dispatch with every family's residuals + full case map in its packet.
- [ ] **Q&A lifecycle** (§8): find or construct **one natural PARK example** — the `SUMMARY!E22` Dec-vs-Feb comparison anomaly (from notes2 §7 TIE-7) is a good real candidate: a subA verifying the SUMMARY tab's rollup can't determine if this is a real check or a client-file bug, calls `ask_recon_agent`, PARKs; agent_recon also can't resolve it from case data, calls `ask_user`; simulate a human answer; show the full `pending_questions` → `question_answered` → `user_answer` findings entry → re-dispatch-with-answer chain from design.md §8. If nothing in the real case naturally produces a PARK, don't force one onto a real tie — instead add **one clearly-labeled bonus/synthetic dispatch** solely to demonstrate the mechanism works, and say explicitly that it's synthetic.
- [ ] **Terminal escalations** (`TAXONOMY_GAP`, distinct from PARK): the Feb 5 (+1,736.00) and Feb 11 (+2,051.00) unexplained cross-family residuals are the real, already-known case — these end a run successfully (gate accepts the outcome) with a scoped client question attached, not a PARK.
- [ ] **Findings** (non-tie): the `#REF!` in Cash In Hand `L40`, the "Feb-25" year typo in `SUMMARY!A17`, the blank `B19` CCARD label — emit these via `emit_finding` with real severities per notes2 §9 V5.

## 6. Scope guidance (avoid runaway verbosity)

Go to full depth (real packet, real transcript, real gate check) on: cash↔CIH (clean MATCHED baseline), SS↔SPA (STRUCTURAL_MISPARSE self-correction), the card family (composite-threshold + swap-netting + the Feb 5/11 escalation), and TNG (the Alipay-lag hypothesis). For the AMEX tie (label-mismatch resolution, `A703`), you can be more concise since it's a simpler single-mechanism case — still real numbers, shorter transcript. If you abbreviate anything, say so explicitly rather than silently dropping it (no silent caps).

## 7. Deliverables

1. The full file tree under `cases/chua-a-2026-02/recon-SIM/`, real content throughout.
2. A narrative report (can follow notes2 §7's descriptive style) that references your own files by path and cites real cell addresses — written to `cases/chua-a-2026-02/recon-SIM/SIMULATION_REPORT.md`.
3. A **design findings** section at the end of that report: anywhere the exercise revealed design.md underspecified, ambiguous, or awkward to actually execute — e.g. a packet field you needed but wasn't specified, a wake-trigger case that didn't cleanly fit the table, a file whose schema was unclear once you tried to populate it with real data. This section is not optional — even "everything held up, no friction found" is a valid and useful finding to report explicitly.

# OpenClose refinement decision

## Decision

Keep the existing tax application as the behavior baseline. Renovate it in the
isolated `tax-agentic-overhaul` worktree and expose the user-facing product as
OpenClose where it is safe to do so.

Add Stackifier through one adapter boundary. Stackifier remains the document
processor; OpenClose owns the canonical row/evidence boundary after import.

## Product boundary

OpenClose is an accountant-controlled reconciliation workbench:

```text
source files
  -> evidence-preserving extraction
  -> canonical rows
  -> approved relationship
  -> deterministic reconciliation
  -> bounded model proposals
  -> code gate
  -> human review
  -> sign-off/export
```

The current tax registry remains compatibility configuration. It is not being
expanded into a tax-return engine, categorizer, or posting system.

## Agent boundary

The agent may orient, propose, explain, and request review. It must not own
authoritative arithmetic, persistence, final verdicts, accepted-match mutation,
waivers, or missing-document decisions.

The implementation keeps those boundaries in code: canonical contracts and the
Stackifier adapter sit below the existing workflow, while durable job execution
and view separation keep the harness from becoming a second business engine.

## Current implementation status

Implemented in this worktree:

- shared evidence, money, row, review, job, and sign-off primitives;
- spreadsheet projection into the shared row/evidence boundary;
- Stackifier adapter with immutable-source hash verification;
- live deterministic PDF proof using the sibling Stackifier checkout;
- model/accountant view separation with opaque comparison references;
- pre-model chat turn leases with stale-claim recovery;
- safe OpenClose user-facing branding changes;
- conservative active/legacy/archived path classification.

Remaining verification and risk:

- full Postgres and frontend end-to-end proof in this environment;
- upstream elimination of legacy float-shaped output fields from historical
  reconciliation results;
- dedicated PDF review canvas beyond the existing evidence/file views;
- performance proof under concurrent, high-volume imports.

## Non-decisions

- No new queueing platform.
- No second reconciliation engine.
- No copy of Stackifier's repository.
- No migration rename of historical tax tables or registry identifiers.
- No removal of legacy code until imports, tests, and runtime ownership are proven.

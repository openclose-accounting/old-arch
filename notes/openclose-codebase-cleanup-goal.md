# Goal Prompt: Simplify OpenClose

<role>
Act as a senior fintech product engineer, architect, security reviewer, and QA lead. Reduce reader load, remove speculative complexity, make ownership obvious, and prove behavior before claiming completion.
</role>

<task>
Make the OpenClose overhaul worktree smaller and clearer while preserving spreadsheet/PDF import, reconciliation, chat, human review, auditability, and durable outputs.
</task>

<scope>
Modify only `C:\Users\wbrya\OneDrive\Documents\GitHub\tax-agentic-overhaul`. Inspect Stackifier as reference only. Never modify the original `tax` checkout or Stackifier checkout.

Audit duplicate providers/configuration/adapters/workers/stores/schemas, unused options, reachable legacy code, excessive orchestration/state, cryptic names, stale docs, duplicate domain logic, unnecessary dependencies, polling, model calls, payloads, reads, and environment variables.
</scope>

<rules>
- Preserve inputs, outputs, reconciliation, review controls, audit records, and chat behavior. Change behavior only with an equivalent regression-tested replacement.
- Keep arithmetic, persistence, validation, gates, permissions, and verdicts code-owned.
- Use one canonical provider path and one canonical source of truth for evidence, rows, review, and sign-off.
- Delete/consolidate before adding abstractions. Rename only after caller/API/migration compatibility analysis.
- Do not build tax-return generation, categorization, posting, ERP features, a multi-agent swarm, a new queue platform, a second reconciliation engine, or speculative providers.
- Do not commit, push, reset, clean, delete data/migrations/secrets, or modify unrelated work.
</rules>

<workflow>
1. Record baseline tests, active entry points, and behavior requirements.
2. Classify files/symbols ACTIVE, TEST-ONLY, LEGACY, ARCHIVED, or UNKNOWN; map callers before removal/renaming.
3. Remove dead/duplicate paths first. Centralize configuration, provider selection, orchestration ownership, and shared contracts.
4. Use readable names where safe; retain historical identifiers through compatibility aliases where required.
5. Measure before performance changes. Run focused/regression tests.
6. Break the result with duplicate requests, retry/restart, malformed/missing data, stale state, concurrency, unauthorized access, prompt injection, malformed tool output, and partial failure.
7. Fix root causes and rerun failures/regressions until gates pass or a valid blocker is proven.
</workflow>

<acceptance_gates>
- Each capability has one clear active entry path.
- No inactive ILMU, Anthropic, LiteLLM, or speculative provider path remains active.
- Spreadsheet and PDF workflows share canonical evidence, reconciliation, review, and sign-off boundaries.
- Chat orchestration is bounded, durable, understandable, and restart-safe.
- No unrestricted agent tool, model-controlled verdict, or hidden mutation exists.
- Names, modules, docs, and environment variables are readable and consistent.
- Relevant unit, integration, failure-path, and browser tests pass where available.
- Every deletion/rename has evidence, replacement, and regression proof.
- Original checkouts are unchanged; no commit or push occurs.
</acceptance_gates>

<stop_conditions>
Complete only when every applicable gate has evidence. After three different root-cause attempts, stop as blocked if the issue requires unavailable infrastructure or an owner decision. Never claim success because code is smaller or tests were skipped.
</stop_conditions>

<reporting>
Return complete, blocked, or incomplete. Include before/after architecture, files changed/removed/retained and why, naming/configuration changes, performance measurements, exact commands/results, break/fix cases, preserved behavior, risks, and confirmation that original checkouts were untouched and no commit/push occurred.
</reporting>

1. TPM
2. delete recon
3. chat history - is this summarized as planned
4. how to set plan for user? not exactly plan but some sort of credit allocation system. 
5. can i give them 1 organization to 1 llm key? 

Bugs ux: 
1. http://localhost:3000/case/case-001?view=data&file=file-004
Remove cancel button for data is being processed 
2. cancel progress. will agent call 

stop agent running

## Recon findings — 2026-08-27 (parked, resume with agent-recon redesign)

1. **Daily-vs-monthly rollup — not a new tool.**
  - `transaction_group` exists but is the *wrong mechanism*: it is a labelled
   materialised aggregate (measure / arithmetic_done / value / label) — provenance
   and display, i.e. showing a person where a number came from. It is also empty
   (0 rows on case-004), blocked behind `measure` on transactions -> `file_profiles.columns[]`.
  - Orch has `get_transaction_group` / `query_transaction_groups`
  (`backend/harness/orch/tools_read.py:224,230`). **agent-recon has neither.**
  - Real home: `verify_tie` never sees transactions — it consumes `lhs.by_date` /
  `rhs.by_date`, already bucketed. Bucketing happens in `resolve_side`
  (`backend/services/p3-reconciliation/verifier.py:69`).
  - So: the check declares `at: "month"` and `resolve_side` buckets by month instead
  of day. One parameter, one existing function. **Must not become an agent tool** —
  a "group these" call puts the model back in the execution path.
2. **Settlement lag (delayed / ahead by N days) — also executor, not agent.**
  - Implement as a *post-pass over the day grid `verify_tie` already builds*: pair
   offsetting residuals inside the window. No re-dispatch, no second read of the
   workbooks, no model call.
  - Do **not** shift one side before bucketing — assumes a constant lag, and T+3 over
  a weekend is 5 calendar days. Pair-after-comparing absorbs weekends/holidays
  without knowing about them, and degrades honestly.
  - Pairing rule (keeps it deterministic): exact amount, nearest day first, one-to-one
  so a residual is consumed once.
  - **Window is asymmetric**: `{before: 0, after: 4}`. Settlement lands later, never
  earlier. Writing "±4 days" would let the pass explain away a residual that arrived
  *before* the sale — that is a real error, not a lag.
  - If no window was declared but residuals show a consistent offset, that is a
  **finding** ("looks like a 3-day lag — consider re-running with a window"),
  reported to the user, never an auto-retry.
3. **BUG — one-sided days are silently excluded from the match denominator.**
  - `backend/services/p3-reconciliation/verifier.py:176`
   `checked = matched + within_tol + mismatched` — `one_sided` is not counted.
  - A day with a value on one side and nothing on the other cannot lower the score and
  does not stop the verdict being `MATCHED`.
  - Live on case-004 `recon-001` today: verdict `MATCHED`, reported **27/27**, but
  `day_grid` has **61 rows — 27 both-sided, 34 one-sided**. The one-sided samples are
  January dates, so the LHS selector is pulling rows from outside the February period.
  - A one-sided day is either *out of period* (selector is wrong) or *genuinely missing
  on one side* (a finding). Both need reporting; neither should vanish from the
  denominator. Independent of the redesign — worth fixing on its own.


TITLE: Recon Crux - Covers the core reconciliation mechanism

Issue: 

1. how to make llm decision trustworthy
2. Define - for space based consideration, the space is more flexible. lets define space based consideration. the whole point of the llm is that it can consider nuanced things. How can we enable the llm to do its best work but at the same time makig sure it doesnt go out of th context range for that transaction (eg a transaction from 2025's space would definitely not intersect with a 2026 transaction unless it is close to enf of year). how would u define space based consideration range?
3. define a+b=c thing because it can also do different grain recon like day to month.
4. arithmetic done and notes for future citation. Eg, rounding, sum, etc.
5. Review output again.
6. Design pipeline

## 1. Case:

1. timing - different date in.
2. split/merge transactions - transactions come in diff n
3. value variation - rounding

## 2. Edge case:

1. Multiple trans with same value
2. **Zero and near-zero amounts.** A £0.00 row matches every other £0.00 row, and layer 2 treats *any* subset summing to zero as a merge. On real data this is a large, silent degenerate class. Needs explicit exclusion, not a tolerance.
3. **Mixed signs.** If refunds are negative, `a − b = c` comes free from integer arithmetic — but the subset count explodes, because far more combinations hit any target. Mixed-sign pools need much tighter blocks than same-sign ones.

## 3. Solution:

### There is only 3 TYPEs of phases:

1. Type A - direct-match layer -> where it does value to value matching for all transactions where exact value matches and there is no duplicates in either lhs or rhs files.
2. Type B - rule-based layer -> uses parameters to adjust how flexible r we with the matching. example, allow matching based on rounding's best effort + name there is stuff that matches + date is around this window.
3. Type C - with-llm layer -> uses llm to do the matching verdict.

We should split this way to decouple combinations, that way we can configure when we want later on. 

Phase 2 is Type A when every delta is 0, Type B otherwise. Phase 3 is Type C.

### Phase 0: Prepare the rule-based-matching-algo

The algo needs to know which column does what. Agent proposes the params, user approves. One set per file pair, reused every run.

rule-based-matching-algo params:

```
columns:          which column is each field, per file. headers differ between files.
    amount:       { file-003: [Credit, -Debit], file-005: Total }
    date:         { file-003: Date, file-005: Invoice Date }
    counterparty: { file-003: Description, file-005: Customer }
sum-and-compare:  amount           the number being reconciled. summed for a+b=c.
    delta-type:   absolute | percent
    delta-range:  0.01
match-exactly:    [currency, sku]  different value = not a match.
match-within-delta:
    date:  { delta-type: days, delta-range: 3 }
match-by-name:    counterparty     cleaned, then alias table, then llm
    alias-table:  my-clients-v1
show-only:        [narrative, ref] llm reads these. no rule uses them.

space-nearest:      15 | 30 | 50   phase 3, per strike. nearest N by date distance, total, both directions.
max-days-before:    3 | 7 | 14     per strike. the last value is the outer bound.
max-days-after:     3 | 7 | 14
space-value-band:   0.5x - 2x      only when matching one row to one row.

batch-size:         20             phase 3. rows per side in one batch.
```

A field maps to one column in each file, or to a list of columns that code adds, where a leading minus subtracts. A bank statement with separate Credit and Debit columns maps amount to [Credit, -Debit].

sum-and-compare is separate from match-within-delta because only it gets summed for merge/split. Date never does.

**Same params, three domains:**

1. **classic transactions -> sum-and-compare amount (absolute 0.01), match-exactly [currency], date days 3, match-by-name counterparty**
2. **stock movements -> sum-and-compare qty (absolute 0), match-exactly [sku, uom], date days 2, match-by-name supplier**
3. **stock balances -> sum-and-compare qty (absolute 0), match-exactly [sku, location], no date, no name**

Stock balances have one row per sku and location on each side, so each row has exactly one candidate and Phase 2 matches it. If a side has several rows per sku, set sum-grouped-by: sku and they are summed first. No second pipeline needed.

How each phase uses the params:

1. Phase 1: two rows on one side are duplicates when identical on match-exactly AND sum-and-compare. Money = amount only. Stock = sku + qty.
2. Phase 2: this is the algo itself. A candidate has the same match-exactly values, sum-and-compare inside its delta, and every match-within-delta field inside its delta. Match when a row has exactly one candidate and that candidate has exactly one candidate back.
3. Phase 3: agent-recon gets the batch rows with the declared columns and the role each plays. Other columns through get-row. Rows from a with-duplicates-group carry the group id, and it is told sum-and-compare is uninformative inside a group, since every row shares it.

Where the params come from: agent reads the column headers and ~20 sample rows from each side and proposes them. One call at setup, not per transaction.

Rules:

1. Every field must be mapped to a column in every file on both sides. sku on the left and missing on the right is a setup error, not a matching failure.
2. Approved before use, never auto-applied. Wrong column mapped to sum-and-compare = every number downstream is wrong and nothing downstream can detect it.

### Phase 1: Before processing individual transaction n:

1. Identify duplicates in either sheet: two rows on the same side identical on match-exactly AND sum-and-compare. Money = same amount. Stock = same sku and same qty.
2. Group them. This is called a with-duplicates-group:
  1. Eg: Group a: all transactions with value $9.99 in lhs and rhs.
  2. Eg: Group b: all transactions with sku ABC and qty 10 in lhs and rhs.
3. Transactions without any duplicates within a file may proceed without grouping.

### Phase 2: Transactions without duplicates:

1. Run direct matching to compare. It match mark resolved, else proceed next phase.

Use rule-based-matching-algo, with the params from Phase 0:

1. Count candidates for every row first, then match. A candidate has the same match-exactly values, amount inside sum-and-compare delta-range, and date inside match-within-delta.
2. Match a pair only when the row has exactly one candidate and that candidate has exactly one candidate back. Two rows wanting the same partner -> neither is matched, both go to Phase 3.
3. Candidates are counted before anything is matched, so any order gives the same result.
4. Matches are written as by_entity: system.

Question to self: If I can match names too will be much more reliable. Answer: Actually this isnt required atm. Because all the unique transactions can find their own match. Suppose something falls out without a match, then only Phase 3 will use LLM & space-based consideration to review the transaction. So if lets say a match is made because of time and value, but truth is they match something else, the unpaired true transaction will trigger a revisited in phase 3 anyway where name will be an input variable. 

### Phase 3: Use llm to structurally determine, structurally is key word:

Cases: 

1. with-duplicates-groups
2. rounding differences
3. transaction fee charges that are not obvious
4. merged/split transactions. value identifiable with a+b=c
5. near zero amounts (may be lost if rounded off)

Input available (none mandatory, just wtvs available): 

1. Value
2. Sender/Receiver name
3. Date
4. Other information

Solution: 

Handled by agent-recon.

1. Pre-prepare possible a+b=c combinations. For each unmatched row, every set of rows on the other side, from inside that row's strike-3 space, whose total is within delta-range. Every set that works is kept.
2. Send agent-recon the first batch-size unmatched rows on the left and the first batch-size unmatched rows on the right, sorted by date, then transaction id. Without a date field, by transaction id.
3. agent-recon matches what it can. It can also undo an earlier match to pair the rows differently, or leave it.
4. What it did not match carries into the next batch, topped up with the next unmatched rows until the batch is batch-size a side again.
5. Strikes: a row's strike is the offer it is on. Its first offer is strike 1. A row still unmatched after its strike-3 offer is retired. The run ends when every row is matched or retired. Every row is offered at most three times, and an undone pair cannot be matched again in the same run, so the run always ends.
6. Every match agent-recon creates goes to the user for review. That includes the rows it unpaired, since they land in new matches made by agent-recon.

agent-recon context:

Hot - injected every batch:

1. The batch rows. N left, N right. Declared columns only: amount, match-exactly fields, date, name (raw and resolved), show-only fields. Plus the strike count per row, and its with-duplicates-group id if it has one.
2. The params. Which column is which, the deltas, the space bounds.
3. The a+b=c combinations that involve batch rows. Only the ones touching this batch.
4. Case notes. What earlier runs learned: "HLB settles T+2", "recurring 15 fee on Wise transfers", aliases the user confirmed.
5. Period start and end. So a row near the edge can be read as a cut-off item, not missing.

Cold - read tools, called when needed:

1. plusminus-range(rows) - for each row given, everything within its current +- range, matched or not, with the match each one is in and its by_entity. Range comes from max-days-before, max-days-after and space-nearest, widened by that row's strikes. The agent picks which rows, code decides how far. Takes several rows per call.
2. get-row(id) - every column of a row shown in this batch, not just the declared ones.
3. lookup-name(name) - alias table, for names that did not resolve.
4. test-sum(ids, target) - check a combination before proposing it. Covers many-on-both-sides cases the pre-prepared list does not search.

The space is cold because most rows find their partner inside the batch. Hot, it would be 15-50 rows per row, most never looked at.

Write tools:

1. make-match(lhs ids, rhs ids, reason, evidence, confidence, runner-up, note) - code checks before writing. Refused when:
  1. the totals differ by more than delta-range. A fee is a row in the group, so every reason gets the same check.
  2. any id was not shown to agent-recon in this batch: in the batch rows, the combinations, or by plusminus-range.
  3. any row is already in a live match. Undo first.
  4. the dates in the match are further apart than the current +- range.
  5. evidence names a field that is the same on the chosen rows and the runner-up.
  6. the pair is on the rejected-pairs list.
2. undo-match(match-id, reason) - sets the match to status undone. Its rows are unmatched again. Refused on by_entity human, and on a match the user accepted. A pair that was undone cannot be made again in the same run.
3. flag-ambiguous(row ids, note) - writes an ambiguous flag for the user. The rows stay unmatched.

Every match it writes carries the by_entity of its instance, e.g. agent-recon-001.

-> Note: Space-based consideration: Matching direction is not sequential, meaning the algorithm isnt that we start from first transaction to last transaction, ie not first come first serve. Example, lets say lhs-1 match to rhs-2, but later it is discovered transaction rhs-3 exist but no matching value on lhs for it. If this were a sequential based algorithm, then it would be concluded right then that there is no transactions left to match rhs-3. Therefore, we will use a space-based consideration, meaning if rhs-3 is found without match, we will investigate the space around rhs-3's date to find other possible matches. An LLM will be used to dispute which transaction it matches or none, final answer taken here. 

-> Note: unmatching transactions is available. 

### Note: Space-based consideration range

The space is what plusminus-range returns for one row. It is the bound on how far agent-recon can look.

```
space = nearest N rows by date distance, both directions
        + same-name rows inside the day bound
```

N is a total, not per side.

1. Matched rows are included. An unmatched row can claim a partner that is already matched. agent-recon undoes the old match and both rows are re-decided. This is why unmatch exists.
2. match-exactly is a wall. Different currency or sku is excluded.
3. Day bound looks both ways, meaning it is +- range, not just +. Kept as two params so a case with a known direction can be set asymmetrically.
4. space-value-band only applies when matching one row to one row. Rows that are part of an a+b=c combination come from the pre-prepared list instead and are not filtered by it, since each part is only a fraction of the total.

Window widens per strike, using the per-strike values in Phase 0:

```
strike 1:  nearest 15,  3 days each way
strike 2:  nearest 30,  7 days each way
strike 3:  nearest 50,  14 days each way
still unmatched after strike 3:  retire
```

### Operation: operation-grouping

More than one transaction from one side sits in the same match. The sum is automatic - grouping and summing are the same operation, there is no separate sum step.

The set comes from either:

1. A field, declared in Phase 0. 30 daily rows -> 1 monthly row grouped by month. 40 store rows -> 6 regions.

```
sum-grouped-by:  date/month    rows grouped by this and summed before matching
```

When set, grouping runs before Phase 1. A side already at month folds 1-to-1. Phases 1, 2 and 3 then run unchanged on the grouped rows. Grain recon needs no new phase.

A grouped row has its own id for the run (grp-NNN). It is shown and matched as one row, and its match records every transaction in it. A group that does not match is not stored; its transactions are unmatched.

When the grouping field is date, dates compare at that level: 2026-02 matches 2026-02. Day ranges apply to rows that are not grouped.

2. A search, in Phase 3. Which 2 receipts make this deposit, or a payment plus its fee row: 500 = 485 + 15. Members can be many on either side - 2 invoices settled by 3 payments is a legitimate match. The pre-prepared list keeps every combination that works. When more than one works, agent-recon chooses using name, date and case notes, and the match goes to the user like every agent-recon match.

Searching both sides at once squares the work. 30 rows a side at 3 members each is 4,060 combinations one way, 16 million if both sides search. So code only searches many-on-one-side against single rows on the other. The many-to-many ones are proposed by the llm in Phase 3 from names and dates, and code verifies the sums.

Recorded on the match: its members, each a transaction id and its side. Nothing else to store.

### Operation: operation-arithmetic

Rounding only. The permitted difference between the two sides after grouping.

Uses delta-type and delta-range from Phase 0.

Recorded on the match:

```
arithmetic-done:
  lhs-total:  1247.83
  rhs-total:  1247.85
  delta:      -0.02         lhs-total - rhs-total, signed
  note:       free text, for the report
```

Written by code, never the llm.

A difference bigger than delta-range is not a match. Rounding is the only reason a match may carry a difference. A fee is a row, handled by operation-grouping.

This is what makes a match citable six months later. Without it a match is a number nobody can reproduce.

## 4. How gate works

Code checks the work after phases 0-3. It judges whether the run is sound, not whether the two files agree. "23 unmatched" is a legitimate result that passes.

Checks:

1. Schema. Every match carries the required fields. Every enum value is in its list.
2. Re-sum. Re-read the raw rows for every match and confirm the difference. Done from the source rows, not from the pipeline's own numbers.
3. Reason signature. exact -> delta 0. Every other reason -> delta within delta-range.
4. Evidence. For every agent-recon match, the field it named must differ between the chosen rows and its runner-up.
5. One live match per row. No transaction is in two live matches of the same relationship.
6. Totals. sum(lhs) - sum(rhs) = sum of delta over every live match + sum of unmatched lhs - sum of unmatched rhs. If not, a row is counted twice or missing.
7. Params. The params used are the ones the user approved, unchanged.

Pass = the work is sound and reportable. Fail = the run is not reportable, however good the numbers look.

The gate does not re-run the llm. Asking the same model again is not an independent check.

## 5. How to guarantee LLM trustworthiness

Four levels. Each catches a different kind of wrong.

1. Cannot be wrong - structural:
  1. Code does all arithmetic. agent-recon never computes a sum. test-sum and make-match do, and make-match re-checks before writing. "Wrong number" is impossible. Only "wrong choice" is left.
  2. Shown ids only. make-match refuses any id agent-recon was not shown in this batch: in the batch rows, the combinations, or by plusminus-range. It cannot point at something that does not exist.
  3. Closed vocabulary. reason, evidence, confidence and status are enums. A value outside the list refuses the call, never coerced.
2. Wrong shows up - falsifiable claims. This is the one that matters most:
  1. The totals must hold. exact -> delta 0. Every other reason -> delta within delta-range. A fee is a row in the group, so it gets the same check.
  2. The evidence must survive a check. To match, it names the field that separates its choice from the runner-up. Claims name, but the names are byte-identical -> refused. A made-up reason does not survive an equality test.
  3. Force the runner-up. It names the closest candidate it rejected and why it lost. A model that cannot name one did not consider one.
3. Wrong is countable - measured, not assumed:
  1. Replay test. Re-run a sample of batches as a dry run with the rows in a different order. Writes are recorded, not applied. Different matches means position bias or a coin flip. The flip rate is the error rate.
  2. Every agent-recon match goes to the user, so its errors are seen, not sampled.
  3. Human-check 2-5% of Phase 2 matches (by_entity system). Catches drift when the data changes.
4. Wrong is reproducible - audit:
  1. temp 0, batch rows sorted by date then transaction id, so every batch starts from the same prompt.
  2. Store every tool call with its arguments and result, the run, the batch, and the model version. Change the prompt, replay stored batches as dry runs, diff. Regression testing for the model.

Do not rely on its self-reported confidence. Models are badly calibrated rating themselves and will say high on a coin flip. Use the replay flip rate and the runner-up margin. Both are measured, not claimed.

## 6. Output:

A match is one entry in recon_data. A row with no partner has no entry. Unmatched is a query: the transactions in the relationship's files, minus those in its live matches.

```
1 lhs + 1 rhs    ordinary pair
2 lhs + 1 rhs    merge/split
2 lhs + 3 rhs    merge/split, many on both sides
30 lhs + 1 rhs   grain, day rolled to month
```

On the match:

```
id:                   recon-NNN
file-relationship-id: the relationship it belongs to
status:               live | undone
members:              [ { transaction-id, side: lhs | rhs } ]
reason:               exact | rounding | merge-split | fee | identical
arithmetic-done:      { lhs-total, rhs-total, delta, note }   delta = lhs-total - rhs-total, signed
evidence:             [amount | date | name | show-only]       fields that separated it from the runner-up
confidence:           high | medium | low
runner-up:            { ids, why }                             closest candidate it rejected
review:               pending | accepted                      agent-recon matches only
run:                  the run that made it
by_entity:            system | agent-recon-NNN | human         entity_ref in the database
by_user_id:           set when by_entity is human
reviewed_by_user_id:  set when a user accepted an agent-recon match
```

What each phase writes:

1. Phase 2: one live match per pair, by_entity system. A grouped row's match records every transaction in the group.
2. Phase 3: agent-recon makes and undoes matches through its tools, by_entity its instance, plus its reason, evidence, confidence and runner-up.
3. Never matched: nothing is written.

Undo: the match is set to status undone. Its rows are unmatched again. Undone matches are the history.

Reject: when the user rejects an agent-recon match, one transaction does two things. No separate cleanup job.

1. Delete the match. Its rows are unmatched again.
2. Add the pair to the rejected-pairs list (lhs ids, rhs ids, by_user_id). make-match refuses any pair on it, so agent-recon does not propose it again.

Accept: review becomes accepted and reviewed_by_user_id is set.

Three things this buys:

1. Conservation: a transaction is in at most one live match per relationship. The database enforces it with a unique key on the members, and gate check 5 confirms it.
2. The report is queries over this table. Matched count, unmatched list, total delta, and every match waiting on review.
3. Human work survives a re-run. undo-match refuses by_entity human and matches the user accepted.

Matches are durable, not owned by a run. run records which run made them. A later run starts from the live matches and works only the unmatched rows.

## 7. Edge cases I will not address now

1. Transaction count got 19 lhs and 20 lhs, and eveyrthing is identical, the value, date, name. Currently, it cannot tell which is missing match. However, it will flag that there is one that doesnt have a match. This edge case becomes material if finding the exact transaction that went unmatched is necessary. --- But also, even so, the user can go and find out with the bank or something. Then tell the agent to update it. And the agent can go unmatch them all and investigate together.

2. Fee deducted with no fee row on either side. Invoice 500, receipt 485, nothing books the 15. a+b=c has no b, and 15 is beyond rounding, so it stays unmatched until a fee row exists or the user matches it.

3. Currency conversion. Invoice 20 USD, bank receives 84.80 MYR. Currency is a match-exactly field, so the pair never becomes a candidate and stays unmatched. agent-recon can recognise the pair, but the rate must come from data, never the model. When addressed:
  1. Convert to a base currency in code before Phase 1. Keep the original amount, currency and rate on the row.
  2. Check the implied rate (84.80 / 20 = 4.24) against a reference rate for that date, within an fx-spread percent.
  3. Rate source, best first: the statement line (USD 20.00 @ 4.2400), then a daily rate table, else flag-ambiguous.
  4. Take currency out of match-exactly, add fx back to reason, add rate and rate-source to arithmetic-done, run space-value-band and gate check 6 on converted amounts.

---

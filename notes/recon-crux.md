TITLE: Recon Crux - Covers the core reconciliation mechanism

## Case:

1. timing - different date in. [solution: value by value matching addresses this]
2. split/merge transactions - transactions come in diff n  [solution: phase 4]
3. value variation - rounding  [solution: *phase 3 pairs it, phase 5 explains it*]

## Edge case:

1. Multiple trans with same value [solution: step 1 — *phase 2*]
2. **Zero and near-zero amounts.** A £0.00 row matches every other £0.00 row, and layer 2 treats *any* subset summing to zero as a merge. On real data this is a large, silent degenerate class. Needs explicit exclusion, not a tolerance.
3. **Mixed signs.** If refunds are negative, `a − b = c` comes free from integer arithmetic — but the subset count explodes, because far more combinations hit any target. Mixed-sign pools need much tighter blocks than same-sign ones.

## Solution:

### There is only 3 TYPEs of phases:

1. Type A - direct-match layer -> where it does value to value matching for all transactions where exact value matches and there is no duplicates in either lhs or rhs files.
2. Type B - rule-based layer -> uses parameters to adjust how flexible r we with the matching. example, allow matching based on rounding's best effort + name there is stuff that matches + date is around this window. [Not applied at this project stage, perhaps later]
3. Type C - with-llm layer -> uses llm to do the matching verdict.

We should split this way to decouple combinations, that way we can configure when we want later on. 

### Phase 0: Prepare the rule-based-matching-algo

The algo needs to know which column does what. Agent proposes the params, user approves. One set per file pair, reused every run.

rule-based-matching-algo params:

```
sum-and-compare:  amount           the number being reconciled. summed for a+b=c.
    delta-type:   absolute | percent
    delta-range:  0.01
match-exactly:    [currency, sku]  different value = not a match.
match-within-delta:
    date:  { delta-type: days, delta-range: 3 }
match-by-name:    counterparty     cleaned, then alias table, then llm
    alias-table:  my-clients-v1
show-only:        [narrative, ref] llm reads these. no rule uses them.
```

sum-and-compare is separate from match-within-delta because only it gets summed for merge/split. Date never does.

Same params, three domains:

1. classic transactions -> sum-and-compare amount (absolute 0.01), match-exactly [currency], date days 3, match-by-name counterparty
2. stock movements -> sum-and-compare qty (absolute 0), match-exactly [sku, uom], date days 2, match-by-name supplier
3. stock balances -> sum-and-compare qty (absolute 0), match-exactly [sku, location], no date, no name

With no date and no name every row sharing a sku is a candidate, so case 3 collapses into group-by-sku-and-sum on its own. No second pipeline needed.

How each phase uses the params:

1. Phase 1: two rows on one side are duplicates when identical on match-exactly AND sum-and-compare. Money = amount only. Stock = sku + qty.
2. Phase 2: this is the algo itself. A candidate has the same match-exactly values, sum-and-compare inside its delta, and every match-within-delta field inside its delta. Match when exactly one candidate survives.
3. Phase 3: doesnt use.

Where the params come from: agent reads the column headers and ~20 sample rows from each side and proposes them. One call at setup, not per transaction.

Rules:

1. Every named field must exist on both sides. sku on the left and missing on the right is a setup error, not a matching failure.
2. Approved before use, never auto-applied. Wrong column mapped to sum-and-compare = every number downstream is wrong and nothing downstream can detect it.

### Phase 1: Before processing individual transaction n:

1. Identify all transactions that contain duplicates in either sheet. Eg: x2 $9.99 in sheet A.
2. Group the transactions with the value. This is called a with-duplicates-group:
  1. Eg: Group a: all transactions with value $9.99 in lhs and rhs.
3. Transactions without any duplicates within a file may proceed without grouping.

### Phase 2: Transactions without duplicates:

1. Run direct matching to compare. It match mark resolved, else proceed next phase.

Use rule-based-matching-algo:

1. Arrange transactions by chronological order.
2. Match transactions with similar value (value-delta provided as param by user) within a similar time frame (rule-based-matching-algo uses param set by agent and approved by user).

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

1. Pre-prepare: possible a+b=c combinations.
2. Take the first N transactions on the left and the first N on the right. One llm call.
3. The llm returns the matches it can make. Those are removed.
4. The ones it did not match are carried into the next batch, topped up with the next transactions until the batch is N again. Another call.
5. Repeat until a round produces no new matches.
6. *Strike limit: retire a transaction after it has been offered k times without matching. Without it, stuck transactions are re-asked every round and the cost has no ceiling.*

-> Note: Space-based consideration: Matching direction is not sequential, meaning the algorithm isnt that we start from first transaction to last transaction, ie not first come first serve. Example, lets say lhs-1 match to rhs-2, but later it is discovered transaction rhs-3 exist but no matching value on lhs for it. If this were a sequential based algorithm, then it would be concluded right then that there is no transactions left to match rhs-3. Therefore, we will use a space-based consideration, meaning if rhs-3 is found without match, we will investigate the space around rhs-3's date to find other possible matches. An LLM will be used to dispute which transaction it matches or none, final answer taken here. 

-> Note: unmatching transactions is available. 

## Output:

List of matches. List of schemas below: 

## Edge cases I will not address now

1. Transaction count got 19 lhs and 20 lhs, and eveyrthing is identical, the value, date, name. Currently, it cannot tell which is missing match. However, it will flag that there is one that doesnt have a match. This edge case becomes material if finding the exact transaction that went unmatched is necessary. --- But also, even so, the user can go and find out with the bank or something. Then tell the agent to update it. And the agent can go unmatch them all and investigate together.

---


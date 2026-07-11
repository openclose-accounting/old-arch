# 1.0 Chua mentioned reconcile in backwards pass:

Question: So its supposed to reconcile transactions. currenlty it does a forward pass per sheet. i spoke with an accountnat he mention backward pass, meaning usually for reconcile u look at the numbers and end sum then thats enough to tell it teles, only when theres mismatch that ud look back and dig. i think the backwards yes its efficient but its also hard to design, then the ai need to think well, much stronger harness etc. or perhaps we can do a number matching from each sheet first, then just say which teles? but then the key name might be different. i wonder if we can have a p2c between p1 and p2 that reconciles the numbers first then match, then those go to the board? but then we still need to categorise the transactions...
Answer: It doesnt matter because we still have to do transaction categorization anyway (for posting part). So we can do transaction categorization first (p2) then in p3 we do reconcile using programmic, not tokens, then only when mismatch that agent triggers. IE, its still Chua's approach, just we do the trans-cat first then recon, ie posting prep then recon. 

# 2.0 When filtering should start

To think about: Where is context sifted? 

Levels of filtering: 

1. p2a turns all transactions into 2_position_map.json = 0 filtering has occured.

2. p2b extracts the transactions worth extracting and match it into desired outputs (existing: list of output fields)

  Example for p2b: 
    - mike-a: In income sheet, there is a 'Total' field. Sub-agent will make total's position=null, ie agent determines to omit it (sifted out). 
    - chua-b: The sheet with the type of payment per day (eg, mastercard on Jan-21) may be omitted and the agent only takes items from the total column. Ie, agent determines to omit it (sifted out).

Conclusion: 
  - List of output fields is VERY important in determining what p2b will extract. 
  - Other than list of output fields, system prompt and context engineering will be important to control what is extracted. 
  - p2a's list of transactions extracted act as a source of truth of what information overal has been provided by client. Will be useful for all future context engineering and data recall. 

# 3.0 Structural risk: the fold assumes report-shaped files, not transaction listings

Risk: The p2a2 → p3 → p4 pipeline's economics rest on the fold compressing leaves into a small number of patterns ("2,114 leaves → 26 patterns" — structure repeats across dims, labels are stable, only the period varies). That assumption holds for **report-shaped** files: POS summaries, cash ledgers, recon schedules — which is what chua and mike both are.

It breaks for **listing-shaped** files: bank statement exports, invoice registers, sales line exports, payroll listings — row-per-transaction tables where the *description* varies per row and is the semantic key. These are extremely common source materials from Malaysian SME clients (many firms do bookkeeping straight off the bank statement). For those files:

- The fold degrades to thousands of singletons — description isn't a dim, so nothing folds.
- p3's "26 decisions, not 2,114" review promise inverts: one Sub-C decision per row, and per-pattern dispatch packets blow past any reasonable session size (p3 deliberately dropped p2b's paging/memory).
- Categorizing by description (what Xero/QBO bank rules do) is a genuinely different problem shape from position → measure; the pattern-grain machinery doesn't model it.

Why this is different from the other deferrals: registry gaps, tie catalogue gaps, new date formats, outlet-in-path — all of those are config/parser extensions inside the existing design (days of work). Listing-shaped files need a **second record model** (row = date dim + columns; description as a record *attribute*, not a path segment) — a phase-level design change, not an extension.

Decision for now: **proceed as is.** The current pipeline targets report-shaped files; listing-shaped files are out of scope for this iteration.

Suggestion for the future: introduce **document types**. If clients hand over different styles of documents (report-shaped summaries vs listing-shaped transaction tables, and whatever comes next), classify each file by type — e.g. at intake/manifest level — and have the agents/pipeline treat them differently based on that type. Report-type files flow through the existing fold → pattern → measure machinery; listing-type files get their own record model (row = date dim + columns; description as a record attribute, not a path segment) and a description-based categorization mode in p3. The type tag is what lets both coexist in one case without either path degrading the other.
# Case observations and product lessons

This file is the only home for historical case observations and product lessons. It distinguishes source-workbook observations from design interpretation and proposed questions. No reviewed material provided a verifiable customer interview transcript or customer quote. Simulated dialogue in old design documents is not customer evidence.

## Chua February 2026 spreadsheet exercise

**Evidence status:** a historical hand-executed simulation described in a note dated 2026-07-17. The source workbooks themselves are not available in this checkout, so the figures below are preserved as claims from that note, not independently rechecked here. A later design draft retells parts of the exercise with differing details and counts; where the accounts disagree, no single result is asserted here.

### What the source workbooks contained

- A sales summary, a sales-payment analysis, a cash-in-hand report, and a multi-tab card/wallet merchant statement.
- The reports used different header rows and layouts. One began with print/filter text before its actual two-row header; another used text-formatted dates; a merchant statement included a trailing space in a sheet name.
- Totals were not uniformly typed. Some values that looked numeric were formatted text, some total rows mixed text and numeric values, and formulas included a broken `#REF!` cell.
- Statement totals could be labeled by the posting date rather than the sales date. One summary block reportedly contained a year-label error and a missing card label.

### What the historical simulation reported

- Cash in the sales summary reportedly matched the cash-in-hand report for all 28 days when aligned by date.
- A sales-payment analysis initially failed when treated as though its first row were the table header; using its real two-row header reportedly made its daily and monthly tender values agree with the sales summary.
- The AMEX monthly total reportedly agreed after accounting for a merchant statement total row labeled with the next month’s posting date.
- Card totals that did not match in isolation reportedly became explainable on several days when debit and credit card categories were considered together. The record also described a one-day wallet timing shift that explained most, but not all, daily differences.
- Two dates reportedly remained unexplained after those cross-checks. The author proposed asking whether the extra terminal settlements came from another outlet, event, or sales channel. This was a suggested question, not a recorded customer answer.
- The source workbook itself appeared to compare a February in-transit figure with a December total. The record called this a likely copy/paste issue; it was not established as fact.
- The historical author reported 34 of 34 scripted checks passing. That test result has not been rerun as part of this documentation cleanup.

### Product lessons

1. Read the workbook’s actual cells, formulas, number formats, hidden rows, and header layout. A header-only view is insufficient for reliable mapping.
2. Preserve source coordinates and the original file so a reviewer can trace a proposed value back to its evidence.
3. Keep amounts and labels separate. A date printed beside a total may represent when the processor posted it, not when the sale occurred.
4. Compare gross sales, fees, refunds, adjustments, and net payouts explicitly. A net bank deposit is not directly comparable to gross sales.
5. Allow one-to-one, many-to-one, one-to-many, and unmatched cases. Related rows may differ because of timing, fees, grouped deposits, or missing source documents.
6. Treat workbook formulas, labels, and totals as evidence to inspect, not as unquestionable truth. Report suspicious formulas and missing labels instead of silently correcting them.
7. Keep verified matches, explainable differences, and unresolved questions distinct. A hypothesis such as “wallet settlements arrive one day later” should be visible, testable, and reviewable.
8. A clean spreadsheet template improves consistency, but it should not be required for importing all source files. Preserve original documents and map them into typed records with field-level provenance.

## Terms in plain English

- **Settlement or payout report:** a payment provider’s record of sales collected, deductions, and money it sends to the merchant. It is not the bank statement.
- **Bank transaction:** the deposit or withdrawal recorded by the bank.
- **Gross amount:** sales before deductions.
- **Net payout:** what remains after fees, refunds, chargebacks, reserves, or other adjustments; often the amount sent to the bank.
- **Reference:** an identifier supplied by a bank or payment provider that can help connect records, such as a payout ID or bank transaction reference.
- **Counterparty:** the other party named on a transaction, such as the payment provider, customer, or supplier. It is a clue, not proof of a match.
- **Reconciliation:** comparing records from different sources, explaining differences, and identifying what still needs evidence or human judgment.
- **Workpaper:** the retained working record of the comparison: sources, amounts, calculations, explanations, reviewer actions, and unresolved items. It is not a journal entry.

## Where this record came from

The historical simulation note and later design draft have been removed from the working docs. The design draft said that the original simulation report was absent. The exact numbers and row references are intentionally condensed here; the removed drafts remain available in repository history. This file records historical claims and lessons, not current product instructions.

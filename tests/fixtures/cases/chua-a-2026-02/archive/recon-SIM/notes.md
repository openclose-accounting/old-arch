# agent_recon notes -- chua-a-2026-02 (consolidated at session close, revision 5)

## Case shape
Restaurant POS (PAVILION-Harriston Chocolatier Cafe). Four files: Sales Summary (SS),
Sales Payment Analysis (SPA, a same-POS cross-check), Cash In Hand (CIH), Credit Card
Reconciliation workbook (CCR, five tabs: SUMMARY / MBB MERCHANT STATEMENT / SINOPAY
MERCHANT STATEMENT / two old working tabs CBSB-CIH and CR I never needed).

## What's clean
- cash <-> CIH (prop-001): 28/28 exact. CIH's date column is text
  ('Sun Feb 01 2026 08:00:00 GMT+0800...') -- positional alignment, not date-keyed.
- SS <-> SPA (prop-002): 224/224 (28 days x 8 tenders) after re-parsing past SPA's
  5-row banner ('Printed On:...', a filter description). Never should have blocked.
- AMEX (prop-003): 28/28. MBB's Feb total sits in a row dated 2026-03-01
  ('1-Mar-26' display) -- posting-day-after-close convention, not a new month.
  SUMMARY!J16 formula-refs the same cell directly; SPA's own transaction count
  corroborates. Filed this pattern mentally for anything else in MBB/SINOPAY
  dated one slot after its content block -- it recurred in prop-007's decode.

## The card family (prop-004 credit, prop-005 debit)
Composite match pre-diagnosis was 22/28 = 0.79, below the 0.9 bar for a
composite side (V1) -- correctly forced day-level diagnosis rather than a
false pass. card-credit's first attempt burned its diagnostic budget on the
6 divergent days without a confirmed cause (BUDGET_EXHAUSTED, re-dispatched).
card-debit found the real pattern from its own side: Feb 6/7/16's excesses
in one column are exact mirrors of a shortfall in the other -- the terminal
mis-keyed the tender type those three days. Committed as hyp-card-swap-netting;
card-credit's re-dispatch picked it up mid-run via the turn-boundary refresh
and closed the same three days independently. Feb 14 (+10.00 debit) and Feb 18
(+1.00 credit) are standalone genuine variances, not part of the pattern.
Feb 5 and Feb 11 do NOT net to zero on either side -- stayed open.

## TNG / wallet (prop-006)
Naive same-day match: only 15/28. Reverse lookup on the worst day (Feb 19,
missing 1,174.00) found SINOPAY's ALIPAY column, Feb 20 -- a wallet-family
settlement lag of one day. Generalized: SS.TNG(d) = SINOPAY.TnG(d) +
SINOPAY.Alipay(d+1) + SINOPAY.GrabPay(d). Holds for 26/28 days. Feb 5 and
Feb 11 again the exceptions -- same two days as the card family.

## Feb 5 / Feb 11 (cross-001)
All three tender families independently carry an unexplained statement excess
on the same two days: credit +521.00/+947.00, debit +253.00/+275.00, wallet
+962.00/+829.00 -- totals +1,736.00 and +2,051.00. Dispatched a full cross-tie
with every family's residuals and the whole case map. Re-scanned every money
column in the case (not just the three families) for a matching stray value --
nothing in scope (a coincidental 253.00 hit in MBB's 2024 history and a
handful of hits in the old CBSB-CIH/CR working tabs, all excluded by the
+/-35-day window and column-type scoping, V2). This is a real gap, not a
diagnosis failure -- escalated as TAXONOMY_GAP with the exact per-instrument
breakdown, not a vague "these don't match."

## CCR SUMMARY tab (prop-007, agent-initiated -- not on the original plan)
The profiler flagged E22/E13 on day one as a suspicious formula (comparing
the current month's in-transit block against December 2025's, not an
adjacent month) without being able to say whether that's intentional. Decoded
the four hardcoded month-end in-transit figures first (all check out against
MBB/SINOPAY's Feb 26-28 rows) -- then hit the wall on E22/E13's *intent*,
which isn't something case data can resolve. Parked, asked the human: it's a
copy-paste bug in the client's own workbook (Dec row referenced twice instead
of Jan then Feb). Recorded as a finding, not reconciled further. Picked up two
cosmetic issues in the same tab while there: A17 displays "Feb-25" (a year
typo, content is provably Feb-2026) and B19 (the CCARD row label) is blank.

## Findings (batched, cosmetic ones held for the session report per V5)
- CIH!L40 = #REF! (warning -- broken formula in the month-end rollup)
- CCR!SUMMARY!E22/E13 (warning at profiling time; now: confirmed client-file
  bug per the human's answer, no further action)
- CCR!SUMMARY!A17 "Feb-25" display typo (cosmetic)
- CCR!SUMMARY!B19 blank CCARD label (cosmetic)

## Hints
hint-001 (suppressive): ignore CV50 entirely -- reinforces the zero-activity
waiver already on plan-08. Shadow mode on: it'll still run in the background
every period and speak up if CV50 ever shows real activity again.

## Open at session close
- q-02 (Feb 5/11 excess): client checking with the outlet manager. plan-04/05/06
  stay tied_with_open_exception, not blocking session close (design.md S4.7 --
  open_exception is a terminal status, not a failure).
- ONLINETRANSFER still missing_document; re-opens automatically the moment a
  bank statement is filed against this case.

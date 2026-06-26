# Test Hypothesis — Design Sheet Arch vs Real Client Files

Hypothesis run: take the architecture in
[`design-sheet-extraction.md`](./design-sheet-extraction.md) (Part 1 fidelity read →
Part 2 AI relationship schema → Part 3 execution) and walk it, by hand, against three
real client workbooks. Goal: find where the **ind var → de var** model holds, where it
strains but survives, and where it should **refuse**.

Each case study is one workbook. Verdicts use the doc's tiers: 🟢 routine,
🟡 hard-but-doable, 🔴 out of scope (refuse, don't guess).

Files (all inspected with `openpyxl`, `data_only=True`):

1. `2024 Income & Expenses - as provided by client.xlsx`
2. `CREDIT CARD RECONCILITION 2026 - CBSB.xlsx`
3. `Sales Summary - Feb'26.xlsx`

---

# Case Study 1 — `2024 Income & Expenses`

Two sheets, small, accountant-hand-keyed. The classic `section_kv` shape.

## What's actually there

**`Income`** (A1:D9):

```
r1: YEAR | 2024
r2: INCOME TAX RETURN
r4: INCOME
r5:        | SOCIAL SECURITY      |   | 36400.40
r6:        | REAL ESTATE 1099     |   | 31530
r7:        | RENTAL INCOME        |   | 25163.22
r9:        | TOTAL                |   | 93093.62
```

**`Expenses`** (A1:D28):

```
r1: RENTAL PROPERTY
r2: Repairs, tools     |   | 1727
r3: Internet and TV    |   | 2234.77
 …
r13: Property Taxes    |   | 1769
r14:       | TOTAL RENTAL PROPERTY |   | 9519.94
```

## How the arch handles it

**Part 1 (fidelity):** clean — no merges, numbers stored as real numbers. Cell store
captures `D5=36400.4`, `A1="YEAR"`, etc. Trivial.

**Part 2 (schema):** here's the first real wrinkle — **the ind var label is split
across columns and the value column differs between the two sheets.**

- `Income`: item label sits in **col B** (`B5="SOCIAL SECURITY"`), value in **col D**.
  Col A holds a section banner (`A4="INCOME"`), col C is blank.
- `Expenses`: item label sits in **col A** (`A2="Repairs, tools"`), value in **col C**.

So the AI can't assume "keys in A, values in B." It must read the *column type
profiles* — find the text column and the numeric column per sheet — and set:

```json
{
  "sheet": "Income",
  "table_count": 1,
  "tables": [{
    "title": { "text_from_cell": "A4" },          // "INCOME"
    "ind_var": { "header_cells": [], "label": null },  // no header cell; labels are the rows themselves
    "de_vars": [ { "header_cells": [] } ],         // single unnamed amount column (D)
    "data_rows": ["B5","B6","B7"]
  }]
}
```

A subtlety: these sheets have **no column header row** — the row labels *are* the data,
and the value column is unlabelled. The schema's `header_cells: []` (empty stack) must
be allowed to mean "this axis has no header; use the title / a default de var name like
`amount`." Worth confirming the schema permits an empty stack.

**Part 3 (execution):** copies `B5→"SOCIAL SECURITY"`, `D5→36400.4`. The `TOTAL` rows
(`D9`, `D14`) are flagged `is_total` and fed to the arithmetic verifier:

- `36400.4 + 31530 + 25163.22 = 93093.62` ✓ matches `D9`.
- Expenses sum of D2:D13 = `9519.94` ✓ matches `D14`.

Both reconcile → high confidence the pairing is right.

## Tricky-but-doable / risks

- **Split label columns + shifting value column** — solved by type-profiling, not
  positional assumption. The AI's job, exactly as designed.
- **Floating-point total** `9519.939999999` — verifier must compare with a tolerance
  (`abs(diff) < 0.01`), not `==`. *This is a gap in the current design* — §5 says
  `assert result == total`; real sheets need epsilon comparison.
- **No header row** — needs the empty-`header_cells` convention above.

## Verdict: 🟢 → 🟡

Mostly routine, but two design refinements fall out: **(a) allow empty header stacks**
for headerless label columns, and **(b) the verifier needs float tolerance.** Both are
small and worth folding back into the spec.

---

# Case Study 2 — `CREDIT CARD RECONCILITION 2026 - CBSB`

Five sheets, wildly different shapes. This file is the stress test — it contains one
ideal case, two multi-layer-header cases, and one that should be **refused**.

## Sheet `CBSB - CIH` — 🟢 the textbook case

```
r1: DATE |   | GRAB MART | MBB | AMEX | TNG | ONLINE | VOUCHER | TOTAL
r3: 2024-04-01 | … all zero … | 0
r12: 2024-04-10 |   | 0 | 2239.9 | 0 | 98.5 |   |   | 2338.4
…706 daily rows…
```

This is exactly the ind var → de var model:

- **ind var** = `DATE` (header `A1`), data rows `A3…A706`.
- **de vars** = `GRAB MART, MBB, AMEX, TNG, ONLINE, VOUCHER` (single header layer,
  cells `C1…H1`).
- `TOTAL` (`I1`) is a per-row de var that the verifier can check: for each row,
  sum the payment de vars and assert it equals `TOTAL`. Row 12: `2239.9 + 98.5 =
  2338.4` ✓.

Schema is the clean depth-1 form. Part 3 walks 706 rows mechanically. **Works as
designed**, and the per-row TOTAL gives the verifier a check on *every* row, not just
subtotals.

Only watch-out: 700+ near-empty rows. The structural pre-pass should still profile
them as numeric/blank, and the executor must not choke on legitimately empty value
cells (a zero-sales day) — those are `0` or blank, *expected*, so this is where
"fail loud on empty" needs the nuance "empty is fine if the whole row is empty."

## Sheets `MBB MERCHANT STATEMENT` & `SINOPAY MERCHANT STATEMENT` — 🟡 multi-layer headers

This is the real-world version of design §2.4. `MBB` row 1 has **merged group
headers**:

```
merged: C1:E1 = "AMEX (AX)",  F1:J1 = "DEBIT CARD (...)",  L1:N1 = "CREDIT CARD"
row 2: (blank)
```

So `DATE` is the ind var and each payment group spans several sub-columns — a
2-layer header (group → sub-column). `SINOPAY` is the same but **wider**: 8 merged
groups (`ALIPAY, TnG, UPI, WeChat, GrabPay, Alipay+, Boost`), each spanning 3 columns
(`C1:E1`, `F1:H1`, …).

Confirmed from the cells: under `DEBIT CARD (DR)` (cols F–J) row 12 holds
`332.2 | 1.66 | 330.54 | 301.4 | 1.51` — i.e. gross / fee / net triples — but **row 2
is blank**, so those sub-columns have *no labels at all*. The grouping is real and
financially meaningful (gross vs fee vs net), yet unnamed.

How the arch copes:

- Part 1 records the `merged_span` for every group header — this is the load-bearing
  fidelity feature.
- Part 2 emits, per leaf column, a `header_cells` stack: `["C1"]` (the merged group
  anchor) — and **the second layer is blank**. So the de var name is just the group,
  and the leaf columns within a group are *indistinguishable by header*.

**This is the strain point.** The design assumes each leaf column gets a unique
composite name from its stack. Here the sub-columns under "AMEX (AX)" have **no
sub-header** — so three columns would all assemble to the de var name `"AMEX (AX)"`,
colliding. The arch must either:

- (a) disambiguate collisions with a positional suffix (`AMEX (AX) #1/#2/#3`), or
- (b) detect that sub-columns are unlabelled and flag for human naming.

Recommend **(b) flag** — and the confirmed gross/fee/net data above proves why:
silently inventing `#1/#2/#3` would risk labelling a *fee* as *net revenue*, a real
financial error, not a cosmetic one. This is a genuine design addition: **collision
handling for empty lower header layers.**

## Sheet `SUMMARY ` — 🔴 refuse

```
r2: 2025-12-01 |        | 1137.18 |
r3:            |        | 320.79  |
r5:            |        |         | 1520.79
r8: 2026-01-01 | AMEX   | 109.26  |
r9:            | DCARD  | 476.81  |
r12:           |        |         | 3415.38
r13:           |        |         |        | -1894.59
r16:           …a second block starts around column G/H…
```

Multiple stacked monthly blocks, with a **second independent table starting mid-sheet
(col G+)**, irregular subtotal/variance rows, sparse labels, and values drifting
across columns C/D/H/J by row. There is no consistent ind var axis — the "key" is
sometimes a date, sometimes a card name, sometimes nothing.

Per design Topic R1 (side-by-side independent tables) + ambiguous boundaries, the
correct behaviour is **refuse with reason**: *"multiple irregular table regions and
no consistent key axis; needs human structuring or split into separate sheets."*
Attempting it would produce confident-but-wrong pairings — the exact failure the trust
boundary exists to prevent.

## Verdict: mixed — and that's the point

| Sheet | Tier | Note |
|---|---|---|
| `CBSB - CIH` | 🟢 | Textbook ind→de var; per-row TOTAL verifier |
| `MBB MERCHANT STATEMENT` | 🟡 | 2-layer merged headers; **needs empty-sublayer collision handling** |
| `SINOPAY MERCHANT STATEMENT` | 🟡 | Same, 8 groups wide |
| `SUMMARY ` | 🔴 | Irregular multi-block; refuse |

The arch handles the well-formed daily ledgers cleanly and correctly refuses the messy
summary. The merchant statements expose one real missing piece: **what to do when a
header layer is blank and leaf-column names collide.**

---

# Case Study 3 — `Sales Summary - Feb'26`

One sheet, one big POS-export table — and the most de vars of any file.

## What's actually there

```
r1: Bill Summary (title)
r4: Printed On …
r5: Filters: (…)            ← metadata preamble, rows 1-6
r7:  | Business Date | Trans. Count | Guest Count | Gross Amount | Discount |
      Net Sales | Tax | … | Net Total | AIRASIA | ALIPAY | AMEX | BEEPIT | CASH | …
r8:  | Outlet: PA… (merged A8:AN8)          ← section banner
r9:  | 2026-02-01 | 30 | 49 | 2483 | 79.8 | 2403.2 | … | 2554.1 | 0 | 0 | 116.6 | …
…daily rows to r36…
r37: | Subtotal    | 691 | 1,143 | 62,087.00 | … | 63932.15
r38: | Grand Total | 691 | 1,143 | 62,087.00 | … | 63,932.15
```

40 columns wide (A:AN). Single header layer at row 7 with ~40 de vars: metrics
(`Trans. Count`, `Gross Amount`, `Net Sales`, `Net Total`) **plus** a long tail of
payment-method columns (`AIRASIA, ALIPAY, AMEX, … CASH …`).

## How the arch handles it

**Part 1 (fidelity):** captures the `A8:AN8` merge (the `Outlet:` banner) and — *crucial*
— the cell types. **Confirmed:** daily rows r9–r36 are real numbers (`E9 = 2483`, int),
but the `Subtotal`/`Grand Total` rows are **text** (`E37 = '62,087.00'`, a string with
embedded commas). So the same logical column is numeric in the body and text in the
totals — exactly the numbers-stored-as-text trap (design A7), and the fidelity read's
per-cell `type` is what surfaces it.

**Part 2 (schema):** mostly clean depth-1, with three things to get right:

1. **Skip the preamble (rows 1–6).** Title/printed-on/filters are not data. The
   structural pre-pass marks them as a text-only banner region; `title.text_from_cell`
   points at `A1` ("Bill Summary").
2. **The `Outlet: PA…` merged row 8** is a *section header*, not a data row — like
   design A2 sections. The ind var data starts at row 9.
3. **ind var = `Business Date`**, which sits in **column B, not A** (col A is blank).
   Again: type-profiling, not positional assumption.

```json
{
  "table_count": 1,
  "tables": [{
    "title": { "text_from_cell": "A1" },
    "ind_var": { "header_cells": ["B7"], "label": "Business Date" },
    "de_vars": [
      { "header_cells": ["C7"] },   // Trans. Count
      { "header_cells": ["E7"] },   // Gross Amount
      { "header_cells": ["G7"] },   // Net Sales
      …~40 de vars…
    ],
    "data_rows": ["B9","B10", … "B36"],
    "sections": [{ "header": "A8", "rows": ["B9"…"B36"] }]
  }]
}
```

**Part 3 (execution) + verifier:** copies ~28 days × ~40 de vars verbatim. Two strong
verifier checks fall out:

- **Subtotal/Grand Total reconciliation:** sum daily `Net Total` (col O) over r9–r36
  and assert it equals `Subtotal` r37 = `63932.15`. Also `Subtotal == Grand Total`.
- **Cross-column identity per row:** the sheet implies `Net Total ≈ Net Sales +
  Charges − Adj`. The verifier *could* check this, but the design's verifier only does
  Total-row summation — cross-column arithmetic is **not** in scope. Flag as a possible
  future check, don't claim it.

**One real anomaly the arch would surface:** `r40` has a stray value `63932.19` sitting
alone in the Charges-amount column — `0.04` off the `63932.15` Grand Total. Because
every value carries provenance and totals are checked, this kind of orphan/mismatch
gets **flagged**, not silently absorbed. Good demonstration of the guardrail earning
its keep.

## Tricky-but-doable / risks

- **Metadata preamble + mid-table section banner** — both handled as non-data regions,
  but the pre-pass must reliably tell "banner text row" from "header row." 6 preamble
  rows + a merged section row is more chrome than the design's examples show.
- **ind var not in column A** — type-profiling required (recurring theme across all 3
  files — worth elevating to a first-class design principle).
- **Totals stored as text** (`'62,087.00'`, confirmed) — the `is_total` verifier must
  strip commas and parse back to a number to compare against the numeric daily sum, and
  raise a numbers-stored-as-text data-quality flag (design A7).
- **40 de vars** — large but flat; no structural problem, just a wide schema.

## Verdict: 🟡 hard-but-doable

The core table is clean depth-1 ind→de var. The difficulty is all *framing*: stripping
6 preamble rows, treating the merged outlet banner as a section, and finding the ind var
in column B. The arch's pre-pass + provenance + total-reconciliation handle it, and the
`r40` orphan shows the verifier catching a real discrepancy.

---

# Cross-cutting findings — what the test taught us

Running the three files surfaced **five concrete design refinements** not obvious from
the synthetic examples:

1. **Type-profiling over positional assumption is mandatory.** In all three files the
   ind var / value columns were *not* in A/B — Income labels in B, Expenses in A, Sales
   date in B. The AI must locate axes by column type profile, never by fixed position.
   → Elevate to a stated Part 2 principle.

2. **Empty header stacks must be legal.** Income/Expenses have no header row; the value
   column is unnamed. `header_cells: []` must mean "no header — use title or default
   `amount`."

3. **Collision handling for blank lower header layers.** MBB/SINOPAY merchant statements
   have merged group headers with *unlabelled* sub-columns → multiple de vars assemble to
   the same name. Recommend **flag for human naming**, not auto-suffixing.

4. **Verifier needs float tolerance.** `9519.939999999 == 9519.94` fails exact equality.
   The spec's `assert result == total` should be `abs(diff) < epsilon`.

5. **"Fail loud on empty" needs nuance.** A zero-sales day (CBSB-CIH) is a legitimately
   empty/zero value cell, not an error. Empty is an error only when a value was *expected*
   for that row — i.e. the rest of the row has data.

**Bottom line:** the architecture held up well. 1 of 3 files was fully routine on its
main sheets (CBSB-CIH), all three had at least one cleanly-extractable table, the messy
`SUMMARY` sheet was correctly a **refuse**, and the trust boundary + verifier caught a
real `0.04` discrepancy in the Sales file. The five refinements above are small and
should be folded into `spec-sheet-extraction.md` and the ADR.

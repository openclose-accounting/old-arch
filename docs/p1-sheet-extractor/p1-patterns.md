# Excel Sheet Patterns

Observed structural patterns in real accounting and POS Excel files.
Each pattern describes a recurring layout problem that affects extraction.
**Read this file before making any fix.** If your fix touches an existing pattern,
re-read the full entry to avoid undoing a past solution.

Format per entry:

- **Problem** — what goes wrong during extraction
- **Description** — why it happens structurally
- **Examples** — 2 real examples from actual input files (cell addresses + values)
- **Solution log** — what was tried in order
- **Current solution** — what is in place today and exactly where in the code

---

## First Principles for Fixing Patterns

These rules come from the mistakes made in the first iteration. Every rule below maps
to a real failure we hit. Read them before writing a single line of fix code.

---

### Rule 1 — The AI cannot see values. Never ask it to judge values.

The AI only receives the structural summary from the prepass — column types, anchor
addresses, merged spans. It never sees what is inside a cell. Any prompt rule that
asks the AI to distinguish "blank cell" from "meaningful cell", "metadata label" from
"section header", or "total row" from "data row" based on the *content* of cells is
asking it to make a judgment it structurally cannot make reliably.

**Mistake this fixes:** We added the prompt rule "if the ind_var cell is blank, use
the adjacent text cell instead." The AI was inconsistent across runs because it could
not inspect A14 to know it was a space. The same pattern produced different schemas
on different runs.

**Rule:** If a fix requires knowing the actual value of a cell, the fix belongs in
**Part 1** (fidelity read) or **Part 3** (executor), not in the AI prompt.

---

### Rule 2 — Enrich the prepass signal; let the AI apply rules against lists.

The AI is reliable at following explicit structural rules ("do not pick a title from
`dimension_labels[]`"). It is unreliable at heuristic reasoning ("this looks like a
metadata label"). The correct approach is: write code in the **prepass** to detect
the structural pattern and emit a named list in the summary. Write a **hard rule**
in the prompt against that list. Two parts, always together.

**Mistake this fixes:** The first attempt at P-01 was a prompt soft preference
("prefer the section header, ignore YEAR/DATE-looking cells"). The AI followed it
sometimes. Adding `dimension_labels[]` to the prepass summary + a hard exclusion
rule in the prompt made it deterministic.

**Rule:** A prompt rule without a corresponding prepass signal is a soft preference.
A prepass signal without a prompt rule is invisible to the AI. You need both.

---

### Rule 3 — No magic numbers. Thresholds must be topology-based, not count-based.

Thresholds like "≤ 3 cells in the row" or "adjacency ≤ 1 column" are tuned to the
sheets we have seen. They will silently fail on any sheet where the pattern manifests
with 4 cells or a 2-column gap. When you write a detection heuristic, ask: "does
this threshold describe the structure of the pattern, or does it describe the specific
file I am looking at?"

**Mistake this fixes:** The `dimension_labels` detection in the prepass uses ≤ 3
cells and adjacency = 1. These came from mike-a's `A1="YEAR ", B1=2024` layout.
A different template with `A1="TAX YEAR", C1=2024` (gap of 2) would not be caught.

**Rule:** Express detection conditions in terms of topology — what is above/below
this row, what column types surround this cell, does this row have data rows beneath
it in the same column — not in terms of numeric counts from one specific file.

---

### Rule 4 — Deterministic code beats probabilistic AI for structural checks.

When you can write a deterministic code check that is always correct, prefer it over
a prompt rule. Prompt rules are soft — the AI may ignore them under pressure from
other context in the prompt, or simply be inconsistent across runs with the same
input. Code is hard — it either runs or it does not.

**Mistake this fixes:** P-02 blank-key fallback. We first tried a prompt rule
("use the adjacent text cell if the ind_var is blank"). The AI was inconsistent.
The Part 3 executor deterministic scan always substitutes correctly, because at
execution time the full cell store is available and the check is value-based.

**Rule:** Prompt rules are for structural judgments the AI is uniquely suited to
make (which rows form a table, what is the title of this section). Mechanical
value-based checks (is this cell blank? does this cell contain a formula?) belong
in Part 1 or Part 3 code.

---

### Rule 5 — Fix the signal at the right phase. Know which phase owns what.

The pipeline has four phases with clear ownership:


| Phase            | Owns                                          | Can see values?     |
| ---------------- | --------------------------------------------- | ------------------- |
| Part 1 fidelity  | Raw cell read, formula eval, type detection   | Yes                 |
| Part 2 prepass   | Structural classification, named signal lists | No (by design)      |
| Part 2 AI schema | Table structure prediction                    | Only the summary    |
| Part 3 executor  | Schema interpretation, value copying          | Yes                 |
| Part 4 clean     | Lossy presentation projection                 | Only extracted rows |


A fix in the wrong phase creates fragility. Part 4 fixing something that Part 3
should have caught means Part 4 is now load-bearing for correctness, not just
presentation. Part 3 fixing something the prepass should have signalled means
the executor now contains structural logic that belongs upstream.

**Mistake this fixes:** P-02 blank-key was initially "fixed" by having Part 4 strip
whitespace. Part 4 only sees the row dict — it cannot scan the cell store for a
fallback label. The fix had to move to Part 3 where the cell store is available.

**Rule:** Before writing a fix, decide which phase owns the information required
to make the fix correctly. Put the fix there.

---

### Rule 6 — Test a fix with multiple AI runs before marking it solved.

The AI is non-deterministic. A fix that works on one run may fail on the next. A
prompt rule that "fixes" the output in run 1 may produce a different wrong schema
in run 2 because the AI weighted a different part of the context. A fix is only
stable when either: (a) it is a code fix that does not involve the AI, or (b) the
prompt rule is paired with a prepass structural signal that constrains the AI's
choice space (Rule 2).

**Mistake this fixes:** P-10 de_var overlap. We added the note "de_var header_cells
indicate the column header, not the row label" and observed it working — then saw
all-null values on the next run because the AI still picked the wrong cells. Two more
prompt iterations were needed before the prohibition + `[]` escape together stabilised.

**Rule:** If a fix is a prompt rule only, run it at least 3 times and compare schemas
before marking it solved. If schemas differ across runs, the fix is not stable.

---

### Rule 7 — Patterns interact. Check all related patterns before fixing one.

The patterns in this file are not independent. P-02 (blank key) and P-03 (total in
different column) always appear together in the same row. P-05 (numbers stored as
text in Subtotal) and P-06 (Grand Total row mistaken for header) coexist in the same
sheet footer. Fixing one without knowing the other exists can silently break the
other's fix, or produce a fix that only works when both patterns are present.

**Mistake this fixes:** The prompt rule for P-03 (TOTAL in different column → separate
one-row table) assumes the blank-key fallback (P-02) will rescue the row key. If P-02
were removed or changed, P-03's output would regress to `"(A14)": value`.

**Rule:** Before fixing any pattern, search this file for patterns that share the
same rows, columns, or rows. List them in your fix's solution log. If the fix
changes how those rows/cells are handled, verify the related pattern's current
solution still holds.

---

### Rule 8 — Preserve the trust boundary. AI emits coordinates, code reads values.

Every fix must be evaluated against ADR 1.1: the AI outputs cell addresses only,
never values. A fix that causes the AI to carry a value (even implicitly — like
picking a column name from a cell's formatted content) violates this boundary and
introduces hallucination risk.

**Mistake this would fix (potential):** If we tried to fix P-06 (Grand Total row
used as header) by asking the AI to "use the column header names from row 7" — the
AI would be emitting text values it read from the summary, not coordinates. This
is a trust boundary violation. The correct fix is to give the AI a `footer_rows[]`
list from the prepass (coordinates) and tell it to exclude those from header candidates.

**Rule:** Any fix where the AI emits or reasons about cell *content* rather than
cell *addresses* is a red flag. The fix should be restructured so the AI emits a
coordinate, and code reads the content at that coordinate.

---

### Decision tree: how to fix a new pattern

```
New pattern found
│
├─ Does fixing it require knowing actual cell values?
│   ├─ YES → fix in Part 1 (if it's about reading the file) or
│   │         Part 3 (if it's about interpreting the schema against the store)
│   │         Do NOT put this in a prompt rule.
│   └─ NO  → it is a structural fix
│               │
│               ├─ Can the prepass detect it deterministically from cell structure?
│               │   ├─ YES → add a named list to the prepass summary (Rule 2)
│               │   │         add a hard prompt rule against that list (Rule 2)
│               │   │         no thresholds based on counts from specific files (Rule 3)
│               │   └─ NO  → prompt rule only (weakest fix, must test ≥3 runs, Rule 6)
│               │
│               └─ Does this fix interact with an existing pattern? (Rule 7)
│                   └─ YES → verify the existing fix still holds after your change
│
└─ Does the fix cause the AI to reason about cell content (values)?
    └─ YES → restructure: prepass detects structurally, AI applies rule to coordinates
             (Rule 8 — trust boundary)
```

---

## P-01 — Dimension/metadata cell mistaken for table title

### Problem

The AI picks a metadata label cell (e.g. "YEAR") as the table title instead of the
real section header (e.g. "INCOME"), producing the wrong key in the clean output.

### Description

Some sheets start with a sparse 1–2 cell row that labels a document-level dimension:
tax year, report date, branch name. This row sits above the real section header and
above the data block. To the AI it looks like a title candidate because it is the
first text cell on the sheet. But it is metadata — it describes the document, not the
table below it. The real title is one or more rows lower, directly above the data.

The structural signature: a text cell in a row with very few populated cells, where
the only other cell in that row is numeric (the actual year/period value).

### Examples

**Example 1 — mike-a.xlsx, sheet "Income"**

```
A1 = "YEAR "        type=text   ← mistaken for title
B1 = 2024           type=number ← the actual year value
A2 = "INCOME TAX RETURN WORKSHEET"  (informational subtitle, also sparse)
A4 = "INCOME"       type=text   ← real table title, 3 rows lower
B5 = "SOCIAL SECURITY"  ← first data row
D5 = 36400.40
```

The AI saw "YEAR " at A1 as the first text anchor and picked it. The correct title
"INCOME" at A4 is structurally below and directly above the data rows — but without
any signal to distinguish them, the AI guessed wrong.

**Example 2 — chua-b.xlsx, Sheet1** (would-be failure case)

```
A1 = "Bill Summary Listing"   ← report name (1-cell row)
A4 = "Printed On: 6/3/2026 2:36 PM"   ← report timestamp
A5 = "Filters: (Business Date from 1/2/2026 to 28/2/2026"
A8 = "Outlet: PAVILION-Harriston Chocolatier Cafe"   ← real table title
B7 = "Business Date"   ← column header row
B9 = 2026-02-01   ← first data row
```

A1 is a report name with no adjacent numeric, so it was not detected as a dimension
label — the AI correctly skipped it. But this shows the risk: if A1 had been "YEAR"
with B1=2024, it would have failed exactly as in Example 1.

### Solution log

1. **Prompt soft preference** — "prefer the first text row directly above the data
  block; ignore cells that appear to label a numeric value." Inconsistent: AI still
   picked A1 across multiple runs because it appeared earlier in the sheet.
2. **Two-part fix (current)** — prepass detects `dimension_labels` (text cell in a
  row with ≤ 3 populated cells where another cell in the same row is numeric and
   adjacent by ≤ 1 column). These are passed to the AI as an explicit exclusion list.
   Prompt says: "Do NOT pick a title from `dimension_labels`."

### Current solution

- `part2_prepass.py` → `build_summary()`: populates `dimension_labels[]`
- `part2_schema.py` → `_SYSTEM` prompt: hard exclusion rule referencing that list
- **Known fragility**: thresholds ≤ 3 cells and ≤ 1 column adjacency are tuned to
mike-a. A metadata row with 4 cells, or text 2 columns from its number, would not
be detected. See ADR 15.1.

---

## P-02 — Blank ind-var cell with label in an adjacent column

### Problem

A TOTAL or summary row has a space/blank in the expected ind_var column and the
actual visible label in the next column over. The extracted row key becomes blank,
producing `"(A14)": 9519.94` instead of `"TOTAL RENTAL PROPERTY EXPENSES": 9519.94`.

### Description

In some accounting templates the TOTAL row's label is typeset to be visually offset
from the line items — the label is in column B even though all line items have their
labels in column A. The cell in column A (A14) contains a single space `" "`, not
empty, so openpyxl reads it as type=text value=" ". The AI sees A14 as a valid
text_anchor_cell and uses it as the data_row address. At execution, the key resolves
to a whitespace string. Part 4 strips it and falls back to the cell address.

### Examples

**Example 1 — mike-a.xlsx, sheet "Expenses"**

```
A2  = "Repairs, tools and parts"   ← line items in column A
A3  = "Internet and TV"
...
A13 = "Property Taxes "
A14 = " "   type=text val=" "      ← single space — NOT empty
B14 = "TOTAL RENTAL PROPERTY EXPENSES"   ← the real label
C14 = (blank)
D14 = 9519.94   type=number   formula="=SUM(C2:C13)"
```

A14 is `" "` (space), B14 has the label. Line item values are in column C, TOTAL is
in column D — a different column. Both the blank key and the shifted value column are
part of this pattern.

**Example 2 (hypothetical, generalised)**
A trial balance may have:

```
A20 = " "  (blank spacer)
B20 = "NET ASSETS"
C20 = 450000
```

Same pattern: column A is the ind_var, but the label lives in B.

### Solution log

1. **Prompt rule** — "If a row's ind_var address is blank or whitespace, prefer the
  nearest adjacent text cell as the data_row address instead." AI was inconsistent
   — it cannot see cell values, so it cannot know A14 is a space vs. meaningful text.
2. **Part 3 deterministic fallback (current)** — after the executor resolves the key
  cell, if `key_cell.value` is None or whitespace-only, scan all other cells in the
   same row for the first populated text cell and substitute it as the key. A warning
   is appended to the table.

### Current solution

- `part3_execute.py` → `_run_table()`: blank-key scan immediately after key_cell is
resolved. Scans by address sort order (A→Z), picks first populated text cell.
- **Known fragility**: "first in address sort order" means leftmost, not nearest.
In a row with multiple text cells, the leftmost wins even if farther. See ADR 16.1.

---

## P-03 — TOTAL row value in a different column from line item values

### Problem

The TOTAL row's numeric value is in a different column from all the line item values.
The executor's derivation model (key row + de_var column = value cell) reads the
wrong cell and returns null or the wrong number.

### Description

The executor derives value cells as (data_row's row number) × (de_var's column).
If line items have values in column C but the TOTAL is in column D, the de_var is
defined for column C (where all real data lives) and the intersection with the TOTAL
row returns C14 which is blank — not D14 where the actual total is.

This pattern coexists with P-02: the blank ind_var cell (A14) and the shifted TOTAL
column (D instead of C) are usually in the same row.

### Examples

**Example 1 — mike-a.xlsx, sheet "Expenses"**

```
A2:A13  line item labels in column A
C2:C13  line item amounts in column C   ← de_var column
A14 = " "  B14 = "TOTAL RENTAL PROPERTY EXPENSES"
D14 = 9519.94   formula="=SUM(C2:C13)"   ← TOTAL is in column D, not C
```

If the schema puts the TOTAL as a data_row in the same table as A2:A13, the executor
looks for D's value at C14 (blank). If it makes a separate table for row 14, the
de_var needs to point at column D — different from the parent table's column C.

**Example 2 — chua-b.xlsx, Sheet1, Subtotal row (row 37)**

```
Columns C–N (row 7 headers: Trans. Count, Guest Count, Gross Amount Excl., ...)
  → row 37: C37="691", D37="1,143" etc. — stored as TEXT, not numbers
Column O7 = "Net Total", O37 = 63932.15 — stored as NUMBER
Columns P–AN: payment methods
  → some stored as number (O37, R37, T37...), some as text "0.00"
```

The Subtotal row is in column B (B37="Subtotal") with values spread across C–AN.
Some of those values are text-typed numbers, some are real numbers — inconsistent
across columns. The AI could not include the full SUBTOTAL in the parent table because
the parent table's de_vars are defined for column types from the data rows.

### Solution log

1. **AI prompt rule (current)** — "If a TOTAL/SUBTOTAL row's value is in the same
  column as the de_var data, include it in the parent table as a data_row. If it is
   in a different column, create a separate one-row table for it. Use the most
   meaningful non-blank text cell in that row as the data_row address."
2. **Part 4 promotion (current)** — a one-row titleless table is promoted to sheet
  level: the row key becomes a direct entry in the sheet namespace. This cleans up
   the display, but the content of the row must still be extracted correctly.

### Current solution

- AI prompt rule in `part2_schema.py` → `_SYSTEM`: TOTAL in same column → include
  in parent table; TOTAL in different column → separate one-row table
- `part4_clean.py` → `project_sheets()`: single-row titleless table promotion
- `part2_prepass.py` → `trailing_anchor_cells[]`: text cells in a date-keyed column
  that appear after the last period_anchor in that column AND have at least one real
  number cell in the row. These are included in the parent table's `data_rows` (B37
  Subtotal in chua-b). Rows with NO real number cells are excluded (see P-06).
- Prompt rule: "if a trailing_anchor_cell is in the same column as the ind_var,
  INCLUDE it in that table's data_rows — do NOT create a separate table for it."
- **Fixed 2026-06-27**: chua-b Subtotal (B37) now correctly included in main table
  with all 38 de_vars. Grand Total row (row 38) excluded via display_footer_rows.

---

## P-04 — Formula cell with no cached value (=SUM)

### Problem

A TOTAL cell contains a `=SUM(range)` formula but openpyxl's `data_only=True` pass
returns `value = None`. The extracted total is `null` in the output even though the
correct value is computable from the cells in the range.

### Description

When an `.xlsx` file is generated programmatically (via Python openpyxl, a POS
export, or a report builder) rather than saved interactively in Excel, the formula
evaluation cache is often not populated. openpyxl's `data_only=True` read returns
`None` for these cells. The formula text is readable in the `data_only=False` pass.

### Examples

**Example 1 — mike-a.xlsx, sheet "Income"**

```
D9 = 93093.62   formula="=SUM(D5:D8)"
```

Without the post-pass fix: `data_only=True` returned `None` for D9 because the
file was saved without refreshing the formula cache. The formula text was available
in the `data_only=False` pass. Range D5:D8 = 36400.40 + 31530 + 25163.22 + 0 = 93093.62.

**Example 2 — mike-a.xlsx, sheet "Expenses"**

```
D14 = 9519.94   formula="=SUM(C2:C13)"
```

Same situation: D14 had no cached value. The sum of C2:C13 =
1727 + 2234.77 + 652.18 + 843.38 + 351.61 + 70 + 545 + 337 + 45 + 337 + 608 + 1769
= 9519.94. Also note: D14 is in column D while line item data is in column C (P-03).

### Solution log

1. **Post-pass evaluator (current)** — after the dual openpyxl read, a third pass
  finds cells with `value == None` and a formula matching `=SUM(ColRow:ColRow)`.
   Sums the referenced cells from the cell store, snaps to 2 decimal places if
   floating-point drift is the only difference.

### Current solution

- `part1_fidelity.py` → `_eval_sum_formulas()` called at the end of `read_sheet()`
- Regex: `^=SUM\([A-Z]+\d+:[A-Z]+\d+\)` — rectangular range only
- **Known limitation**: does not handle `=SUM(A1,B1,C1)` (comma list),
`=SUM(A1:C1,E1)` (union), `=SUBTOTAL(9, range)`, cross-sheet refs, or arithmetic
like `=A1+B1`. Those cells remain `null`.

---

## P-05 — Numbers stored as text in summary/total rows

### Problem

Cells in Subtotal or Grand Total rows have `type=text` and contain formatted number
strings like `"691"`, `"1,143"`, `"62,087.00"`. The prepass classifies them as text
anchor cells, the executor cannot add them to numeric de_vars, and they are silently
dropped from the extraction.

### Description

POS and report-export files often emit summary rows where some columns have true
numbers and others have text-formatted numbers (because the export software formats
them for display and stores the string). The split is inconsistent — in the same
Subtotal row, payment method columns with non-zero totals may be stored as real
numbers while columns with zero or smaller values are stored as text strings
`"0.00"`, `"1,143"`, etc.

### Examples

**Example 1 — chua-b.xlsx, Sheet1, row 37 (Subtotal)**

```
B37  = "Subtotal"            type=text   ← row label
C37  = "691"                 type=text   ← Trans. Count stored as text
D37  = "1,143"               type=text   ← Guest Count stored as text
E37  = "62,087.00"           type=text   ← Gross Amount stored as text
O37  = 63932.15              type=number ← Net Total stored as real number
R37  = 1478.6                type=number ← AMEX as real number
T37  = 8637.45               type=number ← CASH as real number
P37  = "0.00"                type=text   ← AIRASIA as text (zero)
Q37  = "0.00"                type=text   ← ALIPAY as text (zero)
```

The same row has 12 text-typed numbers (C–N, P–Q) and 9 real numbers (O, R, T, V,
Z, AA, AC, AH, AL). The AI's Subtotal table only captured the 9 real numbers.

**Example 2 — chua-b.xlsx, Sheet1, row 38 (Grand Total)**

```
B38  = "Grand Total"         type=text
C38  = "691"                 type=text
O38  = "63,932.15"           type=text   ← ALL values in this row are text
R38  = "1,478.60"            type=text
T38  = "8,637.45"            type=text
```

Row 38 is the Grand Total: an all-text duplicate of row 37. Every value is a
formatted text string — none are real numbers. The AI set the Subtotal table's
de_var header_cells to row 38, getting formatted strings as column names (P-06).

### Solution log

1. **Two-part code fix (current)** — (a) `part2_prepass.py` `_profile()` now counts
  `is_text_number=True` cells as type "number" so mixed Subtotal columns profile as
   `all_numeric` not `mixed`. (b) `part3_execute.py` `_run_table()` now calls
   `_to_number()` on any value cell with `is_text_number=True`, promoting it from
   a string like `"1,143"` to the float `1143.0`.

### Current solution

- `part2_prepass.py` → `_profile()`: `is_text_number` cells count as "number" type
- `part3_execute.py` → `_run_table()`: `_to_number()` called on `is_text_number` cells
- `_to_number()` strips commas and currency symbols, casts to float
- **Fixed 2026-06-27**: all 38 de_var columns in chua-b Subtotal row now extracted
  with correct float values

---

## P-06 — Grand Total row mistaken for column header row

### Problem

The AI uses a Grand Total / repeat-summary row as the de_var header row for a
Subtotal table, causing column names to be formatted number strings instead of
the real text column names from the actual header row.

### Description

Some POS export formats emit two footer rows: a Subtotal row (mix of real numbers
and text-formatted numbers) followed by a Grand Total row (all values as formatted
text). The Grand Total row visually resembles a header row because it is text-typed
and spans all columns — the same structure as the real header row. When the AI
creates a separate table for the Subtotal row, it needs a header row. It should use
the real header (row 7 in chua-b), but it sees the Grand Total row (row 38) as a
nearby, parallel, all-text row and uses that instead.

### Examples

**Example 1 — chua-b.xlsx, Sheet1**

```
Row 7:  B7="Business Date"  C7="Trans. Count" ... O7="Net Total" R7="AMEX" ...
        ← REAL column headers (type=text, column names)

Row 37: B37="Subtotal"  C37="691"  D37="1,143" ... O37=63932.15  R37=1478.6
        ← Subtotal: mixed text/number types

Row 38: B38="Grand Total"  C38="691"  D38="1,143" ... O38="63,932.15" R38="1,478.60"
        ← Grand Total: ALL text, formatted number strings
```

AI's Subtotal table schema:

```
de_vars: [ {header_cells: ["O38"]}, {header_cells: ["R38"]}, ... ]
```

O38 has value "63,932.15" (text), so column name becomes `"63,932.15"`.
Correct would be: `{header_cells: ["O7"]}` → column name "Net Total".

**Example 2** (pattern generalisation)
Any POS or financial report that has:

- Row N: real column headers (text)
- Rows N+x: data rows
- Row N+x+1: Subtotal (mixed text/number)
- Row N+x+2: Grand Total (all text, repeating subtotal values as formatted strings)

The Grand Total row is structurally indistinguishable from a header row by type
alone — both are all-text, both span the same columns.

### Solution log

1. **Two-part fix (current)** — (a) Prepass detects `display_footer_rows[]`: row
  numbers after the last period_anchor that have NO real number cells anywhere in
   the row. These are all-text display duplicates. (b) Prompt rule: "Do NOT use any
   cell from a display_footer_row as a data_row, title, or de_var header."
2. **Prompt rule for header ordering** — "de_var header_cells MUST come from rows
  whose row number is LESS THAN the row number of the first entry in data_rows."
   Prevents any row at or below the data from being used as a header source.

### Current solution

- `part2_prepass.py` → `display_footer_rows[]`: row numbers after the last
  period_anchor with no real number cells
- `part2_schema.py` → `_SYSTEM` prompt: two rules — (1) ignore all cells from
  `display_footer_rows`; (2) de_var headers must be above the first data_row
- **Fixed 2026-06-27**: Grand Total row (row 38) no longer produces spurious tables
  or incorrect column names. chua-b now outputs 1 table, 29 rows, 38 de_vars.

---

## P-07 — Date cells as ind_var keys (period-keyed table)

### Problem

Tables keyed by date (each row = one day/month/period) have date-typed or
date-string-typed cells as the ind_var. Two sub-problems: (a) the prepass may not
include them in `text_anchor_cells`, causing the AI to refuse; (b) dates serialise
with a spurious time suffix `00:00:00` in the clean output.

### Description

Two distinct ways dates appear as row keys:

**Sub-type A — True date cells** (openpyxl type=date):
The cell is formatted as a date in Excel. openpyxl returns a Python `datetime`
object. Serialised to string it becomes `"2026-02-01T00:00:00"` or
`"2026-02-01 00:00:00"`. The prepass tracks these in `period_anchors[]`, not
`text_anchor_cells[]`.

**Sub-type B — Date strings stored as text** (openpyxl type=text):
The cell contains a JavaScript-style date string:
`"Tue Apr 09 2024 08:00:00 GMT+0800 (Malaysia Time)"`. openpyxl sees it as text.
It appears in `text_anchor_cells[]`, but a human readable it looks like a date.

### Examples

**Example 1 — chua-b.xlsx, Sheet1 (Sub-type A — true date cells)**

```
B7  = "Business Date"     type=text    ← column header
B9  = 2026-02-01T00:00:00  type=date   ← first data row
B10 = 2026-02-02T00:00:00  type=date
...
B36 = 2026-02-28T00:00:00  type=date
```

Clean output key: `"2026-02-01 00:00:00"` — time suffix is noise.
The prepass puts B9–B36 in `period_anchors[]`. The AI was previously refusing
because the prompt said data_rows must be in `text_anchor_cells`.

**Example 2 — chua-a.xlsx, SINOPAY MERCHANT STATEMENT (Sub-type B — date strings)**

```
A1  = "DATE"               type=text   ← column header
A10 = "Tue Apr 09 2024 08:00:00 GMT+0800 (Malaysia Time)"   type=text
A11 = "Wed Apr 10 2024 08:00:00 GMT+0800 (Malaysia Time)"   type=text
```

These are text cells with JS-format date strings. They appear in `text_anchor_cells`
so the AI does not refuse. But the clean output key is the full JS date string —
ugly and inconsistent with Example 1's ISO format.

### Solution log

1. **Sub-type A (current fix, ADR 19.1)** — prompt updated: "data_rows may reference
  `period_anchors` (date cells) in addition to `text_anchor_cells`." AI no longer
   refuses date-keyed tables.
2. **Time suffix `00:00:00` (unresolved)** — Part 4 gets the key as a string from
  Part 3. The string has `00:00:00` because Python `datetime.isoformat()` includes
   it for date-only values. Not yet stripped.
3. **Sub-type B JS date strings (unresolved)** — keys look like
  `"Tue Apr 09 2024 08:00:00 GMT+0800 (Malaysia Time)"`. Not normalised to ISO.

### Current solution

- `part2_schema.py` → `_SYSTEM` prompt: period_anchors are valid data_row sources
- `part4_clean.py` → `_project_table()`: regex `_MIDNIGHT_RE` strips `T00:00:00`
  and ` 00:00:00` suffixes from date keys → `"2026-02-01 00:00:00"` becomes
  `"2026-02-01"` — **Fixed Sub-type A 2026-06-27**
- **Unresolved for Sub-type B**: JS date strings (`"Tue Apr 09 2024 08:00:00 GMT+0800..."`)
  not normalised — chua-a not yet tested due to ilmu.ai downtime

---

## P-08 — Report metadata rows at sheet top (non-data preamble)

### Problem

The first several rows of a sheet are report metadata — report name, print date,
filter description — not data. If the AI picks these as title or header candidates
it mis-scopes the table.

### Description

Report-export tools prepend a preamble before the actual column headers and data.
The preamble can include the report name, generation timestamp, and applied filters.
These rows have a very different structure (single long text spanning columns A–B,
no numeric neighbours) from real section headers, but they still appear in
`text_anchor_cells`.

### Examples

**Example 1 — chua-b.xlsx, Sheet1**

```
A1 = "Bill Summary Listing"              (report name)
A2 = ""                                  (blank)
A4 = "Printed On: 6/3/2026 2:36 PM"     (timestamp)
A5 = "Filters: (Business Date from 1/2/2026 to 28/2/2026" (filter string)
A6 = ""                                  (blank)
A8 = "Outlet: PAVILION-Harriston Chocolatier Cafe"  ← real table title
B7 = "Business Date"   C7 = "Trans. Count" ...      ← real column headers
B9 = 2026-02-01        ← first data row
```

Rows 1–6 are metadata. Row 7 is the column header row. Row 8 is the outlet title.
The AI correctly ignored rows 1–6 here, but only because A1 had no numeric neighbour
(P-01 dimension_label check did not fire) and the AI's general reasoning prevailed.

**Example 2** (pattern generalisation)
Any POS system report with a "Report Name / Date Range / Branch" header block above
the column headers. Common in retail POS (Lightspeed, Square, StoreHub).

### Solution log

1. **No explicit fix.** The AI has been handling this correctly through general
  reasoning — it looks for the most structured row (dense column headers) as the
   start of the data, and ignores sparse preamble rows above it.
2. **Risk**: if a preamble row coincidentally has the same structure as a section
  header (e.g. "Branch: KL CENTRAL" with a date in the next cell), the P-01 fix
   and the AI both may mis-fire.

### Current solution

No code fix. The AI handles this heuristically. The prepass does not explicitly
detect or flag preamble rows.

**Recommended next step**: the prepass could detect a "preamble block" as the
contiguous rows above the first dense column-header row (the row where ≥ 50% of
populated cells are text and they span multiple columns). Mark these rows in the
summary so the AI has an explicit signal, not just a heuristic guess.

---

## P-09 — Subtotal row split from parent table due to intervening blank rows

### Problem

A blank row in the middle of a data block causes the AI to split the table into two
fragments, treating the blank row as a table boundary. A separate split also happens
between the data and the TOTAL row if any blank or structural row separates them.

### Description

Accounting workbooks often use blank rows as visual separators inside a table (e.g.
between two expense categories). These blank rows are not table boundaries — they are
formatting. But to the AI, a blank row looks like the end of one table and the start
of another, because that is how truly separate tables often appear.

### Examples

**Example 1 — mike-a.xlsx, sheet "Expenses"**

```
A1  = "RENTAL PROPERTY EXPENSES"   ← section header
A2  = "Repairs, tools and parts"   C2  = 1727
A3  = "Internet and TV"            C3  = 2234.77
...
A7  = "Lawn Maint"                 C7  = 70
A8  = "Cleaning"                   C8  = 545      ← blank row formerly here?
A9  = "Other Maint"                C9  = 337
...
A13 = "Property Taxes "            C13 = 1769
A14 = " "   B14 = "TOTAL RENTAL PROPERTY EXPENSES"   D14 = 9519.94
```

Inspection shows no blank row in this file, but the AI had previously split this into
multiple fragments. The original issue was that A14=" " (a space) made row 14 look
like a blank row to the AI.

**Example 2** (pattern generalisation)
A P&L statement with a blank row between "Revenue" items and "Cost of Goods" items,
before a subtotal row — all within one logical table.

### Solution log

1. **Prompt rule (current)** — "A blank row inside what appears to be a single table
  should not cause a table split. Continue the table across blank rows if the
   column structure (ind_var in same column, de_vars in same columns) continues on
   the other side."

### Current solution

- AI prompt rule in `part2_schema.py` → `_SYSTEM`
- No code-level enforcement. The AI applies this heuristically.
- **Risk**: prompt rule is soft. If the AI decides a blank row is a true boundary
(which it sometimes is), there is no code fallback.

---

## P-10 — De-var header_cells reusing ind_var column (all-null values)

### Problem

The AI sets de_var `header_cells` to the same cells already used as `ind_var`
header_cells. The executor derives the value column from the de_var header's column
letter, resolves the same column as the keys, and returns null for every value.

### Description

When a table has no explicit column header row (a single-column value table with just
labels and one number per row), the AI struggles to find a valid de_var header. It
falls back to the most prominent text cells it can find — which are often the same
cells it already used for the ind_var. The executor does not detect this overlap and
silently reads the wrong column.

### Examples

**Example 1 — mike-a.xlsx, sheet "Income" (second AI run, after P-01 fix)**

```
A1  = "YEAR "   A2  = "INCOME TAX RETURN WORKSHEET"   A4 = "INCOME"
B5  = "SOCIAL SECURITY"   D5  = 36400.40
B6  = "REAL ESTATE 1099"  D6  = 31530
B7  = "RENTAL INCOME"     D7  = 25163.22
B9  = "TOTAL"             D9  = 93093.62
```

After fixing the title (P-01), the AI emitted:

```json
"ind_var":  { "header_cells": ["A2", "A4"] }
"de_vars":  [ { "header_cells": ["A2", "A4"] } ]   ← same cells!
```

Executor derived value column = A (from A2/A4). Values in column D were never read.
Every value was null.

**Example 2** (pattern generalisation)
Any table with a single value column and no column header label. The AI has no
"real" de_var header to point at, so it invents one from the nearest text cells.

### Solution log

1. **Prompt note** — "de_var header_cells indicate the column header, not the row
  label." Partial — AI sometimes still picked ind_var cells.
2. **Two-part prompt rule (current)** — (a) explicit prohibition: "de_var
  header_cells must point at cells in the VALUE columns, never at cells already
   used as ind_var header_cells"; (b) explicit escape: "when no column header exists,
   set header_cells: [] — the executor will infer the column from the data rows."

### Current solution

- AI prompt rules in `part2_schema.py` → `_SYSTEM`
- `part3_execute.py`: when de_var has empty header_cells, executor scans the first
data row for the first numeric cell not in the ind_var column and uses its column.
- Both rules are needed together: the prohibition alone causes a different bad pick;
the escape alone without the prohibition lets the AI pick ind_var cells as fallback.
See ADR 17.1.

---

## P-11 — AI misses de_var columns because they use "general" number format

### Problem

The AI only picks a subset of the actual value columns as de_vars. For example in
chua-b it extracted 9 de_vars when 38 were present. The missing columns had real
numeric data but used "general" Excel number format, which was filtered out of the
summary.

### Description

The prepass sends `number_format_groups` to the AI as a hint for which columns
contain numeric data. The code filters out the "general" format group to keep the
summary compact (most cells default to general, so the list would be enormous and
mostly noise). The unintended consequence: when most data columns use general format,
they disappear from `number_format_groups` entirely. The AI only sees the explicitly
formatted columns (currency, date) and uses those as its de_var column candidates —
silently ignoring all the others.

The AI is not misreading the summary. It is correctly reading an incomplete summary.
This is a Phase fix, not a prompt fix: the prepass is withholding the signal the AI
needs.

### Examples

**Example 1 — chua-b.xlsx, Sheet1 (38 value columns, only 9 detected)**

```
Columns C–N, P–Q, S, U, W, X, Y, AB, AD–AK, AM, AN:
  → real numeric data, number_format = "General"
  → EXCLUDED from number_format_groups in prepass summary

Columns O, R, T, V, Z, AA, AC, AH, AL (9 columns):
  → numeric data, number_format = "RM#,##0.00" (currency)
  → INCLUDED in number_format_groups.currency

AI saw only 9 columns in number_format_groups and mapped exactly 9 de_vars.
All 29 other value columns were invisible to it.
```

**Example 2** (pattern generalisation)

Any sheet exported by a POS or report builder where amounts are stored without
an explicit currency format (defaulting to General). A P&L with 10 columns all
in General format would produce 0 de_vars if `number_format_groups` is the only
signal.

### Solution log

1. **Root cause analysis**: the `k != "general"` filter in `build_summary()` was
  intended to reduce noise but accidentally made entire column sets invisible. The
   fix needed to be in the prepass, not the prompt — the AI cannot infer which
   columns have numbers if the summary doesn't tell it.
2. **`numeric_columns[]` signal (current)**: add a new prepass field — a sorted list
  of column letters that have at least one real number, date, or `is_text_number`
   cell. Prompt rule: "Use `numeric_columns` to identify ALL de_var columns. A column
   that appears in `numeric_columns` AND has a text_anchor_cell in the header row is
   a de_var column — map ALL of them."

### Current solution

- `part2_prepass.py` → `build_summary()`: populates `numeric_columns[]` — column
  letters with any real numeric cell (type=number, type=date, or is_text_number)
- `part2_schema.py` → `_SYSTEM` prompt: rule referencing `numeric_columns` —
  "do not rely solely on number_format_groups; map ALL columns in numeric_columns
  that have a header cell in text_anchor_cells"
- **Fixed 2026-06-27**: chua-b now extracts all 38 de_vars (was 9)

---

## P-12 — Dimension-label heuristic excludes legitimate repeated label:value rows

### Problem

The AI collapses a multi-row block of individually-labeled line items into a
single row, using the block's date/period anchor as the key and only the
*first* line item's value — every other row's label and value is silently
dropped.

### Description

P-01's `dimension_labels` heuristic flags any row with ≤ 3 populated cells
where a text cell sits adjacent (± 1 column) to a number — intended to catch
one-off metadata pairs like `"YEAR " | 2024`. The same shape also matches an
ordinary data row in a label:value table that has **no separate header row**
(each row is just `{period-anchor-or-blank, label, value}`, 2–3 cells). When
*every* row-label in a block gets excluded as a `dimension_label`, the AI has
no valid text-based row-key candidate left in that region. Per the system
prompt's documented fallback ("ind_var inferred from `period_anchors` in
column A"), it then uses the block's date anchor as the *sole* row key —
treating a whole multi-line block as if it were one row. This is a variant of
P-01 — same detector, different failure mode: P-01 is about picking the wrong
*title*; this is about the detector suppressing valid *data rows* wholesale.

### Examples

**Example 1 — chua-a.xlsx, sheet "SUMMARY ", Jan-26 block (rows 8–11)**

```
A8  = 2026-01-01 (date, block anchor)   B8  = "AMEX"   C8  = 109.26
                                         B9  = "DCARD"  C9  = 476.81
                                         B10 = "CCARD"  C10 = 2760.21
                                         B11 = "TNG"    C11 = 69.1
```

`dimension_labels` flagged **all four**: B8, B9, B10, B11 (each row has
exactly 3 populated cells with text adjacent to a number). With no valid
label left, the AI's schema used `data_rows: ["A8"]` — one row, keyed by the
date. Clean output: `{"2026-01-01": 109.26}`. DCARD + CCARD + TNG
(476.81 + 2760.21 + 69.1 = 3306.12) vanished entirely, along with their labels.

**Example 2 — chua-a.xlsx, sheet "SUMMARY ", Feb-25 block (rows 17–20)**

```
A17 = 2025-02-01 (date, block anchor)   B17 = "AMEX"  C17 = 477.13
                                         B18 = "DCARD" C18 = 134.32
                                                        C19 = 1078.25  (no label at all)
                                         B20 = "TNG"   C20 = 194.24
```

`dimension_labels` flagged B18 and B20, but **not** B17 — row 17 happens to
also contain `J17` (a value from an unrelated block at H16:J19 that shares the
same row numbers), pushing it to 4 populated cells and clearing the ≤ 3 gate
by coincidence. The AI's schema still used `data_rows: ["A17"]`, collapsing
the block to `{"2025-02-01": 477.13}` — DCARD, the unlabeled row 19, and TNG
(134.32 + 1078.25 + 194.24 = 1406.81) all vanished.

### Solution log

1. **Raise the cell-count threshold** — considered, rejected. Per Rule 3, a
  higher magic number just moves the failure to a block with one more column;
   it does not generalize.
2. **Require isolation, not just cell count (current)** — a (text, number)
  pair is only a `dimension_label` if it does **not** repeat: i.e. no other
   row within ± 1 of it has the same "text in column X, number in column X±1"
   shape. A pattern that recurs across ≥ 2 consecutive rows is structurally a
   data table, not a one-off metadata pair — regardless of how few cells any
   single row in it has. This is topological (repetition-based), not a count
   tuned to one file (Rule 3), and needs no prompt change since it only
   shrinks the `dimension_labels[]` list the AI already treats as an
   exclusion signal (Rule 2 — the existing hard rule against that list keeps
   working, the *input* to it just gets more accurate).

### Current solution

- `part2_prepass.py` → `build_summary()`: rows are grouped into contiguous
  blocks (a gap of ≥ 1 blank row splits two blocks); for every row, every
  adjacent (text_col, number_col) pairing is counted per block — including
  rows that don't themselves pass the ≤ 3-cell gate, so a missing label on
  one row or an unrelated extra cell on a neighbor doesn't hide the repeat.
  A row is only reported as a `dimension_label` if **all** of its adjacent
  pairings are non-repeating in their block (checking only the first match
  and `break`-ing, as a first pass did, can pick the one coincidental
  non-repeating pairing on a row that also has a real repeating one — fixed
  before landing).
- **Fixed 2026-07-04**: chua-a's SUMMARY sheet — `dimension_labels` went from
  `['B8','B9','B10','B11','B18','B20']` to `[]`. Verified mike-a's original
  P-01 case (`Income` sheet's `A1`) still correctly flagged — no regression.
- **Partially verified end-to-end, not fully resolved for this sheet**: after
  this fix, `DCARD`/`CCARD`/`TNG` now correctly extract as scalars
  (476.81 / 2760.21 / 69.1) — a real improvement over the pre-fix collapse.
  But the AI's resulting table split (one table for the date anchors, a
  separate table for the now-unlocked line-item labels, both with headerless,
  single-declared de_vars) surfaces a **new, distinct** problem — see P-16.
  Fixing P-12 was a precondition for reaching this sheet's data at all; fully
  correct extraction of this specific sheet needs P-16 as well.

---

## P-13 — Sparse allocation-matrix tables trigger false "missing value" warnings

### Problem

Extraction succeeds, but every legitimately-blank cell in a sparse
per-category matrix (one row per date, one column per category, e.g. payment
method) produces a `"missing value cell ... for key ..."` warning — thousands
of them on real bank/merchant-statement sheets — burying any warning that is
actually actionable.

### Description

`part3_execute.py`'s `_run_table()` computes `any_present` per row (line 99):
if *any* de_var in the row is non-null, every *other* null de_var in that row
gets a "missing value" warning. This is correct for a **dense multi-metric**
table (e.g. Budget/Actual — if one is present the other normally should be
too), but wrong for a **sparse allocation matrix**: a row where a transaction
happened via one payment channel and not the others is not an error, it's the
normal case, and it recurs on nearly every row. The one column that actually
is present on every row is usually a TOTAL/summary column, which is exactly
what trips `any_present` and fires warnings for every other, genuinely sparse,
column on that row.

### Examples

**Example 1 — chua-a.xlsx, sheet "CBSB - CIH" (702 rows, 7 de_vars)**

```
Row 1 headers: C1="GRAB MART" D1="MBB" E1="AMEX" F1="TNG" G1="ONLINE" H1="VOUCHER" I1="TOTAL"
Row 3:  A3=2024-04-01   I3=0        (C3..H3 all blank — zero-activity day)
```

`I3` (TOTAL) is present (value `0`, not null) → `any_present=True` for row 3 →
warnings fire for C3, D3, E3, F3, G3, H3 — six warnings for a day with
genuinely no transactions at all. This repeats for most of the 702 rows:
**1,110 warnings** total, nearly all "missing value" noise.

**Example 2 — chua-a.xlsx, sheet "MBB MERCHANT STATEMENT" (702 rows, 12 de_vars)**

Same shape, wider matrix (12 payment-method columns + total): **2,920
warnings**, of which only **1** is not a "missing value" line (a generic
structural note). The `CR` sheet (721 rows) produces **1,234** more of the
same. Three sheets, ~5,264 near-duplicate warnings — none of them flag an
actual extraction problem.

### Solution log

1. **Row-wise `any_present` (current, pre-existing)** — designed for dense
  multi-metric tables where blank-alongside-populated is the anomaly. Breaks
   down for sparse allocation matrices where blank-alongside-populated is the
   norm.
2. **Column-wise fill-rate gate (proposed)** — precompute, once per table
  across all `data_rows`, each de_var's fill rate (fraction of rows where it's
   non-null). Only emit "missing value" for a (row, column) pair when that
   **column's own fill rate is the majority case** (≥ 0.5) — i.e. a column
   that is normally populated being blank on this one row is the anomaly
   worth flagging; a column that's normally blank (like each individual
   payment channel here) being blank again is not. This is majority-based,
   not tuned to one file's column count (Rule 3), needs full cell-store access
   which Part 3 already has (Rule 5 — Part 3 owns value-aware checks), and
   touches no AI/prompt code at all (Rule 4/8 — pure deterministic fix).

### Current solution

- `part3_execute.py` → new `_fill_rates()`: computed once per table from
  `t.data_rows`, before the row loop — fraction of rows where each de_var
  column is non-null.
- `_run_table()`'s per-row loop: a blank cell only warns when the row has
  *some* data present (existing check) **and** that specific column's own
  fill rate is ≥ 0.5 (new). A column that's sparse across the whole table
  never triggers the warning just because a peer column happened to have
  data that row.
- **Fixed 2026-07-04**: re-ran all three affected sheets after the fix —
  - `CBSB - CIH`: 1,110 → **3** warnings
  - `MBB MERCHANT STATEMENT`: 2,920 → **13** warnings
  - `SINOPAY MERCHANT STATEMENT` (after P-14 tripled its de_var count):
    11,125 → **50** warnings
  - Spot-checked the remaining warnings on SINOPAY: they're all on columns
    E/Q (the "Net" sub-column of two payment groups, ~89% filled across the
    table) — exactly the intended behavior: a usually-populated column blank
    on one specific row is still flagged, a usually-sparse one no longer is.
- **Not yet run 3× per Rule 6** — only one AI schema per sheet was exercised
  after this fix; the fix itself is deterministic code, but the schema shape
  it runs against varies AI run-to-run (see P-15 for a shape that crashed a
  different sheet entirely), so re-confirming across a couple more schema
  variations is still worth doing before calling this fully stable.

---

## P-14 — Merged header spanning multiple unlabeled value columns yields zero de_vars

### Problem

A payment-method/category header cell is merged across 2–3 columns (e.g. one
label covering Gross/Fee/Net sub-amounts with no sub-header row to name them
individually). The AI cannot map any de_var to it at all, and the whole
region's data — every sub-column, every row — is silently dropped. This is
worse than P-12/P-13: not degraded or noisy, but **complete data loss** for
the affected columns.

### Description

`merged_anchors` already records the merge span (e.g. `C1:E1`), and the
anchor cell's text (`C1 = "ALIPAY - WALLET"`) is a valid `text_anchor_cell`.
But there is no row beneath it naming the individual sub-columns (no "Gross /
Fee / Net" header row exists in the source file at all — it's genuinely
absent, not just unmapped). Faced with one label but 2–3 candidate value
columns and nothing to disambiguate them, the AI did not partially map the
group (e.g. pick just the first column) — it refused the *entire table*,
falling back to a single unlabeled column inferred from `data_rows[0]`'s
column, which lands on the date column itself. Net effect: every row's
`values` dict comes back empty.

### Examples

**Example 1 — chua-a.xlsx, sheet "SINOPAY MERCHANT STATEMENT", "TnG-Wallet (EDC)" group**

```
F1:H1 merged, text = "TnG-Wallet (EDC)"   (F1 is the anchor; G1, H1 blank — part of the merge)
Row 73:  F73=27.5 (Gross)   G73=0.28 (Fee)   H73=27.22 (Net)
```

No cell anywhere names F/G/H individually as Gross/Fee/Net — the split is
only inferable from the fact that `Gross - Fee ≈ Net` (27.5 - 0.28 = 27.22),
which is a *value* computation the AI is not allowed to make (Rule 1). Same
shape repeats for all 7 payment-method groups (`C1:E1`, `F1:H1`, `I1:K1`,
`L1:N1`, `O1:Q1`, `R1:T1`, `U1:W1`).

**Example 2 — chua-a.xlsx, sheet "SINOPAY MERCHANT STATEMENT", resulting schema**

```json
"ind_var": {"header_cells": [], "label": null}
"de_vars": [{"header_cells": [], "label": null}]
```

One de_var, no header at all. Warning: *"No explicit column headers or
section titles detected... All data assumed to be in column A."* Every one of
the 702 extracted rows has `"values": {}` — zero data recovered from a sheet
with 3,205 populated cells.

### Solution log

1. **Ask the AI to guess sub-column meaning from typical statement layout
  (rejected)** — would mean the AI asserting a business-domain convention
   (Gross/Fee/Net order) it cannot verify from structure or values. Violates
   Rule 8 (AI reasons about content it can't see) and Rule 1.
2. **Emit one de_var per column in the merge span, labeled positionally
  (proposed, current)** — when a text header's cell is the anchor of a
   `merged_anchors` entry, and the span covers N columns, treat it as N
   de_vars sharing one base label, disambiguated the same way `_disambiguate()`
   already handles name collisions (`"TnG-Wallet (EDC)" #1/#2/#3`). This
   recovers every value with full provenance (source cell preserved) without
   the AI inventing semantic labels it cannot confirm — a human names the
   sub-columns later in review, same trust boundary as an unresolved name
   collision (P-10's `_disambiguate`, Rule 8).

### Current solution

- `part2_schema.py` → `_SYSTEM` prompt: new rule — a text anchor of a
  multi-column `merged_anchors` entry with no sub-header row still gets
  exactly one de_var (`header_cells: [the anchor]`); the AI is told not to
  guess sub-columns or refuse over this.
- `part3_execute.py` → new `_merge_span_cols()`: given a de_var's leaf header
  cell, returns every column letter in its merge span if it's a horizontal,
  multi-column merge (else `None`). `_run_table()`'s de_var loop expands one
  such de_var into N (`"<label> #1"`, `"#2"`, ... — positional, not guessed
  semantics), each with its own column and source-cell provenance.
- **Fixed 2026-07-04**: chua-a's SINOPAY MERCHANT STATEMENT — all 7
  payment-method groups (21 sub-columns total) now correctly mapped by the
  AI and expanded by the executor. Verified against raw cells: e.g.
  `F73=27.5, G73=0.28, H73=27.22` → `"TnG-Wallet (EDC) #1/#2/#3"` with correct
  `source_cell` provenance. Went from 702/702 rows extracting `{}` (total
  data loss) to full recovery. Re-ran once; schema was stable (still mapped
  the same 7 anchors as de_vars) — a second confirmation run is recommended
  per Rule 6 before calling this fully stable.
- **Side effect, not yet fixed**: expanding 1 de_var into 3 triples the
  chances of a "missing value" warning per P-13 (this sheet's warning count
  rose from 2 to 11,125 after this fix) — expected, and P-13's fill-rate gate
  (below) addresses it directly; the two fixes are meant to land together.

---

## P-15 — Bare cell-address string instead of the expected axis object crashes the parser

### Problem

`part2_schema.py`'s `_parse()` raises `'str' object has no attribute 'get'`
and the whole sheet fails with status `"error"` — even though the AI's
intent was completely unambiguous.

### Description

The `_axis()` helper expects every `ind_var`/`de_vars` entry to be a JSON
object shaped `{"header_cells": [...], "label": ...}`. On one non-deterministic
run (see Rule 6) against chua-a's `CR` sheet, the model instead returned bare
cell-address strings directly: `"de_vars": ["B1", "C1"]` instead of
`[{"header_cells": ["B1"]}, {"header_cells": ["C1"]}]`. `_axis()` already
defends against `null`/missing fields (its original docstring), but not
against the field being the wrong *type* entirely — `d.get("header_cells")`
on a string raises immediately, and the whole sheet's extraction is lost to a
single malformed axis in one of (in this run) 23 tables.

### Examples

**Example 1 — chua-a.xlsx, sheet "CR" (one AI run, 23-table split)**

```json
{"tables": [
  {"title": null, "ind_var": "A1", "de_vars": ["B1", "C1"], "data_rows": ["A2"]},
  ...
]}
```

vs. the expected shape used on every other successful run of this same
sheet/prompt:

```json
{"ind_var": {"header_cells": ["A1"], "label": null},
 "de_vars": [{"header_cells": ["B1"], "label": null}, {"header_cells": ["C1"], "label": null}]}
```

Same information, different envelope. The model collapsed the wrapper object
away, keeping only the address — the intent (one header cell) is identical.

**Example 2** (pattern generalisation)

Any `RelationshipSchema` field defined as "a list of objects" is a place this
can recur — the model treating a single-field object as unnecessary
indirection and flattening it to the field's own value. `title` has the same
shape (`{"text_from_cell": "..."}`) but wasn't observed to fail this way — a
bare string there silently fails the `"text_from_cell" in t.title` substring
check instead of crashing, so it degrades (loses the title) rather than
losing the whole sheet. Only `_axis()` was hardened here since it's the one
that actually crashed; `title`'s silent-degrade path is lower priority but
noted for later.

### Solution log

1. **Fix (current)** — `_axis()` checks `isinstance(d, str)` first and treats
  a bare string as shorthand for `{"header_cells": [d]}`. No prompt change:
   the model's *intent* was already correct, this is purely a parser
   robustness fix (Rule 4 — deterministic code, no AI change needed) for a
   shape the trust boundary (Rule 8) doesn't actually care about — a coordinate
   is still a coordinate, whichever envelope it arrived in.

### Current solution

- `part2_schema.py` → `_axis()`: bare-string branch added before the
  dict-shaped path.
- `part3_execute.py` → `_run_table()`: `t.title` normalized the same way at
  the top of the function (a bare string becomes `{"text_from_cell": t.title}`)
  — the crash on chua-a's CR sheet turned out to be this second, not-yet-hardened
  spot (a table's `title` field flattened to a bare string, not its
  `ind_var`/`de_vars`), caught via a second live crash after the first fix.
- **Fixed 2026-07-04**: verified via a hand-built malformed schema
  (`"ind_var": "A1", "de_vars": ["B1", "C1"]`) — parses to the same `Axis`
  objects as the well-formed shape. Full test suite (17/17) still passes.
  Re-ran chua-a's actual CR sheet against a fresh AI call end-to-end: no
  crash, 23 tables, 722 rows, 25 warnings (down from a hard failure before).
  Both hardening spots (`_axis()` and `_run_table()`'s title handling) were
  needed — Rule 7 applies here too: the same shape-collapsing behavior can
  recur at any object-typed schema field, not just the one that happened to
  crash first.

---

## P-16 — Unrelated tables sharing row numbers bleed columns via headerless de_var inference

### Problem

Two structurally unrelated tables sit side by side in the same sheet but
happen to occupy the same row *numbers* (e.g. one table at columns A–D, rows
16–22; an entirely different one at columns H–J, rows 16–19). When either
table has no explicit header row and a de_var with empty `header_cells`,
the executor's headerless-column inference (`_numeric_cols`) scans *every*
numeric cell on the matching row numbers — with no column-region boundary —
and pulls in values from the *other* table's columns.

### Description

`_numeric_cols(store, data_rows, exclude=ind_col)` (part3_execute.py) finds
"columns that hold a number on any of the data rows" by row *number* alone.
This is the right heuristic when a sheet has exactly one table per row range
(the normal case, and why P-10's escape hatch works everywhere else). It
breaks down when two independent tables coincidentally share row numbers —
common on hand-built reconciliation/summary sheets where a preparer places
unrelated blocks side by side rather than stacked. The inferred column list
ends up containing cells that belong to a completely different logical
table, and — compounding P-12's fix, which correctly unlocked more rows as
legitimate data_rows on chua-a's SUMMARY sheet — a single headerless de_var
with only one inferred slot (`infer_i` only advances per de_var, and there
was only one de_var here) picks inconsistently between the real value column
and a foreign one depending on which row is being resolved.

### Examples

**Example 1 — chua-a.xlsx, sheet "SUMMARY ", rows 16–22**

```
Table A (A17:C20, "Feb-25" block): A17=date B17="AMEX" C17=477.13
                                             B18="DCARD" C18=134.32
                                             C19=1078.25 (unlabeled)
                                             B20="TNG" C20=194.24
Table B (H16:J19, unrelated "Feb-26" block): H16=date J16=1478.60
                                              J17=6217.85
                                              J18=29678.20
                                              J19=7348.85
```

Both tables' rows fall within 16–22. A single headerless de_var resolving
against `data_rows=["B17","B18","B20"]` for Table A's AI-declared table can
pick up `J17`/`J18` (Table B's values) purely because they share row numbers
17/18 — observed in the actual run: `"AMEX (2)"` (row 17) came back as
`{"value_1": "2025-02-01T00:00:00", "value_2": 477.13, "value_3": 6217.85}` —
the third value, 6217.85, is `J17` from Table B, not anything belonging to
AMEX at all.

**Example 2** (pattern generalisation)

Any sheet where a preparer places two logically independent tables side by
side (common when someone builds a summary sheet by hand in Excel rather
than exporting one from a system) rather than stacking them vertically with
a blank-row gap. Vertically stacked tables are already protected by the
block-boundary concept introduced for P-12; side-by-side tables sharing row
numbers are not — column adjacency, not just row-block membership, needs to
bound the inference.

### Solution log

1. **Not yet fixed.** Candidate direction: scope `_numeric_cols` (and any
  other headerless-inference path) to columns *contiguous with* the ind_var's
   own column — i.e. don't cross a blank_column gap (already computed in the
   prepass summary) when inferring value columns for a given table. This
   would stop Table A's inference from ever considering column H/J, which
   sits across a blank-column gap (columns E/F/G are unpopulated between the
   two blocks). Needs verification against a fixture before landing — same
   spirit as P-12 (topological signal: a real gap, not a magic count).
2. **Alternative direction**: don't allow a single de_var to resolve
  ambiguously across multiple inferred candidates at all when `ind_var` is
   *also* headerless — require the AI to at least anchor the ind_var to a
   real column in this case, since two structurally unrelated headerless
   tables sharing row-space is precisely the scenario where the executor has
   the least independent signal to disambiguate.

### Current solution

*Not fixed. Flagged for a future iteration — see task tracker.*

---

## P-17 — Over-declared de_vars silently collide on the same source column

### Problem

Found during a fresh full-run review of mike-a (not chua-a). The AI declared
**two** headerless de_vars both labeled `"Amount"` over a table that only has
**one** real value column. Both silently resolved to the same column, and
the clean output showed the identical number twice under two different
disambiguated keys — `"Amount #1": 36400.4, "Amount #2": 36400.4` — looking
like two distinct sub-values when it's one cell read twice.

### Description

`_run_table()` resolves a headerless de_var's column two ways: the first
`len(inferred)` headerless de_vars each claim one column from `_numeric_cols`
(the real, data-derived list of value columns); any *additional* headerless
de_var beyond that count falls through to `_infer_de_col()`, which guesses a
column by a fixed offset from `ind_col` (`ind_col + 1 + i`). These two
mechanisms don't share state — `_infer_de_col`'s guess has no way to know
which column `inferred[]` already handed out, so when a table has exactly
one real value column but the AI declares two de_vars for it, the second
one's guessed offset can (and here, did) land on the exact same column the
first one already claimed. `_disambiguate()` only catches the resulting
same-*name* collision (both called "Amount") and renames it to "#1"/"#2" —
it has no concept of a same-*column* collision, so it dutifully presents the
one real value as if it were two.

### Examples

**Example 1 — mike-a.xlsx, sheet "Income"**

```
Schema: de_vars = [{"header_cells": [], "label": "Amount"},
                    {"header_cells": [], "label": "Amount"}]
        data_rows = ["B5", "B6", "B7", "B9"]
ind_col inferred as "B" (from data_rows[0]); inferred numeric columns = ["D"]
  (the sheet's only real value column)

de_var #1 (i=0): infer_i=0 < len(inferred)=1 -> col = inferred[0] = "D"
de_var #2 (i=1): infer_i=1 >= len(inferred)=1 -> col = _infer_de_col(t, i=1)
                  = get_column_letter(column_index_from_string("B") + 1 + 1) = "D"
```

Both resolve to column D. Clean output before the fix:
`"SOCIAL SECURITY": {"Amount #1": 36400.4, "Amount #2": 36400.4}` — same
number, twice, dressed up as two fields. `_disambiguate()`'s own warning
(`"NAME COLLISION: 2 de vars named 'Amount'..."`) fired and *did* flag this
to a human — but only because the AI happened to reuse the literal string
`"Amount"` for both. Two de_vars with genuinely different labels colliding
on the same column would produce this exact duplication with **no warning
at all**, since nothing was checking columns.

**Example 2** (pattern generalisation)

Any table where the AI over-declares de_vars relative to the sheet's real
value-column count — most likely on headerless tables (no explicit header
row for the model to count columns from), which is exactly when both
`inferred[]` and the `_infer_de_col` fallback are in play simultaneously.

### Solution log

1. **Rely on the existing NAME-collision warning (rejected)** — only fires
  when the AI happens to reuse the same label string; a coincidence, not a
   structural guarantee. Two differently-named de_vars landing on the same
   column would sail through with no signal at all.
2. **Fix (current)** — after resolving every de_var's column (inference,
  explicit header, or merge-span expansion all included), scan `de_cols` for
   repeats. A later de_var whose column matches an earlier one is dropped —
   not renamed, not kept side-by-side — with a loud `COLUMN COLLISION`
   warning naming both de_vars and the shared column. Runs *before*
   `_disambiguate()`, since by the time names are disambiguated the
   information "these came from the same cell" is already lost. Pure
   Part 3 code, no AI/prompt change (Rule 4) — the AI's overcounting is
   exactly the kind of structural check code should own, not a soft prompt
   preference.

### Current solution

- `part3_execute.py` → `_run_table()`: dedup pass on `de_cols` immediately
  after de_var resolution, before `_disambiguate()`. First occurrence of a
  column wins; later duplicates are dropped with a `COLUMN COLLISION`
  warning identifying both the dropped and kept de_var names.
- **Fixed 2026-07-04**: re-executed the exact captured schema that produced
  the bug (2 headerless `"Amount"` de_vars, `data_rows=["B5","B6","B7","B9"]`)
  against mike-a's real Income sheet — output now has one `"Amount"` field
  per row (36400.4 / 31530 / 25163.22 / 93093.62, matching the raw cells
  exactly), with the collision warning explaining why the duplicate was
  dropped instead of silently disambiguating it into two fake fields. Full
  test suite (17/17) unaffected — `test_collision_disambiguated_and_flagged`
  still passes unchanged, since that fixture's two de_vars point at genuinely
  different columns (B1/C1) and only collide on *name*, which this fix does
  not touch.

---

## P-18 — Genuine data row mistaken for ind_var header, value silently dropped

### Problem

Also found reviewing mike-a's fresh run. `Expenses` sheet: row 2
(`"Repairs, tools and parts"` | `1727`) is a real line item — it's summed
into the sheet's own `TOTAL RENTAL PROPERTY EXPENSES` formula — but the AI
used it as the **ind_var's header cell** rather than a data row. Its value
(1727) never appears anywhere in the clean output. No warning fired; nothing
looked wrong until the totals were cross-checked by hand.

### Description

A2 sits directly below the sheet's real section title (`A1 = "RENTAL
PROPERTY EXPENSES"`) and is structurally identical to every row from A3–A13:
same column, a real number one column over. The AI didn't treat A1 as the
title either (`title: null` in the resulting schema) — it treated A2 as if
it were a *column header* describing the `ind_var` axis (like "Item" would
label a list beneath it), the way a genuinely headered table would. Since
A2 is then only ever read via `_assemble_name()` (to build `ind_label`), its
own row is never visited by the value-copying loop — `data_rows` starts at
A3. The de_var's value at C2 (1727) has no path into the output at all. This
is the mirror image of P-01: not the wrong cell picked *as* a title, but a
genuine data row picked *as if it were* a header, which is worse — P-01's
failure is visible (wrong title text appears), this one is invisible (a
number just isn't there).

### Examples

**Example 1 — mike-a.xlsx, sheet "Expenses" (this run's actual schema)**

```
Schema: title: null
        ind_var: {"header_cells": ["A2"], "label": null}
        de_vars: [{"header_cells": [], "label": "Amount"}]
        data_rows: ["A3", "A4", ..., "A13"]   (11 rows, A2 excluded)
```

Raw cells: `A1="RENTAL PROPERTY EXPENSES"`, `A2="Repairs, tools and parts"`
`C2=1727`, `A3="Internet and TV"` `C3=2234.77`, ... `D14=9519.94
formula="=SUM(C2:C13)"`. The formula's own range starts at C2 — the sheet's
author clearly intended row 2 as data. Sum of the 11 extracted rows
(2234.77+652.18+843.38+351.61+70+545+337+45+337+608+1769 = 7792.94) is short
of `D14`'s 9519.94 by exactly 1727 — C2, unaccounted for anywhere in the
output.

**Example 2** (pattern generalisation)

Any table where the section title (A1-equivalent) is one row further up than
the AI expects, and the row immediately above the "obvious" data block
happens to share the data block's exact column shape. The less a table looks
like it has a real header row (P-13/P-14's sheets all lack one too), the
more room there is for the AI to misjudge which row is structural label vs.
real data — this and P-12 are both symptoms of the same underlying gap:
headerless tables give the AI the least to go on.

### Solution log

1. **Ask the AI to double-check ind_var header rows for adjacent values
  (rejected as the primary fix)** — would require the AI to reason about
   cell *content* (is there a number here?) which it structurally cannot see
   (Rule 1). The prepass could pass a signal, but the AI's title/header
   picks are already governed by several existing rules it didn't apply
   correctly on this run — adding one more soft rule doesn't guarantee it
   fires next time either (Rule 6).
2. **Warn, don't auto-correct (current)** — Part 3 already has full cell-store
  access (Rule 5) and can check, deterministically, whether any header/title
   cell the AI declared has a real value sitting in one of the table's own
   de_var columns. If so, that value is about to be silently dropped. Emit a
   loud warning naming the cell, its value, and the reason — but don't
   auto-insert it into `data_rows`, since that would mean Part 3 overriding
   the AI's declared structure on a guess (Rule 8 — code shouldn't invent
   structure the AI didn't declare; a human should decide whether to correct
   the schema and re-run, or manually add the row in review).

### Current solution

- `part3_execute.py` → `_run_table()`: after resolving `de_cols`, checks
  every header cell referenced by `ind_var`, any `de_vars`, or the title —
  if that cell's row has a real value in one of the table's own de_var
  columns, and the cell isn't also (legitimately) in `data_rows`, emits a
  warning naming the address, the value, and the column.
- **Fixed 2026-07-04**: re-executed the exact captured schema
  (`ind_var.header_cells: ["A2"]`, `data_rows` starting at A3) against
  mike-a's real Expenses sheet — now emits: `"header/title cell A2 has a
  value at C2=1727 in a de_var column — likely a real data row mistaken for
  a header/title... Confirm with a human."` The value is still not
  auto-included (by design, see solution log #2) — this makes the loss
  visible instead of finding it only by manually cross-checking totals, as
  happened here. Full test suite (17/17) unaffected.
- **Bug found in this fix itself, fixed same day**: the first version scanned
  every de_var column at the header's row and reported the *first* non-null
  cell found — including *other header cells in the same header row*. On
  chua-a's `MBB MERCHANT STATEMENT` (a merged 3-column group header, e.g.
  `C1:E1 = "AMEX (AX)"`), checking header `D1` found `C1`'s own label text
  and wrongly reported it as "D1 has a value at C1='AMEX (AX)'" — three near-
  duplicate warnings per merged group, none of them a real problem (a header
  row's own label cells always "have a value" — that's not the failure mode
  P-18 targets). Fixed by skipping any candidate cell that is itself in
  `header_addrs` — only a cell that ISN'T a known header/title is evidence of
  a genuinely dropped data value. Re-verified: mike-a's real case still fires
  correctly; MBB's merged-header group now produces zero P-18 warnings (only
  the legitimate P-17 `COLUMN COLLISION` warnings remain for that group).

---

## P-19 — Same table's rows inconsistently render as bare scalar vs. dict

### Problem

Found reviewing chua-a's `CBSB - CIH` sheet (a 7-de_var sparse payment
matrix). Zero-activity days project as a bare number (`"2024-04-01": 0`)
while days with any real transaction project as a dict
(`"2024-04-10": {"GRAB MART": 0, "MBB": 2239.9, ..., "TOTAL": 2338.4}`) —
same table, same columns, two different value *shapes* depending on the day.
A consumer can't reliably parse the column without branching on
`isinstance(v, dict)` per row.

### Description

`part4_clean.py`'s `_project_table()` decided scalar-vs-dict **per row**,
from `len(values)` — the count of *that row's* non-null de_vars. The
docstring's intent ("single de var -> bare value, multiple de vars -> nested
dict") is a **table**-level property (does this table have one declared
value column, or several?), but the code measured it per row instead. For a
genuinely single-de_var table (mike-a's Income/Expenses) every row always
has exactly 0 or 1 populated values, so the two measurements coincide and the
bug is invisible. For a sparse multi-de_var table, most rows only populate a
subset of the real columns, so `len(values)` swings between 1 and 7 row to
row, and the output shape swings with it.

### Examples

**Example 1 — chua-a.xlsx, sheet "CBSB - CIH" (7 de_vars: GRAB MART, MBB,
AMEX, TNG, ONLINE, VOUCHER, TOTAL)**

```
Row 2024-04-01: only "TOTAL" populated (value 0, a genuine zero-activity day)
  -> len(values) == 1 -> collapsed to bare 0
Row 2024-04-10: "MBB", "TNG", "TOTAL" populated (GRAB MART/AMEX blank that day)
  -> len(values) == 3 -> stays a dict {"GRAB MART": 0, "MBB": 2239.9, ...}
```

Same 7-column table. `clean.json`'s `"CBSB - CIH"."table_1"` has some values
as `int`/`float` and others as `dict` — genuinely two different JSON types
under sibling keys of the same logical column set.

**Example 2** (pattern generalisation)

Any table with ≥ 2 de_vars where at least one row happens to have only one
of them populated — which is the *norm*, not an edge case, for any sparse
allocation matrix (see P-13's examples — same sheets, same root sparsity,
different symptom: P-13 was about spurious warnings, this is about the
output's own type consistency).

### Solution log

1. **Fix (current)** — collect every de_var name that appears on *any* row
  in the table first (one pass over all rows), and decide scalar-vs-dict
   **once per table** from that count, not per row. A table with more than
   one distinct de_var name always renders every row as a dict — even a row
   where only one of them happens to be populated (e.g. `{"TOTAL": 0}`, not
   bare `0`) — so the shape is uniform across the whole table regardless of
   any individual row's sparsity. Pure Part 4 code (Rule 4/5 — Part 4 owns
   presentation-shape decisions, no AI involvement).

### Current solution

- `part4_clean.py` → `_project_table()`: `all_de_names` computed once from
  every row's `values` keys before the row loop; `single_de_var =
  len(all_de_names) <= 1` decided once and applied uniformly.
- **Fixed 2026-07-04**: re-projected chua-a's actual captured
  `3_result.json` for `CBSB - CIH` via `reproject_file()` (no new AI call
  needed — Part 4 is deterministic and re-runnable from the Part 3
  artifact) — `"2024-04-01"` now renders as `{"TOTAL": 0}`, matching the
  shape of every other row in the same table. Full test suite (17/17)
  unaffected, including `test_part4_single_de_var_bare_number` (a genuinely
  single-de_var table still collapses to a bare scalar, since
  `all_de_names` for it has exactly one member).

---

## P-31 — Merged group header's true column count exceeds its visual merge span

### Problem

A merged group header (e.g. "DEBIT CARD (DR)") is expanded to exactly the
columns Excel's merge covers (P-14), but the sheet's author only merged part of
the logical group — an extra column just past the merge, with no header and no
merge of its own, is a second value belonging to the same group. It falls
through to the generic headerless-column-completion fallback and gets a
meaningless generic name (`col_K`) instead of a group-consistent one
(`DEBIT CARD (DR) #6`). The value itself is not lost (P-11's completion net
still folds it in as a de_var), but its label gives no indication it belongs to
the group next to it.

### Description

Some payment/fee matrices repeat an internal Gross/Fee/Net triplet twice under
one group header, but the spreadsheet's author only visually merged the header
across the first triplet plus the second triplet's Gross/Fee (5 columns), not
its trailing Net (a 6th column). Nothing in the merge itself signals the group
is really 6 columns wide — `merged_span` (the only fact P-14's expansion reads)
genuinely says 5. The one place the 6th column's membership shows up at all is
its FORMULA: it computes `Gross₂ - Fee₂`, referencing two columns that are
already inside the merge's declared span — the same shape as the Net column
that IS inside the span (`Net₁ = Gross₁ - Fee₁`).

### Examples

**Example 1 — chua-a.xlsx, sheet "MBB MERCHANT STATEMENT", row 12**

```
F1:J1 = "DEBIT CARD (DR)" (merged header, 5 columns: F,G,H,I,J)
F12 = 332.20            (Gross₁, raw entry)
G12 = 1.66   formula="=ROUND(F12*0.005,2)"   (Fee₁ = 0.5% of Gross₁)
H12 = 330.54 formula="=+F12-G12"             (Net₁ = Gross₁ - Fee₁ — INSIDE the span)
I12 = 301.40            (Gross₂, raw entry)
J12 = 1.51   formula="=ROUND(I12*0.005,2)"   (Fee₂ = 0.5% of Gross₂)
K12 = 299.89 formula="=+I12-J12"             (Net₂ = Gross₂ - Fee₂ — OUTSIDE the span)
```

Before the fix: K's schema-level de_var name was `col_K` (de_var-completion's
generic fallback, P-11). After: `DEBIT CARD (DR) #6`, correctly continuing the
group's numbering after F→#1 through J→#5.

**Example 2** (pattern generalisation)

Any payment/fee matrix where a repeating Gross/Fee/Net (or similar
two-input-plus-derived-output) triplet appears more than once under one merged
group header, and the merge itself was drawn to cover only PART of the full set
of triplets — a manual Excel authoring choice, not a rule any spreadsheet
software enforces. The derived (formula) column of the LAST, uncovered triplet
is always the one left stranded, since it's the one column with no raw entry of
its own to anchor a header-less "just another value column" guess.

### Solution log

1. **Widen `_merge_span_cols` itself to guess past the merge** — considered,
  rejected. The merge's own `merged_span` is a real, unambiguous structural
   fact (literal geometry from the fidelity read); conflating it with an
   inferred extension would make that function's contract fuzzy — better to
   keep the two steps separate and composed.
2. **Ask the AI to extend the span using a new formula signal in the prepass
  summary (current, alongside the fix below)** — rejected as the resolution
   mechanism for THIS bug specifically (Rule 4: deterministic code beats
   probabilistic AI for a check code can already make with certainty), though
   the signal itself (`formulas`, ADR 1.3) was added anyway for other uses —
   recognising a column as computed vs. raw-entered.
3. **Deterministic formula-derivation check in Part 3 (current)** — after
  `_merge_span_cols` resolves a de_var's declared span, `_extend_span_by_formula`
   walks one column at a time past the end of the span: stop immediately if the
   candidate column carries its own header text on the group's header row (a
   real, separately-labeled group must never be absorbed); otherwise, absorb it
   if its formula matches `=<colA><row>-<colB><row>` (optional leading `+`)
   where both referenced columns are already inside the (possibly
   already-extended) span. Scans the candidate column's own populated rows
   directly from the store — NOT the schema's declared `data_rows`, which on
   this exact table were `["A1", "A705"]` (A1 is the header row, A705 is past
   the sheet's real ~370 rows of data) and would have found no evidence at all.

### Current solution

- `part3_execute.py` → `_extend_span_by_formula` / `_derives_from_cols` /
  `_GROUP_DIFF_RE`: called immediately after `_merge_span_cols` in the de_var
  loop, before the `#1`/`#2`/... names are assigned.
- `part2_prepass.py` → `_formula_signal` / `_sanitize_formula` / `_formula_shape`:
  a region-scoped, sampled, literal-stripped `formulas` field added to the AI's
  summary (ADR 1.3) — used for recognising computed columns generally, NOT for
  this group-extension decision, which stays entirely in Part 3.
- **Fixed 2026-07-05**: re-ran Part 3 against the exact captured MBB MERCHANT
  STATEMENT schema and fidelity read that exhibited the bug — column K now
  resolves to `DEBIT CARD (DR) #6` (value 299.89 unchanged) instead of `col_K`.
  New unit test `test_merge_span_extended_by_formula` covers both the
  absorption case and that a genuinely separate labeled column (its own header
  text) is never swallowed. Full suite 33/33 after the change.
- **Known fragility**: the formula shape recognised is exactly
  `=<colA><row>±<colB><row>` — a two-operand same-row difference/sum. A group
  whose trailing derived column uses a different shape (e.g. a three-operand
  formula, or a `ROUND(...)` wrapper around the subtraction) would not be
  recognised and would still fall back to `col_<letter>`. Widening the pattern
  should wait for a real fixture that needs it (Rule 3 — don't tune against a
  hypothetical).

---

## P-32 — Merged group member column invisible beyond its anchor

### Problem

A merged group's non-anchor columns are structurally invisible everywhere in the
pipeline except through the anchor cell itself. When the AI's declared de_var
points at (or positional inference lands on) a non-anchor member — not the
group's actual text-bearing anchor — Part 3 has no way to trace that column
back to its group at all, and it gets named generically (`value_N`, then
`col_<letter>`) instead of with the group's real label.

### Description

Excel blanks every cell in a merge except the top-left anchor. Part 1's
fidelity read only stores POPULATED cells, so a non-anchor member with no value
of its own (common when a group's other sub-columns are also blank) never
enters the `CellStore` at all — it has no `Cell`, no `merged_span`, nothing.
`_merge_span_cols` (P-14) looks up `merged_span` on whatever cell the AI names;
if that's a non-anchor member, the lookup fails silently (`cell is None`), and
the merge-expansion path never triggers.

### Examples

**Example 1 — chua-a.xlsx, sheet "SINOPAY MERCHANT STATEMENT", "UPI" group**

```
I1:K1 = "UPI (Customer QR)-Wallet (EDC)"   (merged header, anchor at I1)
I, J: always blank across all ~700 rows
K: occasionally populated (7 rows, 6 nonzero) — e.g. K12 = 113.3
```

The AI, unable to see values, mapped K individually (it's the only column of
the group with any numeric presence) with `header_cells: []` (headerless).
Positional inference then resolved it — but since K1 itself holds no text
(only I1 does), the result was named generically. Before any fix: `col_K`. K's
real transaction data was never lost, but nothing connected it back to "UPI ...".

**Example 2** (pattern generalisation)

Any merged group where the AI's schema references (explicitly, or via
positional/headerless fallback) a column other than the merge's own anchor —
whether because most of the group is blank (as here) or for any other reason
the AI didn't cite the anchor cell.

### Solution log

1. **`CellStore.merges` (current)** — a new field, separate from `cells`,
  mapping EVERY address inside any merged range (not just the anchor) to that
  range's string. Populated directly from `ws.merged_cells.ranges`,
  independent of whether a member cell has a value. `_merge_span_cols` looks up
  `store.merges` instead of a populated Cell's own `merged_span` — resolves
  correctly for ANY column of the group.
2. **`_merge_anchor_addr` + de_var-completion (current)** — when a column
  reaches `de_var-completion`'s naming fallback with no text of its own, it
  checks whether `store.merges` says it belongs to a group anchored elsewhere,
  and names it positionally from the anchor's real text (`"UPI ... #3"`) instead
  of falling back to `col_<letter>`.

### Current solution

- `models.py` → `CellStore.merges: dict[str, str]`
- `part1_fidelity.py` → `_merged_member_map()`, wired into `read_sheet()`
- `part3_execute.py` → `_merge_span_cols()` (updated to use `store.merges`),
  `_merge_anchor_addr()` (new), used both in the main de_var loop's merge
  branch and in `de_var-completion`'s naming fallback.
- **Fixed 2026-07-05**: chua-a's SINOPAY UPI group's column K now resolves to
  `UPI (Customer QR)-Wallet (EDC) #3` instead of `col_K`; value unchanged.

---

## P-33 — Column with a real header but zero data was omitted, not shown as null

### Problem

A merged group's columns that have never carried any data (e.g. a payment
channel not yet used in the period covered) were entirely absent from the
clean output — not `null`, just missing as if the column never existed.

### Description

Two separate gates both required DATA presence, not just a header, before a
column could appear at all:

1. `de_var-completion` checked `any(_num_present(...))` BEFORE checking for a
   header at all — a column with a real header (own text, or membership in a
   labeled merged group) but zero data never reached the naming logic.
2. Part 4's column-set construction filtered `de_var_order` down to names that
   appeared in at least one row's `values` — a column that's null on literally
   every row never satisfies that, so even a column Part 3 correctly listed
   got silently dropped again downstream.

### Examples

**Example 1 — chua-a.xlsx, "SINOPAY MERCHANT STATEMENT", WeChat/Boost groups**

```
L1:N1 = "WeChat(Crossborder)-eWallet (EDC)"   — zero populated cells, ALL ~700 rows
U1:W1 = "Boost-Wallet (EDC)"                   — zero populated cells, ALL ~700 rows
```

Both groups have real, unambiguous header text — they are genuine columns of
this merchant's statement template, simply never used in this file's date
range. Before the fix, neither group appeared in the clean output at all, on
any row.

**Example 2** (pattern generalisation)

Any per-category matrix (payment channels, expense categories, business units)
where a category is defined by the template but happened to see zero activity
across the whole extracted period — e.g. a payment channel added to the
merchant's setup in 2025 would be all-null for every 2024 row. Omitting the
column entirely makes "never used" indistinguishable from "this extractor
doesn't know this category exists."

### Solution log

1. **Header presence, not data presence, gates inclusion (current)** —
  `de_var-completion` resolves a column's header FIRST (own text, or via
   `_merge_anchor_addr` for a merge member); any column with a resolved header
   is included regardless of data. Only a column with NO header at all still
   requires real data (P-11's original rule, preserved for genuinely
   headerless value columns).
2. **Scoped scan-set extension, not a `_col_band` change (current)** — to
  reach a merge's always-blank non-anchor columns (never part of `_col_band`'s
   populated-cells scan), `de_var-completion`'s OWN scan set is extended one
   merge-hop from whatever is already in the table's band. Widening
   `_col_band` itself was tried first and reverted — it let two independently
   AI-declared table fragments' bands overlap and scrambled their de_var
   names (see P-16 for the same family of risk). The local extension can never
   reach outside a table's own already-established columns.
3. **Part 4 trusts `de_var_order` as-is (current)** — the presence filter
  (`if any(n in row.values for r in rows)`) is removed; a name Part 3 lists is
   real and must render as `null` uniformly, per P-19's existing "decide shape
   once" principle, not vanish because it's null everywhere so far.

### Current solution

- `part3_execute.py` → `de_var-completion`'s header/merge-anchor check runs
  before the data-presence check; `scan_cols` extension added just above the
  loop.
- `part4_clean.py` → `_project_table()`'s `all_de_names` no longer filters
  `order_hint` by row presence.
- **Fixed 2026-07-05**: WeChat and Boost's full `#1/#2/#3` sets now appear,
  `null`, on every SINOPAY date row.

---

## P-34 — Header row declared as a data_row produces a spurious record

### Problem

The AI's `data_rows` boundary sometimes names the table's own HEADER row as the
"first" data row (`data_rows: ["A1", "A705"]`, A1 being the "DATE" header
cell). The header row then gets processed as if it were a real row, producing
a spurious output record keyed by the header's own text, with other header
cells' label text leaking in as if they were data values.

### Description

Row-completion already excludes header rows from anything it RECOVERS (rows it
adds beyond what the AI declared), but a header row the AI itself DECLARED went
through unfiltered — `declared = [a for a in t.data_rows ...]` had no check
against `header_rows` at all, so it reached the record-building loop like any
other row.

### Examples

**Example 1 — chua-a.xlsx, "MBB MERCHANT STATEMENT"**

```
schema: data_rows = ["A1", "A705"]   (A1 = "DATE", the ind_var's own header cell)
```

Before the fix, the clean output contained:

```json
"DATE": {"AMEX (AX) #1": "AMEX (AX)", "DEBIT CARD (DR) #1": "DEBIT CARD (DR)",
         "CREDIT CARD (CR) #1": "CREDIT CARD (CR)"}
```

Each group's own anchor cell (populated with real text, since it's a header)
was read as if it were a "value" for row 1 — the label text of each merged
group's own header, laundered through the value-extraction path as if it were
transaction data.

**Example 2** (pattern generalisation)

Any table where the AI's data_rows boundary happens to coincide with the
table's own header row — likely whenever the header row and the first real
data row are numerically adjacent (row 1 header, row 2 data) and the AI's
"first/last key cell" instinct grabs the header cell instead of the first real
key.

### Solution log

1. **Filter the header row out of `declared_set` before computing the row-block
  span (attempted, reverted)** — caused a real regression: row 1 sits in its
   own isolated, single-row block, separate from the main data block. Removing
   it from the set used to compute `min()`/`max()` block indices collapsed the
   span down to just the LAST declared row's own block — 671 of MBB's real
   data rows vanished in this attempt.
2. **Drop the header row only from the OUTPUT list, after the span calculation
  already used it (current)** — `declared_set` (unfiltered, row 1 included)
   still anchors `_span_rows`'s block-index lookup correctly; the header row is
   then filtered out only when building `declared` (the list that becomes
   actual output rows). A warning names the dropped address.

### Current solution

- `part3_execute.py` → `_run_table()`: `dropped_header_rows` computed and
  filtered from `declared`, AFTER `declared_set`/`touched` are computed from
  the unfiltered `t.data_rows`.
- **Fixed 2026-07-05**: no `"DATE"`-keyed record in MBB or SINOPAY's output;
  row counts recovered to 739 (MBB) / 698 (SINOPAY), both close to the sheets'
  actual ~702 real date rows — confirming the span-collapse regression from
  attempt 1 is gone.

---

## P-35 — Headerless positional inference steals a later-declared merge anchor's column

### Problem

A headerless de_var (`header_cells: []`), resolved by positional inference,
can claim a column that a DIFFERENT, EXPLICITLY-headered de_var declared later
in the same schema's list actually needs — causing the explicit de_var's
merge-span expansion to collide on that column and lose, leaving a real column
mislabeled as a generic `value_N`.

### Description

`_numeric_cols` (the headerless-inference candidate list) is computed once,
before the de_var loop runs, and walked in list order via `infer_i`. It has no
visibility into what a LATER entry in `t.de_vars` will need — it simply grabs
"the next available numeric column" for whichever headerless de_var reaches it
first. If the AI's list happens to declare headerless de_vars BEFORE an
explicit merge-anchor de_var, positional inference can claim the anchor's own
column first.

### Examples

**Example 1 — chua-a.xlsx, "SINOPAY MERCHANT STATEMENT", GrabPay/Alipay+/Boost table**

```
schema de_vars: [O1("GrabPay..."), [](headerless), [](headerless),
                 R1("Alipay+..."), [](headerless), [](headerless)]
```

The two headerless de_vars (list positions 1, 2) resolve via `_numeric_cols`
before the loop reaches position 3 (`R1`, Alipay+'s anchor). One of them
claimed column R — Alipay+'s own anchor column — for itself, named generically.
When position 3's merge-span expansion (R,S,T) then ran, R was already
claimed; collision-dedup kept the earlier (headerless, generically-named)
entry and dropped the real `"Alipay+ - Wallet (EDC) #1"`.

**Example 2** (pattern generalisation)

Any table where the AI declares one or more headerless de_vars earlier in the
list than an explicit (plain-header or merge-anchor) de_var whose column
positional inference would otherwise reach first.

### Solution log

1. **Reorder the de_var loop to process explicit-header de_vars first**
  — considered, not used; changes more of the loop's structure than needed
   for no added benefit over reserving columns up front.
2. **Explicit-column reservation, computed before the loop (current)** — a
  pre-pass walks the FULL `t.de_vars` list once (regardless of order) and
   collects every column an explicit de_var will resolve to (plain
   `_leaf_col`, or a full merge-span via `_merge_span_cols` +
   `_extend_span_by_formula`). `_numeric_cols`'s result is filtered to exclude
   this set before any headerless de_var's positional walk begins.

### Current solution

- `part3_execute.py` → `_run_table()`: `explicit_cols` pre-pass computed
  immediately before `inferred = _numeric_cols(...)`, filtering the latter.
- **Fixed 2026-07-05**: chua-a SINOPAY's `Alipay+ - Wallet (EDC) #1` now
  present with its real value; the stray `value_3` is gone.
- **Side effect, expected and correct**: a genuinely headerless de_var that
  previously failed/collided and fell through to `de_var-completion`'s
  `col_<letter>` naming may now resolve directly via inference instead (same
  value, same left-to-right order, generic name changes from `col_<letter>` to
  `value_N`) — see `test_de_vars_ordered_left_to_right_not_declaration_order`,
  updated to match.

---

## Generalization Audit — 2026-07-04

Prompted by a direct request to check the engine against Rule 3 (no magic
numbers — topology, not counts tuned to one file) before more new clients'
files arrive. This is not a new layout-failure pattern like P-01 through
P-19 — it's a sweep of the *existing* fixes for exactly the kind of
overfitting Rule 3 warns about. Four things fixed, two logged as deferred
(lower risk, not yet observed as a real failure).

### Fixed

**1. A literal example row number leaked into the AI-facing prompt itself.**
`part2_schema.py`'s `_SYSTEM` prompt said: *"...its row-7 (or header row)
cell is in text_anchor_cells..."* — "row-7" was chua-b's specific header
row, hardcoded into what reads as a general rule, sent verbatim to the model
on **every sheet, for every client**, not just an internal magic number
confined to this codebase. Reworded to reference `header_row_candidates`
(an actual per-sheet field already in the summary) instead of a fixed
number — the rule now describes *this sheet's own* header row, whatever row
that happens to be.

**2. `dimension_labels`' `≤ 3 populated cells` gate (P-01) — removed, not
re-tuned.** P-12's repetition check (does the pairing recur elsewhere in the
block?) is strictly more precise than a cell-count ceiling — a repeating
pairing is never a one-off label no matter how many cells share its row, so
the ceiling was only ever an approximation of what repetition-checking now
tests directly. Removing it fixes exactly the failure mode P-12's own
"Known fragility" note called out: a repeating label:value table whose rows
carry one extra incidental column (4 cells, not ≤3) now gets detected.

Also **attempted and reverted**: widening the `abs(col_diff) == 1` exact-
adjacency requirement to "pair each text cell with its nearest number,
regardless of distance," to address P-01's other documented hypothetical
("TAX YEAR"|gap|2024). Verified against all three real fixture files before
accepting anything — this one failed verification. On mike-a's real
`Expenses` sheet it introduced two brand-new false positives that don't
exist under exact adjacency: the TOTAL row's blank ind_var cell (`A14`) and
its real label (`B14`) both got paired with the row's only number (`D14`,
2-3 columns away) and flagged as one-off "dimension labels" purely because
row 14's own (column, column) pairing shape differs from rows 2-13's. Same
root cause produced a second false positive on `Income` (`B9`, the TOTAL
row, separated from its data rows by a blank spacer row that also split my
block-detection). **Reverted to exact adjacency** — the gapped-label case
remains a known, undemonstrated fragility (unchanged from P-01's original
note), rather than trading it for two demonstrated regressions. Rule 6
in practice: a fix that isn't re-verified against every fixture it could
plausibly touch isn't done, no matter how principled it looks on paper.

**3. `_fmt_class()`'s currency detection — hardcoded symbol list broadened +
a currency-agnostic fallback added.** Was `$`, `RM`, `€`, `£`, `#,##0` only
— a client filing in ¥, ₹, or any currency using a slightly different
grouping pattern (e.g. `#,###.00` instead of the exact substring `#,##0`)
would silently classify as "general" instead of "currency" in
`number_format_groups`. Broadened the symbol list (¥, ₹, ₩, ₱, plus common
3-letter codes) and added `_GROUPED_RE` — a regex matching thousands-
grouping (`[#0],[#0]`) structurally, independent of any specific symbol or
currency. Note this was always a secondary signal: P-11's `numeric_columns`
(format-independent) is what the AI is told to rely on primarily, so this
list being incomplete was never able to hide a column from the model
entirely — only from this summary's informational currency bucket, and from
the `_SYSTEM` prompt's P-03 rule about matching a TOTAL row's value to its
line items' "column family (visible from number_format_groups)."

**4. `_verify_totals()`'s total-row detection — English-only keyword
matching extended with a language-independent structural fallback.**
`_TOTAL_RE` only knows `total`/`subtotal`/`grand total` — chua-a and chua-b
are both clearly Malaysian POS/bank exports; a client whose sheet labels its
total row "JUMLAH" (or in any other language) got **zero rows entering
`total_rows`**, meaning the whole arithmetic verifier silently never ran for
that table, not even a skip warning. Added `_sums_other_rows()`: when
keyword matching finds nothing, treat any row whose own values equal the
sum of every other row (on ≥ 2 corroborating de_vars, to avoid a coincidental
single-column match) as a discovered total row. This is deliberately
value-based rather than a longer hardcoded keyword list in more languages —
it generalizes to *any* language, including none.

**Important asymmetry, stated plainly rather than glossed over**: this
structural fallback can only discover a total row that is *already correct*
— by definition, `_sums_other_rows()` requires the candidate's values to
already match the sum of the rest. A non-English-labeled total row with a
**wrong** value looks, structurally, identical to "just a row that isn't a
total" — there is no way to tell them apart from values alone. So this fix
closes the gap for the common case (a correct total, silently confirmed —
same as an English-labeled correct total's silent "no warning" outcome) but
does **not** close it for the case `_verify_totals` most exists to catch (a
genuinely wrong total). It is strictly non-regressive (a non-English total
was completely unverified before; a correct one is now confirmed, a wrong
one is exactly as unverified as before — never worse), but it is a partial
fix, not a full one. Closing the remaining gap would need a
language-independent way to identify "this row is *intended* as a total"
independent of whether its value is right — the natural candidate is
`cell.formula` (Part 1 already captures `=SUM(...)` text per cell, see P-04)
as a structural intent signal, but that isn't wired into `Record`/`ValueSlot`
today. Logged here rather than attempted, since it needs new plumbing beyond
this audit's scope.

### Logged, not fixed (lower priority — no observed failure yet)

- **`ai_schema()`'s `max_tokens=4096`** (`part2_schema.py`, Anthropic
  backend only) — hardcoded. A table with 700+ `data_rows` addresses in the
  expected JSON schema output could plausibly exceed this, truncating
  mid-response and failing `_parse()`. Not yet observed because this
  session's real runs all used `--backend openai` (whose payload sets no
  `max_tokens` at all, relying on the API's own default). Latent risk the
  day someone runs a large sheet through `--backend ai`.
- **`_verify_totals()`'s `> 0.01` absolute tolerance** — fine at the cents
  scale every fixture so far uses. Would misfire (or fail to catch a real
  mismatch) on a report expressed in thousands/millions, or a currency with
  different minor-unit conventions. A relative tolerance (e.g. a fraction of
  the claimed total) would generalize further but wasn't changed here since
  no fixture yet demonstrates the failure.

### Already known (pre-existing "Known fragility" notes, not re-diagnosed)

P-01's own (now-narrower) adjacency limitation, P-02's "leftmost not
nearest" blank-key fallback, P-04's `=SUM(range)`-only regex (no comma
lists, unions, `SUBTOTAL()`, cross-sheet refs, or `=A1+B1` arithmetic), and
P-07's unresolved JS-date-string normalization for Sub-type B.

---

## Completeness Overhaul — 2026-07-05

Prompted by a full re-run of chua-a that surfaced whole-sheet omissions
(SUMMARY dropped `320.79`/`62.82`/`DCARD`/`CCARD`/`TNG`; MBB and SINOPAY were
lost to `429 Too Many Requests`; CR was a 24-table over-split with mismatched
values). Root theme: **the AI reliably identifies table STRUCTURE (key column,
value columns, header row, data extent) but is unreliable at exhaustively
LISTING every row and every column** — and it non-deterministically splits or
merges tables run-to-run. The fix shifts enumeration from the AI to
deterministic Part 3 code (Rule 4/5): the AI declares structure, code fills in
the cells. Six mechanisms, all topology-based (Rule 3), all validated against
mike-a, chua-b, and every chua-a sheet (25/25 tests pass).

### P-20 — AI under-lists data rows → mechanical row-completion

**Problem.** The model listed only some key cells (on SUMMARY, just the two
date anchors `A2`/`A8`; on long statements, only the first + last row),
silently dropping every unlisted row.

**Current solution.** `part3_execute.py` → `_run_table()`: after resolving the
key column and value columns, enumerate EVERY row in the table's row-span that
has a value in a value column OR a key in the key column (a period-keyed
statement has a row per date, even a zero-activity day). The span
(`_span_rows`) runs from the block of the first declared row through the block
of the last — so it crosses blank-row gaps *within* a table (missing dates in a
daily statement) but not past its declared extent. Bounded by `others_claim`
(rows another table owns) and this table's own header rows (P-18 stays
warn-only — a value under a declared header is flagged, not folded in).

### P-21 — AI under-counts value columns → mechanical de_var-completion

**Problem.** The model mapped 4 of a statement's 7 payment-method columns on
one run; the other 3 (and MBB's headerless column K, a sub-amount under no
merged group header) were silently orphaned.

**Current solution.** Any column inside the table's column band (`_col_band` —
the contiguous run of columns around the key column, bridging a single cosmetic
gutter but not a ≥2-column region break) that carries a value in the row-span is
a value column of this table. Fold it in — named from its header on the header
row if present, else `col_<letter>`. Mirrors P-11 ("map ALL numeric columns"),
but deterministic and independent of AI variance.

### P-22 — AI fragments one table / treats value columns as keys → merge

**Problem.** Two shapes, both double-count or scatter data: (a) a single
header-topped block fragmented into several tables by date range; (b) a
date-keyed matrix where the AI declared VALUE columns as separate key columns
(MBB: three tables keyed on `A`, `F`, `L`, each carrying the same 700+ dates —
triple-counting every row).

**Current solution.** `_merge_fragmented_tables()` groups tables by
(row-block, column-band) and merges each group onto its LEFTMOST key column;
every other member's key column and de_vars become value columns, rows are
unioned by row number (no double-count). Protected: side-by-side tables differ
by band (blank-column gap), stacked tables by block (blank-row gap), and
fragments with DISTINCT explicit titles never merge. This is what collapsed
MBB 3→1, SINOPAY 7→1, CBSB 2→1 with zero duplicate date keys.

### P-23 — Coverage safety-net (nothing silently dropped)

**Problem.** Even with the above, a badly mis-scoped schema (e.g. SUMMARY's
side-by-side Feb blocks the AI merged) can leave real values captured by no
table.

**Current solution.** `_recover_orphans()` runs after every declared table:
any populated numeric cell captured by no table (and not itself a header/title)
is recovered into one clearly-marked `(uncaptured cells)` table, grouped by row
and keyed by any text label in that row, with a loud `COVERAGE:` warning naming
the schema mis-scope. **Silent when coverage is complete** — CBSB, MBB, CR,
SINOPAY all produce zero orphans; only the genuinely hand-built SUMMARY (and
mike-a's P-18 `Repairs 1727`) land a small residue here, all values present.

### P-24 — Large sheets hit context/rate limits → downsample + backoff

**Problem.** MBB/CR summaries are ~55 k chars (~14 k tokens); five sequential
sheets tripped `429 Too Many Requests`, losing MBB and SINOPAY entirely.

**Current solution.** `part2_schema.py` → `_compact_summary()`: when the
values-free summary exceeds a char cap (`P1_SUMMARY_CHAR_CAP`, default 50 k),
keep ALL structural signals in full and downsample only the row-level lists
(`text_anchor_cells`, `period_anchors` → representative head+middle+tail sample;
`number_format_groups` → collapsed to column letters), with a `_note` telling
the model to map structure and list only first+last rows (Part 3's P-20
row-completion fills the rest). Plus exponential backoff honoring `Retry-After`
in `openai_schema()` (default 6 retries). This is the "omit just the
transaction rows, keep the sheet context" requirement — no top-of-JSON context
is ever dropped.

### P-25 — Hallucinated data_row no longer fatal

`_run_table()` used to raise `ExtractionError` (losing the whole sheet) when a
declared data_row didn't exist — one bad address from the model killed 700 good
rows. Now a missing DECLARED data row is skipped with a warning (structural
TITLE coordinates still fail loud via `_read_verbatim`). Honors the trust
boundary — not silent, not a wrong value — while surviving AI address noise.

### Known limitations (documented, not yet closed)

- Hand-built reconciliation sheets with unlabeled rows and side-by-side blocks
  sharing row numbers (chua-a `SUMMARY`) extract completely but not always
  tidily — unlabeled rows are keyed by source cell, and a block the AI merges
  wrong lands in `(uncaptured cells)`. Nothing is lost; organization is
  imperfect.
- Two independent tables separated by exactly ONE blank column would merge
  (the single-gutter bridge can't tell a cosmetic gap from a 1-column region
  break); `others_claim` + header-row exclusion are the second line of defense.
- Float display noise (`675.8499999999999`, `-4.26e-14`) is passed through
  verbatim from openpyxl — not rounded, to preserve fidelity.
- P-07 Sub-type B JS-date-string keys (chua-b) still not normalized to ISO.

---

## Context & Presentation Round — 2026-07-05 (later)

Follow-up after the Completeness Overhaul: coverage was complete but some output
was structurally awkward (CBSB nested under a meaningless `"DATE"` key; VOUCHER
"missing" on most rows; SUMMARY still mis-mapped). Root cause identified by the
user: **the AI was reasoning from coordinates alone with no idea what the columns
MEAN.** Four changes.

### P-26 — Inject label/header TEXT as context (not just coordinates)

**Problem.** The AI summary was fully values-free (addresses only), so the model
couldn't tell an independent (key) column from dependent (value) ones — on CBSB
it mapped only some payment columns and split the sheet; on mike-a it missed the
`INCOME` section title.

**Refinement of Rule 1.** Rule 1 ("the AI cannot see values") is really about
NUMERIC data — the AI must never emit or judge numbers it can't verify. The TEXT
of header/label cells is structural metadata, not data, and is exactly what the
model needs to understand relationships. So the summary now carries
`column_headers` ({col → header text}) and `text_values` ({addr → text}) — text
only, never numbers. The AI still emits coordinates and Part 3 still reads every
value. Downsampled with the row lists on large sheets.

**Effect.** CBSB maps in one clean table (150 warnings → 1); mike-a now finds the
`INCOME`/`RENTAL PROPERTY EXPENSES` titles and captures the P-18 `Repairs 1727` in
the main table instead of the coverage bucket. `part2_prepass.build_summary` +
`part2_schema._SYSTEM` CONTEXT rule.

### P-27 — Stacked period-blocks → one date-titled table per block

**Problem.** chua-a `SUMMARY` stacks mini-tables: a DATE cell heads each block,
then label:value rows, then a `=SUM` total. The AI maps this unreliably (keys
`AMEX` on the date). Context alone didn't fix it.

**Current solution.** `part3_execute._period_block_tables()` builds these
deterministically from the store: a column whose date anchors are each followed
by rows BLANK in that column but populated in the band is period-blocked; each
anchor becomes one table titled by its date, rows are the label→value pairs, and
total/difference cells are named from their formula (`=SUM` → `"Total"`, `A-B` →
`"Difference"` — the AI never sees formulas, so this is Part 3's job). AI tables
whose rows fall inside a period-block are dropped; covered cells are excluded from
the coverage net. Self-limiting: a dense date-per-row statement (CBSB/MBB/CR/
SINOPAY) has no blank-date body rows and never triggers. Result: SUMMARY → 4
clean tables (`Dec-25`/`Jan-26`/`Feb-25`/`Feb-26`), each `{AMEX: …, Total: …,
Difference: …}`.

### P-28 — Presentation: sheet-level promotion + uniform rows

`part4_clean`: (a) a sheet with exactly ONE untitled data table lifts its rows
straight to the sheet namespace — `{"CBSB - CIH": {"2024-04-01": {...}}}` instead
of a redundant `{"CBSB - CIH": {"DATE": {...}}}` wrapper. (b) A multi-de_var table
renders EVERY row with ALL its de_var names (a payment method blank that day shows
`null`, not omitted) so the shape is uniform and "VOUCHER missing on most rows"
becomes "VOUCHER: null where absent". The `(uncaptured cells)` grab-bag is exempt
from the fill (its rows have genuinely different columns).

### P-29 — Keyless table's address-derived data_rows land in a VALUE column

**Problem.** The region-schema prompt's bare-matrix rule (`ind_var.header_cells:
[]` for a table with no real key column) tells the AI not to promote a value
column to the key — but
`data_rows` are still cell ADDRESSES, and for a genuinely keyless block those
addresses necessarily point into whichever column comes first (e.g. CR's
side-block: `data_rows: ['O262', 'O292']`, where O holds amounts, not labels).
`_run_table`'s existing fallback (`ind_col = _leaf_col(header_cells) or
column-of(data_rows[0])`) then treated O as the key column regardless, turning
its amounts (206.8, 130.9, …) into row KEYS mapped to a neighboring column's
zeros — 31 real values silently reinterpreted as identifiers instead of data.

**Current solution.** When `ind_var.header_cells` is empty, `_run_table` no
longer trusts the address-derived column as a real key by default: it checks
whether that column holds TEXT on the declared data rows. Numeric there means
the AI's addresses point at a value column, not a label column — the table is
genuinely keyless (`keyless = True`). In that case: `ind_col` is set to `None`
(so the column is no longer excluded from de_var inference — it becomes a
regular value column like any other), row-completion anchors an unlisted row on
any de_var column with a value on that row rather than `f"{ind_col}{r}"`
(`None263` was a real crash before this), and each row's key is forced to `None`
(bypassing the key cell's own value) so the existing blank-key fallback searches
the row for a real text label, falling back to source-cell provenance if none
exists — the same path already used for unlabeled recovered rows. `_col_band` is
still computed from the address column BEFORE nulling it, so the value-column
band bounding (P-16) is unaffected. Net effect on CR: the side-block's 31 values
are now captured as real numbers in their own table, matching pre-refactor
fidelity exactly (verified via a full baseline value-diff across all 5 chua-a
sheets, chua-b, and mike-a — zero missing, zero extra).

### P-30 — de_var order must follow the sheet's own column layout, not AI declaration order

**Problem.** A row's `values` dict came out scrambled relative to the sheet —
e.g. MBB's merge-span header (AMEX spans C:E, DEBIT spans F:J, CREDIT spans
L:N, with orphan column K unmerged between DEBIT and CREDIT) rendered as
`AMEX #1, DEBIT #1, CREDIT #1, AMEX #3, CREDIT #3, DEBIT #2, ..., col_K, AMEX
#2` — not `AMEX #1, #2, #3, DEBIT #1..#5, col_K, CREDIT #1..#3`. Two
compounding causes:
1. **Part 3 mis-assigned columns.** `_infer_de_col()`, the fallback for a
   headerless de_var once `_numeric_cols`'s inference list ran out, guessed
   "next column after ind_var, in declaration-index order" — a positional
   heuristic blind to merge-span groups. On a period-block table (P-24) whose
   literal `data_rows` are just first+last row, the inference list starves
   almost immediately (MBB: exactly 1 usable column found from 2 sample
   rows), so 9 of the AI's 12 declared de_vars fell through to this guesser,
   each colliding with an already-claimed column and getting silently
   dropped by the P-17 dedup net — wasted slots, and zero help finding the
   ONE genuinely orphaned column (K), which still needed de_var-completion
   to recover it.
2. **Part 4 re-derived order by scanning rows.** `project_sheets` built the
   union of de_var names by appending each name the first time any row
   mentioned it — correct only if the first row scanned happens to be fully
   populated. A sparse row (a payment method blank that day) breaks it: a
   name first seen on a LATER, fuller row lands at the END of the order
   instead of its real position.

**Current solution.** (a) `_infer_de_col` is deleted; when no inferable
column remains, the placeholder de_var is dropped with a warning instead of
guessed — any real orphaned column is still found by de_var-completion using
actual structural signal (numeric presence in the band), never a blind
guess. (b) `_run_table` re-sorts the final `de_names`/`de_cols` by column
index once, after dedup and before disambiguation, so the row-building loop
naturally inserts every value in true left-to-right order. (c) `TableResult`
gained a `de_var_order` field carrying that resolved order; `part4_clean`
uses it directly to seed the union instead of inferring order from row
content (row-scanning stays only as a fallback for shapes that don't set it —
uncaptured cells, period-block tables — which don't hit this branch in
practice). Verified end-to-end on MBB: `AMEX #1, #2, #3, DEBIT #1..#5, col_K,
CREDIT #1, #2, #3`, and the full baseline value-diff (all 5 chua-a sheets,
chua-b, mike-a) still shows zero missing/extra — this was a presentation-order
fix only, no value coverage changed.

### llm_in / llm_out capture (parity with p2b)

`build_schema`/`ai_schema`/`openai_schema` take a `capture` dict filled per sheet
with `{llm_in: {system, user}, llm_out: raw}`; the pipeline writes `5_llm_in.json`
and `5_llm_out.json` alongside the phase files, so a bad schema is debuggable
without re-running the model. Heuristic backend / pre-call errors get a
placeholder.

**System-prompt dedup.** `_SYSTEM` (`part2_schema.py`) is a single hardcoded
string constant — it never varies per sheet, per file, or per run; only the
`user` message (the sheet's structural summary) differs. Writing `{system, user}`
per sheet therefore duplicated the same ~7 KB block once per sheet for no
reason (chua-a's 5 sheets → 5 copies). `pipeline.py`'s Phase 5 writer hoists
`system` to the TOP LEVEL of `5_llm_in.json` (captured once, from whichever
sheet's capture has it) and reduces each sheet's entry to just its `user`
string: `{system: "...", sheets: {name: user_string}}`. This is a disk-capture
optimization only — the actual API calls still legitimately send the system
message on every request; only the saved-to-disk copy is deduplicated.


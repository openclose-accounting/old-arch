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


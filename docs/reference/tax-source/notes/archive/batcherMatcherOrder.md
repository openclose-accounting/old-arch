# batcherMatcherOrder — archived

Moved out of `add-orch/reAct.md` on 2026-09-10, when reconciliation moved to the value pipeline in
`recon-crux.md`. Copied as it stood: § 8 (Batchers and Matchers, 8.1–8.2), § 9.1–§ 9.5 (Agent-Recon,
as written for this pipeline) and § 10.1 (Dispatch). Section numbers and cross-references are the
ones reAct.md used at the time.

---

## 8 · Batchers and Matchers

### 8.1 · Overview

**Three layers, one pipeline.** Flexibility belongs to the first, arithmetic to the second,
judgement to the third, and the whole design rests on keeping those boundaries sharp.


| Layer           | Function                                          | Decides                              | Never                             | Defined in |
| --------------- | ------------------------------------------------- | ------------------------------------ | --------------------------------- | ---------- |
| **1 · batcher** | forms the groups                                  | *which rows are compared with which* | reads a value to decide placement | § 8.2.2    |
| ↓               | `matcher_job` — the only thing that crosses 1 → 2 |                                      |                                   | § 8.2.3    |
| **2 · matcher** | compares them                                     | nothing — it sums and subtracts      | forms a group, or parses a key    | § 8.2.4    |
| **3 · gate**    | judges the result                                 | whether the work is trustworthy      | re-does the work differently      | § 8.2.5    |


✅ `**R-84` · Every question about shape lands on layer 1.** A settlement lag, a coarse side against a
fine one, composites, cross-ties — all of them are *which rows*, so all of them are the batcher's. Layer 2
never grows a parameter, and that is the property that keeps this from re-accumulating a taxonomy
(`R-70`, § 8.2.4).

---

### 8.2 · batcherMatcherOrder

The whole compute path in one place: how the three layers are **reached** (§ 8.2.1), what the batcher
*decides* and how it forms the groups (§ 8.2.2), the frozen contract it emits (§ 8.2.3), what the
matcher does with it (§ 8.2.4), and how the gate is run over the result (§ 8.2.5).

#### 8.2.1 · Accessing batcher, matcher, and gate

**Two entry points, and there is no third.** Batcher and matcher are one pipeline — they are two
functions only in the sense that a frozen contract sits between them (§ 8.2.3) — and the gate is a
separate call that runs *over* what that pipeline produced rather than inside it.

One call reaches that pipeline, and it is named `**batcherMatcherJob`**. It is deliberately *not*
called a recon job: a recon job is the larger unit of work defined in § 9.2 — one attempt at one
recon, spec through gate record — and a `batcherMatcherJob` is the compute step inside it. One recon
job issues one `batcherMatcherJob` and then one gate call; naming them the same thing would hide the
fact that the second is independent of the first.


| #     | Entry                 | Call                       | What you supply                                                                                                                                                           | What comes back                                        |
| ----- | --------------------- | -------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------ |
| **1** | **batcher + matcher** | `batcherMatcherJob({ … })` | **either** a batch spec — two side selections, a scope, and one grouping instruction — `key_by` **or** `relation` — **or** a complete `matcher_job` you formed and edited | the frozen `matcher_job` **and** the outcome (§ 8.2.4) |
| **2** | **gate**              | `recon-job-gate` (§ 13)    | the frozen `matcher_job` and the outcome it produced                                                                                                                      | `gate.checks[]` (§ 8.2.5)                              |


**The two input forms of entry 1 are not two pipelines.** A batch spec is the 95 % case: one call,
and the model never types a transaction id. Handing in a `matcher_job` instead is for the shapes a
relation should not be asked to express — a single entry keyed into the wrong month — where the
model calls `batch` as a **read** (§ 9.5) to preview the groups, edits the two that are wrong, and
submits the result. Both forms normalise to a frozen `matcher_job` before anything is summed, so the
matcher cannot tell which one it came from; the edit is local and inspectable, it appends to
`matcher_job_parameters.edits`, and the job stays replayable either way (§ 8.2.2.3).

**The gate is called separately because it re-executes.** It is handed the frozen job and the claim,
re-sums *those exact ids*, and diffs against what was returned; folding it into the call that
computed the numbers would make one process both the author and the auditor of the same result. It
is also the reason the `matcher_job` is frozen on issue rather than rebuilt — there would be nothing
independent to replay (§ 8.2.3).

**What is deliberately not an entry point.**

- **No matcher on its own.** Supplying a `matcher_job` looks like calling the matcher directly, but
it is still a `batcherMatcherJob`: the job is validated and frozen on the way in, and the record it
leaves is indistinguishable from one the batcher formed. A route that reached the matcher without that would
produce a verdict with no replayable job behind it.
- **No batcher on its own — into a verdict.** `batch` exists as a *read*: it reads no value and
returns no comparison, so a preview can never be mistaken for a result (`R-86`, § 8.2.2.1).
- **No second argument.** Nothing accompanies the job into the matcher; every question about shape
was answered before entry (`R-70`, § 8.2.4).

#### 8.2.2 · Batcher — forms the groups

**Input:** two side selections, a scope, and one grouping instruction. **Output:** exactly one
`matcher_job` (§ 8.2.3). Everything flexible in this design lives here.

```jsonc
batch({
  "lhs": { "measure": "clearing.card.amex",         "role": "SS"  },
  "rhs": { "measure": "bank.settlements.card.amex", "role": "CCR" },

  // what is in play at all — zero or more typed constraints, ANDed
  "scope": [
    { "dim": "txn_date", "dim_type": "ordinal", "op": "between",
      "value": ["2026-02-01", "2026-02-28"] }
  ],

  // exactly one of these two:
  "key_by": [                             // DIMENSIONAL — file each row under its own dim value
    { "dim": { "lhs": "txn_date", "rhs": "trans_dt" },   // named per side; "txn_date" alone
      "dim_type": "ordinal", "level": "day" }            //   is shorthand for both (R-112)
  ],
  "relation": "L[n] == R[n+6]"            // GEOMETRIC   — file rows by position in the series
})
→ matcher_job                             // § 8.2.3
```

**Nothing in the batch spec names a date, a period or a grain.** `txn_date` above is a *dimension
the documents happen to carry*, supplied by the caller like any other; swap it for `store_id`,
`terminal`, `invoice_no` or `sku` and the same call still means something. What the batcher is told
is never *"this is time"* — it is `**dim_type`**, which says how far the values can be reasoned
about, and that is the whole of its knowledge. This is the `{ref_type, ref_id}` construction of
§ 2 applied one layer down: **the type tag carries the context for reporting and constrains only
what may be *done* with the value; the value itself is opaque and unconstrained** (`R-108`).

**Dimensional grouping** files a row under its own dimension value. `key_by` is an **array** of
typed dimension refs and the group key is the tuple, so a composite key — day *and* store — is the
ordinary form rather than a special case. `key_by: []` is legal and means one group for the whole
selection. This is the 95 % case and it answers every question about **resolution**.

**Geometric grouping** files a row under a key that is *not* its own dimension value, which is the
one thing a dimensional rule can never do — and the reason lag and boundary cases exist at all.

##### The typed dimension ref — `{dim, dim_type, level}`

Three fields. `dim` names the thing and is open; the other two say what may be *done* with it and
are closed.


| Field      | Closed?                | What it is                                                                                                                                                                                     |
| ---------- | ---------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `dim`      | **no**                 | which dimension, **named per side** — `{ "lhs": "txn_date", "rhs": "trans_dt" }`. A bare string is shorthand for the same name on both, and is **expanded before the job is frozen** (`R-112`) |
| `dim_type` | **yes**                | `nominal` | `ordinal` | `cyclic` — what may be inferred from a value, and nothing else about it                                                                                                |
| `level`    | **yes, per dimension** | how a value becomes a key: `exact`, `all`, or a level the dimension publishes. Recorded *resolved*, never as a bare name (`R-109`)                                                             |


✅ `**R-108` · Name the kind, never the thing.** The batcher is given a type, not a subject. It has no
concept of *date*, *period*, *day* or *month*; it has `ordinal`, and a ladder of level names the
**dimension** publishes. Everything time-flavoured in this design is a value the caller passed in.
A `period` parameter, or a `key_at: day|week|month|quarter`, would have hard-coded one dimension's
ladder into the one function that must stay shape-free — and every recon keyed on a store, a
terminal or a contract number would then have had to lie about being a date.

`**dim_type` — three values, and the split is *what may be inferred from a value*, nothing else.**


| `dim_type` | The batcher may                                    | Legal scope `op`                    | Orderable              |
| ---------- | -------------------------------------------------- | ----------------------------------- | ---------------------- |
| `nominal`  | compare values for equality                        | `eq` | `in`                         | no                     |
| `ordinal`  | equality, plus a **declared** total order          | `eq` | `in` | `between`             | yes                    |
| `cyclic`   | equality, plus a **declared** successor that wraps | `eq` | `in` | `between` (as an arc) | no — no first, no last |


Three, because three is what the batcher does differently. **Levels are orthogonal to all of them**:
any dimension may publish a ladder, ordered or not. `country → region → continent` is a hierarchy
with no meaningful order; `day → week → month` is a hierarchy that also happens to be ordered;
`hour → part_of_day` is a hierarchy on a cycle. Coarsening needs a *parent* function, not a
comparator, and conflating the two is what would have forced `country` to pretend to be ordinal.

✅ `**R-113` · Order is declared, never inferred.** `ordinal` means *this dimension published an
order*, not *these values happen to sort*. Lexicographic fallback is banned outright, because it is
the failure that runs clean: `between "Argentina" and "Brazil"` on a `country` dim would return a
plausible, wrong, silently-empty-of-Belgium answer, and nothing downstream could tell. A dimension
with a ladder but no declared order is `nominal` — it gets levels, and it does not get `between`.

✅ `**R-114` · A cycle is not an order, and it is not a refusal either.** `time_of_day`,
`day_of_week`, `month_of_year` and a fiscal wrap have a successor but no beginning, so `between` on
them means the **forward arc** from `value[0]` to `value[1]` along the declared cycle — `["22:00", "02:00"]` is four hours spanning midnight, not the empty set an ordinal reading returns. Two
consequences follow, and both are refusals: a cyclic dim may not be the sole `order_by` for
`mode: geometric` (`R[first]` has no referent on a ring), and `R-88`'s coarsest-common-level floor
still applies but its ladder is the cycle's, not an ordering's.

**Levels carry their definition, not just their name.**

`week` is not self-describing: Monday-start and Sunday-start produce different groups from identical
rows. Nor is `month` on a fiscal calendar, nor `day` applied to a timestamp, which needs a timezone
before an instant belongs to a date at all — and two sides in different zones will fold the same
moment onto different keys.

⚠️ `**R-109` · A level name is not a definition.** A published level resolves to a definition, and it
is the **resolved** form that goes on the frozen job in `matcher_job_parameters.level_defs` —
`{"level": "week", "anchor": "monday"}`, `{"level": "day", "tz": "Europe/London"}`,
`{"level": "month", "calendar": "fiscal", "starts_on": 26}`. Two jobs quoting the same level name and
producing different groups is the reproducibility failure this closes: the gate re-executes ids, not
buckets, so nothing else in the design would catch it. A level whose definition cannot be resolved
is a refusal, not a default.

**Identity, normalisation and nulls.**

`nominal` compares values for equality — which makes *what counts as equal* the whole question, and
it is not the batcher's to answer. `"12 High St"`, `"12 High Street"` and `"12 High St."` split into
three groups, each with one side, each a residual under `R-93` — a branch that reconciles perfectly
reports as three failures.

⚠️ `**R-110` · Identity belongs to the registry, and it is recorded.** The batcher never case-folds,
trims, or canonicalises anything: a batcher that quietly decides two labels are one is making a
semantic judgement with no gate over it. Where a dimension has a canonical form the **registry**
declares it, the batcher applies it by reference, and
`matcher_job_parameters.normalised_by` records which form was applied per dimension — so a report
can say *"grouped on `branch_id`, addresses canonicalised by `uk_address_v2`"*. The guidance that
follows from this is blunt: **key on identifiers, never on descriptions.** `branch_id`, not
`branch_address`; `country_iso3`, not `"United Kingdom"`. A description is a report label, and
labels are `cell_refs`' job.

⚠️ `**R-115` · A null is not a key.** A row whose key dimension is missing goes to `unplaced` with a
reason, never into a group under `""` or `null`. Grouping the absences together would compare rows
whose only shared property is that nobody recorded the thing being compared on.

`**scope` — what is in play, and the only place a bound is expressed.**

```jsonc
"scope": [
  { "dim": "txn_date", "dim_type": "ordinal", "op": "between",
    "value": ["2026-02-01", "2026-02-28"] },
  { "dim": "currency",  "dim_type": "nominal", "op": "in", "value": ["GBP"] }
]
```

An array of typed constraints, ANDed, applied identically to both sides — `dim` takes the same
per-side form as in `key_by`. `op` is `eq | in | between`; `between` requires a declared order
(`R-113`) or a declared cycle (`R-114`), so it is a refusal on `nominal`. `**scope: []` is legal and
means the whole selection**, which is not a convenience: it is the unbounded-selector defect of
appendix § 6 made visible on the record rather than left implicit in a null period, and `R-62`
scopes the coverage population from exactly this array.

Selecting is not placing. Scope decides which rows exist for this job; `key_by` and `relation`
decide which rows are compared with which. `R-86` still holds across both — neither reads a value
to decide placement.

##### The key is a tuple, and the tuple has a cost

`key_by` is an array, so `(day, branch, currency)` is one key and composite grouping needs no new
construction. What it does need is a denominator that does not lie:

```
key_by: [day, branch_id, currency]     28 × 40 × 3  = 3,360 possible tuples
                                       613 occupied  (rows on at least one side)
                                       412 agreed
```

⚠️ `**R-111` · The denominator is what exists, not what could.** A group is emitted only for an
**occupied** tuple — one carrying rows on at least one side — so `reconciled` reads `412/613` and
never `412/3360`. The Cartesian product is not evidence of anything, and reporting against it turns
a clean recon into an apparent catastrophe the moment a second key dimension is added.
`matcher_job_parameters.key_space` records `{possible, occupied, single_sided}` so the sparsity is
*visible* rather than either hidden or fatal. This is a statistic about **keys**, not a verdict
category — `R-93` still stands, and a single-sided group is still an ordinary residual.

⚠️ `**R-116` · Add a key dimension to localise, not to describe.** `R-88` floors how *fine* each
level may go; this ceilings how *many* dimensions the key carries. Each one multiplies the tuple
space and thins every group, and a group of one row against one row is no longer a reconciliation —
it is a lookup, and it fails on any timing difference at all. **Key at the coarsest tuple that still
localises a discrepancy**, and put the rest in `scope`, where narrowing costs nothing. Currency
usually belongs there; a mixed-unit job is already a refusal, so keying on it buys nothing a scope
constraint does not.

##### Both sides must name the dimension

⚠️ `**R-112` · A key dimension resolves on both sides, or the job is refused.** `dim` is stored as
`{lhs, rhs}` on the frozen job — always, with the bare-string shorthand expanded on the way in — for
the reason `groups[].lhs` is always a list: the record must not have two shapes. Three refusals
follow, all at spec time in the batcher, none of them a coverage finding:


| Condition                                                        | Why it is a refusal, not `unplaced`                                          |
| ---------------------------------------------------------------- | ---------------------------------------------------------------------------- |
| the dim resolves on one side only                                | 100 % of a side unplaced is a spec error wearing a coverage report's clothes |
| the two sides' dims differ in `dim_type`                         | `nominal` against `ordinal` has no common level ladder to meet on            |
| the two sides' levels resolve to different definitions (`R-109`) | Monday-weeks against Sunday-weeks is a silent mis-join                       |


**Same name is not same meaning.** Names resolve per side, against that side's own document and
role — the `txn_date` on `doc-11` and the `txn_date` on `doc-12` are two registry entries, and the
job records both. This is what makes the *transaction date vs posting date* collision visible: the
two sides are not assumed to mean one thing because they spell it one way. Where they genuinely are
different dimensions that must still align — a sale keyed on transaction date against a settlement
keyed on settlement date — that is a `relation`, not a key, and `R-87` is the reason: it is a rule
about the acquirer, worth storing and reusing, not a fact about these rows.

##### 8.2.2.1 · The relation language, in full

```
L[n]  R[n]        the nth item of a side, in its declared order
R[n+k]            k rows later in the series — the only offset the grammar has
R[n..n+k]         a RANGE — every row from n to n+k, summed
R[*]              the whole side as one member
R[first] R[last]  the endpoints — for opening/closing balances
R.F[n]            a named component, when a side draws from several columns
==  +  -          the only operators
```

That is the entire grammar. No multiplication, no conditionals, no functions.


| Real shape                               | Relation                     |
| ---------------------------------------- | ---------------------------- |
| six-day settlement cycle                 | `L[n] == R[n+6]`             |
| the demo's SINOPAY rule                  | `L[n] == R.F[n] + R.C[n+1]`  |
| a settlement covering three days         | `L[n..n+2] == R[n]`          |
| 28 daily rows against one monthly figure | `L[*] == R[n]`               |
| roll-forward                             | `L[first] + L[*] == L[last]` |


✅ `**R-85` · Offsets are positional only — there is no stepping by dimension value.** `R[n+k]` steps
to the k-th next *row*, and that is the only offset the grammar has; there is no `R[d+k]` to step
along a dimension. A second grammar for stepping by value bought nothing but a way for `[n+1]` and
`[d+1]` to silently disagree across a gap in the series — a weekend, a closed store, a skipped
invoice number — which is exactly where lags bite. Value stepping's only real use was giving a
cross-boundary jump a name a person could recognize — *"this group is the last key of one side,
matched forward into the next"* — and that naming is what `positional_type` records instead of a
second grammar: one or more rationale tags saying why an offset was used at all, drawn from a
**closed set of four** — `sequence_lag`, `boundary_crossing`, `component_split`, `coverage_span`.
It is an array because one relation can carry more than one reason. The four are defined with their shapes in § 8.2.3, and recorded as
`matcher_job_parameters.positional_type`; a value outside the set is a refusal (`R-107`).

✅ `**R-86` · The batcher never reads a value to decide placement.** It places rows by position and dimension
only. If it could look at amounts to choose a partner it would be doing the matcher's job with none
of the matcher's gate, and a wrong pairing would arrive pre-justified.

✅ `**R-87` · A relation is a rule; an edit is a fact.** *"This acquirer settles T+6"* is a relation, storable
in an append-note and reusable next case (`R-64`). *"The Feb 11 entry was keyed into March"* is one
group with one id moved — writing it as a relation would claim a pattern that does not exist.

##### 8.2.2.2 · Resolution — mixed native levels, and the rollup that is not an operation

There is no "sum the fine rows to make the coarse one" step, because a group already sums its side.
Nor do the two sides have to sit at the same native level of a dimension; that is the ordinary case.
`lhs` is a sales summary carrying 12 rows at `month`, `rhs` is a bank feed carrying 365 rows at
`day`, the scope is the whole of 2026 — one call, no relation:

```jsonc
batch({ "lhs": { … },                     // 12 rows,  native level: month
        "rhs": { … },                     // 365 rows, native level: day
        "scope":  [ { "dim": "txn_date", "dim_type": "ordinal", "op": "between",
                      "value": ["2026-01-01", "2026-12-31"] } ],
        "key_by": [ { "dim": "txn_date", "dim_type": "ordinal", "level": "month" } ] })
        //           ^ shorthand: both sides spell it the same, so it expands to
        //             { "lhs": "txn_date", "rhs": "txn_date" } on the frozen job

→ 12 groups
  { "key": "2026-01", "lhs": ["<1 coarse id>"], "rhs": ["<31 fine ids>"] },
  { "key": "2026-02", "lhs": ["<1 coarse id>"], "rhs": ["<28 fine ids>"] }, …
```

`level` is a **target applied to each side independently**, not an assertion that the sides agree.
Each row is coarsened from its own native level to the target and filed there: the fine rows fold
31-to-1, the coarse rows are identity. The rollup *is* the group, and it costs nothing — the matcher
sums each side either way. The count asymmetry, `1` against `31`, is normal and carries no meaning.
Written as a relation the same shape is `L[*] == R[n]`. Nothing above is specific to dates: the
identical call against `{ "dim": "store_id", "level": "region" }` folds 40 store rows into 6 region
groups by the same mechanism.

⚠️ `**R-88` · The target level may not be finer than the coarsest side.** `level: "day"` here is a
refusal, not a best effort: the coarse side has no honest `day` key, so the batcher names **month**
as the coarsest common level and stops rather than inventing 31 keys from one row. Equally,
`level: "all"` is legal but wasteful — it collapses the year to one group and one residual, when
`month` localises the same discrepancy to four weeks. **Group at the coarsest common level and no
coarser** — a floor, not a preference. Which level that is, code derives from the two native levels
and the dimension's published ladder; the orch may *ask* for a level in its dispatch guidance, and
if a side cannot honour it that is a reportable finding, not a negotiation. A `nominal` dimension
has no ladder, so its only common levels are `exact` and `all` and the rule is trivially satisfied.

⚠️ `**R-89` · Coarsening loses information, and the report must say so.**
`matcher_job_parameters.native_level` records the level each side reports at, per key dimension, and
`matcher_job_parameters.coarsened_to` what was actually used, so the report can say *"compared at
`txn_date/month`, because the sales summary reports at month; a within-month misposting would not be
visible"* rather than leaving a reader to infer why 365 rows produced 12 verdicts. The sentence
writes itself from the record because `dim` and the **resolved** `level` are both in it — that is
what the type tag is *for*, and `R-109` is why the level is resolved rather than named. An unstated level choice is the difference between a reconciliation and a false comfort —
it is the silent-coarsening failure, and the refusal above is what stops it happening by accident.

✅ `**R-90` · The resolution ceiling is the documents', and it is not a defect.** A fine row filed
under the adjacent coarse key nets to zero across the whole scope and shows as ±one amount on two
neighbouring keys — the residual points at a boundary, not a row. A misplacement *within* one key is
invisible at that level, because the coarse side holds no finer truth to contradict it. **Decided:
this is natural and needs no mitigation.** If a file is given at `month`, no `day` truth exists to
look into; a design that appeared to see through it would be inventing detail. The obligation is to
*state* the level compared at, not to beat it. Where a boundary is genuinely suspected, the answer
is a relation on the finer side (`L[n] == R[n+1]`, `positional_type: ["boundary_crossing"]`) —
never a finer `level`.

##### 8.2.2.3 · Callable from either side of the dispatch

The same function serves both positions, which is what keeps the odd cases open:

```
agent-recon calls batch()  ──▶ matcher_job ──▶ [edits the two groups that are wrong] ──▶ match()
agent-recon names the batch spec in the job  ──▶ recon-job runs batch() inline, feeds match()
```

Pass-through is one call and the model never types an id. When the shape is odd — a single entry
miskeyed into the wrong month — the model **edits the groups it got back**, which is local and
inspectable, rather than reaching for a new parameter. An edit rewrites `groups` **and appends to
`matcher_job_parameters.edits`**: a hand-moved id that leaves no trace would make the job
unreplayable. A
hand-written `matcher_job` with `mode: "explicit"` and no relation is always valid input.

##### 8.2.2.4 · Why groups still exist once relations do

A relation does not replace the group; it **generates** it. The two are source and object code, and
both are kept for the same reasons a compiler keeps both.


|              | relation                    | groups                                             |
| ------------ | --------------------------- | -------------------------------------------------- |
| form         | `L[n] == R.F[n] + R.C[n+1]` | 28 objects, ids enumerated, inside a `matcher_job` |
| who reads it | a person, and the next case | the matcher, and the gate                          |
| answers      | *what is the rule*          | *which rows did it actually resolve to*            |
| survives     | in an append-note, reusable | on the attempt, as the audit record                |


- **It is what makes the matcher dumb.** If the matcher took the relation it would have to order the
series and resolve `n` to an id — every piece of batcher logic, moved one layer down, into the
layer § 8.2.4 exists to keep empty.
- **It is what the gate re-executes.** Re-running a *relation* only proves the expander is
deterministic. Re-summing the *ids* proves the numbers. The second is the check worth having.
- **It is how you see a relation is wrong.** `L[n] == R[n+6]` looks right until you read the groups
and find it paired the second-to-last row with one that is outside the scope entirely. The
expansion is where a bad rule becomes visible.

#### 8.2.3 · Matcher job — the contract between layer 1 and layer 2

Nothing crosses the boundary except this: no handles to re-query, no callbacks, no reference to the
relation the matcher would have to interpret. **Once emitted it is frozen** — stored on the attempt,
re-executed by the gate (§ 13), and read six months later to see how a verdict was reached.

That immutability is the point of naming it. If the matcher could ask the batcher for more rows, or
re-expand a relation, the two layers would be one layer with a function call in the middle.

##### The schema, in full

```jsonc
{
  "matcher_job": {
    // ── identity ────────────────────────────────────────────────────────────
    "job_id":     "job-004",              // this dispatch
    "recon_id":   "recon-001",            // the durable claim being tested (§ 9.1)
    "attempt":    2,                      // monotonic per recon_id
    "issued_at":  "2026-02-28T11:04:02Z",
    "issued_by":  "agent-recon",          // ENUM: agent-recon | orch | batch_passthrough

    // ── the work ────────────────────────────────────────────────────────────
    "groups": [
      { "key": "2026-02-02",
        "lhs": ["c7c830a5"],
        "rhs": ["0236046f", "9ab41e02"] },
      { "key": "2026-02-03", "lhs": ["1f0c…"], "rhs": ["77b2…"] }
    ],

    // ── how the numbers are compared (the ONLY knob, § 8.2.4) ───────────────
    "tolerance": { "abs": 0.01 },         // KEYS: abs | pct | both; both ⇒ the looser wins

    // ── where value(id) comes from ──────────────────────────────────────────
    "value_source": {
      "table":   "transactions",
      "id_col":  "txn_id",
      "value_col": "amount",
      "unit":    "GBP",                   // one unit per job; mixed units are a refusal
      "sign":    "as_stored"              // ENUM: as_stored — the only legal value;
                                          //   "abs" is a refusal (§ 8.2.4, placement-as-sign)
    },

    // ── coverage denominator ────────────────────────────────────────────────
    "population": {
      "lhs": ["c7c830a5", "1f0c…", "…"],  // everything the lhs selection matched
      "rhs": ["0236046f", "…"]            // everything the rhs selection matched
    },
    "unplaced": {
      "lhs": [],
      "rhs": ["8f2a3c11"],                // matched the selection, landed in no group
      "reason": { "8f2a3c11": "no partner at [n+6] within scope" }
    },

    // ── matcher_job_parameters: how the groups came to exist (audit only; never executed) ─
    "matcher_job_parameters": {
      "mode":     "geometric",            // ENUM: dimensional | geometric | explicit
      "key_by":   [],                     // typed dim refs; non-empty iff mode = dimensional
                                          //   [{ dim: {lhs, rhs}, dim_type, level }]
                                          //   dim names are FREE TEXT, always per-side (R-112)
                                          //   dim_type ENUM: nominal | ordinal | cyclic
                                          //   level from that dimension's published ladder
      "relation": "L[n] == R.F[n] + R.C[n+1]",   // set iff mode = geometric
      "positional_type": ["sequence_lag"],       // ENUM[], one or more:
                                          //   sequence_lag     | boundary_crossing
                                          //   | component_split | coverage_span
                                          //   REQUIRED iff the relation uses [n±k]; else []
      "order_by": "txn_date asc, txn_id asc",    // what "the nth item" meant
      "lhs_sel":  { "measure": "clearing.card.amex",
                    "role": "SS",  "doc_id": "doc-11" },   // role ENUM: SS | SPA | CIH | CCR
      "rhs_sel":  { "measure": "bank.settlements.card.amex",
                    "role": "CCR", "doc_id": "doc-12" },
      "scope":    [ { "dim": "txn_date", "dim_type": "ordinal", "op": "between",
                      "value": ["2026-02-01", "2026-02-28"] } ],
                                          // op ENUM: eq | in | between; [] = whole selection
      "native_level": { "lhs": { "txn_date": "month" },
                        "rhs": { "trans_dt": "day"   } },
                                          // per side, per key dimension: the level each side
                                          //   reports at, before coarsening
      "coarsened_to": null,               // { dim: level } | null — null when nothing was
                                          //   forced; otherwise the level the coarser side
                                          //   compelled, rather than the one asked for (§ 8.2.2.2)
      "level_defs": { "txn_date": { "level": "month", "calendar": "gregorian" } },
                                          // R-109: the RESOLVED definition of every level used —
                                          //   week anchor, timezone, fiscal start. A name alone
                                          //   does not reproduce the buckets
      "normalised_by": { "txn_date": null },
                                          // R-110: canonical form applied per dim, by reference
                                          //   to the registry; null = values used as stored
      "key_space": { "possible": 3360, "occupied": 613, "single_sided": 201 },
                                          // R-111: groups exist for OCCUPIED tuples only; this
                                          //   records the sparsity instead of hiding it
      "edits": [
        { "key": "2026-02-11",
          "side": "rhs",                  // ENUM: lhs | rhs
          "op":   "move_in",              // ENUM: move_in | move_out
          "ids": ["3f2ab901"], "from_key": "2026-03-11",
          "by": "agent-recon", "why": "entry keyed into the wrong month" }
      ]
    },

    // ── traceability back to the documents ──────────────────────────────────
    "cell_refs": { "c7c830a5": "SS!R10", "0236046f": "CCR!E677" }
  }
}
```

##### Field by field


| Field                                    | Type      | Req | Written by  | Why it is here                                                                                                                            |
| ---------------------------------------- | --------- | --- | ----------- | ----------------------------------------------------------------------------------------------------------------------------------------- |
| `job_id`                                 | string    | ✔   | dispatch    | joins the attempt, the gate record and the report                                                                                         |
| `recon_id`                               | string    | ✔   | dispatch    | the durable claim; a job without one is orphan evidence                                                                                   |
| `attempt`                                | int       | ✔   | code        | two attempts may group differently and both be right (§ 9.1)                                                                              |
| `issued_at` / `issued_by`                | ts / enum | ✔   | code        | distinguishes a `batch()` pass-through from hand-edited groups                                                                            |
| `groups[].key`                           | string    | ✔   | batcher     | **opaque to the matcher** — never parsed, never ordered                                                                                   |
| `groups[].lhs` / `.rhs`                  | string[]  | ✔   | batcher     | always a list, even of one — a scalar union would be a special case in the one function that must not have any                            |
| `tolerance`                              | object    | ✔   | agent-recon | the single *how numbers compare* parameter                                                                                                |
| `value_source`                           | object    | ✔   | code        | makes `value(id)` a lookup, not a decision                                                                                                |
| `population.lhs/.rhs`                    | string[]  | ✔   | batcher     | the coverage denominator; empty is legal, absent is not (`R-63`)                                                                          |
| `unplaced`                               | object    | ✔   | batcher     | rows the grouping *could not* place — the honest half of coverage                                                                         |
| `matcher_job_parameters`                 | object    | ✔   | batcher     | closes `R-69`: the rule that generated the groups, recorded on the attempt                                                                |
| `matcher_job_parameters.key_by`          | array     | ✔   | batcher     | the typed dim refs that formed the keys; per-side free-text `dim`, closed `dim_type` — the report's only source for *what was grouped on* |
| `matcher_job_parameters.level_defs`      | map       | ✔*  | batcher     | required for every level used; the resolved definition, so the buckets are reproducible (`R-109`)                                         |
| `matcher_job_parameters.normalised_by`   | map       | ✔   | batcher     | canonical form applied per dim, by registry reference; `null` per dim when values were used as stored (`R-110`)                           |
| `matcher_job_parameters.key_space`       | object    | ✔*  | batcher     | required when `key_by` names more than one dim; makes tuple sparsity visible without putting it in a denominator (`R-111`)                |
| `matcher_job_parameters.scope`           | array     | ✔   | batcher     | the typed constraints that bounded the job; `[]` records an unbounded selection rather than hiding it                                     |
| `matcher_job_parameters.native_level`    | map       | ✔   | batcher     | per side, per key dimension, the level it reports at; the two may differ and usually do                                                   |
| `matcher_job_parameters.positional_type` | enum[]    | ✔*  | batcher     | required whenever an offset appears; the rationale for it, from the closed set below (§ 8.2.2.1)                                          |
| `matcher_job_parameters.order_by`        | string    | ✔*  | batcher     | required for `mode: geometric` — `n` is meaningless without it                                                                            |
| `matcher_job_parameters.edits`           | array     | ✔   | agent-recon | every hand-move, with a reason; empty array when untouched                                                                                |
| `cell_refs`                              | map       | ○   | batcher     | id → source cell, for the report only                                                                                                     |


##### Enumerations — every closed vocabulary in the job

**A value outside its list is a refusal, not a passthrough.** These are closed sets, and they are
closed for the same reason the matcher takes no shape parameter (`R-70`): a free-text field here
becomes a taxonomy in six months. The rule for extending one is at the end of this section.


| Key                                          | Values                                                                       | Notes                                                                                                                              |
| -------------------------------------------- | ---------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------- |
| `issued_by`                                  | `agent-recon` | `orch` | `batch_passthrough`                                 | who emitted the job; distinguishes a pass-through from hand-edited groups                                                          |
| `tolerance` *(keys)*                         | `abs` | `pct` | `both`                                                       | `both` ⇒ the looser of the two wins                                                                                                |
| `value_source.sign`                          | `as_stored`                                                                  | the only legal value — `abs` is a refusal (§ 8.2.4)                                                                                |
| `…parameters.mode`                           | `dimensional` | `geometric` | `explicit`                                     | `explicit` = hand-written groups, no relation                                                                                      |
| `…parameters.key_by[].dim_type`              | `nominal` | `ordinal` | `cyclic`                                             | what may be inferred from the values; the *only* thing the batcher knows about a dimension                                         |
| `…parameters.key_by[].dim`                   | **open — free text**, as `{lhs, rhs}`                                        | the dimension's own name on each side; never parsed, echoed into the report verbatim. Shorthand expands before freezing (`R-112`)  |
| `…parameters.key_by[].level`                 | **closed per dimension** — `exact` | `all` | a level the dimension publishes | non-empty `key_by` iff `mode: dimensional`; `key_by: []` = one group for the whole selection                                       |
| `…parameters.scope[].op`                     | `eq` | `in` | `between`                                                      | `between` needs a declared order (`R-113`) or a declared cycle, where it means the forward arc (`R-114`); a refusal on `nominal`   |
| `…parameters.positional_type`                | see the table below                                                          | one or more; required iff the relation uses `[n±k]`                                                                                |
| `…parameters.native_level.{lhs,rhs}`         | `{ dim: level }`                                                             | what each side reports at, per key dimension; no `all` — a row always sits at some level                                           |
| `…parameters.level_defs.{dim}`               | object — **open, per level**                                                 | the resolved definition; its keys are the level's own parameters (`anchor`, `tz`, `calendar`), not a vocabulary this document owns |
| `…parameters.coarsened_to`                   | `{ dim: level }` | `null`                                                    | `null` when nothing was forced; otherwise the level the coarser side compelled (§ 8.2.2.2)                                         |
| `…parameters.lhs_sel.role` / `.rhs_sel.role` | `SS` | `SPA` | `CIH` | `CCR`                                                 | the four document roles the CellStore is keyed by                                                                                  |
| `…parameters.edits[].side`                   | `lhs` | `rhs`                                                                | which side of the group was edited                                                                                                 |
| `…parameters.edits[].op`                     | `move_in` | `move_out`                                                       | a move is always recorded on both groups it touches                                                                                |


##### `positional_type` — the four rationales

Every offset in a relation exists for one of four reasons, and the tag says which. It is an
**array** because one relation can carry more than one — the SINOPAY rule below is both a lag and a
column split. It records *why*, never *what*: the offset itself is already in the relation, and the
groups are already expanded.


| Value               | The shape it names                                                                                                                                                                                                                              | Example relation                     |
| ------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------ |
| `sequence_lag`      | A settlement, clearing or processing lag — the partner row arrives k rows later in the series. § 9.4b.                                                                                                                                          | `L[n] == R[n+6]`                     |
| `boundary_crossing` | The pairing crosses a cut-off on the key dimension — the last row of one key landing under the next. The resolution issue of § 9.4c, and the named case value stepping used to serve: *"this group is one key, matched forward into the next."* | `L[n] == R[n+1]` at a key boundary   |
| `component_split`   | One side draws from several columns that do not share an offset. § 8.2.2.1.                                                                                                                                                                     | `L[n] == R.F[n] + R.C[n+1]`          |
| `coverage_span`     | One row on one side covers several on the other — a settlement covering three days, or a rollup written geometrically.                                                                                                                          | `L[n..n+2] == R[n]` · `L[*] == R[n]` |


Constructs with **no** offset need no tag and take `[]`: a plain `L[n] == R[n]`, and the endpoint
forms `R[first]` / `R[last]` used for roll-forward balances.

⚠️ `**R-107` · Extending a vocabulary is a design change, not a config change.** A new
`positional_type` is added only when a real case shows an offset whose reason none of the four
names — and it is added *here*, with its shape and an example, so the next reader learns the
vocabulary from one place. The failure mode this prevents is the tag drifting into free text, where
`"T+1 lag"`, `"lag"` and `"delayed"` are three spellings of one fact and no report can group by it.
The same applies to `role`, `dim_type`, `op` and a dimension's published `level` ladder — but **never to `dim` itself**, which is free text by design (`R-108`): the vocabulary is closed over *kinds*, open over *things*.

##### What the batcher refuses at spec time

Grouping errors, caught before a job is ever frozen. They are the batcher's because `key_by` lives
in `matcher_job_parameters`, which the matcher is defined not to read (§ 8.2.4) — a matcher that
policed these would have to breach the invariant that keeps `matcher_job_parameters` safe to grow.
The gate re-reads the frozen job and can re-assert them; the matcher cannot and should not.


| Condition                                                   | Why                                                                                                          |
| ----------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------ |
| a `key_by` dim resolves on one side only                    | `R-112` — a wholly unplaced side is a spec error, not a coverage finding                                     |
| the two sides of one `key_by` entry differ in `dim_type`    | no common ladder to meet on                                                                                  |
| the two sides' levels resolve to different definitions      | `R-109` — Monday-weeks against Sunday-weeks is a silent mis-join                                             |
| a level used with no resolvable definition                  | `R-109` — a name alone does not reproduce buckets                                                            |
| `op: between` on a `nominal` dim                            | `R-113` — lexicographic order is not an order                                                                |
| a `cyclic` dim as the sole `order_by` for `mode: geometric` | `R-114` — `R[first]` has no referent on a ring                                                               |
| `key_by` naming the same column as `value_source.value_col` | grouping by the number being compared; the pairing arrives pre-justified and the gate cannot see it (`R-86`) |
| a level finer than the coarsest side's native level         | `R-88`                                                                                                       |


##### What the matcher refuses on receipt

Structural refusals, all before any arithmetic — a bad job returns `INVALID_OUTCOME` rather than a
number:


| Condition                                                                    | Why                                                                        |
| ---------------------------------------------------------------------------- | -------------------------------------------------------------------------- |
| an id repeats within one side of one group                                   | double-counting; the diff would be silently wrong                          |
| an id appears in `groups` but not in `population`                            | the denominator does not describe the work                                 |
| a group has both sides empty                                                 | nothing to compare                                                         |
| `groups` is empty                                                            | an empty verdict is not a verdict                                          |
| mixed `unit` across the referenced rows                                      | adding GBP to EUR                                                          |
| `mode: geometric` with no `order_by`, or an offset with no `positional_type` | the expansion is not reproducible, or its rationale is undocumented        |
| any enum key carrying a value outside its list                               | a closed vocabulary that accepts one unknown value is not closed (`R-107`) |
| any field outside this schema                                                | the matcher takes no shape parameter (`R-70`)                              |


An id in **two different groups** is *not* a refusal — a row can legitimately participate in a
day comparison and a month one — but it is reported in `integrity.reused_ids` so the gate can see it.

##### What is deliberately absent


| Not here                                              | Because                                                                                          |
| ----------------------------------------------------- | ------------------------------------------------------------------------------------------------ |
| `relation` as something to execute                    | it is in `matcher_job_parameters`, for reading; the expansion already happened                   |
| any operator, sign or coefficient                     | placement is the sign (§ 8.2.4)                                                                  |
| `kind` / `strategy` / `align_on` / `grain` / `window` | the old selector vocabulary — all answered upstream by *which ids went into which group* (§ 9.1) |
| filters, date ranges, queries                         | the batcher resolved them; the matcher never selects                                             |
| `one_sided`                                           | an empty side is a residual, not a category (§ 8.2.4)                                            |


**The rule for growing it:** a field may be added when it records *how the groups were formed* — it
goes in `matcher_job_parameters`, and the matcher ignores it. A field that would change what the
matcher *does* is `R-70` (§ 8.2.4).

#### 8.2.4 · Matcher — compares the groups

Formerly `verify_tie`. **One operation, one parameter, and it stays that way.**

**Input is a `matcher_job` and nothing else** (§ 8.2.3). It reads `groups`, `tolerance`,
`value_source` and `population`; it ignores `matcher_job_parameters` entirely, which is the whole
reason `matcher_job_parameters` is safe to grow.

```jsonc
match(matcher_job)                        // no second argument, ever
→ {
  "job_id":     "job-004",
  "verdict":    "MATCHED",                // MATCHED | MATCHED_WITH_EXPLANATIONS | GENUINE_VARIANCE
                                          // | INVALID_OUTCOME | BUDGET_EXHAUSTED
  "reconciled": "26/28",                  // groups that agreed / groups compared — the
                                          //   denominator is OCCUPIED tuples, never the
                                          //   Cartesian key space (R-111)
  "groups":     [ { "key": "2026-02-02", "lhs_sum": 101.20, "rhs_sum": 101.20,
                    "diff": 0.0, "matched": true } ],
  "residuals":  [ { "key": "2026-02-05", "diff": -962.00 } ],     // SIGNED
  "coverage":   { "grouped": 224, "population": 267, "unaccounted": ["8f2a…"] },
  "integrity":  { "duplicate_ids": [], "reused_ids": [] },
  "cell_refs":  { "lhs": ["R10"], "rhs": ["E677"] },
  "gate":       { "exit": "accepted", "checks": [ … ] }
}
```

The body is four lines and will never be more:

```
for each group:  refuse if an id repeats within a side
                 lhs_sum = Σ value(id) for id in lhs
                 rhs_sum = Σ value(id) for id in rhs
                 matched = |lhs_sum − rhs_sum| ≤ tolerance
```

✅ `**R-91` · `key` is opaque.** A day, a month, a branch, an invoice, a batch — the matcher neither parses
nor orders it. Every axis question was answered upstream, which is why none of them appears here.

✅ `**R-92` · Subtraction needs no operator.** Any linear relation with ±1 coefficients rearranges so every
term is additive: `a − b = c` is `a = c + b`, and placement *is* the sign. Your sales identity
`gross − discounts + service + adj = net` becomes
`lhs = gross + service + adj` against `rhs = net + discounts` — 1281.70 both sides on 2026-02-04.
The only thing this cannot express is a **computed coefficient** (`fee = 0.02 × gross`), and in
these statements a fee is a stored row, not a rate to apply. If one ever is, the answer is a derived
transaction written by the pipeline — never a multiply inside the matcher.

✅ `**R-93` · `one_sided` does not exist here.** A group with an empty side has `rhs_sum = 0` and a diff equal
to the whole of `lhs`, and counts as a residual like anything else. It cannot vanish from a
denominator, because every group is in the denominator by construction. The counterpart rule is
`R-111`, one layer up: a tuple with rows on **neither** side never becomes a group at all, so the
denominator is what the data occupies. The two together are the whole of it — nothing that exists is
dropped, nothing that does not exist is counted.

✅ `**R-70` · Resolved — the extension rule.** Every future request will feel like it belongs in the
matcher, because that is where comparison happens. It does not. Before adding anything, ask whether
it changes *which rows are compared* or *how the numbers are compared*; only the second is the
matcher's, and there is very little of it. The moment this takes a second shape parameter it is a
taxonomy again.

Nothing here was ever undecided — the rule is `R-84` seen from below, and it is enforced in code
rather than remembered: the matcher takes a `matcher_job` and no second argument (§ 8.2.4), any field
outside that schema is `INVALID_OUTCOME`, and every vocabulary in the job is closed (`R-107`). What
remains is not an open question but a standing discipline, applied at each change.

#### 8.2.5 · Gate — judges the result

Unchanged. The numeric gate is the `recon-job-gate` of § 13: schema check, then re-execution —
re-sum *those exact primary keys* and diff against the claim. A list of ids is replayable in a way a
selector never was.

What agent-recon then reports upward, and how a parked or failed task is distinguished from an empty
one, is § 9.6.

---

---

## 9 · Agent-Recon

> Absorbs former §§ 9–12 (Recon Context / Action / Gate / Submit), which were one layer described
> in four places. § 13–§ 16 keep their numbers so existing cross-references still resolve.

The layer between routing and arithmetic. It receives a **gap** and returns **evidence**. Its whole
job is to decide *what should be compared with what*, and *which rows carry it* — then to hand
that decision to a function that cannot argue with it. In the value pipeline (§ 8.3) it also makes
the matches code could not, and the user reviews every one (`R-42`, § 9.5).

---

### 9.1 · Vocabulary — three things, one word

"Check" has been doing three jobs. They sit at different levels and have different lifetimes, so
each gets its own name and none of them is called a check.


| Term           | Is                                                        | Lives in                                                              | Lifetime            |
| -------------- | --------------------------------------------------------- | --------------------------------------------------------------------- | ------------------- |
| **recon**      | the claim that two sets of records must agree, and why    | `recon_data` (definition) · `recon_plan` (the decision and its phase) | permanent, per case |
| **group**      | one comparison unit inside a dispatch — `{key, lhs, rhs}` | the `recon-job` request; recorded on the attempt                      | one attempt         |
| **gate check** | an assertion *code* makes about whether the work was done | `gate.checks[]`                                                       | one submission      |


A fourth term, the **recon job**, is the unit of work that carries the other three: one execution of
the § 8.2 pipeline against one recon, producing many groups and gated by several gate checks. It is
defined in full in § 9.2, once the pipeline it runs has been described.

#### What a recon is

**A recon is a claim that two sets of records must agree, named symbolically.** Not a query, not a
procedure, and not a pair of cell ranges: *"Amex takings as reported by the sales summary must
equal Amex settlements as reported by the acquirer statement, for February."* Two **measures**, two
**document roles**, one **scope** (§ 8.2.2 — February here, but a store or a contract just as
legitimately).

That is the whole test of whether something deserves to be a recon. Reconciliation is the claim
that **the records we hold must match the real world**; a recon is one instance of it. Takings
recorded in a sales summary must appear in the bank or the cash book. Cash counted must equal cash
banked plus cash held. What deserves a recon is decided by what the documents are and what they
claim — never by a catalogue of permitted relationships, and there is deliberately not going to be
one.

A recon is **durable and user-approved**. It outlives the task that created it, accumulates
attempts, and carries a phase (`recon_phase`):

```
proposed ──▶ confirmed ──▶ tied
    │            │      └─▶ tied_with_open_exception
    │            └────────▶ open_exception
    └─▶ waived │ missing_document
```

`proposed` and `confirmed` are decisions and may be set by agent-recon. **Every phase that reports
an outcome is written by code from the verdicts** — the layer that wants the recon cannot also
grade it.

#### What a group is

**A group is one comparison the job actually performs**, and there are many per dispatch. A recon
over February is one recon and roughly 28 groups.

```jsonc
{ "key": "2026-02-02", "lhs": ["c7c830a5"], "rhs": ["0236046f"] }
```

**The recon says what must agree; the groups say how it was tested.** That split is the load-bearing
one in this design. The same recon can be tested with different groupings — by day or by month, with
a settlement pulled forward or not — and every question the old selector vocabulary tried to answer
(`align_on`, `grain`, `window`, `combine`) is answered by *which ids went into which group*.

Because the grouping is a choice rather than a property of the recon, **it is recorded on the
attempt, not on the definition.** Two attempts of one recon may group differently and both be
right; what the report must never do is state a verdict without stating how it was reached
(§ 9.4c).

#### What a gate check is

**A gate check is an assertion about the work, not about the books.** *"recon-001 returned a valid
Outcome"* — pass. It never says whether numbers agreed; that is a verdict, and it belongs to the
recon. One submission carries several, and they are the orch's evidence that the task did what it
was dispatched to do (§ 9.6).

---

### 9.2 · What a recon job is

§ 9.1 named three things and none of them moves. A **recon job** is the fourth term, and it is the
one that does: **a recon job is one execution of the § 8.2 pipeline against one recon.** It is what
an *attempt* is, seen as a unit of work rather than as a row in a history.


|             | recon                                         | recon job                                                    |
| ----------- | --------------------------------------------- | ------------------------------------------------------------ |
| is          | the claim that two sets of records must agree | one test of that claim                                       |
| lifetime    | permanent, per case                           | one attempt                                                  |
| lives in    | `recon_data` · `recon_plan`                   | the job record — `job_id`, carrying `recon_id` and `attempt` |
| authored by | the user, on a proposal                       | agent-recon, when it chooses a grouping                      |
| answers     | *what must agree*                             | *whether it did, and how that was tested*                    |
| plural      | one per claim                                 | many per claim; a recon with three attempts has three jobs   |


##### What one is made of

Four parts, produced in order and stored together on the attempt. The job **is** the four together —
an outcome without the `matcher_job` that produced it is a number nobody can replay, and a
`matcher_job` without an outcome is a plan, not a job.


| Part                                                                                           | Produced by      | Defined in     |
| ---------------------------------------------------------------------------------------------- | ---------------- | -------------- |
| the **spec** — a batch spec, or a hand-edited `matcher_job`, handed to one `batcherMatcherJob` | agent-recon      | § 8.2.1        |
| the `**matcher_job`** — frozen at issue, never re-derived                                      | batcher          | § 8.2.3        |
| the **outcome** — verdict, per-group sums, signed residuals, coverage, integrity               | matcher          | § 8.2.4        |
| the **gate record** — schema check, then re-execution of those ids                             | `recon-job-gate` | § 8.2.5 · § 13 |


The job's identity fields are the first three lines of the `matcher_job`: `job_id` is this dispatch,
`recon_id` is the durable claim it tests, and `attempt` is monotonic per `recon_id`. A job without a
`recon_id` is orphan evidence and is refused — every number this system produces has to be traceable
to a claim somebody approved.

##### Its lifecycle

```
agent-recon chooses a grouping        (THINK — the only model call, § 9.3)
        │
        ▼
batcherMatcherJob issued              job_id minted · matcher_job FROZEN
        │
        ▼
matcher runs                          pure function · no model · N jobs may be in flight
        │
        ▼
gate re-executes                      re-sum those exact ids, diff against the claim
        │
        ▼
written to the attempt                the phase advances; OBSERVE re-assembles (§ 9.3)
```

**A recon job is a dispatch, not a conversation.** Once issued it takes no further input: it cannot
ask the batcher for more rows, cannot widen its scope, and cannot be nudged toward a better answer.
If the grouping was wrong, the answer is a **second job** — a new attempt, with its own frozen
`matcher_job` — and both attempts stay on the record. Two attempts of one recon may group
differently and both be right (§ 9.1); what the report must never do is state a verdict without
stating how it was reached.

**Its verdict is not agent-recon's.** The model chose the input and reads the output; the verdict
(`MATCHED` · `MATCHED_WITH_EXPLANATIONS` · `GENUINE_VARIANCE` · `INVALID_OUTCOME` ·
`BUDGET_EXHAUSTED`) is computed by code and blessed by the gate. This is `R-42` in its narrowest
form: the layer that wants the recon cannot also grade it.

##### What a recon job is not


| Not                 | Because                                                                                    |
| ------------------- | ------------------------------------------------------------------------------------------ |
| a recon             | the recon is the claim and survives the case; the job is one attempt at it                 |
| a group             | one job carries many groups — a February recon is one job and roughly 28 groups (§ 9.1)    |
| a task              | one task from the orch may dispatch several jobs, across several recons (§ 10.1)           |
| a model call        | the job is a pure function; the model is upstream of it and downstream of it, never inside |
| a unit of judgement | it produces a verdict about numbers, never a `gate.passed` about the work (§ 9.6)          |


##### The two dispatch forms


| Tool              | The groups come from                                                                                    |
| ----------------- | ------------------------------------------------------------------------------------------------------- |
| `recon_job`       | a batch spec, or a hand-edited `matcher_job` — the two input forms `batcherMatcherJob` accepts, § 8.2.1 |
| `recon_job_cross` | other recons' **signed** residuals; the members must already hold results (§ 9.4a)                      |


Both are the same execution. `recon_job_cross` is not a different kind of job — it is a normal one
whose groups happen to be built from rows earlier jobs left unexplained, and the only thing it adds
is an ordering obligation: members first, then the job that nets them.

---

### 9.3 · The loop

```mermaid
flowchart TD
    IN([task from orch: a GAP, plus recon_ids that may be empty])
    IN --> OB

    OB["<b>1 · OBSERVE</b> — code, off-budget, every pass<br/>gap · recon directory with signed residuals · measure inventory<br/>document roles · approval state · <b>every append-note on the case</b>"]
    OB --> TH{"<b>2 · THINK</b> — the only model call<br/>what does this gap still need?"}

    TH -->|"no recon covers the gap"| C["propose_recon — measures + roles"]
    TH -->|"recons exist, unapproved"| ASK["propose_recon_plan → park"]
    TH -->|"a recon has no verdict"| G["<b>group transaction ids</b><br/>query_transactions · get_fidelity_snapshot"]
    TH -->|"every recon has a verdict"| STOP([stop calling tools])

    C --> W
    G -->|"N in parallel"| RJ["<b>recon-job</b> × N<br/>pure function · no model"]
    RJ --> W["<b>3 · WRITE</b> — code<br/>append result · advance plan phase"]
    W --> OB

    ASK --> PARK([task ENDS · orch mints the card · a later turn resumes it])
    PARK -.->|"their answer arrives in OBSERVE"| OB

    STOP --> GATE["<b>4 · GATE</b> — agent-recon-gate, code only"]
    GATE --> SUB["<b>5 · SUBMIT</b> — promote notes,<br/>write recon_agent_submitTo_orch"]
    SUB --> OUT([the write wakes the orch])

    style OB fill:#E5EBF4,stroke:#27508C,stroke-width:2px,color:#161C26
    style TH fill:#FFFFFF,stroke:#27508C,stroke-width:2px,color:#161C26
    style G fill:#FFFFFF,stroke:#5A6675,color:#161C26
    style C fill:#FFFFFF,stroke:#5A6675,color:#161C26
    style W fill:#E5EBF4,stroke:#27508C,color:#161C26
    style RJ fill:#E4EFE8,stroke:#1E6E4B,stroke-width:2px,color:#161C26
    style GATE fill:#E4EFE8,stroke:#1E6E4B,color:#161C26
    style SUB fill:#E4EFE8,stroke:#1E6E4B,color:#161C26
    style ASK fill:#F6E7DF,stroke:#A8492A,color:#161C26
    style PARK fill:#F6E7DF,stroke:#A8492A,color:#161C26
    style IN fill:#FFFFFF,stroke:#5A6675,color:#161C26
    style STOP fill:#FFFFFF,stroke:#5A6675,color:#161C26
    style OUT fill:#FFFFFF,stroke:#5A6675,color:#161C26
```



✅ `**R-94` · OBSERVE is inside the loop.** It is code-assembled, costs no tool call and no read budget, and
is re-assembled after every write. Seeing the state of the case must never compete with acting on
it, and must never depend on the model remembering to look.

✅ `**R-95` · THINK is the only model call**, and only one branch of it leaves the loop with a question. The
model never declares completion — it stops calling tools, and code decides whether the stop was
earned (§ 9.6).

---

### 9.4 · Recon problems, and how this design addresses them

The three shapes every real case is made of. **None of them needs a parameter** — each is a
statement about which ids go in which group, so each is resolved in § 8.2.2. What is left here is
only what the batcher's mechanics do not say: how agent-recon *arrives* at the right grouping.

#### (a) Cross-ties — a comparison whose inputs are other comparisons

Two rails settle as one deposit; a residual on one family is explained by an equal and opposite
residual on another. Neither is knowable before the members have results.

**How it is handled.** Agent-recon reads the recon directory in OBSERVE — every recon on the case
with its **signed residuals by day** — and forms the next grouping from it. The cross-tie is not a
different *kind* of recon: it is a normal `recon-job` whose groups happen to be built from rows
that earlier jobs left unexplained.

**Why the sign is load-bearing.** `+500` on one family against `−500` on another, same day, nets to
zero: one entry booked in the wrong place, nothing missing. `+500` against `+500` sums to 1,000
genuinely unaccounted for. Same magnitudes, opposite conclusions — which is why residuals travel
signed and are never reported as magnitudes.

**Ordering is agent-recon's**, and it is the one sequencing decision this layer owns: members
first, then the comparison that nets them. A job dispatched before its inputs exist has nothing to
group.

#### (b) Timing — a transaction recorded late or early

Settlement lands six rows later. A tender registers four rows after the sale. A cut-off puts the
last takings of one key under the next one.

**How it is handled.** The sale and its settlement go in the same group — a relation when it is a
rule, an edit when it is a one-off (§ 8.2.2.1). No window, no offset, no lag type: an irregular lag, a
per-column lag and a weekend-shifted lag are the same construction.

**How agent-recon finds the offset.** After a job returns, `residuals[]` carries `{key, diff}` — so
an amount appearing on one key and its negative on another is visible *without any further fetch*.
Where the residual list is not enough, `get_fidelity_snapshot` shows the sheet itself, and the
answer is often structural rather than temporal: a statement carrying both a **transaction date**
and a **settlement date** is not a lag to be tolerated, it is a second dimension to put in `key_by`.

🚩 `**R-64`** — a confirmed timing rule is case knowledge, not a run detail. It belongs in an
append-note against the file **as a relation**, so the next case starts from `L[n] == R[n+6]`
rather than rediscovering it. This is the only route by which *"this acquirer settles on six days"*
survives a session, since OBSERVE is pushed and there is no later fetch.

#### (c) Resolution — a coarse side against a fine one

Fully answered by `key_by` in § 8.2.2.2: the mechanics, the coarsest-common-level floor, the
refusal to file a side finer than it reports, and the obligation to state the level compared at.

The only point that belongs to this layer rather than to the batcher: **resolution is not a property
of the recon.** It is the level agent-recon chose for one attempt, on one dimension, it is recorded
on that attempt (§ 9.1), and a later attempt of the same recon may legitimately choose a different
level — or a different dimension entirely.

---

### 9.5 · Tools

Ten reads, eight writes. Read tools fetch what OBSERVE deliberately caps; write tools change the
case or spend a worker.


| Read                      | Returns                                                                                                                                |
| ------------------------- | -------------------------------------------------------------------------------------------------------------------------------------- |
| `get_recon`               | One recon in full: definition plus latest result; `include_history` for every attempt                                                  |
| `query_recons`            | Every recon with its latest verdict and **signed** residuals                                                                           |
| `get_recon_data_report`   | One row per recon folded with its latest attempt                                                                                       |
| `get_recon_plan`          | The coverage plan — one entry per recon, with the phase it has reached                                                                 |
| `get_working_notes`       | Case knowledge — hypotheses and findings promoted by earlier runs                                                                      |
| `get_append_note_accrued` | Every note appended to anything on this case                                                                                           |
| `get_file_profile`        | A file's per-sheet header row, date axis, money columns, anomaly notes                                                                 |
| `get_fidelity_snapshot`   | ~20 rows of a sheet, from the **data region**, header row always included, `from_row` to page                                          |
| `batch`                   | Form the groups without comparing them — returns a `**matcher_job`** (§ 8.2.3) for preview and edit. Reads no verdict, so it is a read |
| `query_transactions`      | The rows themselves — id, value, dims, measure, source cell — filterable by measure, file, and any `scope` constraint (§ 8.2.2)        |



| Write                      | Effect                                                                                                                                                              |
| -------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `propose_recon`            | Create a recon on this case, naming **measures and document roles** — never a column, row or cell                                                                   |
| `propose_recon_plan`       | Put the intended recons to the user and stop; nothing dispatches until answered                                                                                     |
| `amend_plan`               | Record a planning decision — confirm, waive, mark a document missing, attach rationale                                                                              |
| `ensure_measures_assigned` | Label this case's transactions with canonical measures. Idempotent, own budget, returns a status                                                                    |
| `ensure_file_profiled`     | Re-profile a stale file. Idempotent, own budget, returns a status                                                                                                   |
| `append_note`              | Record a finding against a file, column, recon or transaction so it survives the run                                                                                |
| `recon_job`                | Dispatch one comparison — batcher, matcher, gate (§ 8.2; the unit itself is § 9.2). Takes a batch spec *or* a hand-edited `matcher_job`. N may be in flight at once |
| `recon_job_cross`          | The same, where the groups were built from other recons' residuals                                                                                                  |


✅ `**R-42` restated — agent-recon writes matches in the value pipeline.** It sees values, and in
§ 8.3 it makes and undoes matches itself (`make-match`, `undo-match`). Every write is checked by code
before it lands, re-checked by the gate from the source rows, and reviewed by the user. What it never
writes is the **verdict**: the recon's verdict and phase are computed by code from the match table.
In the order pipeline (§ 8.2) nothing changes — only `recon-job` computes and no tool returns a match.

✅ `**R-96` · `get_fidelity_snapshot` is bounded on both axes** — rows and columns — and reports *that* a
cell carries a formula and its number format rather than the formula text. It exists so the model
can understand a file's shape, not to become a second cell reader.

✅ **The read budget** (`R-44`) partitions the tool-call budget rather than adding a pool: a task
must not be able to spend its whole allowance orienting. OBSERVE is outside both, by design.

---

---

### 10.1 · Dispatch — orch assigns a scoped task

**Orch output** — `assign_task` tool call:

```jsonc
{
  "gap_id":    "gap-01",          // required · gap_ref, must exist in orch_plan
  "recon_ids": ["recon-001"],     // OPTIONAL, may be [] or omitted.
                                  // Empty means "I know of no recon that serves this gap" —
                                  // the normal state before anything is planned, not an error.
  "dispatch":  "Four documents uploaded; nothing planned yet. Establish the card takings."
                                  // required · the orch's reasoning, not a copy of a record
}
```

Writes a `tasks[]` entry into `orch_state` (`orch-memory.md` A1):

```jsonc
{
  "id":          "task-001",
  "gap_id":      "gap-01",
  "round":       1,
  "entity":      "agent-recon-001",
  "recon_ids":   [ { "ref_type": "recon", "ref_id": "recon-001" } ],   // References, R-43
  "dispatch":    "…",
  "status":      "queued",        // queued | dispatched | returned | failed
  "gate_errors": []
}
```

**Agent-recon input** — OBSERVE assembles this from the task; it is not a copy the orch made:

```jsonc
{
  "task_id":   "task-001",
  "gap_id":    "gap-01",
  "orch_guidance": "…",                       // verbatim from dispatch
  "requested_recons": ["recon-001"],          // resolved from recon_ids
  "case_period": { "start": "2026-02-01", "end": "2026-02-28" },
  "recons": [                                 // one per requested id, resolved NOW
    { "recon_id": "recon-001", "about": "…", "recon_type": "primary-recon",
      "side_a": {...}, "side_b": {...},
      "plan_phase": "confirmed", "attempts": 0,
      "latest_verdict": null, "residuals": [] } ],
  "case_state": {
    "recons_on_case": 3,
    "directory": [                            // EVERY recon, not just the requested ones
      { "id": "recon-002", "about": "…", "phase": "tied", "attempts": 1,
        "latest_verdict": "GENUINE_VARIANCE",
        "residuals": [ { "day": "2026-02-05", "diff": -962.00 } ],   // SIGNED
        "in_this_task": false } ] },
  "planning": {                               // present when the case needs checks composed
    "measures_assigned": 2298, "transactions": 4203,
    "roles": { "SS": "…xlsx", "SPA": "…xlsx", "CIH": "…xlsx", "CCR": "…xlsx" },
    "sheets_by_file": { "…xlsx": ["Sheet1"] },
    "measure_inventory": [
      { "source_file_name": "…xlsx", "measure": "clearing.card.amex",
        "description": "Amex card tender awaiting settlement",       // R-65
        "dim_coverage": { "period_min": "2026-02-01", "period_max": "2026-02-28",
                          "grains": ["day"], "n_instances": 28 },
        "coverage_pct": 67 } ] },             // R-65
  "approval": { "state": "none",              // none | awaiting | approved | amended
                "question_id": null, "their_answer": null, "scope": null },
  "append_notes": [ ... ]                     // MANDATORY, always present, [] when empty
}
```

✅ `**R-43` — the task carries ids, not copies.** A re-dispatched task reads whatever the row says
now, so there is one home for a definition and no stale duplicate.

✅ `**R-65` — three fields OBSERVE must carry that it currently does not**: the measure
`description` (without it the *"awaiting settlement"* signal that predicts a lag never arrives),
per-file `coverage_pct` (an author told a file is 19% described plans differently from one shown a
confident list), and `case_period` (nothing else bounds a selector).

---

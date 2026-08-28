# more-app-features — recon retraction ("delete")

Status: plan, not built. Scope is the delete button and nothing else. Run-level
version control (`recon_run`, supersede, run diff, per-run report) is deliberately
NOT in this plan — see "Deferred" at the bottom for what was cut and why the cut
is safe.

## What the user asked for

A delete control on each recon card, so a case can be iterated on rather than
accumulating dead recons forever.

## Why the obvious implementation is wrong

"Delete the row" fails on contact with the schema, for two reasons that are not
style preferences.

**It cannot run.** `recon_plan.recon_id` is a foreign key into
`recon_data(case_id, id)` with **no** `on delete` clause
(`001_init.sql:1190`). Every recon in the current flow is created from a plan
row that points at it, so `delete from recon_data` raises an FK violation every
time. There is no path where the simple version works.

**It destroys the wrong thing.** `recon_data_results` cascades
(`001_init.sql:1093`). That table is the append-only measurement log — the
thing `attempt` exists to preserve across re-dispatch, and the thing
`orch_findings_log` and `audit_trail` are built on. A delete that silently
removes measurements removes the evidence, which is the opposite of what an
audit product may do.

**And it leaves ten dangling references.** A recon id is carried, with no
foreign key, in:

| holder | column |
|---|---|
| `questions` | `blocks`, `proposal`, `answer` |
| `append_note_accrued` | `appended_to` |
| `case_state_working_notes` | `note_content` |
| `orch_state` | `tasks`, `fetched`, `goal` |
| `orch_state_accrued` | `manifest`, `gaps_snapshot` |
| `orch_activity` | `feed` |
| `recon_agent_submitTo_orch` | `produced` |
| `orch_submitTo_user` | `"references"` |
| `llm_calls` | prompt/response bodies |
| `turns` | chat text |

Hard-deleting makes `assembler_closure_violations` (`001_init.sql:1489`) start
firing on replies that already shipped, and makes the `recon` ref resolver
(`refs.py` `RESOLVERS`) 404 on a reference the assembler previously closed.

The schema already made this call once, on sessions:
`001_init.sql:1246` — *"'deleted' is a phase; we never hard-delete."*

## The design: retraction, not deletion

A recon is **retracted**, as an appended event. The `recon_data` row, its
results, and every reference to it stay exactly where they are. The directory
stops showing it. Reads still resolve it, so closure holds and the audit trail
stays intact. Un-retracting is one more appended row.

This is the same shape as `recon_data_results`: a log, one row per event,
never a mutable status column and never a jsonb array (`database.md`'s
read-modify-write objection applies here identically).

### Schema

New migration `backend/store/migrations/adhoc/2026-08-XX_recon_lifecycle.sql`,
and the same DDL folded into `organization/001_init.sql` beneath
`recon_data_results` so a fresh provision matches a migrated one.

```sql
create type recon_lifecycle_event as enum ('retracted', 'reinstated');

create table recon_lifecycle (
  case_id    text                  not null,
  recon_id   recon_ref             not null,
  seq        integer               not null,
  created_at timestamptz           not null,
  event      recon_lifecycle_event not null,
  reason     text,
  by_entity  entity_ref            not null,
  by_user_id user_ref              references users(user_id),
  session_id session_ref,
  primary key (case_id, recon_id, seq),
  foreign key (case_id, recon_id) references recon_data(case_id, id) on delete cascade,
  constraint recon_lifecycle_seq check (seq >= 1),
  constraint recon_lifecycle_by_entity_actor
    check ((by_entity = 'human') = (by_user_id is not null))
);
```

`seq` is the cursor, exactly as `attempt` is on `recon_data_results`. Current
state is `last(event) == 'retracted'`. `on delete cascade` here is correct and
unlike the results table it destroys nothing of value: if the parent recon is
ever genuinely removed (case deletion), its lifecycle log goes with it.

Deliberately NOT done:
- No `retracted` boolean on `recon_data` — two sources for one fact.
- No new `recon_phase` value. `recon_plan.phase` describes the *accounting*
  state of a planned tie ('waived', 'open_exception'); retraction is a
  *bookkeeping* act on the recon record. Overloading the enum would make
  "waived" and "deleted by the user" indistinguishable in `case_overview`.
- No new `ref_type`. A retracted recon is still `recon:recon-021`.

### Layout registration

`store/layout.py`, beside the `recon_data_results` spec:

```python
_spec("recon_lifecycle", 2, "log", "b2-derived/recon_data/{id}/lifecycle.jsonl", None,
      ("human", "system"),
      table="recon_lifecycle", id_column="recon_id", seq_column="seq", scope=CASE),
```

`writable_by` is `human` first — this is a user action. `system` is there for
the eventual case-cleanup path, not for an agent to retract on its own; agents
must not be able to make their own work disappear.

### Read model

Two changes, and they must land together or the JSON and Postgres stores drift.

1. **`recon_data_report` view** (`001_init.sql:1104`) gains a
   `latest_lifecycle` lateral and exposes `'retracted', <bool>` on each row.
   The view keeps emitting retracted rows; it does not filter. Filtering is a
   caller's decision, and `get_recon` must still return a retracted recon or
   the ref resolver breaks.
2. **`build_recon_report`** (`store/recon_report.py`) computes the identical
   field from `store.read("recon_lifecycle", ...)`. That module exists
   precisely so these two definitions cannot diverge; its existing docstring
   is the standing instruction.

`read_model.get_workspace` (`read_model.py:641`) then takes an optional
`include_retracted: bool = False` and filters the `recons` array — and only
that array. `get_recon` never filters.

`recon_plan` rows whose `recon_id` points at a retracted recon are shown with
the recon's retracted state, not hidden: the plan line item is still a real
planned tie, it just has no live recon behind it any more.

### API

`routers/workspace.py`, following the `DELETE /cases/{case_id}/files/{file_id}`
precedent (`files.py:71`) in shape but **not** in its admin gate:

```
DELETE /cases/{case_id}/recons/{recon_id}     -> 204   (retract)
POST   /cases/{case_id}/recons/{recon_id}/reinstate -> 204
GET    /cases/{case_id}/workspace?include_retracted=true
```

- `DELETE` takes an optional `{"reason": "..."}` body.
- Not admin-gated. File deletion is irreversible and loses uploaded bytes;
  retraction loses nothing and any member can undo it. Gating it would make the
  iteration loop the feature exists to enable require an admin.
- 404 if the recon does not exist. **204 if it is already retracted** —
  idempotent, so a double-click is not an error.
- The write goes through `t.store.append("recon_lifecycle", ...)`, with
  `by_entity="human"` and `by_user_id` from the resolved session. It does not
  go through the read model.

Concurrency: `seq` is allocated as `max(seq)+1` inside the append. Two
simultaneous retractions collide on the primary key; the loser retries and
finds the state already retracted, which is the idempotent 204 above.

### Frontend

`frontend/components/workspace/recon-card.tsx` is currently a single
`ParamLink` wrapping the whole card, so a button cannot be nested inside it —
that is the one structural change needed. Restructure to a positioned
container: the link fills the card, the delete control sits above it with
`stopPropagation`.

- Trash icon, `opacity-0 group-hover:opacity-100`, top-right beside the verdict
  badge.
- Confirm step, since the recon carries measurements. Wording matters and
  should say what actually happens: *"Retract recon-021? Its measurements and
  history are kept and it can be restored."* Not "permanently delete" — that
  would be false.
- Retracted cards are not removed from the DOM on success; they render dimmed
  with a "retracted" badge and an **Undo** for the rest of the session, then
  disappear on the next load. A row vanishing instantly is the one interaction
  that makes people distrust a delete.
- A "Show retracted (N)" toggle in the workspace pane header, wired to
  `include_retracted`.
- `frontend/lib/api/workspace.ts` gets `retractRecon` / `reinstateRecon`;
  `ReconRow` in `lib/types.ts` gains `retracted: boolean`.

### Agent-visible behaviour

This is the part that is easy to miss and is the actual point of the feature.

- **`agent-recon`'s planning branch** currently takes the planning path only
  when the case has no recons. Change that predicate to "no *non-retracted*
  recons". Without this, retraction changes what the user sees and nothing
  about what the system does — the case stays permanently un-plannable, which
  is precisely the state case-003 is in today.
- **Dispatch** must refuse a retracted recon with a clear error rather than
  measuring it. A retracted recon that is still dispatchable is a ghost.
- **Orchestrator gap detection** treats a retracted recon as absent, so the gap
  it was covering reopens and can be re-planned. That is the iteration loop.
- **Read tools / ref resolution** are unchanged: a retracted recon still
  resolves in full, and a reply that referenced it still closes.

### Tests

- Migration applies clean, and `001_init.sql` provision == migrated schema.
- Retract → `recon_data_report` marks it, `get_workspace` hides it,
  `get_recon` still returns it.
- `build_recon_report` and the SQL view agree on `retracted` for the same
  fixture — extend the existing parity test rather than writing a new one.
- Retract → reinstate → retract leaves `seq` 1,2,3 and state `retracted`.
- Double retract is 204, not 500.
- `assembler_closure_violations` stays empty after retracting a recon that a
  shipped reply references. This is the regression the whole design exists to
  prevent; without it the design is untested.
- Dispatch against a retracted recon errors.
- agent-recon plans on a case whose only recons are all retracted.

### Order of work

1. Migration + `001_init.sql` + `layout.py` spec.
2. Store append path, both stores.
3. View + `build_recon_report` parity.
4. `get_workspace` filter, `DELETE` / reinstate routes.
5. Agent-visible predicates (planning branch, dispatch guard, gap detection).
6. Frontend card restructure, toggle, undo.

Steps 1–4 are inert on their own — nothing behaves differently until 5. Step 5
is where case-003 becomes re-plannable.

## Deferred

Not in this plan, by decision:

- **`recon_run` / plan versioning.** Retraction covers "remove this one check".
  It does not cover "throw the whole plan away and start over as version 2 with
  version 1 still readable and diffable". If a user retracts every recon to
  start fresh, they get a working outcome but no record that run 1 was a
  coherent attempt.
- **Standardized run report** and run-vs-run diff.

Retraction is forward-compatible with both: `recon_lifecycle` is per-recon and
a future `run_id` on `recon_data` sits beside it without conflict. Nothing here
needs undoing to add versioning later.

## Immediate consequence for case-003

The 22 recon rows there (recon-001/004/007/011 are the same SS↔SPA card check,
produced by the `propose_recon` read-modify-write bug since fixed) can be
retracted rather than deleted once this ships — which unblocks the clean
full-turn demo without removing anything.

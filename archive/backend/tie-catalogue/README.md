# The tie catalogue (removed)

Two files that both claimed to be "the tie catalogue" and had swapped roles.
Neither is imported by anything any more.

## `recon_runtime_tie_catalog.py`

Was `recon_runtime.TIE_CATALOG` / `CROSS_TIE_CATALOG`: seven hand-mapped ties
for one case (`chua-a-2026-02`), with real cell coordinates — `Selector(["AL",
"Z"], rows 9–36, date column B`) and so on. Compiled into the application, so it
was simultaneously the plan and the only executable description of it: no case
could reconcile anything the constant did not already name, and every case got
the same seven. It drove the live dispatcher, the legacy migration and the
seeder.

Replaced by `recon_data.spec` — the executable spec rides on each recon's own
row, so a recon created by anything is executable. The demo case's seven specs
were extracted verbatim into `tests/fixtures/recon_specs/chua-a-2026-02.json`
and are seeded from there by `pipeline/recon_specs.py`; the row shape is read
back through `backend/contracts/recon_spec.py`.

## `contracts-tie_catalogue/1.0.json`

Six abstract tie *types* — `completeness`, `cash_custody`, `balance_roll`,
`banking`, `settlement`, `aggregation` — defined over measure prefixes, plus
four tolerance policies. This was the vocabulary, and it was inert: snapshotted
into `case_metadata.tie_types` and read by nothing but the orch's own
`get_case_metadata`, which described it as an archival snapshot.

Removed rather than wired up, deliberately. Reconciliation is not a finite list
of named tie types to enumerate — a catalogue of them can only ever grow and
still be incomplete. The intent is to replace it with a *principle* the agent
reasons from (records must match the real world: tender, sales, expenses and
their receipts all require reconciliation), not a longer list.

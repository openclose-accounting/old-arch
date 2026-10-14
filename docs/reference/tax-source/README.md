# Source design notes from `tax`

These files preserve the operator-designated product and architecture notes from
the sibling `tax` repository. They are copied verbatim; they are not verified
descriptions of the current `tax-agentic-overhaul` implementation.

| File | Source status | Use |
| --- | --- | --- |
| [`PRD.md`](notes/PRD.md) | Labels itself a starter draft dated 2026-09-18. | Product intent and invariants to review against the current product. |
| [`recon-crux.md`](notes/recon-crux.md) | Working reconciliation notes, including open questions and proposed behavior. | Design context; not proof that a solver behavior is implemented. |
| [`add-orch/reAct.md`](notes/add-orch/reAct.md) | Agent/orchestration design note with references to an archived matcher document. | Historical architecture rationale; check code before relying on a flow or component name. |
| [`archive/batcherMatcherOrder.md`](notes/archive/batcherMatcherOrder.md) | Explicitly archived source document, retained because `reAct.md` links to it. | Cross-reference only; not a current implementation contract. |

For current application behavior, the code and
[`docs/backend/overview.md`](../../backend/overview.md) take precedence. These
source notes still need a separate claim-by-claim review before they can be
promoted as current specifications.

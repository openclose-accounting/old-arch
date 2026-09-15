import { DetailSheet } from "@/components/shell/detail-sheet";
import { ParamLink } from "@/components/workspace/param-link";
import { VerdictBadge } from "@/components/workspace/recon-card";
import { UnmatchedTransactions } from "@/components/workspace/unmatched-transactions";
import type {
  AuditRow,
  RelationshipDetail,
  TransactionDetail,
} from "@/lib/types";
import { hrefOpeningAudit, type QueryParams } from "@/lib/url";

// The three overlays. Each resolves ONE Reference into the record behind it —
// `assembler.md`'s rule applied to the UI: a chip carries {ref_type, ref_id} and
// the record is fetched, never read out of the message that pointed at it.

function Row({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="flex justify-between gap-4 border-b border-border py-1.5 text-sm last:border-0">
      <span className="text-muted-foreground">{label}</span>
      <span className="text-right">{value ?? "—"}</span>
    </div>
  );
}

export function ReconSheet({
  recon,
  params,
}: {
  recon: RelationshipDetail;
  params: QueryParams;
}) {
  const latestRun = recon.runs.at(-1) ?? null;
  return (
    <DetailSheet params={params} title={recon.id}>
      <div className="flex items-center gap-2">
        <VerdictBadge verdict={recon.verdict} />
        <span className="text-xs text-muted-foreground">
          {recon.matches.length} match{recon.matches.length === 1 ? "" : "es"} ·{" "}
          {recon.runs.length} run{recon.runs.length === 1 ? "" : "s"}
        </span>
      </div>

      <section>
        <Row label="lhs files" value={recon.lhs.map((f) => f.file_id).join(", ")} />
        <Row label="rhs files" value={recon.rhs.map((f) => f.file_id).join(", ")} />
        <Row label="unmatched lhs/rhs" value={`${recon.unmatched.lhs}/${recon.unmatched.rhs}`} />
      </section>

      {recon.unmatched_items && (recon.unmatched.lhs > 0 || recon.unmatched.rhs > 0) && (
        <section className="flex flex-col gap-1">
          <h4 className="text-sm font-medium">Unmatched</h4>
          <UnmatchedTransactions items={recon.unmatched_items} params={params} />
        </section>
      )}

      {recon.matches.length > 0 && (
        <section className="flex flex-col gap-1">
          <h4 className="text-sm font-medium">Matches</h4>
          {recon.matches.map((m) => (
            <div key={m.id} className="flex justify-between text-xs">
              <span className="text-muted-foreground">
                {m.id} · {m.reason}
                {m.review === "pending" && " · pending review"}
              </span>
              <span className="tabular-nums">{m.arithmetic_done.delta}</span>
            </div>
          ))}
        </section>
      )}

      {/* The gate is written by code, never an LLM — it is the record of what was
          checked, so it is shown verbatim rather than summarised. */}
      {latestRun?.gate && (
        <section className="flex flex-col gap-1">
          <h4 className="text-sm font-medium">
            Gate (run {latestRun.run}) — {latestRun.gate.exit}
          </h4>
          {latestRun.gate.checks.map((c) => (
            <div key={c.check} className="flex justify-between gap-2 text-xs">
              <span className="text-muted-foreground">{c.check}</span>
              <span>{c.result}</span>
            </div>
          ))}
        </section>
      )}

      <ParamLink
        href={hrefOpeningAudit(params, "file-relationship", recon.id)}
        className="text-xs text-muted-foreground hover:text-foreground"
      >
        How do we know this? →
      </ParamLink>
    </DetailSheet>
  );
}

export function TransactionSheet({
  txn,
  params,
}: {
  txn: TransactionDetail;
  params: QueryParams;
}) {
  return (
    <DetailSheet params={params} title={`Transaction ${txn.transaction_id}`}>
      <section>
        <h4 className="mb-1 text-sm font-medium">Provenance</h4>
        <Row label="file" value={txn.file_id} />
        <Row label="sheet" value={txn.sheet} />
        <Row label="row" value={txn.source_row} />
      </section>

      {/* One row of the source table, every column it carried — no fixed set
          of fields to name here, unlike the old one-value-per-record shape,
          since a transaction's columns follow whatever the sheet's own
          header row declared (`rows.py`). */}
      <section className="flex flex-col gap-0.5">
        <h4 className="mb-1 text-sm font-medium">Columns</h4>
        {Object.entries(txn.columns).map(([header, value]) => (
          <Row key={header} label={header} value={value === null ? null : String(value)} />
        ))}
      </section>

      {txn.notes.length > 0 && (
        <section className="flex flex-col gap-2">
          <h4 className="text-sm font-medium">Notes</h4>
          {txn.notes.map((n) => (
            <div key={n.append_note_id} className="rounded-lg bg-muted p-2 text-xs">
              <div className="mb-1 flex justify-between text-muted-foreground">
                <span>{n.type.replace(/_/g, " ")}</span>
                <span>{n.by_entity}</span>
              </div>
              <p className={n.status === "current" ? "" : "line-through opacity-60"}>
                {n.message}
              </p>
            </div>
          ))}
        </section>
      )}

      <ParamLink
        href={hrefOpeningAudit(params, "transaction", txn.transaction_id)}
        className="text-xs text-muted-foreground hover:text-foreground"
      >
        How do we know this? →
      </ParamLink>
    </DetailSheet>
  );
}

export function AuditSheet({
  entries,
  ref_type,
  ref_id,
  params,
}: {
  entries: AuditRow[];
  ref_type: string;
  ref_id: string;
  params: QueryParams;
}) {
  return (
    <DetailSheet params={params} title={`Audit — ${ref_type} ${ref_id}`}>
      {entries.length === 0 ? (
        <p className="text-sm text-muted-foreground">No recorded activity.</p>
      ) : (
        <ol className="flex flex-col gap-2">
          {entries.map((e, i) => (
            <li key={`${e.ref_id}-${i}`} className="flex justify-between gap-3 text-xs">
              <span className="text-muted-foreground tabular-nums">
                {new Date(e.created_at).toLocaleString()}
              </span>
              <span className="flex-1">
                {e.ref_type} {e.ref_id}
              </span>
              {/* by_entity and by_user_id travel together — reading one without
                  the other turns every human action into an anonymous `human`,
                  which is the question an audit trail exists to answer. */}
              <span>{e.by_user_id ? `${e.by_entity} (${e.by_user_id})` : e.by_entity}</span>
            </li>
          ))}
        </ol>
      )}
    </DetailSheet>
  );
}

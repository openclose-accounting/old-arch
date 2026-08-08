#!/usr/bin/env python3
"""Precondition ⓪ audit — chua-a-2026-02's pipeline output vs database.md B2/B3.

For every canonical artifact, report: does a source exist, which fields the
spec requires, and which of those the source cannot supply. Read-only.
"""
from __future__ import annotations
import json, glob, hashlib, os
from pathlib import Path

ROOT = Path("/Users/shannon.chu/Code/tax")
CASE = "chua-a-2026-02"
C = ROOT / "cases" / CASE
P3 = C / "p3" / "session-9"          # richest legacy session
rows = []


def note(artifact, bucket, source, status, missing=""):
    rows.append((artifact, bucket, source, status, missing))


def jload(p):
    try:
        return json.load(open(p))
    except Exception:
        return None


# ---- B2 case_metadata / client_metadata -----------------------------------
man = jload(C / "case.json")
spec_cm = {"case_id", "mode", "registry_version", "measures", "catalogue_version",
           "tolerance_policies", "tie_types"}
have = set(man or {})
note("case_metadata", "B2", "case.json", "PARTIAL",
     ", ".join(sorted(spec_cm - have)))
note("client_metadata", "B2", "case.json:client_id", "DERIVABLE", "")

# ---- B2 file_profiles ------------------------------------------------------
spec_fp = ["file_id", "key", "filename", "content_hash", "uploaded_at", "by_entity",
           "supersedes", "superseded_by", "sheets", "money_columns"]
p1dirs = sorted(glob.glob(str(C / "p1" / "r_*")))
supplied = set()
for d in p1dirs:
    r = jload(Path(d) / "3_result.json")
    if r:
        supplied |= {"filename", "sheets"}
        if r.get("created_at"):
            supplied.add("uploaded_at?")
note("file_profiles/", "B2", f"p1/r_*/ ({len(p1dirs)} files)", "PARTIAL",
     ", ".join(x for x in spec_fp if x not in supplied))

# money_columns: does any p1 artifact name them?
prof = jload(C / "p3" / "case-memory" / "profiles" /
             "chua-a-Sales-Summary-Feb'26.xlsx.json")
note("  └ money_columns", "B2", "p3/case-memory/profiles/*.json",
     "PRESENT" if prof and any("money" in k for k in prof) else "CHECK",
     "" if prof else "no legacy profile")

# ---- B2 case_all_transactions ---------------------------------------------
cat = jload(C / "p2a2" / "5_case_all_transactions.json")
recs = (cat or {}).get("records", [])
spec_tx = ["transaction_id", "dims", "note", "edit_log", "value", "source_cell",
           "number_format", "measure"]
absent = [f for f in spec_tx
          if recs and not any(r.get(f) not in (None, [], {}) for r in recs)]
note("case_all_transactions", "B2", "p2a2/5_case_all_transactions.json",
     f"PRESENT ({len(recs)} rows)", ", ".join(absent) + " (always null)")

# ---- B2 recon_data ---------------------------------------------------------
ties = sorted(glob.glob(str(P3 / "work" / "tie" / "*.json")))
spec_rd = ["id", "recon_type", "about", "side_a", "side_b", "results[].attempt",
           "results[].gate.checks", "results[].by_entity", "results[].session_id"]
t0 = jload(ties[0]) if ties else None
gate_detail = bool(t0 and t0[0].get("2.5_gate", {}).get("checks"))
note("recon_data", "B2", f"work/tie/*.json ({len(ties)}) + TIE_CATALOG", "PARTIAL",
     "recon_type, side_a/side_b (in TIE_CATALOG not the tie file), "
     "results[].gate.checks EMPTY" if not gate_detail else "")

for a in ("recon_data_report", "transaction_group", "append_note_accrued"):
    note(a, "B2", "—", "NO PRODUCER", "everything")

# ---- B3 --------------------------------------------------------------------
plan = jload(P3 / "plan.json")
note("recon_plan", "B3", "p3/session-9/plan.json:approved[-1].entries",
     "PARTIAL", "recon_id, phase(enum differs: 'status'), created_at, by_entity, "
     "rationale, exception")
note("case_state_working_notes", "B3",
     "hypotheses.jsonl + notes.jsonl + findings.jsonl", "PARTIAL",
     "id(wn-*), session_id, pointed_id, note_type, note_content[].residual_gap")
note("questions", "B3", "p3/session-0/snapshot/session.json:pending_questions",
     "PARTIAL", "created_at, by_entity, session_id, kind, asked_at, blocks[], answer{}")

# ---- print -----------------------------------------------------------------
w = [max(len(str(r[i])) for r in rows + [("artifact", "b", "source", "status", "missing")])
     for i in range(5)]
hdr = ("artifact", "bkt", "source on disk", "status", "cannot supply")
print("| " + " | ".join(h.ljust(w[i]) for i, h in enumerate(hdr)) + " |")
print("|" + "|".join("-" * (w[i] + 2) for i in range(5)) + "|")
for r in rows:
    print("| " + " | ".join(str(r[i]).ljust(w[i]) for i in range(5)) + " |")

# ---- content_hash feasibility ---------------------------------------------
print("\ncontent_hash (P-01/P-02) — computable now from input/:")
for f in sorted(glob.glob(str(ROOT / "input" / "chua-a-*.xlsx"))):
    h = hashlib.sha256(open(f, "rb").read()).hexdigest()[:16]
    print(f"  {h}  {os.path.basename(f)}")

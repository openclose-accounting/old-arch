"""findings.py — `findings_log` as a VIEW.

Recomputed at OBSERVE from three append-only sources. **Nobody writes to it**
(M-08 / M-22). This replaces the stored `findings.jsonl`, which could disagree
with `recon_data` — a stored log and the records it summarises are two copies
of one fact, and they drift.

The three sources (`orch-memory.md § M-08`):
  B2 `recon_data.results` · B3 `case_state_working_notes` · B2 `append_note_accrued`

`restates` is a **factual pointer** to an earlier entry for the same ref —
never `superseded`, never a correctness claim (R-31). Two disagreeing readings
are a finding; say so, and let the orch decide.
"""

from __future__ import annotations

SOURCES = ("recon_data.results", "case_state_working_notes", "append_note_accrued")


def build_findings_log(store, case_id: str) -> list[dict]:
    """Build the view. Ordered by `created_at`, then seq assigned at build time.

    The build-time seq is exactly why the convergence cursor cannot be a single
    seq into this log (R-05): rebuild the view and the numbers move. The cursor
    records a position in each underlying source instead.
    """
    entries: list[dict] = []

    for rid in store.list_ids("recon_data_definition", case_id=case_id):
        for r in store.read("recon_data_results", case_id=case_id, id=rid):
            entries.append({
                "source": "recon_data.results",
                "ref": {"ref_type": "recon", "ref_id": rid},
                "created_at": r.get("created_at"),
                "by_entity": r.get("by_entity"),
                "source_seq": r.get("seq"),
                "summary": {
                    "verdict": r.get("verdict"),
                    "matched": r.get("matched"),
                    "residual_days": [x.get("day") for x in r.get("residuals") or []],
                },
            })

    for wid in store.list_ids("case_state_working_notes", case_id=case_id):
        for n in store.read("case_state_working_notes", case_id=case_id, id=wid):
            entries.append({
                "source": "case_state_working_notes",
                "ref": {"ref_type": "working-note", "ref_id": wid},
                "created_at": n.get("created_at"),
                "by_entity": n.get("by_entity"),
                "source_seq": n.get("seq"),
                "summary": {
                    "note_type": n.get("note_type"),
                    "content": (n.get("note_content") or {}).get("hypothesis")
                    if isinstance(n.get("note_content"), dict) else n.get("note_content"),
                    "residual_gap": n.get("residual_gap"),
                },
            })

    for n in store.read("append_note_accrued", case_id=case_id):
        entries.append({
            "source": "append_note_accrued",
            "ref": {"ref_type": "append-note", "ref_id": n.get("append_note_id")},
            "created_at": n.get("created_at"),
            "by_entity": n.get("by_entity"),
            "source_seq": n.get("seq"),
            "summary": {
                "note_type": n.get("note_type"),
                "pointed_at": n.get("pointed_at"),
                "content": n.get("note_content"),
            },
        })

    entries.sort(key=lambda e: (e.get("created_at") or "", e["source"],
                                e.get("source_seq") or 0))

    # `restates` — a factual pointer to an earlier entry for the SAME ref.
    # Neither entry is marked superseded: a later reading does not make an
    # earlier one wrong, and saying so would be a correctness claim the log has
    # no standing to make.
    last_seq_for_ref: dict[tuple, int] = {}
    for i, e in enumerate(entries, start=1):
        e["seq"] = i
        key = (e["ref"]["ref_type"], e["ref"]["ref_id"])
        if key in last_seq_for_ref:
            e["restates"] = last_seq_for_ref[key]
        last_seq_for_ref[key] = i

    return entries


def cursor_position(store, case_id: str) -> dict:
    """The per-source cursor (R-05), NOT a single seq into the view.

    A timestamp cursor is explicitly rejected: clocks skew across processes and
    several results can commit in the same instant.
    """
    pos: dict = {"recon_data.results": {}, "case_state_working_notes": {},
                 "append_note_accrued": 0}
    for rid in store.list_ids("recon_data_definition", case_id=case_id):
        rows = store.read("recon_data_results", case_id=case_id, id=rid)
        if rows:
            pos["recon_data.results"][rid] = max(r.get("seq", 0) for r in rows)
    for wid in store.list_ids("case_state_working_notes", case_id=case_id):
        rows = store.read("case_state_working_notes", case_id=case_id, id=wid)
        if rows:
            pos["case_state_working_notes"][wid] = max(r.get("seq", 0) for r in rows)
    notes = store.read("append_note_accrued", case_id=case_id)
    if notes:
        pos["append_note_accrued"] = max(n.get("seq", 0) for n in notes)
    return pos


def entries_since(store, case_id: str, last_seen: dict) -> list[dict]:
    """The round's news: everything in the view past the per-source cursor.

    `len(entries) == 0` IS the convergence signal that ends the loop. A cursor
    too far forward converges early and reports an incomplete answer as
    complete; too far back and it never converges at all.
    """
    last_seen = last_seen or {}
    recon_seen = last_seen.get("recon_data.results") or {}
    wn_seen = last_seen.get("case_state_working_notes") or {}
    note_seen = last_seen.get("append_note_accrued") or 0

    out = []
    for e in build_findings_log(store, case_id):
        seq = e.get("source_seq") or 0
        rid = e["ref"]["ref_id"]
        if e["source"] == "recon_data.results":
            if seq > recon_seen.get(rid, 0):
                out.append(e)
        elif e["source"] == "case_state_working_notes":
            if seq > wn_seen.get(rid, 0):
                out.append(e)
        else:
            if seq > note_seen:
                out.append(e)
    return out

"""findings.py — `findings_log` as a VIEW.

Recomputed at OBSERVE from three append-only sources. **Nobody writes to it**
(M-08 / M-22). This replaces the stored `findings.jsonl`, which could disagree
with `recon_data` — a stored log and the records it summarises are two copies
of one fact, and they drift.

The three sources (`orch-memory.md § M-08`, T13):
  B2 `file_relationship.runs` · B3 `case_state_working_notes` · B2 `append_note_accrued`

`restates` is a **factual pointer** to an earlier entry for the same ref —
never `superseded`, never a correctness claim (R-31). Two disagreeing readings
are a finding; say so, and let the orch decide.
"""

from __future__ import annotations

from store.recon_repo import repo_for

SOURCES = ("file_relationship.runs", "case_state_working_notes", "append_note_accrued")


def _working_note_summary(n: dict) -> dict:
    """What the orch is shown about one working note: its type, and the LATEST
    entry's content and `residual_gap`.

    `note_content` is an object LIST, appended to as reasoning continues
    (`database.md` B3), and `residual_gap` lives on each entry — the Postgres
    `orch_findings_log` view reads it as `note_content -> -1 -> residual_gap`.
    This used to read a top-level `residual_gap`, which no live note has, so
    every working note reached the orch with `residual_gap: None` — including
    the ones whose whole point is that something is still open.
    """
    content = n.get("note_content")
    latest = content[-1] if isinstance(content, list) and content else (content or {})
    if not isinstance(latest, dict):
        latest = {}
    # One human-readable line per note type; the whole entry stays reachable
    # through `get_working_notes`.
    text = (latest.get("hypothesis") or latest.get("question")
            or latest.get("interpretation") or latest.get("note"))
    return {"note_type": n.get("note_type"), "content": text,
            "residual_gap": latest.get("residual_gap")}


def build_findings_log(store, case_id: str) -> list[dict]:
    """Build the view. Ordered by `created_at`, then seq assigned at build time.

    The build-time seq is exactly why the convergence cursor cannot be a single
    seq into this log (R-05): rebuild the view and the numbers move. The cursor
    records a position in each underlying source instead.
    """
    entries: list[dict] = []
    repo = repo_for(store)

    for rel in repo.list_relationships(case_id):
        for run in rel.get("runs") or []:
            entries.append({
                "source": "file_relationship.runs",
                "ref": {"ref_type": "file-relationship", "ref_id": rel["id"]},
                "created_at": run.get("created_at"),
                "by_entity": run.get("by_entity"),
                # The run NUMBER doubles as this source's per-ref seq — runs are
                # already a strictly increasing, per-relationship sequence
                # (`recon_repo.open_run`), so there is no separate counter to
                # keep in step with it.
                "source_seq": run.get("run"),
                "summary": {"run": run.get("run"),
                           "exit": (run.get("gate") or {}).get("exit"),
                           "batches": run.get("batches")},
            })

    for wid in store.list_ids("case_state_working_notes", case_id=case_id):
        for n in store.read("case_state_working_notes", case_id=case_id, id=wid):
            entries.append({
                "source": "case_state_working_notes",
                "ref": {"ref_type": "working-note", "ref_id": wid},
                "created_at": n.get("created_at"),
                "by_entity": n.get("by_entity"),
                "source_seq": n.get("seq"),
                "summary": _working_note_summary(n),
            })

    for n in store.read("append_note_accrued", case_id=case_id):
        entries.append({
            "source": "append_note_accrued",
            "ref": {"ref_type": "append-note", "ref_id": n.get("append_note_id")},
            "created_at": n.get("created_at"),
            "by_entity": n.get("by_entity"),
            "source_seq": n.get("seq"),
            # The live `append_note_accrued` shape: `type`, `appended_to` (a list of
            # references) and `message`. The previous keys — `note_type`,
            # `pointed_at`, `note_content` — were the legacy projection's, and not
            # one of them exists on a live row, so every append-note finding the
            # orch saw said a note had landed and nothing about it.
            "summary": {
                "type": n.get("type"),
                "appended_to": n.get("appended_to") or [],
                "message": n.get("message"),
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
    pos: dict = {"file_relationship.runs": {}, "case_state_working_notes": {},
                 "append_note_accrued": 0}
    repo = repo_for(store)
    for rel in repo.list_relationships(case_id):
        runs = rel.get("runs") or []
        if runs:
            pos["file_relationship.runs"][rel["id"]] = max(r["run"] for r in runs)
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
    runs_seen = last_seen.get("file_relationship.runs") or {}
    wn_seen = last_seen.get("case_state_working_notes") or {}
    note_seen = last_seen.get("append_note_accrued") or 0

    out = []
    for e in build_findings_log(store, case_id):
        seq = e.get("source_seq") or 0
        rid = e["ref"]["ref_id"]
        if e["source"] == "file_relationship.runs":
            if seq > runs_seen.get(rid, 0):
                out.append(e)
        elif e["source"] == "case_state_working_notes":
            if seq > wn_seen.get(rid, 0):
                out.append(e)
        else:
            if seq > note_seen:
                out.append(e)
    return out

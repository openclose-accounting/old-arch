"""Archives a case's whole p3-recon session tree (`cases/<id>/p3/`, every
session-<N>/ it contains) out of the way so `orchestrator.py` can write a
fresh `session-0/` from scratch. `p1/` and `p2a2/` (extraction + case-prep —
slow, LLM-backed) are never touched.

For clearing just the *conversation* while keeping ties/plan/case-memory —
i.e. "New chat" — use `POST /cases/{id}/recon/new-session` instead (see
clientapi/recon_session.create_new_session); that clones the latest session
forward and only resets its chat logs. This script is the heavier, rarer
op: wipe the whole analysis and start over.

    python3 backend/harness/agents/reset_session.py chua-a-2026-02
"""
from __future__ import annotations

import datetime as _dt
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def reset_session(case_id: str) -> Path | None:
    case_dir = ROOT / "cases" / case_id
    p3_dir = case_dir / "p3"
    if not p3_dir.is_dir():
        print(f"[reset_session] no p3/ for {case_id!r} — nothing to archive")
        return None
    ts = _dt.datetime.now().strftime("%Y%m%dT%H%M%S")
    archived = case_dir / f"p3-{ts}"
    shutil.move(str(p3_dir), str(archived))
    print(f"[reset_session] archived {p3_dir.relative_to(ROOT)} -> {archived.relative_to(ROOT)}")
    print("[reset_session] p1/ and p2a2/ untouched. Start a fresh session with:")
    print("  python3 backend/harness/agents/orchestrator.py")
    return archived


if __name__ == "__main__":
    case_id = sys.argv[1] if len(sys.argv) > 1 else "chua-a-2026-02"
    reset_session(case_id)

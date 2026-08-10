"""`python -m client_audit cases/<case_id>` — regenerate the findings feed
(client/audit/{findings,p3_findings,p4_findings,summary}.json) with no server
running, right after `make run` (audit-ui-shared.md §Findings Feed).

Thin shim: the real logic lives in backend/services/client-api/clientapi/findings.py;
this file only exists so the documented root-level invocation works, same
sys.path convention as run.py.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "backend" / "services" / "client-api"))

from clientapi.findings import main

if __name__ == "__main__":
    main()

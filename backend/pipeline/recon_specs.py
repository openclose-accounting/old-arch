"""recon_specs.py — where a case's recon specs come from, until a planner
mints them.

`recon_runtime.TIE_CATALOG` used to answer this question by being a module
constant: seven hand-mapped ties compiled into the application, applied to
every case. That is gone. A case's recons are now the case's own data, and the
spec that makes each one executable rides on its `recon_data` row.

What has NOT been built yet is the thing that should author those specs — a
planner that reads the measure inventory and proposes recons over it. Until it
exists, one demo case carries a hand-authored spec pack as INPUT, sitting
beside the workbook bytes it refers to (`tests/fixtures/input/`, which
`seed_dev.py` reads the same way). A case with no pack seeds no recons and says
so; that is the visible, correct shape of "nothing has planned this case yet",
and it is what the old constant hid by making every case look planned.

`RECON_SPEC_PACKS` overrides the directory so a deployment is not bound to a
checkout.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]

PACK_DIR = Path(os.environ.get("RECON_SPEC_PACKS")
                or _REPO / "tests" / "fixtures" / "recon_specs")


def load_specs(case_id: str) -> dict[str, dict]:
    """`{legacy_id: spec}` for this case, or `{}` when it has no pack.

    Empty is a normal state, not an error — see the module docstring.
    """
    path = PACK_DIR / f"{case_id}.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text())["specs"]

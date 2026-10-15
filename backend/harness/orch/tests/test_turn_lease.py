import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from harness.orch.lease import lease_expired  # noqa: E402
from store.json_store import JsonStore  # noqa: E402


def test_claim_turn_is_exclusive_then_recoverable_after_lease(tmp_path):
    store = JsonStore(tmp_path)
    store.append(
        "turns",
        {"turn_id": "turn-001", "type": "user", "text": "reconcile"},
        case_id="case-001",
        by_entity="human",
        session="session-1",
    )

    assert store.claim_turn(
        case_id="case-001", session="session-1", turn_id="turn-001", by_thread="worker-a",
    ) is True
    assert store.claim_turn(
        case_id="case-001", session="session-1", turn_id="turn-001", by_thread="worker-b",
    ) is False
    row = store.read("turns", case_id="case-001", session="session-1")[0]
    assert lease_expired(row["handled_at"], lease_seconds=300) is False
    assert store.claim_turn(
        case_id="case-001", session="session-1", turn_id="turn-001", by_thread="worker-b",
        lease_seconds=0,
    ) is True

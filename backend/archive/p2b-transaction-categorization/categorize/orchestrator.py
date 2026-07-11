"""Orchestrator — dumb dispatcher, no relevance judgment.

One Sub-Agent A per sheet (source_tab) present in position_map. Hands each
Sub-A the entire shape and no output_range slice — see p2b-spec.md §Dispatch
Packet. The Orchestrator does not enumerate transaction ids; the Sub-A Harness
derives its own scope from position_map (see harness.derive_scope).
"""

from __future__ import annotations

from typing import Optional

from .models import DispatchPacket


def dispatch(
    shape: dict,
    board: dict,
    position_map: list[dict],
    client_id: str,
    tax_year: int,
    entity_type: str,
    state: Optional[str],
    *,
    client_notes: Optional[list[dict]] = None,
    user_notes: Optional[list[str]] = None,
    orchestrator_instructions: Optional[list[str]] = None,
    start_n: int = 1,
) -> list[DispatchPacket]:
    client_notes = client_notes or []
    user_notes = user_notes or []
    orchestrator_instructions = orchestrator_instructions or []

    sheets = _sheets_present(position_map)
    background = {
        "client_id": client_id,
        "entity_type": entity_type,
        "tax_year": tax_year,
        "state": state,
        "country": "United States",
    }

    packets = []
    for i, sheet in enumerate(sheets):
        sub_agent_id = f"A-{start_n + i}"
        packets.append(DispatchPacket(
            sub_agent_id=sub_agent_id,
            client_background=background,
            input_range={"shape": shape, "sheet": sheet},
            orchestrator_instructions=list(orchestrator_instructions),
            client_notes=_notes_for_sheet(client_notes, position_map, sheet),
            user_notes=list(user_notes),
        ))
    return packets


def _sheets_present(position_map: list[dict]) -> list[str]:
    """Distinct source_tab values, first-seen order (deterministic A-n assignment)."""
    seen: list[str] = []
    for record in position_map:
        tab = record.get("source_tab")
        if tab and tab not in seen:
            seen.append(tab)
    return seen


def _notes_for_sheet(client_notes: list[dict], position_map: list[dict], sheet: str) -> list[dict]:
    """A note applies to this packet if its applies_to id belongs to this sheet."""
    tab_by_id = {r["transaction_id"]: r.get("source_tab") for r in position_map}
    return [n for n in client_notes if tab_by_id.get(n.get("applies_to")) == sheet]

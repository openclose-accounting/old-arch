"""batch_tools.py — the seven tools one Phase 3 batch call uses
(`reAct.md` § 9.5), with every refusal.

`BatchTools` tracks **`shown`** — every id the model has actually been
handed this batch (the batch rows, every combination member, and whatever
`plusminus-range` has returned since). Every tool that takes an id refuses
one outside it: an agent-recon match can only ever cite evidence it was
actually shown, never a row it invented an id for.

**Grouped (`grp-`) rows, a bounded scope decision.** `plusminus-range`
refuses on a `grp-` id outright — its "other side" pool would have to be
re-derived through `rules.py`'s grouping logic at call time, and
`recon-crux.md`'s own three domains never send a `sum-grouped-by` case
through Phase 3 (stock balances resolves in Phase 2; the other two never
group at all). `make-match` still accepts a `grp-` id in `lhs`/`rhs` when
one reaches a batch some other way — `batch_rows` gives it a pre-resolved
`amount`/`date`/`members`, no `case_all_transactions` lookup needed.

**`batch_rows` contract** — what T9's batch construction is expected to
hand this class, one dict per row: `{"id", "side", "strike"}` always;
`"members"` (defaults `[id]`), `"amount"` (a JSON number), `"date"` (an ISO
string or a `"YYYY-MM"` month) optionally, present whenever the row is a
`grp-` fold (a real row's own values are read straight from
`case_all_transactions` instead, so it need not repeat them here).
"""

from __future__ import annotations

import datetime as _dt
import re as _re
from decimal import Decimal

from store.port import NotFound

from . import params as params_mod
from .rules import _date_or_month, _to_decimal
from .space import space

_INSTANCE_SUFFIX = _re.compile(r"-\d{3}$")


def _bare_entity(name: str) -> str:
    """`"agent-recon-001"` -> `"agent-recon"` — the bucket guard on a
    `store.write()`/`store.append()` path (`layout.py`'s `writable_by`)
    checks membership in the literal `entity_kind` set, not the
    `entity_ref` regex that allows an instance suffix; the existing
    convention throughout `recon_adapter.py` is to write with the bare
    kind. `repo.make_match`/`flag_ambiguous`/etc. bypass that guard
    entirely (T2), which is where the instance name is actually recorded,
    per recon-crux: "every match it writes carries the by_entity of its
    instance, e.g. agent-recon-001"."""
    return _INSTANCE_SUFFIX.sub("", name)


def _repeated(ids: list) -> list[str]:
    seen, out = set(), []
    for i in ids:
        if i in seen and i not in out:
            out.append(i)
        seen.add(i)
    return out


_REASONS = frozenset({"exact", "rounding", "merge-split", "fee", "identical"})
_EVIDENCE_FIELDS = frozenset({"amount", "date", "name", "show-only"})
_CONFIDENCE = frozenset({"high", "medium", "low"})


class BatchTools:
    def __init__(self, store, repo, case_id: str, rel: dict, run: int,
                batch_rows: list[dict], combos: list[dict], params: dict,
                by_entity: str, undone_this_run: set, *, session: str | None = None):
        self.store = store
        self.repo = repo
        self.case_id = case_id
        self.rel = rel
        self.rel_id = rel["id"]
        self.run = run
        self.params = params
        self.by_entity = by_entity
        self.undone_this_run = undone_this_run
        self.session = session

        self._batch_by_id = {r["id"]: r for r in batch_rows}
        self.combos = combos
        self.shown: set[str] = set(self._batch_by_id)
        for c in combos:
            self.shown.update(c.get("lhs") or [])
            self.shown.update(c.get("rhs") or [])

        try:
            self._txn_by_id = {t["transaction_id"]: t
                               for t in store.read("case_all_transactions",
                                                   case_id=case_id).get("records") or []}
        except NotFound:
            self._txn_by_id = {}

    # ------------------------------------------------------------- helpers --

    def _members_of(self, id_: str) -> list[str]:
        row = self._batch_by_id.get(id_)
        if row is not None:
            return list(row.get("members") or [id_])
        return [id_]

    def _row_amount_date(self, id_: str) -> tuple:
        """`(Decimal amount, raw date value)` — from the batch row's own
        pre-resolved fields when it carries them (always true for a `grp-`
        row), else resolved fresh from `case_all_transactions`."""
        row = self._batch_by_id.get(id_)
        if row is not None and ("amount" in row or "date" in row):
            return _to_decimal(row.get("amount")), row.get("date")
        txn = self._txn_by_id.get(id_)
        if txn is None:
            return None, None
        date_field = self._date_field()
        raw_date = params_mod.resolve(txn, date_field, self.params) if date_field else None
        return params_mod.amount(txn, self.params), raw_date

    def _date_field(self) -> str | None:
        for field, spec in (self.params.get("match-within-delta") or {}).items():
            if spec.get("delta-type") == "days":
                return field
        return None

    def _resolve_field(self, id_: str, field: str):
        if field == "amount":
            amt, _ = self._row_amount_date(id_)
            return amt
        if field == "date":
            _, d = self._row_amount_date(id_)
            return _date_or_month(d)
        txn = self._txn_by_id.get(id_)
        if txn is None:
            return None
        if field == "name":
            return params_mod.name(txn, self.params)
        if field == "show-only":
            return tuple(params_mod.resolve(txn, f, self.params)
                        for f in self.params.get("show-only") or [])
        return None

    def _field_values(self, ids: list, field: str) -> set:
        out = set()
        for id_ in ids:
            v = self._resolve_field(id_, field)
            if v is not None:
                out.add(v)
        return out

    def _other_side_unmatched(self, side: str) -> list[dict]:
        out = []
        for u in self.repo.unmatched(self.case_id, self.rel_id):
            if u["side"] != side:
                continue
            txn = self._txn_by_id.get(u["transaction_id"])
            if txn is not None:
                out.append(txn)
        return out

    # --------------------------------------------------------------- reads --

    def plusminus_range(self, *, rows: list) -> dict:
        unknown = [r for r in rows if r not in self._batch_by_id]
        if unknown:
            return {"refused": f"not in this batch: {', '.join(unknown)}"}

        live = self.repo.live_matches(self.case_id, self.rel_id)
        out: dict = {}
        for rid in rows:
            brow = self._batch_by_id[rid]
            if rid.startswith("grp-"):
                out[rid] = {"refused": f"{rid} is a grouped row — space is not computed "
                            f"for it (not designed; see batch_tools.py)"}
                continue
            txn = self._txn_by_id.get(rid)
            if txn is None:
                out[rid] = {"refused": f"{rid} is not a real transaction"}
                continue
            other_side = "rhs" if brow["side"] == "lhs" else "lhs"
            result = space(txn, brow["strike"], self._other_side_unmatched(other_side),
                          self.params, live)
            out[rid] = result
            if isinstance(result, list):
                for entry in result:
                    self.shown.add(entry["transaction_id"])
        return out

    def get_row(self, *, id: str) -> dict:
        if id not in self.shown:
            return {"refused": f"{id!r} was not shown to you this batch"}
        if id.startswith("grp-"):
            return {"refused": f"{id} is a grouped row — ask about its members instead"}
        txn = self._txn_by_id.get(id)
        if txn is None:
            return {"refused": f"no such transaction: {id!r}"}
        return {"transaction_id": txn["transaction_id"], "file_id": txn["file_id"],
               "sheet": txn["sheet"], "source_row": txn["source_row"],
               "columns": txn["columns"]}

    def lookup_name(self, *, name: str) -> dict:
        # TEMPORARY(value-recon): name matching — alias table not built yet.
        return {"resolved": None, "note": "alias table not built yet"}

    def test_sum(self, *, ids: list, target=None, target_ref: str | None = None) -> dict:
        not_shown = [i for i in ids if i not in self.shown]
        if not_shown:
            return {"refused": f"not shown to you this batch: {', '.join(not_shown)}"}
        real_ids = [tid for i in ids for tid in self._members_of(i)]
        repeated = _repeated(real_ids)
        if repeated:
            return {"refused": f"listed more than once: {', '.join(repeated)} — a set "
                               f"counts each row once"}
        total = Decimal(0)
        for tid in real_ids:
            amt, _ = self._row_amount_date(tid)
            total += amt or Decimal(0)
        if target_ref is not None:
            prefix = "target-row:"
            if not target_ref.startswith(prefix):
                return {"refused": "target_ref must be an opaque target-row reference"}
            target_id = target_ref[len(prefix):]
            if target_id not in self.shown:
                return {"refused": "target_ref names a row not shown this batch"}
            target_amount, _ = self._row_amount_date(target_id)
            if target_amount is None:
                return {"refused": "target_ref row has no authoritative amount"}
            target_dec = target_amount
        else:
            # Direct callers and replay fixtures may still pass a numeric target.
            # The model-facing tool schema exposes only target_ref.
            target_dec = _to_decimal(target) or Decimal(0)
        delta = total - target_dec
        sac = self.params["sum-and-compare"]
        within = params_mod.within(total, target_dec, sac["delta-type"], sac["delta-range"])
        return {"sum": float(total), "delta": float(delta), "within": within}

    # -------------------------------------------------------------- writes --

    def _within_date_range(self, anchor_raw, other_raw, days_before: int, days_after: int) -> bool:
        anchor = _date_or_month(anchor_raw)
        other = _date_or_month(other_raw)
        if anchor is None or other is None:
            return False
        if isinstance(anchor, str) or isinstance(other, str):
            a = anchor if isinstance(anchor, str) else anchor.strftime("%Y-%m")
            b = other if isinstance(other, str) else other.strftime("%Y-%m")
            return a == b
        return (anchor - _dt.timedelta(days=days_before)) <= other \
            <= (anchor + _dt.timedelta(days=days_after))

    def make_match(self, *, lhs: list, rhs: list, reason: str, evidence: list,
                   confidence: str, runner_up: dict, note: str | None = None) -> dict:
        # 1. closed lists (R-107).
        if reason not in _REASONS:
            return {"refused": f"reason must be one of {sorted(_REASONS)}"}
        if not evidence or any(e not in _EVIDENCE_FIELDS for e in evidence):
            return {"refused": f"evidence must be a non-empty list from {sorted(_EVIDENCE_FIELDS)}"}
        if confidence not in _CONFIDENCE:
            return {"refused": f"confidence must be one of {sorted(_CONFIDENCE)}"}
        if (not isinstance(runner_up, dict) or not runner_up.get("ids")
                or not runner_up.get("why")):
            return {"refused": "runner-up needs ids (1+) and why"}

        # 2. every id shown.
        given = list(lhs) + list(rhs) + list(runner_up["ids"])
        not_shown = [i for i in given if i not in self.shown]
        if not_shown:
            return {"refused": f"not shown to you this batch: {', '.join(not_shown)}"}

        lhs_real = [tid for i in lhs for tid in self._members_of(i)]
        rhs_real = [tid for i in rhs for tid in self._members_of(i)]

        # 2a. each row once. A repeated id used to be summed twice — 50.00
        # recorded as 100.00, with the row listed twice as a member — and only
        # the end-of-run totals check noticed, invalidating the whole run
        # (`PRD.md` `BAT-3`, `V-06`). The runner-up must also be a DIFFERENT
        # candidate, not one of the chosen rows.
        repeated = _repeated(lhs_real + rhs_real)
        if repeated:
            return {"refused": f"listed more than once: {', '.join(repeated)} — each row "
                               f"can be in a match once"}
        runner_real = [tid for i in runner_up["ids"] for tid in self._members_of(i)]
        overlap = sorted(set(runner_real) & set(lhs_real + rhs_real))
        if overlap:
            return {"refused": f"runner-up names rows that are in the match itself: "
                               f"{', '.join(overlap)}"}
        if not lhs_real or not rhs_real:
            return {"refused": "a match needs at least one row on each side"}

        # 2b. at least one row from THIS batch. Every other id reached the model
        # through a batch row (as a combination member or in its space), and
        # the date check below is measured from a batch row's strike — a match
        # built only from those other ids had no anchor, so that check silently
        # passed: two rows 145 days apart matched at strike 1 (`PRD.md`
        # `BAT-2`, `V-07`).
        if not any(i in self._batch_by_id for i in list(lhs) + list(rhs)):
            return {"refused": "a match must include at least one row from this batch — "
                               "the others are here only as that row's candidates"}

        # 3. no id already in a live match.
        live = self.repo.live_matches(self.case_id, self.rel_id)
        live_of = {mem["transaction_id"]: m["id"] for m in live for mem in m.get("members") or []}
        for tid in lhs_real + rhs_real:
            if tid in live_of:
                return {"refused": f"{tid} is in live match {live_of[tid]}; undo it first"}

        # 4. every date within the current +- range of the batch row(s) in it.
        for anchor_id in lhs + rhs:
            anchor = self._batch_by_id.get(anchor_id)
            if anchor is None or anchor.get("strike") is None:
                continue
            _nearest, days_before, days_after = params_mod.space_bounds(
                self.params, anchor["strike"])
            anchor_amt, anchor_date = self._row_amount_date(anchor_id)
            for other_id in lhs + rhs:
                if other_id == anchor_id:
                    continue
                _, other_date = self._row_amount_date(other_id)
                if not self._within_date_range(anchor_date, other_date, days_before, days_after):
                    return {"refused": f"{other_id}'s date is outside {anchor_id}'s "
                                       f"current range"}

        # 5. totals.
        lhs_total = Decimal(0)
        for tid in lhs_real:
            amt, _ = self._row_amount_date(tid)
            lhs_total += amt or Decimal(0)
        rhs_total = Decimal(0)
        for tid in rhs_real:
            amt, _ = self._row_amount_date(tid)
            rhs_total += amt or Decimal(0)
        delta = lhs_total - rhs_total
        sac = self.params["sum-and-compare"]
        if not params_mod.within(lhs_total, rhs_total, sac["delta-type"], sac["delta-range"]):
            return {"refused": "totals differ by more than delta-range; code-only validation failed"}
        if reason == "exact" and delta != 0:
            return {"refused": "reason 'exact' requires a difference of 0"}

        # 6. evidence must separate the choice from the runner-up.
        for field in evidence:
            chosen = self._field_values(lhs_real + rhs_real, field)
            against = self._field_values(runner_real, field)
            if not chosen:
                # Nothing to separate WITH — a claim no check could ever fail
                # (`PRD.md` `BAT-4`).
                return {"refused": f"evidence names {field!r}, but the chosen rows have "
                                   f"no value for it"}
            if against and (chosen & against):
                return {"refused": f"evidence names {field!r}, which is the same on the "
                                   f"chosen rows and the runner-up"}

        # 7. not rejected, not undone this run.
        key = (tuple(sorted(lhs_real)), tuple(sorted(rhs_real)))
        if key in self.undone_this_run:
            return {"refused": "this pair was undone earlier this run — cannot be remade"}
        for rp in self.repo.rejected_pairs(self.case_id, self.rel_id):
            if (tuple(sorted(rp["lhs"])), tuple(sorted(rp["rhs"]))) == key:
                return {"refused": "this pair was rejected by a user"}

        arithmetic_done = {"lhs_total": float(lhs_total), "rhs_total": float(rhs_total),
                          "delta": float(delta)}
        match_id = self.repo.make_match(self.case_id, {
            "file_relationship_id": self.rel_id,
            "reason": reason,
            "arithmetic_done": arithmetic_done,
            "evidence": evidence,
            "confidence": confidence,
            "runner_up": {"ids": runner_up["ids"], "why": runner_up["why"]},
            "review": "pending",
            "run": self.run,
            "by_entity": self.by_entity,
            "members": (
                [{"transaction_id": tid, "side": "lhs"} for tid in lhs_real]
                + [{"transaction_id": tid, "side": "rhs"} for tid in rhs_real]
            ),
        })
        return {"id": match_id, "arithmetic-done": arithmetic_done}

    def undo_match(self, *, match_id: str, reason: str) -> dict:
        live = self.repo.live_matches(self.case_id, self.rel_id)
        match = next((m for m in live if m["id"] == match_id), None)
        if match is None:
            return {"refused": f"{match_id} is not a live match"}
        if match["by_entity"] == "human":
            return {"refused": f"{match_id} was made by a human — agent-recon cannot undo it"}
        if match.get("review") == "accepted":
            return {"refused": f"{match_id} was already accepted by a user — cannot be undone"}

        self.repo.undo_match(self.case_id, match_id)
        lhs = tuple(sorted(m["transaction_id"] for m in match["members"] if m["side"] == "lhs"))
        rhs = tuple(sorted(m["transaction_id"] for m in match["members"] if m["side"] == "rhs"))
        self.undone_this_run.add((lhs, rhs))
        return {"id": match_id, "status": "undone"}

    def flag_ambiguous(self, *, ids: list, note: str) -> dict:
        not_shown = [i for i in ids if i not in self.shown]
        if not_shown:
            return {"refused": f"not shown to you this batch: {', '.join(not_shown)}"}
        real_ids = [tid for i in ids for tid in self._members_of(i)]
        wid = self.repo.flag_ambiguous(self.case_id, self.rel_id, real_ids, note, self.by_entity,
                                       session=self.session)
        return {"id": wid}

    def append_note(self, *, appended_to: list, type: str, message: str,
                    empirical_evidence: list | None = None) -> dict:
        existing = self.store.read("append_note_accrued", case_id=self.case_id)
        nums = [int(n["append_note_id"].split("-", 1)[1]) for n in existing
               if str(n.get("append_note_id", "")).startswith("note-")]
        note_id = f"note-{(max(nums) + 1) if nums else 1:03d}"
        self.store.append("append_note_accrued", {
            "append_note_id": note_id,
            "session_id": self.session,
            "appended_to": appended_to,
            "type": type,
            "message": message,
            "empirical_evidence": empirical_evidence or [],
            "status": "current",
        }, case_id=self.case_id, by_entity=_bare_entity(self.by_entity), id=note_id,
           session=self.session)
        return {"id": note_id}

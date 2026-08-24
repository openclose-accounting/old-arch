"""read_model.py — the query port. What the frontend reads, as opposed to what
the agent reads.

Why this is a second port and not more methods on `port.Store`
--------------------------------------------------------------
`Store` is the *agent's* seam: artifact in, artifact out, scoped by case. It is
deliberately incapable of the three things every screen in the client needs:

1. **Cross-case listing.** `case_metadata` is a CASE-scoped singleton with no
   `id_column`, so `list_ids` returns `[]` and `read` demands the `case_id` the
   dashboard is trying to discover. `PgStore._scope` raises rather than run an
   unscoped query — correct for the agent, useless for "list this organization's
   cases".
2. **Filtering.** `questions?status=open` is not expressible: `questions` is a
   record kind, so the only route is `list_ids` then N reads.
3. **Projection.** `case_all_transactions` carries `explode_key`, so `read`
   returns *every* row for the case in one envelope — 4993 of them on
   chua-a-2026-02 — with no way to ask for one file's worth.

Growing `Store` a `where` clause would make the protocol a query language, and a
query language is the thing that stops it being swappable. So the split is by
*consumer*, not by storage: `Store` stays exactly as the harness needs it, and
this port exists for the client.

The honest consequence, stated rather than hidden
-------------------------------------------------
There is no `JsonReadModel`, and there should not be one. Every method here is a
join, a filter or an aggregate over relations; the disk layout can answer none of
them without re-implementing a query planner over JSON files. The frontend is
Postgres-only from here on, and that is the point of step D rather than a
regression.

Tenancy is inherited, never passed. A `PgReadModel` holds a pool that already
points at exactly one organization's database (`routing.py`), so — as in
`database.md` — no method here takes an organization identifier, and no query
here can cross one.
"""

from __future__ import annotations

import json
from typing import Any, Protocol, runtime_checkable

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


@runtime_checkable
class ReadModel(Protocol):
    """Every read the client makes. One method per endpoint, on purpose: a
    method that serves exactly one screen can be tuned for that screen, and a
    changed screen changes one query rather than a shared one."""

    # -- dashboard ----------------------------------------------------------
    def list_cases(self) -> list[dict]: ...
    def get_case(self, case_id: str) -> dict | None: ...

    # -- files --------------------------------------------------------------
    def list_files(self, case_id: str) -> list[dict]: ...
    def file_demo(self, case_id: str, file_id: str) -> dict | None: ...
    def next_file_number(self, case_id: str) -> int: ...

    # -- sessions & chat ----------------------------------------------------
    def list_sessions(self, case_id: str) -> list[dict]: ...
    def get_chat(self, case_id: str, session_id: str) -> dict | None: ...
    def get_streaming(self, case_id: str, session_id: str, since: int = 0) -> dict | None: ...
    def get_progress(self, case_id: str, session_id: str) -> dict | None: ...

    # -- workspace ----------------------------------------------------------
    def get_workspace(self, case_id: str) -> dict: ...
    def get_recon(self, case_id: str, recon_id: str) -> dict | None: ...
    def list_questions(self, case_id: str, status: str | None = None) -> list[dict]: ...
    def list_findings(self, case_id: str, since: int = 0) -> list[dict]: ...
    def list_notes(self, case_id: str, ref_type: str | None = None,
                   ref_id: str | None = None) -> list[dict]: ...

    # -- records ------------------------------------------------------------
    def get_transaction(self, case_id: str, transaction_id: str) -> dict | None: ...
    def list_transactions(self, case_id: str,
                          source_file_name: str | None = None) -> list[dict]: ...
    def audit_trail(self, case_id: str, ref_type: str | None = None,
                    ref_id: str | None = None) -> list[dict]: ...

    # -- settings -----------------------------------------------------------
    def list_members(self) -> list[dict]: ...


class PgReadModel:
    """`ReadModel` over one organization's Postgres database.

    Takes the same pool `PgStore` does — one connection pool per organization, not
    one per port (`routing.md` T-08: each Neon project has its own connection
    ceiling, so a second pool per organization would halve the organizations a
    process can serve).
    """

    def __init__(self, pool: Any) -> None:
        self._pool = pool

    # -- plumbing -----------------------------------------------------------

    def _all(self, sql: str, params: tuple = ()) -> list[dict]:
        with self._pool.connection() as conn:
            return conn.cursor(row_factory=dict_row).execute(sql, params).fetchall()

    def _one(self, sql: str, params: tuple = ()) -> dict | None:
        rows = self._all(sql, params)
        return rows[0] if rows else None

    @staticmethod
    def _ref_filter(ref_type: str | None, ref_id: str | None) -> Jsonb | None:
        """A `{ref_type, ref_id}` containment probe for `j_reference_list` columns.

        Both or neither: a half-specified reference would silently widen to
        "every note of this type", which is a different question than the one
        asked.
        """
        if ref_type is None or ref_id is None:
            return None
        return Jsonb([{"ref_type": ref_type, "ref_id": ref_id}])

    # -- dashboard ----------------------------------------------------------

    def list_cases(self) -> list[dict]:
        """The one query `Store` structurally cannot answer — see module docstring.

        Newest first: the dashboard's first row should be the case you are most
        likely still working on.
        """
        return self._all(
            """
            select cm.case_id,
                   -- The label, distinct from the id. `case_id` is minted and permanent;
                   -- this is what the user typed and can change.
                   cm.name,
                   cm.mode::text            as mode,
                   cm.period_start,
                   cm.period_end,
                   cm.created_at,
                   coalesce(co.overview, '{}'::jsonb) as overview
              from case_metadata cm
              left join case_overview co on co.case_id = cm.case_id
             order by cm.created_at desc, cm.case_id
            """
        )

    def get_case(self, case_id: str) -> dict | None:
        return self._one(
            """
            select cm.case_id,
                   cm.name,
                   cm.mode::text            as mode,
                   cm.entity_type,
                   cm.country,
                   cm.client_notes,
                   cm.period_start,
                   cm.period_end,
                   cm.registry_version,
                   cm.catalogue_version,
                   coalesce(co.overview, '{}'::jsonb) as overview
              from case_metadata cm
              left join case_overview co on co.case_id = cm.case_id
             where cm.case_id = %s
            """,
            (case_id,),
        )

    # -- files --------------------------------------------------------------

    def list_files(self, case_id: str) -> list[dict]:
        """`prepped` is DERIVED, not stored: `file_profiles` has no such column,
        and the fact the UI wants — "has p1 produced a grid for this file yet?" —
        is exactly `p1_3_result_id is not null`. Storing it as a flag would be a
        second copy of that fact, free to drift from the pointer beside it."""
        return self._all(
            """
            select file_id, key, filename, outlet, uploaded_at, superseded_by, sheets,
                   (p1_3_result_id is not null) as prepped
              from file_profiles
             where case_id = %s
             order by file_id
            """,
            (case_id,),
        )

    def file_demo(self, case_id: str, file_id: str) -> dict | None:
        """The read-only spreadsheet grid, from `p1_3_result.payload`.

        NOT from `case_all_transactions`, which `spec2.md`'s contract table named:
        transactions are flat rows with no sheet/table/column structure, so the
        grid cannot be rebuilt from them. `p1_3_result` stores `3_result.json`
        verbatim and is `unique (case_id, file_id)` — it is the grid, already in
        the shape the pane wants.

        `None` means p1 has not run over this file yet, which is a normal state
        during upload rather than an error (hence the client's `OrNull` variant).
        """
        row = self._one(
            "select payload from p1_3_result where case_id = %s and file_id = %s",
            (case_id, file_id),
        )
        if row is None:
            return None
        return _reshape_p1_result(row["payload"], file_id)

    # -- sessions & chat ----------------------------------------------------

    def list_sessions(self, case_id: str) -> list[dict]:
        """`deleted` is a phase, never a missing row — the table never hard-deletes,
        so filtering it out here would hide history the audit trail still cites."""
        return self._all(
            """
            select session_id, title, phase::text as phase, created_at
              from session_metadata
             where case_id = %s
             order by created_at desc
            """,
            (case_id,),
        )

    def get_chat(self, case_id: str, session_id: str) -> dict | None:
        """Turns, the replies they reference, and the compaction marker.

        Replies come back as a MAP keyed by `reply_id` rather than inlined on the
        turn: a `turns` row of type 'assistant' carries a `reply_id` and never the
        prose, and flattening here would make the wire shape disagree with the
        table it came from.
        """
        if self._one(
            "select 1 from session_metadata where case_id = %s and session_id = %s",
            (case_id, session_id),
        ) is None:
            return None

        turns = self._all(
            """
            select t.turn_id, t.created_at, t.type::text as type, t.by_entity,
                   -- `turns` has no `by_user_id` of its own: one conversation, one
                   -- human, so the session holds it and this joins it back on. The
                   -- wire shape is unchanged for the frontend.
                   s.user_id as by_user_id,
                   t.text, t.answers_question, t.reply_id, t.event::text as event
              from turns t
              join session_metadata s
                on s.case_id = t.case_id and s.session_id = t.session_id
             where t.case_id = %s and t.session_id = %s
             order by t.created_at, t.turn_id
            """,
            (case_id, session_id),
        )

        # Only the replies these turns point at. `orch_submitTo_user` is
        # case-scoped, not session-scoped, so an unfiltered read would drag in
        # every other session's replies.
        reply_ids = [t["reply_id"] for t in turns if t["reply_id"]]
        replies: dict[str, dict] = {}
        if reply_ids:
            for r in self._all(
                """
                select reply_id, created_at, answers_turn, reply,
                       "references" as references
                  from orch_submitTo_user
                 where case_id = %s and reply_id = any(%s)
                """,
                (case_id, reply_ids),
            ):
                replies[r["reply_id"]] = r

        compaction = self._one(
            """
            select compaction_id, created_at, covers_turns
              from chat_compaction
             where case_id = %s and session_id = %s
            """,
            (case_id, session_id),
        )

        return {
            "session_id": session_id,
            "turns": turns,
            "replies": replies,
            "compaction": compaction,
            "streaming": self.get_streaming(case_id, session_id),
            "progress": self.get_progress(case_id, session_id),
        }

    def get_streaming(self, case_id: str, session_id: str, since: int = 0) -> dict | None:
        """The open reply's chunks, or `None` when nothing is streaming.

        "Open" means: the newest reply answering a turn in this session, whose
        assistant turn has not been written yet. That last clause is what makes
        `done` knowable — the orchestrator writes the `turns` row of type
        'assistant' at close-out, so its presence IS the completion signal, and
        there is no separate status column to fall out of sync with it.
        """
        latest = self._one(
            """
            select u.reply_id,
                   exists (select 1 from turns t
                            where t.case_id = u.case_id
                              and t.session_id = %s
                              and t.reply_id = u.reply_id) as done
              from orch_submitTo_user u
              join turns q on q.case_id = u.case_id
                          and q.session_id = %s
                          and q.turn_id = u.answers_turn
             where u.case_id = %s
             order by u.created_at desc
             limit 1
            """,
            (session_id, session_id, case_id),
        )
        if latest is None:
            return None

        # A CLOSED reply is not streaming, whatever `since` says. Returning its
        # chunks would be wrong twice over: `get_chat` embeds this call, so every
        # chat load would carry a finished reply's full chunk list; and the client
        # must render the stored fold for a closed reply — that fold is what the
        # critic passed, and re-concatenating chunks would show prose nobody
        # approved. `done` therefore only ever appears as false on a returned
        # envelope; the client learns a reply finished by getting null.
        if latest["done"]:
            return None

        chunks = self._all(
            """
            select seq, text
              from orch_submitTo_user_streamingchunks
             where case_id = %s and reply_id = %s and seq > %s
             order by seq
            """,
            (case_id, latest["reply_id"], since),
        )
        return {"reply_id": latest["reply_id"], "chunks": chunks, "done": False}

    def get_progress(self, case_id: str, session_id: str) -> dict | None:
        """The working thread's gaps, or `None` when nothing is in flight.

        "In flight" is read off `turns.handled_by`: it is set exactly once, by
        `orch.run.trigger`, after `drive()` returns — so a null on the newest
        turn means that turn's thread is still running. `orch_state` itself is
        rewritten every ROUND (`S.save`, long before `handled_by` is set), so
        the most-recently-updated row for this session is the thread actually
        being worked. No `answers_turn` plumbing needed to find it — a session
        works one thread at a time.
        """
        newest = self._one(
            """
            select handled_by
              from turns
             where case_id = %s and session_id = %s and type = 'user'
             order by created_at desc, turn_id desc
             limit 1
            """,
            (case_id, session_id),
        )
        if newest is None or newest["handled_by"] is not None:
            return None

        state = self._one(
            """
            select orch_plan
              from orch_state
             where case_id = %s and session_id = %s
             order by updated_at desc
             limit 1
            """,
            (case_id, session_id),
        )
        if state is None:
            return None

        gaps = [{"id": g["id"], "description": g["description"], "status": g["status"]}
                for g in state["orch_plan"]]
        return {"gaps": gaps}

    # -- workspace ----------------------------------------------------------

    def get_workspace(self, case_id: str) -> dict:
        """`recon_plan` + the `recon_data_report` view in one call — the centre
        pane always renders both, and splitting them is two round trips for one
        screen."""
        plan = self._all(
            """
            select id, recon_id, about, phase::text as phase
              from recon_plan
             where case_id = %s
             order by id
            """,
            (case_id,),
        )
        # The view GROUPs BY case_id, so a case with no recons has no row at all
        # rather than a row holding an empty array.
        report = self._one(
            "select recons from recon_data_report where case_id = %s", (case_id,)
        )
        return {"plan": plan, "recons": (report or {}).get("recons") or []}

    def get_recon(self, case_id: str, recon_id: str) -> dict | None:
        """One recon folded with its LATEST attempt.

        `left join lateral … order by attempt desc limit 1` mirrors what
        `recon_data_report` does, deliberately: the directory row and the detail
        must agree about which attempt is current, and two different definitions
        of "latest" is how they would stop agreeing. LEFT, because a recon with no
        attempt yet is a real state.
        """
        return self._one(
            """
            select rd.id,
                   rd.about,
                   rd.recon_type::text as recon_type,
                   rd.side_a,
                   rd.side_b,
                   (select count(*) from recon_data_results r
                     where r.case_id = rd.case_id and r.recon_id = rd.id) as attempts,
                   latest.verdict::text as latest_verdict,
                   latest.matched,
                   latest.lhs_sum,
                   latest.rhs_sum,
                   coalesce(latest.residuals, '[]'::jsonb) as residuals,
                   latest.net,
                   latest.nets_to_zero,
                   latest.gate,
                   coalesce(
                     (select jsonb_agg(d.value -> 'day')
                        from jsonb_array_elements(coalesce(latest.residuals, '[]'::jsonb)) d),
                     '[]'::jsonb) as residual_days
              from recon_data rd
              left join lateral (
                   select r.verdict, r.matched, r.lhs_sum, r.rhs_sum,
                          r.residuals, r.net, r.nets_to_zero, r.gate
                     from recon_data_results r
                    where r.case_id = rd.case_id and r.recon_id = rd.id
                    order by r.attempt desc
                    limit 1
              ) latest on true
             where rd.case_id = %s and rd.id = %s
            """,
            (case_id, recon_id),
        )

    def list_questions(self, case_id: str, status: str | None = None) -> list[dict]:
        """Open questions block work; answered ones are history. The caller says
        which it wants — the workspace shows open, the audit sheet shows both."""
        sql = """
            select id, question, kind::text as kind, status::text as status,
                   asked_at, blocks, answer, created_at, by_entity
              from questions
             where case_id = %s
        """
        params: list[Any] = [case_id]
        if status is not None:
            sql += " and status = %s::question_status"
            params.append(status)
        sql += " order by created_at, id"
        return self._all(sql, tuple(params))

    def list_findings(self, case_id: str, since: int = 0) -> list[dict]:
        """The `orch_findings_log` view. `restates` is computed there — rebuilding
        it client-side would be a second implementation of "what changed"."""
        return self._all(
            """
            select seq, created_at, by_entity, source, ref_type::text as ref_type,
                   ref_id, headline, restates
              from orch_findings_log
             where case_id = %s and seq > %s
             order by seq
            """,
            (case_id, since),
        )

    def list_notes(self, case_id: str, ref_type: str | None = None,
                   ref_id: str | None = None) -> list[dict]:
        sql = """
            select append_note_id, created_at, by_entity, appended_to,
                   type::text as type, message, status::text as status
              from append_note_accrued
             where case_id = %s
        """
        params: list[Any] = [case_id]
        probe = self._ref_filter(ref_type, ref_id)
        if probe is not None:
            # Containment against the GIN-indexable jsonb column, rather than
            # unnesting and comparing: `@>` can use an index, a lateral cannot.
            sql += " and appended_to @> %s"
            params.append(probe)
        sql += " order by created_at, append_note_id"
        return self._all(sql, tuple(params))

    # -- records ------------------------------------------------------------

    def get_transaction(self, case_id: str, transaction_id: str) -> dict | None:
        """One transaction plus the notes appended to it — the overlay renders
        both, and the note lookup is the reason this is not just a `Store.read`."""
        row = self._one(
            """
            select transaction_id, source_file_name, source_tab, source_cell,
                   dims, dim_flags, value, value_formatted, measure, note, edit_log
              from case_all_transactions
             where case_id = %s and transaction_id = %s
            """,
            (case_id, transaction_id),
        )
        if row is None:
            return None
        row["notes"] = self.list_notes(case_id, "transaction", transaction_id)
        return row

    def list_transactions(self, case_id: str,
                          source_file_name: str | None = None) -> list[dict]:
        """Every transaction, optionally narrowed to one file — the Case Data
        view's transaction list. No `notes` join here: `get_transaction`'s
        per-row note lookup is fine for one record, not for however many
        hundred a file can produce, and a list row that wants its notes opens
        the same overlay `get_transaction` already serves.

        Filtered on `source_file_name`, not `file_id` — `case_all_transactions`
        carries the raw filename (`table2.md`'s divergence #18), not a `file_ref`,
        so the caller passes `file_profiles.filename` for the file it wants.
        """
        sql = """
            select transaction_id, source_file_name, source_tab, source_cell,
                   dims, value, value_formatted, measure, note
              from case_all_transactions
             where case_id = %s
        """
        params: list[Any] = [case_id]
        if source_file_name is not None:
            sql += " and source_file_name = %s"
            params.append(source_file_name)
        sql += " order by source_tab, transaction_id"
        return self._all(sql, tuple(params))

    def audit_trail(self, case_id: str, ref_type: str | None = None,
                    ref_id: str | None = None) -> list[dict]:
        """`by_entity` and `by_user_id` travel together — returning one without the
        other turns every human action into an anonymous `human`, which is the
        question an audit trail exists to answer."""
        sql = """
            select created_at, by_entity, by_user_id,
                   ref_type::text as ref_type, ref_id
              from audit_trail
             where case_id = %s
        """
        params: list[Any] = [case_id]
        if ref_type is not None and ref_id is not None:
            sql += " and ref_type = %s::ref_type and ref_id = %s"
            params += [ref_type, ref_id]
        sql += " order by created_at desc, ref_id"
        return self._all(sql, tuple(params))

    # -- settings -----------------------------------------------------------

    def list_members(self) -> list[dict]:
        return self._all(
            """
            select user_id, email, first_name, last_name, last_active_at
              from users
             order by created_at
            """
        )

    def user_by_clerk_id(self, clerk_user_id: str) -> dict | None:
        """Clerk's id -> the one we mint. `usr-NNN`, not `user_2ab…`: the prefixes
        must not read as interchangeable, which is why the schema keeps both."""
        return self._one(
            "select user_id from users where clerk_user_id = %s", (clerk_user_id,)
        )

    # -- id allocation ------------------------------------------------------

    def next_session_number(self, case_id: str) -> int:
        """`session_ref` is `^session-[0-9]+$` — sequential, not a timestamp.

        Numeric max, not a count: sessions are never hard-deleted (`deleted` is a
        phase), but a count would still be wrong the moment any gap exists, and
        reusing a retired session's id would silently merge two conversations.
        """
        row = self._one(
            """
            select coalesce(max(substring(session_id from 9)::int), 0) as n
              from session_metadata
             where case_id = %s
            """,
            (case_id,),
        )
        return (row["n"] if row else 0) + 1

    def next_file_number(self, case_id: str) -> int:
        """`file_ref` is `^file-[0-9]+$`, per case — the id an upload mints.

        Max over BOTH tables, not just `file_profiles`. The two are written together
        by the upload route, but p1's `put_workbook` can land a workbook with no
        profile yet; taking the max of one table would then hand the next upload an
        id already spoken for, and `case_workbooks` is keyed on it.

        Max, not count: a superseded file keeps its row and its id (an earlier
        version is still evidence), so a gap only ever means a file that IS there.
        """
        row = self._one(
            """
            select coalesce(max(n), 0) as n from (
              select substring(file_id from 6)::int as n
                from file_profiles where case_id = %s
              union all
              select substring(file_id from 6)::int
                from case_workbooks where case_id = %s
            ) ids
            """,
            (case_id, case_id),
        )
        return (row["n"] if row else 0) + 1

    def next_user_number(self) -> int:
        """`user_ref` is `usr-NNN` — the id WE mint, never Clerk's.

        Max, not count, and for a sharper reason than sessions: `users` rows are
        never deleted (every `by_user_id` in the database is an FK into this
        table), so a gap only ever means a row that IS there. Reusing a number
        would re-point every historical action of one accountant at another.
        """
        row = self._one(
            "select coalesce(max(substring(user_id from 5)::int), 0) as n from users"
        )
        return (row["n"] if row else 0) + 1

    def next_case_number(self) -> int:
        """`case-NNN`, following the `case` ref_type — the id the SYSTEM mints.

        A case id is not a name. The two existing cases are hand-authored slugs
        (`chua-a-2026-02`, `mike-a-2024`) from when a human typed the id and it
        doubled as the label; a display name belongs in its own column, so that
        renaming a client never rewrites an identifier that findings, turns and
        references all point at.

        `where case_id ~ '^case-[0-9]+$'` is load-bearing, not tidiness. Without
        it this casts every legacy slug: `substring('chua-a-2026-02' from 6)` is
        `'-2026-02'`, and `::int` on that raises, so the allocator would fail
        outright on exactly the databases that have real cases in them. Legacy
        slugs are therefore skipped rather than migrated — they are valid ids,
        they just do not participate in numbering.
        """
        row = self._one(
            """
            select coalesce(max(substring(case_id from 6)::int), 0) as n
              from case_metadata
             where case_id ~ '^case-[0-9]+$'
            """
        )
        return (row["n"] if row else 0) + 1


# ---------------------------------------------------------------------------
# p1 payload -> grid
# ---------------------------------------------------------------------------


def _reshape_p1_result(payload: Any, file_id: str) -> dict:
    """`3_result.json` -> the pane's `{file, sheets[tables[columns, rows]]}`.

    Lifted from the disk implementation (`client-api/files.py`) rather than
    rewritten: it is the same document, and the only thing step D changes is
    where the bytes come from.

    KNOWN DEFECT — column ORDER is not preserved, and cannot be recovered here.
    On disk, `3_result.json` is text, so the `values` object's key order WAS the
    spreadsheet's column order and "first seen across the rows" reproduced it.
    `p1_3_result.payload` is `jsonb`, which normalises object keys (shortest
    first, then bytewise) and discards the authored order at write time. The
    result is a DETERMINISTIC but ARBITRARY order — `["Date", "Amount"]` for a
    sheet whose columns are Amount then Date.

    Not fixable in this function: the information is gone before it arrives. The
    fix is an explicitly ordered column list, which is exactly what
    `file_profiles.columns[]` is for — unbuilt today (`dashboard.md` P-01,
    `spec2.md` F-04). Until then the grid shows the right cells under the right
    headers in the wrong left-to-right order. Sorting them here would be neither
    more correct nor more honest.
    """
    if isinstance(payload, (str, bytes)):
        payload = json.loads(payload)

    # `or []` on every list, not `.get(k, [])`. A sheet p1 failed on is stored with an
    # explicit `"tables": null` and a `status` of "error" — the key is PRESENT and null,
    # so a default only applies when the key is missing and the iteration hit None. That
    # was a 500 on the whole file whenever one sheet failed to extract, which is exactly
    # when a user most wants to see the sheets that did.
    sheets = []
    for sheet in payload.get("sheets") or []:
        tables = []
        for table in sheet.get("tables") or []:
            columns: list[str] = []
            seen: set[str] = set()
            for row in table.get("rows") or []:
                for label in row.get("values") or {}:
                    if label not in seen:
                        seen.add(label)
                        columns.append(label)
            tables.append({
                "table_title": table.get("table_title"),
                "columns": columns,
                "rows": [
                    {
                        "key": row.get("key"),
                        "cells": row.get("values") or {},
                        # The row label's OWN cell — p1 calls it `ind_var_cell`
                        # ("independent variable", the row axis), stored under
                        # `source` alongside the sheet name. Dropped here until
                        # now: nothing consumed it, but the frontend's
                        # spreadsheet-coordinate view needs it to show which
                        # literal column (e.g. "A") the row label itself came
                        # from — `columns`/`cells` only ever cover the VALUE
                        # columns, never this one.
                        "source_cell": (row.get("source") or {}).get("ind_var_cell"),
                    }
                    for row in table.get("rows") or []
                ],
            })
        # `status` and `error` ride along so the pane can say WHY a sheet is empty.
        # Without them a failed extraction and a genuinely blank sheet render
        # identically, and the user is told nothing.
        sheets.append({
            "sheet": sheet.get("sheet"),
            "status": sheet.get("status"),
            "error": sheet.get("error"),
            "tables": tables,
        })
    return {"file": file_id, "sheets": sheets}


def pg_read_model_factory(pool, ref=None) -> PgReadModel:
    """Mirrors `pg_store_factory`'s signature so `Router` can hold both behind the
    same shape. `ref` is unused — the pool already encodes which organization this
    is, and taking the id here would invite someone to filter on it."""
    return PgReadModel(pool)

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
no method here takes an organization identifier, and no query
here can cross one.
"""

from __future__ import annotations

import json
from typing import Any, Protocol, runtime_checkable

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .port import NotFound
from .recon_repo import PgReconRepo
from .lease import TURN_LEASE_SECONDS, lease_expired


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
    def get_relationships(self, case_id: str) -> dict: ...
    def get_relationship(self, case_id: str, relationship_id: str) -> dict | None: ...
    def list_questions(self, case_id: str, status: str | None = None) -> list[dict]: ...
    def list_findings(self, case_id: str, since: int = 0) -> list[dict]: ...
    def list_notes(self, case_id: str, ref_type: str | None = None,
                   ref_id: str | None = None) -> list[dict]: ...

    # -- records ------------------------------------------------------------
    def get_transaction(self, case_id: str, transaction_id: str) -> dict | None: ...
    def list_transactions(self, case_id: str,
                          file_id: str | None = None) -> list[dict]: ...
    def get_recon_plan_entry(self, case_id: str, plan_id: str) -> dict | None: ...
    def audit_trail(self, case_id: str, ref_type: str | None = None,
                    ref_id: str | None = None) -> list[dict]: ...

    # -- settings -----------------------------------------------------------
    def list_members(self) -> list[dict]: ...
    def legal_terms_acceptance(self, user_id: str, *, terms_version: str,
                               terms_sha256: str) -> dict | None:
        """Return this member's acceptance for the exact terms version and hash."""
        ...


# `get_chat`'s eight queries, as one. See that method's docstring for why.
#
# Every CTE below is one of the original statements, unchanged in what it
# selects — only in how its result is carried back. Read them against
# `_get_chat_multi_query` (kept directly beneath `get_chat`) when changing
# anything here; the two are diffed on real data by `test_read_model.py`.
#
# `sess` is FIRST and everything hangs off it because a missing session is
# `None` from this method, not an empty chat — and a `left join` from it is
# what lets one row come back saying "no such session" instead of no row at
# all, which would be indistinguishable from a session with nothing in it.
_CHAT_SQL = """
with sess as (
    select session_id, user_id
      from session_metadata
     where case_id = %(cid)s and session_id = %(sid)s
),
t as (
    -- The turn list, joined to the session for `by_user_id` exactly as before:
    -- `turns` carries no user column of its own, one conversation having one
    -- human. `handled_by` rides along for `prog` below and is stripped from the
    -- output, since the original turn query never exposed it.
    select tt.turn_id, tt.created_at, tt.type::text as type, tt.by_entity,
           s.user_id as by_user_id, tt.text, tt.answers_question,
           tt.reply_id, tt.event::text as event, tt.handled_by, tt.handled_at
      from turns tt
      cross join sess s
     where tt.case_id = %(cid)s and tt.session_id = %(sid)s
),
turns_j as (
    select coalesce(
             jsonb_agg(to_jsonb(x) - array['handled_by', 'handled_at']::text[]
                       order by x.created_at, x.turn_id),
             '[]'::jsonb) as v
      from t x
),
replies_j as (
    -- Only the replies these turns point at: `orch_submitTo_user` is
    -- case-scoped, so an unfiltered read would drag in every other session's.
    select coalesce(jsonb_object_agg(u.reply_id, to_jsonb(u)), '{}'::jsonb) as v
      from (
          select reply_id, created_at, answers_turn, reply,
                 "references" as references
            from orch_submitTo_user
           where case_id = %(cid)s
             and reply_id in (select reply_id from t where reply_id is not null)
      ) u
),
comp as (
    select to_jsonb(c) as v
      from (
          select compaction_id, created_at, covers_turns
            from chat_compaction
           where case_id = %(cid)s and session_id = %(sid)s
      ) c
),
latest as (
    -- `get_streaming`'s first query. The join to `t` is the original's join to
    -- this session's turns, so a reply answering another session's turn is not
    -- a candidate here either.
    -- `done` is asked CASE-WIDE, not of this session's turns. `reply_id` is
    -- unique per case, so "has an assistant turn been written for this reply"
    -- has one answer and the session it was written in is not part of the
    -- question. Scoping it here said "not done" about a reply finished in a
    -- NEIGHBOURING session — see the note on `latest`'s join below.
    select u.reply_id,
           exists (select 1 from turns tt
                    where tt.case_id = %(cid)s
                      and tt.reply_id = u.reply_id) as done
      from orch_submitTo_user u
      join t q on q.turn_id = u.answers_turn
     where u.case_id = %(cid)s
     order by u.created_at desc
     limit 1
),
stream as (
    -- A CLOSED reply is not streaming, so it comes back null — the client
    -- learns a reply finished by getting nothing here, and renders the stored
    -- fold instead of re-concatenating chunks nobody approved.
    select case
             when l.done then null
             else jsonb_build_object(
                    'reply_id', l.reply_id,
                    'done', false,
                    'chunks', coalesce((
                        select jsonb_agg(jsonb_build_object('seq', ch.seq, 'text', ch.text)
                                         order by ch.seq)
                          from orch_submitTo_user_streamingchunks ch
                         where ch.case_id = %(cid)s and ch.reply_id = l.reply_id
                           and ch.seq > 0), '[]'::jsonb))
           end as v
      from latest l
),
newest_user as (
    select turn_id, created_at, handled_by, handled_at from t where type = 'user'
     order by created_at desc, turn_id desc
     limit 1
),
    workflow_state as (
        select nu.turn_id, nu.handled_by, nu.handled_at,
               exists (
                   select 1
                     from t assistant
                    where assistant.type = 'assistant'
                      and assistant.reply_id is not null
                      and assistant.created_at >= nu.created_at
               ) as answered
          from newest_user nu
    ),
active_work as (
    select * from workflow_state
     where not answered
       and (handled_by is null
            or handled_at >= now() - make_interval(secs => %(lease_seconds)s))
),
current_thread as (
    -- The thread actually being worked. `orch_activity` is written from the
    -- FIRST tool call of round 1 (`activity.py`'s `ActivityFeed`, inside
    -- `loop.py`'s round loop) — strictly before `orch_state` exists at all,
    -- which is why this is the primary source and `orch_state.updated_at`
    -- (rewritten only once a round COMMITS) is the fallback for the instant
    -- before any call has landed yet. Both are singletons scoped THREAD, so
    -- "most recently updated" is a real timestamp comparison either way.
    select coalesce(
             (select thread from orch_activity
               where case_id = %(cid)s and session_id = %(sid)s
               order by updated_at desc limit 1),
             (select thread from orch_state
               where case_id = %(cid)s and session_id = %(sid)s
               order by updated_at desc limit 1)
           ) as thread
),
prog as (
    -- `get_progress`: in flight while the newest user turn has no assistant
    -- reply and its claim is either absent or still within the shared lease.
    -- Gaps and activity are both scoped to `current_thread`, so they always
    -- describe the SAME thread even if `orch_state` and
    -- `orch_activity` briefly disagree about which one is newest. `feed` is
    -- already the one document holding the whole ordered array — no
    -- aggregate, no `order by`, just the column.
    select jsonb_build_object(
             'gaps', coalesce((
                 select jsonb_agg(jsonb_build_object(
                            'id', g->>'id',
                            'description', g->>'description',
                            'status', g->>'status'))
                   from orch_state os, jsonb_array_elements(os.orch_plan::jsonb) g
                  where os.case_id = %(cid)s and os.session_id = %(sid)s
                    and os.thread = ct.thread), '[]'::jsonb),
             'activity', coalesce((
                 select oa.feed
                   from orch_activity oa
                  where oa.case_id = %(cid)s and oa.session_id = %(sid)s
                    and oa.thread = ct.thread), '[]'::jsonb)
           ) as v
      from current_thread ct
     where ct.thread is not null
       and exists (select 1 from active_work)
)
select sess.session_id,
       (select v from turns_j)   as turns,
       (select v from replies_j) as replies,
       (select v from comp)      as compaction,
       (select v from stream)    as streaming,
       (select v from prog)      as progress,
       -- Whether the newest user turn is still unclaimed — TRUE from the
       -- moment `post_turn` writes it until `orch.run.trigger` sets
       -- `handled_by`, which is a strictly WIDER window than `progress`
       -- (non-null only once a round has actually committed `orch_state`) or
       -- `streaming` (non-null only once close-out starts). The client polls
       -- on this, not on those two, precisely to cover the gap between
       -- "turn posted" and "first round committed" — during which both of
       -- the others are legitimately null and there would otherwise be
       -- nothing telling the client to keep asking.
       coalesce((select true from active_work limit 1), false) as working
  from sess
 right join (select 1) _ on true
"""


class PgReadModel:
    """`ReadModel` over one organization's Postgres database.

    Takes the same pool `PgStore` does — one connection pool per organization, not
    one per port. Each Neon project has its own connection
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
                   source_type, processing_status, canonical_document_id, document_profile,
                   (p1_3_result_id is not null
                    or (source_type = 'pdf' and processing_status = 'imported')) as prepped
              from file_profiles
             where case_id = %s
             order by file_id
            """,
            (case_id,),
        )

    def file_demo(self, case_id: str, file_id: str) -> dict | None:
        """The read-only spreadsheet grid, from `p1_3_result.payload`.

        NOT from `case_all_transactions`. Transaction records are flat rows:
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

        ONE STATEMENT, and that is the point. The obvious way to write this —
        and the way it was written — is a session-exists probe, then turns,
        then the replies those turns name, then the compaction row, then
        `get_streaming`'s two, then `get_progress`'s two: up to eight queries,
        each a separate round trip. That reads fine on a database on the same
        host and is ruinous on a managed one an internet hop away, where every
        one of them costs the same ~70ms no matter how little it returns. This
        endpoint measured 418ms to deliver 2.4KB.

        So the pieces are assembled server-side, in CTEs, and come back as one
        row of `jsonb`. The shape each CTE produces is deliberately identical
        to what the separate queries returned, so nothing downstream can tell
        the difference — `_chat_row_to_envelope` is the only place that knows
        this is one query rather than eight.

        The cost of the trick, stated: this is a big statement, and a change to
        the chat wire shape now means editing SQL rather than Python. That is
        the trade — one round trip instead of eight, for a query that has to be
        read carefully. `test_read_model.py` pins the shape against the
        multi-query original so the two cannot silently diverge.
        """
        row = self._one(_CHAT_SQL, {"cid": case_id, "sid": session_id,
                                    "lease_seconds": TURN_LEASE_SECONDS})
        if row is None or row["session_id"] is None:
            return None
        return {
            "session_id": session_id,
            "turns": row["turns"],
            "replies": row["replies"],
            "compaction": row["compaction"],
            "streaming": row["streaming"],
            "progress": row["progress"],
            "working": row["working"],
        }

    def _get_chat_multi_query(self, case_id: str, session_id: str) -> dict | None:
        """The pre-collapse implementation, kept ONLY as the oracle
        `test_read_model.py` diffs `get_chat` against. Not called in
        production, and not a fallback — if the two disagree the single-statement
        version is wrong and gets fixed, rather than this one getting used."""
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
            "working": self._thread_in_flight(case_id, session_id),
        }

    def _thread_in_flight(self, case_id: str, session_id: str) -> bool:
        """TRUE while the newest user turn is still being processed.

        A resumed orchestration thread writes its reply against the original
        thread turn, not against every later answer turn. Joining the reply to
        the newest user's exact `turn_id` therefore leaves the UI stuck on
        "Responding" after a question is answered. A later assistant turn in
        the same session is the durable completion signal for that newest
        handled turn; an unclaimed newest turn still keeps polling alive.
        """
        newest = self._one(
            """
            select u.handled_by, u.handled_at,
                   exists (
                       select 1
                         from turns assistant
                        where assistant.case_id = u.case_id
                          and assistant.session_id = u.session_id
                          and assistant.type = 'assistant'
                          and assistant.reply_id is not null
                          and assistant.created_at >= u.created_at
                   ) as answered
              from turns u
             where u.case_id = %s and u.session_id = %s and u.type = 'user'
             order by u.created_at desc, u.turn_id desc
             limit 1
            """,
            (case_id, session_id),
        )
        if newest is None or newest["answered"]:
            return False
        return newest["handled_by"] is None or not lease_expired(
            newest["handled_at"], TURN_LEASE_SECONDS)

    def get_streaming(self, case_id: str, session_id: str, since: int = 0) -> dict | None:
        """The open reply's chunks, or `None` when nothing is streaming.

        "Open" means: the newest reply answering a turn in this session, whose
        assistant turn has not been written yet. That last clause is what makes
        `done` knowable — the orchestrator writes the `turns` row of type
        'assistant' at close-out, so its presence IS the completion signal, and
        there is no separate status column to fall out of sync with it.

        `done` is asked CASE-WIDE and that is deliberate. It used to be scoped
        to `session_id`, which is a different and wrong question: `reply_id` is
        unique per case, so whether a reply has been closed out does not depend
        on who is asking.

        KNOWN GAP, worth reading before trusting the row this returns.
        `orch_submitTo_user` is case-scoped and carries `answers_turn` but no
        `session_id` (`001_init.sql` says so in as many words: "`turns` is keyed
        by session and this table is case-scoped, so there is no session column
        to join on"). Turn ids restart per session, so `turn-001` exists in
        every session on the case and the join below can match a reply that
        belongs to a NEIGHBOURING session.

        That is not hypothetical: session-8's `reply-007` answered its own
        `turn-001`, session-7 also had a `turn-001`, and so session-7 adopted
        it. With `done` scoped to the session it read as permanently unfinished
        — and `chat-pane.tsx` polls `router.refresh()` every 700ms while a
        reply looks open, so the page re-rendered forever.

        The case-wide `done` closes that loop, because a reply finished
        anywhere now reads as finished. It does NOT close the underlying hole:
        a genuinely open reply in one session can still surface in another.
        Fixing that properly means giving `orch_submitTo_user` a `session_id`
        — a migration plus a writer change — rather than guessing which
        session a colliding turn id meant.
        """
        latest = self._one(
            """
            select u.reply_id,
                   exists (select 1 from turns t
                            where t.case_id = u.case_id
                              and t.reply_id = u.reply_id) as done
              from orch_submitTo_user u
              join turns q on q.case_id = u.case_id
                          and q.session_id = %s
                          and q.turn_id = u.answers_turn
             where u.case_id = %s
             order by u.created_at desc
             limit 1
            """,
            (session_id, case_id),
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
        """The working thread's gaps AND its live activity feed, or `None` when
        nothing is in flight.

        "In flight" is read off `turns.handled_by` (`_thread_in_flight`). Which
        THREAD to show is resolved from `orch_activity` first, `orch_state`
        second: `activity.py` writes the first activity row from round 1's
        very first tool call, strictly before `orch_state` exists at all
        (that only lands once a round COMMITS, `S.save`) — so activity is the
        earlier and therefore primary signal of which thread is live; the
        `orch_state` fallback only matters in the instant before any call has
        landed yet, which is also the instant gaps/activity are both empty.
        """
        if not self._thread_in_flight(case_id, session_id):
            return None

        thread = self._current_thread(case_id, session_id)
        if thread is None:
            return None

        state = self._one(
            "select orch_plan from orch_state where case_id = %s and session_id = %s"
            " and thread = %s",
            (case_id, session_id, thread),
        )
        gaps = [{"id": g["id"], "description": g["description"], "status": g["status"]}
                for g in state["orch_plan"]] if state else []

        # ONE document, already in order — no aggregate, no `limit`.
        feed = self._one(
            "select feed from orch_activity where case_id = %s and session_id = %s"
            " and thread = %s",
            (case_id, session_id, thread),
        )
        activity = feed["feed"] if feed else []
        return {"gaps": gaps, "activity": activity}

    def _current_thread(self, case_id: str, session_id: str) -> str | None:
        row = self._one(
            """
            select thread from orch_activity
             where case_id = %s and session_id = %s
             order by updated_at desc limit 1
            """,
            (case_id, session_id),
        )
        if row is not None:
            return row["thread"]
        row = self._one(
            """
            select thread from orch_state
             where case_id = %s and session_id = %s
             order by updated_at desc limit 1
            """,
            (case_id, session_id),
        )
        return row["thread"] if row is not None else None

    # -- workspace ----------------------------------------------------------

    def get_relationships(self, case_id: str) -> dict:
        """`recon_plan` + the `file_relationship_report` view in ONE round
        trip — the centre pane always renders both, and issuing them
        separately is two full network waits for one screen. This replaces
        the old `get_workspace` query, which read the removed `recon_data_report`
        view.

        Both come back as `jsonb` from a single statement; `relationships`
        defaults to `[]` because the view GROUPs BY case_id and so has no row
        at all for a case with no relationships yet. `verdict` is
        computed per relationship after the fact — it depends on the latest
        run's gate and the live match table, which is a lot of SQL to
        duplicate here when `value_recon.verdict.verdict` already exists and
        must not drift from it.
        """
        row = self._one(
            """
            select coalesce((
                       select jsonb_agg(jsonb_build_object(
                                  'id', p.id, 'file_relationship_id', p.file_relationship_id,
                                  'about', p.about, 'phase', p.phase::text)
                              order by p.id)
                         from recon_plan p
                        where p.case_id = %(cid)s), '[]'::jsonb) as plan,
                   coalesce((
                       select r.relationships
                         from file_relationship_report r
                        where r.case_id = %(cid)s), '[]'::jsonb) as relationships
            """,
            {"cid": case_id},
        )
        from value_recon import verdict as verdict_mod  # noqa: PLC0415 — see module docstring

        repo = PgReconRepo(self._pool)
        relationships = row["relationships"] or []
        for r in relationships:
            r["verdict"] = verdict_mod.verdict(repo, case_id, r["id"])
        return {"plan": row["plan"], "relationships": relationships}

    def get_relationship(self, case_id: str, relationship_id: str) -> dict | None:
        """One relationship in full: files, params, every run with its gate,
        its live matches (each with members — the review card's data), its
        unmatched counts, its ambiguous flags, and its computed verdict.

        Goes through `PgReconRepo` rather than hand-written SQL — Bucket 2's
        relationship tables are `recon_repo`'s alone to write, and reading
        them the same way keeps this from drifting into a second, competing
        idea of what a live match looks like.
        """
        from value_recon import verdict as verdict_mod  # noqa: PLC0415 — see module docstring

        repo = PgReconRepo(self._pool)
        try:
            rel = repo.get_relationship(case_id, relationship_id)
        except NotFound:
            return None
        unmatched = repo.unmatched(case_id, relationship_id)
        unmatched_counts = {"lhs": 0, "rhs": 0}
        for u in unmatched:
            unmatched_counts[u["side"]] += 1
        return {
            **rel,
            "matches": repo.live_matches(case_id, relationship_id),
            "unmatched": unmatched_counts,
            "ambiguous_flags": repo.ambiguous_flags(case_id, relationship_id),
            "verdict": verdict_mod.verdict(repo, case_id, relationship_id),
        }

    def list_questions(self, case_id: str, status: str | None = None) -> list[dict]:
        """Open questions block work; answered ones are history. The caller says
        which it wants — the workspace shows open, the audit sheet shows both."""
        sql = """
            select id, question, kind::text as kind, status::text as status,
                   asked_at, blocks, raised_by, proposal, answer, created_at, by_entity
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
            select transaction_id, file_id, sheet, source_row, columns, cell_addrs,
                   note, edit_log
              from case_all_transactions
             where case_id = %s and transaction_id = %s
            """,
            (case_id, transaction_id),
        )
        if row is None:
            return None
        row["notes"] = self.list_notes(case_id, "transaction", transaction_id)
        return row

    def list_transactions(self, case_id: str, file_id: str | None = None) -> list[dict]:
        """Every transaction, optionally narrowed to one file — the Case Data
        view's transaction list. No `notes` join here: `get_transaction`'s
        per-row note lookup is fine for one record, not for however many
        hundred a file can produce, and a list row that wants its notes opens
        the same overlay `get_transaction` already serves.

        Filtered on `file_id` — `case_all_transactions`
        carries `file_id` directly now, not a raw filename.
        """
        sql = """
            select transaction_id, file_id, sheet, source_row, columns, cell_addrs, note
              from case_all_transactions
             where case_id = %s
        """
        params: list[Any] = [case_id]
        if file_id is not None:
            sql += " and file_id = %s"
            params.append(file_id)
        sql += " order by sheet, source_row"
        return self._all(sql, tuple(params))

    def get_recon_plan_entry(self, case_id: str, plan_id: str) -> dict | None:
        """One `recon_plan` row, verbatim — `plan-approval-card.tsx` reads
        `proposal.lhs`/`rhs`/`params` off it to show what a step actually
        proposes, which `questions.proposal.steps[]` itself does not carry
        (just `plan_id`/`about`/`why` — `questions_j_proposal`)."""
        return self._one(
            """
            select id, file_relationship_id, proposal, about, phase,
                   rationale, created_at, by_entity, by_user_id
              from recon_plan
             where case_id = %s and id = %s
            """,
            (case_id, plan_id),
        )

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

    def legal_terms_acceptance(self, user_id: str, *, terms_version: str,
                               terms_sha256: str) -> dict | None:
        """Return acceptance for the exact current document, if it exists.

        Version and hash are both checked. A changed document therefore cannot
        reuse a same-version record accidentally, and older records remain
        available for audit without making the current version look accepted.
        """
        return self._one(
            """
            select acceptance_id, user_id, terms_version, terms_sha256,
                   accepted_at, acceptance_method
              from legal_terms_acceptances
             where user_id = %s and terms_version = %s and terms_sha256 = %s
             order by accepted_at desc, acceptance_id desc
             limit 1
            """,
            (user_id, terms_version, terms_sha256),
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
    fix is an explicitly ordered column list. The `file_profiles.columns[]`
    field is intended for that purpose, but it is not implemented. Until then
    the grid shows the right cells under the right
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

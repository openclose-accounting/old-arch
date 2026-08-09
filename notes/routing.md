# Tenancy & routing — which database a request lands in

How a request gets from a logged-in human to the right user's Postgres. **Topology and the
routing contract only** — no bucket shapes, no loop design.

**Scope discipline:**

- **This doc** — the tenant boundary, the control plane, and `routing.py`'s contract.
- `database.md` — the six buckets. **Everything it defines lives INSIDE one user's database**,
  and it never needs to know a user exists.
- `reAct.md` — the loops. The wake mechanism decision (`T-05`) lives here because it is a
  *storage-platform* consequence, not a loop change.
- `agent-task.md` — the v1 build. **This doc is not v1.** `agent-task.md`'s hard constraints say
  "no users, no auth, no relational database", and `dashboard.md` lists frontend/users/auth as out
  of scope entirely. This is the layer that comes after.

> **Legend.** ✅ = decided · 🚩 = open, **each carries an ID** (`T-nn`) — index at the end.

---

## Vocabulary — reserved words ✅

Three words are reserved across `notes/*.md` and the schema. Use them exactly this way and no
other way:

| Word | Means | Never means |
| ---- | ----- | ----------- |
| **user** | an accounting firm — the tenant boundary. One `user` = one Clerk organization = one `neonProject`. | an individual human signed in (a Clerk member, not a tenant), or the tenant's own end-client (`client_id`, `database.md` B2 `client_metadata`) |
| **case** | one accounting case belonging to a `user`. A `user` can have many `case`s; a `case` belongs to exactly one `user`. | — |
| **neonProject** | the one Neon Postgres project provisioned for a `user` (`user_databases.neon_project_id`). Every `user` has exactly one. | the control-plane project (`Accai`), which is shared and belongs to no single `user` |

> Applied throughout this doc, `routing.py`, `provision_user.py`, and the control-plane migration
> as of 2026-08-10 — what used to be spelled `firm` is now `user` everywhere in this file's scope.

---

## Governing principle ✅

> **Neon does not route. The backend routes.**

Neon is *N independent Postgres projects that do not know about each other*. There is no
tenant-aware layer inside it, no "look up the user and forward". Every routing decision is made by
code in `routing.py`, against the control plane, before a case query is issued.

The corollary that matters: **`database.md` is tenant-blind by construction.** A bucket artifact
never carries a user identifier, because by the time any bucket code runs, the connection it holds
already points at exactly one user. Isolation happened one layer up.

---

## Topology

```
        Clerk                        Vercel                    Railway (us-east)
   users · sessions · orgs   ◀──▶   Next.js    ──────▶   FastAPI + orch worker
                                                                  │
                              ┌───────────────────────────────────┤
                              ▼                                   ▼
                   CONTROL PLANE project              PER-USER project (one each)
                   ─────────────────────              ────────────────────────────
                   users                              b1..b6 — every database.md
                   user_databases                     artifact, for that user only
                   provisioning_events
                   schema_migrations
```

| Concern | Owner | Never holds |
| ------- | ----- | ----------- |
| identity — who is this person | **Clerk** | case data |
| tenancy — which user, which database | **control plane** | case data, credentials, user records |
| the work — buckets 1–6 | **per-user project** | any other user's anything |

---

## The request lifecycle

```
1. Clerk verifies the session                  → { user_id, organization_id }
2. routing.resolve_user(organization_id)       → control-plane lookup
3. routing.connection_for(user_id)             → pooled connection to that user's project
4. Store(conn).read(artifact, case_id=…)       → database.md territory from here on
```

Steps 2–3 are the whole of this document. Step 4 is `database.md`, unchanged and unaware.

---

## `routing.py` — the contract

Lives at `backend/store/routing.py`. Nothing above it may assemble a DSN, read a secret, or know
that more than one database exists.

```python
def resolve_user(clerk_organization_id: str) -> UserRef:
    """Control-plane lookup. Raises UnknownUser / UserSuspended — never returns None."""

def connection_for(user_id: str) -> Connection:
    """Pooled connection to that user's project. Password comes from the secret
       store via credential_ref; it is never read from the control plane."""

def store_for(user_id: str) -> Store:
    """The port from port.py, bound to that user's connection. What callers actually want."""
```

- ✅ **`T-09` — the only public entry point is `store_for()`.** `resolve_user` and
  `connection_for` exist for provisioning and health checks. If application code calls
  `connection_for` directly it has skipped the port, which is the seam `agent-task.md § Scope
  decisions` exists to protect.
- ✅ **Fail closed.** An unknown org, a suspended user, or a user whose `user_databases.status`
  is not `ready` raises. There is no default user and no fallback connection — the
  no-fallback rule from `agent-task.md § How to execute` applies here most of all, because the
  failure mode is *serving one user another user's data*.

---

## Decisions

### ✅ `T-01` — one Postgres project per user; no shared tier

A shared database with a `user_id` column and row-level security was designed, demoed, and
**dropped**. It is the cheaper build and the weaker claim: RLS protects against a forgotten
`WHERE`, but a user's security reviewer is asking whether another user's data is *reachable at
all*. With a project per user the answer is structural — there is no connection from user A's
pool that can address user B's rows, correct policy or not.

Cost was checked before deciding, and it is not the constraint: per-project billing is
compute-hours plus storage with scale-to-zero, so idle users cost storage only. Project *count*
is capped by plan (100 on Free/Launch, 1,000 on Scale), not priced per project.

### ✅ `T-02` — no `user_id` column and no RLS inside a user's database

Follows from `T-01` and reverses an earlier decision taken while a shared tier still existed.
Inside a user's project there is exactly one user, so a `user_id` column is a constant and an
RLS policy compares that constant to itself. Both are ceremony that reads as protection.

What replaces it: a **`user_identity` singleton table**, one row, so a detached backup is
self-describing. Everything else is scoped by `case_id` / `session_id`, exactly as `port.py`
already does.

> **Reinstate RLS only if a shared tier returns.** It is the right tool for that shape and the
> wrong one for this shape.

### ✅ `T-03` — credentials by reference; the control plane never stores a password

`user_databases.credential_ref` holds the *name* of a secret, not the secret. A dump of the
control plane must not be sufficient to connect to any user's data. The password is assembled
into a DSN at connect time from the platform secret store, and never lands in a row, a log line,
or an error message.

### ✅ `T-04` — Clerk owns identity; the control plane stores only the link

`users.clerk_organization_id` is the entire integration surface. No user records, no sessions, no
mirrored roles. Auth is swappable by repointing one column.

**Why auth is not per-user:** at the login screen the user is not yet known — that is what
logging in determines. Auth tables inside per-user projects would require either probing every
user's database for the email (slow, and it discloses which user an address belongs to) or making
the user name their user first (which discloses the client list). Identity is therefore
necessarily central, whoever provides it.

### ✅ `T-05` — the wake signal is write-then-enqueue, not `LISTEN`/`NOTIFY`

`reAct.md R-48` chose a relational store specifically because *"JSON files cannot notify anyone"*,
and named `LISTEN`/`NOTIFY` as the mechanism. **On Neon that mechanism is unavailable in
practice:** scale-to-zero terminates all listeners, scale-to-zero cannot be disabled on Free and
costs 24/7 compute when disabled on paid plans, and pooled/transaction-mode connections do not
support session-level features at all.

`R-48`'s *requirement* survives intact; only its implementation changes. The API writes the turn,
then enqueues the job — and a periodic sweep over unhandled turns provides crash recovery, which
`R-37`'s at-least-once delivery already assumes. Database-first is preserved exactly: the record
lands before anything is told about it.

🚩 **`T-10` — the queue is unchosen.** In-process for v1; a real queue when the worker is a
second process. Nothing above the port should be able to tell the difference.

### ✅ `T-06` — `schema_version` per user, because migrations fan out

The recurring cost of `T-01`: every schema change runs against N projects, and a partial failure
leaves version skew. `user_databases.schema_version` makes *"who is behind?"* one query instead of
an incident.

🚩 **`T-11` — the fan-out runner does not exist.** Needs: ordered application, per-user
transactionality, a resumable partial run, and a refusal to serve a user whose version is behind
the code. Until then, migrations are manual and skew is possible.

### ✅ `T-07` — region `us-east-1`, worker co-located

The chatty path is **worker ↔ database** (an orch round issues many reads), not user ↔ database;
users pay one round trip per request and the agent work is asynchronous regardless. So database
latency is optimised, not user latency, and the worker is deployed to a us-east region beside the
data.

Recorded because a project's region is fixed at creation: changing it means a new project and a
migration. `us-east-2` was considered for Neon's beta compute (Functions), which is the only
region offering it — declined, since betting the worker on a public-beta compute product buys
nothing v1 needs.

### ✅ `T-08` — per-user pools, small and capped

Each project has its own connection limit, so N pools sized for one project will exhaust it.
Cap each user's pool (≈5) and evict idle pools — the working set is *users active right now*, not
users that exist.

🚩 **`T-12` — eviction policy unspecified.** LRU with a ceiling is the obvious answer; it is not
written down or measured.

---

## Control-plane schema

Defined once, in `backend/store/migrations/control_plane/001_init.sql`, and **not restated here**
— the migration is the source of truth. Applied to project `Accai`. Shape:

| Table | Holds |
| ----- | ----- |
| `users` | one row per accounting user; `clerk_organization_id`, `status` |
| `user_databases` | that user's project id, region, `credential_ref`, `schema_version`, `status` |
| `provisioning_events` | append-only onboarding / migration log — source; the `status` columns are its projection |
| `schema_migrations` | the control plane's own version |

- ✅ **No RLS on the control plane.** Only the backend connects to it, and it is trusted. RLS
  belongs where user data lives — and per `T-02`, that is now nowhere.
- ✅ **A user's own end-clients are not here.** `client_id` (`database.md` B2 `client_metadata`)
  is the business being reconciled and lives inside the user's project. User and client are
  different axes and the words are easy to collide — do not.

---

## Onboarding a user

1. Create the Neon project (`POST /projects`, `https://console.neon.tech/api/v2`).
2. Apply the per-user migrations; record `schema_version`.
3. Store the password in the secret store; put its *name* in `credential_ref`.
4. Insert `users` + `user_databases`; append a `provisioning_events` row.
5. Flip `user_databases.status` to `ready` — until then `routing.py` refuses to serve it.

🚩 **`T-13` — not built.** Manual today. Ordering matters: `ready` last, so a half-provisioned
user is never routable.

---

## Flag index — open items only

| ID | Where | Open question |
| ---- | ----- | -------------- |
| `T-10` | `T-05` | which queue, once the worker is a separate process |
| `T-11` | `T-06` | the migration fan-out runner — ordering, resumability, refuse-if-behind |
| `T-12` | `T-08` | pool eviction policy and its ceiling |
| `T-13` | Onboarding | provisioning is manual; no script owns the 5 steps |
| `T-14` | — | are `input/registry` / `input/tie_catalogue` ever user-scoped? Today they are global (`dashboard.md § 1`, "not case-scoped"). A user wanting its own tie taxonomy makes this a real design decision, not a path change |

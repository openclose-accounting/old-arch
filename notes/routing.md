# Tenancy & routing — which database a request lands in

How a request gets from a logged-in human to the right organization's Postgres. **Topology and the
routing contract only** — no bucket shapes, no loop design.

**Scope discipline:**

- **This doc** — the tenant boundary, the control plane, and `routing.py`'s contract.
- `database.md` — the six buckets. **Everything it defines lives INSIDE one organization's database**,
  and it never needs to know an organization exists.
- `reAct.md` — the loops. The wake mechanism decision (`T-05`) lives here because it is a
  *storage-platform* consequence, not a loop change.
- `agent-task.md` — the v1 build. **This doc is not v1.** `agent-task.md`'s hard constraints say
  "no users, no auth, no relational database", and `dashboard.md` lists frontend/users/auth as out
  of scope entirely. This is the layer that comes after.

> **Legend.** ✅ = decided · 🚩 = open, **each carries an ID** (`T-nn`) — index at the end.

---

## Vocabulary — reserved words ✅

Four words are reserved across `notes/*.md` and the schema. Use them exactly this way and no
other way:

| Word | Means | Never means |
| ---- | ----- | ----------- |
| **organization** | an accounting firm — the tenant boundary. One `organization` = one `neonProject`. 🚩 How it joins to Clerk is open (`T-04`) — not assumed to be a Clerk *organization* 1:1. | an individual human signed in (that is a `user`), or the tenant's own end-client (`client_id`, `database.md` B2 `client_metadata`) |
| **user** | one Clerk account — an individual human signed in. An `organization` has many `user`s; a `user` belongs to one `organization`. | the tenant (that is an `organization`) |
| **case** | one accounting case belonging to an `organization`. An `organization` can have many `case`s; a `case` belongs to exactly one `organization`. | — |
| **neonProject** | the one Neon Postgres project provisioned for an `organization` (`organization_databases.neon_project_id`). Every `organization` has exactly one. | the control-plane project (`Accai`), which is shared and belongs to no single `organization` |

> **`user` is not modelled yet, deliberately.** No `user_id` column and no user management exists
> anywhere — the word is reserved now so that the tenant sense never reclaims it. Everything that
> routes today keys on `organization_id`.
>
> Naming history: `firm` → `user` → **`organization`**. The middle step is why `user_id` appears
> in code and older prose meaning *tenant*; every such occurrence is now `organization_id`.
> Unrelated and unchanged: `orch_submitTo_user`, `user_input`, `user_question`, `user_notes` —
> those have always meant the human in the chat, which is exactly the new `user`.

---

## Governing principle ✅

> **Neon does not route. The backend routes.**

Neon is *N independent Postgres projects that do not know about each other*. There is no
tenant-aware layer inside it, no "look up the organization and forward". Every routing decision is made by
code in `routing.py`, against the control plane, before a case query is issued.

The corollary that matters: **`database.md` is tenant-blind by construction.** A bucket artifact
never carries an organization identifier, because by the time any bucket code runs, the connection it holds
already points at exactly one organization. Isolation happened one layer up.

---

## Topology

```
        Clerk                        Vercel                    Railway (us-east)
   users · sessions · orgs   ◀──▶   Next.js    ──────▶   FastAPI + orch worker
                                                                  │
                              ┌───────────────────────────────────┤
                              ▼                                   ▼
                   CONTROL PLANE project              PER-ORGANIZATION project (one each)
                   ─────────────────────              ─────────────────────────────
                   organizations                      b1..b6 — every database.md
                   organization_databases             artifact, for that organization only
                   provisioning_events
                   schema_migrations
```

| Concern | Owner | Never holds |
| ------- | ----- | ----------- |
| identity — who is this person | **Clerk** | case data |
| tenancy — which organization, which database | **control plane** | case data, credentials, user records |
| the work — buckets 1–6 | **per-organization project** | any other organization's anything |

---

## The request lifecycle

```
1. Clerk verifies the session                  → { user_id, organization_id }   # user = Clerk account
2. routing.resolve_organization(organization_id)       → control-plane lookup
3. routing.connection_for(organization_id)             → pooled connection to that organization's project
4. Store(conn).read(artifact, case_id=…)       → database.md territory from here on
```

Steps 2–3 are the whole of this document. Step 4 is `database.md`, unchanged and unaware.

---

## `routing.py` — the contract

Lives at `backend/store/routing.py`. Nothing above it may assemble a DSN, read a secret, or know
that more than one database exists.

```python
def resolve_organization(clerk_ref: str) -> OrganizationRef:
    """Control-plane lookup. Raises UnknownOrganization / OrganizationSuspended — never returns None.
       `clerk_ref` is deliberately un-named beyond 'whatever Clerk hands us' — which Clerk
       field it is, is open (T-04). The signature does not change when that is settled."""

def connection_for(organization_id: str) -> Connection:
    """Pooled connection to that organization's project. Password comes from the secret
       store via credential_ref; it is never read from the control plane."""

def store_for(organization_id: str) -> Store:
    """The port from port.py, bound to that organization's connection. What callers actually want."""
```

- ✅ **`T-09` — the only public entry point is `store_for()`.** `resolve_organization` and
  `connection_for` exist for provisioning and health checks. If application code calls
  `connection_for` directly it has skipped the port, which is the seam `agent-task.md § Scope
  decisions` exists to protect.
- ✅ **Fail closed.** An unknown org, a suspended organization, or an organization whose `organization_databases.status`
  is not `ready` raises. There is no default organization and no fallback connection — the
  no-fallback rule from `agent-task.md § How to execute` applies here most of all, because the
  failure mode is *serving one organization another organization's data*.

---

## Decisions

### ✅ `T-01` — one Postgres project per organization; no shared tier

A shared database with an `organization_id` column and row-level security was designed, demoed, and
**dropped**. It is the cheaper build and the weaker claim: RLS protects against a forgotten
`WHERE`, but an organization's security reviewer is asking whether another organization's data is *reachable at
all*. With a project per organization the answer is structural — there is no connection from organization A's
pool that can address organization B's rows, correct policy or not.

Cost was checked before deciding, and it is not the constraint: per-project billing is
compute-hours plus storage with scale-to-zero, so idle organizations cost storage only. Project *count*
is capped by plan (100 on Free/Launch, 1,000 on Scale), not priced per project.

### ✅ `T-02` — no `organization_id` column and no RLS inside an organization's database

Follows from `T-01` and reverses an earlier decision taken while a shared tier still existed.
Inside an organization's project there is exactly one organization, so an `organization_id` column is a constant and an
RLS policy compares that constant to itself. Both are ceremony that reads as protection.

What replaces it: an **`organization_identity` singleton table**, one row, so a detached backup is
self-describing. Everything else is scoped by `case_id` / `session_id`, exactly as `port.py`
already does.

> **Reinstate RLS only if a shared tier returns.** It is the right tool for that shape and the
> wrong one for this shape.

### ✅ `T-03` — credentials by reference; the control plane never stores a password

`organization_databases.credential_ref` holds the *name* of a secret, not the secret. A dump of the
control plane must not be sufficient to connect to any organization's data. The password is assembled
into a DSN at connect time from the platform secret store, and never lands in a row, a log line,
or an error message.

### 🚩 `T-04` — Clerk owns identity; the control plane stores only the link (join column open)

Reopened 2026-08-10 — **not going with `clerk_organization_id`.** Which join column replaces it
is undecided (a Clerk `user_id` mapped 1:1 to an organization, a self-minted `organization_id`
independent of Clerk, or something else). `organizations.clerk_organization_id` in the schema
table below and in `table2.md`'s control-plane section is a placeholder pending that call — do
not build against it.

What survives regardless of which column wins: no user records, no sessions, no mirrored roles
in the control plane — auth stays swappable by repointing one column, whichever column that is.

**Why auth is not per-organization:** at the login screen the organization is not yet known — that is what
logging in determines. Auth tables inside per-organization projects would require either probing every
organization's database for the email (slow, and it discloses which organization an address belongs to) or making
the user name their organization first (which discloses the client list). Identity is therefore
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

### ✅ `T-06` — `schema_version` per organization, because migrations fan out

The recurring cost of `T-01`: every schema change runs against N projects, and a partial failure
leaves version skew. `organization_databases.schema_version` makes *"who is behind?"* one query instead of
an incident.

🚩 **`T-11` — the fan-out runner does not exist.** Needs: ordered application, per-organization
transactionality, a resumable partial run, and a refusal to serve an organization whose version is behind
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

### ✅ `T-08` — per-organization pools, small and capped

Each project has its own connection limit, so N pools sized for one project will exhaust it.
Cap each organization's pool (≈5) and evict idle pools — the working set is *organizations active right now*, not
organizations that exist.

🚩 **`T-12` — eviction policy unspecified.** LRU with a ceiling is the obvious answer; it is not
written down or measured.

---

## Control-plane schema

Defined once, in `backend/store/migrations/control_plane/001_init.sql`, and **not restated here**
— the migration is the source of truth. Applied to project `Accai`. Shape:

| Table | Holds |
| ----- | ----- |
| `organizations` | one row per accounting organization; the Clerk join column (🚩 `T-04`, currently a `clerk_organization_id` placeholder), `status` |
| `organization_databases` | that organization's project id, region, `credential_ref`, `schema_version`, `status` |
| `provisioning_events` | append-only onboarding / migration log — source; the `status` columns are its projection |
| `schema_migrations` | the control plane's own version |

- ✅ **No RLS on the control plane.** Only the backend connects to it, and it is trusted. RLS
  belongs where organization data lives — and per `T-02`, that is now nowhere.
- ✅ **An organization's own end-clients are not here.** `client_id` (`database.md` B2 `client_metadata`)
  is the business being reconciled and lives inside the organization's project. Organization and client are
  different axes and the words are easy to collide — do not.

---

## Onboarding an organization

1. Create the Neon project (`POST /projects`, `https://console.neon.tech/api/v2`).
2. Apply the per-organization migrations; record `schema_version`.
3. Store the password in the secret store; put its *name* in `credential_ref`.
4. Insert `organizations` + `organization_databases`; append a `provisioning_events` row.
5. Flip `organization_databases.status` to `ready` — until then `routing.py` refuses to serve it.

✅ **`T-13` — built.** `backend/store/provision_organization.py` owns all 5 steps in order; `ready`
is flipped last, so a half-provisioned organization is never routable. Step 2's migrations now
exist too — `backend/store/migrations/organization/001_init.sql`, generated from `table2.md` and
smoke-tested against a real Postgres (23 tables, 5 views, FK/view ordering all resolve) — so
`create` now reaches `ready` end-to-end rather than stopping at `pending`.

---

## Flag index — open items only

| ID | Where | Open question |
| ---- | ----- | -------------- |
| `T-10` | `T-05` | which queue, once the worker is a separate process |
| `T-11` | `T-06` | the migration fan-out runner — ordering, resumability, refuse-if-behind |
| `T-12` | `T-08` | pool eviction policy and its ceiling |
| `T-14` | — | are `input/registry` / `input/tie_catalogue` ever organization-scoped? Today they are global (`dashboard.md § 1`, "not case-scoped"). An organization wanting its own tie taxonomy makes this a real design decision, not a path change |
| `T-04` | `T-04` | which column joins `organizations` to Clerk — not `clerk_organization_id`, replacement undecided |

"""routers/ — one module per `frontend/lib/api/*.ts` module.

The mirroring is deliberate and worth keeping: `lib/api/cases.ts` is the
specification of `routers/cases.py`, so a contract change has exactly two
files to edit and a reviewer can diff them side by side. When the two
disagree, `backend/store/schema/organization.sql` decides — both are projections of it.

Every router here is case-scoped and therefore tenant-scoped: each takes
`Tenant` from `deps.py`, which is the only place an organization is resolved.
Superseded disk-backed routes are archived and are not mounted by the app.
"""

from . import cases, chat, documents, files, jobs, legal, members, records, settings, signoff, webhooks, workspace

ALL = (cases.router, files.router, workspace.router, records.router,
       chat.router, jobs.router, documents.router, settings.router, signoff.router, members.router,
       legal.router, webhooks.router)

__all__ = ["ALL", "cases", "chat", "documents", "files", "legal", "members", "records",
           "settings", "signoff", "jobs", "webhooks", "workspace"]

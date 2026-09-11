"""routers/ — one module per `frontend/lib/api/*.ts` module.

The mirroring is deliberate and worth keeping: `lib/api/cases.ts` is the
specification of `routers/cases.py`, so a contract change has exactly two
files to edit and a reviewer can diff them side by side. When the two
disagree, `notes/table2.md` decides — both are projections of it.

Every router here is case-scoped and therefore tenant-scoped: each takes
`Tenant` from `deps.py`, which is the only place an organization is resolved.
The disk-backed routes that predate step D still live in `api.py`.
"""

from . import cases, chat, files, members, records, settings, webhooks, workspace

ALL = (cases.router, files.router, workspace.router, records.router,
       chat.router, settings.router, members.router, webhooks.router)

__all__ = ["ALL", "cases", "chat", "files", "members", "records", "settings",
           "webhooks", "workspace"]

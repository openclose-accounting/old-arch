"""backend/store — the Store port, its JSON-file adapter, and the Reference
registry.

This package is the seam that keeps the relational decision deferred
(`notes/agent-task.md` ①). Nothing in `backend/harness/orch/` may open a file or know
a path; everything above this layer names an *artifact*, never a location.

The engine is JSON files. The *schema* — artifact names, field names, bucket
placement, Reference shapes — is `notes/database.md` verbatim. Where the two
disagree, `database.md` wins and this adapter changes.
"""

from .layout import ARTIFACTS, ArtifactSpec, spec_for
from .port import BucketViolation, NotFound, Store, UnknownArtifact
from .refs import REF_TYPES, RESOLVERS, TAG_TYPES, Reference, resolve

__all__ = [
    "ARTIFACTS", "ArtifactSpec", "spec_for",
    "Store", "NotFound", "BucketViolation", "UnknownArtifact",
    "Reference", "REF_TYPES", "TAG_TYPES", "RESOLVERS", "resolve",
]

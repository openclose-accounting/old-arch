"""backend/store — the Store port, its JSON-file adapter, and the Reference
registry.

This package separates the application from storage. Nothing in
`backend/harness/orch/` may open a file or know
a path; everything above this layer names an *artifact*, never a location.

The engine is JSON files. The *schema* — artifact names, field names, bucket
placement, and reference shapes are defined by the storage layout. The JSON
adapter follows that contract and changes when the contract changes.
"""

from .layout import ARTIFACTS, ArtifactSpec, spec_for
from .port import BucketViolation, NotFound, Store, UnknownArtifact
from .refs import REF_TYPES, RESOLVERS, TAG_TYPES, Reference, resolve

__all__ = [
    "ARTIFACTS", "ArtifactSpec", "spec_for",
    "Store", "NotFound", "BucketViolation", "UnknownArtifact",
    "Reference", "REF_TYPES", "TAG_TYPES", "RESOLVERS", "resolve",
]

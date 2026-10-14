"""The canonical versioned legal document served by the client API.

The document lives under `docs/legal` so it is reviewable as a normal artifact
and can be linked from release notes. The acceptance table stores the document's
SHA-256 as well as its version. That means an old acceptance cannot silently
be treated as acceptance of changed text.
"""

from __future__ import annotations

import hashlib
from pathlib import Path


TERMS_VERSION = "2026-09-20.v1"
_TERMS_PATH = Path(__file__).resolve().parents[4] / "docs" / "legal" / "terms-of-use-v1.md"
# Hash the document's logical UTF-8 text, not the checkout's platform line
# endings. This keeps the same legal version stable across Windows and Linux
# deployments while returning the exact normalized text whose hash we record.
TERMS_TEXT = _TERMS_PATH.read_text(encoding="utf-8").replace("\r\n", "\n")
TERMS_SHA256 = hashlib.sha256(TERMS_TEXT.encode("utf-8")).hexdigest()


def terms_document() -> dict[str, str]:
    """Return the canonical terms text and its versioned content hash."""
    return {
        "version": TERMS_VERSION,
        "effective_date": "2026-09-20",
        "sha256": TERMS_SHA256,
        "markdown": TERMS_TEXT,
    }

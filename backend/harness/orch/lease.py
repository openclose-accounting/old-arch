"""Compatibility import for the shared lease policy."""

from store.lease import TURN_LEASE_SECONDS, lease_expired

__all__ = ["TURN_LEASE_SECONDS", "lease_expired"]

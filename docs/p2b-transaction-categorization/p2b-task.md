# p2b — Tasks / Open Questions

## Group naming: revisit if immutability is too rigid

Currently `group_name` must be taken verbatim from the input data — the agent cannot generate or invent it.

Watch for cases where input data has no clean parent label to use (e.g. flat arrays, anonymous subtotals, or keys that are machine-generated IDs). If this blocks valid groupings in practice, revisit whether to allow a fallback naming strategy while keeping the default immutable.

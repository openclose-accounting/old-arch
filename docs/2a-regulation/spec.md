# p2a — Tax Knowledge Pipeline

## Purpose

Provide the transaction categorization agent (p2b) with accurate, dated, authoritative tax rules so every categorization decision can cite a source and reflect the correct tax year's law.

Tax rules change frequently. This pipeline ensures the system exercises live judgement — not stale training-data knowledge.

---

## Core Problem

Three dimensions make tax knowledge hard for a generic RAG system:

- **Authority level** — IRS Pub 535 and IRC § 162 say similar things but the IRC wins if they conflict
- **Effective date** — bonus depreciation was 60% in 2024, 40% in 2025, 20% in 2026; wrong year = wrong answer
- **Entity/state scope** — same expense can be treated differently for a sole prop vs S-corp vs partnership, and state conformity varies

---

## Knowledge Sources

### Authority Hierarchy (highest to lowest)

```
Internal Revenue Code (IRC)
  └── Treasury Regulations (Treas. Reg.)
        └── Revenue Rulings / Revenue Procedures (Rev. Rul., Rev. Proc.)
              └── IRS Publications (Pub 535, Pub 946, etc.)
                    └── Tax Court / Circuit decisions
```

Higher authority always wins. Every retrieved chunk must carry its authority level so p2b can surface it.

### Primary Sources (free, IRS.gov)

| Source | Content | Refresh cadence |
|--------|---------|-----------------|
| IRS Publications | Plain-English rule summaries | Annual (Jan–Feb after tax year closes) |
| Revenue Procedures | Procedural IRS guidance | Weekly crawl |
| Revenue Rulings | IRS position on specific fact patterns | Weekly crawl |
| IRC sections | Statutory text | Event-driven (legislation) |
| Treasury Regulations | Authoritative interpretation | Event-driven |

### Structured Rules DB (hard-coded, versioned)

Bright-line rules that don't need RAG — deterministic lookups by tax year:

- Bonus depreciation % by year (100% → 80% → 60% → 40% → 20%)
- Section 179 limit + phase-out threshold
- Standard mileage rates (business, medical, charity)
- Meals deduction rate (50%; track any temporary changes)
- De minimis safe harbor thresholds ($2,500 / $5,000 with AFS)
- QBI deduction thresholds (§ 199A)
- SEP-IRA / Solo 401k contribution limits
- FICA / SE tax rates
- Per diem rates

These are stored as a versioned JSON structure keyed by tax year. Updated manually each year with a review step before filing season.

---

## Chunk Metadata Schema

Every ingested chunk carries:

```json
{
  "chunk_id": "pub535-ch4-s179-2024",
  "source": "IRS Publication 946",
  "section": "Chapter 4 — Section 179 Deduction",
  "authority_level": "publication",
  "tax_year_start": 2024,
  "tax_year_end": 2024,
  "entity_scope": ["sole_prop", "s_corp", "partnership", "individual"],
  "state_scope": "federal",
  "superseded_by": null,
  "plain_summary": "Section 179 allows immediate expensing of qualifying property up to $1,160,000 for tax year 2024, with phase-out beginning at $2,890,000."
}
```

`plain_summary` is generated at ingest time and improves retrieval for colloquial queries.

Old chunks are **never deleted** — marked `superseded_by: <newer_chunk_id>`. Required for amended returns and prior-year work.

---

## Retrieval Design

### Query Flow

Incoming query from p2b: a transaction context (payee, amount, description, entity type, tax year).

**Step 1 — Query decomposition:** rewrite into 2–3 targeted retrieval queries
```
"$2,234 to Comcast, entity: sole_prop, tax_year: 2024"
  → "internet expense business deductibility sole proprietor"
  → "Section 162 ordinary necessary expense communication"
  → "home internet personal business mixed use allocation"
```

**Step 2 — Hybrid retrieval:**
- Vector similarity on decomposed queries
- Hard metadata filters: `tax_year=2024`, `entity_scope contains sole_prop`
- Authority-weighted re-ranking: IRC chunk scores above Pub chunk for same topic

**Step 3 — Structured rules lookup:** check structured rules DB first for any bright-line numbers (limits, percentages, thresholds) before hitting the vector store

### Output Format

Every rule lookup returns:

```json
{
  "rule_summary": "Internet expense is deductible as ordinary and necessary business expense under IRC § 162. If line is shared personal/business, only the business-use portion is deductible.",
  "citation": "IRC § 162(a); IRS Pub 535 Ch. 11",
  "authority_level": "statute",
  "applicable_tax_year": 2024,
  "deductibility": "partial — business-use % only",
  "caveats": ["Requires allocation if shared with personal use", "Home office rules may apply"],
  "confidence": "high",
  "chunk_ids": ["irc-162a-2024", "pub535-ch11-internet-2024"]
}
```

---

## Ingestion Pipeline

```
Source crawl
    │
    ├── Detect changes (content hash diff — not just date)
    │
    ├── Chunk at semantic boundaries
    │   ├── IRC: by section/subsection
    │   ├── IRS Pubs: by h2/h3 heading
    │   └── Rev. Rulings: keep fact pattern + holding together
    │
    ├── Generate plain_summary per chunk (LLM call at ingest)
    │
    ├── Embed + upsert to vector store
    │   └── include all metadata fields for filtering
    │
    └── Mark superseded chunks (do not delete)
```

On any rule update, emit a `rules_updated` event with affected `chunk_ids`. p2b uses this to flag any prior decisions that cited those chunks as potentially stale.

---

## Interface to p2b

p2b calls p2a as a tool:

```python
lookup_tax_rule(
    description: str,        # human-readable transaction description
    entity_type: str,        # "sole_prop" | "s_corp" | "partnership" | "individual"
    tax_year: int,           # e.g. 2024
    state: str | None,       # e.g. "CA" — for state conformity lookups
) -> RuleLookupResult
```

p2b also has direct access to the structured rules DB for deterministic lookups (limits, rates, thresholds) without going through the vector store.

---

## Build Sequence

1. **Structured rules DB** — highest ROI, zero retrieval complexity, covers ~30% of decisions
2. **IRS Pub vector ingest + basic retrieval** — gets to ~70% coverage for common cases
3. **Tax-year metadata hard filtering** — non-negotiable before any production use
4. **Authority-level re-ranking + citation output** — required for auditability
5. **Weekly crawl + supersession tracking** — required before second tax season
6. **State conformity layer** — addback tables per state, post-MVP

---

## Non-Goals

- Not building a full tax research platform (no case law search, no practitioner alerts)
- Not replacing commercial tools like Checkpoint or CCH — can integrate as an upgrade tier later
- Not handling non-US tax jurisdictions in v1

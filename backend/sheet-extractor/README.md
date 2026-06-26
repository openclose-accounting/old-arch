# Sheet Extractor

Local extraction of structured data from accounting `.xlsx` sheets. No database, no
server, no frontend — drop a file in, get JSON out.

Architecture (three parts, see [`docs/design-sheet-extraction.md`](../../docs/design-sheet-extraction.md)):

```
extract(sheet) = execute( ai_schema( fidelity(sheet) ), fidelity(sheet) )
                 └ Part 3 ┘ └─ Part 2 ─┘ └ Part 1 ┘     └── Part 1 ──┘
```

- **Part 1 — fidelity read** (`part1_fidelity.py`): `.xlsx` → cell store, verbatim.
- **Part 2 — relationship schema** (`part2_prepass.py` + `part2_schema.py`): AI maps
  structure (ind var → de vars) from a values-free summary. Coordinates only.
- **Part 3 — execution** (`part3_execute.py`): interprets the schema, copies values,
  verifies totals. Code only.

Trust boundary: **AI decides where to look, code copies what's there.** The AI never
sees or emits a value.

## Quick start

```bash
make install                 # deps
cp .env.example .env         # then paste your API key into .env
#  -- edit run-config.txt: set `file`, `backend`, `sheet` --
make run                     # extract the file named in run-config.txt
```

Other commands: `make list` (test-log index), `make test`, `make help`.
Results land in `test-log/<id>.json`, indexed in `test-log/index.json`.

See [`docs/sheet-extractor/task.md`](../../docs/sheet-extractor/task.md) for status.

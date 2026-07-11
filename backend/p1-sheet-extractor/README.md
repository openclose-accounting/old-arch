# Sheet Extractor

Local extraction of structured data from accounting `.xlsx` sheets. No database, no
server, no frontend — drop a file in, get JSON out.

Architecture (three parts, see [`docs/p1-sheet-extractor/p1-design.md`](../../docs/p1-sheet-extractor/p1-design.md)):

```
extract(sheet) = execute( snapshot_schema( fidelity(sheet) ), fidelity(sheet) )
                  └ Part 3 ┘ └──── Part 2 ────┘ └ Part 1 ┘     └── Part 1 ──┘
```

- **Part 1 — fidelity read** (`part1_fidelity.py`): `.xlsx` → cell store, verbatim.
- **Part 2 — relationship schema** (`part2_snapshot.py`): one LLM call per sheet, given
  every populated cell's real value (plus merges/formulas), maps structure (ind var →
  de vars). See `docs.md` for the design note and working log.
- **Part 3 — execution** (`part3_execute.py`): interprets the schema, copies values,
  verifies totals. Code only.

Trust boundary: **AI decides where to look, code copies what's there.** The AI is shown
real cell values (Part 2's input), but its output is coordinates and labels only — it
never emits a value.

## Quick start

Full-pipeline running (config file, `make run`, etc.) now lives at the repo
root — see [`../../run-config.txt`](../../run-config.txt) and
[`../../Makefile`](../../Makefile). To run p1 in isolation instead:

```bash
pip install -r requirements.txt
cp ../../.env.example ../../.env   # then paste your API key into .env
python run.py mike-a.xlsx --backend openai   # bare filename resolves against repo-root input/
python run.py --list                         # show tests/output/r_* result folders
```

Every run calls an LLM (`--backend ai` or `--backend openai`) — there is no
no-API-key path. Results land in
`tests/output/r_<file-stem>/{1_fidelity,2_schema,3_result,4_clean}.json`.

See [`docs/p1-sheet-extractor/p1-task.md`](../../docs/p1-sheet-extractor/p1-task.md) for status.

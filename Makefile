.PHONY: test test-acceptance install clean help client-api client-web client seed pipeline worker

# `run` / `run-file` / `list` are gone with the disk pipeline CLI they drove.
# The root `run.py`, `run-config.txt` and `client_audit.py` are now under
# archive/root-disk-cli/: they ran p1/p2a2 through a `Workspace(cases_root=...)`
# and wrote `cases/<id>/p1|p2a2/`, which was the last thing in the repo that
# recreated the root `cases/` tree. `pipeline` below replaces them, on the
# database.

# Authored dev data (organization, user, cases, workbook bytes) straight into a
# tenant database. Nothing derived: derived rows come from running the pipeline.
seed:
	@python3 backend/store/seed_dev.py --organization $(or $(organization),organization-dev)

# p1 + p2a2 into a Store — database in, database out, no cases/ directory.
# REAL LLM SPEND: p1 makes one call per sheet. stage=p1|p2a2 to run just one.
#   make pipeline case=chua-a-2026-02 [organization=organization-dev] [stage=p1]
pipeline:
	@PYTHONPATH=backend python3 -m pipeline --case $(case) \
		--organization $(or $(organization),organization-dev) \
		$(if $(stage),--stage $(stage),)

test:
	@python3 backend/services/p1-sheet-extractor/tests/test_pipeline.py
	@python3 backend/services/p2a2-case-prep/tests/test_pipeline.py
	@python3 -m pytest backend/services/p3-reconciliation/tests/ -q
	@python3 -m pytest backend/harness/agents/tests/ -q
	@python3 -m pytest backend/store/tests -q
	@python3 -m pytest backend/pipeline/tests -q
	@python3 -m pytest backend/value_recon/tests -q
	@python3 -m pytest backend/harness/orch/tests -q -m "not acceptance"

# Real OpenAI spend, deliberately excluded from `make test`. There is currently NO
# acceptance test: the old one (a golden-case run against chua-a's tie ids and day
# residuals, via the archived `recon_adapter.live_worker`) was removed 2026-09-18
# with the tie world. Until a value-recon golden case is re-derived, this target
# collects nothing and pytest exits 5 — a loud "no tests ran", on purpose.
test-acceptance:
	@python3 -m pytest backend/harness/orch/tests -q -m acceptance

install:
	@pip install -r backend/services/p1-sheet-extractor/requirements.txt

# `--reload-dir` for each backend package this app actually imports, because the
# orch runs INSIDE this process (`embedded_worker.py`), not beside it. uvicorn's
# reloader watches the CWD, and the CWD here is `backend/services/client-api` — so
# every edit under `harness/`, `store/`, `pipeline/` or `contracts/` was invisible
# to it. The child process kept serving the modules it had imported at startup:
# a tool removed from the orch's catalogue was still being called hours later, and
# a fixed tool signature was still failing, with nothing in the logs to say why.
# Restarting by hand is not a fix — remembering to is the thing that fails.
client-api:
	cd backend/services/client-api && uvicorn clientapi.api:app --reload --port 8000 \
	  --reload-dir . \
	  --reload-dir ../../harness \
	  --reload-dir ../../store \
	  --reload-dir ../../pipeline \
	  --reload-dir ../../contracts

client-web:
	cd frontend && npm run dev

client:
	$(MAKE) -j2 client-api client-web

# The other half of write-then-enqueue. `POST /turns` returns 202 and the reply does
# not exist yet; nothing produced one until this existed, so the chat pane accepted
# messages and silently never answered. REAL LLM SPEND: one agent round per turn.
worker:
	python3 backend/harness/orch/worker.py --organization $(organization)

# The harness's own control-flow trace (`orch_trace`, B5) — one row per
# observe/read/action/gate/critic/dispatch/emit event, entity-tagged, printed
# chronologically and grouped by round. thread=<turn-id> narrows to one turn
# (the usual case — "check what happened on this one exchange"); omit it to
# print every thread in the session. Defaults to the sandbox (files); pass
# organization=<org-id> to read a real case off that organization's Postgres
# instead (the frontend's cases live there, not in sandbox/).
#   make audit case=case-001 session=session-4 thread=turn-003
#   make audit case=case-001 session=session-4 organization=org-01 full=1
audit:
	@python3 backend/harness/orch/run.py \
		$(if $(organization),--organization $(organization),--root $(or $(root),sandbox)) \
		--case $(case) audit --session $(session) \
		$(if $(thread),--thread $(thread),) $(if $(full),--full,)

# `reset-recon` is gone with the v1 disk session tree it cleared (reset_session.py
# is now under archive/backend/agents-legacy-v1/). Sessions live in the Store, so
# resetting one is the live loop's own subcommand — it takes a level, because
# "new chat" and "throw away the derived state" are different operations:
#   python3 backend/harness/orch/run.py reset --case <id> --level <session|state|derived>

clean:
	@rm -rf backend/services/p1-sheet-extractor/tests/output/r_* backend/services/p1-sheet-extractor/__pycache__ backend/services/p1-sheet-extractor/*/__pycache__
	@rm -rf backend/services/p3-reconciliation/__pycache__ backend/services/p3-reconciliation/*/__pycache__ backend/contracts/__pycache__
	@rm -rf __pycache__
	@echo "cleaned tests/output + pycache for p1. Nothing else to clean: the"
	@echo "  historical cases/ tree is now under archive/cases/, and the live"
	@echo "  system keeps sessions and artifacts in the Store, not on disk."

help:
	@echo "make seed [organization=id]   authored dev data into a tenant database"
	@echo "make pipeline case=<id>       p1 + p2a2 into the database (REAL LLM spend)"
	@echo "make test                     run all test suites (p2a, p3, p4 are archived under archive/backend/)"
	@echo "make install                  install dependencies"
	@echo "make clean                    remove tests/output results + caches"
	@echo "make client-api               run the client-api FastAPI server (localhost:8000)"
	@echo "make client-web               run the client Next.js dev server (localhost:3000)"
	@echo "make client                   run client-api + client-web together"
	@echo "make worker organization=<id> drain chat turns into replies (REAL LLM SPEND)"
	@echo ""
	@echo "The harness (a turn, an answer, a reset) is orch/run.py, on the database:"
	@echo "  python3 backend/harness/orch/run.py turn  --organization <org> --case <id> \"<text>\""
	@echo "  python3 backend/harness/orch/run.py reset --organization <org> --case <id> --level session"
	@echo ""
	@echo "Nothing writes to disk on either path: --organization uses Postgres,"
	@echo "and --root <dir> is the file adapter kept for hermetic tests and laptop dev."

.PHONY: run list test test-acceptance install clean help client-api client-web client reset-recon

# Edit run-config.txt (file / backend / sheet / process / client / year / entity / state),
# then: make run
run:
	@python3 run.py

# Override the config inline, e.g.  make run-file FILE=sales.xlsx PROCESS=p1,p2a2
run-file:
	@python3 run.py $(FILE) $(if $(PROCESS),--process $(PROCESS))

list:
	@python3 run.py --list

test:
	@python3 backend/services/p1-sheet-extractor/tests/test_pipeline.py
	@python3 backend/services/p2a2-case-prep/tests/test_pipeline.py
	@python3 -m pytest backend/services/p3-reconciliation/tests/ -q
	@python3 -m pytest backend/harness/agents/tests/ -q
	@python3 -m pytest backend/store/tests -q
	@python3 -m pytest backend/harness/orch/tests -q -m "not acceptance"

# Real OpenAI spend — one full turn against the golden case, asserted against
# tests/fixtures/golden/chua-a-2026-02/expected_manifest.json (agent-task.md ⑩.3).
# Deliberately excluded from `make test`.
test-acceptance:
	@python3 -m pytest backend/harness/orch/tests -q -m acceptance

install:
	@pip install -r backend/services/p1-sheet-extractor/requirements.txt

client-api:
	cd backend/services/client-api && uvicorn clientapi.api:app --reload --port 8000

client-web:
	cd frontend && npm run dev

client:
	$(MAKE) -j2 client-api client-web

# Archives cases/<id>/p3/ (every session-<N>/) -> p3-<ts>/ (p1/p2a2
# untouched) so a fresh `python3 backend/harness/agents/orchestrator.py` starts
# clean. For just clearing the chat while keeping ties/plan, use the "New
# chat" button in the UI instead (POST /recon/new-session — no wipe).
# Defaults to chua-a-2026-02 if case= is omitted.
reset-recon:
	@python3 backend/harness/agents/reset_session.py $(case)

clean:
	@rm -rf backend/services/p1-sheet-extractor/tests/output/r_* backend/services/p1-sheet-extractor/__pycache__ backend/services/p1-sheet-extractor/*/__pycache__
	@rm -rf backend/services/p3-reconciliation/__pycache__ backend/services/p3-reconciliation/*/__pycache__ backend/contracts/__pycache__
	@rm -rf __pycache__
	@echo "cleaned tests/output + pycache for p1. Historical cases/*/p3 and"
	@echo "  cases/*/p4 output is left in place — p3/p4 are archived and cannot"
	@echo "  regenerate it, and the client-api still serves it via /recon-legacy/*."

help:
	@echo "make run                      run the process(es) named in run-config.txt"
	@echo "make run-file FILE=x.xlsx [PROCESS=p1,p2a2]  override the config inline"
	@echo "make list                     list result folders for each stage"
	@echo "make test                     run all test suites (p2a, p3, p4 are archived under archive/backend/)"
	@echo "make install                  install dependencies"
	@echo "make clean                    remove tests/output results + caches"
	@echo "make client-api               run the client-api FastAPI server (localhost:8000)"
	@echo "make client-web               run the client Next.js dev server (localhost:3000)"
	@echo "make client                   run client-api + client-web together"
	@echo "make reset-recon [case=id]     archive cases/<id>/p3/ so a rerun starts clean (p1/p2a2 kept)"

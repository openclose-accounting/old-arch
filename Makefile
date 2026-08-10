.PHONY: run list test test-acceptance install clean help client-api client-web client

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
	@echo "make run                      run the process(es) named in run-config.txt"
	@echo "make run-file FILE=x.xlsx [PROCESS=p1,p2a2]  override the config inline"
	@echo "make list                     list result folders for each stage"
	@echo "make test                     run all test suites (p2a, p3, p4 are archived under archive/backend/)"
	@echo "make install                  install dependencies"
	@echo "make clean                    remove tests/output results + caches"
	@echo "make client-api               run the client-api FastAPI server (localhost:8000)"
	@echo "make client-web               run the client Next.js dev server (localhost:3000)"
	@echo "make client                   run client-api + client-web together"
	@echo "  (to reset a session: python3 backend/harness/orch/run.py reset --case <id> --level session)"

.PHONY: run list test install clean help

# Edit run-config.txt (file / backend / sheet / process / client / year / entity / state),
# then: make run
run:
	@python3 run.py

# Override the config inline, e.g.  make run-file FILE=sales.xlsx PROCESS=p1,p2a
run-file:
	@python3 run.py $(FILE) $(if $(PROCESS),--process $(PROCESS))

list:
	@python3 run.py --list

test:
	@python3 backend/p1-sheet-extractor/tests/test_pipeline.py
	@python3 backend/p2a-shape-board/tests/test_pipeline.py
	@python3 backend/p2a2-case-prep/tests/test_pipeline.py
	@python3 backend/p3-categorization/tests/test_pipeline.py
	@python3 -m pytest backend/p4-reconciliation/tests/test_pipeline.py -q

install:
	@pip install -r backend/p1-sheet-extractor/requirements.txt
	@pip install -r backend/p3-categorization/requirements.txt

clean:
	@rm -rf backend/p1-sheet-extractor/tests/output/r_* backend/p1-sheet-extractor/__pycache__ backend/p1-sheet-extractor/*/__pycache__
	@rm -rf backend/p2a-shape-board/tests/output/r_* backend/p2a-shape-board/__pycache__ backend/p2a-shape-board/*/__pycache__
	@rm -rf backend/p3-categorization/__pycache__ backend/p3-categorization/*/__pycache__
	@rm -rf backend/p4-reconciliation/__pycache__ backend/p4-reconciliation/*/__pycache__
	@rm -rf cases/*/p3 cases/*/p4
	@rm -rf __pycache__
	@echo "cleaned tests/output + pycache for p1, p2a, p3, p4 (+ p3/p4's cases/*/p3, cases/*/p4 output)"

help:
	@echo "make run                      run the process(es) named in run-config.txt"
	@echo "make run-file FILE=x.xlsx [PROCESS=p1,p2a]   override the config inline"
	@echo "make list                     list result folders for each stage"
	@echo "make test                     run all five test suites"
	@echo "make install                  install dependencies"
	@echo "make clean                    remove tests/output results + caches"

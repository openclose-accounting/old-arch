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
	@python3 backend/p2b-transaction-categorization/tests/test_pipeline.py

install:
	@pip install -r backend/p1-sheet-extractor/requirements.txt
	@pip install -r backend/p2b-transaction-categorization/requirements.txt

clean:
	@rm -rf backend/p1-sheet-extractor/tests/output/r_* backend/p1-sheet-extractor/tests/output_snapshot/r_* backend/p1-sheet-extractor/__pycache__ backend/p1-sheet-extractor/*/__pycache__
	@rm -rf backend/p2a-shape-board/tests/output/r_* backend/p2a-shape-board/__pycache__ backend/p2a-shape-board/*/__pycache__
	@rm -rf backend/p2b-transaction-categorization/tests/output/r_* backend/p2b-transaction-categorization/__pycache__ backend/p2b-transaction-categorization/*/__pycache__
	@rm -rf __pycache__
	@echo "cleaned tests/output + pycache for p1, p2a, p2b"

help:
	@echo "make run                      run the process(es) named in run-config.txt"
	@echo "make run-file FILE=x.xlsx [PROCESS=p1,p2a]   override the config inline"
	@echo "make list                     list result folders for each stage"
	@echo "make test                     run all three test suites"
	@echo "make install                  install dependencies"
	@echo "make clean                    remove tests/output results + caches"

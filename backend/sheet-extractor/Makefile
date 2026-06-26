.PHONY: run list test install clean help

# Edit run-config.txt (file / backend / sheet), then: make run
run:
	@python3 run.py

# Override the config inline, e.g.  make run-file FILE=sales.xlsx
run-file:
	@python3 run.py $(FILE)

list:
	@python3 run.py --list

test:
	@python3 tests/test_pipeline.py

install:
	@pip install -r requirements.txt

clean:
	@rm -rf tests/output/*.json __pycache__ */__pycache__
	@echo "cleaned tests/output + pycache"

help:
	@echo "make run            extract the file named in run-config.txt"
	@echo "make run-file FILE=x.xlsx   extract a specific file (in tests/input/)"
	@echo "make list           list result files in tests/output/"
	@echo "make test           run the test suite"
	@echo "make install        install dependencies"
	@echo "make clean          remove tests/output results + caches"

.PHONY: run test bench demo-drift verify

PYTHON ?= python

run:
	$(PYTHON) -m src.cli run

test:
	$(PYTHON) -m pytest -v

bench:
	$(PYTHON) -m src.cli bench

demo-drift:
	$(PYTHON) -m src.cli demo-drift

verify:
	$(PYTHON) -m src.cli verify $(RECEIPT)

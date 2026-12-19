.PHONY: build test lint clean

PYTHON ?= python3
RUFF ?= ruff
PYTEST ?= pytest
XVFB ?= $(shell command -v xvfb-run || true)

build:
	$(PYTHON) -m compileall -q src tests

test: build
	PYTHONPATH=src $(if $(XVFB),$(XVFB) -a,) $(PYTEST) -q

lint:
	$(RUFF) check src tests

clean:
	rm -rf .pytest_cache .ruff_cache build dist
	find src tests -type d -name __pycache__ -prune -exec rm -rf {} +

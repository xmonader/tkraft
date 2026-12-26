.PHONY: build test lint clean verify bench site

PYTHON ?= python3
RUFF ?= ruff
TESTS ?=
BENCH_ARGS ?=
XVFB ?= $(shell command -v xvfb-run || true)

build:
	$(PYTHON) -m compileall -q src tests examples scripts

test: build
	$(PYTHON) scripts/run_tests.py $(TESTS)

lint:
	$(RUFF) check src tests examples scripts

clean:
	rm -rf .pytest_cache .ruff_cache build dist *.egg-info src/*.egg-info
	find src tests examples scripts -type d -name __pycache__ -prune -exec rm -rf {} +

verify: build
	PYTHONPATH=src $(if $(XVFB),$(XVFB) -a,) $(PYTHON) scripts/verify.py

bench: build
	PYTHONPATH=src $(if $(XVFB),$(XVFB) -a,) $(PYTHON) scripts/bench.py $(BENCH_ARGS)

site:
	$(PYTHON) scripts/build_site.py build/site

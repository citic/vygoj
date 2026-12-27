include ../common/Makefile

LAYER=backend# Name of the layer in its release tags, e.g. backend-v0.1.0

# Python dependencies for pip install, each one with its major version. psutil measures the CPU and
# the memory of the computer, for the status of the backend
DEPS+=docker~=7.0 psutil~=7.0
PORT=9090# Port where the backend will listen for connections
RUNS=8# Solutions that the backend runs at the same time, in all its workers (src/run_slots.py)
WORKERS=2# Number of gunicorn workers
# Each worker has a thread more than RUNS: all the runs may land in the same worker, which still
# answers /status and rejects at once the runs beyond RUNS
THREADS=$(shell expr $(RUNS) + 1)
# Send the print() output of the backend to the error log
GUNICORN_FLAGS+=--capture-output
# Settings and hooks of gunicorn (make server and make service): a stop waits for the runs in
# progress, and the run log gets the start and stop events. The path is relative to src/
GUNICORN_FLAGS+=--config gunicorn_conf.py
TEST_DEPS=pytest~=9.0# Development tools, installed only by test, not needed to run the server
# Lint also checks the tests, but not the solutions of tests/cases, which are data
PYLINT_SRC+=$(wildcard tests/*.py)

.PHONY: all docker-check engine-rebuild test test-quick

all: debug

# The workers share RUNS slots of runs
run release server service: export VYGOJ_RUNS=$(RUNS)

# Gunicorn would start without Docker and its workers would fail in the background, so check it
# first. Without Docker, container.py prints a message and exits with status 4
server service: docker-check
docker-check: install
	$(ACT) && cd $(SRC) && python3 -c 'import container'

# make update also rebuilds the image of the engine, for the security updates of its packages
post-pull: engine-rebuild
engine-rebuild:
	$(MAKE) -C engine rebuild

# Run the tests of tests/ (configured in pytest.ini). Most of them run solutions in containers, so
# Docker must be running and the engine image built (make image). ARGS passes options to pytest,
# e.g. make test ARGS='-k Python -x'
test: docker-check $(VENV)/bin/pytest
	$(ACT) && python3 -m pytest $(ARGS)

# Run only the tests that need no Docker, in a few seconds
test-quick: $(VENV)/bin/pytest
	$(ACT) && python3 -m pytest -m 'not docker' $(ARGS)

# Pytest is installed the first time the tests run, so servers in production do not need it
$(VENV)/bin/pytest: | $(VENV)
	$(ACT) && pip install $(TEST_DEPS)

# Pylint reads the tests, which import pytest and the modules of src/ as pytest.ini does
pylint: export PYTHONPATH=$(SRC)
pylint: $(VENV)/bin/pytest

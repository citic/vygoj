# VygOJ backend (Flask code execution web service)

The backend is a REST service that receives a problem and a student's solution from the frontend,
compiles and runs the solution inside a disposable Docker container (the engine, see
`engine/CLAUDE.md`), compares outputs against the test cases, and returns an `ExecutionResult` as
JSON. It must assume that every submitted program is malicious.

## Layout

- `src/main.py`: Flask app and endpoints: `GET /status` (health and job count) and `POST /run`
  (JSON body with `problem`, which has the test cases of the professor, `solution`, which has the
  files and the test cases or the input of the student, and an optional `context` that is only
  logged). The problem carries the effective limits chosen by the frontend (`maxDuration`,
  `maxTotalDuration`, `maxOutputSize`); the backend clamps them to its own ranges in
  `execution.py`.
- `src/execution.py`: `Execution` class that drives one submission: static checks, container
  creation, file copy, compilation, test case runs, extra proofs (thread count, sanitizers,
  linting), and container removal. `LANGUAGE_DEFAULTS` holds the default main file (a solution may
  rename it), compiler, run command, and lint flags of each language (C, C++, Java, Python,
  Alecci). `FailedSolution` stops the run as soon as a verdict is known.
- `src/cpu_meter.py`: `CpuMeter`, the CPU time of each test case from `usage_usec` of the cgroup
  of the container (`/sys/fs/cgroup/cpu.stat`, which the solution cannot write), without the CPU
  of the commands around a test case, measured once per submission with an empty program.
- `src/run_log.py`: log of every submission received and its verdict (`data/log/log-*-runs.tsv`, a
  `vyg.TsvLog`), with the context the frontend sends (user, course, material, guid of its run).
  Document new columns and data fields in the "Run log" section of `design/readme.adoc`.
- `tests/`: automated tests with pytest (configured in `pytest.ini`), described in "Tests" of
  `design/readme.adoc`. `conftest.py` has the fixtures: `client` (Flask test client), `judge`
  (runs a solution through `/run` in a real container), and a temporary run log. `cases/` has a
  folder per scenario (`case.json` and the solution in each language) that `test_languages.py`
  runs in every language; the other modules test requests, units, diagnostics, limits, and attacks.

## Commands

The common `make` rules (root `CLAUDE.md`) serve the backend on `0.0.0.0:9090`. This `Makefile`
adds `docker` to `DEPS`, uses 8 single-threaded workers (which bound concurrent executions), and
appends `--capture-output` to `GUNICORN_FLAGS` so `print` output goes to `data/error.log`.
`make server` and `make service` first run `docker-check`, which imports `execution.py` to stop
before starting gunicorn without Docker.

The engine image must exist and Docker must be running before `/run` works
(`cd engine && make image`). Without Docker, `execution.py` logs that Docker is required and
exits with status 4 when it is imported (4 stops gunicorn instead of restarting its workers).
Quick check:

```sh
curl http://localhost:9090/status
```

Tests (pytest is installed in `.venv` the first time, never in production):

```sh
make test                    # all the tests; Docker running and the engine image built
make test-quick              # only the tests that need no Docker, in a second
make test ARGS='-k Alecci'   # options for pytest, e.g. select tests (-k) or stop at the first failure (-x)
```

`make lint` also checks the test modules, but not the solutions of `tests/cases/`, which are data.

## Rules

- Python style is in the root `CLAUDE.md`. Add type hints on new method parameters
  (`index0:int`), as existing code does.
- Prefer the `logging` module over `print` for new diagnostics; do not add more debug `print`
  banners.
- `make test` must pass after every change of the backend, the engine, or `common/vyg`. Add tests
  for new behavior: a folder in `tests/cases/` for a behavior of every language, a test that uses
  the `judge` fixture for one that needs a container, and a test without it for validation and
  logic. Generate large data in the test (`'x' * size`), never store it in files. A known weakness
  that is not fixed yet gets a test marked `xfail` with its reason (or an `xfail` entry in its
  `case.json`); when the weakness is fixed, the test passes, pytest fails it, and the mark is
  removed.
- Tests must not leave containers (the `judge` fixture checks it), nor write in `data/` (the run log
  goes to a temporary folder). Do not run the backend server while testing in the same computer.

## Security

Running untrusted code is the core risk of the whole system. Every change must preserve or
improve isolation, and must never let a submission crash or exhaust the backend host.

- Untrusted code runs only inside an engine container, never on the host, and never as root.
- Container limits: keep `network_disabled=True` and `mem_limit`; prefer adding (not removing)
  limits such as `pids_limit`, `nano_cpus`, `ulimits`, `cap_drop=['ALL']`,
  `security_opt=['no-new-privileges']`, and read-only file systems with a small writable tmpfs.
  Never pass `privileged=True`. `put_archive` cannot write into a tmpfs, so `/home/student` stays
  on the container's writable layer (bounded by the `fsize` ulimit).
- Every command run in the container goes through `_run_in_container(argv, timeout)`: `argv` is a
  list (never a shell string), it always gets a timeout, and its output is capped before
  decoding (`MAX_OUTPUT_BYTES`, or the expected output of a test case and `MAX_OUTPUT_BYTES` more).
- Never interpolate student-controlled data (code, test input, file names, language names) into
  shell commands. Write data to files copied with `put_archive`, use fixed file names or the
  names of solution files that `vyg.solution_files_error()` checked, and accept only whitelisted
  values (e.g. languages in `LANGUAGE_DEFAULTS`, tools `asan`/`tsan`/`ubsan`).
- Validate the `/run` request: correct `Content-Type`, required fields, types, and size limits for
  code and test cases. Reject anything else with a 4xx status, never a 500 with a traceback.
- Always remove containers in `finally`, even on errors, so they do not pile up.
- The backend should not be reachable from the Internet; only the frontend calls it. Do not add
  endpoints that execute arbitrary commands or expose Docker.

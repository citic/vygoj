# VygOJ: Vygotsky Online Judge

An educational online programming judge with emphasis on concurrent programming. It is made of
independent processes that communicate through HTTP/JSON. Each layer has its own `CLAUDE.md`
with its specific layout, commands, and rules; this file holds what is common to all of them.

| Layer | Folder | Stack |
|---|---|---|
| Frontend (web application, server side) | `frontend/` | Python, Flask, Jinja2 |
| Frontend client | `frontend/static/` | Vanilla HTML, CSS, JavaScript |
| Backend (code execution web service) | `backend/` | Python, Flask, `docker` SDK |
| Engine (isolated execution environment) | `backend/engine/` | Docker image (Debian) |
| Language server (suggestions of the code editor) | `frontend/langserv/` | Python, Flask, `flask-sock`, Docker |

Flow: the browser talks to the frontend; the frontend sends a problem and a solution to a backend
(`BACKENDS` in `frontend/config/config.py`, port 9090 by default); the backend runs the solution
inside a disposable engine container and returns an `ExecutionResult`. The code editor of the
problem page connects with a WebSocket to a language server (`LANG_SERVERS`, port 7070 by
default), which runs a language server such as `clangd` in a container for each editor (see
`frontend/langserv/design/readme.adoc`). Other folders: `common/`
(shared `Makefile` and `vyg` Python package), `docs/` (analysis and design, in Spanish), and `tools/`
(JSON Schemas of the files of course repos, `tools/schemas/readme.adoc`, and `tools/check_repo.py`,
which checks a repo with them: `make check-repo REPO=folder` in `frontend/`).

## Development phase

VygOJ is in development (frontend and backend are in version 0.x.y), and no course uses it now.
The owner controls every frontend and backend in production and updates them together, so:

- Do not keep backward compatibility: change the HTTP/JSON protocol, the shared model, the
  database schema, stored data, and file formats as needed, and remove old formats and code paths
  instead of supporting both. Mention the changes that need a coordinated deploy or a database
  migration when reporting.
- This section stays until the owner announces that VygOJ is in production; then replace it with
  rules to keep compatibility.

## Language

- All source code, identifiers, comments, docstrings, log messages, UI text, and commit messages
  are written in English, even when the conversation with Claude is in Spanish or another
  language.
- Existing documents keep their language: `docs/*.es.adoc` are in Spanish.

## Shared model

- The `vyg` package in `common/vyg/` holds the data model shared by frontend and backend
  (`Problem`, `TestCase`, `Status`, `ExecutionResult`...), and `TsvLog`, the writer of their logs
  (the activity log of the frontend and the run log of the backend). `make deps` installs it in editable mode
  (`pip install -e ../common`) into the `.venv` of each layer, so a change affects both layers
  without reinstalling. Keep it free of Flask-specific code, file loading, and rendering (the
  frontend loads problems from disk in `frontend/src/problems/problem_loader.py`), and declare its
  own dependencies in `common/pyproject.toml`.
- Each class lives in its own module named in `snake_case` (`execution_result.py` holds
  `ExecutionResult`). Test cases are the exception: `testcase.py` and `testcase_result.py` avoid
  the `test_*.py` pattern of pytest, and their classes set `__test__ = False`. Constants and
  enumerations (`Status`) are in `constants.py` and helper functions in `utils.py`.
  `vyg/__init__.py` re-exports the public names, so layers write `vyg.Problem`. Add new public
  names there and to `__all__`.
- `frontend/static/js/vyg.js` mirrors that model on the client. Keep the three in sync: `Status`
  values and the fields of the model cross the HTTP boundary, so change them in the three at once.
- Objects travel as compact JSON (`vyg.to_json()`), with the attribute names as keys and empty
  values omitted (readers use the same defaults). Texts travel as JSON strings, which carry any
  Unicode character; do not encode them again (e.g. base64).
- Fields have one name in snake case everywhere: the files of course repos (`max_duration`,
  `creation_date`), the attributes of `vyg`, the keys of JSON, also the ones of other answers of
  the frontend to its pages, and the properties of the objects of `vyg.js`, which keep the names
  of the JSON. So do the values of enumerations that travel (`Status.RUNTIME_ERROR` is
  `runtime_error`). The names of external protocols keep theirs (e.g. LSP).

## Commands and testing

The Python layers include `common/Makefile`, so these rules work in `frontend/`, `backend/`, and
`frontend/langserv/`
(ports and extra rules are in each layer's `CLAUDE.md`):

```sh
make install   # create .venv and pip install the dependencies listed in DEPS
make           # debug server (FLASK_DEBUG=1 flask run)
make release   # run src/main.py without debug
make server    # gunicorn daemon, logs and pid file in data/
make service   # gunicorn in the foreground, for systemd (vygoj-*.service of the layer)
make stop      # stop the gunicorn daemon started by make server
make deps      # reinstall Python dependencies into .venv
make update    # git pull --ff-only, then post-pull: deps, and the rebuild of the layer's image
make lint      # Pylint on src/ and common/vyg/ (installs pylint into .venv the first time)
make version   # show the version of the layer; PART=major|minor|patch releases one, only in main
make clean     # remove .venv
```

The `Makefile` of the root folder is for development: it runs those rules in the three layers.
`make` starts the three debug servers at once, `make install` also runs `make config`
(`common/make_config.py`, which adds the missing secrets to the `config/config.py` of the
frontend and the language server, the same `LANG_SERVER_SECRET` in both), `make image`,
`make rebuild`, and `make remove-images` handle the Docker images of the engine and the language
server (rules of `common/docker.mk`), `make test` runs the tests of the layers of `TEST_LAYERS`
(the backend and the frontend; add the language server when it has tests), and `make update`
pulls the code and rebuilds them. In
production each layer runs on its own, with a user of its own, as a systemd service
(`vygoj-<layer>.service` in its folder, running section of `readme.adoc` and production section
of `design/readme.adoc`).

- `make lint` must pass with no messages. Its configuration is shared in `common/pylintrc`; fix the
  code rather than disabling a check, and when a disable is justified, put it on the line with a
  comment explaining why (e.g. `# pylint: disable=broad-exception-caught`). The code supports
  Python 3.10 or newer, and Pylint checks it for that version (`py-version`), whatever Python runs
  it.

- The `Makefile` rules run without `sudo`, with the user of each layer, and never install packages
  of the system (Docker, PostgreSQL, Apache...). The "Dependencies" section of the root
  `readme.adoc` gives those commands for each family of distributions (Debian, Fedora/RHEL, Arch)
  and macOS; update every family when adding a system dependency.
- Add Python dependencies to `DEPS` in the layer's `Makefile` (there are no requirements files),
  then run `make deps`. Fix only their major version with `~=`, so they get the fixes of their
  authors, but a new major version, which may break the code, needs a manual update:
  `flask~=3.0` is `>=3.0,<4`. Packages in version 0.x may break in any minor version, so fix their
  minor version too: `nh3~=0.3.0` is `>=0.3.0,<0.4`. Do not use `<` or `>` in `DEPS`: the shell
  would read them as redirections.
- Run only the tests related to a change by default: the whole suite takes long, and drains the
  battery and overheats the laptop of the developer. Choose the test files by the modules,
  templates, scripts, and styles changed, and by what uses them, and pass them to pytest, e.g.
  `make test ARGS='tests/test_drafts.py tests/browser/test_problem_page.py'` in `frontend/`. Run
  the whole suite (`make test` without `ARGS`) only when the developer asks for it, e.g. "I accept
  the plan, and run all the tests", or when the change affects practically all of it. When a
  finished change did not run all the tests, say so at the end of the report: which ones ran, their
  result, and that the whole suite is pending.
- The backend has automated tests (`make test` in `backend/` or in the root folder, with Docker
  running and the engine image built; `make test-quick` runs the ones that need no Docker). Run
  the related ones after changing the backend, its engine, or the shared `vyg` package, and add
  tests for new behavior and fixed errors (see "Tests" in `backend/design/readme.adoc`).
- The frontend has automated tests too (`make test` in `frontend/` or in the root folder, with
  PostgreSQL running; `make test-quick` runs the ones that need no database nor browser). They
  make a temporary database and data folder, answer the runs with a fake backend, and open the
  pages in a headless browser with Playwright, a tool of development only (`make test-browser`).
  Run the related ones after changing the frontend, its templates, its scripts, its migrations, or
  the shared `vyg` package, and add tests for new behavior and fixed errors (see
  `frontend/tests/readme.adoc`). The language server has no automated tests yet. To test end to end: build the images of the engine
  and the language server (`make image` in the root folder, Docker running), start the three
  debug servers (`make` in the root folder, or `make` in each layer), and run a problem from its
  page in the browser.
  Report which of these steps were actually run, and the result of the tests.

## Workflow

- Before changing the code, make a plan and confirm it with the developer; apply it only after
  their approval.
- Ask questions in the same language that the developer used in the prompt.
- Ask the developer before applying important design decisions to the code: changes to the
  architecture, the HTTP/JSON protocol, the shared model, the database schema, file formats or
  the layout of stored data, and new dependencies. Propose the options with a recommendation, and
  wait for the answer.
- Leave changes in the working directory, without committing them, unless the prompt asks for a
  commit.
- Never change the `VERSION` file of a layer in a change: versions are released in `main` with
  `make version PART=...`, only when the developer asks (see "Versions" in `design/readme.adoc`).

## Coding conventions

- Apply good programming practices: small cohesive functions and classes, meaningful names, no
  duplicated logic, clarity over cleverness. Do not add dependencies for what the standard library
  or the existing stack already does.
- Python: PEP 8 and the existing style: 4-space indentation, lines up to 100 characters,
  `""" Docstrings with surrounding spaces """` on every module, class, and function, and short
  comments explaining *why* before non-obvious statements.
- Command-line scripts have a single exit point: functions return or raise exceptions, never call
  `sys.exit()`; `main()` returns the exit status (0 on success) and only the entry point calls
  `sys.exit(main())`, so the shell and make know whether the script failed.
- The end of a name tells the kind of identifier that it holds, in code, database, logs, and docs:
  - `_id` (and the `id` columns): the integer keys of the rows of the database: the primary key
    `id` of a table and the foreign keys, parameters, and log fields that point to it (`user_id`,
    `section_id`).
  - `_guid` (and the `guid` columns): random global unique identifiers, made without the database,
    e.g. the `guid` of each event of the logs, and `run_guid`, the one of a run event, which joins
    the activity log of the frontend with the run log of the backend.
  - `_code`: unique codes that are not keys of the database, e.g. `section_code` (`2026b11002`)
    and `campus_code`.
  - `_hash`: hashes, and the functions that return them, e.g. `code_hash`, `password_hash`, and
    `submission_hash()`.

  Other identifiers take other names: the `name` of courses and problems, `username`, and the
  commits of git (`course_commit`), which keep the name of git though they are hashes. Names of
  external protocols and APIs keep theirs (the `client_id` of OpenID Connect, the exec ids of
  Docker, the `id` of JSON-RPC).
- Mark pending work with `TODO(<user>): ...`.
- Match the style of the surrounding code; review a few neighboring files before writing new code.

## Security

This system receives code and input from untrusted users. Security always comes first; avoid code
that enables attacks or system crashes.

- Treat all external data as untrusted: HTTP requests, submitted code, test cases, course repos,
  `localStorage`. Validate types and bound sizes before using it.
- Parse the JSON of other processes with `vyg.from_json()`, which rejects values nested more than
  `vyg.MAX_JSON_DEPTH` levels: Python 3.15 parses any depth, and copying, comparing, or walking
  such a value recursively fails. The frontend parses request bodies with it (`app.json`).
- Never build shell commands, SQL, file paths, or HTML by concatenating untrusted data.
- Every network call, subprocess, and container command must have a timeout. Avoid unbounded
  loops, recursion, memory, or output driven by user input (denial of service).
- Handle errors so one failing request cannot crash a server; log details, but never show stack
  traces, secrets, or host paths to users.
- Never commit secrets or local data: `config/config.py`, `config.json`, `data/`, `vygdata/`,
  `.venv/`, logs (see `.gitignore`).
- Prefer adding restrictions over removing them; when a change weakens a security control,
  say so explicitly and explain why.

## Documentation

- Each layer (and the root folder) has two documents. Its `readme.adoc` is the analysis, for end
  users (IT administrators, directors, professors, and students): what it offers, and how to
  install, configure, run, stop, and update it, in plain language. Its `design/readme.adoc` is the
  design, for developers: how it works, data formats, protocols, security controls, and design
  decisions, with diagrams. Diagrams are Mermaid files (`.mmd`) next to the document that shows
  them in a `[mermaid]` block with `include::`, followed by a link to the `.mmd` file (GitHub
  does not render them in AsciiDoc yet), or SVG files for the kinds of diagrams that Mermaid does
  not draw, such as UML component diagrams. The diagrams of the root `readme.adoc` are in
  `docs/img/`.
- The automated tests of a layer may have a third document for developers, `tests/readme.adoc`
  (the frontend): how to run them, what they need, their fixtures, and how to add tests. Its
  `design/readme.adoc` points to it.
- When a change alters documented behavior, update the affected documentation in the same change:
  docstrings and comments of the modified code, the layer's `readme.adoc` and
  `design/readme.adoc`, and the root ones if commands, setup, or architecture change.
- Only update what the change makes inaccurate; do not rewrite unrelated sections.
- Keep each document in its existing language and AsciiDoc style.
- If a change contradicts `docs/analysis.es.adoc` or `docs/design.es.adoc`, point it out instead
  of silently editing them.
- Mention the documentation files that were updated when reporting the change.

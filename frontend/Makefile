all: debug
dev: node_modules

include ../common/Makefile

LAYER=frontend# Name of the layer in its release tags, e.g. frontend-v0.2.0

# Submissions wait for a backend, so threads keep the frontend responsive meanwhile
THREADS=16# Number of threads per gunicorn worker, less than MAX_CONNECTIONS of src/db.py by 2
# Settings and hooks of gunicorn (make server and make service): a stop waits for the runs in
# progress, and logs the stop event. The path is relative to src/, where gunicorn runs
GUNICORN_FLAGS+=--config gunicorn_conf.py

# Each dependency accepts the updates of its current major version (e.g. ~=3.0 is >=3.0,<4), which
# fix bugs and security issues; a new major version may break the code, so it is updated by hand.
# Packages in version 0.x may break in any minor version, so their minor version is fixed too.
# WTForms comes with flask-wtf, but the forms need 3.3 at least (SelectChoice, forms.py). urllib3
# comes with requests, and backends.py imports its errors to tell the runs that reached no backend.
# Pillow writes the avatars in AVIF, and 12 is its last version for Python 3.10
DEPS+=authlib~=1.0 flask-babel~=4.0 flask-migrate~=4.0 flask-squeeze~=5.0 flask-sqlalchemy~=3.0 \
    flask-talisman~=1.0 flask-wtf~=1.0 markdown~=3.0 nh3~=0.3.0 pillow~=12.0 psycopg~=3.0 \
    psycopg-binary~=3.0 pyyaml~=6.0 requests~=2.0 urllib3~=2.0 wtforms~=3.3

# Create and update the tables of the database before running the web app or creating an
# administrator. It runs once, before gunicorn starts its workers, which would otherwise change the
# same tables at the same time and fail
run release server service admin activity grades: database

# The servers show the interface in the languages of translations/, compiled from their .po files
run release server service: translations

# Compare the limits of the runs of the backends with config.py before the servers start
# (manage.py check-backends): the errors and warnings go to the standard error, and to the Reports
# page of the administrators until the next start. The servers start anyway
run release server service: backends-check

# Folder with a subfolder for each language of the interface, e.g. translations/es/LC_MESSAGES
TRANSLATIONS=translations

# Development tools, installed only by the rules of the tests, never needed to run the server:
# pytest, Playwright with its plugin of pytest, which drive a browser (tests/browser/), and
# jsonschema, which checks the schemas of tools/schemas/ and course repos with them (check-repo),
# with referencing, which resolves the references between them. TEST_TOOLS keeps the list installed
TEST_DEPS=pytest~=9.0 pytest-playwright~=0.10.0 playwright~=1.0 jsonschema~=4.0 \
	referencing~=0.37.0
TEST_TOOLS=$(VENV)/test-deps.txt
# Browser of the tests, which Playwright downloads to a cache of the user, once. Where Playwright
# has none (e.g. macOS 13), the tests use the Google Chrome of the system
TEST_BROWSER=chromium
# Tools for course repos, which use the modules of src/
TOOLS=../tools
# Lint also checks the tests and those tools
PYLINT_SRC+=$(wildcard tests/*.py tests/browser/*.py $(TOOLS)/*.py)

.PHONY: activity admin backends-check browser check-repo config database grades lint-static \
	migration pull test test-browser test-quick translations update-translations

# Add the missing secrets to config/config.py with random values (common/make_config.py), so the
# servers start with the minimal security. It never changes the settings that the file has
install: config
config:
	$(PY) $(SHARED)/make_config.py frontend

# Ask the backends of BACKENDS for their status and compare their limits with config.py. A backend
# that does not answer takes up to 10 seconds
backends-check: install
	$(ACT) && cd $(SRC) && python manage.py check-backends

# Apply the migrations of migrations/ that the database lacks, in order. A new database gets every
# table; one up to date is not changed
database: install
	$(ACT) && cd $(SRC) && flask --app main db upgrade

# Write the migration of the changes of the models to the database (db.Model classes), for
# developers: make migration MSG="add the email of users". Review it before committing it with the
# models (see Database in design/readme.adoc)
migration: install
	@test -n "$(MSG)" || { echo 'Usage: make migration MSG="what the migration changes"'; exit 2; }
	$(ACT) && cd $(SRC) && flask --app main db migrate -m "$(MSG)"

# Create an administrator, or reset the password of a user and make it administrator. Optional
# username: make admin ADMIN=name (not USER, which make takes from the environment)
admin: install
	$(ACT) && cd $(SRC) && python manage.py admin $(ADMIN)

# Clone or pull a professor repo now, in the foreground, as its button in the web does:
# make pull REPO=username/repo. A local origin needs FLASK_DEBUG, which this rule never sets:
# FLASK_DEBUG=1 make pull REPO=ann/pexercises (see "Local origins" in design/readme.adoc)
pull: install
	@case "$(REPO)" in */*) ;; *) echo 'Usage: make pull REPO=username/repo'; exit 2;; esac
	$(ACT) && cd $(SRC) && repo='$(REPO)' && python manage.py pull "$${repo%/*}" "$${repo##*/}"

# Count the activity of the users and make the history of the grades of the students again from the
# activity log (manage.py activity), which the pages of the users show: once, for the log of the
# versions that did not count it, and after changing TIME_ZONE. What the users do while it reads the
# log may be left out, so stop the servers first
activity: install
	$(ACT) && cd $(SRC) && python manage.py activity

# Calculate the grades of the students in all the sections again (manage.py grades), which the units
# of their degrees and themselves see: once, for the sections of the versions that did not store them,
# or if a request failed after changing one. It may run while the servers do
grades: install
	$(ACT) && cd $(SRC) && python manage.py grades

# Check the files of a course repo in this computer with the schemas of tools/schemas/, also the
# ones not committed yet: make check-repo REPO=~/dev/pexercises. It writes the errors, and fails if
# there are any (see "Validators" in tools/schemas/readme.adoc)
check-repo: $(TEST_TOOLS)
	@test -n "$(REPO)" || { echo 'Usage: make check-repo REPO=folder'; exit 2; }
	@$(ACT) && PYTHONPATH=$(SRC) python3 $(TOOLS)/check_repo.py '$(REPO)'

# Compile the translations (.po files) to the .mo files that the servers read
translations: install
	$(ACT) && pybabel compile -d $(TRANSLATIONS)

# Collect the texts of the interface marked with _() in the files of babel.cfg into messages.pot,
# and add the new texts to the .po file of every language, ready to be translated. The .po files
# keep their POT-Creation-Date, so branches that run this rule do not conflict on that date when
# they are merged (git tells when their texts changed)
update-translations: install
	$(ACT) && pybabel extract -F babel.cfg -k lazy_gettext -k lazy_ngettext:1,2 \
		-o $(TRANSLATIONS)/messages.pot --no-location --sort-output . \
		&& pybabel update -i $(TRANSLATIONS)/messages.pot \
		-d $(TRANSLATIONS) --no-fuzzy-matching --ignore-pot-creation-date

# Run the tests of tests/ (configured in pytest.ini, see tests/readme.adoc), also the ones of the
# client in a browser (tests/browser/). Most of them use a temporary database that they create in
# the PostgreSQL server of VYGOJ_TEST_DATABASE (this computer by default) and drop at the end, and
# a temporary data folder: they never touch the database nor the DATA_FOLDER of config/config.py.
# ARGS passes options to pytest, e.g. make test ARGS='-k login -x'
test: translations $(TEST_TOOLS) browser
	$(ACT) && python3 -m pytest $(ARGS)

# Run only the tests that need no database nor browser, in a few seconds
test-quick: translations $(TEST_TOOLS)
	$(ACT) && python3 -m pytest -m 'not database and not browser' $(ARGS)

# Run only the tests of the client in a browser. ARGS='--headed --slowmo 500' shows the browser
test-browser: translations $(TEST_TOOLS) browser
	$(ACT) && python3 -m pytest tests/browser $(ARGS)

# The tools of the tests are installed the first time they run, so servers in production do not
# need them, and again after a change of the Makefile, e.g. a new tool in TEST_DEPS
$(TEST_TOOLS): Makefile | $(VENV)
	$(ACT) && pip install $(TEST_DEPS)
	echo '$(TEST_DEPS)' > $@

# Download the browser of the tests if it is missing or old. Its failure does not stop the tests,
# which use the Google Chrome of the system then, or are skipped without browser
browser: $(TEST_TOOLS)
	@$(ACT) && playwright install $(TEST_BROWSER) || echo 'Playwright has no' \
		'$(TEST_BROWSER) for this system: the browser tests use the Google Chrome installed, if any'

# Pylint reads the tests, which import pytest, Playwright, the modules of src/, the helpers of
# tests/, and the tools for course repos, as pytest.ini does
pylint: export PYTHONPATH=$(SRC):tests:$(TOOLS)
pylint: $(TEST_TOOLS)

node_modules:
	npm i

# Lint the client code in static/ besides the Python code (pylint rule of the common Makefile)
lint: lint-static

# Stylelint runs even if ESLint fails, so one run reports the problems of both, and the rule fails
# if any of them fails
lint-static: node_modules
	npx eslint static/js; status=$$?; npx stylelint 'static/css/**/*.css' || status=1; exit $$status

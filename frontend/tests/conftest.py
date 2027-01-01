""" Fixtures shared by the tests of the frontend. Tests send requests to the Flask application with
its test client, in the same process, without starting a server. The frontend reads the settings of
the tests (VYGOJ_CONFIG), never config/config.py: a temporary PostgreSQL database, made when the
first test needs it and dropped at the end, and a data folder of its own for each test. A test that
uses the database is marked as database, and skipped if PostgreSQL is not running; make test-quick
skips them. Backends are never contacted: the backend fixture answers the runs. See
tests/readme.adoc """
import datetime
import functools
import os
import secrets
import shutil
import subprocess
import sys
import tempfile

import pytest
import sqlalchemy
from werkzeug.security import generate_password_hash

import support

# PostgreSQL server where the tests make their database, as an SQLAlchemy URI. By default, the
# server of this computer with the user of the system, as the default of config/defaults.py
SERVER_URI = os.environ.get('VYGOJ_TEST_DATABASE', 'postgresql+psycopg:///postgres')
SOURCE_FOLDER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src')
# Folder of this run of the tests, with the configuration file of the frontend, removed at the end
TEST_FOLDER = tempfile.mkdtemp(prefix='vygoj-tests-')
DATABASE_NAME = f'vygoj_test_{secrets.token_hex(6)}'
DATABASE_URI = sqlalchemy.make_url(SERVER_URI).set(database=DATABASE_NAME)
# Seconds that a migration of the database may take, and that a test waits for a lock of a table
MIGRATION_TIMEOUT = 120
LOCK_TIMEOUT = '10s'

# Settings of the frontend in the tests. Runs never reach a backend, nor the editor a language
# server: the .invalid domain never exists
SETTINGS = {
    'SECRET_KEY': secrets.token_hex(32),
    'SQLALCHEMY_DATABASE_URI': DATABASE_URI.render_as_string(hide_password=False),
    'DATA_FOLDER': os.path.join(TEST_FOLDER, 'data'),
    'BACKENDS': ['http://backend.invalid:9090'],
    'LANG_SERVERS': ['ws://langserv.invalid:7070'],
    'LANG_SERVER_SECRET': secrets.token_hex(32),
    # Statements and pages may show the files of any host under this domain, which never exists
    'MEDIA_HOSTS': ['*.media.invalid'],
    # The free space of the computer of the tests does not matter, except in the tests of a low
    # disk, which raise it
    'DATA_FOLDER_MIN_FREE': 1,
}
CONFIG_FILE = os.path.join(TEST_FOLDER, 'config.py')

def write_config(path: str, settings: dict):
    """ Write a configuration file of the frontend with the settings, readable only by this user,
    because it has the secrets """
    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w',
            encoding='utf-8') as file:
        file.writelines(f'{name} = {value!r}\n' for name, value in settings.items())

write_config(CONFIG_FILE, SETTINGS)
# The frontend and the processes it starts (e.g. manage.py, flask db) read this file
os.environ['VYGOJ_CONFIG'] = CONFIG_FILE
# Git runs without the git config of the developer, e.g. commits signed with a key that asks for
# its passphrase would stop the tests
os.environ['GIT_CONFIG_GLOBAL'] = os.devnull
os.environ['GIT_CONFIG_NOSYSTEM'] = '1'

# pylint: disable=wrong-import-position
import main
import activity_log
import backends
import sso
import users
from content.material_cache import MaterialCache
from courses.course_controller import CourseController
from db import db
from problems import problem_controller, problem_version
from resumes.resume import Resume
from units.institution_request import InstitutionRequest
# pylint: enable=wrong-import-position

app = main.app
app.test_client_class = support.Client
# The tests take the samples of the backends when they need them (the first request that needs one
# takes it), without the thread that takes them in the servers
app.before_request_funcs[None].remove(main.start_sampler)

# The tests of the client in a browser (browser/) need Playwright, which make test installs
try:
    import playwright # pylint: disable=unused-import
except ImportError:
    collect_ignore = ['browser']

def pytest_unconfigure():
    """ Remove the folder of this run of the tests """
    shutil.rmtree(TEST_FOLDER, ignore_errors=True)

# Database -----------------------------------------------------------------------------------------

@functools.cache
def postgresql_error() -> str | None:
    """ Return why the PostgreSQL server of the tests cannot be used, or None if it can. Asked once
    per test session """
    engine = sqlalchemy.create_engine(SERVER_URI, connect_args={ 'connect_timeout': 5 })
    try:
        with engine.connect():
            return None
    except sqlalchemy.exc.SQLAlchemyError as error:
        return f'PostgreSQL is not available at {SERVER_URI}: {error}'
    finally:
        engine.dispose()

@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items):
    """ Mark the tests that use the database (they use the test_database fixture, also through
    another fixture, such as database) as database tests, and the ones of browser/ as browser
    tests, before pytest selects tests by their markers (-m), and skip the database tests if
    PostgreSQL is not running """
    for item in items:
        if item.path.parent.name == 'browser':
            item.add_marker(pytest.mark.browser)
        if 'test_database' in getattr(item, 'fixturenames', ()):
            item.add_marker(pytest.mark.database)
            if postgresql_error():
                item.add_marker(pytest.mark.skip(reason=postgresql_error()))

def flask_db(*args) -> subprocess.CompletedProcess:
    """ Run a command of Flask-Migrate on the database of the tests, as make database does, in its
    own process: Alembic configures the logging of its process, which would hide the errors of the
    frontend in the tests """
    return subprocess.run([sys.executable, '-m', 'flask', '--app', 'main', 'db', *args],
        cwd=SOURCE_FOLDER, capture_output=True, text=True, timeout=MIGRATION_TIMEOUT, check=False)

@pytest.fixture(name='test_database', scope='session')
def fixture_test_database():
    """ Make the temporary database of the tests with every migration, and drop it at the end """
    server = sqlalchemy.create_engine(SERVER_URI, isolation_level='AUTOCOMMIT')
    try:
        with server.connect() as connection:
            # The name is made by the tests, not given by a user
            connection.execute(sqlalchemy.text(f'CREATE DATABASE "{DATABASE_NAME}"'))
    except sqlalchemy.exc.SQLAlchemyError as error:
        server.dispose()
        pytest.exit(f'Could not create the database of the tests in {SERVER_URI}: {error}. The '
            'user needs the CREATEDB privilege, see Requirements in tests/readme.adoc',
            returncode=4)
    try:
        process = flask_db('upgrade')
        assert process.returncode == 0, f'The migrations failed:\n{process.stderr}'
        yield DATABASE_URI
    finally:
        with app.app_context():
            db.engine.dispose()
        with server.connect() as connection:
            connection.execute(sqlalchemy.text(
                f'DROP DATABASE IF EXISTS "{DATABASE_NAME}" WITH (FORCE)'))
        server.dispose()

def restore_rows(rows: dict) -> None:
    """ Store again the given rows of tables emptied ({Table: [row as a dict]}), with their ids, and
    move the sequences of their ids after them """
    for table, values in rows.items():
        db.session.execute(table.insert(), values)
        db.session.execute(sqlalchemy.text(f"SELECT setval('{table.name}_id_seq',"
            f' (SELECT max(id) FROM {table.name}))'))

@pytest.fixture(name='builtin_rows', scope='session')
def fixture_builtin_rows(test_database) -> dict:
    """ Return the rows of the rubric and the scale of VygOJ, which its migrations store """
    assert test_database
    with app.app_context():
        return { table: [dict(row) for row in db.session.execute(table.select()).mappings()]
            for table in (db.metadata.tables[name]
                for name in ('scales', 'scale_levels', 'rubrics', 'rubric_criteria')) }

@pytest.fixture(name='database')
def fixture_database(test_database, builtin_rows):
    """ Give the test the database of the tests, with its tables emptied after the test, but the
    rubric and the scale of VygOJ """
    yield test_database
    with app.app_context():
        # A lock left by a test fails the next tests instead of stopping them
        db.session.execute(sqlalchemy.text(f"SET lock_timeout = '{LOCK_TIMEOUT}'"))
        # A request of the browser may still be in progress. All the ones of logged users read users
        # first, so with users locked first, either this waits for them or they wait for this, and
        # never both (a deadlock)
        names = sorted((table.name for table in db.metadata.sorted_tables),
            key=lambda name: name != 'users')
        tables = ', '.join(f'"{name}"' for name in names)
        db.session.execute(sqlalchemy.text(f'TRUNCATE {tables} RESTART IDENTITY CASCADE'))
        restore_rows(builtin_rows)
        db.session.commit()

# Isolation ----------------------------------------------------------------------------------------

@pytest.fixture(name='data_folder', autouse=True)
def fixture_data_folder(tmp_path, monkeypatch, request, caplog):
    """ Give every test a data folder of its own (its DATA_FOLDER, with the activity log and the
    repos of the users), and forget the caches of the frontend after it. A test fails if a request
    raised an exception that Flask answered with 500, unless it is marked server_errors """
    folder = tmp_path / 'data'
    monkeypatch.setitem(app.config, 'DATA_FOLDER', str(folder))
    yield folder
    CourseController.all_courses.clear()
    MaterialCache.clear()
    sso._clients.clear() # pylint: disable=protected-access
    problem_version.last_commit.cache_clear()
    users.logged_users.clear()
    if not request.node.get_closest_marker('server_errors'):
        errors = [record.getMessage() for record in caplog.records
            if record.name == app.logger.name and record.getMessage().startswith('Exception on')]
        assert not errors, f'The frontend failed: {errors}'

# Requests -----------------------------------------------------------------------------------------

@pytest.fixture(name='client')
def fixture_client(database): # pylint: disable=unused-argument
    """ Test client of the frontend (support.Client), which sends the CSRF token in POST requests
    and logs users in """
    return app.test_client()

@pytest.fixture(name='backend')
def fixture_backend(monkeypatch):
    """ Fake backends (support.FakeBackend) that answer the runs of the frontend and keep them, and
    answer their status """
    backend = support.FakeBackend()
    monkeypatch.setattr(problem_controller.requests, 'post', backend.post)
    monkeypatch.setattr(backends.requests, 'get', backend.get)
    return backend

def read_events(*kinds) -> list:
    """ Return the events of the activity log of the test, as dictionaries with their data parsed,
    optionally only the ones of the given kinds """
    with app.app_context():
        events = list(activity_log.read_events(activity_log.log_folder()))
    return [event for event in events if not kinds or event['event'] in kinds]

@pytest.fixture(name='log_events')
def fixture_log_events():
    """ Return read_events(), the events of the activity log of the test """
    return read_events

# Users --------------------------------------------------------------------------------------------

@functools.cache
def password_hash(password: str) -> str:
    """ Return the hash of the password, made once per test session: each one takes a moment """
    return generate_password_hash(password)

@pytest.fixture(name='make_user')
def fixture_make_user(database): # pylint: disable=unused-argument
    """ Return a function that adds a user to the database and returns it as a support.TestUser.
    A password of None makes a user of single sign-on, without password """
    def make_user(username: str = 'ann', roles: tuple = ('student',),
            password: str | None = 'a good password', **fields) -> support.TestUser:
        with app.app_context():
            user = users.User(username=username, roles=list(roles),
                fullname=fields.pop('fullname', username.title()),
                password_hash=password and password_hash(password), **fields)
            db.session.add(user)
            db.session.commit()
            return support.TestUser(user.id, username, password, list(roles), user.fullname,
                user.password_hash)
    return make_user

@pytest.fixture(name='student')
def fixture_student(make_user) -> support.TestUser:
    """ A student """
    return make_user('ann')

@pytest.fixture(name='professor')
def fixture_professor(make_user) -> support.TestUser:
    """ A professor """
    return make_user('prof', roles=('professor',))

@pytest.fixture(name='admin')
def fixture_admin(make_user) -> support.TestUser:
    """ An administrator, whose password has the length that administrators need """
    return make_user('root', roles=('admin',), password='a long admin password')

# Courses ------------------------------------------------------------------------------------------

@pytest.fixture(name='make_repo')
def fixture_make_repo(database): # pylint: disable=unused-argument
    """ Return a function that adds a professor repo of the given professor with the given files
    (the sample course by default), and returns its support.CourseRepoBuilder """
    def make_repo(professor: support.TestUser, files: dict = None,
            folder: str = 'courses') -> support.CourseRepoBuilder:
        return support.CourseRepoBuilder(app, professor,
            support.SAMPLE_FILES if files is None else files, folder)
    return make_repo

@pytest.fixture(name='course_repo')
def fixture_course_repo(professor, make_repo) -> support.CourseRepoBuilder:
    """ The repo of the professor with the sample course (support.SAMPLE_FILES), prepared """
    return make_repo(professor)

@pytest.fixture(name='both_sections')
def fixture_both_sections(student, course_repo) -> tuple:
    """ An open section of the sample course and the one of the term (support.OPEN_SECTION and
    TERM_SECTION), where the student is enrolled at once. Return their ids """
    assert course_repo
    sections = tuple(support.add_section(app, **fields)
        for fields in (support.OPEN_SECTION, support.TERM_SECTION))
    for section_id in sections:
        support.enroll(app, student, section_id)
    return sections

@pytest.fixture(name='units')
def fixture_units(database) -> dict:
    """ The ids of two institutions and the units of one of them, by their acronyms: UCR, with FI
    (with ECCI and EIE inside) and FC (with EF inside), and UNA """
    assert database
    ids = { 'UCR': support.add_unit(app, 'Universidad de Costa Rica', acronym='UCR',
        institution_type='public') }
    for name, acronym, parent in (('Facultad de Ingeniería', 'FI', 'UCR'),
            ('Escuela de Computación', 'ECCI', 'FI'), ('Escuela de Eléctrica', 'EIE', 'FI'),
            ('Facultad de Ciencias', 'FC', 'UCR'), ('Escuela de Física', 'EF', 'FC')):
        ids[acronym] = support.add_unit(app, name, ids[parent], acronym=acronym)
    ids['UNA'] = support.add_unit(app, 'Universidad Nacional', acronym='UNA',
        institution_type='public')
    return ids

@pytest.fixture(name='site')
def fixture_site(client, professor, student, admin, course_repo):
    """ The pages of support.PAGES: the sample course with a section where the student is
    enrolled, offered by a unit of an institution, which has a professor and a former one, a study
    plan of that unit with courses, one of them with an outline and another outline that is not
    published, and another plan without them, an offer of the first plan, and
    another one in preparation, with sections that no professor opened, two of them assigned to
    the professor, the student in the first plan, a single sign-on provider, the request of an
    institution of the professor, and the public résumé of the student. Return the client, the ids
    of the section and of the assigned one of the published offer, and the user of each kind (None
    for visitors) """
    assert course_repo
    institution_id = support.add_unit(app, 'Universidad de Costa Rica', acronym='UCR')
    unit_id = support.add_unit(app, 'Escuela de Computación', institution_id, head=professor)
    support.add_unit(app, 'Bachillerato en Computación', unit_id)
    support.add_degree(app, unit_id, plans=[{ 'code': '420705', 'start_year': 2017 },
        { 'code': '420706' }])
    support.add_plan_courses(app, 1, [('CI-0112', 'Programación I', 4, 1),
        ('OPT-', 'Optativo', 3, 3, institution_id)])
    support.add_plan_courses(app, 1, [('CI-0148', 'Aprendizaje automático', 4, None)])
    support.add_emphasis(app, 1, 'Ingeniería de Software', ('OPT-',))
    support.set_requisites(app, 1, { 'CI-0148': ('CI-0112, OPT-', ''),
        'CI-0112': ('OPT- | X-1', 'OPT-'), 'OPT-': ('CI-0112', '') })
    support.add_outline(app, 'CI-0112', (2020, 'I'))
    support.add_outline(app, 'CI-0112')
    support.add_offer(app, 1, start_date=datetime.date(support.NEXT_YEAR, 3, 8), weeks=16,
        year=support.NEXT_YEAR)
    support.add_offer(app, 1, is_published=False, term='II', year=support.NEXT_YEAR)
    section_id = support.add_section(app, unit_ids=[unit_id])
    assigned_id, _ = (support.add_offered_section(app, offer_id, 'CI-0112', [professor],
        'K-V 17-18:50', room='Aula 102') for offer_id in (1, 2))
    support.add_offered_section(app, 1, 'CI-0112', number=2)
    support.enroll(app, student, section_id)
    support.add_plan_student(app, 1, 'B00001', 'Ann Mora', user=student)
    support.add_professor(app, unit_id, professor)
    support.add_professor(app, unit_id, admin, status='retired')
    with app.app_context():
        db.session.add(sso.SsoProvider(alias='ucr', name='UCR', status='active',
            discovery_url='https://sso.example.com/.well-known/openid-configuration',
            client_id='vygoj'))
        Resume.store(student.id, { 'phones': ['2511-0000'],
            'education': [{ 'start_year': 2020, 'title': 'Bachelor', 'institution': 'UCR' }] })
        Resume.store_sharing(student.id, public_guid=support.RESUME_GUID,
            shows_contact=True, shows_record=True)
        InstitutionRequest.send(professor.id, { 'name': 'Programming courses', 'acronym': None,
            'institution_type': 'private', 'website': None, 'message': 'Courses for teachers' })
        db.session.commit()
    return { 'client': client, 'section_id': section_id, 'assigned_id': assigned_id,
        'visitor': None, 'student': student,
        'professor': professor, 'admin': admin }

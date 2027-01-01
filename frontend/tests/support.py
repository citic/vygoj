""" Helpers of the tests of the frontend, used by the fixtures of conftest.py and by the tests: the
users of the tests, a test client that sends the CSRF token as the pages do, a fake backend that
answers the runs, and professor repos made in the data folder of a test, with a sample course """
import copy
import dataclasses
import datetime
import html
import json
import os
import re
import secrets
import subprocess

import flask
import flask.testing
import itsdangerous
import requests
import sqlalchemy
import urllib3

import vyg
from content.material_cache import MaterialCache
from courses.concept_map import ConceptMap, load_concept_map
from courses.course_grade import section_copy, store_rows
from courses.course_section import CourseSection, Enrollment
from courses.repo_course import RepoCourse, parse_courses, sync_courses
from courses.section_schedule import parse_schedule
from db import db
from degrees.degree import Degree, StudyPlan
from degrees.plan_course import InstitutionCourse, PlanCourse, bare_code, is_slot
from degrees.plan_emphasis import PlanEmphasis
from offers.plan_offer import PlanOffer
from offers.teaching_team import TeachingTeam
from outlines.course_outline import CourseOutline
from outlines.outline_content import read_content
from repos.git_repo import GitError, user_folder
from repos.git_tree import GitTree
from repos.professor_repo import ProfessorRepo
from reports import BACKEND_LIMITS
from sso_provider import SsoProvider, UserIdentity
from students.institution_student import InstitutionStudent
from students.plan_student import PlanStudent
from units.academic_unit import AcademicUnit, update_staff
from units.unit_professor import UnitProfessor, units_of
from user_sessions import UserSession, now
from users import User, password_stamp

# Address of the frontend in the requests of the tests. HTTPS, as in production: Talisman redirects
# HTTP to HTTPS, and the session cookie is Secure
BASE_URL = 'https://localhost'
# Seconds that the git commands of the tests may take
GIT_TIMEOUT = 30

# Users --------------------------------------------------------------------------------------------

@dataclasses.dataclass
class TestUser:
    """ A user that a test added to the database, with its password in plain text """
    __test__ = False
    id: int
    username: str
    password: str | None
    roles: list
    fullname: str
    password_hash: str | None

    def session(self) -> dict:
        """ Return the user of the session of this user logged in, as start_session() makes it """
        return {
            'email': self.username, 'fullname': self.fullname, 'roles': self.roles,
            'color_scheme': 'default', 'font': 'anaheim', 'language': 'default',
            'avatar_guid': None,
            'password_stamp': password_stamp(self.password_hash),
        }

# Client -------------------------------------------------------------------------------------------

class Client(flask.testing.FlaskClient):
    """ Test client of the frontend. Requests go to BASE_URL, and POST requests carry the CSRF token
    of the session and a Referer of the site, as the forms and scripts of the pages send them,
    unless csrf=False """

    def open(self, *args, csrf: bool = True, **kwargs):
        """ Send a request, see FlaskClient.open(). The response is read whole and closed, as
        servers do, so the work of the request after its answer is done (call_on_close()) """
        kwargs.setdefault('buffered', True)
        if args and isinstance(args[0], str):
            kwargs.setdefault('base_url', BASE_URL)
            if csrf and kwargs.get('method') == 'POST':
                kwargs['headers'] = { 'X-CSRFToken': self.csrf_token(),
                    'Referer': f'{BASE_URL}/', **(kwargs.get('headers') or {}) }
        return super().open(*args, **kwargs)

    def csrf_token(self) -> str:
        """ Return the CSRF token of the session, as Flask-WTF makes it for the pages """
        with self.session_transaction(base_url=BASE_URL) as session:
            raw = session.setdefault('csrf_token', secrets.token_hex(20))
        secret_key = self.application.config['SECRET_KEY']
        return itsdangerous.URLSafeTimedSerializer(secret_key, salt='wtf-csrf-token').dumps(raw)

    def login(self, user: TestUser) -> int:
        """ Log the user in, as a login with its password does (a new session of the user, as
        UserSession.start() stores it), without the time of its hash. Return the id of the
        session """
        guid = secrets.token_hex(16)
        with self.application.app_context():
            user_session = UserSession(user_id=user.id, session_guid=guid, created=now(),
                last_active=now(), address='127.0.0.1', user_agent='Werkzeug test client')
            db.session.add(user_session)
            db.session.commit()
            session_id = user_session.id
        with self.session_transaction(base_url=BASE_URL) as session:
            session['user'] = user.session()
            session['session_guid'] = guid
        return session_id

    def logout(self):
        """ End the session """
        with self.session_transaction(base_url=BASE_URL) as session:
            session.clear()

    def post_json(self, url: str, body, **kwargs):
        """ Send the body as JSON in a POST request, as the scripts of the pages do """
        return self.post(url, data=json.dumps(body), content_type='application/json', **kwargs)

    def flashes(self) -> list:
        """ Return the messages that the next page will show, as (category, message) """
        with self.session_transaction(base_url=BASE_URL) as session:
            return list(session.get('_flashes', []))

# Backend ------------------------------------------------------------------------------------------

def passed_result(submission: dict) -> dict:
    """ Return the ExecutionResult of a backend that passed every test case of the submission: the
    ones of the problem, or else one with the input of the solution, and the ones of the
    solution """
    tests = (len(submission['problem'].get('tests', ())) or 1) + len(
        submission['solution'].get('tests', ()))
    return { 'status': vyg.Status.PASSED.value, 'passed_test_count': tests,
        'results': [{ 'status': vyg.Status.PASSED.value, 'wall_time': 0.01 }] * tests }

class FakeBackend:
    """ Answers the runs that the frontend sends to its backends, in place of requests.post(), and
    their status, in place of requests.get(), and keeps what it received: the submissions, and the
    requests of runs with their bodies, also the refused ones. answer is a function that receives
    the submission and returns the ExecutionResult as a dictionary, or a text (any answer of a
    broken backend), or a tuple of an HTTP status and a text (e.g. a rejection), or raises an
    exception, e.g. requests.ConnectionError for a backend that broke while judging it. Each
    backend has the given slots, the ones in busy have them all taken: they answer every run with
    503, and the ones in down refuse the connections of runs and status requests. Their status
    reports the limits of the runs of config.py of the frontend, with the changes in limits, e.g.
    { 'MAX_PROBLEM_SIZE': 1024 }, where None removes a limit, and the load of its computer, if the
    test gives it, e.g. { 'cpu_busy': 50, 'cpu_total': 100 } """

    def __init__(self):
        self.submissions = []
        self.requests = []
        self.answer = passed_result
        self.slots = 8
        self.busy = set()
        self.down = set()
        self.limits = {}
        self.load = {}

    def post(self, uri: str, data: bytes = None, headers: dict = None, timeout=None,
            stream: bool = False):
        """ Receive a submission, as requests.post(). The answer is in memory, also when it is
        streamed """
        self.requests.append({ 'uri': uri, 'headers': headers, 'timeout': timeout,
            'stream': stream, 'body': data })
        if uri.removesuffix('/run') in self.down:
            raise refused_connection(uri)
        if uri.removesuffix('/run') in self.busy:
            return fake_response(503, 'all the slots of runs of the backend are taken\n')
        submission = json.loads(data.decode('utf-8'))
        self.submissions.append(submission)
        result = self.answer(submission)
        status, result = result if isinstance(result, tuple) else (200, result)
        return fake_response(status, result if isinstance(result, str) else json.dumps(result))

    def get(self, uri: str, timeout=None, stream: bool = False): # pylint: disable=unused-argument
        """ Answer the status of a backend, as requests.get() """
        assert uri.endswith('/status') and timeout
        if uri.removesuffix('/status') in self.down:
            raise refused_connection(uri)
        busy = uri.removesuffix('/status') in self.busy
        limits = { limit: flask.current_app.config[setting]
            for setting, limit in BACKEND_LIMITS.items() }
        limits.update(self.limits)
        return fake_response(200, json.dumps({ 'status': 'online', 'version': 'test',
            'commit': 'test', 'jobs': self.slots if busy else 0, 'slots': self.slots, **self.load,
            'limits': { name: value for name, value in limits.items() if value is not None } }))

def refused_connection(uri: str) -> requests.ConnectionError:
    """ Return the error that requests raises when a backend refuses the connection to the URI:
    the request did not reach it """
    reason = urllib3.exceptions.NewConnectionError(None, 'Connection refused')
    return requests.ConnectionError(urllib3.exceptions.MaxRetryError(None, uri, reason))

def fake_response(status: int, text: str = '') -> requests.Response:
    """ Return a response of HTTP with the status and the text, read already, so iter_content()
    gives the text without a connection """
    response = requests.Response()
    response.status_code = status
    response.headers['Content-Type'] = 'application/json' if status == 200 else 'text/plain'
    # requests has no public way to make a response without a connection
    response._content = text.encode('utf-8') # pylint: disable=protected-access
    response._content_consumed = True # pylint: disable=protected-access
    return response

# Course repos -------------------------------------------------------------------------------------

# Files of the sample course repo: a course CI0112 with a section, three problems, and a page. sum
# has test cases of files, the second one hidden and worth 2 points; echo has none, so students
# write its input; picture has a statement with HTML that the sanitizer cleans and an image; and the
# page cursors (named as its file) is a lesson in AsciiDoc with a video, an image, and an included
# code
SAMPLE_CATALOG = {
    'progra1': {
        'type': 'course', 'name': 'CI0112', 'title': 'Programming I', 'languages': ['c', 'py'],
        'description': 'Introduction to programming', 'image': 'img/course.svg',
        # Concepts of the page of each student for the professor (section_student.html)
        'concept_map': {
            'basics': { 'name': { 'en': 'Basics', 'es': 'Bases' }, 'concepts': {
                    'addition': { 'name': 'Addition', 'definition': 'Adds two numbers' },
                    'output': { 'name': 'Output', 'weight': 2 } },
                'topics': { 'files': { 'concepts': { 'cursor': 'Cursor' } } } } },
        'contents': [{
            'type': 'section', 'folder': 'intro', 'name': 'intro', 'title': 'Introduction',
            'contents': [
                { 'type': 'problem', 'folder': 'sum', 'title': 'Sum of two numbers' },
                { 'type': 'problem', 'folder': 'echo', 'title': 'Echo' },
                { 'type': 'problem', 'folder': 'picture', 'title': 'Picture' },
                { 'type': 'page', 'file': '_lessons/cursors.adoc' },
            ],
        }],
    },
}
SAMPLE_FILES = {
    'vygoj.json': json.dumps(SAMPLE_CATALOG, indent=2),
    'img/course.svg': '<svg xmlns="http://www.w3.org/2000/svg"/>',
    'intro/sum/problem.md': '# Sum\n\nWrite the sum of two numbers.\n',
    'intro/sum/vygoj.json': json.dumps({ 'tests': { '002': { 'hidden': True, 'points': 2 } } }),
    'intro/sum/tests/input001.txt': '1 2\n',
    'intro/sum/tests/output001.txt': '3\n',
    'intro/sum/tests/input002.txt': '20 22\n',
    'intro/sum/tests/output002.txt': '42\n',
    'intro/sum/initial/solution.c': '// Sum two numbers\n',
    'intro/sum/solutions/solution.c': '// The solution of the professor, never served\n',
    'intro/echo/problem.md': '# Echo\n\nWrite what you read.\n',
    'intro/picture/problem.html': ('<h1>Picture</h1><p id="intro">See <img src="img/a.png"'
        ' alt="A picture"> and <a href="#intro">this</a>.</p><script>alert(1)</script>'
        '<p onclick="alert(2)">Click</p><iframe src="https://example.com"></iframe>'),
    'intro/picture/img/a.png': '\x89PNG fake image',
    'intro/picture/tests/input001.txt': '',
    'intro/picture/tests/output001.txt': 'picture\n',
    'intro/_lessons/cursors.adoc': ('= Files and cursors\n\nA file has a cursor of reading.\n\n'
        'video::cursor.mp4[]\n\nimage::img/cursor.svg[A cursor]\n\n[source,c]\n----\n'
        'include::read.c[]\n----\n'),
    'intro/_lessons/cursor.mp4': 'fake video',
    'intro/_lessons/img/cursor.svg': '<svg xmlns="http://www.w3.org/2000/svg"/>',
    'intro/_lessons/read.c': 'int main(void) { return getchar(); }\n',
}
SAMPLE_COURSE = 'CI0112'

def read_concept_map(value, locales: list = (), requisites: list = (),
        reassess_weight: int | float = 1) -> ConceptMap:
    """ Return the concept map of the given concept_map and locales of a course, linked with the
    maps of the courses that it requires, whose concepts it reassesses with the given weight by
    default, as the ones of a catalog (linked_courses()) """
    concept_map = load_concept_map(value, locales, reassess_weight)
    concept_map.link(requisites)
    return concept_map

def linked_courses(catalog: dict, folder: str = 'repo', requisites: dict = None) -> dict:
    """ Return the valid courses of the catalog of a repo, with the files in the folder, by their
    name, each one with its concept map linked with the ones of the courses that it requires,
    {name: [name]}, the nearest ones first, as the study plan gives them to the pages
    (outlines/linked_map.py), and with its warnings. The catalog does not change """
    found = {}
    for name in parse_courses(copy.deepcopy(catalog), folder)[0]:
        # A map is linked once, so each course needs the other ones as they were read
        courses = parse_courses(copy.deepcopy(catalog), folder)[0]
        found[name] = courses[name]
        found[name].concept_map.link([courses[other].concept_map
            for other in (requisites or {}).get(name, ())])
        for code, params in found[name].concept_map.warnings:
            found[name].add_warning(code, params)
    return found

# Errors of Ruby when the memory of asciidoctor runs out (ASCIIDOCTOR_MAX_MEMORY)
MEMORY_ERRORS = b'failed to allocate memory\n  Use --trace to show backtrace\n'

def stop_asciidoctor(error: Exception = None, stderr: bytes = b''):
    """ Return a function in the place of run_bounded() for asciidoctor that raises the given
    error, or else ends with the given errors and the exit status 1 """
    def run_bounded(command, *_args):
        if error:
            raise error
        return subprocess.CompletedProcess(command, 1, b'', stderr)
    return run_bounded

def git(folder: str, *args, stdin: str = None) -> str:
    """ Run a git command of the tests in the folder, with the given standard input, without the
    git config of the developer, and return its output """
    process = subprocess.run(['git', '-C', folder, *args], input=stdin, capture_output=True,
        text=True, check=True, timeout=GIT_TIMEOUT, env={ **os.environ,
        'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1', 'GIT_AUTHOR_NAME': 'Professor',
        'GIT_AUTHOR_EMAIL': 'professor@example.com', 'GIT_COMMITTER_NAME': 'Professor',
        'GIT_COMMITTER_EMAIL': 'professor@example.com' })
    return process.stdout.strip()

def write_files(folder: str, files: dict):
    """ Write the files ({path: text or bytes}) in the folder, making their folders """
    for path, content in files.items():
        full_path = os.path.join(folder, path)
        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        mode = 'wb' if isinstance(content, bytes) else 'w'
        with open(full_path, mode, **({} if isinstance(content, bytes)
                else { 'encoding': 'utf-8' })) as file:
            file.write(content)

def commit_files(folder: str, files: dict, links: dict = None) -> str:
    """ Make a repo in the folder with the files ({path: text or bytes}) and the symbolic links
    ({path: target}) in a commit, and return the commit """
    os.makedirs(folder, exist_ok=True)
    write_files(folder, files)
    for path, target in (links or {}).items():
        os.makedirs(os.path.dirname(os.path.join(folder, path)), exist_ok=True)
        os.symlink(target, os.path.join(folder, path))
    git(folder, 'init', '--quiet', '--initial-branch=main')
    git(folder, 'add', '--all')
    git(folder, 'commit', '--quiet', '-m', 'Files')
    return git(folder, 'rev-parse', 'HEAD')

class CourseRepoBuilder:
    """ A professor repo whose clone is made in the data folder of the test, as a pull job leaves
    it, without SSH nor a Git host: the repo, a working repo out of the data folder where tests
    commit, as its professor does in their computer, its bare clone, which gets each commit as a
    pull does, and the prepared courses of its configuration file. Each method uses an app context
    of its own, so tests call them out of app contexts, as the requests of their clients """

    def __init__(self, app: flask.Flask, professor: TestUser, files: dict,
            folder: str = 'courses'):
        """ Add the repo of the professor with the files, commit them, and sync its courses """
        self.app = app
        self.professor = professor
        with app.app_context():
            repo = ProfessorRepo(user_id=professor.id, folder=folder,
                url=f'git@github.com:{professor.username}/{folder}.git')
            db.session.add(repo)
            db.session.commit()
            self.repo_id = repo.id
            self.path = os.path.join(user_folder(professor.username), folder)
            self.work = os.path.join(os.path.dirname(app.config['DATA_FOLDER']), 'work',
                professor.username, folder)
        self.username = professor.username
        os.makedirs(self.work)
        git(self.work, 'init', '--quiet', '--initial-branch=main')
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        git(os.path.dirname(self.path), 'init', '--quiet', '--bare', '--initial-branch=main',
            self.path)
        self.commit(files)

    def commit(self, files: dict, removed: tuple = (), links: dict = None) -> str:
        """ Remove the removed paths, and commit the files ({path: text or bytes}) and the
        symbolic links ({path: target}), which may replace removed files, then pull the commit to
        the clone and sync the courses as a pull job does. Return the new commit """
        for path in removed:
            git(self.work, 'rm', '--quiet', '-r', '--', path)
        write_files(self.work, files)
        for path, target in (links or {}).items():
            os.makedirs(os.path.dirname(os.path.join(self.work, path)), exist_ok=True)
            os.symlink(target, os.path.join(self.work, path))
        git(self.work, 'add', '--all')
        git(self.work, 'commit', '--quiet', '--allow-empty', '-m', 'Change the courses')
        return self.pull()

    def pull(self) -> str:
        """ Bring the main branch of the working repo to the clone, also after a commit that
        rewrote its history (a push with force), and sync the courses. Return the new commit """
        git(self.path, 'fetch', '--quiet', self.work, '+refs/heads/main:refs/heads/main')
        self.sync()
        return self.head()

    def sync(self):
        """ Sync the courses of the repo with its configuration file, as a pull job does """
        with self.app.app_context():
            repo = db.session.get(ProfessorRepo, self.repo_id)
            clone = repo.clone()
            head = clone.head()
            courses, _ = parse_courses(clone.read_catalog(head)[0], clone.path)
            sync_courses(repo, list(courses), head)

    def head(self) -> str:
        """ Return the last commit of the main branch of the clone """
        return git(self.path, 'rev-parse', 'refs/heads/main')

    def section_commits(self) -> list:
        """ Return the commits that the clone keeps for sections (refs/sections/), sorted """
        return sorted(ref.rpartition('/')[2] for ref in
            git(self.path, 'for-each-ref', '--format=%(refname)', 'refs/sections/').split())

# The institution that offers the sections of add_section() without a unit, and the first id of the
# rows that it makes for them, far from the ones that the tests add and know
TEST_INSTITUTION = 'Test Institute'
FIRST_MADE_ID = 9000

def make_row(model, **fields):
    """ Return a new row of the model that no test knows, with an id from FIRST_MADE_ID on """
    row = model(id=max(FIRST_MADE_ID, (db.session.scalar(db.select(db.func.max(model.id))) or 0)
        + 1), **fields)
    db.session.add(row)
    db.session.flush()
    return row

def make_offer(unit: AcademicUnit, kind: str, year: int, term: str) -> PlanOffer:
    """ Return the published offer of the unit in the term with the sections of the kind that
    add_section() makes, in a degree of its own """
    institution_id = unit.institution().id
    code, level = f'T{unit.id}-{kind}', 'bachelor' if kind == 'regular' else kind
    degree = db.session.scalar(db.select(Degree).filter_by(unit_id=unit.id, level=level, **(
        { 'code': code } if kind == 'regular' else {}))) or make_row(Degree, unit_id=unit.id,
        institution_id=institution_id, code=code, level=level, title='Test degree')
    plan = degree.plans[0] if degree.plans else make_row(StudyPlan, degree_id=degree.id,
        code=code, start_year=2000)
    offer = db.session.scalar(db.select(PlanOffer).filter_by(plan_id=plan.id, year=year,
        term=term))
    if offer is None:
        offer = make_row(PlanOffer, plan_id=plan.id, year=year, term=term, duration='semester')
        offer.publish(True)
    return offer

def default_institution() -> AcademicUnit:
    """ Return TEST_INSTITUTION, which offers the sections of add_section() by default """
    return db.session.scalar(db.select(AcademicUnit).filter_by(name=TEST_INSTITUTION)) \
        or make_row(AcademicUnit, name=TEST_INSTITUTION, institution_type='private')

def require_courses(app: flask.Flask, requisites: dict):
    """ Add courses to the study plan of the sections that TEST_INSTITUTION offers, as {code:
    (requisites, corequisites)}, as the database keeps them, e.g. { 'CI0113': ('CI0112', '') } """
    with app.app_context():
        unit = default_institution()
        plan = make_offer(unit, 'regular', 2026, 'II').plan
        for code, (needed, corequisites) in requisites.items():
            course = InstitutionCourse.with_code(unit.id, code) or make_row(InstitutionCourse,
                code=code, name=code, institution_id=unit.id, unit_id=unit.id)
            db.session.add(PlanCourse(plan_id=plan.id, course_id=course.id, credits=4, term=1,
                position=0, requisites=needed, corequisites=corequisites))
        unit.renew_curriculum()
        db.session.commit()

def add_section(app: flask.Flask, course: str = SAMPLE_COURSE, repo_id: int = None,
        **fields) -> int:
    """ Add a section of the prepared course, in the commit of its last pull, with the given
    fields, as its unit and the settings of its professor do, which keep that commit in the clone,
    and return its id. repo_id is the repo that it shows, the last one that has the course by
    default, unit_ids are the units that offer it, or else the institution of institution_id, or
    TEST_INSTITUTION, and professor_ids the users who teach it, the owner of that repo by default.
    The section is of a free course if it has self-enrollment or a password, which the ones of the
    careers do not have """
    with app.app_context():
        offering_id = fields.pop('institution_id', None)
        if fields.get('unit_ids'):
            offering_id = fields['unit_ids'][0]
        unit = AcademicUnit.find(offering_id) or default_institution()
        institution_id = unit.institution().id
        repo_course = next(row for row in RepoCourse.named(course)
            if repo_id in (None, row.repo_id))
        fields = { 'duration': 'semester', 'weeks': 16, 'year': 2026, 'term': 'II',
            'campus_code': 0, 'number': 1, 'modality': 'regular', 'currency': 'USD',
            'commit': repo_course.commit, 'professor_ids': [repo_course.repo.user_id],
            'kind': 'free' if fields.get('self_enroll') or fields.get('password') else 'regular',
            'self_enroll': bool(fields.get('password')), **fields }
        offered_course = next((row for row in db.session.scalars(db.select(InstitutionCourse)
            .filter_by(institution_id=institution_id)) if bare_code(row.code)
            == bare_code(course)), None) or make_row(InstitutionCourse, code=course, name=course,
            institution_id=institution_id, unit_id=unit.id)
        section = CourseSection(course=repo_course, institution_id=institution_id,
            offer=make_offer(unit, fields['kind'], fields['year'], fields['term']),
            offered_course=offered_course, **fields)
        repo_course.repo.clone().keep_commit(section.commit)
        db.session.add(section)
        db.session.commit()
        return section.id

def take_repo(app: flask.Flask, section_id: int):
    """ Leave the section without a repo, as the unit made it """
    with app.app_context():
        section = db.session.get(CourseSection, section_id)
        section.course = section.commit = None
        db.session.commit()

# The fields of an open section of the sample course, which students join at any time, and of the
# one of the term of today, which a student may take at once (#244), and their codes
OPEN_SECTION = { 'duration': 'indefinite', 'weeks': None, 'year': 0, 'term': '', 'number': 900,
    'start_date': datetime.date.today() - datetime.timedelta(days=400) }
TERM_SECTION = { 'year': 2026, 'term': 'I', 'number': 1,
    'start_date': datetime.date.today() - datetime.timedelta(days=30),
    'end_date': datetime.date.today() + datetime.timedelta(days=90) }
OPEN_CODE, TERM_CODE = '0000x00900', '2026a00001'
# The year of the offers whose sections professors may still open, whatever today is
NEXT_YEAR = datetime.date.today().year + 1

def add_unit(app: flask.Flask, name: str, parent_id: int = None, head: TestUser = None,
        **fields) -> int:
    """ Add an academic unit inside the one of the given id, or an institution without it, with the
    given head, who gets the staff role, as the form of the administrators does, and return its
    id. The institutions are public unless the fields give another type """
    if parent_id is None:
        fields = { 'institution_type': 'public', **fields }
    with app.app_context():
        unit = AcademicUnit(name=name, parent_id=parent_id, head_id=head and head.id, **fields)
        db.session.add(unit)
        db.session.flush()
        if head:
            update_staff([db.session.get(User, head.id)])
        db.session.commit()
        return unit.id

def set_domains(app: flask.Flask, institution_id: int, *domains):
    """ Give the institution of the given id the given email domains """
    with app.app_context():
        AcademicUnit.find(institution_id).set_email_domains(domains)
        db.session.commit()

def add_provider(app: flask.Flask, institution_id: int, alias: str = 'ucr', **fields):
    """ Add an active single sign-on provider of the institution of the given id """
    with app.app_context():
        db.session.add(SsoProvider(**{ 'alias': alias, 'name': alias.upper(), 'status': 'active',
            'discovery_url': f'https://sso.example.com/realms/{alias}/.well-known/'
                'openid-configuration', 'client_id': 'vygoj', 'institution_id': institution_id,
            **fields }))
        db.session.commit()

def add_identities(app: flask.Flask, institution_id: int, *users: TestUser):
    """ Link the users to the single sign-on of the institution of the given id, so who heads a unit
    of it finds them by their names """
    with app.app_context():
        db.session.add_all(UserIdentity(user_id=user.id, provider='sso', issuer='https://sso',
            subject=f'{institution_id}-{user.id}', institution_id=institution_id)
            for user in users)
        db.session.commit()

def add_professor(app: flask.Flask, unit_id: int, user: TestUser, **fields) -> int:
    """ Add the user to the professors of the academic unit of the given id, which is their base one
    if they have no other in the institution, and return the id of their row """
    with app.app_context():
        institution = AcademicUnit.find(unit_id).institution()
        professor = UnitProfessor(**{ 'unit_id': unit_id, 'user_id': user.id,
            'institution_id': institution.id, 'appointment': 'tenured', 'weekly_hours': 40,
            'status': 'active', 'is_base': not units_of([user.id], institution)[user.id],
            **fields })
        db.session.add(professor)
        db.session.commit()
        return professor.id

def set_head(app: flask.Flask, unit_id: int, head: TestUser):
    """ Make the user head the academic unit of the given id """
    with app.app_context():
        db.session.get(AcademicUnit, unit_id).head_id = head.id
        db.session.commit()

def add_degree(app: flask.Flask, unit_id: int, plans: list = (), **fields) -> int:
    """ Add a degree to the academic unit of the given id, with the plans of the given
    fields, and return its id """
    with app.app_context():
        degree = Degree(**{ 'unit_id': unit_id, 'code': '4207', 'level': 'bachelor',
            'institution_id': AcademicUnit.find(unit_id).institution().id,
            'title': 'Computación e Informática', **fields },
            plans=[StudyPlan(**plan) for plan in plans])
        db.session.add(degree)
        db.session.commit()
        return degree.id

def add_offer(app: flask.Flask, plan_id: int, is_published: bool = True, **fields) -> int:
    """ Add an offer of courses of the study plan of the given id, published or in preparation, and
    return its id """
    with app.app_context():
        offer = PlanOffer(plan_id=plan_id, **{ 'year': 2027, 'term': 'I', 'duration': 'semester',
            **fields })
        offer.publish(is_published)
        db.session.add(offer)
        db.session.commit()
        return offer.id

def add_shared_offers(app: flask.Flask, units: dict, **fields):
    """ Add the plans 1 and 2 of ECCI, one of the units of the fixture, in force, with the published
    offers 1 and 2 in the same term, with the given fields. Their courses are CI-0112, in both,
    CI-0113, in the first one, and CI-0200, in the second one. The first one also has MA-0291, which
    EF teaches """
    add_degree(app, units['ECCI'], plans=[{ 'code': '01', 'start_year': 2010 },
        { 'code': '02', 'start_year': 2020 }])
    add_plan_courses(app, 1, [('CI-0112', 'Programación I', 4, 1),
        ('CI-0113', 'Programación II', 4, 2), ('MA-0291', 'Cálculo', 4, 1, units['EF'])])
    add_plan_courses(app, 2, [('CI-0112', 'Programación I', 4, 1), ('CI-0200', 'Redes', 4, 2)])
    for plan_id in (1, 2):
        add_offer(app, plan_id, **fields)

def institution_course_id(app: flask.Flask, code: str) -> int | None:
    """ Return the id of the course of the institution of the given code, or None """
    with app.app_context():
        return db.session.scalar(db.select(InstitutionCourse.id).filter_by(code=code))

def add_school(app: flask.Flask) -> int:
    """ Add an institution, UCR, with a school, ECCI, whose study plan 01 is in force with the
    courses CI-0112 and CI-0113, and return the id of the school """
    institution_id = add_unit(app, 'Universidad de Costa Rica', acronym='UCR')
    unit_id = add_unit(app, 'Escuela de Computación', institution_id, acronym='ECCI')
    add_degree(app, unit_id, plans=[{ 'code': '01', 'start_year': 2017 }])
    add_plan_courses(app, 1, [('CI-0112', 'Programación I', 4, 1),
        ('CI-0113', 'Programación II', 4, 2)])
    return unit_id

def add_offered_section(app: flask.Flask, offer_id: int, code: str, professors: tuple = (),
        schedule: str = '', **fields) -> int:
    """ Add a section of the course of the given code to the offer of the given id, with the given
    professors (TestUser), schedule, and fields, as the form of the unit does, and return its id """
    with app.app_context():
        offer = PlanOffer.find(offer_id)
        unit, institution = offer.unit, offer.unit.institution()
        campus, campus_code = unit.own_campus()
        course = InstitutionCourse.with_code(institution.id, code)
        section = CourseSection(offer_id=offer.id, offered_course_id=course.id,
            course_name=course.section_name(), institution_id=institution.id,
            unit_ids=[unit.id], kind=offer.kind, **{ 'self_enroll': offer.is_extracurricular,
            'configured': False, 'year': offer.year,
            'term': offer.term, 'campus': campus, 'campus_code': campus_code, 'number': 1,
            'modality': 'regular', 'currency': 'USD', 'virtuality': 'in_person',
            **offer.section_dates(), **fields })
        section.professor_ids = [professor.id for professor in professors]
        section.lesson_times = parse_schedule(schedule)
        db.session.add(section)
        db.session.commit()
        return section.id

def section_values(app: flask.Flask, *names) -> list:
    """ Return the values of the given names of the sections of the database, by their ids: a value,
    or a tuple of several ones """
    with app.app_context():
        rows = [tuple(getattr(section, name) for name in names) for section in
            db.session.scalars(db.select(CourseSection).order_by(CourseSection.id))]
    return [row[0] if len(names) == 1 else row for row in rows]

def add_team(app: flask.Flask, code: str, coordinator: TestUser | None, **period):
    """ Make the user coordinate the course of the given code in the period, the term I of NEXT_YEAR
    by default (year, term, and kind, e.g. free), instead of who did, as the form of the
    unit does, or nobody (None) """
    period = { 'year': NEXT_YEAR, 'term': 'I', 'kind': 'regular', **period }
    with app.app_context():
        course_id = db.session.scalar(db.select(InstitutionCourse.id).filter_by(code=code))
        team = db.session.scalar(db.select(TeachingTeam).filter_by(course_id=course_id,
            **period)) or TeachingTeam(course_id=course_id, **period)
        team.coordinator_id = coordinator and coordinator.id
        db.session.add(team)
        db.session.commit()

def add_team_sections(app: flask.Flask, coordinator: TestUser, ann: TestUser, bob: TestUser):
    """ Add the school of add_school() with its published offer 1, in the term I of NEXT_YEAR, with
    three sections of CI-0112, which the user coordinates: 1 of ann, and 2 and 3 of bob, whose
    lessons start two weeks later in the last one """
    start = datetime.date(NEXT_YEAR, 3, 8)
    add_school(app)
    add_offer(app, 1, year=NEXT_YEAR, start_date=start, weeks=16)
    for number, professor, weeks in ((1, ann, 0), (2, bob, 0), (3, bob, 2)):
        add_offered_section(app, 1, 'CI-0112', [professor], number=number,
            start_date=start + datetime.timedelta(weeks=weeks))
    add_team(app, 'CI-0112', coordinator)

def open_team_sections(app: flask.Flask):
    """ Make the sections of add_team_sections() complementary, with their team, so they may have
    self-enrollment and passwords, which the ones of the careers do not """
    with app.app_context():
        db.session.execute(db.update(CourseSection).values(kind='complementary'))
        db.session.execute(db.update(TeachingTeam).values(kind='complementary'))
        db.session.commit()

def add_plan_courses(app: flask.Flask, plan_id: int, courses: list):
    """ Add courses to the study plan of the given id, as tuples (code, name, credits, term) or
    (code, name, credits, term, unit id), taught by the unit of the plan without one, in the order
    of each term """
    with app.app_context():
        degree = StudyPlan.find(plan_id).degree
        institution_id = degree.institution_id
        for position, (code, name, course_credits, term, *unit_id) in enumerate(courses):
            unit_id = unit_id[0] if unit_id else degree.unit_id
            course = InstitutionCourse.with_code(institution_id, code)
            if course is None and not is_slot(code):
                course = InstitutionCourse(institution_id=institution_id, code=code, name=name,
                    unit_id=unit_id)
                db.session.add(course)
            slot = {} if course else { 'slot_code': code, 'slot_name': name,
                'slot_unit_id': unit_id }
            db.session.add(PlanCourse(plan_id=plan_id, course=course, credits=course_credits,
                term=term, position=position, **slot))
        db.session.commit()

def add_service_courses(app: flask.Flask, unit_id: int, courses: list, **plan) -> int:
    """ Add to the academic unit the degree of its service courses, which the plans of other units
    may have, with a study plan with the given courses, as the ones of add_plan_courses(), and with
    the given fields, in force by default. Return the id of the plan """
    degree_id = add_degree(app, unit_id, code=f'{unit_id}98', level='service',
        title='Cursos de servicio', plans=[{ 'code': f'{unit_id}9801', 'start_year': 2020,
            **plan }])
    with app.app_context():
        plan_id = db.session.scalar(db.select(StudyPlan.id).filter_by(degree_id=degree_id))
    add_plan_courses(app, plan_id, courses)
    return plan_id

def add_plan_student(app: flask.Flask, plan_id: int, # pylint: disable=too-many-arguments
        student_code: str, fullname: str, *, user: TestUser = None, email: str = None) -> int:
    """ Add a student to the study plan of the given id, with the account of the user, if any, and
    the given email, or else the one of their account, or one made from their code. Who is in the
    institution already, by their code, keeps their data. Return the id of their place in the
    plan """
    with app.app_context():
        plan = StudyPlan.find(plan_id)
        institution_id = plan.degree.institution_id
        student = db.session.scalar(db.select(InstitutionStudent).filter_by(
            institution_id=institution_id, student_code=student_code)) or InstitutionStudent(
            institution_id=institution_id, student_code=student_code, fullname=fullname,
            email=email or (user.username if user else f'{student_code.lower()}@example.com'),
            user_id=user and user.id)
        place = PlanStudent(student=student, plan_id=plan.id, degree_id=plan.degree_id)
        db.session.add(place)
        db.session.commit()
        return place.id

def add_emphasis(app: flask.Flask, plan_id: int, name: str, courses: tuple = ()) -> int:
    """ Add an emphasis to the study plan, with the courses of the plan that have the given codes,
    which are only in it and in the others that have them, and return its id """
    with app.app_context():
        plan = db.session.get(StudyPlan, plan_id)
        emphasis = PlanEmphasis(name=name)
        plan.emphases.append(emphasis)
        for item in plan.courses:
            if item.code in courses:
                item.emphases.append(emphasis)
        db.session.commit()
        return emphasis.id

def set_requisites(app: flask.Flask, plan_id: int, requisites: dict):
    """ Give the courses of the study plan their requisites and corequisites, as the database keeps
    them: { code: (requisites, corequisites) } """
    with app.app_context():
        for item in db.session.get(StudyPlan, plan_id).courses:
            item.requisites, item.corequisites = requisites.get(item.code, ('', ''))
        db.session.commit()

# An outline of a course, as the file of a curriculum has it
OUTLINE = { 'hours': { 'theory': 3, 'laboratory': 1.5 },
    'description': { 'es': 'Un curso de *objetos*.\n\nCon proyectos.',
        'en': 'A course of objects.' },
    'general_objective': 'Programar con objetos', 'objectives': { 'zeta': 'Reutilizar código',
        'alfa': 'Probar programas' },
    'references': ['Autora. _Un libro_. 2020', '<script>alert(1)</script>Otro'],
    'concept_map': {
        'objects': { 'name': { 'es': 'Objetos', 'en': 'Objects' }, 'objectives': ['zeta'],
            'concepts': { 'class': 'Clase' },
            'topics': { 'methods': { 'name': 'Métodos', 'concepts': { 'call': 'Invocación' } },
                'tests': { 'name': 'Pruebas', 'objectives': ['alfa', 'zeta'] } } },
        'files': { 'name': 'Archivos', 'objectives': ['alfa'] } } }

def add_outline(app: flask.Flask, course_code: str, start: tuple = (None, ''), **fields) -> int:
    """ Add the outline OUTLINE, with other fields, to the course of an institution, published from
    the year and term of start, or not published, and return its id """
    with app.app_context():
        content, errors = read_content({ **OUTLINE, **fields }, ['es', 'en'])
        assert not errors
        course = db.session.scalar(db.select(InstitutionCourse).filter_by(code=course_code))
        outline = CourseOutline(course_id=course.id, content=content, start_year=start[0],
            start_term=start[1])
        db.session.add(outline)
        course.unit.renew_curriculum()
        db.session.commit()
        return outline.id

def enroll(app: flask.Flask, user: TestUser, section_id: int):
    """ Enroll the user in the section, as its enrollment does """
    with app.app_context():
        db.session.add(Enrollment(user_id=user.id, section_id=section_id))
        db.session.commit()

def add_taken_section(app: flask.Flask, user: TestUser) -> int:
    """ Add the section of the term of today (TERM_SECTION) of the sample course, with the user
    enrolled in it, and return its id """
    section_id = add_section(app, **TERM_SECTION)
    enroll(app, user, section_id)
    return section_id

def add_course_grade(app: flask.Flask, user: TestUser, section_id: int, grade: float | None):
    """ Enroll the user in the section, if they are not in it, and store their grade in it
    (CourseGrade), or none, without the work that earned it """
    with app.app_context():
        section = db.session.get(CourseSection, section_id)
        if not Enrollment.exists(section, user.id):
            db.session.add(Enrollment(user_id=user.id, section_id=section_id))
        if grade is not None:
            store_rows({ user.id: grade }, section_id, section_copy(section, ''))
        db.session.commit()

def progress_data(page) -> dict:
    """ Return the data of the table of the students of a study plan in a page (plan_progress()) """
    return json.loads(html.unescape(re.search(r"data-progress='([^']*)'", page.text)[1]))

def count(app: flask.Flask, model) -> int:
    """ Return the number of rows of the table of the model """
    with app.app_context():
        return db.session.scalar(db.select(db.func.count()).select_from(model))

def check_unreadable_files(client: flask.testing.FlaskClient, url: str, monkeypatch):
    """ Check that the page of the URL of a problem or a page of a course, whose files git cannot
    read (e.g. it takes too long), answers 503 without the details of git, and that it is not
    kept: the next request loads it. Its course must be loaded """
    def fail(*_args, **_kwargs):
        raise GitError('git failed', stderr='fatal: /secret/path')
    MaterialCache.clear()
    with monkeypatch.context() as patch:
        patch.setattr(GitTree, 'entries', fail)
        response = client.get(url)
    assert response.status_code == 503 and '/secret/path' not in response.text
    assert client.get(url).status_code == 200

# Pages --------------------------------------------------------------------------------------------

# Pages of each kind of user, with the sample course, a section where the student is enrolled (the
# ids of both in the URLs), a single sign-on provider ucr, an institution with a unit inside, which
# has another one (1, 2, and 3), the request of another institution of the professor, and the public
# résumé of the student
RESUME_GUID = 'ab' * 16
PAGES = {
    'visitor': ['/', '/user', '/help', '/user?next=/problem/CI0112/sum', f'/resume/{RESUME_GUID}',
        '/unit/1', '/unit/2', '/unit/2?plan=1', '/unit/2?plan=1&emphasis=1', '/unit/2?offer=1',
        '/institutions', '/institutions/1', '/outline/1', '/outline/1?plan=1'],
    'student': ['/', '/user', '/user/resume', '/user/{student_id}', '/user/{professor_id}',
        '/user/{student_id}/resume', '/help', '/course/CI0112', '/problem/CI0112/sum',
        '/problem/CI0112/echo', '/problem/CI0112/picture', '/page/CI0112/cursors',
        '/section/{section_id}/syllabus', '/unit/2?plan=1', '/unit/2?offer=1'],
    'professor': ['/', '/user', '/user/resume', '/user/{professor_id}', '/user/{student_id}',
        '/course/CI0112', '/problem/CI0112/sum',
        '/problem/CI0112/echo', '/problem/CI0112/picture', '/page/CI0112/cursors',
        '/section/{section_id}', '/section/{section_id}/signatures',
        '/section/{section_id}/delete', '/section/{assigned_id}', '/section/{assigned_id}/delete',
        '/section/{section_id}/syllabus', '/section/{assigned_id}/syllabus',
        '/section/{section_id}/student/{student_id}',
        '/section/{section_id}/student/{student_id}/problem/sum',
        '/section/{section_id}/student/{student_id}/page/cursors',
        # The professor heads the unit 2, inside the institution 1, and manages the unit 3
        '/institutions', '/institutions/1', '/admin/units/2/new', '/unit/3',
        '/admin/units/2/sections', '/unit/2?plan=1', '/unit/2?plan=1&emphasis=1',
        '/unit/2?offer=1', '/unit/2?offer=2', '/unit/2?students=1', '/institutions/request'],
    'admin': ['/', '/user', '/user/{professor_id}', '/user/{student_id}',
        '/user/{student_id}/resume', '/admin/users',
        '/admin/users/1', '/admin/users?q=role:student',
        '/admin/sso/new', '/admin/sso/ucr', '/institutions', '/admin/institutions/new',
        '/institutions/1', '/unit/1', '/unit/2', '/admin/units/2/new',
        '/unit/2?plan=1', '/unit/2?plan=2', '/unit/2?offer=2', '/unit/2?students=1', '/outline/2',
        '/admin/units/1/sections', '/admin/institution-requests/1',
        '/section/{section_id}/delete?unit=2',
        '/admin/reports', '/course/CI0112',
        '/problem/CI0112/sum'],
}

def page_urls(site: dict, role: str) -> list:
    """ Return the URLs of the pages of the kind of user, with the ids of the site fixture """
    return [url.format(section_id=site['section_id'], assigned_id=site['assigned_id'],
        student_id=site['student'].id, professor_id=site['professor'].id)
        for url in PAGES[role]]

def page_language(response) -> str | None:
    """ Return the language of the <html> element of the page, written with or without quotes,
    since flask-squeeze minifies the pages """
    match = re.search(r'<html[^>]*\slang="?([\w-]+)', response.text)
    return match[1] if match else None

def cells(response, name: str, tag: str = 'td') -> list:
    """ Return the texts of the cells (td, or th) of the given class in the tables of the page,
    e.g. the usernames of the users page """
    return cells_of(response.text, name, tag)

def cells_of(text: str, name: str, tag: str = 'td') -> list:
    """ Return the texts of the cells of the given class (cells()) in a part of a page """
    pattern = rf'<{tag} [^>]*class="?{name}"?[^>]*>(.*?)</{tag}>'
    return [cell_text(cell) for cell in re.findall(pattern, text, re.DOTALL)]

def cell_text(cell: str) -> str:
    """ Return the text of a cell of its HTML, without the icon that opens the letter to the
    students of a section, whose name is a text in it """
    cell = re.sub(r'<a class="letter_link .*?</a>', '', cell, flags=re.DOTALL)
    return html.unescape(re.sub('<[^>]*>', '', cell)).strip()

def count_queries(app: flask.Flask, request) -> int:
    """ Return the number of statements that the database runs in the call of the function, which
    sends a request """
    statements = []
    def keep(*args):
        statements.append(args[2])
    with app.app_context():
        engine = db.engine
    sqlalchemy.event.listen(engine, 'before_cursor_execute', keep)
    try:
        request()
    finally:
        sqlalchemy.event.remove(engine, 'before_cursor_execute', keep)
    return len(statements)

# Lists of courses of the home page, in the order of the page
COURSE_LISTS = ('prepared_courses', 'taught_courses', 'coordinated_courses', 'enrolled_courses',
    'complementary_courses', 'free_courses', 'available_courses')

def course_lists(response) -> dict:
    """ Return the HTML of each list of courses of the home page (the panel of its tab), as
    {id: HTML}, empty for the lists that the page does not have """
    text = response.text
    starts = { name: match.start() for name in COURSE_LISTS
        if (match := re.search(rf'<section id="?{name}\b', text)) }
    # Each list ends where the next one starts, and the last one with the tabs, after the ones of
    # the courses of the study plans
    last = text.find('</tab-control>', max(starts.values(), default=0))
    ends = { name: min((start for start in starts.values() if start > starts[name]),
        default=last if last >= 0 else len(text)) for name in starts }
    return { name: text[starts[name]:ends[name]] if name in starts else ''
        for name in COURSE_LISTS }

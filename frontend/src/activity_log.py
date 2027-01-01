""" Activity log of the web application, and its export for statistical software.

Each event (a login, a page visit, a run...) is a row of a TSV file per month with a few fixed
columns, and a data column with the fields of each kind of event as a JSON object, so new kinds of
materials add fields, not columns. The files of the solution of each new run are appended to a code
file per month, and the src field of its data tells where they are. Log folder (LOG_FOLDER in
DATA_FOLDER), with two files per month (UTC), whatever the number of runs:

    log-202611-events.tsv            # events of November 2026, first row has the columns
    log-202611-code.txt              # files of the solutions of the runs of November 2026

Administrators download two zip archives made on demand from the log (LogController), also written
by the command line of the server (manage.py log|submissions). The log archive has the files of
the log (log/) and these tables (analysis/), which statistical software reads and joins by their
guid and course/material columns:

    analysis/events.tsv     # every event, without its data
    analysis/runs.tsv       # a row per run: language, code files, problem and commits, verdicts
    analysis/tests.tsv      # a row per test case of each run: its status and wall time
    analysis/materials.tsv  # the materials of the courses, with their parent, from the course repos

The submissions archive rebuilds what each user sent, with the problem as it was in the course
commit of the run, found in its professor repo by the problem_folder of the run (see
problems/problem_version.py), to run the submissions again:

    submissions.tsv                                 # index: a row per submission
    submissions/<user>/<course>/<material>/
        problem.es.adoc                             # statement (.adoc, .md, or .html)
        initial/                                    # initial code
        tests/input001.txt, tests/output001.txt...  # test cases
        <YYYYMMDD_HHMMSS>/solution.cpp, tree.hpp... # files of the solution
                         /result.tsv                # verdict of each test case

See "Activity log" in design/readme.adoc """
import datetime
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import zipfile

import flask
from flask import current_app as app

import vyg
from problems.problem_version import problem_location
from repos.git_repo import GIT_ENV, GIT_OPTIONS

# Folder inside DATA_FOLDER where the activity log is written
LOG_FOLDER = 'log'

# Columns of the events files, in order. Empty cells are values that do not apply to the event:
#   time: date and time in UTC, ISO 8601 with a space and milliseconds, e.g. 2026-11-08
#   14:03:12.345. Runs have the time when they arrived, though they are written when they end
#   guid: random global unique identifier of the event, to join the tables of the log archive and
#   the run log of the backend
#   user, role: logged user and the letters of their roles (ROLE_LETTERS, e.g. PR), or the typed
#   username of a failed login
#   address: network address of the client (see TRUSTED_PROXIES in config.py)
#   event: what happened, see EVENTS
#   path: page of the request, e.g. /problem/CI0112/hello
#   course, section_code, material, type: the material of the event, by its name, unique in the
#   course, and its type (course, problem...). Its place in the course comes from the course repo.
#   The code of the section of the event is the one of the user in the course for what they do in
#   it (visits, runs, answers...), NO_SECTION_CODE of courses/course_section.py without enrollment,
#   or the one of the section that a professor or an enrollment changed
#   data: JSON object with the fields of the event, e.g. the language, code, and verdicts of a run
COLUMNS = ('time', 'guid', 'user', 'role', 'address', 'event', 'path', 'course', 'section_code',
    'material', 'type', 'data')

# Events logged, as documented in design/readme.adoc. log_event() rejects others, so the values of
# the event column are always known by the analysis scripts
EVENTS = ('visit', 'login', 'login_failed', 'login_blocked', 'logout', 'session_end', 'preferences',
    'resume_edit', 'resume_link', 'user_create', 'user_admin', 'run_new', 'run_repeated',
    'run_rejected', 'run_failed', 'save', 'save_rejected', 'log_download', 'sso_provider',
    'user_update', 'user_suspend', 'user_activate', 'user_delete', 'academic_unit',
    'institution_request', 'unit_professor', 'degree', 'study_plan', 'plan_course',
    'plan_emphasis', 'course_outline', 'plan_student', 'plan_offer', 'offered_section',
    'teaching_team', 'repo_job', 'repo_origin', 'professor_repo', 'section_edit', 'section_delete',
    'section_assistant', 'office_hours', 'section_syllabus', 'section_student',
    'section_deadline', 'student_deadline', 'assessment_apply', 'section_update',
    'course_enroll', 'course_enroll_failed', 'course_withdraw', 'answer', 'answer_rejected',
    'info', 'concept_assess', 'concept_lookup', 'task_grade', 'task_dates', 'grades_view',
    'start', 'stop')

# Letters of the roles of users in the role column, from the lowest to the highest as users.ROLES,
# which checks that both have the same roles. users.py imports this module, so it cannot be the
# other way. A user without roles is written as NO_ROLES
ROLE_LETTERS = { 'student': 'S', 'assistant': 'A', 'professor': 'P', 'staff': 'F',
    'admin': 'R' }
NO_ROLES = '-'
# Fields of each test case of a run that the log keeps
TEST_FIELDS = ('status', 'wall_time')
# Seconds to wait for git to write the files of a problem in a commit for the submissions archive
GIT_ARCHIVE_TIMEOUT = 60

# Logging ------------------------------------------------------------------------------------------

# Functions that receive each event after it is written, see add_listener()
listeners = []

def add_listener(listener):
    """ Call the function with each event that is logged from now on, as a dictionary of its cells,
    and its moment, e.g. to count the activity of the users (daily_activity.py, which uses modules
    that import this one). It must handle its own errors: the event was already logged """
    if listener not in listeners:
        listeners.append(listener)

def log_event(event: str, data: dict = None, when: datetime.datetime = None, **cells):
    """ Log an event with the given data and cells, named as COLUMNS, at the moment when (now by
    default), which chooses its time cell and month file. The guid, and the user, roles, address,
    and path of the current request (if any) are filled unless given. The role cell is given as a
    list of roles, or None for a user who is not known. A failure to write is logged in the error
    log, it never stops the request """
    if event not in EVENTS or not set(cells) <= set(COLUMNS) - {'time'}:
        raise ValueError(f'invalid event {event} or columns {list(cells)}')
    if 'role' in cells:
        cells['role'] = role_letters(cells['role']) if cells['role'] is not None else None
    when = when or vyg.TsvLog.now()
    row = { **request_cells(), **cells, 'event': event, 'data': data }
    event_log().write(row, when)
    for listener in listeners:
        listener(row, when)

def event_log(folder: str = None) -> vyg.TsvLog:
    """ Return the activity log in the given folder, by default the one of DATA_FOLDER """
    return vyg.TsvLog(folder or log_folder(), COLUMNS)

def request_cells() -> dict:
    """ Return the cells of the current request: logged user, role, address, and path. The command
    line (e.g. manage.py) has no request, so it returns no cells """
    if not flask.has_request_context():
        return {}
    user = flask.session.get('user') or {}
    return {
        'user': user.get('email'),
        'role': role_letters(user.get('roles', ())) if user else None,
        'address': flask.request.remote_addr,
        'path': flask.request.path,
    }

def role_letters(roles) -> str:
    """ Return the letters of the roles (a list of names) from the lowest to the highest, e.g. PR
    for a professor who is also an administrator, or NO_ROLES if they have none. Unknown roles are
    left out """
    return ''.join(letter for role, letter in ROLE_LETTERS.items() if role in roles) or NO_ROLES

def is_page_visit() -> bool:
    """ Return whether the user opened the page of the request, instead of a script of the page that
    asked for it (fetch() sends Sec-Fetch-Dest: empty), such as a search while the user types """
    return flask.request.headers.get('Sec-Fetch-Dest') != 'empty'

def log_visit():
    """ Log the visit to a page of data tables, unless a script of the page asked for it, which is
    not a visit """
    if is_page_visit():
        log_event('visit')

def log_run(event: str, run_data: dict, result_json: str = None, when: datetime.datetime = None,
        **cells):
    """ Log a run event that arrived at the moment when, with its data (language, src...) and the
    verdicts of its ExecutionResult in JSON, if any """
    log_event(event, { **run_data, **vyg.summarize_result(result_json, TEST_FIELDS) }, when,
        **cells)

def append_code(files: dict, when: datetime.datetime) -> list | None:
    """ Append the files of a run ({name: code}) to the code file of the month of when, the arrival
    of the run, and return where they are, the src field of the data of the run event, or None if
    they could not be appended (see vyg.TsvLog.append_code()) """
    return event_log().append_code(files, when)

# Files --------------------------------------------------------------------------------------------

def log_folder() -> str:
    """ Return the folder of the activity log in DATA_FOLDER """
    return os.path.join(app.config['DATA_FOLDER'], LOG_FOLDER)

# Columns of the tables of the analysis folder. Runs and tests are joined by the guid of the run
EVENT_COLUMNS = tuple(column for column in COLUMNS if column != 'data')
RUN_COLUMNS = ('guid', 'time', 'user', 'course', 'section_code', 'material', 'event', 'language',
    'files', 'size', 'problem_folder', 'course_commit', 'problem_commit', 'student_commit',
    'shared_section_code', 'unsaved', 'status', 'passed', 'tests', 'grade', 'wall_time', 'reason')
TEST_COLUMNS = ('run_guid', 'test', 'status', 'wall_time')
MATERIAL_COLUMNS = ('course', 'repo', 'material', 'type', 'parent', 'depth', 'title')
# Columns of the index of the submissions archive: folder has the submission, and problem the folder
# with the files of its problem in the course commit of its run (empty if they could not be
# recovered)
SUBMISSION_COLUMNS = ('guid', 'time', 'user', 'course', 'section_code', 'material', 'event',
    'language', 'files', 'size', 'problem_folder', 'course_commit', 'problem_commit',
    'student_commit', 'status', 'passed', 'tests', 'folder', 'problem')

# Run events whose code was appended to the code file, so they are submissions. Repeated runs answer
# the result of the same code, and rejected runs did not run
SUBMISSION_EVENTS = ('run_new', 'run_failed')
# Commits of git: SHA-1, or SHA-256 in repos that use it. Others are not passed to git
COMMIT_PATTERN = re.compile('[0-9a-f]{40}|[0-9a-f]{64}')
# Files of a problem folder that the submissions archive takes from the course repo: the statements
# (as ProblemLoader, by extension), the initial code, and the test cases. Other files, such as the
# solutions of the professors, are left out
STATEMENT_EXTENSIONS = ('.adoc', '.html', '.md')
PROBLEM_SUBFOLDERS = ('initial', 'tests')
# Characters of usernames and material names that are kept in the folders of the submissions
UNSAFE_NAME_CHARACTERS = re.compile(r'[^\w.@-]')

# Reading ------------------------------------------------------------------------------------------

def read_events(folder: str):
    """ Yield each event of the log folder as a dictionary of its cells, in order of time, with
    its data parsed """
    yield from event_log(folder).read()

def run_tests(data: dict) -> list:
    """ Return the test cases of the data of a run that are objects """
    tests = data.get('tests')
    return [test for test in tests if isinstance(test, dict)] if isinstance(tests, list) else []

def is_number(value) -> bool:
    """ True if the value is an int or float (not a bool) """
    return isinstance(value, (int, float)) and not isinstance(value, bool)

# Analysis tables ----------------------------------------------------------------------------------

def event_rows(folder: str):
    """ Yield the rows of events.tsv """
    yield from read_events(folder)

def run_rows(folder: str):
    """ Yield the rows of runs.tsv: the fields of the data of each run event, the count and size of
    the files of its code, and the count and total wall time of its test cases """
    for event in read_events(folder):
        if not event['event'].startswith('run'):
            continue
        data = event['data']
        tests = run_tests(data) if 'tests' in data else None
        row = { **data, **code_columns(data),
            **{ column: event[column] for column in EVENT_COLUMNS } }
        row['tests'] = len(tests) if tests is not None else None
        row['wall_time'] = round(sum(test['wall_time'] for test in tests
            if is_number(test.get('wall_time'))), 3) if tests else None
        yield row

def code_columns(data: dict) -> dict:
    """ Return the files and size columns of a run: the count of the files of its solution and
    their bytes in UTF-8, from the src field of its data, or empty cells if it has no valid src
    (e.g. a repeated run). The list of src is never a cell: it would be written as Python """
    src = data.get('src')
    if not vyg.TsvLog.is_valid_src(src):
        return { 'files': None, 'size': None }
    return { 'files': len(src), 'size': sum(entry['size'] for entry in src) }

def test_rows(folder: str):
    """ Yield the rows of tests.tsv: each test case of each run, numbered from 1 """
    for event in read_events(folder):
        if event['event'].startswith('run'):
            for number, test in enumerate(run_tests(event['data']), 1):
                yield { 'run_guid': event['guid'], 'test': number, 'status': test.get('status'),
                    'wall_time': test.get('wall_time') }

def material_rows(load_courses):
    """ Yield the rows of materials.tsv: every material of the courses that load_courses() returns,
    as they are now in their repos, with the name of the material that contains it, and its depth
    in the course. A course that several repos have is once in each one, which starts the
    problem_folder of the runs """
    try:
        courses = load_courses()
    except (OSError, ValueError, TypeError):
        app.logger.exception('could not load the courses for the materials table')
        return
    for course in courses:
        yield from walk_materials(course, course, None, 0)

def walk_materials(course, material, parent, depth: int):
    """ Yield the row of the material and of the materials it contains, depth first """
    yield { 'course': course.name, 'repo': course.repo, 'material': material.name,
        'type': material.type or 'course', 'parent': parent.name if parent else None,
        'depth': depth, 'title': material.title }
    for child in material.contents:
        yield from walk_materials(course, child, material, depth + 1)

# Tables of the analysis folder made from the log, with their columns and the function that yields
# their rows. materials.tsv is made from the courses
TABLES = {
    'events.tsv': (EVENT_COLUMNS, event_rows),
    'runs.tsv': (RUN_COLUMNS, run_rows),
    'tests.tsv': (TEST_COLUMNS, test_rows),
}

# Archives ----------------------------------------------------------------------------------------

def write_log_archive(zip_file: zipfile.ZipFile, folder: str, load_courses):
    """ Write the files of the log folder in log/, and the analysis tables in analysis/. The
    materials table has the courses that load_courses() returns """
    # The code of a run is appended before its event is written, so copying the code files after
    # the events files keeps every src of the archive inside its copy of the code file, also when
    # runs append code meanwhile (sorted() keeps the order of the files of each group)
    for path in sorted(log_files(folder),
            key=lambda path: vyg.TsvLog.is_code_file(os.path.basename(path))):
        zip_file.write(path, os.path.join(LOG_FOLDER, os.path.relpath(path, folder)))
    # A zip archive writes one file at a time, so each table reads the log again
    for name, (columns, rows) in TABLES.items():
        write_table(zip_file, f'analysis/{name}', columns, rows(folder))
    write_table(zip_file, 'analysis/materials.tsv', MATERIAL_COLUMNS, material_rows(load_courses))

def log_files(folder: str):
    """ Yield the paths of the regular files of the log folder. Symbolic links, which could point
    out of the log, and the temporary files of vyg.TsvLog (they start with a dot) are skipped """
    for parent, _, filenames in os.walk(folder):
        for filename in sorted(filenames):
            path = os.path.join(parent, filename)
            if not filename.startswith('.') and not os.path.islink(path) and os.path.isfile(path):
                yield path

def write_table(zip_file: zipfile.ZipFile, name: str, columns: tuple, rows):
    """ Write the rows (dictionaries) as a TSV file with the given columns in the archive """
    with zip_file.open(zip_info(name), 'w') as file:
        file.write(('\t'.join(columns) + '\n').encode('utf-8'))
        for row in rows:
            line = '\t'.join(vyg.TsvLog.format_cell(row.get(column)) for column in columns) + '\n'
            file.write(line.encode('utf-8'))

def zip_info(name: str) -> zipfile.ZipInfo:
    """ Return the information of a new file of a zip archive, compressed and dated now. A file
    without date would be dated in 1980 """
    info = zipfile.ZipInfo(name, datetime.datetime.now().timetuple()[:6])
    info.compress_type = zipfile.ZIP_DEFLATED
    return info

def write_submissions_archive(zip_file: zipfile.ZipFile, folder: str, _load_courses):
    """ Write a folder for each problem that each user ran, with the statement, initial code, and
    test cases of the problem as they were in the course commit of their first run, and a folder
    for each submission with its code and the verdict of each test case. A submission judged by
    another commit of the course has its own copy of those files. submissions.tsv is the index of
    the submissions. The problems are found in their professor repos by the problem_folder of each
    run, so the courses are not needed (_load_courses keeps the parameters of ARCHIVES) """
    with tempfile.TemporaryDirectory() as cache_folder:
        problems = ProblemFiles(cache_folder)
        used_folders = set()
        index = []
        for event in read_events(folder):
            data = event['data']
            if (event['event'] not in SUBMISSION_EVENTS
                    or not vyg.TsvLog.is_valid_src(data.get('src'))):
                continue
            submission = submission_folder(event, used_folders)
            if not submission:
                continue
            write_submission(zip_file, folder, submission, event)
            problem_files = problems.write_for(zip_file, submission,
                (data.get('problem_folder'), data.get('course_commit')))
            index.append({ **data, **code_columns(data), **event, 'folder': submission,
                'problem': problem_files,
                'tests': len(run_tests(data)) if 'tests' in data else None })
        write_table(zip_file, 'submissions.tsv', SUBMISSION_COLUMNS, index)

def write_submission(zip_file: zipfile.ZipFile, folder: str, submission: str, event: dict):
    """ Write the files of the submission (its run event), read from the code file of its month,
    and the verdict of each test case in its folder of the archive """
    data = event['data']
    files = event_log(folder).read_code(event['time'], data['src'])
    if files is not None:
        language = data.get('language')
        # The names are checked as the judge checks a submission, so a name never leaves the
        # folder of the submission in the archive. The sizes are not: they were checked with the
        # limits of config.py when the run arrived, which may have changed since
        error = (vyg.solution_names_error(files, language) if isinstance(language, str)
            else 'invalid language')
        if error:
            app.logger.warning('invalid code of the event %s in the log: %s', event['guid'], error)
        else:
            for name, code in files.items():
                zip_file.writestr(f'{submission}/{name}', code)
    tests = [{ 'test': number, 'status': test.get('status'), 'wall_time': test.get('wall_time') }
        for number, test in enumerate(run_tests(data), 1)]
    if tests:
        write_table(zip_file, f'{submission}/result.tsv', TEST_COLUMNS[1:], tests)

def submission_folder(event: dict, used_folders: set):
    """ Return the folder of the submission in the archive, named by its user, course, material,
    and time, or None if its time is not valid. Names come from users and URLs, so they are made
    safe for file systems. A second submission at the same second gets the guid of its event """
    try:
        time = datetime.datetime.fromisoformat(event['time'])
    except ValueError:
        return None
    parts = [safe_name(event[column]) for column in ('user', 'course', 'material')]
    folder = '/'.join(['submissions', *parts, time.strftime('%Y%m%d_%H%M%S')])
    if folder in used_folders:
        folder += f'_{safe_name(event["guid"])}'
    used_folders.add(folder)
    return folder

def safe_name(name: str) -> str:
    """ Return the name as a folder name: characters other than letters, digits, and .@-_ become
    underscores, and names that are empty or start with a dot get an underscore before """
    name = UNSAFE_NAME_CHARACTERS.sub('_', name)
    return '_' + name if not name or name.startswith('.') else name

# Problems -----------------------------------------------------------------------------------------

class ProblemFiles:
    """ The files of problems in commits of their professor repos, for the submissions archive.
    Each problem folder is taken once per commit with git archive, in a tar file of a temporary
    folder, and its statement, initial code, and test cases are copied to the archive as many times
    as needed """

    def __init__(self, cache_folder: str):
        """ Keep the tar files of the problems in the given temporary folder """
        self.cache_folder = cache_folder
        # (tar path, problem folder in the repo) by (problem_folder, course_commit), None if they
        # were not found
        self.tars = {}
        # Commit of the problem files in the folder of each user and problem, None if they failed
        self.folder_commits = {}

    def write_for(self, zip_file: zipfile.ZipFile, submission: str, key: tuple):
        """ Write the files of the problem (problem_folder, course_commit) of the submission
        folder, and return the folder of the archive that has them, or None if they are not
        available. The folder of the user and problem (the parent of the submission) gets the files
        of the commit of its first submission, and later submissions judged by another commit get
        their own """
        user_folder = os.path.dirname(submission)
        commit = key[1]
        if user_folder not in self.folder_commits:
            written = self.write(zip_file, key, user_folder)
            self.folder_commits[user_folder] = commit if written else None
        folder_commit = self.folder_commits[user_folder]
        if folder_commit is not None and folder_commit == commit:
            return user_folder
        return submission if self.write(zip_file, key, submission) else None

    def write(self, zip_file: zipfile.ZipFile, key: tuple, target: str) -> bool:
        """ Write the statement, initial code, and test cases of the problem (problem_folder,
        course_commit) in the target folder of the archive. Return False if they are not
        available """
        if key not in self.tars:
            self.tars[key] = self.fetch(*key)
        if not self.tars[key]:
            return False
        tar_path, problem_path = self.tars[key]
        with tarfile.open(tar_path) as tar:
            for member in tar:
                path = os.path.relpath(os.path.normpath(member.name), problem_path)
                # The largest file that a problem loads: one test case may have all its size
                if (member.isreg() and member.size <= app.config['MAX_PROBLEM_SIZE']
                        and is_problem_file(path)):
                    with tar.extractfile(member) as source, zip_file.open(
                            zip_info(f'{target}/{path}'), 'w') as destination:
                        shutil.copyfileobj(source, destination)
        return True

    def fetch(self, problem_folder, commit):
        """ Return the tar file of the problem folder in the commit of its professor repo, and the
        path of the problem folder in the repo, or None if the folder or the commit are not valid
        (they come from the log, see problem_location()), or the folder was not in that commit.
        The problem is found by its folder, so it is recovered also if it was moved or removed
        after the run. git archive is stopped after GIT_ARCHIVE_TIMEOUT """
        location = problem_location(problem_folder)
        if not location or not isinstance(commit, str) or not COMMIT_PATTERN.fullmatch(commit):
            return None
        clone, problem_path = location
        problem_path = problem_path or '.'
        tar_path = os.path.join(self.cache_folder, f'{len(self.tars)}.tar')
        try:
            with open(tar_path, 'wb') as tar_file:
                # Folder names of course repos may have the characters of git patterns
                process = subprocess.run(['git', *GIT_OPTIONS, '-C', clone, '--literal-pathspecs',
                    'archive', '--format=tar', commit, '--', problem_path], stdout=tar_file,
                    stderr=subprocess.PIPE, timeout=GIT_ARCHIVE_TIMEOUT, check=False,
                    env={ **os.environ, **GIT_ENV })
        except (OSError, subprocess.TimeoutExpired):
            app.logger.exception('could not get %s in commit %s', problem_folder, commit)
            return None
        if process.returncode != 0:
            app.logger.warning('problem %s not in commit %s', problem_folder, commit)
            return None
        return tar_path, problem_path

def is_problem_file(path: str) -> bool:
    """ True if the path, relative to the problem folder, is a statement, initial code, or test
    case, that the submissions archive takes """
    path = os.path.normpath(path)
    if path.startswith('..') or os.path.isabs(path):
        return False
    parts = path.split('/')
    if len(parts) == 1:
        return os.path.splitext(path)[1] in STATEMENT_EXTENSIONS
    return parts[0] in PROBLEM_SUBFOLDERS

# Archives that may be exported, with the function that writes them
ARCHIVES = {
    'log': write_log_archive,
    'submissions': write_submissions_archive,
}

def write_archive(kind: str, file, load_courses):
    """ Write the archive of the given kind of ARCHIVES in the binary file. load_courses() returns
    the courses for the materials table. The callers pass it, because the module of courses
    imports this one (through users.py) """
    with zipfile.ZipFile(file, 'w', compression=zipfile.ZIP_DEFLATED) as zip_file:
        ARCHIVES[kind](zip_file, log_folder(), load_courses)

# Download -----------------------------------------------------------------------------------------

class LogController:
    """ Lets administrators download the activity log """

    @staticmethod
    def download(kind: str, load_courses):
        """ Send the archive of the given kind (log or submissions) as a zip file to an
        administrator, with the courses that load_courses() returns. It is built in a temporary
        file, not in memory, because the log grows with the use of the judge """
        user = flask.session.get('user')
        if not user or 'admin' not in user.get('roles', ()):
            flask.abort(403)
        log_event('log_download', { 'archive': kind })
        archive = tempfile.TemporaryFile()
        try:
            write_archive(kind, archive, load_courses)
        except OSError:
            archive.close()
            app.logger.exception('could not build the %s archive', kind)
            flask.abort(500)
        archive.seek(0)
        date = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%d')
        # send_file closes the archive after sending it, and the system deletes the temporary file
        return flask.send_file(archive, mimetype='application/zip', as_attachment=True,
            download_name=f'vygoj-{kind}-{date}.zip')

""" Background jobs on the repos of a user, which take too long or too many resources for a
request: on the student repo, zip the last solutions, zip a copy of the repo with its history and
a working tree, and push the repo to the remote of the user; on each professor repo, clone it or
pull its changes, update its courses, and convert their pages (pages/page_conversion.py). A
request starts the job as a separate process,
`python manage.py repo-job <kind> <username> [<repo id>]`, with the lowest priority of the
operating system and a time limit, and the page asks for its state until it ends. The state is
kept in files, so it survives reloads, other browsers and computers, and restarts of the gunicorn
workers. A job of a professor repo is named <kind>_<repo id> (e.g. pull_7):

    user/<username>/jobs/<name>.json    # state: running, done, or failed, with times and message
    user/<username>/jobs/<name>.lock    # locked by the process while it runs
    user/<username>/jobs/<name>.log     # output of the last process, for the administrators
    user/<username>/jobs/<name>.zip     # the zip made by the job, kept for REPO_ZIP_RETENTION,
                                        # or until the repo gets a new version

A user runs one job of each name at a time, a minute after the last start of that name at least
(5 seconds for the pulls of a local origin, only in development, see professor_repo.py), and the
server at most REPO_MAX_JOBS. The command line runs a pull in its own process at any time
(manage.py pull, run_here()) """

import fcntl
import glob
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import zipfile

from flask import current_app as app
from flask.helpers import get_debug_flag

import vyg
from courses.repo_course import MAX_REPORTED_NAMES, parse_courses, sync_courses
from pages.page_conversion import prepare_pages
from repos.disk_space import delete_expired_zips, disk_low
from repos.git_repo import JOBS_FOLDER, NICENESS, GitError, jobs_pattern, user_folder
from repos.professor_repo import (CloneError, CourseRepo, ProfessorRepo, is_local_url,
    local_origin)
from repos.ssh_key import UserKey
from repos.student_repo import StudentRepo
from settings import SettingsError

# Kinds of jobs, the ones that make a zip, the ones of a professor repo, which need its id, and
# the ones that write in DATA_FOLDER, which do not start when its disk is low (disk_low())
JOB_KINDS = ('solutions', 'history', 'push', 'pull')
ZIP_KINDS = ('solutions', 'history')
PROFESSOR_KINDS = ('pull',)
DISK_KINDS = ('solutions', 'history', 'pull')
# Seconds that a new process may take to take its lock. Until then a job without lock is starting;
# after it, a job without lock that did not finish was interrupted (e.g. the server restarted)
STARTUP_GRACE = 30
# Seconds between two starts of a job of a user, so they cannot keep the server busy with jobs,
# and between two pulls of a local origin, which only run in development (professor_repo.py)
JOB_INTERVAL = 60
LOCAL_JOB_INTERVAL = 5
# Seconds of the time limit of a pull that the conversion of its pages leaves for the cleanup of
# the converted pages and the end of the job
PAGES_MARGIN = 10
# Seconds that a process waits for its lock, which a request may hold for a moment to check it,
# and seconds between its tries
LOCK_WAIT = 2
LOCK_INTERVAL = 0.1
# Script that runs the jobs, in the folder of the sources (src)
MANAGE_SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    'manage.py')
# Message codes of the jobs, which the page translates: errors of the request that starts a job,
# results of the jobs, and causes of their failures
RUNNING, BUSY, TOO_SOON, DISK_FULL = 'running', 'busy', 'too_soon', 'disk_full'
UP_TO_DATE, PUSHED, CLONED, PULLED = 'up_to_date', 'pushed', 'cloned', 'pulled'
EMPTY, TOO_BIG, NO_ORIGIN, INVALID_URL, TIMEOUT, INTERRUPTED, FAILED = (
    'empty', 'too_big', 'no_origin', 'invalid_url', 'timeout', 'interrupted', 'failed')
# Fields of the state of a done job that the page receives, besides its times and message: the
# expiration of a zip, and the courses found by a pull, with the names that other repos have, the
# number of courses that are not valid, and the includes of the catalog that could not be used
RESULT_FIELDS = ('expires', 'courses', 'skipped', 'invalid', 'include_errors')
# Causes of failed pushes, clones, and pulls, by a text of the error output of git or ssh
REMOTE_ERRORS = (
    ('Remote branch main not found', 'no_main'),
    ("couldn't find remote ref", 'no_main'),
    ('Host key verification failed', 'host_key'),
    ('Permission denied', 'denied'),
    ('Repository not found', 'not_found'),
    ('does not appear to be a git repository', 'not_found'),
    ('[rejected]', 'rejected'),
    ('[remote rejected]', 'rejected'),
    ('Could not resolve hostname', 'connect'),
    ('Connection timed out', 'connect'),
    ('Connection refused', 'connect'),
    ('Network is unreachable', 'connect'),
)

# Processes started by this gunicorn worker. They are reaped when the worker starts another one,
# so they do not stay as zombies after they end
_children = []

class RepoJobError(Exception):
    """ A job that cannot start or failed, with the code of its message """

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code

class JobTimeout(Exception):
    """ The time limit of a job ended. Not a TimeoutError, which is an OSError that the code of
    the job may catch """

class RepoJob:
    """ A job of a kind on the student repo of a user, or on one of their professor repos """

    def __init__(self, username: str, kind: str, repo_id: int = None):
        """ Find the files of the job. Raise ValueError if the kind is not valid, or the id of
        the professor repo is missing in a job of a professor repo, or given in another one """
        if kind not in JOB_KINDS or (kind in PROFESSOR_KINDS) != (repo_id is not None):
            raise ValueError(f'invalid kind of job: {kind!r}')
        if repo_id is not None and (isinstance(repo_id, bool) or not isinstance(repo_id, int)
                or repo_id <= 0):
            raise ValueError(f'invalid repo id: {repo_id!r}')
        self.username = username
        self.kind = kind
        self.repo_id = repo_id
        self.name = kind if repo_id is None else f'{kind}_{repo_id}'
        self.folder = os.path.join(user_folder(username), JOBS_FOLDER)
        self.files = job_files(self.folder, self.name)
        # Fields that the job adds to its state when it is done, e.g. the hash of the solutions
        # that its zip has
        self.result = {}
        # When the time limit of the job ends, in seconds of time.monotonic(), set by run()
        self.deadline = 0.0

    # State ---------------------------------------------------------------------------------------

    def state(self) -> dict:
        """ Return the state of the job for the page: state (none, running, done, or failed),
        started, finished, and expires (of the zip) in seconds since the epoch, and the code of
        its message. A zip that expired, or was made from an older version of the repo, is
        deleted, so the user makes a new one """
        state = read_state(self.files['json'])
        if state.get('state') == 'running' and not is_running(self.files, state):
            state = { **state, 'state': 'failed', 'message': INTERRUPTED }
        if self.kind in ZIP_KINDS and state.get('state') == 'done':
            expires = state.get('finished', 0) + app.config['REPO_ZIP_RETENTION']
            if (expires <= time.time() or not os.path.isfile(self.files['zip'])
                    or state.get('solutions_hash') != self.solutions_hash()):
                remove_file(self.files['zip'])
                return { 'state': 'none' }
            state['expires'] = expires
        return { key: state[key] for key in ('state', 'started', 'finished', 'message',
            *RESULT_FIELDS) if key in state } or { 'state': 'none' }

    def solutions_hash(self) -> str | None:
        """ Return the hash of the solutions of the student repo of the user (see
        StudentRepo.solutions_hash()), or None if it cannot be read """
        try:
            return StudentRepo(self.username).solutions_hash()
        except (GitError, OSError, ValueError):
            app.logger.exception('could not read the solutions of the repo of %s', self.username)
            return None

    def zip_path(self) -> str | None:
        """ Return the path of the zip of the job, or None if it is not ready or expired """
        return self.files['zip'] if self.state().get('state') == 'done' else None

    def write_state(self, **state):
        """ Replace the state of the job. The file is replaced at once, so it is never read half
        written """
        os.makedirs(self.folder, mode=0o700, exist_ok=True)
        with tempfile.NamedTemporaryFile('w', dir=self.folder, delete=False,
                encoding='utf-8') as file:
            json.dump({ 'kind': self.kind, **state }, file)
        os.replace(file.name, self.files['json'])

    # Start (in a request) -------------------------------------------------------------------------

    def start(self):
        """ Start the job as a separate process. Raise RepoJobError if this job is running or
        started less than interval() seconds ago, the server runs REPO_MAX_JOBS jobs, or the job
        writes in DATA_FOLDER and its disk is low """
        reap_children()
        delete_expired_zips()
        state = read_state(self.files['json'])
        if is_running(self.files, state):
            raise RepoJobError(RUNNING)
        if time.time() - state.get('started', 0) < self.interval():
            raise RepoJobError(TOO_SOON)
        if count_running() >= app.config['REPO_MAX_JOBS']:
            raise RepoJobError(BUSY)
        if self.kind in DISK_KINDS and disk_low():
            raise RepoJobError(DISK_FULL)
        self.write_state(state='running', started=int(time.time()))
        try:
            with open(self.files['log'], 'w', encoding='utf-8') as log:
                # A new session, so the process goes on if the worker that started it stops.
                # Without shell: the username is one argument, whatever it has. The process
                # outlives this request, so it is not waited in a with block, but reaped later
                repo = [] if self.repo_id is None else [str(self.repo_id)]
                _children.append(subprocess.Popen( # pylint: disable=consider-using-with
                    [sys.executable, MANAGE_SCRIPT, 'repo-job', self.kind, self.username, *repo],
                    cwd=os.path.dirname(MANAGE_SCRIPT), stdin=subprocess.DEVNULL, stdout=log,
                    stderr=subprocess.STDOUT, start_new_session=True))
        except OSError:
            self.write_state(state='failed', finished=int(time.time()), message=FAILED)
            raise

    def interval(self) -> int:
        """ Return the seconds between two starts of the job: fewer for the pulls of a local
        origin, so a professor tests their changes in development without waiting """
        if self.kind == 'pull':
            repo = self.professor_repo()
            if repo and is_local_url(repo.url):
                return LOCAL_JOB_INTERVAL
        return JOB_INTERVAL

    def run_here(self) -> int:
        """ Run the job in this process, as the command line does (manage.py pull), at any
        interval from its last start. Return the exit status: 0 if it was done. Raise RepoJobError
        if it is running, or it writes in DATA_FOLDER and its disk is low """
        if is_running(self.files, read_state(self.files['json'])):
            raise RepoJobError(RUNNING)
        if self.kind in DISK_KINDS and disk_low():
            raise RepoJobError(DISK_FULL)
        self.write_state(state='running', started=int(time.time()))
        return self.run()

    # Run (in the process of the job) --------------------------------------------------------------

    def run(self) -> int:
        """ Do the job, with the lowest priority and a time limit, and write its result in its
        state. Return the exit status: 0 if it was done """
        with open(self.files['lock'], 'a', encoding='utf-8') as lock:
            if not vyg.take_lock(lock, LOCK_WAIT, LOCK_INTERVAL):
                # Another process runs this job, and writes its state
                return 1
            os.nice(NICENESS)
            started = read_state(self.files['json']).get('started', int(time.time()))
            state, message = 'failed', FAILED
            time_limit = self.time_limit()
            self.deadline = time.monotonic() + time_limit
            signal.signal(signal.SIGALRM, stop_job)
            signal.alarm(time_limit)
            try:
                message = getattr(self, f'run_{self.kind}')()
                state = 'done'
            except (RepoJobError, CloneError) as error:
                message = error.code
            except JobTimeout:
                message = TIMEOUT
            except GitError as error:
                app.logger.exception('repo job %s of %s failed', self.name, self.username)
                message = TIMEOUT if error.timed_out else remote_error(error.stderr)
            except (OSError, ValueError):
                app.logger.exception('repo job %s of %s failed', self.name, self.username)
            finally:
                signal.alarm(0)
            self.write_state(state=state, started=started, finished=int(time.time()),
                message=message, **(self.result if state == 'done' else {}))
        return 0 if state == 'done' else 1

    def time_limit(self) -> int:
        """ Return the seconds that the job may take: a clone of a professor repo may bring many
        materials, and a pull only their changes """
        if self.kind != 'pull':
            return app.config['REPO_JOB_TIMEOUT']
        repo = self.professor_repo()
        if repo and repo.clone().is_clone():
            return app.config['PROFESSOR_REPO_PULL_TIMEOUT']
        return app.config['PROFESSOR_REPO_CLONE_TIMEOUT']

    def run_solutions(self) -> str:
        """ Zip the last version of the solution of every problem """
        repo = self.checked_repo()
        self.write_zip(lambda path: write_bytes(path, repo.archive_solutions()))
        return ''

    def run_history(self) -> str:
        """ Zip a copy of the repo, with its history and the main branch in its working tree """
        repo = self.checked_repo()
        name = app.config['STUDENT_REPO_NAME']
        with tempfile.TemporaryDirectory(dir=self.folder) as folder:
            repo.copy_with_tree(os.path.join(folder, name), app.config['REPO_JOB_TIMEOUT'])
            self.write_zip(lambda path: zip_folder(folder, path))
        return ''

    def run_push(self) -> str:
        """ Push the repo to the remote of the user """
        repo = self.checked_repo()
        if not repo.origin():
            raise RepoJobError(NO_ORIGIN)
        output = repo.push_to_origin(UserKey(self.username).ssh_command(),
            app.config['REPO_JOB_TIMEOUT'])
        # --porcelain writes a line per ref, which starts with = when the ref was up to date
        refs = [line for line in output.splitlines() if line[:1] in '=*+-!' and '\t' in line]
        return UP_TO_DATE if all(line.startswith('=') for line in refs) else PUSHED

    def run_pull(self) -> str:
        """ Clone the professor repo, or pull its changes if it has a clone, store its size,
        update its courses, and convert their pages. A repo bigger than PROFESSOR_REPO_MAX_SIZE is
        removed, or goes back to the commit before the pull """
        repo = self.professor_repo()
        if not repo:
            raise RepoJobError(FAILED)
        clone, timeout = repo.clone(), self.time_limit()
        old_commit = self.fetch(repo, clone, timeout)
        size = clone.size()
        if size > app.config['PROFESSOR_REPO_MAX_SIZE']:
            if old_commit:
                clone.revert(old_commit, timeout)
            else:
                clone.remove()
            # The clone went back to the commit before the pull, or is gone
            repo.store_size()
            raise RepoJobError(TOO_BIG)
        repo.store_size(size)
        head = clone.head()
        try:
            catalog, include_errors = clone.read_catalog(head)
            courses, invalid = parse_courses(catalog, clone.path)
        except CloneError:
            # Without a valid configuration file, the repo has no courses: the ones with sections
            # are hidden
            sync_courses(repo, [], head)
            raise
        skipped = sync_courses(repo, list(courses), head)
        self.result.update(courses=len(courses) - len(skipped), skipped=skipped, invalid=invalid,
            include_errors=include_errors[:MAX_REPORTED_NAMES])
        self.convert_pages(clone, head, list(courses.values()))
        return PULLED if old_commit else CLONED

    def fetch(self, repo: ProfessorRepo, clone: CourseRepo, timeout: float) -> str | None:
        """ Clone the professor repo, or pull its changes if it has a clone, from its Git host
        over SSH, or from its local origin in development. Return the commit before the pull, or
        None for a new clone. Raise RepoJobError if its URL is a local origin that is not accepted
        anymore, e.g. local origins are off """
        if is_local_url(repo.url):
            try:
                folder = local_origin(repo.url)
            except ValueError as error:
                raise RepoJobError(INVALID_URL) from error
            if clone.is_clone():
                return clone.pull_from_folder(folder, timeout)
            clone.clone_from_folder(folder, timeout)
            return None
        ssh_command = UserKey(self.username).ssh_command()
        if clone.is_clone():
            return clone.pull_from(repo.url, ssh_command, timeout)
        clone.clone_from(repo.url, ssh_command, timeout)
        return None

    def convert_pages(self, clone: CourseRepo, head: str, courses: list):
        """ Convert the pages of the courses of the new commit with the time left to the job
        (prepare_pages()). The pull is done: errors go to the log, and workers convert the pages
        that are missing when they load them """
        try:
            prepare_pages(clone, head, courses, self.deadline - PAGES_MARGIN)
        except JobTimeout:
            app.logger.warning('repo job %s of %s: its time ended while it converted the pages',
                self.name, self.username)
        except (GitError, CloneError, OSError, ValueError):
            app.logger.exception('repo job %s of %s could not convert the pages', self.name,
                self.username)

    def professor_repo(self) -> ProfessorRepo | None:
        """ Return the professor repo of the job, if it still belongs to the user """
        return ProfessorRepo.find(self.username, self.repo_id)

    def checked_repo(self) -> StudentRepo:
        """ Return the student repo of the user, and keep the hash of its solutions in the result
        of the job. Raise RepoJobError if it has no solutions. Its size is not checked: runs stop
        committing to it at STUDENT_REPO_MAX_SIZE, which bounds the zips and the push too, so a
        user can still take a full repo away """
        repo = StudentRepo(self.username)
        repo.create()
        if not repo.info()['commits']:
            raise RepoJobError(EMPTY)
        # Taken before the job reads the repo: a version saved meanwhile makes the zip old, and
        # it is made again, never kept with missing solutions
        self.result['solutions_hash'] = repo.solutions_hash()
        return repo

    def write_zip(self, write):
        """ Make the zip of the job with the write function, which receives the path of a
        temporary file. The zip replaces the old one at once, when it is complete """
        temporary = f'{self.files["zip"]}.tmp'
        try:
            write(temporary)
            os.replace(temporary, self.files['zip'])
        finally:
            remove_file(temporary)

# Files and locks ---------------------------------------------------------------------------------

def job_files(folder: str, kind: str) -> dict:
    """ Return the paths of the files of the job of the kind in the jobs folder of a user """
    return { extension: os.path.join(folder, f'{kind}.{extension}')
        for extension in ('json', 'lock', 'log', 'zip') }

def read_state(path: str) -> dict:
    """ Return the state in the file, or an empty dictionary if it is missing or not valid """
    try:
        with open(path, encoding='utf-8') as file:
            state = json.load(file)
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}

def is_running(files: dict, state: dict) -> bool:
    """ True if the job of the files is running: its state says so, and its process holds the
    lock or is still starting """
    if state.get('state') != 'running':
        return False
    if time.time() - state.get('started', 0) < STARTUP_GRACE:
        return True
    try:
        with open(files['lock'], encoding='utf-8') as lock:
            # A shared lock is refused while the process holds its exclusive lock
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
            fcntl.flock(lock, fcntl.LOCK_UN)
            return False
    except BlockingIOError:
        return True
    except OSError:
        return False

def count_running() -> int:
    """ Return the number of jobs that run in the server, of every user """
    count = 0
    for path in glob.glob(jobs_pattern('json')):
        folder, name = os.path.split(path)
        name = name.removesuffix('.json')
        # The name of a job of a professor repo has its kind before the id of the repo
        if (name.partition('_')[0] in JOB_KINDS
                and is_running(job_files(folder, name), read_state(path))):
            count += 1
    return count

def remove_file(path: str):
    """ Remove the file if it exists """
    try:
        os.remove(path)
    except FileNotFoundError:
        pass

def reap_children():
    """ Forget the processes of jobs that ended, so they do not stay as zombies """
    _children[:] = [child for child in _children if child.poll() is None]

# Helpers of the jobs -----------------------------------------------------------------------------

def stop_job(*_):
    """ Stop the job when its time limit ends (handler of SIGALRM) """
    raise JobTimeout('the job took too long')

def remote_error(stderr: str) -> str:
    """ Return the code of the cause of a failed push, clone, or pull, from the error output of
    git and ssh. The output is not shown: it may have paths of the server """
    return next((code for text, code in REMOTE_ERRORS if text in stderr), FAILED)

def write_bytes(path: str, data: bytes):
    """ Write the data to a new file """
    with open(path, 'wb') as file:
        file.write(data)

def zip_folder(folder: str, path: str):
    """ Write a zip with the files of the folder, in paths relative to it. Links are skipped, so
    the zip never has files out of the folder """
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as archive:
        for parent, folders, names in os.walk(folder):
            folders[:] = [name for name in folders
                if not os.path.islink(os.path.join(parent, name))]
            for name in names:
                file = os.path.join(parent, name)
                if not os.path.islink(file):
                    archive.write(file, os.path.relpath(file, folder))

def check_config(config: dict):
    """ Raise SettingsError if a setting of the repo jobs in config.py is not valid, or with
    FLASK_DEBUG a folder of REPO_LOCAL_ORIGINS does not exist """
    for name in ('REPO_JOB_TIMEOUT', 'REPO_MAX_JOBS', 'REPO_ZIP_RETENTION',
            'STUDENT_REPO_MAX_SIZE', 'STUDENT_REPO_GC_OBJECTS', 'STUDENT_REPO_FULL_GC_OBJECTS',
            'DATA_FOLDER_MIN_FREE', 'PROFESSOR_REPO_CLONE_TIMEOUT', 'PROFESSOR_REPO_PULL_TIMEOUT',
            'PROFESSOR_REPO_MAX_SIZE'):
        value = config[name]
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise SettingsError(f'{name} in config.py must be an integer greater than 0')
    percent = config['STUDENT_REPO_WARNING_PERCENT']
    if isinstance(percent, bool) or not isinstance(percent, int) or not 0 < percent <= 100:
        raise SettingsError('STUDENT_REPO_WARNING_PERCENT in config.py must be an integer from 1 '
            'to 100')
    hosts = config['REPO_ORIGIN_HOSTS']
    if not isinstance(hosts, list) or not all(isinstance(host, str) for host in hosts):
        raise SettingsError('REPO_ORIGIN_HOSTS in config.py must be a list of host names')
    folders = config['REPO_LOCAL_ORIGINS']
    if not isinstance(folders, list) or not all(isinstance(folder, str) and os.path.isabs(folder)
            for folder in folders):
        raise SettingsError('REPO_LOCAL_ORIGINS in config.py must be a list of absolute paths')
    # Only in development, where local origins are on: a folder that does not exist (e.g. a home
    # folder of another system) would make every local origin an invalid URL, without telling why
    if get_debug_flag():
        missing = [folder for folder in folders if not os.path.isdir(folder)]
        if missing:
            raise SettingsError(f'REPO_LOCAL_ORIGINS in config.py has folders that do not exist: '
                f'{", ".join(missing)}')

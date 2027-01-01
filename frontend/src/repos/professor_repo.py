""" Professor repos: the git repos where professors write their courses, with external tools (e.g.
their editor and a Git host). A professor may have several repos, each one with one or more
courses listed in the configuration file of its root (vygoj.json, vygoj.yaml, info.json, or
info.yaml, see courses/course_config.py). VygOJ only reads them: the professor asks for a clone of
the main branch of each repo, and later for its changes (pull), in the Repositories section of the
home page. The courses found become prepared courses (courses/repo_course.py).

The clone of a repo is a bare repo, without working tree, in DATA_FOLDER/user/<username>/<repo>,
where <repo> is the last part of the path of its URL, without .git (e.g. pexercises for
git@github.com:jhc/pexercises.git). Its URL and folder are rows of the professor_repos table.
Clones and pulls run in background jobs (repo_jobs.py), over SSH only, with the key of the user
(ssh_key.py).

The sections (groups) of a course show the commit of the clone when they were offered or updated
(courses/course_section.py), while the professor goes on changing the main branch. Every version
of a course, the main branch or the commit of a section, is read from the objects of the clone
(repos/git_tree.py), so a section takes no space of its own: only a ref, refs/sections/<commit>,
which keeps its commit from being deleted by a pull that drops it (a push with force).

In development, a professor may test the changes of their repo before committing them: its URL may
be the folder of its working copy in this computer, inside a folder of REPO_LOCAL_ORIGINS, only
while the server runs with FLASK_DEBUG (local_origins_enabled()). A pull of such a local origin
fetches the branch checked out there, and commits its working tree to the clone
(CourseRepo.snapshot_folder()), never to the working copy. Without both, paths are invalid URLs,
and nothing reads local folders """

import glob
import os
import re
import shutil
import tempfile

from flask import current_app as app
from flask.helpers import get_debug_flag
from sqlalchemy.exc import IntegrityError

from config_file import CURRICULUM_FILES, ConfigError, find
from courses.course_config import CourseConfig
from db import db, execute_apart, is_id
from repos.git_repo import (AVATAR_FOLDER, CACHE_FOLDER, COMMIT_PATTERN, JOBS_FOLDER,
    MAX_URL_LENGTH, GitRepo, check_ssh_url, is_bare_repo, user_folder)
from repos.git_tree import GitTree
from repos.ssh_key import SSH_FOLDER
from users import User

# Repos that a professor may have, so a user cannot fill the disk with clones
MAX_PROFESSOR_REPOS = 20
# Folder of a clone: the last part of the path of its URL, without .git. It does not start with a
# dot, so it is never a hidden folder, . nor ..
FOLDER_PATTERN = re.compile(r'[A-Za-z0-9_][A-Za-z0-9._-]{0,63}')
# Branch of the repos that VygOJ clones and pulls, which the clone keeps with the same name
MAIN_BRANCH = 'main'
MAIN_REF = f'refs/heads/{MAIN_BRANCH}'
# Prefix of the refs that keep the commits that sections show, e.g. refs/sections/<commit>
SECTIONS_REFS = 'refs/sections/'
# Prefix of the temporary folders of the clones, next to the folder of the repo
CLONE_PREFIX = '.clone-'
# Commands that reach a remote: only SSH (no local paths, file://, nor ext::), and no submodules.
# Clones are bare, so nothing is checked out: symbolic links committed to a repo are never files of
# the server
REMOTE_OPTIONS = ('-c', 'protocol.allow=never', '-c', 'protocol.ssh.allow=always',
    '-c', 'submodule.recurse=false')
# Commands that fetch from a local origin (a folder of REPO_LOCAL_ORIGINS, only in development):
# only the file protocol of the local folders, and no submodules
LOCAL_OPTIONS = ('-c', 'protocol.allow=never', '-c', 'protocol.file.allow=always',
    '-c', 'submodule.recurse=false')
# Folder of the user where the clones made before they were bare kept a working tree of each
# commit that sections showed. convert_clone() deletes it
OLD_SNAPSHOTS_FOLDER = 'snapshots'
# Without the config of the user and system of the server, whose filters (e.g. git-lfs), URL
# rewrites, or credential helpers would run for repos written by others
REMOTE_ENV = { 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1' }

class CloneError(Exception):
    """ A clone or pull that cannot be done, with the code of its message """

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code

class ProfessorRepo(db.Model):
    """ A repo of a professor: its URL, the folder of its clone, and the bytes of the clone.
    Deleting the user deletes their repos, and their courses with them (courses/repo_course.py) """
    __tablename__ = 'professor_repos'
    # Two repos of a user never share the folder of their clones
    __table_args__ = (db.UniqueConstraint('user_id', 'folder'),)
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'),
        nullable=False)
    # SSH URL of the repo in a Git host of REPO_ORIGIN_HOSTS, which the professor may change, or in
    # development the folder of a local origin (local_origin())
    url = db.Column(db.String(MAX_URL_LENGTH), nullable=False)
    # Folder of the clone in the folder of the user, taken from the first URL. It never changes,
    # so the courses keep their files when the URL changes (e.g. the repo was renamed)
    folder = db.Column(db.String(64), nullable=False)
    # Bytes of the clone, measured after each clone or pull, which administrators see in the users
    # page. None until its first clone or pull
    repo_size = db.Column(db.BigInteger)
    user = db.relationship('User')

    @staticmethod
    def of_user(username: str) -> list:
        """ Return the repos of the user, in the order they were added """
        return db.session.scalars(db.select(ProfessorRepo).join(ProfessorRepo.user)
            .where(User.username == username).order_by(ProfessorRepo.id)).all()

    @staticmethod
    def find(username: str, repo_id: int) -> 'ProfessorRepo | None':
        """ Return the repo of the given id if it belongs to the user, or None. Ids out of the range
        of the column are None, instead of an error of the database (#178) """
        if not is_id(repo_id):
            return None
        return db.session.scalar(db.select(ProfessorRepo).join(ProfessorRepo.user)
            .where(User.username == username, ProfessorRepo.id == repo_id))

    @staticmethod
    def of_folder(username: str, folder: str) -> 'ProfessorRepo | None':
        """ Return the repo of the user whose clone is in the given folder, or None """
        return next((repo for repo in ProfessorRepo.of_user(username) if repo.folder == folder),
            None)

    @staticmethod
    def add(username: str, url: str) -> 'ProfessorRepo':
        """ Add a repo of the user with the URL, and return it. Raise ValueError with the code of
        its message if the URL or its folder is not valid, also when another request added the
        folder meanwhile (e.g. a double click), or the user has too many repos """
        url = check_url(url)
        folder = folder_of(url)
        repos = ProfessorRepo.of_user(username)
        if len(repos) >= MAX_PROFESSOR_REPOS:
            raise ValueError('too_many')
        if any(repo.folder == folder for repo in repos):
            raise ValueError('duplicate_name')
        user_id = db.session.scalar(db.select(User.id).filter_by(username=username))
        repo = ProfessorRepo(user_id=user_id, url=url, folder=folder)
        db.session.add(repo)
        try:
            db.session.commit()
        except IntegrityError as error:
            db.session.rollback()
            raise ValueError('duplicate_name') from error
        return repo

    def set_url(self, url: str):
        """ Change the URL of the repo, which keeps its folder. Raise ValueError if it is not
        valid """
        self.url = check_url(url)
        db.session.commit()

    def clone(self) -> 'CourseRepo':
        """ Return the clone of the repo, which may not exist yet """
        return CourseRepo(os.path.join(user_folder(self.user.username), self.folder))

    def store_size(self, clone_size: int = None):
        """ Store the bytes of the clone (repo_size) in a transaction of its own, so it never
        commits the changes of the request. clone_size is the size of the clone, if the caller
        measured it """
        if clone_size is None:
            clone_size = self.clone().size()
        execute_apart(db.update(ProfessorRepo).filter_by(id=self.id).values(repo_size=clone_size))

    def convert_clone(self, commits: list) -> str:
        """ Convert the clone of the repo made before clones were bare: keep the given commits,
        the ones that its sections show, with their refs, delete its snapshots (the working trees
        of those commits), make the clone bare, and store its size. Return what was done, for the
        command line. Raise GitError if git fails, or OSError if a folder cannot be changed. The
        deploy of bare clones runs it once (manage.py bare-repos) """
        # TODO(jhc): remove after every server converted its clones
        clone = self.clone()
        if os.path.islink(clone.path) or not os.path.isdir(os.path.join(clone.path, '.git')):
            self.remove_old_snapshots()
            return 'already bare' if clone.is_clone() else 'no clone'
        kept = [commit for commit in commits if clone.keep_commit(commit, missing_ok=True)]
        self.remove_old_snapshots()
        clone.git('worktree', 'prune')
        clone.git('config', '--bool', 'core.bare', 'true')
        clone.git('update-ref', '-d', 'refs/remotes/origin/main')
        clone.set_config('remote.origin.fetch', None)
        # The .git folder becomes the folder of the clone, without the working tree around it
        parent, name = os.path.split(clone.path)
        old = tempfile.mkdtemp(dir=parent, prefix=f'{CLONE_PREFIX}{name}-')
        os.rename(clone.path, os.path.join(old, name))
        os.rename(os.path.join(old, name, '.git'), clone.path)
        shutil.rmtree(old)
        for leftover in ('index', 'worktrees'):
            path = os.path.join(clone.path, leftover)
            if os.path.isdir(path):
                shutil.rmtree(path)
            elif os.path.lexists(path):
                os.remove(path)
        self.store_size()
        return f'converted, {len(kept)} of {len(commits)} commits of sections kept'

    def remove_old_snapshots(self):
        """ Delete the snapshots of the repo made before clones were bare, with their lock, and
        the folder of the snapshots of the user if no other repo has them """
        snapshots = os.path.join(user_folder(self.user.username), OLD_SNAPSHOTS_FOLDER)
        # Since clones are bare, a repo may be named snapshots, and the folders of its clone
        # (e.g. objects) may be named as the other repos of the user
        if os.path.islink(snapshots) or is_bare_repo(snapshots):
            return
        shutil.rmtree(os.path.join(snapshots, self.folder), ignore_errors=True)
        lock = os.path.join(snapshots, f'{self.folder}.lock')
        if os.path.isfile(lock):
            os.remove(lock)
        if os.path.isdir(snapshots) and not os.listdir(snapshots):
            os.rmdir(snapshots)

class CourseRepo(GitRepo):
    """ The clone of a professor repo, a bare repo whose commits have the versions of its courses:
    the main branch and the commits of its sections, which the course pages and problems read
    (repos/git_tree.py) """

    def is_clone(self) -> bool:
        """ True if the folder has a clone (a bare repo). A symbolic link is refused, so a pull
        never changes a folder out of the folder of the user """
        return is_bare_repo(self.path)

    def clone_from(self, url: str, ssh_command: str, timeout: float):
        """ Clone the main branch of the repo of the URL into the folder, which must not exist.
        The clone is made in a temporary folder and then moved, so a failed clone leaves nothing.
        Raise CloneError if the folder exists, or GitError if git fails """
        # Bare, so nothing is checked out. No template: hooks and other files of the template of
        # the server are not copied
        self._make_clone(lambda target: GitRepo(os.path.dirname(target)).git(*REMOTE_OPTIONS,
            'clone', '--quiet', '--bare', '--no-tags', '--single-branch', f'--branch={MAIN_BRANCH}',
            '--no-recurse-submodules', '--template=', '--', url, target,
            env={ **REMOTE_ENV, 'GIT_SSH_COMMAND': ssh_command }, timeout=timeout))

    def _make_clone(self, clone):
        """ Make the clone with the function clone(target), which makes it in the target folder, a
        temporary one that is then moved to the folder of the clone, so a failed clone leaves
        nothing. Raise CloneError if the folder exists """
        if os.path.lexists(self.path):
            raise CloneError('folder_exists')
        parent, name = os.path.split(self.path)
        os.makedirs(parent, mode=0o700, exist_ok=True)
        # Clones of this repo interrupted before (e.g. the server restarted). Each repo runs one
        # job at a time, so none of them is running
        for stale in glob.glob(os.path.join(glob.escape(parent), f'{CLONE_PREFIX}{name}-*')):
            shutil.rmtree(stale, ignore_errors=True)
        with tempfile.TemporaryDirectory(dir=parent, prefix=f'{CLONE_PREFIX}{name}-') as folder:
            target = os.path.join(folder, name)
            clone(target)
            os.rename(target, self.path)

    def pull_from(self, url: str, ssh_command: str, timeout: float) -> str:
        """ Bring the main branch of the repo of the URL as it is in the remote: commits that it
        lost (a push with force) are dropped, unless a section shows them (keep_commit()), since
        the clone is only read. Return the commit before the pull. Raise CloneError if the folder
        is not a clone, or GitError if git fails """
        if not self.is_clone():
            raise CloneError('folder_exists')
        old_commit = self.head()
        self.set_config('remote.origin.url', url)
        # A bare repo may fetch into the branch of its HEAD, which it does not check out
        self.git(*REMOTE_OPTIONS, 'fetch', '--quiet', '--no-tags', '--no-recurse-submodules',
            'origin', f'+{MAIN_REF}:{MAIN_REF}',
            env={ **REMOTE_ENV, 'GIT_SSH_COMMAND': ssh_command }, timeout=timeout)
        return old_commit

    def revert(self, commit: str, timeout: float):
        """ Go back to the commit, from before a pull, and delete the objects that the pull
        brought, so they free their space. The commits of sections stay: their refs keep them """
        self.git('update-ref', MAIN_REF, commit, timeout=timeout)
        self.git('reflog', 'expire', '--expire=now', '--all', timeout=timeout)
        self.git('gc', '--quiet', '--prune=now', timeout=timeout)

    def clone_from_folder(self, folder: str, timeout: float):
        """ Clone the branch checked out in the working copy of the folder, a local origin
        (local_origin()), as the main branch, with the files of its working tree
        (snapshot_folder()). Nothing is written to the folder. Raise CloneError if the clone
        exists, or GitError if git fails """
        def clone(target: str):
            os.makedirs(target)
            repo = CourseRepo(target)
            # No template: hooks and other files of the template of the server are not copied
            repo.git('init', '--quiet', '--bare', '--template=', f'--initial-branch={MAIN_BRANCH}')
            repo.fetch_folder(folder, timeout)
        self._make_clone(clone)

    def pull_from_folder(self, folder: str, timeout: float) -> str:
        """ Bring the branch checked out in the working copy of the folder, a local origin, as the
        main branch, with the files of its working tree (snapshot_folder()), and return the commit
        before the pull. Nothing is written to the folder. Raise CloneError if the folder of the
        clone is not a clone, or GitError if git fails """
        if not self.is_clone():
            raise CloneError('folder_exists')
        old_commit = self.head()
        self.fetch_folder(folder, timeout)
        return old_commit

    def fetch_folder(self, folder: str, timeout: float):
        """ Make the main branch the branch checked out in the working copy of the folder (its
        HEAD), with its working tree committed (snapshot_folder()) """
        # HEAD, so the professor tests the branch that they edit. The folder is an absolute path,
        # never read as an option
        self.git(*LOCAL_OPTIONS, 'fetch', '--quiet', '--no-tags', '--no-recurse-submodules', '--',
            folder, f'+HEAD:{MAIN_REF}', env=REMOTE_ENV, timeout=timeout)
        self.snapshot_folder(folder, timeout)

    def snapshot_folder(self, folder: str, timeout: float):
        """ Commit the files of the working tree of the folder, as git add --all sees them (the
        ignored ones are left out), on top of the main branch, which must be its HEAD. Its objects
        are written to the clone, with a temporary index, so the working copy never changes. The
        commit has the dates of its parent, so the same files make the same commit, and a working
        tree without changes makes none. Symbolic links are committed as links, never followed """
        head = self.head()
        exclude = os.path.join(folder, '.git', 'info', 'exclude')
        # Without the config of the server (REMOTE_ENV), so filters of .gitattributes never run;
        # the excludes of the working copy apply, as in its own git status
        excludes = ('-c', f'core.excludesFile={exclude}') if os.path.isfile(exclude) else ()
        with tempfile.TemporaryDirectory() as temporary:
            env = { **REMOTE_ENV, 'GIT_INDEX_FILE': os.path.join(temporary, 'index'),
                'GIT_WORK_TREE': folder }
            self.git('read-tree', head, env=env, timeout=timeout)
            self.git(*excludes, 'add', '--all', env=env, timeout=timeout)
            tree = self.git('write-tree', env=env, timeout=timeout)
        if tree == self.git('rev-parse', f'{head}^{{tree}}'):
            return
        date = self.git('log', '-1', '--format=%cd', '--date=raw', head)
        commit = self.git('commit-tree', tree, '-p', head, '-m', f'Working tree on {head}',
            env={ 'GIT_AUTHOR_DATE': date, 'GIT_COMMITTER_DATE': date })
        self.git('update-ref', MAIN_REF, commit, head)

    def keep_commit(self, commit: str, missing_ok: bool = False) -> bool:
        """ Keep the commit, which a section shows, with its ref (refs/sections/<commit>), so a
        pull that drops it from the main branch (a push with force) and the packing of the objects
        never delete it. Return True, or False if the clone does not have it and missing_ok.
        Raise ValueError if it is not a full hash, or GitError if git fails, e.g. the clone does
        not have it """
        if not isinstance(commit, str) or not COMMIT_PATTERN.fullmatch(commit):
            raise ValueError('invalid commit')
        if missing_ok and self.git('cat-file', '--batch-check',
                stdin=f'{commit}\n').endswith(' missing'):
            return False
        self.git('update-ref', f'{SECTIONS_REFS}{commit}', commit)
        return True

    def release_commit(self, commit: str):
        """ Delete the ref of the commit when no section shows it anymore, so a pull may drop it.
        Raise ValueError if it is not a full hash, or GitError if git fails """
        if not isinstance(commit, str) or not COMMIT_PATTERN.fullmatch(commit):
            raise ValueError('invalid commit')
        self.git('update-ref', '-d', f'{SECTIONS_REFS}{commit}')

    def head(self) -> str:
        """ Return the last commit of the main branch """
        return self.git('rev-parse', '--verify', f'{MAIN_REF}^{{commit}}')

    def section_commits(self) -> list:
        """ Return the commits that sections show, the ones with a ref (keep_commit()). Raise
        GitError if git fails """
        return [commit for commit in (ref.removeprefix(SECTIONS_REFS)
            for ref in self.refs(SECTIONS_REFS)) if COMMIT_PATTERN.fullmatch(commit)]

    def cache_folder(self) -> str:
        """ Return the folder of the pages of the clone converted by asciidoctor
        (pages/page_cache.py): cache/<repo> in the folder of the user """
        return os.path.join(os.path.dirname(self.path), CACHE_FOLDER, os.path.basename(self.path))

    def remove(self):
        """ Delete the clone, and its converted pages """
        shutil.rmtree(self.path)
        shutil.rmtree(self.cache_folder(), ignore_errors=True)

    def read_catalog(self, commit: str) -> tuple[dict, list]:
        """ Return the courses of the configuration file of the root (courses/course_config.py) in
        the commit, as {key: course}, with the files that it includes, and the errors of the
        includes that could not be used, whose courses are left out (CourseConfig.include_errors).
        A repo may have only the curriculum of a study plan (outlines/curriculum_file.py), without
        courses for the judge. Raise CloneError if it has none (no_catalog), or the file is too big
        or not a valid object (invalid_catalog), ValueError if the commit is not a full hash, or
        GitError if git fails """
        tree = GitTree(self.path, commit)
        config = CourseConfig(tree)
        try:
            catalog = config.load('')
        except ConfigError as error:
            raise CloneError('invalid_catalog') from error
        if catalog is None:
            if find(tree, '', CURRICULUM_FILES):
                return {}, []
            raise CloneError('no_catalog')
        return catalog, config.include_errors

def check_url(url: str) -> str:
    """ Return the URL of a professor repo without surrounding spaces, or the real path of a local
    origin (local_origin()). Raise ValueError if it is neither an SSH URL of the hosts of
    REPO_ORIGIN_HOSTS nor a local origin """
    if is_local_url(url):
        return local_origin(url.strip())
    try:
        return check_ssh_url(url, app.config['REPO_ORIGIN_HOSTS'])
    except ValueError as error:
        raise ValueError('invalid_url') from error

def folder_of(url: str) -> str:
    """ Return the folder of the clone of a valid URL: the last part of its path, without .git.
    Raise ValueError if it is not a valid name, or it is the name of another folder of the user
    (their student repo, SSH key, jobs, converted pages, or avatar), so the professor must rename
    the repo """
    folder = url.rstrip('/').rpartition('/')[2].rpartition(':')[2].removesuffix('.git')
    if not FOLDER_PATTERN.fullmatch(folder):
        raise ValueError('invalid_name')
    if folder in (app.config['STUDENT_REPO_NAME'], SSH_FOLDER, JOBS_FOLDER, CACHE_FOLDER,
            AVATAR_FOLDER):
        raise ValueError('reserved_name')
    return folder

def local_origins_enabled() -> bool:
    """ True if professor repos may be local folders: only in development, when the server runs
    with FLASK_DEBUG and REPO_LOCAL_ORIGINS has folders. Both are forbidden in production, so
    servers never read local folders there. The jobs, processes started by the server, inherit its
    FLASK_DEBUG """
    return bool(get_debug_flag() and app.config['REPO_LOCAL_ORIGINS'])

def is_local_url(url) -> bool:
    """ True if the URL of a professor repo is a path, the URL of a local origin, which SSH URLs
    never are """
    return isinstance(url, str) and url.strip().startswith('/')

def local_origin(path: str) -> str:
    """ Return the real path of a local origin: the folder of a working copy of a git repo (it has
    .git) inside a folder of REPO_LOCAL_ORIGINS, or one of them, and out of DATA_FOLDER, while
    local_origins_enabled(). The real path has no links, so a link cannot take it out of those
    folders. Raise ValueError (invalid_url) otherwise """
    if (not local_origins_enabled() or len(path) > MAX_URL_LENGTH or not path.isprintable()
            or not os.path.isabs(path)):
        raise ValueError('invalid_url')
    real = os.path.realpath(path)
    roots = [os.path.realpath(root) for root in app.config['REPO_LOCAL_ORIGINS']]
    if (len(real) > MAX_URL_LENGTH or not os.path.isdir(real)
            or not os.path.lexists(os.path.join(real, '.git'))
            or not any(inside_folder(root, real) for root in roots)
            or inside_folder(os.path.realpath(app.config['DATA_FOLDER']), real)):
        raise ValueError('invalid_url')
    return real

def inside_folder(folder: str, path: str) -> bool:
    """ True if the path is the folder or is inside it, both real absolute paths """
    return os.path.commonpath([folder, path]) == folder

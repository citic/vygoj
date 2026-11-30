""" Identity of the version of a problem that judged a run, for the activity log: the folder of the
problem in its professor repo, and two commits of that repo:

    problem_folder: jhc/pexercises/1.5_pointer_arrays/median   # <user folder>/<repo>/<path>
    course_commit:  the version of the course that the user saw (main branch or their section)
    problem_commit: the last commit that changed the problem folder, up to course_commit

The folder and the course commit recover the files of the problem (configuration, test cases,
initial code) and the catalog of its course from the repo, to run a submission again, also after
the problem was moved or removed. The problem commit groups the runs judged by the same version of
the problem, across updates of the course that did not change it. See "Activity log" in
design/readme.adoc """
import functools
import os

from flask import current_app as app

import vyg
from problems.problem_loader import ProblemLoader
from repos.git_repo import COMMIT_PATTERN, USERS_FOLDER, GitError, GitRepo

# Longest problem_folder. The folders of course repos are untrusted and may be long, and a data too
# long would replace the whole data of the event in the log
MAX_PROBLEM_FOLDER = 512
# Versions of problems whose last commit each worker keeps. Commits never change, so it is kept
# until the oldest one is dropped
MAX_PROBLEM_COMMITS = 1024

def run_identity(problem: vyg.Problem) -> dict:
    """ Return the fields of the identity of the problem for the data of a run event:
    problem_folder, course_commit, and problem_commit, without the ones that are not known """
    identity = { 'problem_folder': problem_folder(problem),
        'course_commit': problem.get_course().commit, 'problem_commit': problem_commit(problem) }
    return { field: value for field, value in identity.items() if value }

def problem_path(problem: vyg.Problem) -> str | None:
    """ Return the path of the problem folder relative to the root of its course repo, the same in
    the clone and in the snapshots of sections (e.g. 1.5_pointer_arrays/median, or empty for the
    root), or None if it is out of the repo. Repos may be symbolic links in development (e.g.
    vygdata/user/jhc/pexercises), so real paths are compared """
    if not ProblemLoader.is_inside_course(problem, problem.get_path()):
        return None
    path = os.path.relpath(os.path.realpath(problem.get_path()),
        os.path.realpath(problem.get_course().folder))
    if path.startswith('..') or os.path.isabs(path):
        return None
    return '' if path == '.' else path

def problem_folder(problem: vyg.Problem) -> str | None:
    """ Return the folder of the problem as <user folder>/<repo>/<path>, or None if its course has
    no repo, the problem is out of it, or the folder is longer than MAX_PROBLEM_FOLDER """
    course = problem.get_course()
    path = problem_path(problem)
    if not course.repo or path is None:
        return None
    folder = f'{course.repo}/{path}' if path else course.repo
    if len(folder) > MAX_PROBLEM_FOLDER:
        app.logger.warning('the folder of %s/%s is too long for the log', course.name,
            problem.name)
        return None
    return folder

def problem_commit(problem: vyg.Problem) -> str | None:
    """ Return the last commit that changed the folder of the problem, up to the commit of the
    version of its course, or None if it is not known """
    course = problem.get_course()
    path = problem_path(problem)
    if path is None or not COMMIT_PATTERN.fullmatch(course.commit):
        return None
    return last_commit(os.path.realpath(course.folder), course.commit, path)

@functools.lru_cache(maxsize=MAX_PROBLEM_COMMITS)
def last_commit(folder: str, commit: str, path: str) -> str | None:
    """ Return the last commit that changed the path, up to the given commit, in the repo of the
    folder, or None if git fails. Commits never change, so the result is kept, also None: a problem
    whose git fails starts git once in each worker, not in every run. Folder names of course repos
    may have the characters of git patterns (e.g. * or :), so they are literal paths """
    try:
        output = GitRepo(folder).git('--literal-pathspecs', 'rev-list', '--max-count=1', commit,
            '--', path or '.')
    except GitError:
        app.logger.exception('could not find the last commit of %s in %s', path, folder)
        return None
    return output if COMMIT_PATTERN.fullmatch(output) else None

def problem_location(folder) -> tuple[str, str] | None:
    """ Return the clone of the professor repo and the path of the problem in it of a
    problem_folder read from the log, or None if it is not valid. Logs may be edited by hand, so
    it is checked as untrusted data: no part is empty, . or .., nor has a null character, the
    folders of the user and of the repo are not hidden, so the clone stays in its folder of
    DATA_FOLDER/user, and the clone has a working tree (.git), so it is never a bare repo, such as
    a student repo """
    if not isinstance(folder, str) or len(folder) > MAX_PROBLEM_FOLDER or '\0' in folder:
        return None
    parts = folder.split('/')
    if (len(parts) < 2 or any(part in ('', '.', '..') for part in parts)
            or parts[0].startswith('.') or parts[1].startswith('.')):
        return None
    clone = os.path.join(app.config['DATA_FOLDER'], USERS_FOLDER, parts[0], parts[1])
    if not os.path.isdir(os.path.join(clone, '.git')):
        return None
    return clone, '/'.join(parts[2:])

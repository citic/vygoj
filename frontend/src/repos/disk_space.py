""" The disk that the users take in DATA_FOLDER: the quota of each student repo, and the free space
that the frontend keeps for its databases and logs.

The answer of each run that commits to a student repo is followed by its packing and measure
(pack_student_repo()), which stores its bytes in the student_repo_size of the user. The next run
reads that size before it commits: a repo that reached STUDENT_REPO_MAX_SIZE gets no more commits,
so it passes the limit by one run at most, without being measured again. From
STUDENT_REPO_WARNING_PERCENT of its limit, the user and the administrators are warned, and the repo
is packed more often.

The free space of the disk of DATA_FOLDER is read before each write that users may repeat: the
commit and the code of a run, and the zips, clones, and pulls of the repos. Below
DATA_FOLDER_MIN_FREE, the expired zips of every user are deleted, and if it is still below, those
writes are skipped (disk_low()) """

import glob
import os
import shutil
import time

from flask import current_app as app

from db import db
from repos.git_repo import GitError, jobs_pattern
from repos.student_repo import StudentRepo
from users import User

class RepoQuota:
    """ The part of STUDENT_REPO_MAX_SIZE that a student repo takes """

    def __init__(self, size: int):
        """ The quota of a repo of the given bytes """
        self.size = size
        self.limit = app.config['STUDENT_REPO_MAX_SIZE']
        # Rounded down, so a repo is not shown at 100% before it is full
        self.percent = size * 100 // self.limit

    @staticmethod
    def of_user(username: str) -> 'RepoQuota':
        """ Return the quota of the student repo of the user, from the size stored after their last
        run that committed to it (empty before their first run) """
        size = db.session.scalar(db.select(User.student_repo_size).filter_by(username=username))
        return RepoQuota(size or 0)

    @property
    def near_full(self) -> bool:
        """ True if the repo takes STUDENT_REPO_WARNING_PERCENT of its limit or more """
        return self.percent >= app.config['STUDENT_REPO_WARNING_PERCENT']

    @property
    def full(self) -> bool:
        """ True if the repo reached its limit, so runs no longer commit to it """
        return self.size >= self.limit

    def gc_objects(self) -> int:
        """ Return the loose objects that make git pack the repo (GitRepo.pack()): fewer when it is
        near full, to save the space that it has left """
        return app.config['STUDENT_REPO_FULL_GC_OBJECTS' if self.near_full
            else 'STUDENT_REPO_GC_OBJECTS']

    def state(self) -> dict:
        """ Return the quota for the Repositories section of the home page: its bytes, limit, and
        percent, and its level: full, warning (near full), or ok """
        level = 'full' if self.full else 'warning' if self.near_full else 'ok'
        return { 'size': self.size, 'limit': self.limit, 'percent': self.percent, 'level': level }

def pack_student_repo(username: str, old: RepoQuota):
    """ Pack the loose objects of the student repo of the user after a run that committed to it,
    measure it, and store its size, which the next run checks and the users page shows. old is its
    quota before the run. Log in the log of the server when it gets near full or full, so the
    administrators can decide what to do. A failed packing is logged, and the next run tries
    again """
    repo = StudentRepo(username)
    try:
        repo.pack(old.gc_objects())
    except GitError:
        app.logger.exception('could not pack the student repo of %s', username)
    new = RepoQuota(repo.size())
    User.store_student_repo_size(username, new.size)
    if new.full and not old.full:
        app.logger.warning('the student repo of %s is full (%d bytes): its runs are no longer '
            'committed', username, new.size)
    elif new.near_full and not old.near_full:
        app.logger.warning('the student repo of %s takes %d%% of STUDENT_REPO_MAX_SIZE',
            username, new.percent)

def free_space() -> int | None:
    """ Return the bytes of the disk of DATA_FOLDER that the user of the frontend may take (not the
    ones reserved for root), or None if they cannot be read. DATA_FOLDER is made with its first
    file, so before it the disk is the one of its nearest folder """
    path = os.path.abspath(app.config['DATA_FOLDER'])
    while not os.path.isdir(path) and os.path.dirname(path) != path:
        path = os.path.dirname(path)
    try:
        return shutil.disk_usage(path).free
    except OSError:
        app.logger.exception('could not read the free space of %s', path)
        return None

def disk_low() -> bool:
    """ True if the disk of DATA_FOLDER has less than DATA_FOLDER_MIN_FREE free bytes, after
    deleting the expired zips of every user to free them. False if its free space cannot be read:
    then the writes fail on their own if the disk is full """
    minimum = app.config['DATA_FOLDER_MIN_FREE']
    free = free_space()
    if free is None or free >= minimum:
        return False
    delete_expired_zips()
    free = free_space()
    if free is None or free >= minimum:
        return False
    app.logger.error('the disk of DATA_FOLDER has %d bytes free, less than DATA_FOLDER_MIN_FREE',
        free)
    return True

def delete_expired_zips():
    """ Delete the zips of the jobs of every user that are older than REPO_ZIP_RETENTION """
    oldest = time.time() - app.config['REPO_ZIP_RETENTION']
    for path in glob.glob(jobs_pattern('zip')):
        try:
            if os.path.getmtime(path) < oldest:
                os.remove(path)
        except OSError:
            pass

class DiskReport:
    """ What the home page and the users page warn the administrators about: the student repos
    that take STUDENT_REPO_WARNING_PERCENT of their limit or more, the full ones among them, and
    the free space of the disk of DATA_FOLDER """

    def __init__(self):
        """ Count the repos from their stored sizes, and read the free space """
        self.limit = app.config['STUDENT_REPO_MAX_SIZE']
        self.percent = app.config['STUDENT_REPO_WARNING_PERCENT']
        size = User.student_repo_size
        # The percent of RepoQuota, rounded down, without dividing
        self.near_full, self.full = db.session.execute(db.select(
            db.func.count().filter(size * 100 >= self.percent * self.limit),
            db.func.count().filter(size >= self.limit))).one()
        self.free = free_space()
        self.min_free = app.config['DATA_FOLDER_MIN_FREE']
        self.low = self.free is not None and self.free < self.min_free

    @property
    def warns(self) -> bool:
        """ True if the administrators should be warned """
        return bool(self.near_full) or self.low

    @property
    def severities(self) -> list:
        """ Return the severity of each warning of the report, for the Reports tile of the home
        page: the repos near full, an error if some are full, and the low disk, an error """
        return ((['error' if self.full else 'warning'] if self.near_full else [])
            + (['error'] if self.low else []))

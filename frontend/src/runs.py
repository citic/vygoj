""" Code runs of the users, kept to limit the abuse of the backends: the runs of each user (one at a
time, MIN_RUN_INTERVAL seconds apart, and MAX_RUNS_PER_HOUR), and the load of the backends (every
slot taken, or the fair share of each user while they are busy). The settings are in config.py, see
"Limits of runs" in design/readme.adoc """
import datetime
import hashlib
import json

from flask import current_app as app
from flask_babel import lazy_gettext, lazy_ngettext

from db import db
from limits import Limits
from settings import SettingsError
from users import User

# Runs of a user that are counted to limit them (MAX_RUNS_PER_HOUR)
RUNS_WINDOW = datetime.timedelta(hours=1)
# A run that has not finished this many seconds after the longest wait for a backend
# (Limits.max_backend_wait()) is not running anymore, e.g. the server stopped before storing its end
STALE_RUN_GRACE = 15
# Runs are deleted after this time. The result of the last run of each problem is kept until then
# to answer the same submission again without running it
RUNS_KEPT = datetime.timedelta(days=1)
# Settings of config.py with the limits of runs, integers greater than 0
RUN_SETTINGS = ('MIN_RUN_INTERVAL', 'MAX_RUNS_PER_HOUR', 'FAIR_SHARE_WINDOW')

def check_config(config: dict):
    """ Raise SettingsError if a limit of the runs in config.py is not valid """
    for name in RUN_SETTINGS:
        value = config[name]
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise SettingsError(f'{name} in config.py must be an integer greater than 0')
    load = config['FAIR_SHARE_LOAD']
    if isinstance(load, bool) or not isinstance(load, int) or not 0 <= load <= 100:
        raise SettingsError('FAIR_SHARE_LOAD in config.py must be an integer from 0 to 100')

def seconds_setting(name: str) -> datetime.timedelta:
    """ Return the setting of config.py with the given name, in seconds, as a time interval """
    return datetime.timedelta(seconds=app.config[name])

class RunRejected(Exception):
    """ A run that a limit does not allow now. Its message is lazy: it is translated to the
    language of the user when it is shown, and the log may write it in English """

    def __init__(self, message: str, retry_after: datetime.timedelta):
        """ Store the message, and the time to wait before running again """
        super().__init__(message)
        # Seconds to wait before running again, for the Retry-After header of HTTP
        self.retry_after = max(1, int(retry_after.total_seconds() + 0.999))

class JudgeBusy(RunRejected):
    """ A run that found every slot of the backends taken, by the runs of other users """

    def __init__(self):
        """ The user may try again after the interval between runs """
        wait = seconds_setting('MIN_RUN_INTERVAL')
        super().__init__(lazy_ngettext('The judge is busy running the solutions of other users. '
            'Try again in %(num)d second.', 'The judge is busy running the solutions of other '
            'users. Try again in %(num)d seconds.', int(wait.total_seconds())), wait)

class Run(db.Model):
    """ A run of the code of a user against the test cases of a problem. Runs are stored in the
    database, so all the gunicorn workers share them to apply the limits """
    __tablename__ = 'runs'
    __table_args__ = (
        db.Index('runs_user_started', 'user_id', 'started'),
        db.Index('runs_user_problem', 'user_id', 'course', 'problem'),
    )
    # Runs are identified using incremental integer numbers
    id = db.Column(db.Integer, primary_key=True)
    # The user who ran the code. Deleting the user deletes their runs
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    # Names of the course and the problem, as in vygoj.json, e.g. 'CI0112' and 'hello', and the
    # code of the section of the user (NO_SECTION_CODE outside a section), whose branch of the
    # student repo and grade the run changes
    course = db.Column(db.String(64), nullable=False)
    section_code = db.Column(db.String(10), nullable=False)
    problem = db.Column(db.String(64), nullable=False)
    # SHA-256 of the submission (submission_hash()), to recognize the same one
    code_hash = db.Column(db.String(64), nullable=False)
    # When the run started, and when it finished (None while running)
    started = db.Column(db.DateTime(timezone=True), nullable=False, index=True)
    finished = db.Column(db.DateTime(timezone=True))
    # JSON of the execution result, only for the last run of the problem, if it is not too large
    result = db.Column(db.Text)

    @staticmethod
    def submission_hash(problem_dict: dict, solution_dict: dict) -> str:
        """ Return the hash that identifies a submission of the solution to the problem, as they
        are sent to the backend: the test cases, effective limits, and other fields of the problem
        that judge it, but not the statement, so fixing a typo does not make students run their
        code again, and the language, files, test cases, input, and arguments of the solution. The
        problem has no null characters (JSON escapes them), so different submissions cannot have
        the same text to hash. Texts are hashed in UTF-8 without escapes, which would make a
        problem up to 6 times larger """
        # Sorted keys, so the same problem always gives the same text
        problem_json = json.dumps(problem_dict, sort_keys=True, separators=(',', ':'),
            ensure_ascii=False)
        # The files keep their order, the main one first
        solution_json = json.dumps(solution_dict, separators=(',', ':'), ensure_ascii=False)
        text = f'{problem_json}\0{solution_json}'
        # A text of a course repo may have lone surrogates, which UTF-8 cannot carry, but they
        # still have bytes to hash
        return hashlib.sha256(text.encode('utf-8', errors='surrogatepass')).hexdigest()

    @staticmethod
    def find_user_id(username: str):
        """ Return the id of the user with the given username, or None if it does not exist """
        return db.session.scalar(db.select(User.id).filter_by(username=username))

    def repeated_result(self) -> str | None:
        """ Return the stored result of the last run of the user of this new run in its problem,
        in its section, if it was the same submission (code_hash), or None. Running it again would
        give the same result. A run in another section is not repeated: it is graded and saved in
        its own section """
        last = db.session.scalar(db.select(Run).filter_by(user_id=self.user_id,
            course=self.course, section_code=self.section_code, problem=self.problem)
            .order_by(Run.started.desc()).limit(1))
        if last and last.code_hash == self.code_hash and last.finished and last.result:
            return last.result
        return None

    def start(self, capacity: int):
        """ Store this new run of a user in a problem of a course, in their section, from now, or
        raise RunRejected if a limit does not allow it now. capacity: the runs that the backends
        judge at the same time (BackendSample.capacity()) """
        # Lock the row of the user until the commit, so two requests of the same user sent at the
        # same time (e.g. by a robot) are checked one after the other, and both cannot pass
        db.session.execute(db.select(User.id).filter_by(id=self.user_id).with_for_update())
        now = datetime.datetime.now(datetime.timezone.utc)
        try:
            Run.check_limits(self.user_id, now)
            Run.check_load(self.user_id, now, capacity)
        except RunRejected:
            db.session.rollback()
            raise
        # Only the result of the last run of a problem in each section is needed. Old runs are not
        # needed
        db.session.execute(db.update(Run).filter_by(user_id=self.user_id, course=self.course,
            section_code=self.section_code, problem=self.problem).values(result=None))
        db.session.execute(db.delete(Run).filter(Run.started < now - RUNS_KEPT))
        self.started = now
        db.session.add(self)
        db.session.commit()

    @staticmethod
    def stale_age() -> datetime.timedelta:
        """ Return the time after which a run that has not finished is not running anymore """
        return datetime.timedelta(seconds=Limits.max_backend_wait() + STALE_RUN_GRACE)

    @staticmethod
    def in_progress(now: datetime.datetime):
        """ Return the condition of the runs that are running at the moment now """
        return db.and_(Run.finished.is_(None), Run.started > now - Run.stale_age())

    @staticmethod
    def check_limits(user_id: int, now: datetime.datetime):
        """ Raise RunRejected if the user cannot run code now """
        recent = db.select(Run).filter(Run.user_id == user_id, Run.started > now - RUNS_WINDOW)
        last = db.session.scalar(recent.order_by(Run.started.desc()).limit(1))
        interval = seconds_setting('MIN_RUN_INTERVAL')
        if last and not last.finished and last.started > now - Run.stale_age():
            # Most runs take a few seconds, so the client may try again soon
            raise RunRejected(lazy_gettext('Your previous run has not finished yet. Wait for its '
                'result.'), interval)
        if last and last.started > now - interval:
            wait = last.started + interval - now
            raise RunRejected(lazy_ngettext('Wait %(num)d second before running again.',
                'Wait %(num)d seconds before running again.', int(wait.total_seconds()) + 1), wait)
        count = db.session.scalar(db.select(db.func.count()).select_from(recent.subquery()))
        max_runs = app.config['MAX_RUNS_PER_HOUR']
        if count >= max_runs:
            oldest = db.session.scalar(db.select(db.func.min(Run.started)).filter(
                Run.user_id == user_id, Run.started > now - RUNS_WINDOW))
            wait = oldest + RUNS_WINDOW - now
            raise RunRejected(lazy_ngettext('You reached %(runs)d runs in an hour. Try again in '
                '%(num)d minute.', 'You reached %(runs)d runs in an hour. Try again in %(num)d '
                'minutes.', int(wait.total_seconds() // 60) + 1, runs=max_runs), wait)

    @staticmethod
    def check_load(user_id: int, now: datetime.datetime, capacity: int):
        """ Raise RunRejected if the backends, which judge capacity runs at the same time, are
        busy: every slot is taken, or FAIR_SHARE_LOAD percent of them, and the runs of the user
        took more than their fair share of the backends in the last FAIR_SHARE_WINDOW seconds.
        Without capacity (no backend answered its status), the load does not limit the runs """
        if not capacity:
            return
        running = db.session.scalar(db.select(db.func.count()).select_from(Run).filter(
            Run.in_progress(now)))
        if running >= capacity:
            raise JudgeBusy()
        if running * 100 < capacity * app.config['FAIR_SHARE_LOAD']:
            return
        window = seconds_setting('FAIR_SHARE_WINDOW')
        since = now - window
        # The users who ran code in the window share the backends, this one too
        others = db.session.scalar(db.select(db.func.count(db.distinct(Run.user_id))).filter(
            Run.started > since, Run.user_id != user_id))
        share = capacity * window.total_seconds() / (others + 1)
        runs = [(started, (finished - started).total_seconds()) for started, finished in
            db.session.execute(db.select(Run.started, Run.finished).filter(Run.user_id == user_id,
                Run.started > since, Run.finished.is_not(None)).order_by(Run.started))]
        excess = sum(duration for _, duration in runs) - share
        if excess < 0:
            return
        wait = Run.share_wait(runs, excess, window, now)
        raise RunRejected(lazy_ngettext('The judge is busy, and your recent runs took more than '
            'your share of it. Try again in %(num)d minute.', 'The judge is busy, and your recent '
            'runs took more than your share of it. Try again in %(num)d minutes.',
            int(wait.total_seconds() // 60) + 1), wait)

    @staticmethod
    def share_wait(runs: list, excess: float, window: datetime.timedelta,
            now: datetime.datetime) -> datetime.timedelta:
        """ Return the time until the runs of a user, (start, seconds) from the oldest one, that
        remain in the window took less than their share, which they exceed by excess seconds,
        as their oldest runs leave the window """
        for started, duration in runs:
            excess -= duration
            if excess < 0:
                return started + window - now
        return window

    def finish(self, result: str):
        """ Store the end of this run, and its result in JSON, which the frontend read up to
        Limits.max_result_json() bytes. The result is None if the run failed, e.g. the backend was
        not available """
        self.finished = datetime.datetime.now(datetime.timezone.utc)
        self.result = result or None
        db.session.commit()

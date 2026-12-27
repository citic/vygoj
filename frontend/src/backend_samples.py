""" Samples of the status of the backends (#162, #197): every minute one worker of the frontend asks
every backend for its status at the same time (backend_sampler.py), and stores a row for each one.
The rest of the frontend only reads the last sample: whether the judge is available, for the pages,
and the capacity of the backends and the ones that are down, for the runs. So the requests that
the backends get do not grow with the open pages, and a backend that is down delays nobody. The
samples of the last days are the history of the load of the judge. See "Samples of the backends" in
design/readme.adoc """
import datetime
import random

from flask import current_app as app
from sqlalchemy.exc import OperationalError

from backends import MAX_VERSION_LENGTH, Backends, status_count, status_text
from db import db, execute_apart

# Seconds between samples, and while a backend does not answer, to notice soon that it is back
SAMPLE_INTERVAL = 60
DOWN_SAMPLE_INTERVAL = 10
# Seconds that a sample is valid: the ones until the next one, which takes 10 when a backend accepts
# the connection and does not answer, and some more for a busy server
SAMPLE_VALIDITY = 90
# How long the samples are kept
SAMPLES_KEPT = datetime.timedelta(days=30)
# Key of the lock of PostgreSQL that the process that takes a sample holds, so only one does it at a
# time: any number that no other lock of the database uses
SAMPLE_LOCK = 197162
# Seconds that a request waits for the sample that another one is taking, and the code of the error
# of PostgreSQL when they pass (lock_not_available)
LOCK_TIMEOUT = 10
LOCK_NOT_AVAILABLE = '55P03'

class BackendSample(db.Model):
    """ The status of a backend in a sample. The rows of a sample have the same time """
    __tablename__ = 'backend_samples'
    # When the backends were asked, and the address of this one in BACKENDS, which only the
    # administrators may see
    taken = db.Column(db.DateTime(timezone=True), primary_key=True)
    uri = db.Column(db.Text, primary_key=True)
    # Whether it answered that it is online. The other columns are empty or 0 if it did not
    online = db.Column(db.Boolean, nullable=False)
    version = db.Column(db.String(MAX_VERSION_LENGTH), nullable=False)
    commit = db.Column(db.String(MAX_VERSION_LENGTH), nullable=False)
    # Runs that it judged at that moment, and how many it judges at the same time
    jobs = db.Column(db.Integer, nullable=False)
    slots = db.Column(db.Integer, nullable=False)

    @staticmethod
    def uris() -> list:
        """ Return the addresses of BACKENDS, each one once """
        return list(dict.fromkeys(app.config['BACKENDS']))

    @staticmethod
    def last_time(now: datetime.datetime):
        """ Return the SQL expression of the time of the last sample. The ones after now, taken
        before the clock of the server was set back, are ignored """
        return (db.select(db.func.max(BackendSample.taken)).where(BackendSample.taken <= now)
            .scalar_subquery())

    @staticmethod
    def read_last(connection, max_age: float) -> list:
        """ Return the rows of the last sample, in the order of BACKENDS, or an empty list if it is
        max_age seconds old or more, or lacks a backend, which was added to BACKENDS later """
        now = datetime.datetime.now(datetime.timezone.utc)
        rows = { row.uri: row for row in connection.execute(db.select(BackendSample.__table__)
            .where(BackendSample.taken == BackendSample.last_time(now),
                BackendSample.taken > now - datetime.timedelta(seconds=max_age))) }
        uris = BackendSample.uris()
        return [rows[uri] for uri in uris] if all(uri in rows for uri in uris) else []

    @staticmethod
    def latest() -> list:
        """ Return the rows of the last sample (read_last()), or an empty list if there is no valid
        one. It uses a connection of its own, returned at once: a run reads the sample before it
        waits for its backend, and the session would keep its connection meanwhile """
        with db.engine.connect() as connection:
            return BackendSample.read_last(connection, SAMPLE_VALIDITY)

    @staticmethod
    def current() -> list:
        """ Return the rows of the last sample. Without a valid one, e.g. when the frontend just
        started, take it now, or wait for the process that is taking it. The list is empty if it
        takes too long """
        rows = BackendSample.latest()
        if not rows:
            BackendSample.take(SAMPLE_VALIDITY, wait=True)
            rows = BackendSample.latest()
        return rows

    @staticmethod
    def take(max_age: float, wait: bool = False) -> bool:
        """ Take a sample, unless the last one is less than max_age seconds old, or another process
        is taking one: with wait, wait for it up to LOCK_TIMEOUT seconds. Return whether it was
        taken """
        try:
            # The end of the transaction releases the lock, also if this process dies
            with db.engine.begin() as connection:
                if (not BackendSample.lock(connection, wait)
                        or BackendSample.read_last(connection, max_age)):
                    return False
                BackendSample.store(connection)
                return True
        except OperationalError as error:
            if getattr(error.orig, 'sqlstate', None) != LOCK_NOT_AVAILABLE:
                raise
            return False

    @staticmethod
    def lock(connection, wait: bool) -> bool:
        """ Take the lock of the samples until the end of the transaction of the connection. Return
        False if another process has it, or with wait, raise OperationalError if it still has it
        after LOCK_TIMEOUT seconds """
        if not wait:
            return connection.scalar(db.select(db.func.pg_try_advisory_xact_lock(SAMPLE_LOCK)))
        connection.execute(db.text(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}s'"))
        connection.execute(db.select(db.func.pg_advisory_xact_lock(SAMPLE_LOCK)))
        return True

    @staticmethod
    def store(connection):
        """ Ask every backend for its status, store the sample, and delete the old ones """
        now = datetime.datetime.now(datetime.timezone.utc)
        uris = BackendSample.uris()
        connection.execute(db.insert(BackendSample), [
            { 'taken': now, 'uri': uri, **BackendSample.values(status) }
            for uri, status in zip(uris, Backends.ask_all(uris))])
        connection.execute(db.delete(BackendSample).where(
            BackendSample.taken < now - SAMPLES_KEPT))

    @staticmethod
    def values(status: dict | None) -> dict:
        """ Return the columns of the row of a backend with the status, or None if it did not
        answer """
        if not status or status.get('status') != 'online':
            status = None
        return { 'online': status is not None,
            **{ field: status_text(status, field) for field in ('version', 'commit') },
            **{ field: status_count(status, field) for field in ('jobs', 'slots') } }

    @staticmethod
    def seconds_to_next() -> float:
        """ Return the seconds until the next sample, 0 or less if it is due """
        rows = BackendSample.latest()
        if not rows:
            return 0
        interval = SAMPLE_INTERVAL if all(row.online for row in rows) else DOWN_SAMPLE_INTERVAL
        age = datetime.datetime.now(datetime.timezone.utc) - rows[0].taken
        return interval - age.total_seconds()

    @staticmethod
    def mark_down(uri: str):
        """ Correct the last sample: a run could not reach the backend at the URI. So the runs of
        every worker try it last, and the pages know it, until the next sample """
        now = datetime.datetime.now(datetime.timezone.utc)
        execute_apart(db.update(BackendSample).where(BackendSample.uri == uri,
            BackendSample.taken == BackendSample.last_time(now)).values(
            BackendSample.values(None)))

    @staticmethod
    def capacity() -> int:
        """ Return the runs that the backends judge at the same time: the sum of the slots of the
        ones that answered in the last sample, or 0 if none of them did """
        return sum(row.slots for row in BackendSample.current())

    @staticmethod
    def run_order() -> list:
        """ Return the URIs of the backends in the order in which a run tries them: random, so the
        runs spread over them, with the ones that did not answer in the last sample at the end, so
        a run waits for them only when no other one judged it. A run goes on to the next backend if
        one has all its slots taken, or could not be reached """
        down = { row.uri for row in BackendSample.latest() if not row.online }
        uris = BackendSample.uris()
        random.shuffle(uris)
        # The sort is stable: the order stays random among the backends that answered, and among
        # the ones that did not
        return sorted(uris, key=lambda uri: uri in down)

    @staticmethod
    def summary() -> dict:
        """ Return the status of the judge for the pages, without the addresses of its backends:
        online if at least one of them answered in the last sample, with the runs that they judge
        (jobs) and may judge at the same time (slots) together, and their version and commit if all
        of them have the same ones, or else how many different ones they have (version_count) """
        rows = [row for row in BackendSample.current() if row.online]
        if not rows:
            return { 'status': 'offline', 'error': 'backend not available' }
        versions = { (row.version, row.commit) for row in rows }
        version, commit = next(iter(versions)) if len(versions) == 1 else ('', '')
        return { 'status': 'online', 'version': version, 'commit': commit,
            'version_count': len(versions), 'jobs': sum(row.jobs for row in rows),
            'slots': sum(row.slots for row in rows) }

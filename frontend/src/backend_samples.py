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
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.exc import OperationalError

from backends import MAX_VERSION_LENGTH, Backends, status_count, status_number, status_text
from db import db, execute_apart, read_connection

# Seconds between samples, and while a backend does not answer, to notice soon that it is back
SAMPLE_INTERVAL = 60
DOWN_SAMPLE_INTERVAL = 10
# Seconds that a sample is valid: the ones until the next one, which takes 10 when a backend accepts
# the connection and does not answer, and some more for a busy server
SAMPLE_VALIDITY = 90
# Minutes of the load of the judge that the footer of the pages shows, a column of pixels each one
LOAD_MINUTES = 60
# The use of the processors is computed from the last sample that has their time, if it is not older
# than this, e.g. when the backend was down since then
CPU_WINDOW = datetime.timedelta(minutes=10)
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
    # Seconds that the processors of its computer had worked, and all their seconds, since it
    # started, and the percentage of them that they worked since the sample before. They are None
    # if it did not tell them, or there was no sample before
    cpu_busy = db.Column(db.Float)
    cpu_total = db.Column(db.Float)
    cpu = db.Column(db.Float)
    # Bytes of memory used in its computer, and the ones that it has, or None as above
    memory_used = db.Column(db.BigInteger)
    memory_total = db.Column(db.BigInteger)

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
        one """
        with read_connection() as connection:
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
        rows = [{ 'taken': now, 'uri': uri, **BackendSample.values(status) }
            for uri, status in zip(uris, Backends.ask_all(uris))]
        times = BackendSample.last_cpu_times(connection, now)
        for row in rows:
            row['cpu'] = cpu_usage(times.get(row['uri']), (row['cpu_busy'], row['cpu_total']))
        connection.execute(db.insert(BackendSample), rows)
        connection.execute(db.delete(BackendSample).where(
            BackendSample.taken < now - SAMPLES_KEPT))

    @staticmethod
    def values(status: dict | None) -> dict:
        """ Return the columns of the row of a backend with the status, or None if it did not
        answer """
        if not status or status.get('status') != 'online':
            status = None
        memory = [status_number(status, field) for field in ('memory_used', 'memory_total')]
        return { 'online': status is not None,
            **{ field: status_text(status, field) for field in ('version', 'commit') },
            **{ field: status_count(status, field) for field in ('jobs', 'slots') },
            **{ field: status_number(status, field) for field in ('cpu_busy', 'cpu_total') },
            'cpu': None, 'memory_used': None if None in memory else int(memory[0]),
            'memory_total': None if None in memory else int(memory[1]) }

    @staticmethod
    def last_cpu_times(connection, now: datetime.datetime) -> dict:
        """ Return the last times of the processors of each backend, as {uri: (cpu_busy,
        cpu_total)}, from the samples of the last CPU_WINDOW """
        rows = connection.execute(db.select(BackendSample.uri, BackendSample.cpu_busy,
            BackendSample.cpu_total).ext(distinct_on(BackendSample.uri))
            .where(BackendSample.taken > now - CPU_WINDOW, BackendSample.taken <= now,
                BackendSample.cpu_busy.is_not(None), BackendSample.cpu_total.is_not(None))
            .order_by(BackendSample.uri, BackendSample.taken.desc()))
        return { row.uri: (row.cpu_busy, row.cpu_total) for row in rows }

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
        of them have the same ones, or else how many different ones they have (version_count).
        next_sample has the seconds until the next sample, when the pages ask again """
        rows = [row for row in BackendSample.current() if row.online]
        if not rows:
            return { 'status': 'offline', 'error': 'backend not available' }
        versions = { (row.version, row.commit) for row in rows }
        version, commit = next(iter(versions)) if len(versions) == 1 else ('', '')
        return { 'status': 'online', 'version': version, 'commit': commit,
            'version_count': len(versions), 'jobs': sum(row.jobs for row in rows),
            'slots': sum(row.slots for row in rows),
            'next_sample': max(round(BackendSample.seconds_to_next()), 0) }

    @staticmethod
    def load():
        """ Return the SQL expression of the load of a backend, a percentage: the largest of its
        slots taken and the use of its processors. Each one alone misses some runs: the short ones
        end between two samples, but they use the processors, and the ones that sleep do not use
        them, but they keep their slots. It is null without both """
        slots = 100.0 * BackendSample.jobs / db.func.nullif(BackendSample.slots, 0)
        return db.func.greatest(slots, BackendSample.cpu)

    @staticmethod
    def load_summary() -> dict:
        """ Return the load of the judge in the last hour for the footer of the pages: the values of
        each minute, from the oldest one, the average of the backends that answered, as a
        percentage, or None if none did, and how many of the backends (count) are down now """
        now = datetime.datetime.now(datetime.timezone.utc)
        ago = db.cast(db.func.floor(db.extract('epoch', db.literal(now) - BackendSample.taken)
            / 60), db.Integer)
        with read_connection() as connection:
            rows = connection.execute(db.select(ago, db.func.avg(BackendSample.load()))
                .where(BackendSample.online, BackendSample.uri.in_(BackendSample.uris()),
                    BackendSample.taken <= now,
                    BackendSample.taken > now - datetime.timedelta(minutes=LOAD_MINUTES))
                .group_by(ago))
            loads = dict(rows.all())
        last = BackendSample.latest()
        return { 'values': minute_values(loads), 'down': sum(not row.online for row in last),
            'count': len(last) }

def cpu_usage(before: tuple | None, now: tuple) -> float | None:
    """ Return the percentage of the time that the processors of a backend worked between two
    samples, from the (cpu_busy, cpu_total) of each one, or None if one of them lacks them, or the
    computer started again between them """
    if before is None or None in now or now[1] <= before[1]:
        return None
    return round(min(max(100 * (now[0] - before[0]) / (now[1] - before[1]), 0), 100), 1)

def minute_values(loads: dict) -> list:
    """ Return the loads, {minutes ago: percentage}, as a list of the last LOAD_MINUTES minutes,
    from the oldest one, with None in the ones without samples. A minute between two samples has
    none when they are a bit more than a minute apart: it takes the load of the one before """
    values = [loads.get(ago) for ago in range(LOAD_MINUTES - 1, -1, -1)]
    return [None if value is None else min(round(value), 100) for value in (
        values[i - 1] if value is None and i > 0 else value for i, value in enumerate(values))]

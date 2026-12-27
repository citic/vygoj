""" The samples of the backends: how they are taken and stored, once for every worker, what the
status of the judge (/status) and the runs know from the last one, and the thread that takes them.
See "Samples of the backends" in design/readme.adoc """
import datetime
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
import requests
import sqlalchemy

import support
from conftest import app
import backend_samples
import backends
from backend_sampler import ERROR_WAIT, MIN_WAIT, BackendSampler
from backend_samples import (SAMPLE_LOCK, SAMPLES_KEPT, BackendSample, cpu_usage,
    minute_values)
from db import MAX_CONNECTIONS, db

MAKEFILE = Path(__file__).parent.parent / 'Makefile'
URIS = ['http://backend1.invalid:9090', 'http://backend2.invalid:9090']

@pytest.fixture(name='samples')
def fixture_samples(database, backend, monkeypatch):
    """ Two fake backends, in the context of the app, where the test takes samples. Return the fake
    of both, whose asked list has the address of each status asked """
    assert database
    monkeypatch.setitem(app.config, 'BACKENDS', list(URIS))
    answer = backend.get
    backend.asked = []
    def get(uri: str, **kwargs):
        backend.asked.append(uri.removesuffix('/status'))
        return answer(uri, **kwargs)
    monkeypatch.setattr(backends.requests, 'get', get)
    with app.app_context():
        yield backend

def rows() -> list:
    """ Return every row stored, from the oldest one, in the order of their addresses """
    with db.engine.connect() as connection:
        return connection.execute(db.select(BackendSample.__table__).order_by(
            BackendSample.taken, BackendSample.uri)).all()

def age_samples(seconds: float):
    """ Make the samples stored older """
    with db.engine.begin() as connection:
        connection.execute(db.update(BackendSample).values(
            taken=BackendSample.taken - datetime.timedelta(seconds=seconds)))

# Values of a status -------------------------------------------------------------------------------

@pytest.mark.parametrize('slots, count', [
    (8, 8), (0, 0), (1024, 1024), (1025, 0), (-1, 0), (True, 0), ('8', 0), (8.5, 0), (None, 0)])
def test_slots_of_a_status(slots, count: int):
    """ The slots of a backend are an integer from 0 to 1024, or 0 """
    assert BackendSample.values({ 'status': 'online', 'slots': slots })['slots'] == count

@pytest.mark.parametrize('version, text', [
    ('0.2.0', '0.2.0'), ('v' * 65, 'v' * 64), ('0\0', ''), ('\ud800', ''), ('a\nb', ''), (2, ''),
    (None, '')])
def test_version_of_a_status(version, text: str):
    """ The version of a backend is a short text that the database can store, or empty """
    assert BackendSample.values({ 'status': 'online', 'version': version })['version'] == text

@pytest.mark.parametrize('status', [None, {}, { 'slots': 8 }, { 'status': 'stopped', 'slots': 8 }])
def test_backend_that_is_not_online(status):
    """ A backend that did not answer that it is online has no version nor slots """
    assert BackendSample.values(status) == { 'online': False, 'version': '', 'commit': '',
        'jobs': 0, 'slots': 0, 'cpu_busy': None, 'cpu_total': None, 'cpu': None,
        'memory_used': None, 'memory_total': None }

@pytest.mark.parametrize('number, stored', [
    (0, 0), (12.5, 12.5), (-1, None), (float('nan'), None), (float('inf'), None), (True, None),
    ('5', None), (10**400, None)])
def test_load_of_a_status(number, stored):
    """ The load of a computer is made of numbers that the database can store """
    status = { 'status': 'online', 'cpu_busy': number, 'cpu_total': 100, 'memory_used': number }
    values = BackendSample.values(status)
    assert values['cpu_busy'] == stored and values['cpu_total'] == 100
    # The memory used says nothing without the one that the computer has
    assert values['memory_used'] is None and values['memory_total'] is None

@pytest.mark.parametrize('before, now, percentage', [
    ((100, 1000), (150, 1100), 50), ((100, 1000), (100, 1100), 0), ((0, 0), (1, 3), 33.3),
    ((100, 1000), (99, 1100), 0), ((100, 1000), (300, 1100), 100), (None, (150, 1100), None),
    ((100, 1000), (5, 50), None), ((100, 1000), (100, 1000), None),
    ((100, 1000), (None, None), None)])
def test_cpu_usage(before, now, percentage):
    """ The use of the processors between two samples is a percentage, unknown if the computer
    started again between them """
    assert cpu_usage(before, now) == percentage

def test_minute_values():
    """ The load has a value per minute, from the oldest one. A minute without samples takes the
    one before, but two of them do not: the samples stopped """
    values = minute_values({ 0: 12.4, 2: 55.5, 58: 120.0 })
    assert len(values) == 60 and values[-4:] == [None, 56, 56, 12]
    assert values[:4] == [None, 100, 100, None]
    assert minute_values({}) == [None] * 60

# Samples ------------------------------------------------------------------------------------------

def test_sample_has_every_backend(samples):
    """ A sample stores the status of every backend with the same time, also of the ones that do
    not answer """
    samples.down = { URIS[0] }
    samples.busy = { URIS[1] }
    assert BackendSample.take(0)
    first, second = rows()
    assert first.taken == second.taken
    assert tuple(first)[1:7] == (URIS[0], False, '', '', 0, 0)
    assert tuple(second)[1:7] == (URIS[1], True, 'test', 'test', 8, 8)

def test_backends_are_asked_at_the_same_time(samples, monkeypatch):
    """ The backends are asked in parallel, so one that does not answer does not delay the others:
    here each one answers only when both were asked """
    both = threading.Barrier(2, timeout=10)
    def get(uri: str, **kwargs):
        both.wait()
        return samples.get(uri, **kwargs)
    monkeypatch.setattr(backends.requests, 'get', get)
    assert BackendSample.take(0) and all(row.online for row in rows())

def test_sample_is_shared(samples):
    """ What reads the sample does not ask the backends again while it is valid, and a sample is
    not taken twice when two workers find it due """
    assert BackendSample.capacity() == 16 and sorted(samples.asked) == URIS
    assert BackendSample.capacity() == 16 and BackendSample.summary()['slots'] == 16
    assert not BackendSample.take(10)
    assert len(samples.asked) == 2 and len(rows()) == 2
    age_samples(91)
    assert BackendSample.latest() == [] and BackendSample.capacity() == 16
    assert len(samples.asked) == 4 and len(rows()) == 4

def test_new_backend_makes_the_sample_invalid(samples, monkeypatch):
    """ The last sample before a restart that added a backend lacks it, so another one is taken,
    and the backends that were removed are not counted """
    monkeypatch.setitem(app.config, 'BACKENDS', URIS[:1])
    assert BackendSample.capacity() == 8
    monkeypatch.setitem(app.config, 'BACKENDS', URIS)
    assert BackendSample.capacity() == 16 and len(samples.asked) == 3
    monkeypatch.setitem(app.config, 'BACKENDS', URIS[1:] * 2)
    assert BackendSample.capacity() == 8 and len(samples.asked) == 3

def test_samples_of_the_future_are_ignored(samples):
    """ If the clock of the server is set back, the samples taken before go on """
    BackendSample.take(0)
    age_samples(-3600)
    assert BackendSample.capacity() == 16 and len(samples.asked) == 4
    assert BackendSample.capacity() == 16 and len(samples.asked) == 4

def test_old_samples_are_deleted(samples):
    """ Each sample deletes the ones of more than 30 days ago """
    assert samples
    BackendSample.take(0)
    age_samples(SAMPLES_KEPT.total_seconds() - 60)
    BackendSample.take(0)
    assert len(rows()) == 4
    age_samples(120)
    BackendSample.take(0)
    assert len(rows()) == 4

def test_one_process_takes_the_sample(samples, monkeypatch):
    """ While another process takes the sample, nobody else does: the thread goes on, and a request
    waits for it, but not forever """
    monkeypatch.setattr(backend_samples, 'LOCK_TIMEOUT', 1)
    with db.engine.begin() as other:
        other.execute(sqlalchemy.select(sqlalchemy.func.pg_advisory_xact_lock(SAMPLE_LOCK)))
        assert not BackendSample.take(0)
        assert BackendSample.capacity() == 0 and BackendSample.summary()['status'] == 'offline'
        assert not samples.asked
    assert BackendSample.capacity() == 16

def test_time_of_the_next_sample(samples):
    """ A sample is due each minute, and each 10 seconds while a backend is down """
    assert BackendSample.seconds_to_next() == 0
    BackendSample.take(0)
    assert 58 < BackendSample.seconds_to_next() <= 60
    age_samples(61)
    assert BackendSample.seconds_to_next() < 0
    samples.down = { URIS[1] }
    BackendSample.take(0)
    assert 8 < BackendSample.seconds_to_next() <= 10

# Load ---------------------------------------------------------------------------------------------

def test_cpu_since_the_last_sample(samples, monkeypatch):
    """ The use of the processors of a backend is the one since its last sample with their times,
    also if a run or a sample found it down meanwhile """
    monkeypatch.setitem(app.config, 'BACKENDS', URIS[:1])
    def sample(**load) -> tuple:
        age_samples(60)
        samples.load = load
        BackendSample.take(0)
        row = rows()[-1]
        return row.cpu, row.memory_used, row.memory_total
    assert sample(cpu_busy=100, cpu_total=1000, memory_used=3, memory_total=8) == (None, 3, 8)
    assert sample(cpu_busy=125, cpu_total=1100) == (25, None, None)
    BackendSample.mark_down(URIS[0])
    samples.down = set(URIS)
    assert sample() == (None, None, None)
    samples.down = set()
    assert sample(cpu_busy=200, cpu_total=1200) == (50, None, None)
    assert sample(cpu_busy=1, cpu_total=10) == (None, None, None)

def add_sample(minutes: float, *loads):
    """ Store a sample taken so many minutes ago, whose backends have the given loads: (jobs, cpu)
    with 8 slots, or None if it was down """
    taken = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=minutes)
    with db.engine.begin() as connection:
        connection.execute(db.insert(BackendSample), [{ 'taken': taken, 'uri': uri,
            **BackendSample.values(None), 'online': load is not None,
            'slots': 8 if load else 0, 'jobs': load[0] if load else 0,
            'cpu': load[1] if load else None } for uri, load in zip(URIS, loads)])

def test_load_of_the_last_hour(samples):
    """ The load of each minute is the average of the backends that answered, each one the largest
    of its slots taken and its processors """
    add_sample(70, (8, 100), (8, 100))
    add_sample(50.5, None, None)
    add_sample(5.5, (4, 10), (0, 30))
    add_sample(4.5, (2, None), None)
    add_sample(0.6, (0, 0), (0, 5))
    add_sample(0.3, (8, 5), (8, 100))
    assert samples
    load = BackendSample.load_summary()
    assert load['values'][-7:] == [None, 40, 25, 25, None, None, 51]
    assert load['values'][:-7] == [None] * 53
    assert (load['down'], load['count']) == (0, 2)
    add_sample(0, (0, 0), None)
    assert BackendSample.load_summary()['down'] == 1

# Runs ---------------------------------------------------------------------------------------------

def test_run_order(samples, monkeypatch):
    """ Each run tries every backend once, in a random order, and the ones that did not answer in
    the last sample, or to a run after it, at the end """
    uris = [f'http://backend{number}.invalid:9090' for number in range(5)]
    monkeypatch.setitem(app.config, 'BACKENDS', uris)
    orders = { tuple(BackendSample.run_order()) for _ in range(50) }
    assert all(sorted(order) == uris for order in orders) and len(orders) > 1
    samples.down = { uris[1] }
    BackendSample.take(0)
    BackendSample.mark_down(uris[3])
    orders = { tuple(BackendSample.run_order()) for _ in range(50) }
    assert all(sorted(order[-2:]) == [uris[1], uris[3]] for order in orders) and len(orders) > 1
    assert BackendSample.capacity() == 3 * 8

def test_mark_down_corrects_only_the_last_sample(samples):
    """ A run that could not reach a backend changes the last sample, not the history """
    assert samples
    BackendSample.take(0)
    age_samples(30)
    BackendSample.take(0)
    BackendSample.mark_down(URIS[0])
    assert [row.online for row in rows()] == [True, True, False, True]

# Status of the judge ------------------------------------------------------------------------------

@pytest.mark.parametrize('down', [set(), { URIS[0] }, { URIS[1] }])
def test_status_with_some_backend(client, samples, down: set):
    """ The judge is online while any backend answers, with the runs and slots of the ones that do.
    Visitors do not get the addresses nor the limits of the backends """
    samples.down = down
    samples.busy = { URIS[0] }
    response = client.get('/status')
    online = [uri for uri in URIS if uri not in down]
    assert response.status_code == 200 and response.json == { 'status': 'online',
        'version': 'test', 'commit': 'test', 'version_count': 1,
        'jobs': 8 * (URIS[0] in online), 'slots': 8 * len(online),
        'next_sample': 10 if down else 60 }

def test_status_without_backends(client, samples):
    """ Without any backend the judge is offline, and nobody gets their addresses """
    samples.down = set(URIS)
    response = client.get('/status')
    assert response.status_code == 504 and response.json['status'] == 'offline'
    assert '.invalid' not in response.text

@pytest.mark.parametrize('down', [set(), { URIS[1] }, set(URIS)])
def test_load_for_logged_users(client, student, samples, down: set):
    """ Only logged users get the load of the judge, also while it is offline, and not the
    addresses of the backends """
    samples.down = down
    samples.busy = { URIS[0] }
    assert 'load' not in client.get('/status').json
    client.login(student)
    response = client.get('/status')
    load = response.json['load']
    assert (load['down'], load['count']) == (len(down), 2) and '.invalid' not in response.text
    assert load['values'][-1] == { 0: 50, 1: 100, 2: None }[len(down)]

def ask_status_at_once(client, count: int) -> list:
    """ Return the HTTP status of the answers to /status asked by so many threads at once, with the
    session of the client, and whether each one has the load, which only logged users get """
    start = threading.Barrier(count)
    def ask(asker) -> tuple:
        start.wait()
        response = asker.get('/status')
        return response.status_code, 'load' in response.json
    askers = [app.test_client() for _ in range(count)]
    for asker in askers:
        asker.set_cookie('session', client.get_cookie('session').value)
    with ThreadPoolExecutor(count) as threads:
        return list(threads.map(ask, askers))

def test_connections_of_logged_users(client, student, samples, monkeypatch):
    """ The session of each logged user takes a connection of the pool, and reading the samples does
    not take another one, so the status answers even if every thread asks for it at once, also
    without a sample, when one of them needs another connection to take it """
    threads = int(re.search(r'^THREADS=(\d+)', MAKEFILE.read_text('utf-8'), re.M)[1])
    # The thread that takes the samples uses one too, and another one lets a request go on
    assert MAX_CONNECTIONS == threads + 2
    client.login(student)
    assert ask_status_at_once(client, threads) == [(200, True)] * threads
    assert len(samples.asked) == 2
    with app.app_context():
        pool = db.engine.pool
    taken = []
    connect = pool.connect
    monkeypatch.setattr(pool, 'connect', lambda: taken.append(True) or connect())
    assert client.get('/status').status_code == 200
    assert len(taken) == 1

def test_status_of_different_versions(samples, monkeypatch):
    """ Backends with different versions have no version together, only how many they are """
    def get(uri: str, **_):
        return support.fake_response(200, '{"status": "online", "version": "0.%d.0"}'
            % URIS.index(uri.removesuffix('/status')))
    monkeypatch.setattr(backends.requests, 'get', get)
    assert samples
    summary = BackendSample.summary()
    assert summary['version_count'] == 2 and summary['version'] == summary['commit'] == ''

# Thread -------------------------------------------------------------------------------------------

def test_turns_of_the_sampler(samples):
    """ A turn of the thread takes the sample only if it is due, or if a run asked for it, but not
    twice in a second """
    assert 58 < BackendSampler.turn(False) <= 60 and len(samples.asked) == 2
    BackendSampler.turn(False)
    BackendSampler.turn(True)
    assert len(samples.asked) == 2
    age_samples(2)
    BackendSampler.turn(False)
    assert len(samples.asked) == 2
    samples.down = { URIS[0] }
    assert 8 < BackendSampler.turn(True) <= 10 and len(samples.asked) == 4
    age_samples(10)
    samples.down = set()
    assert 58 < BackendSampler.turn(False) <= 60 and len(samples.asked) == 6

def test_sampler_waits_for_another_worker(samples):
    """ While another worker takes the sample, the thread looks again a second later """
    with db.engine.begin() as other:
        other.execute(sqlalchemy.select(sqlalchemy.func.pg_advisory_xact_lock(SAMPLE_LOCK)))
        assert BackendSampler.turn(False) == MIN_WAIT and not samples.asked

def test_errors_do_not_stop_the_sampler(samples, monkeypatch, caplog):
    """ An error, e.g. of the database, is logged, and the thread goes on """
    assert samples
    def fail(*_):
        raise sqlalchemy.exc.OperationalError('SELECT 1', {}, Exception('connection refused'))
    monkeypatch.setattr(BackendSample, 'take', fail)
    assert BackendSampler.turn(False) == ERROR_WAIT
    assert 'The sample of the backends failed' in caplog.text

def test_run_wakes_the_sampler(samples, monkeypatch):
    """ A run that could not reach a backend marks it down for every worker, and wakes the thread,
    which takes a sample at once """
    monkeypatch.setattr(BackendSampler, '_wake', threading.Event())
    BackendSample.take(0)
    turns = []
    def turn(urgent: bool) -> float:
        turns.append(urgent)
        if len(turns) == 1:
            BackendSampler.report_down(URIS[0])
        elif len(turns) == 3:
            raise KeyboardInterrupt
        return 0.01 if urgent else 60
    monkeypatch.setattr(BackendSampler, 'turn', turn)
    with pytest.raises(KeyboardInterrupt):
        BackendSampler.run(app)
    assert turns == [False, True, False]
    assert samples and [row.online for row in BackendSample.latest()] == [False, True]

def test_one_thread_per_process(monkeypatch):
    """ The first request starts the thread, and the next ones do nothing """
    started = []
    release = threading.Event()
    def run(flask_app):
        started.append(flask_app)
        release.wait(10)
    monkeypatch.setattr(BackendSampler, '_thread', None)
    monkeypatch.setattr(BackendSampler, 'run', run)
    for _ in range(3):
        BackendSampler.start(app)
    release.set()
    BackendSampler._thread.join(10) # pylint: disable=protected-access
    assert started == [app]

def test_request_errors_are_logged_without_traceback(samples, monkeypatch, caplog):
    """ A backend that refuses the connection is expected: a line of the log tells it """
    def get(uri: str, **_):
        raise requests.exceptions.ConnectionError(f'{uri} refused')
    monkeypatch.setattr(backends.requests, 'get', get)
    assert samples and BackendSample.capacity() == 0
    assert 'refused' in caplog.text and 'Traceback' not in caplog.text

""" The samples of the backends: how they are taken and stored, once for every worker, what the
status of the judge (/status) and the runs know from the last one, and the thread that takes them.
See "Samples of the backends" in design/readme.adoc """
import datetime
import threading

import pytest
import requests
import sqlalchemy

import support
from conftest import app
import backend_samples
import backends
from backend_sampler import ERROR_WAIT, MIN_WAIT, BackendSampler
from backend_samples import SAMPLE_LOCK, SAMPLES_KEPT, BackendSample
from db import db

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
        'jobs': 0, 'slots': 0 }

# Samples ------------------------------------------------------------------------------------------

def test_sample_has_every_backend(samples):
    """ A sample stores the status of every backend with the same time, also of the ones that do
    not answer """
    samples.down = { URIS[0] }
    samples.busy = { URIS[1] }
    assert BackendSample.take(0)
    first, second = rows()
    assert first.taken == second.taken
    assert tuple(first)[1:] == (URIS[0], False, '', '', 0, 0)
    assert tuple(second)[1:] == (URIS[1], True, 'test', 'test', 8, 8)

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
        'jobs': 8 * (URIS[0] in online), 'slots': 8 * len(online) }

def test_status_without_backends(client, samples):
    """ Without any backend the judge is offline, and nobody gets their addresses """
    samples.down = set(URIS)
    response = client.get('/status')
    assert response.status_code == 504 and response.json['status'] == 'offline'
    assert '.invalid' not in response.text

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

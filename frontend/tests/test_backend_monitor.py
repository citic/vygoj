""" The monitor of the backends for the administrators (/admin/monitor): the last sample of each
one, the history of its load in each period, the runs in progress, and its refreshes, which take a
new sample when the last one is old. See "Monitor of the backends" in design/readme.adoc """
import datetime
import html
import re

import pytest

import support
from conftest import app
from test_backend_samples import URIS, add_sample, age_samples, fixture_samples, rows
from backend_samples import BackendSample
from courses.course_section import NO_SECTION_CODE
from db import db
from load_history import LEFT, PERIODS, RIGHT, WIDTH, LoadHistory
from runs import Run
from user_sessions import UserSession

# The fixture of the other module, which pytest finds by its name here
assert fixture_samples

UTC = datetime.timezone.utc

@pytest.fixture(name='monitor')
def fixture_monitor(client, admin, samples):
    """ The fake backends of the samples, with an administrator logged in """
    client.login(admin)
    return samples

def text_of(response) -> str:
    """ Return the text of a page without its marks, with single spaces """
    return ' '.join(html.unescape(re.sub(r'<[^>]+>', ' ', response.text)).split())

def add_run(user, started: float, finished: float = None, problem: str = 'sum'):
    """ Store a run of the user that started, and finished if so, that many seconds ago """
    now = datetime.datetime.now(UTC)
    db.session.add(Run(user_id=user.id, course='CI0112', section_code=NO_SECTION_CODE,
        problem=problem, code_hash='', started=now - datetime.timedelta(seconds=started),
        finished=None if finished is None else now - datetime.timedelta(seconds=finished)))
    db.session.commit()

# Page ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize('path', ['/admin/monitor', '/admin/monitor/state'])
def test_monitor_is_for_administrators(client, samples, make_user, path: str):
    """ Nobody else sees the addresses of the backends, nor who runs code """
    assert client.get(path).status_code == 403
    for role in ('student', 'professor', 'staff'):
        client.login(make_user(f'the_{role}', roles=[role]))
        response = client.get(path)
        assert response.status_code == 403 and '.invalid' not in response.text
        assert '/admin/monitor' not in client.get('/').text
    assert not samples.asked

def test_last_sample_of_each_backend(client, monitor):
    """ The page has the state, version, runs, processors, and memory of each backend, and links
    to it from the chart of the footer """
    monitor.load = { 'cpu_busy': 100, 'cpu_total': 1000, 'memory_used': 3 * 2**30,
        'memory_total': 8 * 2**30 }
    BackendSample.take(0)
    age_samples(60)
    monitor.load = { **monitor.load, 'cpu_busy': 142, 'cpu_total': 1100 }
    monitor.busy = { URIS[0] }
    monitor.down = { URIS[1] }
    BackendSample.take(0)
    page = client.get('/admin/monitor')
    text = text_of(page)
    assert f'{URIS[0]} check_circle Available test test 8 of 8 42% 3.0 GiB of 8.0 GiB' in text
    assert f'{URIS[1]} error No answer — — — —' in text
    assert re.search(r'Last sample: \d+:\d\d:\d\d', text)
    assert 'class=load_link href=/admin/monitor' in client.get('/').text

def test_monitor_without_samples(client, monitor, monkeypatch):
    """ The page tells that no sample could be taken, instead of failing """
    monkeypatch.setattr(BackendSample, 'take', lambda *_, **__: False)
    page = client.get('/admin/monitor')
    assert page.status_code == 200 and not monitor.asked
    text = text_of(page)
    assert 'No sample of the backends could be taken' in text and 'No samples' in text

# Refreshes ----------------------------------------------------------------------------------------

@pytest.mark.parametrize('age, max_age, taken', [
    (5, '1', True), (5, '10', False), (5, '5', True), (30, '3600', False), (70, '3600', True),
    (5, '0', True), (5, '-3', True), (5, 'x', False), (5, '', False), (0, '1', False)])
def test_refresh_takes_a_sample(client, monitor, age: int, max_age: str, taken: bool):
    """ A refresh takes a sample if the last one is older than the rate of the page. A rate out of
    its range is the nearest one, and one that is not a number is the one of the samples """
    BackendSample.take(0)
    age_samples(age)
    monitor.asked.clear()
    response = client.get(f'/admin/monitor/state?max_age={max_age}')
    assert response.status_code == 200 and '<html' not in response.text
    assert len(monitor.asked) == (2 if taken else 0)
    assert len(rows()) == (4 if taken else 2)

def test_refreshes_are_not_activity(client, monitor):
    """ The refreshes of a page left open do not keep its session active, and are not visits """
    assert monitor
    old = datetime.datetime.now(UTC) - datetime.timedelta(minutes=10)
    db.session.execute(db.update(UserSession).values(last_active=old))
    db.session.commit()
    def last_active():
        db.session.rollback()
        return db.session.scalar(db.select(UserSession.last_active))
    client.get('/admin/monitor/state')
    assert last_active() == old
    client.get('/admin/monitor')
    assert last_active() > old

# Runs in progress ---------------------------------------------------------------------------------

def test_runs_in_progress(client, monitor, student, professor):
    """ The page has the runs that did not finish, the oldest first, but not the ones of a server
    that stopped """
    assert monitor
    assert 'No run is in progress.' in text_of(client.get('/admin/monitor'))
    add_run(student, 5)
    add_run(professor, 12, problem='echo')
    add_run(student, 60, 50, problem='finished')
    add_run(student, Run.stale_age().total_seconds() + 5, problem='stale')
    page = client.get('/admin/monitor/state')
    text = text_of(page)
    assert 'Runs in progress (2)' in text
    clock = r'\d+:\d\d:\d\d [AP]M'
    assert re.search(f'CI0112 echo {clock} 1[23] .*CI0112 sum {clock} [56] ', text + ' ')
    assert f'href=/user/{student.id} ' in page.text
    assert 'href=/problem/CI0112/echo>' in page.text
    assert 'finished' not in page.text and 'stale' not in page.text

def test_many_runs_in_progress(client, monitor, student, monkeypatch):
    """ The page has a bound of runs, and tells how many there are """
    assert monitor
    monkeypatch.setattr('backend_monitor.MAX_RUNS_SHOWN', 2)
    for seconds in (1, 2, 3):
        add_run(student, seconds)
    text = text_of(client.get('/admin/monitor'))
    assert 'Runs in progress (3)' in text and 'Only the 2 oldest ones are shown.' in text

# History ------------------------------------------------------------------------------------------

@pytest.fixture(name='in_costa_rica')
def fixture_in_costa_rica(samples, monkeypatch):
    """ A request with the dates in a time zone six hours before UTC, and two fake backends """
    monkeypatch.setitem(app.config, 'TIME_ZONE', 'America/Costa_Rica')
    with app.test_request_context():
        yield samples

@pytest.mark.usefixtures('in_costa_rica')
@pytest.mark.parametrize('period', list(PERIODS))
def test_columns_of_a_period(period: str):
    """ Each column has the average of the samples of its step, the highest one, and how many the
    backend did not answer. The columns fill the chart """
    step = PERIODS[period].step.total_seconds()
    # The middle of the step before the current one
    middle = datetime.datetime.now(UTC).timestamp() % step + step / 2
    add_sample(middle / 60, (0, 10), (8, 0))
    add_sample((middle + step / 4) / 60, (4, 10), None)
    add_sample((middle + step * PERIODS[period].count) / 60, (8, 100), (8, 100))
    first, second = LoadHistory(PERIODS[period]).charts
    assert (first.uri, second.uri) == tuple(URIS)
    assert first.columns[-2][1:] == (30, 50, 0) and second.columns[-2][1:] == (100, 100, 1)
    assert len(first.columns) == PERIODS[period].count
    assert first.x(len(first.columns)) == WIDTH - RIGHT and first.x(0) == LEFT
    others = first.columns[:-2]
    assert all(column.load is None and not column.missed for column in others)
    assert first.summary() == ('Average load: 30%, highest: 50%', '')
    assert second.summary() == ('Average load: 100%, highest: 100%',
        '1 sample without answer')

@pytest.mark.usefixtures('in_costa_rica')
@pytest.mark.parametrize('period, count, text', [
    ('hour', (4, 7), r'\d+:\d0\s[AP]M'), ('day', (7, 9), r'(12|3|6|9):00\s[AP]M'),
    ('week', (6, 8), r'[A-Z][a-z]{2} \d+'), ('month', (5, 7), r'[A-Z][a-z]{2} \d+')])
def test_times_below_a_chart(period: str, count: tuple, text: str):
    """ The times below a chart are round ones in the time zone of the sections, far enough from
    each other and from the edges """
    times = LoadHistory(PERIODS[period]).charts[0].dates()
    assert count[0] <= len(times) <= count[1]
    positions = [x for x, _ in times]
    assert all(after - before > 60 for before, after in zip(positions, positions[1:]))
    assert all(re.fullmatch(text, value) for _, value in times), times

@pytest.mark.usefixtures('in_costa_rica')
def test_shape_of_the_columns():
    """ The columns with load are a shape as high as their loads, and a gap without samples splits
    it. A minute between two samples has the one of the minute before, but not two of them """
    second = datetime.datetime.now(UTC).timestamp() % 60 / 60
    add_sample(second + 0.5, (8, 0), None)
    add_sample(second + 2.5, (4, 0), None)
    add_sample(second + 6.5, (0, 0), None)
    chart, missing = LoadHistory(PERIODS['hour']).charts
    assert [column.load for column in chart.columns[-8:]] == [0, 0, None, None, 50, 50, 100, 100]
    path = chart.path()
    assert path.count('M') == path.count('Z') == 2 and 'V58.0H' in path and 'V8.0H' in path
    assert missing.path() == '' and len(missing.missed()) == 3

def test_period_of_the_page(client, monitor):
    """ The page has the period of its URL, and the last hour with an unknown one. The table of the
    numbers has the newest step first """
    assert monitor
    add_sample(0.01, (2, 0), (4, 0))
    page = client.get('/admin/monitor?period=week').text
    assert '<option value=week selected>' in page and page.count('class=week_chart') == 2
    assert re.search(r'<th scope=row>\w+ \d+, \d+:00\s[AP]M</th>\s*<td class=count>25%</td>\s*'
        r'<td class=count>50%</td>', page)
    assert '<option value=hour selected>' in client.get('/admin/monitor?period=year').text

def test_monitor_in_spanish(client, admin, monitor):
    """ The texts of the page are in the language of the administrator """
    assert monitor
    client.login(admin)
    with client.session_transaction(base_url=support.BASE_URL) as session:
        session['user'] = { **session['user'], 'language': 'es' }
    text = text_of(client.get('/admin/monitor'))
    for words in ('Monitor de los backends', 'Última hora', 'Refrescar ahora', 'Disponible',
            'No hay ejecuciones en curso.'):
        assert words in text

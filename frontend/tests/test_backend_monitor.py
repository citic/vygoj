""" The monitor of the backends for the administrators (/admin/monitor): the last sample of each
one, the load of each minute of the days, the runs in progress, and its refreshes, which take a
new sample when the last one is old. See "Monitor of the backends" in design/readme.adoc """
import datetime
import html
import re

import pytest

import support
from conftest import app
from test_backend_samples import URIS, add_sample, age_samples, fixture_samples, rows
import load_history
from backend_samples import BackendSample
from courses.course_section import NO_SECTION_CODE
from db import db
from load_history import past_loads, today_loads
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

@pytest.mark.parametrize('path', ['/admin/monitor', '/admin/monitor/state',
    '/admin/monitor/days?backend=http://backend1.invalid:9090'])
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
    assert 'No sample of the backends could be taken' in text_of(page)
    # The text of the empty charts
    assert page.text.count('. No samples') == 2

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
    client.get('/admin/monitor/days', query_string={ 'backend': URIS[0] })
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

# Days ---------------------------------------------------------------------------------------------

NOW = datetime.datetime(2026, 3, 11, 20, 0, 30, tzinfo=UTC)

@pytest.fixture(name='in_costa_rica')
def fixture_in_costa_rica(samples, monkeypatch):
    """ A request on March 11th at 14:00:30 in the time zone of the sections, six hours before UTC,
    with two fake backends """
    monkeypatch.setitem(app.config, 'TIME_ZONE', 'America/Costa_Rica')
    monkeypatch.setattr(load_history, 'today', lambda: datetime.date(2026, 3, 11))
    monkeypatch.setattr(load_history.time, 'time', NOW.timestamp)
    with app.test_request_context():
        yield samples

def store(taken: datetime.datetime, *loads):
    """ Store a sample taken at the moment, as add_sample() of test_backend_samples.py does """
    add_sample((datetime.datetime.now(UTC) - taken).total_seconds() / 60, *loads)

def shown(day) -> dict:
    """ Return the minutes of the day that have a load, as {minute: load} """
    return { minute: load for minute, load in enumerate(day.values) if load is not None }

@pytest.mark.usefixtures('in_costa_rica')
def test_minutes_of_today():
    """ Each minute has the average of its samples, in the place of its local time, and the
    minutes that the backend did not answer are marked. A minute between two samples is as the one
    before, but not two of them, nor the ones that did not come yet """
    second = datetime.timedelta(seconds=1)
    store(NOW - 1800 * second, (0, 10), (8, 0))
    store(NOW - 1780 * second, (4, 10), None)
    store(NOW - 20 * second, (0, 20), None)
    # Yesterday at 23:59:30
    store(NOW - (14 * 3600 + 60) * second, (8, 100), (8, 100))
    first, other = today_loads().values()
    assert list(today_loads()) == URIS
    assert shown(first) == { 13 * 60 + 30: 30, 13 * 60 + 31: 30, 14 * 60: 20 }
    assert first.peak == 50 and first.missed == [] and round(first.average()) == 27
    assert shown(other) == { 13 * 60 + 30: 100, 13 * 60 + 31: 100 }
    assert other.missed == [13 * 60 + 30, 13 * 60 + 31, 14 * 60]
    assert first.values_text() == ',' * (13 * 60 + 30) + '30,30' + ',' * 29 + '20'
    assert other.missed_text() == '810,811,840'
    assert other.summary() == ('Wed, Mar 11. Average load: 100%, highest: 100%. '
        '3 minutes without answer')

@pytest.mark.usefixtures('in_costa_rica')
def test_days_before_today():
    """ The days before today are the ones since the first sample, the newest first, at most the
    29 that VygOJ keeps besides today, also the ones without samples in the middle """
    assert past_loads(URIS[0]) == []
    day = datetime.timedelta(days=1)
    midnight = datetime.datetime(2026, 3, 11, 6, tzinfo=UTC)
    store(midnight, (8, 0), (8, 0))
    store(midnight - day / 1440, (2, 0), (8, 0))
    store(midnight - 3 * day, None, (8, 0))
    days = past_loads(URIS[0])
    assert [day.date.day for day in days] == [10, 9, 8]
    assert shown(days[0]) == { 1439: 25 } and shown(days[1]) == {} and days[2].missed == [0, 1]
    assert days[1].summary() == 'Mon, Mar 9. No samples'
    store(midnight - 29 * day, (0, 7), None)
    store(midnight - 29 * day - day / 1440, (8, 0), None)
    days = past_loads(URIS[0])
    assert len(days) == 29 and shown(days[-1]) == { 0: 7, 1: 7 }

@pytest.mark.usefixtures('in_costa_rica')
def test_day_when_the_clocks_change(monkeypatch):
    """ In the days of 23 and 25 hours, each minute has the place of its local time """
    monkeypatch.setitem(app.config, 'TIME_ZONE', 'America/New_York')
    # The clocks went from 2:00 to 3:00 on March 8th: noon is 16:00 UTC, and not 17:00
    store(datetime.datetime(2026, 3, 8, 16, 0, 5, tzinfo=UTC), (4, 0), None)
    store(datetime.datetime(2026, 3, 7, 17, 0, 5, tzinfo=UTC), (4, 0), None)
    monkeypatch.setattr(load_history, 'today', lambda: datetime.date(2026, 3, 9))
    assert [min(shown(day)) for day in past_loads(URIS[0])] == [720, 720]

def test_charts_of_the_page(client, monitor):
    """ The page has the chart of today of each backend, and a row of numbers. The ones of the
    days before come apart, for the elements of the same backend """
    assert monitor
    add_sample(0.01, (2, 0), (4, 0))
    add_sample(24 * 60, (8, 0), (0, 10))
    page = client.get('/admin/monitor').text
    assert page.count('class=day_chart') == 2 and 'id=today_2' in page
    # The hours of each one, in the three of each piece
    assert page.count('<svg viewBox="0 0 180 34"') == 16
    assert re.findall(r'<span>(\d\d)</span>', page) == [f'{hour:02}' for hour in range(24)] * 2
    assert re.search(r'50%</td>\s*<td class=count>50%</td>\s*<td class=count>0</td>', page)
    days = client.get('/admin/monitor/days', query_string={ 'backend': URIS[1] })
    assert days.status_code == 200 and '<html' not in days.text
    assert days.text.count('class=day_chart') == 1 and 'id=past_days_2' in days.text
    assert 'id=past_numbers_2' in days.text and '10%' in days.text and '100%' not in days.text

@pytest.mark.parametrize('uri', [None, '', 'http://other.invalid:9090', "' OR 1=1 --"])
def test_days_of_an_unknown_backend(client, monitor, uri):
    """ Only the backends of BACKENDS have days, and nothing is asked to any address """
    response = client.get('/admin/monitor/days', query_string={ 'backend': uri } if uri else {})
    assert response.status_code == 404 and not monitor.asked

def test_backend_without_previous_days(client, monitor):
    """ A new backend has no previous days, and the page tells it """
    assert monitor
    response = client.get('/admin/monitor/days', query_string={ 'backend': URIS[0] })
    assert 'There are no samples of the days before today.' in response.text

def test_monitor_in_spanish(client, admin, monitor):
    """ The texts of the page are in the language of the administrator """
    assert monitor
    client.login(admin)
    with client.session_transaction(base_url=support.BASE_URL) as session:
        session['user'] = { **session['user'], 'language': 'es' }
    text = text_of(client.get('/admin/monitor'))
    for words in ('Monitor de los backends', 'Mostrar los días anteriores', 'Refrescar ahora',
            'Disponible', 'No hay ejecuciones en curso.'):
        assert words in text

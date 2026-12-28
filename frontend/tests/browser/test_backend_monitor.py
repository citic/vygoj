""" The monitor of the backends of the administrators (/admin/monitor) in a browser: how often it
refreshes itself, what a refresh keeps, and the session that ends in an open page """
import datetime
import re

import pytest
from playwright.sync_api import Page, expect

from conftest import app
from browser.helpers import log_in
from backend_samples import BackendSample
from courses.section_calendar import in_time_zone, today
from db import db
from user_sessions import UserSession
from users import User

URIS = ['http://backend1.invalid:9090', 'http://backend2.invalid:9090']

@pytest.fixture(name='refreshes')
def fixture_refreshes(page: Page, admin, backend, monkeypatch):
    """ An administrator with two fake backends. Return the URLs of the refreshes of the page """
    monkeypatch.setitem(app.config, 'BACKENDS', list(URIS))
    assert backend
    log_in(page, admin)
    urls = []
    page.on('request', lambda sent: urls.append(sent.url) if '/state?' in sent.url else None)
    return urls

def refresh_after(page: Page, seconds: float):
    """ Let the time pass in the page, and wait for the refresh that it starts """
    with page.expect_event('requestfinished', lambda sent: '/state?' in sent.url):
        page.clock.run_for(round(seconds * 1000))

def test_footer_chart_opens_the_monitor(page: Page, refreshes):
    """ The chart of the footer takes the administrators to the monitor, whose button shows at once
    that a backend is down """
    page.locator('.load_link').click()
    page.wait_for_url('**/admin/monitor')
    states = page.locator('#backend_table .availability')
    expect(states).to_have_text([re.compile('Available'), re.compile('Available')])
    expect(page.locator('.day_chart')).to_have_count(2)
    assert not refreshes

def test_refresh_now(page: Page, refreshes, backend):
    """ The button shows at once a backend that went down, also in the footer """
    page.goto('/admin/monitor')
    expect(page.locator('#load_chart[data-down]')).to_have_count(0)
    backend.down = { URIS[1] }
    page.wait_for_timeout(1000)
    page.click('#monitor_form button')
    expect(page.locator('#backend_table [data-status="offline"] .uri')).to_have_text(URIS[1])
    expect(page.locator('#load_chart[data-down]')).to_be_visible()
    assert len(refreshes) == 1 and refreshes[0].endswith('?max_age=1')

def test_refresh_rate(page: Page, refreshes):
    """ The page refreshes every minute, or at the rate of its field, which goes back to a minute
    when the page opens again. An invalid rate becomes the nearest one """
    page.clock.install()
    page.goto('/admin/monitor')
    rate = page.locator('#refresh_rate')
    expect(rate).to_have_value('60')
    page.clock.run_for(58000)
    assert not refreshes
    refresh_after(page, 3)
    rate.fill('5')
    refresh_after(page, 5.1)
    refresh_after(page, 5.1)
    assert [url.split('max_age=')[1] for url in refreshes] == ['60', '5', '5']
    for text, value in (('0.5', '1'), ('0', '1'), ('99999', '3600'), ('7.6', '8')):
        rate.fill(text)
        rate.blur()
        expect(rate).to_have_value(value)
    page.reload()
    expect(rate).to_have_value('60')

def store_days(days: int):
    """ Store the samples of each backend in the last days in the time zone of the sections, today
    included, with 25% of load: at 0:01, and at 13:05 in the days before today """
    with app.app_context(), db.engine.begin() as connection:
        start = in_time_zone(datetime.datetime.combine(today(), datetime.time(0, 1)))
        times = [start - datetime.timedelta(days=index) for index in range(days)]
        times += [time + datetime.timedelta(hours=13, minutes=4) for time in times[1:]]
        rows = [{ **BackendSample.values({ 'status': 'online', 'slots': 8, 'jobs': 2 }),
            'taken': time, 'uri': uri } for time in times for uri in URIS]
        connection.execute(db.insert(BackendSample), rows)

def test_refresh_keeps_the_page(page: Page, refreshes):
    """ A refresh replaces what changes: the previous days of a backend and its table of numbers
    stay open, and the focus stays in its place """
    store_days(4)
    page.goto('/admin/monitor')
    expect(page.locator('.day_chart')).to_have_count(2)
    # A column of 25% of 30 pixels in the second minute of the day
    path = page.locator('#today_1 .load').first
    expect(path).to_have_attribute('d', re.compile(r'^M1,30v-8h1v8z'))
    section = page.locator('.backend_days').nth(1)
    button = section.locator('.past_button')
    button.press('Enter')
    expect(button).to_have_text('Hide the previous days')
    expect(button).to_be_focused()
    past = section.locator('#past_days_2 .day_chart')
    expect(past).to_have_count(3)
    expect(past.first.locator('.load').first).to_have_attribute('d', 'M1,30v-8h1v8zM2,30v-8h1v8z')
    expect(page.locator('.day_chart')).to_have_count(5)
    section.locator('summary').click()
    expect(section.locator('tbody tr:visible')).to_have_count(4)
    before = page.locator('.sample_time').element_handle()
    with page.expect_response('**/state?*'):
        page.locator('#refresh_rate').fill('1')
        button.focus()
    expect(past).to_have_count(3)
    expect(section.locator('tbody tr:visible')).to_have_count(4)
    expect(button).to_be_focused()
    expect(page.locator('.sample_time')).to_be_visible()
    assert refreshes and not before.evaluate('(element) => element.isConnected')
    button.click()
    expect(section.locator('.day_chart:visible')).to_have_count(1)
    expect(section.locator('tbody tr:visible')).to_have_count(1)

def test_days_after_midnight(page: Page, refreshes):
    """ When the day ends in an open page, its open previous days are asked for again, since they
    have one more """
    store_days(3)
    asked = []
    page.on('request', lambda sent: asked.append(sent.url) if '/days?' in sent.url else None)
    page.goto('/admin/monitor')
    button = page.locator('.past_button').first
    for _ in range(3):
        button.click()
    expect(button).to_have_text('Hide the previous days')
    assert len(asked) == 1
    page.evaluate("document.getElementById('today_1').dataset.date = '2001-01-01'")
    button.click()
    page.click('#monitor_form button')
    expect(page.locator('#past_days_1')).to_be_hidden()
    button.click()
    expect(page.locator('#past_days_1')).to_be_visible()
    assert len(refreshes) == 1

@pytest.mark.parametrize('width, columns, rows', [
    (1700, 1440, 1), (1590, 720, 2), (900, 720, 2), (870, 360, 4), (540, 360, 4), (510, 180, 8),
    (360, 180, 8), (320, 180, 8)])
def test_charts_fit_in_the_page(page: Page, refreshes, width: int, columns: int, rows: int):
    """ The chart of a day has a pixel per minute, in as many rows as it needs to fit in the page,
    which never scrolls sideways. The hours go on from a row to the next one """
    store_days(3)
    page.set_viewport_size({ 'width': width, 'height': 800 })
    page.goto('/admin/monitor')
    page.locator('.past_button').first.click()
    charts = page.locator('.backend_days').first.locator('.day_chart')
    expect(charts).to_have_count(3)
    for chart in charts.all():
        boxes = [piece.bounding_box() for piece in chart.locator('svg').all()]
        assert [box['width'] for box in boxes] == [180] * 8
        left, tops = boxes[0]['x'], sorted({ box['y'] for box in boxes })
        assert [(box['x'] - left, tops.index(box['y'])) for box in boxes] == [
            (index * 180 % columns, index * 180 // columns) for index in range(8)]
        assert len(tops) == rows and left + columns <= width
    assert page.evaluate('document.documentElement.scrollWidth') <= width
    # Each row has its hours, or only the first one of the charts whose hours line up
    hours = page.locator('#past_days_1 .hours:visible')
    expect(hours).to_have_count(8 if rows == 1 else 16)
    # The date is beside the first row, or above it on the narrowest screens
    date = page.locator('#today_1 time').bounding_box()
    first = page.locator('#today_1 svg').first.bounding_box()
    assert (date['x'] + date['width'] <= first['x']) == (width > 320)
    assert not refreshes

@pytest.mark.parametrize('width', [1700, 360])
def test_minute_under_the_pointer(page: Page, refreshes, width: int):
    """ Pointing at a chart tells the time and the load of its minute, a pixel wide, beside the
    pointer and inside the window, in any piece of the chart """
    store_days(2)
    page.set_viewport_size({ 'width': width, 'height': 800 })
    page.goto('/admin/monitor')
    page.locator('.past_button').first.click()
    pieces = page.locator('#past_days_1 svg')
    # The sample at 13:05, in the piece from 12:00 to 15:00
    expect(pieces.nth(4).locator('.load')).to_have_attribute('d', 'M65,30v-8h1v8zM66,30v-8h1v8z')
    tip = page.locator('#minute_tip')
    expect(tip).to_be_hidden()
    for index, column, text in ((0, 1, '00:01: 25%'), (4, 65, '13:05: 25%'),
            (4, 67, '13:07: No samples'), (7, 179, '23:59: No samples')):
        pieces.nth(index).hover(position={ 'x': column + 0.5, 'y': 10 })
        expect(tip).to_have_text(re.compile(rf'^\w{{3}}, \w{{3}} \d+, {text}$'))
        box = tip.bounding_box()
        assert box['x'] >= 0 and box['x'] + box['width'] <= width
    page.locator('h3').first.hover()
    expect(tip).to_be_hidden()
    assert not refreshes

@pytest.mark.browser_errors
def test_refresh_that_fails(page: Page, refreshes):
    """ A page that cannot refresh tells it, and goes on trying. One whose session ended stops, with
    the link to log in again """
    page.goto('/admin/monitor')
    page.route('**/state?*', lambda route: route.abort())
    page.locator('#refresh_rate').fill('1')
    error = page.locator('#monitor_error')
    expect(error).to_contain_text('could not be refreshed')
    expect(page.locator('#backend_table')).to_be_visible()
    page.unroute('**/state?*')
    expect(error).to_be_hidden()
    with app.app_context():
        db.session.execute(db.delete(UserSession))
        db.session.commit()
    expect(page.locator('#session_ended')).to_be_visible()
    count = len(refreshes)
    page.wait_for_timeout(1500)
    assert len(refreshes) == count

def test_previous_days_before_the_script(page: Page, refreshes, admin):
    """ The scripts of the page wait for the translations, so the button of the previous days is
    disabled until then, instead of losing the click """
    store_days(2)
    with app.app_context():
        db.session.execute(db.update(User).values(language='es'))
        db.session.commit()
    # The session keeps the language that the user had when logging in
    page.context.clear_cookies()
    log_in(page, admin)
    waiting = []
    translations = re.compile(r'translations/es\.json')

    def hold(route):
        """ Keep the request without an answer """
        waiting.append(route)

    page.route(translations, hold)
    with page.expect_request(translations):
        page.goto('/admin/monitor')
    button = page.locator('.past_button').first
    expect(button).to_be_disabled()
    waiting[0].continue_()
    button.click()
    expect(button).to_have_text('Ocultar los días anteriores')
    expect(page.locator('#past_days_1 .day_chart')).to_have_count(1)
    assert not refreshes

@pytest.mark.browser_errors
def test_previous_days_that_fail(page: Page, refreshes):
    """ The page tells beside the button that the previous days could not be loaded, and the button
    tries again. The refreshes go on without them, and a session that ended shows its notice """
    store_days(2)
    page.goto('/admin/monitor')
    # Not a glob, whose * does not match the slashes of the address of the backend
    days = re.compile(r'/days\?')
    page.route(days, lambda route: route.abort())
    first, second = page.locator('.past_button').all()
    error = page.locator('.backend_days').first.locator('.monitor_error')
    first.click()
    expect(error).to_contain_text('The previous days could not be loaded')
    expect(first).to_have_text('Show the previous days')
    page.click('#monitor_form button')
    expect(page.locator('#monitor_error')).to_be_hidden()
    page.unroute(days)
    first.click()
    expect(page.locator('#past_days_1 .day_chart')).to_have_count(1)
    expect(error).to_be_hidden()
    with app.app_context():
        db.session.execute(db.delete(UserSession))
        db.session.commit()
    second.click()
    expect(page.locator('#session_ended')).to_be_visible()
    expect(second).to_have_text('Show the previous days')
    assert len(refreshes) == 1

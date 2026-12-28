""" The monitor of the backends of the administrators (/admin/monitor) in a browser: how often it
refreshes itself, what a refresh keeps, and the session that ends in an open page """
import re

import pytest
from playwright.sync_api import Page, expect

from conftest import app
from browser.helpers import log_in
from db import db
from user_sessions import UserSession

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
    expect(page.locator('.load_history svg')).to_have_count(2)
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
    assert len(refreshes) == 1 and refreshes[0].endswith('?period=hour&max_age=1')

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

def test_refresh_keeps_the_page(page: Page, refreshes):
    """ A refresh keeps the table of the numbers open, and the focus. The period changes the charts
    at once, and stays in the URL """
    page.goto('/admin/monitor')
    summary = page.locator('#load_numbers summary')
    summary.click()
    before = page.locator('.sample_time').element_handle()
    with page.expect_response('**/state?*'):
        page.locator('#refresh_rate').fill('1')
        summary.focus()
    expect(page.locator('#load_numbers')).to_have_attribute('open', '')
    assert not before.evaluate('(element) => element.isConnected')
    assert page.evaluate('document.activeElement.parentElement.id') == 'load_numbers'
    page.select_option('select[name="period"]', 'week')
    page.wait_for_url('**/admin/monitor?period=week')
    expect(page.locator('.load_history .week_date').first).to_have_text(re.compile(r'^\w{3} \d+$'))
    assert 'period=week' in refreshes[-1]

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

""" The requests of institutions in a browser: a professor asks for one, an administrator rejects it
and accepts it once it is corrected, and the professor manages it """
from playwright.sync_api import Page, expect

import conftest
from browser.helpers import answer_confirmations, log_in

app = conftest.app

def test_request_of_an_institution(page: Page, admin, professor):
    """ The professor corrects the request that was rejected, and heads the institution that the
    administrator accepts, whose settings they change, but its name """
    log_in(page, professor)
    page.goto('/institutions')
    page.click('#requests a.button')
    page.fill('#name', 'Programming')
    page.select_option('#institution_type', 'private')
    page.fill('#message', 'Courses for teachers')
    page.click('#send')
    expect(page.locator('.own_request')).to_contain_text('You requested Programming')
    page.context.clear_cookies()
    log_in(page, admin)
    page.click('[popovertarget="settings_menu"]')
    page.click('#settings_menu a[href="/institutions#requests"]')
    page.click('#requests .request a')
    expect(page.locator('.request_message')).to_have_text('Courses for teachers')
    page.fill('#reason', 'Tell who teaches')
    page.click('.reject_request button.reject')
    expect(page.locator('#requests')).to_have_count(0)
    page.context.clear_cookies()
    log_in(page, professor)
    page.goto('/institutions')
    expect(page.locator('.reject_reason')).to_have_text('Tell who teaches')
    page.click('#requests a.button')
    page.fill('#name', 'Programming with Ann')
    page.click('#send')
    page.context.clear_cookies()
    log_in(page, admin)
    page.goto('/admin/institution-requests/1')
    page.click('.powers button.confirm')
    expect(page.locator('#units tbody tr')).to_have_count(1)
    page.context.clear_cookies()
    log_in(page, professor)
    page.goto('/unit/1#settings')
    expect(page.locator('#name')).to_have_value('Programming with Ann')
    expect(page.locator('#name')).to_have_js_property('readOnly', True)
    expect(page.locator('#institution_type')).to_be_disabled()
    page.fill('#campus', 'Internet')
    page.click('#save')
    expect(page.locator('#units tbody tr')).to_have_count(1)
    page.goto('/unit/1#settings')
    expect(page.locator('#campus')).to_have_value('Internet')
    expect(page.locator('#head')).to_have_value(professor.username)

def test_discard_a_request(page: Page, professor):
    """ A request is discarded after confirming it """
    log_in(page, professor)
    page.goto('/institutions/request')
    page.fill('#name', 'Programming')
    page.select_option('#institution_type', 'private')
    page.click('#send')
    page.wait_for_load_state()
    questions = answer_confirmations(page)
    page.click('.own_request button.danger')
    expect(page.locator('.own_request')).to_contain_text('You requested Programming')
    page.click('.own_request button.danger')
    expect(page.locator('#requests a.button')).to_have_text('Request an institution')
    assert questions == ['Discard the request of Programming?'] * 2

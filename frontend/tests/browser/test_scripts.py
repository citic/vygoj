""" Every page of each kind of user in a browser: its scripts load and run without errors, nothing
is blocked by the CSP, and the texts that the scripts write are translated """
import pytest
from playwright.sync_api import Page, expect

import conftest
import support
from browser.helpers import editor_code, log_in
from db import db
from users import User

def open_page(page: Page, url: str):
    """ Open the page and wait until its scripts are done: the editor of a problem page, or no
    requests for a while in the others """
    page.goto(url)
    if url.startswith('/problem/'):
        editor_code(page)
        expect(page.locator('#run_button')).to_be_visible()
    page.wait_for_load_state('networkidle')

@pytest.mark.parametrize('role', list(support.PAGES))
def test_pages_run_their_scripts(page: Page, site, role):
    """ Every page of each kind of user loads its scripts and runs them without writing errors in
    the console, e.g. an exception or a resource that the CSP blocked (checked after the test) """
    if site[role]:
        log_in(page, site[role])
    for url in support.PAGES[role]:
        open_page(page, url.format(section_id=site['section_id'], student_id=site['student'].id))

def test_scripts_in_spanish(page: Page, site):
    """ The texts that the scripts write are translated to the language of the page """
    with conftest.app.app_context():
        db.session.execute(db.update(User).filter_by(username=site['professor'].username)
            .values(language='es'))
        db.session.commit()
    log_in(page, site['professor'])
    open_page(page, '/problem/CI0112/sum')
    assert page.evaluate('document.documentElement.lang') == 'es'
    expect(page.locator('#run_button .label')).to_have_text('Ejecutar')
    expect(page.locator('#save_button')).to_have_attribute('aria-label',
        'Guardar mi solución sin ejecutarla')

def test_pages_work_at_phone_width(page: Page, site):
    """ The pages fit the width of a phone, without a horizontal scroll bar """
    page.set_viewport_size({ 'width': 375, 'height': 800 })
    log_in(page, site['professor'])
    for url in ('/', '/course/CI0112', '/problem/CI0112/sum', '/user'):
        open_page(page, url)
        width = page.evaluate('document.documentElement.scrollWidth')
        assert width <= 375, f'{url} is {width} pixels wide'

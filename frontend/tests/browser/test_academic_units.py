""" The pages of the academic units in a browser: the administrator adds an institution and its
units, with the head of one of them, and deletes a unit after confirming it; and the form of a
section remembers the unit of the last one """
from playwright.sync_api import Page, expect

import conftest
import support
from browser.helpers import log_in

app = conftest.app

def test_institution_and_its_units(page: Page, admin, make_user):
    """ The administrator adds an institution and two levels of units from the rows of its page,
    names a head with the suggestions of the form, and deletes a unit after confirming it """
    make_user('ana', roles=('professor',), fullname='Ana Mora')
    log_in(page, admin)
    page.click('#admin_links a[href="/admin/institutions"]')
    page.click('.add a')
    page.fill('#name', 'Universidad de Costa Rica')
    page.fill('#acronym', 'UCR')
    page.click('#save')
    rows = page.locator('#units tbody tr')
    expect(rows).to_have_count(1)
    for parent, name in ((0, 'Facultad de Ingeniería'), (1, 'Escuela de Computación')):
        rows.nth(parent).locator('a[href$="/new"]').click()
        page.fill('#name', name)
        page.click('#save')
        expect(rows).to_have_count(parent + 2)
    # Each level is indented more than the one that contains it
    starts = rows.locator('.name').evaluate_all(
        'cells => cells.map((cell) => parseFloat(getComputedStyle(cell).paddingInlineStart))')
    assert starts[0] < starts[1] < starts[2]
    rows.nth(2).locator('a[href*="/admin/units/"]:not([href$="/new"])').click()
    expect(page.locator('#suggested_heads option')).to_have_count(1)
    expect(page.locator('#suggested_heads option')).to_have_attribute('value', 'ana')
    page.fill('#head', 'ana')
    page.click('#save')
    expect(rows.nth(2).locator('.head')).to_have_text('Ana Mora')
    # A unit with units inside it is not deleted, and its button tells why
    expect(rows.nth(1).locator('button.danger')).to_be_disabled()
    expect(rows.nth(1).locator('button.danger')).to_have_attribute('title',
        'It has units inside it')
    page.once('dialog', lambda dialog: dialog.dismiss())
    rows.nth(2).locator('button.danger').click()
    expect(rows).to_have_count(3)
    page.once('dialog', lambda dialog: dialog.accept())
    rows.nth(2).locator('button.danger').click()
    expect(rows).to_have_count(2)

def test_tree_at_phone_width(page: Page, admin, professor, course_repo):
    """ The deepest tree fits the width of a phone, without a horizontal scroll bar, and so does
    the list of its units in the forms """
    assert course_repo
    unit_id = support.add_unit(app, 'Universidad de Costa Rica', acronym='UCR')
    for level in range(1, 8):
        unit_id = support.add_unit(app, f'Unidad académica del nivel {level}', unit_id)
    page.set_viewport_size({ 'width': 375, 'height': 800 })
    log_in(page, admin)
    for url in ('/admin/institutions', '/admin/institutions/1', f'/admin/units/{unit_id}',
            '/course/CI0112/section/new'):
        if url.startswith('/course'):
            page.context.clear_cookies()
            log_in(page, professor)
        page.goto(url)
        # The icons are as wide as their names until their font loads
        page.wait_for_load_state('networkidle')
        width = page.evaluate('document.documentElement.scrollWidth')
        assert width <= 375, f'{url} is {width} pixels wide'

def test_section_form_remembers_the_unit(page: Page, professor, course_repo):
    """ A new section starts with the unit of the last one offered in the browser """
    assert course_repo
    institution_id = support.add_unit(app, 'Universidad de Costa Rica', acronym='UCR')
    unit_id = support.add_unit(app, 'Escuela de Computación', institution_id, acronym='ECCI')
    log_in(page, professor)
    page.goto('/course/CI0112/section/new')
    expect(page.locator('#unit_id')).to_have_value('')
    page.select_option('#unit_id', str(unit_id))
    page.click('#section_form input[type="submit"]')
    page.wait_for_url('**/#taught_courses')
    expect(page.locator('#taught_courses .sections .unit')).to_have_text('ECCI, UCR')
    page.goto('/course/CI0112/section/new')
    expect(page.locator('#unit_id')).to_have_value(str(unit_id))

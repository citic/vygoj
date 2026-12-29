""" The offers of courses of an academic unit in a browser (#249): the forms that float over the
table to add, change, and copy them, the plans that fold their offers, the confirmations that
publish and delete them, and the courses of the chosen one """
import datetime

import pytest
from playwright.sync_api import Locator, Page, expect

import conftest
import support
from browser.helpers import answer_confirmations, check_forms_fit, log_in, wait_for

app = conftest.app

@pytest.fixture(name='unit_id')
def fixture_unit_id(database) -> int: # pylint: disable=unused-argument
    """ A school of an institution, with a study plan with courses """
    return support.add_school(app)

def open_offers(page: Page, user, unit_id: int, query: str = '') -> Locator:
    """ Log the user in, open the offers of the unit, and return the rows of its table """
    log_in(page, user)
    page.goto(f'/unit/{unit_id}{query}#offer')
    expect(page.locator('.offers [data-form="offer_form"]').first).to_be_visible()
    return page.locator('.offer_list tbody tr')

@pytest.mark.browser_errors
def test_add_and_edit_offers(page: Page, admin, unit_id):
    """ The forms add and change offers without loading the page again, with the errors of the
    server in their fields, and the focus goes to the row """
    rows = open_offers(page, admin, unit_id)
    page.evaluate('window.isSamePage = true')
    form = page.locator('.floating_form')
    add = rows.first.locator('[data-form="offer_form"]')
    add.click()
    # The form suggests the next term
    expect(form.locator('[name="year"]')).not_to_have_value('')
    form.locator('[name="year"]').fill('2027')
    form.locator('[name="term"]').select_option('II')
    form.locator('[name="start_date"]').fill('2029-08-09')
    form.locator('[type="submit"]').click()
    # The browser logs the status 400 of the answer with the errors as one
    wait_for(page, "document.querySelector('.floating_form [name=start_date]').validationMessage"
        " === 'Write a date of the year of the offer.'")
    form.locator('[name="start_date"]').fill('2027-08-09')
    form.locator('[type="submit"]').click()
    expect(rows).to_have_count(2)
    expect(form).to_have_count(0)
    expect(rows.nth(1).locator('.name')).to_have_text('2027-II')
    expect(rows.nth(1).locator('.state')).to_have_text('In preparation')
    edit = rows.nth(1).get_by_role('button', name='Edit offer')
    expect(edit).to_be_focused()
    edit.click()
    expect(form.locator('[name="start_date"]')).to_have_value('2027-08-09')
    form.locator('[name="term"]').select_option('I')
    form.locator('[name="start_date"]').fill('2027-03-08')
    form.locator('[type="submit"]').click()
    expect(rows.nth(1).locator('.name')).to_have_text('2027-I')
    assert page.evaluate('window.isSamePage')

def test_add_a_permanent_offer(page: Page, admin, unit_id):
    """ The free courses have a form of their own, which suggests a permanent offer, without year
    nor term. The first section of a course in it gets the number 999 """
    support.add_degree(app, unit_id, code='ECCI99', level='free', title='Free',
        plans=[{ 'code': 'ECCI9901', 'start_year': 2020 }])
    support.add_plan_courses(app, 2, [('PY-1', 'Python', 0, 1)])
    open_offers(page, admin, unit_id)
    form, names = page.locator('.floating_form'), page.locator('.offer_list td.name')
    page.locator('.offer_list [data-form="free_offer_form"]').click()
    for name, value in (('year', ''), ('term', ''), ('duration', 'indefinite')):
        expect(form.locator(f'[name="{name}"]')).to_have_value(value)
    expect(form.locator('[name="year"]')).to_have_attribute('placeholder', 'Permanent')
    form.locator('[type="submit"]').click()
    expect(names).to_have_text(['Permanent'])
    names.locator('a').click()
    expect(page.locator('#offered_courses_title .term')).to_have_text('Permanent')
    page.locator('#offered_courses .actions .open_form').first.click()
    expect(form.locator('[name="number"]')).to_have_value('999')
    form.locator('[type="submit"]').click()
    expect(page.locator('.offered_section .choose')).to_have_text('999')

def test_copy_an_offer(page: Page, admin, unit_id):
    """ The button that duplicates an offer suggests the same term of the next year, and tells what
    it copied. The new offer has its sections """
    support.add_offer(app, 1, start_date=datetime.date(2027, 3, 8), weeks=16)
    support.add_offered_section(app, 1, 'CI-0112', (), 'L 9-12', number=2)
    rows = open_offers(page, admin, unit_id)
    rows.nth(1).get_by_role('button', name='Duplicate offer 2027-I').click()
    form = page.locator('.floating_form')
    for name, value in (('year', '2028'), ('term', 'I'), ('start_date', ''), ('weeks', '16')):
        expect(form.locator(f'[name="{name}"]')).to_have_value(value)
    form.locator('[type="submit"]').click()
    expect(rows).to_have_count(3)
    expect(page.locator('.offer_list [role="status"]')).to_have_text(
        '1 section copied from 2027-I to 2028-I.')
    expect(rows.nth(1).locator('.name')).to_have_text('2028-I')
    expect(rows.nth(1).locator('.open_form').first).to_be_focused()
    rows.nth(1).locator('.name a').click()
    expect(page.locator('.offered_section .schedule')).to_have_text('Mon 9:00-12:00')

def test_publish_and_delete(page: Page, admin, unit_id):
    """ Publishing and deleting an offer ask first, and come back to the tab of the offers """
    support.add_offer(app, 1, is_published=False)
    rows = open_offers(page, admin, unit_id)
    questions = answer_confirmations(page)
    publish = rows.nth(1).locator('.publish_form button')
    publish.click()
    expect(rows.nth(1).locator('.state')).to_have_text('In preparation')
    publish.click()
    expect(rows.nth(1).locator('.state')).to_have_text('Published')
    expect(page.locator('#offer')).to_be_visible()
    expect(page.locator('#offered_courses')).to_be_visible()
    rows.nth(1).locator('.delete_form button').click()
    expect(rows).to_have_count(1)
    expect(page.locator('#offer')).to_be_visible()
    assert len(questions) == 3 and questions[0].startswith('Publish offer 2027-I of plan 01?')
    assert questions[2].startswith('Delete offer 2027-I of plan 01 with its sections')

def test_courses_of_the_chosen_offer(page: Page, admin, unit_id):
    """ The term of an offer opens its courses below the table, whose title follows its row, and a
    plan folds its offers """
    support.add_offer(app, 1)
    rows = open_offers(page, admin, unit_id)
    link = rows.nth(1).locator('.name a')
    link.click()
    expect(page.locator('#offered_courses tbody tr')).to_have_count(2)
    expect(page.locator('#offer')).to_be_visible()
    expect(link).to_have_attribute('aria-current', 'true')
    title = page.locator('#offered_courses_title .term')
    expect(title).to_have_text('2027-I')
    rows.nth(1).get_by_role('button', name='Edit offer').click()
    page.locator('.floating_form [name="term"]').select_option('III')
    page.locator('.floating_form [type="submit"]').click()
    expect(title).to_have_text('2027-III')
    expect(link).to_have_attribute('aria-current', 'true')
    rows.first.locator('th.name button').click()
    expect(rows.nth(1)).to_be_hidden()
    page.reload()
    expect(rows.first).to_be_visible()
    expect(rows.nth(1)).to_be_hidden()

@pytest.mark.parametrize('width', [1280, 360])
def test_forms_fit_in_the_page(page: Page, admin, unit_id, width):
    """ The table and its forms stay inside the window, also in a phone, where the buttons take the
    room of the dates """
    support.add_offer(app, 1, start_date=datetime.date(2027, 3, 8), weeks=16)
    page.set_viewport_size({ 'width': width, 'height': 700 })
    rows = open_offers(page, admin, unit_id)
    expect(rows.nth(1).locator('.lessons')).to_be_visible(visible=width > 640)
    check_forms_fit(page, page.locator('.offer_list .open_form'), 3)

def test_offers_fit_a_phone(page: Page, student, unit_id):
    """ Who does not manage the unit sees the published offers without buttons, also in the width of
    a phone """
    support.add_offer(app, 1, weeks=16)
    log_in(page, student)
    page.set_viewport_size({ 'width': 375, 'height': 800 })
    page.goto(f'/unit/{unit_id}?offer=1#offered_courses')
    expect(page.locator('#offered_courses')).to_be_visible()
    expect(page.locator('.offers :is(.open_form, form)')).to_have_count(0)
    assert page.evaluate('document.documentElement.scrollWidth') <= 375

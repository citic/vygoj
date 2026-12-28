""" The sections that an academic unit assigns to a professor in a browser (#249): the professor
finds one in the home page, chooses one of their courses, and offers it with the form whose fields
of the unit are read only, the unit removes them from it after a confirmation, and the pages fit in
the width of a phone """
import datetime

import pytest
from playwright.sync_api import Page, expect

import conftest
import support
from browser.helpers import answer_confirmations, log_in
from courses.course_section import CourseSection
from db import db

app = conftest.app
SCHEDULE_TEXT = 'Tue 17:00-18:50, Fri 17:00-18:50 · Aula 102 · In person'

@pytest.fixture(name='unit_id')
def fixture_unit_id(professor, course_repo) -> int:
    """ The school of a published offer of the next year with a section of CI-0112 for the professor
    of the sample course """
    assert course_repo
    unit_id = support.add_school(app)
    support.add_offer(app, 1, year=support.NEXT_YEAR, weeks=16,
        start_date=datetime.date(support.NEXT_YEAR, 3, 8))
    support.add_offered_section(app, 1, 'CI-0112', [professor], 'K-V 17-18:50', room='Aula 102')
    return unit_id

@pytest.mark.usefixtures('unit_id')
def test_offer_assigned_section(page: Page, professor):
    """ The form has the dates of the offer, and estimates the end of the section from them. The
    fields that the unit decided cannot be changed, and the ones of the last new section of the
    professor do not replace them """
    log_in(page, professor)
    page.goto('/#taught_courses')
    card = page.locator('#taught_courses .assigned')
    expect(card.locator('td.schedule')).to_have_text(SCHEDULE_TEXT)
    card.get_by_role('link', name='Offer').click()
    page.wait_for_url('**/section/1/offer')
    page.get_by_role('link', name='Offer the course CI0112').click()
    page.wait_for_url('**/section/1/offer/CI0112')
    expect(page.locator('#start_date')).to_have_value(f'{support.NEXT_YEAR}-03-08')
    expect(page.locator('#end_date')).not_to_have_value('')
    for name in ('#year', '#number', '#campus', '#institution_id'):
        expect(page.locator(name)).not_to_be_editable()
    expect(page.locator('.section_units .chosen button:visible')).to_have_count(0)
    page.fill('#weeks', '15')
    page.click('#section_form input[type="submit"]')
    page.wait_for_url('**/#taught_courses')
    expect(card).to_have_count(0)
    expect(page.locator('#taught_courses .sections td.schedule')).to_have_text(SCHEDULE_TEXT)
    with app.app_context():
        section = db.session.scalars(db.select(CourseSection)).one()
        assert (section.weeks, section.number, section.offer_id) == (15, 1, 1)
        assert section.course.name == 'CI0112' and section.end_date is not None
    # The section keeps the fields of the unit in its settings
    page.goto('/section/1#settings')
    expect(page.locator('#weeks')).to_have_value('15')
    expect(page.locator('#year')).not_to_be_editable()

@pytest.mark.browser_errors
def test_remove_who_offered_the_section(page: Page, admin, professor, unit_id):
    """ Removing the professor who offered a section asks first, and the section stays in the offer
    with its course, for another professor """
    log_in(page, professor)
    page.goto('/section/1/offer/CI0112')
    page.click('#section_form input[type="submit"]')
    page.wait_for_url('**/#taught_courses')
    page.context.clear_cookies()
    log_in(page, admin)
    page.goto(f'/unit/{unit_id}?offer=1#offered_courses')
    questions = answer_confirmations(page)
    row = page.locator('.section_list tbody tr').nth(1)
    expect(row.locator('.opened_course')).to_have_text('CI0112')
    row.locator('.open_form').click()
    form = page.locator('.floating_form')
    form.locator('.chosen button').click()
    # The browser logs the status 409 of the answer with the question as an error
    with page.expect_event('dialog'):
        form.locator('[type="submit"]').click()
    expect(row.locator('.opened_course')).to_have_text('CI0112')
    form.locator('[type="submit"]').click()
    expect(form).to_have_count(0)
    expect(row.locator('.section_professors')).to_have_text('To be assigned')
    expect(row.locator('.opened_course')).to_have_text('CI0112')
    assert len(questions) == 2 and 'already offered with the course CI0112' in questions[0]

@pytest.mark.usefixtures('unit_id')
@pytest.mark.parametrize('width', [1280, 375])
def test_pages_fit(page: Page, professor, width):
    """ The list, the courses to choose, and the form fit in the width of the window """
    page.set_viewport_size({ 'width': width, 'height': 800 })
    log_in(page, professor)
    for path in ('/#taught_courses', '/section/1/offer', '/section/1/offer/CI0112'):
        page.goto(path)
        assert page.evaluate('document.documentElement.scrollWidth') <= width, path

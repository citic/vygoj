""" The sections that an academic unit assigns to a professor in a browser (#249, #176): the
professor finds one in the home page, configures it with the form whose fields of the unit are read
only, with their repo or without one, the unit removes them from it after a confirmation, and the
pages fit in the width of a phone """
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
def test_configure_section(page: Page, professor):
    """ The section opens in its settings, with the dates of the offer, and the end estimated from
    them. The settings only tell what the unit decided. The professor chooses their repo, and
    then the section shows the students, as any other """
    log_in(page, professor)
    page.goto('/#taught_courses')
    card = page.locator('#taught_courses')
    expect(card.locator('td.schedule')).to_have_text(SCHEDULE_TEXT)
    card.locator('a[href="/section/1#settings"]').first.click()
    page.wait_for_url('**/section/1#settings')
    expect(page.locator('.unconfigured_note')).to_be_visible()
    expect(page.locator('#start_date')).to_have_value(f'{support.NEXT_YEAR}-03-08')
    expect(page.locator('#end_date')).not_to_have_value('')
    note = page.locator('#settings .offered_note')
    expect(note.locator('.number')).to_have_text('001')
    expect(note.locator('.schedule')).to_have_text(SCHEDULE_TEXT)
    expect(page.locator(':is(#year, #number, #campus, #institution_id)')).to_have_count(0)
    expect(page.locator('#course_id option')).to_have_text(['(No repository)', 'prof/courses'])
    page.fill('#weeks', '15')
    page.select_option('#course_id', label='prof/courses')
    page.click('#section_form input[type="submit"]')
    page.wait_for_url('**/#taught_courses')
    expect(card.locator('.sections td.schedule')).to_have_text(SCHEDULE_TEXT)
    with app.app_context():
        section = db.session.scalars(db.select(CourseSection)).one()
        assert (section.weeks, section.number, section.offer_id) == (15, 1, 1)
        assert section.course.name == 'CI0112' and section.end_date is not None
    # The section tells what the unit decided in its settings
    page.goto('/section/1#settings')
    expect(page.locator('.unconfigured_note')).to_have_count(0)
    expect(page.locator('#weeks')).to_have_value('15')
    expect(note.locator('.schedule')).to_have_text(SCHEDULE_TEXT)
    expect(page.locator('#year')).to_have_count(0)

@pytest.mark.usefixtures('unit_id')
def test_assessments_without_repo(page: Page, professor):
    """ The scheme of a section without a repo shows neither the exercises nor the concepts, and the
    professor adds the assessments that they grade by other means, which sum 100% """
    log_in(page, professor)
    page.goto('/section/1#assessment')
    panel = page.locator('#assessment')
    expect(panel.locator('tr.component:visible')).to_have_count(0)
    for index, (name, weight) in enumerate((('Quizzes', '40'), ('Exams', '60'))):
        panel.locator('.add_component').click()
        row = panel.locator('tr.component:visible').nth(index)
        row.locator('input[name$="-name"]').fill(name)
        row.locator('input[name$="-task_count"]').fill('2')
        row.locator('input[name$="-weight"]').fill(weight)
    expect(panel.locator('.weight_total').first).to_have_text('100')
    panel.locator('[type="submit"][name="apply"]').click()
    expect(page.get_by_text('Assessment of section 001 of')).to_be_visible()
    with app.app_context():
        section = db.session.scalars(db.select(CourseSection)).one()
        assert [(part.name, part.weight) for part in section.assessment_scheme.components] == \
            [(None, 0), (None, 0), ('Quizzes', 40), ('Exams', 60)]
    page.goto('/section/1#others')
    expect(page.locator('#others')).to_be_visible()
    expect(page.locator('#exercises_tab, #concepts_tab')).to_have_count(0)

@pytest.mark.browser_errors
def test_remove_who_configured_the_section(page: Page, admin, professor, unit_id):
    """ Removing the professor who configured a section asks first, and the section stays in the
    offer with its repo, for another professor """
    log_in(page, professor)
    page.goto('/section/1')
    page.select_option('#course_id', label='prof/courses')
    page.click('#section_form input[type="submit"]')
    page.wait_for_url('**/#taught_courses')
    page.context.clear_cookies()
    log_in(page, admin)
    page.goto(f'/unit/{unit_id}?offer=1#offered_courses')
    questions = answer_confirmations(page)
    row = page.locator('.section_list tbody tr').nth(1)
    expect(row.locator('.section_repo')).to_have_text('prof/courses')
    row.locator('.open_form').click()
    form = page.locator('.floating_form')
    form.locator('.chosen button').click()
    # The browser logs the status 409 of the answer with the question as an error
    with page.expect_event('dialog'):
        form.locator('[type="submit"]').click()
    expect(row.locator('.section_professors')).not_to_have_text('To be assigned')
    form.locator('[type="submit"]').click()
    expect(form).to_have_count(0)
    expect(row.locator('.section_professors')).to_have_text('To be assigned')
    expect(row.locator('.section_repo')).to_have_text('prof/courses')
    assert len(questions) == 2 and 'is already configured' in questions[0]

@pytest.mark.usefixtures('unit_id')
@pytest.mark.parametrize('width', [1280, 375])
def test_pages_fit(page: Page, professor, width):
    """ The list and the page of the section fit in the width of the window """
    page.set_viewport_size({ 'width': width, 'height': 800 })
    log_in(page, professor)
    for path in ('/#taught_courses', '/section/1#settings', '/section/1#assessment',
            '/section/1/delete'):
        page.goto(path)
        assert page.evaluate('document.documentElement.scrollWidth') <= width, path

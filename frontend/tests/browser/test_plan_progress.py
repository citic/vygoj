""" The table of the grades of the students of a study plan in its courses, in a browser (#256): its
averages, the courses in progress, the search by student or course, and its orientation, which a
change of a student keeps. The data of the table are in tests/test_plan_progress.py, and the form of
the students in test_plan_students.py """
import datetime

import pytest
from playwright.sync_api import Page, expect

import conftest
import support
from browser.helpers import log_in
from db import db
from degrees.plan_course import PlanCourse
from units.academic_unit import AcademicUnit

app = conftest.app
TODAY = datetime.date.today()
DAY = datetime.timedelta(days=1)

@pytest.fixture(name='unit_url')
def fixture_unit_url(professor, make_user) -> str:
    """ The page of a school that the professor heads, with a study plan with CI-0112 of 4 credits,
    which Ana passed with 90 and Eva failed with 50, CI-0113 of 2 credits, where Ana got 60, and
    CI-0114, which Ana takes now, and has 10. Leo has no account """
    unit_id = support.add_school(app)
    with app.app_context():
        AcademicUnit.find(unit_id).head_id = professor.id
        db.session.execute(db.update(PlanCourse).filter_by(term=2).values(credits=2))
        db.session.commit()
    support.add_plan_courses(app, 1, [('CI-0114', 'Estructuras', 3, 3)])
    ana, eva = make_user('ana@example.com'), make_user('eva@example.com')
    support.add_plan_student(app, 1, 'B1', 'Ana Mora', user=ana)
    support.add_plan_student(app, 1, 'B2', 'Eva Vega', user=eva)
    support.add_plan_student(app, 1, 'B3', 'Leo Paz')
    ended = { 'start_date': datetime.date(2020, 3, 1), 'end_date': datetime.date(2020, 7, 1) }
    current = { 'start_date': TODAY - DAY, 'end_date': TODAY + 60 * DAY }
    offers = { year: support.add_offer(app, 1, year=year) for year in (2020, TODAY.year) }
    for code, dates, grades in (('CI-0112', ended, ((ana, 90), (eva, 50))),
            ('CI-0113', ended, ((ana, 60),)), ('CI-0114', current, ((ana, 10),))):
        year = 2020 if dates is ended else TODAY.year
        section_id = support.add_offered_section(app, offers[year], code, **dates)
        for user, grade in grades:
            support.add_course_grade(app, user, section_id, grade)
    return f'/unit/{unit_id}#students'

def test_grades_and_averages(page: Page, professor, unit_url):
    """ The averages weigh the grades by the credits, and count only the courses that each student
    finished: the missing ones are not a 0, and the one in progress is dimmed and out of them """
    log_in(page, professor)
    page.goto(unit_url)
    table = page.locator('#courses_table')
    rows = table.locator('tbody tr')
    # Terms I to III with a course each, in the rows, since there are more of them than students
    expect(rows.locator('th')).to_have_text(['Term I', 'CI-0112 Programación I', 'Term II',
        'CI-0113 Programación II', 'Term III', 'CI-0114 Estructuras'])
    expect(rows.nth(1).locator('td')).to_have_text(['90', '50', '', '70.00'])
    expect(rows.nth(5).locator('td')).to_have_text(['10', '', '', ''])
    # (90 * 4 + 60 * 2) / 6
    expect(table.locator('tfoot td')).to_have_text(['80.00', '50.00', '', '65.00'])
    current = table.locator('td[data-current]')
    expect(current).to_have_count(1)
    expect(current).to_have_attribute('title', f'Section {TODAY.year}a00001, in progress')
    expect(rows.nth(1).locator('td').first).to_have_attribute('title', 'Section 2020a00001')
    leo = table.locator('thead .student', has_text='Leo')
    expect(leo).to_have_attribute('title', 'Leo Paz (B3)\nb3@example.com\nHas not logged in yet')

def test_filter_and_orientation(page: Page, professor, unit_url):
    """ The search finds students, also by their emails, and courses. A change of a student keeps
    the search and the orientation of the table """
    log_in(page, professor)
    page.goto(unit_url)
    table = page.locator('#courses_table')
    table.locator('.transpose').click()
    names = table.locator('tbody tr:visible .label')
    expect(names).to_have_text(['Ana Mora', 'Eva Vega', 'Leo Paz'])
    search = page.locator('#plan_students_search')
    search.fill('student:b3@example')
    expect(names).to_have_text(['Leo Paz'])
    search.fill('course:0113')
    expect(names).to_have_text(['Ana Mora', 'Eva Vega', 'Leo Paz'])
    expect(table.locator('thead th:visible .label')).to_have_text(['Term II', 'CI-0113'])
    search.fill('eva course:0112')
    names.click()
    form = page.locator('.floating_form')
    form.locator('[name="fullname"]').fill('Eva Vega Castro')
    form.locator('[type="submit"]').click()
    expect(names).to_have_text(['Eva Vega Castro'])
    expect(names).to_be_focused()
    expect(search).to_have_value('eva course:0112')
    expect(table.locator('tbody tr:visible td:visible').nth(1)).to_have_text('50')

""" The confirmation of the dates of a section in a browser (#238): Settings asks before it moves
the dates of the contents of students with progress, Cancel comes back to Settings without saving,
and Save anyway stores every field of the form """
import datetime

from playwright.sync_api import Page, expect

import conftest
import support
from browser.helpers import log_in
from test_courses import store_grade
from test_material_dates import DATES, commit_dates
from courses.course_section import CourseSection
from db import db

app = conftest.app

def test_confirm_the_dates_of_a_section(page: Page, professor, student, course_repo):
    """ The professor changes the start date and the password of a section, sees the dates that
    change, cancels it, and then saves them """
    commit_dates(course_repo, DATES)
    section_id = support.add_section(app, self_enroll=True,
        start_date=datetime.date(2090, 3, 13))
    support.enroll(app, student, section_id)
    store_grade(student, 'sum', 50)
    log_in(page, professor)
    page.goto(f'/section/{section_id}#settings')
    def save_start_date():
        page.fill('#start_date', '2090-03-20')
        page.fill('#password', 'loops')
        page.click('#section_form input[type="submit"]')
        expect(page.locator('.section_dates .date_changes tbody tr')).to_have_count(2)
    save_start_date()
    page.click('.section_dates .cancel')
    expect(page.locator('#start_date')).to_be_visible()
    expect(page.locator('#start_date')).to_have_value('2090-03-13')
    save_start_date()
    page.click('.section_dates button.confirm')
    page.wait_for_url('**/#taught_courses')
    expect(page.get_by_text('Section 001 of CI0112 saved.')).to_be_visible()
    with app.app_context():
        section = db.session.get(CourseSection, section_id)
        assert section.start_date == datetime.date(2090, 3, 20)
        assert section.password == 'loops'

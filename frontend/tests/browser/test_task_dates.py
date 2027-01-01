""" The dates of the assessment tasks of a section in a browser (#262): the form of the professor in
the Others tab of its page, and the dates that the student reads, in the time zone of their
computer """
import re

import pytest
from playwright.sync_api import Page, expect

import conftest
import support
from browser.helpers import log_in
from courses.assessment_scheme import AssessmentComponent
from courses.course_section import CourseSection
from courses.task_dates import TaskDates
from db import db

app = conftest.app

@pytest.fixture(name='quizzes')
def fixture_quizzes(professor, student, course_repo) -> int:
    """ The id of the component of a section with two quizzes, whose student is ann """
    assert professor and course_repo
    section_id = support.add_section(app)
    support.enroll(app, student, section_id)
    with app.app_context():
        component = AssessmentComponent(position=2, kind='tasks', name='Quizzes', task_count=2,
            weight=0)
        scheme = db.session.get(CourseSection, section_id).assessment_scheme
        scheme.components.append(component)
        db.session.commit()
        return component.id

def test_write_the_dates(page: Page, professor, quizzes):
    """ The professor writes when a task starts and ends, and the page comes back to the form with
    them. One that ends before it starts tells it in its row """
    log_in(page, professor)
    page.goto('/section/1#others')
    form = page.locator('#task_dates_form')
    row = form.locator('.task').first
    start, deadline = (row.locator(f'[name="{field}-{quizzes}.1"]') for field in
        ('start', 'deadline'))
    start.fill('2026-08-20T10:00')
    deadline.fill('2026-08-20T09:00')
    form.locator('button').click()
    expect(row.locator('.field_error')).to_have_text('The task must end after it starts.')
    expect(deadline).to_have_value('2026-08-20T09:00')
    deadline.fill('2026-08-20T10:50')
    form.locator('button').click()
    expect(page).to_have_url(re.compile('/section/1#task_dates$'))
    expect(deadline).to_have_value('2026-08-20T10:50')
    expect(page.locator('#others_tab')).to_have_attribute('aria-selected', 'true')
    with app.app_context():
        assert list(TaskDates.of_section(1)) == [(quizzes, 1)]

@pytest.mark.browser_context_args(timezone_id='Asia/Tokyo')
def test_read_the_dates(page: Page, student, quizzes):
    """ The student reads the dates beside the scores, in the time zone of the browser """
    with app.app_context():
        db.session.add(TaskDates(section_id=1, component_id=quizzes, task_number=1,
            deadline=db.func.to_timestamp(1787241000)))
        db.session.commit()
    log_in(page, student)
    page.goto('/course/CI0112#others')
    cells = page.locator('#others .task .deadline')
    # 15:50 UTC of August 20, 2026
    expect(cells.first).to_contain_text('12:50')
    expect(cells.last).to_have_text('')

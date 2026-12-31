""" Closing a section in a browser (#97): the professor archives a section with work from the trash
can of their courses, an administrator deletes an empty one from the sections of its unit, and a
student withdraws from a course after a question """
import pytest
from playwright.sync_api import Page, expect

import conftest
import support
from browser.helpers import log_in, right_edge
from browser.test_resumes import answer_dialogs
from test_user_activity import add_activity
from courses.course_section import CourseSection, Enrollment

app = conftest.app
MESSAGES = '.flash_messages:not([hidden])'

def open_removal(page: Page, number: str, path: str = '/#taught_courses'):
    """ Open the page that deletes or archives the section of the number from the courses of the
    professor, or from the page of the given path """
    page.goto(path)
    page.get_by_role('link', name=f'Delete or archive section {number}').click()
    expect(page.locator('main.section_delete')).to_be_visible()

@pytest.mark.parametrize('width', [1280, 390])
def test_delete_and_archive(page: Page, professor, admin, student, course_repo, width): # pylint: disable=too-many-arguments,too-many-positional-arguments
    """ Cancel changes nothing. The professor only archives, and who manages the unit deletes the
    empty section, but not the one with work, in a page that fits in the window """
    assert course_repo
    page.set_viewport_size({ 'width': width, 'height': 800 })
    support.add_section(app, **support.TERM_SECTION)
    worked_id = support.add_section(app, **{ **support.TERM_SECTION, 'number': 2 })
    support.enroll(app, student, worked_id)
    add_activity(student, 1, '2026a00002', runs=1)
    log_in(page, professor)
    open_removal(page, '001')
    expect(page.get_by_role('button', name='Archive')).to_be_enabled()
    expect(page.get_by_role('button', name='Delete')).to_have_count(0)
    page.get_by_role('link', name='Cancel').click()
    page.wait_for_url('**/#taught_courses')
    assert support.count(app, CourseSection) == 2
    open_removal(page, '002')
    expect(page.locator('.student_work .student .name')).to_contain_text(student.fullname)
    assert right_edge(page.locator('.student_work')) <= width
    page.get_by_role('button', name='Archive').click()
    expect(page.locator(MESSAGES)).to_contain_text('archived: its students can only read it')
    open_removal(page, '002')
    expect(page.get_by_role('button', name='Archive')).to_be_disabled()
    with app.app_context():
        sections_path = f'/admin/units/{CourseSection.find(worked_id).institution_id}/sections'
    page.context.clear_cookies()
    log_in(page, admin)
    open_removal(page, '002', sections_path)
    expect(page.get_by_role('button', name='Delete')).to_be_disabled()
    open_removal(page, '001', sections_path)
    page.get_by_role('button', name='Delete').click()
    expect(page.locator(MESSAGES)).to_contain_text('Section 001 of CI0112 deleted')
    assert support.count(app, CourseSection) == 1

def test_student_withdraws(page: Page, student, course_repo):
    """ The student withdraws from their course only after they accept the question """
    assert course_repo
    section_id = support.add_section(app, **support.TERM_SECTION)
    with app.app_context():
        section = CourseSection.find(section_id)
        assert Enrollment.add(section, student.id, self_enrolled=True)
    answers, texts = answer_dialogs(page)
    log_in(page, student)
    page.goto('/#enrolled_courses')
    button = page.get_by_role('button', name='Withdraw from section 001 of CI0112')
    button.click()
    assert len(texts) == 1 and 'Your solutions stay in your student repository' in texts[0]
    expect(button).to_be_visible()
    answers.append(True)
    button.click()
    expect(page.locator(MESSAGES)).to_contain_text('You withdrew from CI0112, section 001.')
    expect(button).to_have_count(0)

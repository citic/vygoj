""" The questions before the actions that delete or change something (static/js/confirm.js), in
pages whose other scripts are still loading: a button pressed then asks too, and acts only if the
user accepts """
import re

import pytest
from playwright.sync_api import Page, expect

import conftest
import support
from browser.helpers import answer_confirmations, log_in
from browser.test_resumes import SAVE, open_tab
from courses.course_section import CourseSection, Enrollment
from resumes.resume import Resume
from users import User

app = conftest.app
MESSAGES = '.flash_messages:not([hidden])'
# The scripts of the pages, but the ones of their head, which run before the page has any button
MODULES = re.compile(r'/js/(?!(storage-owner|confirm)\.js)')

@pytest.fixture(name='hold_scripts')
def fixture_hold_scripts(page: Page):
    """ Return a function that leaves the scripts of the next pages loading until the test ends, as
    in a slow network """
    def hold(pattern=MODULES):
        # A request without an answer goes on until the page closes
        page.route(pattern, lambda route: None)
    yield hold
    page.unroute_all(behavior='ignoreErrors')

def open_loading(page: Page, url: str):
    """ Open a page whose scripts do not finish loading """
    page.goto(url, wait_until='domcontentloaded')

def test_disable_the_link_of_a_resume(page: Page, student, hold_scripts):
    """ The button that disables the public link of a résumé asks first. The server shows its tab
    without scripts when the form has errors """
    def public_guid() -> str | None:
        with app.app_context():
            return Resume.of_user(student.id).public_guid
    log_in(page, student)
    open_tab(page)
    page.click('.link_actions [value=change]')
    expect(page.locator('#resume_link')).to_have_count(1)
    guid = public_guid()
    page.fill('#phones-0', 'call me')
    hold_scripts()
    questions = answer_confirmations(page)
    page.click(SAVE)
    expect(page.locator('.phones .field_error')).to_be_visible()
    page.click('.link_actions [value=disable]')
    assert len(questions) == 1 and 'Disable the link?' in questions[0]
    assert guid and public_guid() == guid
    page.click('.link_actions [value=disable]')
    expect(page.locator(MESSAGES)).to_contain_text('link')
    assert len(questions) == 2 and public_guid() is None

def test_delete_a_user(page: Page, admin, make_user, hold_scripts):
    """ The button that deletes a user, whose question is the one of its form """
    bob = make_user('bob')
    log_in(page, admin)
    hold_scripts()
    questions = answer_confirmations(page)
    open_loading(page, '/admin/users')
    button = page.locator(f'form[action*="/admin/users/{bob.id}/delete"] button')
    button.click()
    assert len(questions) == 1 and 'Delete the user bob' in questions[0]
    assert support.count(app, User) == 2
    button.click()
    expect(button).to_have_count(0)
    assert len(questions) == 2 and support.count(app, User) == 1

def test_change_the_status_of_a_user(page: Page, admin, make_user, hold_scripts):
    """ The form of a user asks the question of the chosen status, only if it is another one """
    def status() -> str:
        with app.app_context():
            return User.find(bob.id).status
    bob = make_user('bob')
    log_in(page, admin)
    hold_scripts()
    questions = answer_confirmations(page)
    open_loading(page, f'/admin/users/{bob.id}')
    page.check('[name=status][value=suspended]')
    page.click('main .actions [type=submit]')
    assert len(questions) == 1 and 'Suspend the user bob' in questions[0]
    assert status() == 'active'
    page.click('main .actions [type=submit]')
    page.wait_for_url('**/admin/users', wait_until='commit')
    assert len(questions) == 2 and status() == 'suspended'
    open_loading(page, f'/admin/users/{bob.id}')
    page.click('main .actions [type=submit]')
    page.wait_for_url('**/admin/users', wait_until='commit')
    assert len(questions) == 2 and status() == 'suspended'

def test_withdraw_a_student(page: Page, professor, student, course_repo, hold_scripts):
    """ The professor withdraws a student from a section whose tabs work before its form """
    def enrolled() -> bool:
        with app.app_context():
            return Enrollment.exists(CourseSection.find(section_id), student.id)
    assert course_repo
    section_id = support.add_section(app)
    support.enroll(app, student, section_id)
    log_in(page, professor)
    hold_scripts('**/js/section/section.js')
    questions = answer_confirmations(page)
    open_loading(page, f'/section/{section_id}#students')
    button = page.locator('#students_table .actions button')
    button.click()
    assert len(questions) == 1 and 'Withdraw' in questions[0]
    assert enrolled()
    button.click()
    expect(page.locator(MESSAGES)).to_contain_text('is not a student of the section anymore')
    assert len(questions) == 2 and not enrolled()

""" The extensions of the deadlines that the professor of a section gives to a student in the
Exercises tab of their page (static/js/course/deadline-editor.js, #234) in a browser: the pin of
the extended ones, the dates before the ones of the section, the shift of the next deadlines, the
one of the opening of an exam, and the icon of the student in the page of the section """
import re

import pytest
from playwright.sync_api import Page, expect

import conftest
import support
from browser.helpers import log_in, wait_for
from browser.test_section_deadlines import EXAM, add_weeks, button, edit, shown_date, start_date
from test_student_deadlines import stored

app = conftest.app

# The browser is in the time zone of the calendars of the tests, whatever the one of the computer
pytestmark = pytest.mark.browser_context_args(timezone_id='America/Costa_Rica')

@pytest.fixture(autouse=True)
def fixture_calendar_settings(monkeypatch):
    """ The settings of the calendars in Costa Rica """
    monkeypatch.setitem(app.config, 'TIME_ZONE', 'America/Costa_Rica')
    monkeypatch.setitem(app.config, 'FIRST_WEEKDAY', 'sunday')

@pytest.fixture(name='section_id')
def fixture_section(page: Page, professor, student, make_user, course_repo) -> int:
    """ The id of a section whose units close in three weeks (add_weeks()), with two students, and
    its professor logged in """
    section_id = add_weeks(course_repo)
    for user in (student, make_user('zoe')):
        support.enroll(app, user, section_id)
    log_in(page, professor)
    return section_id

def open_student(page: Page, section_id: int, student):
    """ Open the Exercises tab of the page of the student, once its script is ready """
    page.goto(f'/section/{section_id}/student/{student.id}#exercises')
    wait_for(page, '!document.querySelector("#contents_search").hidden')

def test_extension_of_a_deadline(page: Page, section_id, student):
    """ The extended deadline has a pin at its right, also after a reload, and the button with the
    deadline of the section takes it back """
    open_student(page, section_id, student)
    pins = page.locator('td.deadline .manual')
    expect(pins).to_have_count(0)
    edit(page, 'echo', '2090-04-20')
    expect(page.locator('.deadline_editor .automatic')).to_be_hidden()
    page.keyboard.press('Enter')
    expect(shown_date(page, 'echo')).to_have_text('Thu Apr-20 23:59')
    # The unit follows its only problem, without a pin
    expect(shown_date(page, 'loops')).to_have_text('Thu Apr-20 23:59')
    expect(pins).to_have_count(1)
    expect(button(page, 'echo').locator('.manual')).to_have_attribute('title',
        'Extended for this student')
    date, pin = shown_date(page, 'echo').bounding_box(), pins.bounding_box()
    assert pin['x'] >= date['x'] + date['width'] and abs(pin['y'] - date['y']) < date['height']
    assert stored() == { (student.id, 'echo'): '2090-04-21T05:59' }
    open_student(page, section_id, student)
    expect(pins).to_have_count(1)
    edit(page, 'echo')
    restore = page.locator('.deadline_editor .automatic')
    expect(restore).to_have_text('restart_alt Sat Apr-15 23:59')
    expect(restore).to_have_attribute('title', 'Restore the deadline of the section')
    restore.click()
    expect(shown_date(page, 'echo')).to_have_text('Sat Apr-15 23:59')
    expect(pins).to_have_count(0)
    assert stored() == {}

@pytest.mark.browser_errors
def test_dates_before_the_section(page: Page, section_id, student):
    """ The field takes no day before the deadline of the section, and the server refuses an
    earlier time of the same day """
    open_student(page, section_id, student)
    sent = []
    page.on('request', lambda request: request.method == 'POST' and sent.append(request.url))
    edit(page, 'echo', '2090-04-14')
    page.keyboard.press('Enter')
    date = page.locator('.deadline_editor [name="date"]')
    expect(date).to_have_attribute('min', '2090-04-15')
    assert date.evaluate('(field) => field.validity.rangeUnderflow') and not sent
    page.fill('.deadline_editor [name="date"]', '2090-04-15')
    page.fill('.deadline_editor [name="time"]', '10:00')
    page.keyboard.press('Enter')
    wait_for(page, 'document.querySelector(".deadline_editor [name=date]").validationMessage'
        '.includes("before the one of the section")')
    assert len(sent) == 1 and stored() == {}

def test_shift_for_a_student(page: Page, section_id, student):
    """ The box shifts the next deadlines of the student. A shift to earlier dates counts only the
    extended ones, since none goes before the section """
    open_student(page, section_id, student)
    save = page.locator('.deadline_editor [type="submit"]')
    edit(page, 'sum', '2090-04-10')
    page.keyboard.press('Enter')
    expect(shown_date(page, 'sum')).to_have_text('Mon Apr-10 23:59')
    edit(page, 'sum', '2090-04-08')
    page.check('.deadline_editor [name="shift"]')
    expect(save).to_have_text('Shift 1 deadline −2d')
    page.fill('.deadline_editor [name="date"]', '2090-04-12')
    expect(save).to_have_text('Shift 3 deadlines +2d')
    save.click()
    for name, date in (('sum', 'Wed Apr-12'), ('echo', 'Mon Apr-17'), ('picture', 'Mon Apr-24')):
        expect(shown_date(page, name)).to_have_text(f'{date} 23:59')
    edit(page, 'sum')
    page.check('.deadline_editor [name="shift"]')
    page.click('.deadline_editor .automatic')
    expect(save).to_have_text('Shift 3 deadlines −4d')
    save.click()
    # The others had only 2 days more
    for name, date in (('sum', 'Sat Apr-08'), ('echo', 'Sat Apr-15'), ('picture', 'Sat Apr-22')):
        expect(shown_date(page, name)).to_have_text(f'{date} 23:59')
    expect(page.locator('td.deadline .manual')).to_have_count(0)
    assert stored() == {}

def test_exam_of_a_student(page: Page, student, professor, course_repo):
    """ An exam extended for a student has a warning, which the student does not see, until its
    opening moves too """
    section_id = add_weeks(course_repo, **EXAM)
    support.enroll(app, student, section_id)
    log_in(page, professor)
    open_student(page, section_id, student)
    warning = page.locator('td.deadline .keeps_start')
    edit(page, 'echo', '2090-04-19')
    page.keyboard.press('Enter')
    expect(warning).to_be_visible()
    edit(page, 'echo')
    page.check('.deadline_editor [name="shift_start"]')
    page.click('.deadline_editor [name="date"]')
    page.keyboard.press('Enter')
    expect(warning).to_have_count(0)
    expect(start_date(page, 'echo')).to_have_text(re.compile('Wed Apr-19'))
    expect(shown_date(page, 'echo')).to_have_text('Wed Apr-19 23:59')
    page.goto(f'/course/CI0112?section={section_id}')
    expect(shown_date(page, 'echo')).to_have_text('Wed Apr-12 23:59')

def test_icon_of_the_student_in_the_section(page: Page, section_id, student):
    """ The names of the students with extensions have an icon in the table of the exercises, in
    its columns and in its rows, and not in the one of the concepts """
    open_student(page, section_id, student)
    edit(page, 'echo', '2090-04-20')
    page.keyboard.press('Enter')
    expect(page.locator('td.deadline .manual')).to_have_count(1)
    page.goto(f'/section/{section_id}')
    icons = page.locator('.progress_table .extended')
    for _ in range(2):
        expect(icons).to_have_count(1)
        header = page.locator('#exercises_table th', has=page.locator('.extended'))
        expect(header.locator('a')).to_have_attribute('href',
            f'/section/{section_id}/student/{student.id}#exercises')
        expect(header).to_have_attribute('title', 'Ann (ann)\nWith extended deadlines')
        page.locator('#exercises_table .transpose').click()

def test_student_sees_no_mark(page: Page, section_id, student):
    """ The student sees the extended deadline as any other, without a pin nor fields """
    open_student(page, section_id, student)
    edit(page, 'echo', '2090-04-20')
    page.keyboard.press('Enter')
    expect(page.locator('td.deadline .manual')).to_have_count(1)
    page.context.clear_cookies()
    log_in(page, student)
    page.goto('/course/CI0112')
    row = page.locator('.contents tr', has=page.locator('[data-material="echo"]'))
    expect(row.locator('td.deadline time')).to_have_text('Thu Apr-20 23:59')
    expect(page.locator('td.deadline :is(.manual, button)')).to_have_count(0)

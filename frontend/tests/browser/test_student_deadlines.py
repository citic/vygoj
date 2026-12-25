""" The extensions of the deadlines that the professor of a section gives to a student in the
Exercises tab of their page (static/js/course/deadline-editor.js, #234) in a browser: the pin of
the extended ones, the dates before the ones of the section, the shift of the next deadlines, the
opening of an exam, later or earlier than the section, and the icons of the exercises in the page of
the section """
import datetime
import re

import pytest
from playwright.sync_api import Page, expect

import conftest
import support
from browser.helpers import log_in, wait_for
from browser.test_section_deadlines import (EXAM, add_weeks, button, edit, edit_start, opening,
    shown_date, start_date)
from test_courses import store_grade
from test_material_dates import DATES, PAST, commit_dates
from test_student_deadlines import stored
from courses.student_deadline import StudentDeadline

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
        'Changed for this student')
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
    edit_start(page, 'echo', '2090-04-19')
    page.keyboard.press('Enter')
    expect(warning).to_have_count(0)
    expect(start_date(page, 'echo')).to_have_text(re.compile('Wed Apr-19'))
    expect(shown_date(page, 'echo')).to_have_text('Wed Apr-19 23:59')
    page.goto(f'/course/CI0112?section={section_id}')
    expect(shown_date(page, 'echo')).to_have_text('Wed Apr-12 23:59')

def test_earlier_opening_for_a_student(page: Page, student, professor, course_repo):
    """ The professor opens a unit now for a student who leaves, who sees it open, with orange icons
    in its exercises in the page of the section, and takes it back with the button of the date of
    the section """
    commit_dates(course_repo, DATES)
    section_id = support.add_section(app, start_date=datetime.date(2090, 3, 13))
    support.enroll(app, student, section_id)
    log_in(page, professor)
    open_student(page, section_id, student)
    edit_start(page, 'intro', '2026-01-15', '08:00')
    page.keyboard.press('Enter')
    # It opened already, and the professor still sees it, to take it back
    cell = page.locator('td.deadline', has=button(page, 'intro'))
    expect(cell).to_have_attribute('data-state', 'open')
    expect(cell.locator('.start .label')).to_have_text('Opened:')
    expect(cell.locator('.start .time_left')).to_have_text(re.compile(r'^Opened .* ago$'))
    expect(cell.locator('.manual')).to_have_count(1)
    expect(shown_date(page, 'intro')).to_have_text('Sat Apr-08 23:59')
    page.goto(f'/section/{section_id}')
    icons = page.locator('#exercises_table .extended[data-state="early"]')
    expect(icons).to_have_count(2)
    cells = page.locator('#exercises_table td', has=page.locator('.extended'))
    expect(cells.first).to_have_attribute('title',
        re.compile(r'^Moved up to Thu, Jan 15, 8:00\sAM$'))
    colors = icons.first.evaluate("""(icon) => ['early', 'current', 'expired'].map((state) => {
        icon.dataset.state = state;
        return getComputedStyle(icon).color;
    })""")
    assert len(set(colors)) == 3
    open_student(page, section_id, student)
    edit(page, 'intro')
    restore = opening(page, '.automatic_start')
    expect(restore).to_have_text('restart_alt Sun Mar-26 00:00')
    expect(restore).to_have_attribute('title', 'Restore the opening date of the section')
    # The shift of the others leaves an earlier opening
    page.fill('.deadline_editor [name="date"]', '2090-04-15')
    page.check('.deadline_editor [name="shift"]')
    expect(opening(page, '[name="start_date"]')).to_have_value('2026-01-15')
    page.keyboard.press('Escape')
    edit(page, 'intro')
    restore.click()
    expect(start_date(page, 'intro')).to_have_text(re.compile('Sun Mar-26'))
    expect(cell).to_have_attribute('data-state', 'waiting')
    expect(page.locator('td.deadline .manual')).to_have_count(0)
    assert stored() == {}

def test_icon_of_the_exercise_in_the_section(page: Page, section_id, student):
    """ The extension of a unit has an icon in the cells of its exercises for the student, also
    without a grade, in the rows and in the columns, and not in the unit nor in the names """
    open_student(page, section_id, student)
    edit(page, 'intro', '2090-04-13')
    page.keyboard.press('Enter')
    expect(page.locator('td.deadline .manual')).to_have_count(1)
    page.goto(f'/section/{section_id}')
    icons = page.locator('.progress_table .extended')
    table = page.locator('#exercises_table')
    for rows in ('contents', 'students'):
        expect(table).to_have_attribute('data-rows', rows)
        expect(icons).to_have_count(1)
        expect(table.locator('th .extended')).to_have_count(0)
        cell = table.locator('td', has=page.locator('.extended'))
        expect(cell).to_have_attribute('title',
            re.compile(r'^Extended until Thu, Apr 13, 11:59\sPM$'))
        table.locator('.transpose').click()

def store_extensions(section_id: int, student, **deadlines):
    """ Store the deadlines of the student in the section, as {name: moment} in UTC """
    with app.app_context():
        StudentDeadline.store(section_id, student.id, {
            name: { 'start': None, 'early': False,
                'deadline': datetime.datetime.fromisoformat(f'{moment}+00:00') }
            for name, moment in deadlines.items() })

def test_expired_extension(page: Page, professor, student, course_repo):
    """ The icon is before the grade, which stays in the center of its cell and links to its review,
    and has another color when the extension expired """
    commit_dates(course_repo, DATES)
    section_id = support.add_section(app, **PAST)
    support.enroll(app, student, section_id)
    store_extensions(section_id, student, sum='2020-04-10T16:00', picture='2090-04-10T16:00')
    store_grade(student, 'sum', 100)
    log_in(page, professor)
    page.goto(f'/section/{section_id}')
    expired = page.locator('#exercises_table .extended[data-state="expired"]')
    current = page.locator('#exercises_table .extended[data-state="current"]')
    expect(expired).to_have_attribute('aria-label',
        re.compile(r'^Extension expired on Fri, Apr 10, 10:00\sAM$'))
    expect(current).to_have_count(1)
    colors = [icon.evaluate('(icon) => getComputedStyle(icon).color')
        for icon in (expired, current)]
    assert colors[0] != colors[1]
    link = page.locator('#exercises_table td a', has=page.locator('.extended'))
    expect(link).to_have_attribute('href',
        f'/section/{section_id}/student/{student.id}/problem/sum')
    # The text of the grade, without the icon, as wide as the one of a cell without it
    cell, icon, grade = link.evaluate('''(link) => {
        const range = document.createRange();
        range.selectNode(link.lastChild);
        return [link.closest('td'), link.firstChild, range].map((item) => {
            const { left, right } = item.getBoundingClientRect();
            return { left, right };
        });
    }''')
    assert cell['left'] <= icon['left'] and icon['right'] <= grade['left'] + 0.5
    assert abs(cell['left'] + cell['right'] - grade['left'] - grade['right']) < 3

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

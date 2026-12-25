""" The deadlines that the professor of a section sets by hand in the contents of the course
(static/js/course/deadline-editor.js, #214) in a browser: their fields over the cell, which save
themselves, the errors of the saves, their dates in the time zone of the browser, the shift of the
next deadlines (#235), and the date when a material opens """
import datetime
import json
import re

import pytest
from playwright.sync_api import Page, expect

import conftest
import support
from browser.helpers import log_in, wait_for
from test_material_dates import DATES, PAST, catalog, commit_dates
from test_section_deadlines import stored
from courses.section_deadline import SectionDeadline

app = conftest.app

# The browser is in the time zone of the calendars of the tests, whatever the one of the computer
pytestmark = pytest.mark.browser_context_args(timezone_id='America/Costa_Rica')

@pytest.fixture(autouse=True)
def fixture_calendar_settings(monkeypatch):
    """ The settings of the calendars in Costa Rica """
    monkeypatch.setitem(app.config, 'TIME_ZONE', 'America/Costa_Rica')
    monkeypatch.setitem(app.config, 'FIRST_WEEKDAY', 'sunday')

@pytest.fixture(name='contents')
def fixture_contents(page: Page, professor, course_repo) -> int:
    """ The contents of a course with dates in a section, open for its professor. Return the id of
    the section """
    commit_dates(course_repo, DATES)
    section_id = support.add_section(app, **PAST)
    log_in(page, professor)
    open_contents(page, section_id)
    return section_id

def open_contents(page: Page, section_id: int):
    """ Open the contents of the course in the section, once their scripts are ready """
    page.goto(f'/course/CI0112?section={section_id}')
    wait_for(page, '!document.querySelector("#contents_search").hidden')

def button(page: Page, material: str):
    """ Return the button of the deadline of the material """
    return page.locator(f'.edit_deadline[data-material="{material}"]')

def shown_date(page: Page, material: str):
    """ Return the date of the button of the deadline of the material, without its time left """
    return button(page, material).locator('time')

def edit(page: Page, material: str, date: str = None, time: str = None):
    """ Open the fields of the deadline of the material, and type the given ones """
    button(page, material).click()
    expect(page.locator('.deadline_editor [name="date"]')).to_be_focused()
    for name, value in (('date', date), ('time', time)):
        if value is not None:
            page.fill(f'.deadline_editor [name="{name}"]', value)

def test_deadline_of_a_unit(page: Page, contents):
    """ The deadline of a unit saves itself with Enter, changes the ones of its materials that
    take it, and gets its mark, without collapsing the unit. It stays after a reload """
    edit(page, 'intro', '2090-04-05')
    page.keyboard.press('Enter')
    for name in ('intro', 'sum', 'cursors'):
        expect(shown_date(page, name)).to_have_text('Wed Apr-05 23:59')
    expect(shown_date(page, 'echo')).to_have_text('Wed Apr-01 23:59')
    expect(page.locator('td.deadline .manual')).to_have_count(1)
    expect(page.locator('td.deadline[data-state="open"]')).to_have_count(4)
    # The new cells work as the first ones: the focus, their titles, and their fields
    expect(button(page, 'intro')).to_be_focused()
    expect(shown_date(page, 'sum')).to_have_attribute('title',
        re.compile('Wednesday, April 5, 2090 at 11:59.*in '))
    expect(page.locator('.deadline_editor')).to_have_count(0)
    assert stored() == { 'intro': '2090-04-06T05:59' }
    open_contents(page, contents)
    expect(shown_date(page, 'sum')).to_have_text('Wed Apr-05 23:59')
    edit(page, 'sum', '2090-04-07', '10:30')
    page.keyboard.press('Enter')
    expect(shown_date(page, 'sum')).to_have_text('Fri Apr-07 10:30')

def test_unit_follows_its_last_problem(page: Page, contents):
    """ The deadline of a unit changes with the one of its last problem, without the mark of the
    ones by hand, and goes back with it, until the unit has its own """
    assert contents
    edit(page, 'sum', '2090-04-20')
    page.keyboard.press('Enter')
    for name in ('sum', 'intro'):
        expect(shown_date(page, name)).to_have_text('Thu Apr-20 23:59')
    expect(shown_date(page, 'picture')).to_have_text('Sat Apr-04 23:59')
    expect(page.locator('td.deadline .manual')).to_have_count(1)
    edit(page, 'sum')
    page.click('.deadline_editor .automatic')
    for name in ('sum', 'intro'):
        expect(shown_date(page, name)).to_have_text('Sat Apr-04 23:59')
    edit(page, 'intro', '2090-04-10')
    page.keyboard.press('Enter')
    expect(shown_date(page, 'intro')).to_have_text('Mon Apr-10 23:59')
    edit(page, 'sum', '2090-04-20')
    page.keyboard.press('Enter')
    expect(shown_date(page, 'sum')).to_have_text('Thu Apr-20 23:59')
    expect(shown_date(page, 'intro')).to_have_text('Mon Apr-10 23:59')
    assert set(stored()) == { 'intro', 'sum' }

def test_fields_save_themselves(page: Page, contents):
    """ The fields save when the focus leaves them, but not between them, and the deadline that the
    professor clicks opens after that save. Escape and fields without changes save nothing """
    assert contents
    edit(page, 'sum', '2090-04-05')
    page.focus('.deadline_editor [name="time"]')
    page.keyboard.press('Escape')
    expect(button(page, 'sum')).to_be_focused()
    expect(shown_date(page, 'sum')).to_have_text('Sat Apr-04 23:59')
    edit(page, 'sum')
    page.click('.summary h2')
    expect(page.locator('.deadline_editor')).to_have_count(0)
    assert stored() == {}
    edit(page, 'sum', '2090-04-05')
    button(page, 'picture').click()
    expect(shown_date(page, 'sum')).to_have_text('Wed Apr-05 23:59')
    expect(page.locator('td.deadline:has(.deadline_editor) .edit_deadline')).to_have_attribute(
        'data-material', 'picture')
    page.fill('.deadline_editor [name="date"]', '2090-05-01')
    page.click('.summary h2')
    expect(shown_date(page, 'picture')).to_have_text('Mon May-01 23:59')
    assert set(stored()) == { 'sum', 'picture' }

@pytest.mark.parametrize('empty', [False, True])
def test_automatic_deadline(page: Page, contents, empty):
    """ The fields of a deadline by hand have a button with the automatic one, which restores it,
    as an empty date does """
    assert contents
    automatic = page.locator('.deadline_editor .automatic')
    edit(page, 'echo', '2090-04-05')
    expect(automatic).to_be_hidden()
    page.keyboard.press('Enter')
    expect(page.locator('td.deadline .manual')).to_have_count(1)
    assert set(stored()) == { 'echo' }
    edit(page, 'echo')
    expect(automatic).to_have_text(re.compile('Wed Apr-01 23:59'))
    if empty:
        page.fill('.deadline_editor [name="date"]', '')
        page.keyboard.press('Enter')
    else:
        automatic.click()
    expect(page.locator('td.deadline .manual')).to_have_count(0)
    expect(shown_date(page, 'echo')).to_have_text('Wed Apr-01 23:59')
    assert stored() == {}

@pytest.mark.browser_errors
def test_errors_of_the_saves(page: Page, contents):
    """ A deadline that the server rejects, or that it could not save, stays in its field with the
    reason, until it changes or the focus leaves it again """
    assert contents
    date = page.locator('.deadline_editor [name="date"]')
    def message() -> str:
        """ Return the error of the field """
        return date.evaluate('(field) => field.validationMessage')
    edit(page, 'sum', '2020-03-01')
    page.keyboard.press('Enter')
    wait_for(page, '!document.querySelector(".deadline_editor [name=date]").validity.valid')
    assert message() == 'The deadline must be after the date when it opens.'
    page.route('**/deadline', lambda route: route.abort())
    date.fill('2090-04-05')
    assert message() == ''
    page.click('.summary h2')
    wait_for(page, '!document.querySelector(".deadline_editor [name=date]").validity.valid')
    assert message().startswith('The deadline could not be saved.')
    expect(date).to_be_focused()
    page.click('.summary h2')
    expect(date).to_have_count(0)
    expect(shown_date(page, 'sum')).to_have_text('Sat Apr-04 23:59')
    page.unroute('**/deadline')
    # A date that is not whole is not sent either
    edit(page, 'sum', '')
    page.keyboard.type('04')
    page.keyboard.press('Enter')
    assert date.evaluate('(field) => field.validity.badInput')
    assert stored() == {}

@pytest.mark.browser_context_args(timezone_id='Asia/Tokyo')
def test_deadline_in_the_time_zone_of_the_browser(page: Page, contents):
    """ The professor types the deadlines in the time zone of their browser, which shows the time of
    the ones that are not at the end of a day there """
    assert contents
    expect(shown_date(page, 'sum')).to_have_text('Sun Apr-05 14:59')
    edit(page, 'sum')
    expect(page.locator('.deadline_editor [name="time"]')).to_have_value('14:59')
    page.fill('.deadline_editor [name="date"]', '2090-04-05')
    page.fill('.deadline_editor [name="time"]', '')
    page.keyboard.press('Enter')
    expect(shown_date(page, 'sum')).to_have_text('Wed Apr-05 23:59')
    assert stored() == { 'sum': '2090-04-05T14:59' }

def test_deadlines_by_hand_in_a_phone(page: Page, contents):
    """ In a phone, the fields stay in the page, and the deadlines leave out their times, but not
    the ones that are not at the end of a day """
    assert contents
    edit(page, 'sum', '2090-04-05', '10:30')
    page.keyboard.press('Enter')
    expect(shown_date(page, 'sum')).to_have_text(re.compile('10:30'))
    page.set_viewport_size({ 'width': 375, 'height': 760 })
    expect(button(page, 'picture').locator('.time')).to_be_hidden()
    # The unit has the time of its last problem
    for name in ('sum', 'intro'):
        expect(button(page, name).locator('.time')).to_be_visible()
    expect(button(page, 'sum').locator('.weekday')).to_be_hidden()
    edit(page, 'sum')
    box = page.locator('.deadline_editor').bounding_box()
    assert box['x'] >= 0 and box['x'] + box['width'] <= 375
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')

def test_fields_over_the_total_row(page: Page, contents):
    """ The fields of the last material show over the total row, which sticks to the bottom of the
    window, also the button of the automatic deadline, below them """
    assert contents
    edit(page, 'cursors', '2090-04-05')
    page.keyboard.press('Enter')
    expect(shown_date(page, 'cursors')).to_have_text('Wed Apr-05 23:59')
    edit(page, 'cursors')
    automatic = page.locator('.deadline_editor .automatic')
    expect(automatic).to_be_visible()
    box, total = automatic.bounding_box(), page.locator('.contents tfoot').bounding_box()
    assert box['y'] + box['height'] > total['y']
    assert automatic.evaluate("""(element) => {
        const { x, y, width, height } = element.getBoundingClientRect();
        return [0.1, 0.5, 0.9].every((part) => element.contains(
            document.elementFromPoint(x + width / 2, y + height * part)));
    }""")

def test_deadlines_of_a_section_without_dates(page: Page, professor, course_repo):
    """ The contents of a section without start date show the plan of the course, and the title of
    their deadlines switches to the ones of the section, to set them """
    commit_dates(course_repo, DATES)
    section_id = support.add_section(app)
    log_in(page, professor)
    open_contents(page, section_id)
    expect(button(page, 'sum')).to_be_hidden()
    table = page.locator('.contents')
    expect(table).to_have_attribute('data-dates', 'plan')
    # There is no time left without deadlines
    page.click('#toggle_dates')
    expect(table).to_have_attribute('data-dates', 'section')
    tomorrow = datetime.date.today() + datetime.timedelta(days=1)
    edit(page, 'sum', tomorrow.isoformat())
    # There are no days to shift others from no deadline
    expect(page.locator('.deadline_editor .shift_others')).to_be_hidden()
    page.keyboard.press('Enter')
    expect(page.locator('td.deadline[data-state="soon"]')).to_have_count(1)
    expect(shown_date(page, 'sum')).to_have_attribute('title', re.compile('in .*hours'))
    # After the first one, the header has the time left too, whose deadlines change as the dates
    page.click('#toggle_dates')
    expect(table).to_have_attribute('data-dates', 'plan')
    page.click('#toggle_dates')
    expect(table).to_have_attribute('data-dates', 'left')
    left = button(page, 'sum').locator('.time_left')
    expect(left).to_have_text(re.compile(r'^(1d|(1d )?\d+h( \d+min)?) left$'))
    edit(page, 'sum', (tomorrow + datetime.timedelta(days=10)).isoformat())
    page.keyboard.press('Enter')
    expect(left).to_have_text(re.compile(r'^1[01]d( \d+h)? left$'))
    expect(left).to_be_visible()

# Shift of the next deadlines ----------------------------------------------------------------------

# The dates of echo as an exam, open only on Wednesday, April 12
EXAM = { 'start': '5 wed', 'finish': '5 wed' }

def add_weeks(course_repo, **echo_dates) -> int:
    """ Commit a course whose units close in three weeks, with a problem each: sum on April 8, echo
    on April 15, or in the given dates of its own, and picture on April 22. Return the id of a
    section of it """
    entries = catalog()
    unit = entries['progra1']['contents'][0]
    first, second, third, page_entry = unit['contents']
    second.update(echo_dates)
    unit.update(contents=[first, page_entry], finish=4)
    entries['progra1']['contents'] += [
        { 'type': 'section', 'folder': name, 'name': name, 'finish': week, 'contents': [entry] }
        for name, week, entry in (('loops', 5, second), ('arrays', 6, third))]
    course_repo.commit({ 'vygoj.json': json.dumps(entries) })
    return support.add_section(app, start_date=datetime.date(2090, 3, 13))

@pytest.fixture(name='weeks')
def fixture_weeks(page: Page, professor, course_repo) -> int:
    """ The contents of a course whose units close in three weeks, open for its professor. Return
    the id of the section """
    section_id = add_weeks(course_repo)
    log_in(page, professor)
    open_contents(page, section_id)
    return section_id

def test_shift_the_next_deadlines(page: Page, weeks):
    """ The box, which is never checked at first, shows how many exercises shift and how much, and
    only its button saves them. The automatic deadline takes them back in the same way """
    assert weeks
    shift = page.locator('.deadline_editor [name="shift"]')
    save = page.locator('.deadline_editor [type="submit"]')
    edit(page, 'loops')
    expect(shift).not_to_be_checked()
    shift.check()
    # The same day shifts nothing
    expect(save).to_be_hidden()
    page.fill('.deadline_editor [name="date"]', '2090-04-22')
    expect(save).to_have_text('Shift 2 deadlines +7d')
    shift.uncheck()
    expect(save).to_be_hidden()
    page.locator('.shift_others').click()
    expect(shift).to_be_checked()
    expect(page.locator('.deadline_editor:focus-within')).to_have_count(1)
    # The focus leaves the fields without saving them
    page.click('.summary h2')
    expect(save).to_be_visible()
    assert stored() == {}
    save.click()
    dates = { 'sum': 'Sat Apr-08 23:59', 'echo': 'Sat Apr-22 23:59', 'picture': 'Sat Apr-29 23:59' }
    for name, date in dates.items():
        expect(shown_date(page, name)).to_have_text(date)
    expect(page.locator('.deadline_editor')).to_have_count(0)
    assert set(stored()) == { 'loops', 'arrays' }
    edit(page, 'loops')
    expect(shift).not_to_be_checked()
    shift.check()
    page.click('.deadline_editor .automatic')
    expect(page.locator('.deadline_editor [name="date"]')).to_have_value('2090-04-15')
    expect(save).to_have_text('Shift 2 deadlines −7d')
    page.keyboard.press('Enter')
    expect(shown_date(page, 'picture')).to_have_text('Sat Apr-22 23:59')
    expect(shown_date(page, 'echo')).to_have_text('Sat Apr-15 23:59')
    expect(page.locator('td.deadline .manual')).to_have_count(0)
    assert stored() == {}

def test_shift_with_the_keyboard(page: Page, weeks):
    """ The box and its button are after the fields, and their change is one day """
    assert weeks
    edit(page, 'loops', '2090-04-16')
    page.focus('.deadline_editor [name="shift"]')
    page.keyboard.press('Space')
    page.keyboard.press('Tab')
    expect(page.locator('.deadline_editor [type="submit"]')).to_be_focused()
    page.keyboard.press('Enter')
    expect(shown_date(page, 'picture')).to_have_text('Sun Apr-23 23:59')

@pytest.mark.browser_errors
def test_errors_of_a_shift(page: Page, weeks):
    """ A shift that could not be saved may be sent again with its button, and the server refuses
    the one of a page with other dates """
    edit(page, 'loops', '2090-04-22')
    page.check('.deadline_editor [name="shift"]')
    save, date = (page.locator(f'.deadline_editor {name}') for name in ('[type="submit"]',
        '[name="date"]'))
    def message() -> str:
        return date.evaluate('(field) => field.validationMessage')
    page.route('**/deadline', lambda route: route.abort())
    save.click()
    wait_for(page, '!document.querySelector(".deadline_editor [name=date]").validity.valid')
    assert message().startswith('The deadline could not be saved.')
    page.unroute('**/deadline')
    with app.app_context():
        SectionDeadline.store(weeks, { 'loops': { 'start': None,
            'deadline': datetime.datetime(2090, 6, 1, tzinfo=datetime.timezone.utc) } })
    save.click()
    wait_for(page, 'document.querySelector(".deadline_editor [name=date]").validationMessage'
        '.includes("meanwhile")')
    assert set(stored()) == { 'loops' }

def test_shift_in_a_phone(page: Page, weeks):
    """ The box and its button stay in the page of a phone, also over the total row """
    assert weeks
    page.set_viewport_size({ 'width': 375, 'height': 760 })
    edit(page, 'picture', '2090-04-29')
    page.check('.deadline_editor [name="shift"]')
    expect(page.locator('.deadline_editor [type="submit"]')).to_have_text('Shift 1 deadline +7d')
    box = page.locator('.deadline_editor').bounding_box()
    assert box['x'] >= 0 and box['x'] + box['width'] <= 375
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')

# Date when a material opens -----------------------------------------------------------------------

def start_date(page: Page, material: str):
    """ Return the date when the material opens in its cell, without its time left """
    return page.locator(f'td.deadline:has([data-material="{material}"]) .start time')

def opening(page: Page, selector: str = ''):
    """ Return the fieldset of the date when the material opens in the fields of the dates, or what
    the selector finds inside it """
    return page.locator(f'.deadline_editor .opening {selector}'.strip())

def edit_start(page: Page, material: str, date: str, time: str = None):
    """ Open the fields of the dates of the material, expand the ones of its opening if they are
    collapsed, and write the date, and the time if it is given """
    edit(page, material)
    if opening(page).get_attribute('data-collapsed') is not None:
        opening(page, 'legend button').click()
    page.fill('.deadline_editor [name="start_date"]', date)
    if time:
        page.fill('.deadline_editor [name="start_time"]', time)

@pytest.fixture(name='exam')
def fixture_exam(page: Page, professor, course_repo) -> int:
    """ The contents of a course with an exam that has not opened, echo (EXAM), open for its
    professor. Return the id of the section """
    section_id = add_weeks(course_repo, **EXAM)
    log_in(page, professor)
    open_contents(page, section_id)
    return section_id

def test_warning_of_the_opening(page: Page, exam):
    """ An exam whose deadline changes alone has a warning before its dates, also after a reload,
    until it opens, and its fields show at once the ones of its opening, which come collapsed
    otherwise. The warning goes away when the professor chooses its opening """
    warning = page.locator('td.deadline .keeps_start')
    expect(start_date(page, 'echo')).to_have_text(re.compile('Wed Apr-12'))
    edit(page, 'echo', '2090-04-19')
    expect(opening(page)).to_be_visible()
    expect(opening(page, '[name="start_date"]')).to_be_hidden()
    page.keyboard.press('Enter')
    expect(shown_date(page, 'echo')).to_have_text('Wed Apr-19 23:59')
    expect(start_date(page, 'echo')).to_have_text(re.compile('Wed Apr-12'))
    expect(warning).to_have_count(1)
    open_contents(page, exam)
    expect(warning).to_have_attribute('title', re.compile('not the opening date'))
    icon, date = warning.bounding_box(), shown_date(page, 'echo').bounding_box()
    assert icon['x'] + icon['width'] <= date['x'] and abs(icon['y'] - date['y']) < date['height']
    # Nothing changes if the professor only looks at the fields
    edit(page, 'echo')
    expect(opening(page, '[name="start_date"]')).to_have_value('2090-04-12')
    expect(opening(page, '[name="start_time"]')).to_have_value('00:00')
    expect(opening(page, '.automatic_start')).to_be_hidden()
    page.click('.summary h2')
    expect(page.locator('.deadline_editor')).to_have_count(0)
    expect(warning).to_have_count(1)
    edit_start(page, 'echo', '2090-04-19')
    page.click('.summary h2')
    expect(start_date(page, 'echo')).to_have_text(re.compile('Wed Apr-19'))
    expect(shown_date(page, 'echo')).to_have_text('Wed Apr-19 23:59')
    expect(warning).to_have_count(0)

def test_warning_until_the_exam_opens(page: Page, exam):
    """ The warning hides when the exam opens, while the professor sees the page """
    assert exam
    edit(page, 'echo', '2090-04-20')
    page.keyboard.press('Enter')
    warning = page.locator('td.deadline .keeps_start')
    expect(warning).to_be_visible()
    # material-dates.js changes the state when the exam opens
    warning.evaluate('(icon) => { icon.closest("td").dataset.state = "open"; }')
    expect(warning).to_be_hidden()

def test_exam_moves_to_an_earlier_date(page: Page, exam):
    """ The professor moves both dates of the exam in one save, without the others, and each one
    has its button that takes the automatic one again """
    assert exam
    requests = []
    page.on('request', lambda request: request.method == 'POST'
        and requests.append(request.post_data_json))
    edit_start(page, 'echo', '2090-04-05', '13:00')
    page.fill('.deadline_editor [name="date"]', '2090-04-05')
    page.keyboard.press('Enter')
    expect(shown_date(page, 'echo')).to_have_text('Wed Apr-05 23:59')
    expect(start_date(page, 'echo')).to_have_text(re.compile('Wed Apr-05 13:00'))
    expect(page.locator('td.deadline .manual')).to_have_count(1)
    expect(shown_date(page, 'picture')).to_have_text('Sat Apr-22 23:59')
    assert requests == [{ 'material': 'echo', 'shift_days': 0,
        'deadline': '2090-04-06T05:59+00:00', 'start': '2090-04-05T19:00+00:00' }]
    edit(page, 'echo')
    # The date by hand shows at once
    restore = opening(page, '.automatic_start')
    expect(restore).to_have_text('restart_alt Wed Apr-12 00:00')
    page.click('.deadline_editor .automatic')
    expect(shown_date(page, 'echo')).to_have_text('Wed Apr-12 23:59')
    expect(start_date(page, 'echo')).to_have_text(re.compile('Wed Apr-05 13:00'))
    edit(page, 'echo')
    expect(page.locator('.deadline_editor .automatic')).to_be_hidden()
    restore.click()
    expect(start_date(page, 'echo')).to_have_text(re.compile('Wed Apr-12'))
    expect(page.locator('td.deadline .manual')).to_have_count(0)
    assert stored() == {} and [set(body) for body in requests[1:]] == [
        { 'material', 'shift_days', 'deadline' }, { 'material', 'shift_days', 'start' }]

@pytest.mark.browser_errors
def test_errors_of_an_opening(page: Page, exam):
    """ The reason of the server shows in the date that changed: the opening, or the deadline if
    both did """
    assert exam
    def wait_for_error(field: str):
        wait_for(page, f'document.querySelector(".deadline_editor [name={field}]")'
            '.validationMessage.includes("after the date when it opens")')
    edit_start(page, 'echo', '2090-04-13')
    page.keyboard.press('Enter')
    wait_for_error('start_date')
    page.fill('.deadline_editor [name="date"]', '2090-04-11')
    page.keyboard.press('Enter')
    wait_for_error('date')
    assert page.evaluate('document.querySelector("[name=start_date]").validity.valid')
    page.keyboard.press('Escape')
    assert stored() == {}

def test_fields_of_the_opening(page: Page, exam):
    """ What is always open has no fields of its opening. The ones of an exam move with the deadline
    while the next ones shift, unless the professor writes another date """
    assert exam
    edit(page, 'sum')
    expect(opening(page)).to_be_hidden()
    page.keyboard.press('Escape')
    edit(page, 'echo', '2090-04-19')
    opening(page, 'legend button').click()
    start = opening(page, '[name="start_date"]')
    expect(start).to_have_value('2090-04-12')
    page.check('.deadline_editor [name="shift"]')
    expect(start).to_have_value('2090-04-19')
    page.uncheck('.deadline_editor [name="shift"]')
    expect(start).to_have_value('2090-04-12')
    page.check('.deadline_editor [name="shift"]')
    page.click('.deadline_editor [type="submit"]')
    expect(start_date(page, 'echo')).to_have_text(re.compile('Wed Apr-19'))
    expect(shown_date(page, 'picture')).to_have_text('Sat Apr-29 23:59')
    expect(page.locator('td.deadline .keeps_start')).to_have_count(0)
    edit_start(page, 'echo', '2090-04-18')
    page.fill('.deadline_editor [name="date"]', '2090-04-20')
    page.check('.deadline_editor [name="shift"]')
    expect(start).to_have_value('2090-04-18')
    page.click('.deadline_editor [type="submit"]')
    expect(shown_date(page, 'picture')).to_have_text('Sun Apr-30 23:59')
    expect(start_date(page, 'echo')).to_have_text(re.compile('Tue Apr-18'))
    # Also if it is the date that it had
    edit_start(page, 'echo', '2090-04-18')
    page.fill('.deadline_editor [name="date"]', '2090-04-21')
    page.check('.deadline_editor [name="shift"]')
    page.click('.deadline_editor [type="submit"]')
    expect(shown_date(page, 'picture')).to_have_text('Mon May-01 23:59')
    expect(start_date(page, 'echo')).to_have_text(re.compile('Tue Apr-18'))

def test_fields_of_the_opening_in_a_phone(page: Page, exam):
    """ The warning and the fields stay in the page of a phone """
    assert exam
    page.set_viewport_size({ 'width': 375, 'height': 760 })
    edit(page, 'echo', '2090-04-19')
    page.keyboard.press('Enter')
    expect(page.locator('td.deadline .keeps_start')).to_be_visible()
    edit(page, 'echo')
    expect(opening(page, '[name="start_date"]')).to_be_visible()
    box = page.locator('.deadline_editor').bounding_box()
    assert box['x'] >= 0 and box['x'] + box['width'] <= 375
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')

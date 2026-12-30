""" The dates of the materials of a course in a browser (static/js/material-dates.js, #214): in its
time zone, with the time left in the problems and pages, and the section that the professor chooses
in the page of the course (static/js/course/course.js) """
import datetime
import re

import pytest
from playwright.sync_api import Page, expect

import conftest
import support
from browser.helpers import HEADER_HEIGHT, log_in, wait_for
from test_material_dates import DATES, FUTURE, PAST, commit_dates

app = conftest.app

@pytest.fixture(autouse=True)
def fixture_calendar_settings(monkeypatch):
    """ The settings of the calendars in Costa Rica """
    monkeypatch.setitem(app.config, 'TIME_ZONE', 'America/Costa_Rica')
    monkeypatch.setitem(app.config, 'FIRST_WEEKDAY', 'sunday')

@pytest.fixture(name='section_id')
def fixture_section(student, course_repo) -> int:
    """ The id of a section that finished, with dates in its contents, and with a student """
    commit_dates(course_repo, DATES)
    section_id = support.add_section(app, **PAST)
    support.enroll(app, student, section_id)
    return section_id

def deadline(page: Page, name: str):
    """ Return the cell of the deadline of the material of the given name in the contents """
    return page.locator('.contents tr', has=page.locator(f'[data-material="{name}"]')).locator(
        'td.deadline')

@pytest.mark.browser_context_args(timezone_id='Asia/Tokyo')
def test_dates_in_the_time_zone_of_the_browser(page: Page, student, section_id):
    """ A user in another country reads the dates in their own time, and their titles tell
    the whole date and how long ago they were """
    assert section_id
    log_in(page, student)
    page.goto('/course/CI0112')
    # The Wednesday April 1 at 23:59 in Costa Rica
    time = deadline(page, 'echo').locator('time')
    expect(time).to_have_text('Thu Apr-02 14:59')
    expect(time).to_have_attribute('title', re.compile(r'April 2, 2020 .*\([\d,]+ days ago\)'))
    expect(deadline(page, 'echo')).to_have_attribute('data-state', 'closed')

@pytest.fixture(name='second_week')
def fixture_second_week(page: Page, student, course_repo):
    """ A section whose second week starts tomorrow, when its unit closes and its page opens, with
    its student logged in """
    commit_dates(course_repo, { 'intro': { 'finish': 2 }, 'cursors': { 'start': 2 } })
    # The first week is the last six days and today
    start = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=-6))).date()
    first = start - datetime.timedelta(days=6)
    app.config['FIRST_WEEKDAY'] = first.strftime('%A').lower()
    support.enroll(app, student, support.add_section(app, start_date=first))
    log_in(page, student)

@pytest.mark.usefixtures('second_week')
def test_time_left(page: Page):
    """ A problem tells the time left until it closes, by the clock of the server, though the one of
    the computer is wrong """
    wrong_time = datetime.datetime(2001, 1, 1)
    page.clock.install(time=wrong_time)
    page.goto('/problem/CI0112/sum')
    finish = page.locator('.material_dates .finish')
    expect(finish.locator('.time_left')).to_have_text('(in 7 days)')
    expect(page.locator('.material_dates .start')).to_have_count(0)
    # Six days later, the next update of the page tells the hours left
    page.clock.set_system_time(wrong_time + datetime.timedelta(days=6))
    page.clock.run_for(30000)
    expect(finish.locator('.time_left')).to_have_text(re.compile(r'^\(in (2[4-9]|[34]\d) hours\)$'))

# The browser writes in its console that the server answered 403
@pytest.mark.browser_errors
@pytest.mark.usefixtures('second_week')
def test_unopened_page(page: Page):
    """ The contents have no link to a page that has not opened, and its address only tells the time
    left until it opens, with a link to the course """
    page.goto('/course/CI0112')
    row = page.locator('.contents tr', has=page.locator('td.deadline .start'))
    expect(row.locator('td.name .unopened')).to_be_visible()
    expect(row.locator('td.name a')).to_have_count(0)
    page.goto('/page/CI0112/cursors')
    expect(page.locator('.not_open .reason')).to_have_text('It has not opened yet.')
    expect(page.locator('.material_dates .start .time_left')).to_have_text(
        re.compile(r'^\(in \d+ (hours|minutes?)\)$'))
    page.get_by_role('link', name='Return to the course').click()
    page.wait_for_url('**/course/CI0112')

@pytest.mark.parametrize('locale', ['en-US', 'es-CR'])
def test_script_writes_the_dates_as_the_server(browser, base_url, student, section_id, locale):
    """ In the time zone of the judge, the dates do not change when the script writes them again """
    assert section_id
    context = browser.new_context(base_url=base_url, ignore_https_errors=True, locale=locale,
        timezone_id='America/Costa_Rica')
    page = context.new_page()
    log_in(page, student)
    texts = """(root) => [...root.querySelectorAll('td.deadline time')].map(
        (time) => time.textContent)"""
    page.goto('/course/CI0112')
    expect(deadline(page, 'echo').locator('time')).to_have_attribute('title', re.compile('2020'))
    shown = page.evaluate(f'({texts})(document)')
    sent = page.evaluate(f"""async () => ({texts})(new DOMParser().parseFromString(
        await (await fetch('/course/CI0112')).text(), 'text/html'))""")
    context.close()
    assert len(shown) == 5 and shown == sent

def test_professor_chooses_a_section(page: Page, professor, section_id, course_repo):
    """ The buttons of the sections show the version of the course and the dates of each one, and
    keep the search. The weeks of the plan come back with the course """
    commit_dates(course_repo, { 'intro': { 'finish': 6 } })
    future = support.add_section(app, **FUTURE)
    log_in(page, professor)
    page.goto('/course/CI0112')
    expect(deadline(page, 'echo')).to_have_text('Week 6')
    wait_for(page, '!document.querySelector("#contents_search").hidden')
    versions = page.locator('.section_choice')
    # The page is left before the URL takes the search
    page.fill('#q_search', 'echo')
    versions.get_by_text('001').click()
    page.wait_for_url(f'**/course/CI0112?q=echo&section={section_id}')
    expect(deadline(page, 'echo')).to_have_attribute('data-state', 'closed')
    expect(deadline(page, 'sum')).to_be_hidden()
    expect(versions.locator('[aria-current="true"]')).to_have_text('001')
    expect(page.locator('.section_notice')).to_contain_text('an earlier version')
    versions.get_by_text('002').click()
    page.wait_for_url(f'**/course/CI0112?q=echo&section={future}')
    expect(deadline(page, 'echo')).to_have_attribute('data-state', 'open')
    versions.get_by_text('Course').click()
    page.wait_for_url('**/course/CI0112?q=echo')
    expect(deadline(page, 'echo')).to_have_text('Week 6')

def test_header_switches_the_dates(page: Page, professor, section_id):
    """ The header of the deadlines stays below the one of the site while the page scrolls. It opens
    the dates of a section from the last version, without moving the page, and then it switches
    between them, the weeks of the plan, and the time left, which the page remembers """
    log_in(page, professor)
    page.set_viewport_size({ 'width': 1000, 'height': 240 })
    page.goto('/course/CI0112')
    wait_for(page, '!document.querySelector("#contents_search").hidden')
    page.evaluate("""() => window.scrollTo(0,
        document.querySelector('#contents_rows').getBoundingClientRect().top + window.scrollY)""")
    position = page.evaluate('window.scrollY')
    header = page.locator('th.deadline')
    assert position > 0 and abs(header.bounding_box()['y'] - HEADER_HEIGHT) < 1
    header.locator('a').click()
    page.wait_for_url(f'**/course/CI0112?section={section_id}')
    cell = deadline(page, 'echo')
    expect(cell.locator('.dates')).to_be_visible()
    expect(cell.locator('.plan')).to_be_hidden()
    # The notice of the section may move the rows, but not the position of the page
    wait_for(page, f'Math.abs(window.scrollY - {position}) < 1')
    button = page.locator('#toggle_dates')
    expect(button).to_have_attribute('title', 'Dates. Press to switch to: Plan of the course')
    button.click()
    expect(button).to_have_attribute('title', 'Plan of the course. Press to switch to: Time left')
    expect(cell.locator('.dates')).to_be_hidden()
    expect(cell.locator('.plan')).to_have_text('Week 4, Wed')
    button.click()
    expect(button).to_have_attribute('title', 'Time left. Press to switch to: Dates')
    expect(cell.locator('.dates .time_left')).to_have_text(re.compile(r'^Closed \d+d( \d+h)? ago$'))
    expect(cell.locator('.dates .time_left')).to_be_visible()
    expect(cell.locator('.dates time')).to_be_hidden()
    expect(cell.locator('.plan')).to_be_hidden()
    # A reload shows the page as always, with the last choice
    page.evaluate('window.scrollTo(0, 0)')
    assert page.evaluate('window.sessionStorage.getItem("CI0112/position")') is None
    page.reload()
    expect(cell.locator('.time_left')).to_be_visible()
    # The header of the last version always opens the dates
    page.goto('/course/CI0112')
    header.locator('a').click()
    page.wait_for_url(f'**/course/CI0112?section={section_id}')
    expect(cell.locator('time')).to_be_visible()
    expect(cell.locator('.time_left')).to_be_hidden()
    button.click()
    button.click()
    button.click()
    expect(cell.locator('time')).to_be_visible()

@pytest.mark.usefixtures('second_week')
def test_student_switches_to_the_time_left(page: Page):
    """ The header of the deadlines switches between the dates and the time left, in the two
    largest units, which follows the time while the page is open, until the deadline passes. A
    material that has not opened tells the time left until then """
    page.clock.install(time=datetime.datetime(2001, 1, 1))
    page.goto('/course/CI0112')
    time, left = (deadline(page, 'sum').locator(f'.finish {part}')
        for part in ('time', '.time_left'))
    opens = page.locator('td.deadline .start .time_left')
    label = page.locator('td.deadline .start .label')
    expect(label).to_be_visible()
    expect(time).to_be_visible()
    expect(left).to_be_hidden()
    button = page.locator('#toggle_dates')
    button.click()
    expect(button).to_have_attribute('title', 'Time left. Press to switch to: Dates')
    expect(time).to_be_hidden()
    expect(left).to_be_visible()
    expect(left).to_have_text(re.compile(r'^7d( \d+h)? left$'))
    expect(left).to_have_attribute('title', re.compile(r' \(in 7 days\)$'))
    expect(label).to_be_hidden()
    expect(opens).to_have_text(re.compile(r'^Opens in (\d+h( \d+min)?|\d+min)$'))
    # The seconds left at each moment, with some more for the time that the test takes
    seconds = int(time.get_attribute('data-seconds'))
    for remaining, text in ((17 * 3600 + 33 * 60 + 40, '17h 33min left'),
            (17 * 3600 + 40, '17h left'), (45, '1min left'),
            (-(13 * 3600 + 18 * 60), 'Closed 13h 18min ago')):
        # The page asks for the status of the judge, and for the count of the deadlines of the
        # header, after each jump, whose timeouts use the same clock, so the next jump waits for
        # the answers
        with (page.expect_event('requestfinished', lambda sent: sent.url.endswith('/status')),
                page.expect_event('requestfinished', lambda sent: sent.url.endswith('/count'))):
            page.clock.fast_forward((seconds - remaining) * 1000)
        seconds = remaining
        expect(left).to_have_text(text)
        expect(opens).to_have_text('Opens now' if remaining > 0
            else re.compile(r'^Opened \d+d( \d+h)? ago$'))
    expect(deadline(page, 'sum')).to_have_attribute('data-state', 'closed')
    button.click()
    expect(time).to_be_visible()
    expect(left).to_be_hidden()

def test_time_left_in_spanish(browser, base_url, student, section_id):
    """ The words of the time left go where each language has them """
    assert section_id
    context = browser.new_context(base_url=base_url, ignore_https_errors=True, locale='es-CR')
    page = context.new_page()
    log_in(page, student)
    page.goto('/course/CI0112')
    button = page.locator('#toggle_dates')
    expect(button).to_have_attribute('title', 'Fechas. Presione para cambiar a: Tiempo restante')
    button.click()
    expect(deadline(page, 'echo').locator('.time_left')).to_have_text(
        re.compile(r'^Cerró hace \d+d( \d+h)?$'))
    context.close()

def test_dates_leave_room_to_the_contents(page: Page, student, section_id):
    """ The deadlines leave out their time, and then their weekday, while the contents need the
    room, and they show them again when they fit, also in the room of a column that the user
    hides """
    assert section_id
    log_in(page, student)
    page.goto('/course/CI0112')
    time = deadline(page, 'echo').locator('time')
    table = page.locator('.contents')
    for width, size, text in ((1200, 'long', 'Wed Apr-01 23:59'), (560, 'medium', 'Wed Apr-01'),
            (1200, 'long', 'Wed Apr-01 23:59'), (375, 'short', 'Apr-01')):
        page.set_viewport_size({ 'width': width, 'height': 760 })
        expect(table).to_have_attribute('data-date-size', size)
        assert time.inner_text().strip() == text, width
        expect(time).to_have_attribute('title', re.compile(r'April 1, 2020 at 11:59'))
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
    page.click('.column_menu button')
    page.locator('.column_menu').get_by_label('Progress').uncheck()
    expect(table).to_have_attribute('data-date-size', 'medium')
    # The contents have no width while another tab of the page is selected
    page.click('#concepts_tab')
    expect(table).to_be_hidden()
    expect(table).to_have_attribute('data-date-size', 'medium')

def test_time_left_leaves_room_to_the_contents(page: Page, student, section_id):
    """ The time left leaves out its words, and then its smallest unit, as the dates their parts """
    assert section_id
    log_in(page, student)
    page.goto('/course/CI0112')
    page.click('#toggle_dates')
    left = deadline(page, 'echo').locator('.time_left')
    table = page.locator('.contents')
    # A time with two units, whatever the hour of the test
    page.evaluate("""() => document.querySelectorAll('td.deadline time').forEach((time) => {
        time.dataset.seconds = -(100 * 86400 + 5 * 3600 + 1800);
    })""")
    page.evaluate("""async () => (await import('/js/material-dates.js')).setupMaterialDates()""")
    for width, size, text in ((1200, 'long', 'Closed 100d 5h ago'), (560, 'medium', '100d 5h'),
            (375, 'short', '100d')):
        page.set_viewport_size({ 'width': width, 'height': 760 })
        expect(table).to_have_attribute('data-date-size', size)
        assert left.inner_text().strip() == text, width
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')

def test_deadlines_in_a_phone(page: Page, student, section_id):
    """ In a phone, the deadlines take the room of the points, unless the user shows them, and
    their words are not broken """
    assert section_id
    log_in(page, student)
    page.set_viewport_size({ 'width': 375, 'height': 760 })
    page.goto('/course/CI0112')
    wait_for(page, '!document.querySelector("#contents_search").hidden')
    expect(deadline(page, 'sum')).to_be_visible()
    expect(page.locator('#course_points')).to_be_hidden()
    # The icon of the title takes another line
    lines = page.locator('#toggle_dates').evaluate("""(button) => {
        const range = document.createRange();
        range.selectNodeContents(button.firstChild);
        return new Set([...range.getClientRects()].map(({ top }) => top)).size;
    }""")
    assert lines == 1
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
    page.click('.column_menu button')
    page.locator('.column_menu').get_by_label('Points').check()
    expect(page.locator('#course_points')).to_be_visible()

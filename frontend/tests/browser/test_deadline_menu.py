""" The menu of deadlines of the header in a browser (#250): its badge, which the tab keeps for some
minutes, asks for again when the user passes an exercise, and corrects each time that the menu
opens, its dates, and its place in a phone. Its exercises are tested in ../test_deadline_menu.py """
import re

import pytest
from playwright.sync_api import Page, expect

import conftest
import support
from browser.helpers import editor_code, log_in, set_editor_code
from test_deadline_menu import DAY, give_grade, set_dates

app = conftest.app
BUTTON = '.site_header [popovertarget="deadlines_menu"]'
MORE_BUTTON = '.site_header [popovertarget="site_menus"]'
BADGE = f'{BUTTON} .badge'

def pass_minutes(page: Page, minutes: int):
    """ Move the clock of the page. Its next request of the status of the judge ends first, since
    another jump would run out its time """
    with page.expect_event('requestfinished', lambda sent: sent.url.endswith('/status')):
        page.clock.fast_forward(minutes * 60000)

@pytest.fixture(name='counts')
def fixture_counts(page: Page, student, course_repo) -> list:
    """ The student in a section with two near deadlines and a far one, logged in. Return the
    requests of the count, which the list gets """
    assert course_repo
    section_id = support.add_section(app, **support.TERM_SECTION)
    support.enroll(app, student, section_id)
    set_dates(section_id, 'sum', 5.5)
    set_dates(section_id, 'picture', 1.5 * DAY)
    counts = []
    page.on('request', lambda request: counts.append(request.url)
        if request.url.endswith('/menu/deadlines/count') else None)
    log_in(page, student)
    return counts

def test_deadlines_of_the_menu(page: Page, student, counts):
    """ The badge counts the near deadlines, and a tab asks for it once. The menu tells when they
    close and the time left, and brings the count again each time that it opens """
    expect(page.locator(BADGE)).to_have_text('2')
    expect(page.locator(BUTTON)).to_have_attribute('aria-label', 'Deadlines, closing soon: 2')
    page.goto('/course/CI0112')
    expect(page.locator(BADGE)).to_have_text('2')
    page.click(BUTTON)
    rows = page.locator('#deadlines_menu .soon_deadlines .deadline')
    expect(rows.locator('.title')).to_have_text(['Sum of two numbers', 'Picture'])
    expect(rows.first.locator('.finish .time_left')).to_have_text(re.compile(r'^5h \d+min left$'))
    expect(rows.first.locator('.finish time')).to_have_attribute('title', re.compile(r'20\d\d'))
    give_grade(student, 'picture', 100)
    page.keyboard.press('Escape')
    page.click(BUTTON)
    expect(rows).to_have_count(1)
    expect(page.locator(BADGE)).to_have_text('1')
    assert len(counts) == 1
    rows.first.locator('a').click()
    page.wait_for_url('**/problem/CI0112/sum')

def test_count_of_a_tab(page: Page, counts):
    """ The tab asks for the count again after some minutes, and does not take the one of another
    user. Without near deadlines the badge hides """
    expect(page.locator(BADGE)).to_have_text('2')
    page.clock.install()
    with page.expect_event('requestfinished', lambda sent: sent.url.endswith('/status')):
        page.reload()
    expect(page.locator(BADGE)).to_have_text('2')
    pass_minutes(page, 9)
    assert len(counts) == 1
    page.route('**/menu/deadlines/count', lambda route: route.fulfill(json={ 'count': 0 }))
    pass_minutes(page, 2)
    expect(page.locator(BADGE)).to_be_hidden()
    expect(page.locator(BUTTON)).to_have_attribute('aria-label', 'Deadlines')
    assert len(counts) == 2
    page.unroute('**/menu/deadlines/count')
    page.evaluate('''() => { sessionStorage.deadline_count = JSON.stringify(
        { ...JSON.parse(sessionStorage.deadline_count), owner: 'other', count: 7 }); }''')
    page.reload()
    expect(page.locator(BADGE)).to_have_text('2')

@pytest.mark.browser_errors
def test_count_that_fails(page: Page, counts):
    """ A count that does not arrive leaves the last one, and is not asked for again at once """
    expect(page.locator(BADGE)).to_have_text('2')
    page.route('**/menu/deadlines/count', lambda route: route.fulfill(status=500))
    page.evaluate('''() => { sessionStorage.deadline_count = JSON.stringify(
        { ...JSON.parse(sessionStorage.deadline_count), asked: 0 }); }''')
    with page.expect_response('**/menu/deadlines/count'):
        page.reload()
    expect(page.locator(BADGE)).to_have_text('2')
    page.reload()
    expect(page.locator(BADGE)).to_have_text('2')
    assert len(counts) == 2

def test_exercise_that_passes(page: Page, backend, counts):
    """ The badge follows a run that passes the exercise of the page. The deadline of another one,
    which passes in the open menu, does not close the page """
    backend.answer = lambda submission: { **support.passed_result(submission), 'points': 3 }
    page.goto('/problem/CI0112/sum')
    editor_code(page)
    page.click(BUTTON)
    other = page.locator('#deadlines_menu .deadline', has_text='Picture')
    other.dispatch_event('materialclosed')
    page.keyboard.press('Escape')
    expect(page.locator('#closed_notice')).to_be_hidden()
    set_editor_code(page, 'int main() { return 7; }')
    page.click('#run_button')
    expect(page.locator('#grade')).to_have_text('100%')
    expect(page.locator(BADGE)).to_have_text('1')
    assert len(counts) == 2

def test_deadlines_in_a_phone(page: Page, counts):
    """ The button that gathers the menus has a point while there are near deadlines, and the menu
    fits in the window """
    assert isinstance(counts, list)
    page.set_viewport_size({ 'width': 360, 'height': 640 })
    point = page.locator(f'{MORE_BUTTON} .badge')
    expect(point).to_be_visible()
    page.click(MORE_BUTTON)
    page.click(BUTTON)
    expect(page.locator('#deadlines_menu .deadline')).to_have_count(2)
    box = page.locator('#deadlines_menu').bounding_box()
    assert box['x'] >= 0 and box['x'] + box['width'] <= 360 and box['y'] + box['height'] <= 640
    assert page.evaluate('document.documentElement.scrollWidth') <= 360
    page.evaluate('sessionStorage.deadline_count = JSON.stringify({'
        ' ...JSON.parse(sessionStorage.deadline_count), count: 0 })')
    page.reload()
    expect(point).to_be_hidden()

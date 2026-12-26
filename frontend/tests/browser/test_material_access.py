""" The deadlines that passed in a browser (#214): the problems and pages with questions that the
students of a section only read, also when the deadline passes while they are open, or when their
section is archived (#96), and the rows of the contents of the course, colored by how close their
deadlines are. What the server rejects is in ../test_material_access.py """
import datetime

import pytest
from playwright.sync_api import Page, expect

import conftest
import support
from browser.helpers import editor_code, log_in, set_editor_code, wait_for
from test_material_access import archive, close
from test_material_dates import commit_dates
from test_page_questions import QUIZ, commit_page, needs_asciidoctor
from db import db
from users import Progress

app = conftest.app
NOTICE = 'The deadline has passed'

@pytest.fixture(name='section_id')
def fixture_section(page: Page, student, course_repo) -> int:
    """ The id of a section of the sample course with a page of questions, with its student logged
    in """
    commit_page(course_repo, 'quiz', QUIZ)
    section_id = support.add_section(app)
    support.enroll(app, student, section_id)
    log_in(page, student)
    return section_id

def pass_time(page: Page, minutes: int):
    """ Move the clock of the page some minutes, until its next update of the time left """
    page.clock.set_system_time(datetime.datetime.now() + datetime.timedelta(minutes=minutes))
    page.clock.run_for(31000)

def check_read_only(page: Page, reason: str = NOTICE):
    """ Check that the problem page lets the student read their solution, but not change it, and
    tells the reason """
    expect(page.locator('#closed_notice')).to_contain_text(reason)
    for button in ('run_button', 'save_button', 'add_file', 'cut_button', 'paste_button',
            'clear_button', 'revert_button', 'add_test', 'delete_test'):
        expect(page.locator(f'#{button}')).to_be_disabled()
    expect(page.locator('#copy_button')).to_be_enabled()
    expect(page.locator('#run_hint')).to_be_hidden()
    code = editor_code(page)
    page.locator('#code_editor .view-lines').click()
    page.keyboard.type('changed')
    assert editor_code(page) == code
    # The tab of the main file does not take another name
    page.locator('.solution [role="tab"]').first.dblclick()
    expect(page.locator('.solution .file_name')).to_have_count(0)

def test_closed_problem(page: Page, section_id):
    """ A problem whose deadline passed opens read only """
    close(section_id)
    page.goto('/problem/CI0112/sum')
    editor_code(page)
    check_read_only(page)
    expect(page.locator('.material_dates')).to_have_attribute('data-state', 'closed')

@needs_asciidoctor
def test_archived_section(page: Page, section_id):
    """ The problems and the questions of an archived section open read only, though their deadlines
    are still to come, and the course page tells it above its contents """
    close(section_id, minutes=60 * 24)
    archive(section_id)
    page.goto('/problem/CI0112/sum')
    editor_code(page)
    check_read_only(page, 'The section is archived')
    expect(page.locator('.material_dates')).to_have_attribute('data-state', 'soon')
    page.goto('/page/CI0112/quiz')
    expect(page.locator('#closed_notice')).to_contain_text('The section is archived')
    expect(page.locator('question-form button')).to_have_count(0)
    expect(page.locator('question-form input:enabled:not([type="hidden"])')).to_have_count(0)
    page.goto('/course/CI0112')
    expect(page.locator('.archive_notice')).to_be_visible()
    header, notice, table = (page.locator(selector).bounding_box() for selector in (
        '.course_details', '.archive_notice', 'table.contents'))
    assert header['y'] + header['height'] <= notice['y'] < table['y']

def test_deadline_passes_in_an_open_problem(page: Page, section_id):
    """ When the deadline passes while the student writes, the page tells it, and lets them read
    their code, and leave without asking to save it, which the server would reject. Monaco fails
    with the clock of Playwright, so the test sends the event of material-dates.js, which
    test_deadline_passes_in_an_open_page() checks """
    close(section_id, minutes=30)
    page.goto('/problem/CI0112/sum')
    set_editor_code(page, 'int main() { return 7; }')
    expect(page.locator('#save_button')).to_have_attribute('data-unsaved', 'true')
    expect(page.locator('#run_button')).to_be_enabled()
    expect(page.locator('#add_test')).to_be_enabled()
    expect(page.locator('#closed_notice')).to_be_hidden()
    expect(page.locator('.material_dates')).to_have_attribute('data-urgency', '5')
    page.locator('.material_dates').dispatch_event('materialclosed')
    check_read_only(page)
    assert editor_code(page) == 'int main() { return 7; }'
    page.locator('nav.materials a[href^="/course/"]').click()
    page.wait_for_url('**/course/CI0112**')

@needs_asciidoctor
def test_deadline_passes_in_an_open_page(page: Page, section_id):
    """ When the deadline of a page passes, its questions take no more answers """
    close(section_id, minutes=30)
    page.clock.install(time=datetime.datetime.now())
    page.goto('/page/CI0112/quiz')
    expect(page.locator('#closed_notice')).to_be_hidden()
    question = page.locator('#question_cursor_count')
    expect(question.get_by_role('button', name='Answer')).to_be_visible()
    expect(question.get_by_text('2 attempts left')).to_be_visible()
    pass_time(page, 32)
    expect(page.locator('#closed_notice')).to_contain_text(NOTICE)
    expect(page.locator('question-form button, question-form .attempts')).to_have_count(0)
    expect(page.locator('question-form input:enabled:not([type="hidden"])')).to_have_count(0)
    # The server, whose clock did not move, sends the page closed when its deadline passes
    close(section_id)
    page.reload()
    expect(page.locator('#closed_notice')).to_be_visible()
    expect(page.locator('question-form button')).to_have_count(0)

DOTS = "(cell) => getComputedStyle(cell.closest('tr')).backgroundImage.includes('radial-gradient')"
BACKGROUND = "(element) => getComputedStyle(element).backgroundColor"

def test_rows_of_the_contents(page: Page, section_id, professor, course_repo):
    """ The rows that closed have dots, and their names the color of the open ones, and the texts of
    the deadlines go from green to orange as they come, while the page is open too. No cell nor row
    changes its background """
    commit_dates(course_repo, { 'intro': { 'finish': 4 } })
    close(section_id, 'intro', minutes=60 * 24 * 30)
    close(section_id, 'sum')
    close(section_id, 'echo', minutes=60)
    close(section_id, 'picture', minutes=60 * 24 * 3)
    page.clock.install(time=datetime.datetime.now())
    page.goto('/course/CI0112')
    wait_for(page, '!document.querySelector("#contents_search").hidden')
    cells = page.locator('#contents_rows td.deadline')
    def looks() -> list:
        """ Return the state, urgency, and dots of the first rows: the unit and 3 problems """
        return [(cell.get_attribute('data-state'), cell.get_attribute('data-urgency'),
            cell.evaluate(DOTS)) for cell in cells.all()[:4]]
    assert looks() == [('open', '1', False), ('closed', None, True), ('soon', '5', False),
        ('open', '4', False)]
    colors = [cell.evaluate('(cell) => getComputedStyle(cell).color') for cell in cells.all()[:4]]
    assert len(set(colors)) == 4
    names = page.locator('#contents_rows tr[data-type="problem"] td.name a')
    assert len({ name.evaluate('(name) => getComputedStyle(name).color')
        for name in names.all() }) == 1
    backgrounds = [(cell.evaluate(BACKGROUND), cell.locator('..').evaluate(BACKGROUND))
        for cell in cells.all()]
    assert { cell for cell, _ in backgrounds } == {'rgba(0, 0, 0, 0)'}
    assert len({ row for _, row in backgrounds[1:] }) == 1
    pass_time(page, 60 * 24 + 5)
    assert looks() == [('open', '1', False), ('closed', None, True), ('closed', None, True),
        ('soon', '5', False)]
    page.context.clear_cookies()
    log_in(page, professor)
    page.goto(f'/course/CI0112?section={section_id}')
    expect(cells.nth(1)).to_have_attribute('data-state', 'closed')
    assert cells.nth(1).evaluate(DOTS)

def deadline_look(page: Page, material: str) -> dict:
    """ Return how the deadline of a material shows in the contents: its color, its weight, its
    icon, and the seconds of a cycle of its blinking, or None if it does not blink """
    row = page.locator('#contents_rows tr', has=page.locator(f'[data-material="{material}"]'))
    return row.locator('td.deadline .finish').evaluate("""(finish) => {
        const { color, fontWeight, animationName, animationDuration } = getComputedStyle(finish);
        return { color, weight: fontWeight, icon: getComputedStyle(finish, '::before').content,
          cycle: animationName === 'none' || !parseFloat(animationDuration) ? null
            : parseFloat(animationDuration) };
    }""")

@pytest.mark.parametrize('grade, blinks', [(None, True), (0, True), (67.49, True), (67.5, False),
    (100, False)])
def test_deadlines_of_the_last_days(page: Page, student, section_id, grade, blinks):
    """ The deadlines of the last two days are red, without an icon nor bold texts, so they are as
    wide as the others. In the last day, the ones of the problems that the student has not passed
    blink, faster each hour, but not the ones without points """
    close(section_id, 'sum', minutes=60 * 5 + 30)
    close(section_id, 'echo', minutes=60 * 5 + 30)
    close(section_id, 'picture', minutes=60 * 30 + 30)
    close(section_id, 'cursors', minutes=60 * 24 * 3)
    if grade is not None:
        with app.app_context():
            db.session.add(Progress(user_id=student.id, course='CI0112',
                section_code='2026b00001', evaluation='sum', grade=grade))
            db.session.commit()
    page.clock.install(time=datetime.datetime.now())
    page.mouse.move(0, 0)
    page.goto('/course/CI0112')
    expect(page.locator('.progress[data-material="sum"]')).to_have_attribute('data-graded', 'true')
    looks = { name: deadline_look(page, name) for name in ('sum', 'echo', 'picture', 'cursors') }
    assert { look['weight'] for look in looks.values() } == { '400' }
    assert { look['icon'] for look in looks.values() } == { 'none' }
    assert looks['sum']['color'] == looks['echo']['color'] == looks['picture']['color']
    assert looks['sum']['color'] != looks['cursors']['color']
    # From 4 seconds with 24 hours left to 1 second in the last hour
    assert looks['sum']['cycle'] == (1.625 if blinks else None)
    assert [looks[name]['cycle'] for name in ('echo', 'picture', 'cursors')] == [None] * 3
    pass_time(page, 60 * 5)
    assert deadline_look(page, 'sum')['cycle'] == (1 if blinks else None)
    pass_time(page, 60 * 10)
    assert deadline_look(page, 'picture')['cycle'] == 3.5
    closed = deadline_look(page, 'sum')
    assert closed['cycle'] is None and closed['icon'] == 'none'

def test_blinking_stops(page: Page, section_id):
    """ A deadline that blinks stays still while the pointer is over its row or the keyboard focuses
    it, and always for the users who ask their system to reduce motion. The unit of what the
    student has not passed blinks too, with the last of its deadlines """
    close(section_id, 'intro', minutes=60 * 12 + 30)
    page.mouse.move(0, 0)
    page.goto('/course/CI0112')
    row = page.locator('#contents_rows tr', has=page.locator('[data-material="sum"]'))
    expect(row.locator('.progress')).to_have_attribute('data-graded', 'true')
    assert deadline_look(page, 'sum')['cycle'] == 2.5
    unit = page.locator('tr[data-type="section"] td.deadline .finish')
    assert unit.evaluate('(finish) => getComputedStyle(finish).animationDuration') == '2.5s'
    row.hover()
    assert deadline_look(page, 'sum')['cycle'] is None
    page.mouse.move(0, 0)
    assert deadline_look(page, 'sum')['cycle'] == 2.5
    row.locator('td.name a').focus()
    assert deadline_look(page, 'sum')['cycle'] is None
    page.emulate_media(reduced_motion='reduce')
    assert deadline_look(page, 'picture')['cycle'] < 0.001

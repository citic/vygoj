""" Behavior of the pages in a browser, besides the problem page: the login, the sessions of the
user in the preferences, the trust of their computer, the notice of a session that ended, the
searches while typing and the filters of lists, the tabs and pages of the lists of courses of the
home page, the progress of a course, the pages of a course among its materials, the files of media
servers, the questions, fields, and matrices of pages, the confirmations of actions, the form of the
sections, the page of a section with the progress of its students, the enrollment with a password,
and the Repositories section of the home page """
import datetime
import io
import json
import re
import wave

import pytest
from playwright.sync_api import Page, Route, expect

import conftest
import support
from test_page_questions import FIELDS, QUIZ, commit_page
from test_problem_defaults import weighted_catalog
from browser.helpers import log_in, wait_for
from courses.course_section import CourseSection
from courses.repo_course import parse_courses
from courses.section_calendar import SectionCalendar
from db import db
from repos.student_repo import StudentRepo
from units.academic_unit import AcademicUnit
from units.institution_calendar import InstitutionCalendar, LessonBreak
from user_sessions import UserSession
from users import Progress, User

app = conftest.app

def user_status(username: str) -> str:
    """ Return the status of the user in the database """
    with app.app_context():
        return db.session.scalar(db.select(User.status).filter_by(username=username))

def test_login_and_logout(page: Page, student):
    """ The login form starts the session of the user, and the logout button ends it """
    page.goto('/')
    expect(page.locator('.site_header')).not_to_contain_text(student.username)
    log_in(page, student)
    page.goto('/user')
    expect(page.locator('#fullname')).to_have_value(student.fullname)
    page.click('#reject_button')
    page.wait_for_url('**/')
    page.goto('/user')
    expect(page.locator('#login_button')).to_be_visible()

def test_ending_another_session(page: Page, browser, browser_context_args, student):
    """ The preferences list the sessions of the user, with their times in the time of the
    browser, and end another one after asking, which goes to the login at its next request """
    context = browser.new_context(**browser_context_args)
    try:
        other = context.new_page()
        log_in(other, student)
        log_in(page, student)
        page.goto('/user')
        rows = page.locator('fieldset.sessions tbody tr')
        expect(rows).to_have_count(2)
        expect(rows.first).to_contain_text('this device')
        expect(rows.first.locator('time').first).not_to_contain_text('UTC')
        page.once('dialog', lambda dialog: dialog.dismiss())
        rows.nth(1).get_by_role('button').click()
        expect(rows).to_have_count(2)
        page.once('dialog', lambda dialog: dialog.accept())
        rows.nth(1).get_by_role('button').click()
        expect(rows).to_have_count(1)
        expect(page.locator('#end_other_sessions')).to_be_disabled()
        other.goto('/user')
        expect(other.locator('#login_button')).to_be_visible()
        expect(other.locator('.flash_messages')).to_contain_text('This session was ended')
    finally:
        context.close()

def session_cookie(page: Page) -> dict:
    """ Return the session cookie of the browser of the page """
    name = app.config['SESSION_COOKIE_NAME']
    return next(cookie for cookie in page.context.cookies() if cookie['name'] == name)

def test_trusting_this_computer(page: Page, student):
    """ The checkbox of the sessions in the preferences trusts the computer of the session when the
    user saves the preferences, and then the session cookie lasts after the browser closes """
    log_in(page, student)
    page.goto('/user')
    sessions = page.locator('fieldset.sessions')
    expect(page.locator('form.fieldset_columns > fieldset').last).to_have_class('sessions')
    assert sessions.bounding_box()['width'] == page.locator('form.fieldset_columns'
        ).bounding_box()['width']
    page.check('#trusted')
    assert session_cookie(page)['expires'] == -1
    page.click('#confirm_button')
    expect(page.locator('.flash_messages li', has_text='Preferences updated successfully.')
        ).to_be_visible()
    expect(page.locator('#trusted')).to_be_checked()
    expect(sessions.locator('tbody th')).to_contain_text('(this device, trusted)')
    assert session_cookie(page)['expires'] > 0
    page.uncheck('#trusted')
    page.click('#confirm_button')
    expect(page.locator('.flash_messages li', has_text='Preferences updated successfully.')
        ).to_be_visible()
    expect(page.locator('#trusted')).not_to_be_checked()
    assert session_cookie(page)['expires'] == -1

@pytest.mark.browser_errors
def test_notice_of_an_ended_session(page: Page, student, page_errors: list):
    """ A page tells the server that the user is active in it, and shows when the session ended
    for lack of activity (an answer 401, which the browser writes in the console), with a link to
    log in again that comes back to the page """
    log_in(page, student)
    page.goto('/user?tab=sessions')
    notice = page.locator('#session_ended')
    expect(notice).to_be_hidden()
    # A signal at every key, instead of one every few minutes
    page.evaluate("document.getElementById('session_ended').dataset.activityInterval = '0'")
    with page.expect_response('**/user/session/active') as response:
        page.keyboard.press('Shift')
    assert response.value.status == 204
    with app.app_context():
        idle = datetime.timedelta(minutes=app.config['SESSION_IDLE_MINUTES'] + 1)
        db.session.execute(db.update(UserSession)
            .values(last_active=datetime.datetime.now(datetime.timezone.utc) - idle))
        db.session.commit()
    with page.expect_response('**/user/session/active') as response:
        page.keyboard.press('Shift')
    assert response.value.status == 401
    expect(notice).to_be_visible()
    link = notice.get_by_role('link', name='Log in again')
    expect(link).to_have_attribute('href', re.compile(r'next=%2Fuser%3Ftab%3Dsessions$'))
    link.click()
    page.fill('#email', student.username)
    page.fill('#password', student.password)
    page.click('#login_button')
    page.wait_for_url('**/user?tab=sessions')
    expect(page.locator('#trusted')).to_be_visible()
    assert len(page_errors) == 1 and '401' in page_errors[0]

def test_link_of_a_problem_without_session(page: Page, student, course_repo):
    """ A student without session who opens the link of a problem logs in, and gets the problem
    (#184) """
    assert course_repo
    support.enroll(app, student, support.add_section(app))
    page.goto('/problem/CI0112/sum')
    expect(page.locator('.flash_messages')).to_contain_text('Log in to open this page.')
    page.fill('#email', student.username)
    page.fill('#password', student.password)
    page.click('#login_button')
    page.wait_for_url('**/problem/CI0112/sum')
    expect(page.locator('#run_button')).to_be_visible()

def test_wrong_password(page: Page, student):
    """ A wrong password stays in the login page with a message """
    page.goto('/user')
    page.fill('#email', student.username)
    page.fill('#password', 'wrong password')
    page.click('#login_button')
    expect(page.locator('.flash_messages')).to_contain_text('Invalid user or password')

def test_users_search_while_typing(page: Page, admin, make_user):
    """ The users page searches while the administrator types, without reloading the page """
    make_user('bob', fullname='Bob Li')
    make_user('carl')
    log_in(page, admin)
    page.goto('/admin/users')
    expect(page.locator('td.username')).to_have_count(3)
    page.evaluate('window.notReloaded = true')
    page.fill('.list_search input[type="search"]', 'bob')
    expect(page.locator('td.username')).to_have_text(['bob'])
    assert page.evaluate('window.notReloaded')
    page.click('.list_search .clear')
    expect(page.locator('td.username')).to_have_count(3)

def backgrounds(cells) -> list:
    """ Return the background colors of the cells of the locator """
    return cells.evaluate_all(
        '(cells) => cells.map((cell) => getComputedStyle(cell).backgroundColor)')

def test_colors_of_the_tables_of_data(page: Page, admin, make_user):
    """ The tables of data have the names of their columns on one background, and their rows,
    with their headers, alternate two others """
    make_user('bob')
    make_user('carl')
    log_in(page, admin)
    page.goto('/admin/users')
    table = page.locator('#user_table')
    expect(table.locator('td.username')).to_have_count(3)
    # Away from the rows, which a tint marks under the pointer
    page.mouse.move(0, 0)
    heads = set(backgrounds(table.locator('thead th')))
    rows = [set(backgrounds(table.locator(f'tbody > tr:nth-child({index}) > *')))
        for index in (1, 2, 3)]
    assert len(heads) == 1 and all(len(row) == 1 for row in rows)
    assert rows[0] == rows[2] and len(heads | rows[0] | rows[1]) == 3

def test_confirmation_before_suspending(page: Page, admin, make_user):
    """ Suspending a user asks for confirmation first """
    make_user('bob')
    log_in(page, admin)
    page.goto('/admin/users')
    suspend = page.locator('tr.user:has(td.username:text-is("bob")) button[title="Suspend"]')
    page.once('dialog', lambda dialog: dialog.dismiss())
    suspend.click()
    page.wait_for_load_state('networkidle')
    assert user_status('bob') == 'active'
    page.once('dialog', lambda dialog: dialog.accept())
    suspend.click()
    expect(page.locator('tr.user:has(td.username:text-is("bob"))')).to_have_attribute(
        'data-status', 'suspended')
    assert user_status('bob') == 'suspended'

def test_course_contents_filter(page: Page, professor, course_repo):
    """ The filter of the contents of a course keeps the rows that contain its words """
    assert course_repo
    log_in(page, professor)
    page.goto('/course/CI0112')
    sum_link = page.locator('a[href="/problem/CI0112/sum"]')
    echo_link = page.locator('a[href="/problem/CI0112/echo"]')
    expect(sum_link).to_be_visible()
    page.fill('form[aria-controls="contents_rows"] input[type="search"]', 'ECHO')
    expect(echo_link).to_be_visible()
    expect(sum_link).to_be_hidden()
    page.fill('form[aria-controls="contents_rows"] input[type="search"]', 'nothing like this')
    expect(page.locator('#contents_empty')).to_be_visible()

def test_course_progress_weighs_points(page: Page, student, course_repo):
    """ The course page sums the points of the problems of each section, and weighs the grade of
    each problem by its points in the progress of its sections and of the course, which shows in
    the total row and after the title of the column: half of the 3 points of sum are 38% of the 4
    points of the course. echo, without test cases, weighs nothing and shows no progress. What the
    student has not attempted shows a gray 0 (unattempted), not a red one: the course before any
    attempt, and picture after the one of sum """
    assert course_repo
    support.enroll(app, student, support.add_section(app))
    log_in(page, student)
    page.goto('/course/CI0112')
    section = page.locator('.contents tr[data-type="section"]')
    for progress in (page.locator('#course_progress'), page.locator('#exercises_progress'),
            section.locator('.progress')):
        expect(progress).to_have_text('0%')
        expect(progress).to_have_attribute('data-grade-level', 'unattempted')
    with app.app_context():
        db.session.add(Progress(user_id=student.id, course='CI0112', section_code='2026b00001',
            evaluation='sum', grade=50))
        db.session.commit()
    page.reload()
    expect(section.locator('.points')).to_have_text('4')
    expect(section.locator('.progress')).to_have_text('38%')
    expect(section.locator('.progress')).to_have_attribute('data-grade-level', 'failed')
    for progress in (page.locator('#course_progress'), page.locator('#exercises_progress')):
        expect(progress).to_have_text('38%')
        expect(progress).to_have_attribute('data-grade-level', 'failed')
    expect(page.locator('#course_points')).to_have_text('1.5/4')
    # The grade of the summary weighs the exercises by 40%, and the concepts, not assessed, by 60%
    expect(page.locator('#course_grade')).to_have_text('15%')
    expect(page.locator('.progress[data-material="sum"]')).to_have_text('50%')
    picture = page.locator('.progress[data-material="picture"]')
    expect(picture).to_have_text('0%')
    expect(picture).to_have_attribute('data-grade-level', 'unattempted')
    echo = page.locator('.progress[data-material="echo"]')
    expect(echo).to_have_text('—')
    expect(echo).to_have_attribute('data-graded', 'false')
    expect(echo).not_to_have_attribute('data-grade-level', re.compile('.'))

def test_course_progress_weighs_the_weights_of_the_course(page: Page, student, professor,
        make_user, course_repo):
    """ In a course that gives weights, the course page shows them in a column, with their sums, and
    the progress of the course page, of its grade, and of the page of the section weighs them
    instead of the points: sum weighs 1 and picture 4, so 50% and 100% are 90%, not 63% """
    weighted_catalog(course_repo, 1, 1, { 'intro/picture/vygoj.json': '{"weight": 4}' })
    section_id = taught_section(student, make_user)
    with app.app_context():
        db.session.execute(db.update(Progress).filter_by(user_id=student.id, evaluation='sum')
            .values(grade=50))
        db.session.commit()
    log_in(page, student)
    page.goto('/course/CI0112')
    expect(page.locator('.contents tr[data-type="section"] .weight')).to_have_text('5')
    expect(page.locator('#course_weight')).to_have_text('5')
    expect(page.locator('#course_points')).to_have_text('2.5/4')
    expect(page.locator('#course_progress')).to_have_text('90%')
    expect(page.locator('[data-component="exercises"] data')).to_have_text('90%')
    page.context.clear_cookies()
    log_in(page, professor)
    page.goto(f'/section/{section_id}')
    expect(page.locator('#exercises_table tfoot td').first).to_have_text('90.00')

def test_pages_of_a_course_among_its_materials(page: Page, student, course_repo):
    """ A student goes from a problem to the next material, a page with a video, and returns to
    the course, which shows the row of the page, inside its section even if it was collapsed """
    assert course_repo
    support.enroll(app, student, support.add_section(app))
    log_in(page, student)
    page.goto('/course/CI0112')
    page.click('.contents tr[data-type="section"] button')
    page.goto('/problem/CI0112/picture')
    page.click('.materials a[rel="next"]')
    page.wait_for_url('**/page/CI0112/cursors')
    expect(page.locator('.course_page h2')).to_have_text('Files and cursors')
    expect(page.locator('.course_page video')).to_have_attribute('src',
        f'/page/CI0112/cursors/files/cursor.mp4?commit={course_repo.head()}')
    expect(page.locator('.materials a[rel="next"]')).to_have_count(0)
    page.click('.materials a:not([rel])')
    page.wait_for_url('**/course/CI0112#cursors')
    row = page.locator('.contents tr:has(.progress[data-material="cursors"])')
    expect(row).to_be_visible()
    expect(row).to_be_in_viewport()
    expect(row.locator('.name a')).to_have_text('1.4 cursors')

def sound() -> bytes:
    """ Return a WAV file of a second of silence, which browsers play as audio and as video """
    file = io.BytesIO()
    with wave.Wave_write(file) as wav:
        wav.setnchannels(1)
        wav.setsampwidth(1)
        wav.setframerate(8000)
        wav.writeframes(b'\x80' * 8000)
    return file.getvalue()

def test_files_of_media_servers(page: Page, student, course_repo):
    """ The browser plays the videos and audio of the servers of MEDIA_HOSTS, and shows their
    images: the CSP of the pages lets them, and the Cross-Origin-Embedder-Policy header too, though
    those servers do not send CORS nor Cross-Origin-Resource-Policy. The subtitles are of the repo.
    Files of other sites are not even asked for """
    server, asked = 'https://files.media.invalid', []
    def answer(route: Route):
        asked.append(route.request.url)
        if route.request.url.endswith('.svg'):
            route.fulfill(content_type='image/svg+xml',
                body='<svg xmlns="http://www.w3.org/2000/svg" width="40" height="30"/>')
        else:
            route.fulfill(content_type='audio/wav', body=sound())
    page.context.route(re.compile(r'^https?://([a-z.]+\.invalid|example\.com)/'), answer)
    course_repo.commit({ 'intro/picture/problem.html': '<h1>Picture</h1>'
        f'<video src="{server}/a.wav"><track src="a.vtt" srclang="en" default></video>'
        f'<audio src="{server}/b.wav"></audio><img src="{server}/c.svg" alt="c">'
        '<video src="https://example.com/d.wav"></video>',
        'intro/picture/a.vtt': 'WEBVTT\n\n00:00.000 --> 00:01.000\nHello\n' })
    support.enroll(app, student, support.add_section(app))
    log_in(page, student)
    page.goto('/problem/CI0112/picture')
    for selector in ('video', 'audio'):
        element = f"document.querySelector('.statement {selector}')"
        wait_for(page, f'{element}.readyState >= HTMLMediaElement.HAVE_METADATA')
        assert page.evaluate(f'{element}.duration') == 1
    wait_for(page, "document.querySelector('.statement track').track.cues?.length === 1")
    wait_for(page, "document.querySelector('.statement img').naturalWidth === 40")
    expect(page.locator('.statement video').nth(0)).to_be_visible()
    expect(page.locator('.statement video').nth(1)).to_be_hidden()
    assert { url.rsplit('/', 1)[1] for url in asked } == { 'a.wav', 'b.wav', 'c.svg' }

def test_questions_of_a_page(page: Page, student, course_repo):
    """ A student answers a question of a page without leaving it: a wrong option is marked and
    disabled with its explanation, and the right one closes the question, whose explanation
    appears, and updates the points of the page. The video of the page stays where it was """
    commit_page(course_repo, 'quiz', QUIZ)
    support.enroll(app, student, support.add_section(app))
    log_in(page, student)
    page.goto('/page/CI0112/quiz')
    question = page.locator('#question_cursor_count')
    expect(page.locator('#page_points')).to_have_text('0/5 points')
    page.evaluate('document.body.dataset.marker = "kept"')
    question.get_by_label('One').check()
    question.get_by_role('button', name='Answer').click()
    wrong = question.locator('li[data-status="wrong"]')
    expect(wrong).to_contain_text('One')
    expect(wrong.get_by_label('One')).to_be_disabled()
    expect(question).to_contain_text('A file may be opened to read and write at once.')
    expect(question.locator('.attempts')).to_have_text('1 attempt left')
    question.get_by_label('Two').check()
    question.get_by_role('button', name='Answer').click()
    expect(question).to_have_attribute('data-status', 'solved')
    expect(question.locator('li[data-status="right"]')).to_contain_text('Two')
    expect(question).to_contain_text('A file has a cursor for reading and another for writing.')
    expect(question.get_by_role('button', name='Answer')).to_have_count(0)
    expect(page.locator('#page_points')).to_have_text('1/5 points')
    # The page was not loaded again
    expect(page.locator('body')).to_have_attribute('data-marker', 'kept')

def test_fields_of_a_question(page: Page, student, course_repo):
    """ A student fills in the fields of a question: the browser asks for a number in a number
    field, a wrong number stays editable and red, and a text similar to a right one is locked,
    dark blue, with its similarity, until the right number solves the question """
    commit_page(course_repo, 'fields', FIELDS)
    support.enroll(app, student, support.add_section(app))
    log_in(page, student)
    page.goto('/page/CI0112/fields')
    question = page.locator('#question_cursor')
    after = question.locator('input[name="answer:after"]')
    function = question.locator('input[name="answer:function"]')
    after.fill('nine')
    function.fill('rewnd')
    question.get_by_role('button', name='Answer').click()
    assert after.evaluate('input => input.validity.patternMismatch')
    expect(question.locator('.attempts')).to_have_text('3 attempts left')
    after.fill('9')
    question.get_by_role('button', name='Answer').click()
    expect(question.locator('.field[data-status="wrong"] input')).to_have_value('9')
    expect(question.locator('.field[data-status="wrong"] input')).to_be_enabled()
    similar = question.locator('.field[data-status="similar"]')
    expect(similar.locator('input')).to_have_value('rewnd')
    expect(similar.locator('input')).to_be_disabled()
    expect(similar.locator('.similarity')).to_have_text('90%')
    question.locator('input[name="answer:after"]').fill('8,0')
    question.get_by_role('button', name='Answer').click()
    expect(question).to_have_attribute('data-status', 'solved')
    expect(question.locator('.field[data-status="right"] input')).to_have_value('8.0')

# A matrix of six categories that do not wrap, which a phone cannot show as a table
SCALE = '''= Scale

[questions,attempts=2]
****
[[complexity]]
Which is the complexity of each algorithm?

- ( ) O(1)
- ( ) O(log(n))
- ( ) O(n)
- ( ) O(n·log(n))
- ( ) O(n²)
- ( ) O(2ⁿ)

[items]
- (2) Binary search [[search]]
- (4) Merge sort [[sort]]
****
'''

def test_matrices_of_a_question(page: Page, student, course_repo):
    """ A matrix is a table when it fits its question, or else a list of single choices, each item
    with its categories below it, e.g. in a phone, also after an answer. A failed attempt tells
    how many items are right, without marking them """
    commit_page(course_repo, 'scale', SCALE)
    support.enroll(app, student, support.add_section(app))
    log_in(page, student)
    page.goto('/page/CI0112/scale')
    question = page.locator('#question_complexity')
    matrix = question.locator('table.matrix')
    expect(matrix).to_have_attribute('data-layout', 'table')
    expect(matrix.locator('thead')).to_be_visible()
    page.set_viewport_size({ 'width': 320, 'height': 640 })
    expect(matrix).to_have_attribute('data-layout', 'list')
    expect(matrix.locator('thead')).to_be_hidden()
    rows = matrix.locator('tbody tr')
    rows.nth(0).get_by_label('O(log(n))').check()
    rows.nth(1).get_by_label('O(n²)').check()
    question.get_by_role('button', name='Answer').click()
    expect(question.locator('.right_count')).to_have_text('1 of 2 items are right.')
    expect(question.locator('tr[data-status]')).to_have_count(0)
    expect(question.locator('table.matrix')).to_have_attribute('data-layout', 'list')
    page.set_viewport_size({ 'width': 1280, 'height': 720 })
    expect(question.locator('table.matrix')).to_have_attribute('data-layout', 'table')

def test_lists_of_courses_filter(page: Page, student, course_repo):
    """ The search of the lists of courses of the home page keeps the courses of the selected list
    that contain its words, or says that none does """
    assert course_repo
    support.add_section(app)
    log_in(page, student)
    page.goto('/')
    available = page.locator('#available_courses')
    expect(available.locator('.course_list > li').first).to_be_visible()
    page.fill('#courses_search', 'programming')
    expect(available.locator('.course_list > li').first).to_be_visible()
    page.fill('#courses_search', 'chemistry')
    expect(available.locator('.course_list > li').first).to_be_hidden()
    expect(available.locator(':scope > .empty')).to_be_visible()

def test_lists_of_courses_tabs(page: Page, student, course_repo):
    """ The home page shows the list of courses of the selected tab: the first one with courses,
    the one of the URL, or the last one that the user chose. The search shows only for lists with
    courses, and a course with few sections shows them all, without a search of its own """
    assert course_repo
    support.add_section(app)
    log_in(page, student)
    page.goto('/')
    expect(page.locator('#available_courses')).to_be_visible()
    expect(page.locator('#enrolled_courses')).to_be_hidden()
    expect(page.locator('#available_courses .sections .list_search')).to_have_count(0)
    page.click('#enrolled_courses_tab')
    expect(page.locator('#enrolled_courses')).to_be_visible()
    expect(page.locator('#available_courses')).to_be_hidden()
    expect(page.locator('#courses_search')).to_be_hidden()
    expect(page).to_have_url(re.compile(r'/#enrolled_courses$'))
    page.goto('/')
    expect(page.locator('#enrolled_courses')).to_be_visible()
    page.goto('/#available_courses')
    expect(page.locator('#available_courses')).to_be_visible()
    expect(page.locator('#courses_search')).to_be_visible()

def catalog_files(count: int) -> dict:
    """ Return the files of the sample repo with count courses more, CI0201, CI0202... """
    catalog = dict(support.SAMPLE_CATALOG)
    for number in range(1, count + 1):
        catalog[f'course{number}'] = { 'type': 'course', 'name': f'CI02{number:02d}',
            'title': f'Course {number}', 'description': 'A course of the tests',
            'languages': ['c'], 'contents': [] }
    return { **support.SAMPLE_FILES, 'vygoj.json': json.dumps(catalog) }

def test_lists_of_courses_in_pages(page: Page, professor, student, make_repo):
    """ A list of courses shows ten of them at a time, and its search looks into every page """
    make_repo(professor, catalog_files(11))
    for name in ['CI0112'] + [f'CI02{number:02d}' for number in range(1, 12)]:
        support.add_section(app, name)
    log_in(page, student)
    page.goto('/')
    available = page.locator('#available_courses')
    pages = available.locator(':scope > .list_pages')
    expect(available.locator('.course_list > li')).to_have_count(12)
    expect(available.locator('.course_list > li:visible')).to_have_count(10)
    expect(pages).to_contain_text('Showing 1 to 10 of 12')
    expect(pages.locator('.previous')).to_be_disabled()
    pages.locator('.next').click()
    expect(available.locator('.course_list > li:visible')).to_have_count(2)
    expect(pages).to_contain_text('Page 2 of 2')
    expect(pages.locator('.next')).to_be_disabled()
    page.fill('#courses_search', 'ci0201')
    expect(available.locator('.course_list > li:visible')).to_have_count(1)
    expect(pages).to_be_hidden()

def test_sections_of_a_course_in_pages(page: Page, student, course_repo):
    """ A course with more than ten sections shows ten of them at a time, with a search of its
    sections """
    assert course_repo
    for number in range(1, 13):
        support.add_section(app, number=number)
    log_in(page, student)
    page.goto('/')
    sections = page.locator('#available_courses .sections')
    rows = sections.locator('tbody > tr:visible')
    expect(rows).to_have_count(10)
    sections.locator('.list_pages .next').click()
    expect(rows).to_have_count(2)
    search = sections.locator('input[type="search"]')
    search.fill('007')
    expect(rows).to_have_count(1)
    expect(rows.first.locator('.number')).to_have_text('007')
    search.fill('chemistry')
    expect(rows).to_have_count(0)
    expect(sections.locator(':scope > .empty')).to_be_visible()

def test_section_form(page: Page, professor, course_repo):
    """ The form of a section suggests the weeks of each duration, estimates the dates, pads the
    numbers, needs a method of enrollment, and remembers its values for the next section """
    assert course_repo
    log_in(page, professor)
    page.goto('/course/CI0112/section/new')
    page.select_option('#duration', 'quarter')
    expect(page.locator('#weeks')).to_have_value('12')
    page.fill('#start_date', '2026-08-10')
    page.locator('#start_date').dispatch_event('change')
    start = datetime.date(2026, 8, 10)
    # The Saturday of the week 12, counting the week of the start date, a Monday
    expect(page.locator('#end_date')).to_have_value('2026-10-31')
    expect(page.locator('.skipped_weeks')).to_be_hidden()
    expect(page.locator('#archive_date')).to_have_value(str(start + datetime.timedelta(weeks=24)))
    page.fill('#number', '3 5')
    page.locator('#number').blur()
    expect(page.locator('#number')).to_have_value('003 005')
    save = page.locator('#section_form input[type="submit"]')
    page.uncheck('#self_enroll')
    expect(save).to_be_disabled()
    page.check('#manual_enroll')
    expect(save).to_be_enabled()
    save.click()
    page.wait_for_url('**/#taught_courses')
    expect(page.locator('#taught_courses')).to_be_visible()
    with app.app_context():
        numbers = db.session.scalars(db.select(CourseSection.number)).all()
    assert sorted(numbers) == [3, 5]
    page.goto('/course/CI0112/section/new')
    expect(page.locator('#number')).to_have_value('006')
    expect(page.locator('#duration')).to_have_value('quarter')

def test_section_form_skips_weeks_without_lessons(page: Page, professor, course_repo):
    """ The end date that the form estimates skips the weeks without lessons of the chosen
    institution, and the form names them and the holidays, until the professor writes another
    end date. The calendar of a section counts the same weeks """
    assert course_repo
    ucr = support.add_unit(app, 'Universidad de Costa Rica', skips_holy_week=True)
    una = support.add_unit(app, 'Universidad Nacional')
    def day(text: str) -> datetime.date:
        return datetime.date.fromisoformat(text)
    with app.app_context():
        db.session.add_all(LessonBreak(institution_id=ucr, name=name, first_day=day(first),
            last_day=day(last), yearly=yearly) for name, first, last, yearly in (
            ('Vacations', '2026-06-29', '2026-07-10', True),
            ('New year', '2026-12-21', '2027-01-09', True),
            ('Strike', '2027-08-16', '2027-08-18', False),
            ('Labor day', '2020-05-01', '2020-05-01', True)))
        db.session.commit()
    log_in(page, professor)
    page.goto('/course/CI0112/section/new')
    end = page.locator('#end_date')
    skipped, holidays = page.locator('.skipped_weeks'), page.locator('.holidays')
    course = parse_courses({ 'course': support.SAMPLE_CATALOG['progra1'] }, '/repo')[0]['CI0112']
    def estimate(start: str, weeks: str) -> str:
        """ Return the estimated end, which has the weeks for the calendar of the section too """
        page.fill('#weeks', weeks)
        page.fill('#start_date', start)
        page.locator('#start_date').dispatch_event('change')
        text = end.input_value()
        with app.app_context():
            institution = db.session.get(AcademicUnit,
                int(page.locator('#institution_id').input_value() or 0))
            calendar = SectionCalendar(day(start), None, course,
                InstitutionCalendar.of_unit(institution))
            assert calendar.teaching_weeks(day(text)) == int(weeks)
            assert calendar.teaching_week(int(weeks) - 1) == day(text) - datetime.timedelta(days=6)
        return text
    # Without an institution, no week is skipped
    assert estimate('2027-03-08', '16') == '2027-06-26'
    expect(skipped).to_be_hidden()
    page.select_option('#institution_id', str(ucr))
    expect(end).to_have_value('2027-07-17')
    expect(skipped).to_have_text(re.compile(r'institution: Holy Week \(2027-03-21 – 2027-03-27\), '
        r'Vacations \(2027-06-27 – 2027-07-10\)$'))
    expect(holidays).to_have_text(re.compile(r'contents: Labor day \(2027-05-01\)$'))
    page.select_option('#institution_id', str(una))
    expect(end).to_have_value('2027-06-26')
    expect(holidays).to_be_hidden()
    page.select_option('#institution_id', str(ucr))
    # The weeks of the end of a year, and a strike that leaves four days of its week
    assert estimate('2027-08-09', '20') == '2028-01-15'
    expect(skipped).to_have_text(re.compile(r'institution: New year \(2027-12-19 – 2028-01-08\)$'))
    expect(holidays).to_have_text(re.compile(
        r'contents: Strike \(2027-08-16 – 2027-08-18\), New year \(2028-01-09\)$'))
    assert estimate('2027-03-08', '40') == '2028-01-22'
    end.fill('2027-06-24')
    expect(skipped).to_be_hidden()
    expect(holidays).to_have_text(re.compile(r'contents: Labor day \(2027-05-01\)$'))
    page.fill('#weeks', '4')
    page.locator('#weeks').dispatch_event('change')
    page.locator('#section_form .estimate').click()
    expect(end).to_have_value('2027-04-10')

def taught_section(student, make_user) -> int:
    """ Add a section of the sample course with two students and their grades: ann has 57.5 in sum
    (3 points) and 100 in picture (1 point), and bob 100 in sum, and return its id """
    section_id = support.add_section(app)
    bob = make_user('bob', fullname='Bob Brown')
    for user in (student, bob):
        support.enroll(app, user, section_id)
    with app.app_context():
        db.session.add_all(Progress(user_id=user.id, course='CI0112', section_code='2026b00001',
            evaluation=evaluation, grade=grade) for user, evaluation, grade in (
            (student, 'sum', 57.5), (student, 'picture', 100), (bob, 'sum', 100)))
        db.session.commit()
    return section_id

def test_section_page_from_the_home_page(page: Page, professor, student, make_user,
        course_repo):
    """ A row of a taught section of the home page opens the Exercises tab of the page of the
    section, and its Edit icon the Settings tab, with the form of the section. The tab that the
    professor chooses goes to the URL, also Assessment """
    assert course_repo
    section_id = taught_section(student, make_user)
    log_in(page, professor)
    page.goto('/#taught_courses')
    row = page.locator('#taught_courses .sections tbody tr')
    # The link of the row covers its cells, so the click on the period goes to the link
    row.locator('.period').click(force=True)
    page.wait_for_url(f'**/section/{section_id}')
    expect(page.locator('#exercises')).to_be_visible()
    expect(page.locator('#settings')).to_be_hidden()
    expect(page.locator('.summary .total dt')).to_have_text('Average of 2 students')
    page.go_back()
    row.locator('.edit').click()
    page.wait_for_url(f'**/section/{section_id}#settings')
    expect(page.locator('#settings #section_form')).to_be_visible()
    expect(page.locator('#exercises')).to_be_hidden()
    page.click('#assessment_tab')
    expect(page.locator('#assessment_form')).to_be_visible()
    expect(page.locator('#section_form')).to_be_hidden()
    assert page.url.endswith(f'/section/{section_id}#assessment')
    page.click('#exercises_tab')
    expect(page.locator('#exercises')).to_be_visible()
    assert page.url.endswith(f'/section/{section_id}#exercises')
    page.click('#settings_tab')
    expect(page.locator('#section_form')).to_be_visible()
    assert page.url.endswith(f'/section/{section_id}#settings')
    page.goto(f'/section/{section_id}#assessment')
    page.reload()
    expect(page.locator('#assessment_form')).to_be_visible()

def test_password_of_a_section(page: Page, professor, course_repo):
    """ The Settings of a section have its password as dots, which a button shows. Cancel asks
    before it loses a new password, and an empty field removes the password when it is saved """
    assert course_repo
    section_id = support.add_section(app, password='loops',
        start_date=datetime.date(2026, 8, 10))
    log_in(page, professor)
    page.goto(f'/section/{section_id}#settings')
    password = page.locator('#password')
    expect(password).to_have_value('loops')
    expect(password).to_have_attribute('type', 'password')
    expect(page.locator('.copy_password')).to_be_enabled()
    page.click('.show_password')
    expect(password).to_have_attribute('type', 'text')
    password.fill('')
    expect(page.locator('.copy_password')).to_be_disabled()
    questions = []
    def dismiss(dialog):
        questions.append(dialog.message)
        dialog.dismiss()
    page.once('dialog', dismiss)
    page.click('#section_form .cancel')
    assert len(questions) == 1
    expect(password).to_have_value('')
    page.click('#section_form input[type="submit"]')
    page.wait_for_url('**/#taught_courses')
    with app.app_context():
        assert db.session.get(CourseSection, section_id).password is None

def test_progress_of_the_students_of_a_section(page: Page, professor, student, make_user,
        course_repo):
    """ The table of the progress of a section has the contents in the rows, which are more than
    the students, with the grades in the colors of their levels, empty where a student has not
    attempted an exercise; the unit and the total weigh the grades by points, the total is the
    points earned of all the points, not the average of the grades, and the averages count only
    the students who attempted each content, and the names of the students link to their pages.
    The totals and averages have two decimals:
    (57.5 × 3 + 100) / 4 = 68.125 for ann, 75 for bob, 71.5625 in average, and 100 for picture,
    which only ann attempted.
    Lines separate every column. The first and last rows share the background of the headers,
    and the rows between them, with their headers and averages, alternate two others """
    assert course_repo
    section_id = taught_section(student, make_user)
    log_in(page, professor)
    page.goto(f'/section/{section_id}')
    table = page.locator('#exercises_table')
    expect(table).to_have_attribute('data-rows', 'contents')
    # The columns are as wide as the longest username: the full name shows where it fits. The
    # names link to the pages of the students
    expect(table.locator('thead th[scope="col"] .label')).to_have_text(['Ann', 'bob'])
    expect(table.locator('thead th[scope="col"] a.label').first).to_have_attribute('href',
        f'/section/{section_id}/student/{student.id}#exercises')
    rows = table.locator('tbody tr')
    expect(rows.locator('th')).to_have_text(['1 Introduction', '1.1 Sum of two numbers',
        '1.3 Picture'])
    expect(rows.nth(0).locator('td')).to_have_text(['68', '75', '71.56'])
    expect(rows.nth(1).locator('td')).to_have_text(['58', '100', '78.75'])
    expect(rows.nth(2).locator('td')).to_have_text(['100', '', '100.00'])
    totals = table.locator('tfoot td')
    expect(totals).to_have_text(['68.13', '75.00', '71.56'])
    expect(rows.nth(1).locator('td').nth(0)).to_have_attribute('data-grade-level', 'borderline')
    expect(rows.nth(1).locator('td').nth(1)).to_have_attribute('data-grade-level', 'complete')
    expect(rows.nth(0).locator('td').nth(0)).to_have_attribute('data-grade-level', 'passed')
    expect(rows.nth(2).locator('td').nth(1)).not_to_have_attribute('data-grade-level',
        re.compile('.'))
    expect(totals.first).to_have_class('total')
    expect(rows.locator('td.average')).to_have_class(['average', 'average', 'average'])
    heads = set(backgrounds(table.locator(':is(thead, tfoot) :is(th, td)')))
    cells = [set(backgrounds(rows.nth(index).locator('th, td'))) for index in range(3)]
    assert len(heads) == 1 and all(len(row) == 1 for row in cells)
    assert cells[0] == cells[2] and len(heads | cells[0] | cells[1]) == 3
    lines = rows.nth(1).locator(':is(th, td)').evaluate_all(
        'cells => cells.map((cell) => getComputedStyle(cell).borderInlineEndWidth)')
    assert lines == ['1px', '1px', '1px', '0px']

def test_progress_of_students_without_attempts(page: Page, professor, student, make_user,
        course_repo):
    """ A student of a section who has attempted nothing has empty cells in the table of the
    progress, and a gray 0 (unattempted) of total, which the average of the totals leaves out, as
    the averages of the contents leave out the students who did not attempt them """
    assert course_repo
    section_id = taught_section(student, make_user)
    support.enroll(app, make_user('carl'), section_id)
    log_in(page, professor)
    page.goto(f'/section/{section_id}')
    table = page.locator('#exercises_table')
    expect(table).to_have_attribute('data-rows', 'contents')
    rows = table.locator('tbody tr')
    expect(rows.nth(0).locator('td')).to_have_text(['68', '75', '', '71.56'])
    expect(rows.nth(1).locator('td')).to_have_text(['58', '100', '', '78.75'])
    expect(rows.nth(2).locator('td')).to_have_text(['100', '', '', '100.00'])
    totals = table.locator('tfoot td')
    expect(totals).to_have_text(['68.13', '75.00', '0.00', '71.56'])
    expect(totals.nth(2)).to_have_attribute('data-grade-level', 'unattempted')
    expect(totals.nth(3)).to_have_attribute('data-grade-level', 'passed')
    gray = totals.nth(2).evaluate('(cell) => getComputedStyle(cell).color')
    assert gray not in (totals.nth(0).evaluate('(cell) => getComputedStyle(cell).color'),
        totals.nth(1).evaluate('(cell) => getComputedStyle(cell).color'))

def test_total_row_of_the_contents_sticks(page: Page, student, course_repo):
    """ The total row of the contents of a course stays at the bottom of the window while the page
    scrolls, over the rows, as their headers at its top, and the links that the keyboard focuses
    are not under them """
    assert course_repo
    support.enroll(app, student, support.add_section(app))
    log_in(page, student)
    page.goto('/course/CI0112')
    expect(page.locator('#course_progress')).to_have_text('0%')
    head, total = page.locator('.contents thead'), page.locator('.contents tfoot')
    # A window that ends after the first rows
    height = round(page.locator('#contents_rows').bounding_box()['y']) + 100
    page.set_viewport_size({ 'width': page.viewport_size['width'], 'height': height })
    def bottom() -> float:
        """ Return where the total row ends in the window """
        box = total.bounding_box()
        return box['y'] + box['height']
    assert abs(bottom() - height) <= 1
    assert total.locator('th').evaluate("""(cell) => {
        const { x, y, height } = cell.getBoundingClientRect();
        return document.elementFromPoint(x + 5, y + height / 2) === cell
            && getComputedStyle(cell).backgroundColor !== 'rgba(0, 0, 0, 0)';
    }""")
    links = page.locator('#contents_rows td.name a')
    for index in (*range(links.count()), *reversed(range(links.count()))):
        links.nth(index).focus()
        box = links.nth(index).bounding_box()
        assert box['y'] + box['height'] <= total.bounding_box()['y'] + 1, index
        top = head.bounding_box()
        assert box['y'] >= top['y'] + top['height'] - 1, index
    # The end of the table, where the total row is below the last one
    page.evaluate("window.scrollTo({ top: document.body.scrollHeight, behavior: 'instant' })")
    last = page.locator('#contents_rows tr').last.bounding_box()
    assert abs(total.bounding_box()['y'] - last['y'] - last['height']) <= 1

def test_the_page_scrolls_the_progress_of_a_section(page: Page, professor, student, make_user,
        course_repo):
    """ The table of the progress of a section is as high as its rows, without a scroll bar of
    its own: the page scrolls it, while the headers of its columns stay at the top of the window,
    and its last row at the bottom """
    assert course_repo
    section_id = taught_section(student, make_user)
    log_in(page, professor)
    page.goto(f'/section/{section_id}')
    table = page.locator('#exercises_table')
    expect(table.locator('tfoot td').first).to_have_text('68.13')
    frame = page.locator('#exercises_frame')
    assert frame.evaluate('(frame) => frame.scrollHeight <= frame.clientHeight')
    # A window that ends below the headers of the columns, above the last row, which sticks to
    # its bottom
    top = round(table.bounding_box()['y'])
    width = page.viewport_size['width']
    page.set_viewport_size({ 'width': width, 'height': top + 60 })
    box = table.locator('tfoot th').bounding_box()
    assert abs(box['y'] + box['height'] - (top + 60)) <= 1
    # A short window, scrolled below the top of the table, whose headers stick to its top
    page.set_viewport_size({ 'width': width, 'height': 120 })
    page.evaluate(f"window.scrollTo({{ top: {top + 40}, behavior: 'instant' }})")
    assert page.evaluate('window.scrollY') == top + 40
    assert abs(table.locator('thead th').first.bounding_box()['y']) <= 1

def test_a_wide_progress_of_a_section_scrolls_sideways(page: Page, professor, student, make_user,
        course_repo):
    """ A table of the progress of a section wider than the page scrolls sideways in its frame,
    without widening the page, while the headers of its rows stick to the start of the frame and
    the ones of its columns to the top of the window (in Chromium). In a wide window, the frame
    does not scroll """
    assert course_repo
    section_id = taught_section(student, make_user)
    log_in(page, professor)
    page.set_viewport_size({ 'width': 420, 'height': 120 })
    page.goto(f'/section/{section_id}')
    table = page.locator('#exercises_table')
    frame = page.locator('#exercises_frame')
    expect(page.locator('#exercises_frame[data-wide]')).to_have_count(1)
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
    frame.evaluate('(frame) => { frame.scrollLeft = frame.scrollWidth; }')
    assert frame.evaluate('(frame) => frame.scrollLeft') > 0
    start = frame.bounding_box()['x']
    assert abs(table.locator('tbody th').first.bounding_box()['x'] - start) <= 1
    top = round(table.bounding_box()['y'])
    page.evaluate(f"window.scrollTo({{ top: {top + 40}, behavior: 'instant' }})")
    assert page.evaluate('window.scrollY') == top + 40
    assert abs(table.locator('thead th').first.bounding_box()['y']) <= 1
    page.set_viewport_size({ 'width': 1280, 'height': 720 })
    expect(page.locator('#exercises_frame[data-wide]')).to_have_count(0)

def test_transpose_and_filter_the_progress_of_a_section(page: Page, professor, student,
        make_user, course_repo):
    """ The button of the corner puts the students in the rows, which the page remembers. The
    headers of the columns show the numbers of the contents, and their titles when the professor
    widens them. The search filters the students and the contents where its words are found, or
    only the kind of its field """
    assert course_repo
    section_id = taught_section(student, make_user)
    log_in(page, professor)
    page.goto(f'/section/{section_id}')
    table = page.locator('#exercises_table')
    table.locator('.transpose').click()
    expect(table).to_have_attribute('data-rows', 'students')
    expect(table.locator('.transpose')).to_be_focused()
    page.reload()
    expect(table).to_have_attribute('data-rows', 'students')
    expect(table.locator('tbody th')).to_have_text(['Ann', 'Bob Brown'])
    labels = table.locator('thead th[scope="col"] .label')
    expect(labels).to_have_text(['1', '1.1', '1.3'])
    expect(table.locator('tfoot td')).to_have_text(['71.56', '78.75', '100.00', '71.56'])
    expect(table.locator('tbody td.total')).to_have_text(['68.13', '75.00'])
    resizer = table.locator('thead th .resizer').first
    resizer.focus()
    page.keyboard.press('End')
    expect(labels.nth(1)).to_have_text('1.1 Sum of two numbers')
    page.keyboard.press('Home')
    expect(labels.nth(1)).to_have_text('1.1')
    search = page.locator('#exercises input[type="search"]')
    rows = table.locator('tbody tr')
    search.fill('bob')
    expect(rows.filter(visible=True).locator('th')).to_have_text(['Bob Brown'])
    expect(labels.filter(visible=True)).to_have_count(3)
    search.fill('pict')
    expect(rows.filter(visible=True)).to_have_count(2)
    expect(labels.filter(visible=True)).to_have_text(['1', '1.3'])
    search.fill('exercise:ann')
    expect(page.locator('#exercises_empty')).to_be_visible()
    expect(page.locator('#exercises_frame')).to_be_hidden()
    search.fill('student:ann 1.1')
    expect(rows.filter(visible=True).locator('th')).to_have_text(['Ann'])
    expect(labels.filter(visible=True)).to_have_text(['1', '1.1'])

def test_enroll_with_password(page: Page, student, course_repo):
    """ The password of a section shows when the student presses Enroll the first time, and the
    second time enrolls them """
    assert course_repo
    support.add_section(app, password='the password')
    log_in(page, student)
    page.goto('/')
    form = page.locator('#available_courses form.enroll')
    expect(form.locator('input.password')).to_be_hidden()
    form.locator('button[type="submit"]').click()
    expect(form.locator('input.password')).to_be_visible()
    form.locator('input.password').fill('the password')
    form.locator('button[type="submit"]').click()
    page.wait_for_url('**/#enrolled_courses')
    expect(page.locator('#enrolled_courses')).to_be_visible()
    expect(page.locator('#enrolled_courses')).to_contain_text('CI0112')

def test_repositories_section(page: Page, student):
    """ The Repositories section shows the SSH key of the user, and sets the origin of their
    student repo """
    log_in(page, student)
    page.goto('/')
    expect(page.locator('#repo_key')).to_have_value(re.compile('^ssh-ed25519 '))
    expect(page.locator('#set_origin')).to_be_disabled()
    page.fill('#repo_origin', 'git@github.com:ann/solutions.git')
    expect(page.locator('#set_origin')).to_be_enabled()
    with page.expect_response('**/user/repo/origin') as response:
        page.click('#set_origin')
    assert response.value.ok
    expect(page.locator('#set_origin')).to_be_disabled()
    with app.app_context():
        assert StudentRepo(student.username).origin() == 'git@github.com:ann/solutions.git'

def test_repositories_of_a_professor_in_tabs(page: Page, professor, student):
    """ A professor sees their student repo and their professor repos in tabs, which remember the
    one chosen last; a student sees only their student repo, without tabs """
    log_in(page, professor)
    page.goto('/')
    expect(page.locator('#ssh_key')).to_be_visible()
    expect(page.locator('#student_repo')).to_be_visible()
    expect(page.locator('#professor_repos')).to_be_hidden()
    page.click('#professor_repos_tab')
    expect(page.locator('#professor_repos')).to_be_visible()
    expect(page.locator('#student_repo')).to_be_hidden()
    page.reload()
    expect(page.locator('#professor_repos')).to_be_visible()
    expect(page.locator('#professor_repos_tab')).to_have_attribute('aria-selected', 'true')
    page.context.clear_cookies()
    log_in(page, student)
    page.goto('/')
    expect(page.locator('#repositories tab-control')).to_have_count(0)
    expect(page.locator('#student_repo')).to_be_visible()
    expect(page.locator('#student_repo h3')).to_have_text('Student repository')

def test_selected_tab_keeps_its_border_under_the_pointer(page: Page, professor):
    """ The tabs of the lists of courses and of the repos hide their border under the pointer,
    but the selected one keeps it, open to its panel """
    log_in(page, professor)
    page.goto('/')
    for tabs in ('#course_lists', '#repositories'):
        tab = f'{tabs} [role="tab"][aria-selected="true"]'
        page.hover(tab)
        color = page.eval_on_selector(tab, 'tab => getComputedStyle(tab).borderTopColor')
        assert color != 'rgba(0, 0, 0, 0)', tab

def test_repositories_section_warns_about_a_full_repo(page: Page, student):
    """ The Repositories section warns the user whose student repo is near full that their runs
    will not be saved when it is full, and that they are not saved when it is full """
    def store_size(size: int):
        with app.app_context():
            db.session.execute(db.update(User).filter_by(username=student.username)
                .values(student_repo_size=size))
            db.session.commit()
    store_size(95 * 2**20)
    log_in(page, student)
    page.goto('/')
    expect(page.locator('#repo_messages li[data-category="warning"]')).to_contain_text(
        'almost full')
    store_size(100 * 2**20)
    page.reload()
    expect(page.locator('#repo_messages li[data-category="error"]')).to_contain_text('is full')
    expect(page.locator('#repo_messages li[data-category="warning"]')).to_have_count(0)

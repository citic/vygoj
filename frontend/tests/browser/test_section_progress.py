""" The table of the progress of the students of a section in a browser
(static/js/section/progress-table.js): its grades, how the page scrolls it, its orientation, the
widths of its columns, and its search, which ends where the table does """
import re

from playwright.sync_api import Page, expect

import conftest
import support
from browser.helpers import HEADER_HEIGHT, backgrounds, log_in, right_edge
from db import db
from users import Progress

app = conftest.app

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

def test_the_page_scrolls_the_progress_of_a_section(page: Page, professor, student, make_user,
        course_repo):
    """ The table of the progress of a section is as high as its rows, without a scroll bar of
    its own: the page scrolls it, while the headers of its columns stay below the header of the
    site, and its last row at the bottom of the window """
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
    # A short window, scrolled below the top of the table, whose headers stick below the
    # header of the site
    page.set_viewport_size({ 'width': width, 'height': 120 })
    page.evaluate(f"window.scrollTo({{ top: {top + 40}, behavior: 'instant' }})")
    assert page.evaluate('window.scrollY') == top + 40
    assert abs(table.locator('thead th').first.bounding_box()['y'] - HEADER_HEIGHT) <= 1

def test_a_wide_progress_of_a_section_scrolls_sideways(page: Page, professor, student, make_user,
        course_repo):
    """ A table of the progress of a section wider than the page scrolls sideways in its frame,
    without widening the page, while the headers of its rows stick to the start of the frame and
    the ones of its columns below the header of the site (in Chromium). In a wide window, the frame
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
    assert abs(table.locator('thead th').first.bounding_box()['y'] - HEADER_HEIGHT) <= 1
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

def test_search_ends_where_the_progress_does(page: Page, professor, student, make_user,
        course_repo):
    """ The search above the table of the progress of a section ends where the table does, also
    after the table is transposed or its columns resized, and it does not move while it hides rows
    and columns """
    assert course_repo
    section_id = taught_section(student, make_user)
    log_in(page, professor)
    page.goto(f'/section/{section_id}')
    table, search = page.locator('#exercises_frame'), page.locator('#exercises_search')
    expect(table.locator('tfoot td').first).to_have_text('68.13')
    edge = right_edge(search)
    assert edge == right_edge(table) < right_edge(page.locator('main')) - 50
    # Only the column of a student, then no table, and then the whole one again
    for text in ('bob', 'student:nobody', ''):
        search.fill(text)
        expect(table).to_be_visible(visible='nobody' not in text)
        assert right_edge(search) == edge, text
    assert right_edge(table) == edge
    # The width that it keeps during a search is the one of the table as it is now
    search.fill('student:bob')
    table.locator('.transpose').click()
    transposed = right_edge(search)
    search.fill('')
    assert right_edge(search) == right_edge(table) == transposed
    search.fill('student:bob')
    table.locator('thead th .resizer').first.focus()
    page.keyboard.press('End')
    resized = right_edge(search)
    search.fill('')
    assert right_edge(search) == right_edge(table) == resized > transposed
    # In a phone, the table scrolls in its frame, as wide as the page
    page.set_viewport_size({ 'width': 375, 'height': 700 })
    expect(page.locator('#exercises_frame[data-wide]')).to_have_count(1)
    assert right_edge(search) == right_edge(table) <= 375

""" Assessment of the concepts of a student by the professor of their section in a browser: the
levels that the professor types move to the next field and save themselves, the header of the
concepts tells that they were saved, and the achievement, the total row, and the grade of the
student in the section change; the notes save themselves when the field is left; after an
assessment closes, [+] opens a new one, which shows the levels of the earlier one as placeholders,
and the dates of the history show the earlier assessment, read only; the definition of a concept
shows below its name when it is clicked; the headers stick to the window; and the search filters
the concepts. The Concepts tab of the page of the section shows the achievement of its students.
The server side is in test_concept_assessment.py """
import re

import pytest
from playwright.sync_api import Locator, Page, expect

import conftest
import support
from test_concept_assessment import age_assessments, assessments
from browser.helpers import log_in

app = conftest.app

@pytest.fixture(name='row')
def fixture_row(page: Page, professor, student, course_repo) -> Locator:
    """ The page of the student enrolled in a section of the sample course, opened by its
    professor. Return the row of the concept addition """
    assert course_repo
    section_id = support.add_section(app)
    support.enroll(app, student, section_id)
    log_in(page, professor)
    page.goto(f'/section/{section_id}/student/{student.id}')
    return page.locator('tr[data-concept="addition"]')

def fields_of(row: Locator) -> dict:
    """ Return the fields of the assessment of the row by their names """
    return { name: row.locator(f'[name="{name}"]')
        for name in ('explains', 'applies', 'transfers', 'student_notes') }

def test_assessment_of_a_concept(page: Page, row: Locator):
    """ Typed levels move to the next field and save themselves, which the header of the
    concepts tells, and the achievement, the total row, and the grade of the student change; a note
    saves when its field is left; the search shows the concepts of a topic and the topics that
    hold it """
    grade = page.locator('#section_grade data')
    expect(grade).to_have_text('0%')
    expect(page.locator('#save_status')).to_have_text('')
    fields = fields_of(row)
    fields['explains'].click()
    page.keyboard.type('3')
    expect(fields['applies']).to_be_focused()
    page.keyboard.type('2')
    expect(fields['transfers']).to_be_focused()
    expect(row.locator('.achievement')).to_have_text('57%')
    expect(page.locator('#save_status')).to_have_text('Saved')
    expect(page.locator('tfoot .achievement')).to_have_text('14.17%')
    expect(page.locator('.grade_parts .concepts')).to_have_text('14%')
    expect(grade).not_to_have_text('0%')
    expect(grade).to_have_attribute('data-grade-level', 'failed')
    expect(row.locator('.history option')).to_have_count(1)
    fields['student_notes'].fill('Use examples')
    expect(page.locator('#save_status')).to_have_text('Not saved')
    fields['student_notes'].press('Tab')
    expect(page.locator('#save_status')).to_have_text('Saved')
    assert assessments() == [('addition', 3, 2, None, 'Use examples')]
    page.fill('#concepts_search', 'files')
    expect(page.locator('tr[data-concept="cursor"]')).to_be_visible()
    expect(row).to_be_hidden()
    expect(page.locator('tr.topic:visible')).to_have_count(2)
    page.fill('#concepts_search', 'nothing like this')
    expect(page.locator('tr.concept:visible')).to_have_count(0)
    expect(page.locator('#concepts_empty')).to_be_visible()
    page.fill('#concepts_search', '')
    expect(page.locator('tr.concept:visible')).to_have_count(3)
    expect(page.locator('#concepts_empty')).to_be_hidden()

def test_definitions_and_scales(page: Page, row: Locator):
    """ The definition of a concept is the title of its name, and shows below it while the name is
    clicked; the headers of the dimensions tell their levels in their title """
    name = row.locator('.definition summary')
    definition = row.locator('.definition p')
    expect(name).to_have_attribute('title', 'Adds two numbers')
    expect(definition).to_be_hidden()
    name.click()
    expect(definition).to_have_text('Adds two numbers')
    expect(definition).to_be_visible()
    name.click()
    expect(definition).to_be_hidden()
    expect(page.locator('tr[data-concept="output"] .definition')).to_have_count(0)
    expect(page.locator('thead th.applies')).to_have_attribute('title',
        re.compile(r'^Applies the concept to solve a problem\n3: Achieves it without help\n'))

def test_headers_stick_to_the_window(page: Page, row: Locator):
    """ While the page scrolls the table, its headers stay at the top of the window and its total
    row at the bottom; the frame scrolls the table sideways only while it is wider than the page """
    expect(row).to_be_visible()
    page.set_viewport_size({ 'width': 1280, 'height': 240 })
    frame = page.locator('.student_concepts .table_frame')
    expect(frame).not_to_have_attribute('data-wide', '')
    # The top of the table in the window, and its bottom below it: the total row sticks there
    page.evaluate('window.scrollBy(0, document.getElementById("concept_table")'
        '.getBoundingClientRect().top - 50)')
    total = page.locator('#concept_table tfoot th.name').bounding_box()
    assert abs(total['y'] + total['height'] - 240) < 2, total
    # The top of the table above the window: the headers stick to its top
    page.evaluate('window.scrollTo(0, document.documentElement.scrollHeight)')
    table = page.locator('#concept_table').bounding_box()
    header = page.locator('#concept_table thead th.name').bounding_box()
    assert table['y'] < 0 and abs(header['y']) < 2, (table, header)
    page.set_viewport_size({ 'width': 600, 'height': 240 })
    expect(frame).to_have_attribute('data-wide', '')

def test_new_assessments(page: Page, row: Locator):
    """ After an assessment closed, [+] opens a new one, empty, with the earlier levels as
    placeholders; the dates of the history show the earlier assessment read only, and the last
    one again as it was """
    fields = fields_of(row)
    fields['explains'].fill('3')
    fields['student_notes'].fill('Use examples')
    fields['student_notes'].press('Tab')
    expect(page.locator('#save_status')).to_have_text('Saved')
    age_assessments(121)
    page.reload()
    expect(fields['explains']).to_be_disabled()
    row.locator('.new_assessment').click()
    expect(fields['explains']).to_be_enabled()
    expect(fields['explains']).to_have_value('')
    expect(fields['explains']).to_have_attribute('placeholder', '3')
    expect(fields['student_notes']).to_have_value('')
    expect(row.locator('.new_assessment')).to_be_hidden()
    expect(row.locator('.history option')).to_have_count(2)
    fields['explains'].fill('1')
    fields['explains'].press('Tab')
    expect(row.locator('.achievement')).to_have_text('10%')
    expect(page.locator('#save_status')).to_have_text('Saved')
    row.locator('.history').select_option(index=1)
    expect(fields['explains']).to_have_value('3')
    expect(fields['student_notes']).to_have_value('Use examples')
    expect(fields['explains']).to_be_disabled()
    row.locator('.history').select_option(index=0)
    expect(fields['explains']).to_have_value('1')
    expect(fields['explains']).to_be_enabled()
    assert assessments() == [('addition', 3, None, None, 'Use examples'),
        ('addition', 1, None, None, '')]

def test_concepts_of_the_section(page: Page, row: Locator, student):
    """ The page of a student links back to the Concepts tab of the page of the section: a table of
    the topics and concepts of the course in the rows, and the students in the columns, with the
    achievement of each concept, the grade of each topic and of the concepts of each student
    weighed by the weights of the concepts ((56.67 × 1) / 4 = 14.17), and the averages of the
    students assessed. The names of the students link to their pages, and the search filters the
    concepts (concept:) and the students """
    fields = fields_of(row)
    fields['explains'].click()
    page.keyboard.type('32')
    expect(page.locator('#save_status')).to_have_text('Saved')
    student_url = page.url
    page.locator('.breadcrumbs a', has_text='2026b00001').click()
    page.wait_for_url('**/section/*#concepts')
    expect(page.locator('#concepts')).to_be_visible()
    expect(page.locator('#activities')).to_be_hidden()
    table = page.locator('#concepts_table')
    expect(table).to_have_attribute('data-rows', 'contents')
    rows = table.locator('tbody tr')
    expect(rows.locator('th')).to_have_text(['Basics', 'Addition', 'Output', 'files', 'Cursor'])
    expect(rows.nth(0).locator('td')).to_have_text(['14', '14.17'])
    expect(rows.nth(1).locator('td')).to_have_text(['57', '56.67'])
    expect(rows.nth(2).locator('td')).to_have_text(['', ''])
    expect(rows.nth(1).locator('td').first).to_have_attribute('data-grade-level', 'failed')
    expect(table.locator('tfoot th')).to_have_text('Grade')
    expect(table.locator('tfoot td')).to_have_text(['14.17', '14.17'])
    expect(table.locator('thead th.average')).to_have_text('Average')
    # The concepts have no reviews: only the names of the students are links
    expect(table.locator('td a')).to_have_count(0)
    search = page.locator('#concepts input[type="search"]')
    search.fill('concept:outp')
    expect(rows.filter(visible=True).locator('th')).to_have_text(['Basics', 'Output'])
    search.fill('concept:ann')
    expect(page.locator('#concepts_empty')).to_be_visible()
    search.fill(student.username)
    expect(rows.filter(visible=True)).to_have_count(5)
    table.locator('thead a.label').first.click()
    page.wait_for_url(student_url)
    expect(row.locator('.achievement')).to_have_text('57%')

""" Assessment of the concepts of a student by the professor of their section in a browser: the
values that the professor types move to the next field and save themselves, the header of the
concepts tells that they were saved, and the achievement, the total row, and the grade of the
student in the section change; the notes save themselves when the field is left; after an
assessment closes, [+] opens a new one, which shows the levels of the earlier one as placeholders,
and the dates of the history show the earlier assessment, read only; the definition of a concept
shows below its name when it is clicked; the buttons of the headers of the criteria show how to
assess them in the side panel; an open assessment closes by itself when the server closes it; the
headers stick to the window; and the search filters the concepts. The Concepts tab of the
page of the section shows the achievement of its students, whose cells go to the rows of the
concepts in the pages of the students, and open new assessments. The Concepts tab of the course
page shows the concepts of the student read only. The server side is in
test_concept_assessment.py """
import re

import pytest
from playwright.sync_api import Locator, Page, expect

import conftest
import support
from test_concept_assessment import age_assessments, assessments
from browser.helpers import HEADER_HEIGHT, log_in
from courses.assessment_scheme import DEFAULT_LOCK_MINUTES

app = conftest.app

@pytest.fixture(name='row')
def fixture_row(page: Page, professor, student, course_repo) -> Locator:
    """ The page of the student enrolled in a section of the sample course, opened by its
    professor. Return the row of the concept addition """
    assert course_repo
    section_id = support.add_section(app)
    support.enroll(app, student, section_id)
    log_in(page, professor)
    page.goto(f'/section/{section_id}/student/{student.id}#concepts')
    wait_for_table(page)
    return page.locator('tr[data-concept="addition"]')

def wait_for_table(page: Page):
    """ Wait until the script of the page listens to the table of the concepts, and so it shows
    their search: it waits for the translations, after the page loaded """
    expect(page.locator('form.list_search[aria-controls="concept_table"]')).to_be_visible()

def fields_of(row: Locator) -> dict:
    """ Return the fields of the assessment of the row by their names, the ones of
    the criteria of the rubric of VygOJ by the names of the criteria """
    criteria = row.locator('[name="criterion"]')
    return { **{ name: criteria.nth(index)
        for index, name in enumerate(('explains', 'applies', 'transfers')) },
        'student_notes': row.locator('[name="student_notes"]') }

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
    expect(page.locator('.grade_components [data-component="concepts"]')).to_have_text('14%')
    expect(grade).not_to_have_text('0%')
    expect(grade).to_have_attribute('data-grade-level', 'failed')
    expect(row.locator('.history option')).to_have_count(1)
    fields['student_notes'].fill('Use examples')
    expect(page.locator('#save_status')).to_have_text('Not saved')
    fields['student_notes'].press('Tab')
    expect(page.locator('#save_status')).to_have_text('Saved')
    assert assessments() == [('addition', [3, 2, None], 'Use examples')]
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
    clicked; the headers of the criteria tell their levels in their title """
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
    expect(page.locator('thead th.criterion:nth-of-type(4)')).to_have_attribute('title',
        re.compile(r'^Applies the concept to solve a problem\n3: Achieves it without help\n'))

def test_how_to_assess_in_the_side_panel(page: Page, row: Locator):
    """ The button of the header of a criterion shows how to assess the concepts in the side panel,
    with that criterion marked, the button of another criterion marks that one, and pressing it
    again hides the panel """
    assert row
    applies = page.locator('thead th.criterion:nth-of-type(4) .scale_info')
    explains = page.locator('thead th.criterion:nth-of-type(3) .scale_info')
    panel = page.locator('#side_panel')
    expect(panel).to_be_hidden()
    applies.click()
    expect(panel).to_be_visible()
    expect(panel.locator('.assessment_scale dt[aria-current="true"]')).to_have_text(
        'Applies (40%)')
    expect(panel.locator('.levels dd').first).to_have_text('Achieves it without help')
    expect(applies).to_have_attribute('aria-expanded', 'true')
    explains.click()
    expect(panel.locator('dt[aria-current="true"]')).to_have_text('Explains (30%)')
    expect(applies).to_have_attribute('aria-expanded', 'false')
    explains.click()
    expect(panel).to_be_hidden()

def test_headers_stick_to_the_window(page: Page, row: Locator):
    """ While the page scrolls the table, its headers stay below the header of the site and its
    total row at the bottom of the window; the frame scrolls the table sideways only while it is
    wider than the page """
    expect(row).to_be_visible()
    page.set_viewport_size({ 'width': 1280, 'height': 240 })
    frame = page.locator('.student_concepts .table_frame')
    expect(frame).not_to_have_attribute('data-wide', '')
    # The top of the table in the window, and its bottom below it: the total row sticks there
    page.evaluate('window.scrollBy(0, document.getElementById("concept_table")'
        '.getBoundingClientRect().top - 50)')
    total = page.locator('#concept_table tfoot th.name').bounding_box()
    assert abs(total['y'] + total['height'] - 240) < 2, total
    # The top of the table above the window: the headers stick below the header
    page.evaluate('window.scrollTo(0, document.documentElement.scrollHeight)')
    table = page.locator('#concept_table').bounding_box()
    header = page.locator('#concept_table thead th.name').bounding_box()
    assert table['y'] < 0 and abs(header['y'] - HEADER_HEIGHT) < 2, (table, header)
    page.set_viewport_size({ 'width': 600, 'height': 240 })
    expect(frame).to_have_attribute('data-wide', '')

def test_assessment_closes_by_itself(page: Page, row: Locator):
    """ The last assessment of a concept closes in the page when the server closes it, the minutes
    of the scale after its last change, without a reload: its fields turn read only, and [+] shows,
    which opens a new one. Each change starts those minutes again """
    # The status of the backend answers at once: the minutes that the clock skips start the checks
    # of the status, whose timeouts would fire before a slow answer
    page.route('**/status', lambda route: route.fulfill(json={ 'status': 'offline' }))
    page.clock.install()
    page.reload()
    fields = fields_of(row)
    minutes = DEFAULT_LOCK_MINUTES
    fields['explains'].fill('3')
    fields['explains'].press('Tab')
    expect(page.locator('#save_status')).to_have_text('Saved')
    page.clock.fast_forward(minutes // 2 * 60_000)
    age_assessments(minutes // 2)
    fields['applies'].fill('2')
    fields['applies'].press('Tab')
    expect(row.locator('.achievement')).to_have_text('57%')
    # The change started the minutes again: a minute before them, the assessment is still open
    page.clock.fast_forward((minutes - 1) * 60_000)
    expect(fields['explains']).to_be_enabled()
    expect(row.locator('.new_assessment')).to_be_hidden()
    age_assessments(minutes)
    page.clock.fast_forward(62_000)
    expect(row.locator('.new_assessment')).to_be_visible()
    expect(fields['explains']).to_be_disabled()
    expect(fields['student_notes']).to_be_disabled()
    expect(fields['explains']).to_have_value('3')
    row.locator('.new_assessment').click()
    expect(row.locator('.history option')).to_have_count(2)
    expect(fields['explains']).to_be_enabled()
    expect(fields['explains']).to_have_value('')
    expect(fields['explains']).to_be_focused()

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
    wait_for_table(page)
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
    assert assessments() == [('addition', [3, None, None], 'Use examples'),
        ('addition', [1, None, None], '')]

def test_concepts_of_the_section(page: Page, row: Locator, student):
    """ The page of a student links back to the same tab of the page of the section: a table of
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
    expect(page.locator('#exercises')).to_be_hidden()
    table = page.locator('#concepts_table')
    expect(table).to_have_attribute('data-rows', 'contents')
    rows = table.locator('tbody tr')
    # The names of the concepts follow a warning: no content of the sample course covers them
    expect(rows.locator('th')).to_have_text([re.compile(f'(^|warning){name}$')
        for name in ('Basics', 'Addition', 'Output', 'files', 'Cursor')])
    expect(rows.nth(0).locator('td:not(.materials)')).to_have_text(['14', '14.17'])
    expect(rows.nth(1).locator('td:not(.materials)')).to_have_text(['57', '56.67'])
    expect(rows.nth(2).locator('td.average')).to_have_text('')
    expect(rows.nth(1).locator('td:not(.materials)').first).to_have_attribute(
        'data-grade-level', 'failed')
    expect(table.locator('tfoot th')).to_have_text('Grade')
    expect(table.locator('tfoot td:not(.materials)')).to_have_text(['14.17', '14.17'])
    expect(table.locator('thead th.average')).to_have_text('Average')
    search = page.locator('#concepts input[type="search"]')
    search.fill('concept:outp')
    expect(rows.filter(visible=True).locator('th')).to_have_text(['Basics', re.compile('Output$')])
    search.fill('concept:ann')
    expect(page.locator('#concepts_empty')).to_be_visible()
    search.fill(student.username)
    expect(rows.filter(visible=True)).to_have_count(5)
    table.locator('thead a.label').first.click()
    page.wait_for_url(student_url)
    expect(row.locator('.achievement')).to_have_text('57%')

def test_assess_from_the_section(page: Page, row: Locator, student):
    """ In the Concepts tab of the page of a section, the achievement of a student in a concept
    links to the row of the concept in their page, which shows it and focuses its first level, or
    its [+] after its last assessment closed. The empty cell of a concept draws (+) under the
    pointer, without background, which opens a new assessment of the student in the concept,
    unless their last one is still open, and goes to its row, focused, so the professor types the
    levels at once """
    fields_of(row)['explains'].click()
    page.keyboard.type('32')
    expect(page.locator('#save_status')).to_have_text('Saved')
    student_path = re.sub(r'^https?://[^/]+', '', page.url).split('#')[0]
    section_url = page.url.split('/student/')[0]
    page.goto(f'{section_url}#concepts')
    cells = page.locator('#concepts_table tbody tr').locator('td:not(.average, .materials)')
    link = cells.nth(1).locator('a')
    expect(link).to_have_text('57')
    expect(link).to_have_attribute('href', f'{student_path}#concept=addition')
    link.click()
    page.wait_for_url('**#concept=addition')
    expect(page.locator('tr[data-concept="addition"] [name="criterion"]').first).to_be_focused()
    expect(page.locator('tr[data-target]')).to_have_attribute('data-concept', 'addition')
    page.goto(f'{section_url}#concepts')
    # (+) is only drawn under the pointer, in the cells of the concepts, not in the ones of topics
    expect(cells.nth(3).locator('.assess')).to_have_count(0)
    button = cells.nth(2).locator('button.assess')
    expect(button).to_have_attribute('title', f'New assessment of Output for {student.fullname}')
    expect(button).to_have_css('opacity', '0')
    cells.nth(2).hover()
    expect(button).to_have_css('opacity', '1')
    # Only its icon, without the background of quiet buttons, also under the pointer
    button.hover()
    expect(button).to_have_css('background-color', 'rgba(0, 0, 0, 0)')
    button.click()
    page.wait_for_url('**#concept=output')
    output = page.locator('tr[data-concept="output"]')
    expect(output.locator('.history option')).to_have_count(1)
    expect(output.locator('[name="criterion"]').first).to_be_focused()
    assert [row[0] for row in assessments()] == ['addition', 'output']
    # After the last assessment closed: the link focuses [+], and (+) opens a new assessment
    age_assessments(DEFAULT_LOCK_MINUTES)
    page.goto(f'{section_url}#concepts')
    cells.nth(1).locator('a').click()
    page.wait_for_url('**#concept=addition')
    expect(page.locator('tr[data-concept="addition"] .new_assessment')).to_be_focused()
    page.goto(f'{section_url}#concepts')
    cells.nth(2).locator('.assess').click()
    page.wait_for_url('**#concept=output')
    expect(output.locator('.history option')).to_have_count(2)
    expect(output.locator('[name="criterion"]').first).to_be_focused()
    page.keyboard.type('2')
    expect(output.locator('.achievement')).to_have_text('20%')

def assess_twice(page: Page, row: Locator, student):
    """ Assess the concept of the row twice, the second time only its first level, with notes for
    the student in both, and open the course page as the student """
    fields = fields_of(row)
    fields['explains'].fill('3')
    fields['applies'].fill('2')
    fields['student_notes'].fill('Use examples')
    fields['student_notes'].press('Tab')
    expect(page.locator('#save_status')).to_have_text('Saved')
    age_assessments(DEFAULT_LOCK_MINUTES + 1)
    page.reload()
    row.locator('.new_assessment').click()
    expect(fields['explains']).to_be_enabled()
    fields['explains'].fill('1')
    fields['student_notes'].fill('Better\n\nKeep going')
    fields['student_notes'].press('Tab')
    expect(page.locator('#save_status')).to_have_text('Saved')
    page.context.clear_cookies()
    log_in(page, student)
    page.goto(f'/course/{support.SAMPLE_COURSE}')

def test_concepts_in_the_course_page(page: Page, row: Locator, student):
    """ The Concepts tab of the course page of a student shows their concepts read only: the levels
    of the last assessment of a concept, with the ones of earlier assessments that count in gray and
    their time in their title, and its notes for the student, a paragraph per line, and the total
    achievement in the total row and in its header; a date of its history shows an earlier
    assessment, and the last one again """
    assess_twice(page, row, student)
    page.click('#concepts_tab')
    concept = page.locator('tr[data-concept="addition"]')
    applies = concept.locator('td.criterion').nth(1)
    notes = concept.locator('td.student_notes p')
    expect(concept.locator('td.criterion').first).to_have_text('1')
    expect(applies).to_have_text('2')
    expect(applies).to_have_attribute('title', re.compile(r'^Value of \w'))
    expect(notes).to_have_text(['Better', 'Keep going'])
    expect(concept.locator('.achievement')).to_have_text('37%')
    expect(page.locator('tfoot .achievement')).to_have_text('9.17%')
    expect(page.locator('#concepts thead .achievement .total')).to_have_text('9.17%')
    expect(concept.locator('.history option')).to_have_count(2)
    expect(concept.locator('.history option').first).not_to_have_text(re.compile('UTC'))
    concept.locator('.history').select_option(index=1)
    expect(concept.locator('td.criterion').first).to_have_text('3')
    expect(applies).to_have_text('2')
    expect(applies).not_to_have_attribute('data-inherited-time', re.compile('.'))
    expect(notes).to_have_text(['Use examples'])
    expect(concept).to_have_attribute('data-past', '')
    concept.locator('.history').select_option(index=0)
    expect(concept.locator('td.criterion').first).to_have_text('1')
    expect(applies).to_have_attribute('data-inherited-time', re.compile('.'))
    expect(notes).to_have_text(['Better', 'Keep going'])
    expect(concept).not_to_have_attribute('data-past', '')

def test_tabs_of_the_course_page(page: Page, row: Locator, student):
    """ The course page of a course with concepts starts in the Exercises tab; the URL keeps the
    Concepts tab, so a reload shows it, and the fragment of a problem, as Return to the course gives
    it, shows the Exercises tab. The search of the concepts filters them """
    assess_twice(page, row, student)
    expect(page.locator('#exercises')).to_be_visible()
    expect(page.locator('#concepts')).to_be_hidden()
    page.click('#concepts_tab')
    expect(page).to_have_url(re.compile(rf'/course/{support.SAMPLE_COURSE}#concepts$'))
    page.reload()
    expect(page.locator('#concepts')).to_be_visible()
    page.fill('#concepts_search', 'files')
    expect(page.locator('tr[data-concept="cursor"]')).to_be_visible()
    expect(page.locator('tr[data-concept="addition"]')).to_be_hidden()
    page.click('#exercises_tab')
    expect(page).to_have_url(re.compile(rf'/course/{support.SAMPLE_COURSE}$'))
    expect(page.locator('#exercises')).to_be_visible()
    page.goto(f'/course/{support.SAMPLE_COURSE}#sum')
    expect(page.locator('#exercises')).to_be_visible()
    expect(page.locator('#concepts')).to_be_hidden()
    page.goto(f'/course/{support.SAMPLE_COURSE}#concepts')
    expect(page.locator('#concepts')).to_be_visible()
    expect(page.locator('#concepts_tab')).to_have_attribute('aria-selected', 'true')

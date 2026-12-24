""" The prerequisites to review before the concepts that a student does not achieve in a browser
(#227): they show below the name of a concept, in the page of the student for the professor of their
section, as soon as its first value is recorded, and change with the assessments of the
prerequisites; and their links show the rows of the prerequisites, ready to assess, also when the
search hides them, and in the course page of the student, read only. The concepts that come from
another course show in the side panel how the student did in them there (#239). The server side is
in test_concept_prerequisites.py and test_requisite_assessments.py """
import re

import pytest
from playwright.sync_api import Page, expect

import support
from test_concept_prerequisites import enroll_with_map
from test_requisite_assessments import add_assessment, enroll_in_both
from browser.helpers import log_in

@pytest.fixture(name='section_id')
def fixture_section_id(page: Page, professor, student, course_repo) -> int:
    """ The page of the student enrolled in a section of the sample course, with the concepts of
    MAP, opened by its professor in the Concepts tab. Return the id of the section """
    section_id = enroll_with_map(course_repo, student)
    log_in(page, professor)
    page.goto(f'/section/{section_id}/student/{student.id}#concepts')
    # The script of the page shows the search once it listens to the table
    expect(page.locator('form.list_search[aria-controls="concept_table"]')).to_be_visible()
    return section_id

def assess(page: Page, concept: str, values: str):
    """ Type the values of the criteria of the concept, a digit each, over the ones that they have,
    which save themselves """
    page.locator(f'tr[data-concept="{concept}"] [name="criterion"]').first.select_text()
    page.keyboard.type(values)
    page.keyboard.press('Tab')

def test_prerequisites_of_an_interview(page: Page, section_id):
    """ The first value of a concept that fails suggests its prerequisites, whose links go to their
    rows, ready to assess, also twice and with a search that hides them; the suggestion follows
    their assessments, and goes when the concept does not fail anymore """
    assert section_id
    loop = page.locator('tr[data-concept="loop"]')
    condition = page.locator('tr[data-concept="condition"]')
    note = loop.locator('.prerequisites')
    expect(page.locator('.prerequisites')).to_have_count(0)
    assess(page, 'loop', '1')
    expect(note).to_have_text(re.compile(
        r'^\s*Review first:\s+Condition <b>\s+\(not assessed yet\)\s*$'))
    note.locator('a').click()
    expect(page).to_have_url(re.compile('#concept=condition$'))
    expect(condition).to_have_attribute('data-target', '')
    expect(condition.locator('[name="criterion"]').first).to_be_focused()
    page.fill('#concepts_search', 'loop')
    expect(condition).to_be_hidden()
    note.locator('a').click()
    expect(condition).to_be_visible()
    expect(condition.locator('[name="criterion"]').first).to_be_focused()
    expect(page.locator('#concepts_search')).to_have_value('')
    page.keyboard.type('111')
    page.keyboard.press('Tab')
    expect(note).to_have_text(re.compile(
        r'Condition <b>\s+33%\s+·\s+Variable\s+\(not assessed yet\)\s*$'))
    expect(note.locator('data')).to_have_attribute('data-grade-level', 'failed')
    expect(condition.locator('.prerequisites a')).to_have_text('Variable')
    assess(page, 'condition', '333')
    expect(note).to_have_text(re.compile('^\\s*Its prerequisites are achieved'))
    expect(condition.locator('.prerequisites')).to_have_count(0)
    assess(page, 'loop', '333')
    expect(page.locator('.prerequisites')).to_have_count(0)
    # The first value already removes the note: the test ends once the others are saved too
    expect(page.locator('#save_status')).to_have_text('Saved')

def test_prerequisites_in_the_course_page(page: Page, section_id, student):
    """ The student sees the prerequisites to review in the Concepts tab of the course page, whose
    links show their rows in the same tab, also after a reload """
    assert section_id
    assess(page, 'loop', '1')
    expect(page.locator('.prerequisites')).to_have_count(1)
    expect(page.locator('#save_status')).to_have_text('Saved')
    page.context.clear_cookies()
    log_in(page, student)
    page.goto(f'/course/{support.SAMPLE_COURSE}#concepts')
    condition = page.locator('tr[data-concept="condition"]')
    page.locator('tr[data-concept="loop"] .prerequisites a').click()
    expect(page).to_have_url(re.compile('#concept=condition$'))
    expect(page.locator('#concepts')).to_be_visible()
    expect(condition).to_have_attribute('data-target', '')
    page.reload()
    expect(page.locator('#concepts')).to_be_visible()
    expect(condition).to_have_attribute('data-target', '')
    expect(condition).to_be_in_viewport()

def test_assessments_in_another_course(page: Page, professor, student, course_repo):
    """ The name of a prerequisite that only another course assesses, and the button of a concept
    that the course reassesses, show in the side panel how the student did in them there. The one
    that opened the panel closes it, also after a save that answers the same suggestion, and the
    link of the panel opens the concept in the page of the student in the other section """
    first, second = enroll_in_both(course_repo, student)
    add_assessment(first, student, 'loop', (1, 1, 1), '2026-06-14')
    add_assessment(first, student, 'condition', (3, 3, 3), '2026-06-14')
    log_in(page, professor)
    page.goto(f'/section/{second}/student/{student.id}#concepts')
    expect(page.locator('form.list_search[aria-controls="concept_table"]')).to_be_visible()
    panel = page.locator('#side_panel')
    assess(page, 'iterator', '0')
    loop = page.locator('tr[data-concept="iterator"] .prerequisites button')
    expect(loop).to_have_text('Loop')
    loop.click()
    expect(panel.locator('header h2')).to_have_text('Assessments in other courses')
    expect(panel.locator('h3')).to_have_text('Loop')
    expect(panel.locator('dd.achievement data')).to_have_text('33%')
    expect(loop).to_have_attribute('aria-expanded', 'true')
    with page.expect_response('**/concept/iterator') as response:
        assess(page, 'iterator', '1')
    assert 'requisites' in response.value.json()['suggestions']
    expect(page.locator('#save_status')).to_have_text('Saved')
    expect(loop).to_have_attribute('aria-expanded', 'true')
    loop.click()
    expect(panel).to_be_hidden()
    page.locator('tr[data-concept="condition"] .requisites_info').click()
    expect(panel.locator('h3')).to_have_text('Condition <b>')
    expect(panel.locator('dd.achievement data')).to_have_text('100%')
    panel.locator('.student_link a').click()
    expect(page).to_have_url(
        re.compile(f'/section/{first}/student/{student.id}#concept=condition$'))
    expect(page.locator('tr[data-concept="condition"]')).to_have_attribute('data-target', '')

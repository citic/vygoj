""" The contents of the course that cover each concept in the Concepts tab of the page of a section
in a browser (static/js/section/progress-table.js): the links to the problems and pages, the
warnings of the concepts that the students find in none, and the column, which the professor hides
and resizes, or the row when the students are in the rows """
import json
import re

import pytest
from playwright.sync_api import Page, expect

import conftest
import support
from browser.helpers import log_in

app = conftest.app
# Concepts of the problems of the sample course, whose map has addition, output, and cursor. Only
# a draft covers output, and nothing covers cursor
CONFIGS = { 'sum': { 'concepts': ['addition'] }, 'picture': { 'concepts': ['addition'] },
    'echo': { 'concepts': ['addition', 'output'], 'status': 'draft' } }

@pytest.fixture(name='concepts')
def fixture_concepts(page: Page, professor, course_repo) -> Page:
    """ The Concepts tab of a section without students, opened by its professor """
    course_repo.commit({ f'intro/{name}/vygoj.json': json.dumps(config)
        for name, config in CONFIGS.items() })
    section_id = support.add_section(app)
    log_in(page, professor)
    page.goto(f'/section/{section_id}#concepts')
    expect(page.locator('#concepts_table tbody')).to_be_visible()
    return page

def row_of(page: Page, concept: str):
    """ Return the row of the concept of the name in the table """
    return page.locator('#concepts_table tbody tr', has=page.locator('th', has_text=concept))

def test_contents_of_the_concepts(concepts: Page):
    """ The row of each concept links to the contents that cover it, also before the section has
    students, with a mark in the drafts, and a click opens one of them as its professor """
    page = concepts
    expect(page.locator('#concepts .empty').first).to_have_text('The section has no students yet.')
    links = row_of(page, 'Addition').locator('td.materials a')
    expect(links).to_have_text(['1.1 Sum of two numbers', '1.2 Echo', '1.3 Picture'])
    expect(links.nth(1)).to_have_attribute('title', '1.2 Echo (Draft)')
    page.fill('#concepts input[type="search"]', 'concept:addition')
    expect(row_of(page, 'Addition')).to_be_visible()
    expect(row_of(page, 'Cursor')).to_be_hidden()
    section_id = page.url.rpartition('/')[2].partition('#')[0]
    links.first.click()
    # Its links come back to the section
    page.wait_for_url(f'**/problem/CI0112/sum?section={section_id}')

def test_concepts_without_contents(concepts: Page):
    """ The concepts that no content covers, or only drafts, are in another color, after an icon
    and with a title that tells why, also while their column is hidden """
    page = concepts
    covered = row_of(page, 'Addition').locator('th')
    expect(covered.locator('.coverage_warning')).to_have_count(0)
    color = covered.evaluate('header => getComputedStyle(header).color')
    for concept, reason in { 'Cursor': 'No content of the course covers this concept',
            'Output': 'Only drafts cover this concept' }.items():
        header = row_of(page, concept).locator('th')
        expect(header.locator('.coverage_warning')).to_be_visible()
        expect(header).to_have_attribute('title', re.compile(f'^{concept}\n{reason}'))
        assert header.evaluate('header => getComputedStyle(header).color') != color
    page.click('.column_menu button')
    page.get_by_label('Course contents', exact=True).uncheck()
    expect(page.locator('#concepts_table .materials').first).to_be_hidden()
    expect(row_of(page, 'Cursor').locator('.coverage_warning')).to_be_visible()
    page.reload()
    expect(row_of(page, 'Cursor')).to_be_visible()
    expect(page.locator('#concepts_table .materials').first).to_be_hidden()

def test_width_of_the_contents(concepts: Page):
    """ The separator of the column sets its width, kept by the browser: a narrow column has only
    the numbers of the contents """
    page = concepts
    header = page.locator('#concepts_table thead th.materials')
    links = row_of(page, 'Addition').locator('td.materials a')
    start = header.bounding_box()['width']
    header.locator('.resizer').focus()
    page.keyboard.press('Shift+ArrowRight')
    assert header.bounding_box()['width'] > start
    page.keyboard.press('Home')
    expect(links).to_have_text(['1.1', '1.2', '1.3'])
    narrow = header.bounding_box()['width']
    assert narrow < start
    page.reload()
    expect(links).to_have_text(['1.1', '1.2', '1.3'])
    assert header.bounding_box()['width'] == pytest.approx(narrow, abs=1)

def test_contents_of_the_concepts_in_the_columns(concepts: Page, student):
    """ With the students in the rows, the contents are in a row above them, by their numbers,
    which the search of the concepts filters and the menu hides too """
    page = concepts
    support.enroll(app, student, int(re.search(r'/section/(\d+)', page.url)[1]))
    page.reload()
    page.click('#concepts .transpose')
    row = page.locator('#concepts_table tbody tr.materials')
    expect(row.locator('th')).to_have_text('Course contents')
    expect(row.locator('td').nth(1)).to_have_text('1.11.21.3')
    page.fill('#concepts input[type="search"]', 'concept:addition')
    expect(row.locator('td.materials').filter(visible=True)).to_have_count(2)
    page.click('.column_menu button')
    page.get_by_label('Course contents', exact=True).uncheck()
    expect(row).to_be_hidden()
    expect(page.locator('#concepts_table tbody th', has_text=student.fullname)).to_be_visible()

def test_contents_in_a_narrow_page(concepts: Page):
    """ A narrow page hides the contents until the professor shows them """
    page = concepts
    page.set_viewport_size({ 'width': 400, 'height': 800 })
    contents = page.locator('#concepts_table .materials').first
    expect(contents).to_be_hidden()
    page.click('.column_menu button')
    page.get_by_label('Course contents', exact=True).check()
    expect(contents).to_be_visible()

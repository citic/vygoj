""" The tabs of the page of a student for the professor of their section in a browser
(static/js/section/student-tabs.js), and the contents of the course in its Exercises tab (#234,
static/js/section/student-exercises.js): their progress, their search, their columns, and their
links to the reviews of the student """
import json
import re

import pytest
from playwright.sync_api import Page, expect

import conftest
import support
from browser.helpers import log_in, wait_for
from test_courses import store_grade

app = conftest.app

@pytest.fixture(name='section_id')
def fixture_section(page: Page, professor, student, course_repo) -> int:
    """ The id of a section of the sample course, whose problem sum cites a concept, with a student
    who has a grade in it, and its professor logged in """
    catalog = json.loads(support.SAMPLE_FILES['vygoj.json'])
    catalog['progra1']['contents'][0]['contents'][0]['concepts'] = ['addition']
    course_repo.commit({ 'vygoj.json': json.dumps(catalog) })
    section_id = support.add_section(app)
    support.enroll(app, student, section_id)
    store_grade(student, 'sum', 80)
    log_in(page, professor)
    return section_id

def open_student(page: Page, section_id: int, student, fragment: str = ''):
    """ Open the page of the student, once the script of the contents is ready """
    page.goto(f'/section/{section_id}/student/{student.id}{fragment}')
    wait_for(page, '!document.querySelector("#contents_search").hidden')

def test_contents_of_the_student(page: Page, section_id, student):
    """ The contents have the progress of the student, weighed as in their course page. Their
    sections collapse, their columns hide, and their search filters them, also with the concepts,
    without leaving the page. A problem opens its review """
    open_student(page, section_id, student)
    contents = page.locator('#exercises .contents')
    expect(contents).to_be_visible()
    expect(contents.locator('[data-material="sum"]')).to_have_text('80%')
    # The 3 points of sum, and the one of picture
    expect(page.locator('#course_progress')).to_have_text('60%')
    expect(page.locator('#exercises_progress')).to_have_text('60%')
    expect(page.locator('.grade_components [data-component="exercises"]')).to_have_text('60%')
    names = contents.locator('tbody tr:visible .name')
    expect(names).to_have_count(5)
    contents.locator('[data-type="section"] .name button').click()
    expect(names).to_have_count(1)
    page.click('#toggle_all')
    expect(names).to_have_count(5)
    page.click('.contents_tools .column_menu > button')
    page.uncheck('.contents_tools [value="points"]')
    expect(page.locator('#course_points')).to_be_hidden()
    page.keyboard.press('Escape')
    contents.locator('a.concept', has_text='Addition').click()
    expect(names).to_have_count(2)
    expect(page).to_have_url(re.compile(rf'/student/{student.id}\?q=concept%3Aaddition'))
    contents.locator('a', has_text='Sum of two numbers').click()
    page.wait_for_url(f'**/section/{section_id}/student/{student.id}/problem/sum')
    expect(page.locator('.review_notice')).to_be_visible()

def test_same_tab_in_the_section(page: Page, section_id, student):
    """ The name of the student in a tab of the page of the section opens the same tab of their
    page, whose link to the section goes back to the selected one. The URL keeps the tab """
    for tab, other in (('exercises', 'concepts'), ('concepts', 'exercises')):
        page.goto(f'/section/{section_id}#{tab}')
        page.locator(f'#{tab}_table a.label').click()
        page.wait_for_url(f'**/section/{section_id}/student/{student.id}#{tab}')
        expect(page.locator(f'#{tab}')).to_be_visible()
        expect(page.locator(f'#{other}')).to_be_hidden()
        page.click(f'#{other}_tab')
        expect(page).to_have_url(re.compile(rf'/student/{student.id}#{other}$'))
        page.reload()
        expect(page.locator(f'#{other}')).to_be_visible()
        expect(page.locator(f'#{tab}')).to_be_hidden()
        page.locator('.breadcrumbs a', has_text='2026b00001').click()
        page.wait_for_url(f'**/section/{section_id}#{other}')
        expect(page.locator(f'#{other}_table')).to_be_visible()

""" Grades of the tasks of the components of tasks of a student by the professor of their section
in a browser (#229): in the Others tab of the page of the student, the scores save themselves when
their field is left, and the notes after a pause or when their field is left; the state of the
saves, the grade of the component, the tasks that do not count, crossed out, and the grade of the
student in the section follow the answers; the tabs follow the fragment of the URL. The Others tab
of the page of the section shows the scores of its students, the tasks that do not count crossed
out, whose cells go to the rows of the tasks in the pages of the students, and the Others tab of
the course page shows the grades of the student read only. The server side is in
test_task_grades.py """
import re

import pytest
from playwright.sync_api import Locator, Page, expect

import conftest
import support
from test_task_grades import add_component, task_grades
from browser.helpers import log_in

app = conftest.app

@pytest.fixture(name='panel')
def fixture_panel(page: Page, professor, student, course_repo) -> Locator:
    """ The page of the student enrolled in a section of the sample course, whose scheme has a
    component of 4 tasks, the best 3 of which count, opened by its professor in the Others tab.
    Return the panel of the tab """
    assert course_repo
    section_id = support.add_section(app)
    support.enroll(app, student, section_id)
    add_component(section_id)
    log_in(page, professor)
    page.goto(f'/section/{section_id}/student/{student.id}#others')
    return page.locator('#others')

def task(panel: Locator, number: int) -> Locator:
    """ Return the row of the task of the given number of the component """
    return panel.locator(f'tr.task[data-task="{number}"]')

def grade_tasks(page: Page, panel: Locator, scores: dict):
    """ Type the scores of the tasks ({number: score}), each one saved when its field is left """
    for number, score in scores.items():
        field = task(panel, number).locator('[name="score"]')
        field.fill(str(score))
        field.press('Tab')
        expect(page.locator('#task_save_status')).to_have_text('Saved')

def test_grades_of_tasks(page: Page, panel: Locator):
    """ A score saves itself when its field is left, and the grade of the component, the tasks that
    do not count, and the grade of the student in the section follow it; a note saves itself when
    its field is left; an invalid score is not sent; the URL keeps the tab, so a reload shows it """
    expect(panel).to_be_visible()
    expect(page.locator('#concepts')).to_be_hidden()
    grade = panel.locator('tfoot .grade')
    expect(grade).to_have_text('0.00%')
    grade_tasks(page, panel, { 1: 80 })
    expect(grade).to_have_text('26.67%')
    expect(task(panel, 4)).to_have_attribute('data-dropped', '')
    expect(task(panel, 1).locator('.date time')).not_to_have_text('')
    expect(page.locator('.grade_components [data-component="tasks2"]')).to_have_text('27%')
    expect(page.locator('#section_grade data')).to_have_text('5%')
    grade_tasks(page, panel, { 4: 90 })
    expect(grade).to_have_text('56.67%')
    expect(task(panel, 4)).not_to_have_attribute('data-dropped', '')
    expect(task(panel, 3)).to_have_attribute('data-dropped', '')
    notes = task(panel, 2).locator('[name="student_notes"]')
    notes.fill('Late')
    expect(page.locator('#task_save_status')).to_have_text('Not saved')
    notes.press('Tab')
    expect(page.locator('#task_save_status')).to_have_text('Saved')
    private = task(panel, 2).locator('[name="professor_notes"]')
    private.fill('Asked for help')
    private.press('Tab')
    expect(page.locator('#task_save_status')).to_have_text('Saved')
    field = task(panel, 3).locator('[name="score"]')
    field.fill('101')
    field.press('Tab')
    assert task_grades() == [(1, 80, '', True), (2, None, 'Late', True), (4, 90, '', True)]
    page.click('#concepts_tab')
    expect(page).to_have_url(re.compile(r'/student/\d+#concepts$'))
    page.click('#others_tab')
    page.reload()
    expect(panel).to_be_visible()
    expect(notes).to_have_value('Late')
    expect(private).to_have_value('Asked for help')
    expect(task(panel, 4).locator('[name="score"]')).to_have_value('90')

def test_tasks_of_the_section(page: Page, panel: Locator, student):
    """ The Others tab of the page of the section shows the component and its tasks, with the
    grade of the component, the scores of the student, the ones that do not count crossed out, and
    the total; a score links to the row of its task in the page of the student, which shows it and
    focuses its score """
    grade_tasks(page, panel, { 1: 80, 2: 30, 4: 90 })
    student_path = re.sub(r'^https?://[^/]+', '', page.url).split('#')[0]
    page.goto(f'{page.url.split("/student/")[0]}#others')
    table = page.locator('#others_table')
    expect(table).to_be_visible()
    rows = table.locator('tbody tr')
    expect(rows.locator('th')).to_have_text([re.compile(r'^3\b'),
        *(re.compile(rf'^3\.{number}') for number in range(1, 5))])
    cells = rows.locator('td:not(.average)')
    # The best 3 of 80, 30, 0, and 90
    expect(cells).to_have_text(['67', '80', '30', '', '90'])
    expect(cells.nth(2)).not_to_have_attribute('data-dropped', '')
    expect(cells.nth(3)).to_have_attribute('data-dropped', '')
    expect(table.locator('tfoot td').first).to_have_text('66.67')
    link = cells.nth(1).locator('a')
    expect(link).to_have_attribute('href', re.compile(
        rf'^{re.escape(student_path)}#task=\d+\.1$'))
    link.click()
    expect(panel).to_be_visible()
    expect(task(panel, 1)).to_have_attribute('data-target', '')
    expect(task(panel, 1).locator('[name="score"]')).to_be_focused()
    page.context.clear_cookies()
    log_in(page, student)
    page.goto(f'/course/{support.SAMPLE_COURSE}#others')
    others = page.locator('#others')
    expect(others).to_be_visible()
    expect(others.locator('td.score')).to_have_text(['80', '30', '', '90'])
    expect(others.locator('tr.task[data-task="3"]')).to_have_attribute('data-dropped', '')
    expect(others.locator('tfoot .grade')).to_have_text('66.67%')
    expect(others.locator('td.date time').first).not_to_have_text(re.compile('UTC'))
    expect(others.locator('input')).to_have_count(0)

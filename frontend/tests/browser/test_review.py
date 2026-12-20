""" Review of a student of a section by its professor in a browser: the grades of the table of the
progress of the section link to the problem page with the solution of the student, whose versions
it shows, and which the professor edits and runs, without saving it, keeping the changes only in
the tab; the links at its end go through the materials of the student and back to the section; and
the page of a course shows the answers of the student, read only, with the answer keys behind a
button. The server side is in test_review.py """
import shutil

import pytest
from playwright.sync_api import Page, expect

from test_problems import run
from test_review import section_with_answer, section_with_run
from browser.helpers import log_in, set_editor_code, wait_for_code

needs_asciidoctor = pytest.mark.skipif(not shutil.which('asciidoctor'),
    reason='asciidoctor is not installed')

# The second version of the solution of the student, and a change of the professor
LAST = 'int main() { return 2; }\n'
EXPERIMENT = 'int main() { return 3; }\n'

@pytest.fixture(name='section_id')
def fixture_section_id(client, student, course_repo, backend) -> int:
    """ The student enrolled in a section of the sample course, where they ran two versions of a
    solution of sum, the last one LAST. Return the id of the section """
    assert course_repo and backend
    section_id = section_with_run(client, student)
    assert run(client, files={ 'solution.c': LAST }).status_code == 200
    return section_id

def test_review_of_a_solution(page: Page, professor, student, section_id, backend):
    """ The grade of the student in sum links to the review of their solution, which shows its
    last version, the slider of its two versions, and their grade. The professor runs a change,
    which the backend judges, but the student keeps their versions and grade; the change stays in
    the tab, and a new tab starts with the last version again. Next goes to the review of echo,
    and the middle link returns to the progress of the section """
    log_in(page, professor)
    page.goto(f'/section/{section_id}')
    link = page.locator('#activities_table tbody tr').nth(1).locator('td a')
    expect(link).to_have_text('100')
    link.click()
    url = f'/section/{section_id}/student/{student.id}/problem/sum'
    page.wait_for_url(f'**{url}')
    expect(page.locator('.review_notice')).to_contain_text('Solution of Ann in Section 001')
    wait_for_code(page, LAST)
    expect(page.locator('#version')).to_have_attribute('max', '2')
    expect(page.locator('#grade')).to_have_text('100%')
    # A review saves nothing
    expect(page.locator('#save_button')).to_have_count(0)
    set_editor_code(page, EXPERIMENT)
    expect(page.locator('#run_button')).to_be_enabled()
    page.click('#run_button')
    expect(page.locator('#score')).to_be_visible()
    assert backend.submissions[-1]['solution']['files'] == { 'solution.c': EXPERIMENT }
    expect(page.locator('#grade')).to_have_text('100%')
    page.reload()
    wait_for_code(page, EXPERIMENT)
    other = page.context.new_page()
    other.goto(url)
    wait_for_code(other, LAST)
    expect(other.locator('#version')).to_have_attribute('max', '2')
    other.close()
    page.locator('.materials a[rel="next"]').click()
    page.wait_for_url(f'**/section/{section_id}/student/{student.id}/problem/echo')
    expect(page.locator('.review_notice')).to_be_visible()
    page.locator('.materials a[title="Return to the progress of the section"]').click()
    page.wait_for_url(f'**/section/{section_id}#activities')
    expect(page.locator('#activities_table')).to_be_visible()

@needs_asciidoctor
def test_answer_keys_of_a_review(page: Page, client, professor, student, course_repo):
    """ The review of a page shows the answers of the student read only, and the answer keys of
    their questions only while the professor presses the button with the eye """
    section_id = section_with_answer(client, course_repo, student)
    log_in(page, professor)
    page.goto(f'/section/{section_id}/student/{student.id}/page/quiz')
    question = page.locator('#question_cursor_count')
    expect(question.locator('li[data-status="wrong"]')).to_contain_text('One')
    expect(question.locator('input[type="radio"]:enabled')).to_have_count(0)
    expect(question.locator('button[type="submit"]')).to_have_count(0)
    keys = page.locator('question-form .key')
    expect(keys.first).to_be_hidden()
    button = page.locator('#answer_keys')
    expect(button).to_have_attribute('aria-pressed', 'false')
    expect(button).to_contain_text('visibility_off')
    button.click()
    expect(button).to_have_attribute('aria-pressed', 'true')
    expect(button).to_contain_text('visibility')
    expect(question.locator('li:has(.key)')).to_contain_text('Two')
    for index in range(keys.count()):
        expect(keys.nth(index)).to_be_visible()
    button.click()
    expect(keys.first).to_be_hidden()

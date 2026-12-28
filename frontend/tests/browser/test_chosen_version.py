""" The problems and pages of a course in the version of the section that its professor chose in a
browser (#237): the scripts ask for the version that the page shows, the notice links to the last
one, and the grade and the answers of the professor change only if the last version grades them the
same. The server side is in test_chosen_version.py """
import re

import pytest
from playwright.sync_api import Page, expect

import conftest
import support
from test_chosen_version import OTHER_TEST, QUIZ_URL, commit_catalog
from test_page_questions import QUIZ, commit_page, needs_asciidoctor
from test_problems import age_runs
from test_review import section_with_run
from browser.helpers import editor_code, log_in, set_editor_code, wait_for_code

app = conftest.app
CODE = 'int main() { return 5; }\n'

@pytest.fixture(name='section_id')
def fixture_section_id(course_repo) -> int:
    """ A section that shows the first commit of the sample course. Return its id """
    assert course_repo
    return support.add_section(app)

def run_code(page: Page, code: str):
    """ Run the code in the problem page, and wait for its score, and until the page knows that the
    run saved the code, since its links ask before leaving unsaved changes """
    set_editor_code(page, code)
    expect(page.locator('#run_button')).to_be_enabled()
    page.click('#run_button')
    expect(page.locator('#score')).to_be_visible()
    expect(page.locator('#save_button')).to_have_attribute('data-unsaved', 'false')

def test_problem_in_a_section(page: Page, professor, section_id, course_repo, backend):
    """ The professor opens a problem from the contents of a section, whose test cases are the ones
    of its version, and runs it: the grade stays hidden, since the last version judges it in
    another way. The notice opens the last version, with the same solution, whose run is graded """
    course_repo.commit(OTHER_TEST)
    backend.answer = lambda submission: { **support.passed_result(submission), 'points': 3 }
    log_in(page, professor)
    page.goto(f'/course/CI0112?section={section_id}')
    page.click('.contents a:has-text("Sum of two numbers")')
    page.wait_for_url(f'**/problem/CI0112/sum?section={section_id}')
    notice = page.locator('.chosen_notice')
    expect(notice).to_contain_text('You see section 001')
    expect(notice).to_contain_text('your runs here do not change your grade')
    run_code(page, CODE)
    assert backend.submissions[-1]['problem']['tests'][0]['stdout'] == '3\n'
    expect(page.locator('#grade')).to_be_hidden()
    notice.locator('a').click()
    page.wait_for_url('**/problem/CI0112/sum')
    expect(page.locator('.chosen_notice')).to_have_count(0)
    wait_for_code(page, CODE)
    age_runs()
    run_code(page, CODE)
    assert backend.submissions[-1]['problem']['tests'][0]['stdout'] == '4\n'
    expect(page.locator('#grade')).to_have_text('100%')

def test_problem_in_another_repo(page: Page, professor, course_repo, make_repo, backend):
    """ The professor of two repos with the course (#176) searches in the one that the page shows,
    chooses the other one, which keeps the search, and runs a problem in its version """
    first = f'repo={course_repo.repo_id}'
    second = f'repo={make_repo(professor, support.SAMPLE_FILES | OTHER_TEST, "second").repo_id}'
    log_in(page, professor)
    page.goto('/#prepared_courses')
    page.click('#prepared_courses .course_item:has(.course_repo:has-text("second")) .enter')
    page.wait_for_url(f'**/course/CI0112?{second}')
    page.fill('#contents_search input', 'sum')
    choice = page.locator('.section_choice a')
    expect(choice).to_have_text(['second', 'courses'])
    choice.nth(1).click()
    page.wait_for_url(f'**/course/CI0112?*{first}*')
    assert second not in page.url and 'q=sum' in page.url
    page.click('.contents a:has-text("Sum of two numbers")')
    page.wait_for_url(f'**/problem/CI0112/sum?{first}')
    expect(page.locator('.chosen_notice')).to_contain_text('in the repository courses')
    run_code(page, CODE)
    assert backend.submissions[-1]['problem']['tests'][0]['stdout'] == '3\n'
    expect(page.locator('#grade')).to_be_hidden()

def test_problem_that_the_last_version_does_not_have(page: Page, professor, section_id,
        course_repo):
    """ The versions and the test cases of the professor load in a problem that only the section
    has: the script asks for them with the section """
    commit_catalog(course_repo, lambda contents: contents.pop(0))
    asked = []
    page.on('response', lambda response: asked.append((response.status,
        response.url.partition('/problem/CI0112/sum')[2])))
    log_in(page, professor)
    page.goto(f'/problem/CI0112/sum?section={section_id}')
    run_code(page, CODE)
    expect(page.locator('.version_slider')).to_be_visible()
    asked = [(status, url) for status, url in asked if re.match('/(tests|versions)', url)]
    assert (200, f'/tests?section={section_id}') in asked
    assert (200, f'/versions?language=C&section={section_id}') in asked
    assert { status for status, _ in asked } == { 200 }

def box(page: Page, selector: str) -> dict:
    """ The position and size of the element of the selector, with its right and bottom sides """
    rect = page.locator(selector).bounding_box()
    return { **rect, 'right': rect['x'] + rect['width'], 'bottom': rect['y'] + rect['height'] }

@pytest.mark.parametrize('width', [1280, 420])
@pytest.mark.parametrize('layout', ['top', 'left', 'right'])
@pytest.mark.parametrize('kind', ['last', 'section', 'review'])
def test_notice_in_every_layout(page: Page, client, professor, student, course_repo, backend, # pylint: disable=too-many-arguments,too-many-positional-arguments
        kind, layout, width):
    """ The notice of the version of a section, and the one of the review of a student, are above
    the statement and the editor in every layout, which stay side by side in the wide ones, and
    the information button stays in the line of the title, as in a problem without notice """
    assert course_repo and backend
    section_id = section_with_run(client, student)
    log_in(page, professor)
    page.set_viewport_size({ 'width': width, 'height': 800 })
    page.goto({ 'last': '/problem/CI0112/sum',
        'section': f'/problem/CI0112/sum?section={section_id}',
        'review': f'/section/{section_id}/student/{student.id}/problem/sum' }[kind])
    editor_code(page)
    page.evaluate(f"""document.querySelector('#layouts [value="{layout}"]').click()""")
    title, button, statement, solution = (box(page, selector) for selector in (
        '.description h2', '.material_info', '.description', '.solution'))
    assert title['y'] - 5 <= button['y'] and button['bottom'] <= title['bottom'] + 5
    assert statement['x'] <= button['x'] and button['right'] <= statement['right'] + 1
    assert solution['x'] >= 0 and solution['right'] <= width
    if layout == 'top' or width < 640:
        assert solution['y'] >= statement['bottom']
    else:
        assert solution['y'] == pytest.approx(statement['y'], abs=1)
        assert (solution['x'] > statement['x']) == (layout == 'left')
    if kind != 'last':
        notice = box(page, f'.{"chosen" if kind == "section" else "review"}_notice')
        assert notice['bottom'] <= min(statement['y'], solution['y'], button['y'])

@needs_asciidoctor
def test_answers_in_a_section(page: Page, professor, course_repo):
    """ The professor answers the questions of the version of a section, which are the ones of the
    last version, until these change """
    commit_page(course_repo, 'quiz', QUIZ)
    section_id = support.add_section(app)
    log_in(page, professor)
    page.goto(f'{QUIZ_URL}?section={section_id}')
    question = page.locator('#question_cursor_count')
    for option in ('One', 'Two'):
        question.get_by_label(option, exact=True).check()
        question.locator('button[type="submit"]').click()
        expect(question.locator('[data-status="wrong"]' if option == 'One'
            else '[data-status="right"]')).to_have_count(1)
    expect(question).to_have_attribute('data-status', 'solved')
    commit_page(course_repo, 'quiz', QUIZ.replace('points=2', 'points=3'))
    page.reload()
    expect(page.locator('.chosen_notice')).to_contain_text('The last version has other questions')
    expect(question.locator('input:enabled:not([type="hidden"])')).to_have_count(0)
    expect(question.locator('button[type="submit"]')).to_have_count(0)
    expect(question).to_have_attribute('data-status', 'open')

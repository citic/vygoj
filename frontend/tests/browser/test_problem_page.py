""" The problem page in a browser (static/js/problem/problem.js): the code editor, runs with the
fake backend and their results, failures, the input of problems without test cases, the files and
languages of a solution, the test cases of the student, the versions, and the code kept in the
browser """
import json

import pytest
import requests
from playwright.sync_api import Page, expect

from browser.helpers import editor_code, log_in, set_editor_code, wait_for_code

CODE = 'int main() { return 0; }\n'

@pytest.fixture(name='problem_page')
def fixture_problem_page(page: Page, professor, course_repo) -> Page:
    """ The page of the problem sum, opened by its professor, with the editor ready """
    assert course_repo
    log_in(page, professor)
    page.goto('/problem/CI0112/sum')
    editor_code(page)
    return page

def run(page: Page):
    """ Press Run and wait for the button to be enabled again, after the answer """
    expect(page.locator('#run_button')).to_be_enabled()
    page.click('#run_button')
    expect(page.locator('#run_button')).to_have_text('Run')
    expect(page.locator('#run_button')).to_be_enabled()

def test_editor_shows_the_initial_code(problem_page: Page):
    """ The editor starts with the initial code of the problem, and the statement is shown """
    assert editor_code(problem_page) == '// Sum two numbers\n'
    expect(problem_page.locator('.statement')).to_contain_text('Write the sum of two numbers.')
    expect(problem_page.locator('#language_name')).to_have_text('C')

def test_run_shows_the_verdicts(problem_page: Page, backend):
    """ Run sends the code of the editor, and the page shows the score and the verdict of each
    test case """
    set_editor_code(problem_page, CODE)
    run(problem_page)
    assert backend.submissions[0]['solution']['files'] == { 'solution.c': CODE }
    expect(problem_page.locator('#score')).to_be_visible()
    expect(problem_page.locator('#passed_test_count')).to_have_text('2')
    expect(problem_page.locator('#total_test_count')).to_have_text('2')
    tabs = problem_page.locator('.test_cases [role="tab"]')
    expect(tabs).to_have_count(2)
    for index in range(2):
        expect(tabs.nth(index)).to_have_attribute('data-status', 'passed')
    expect(problem_page.locator('#test_verdict')).to_contain_text('Test case 1 verdict: passed')

def test_failed_test_cases(problem_page: Page, backend):
    """ A wrong test case is marked failed, with its output next to the expected one """
    backend.answer = lambda submission: { 'status': 'wrong', 'passedTestCount': 1, 'results': [
        { 'status': 'passed', 'stdout': '3\n', 'wallTime': 0.1 },
        { 'status': 'wrong', 'message': 'Output differs', 'wallTime': 0.2 }] }
    set_editor_code(problem_page, CODE)
    run(problem_page)
    tabs = problem_page.locator('.test_cases [role="tab"]')
    expect(tabs.nth(0)).to_have_attribute('data-status', 'passed')
    expect(tabs.nth(1)).to_have_attribute('data-status', 'failed')
    expect(problem_page.locator('#passed_test_count')).to_have_text('1')
    assert editor_code(problem_page, 'active_test_user_output') == '3\n'
    tabs.nth(1).click()
    expect(problem_page.locator('#test_verdict')).to_contain_text('Output differs')

def test_results_without_status(problem_page: Page, backend):
    """ A result without status passed, as the readers of vyg take it (#184) """
    backend.answer = lambda submission: { 'passedTestCount': 2,
        'results': [{ 'wallTime': 0.1 }, { 'wallTime': 0.2 }] }
    set_editor_code(problem_page, CODE)
    run(problem_page)
    expect(problem_page.locator('#passed_test_count')).to_have_text('2')
    tabs = problem_page.locator('.test_cases [role="tab"]')
    expect(tabs.nth(1)).to_have_attribute('data-status', 'passed')

def test_compiler_errors(problem_page: Page, backend):
    """ The output of the compiler is shown as diagnostics """
    backend.answer = lambda submission: { 'status': 'compilerError',
        'compileOutput': 'solution.c:1:5: error: expected identifier', 'results': [] }
    set_editor_code(problem_page, 'int 5;\n')
    run(problem_page)
    expect(problem_page.locator('#diagnostics')).to_contain_text('expected identifier')

@pytest.mark.browser_errors
def test_failed_runs_keep_the_page_usable(problem_page: Page, backend, page_errors: list):
    """ A run that the judge could not do says why, and Run works again """
    def fail(_):
        raise requests.exceptions.ConnectionError('http://10.0.0.5:9090 refused')
    backend.answer = fail
    set_editor_code(problem_page, CODE)
    run(problem_page)
    expect(problem_page.locator('#diagnostics')).to_contain_text('Could not run the solution')
    expect(problem_page.locator('#diagnostics')).not_to_contain_text('10.0.0.5')
    assert page_errors, 'problem.js logs the failure in the console'

def test_run_needs_code(problem_page: Page):
    """ Run is disabled while the editor is empty """
    set_editor_code(problem_page, '  \n')
    expect(problem_page.locator('#run_button')).to_be_disabled()
    set_editor_code(problem_page, CODE)
    expect(problem_page.locator('#run_button')).to_be_enabled()

def test_code_stays_in_the_browser(problem_page: Page):
    """ The code typed is kept in the browser, and comes back after a reload """
    set_editor_code(problem_page, '// my solution\n')
    problem_page.reload()
    assert editor_code(problem_page) == '// my solution\n'

def test_input_of_problems_without_test_cases(page: Page, professor, course_repo, backend):
    """ A problem without test cases runs the input and the arguments that the student writes,
    each line of the arguments in single quotes, and shows the output """
    assert course_repo
    backend.answer = lambda submission: { 'status': 'passed', 'results': [{ 'status': 'passed',
        'stdout': 'hello\n', 'wallTime': 0.1 }] }
    log_in(page, professor)
    page.goto('/problem/CI0112/echo')
    set_editor_code(page, CODE)
    set_editor_code(page, 'hello\n', 'active_test_input')
    set_editor_code(page, "first\nit's\n", 'args')
    run(page)
    solution = backend.submissions[0]['solution']
    assert (solution['stdin'], solution['args']) == ('hello\n', "'first' 'it'\\''s'")
    assert editor_code(page, 'active_test_user_output') == 'hello\n'

def test_files_of_a_solution(problem_page: Page, backend):
    """ The + button adds a file of the solution, which runs send after the main file """
    set_editor_code(problem_page, CODE)
    problem_page.click('#add_file')
    problem_page.keyboard.type('tree.h')
    problem_page.keyboard.press('Enter')
    tabs = problem_page.locator('.solution > tab-control [role="tab"]')
    expect(tabs).to_have_count(2)
    expect(tabs.nth(1)).to_contain_text('tree.h')
    set_editor_code(problem_page, '// tree\n')
    run(problem_page)
    assert backend.submissions[0]['solution']['files'] == { 'solution.c': CODE,
        'tree.h': '// tree\n' }

def test_initial_code_of_several_files(page: Page, professor, course_repo, backend):
    """ The files of the initial code open as files of the solution, the main file first, and
    Revert brings back the initial code of the file shown """
    course_repo.commit({ 'intro/sum/initial/tree.h': '// tree\n' })
    log_in(page, professor)
    page.goto('/problem/CI0112/sum')
    assert editor_code(page) == '// Sum two numbers\n'
    tabs = page.locator('.solution > tab-control [role="tab"]')
    expect(tabs).to_have_count(2)
    expect(tabs.nth(1)).to_contain_text('tree.h')
    tabs.nth(1).click()
    wait_for_code(page, '// tree\n')
    set_editor_code(page, '// my tree\n')
    page.once('dialog', lambda dialog: dialog.accept())
    page.click('#revert_button')
    wait_for_code(page, '// tree\n')
    run(page)
    assert backend.submissions[0]['solution']['files'] == { 'solution.c': '// Sum two numbers\n',
        'tree.h': '// tree\n' }

def test_invalid_file_names(problem_page: Page):
    """ A name that is not valid for the language is not accepted, and says why """
    problem_page.click('#add_file')
    problem_page.keyboard.type('tree.py')
    problem_page.keyboard.press('Enter')
    expect(problem_page.locator('.solution > tab-control [role="tab"]')).to_have_count(1)

def test_languages(page: Page, professor, course_repo, backend):
    """ The menu of languages changes the language of the editor and of the runs, with the default
    code of each language """
    assert course_repo
    log_in(page, professor)
    page.goto('/problem/CI0112/echo')
    editor_code(page)
    page.click('.language_menu > button')
    page.click('#languages label:has-text("Python")')
    expect(page.locator('#language_name')).to_have_text('Python')
    assert editor_code(page) == ''
    set_editor_code(page, 'print(input())\n')
    run(page)
    assert backend.submissions[0]['solution']['language'] == 'Python'
    assert list(backend.submissions[0]['solution']['files']) == ['solution.py']

@pytest.mark.parametrize('way', ['text', 'radio', 'keyboard'])
@pytest.mark.parametrize('menu, option', [('.language_menu', 'Python'),
    ('.layout_menu', 'Statement on the left')])
def test_menus_of_the_editor(page: Page, course_repo, menu, option, way):
    """ An option of a menu of the toolbar is chosen by a click on its text or its radio button
    (#186), or by the arrows and Enter, and the menu closes """
    log_in(page, course_repo.professor)
    page.goto('/problem/CI0112/echo')
    editor_code(page)
    button = page.locator(f'{menu} > button')
    button.click()
    expect(button).to_have_attribute('aria-expanded', 'true')
    checked = page.evaluate(f'document.querySelector("{menu} input:checked")?.value')
    label = page.locator(f'{menu} label:has-text("{option}")')
    if way == 'text':
        label.click()
    elif way == 'radio':
        label.locator('input').click()
    else:
        # The arrows go through the options, from the chosen one, which has the focus
        for _ in range(len(page.locator(f'{menu} label').all())):
            focused = 'document.activeElement.closest("label")?.textContent ?? ""'
            if option in page.evaluate(focused):
                break
            page.keyboard.press('ArrowDown')
        page.keyboard.press('Enter')
    expect(button).to_have_attribute('aria-expanded', 'false')
    assert page.evaluate(f'document.querySelector("{menu} input:checked")?.value') != checked

def test_test_cases_of_the_student(problem_page: Page, backend):
    """ The + button of the test cases adds one of the student, which runs send and the server
    keeps for the next visit """
    expect(problem_page.locator('#add_test')).to_be_enabled()
    problem_page.click('#add_test')
    tabs = problem_page.locator('.test_cases [role="tab"]')
    expect(tabs).to_have_count(3)
    set_editor_code(problem_page, '5 6\n', 'active_test_input')
    set_editor_code(problem_page, '11\n', 'active_test_expected_output')
    set_editor_code(problem_page, CODE)
    run(problem_page)
    assert backend.submissions[0]['solution']['tests'] == [{ 'stdin': '5 6\n', 'stdout': '11\n' }]
    problem_page.reload()
    editor_code(problem_page)
    expect(problem_page.locator('.test_cases [role="tab"]')).to_have_count(3)

def test_most_test_cases_of_the_student(problem_page: Page, backend):
    """ The student adds up to MAX_SOLUTION_TESTS test cases, besides the ones of the problem """
    assert backend
    add = problem_page.locator('#add_test')
    for _ in range(32):
        add.click()
    expect(problem_page.locator('.test_cases [role="tab"]')).to_have_count(34)
    expect(add).to_be_disabled()

def test_required_test_cases_of_the_student(page: Page, professor, course_repo, backend):
    """ A problem that requires test cases of the student tells it, takes up to its most, and
    its score counts the ones of the student: sum has 3 points, and requires 2 test cases of 1
    point, of which one passes and one fails, so they earn 1 point """
    course_repo.commit({ 'intro/sum/vygoj.json': json.dumps({ 'minSolutionTests': 2,
        'maxSolutionTests': 2, 'tests': { '002': { 'hidden': True, 'points': 2 } } }) })
    backend.answer = lambda submission: { 'status': 'wrong', 'points': 3, 'results': [
        { 'status': status, 'wallTime': 0.1 } for status in ('passed', 'passed', 'passed',
        'wrong')] }
    log_in(page, professor)
    page.goto('/problem/CI0112/sum')
    editor_code(page)
    expect(page.locator('.test_cases .required_tests')).to_contain_text(
        'Write at least 2 test cases of yours')
    add = page.locator('#add_test')
    for test_input in ('5 6\n', '1 1\n'):
        add.click()
        set_editor_code(page, test_input, 'active_test_input')
        set_editor_code(page, '11\n', 'active_test_expected_output')
    expect(add).to_be_disabled()
    set_editor_code(page, CODE)
    run(page)
    assert len(backend.submissions[0]['solution']['tests']) == 2
    expect(page.locator('#solution_test_credit')).to_have_text('1')
    expect(page.locator('#user_points')).to_have_text('4')
    expect(page.locator('#total_points')).to_have_text('5')

@pytest.mark.parametrize('code, test_input, message', [
    ('x' * (16 * 1024 + 1), '', 'The file solution.c is too long: at most 16.0 KiB'),
    (CODE, 'ñ' * (8 * 1024 + 1), 'My test case 1 is too long: at most 16.0 KiB'),
])
def test_runs_beyond_the_limits(problem_page: Page, backend, code: str, test_input: str,
        message: str):
    """ The page tells why the judge would reject a run, in the language of the user, without
    sending it """
    if test_input:
        problem_page.click('#add_test')
        set_editor_code(problem_page, test_input, 'active_test_input')
    set_editor_code(problem_page, code)
    run(problem_page)
    expect(problem_page.locator('#diagnostics')).to_contain_text(message)
    assert not backend.submissions

def test_versions(problem_page: Page, backend):
    """ Each run with new code is a version: the slider shows the code of each one, and its end
    the code in the editor """
    assert backend
    set_editor_code(problem_page, '// first\n')
    run(problem_page)
    slider = problem_page.locator('#version')
    expect(problem_page.locator('.version_slider')).to_be_visible()
    expect(slider).to_have_attribute('max', '1')
    set_editor_code(problem_page, '// second\n')
    slider.fill('0')
    wait_for_code(problem_page, '// first\n')
    slider.fill('1')
    wait_for_code(problem_page, '// second\n')

def test_statements_cannot_run_scripts(page: Page, professor, course_repo):
    """ Scripts and handlers of a statement never run, and its links open in a new tab """
    assert course_repo
    dialogs = []
    page.on('dialog', lambda dialog: (dialogs.append(dialog.message), dialog.dismiss()))
    log_in(page, professor)
    page.goto('/problem/CI0112/picture')
    editor_code(page)
    page.click('.statement p:has-text("Click")')
    assert not dialogs
    image = page.locator('.statement img')
    expect(image).to_have_attribute('src', '/problem/CI0112/picture/files/img/a.png')
    expect(page.locator('.statement a[href="#content_intro"]')).not_to_have_attribute('target',
        '_blank')

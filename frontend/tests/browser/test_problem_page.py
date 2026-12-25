""" The problem page in a browser (static/js/problem/problem.js): the code editor, runs with the
fake backend and their results, failures, the input of problems without test cases, the files and
languages of a solution, the descriptions of test cases, the test cases of the student (also
the ones that only run), the versions, and the code kept in the browser, encrypted, which other
users of the browser never get """
import json

import pytest
import requests
from playwright.sync_api import Page, expect

import conftest
import support
import vyg
from browser.conftest import CDN_PATTERN
from browser.helpers import editor_code, log_in, set_editor_code, wait_for, wait_for_code
from test_problems import age_runs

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
    expect(page.locator('#run_button .label')).to_have_text('Run')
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

def test_hidden_test_cases_are_striped(page: Page, professor, course_repo, backend):
    """ The tab of a hidden test case has diagonal stripes over the color of its result, and its
    title tells that it is hidden; the visible ones have neither """
    course_repo.commit({ 'intro/sum/vygoj.json': json.dumps({
        'tests': { '2:': { 'hidden': True } } }) })
    log_in(page, professor)
    page.goto('/problem/CI0112/sum')
    editor_code(page)
    tabs = page.locator('.test_cases [role="tab"]')
    expect(tabs.nth(0)).not_to_have_attribute('data-hidden', 'true')
    expect(tabs.nth(0)).to_have_attribute('title', 'Test case 1')
    expect(tabs.nth(1)).to_have_attribute('data-hidden', 'true')
    expect(tabs.nth(1)).to_have_attribute('title', 'Hidden test case 2')
    stripes = 'repeating-linear-gradient'
    assert stripes not in tabs.nth(0).evaluate('tab => getComputedStyle(tab).backgroundImage')
    assert stripes in tabs.nth(1).evaluate('tab => getComputedStyle(tab).backgroundImage')
    set_editor_code(page, CODE)
    run(page)
    assert len(backend.submissions) == 1
    expect(tabs.nth(1)).to_have_attribute('data-status', 'passed')
    assert stripes in tabs.nth(1).evaluate('tab => getComputedStyle(tab).backgroundImage')

def test_failed_test_cases(problem_page: Page, backend):
    """ A wrong test case is marked failed, with its output next to the expected one """
    backend.answer = lambda submission: { 'status': 'wrong', 'passed_test_count': 1, 'results': [
        { 'status': 'passed', 'stdout': '3\n', 'wall_time': 0.1 },
        { 'status': 'wrong', 'message': 'Output differs', 'wall_time': 0.2 }] }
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
    backend.answer = lambda submission: { 'passed_test_count': 2,
        'results': [{ 'wall_time': 0.1 }, { 'wall_time': 0.2 }] }
    set_editor_code(problem_page, CODE)
    run(problem_page)
    expect(problem_page.locator('#passed_test_count')).to_have_text('2')
    tabs = problem_page.locator('.test_cases [role="tab"]')
    expect(tabs.nth(1)).to_have_attribute('data-status', 'passed')

def test_compiler_errors(problem_page: Page, backend):
    """ The output of the compiler is shown as diagnostics """
    backend.answer = lambda submission: { 'status': 'compiler_error',
        'compile_output': 'solution.c:1:5: error: expected identifier', 'results': [] }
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

def stored_values(page: Page) -> str:
    """ Return the values that the page keeps in localStorage, joined """
    return '\n'.join(page.evaluate('Object.values(window.localStorage)'))

def wait_for_draft(page: Page, name: str):
    """ Wait until the page keeps the draft of the name (e.g. files:c) in localStorage: drafts
    are saved when their encryption ends """
    key = json.dumps(f'{name}:{page.evaluate("window.location.pathname")}')
    wait_for(page, f'window.localStorage.getItem({key}) !== null')

def test_code_stays_in_the_browser(problem_page: Page):
    """ The code typed is kept in the browser, encrypted, and comes back after a reload """
    set_editor_code(problem_page, '// my solution\n')
    wait_for_draft(problem_page, 'files:C')
    assert 'my solution' not in stored_values(problem_page)
    problem_page.reload()
    assert editor_code(problem_page) == '// my solution\n'

def test_code_comes_back_in_a_new_session(problem_page: Page, professor):
    """ The code that a user typed comes back when they log in again, e.g. after the browser was
    closed """
    set_editor_code(problem_page, '// my solution\n')
    wait_for_draft(problem_page, 'files:C')
    problem_page.context.clear_cookies()
    log_in(problem_page, professor)
    problem_page.goto('/problem/CI0112/sum')
    assert editor_code(problem_page) == '// my solution\n'

def test_code_of_another_user(problem_page: Page, admin, backend):
    """ The next user of the browser never gets the code that another one typed, even if the
    other one did not log out (e.g. they closed the browser): the page deletes it, and shows the
    initial code, which runs as theirs """
    set_editor_code(problem_page, '// my solution\n')
    wait_for_draft(problem_page, 'files:C')
    problem_page.context.clear_cookies()
    log_in(problem_page, admin)
    assert 'files:' not in ' '.join(problem_page.evaluate('Object.keys(window.localStorage)'))
    problem_page.goto('/problem/CI0112/sum')
    assert editor_code(problem_page) == '// Sum two numbers\n'
    run(problem_page)
    assert backend.submissions[0]['solution']['files'] == { 'solution.c': '// Sum two numbers\n' }

def test_logout_deletes_the_code(problem_page: Page):
    """ The logout deletes the code that the user typed from the browser """
    set_editor_code(problem_page, '// my solution\n')
    wait_for_draft(problem_page, 'files:C')
    problem_page.goto('/user')
    problem_page.click('#reject_button')
    problem_page.wait_for_url('**/')
    assert problem_page.evaluate('window.localStorage.length') == 0

def test_code_typed_in_another_tab(problem_page: Page):
    """ The code typed in a tab of the problem shows in the other tabs of the problem """
    other = problem_page.context.new_page()
    other.goto('/problem/CI0112/sum')
    editor_code(other)
    set_editor_code(problem_page, '// my solution\n')
    wait_for_code(other, '// my solution\n')

def test_input_of_problems_without_test_cases(page: Page, professor, course_repo, backend):
    """ A problem without test cases runs the input and the arguments that the student writes,
    each line of the arguments in single quotes, and shows the output """
    assert course_repo
    backend.answer = lambda submission: { 'status': 'passed', 'results': [{ 'status': 'passed',
        'stdout': 'hello\n', 'wall_time': 0.1 }] }
    log_in(page, professor)
    page.goto('/problem/CI0112/echo')
    set_editor_code(page, CODE)
    set_editor_code(page, 'hello\n', 'active_test_input')
    set_editor_code(page, "first\nit's\n", 'args')
    run(page)
    solution = backend.submissions[0]['solution']
    assert (solution['stdin'], solution['args']) == ('hello\n', "'first' 'it'\\''s'")
    assert editor_code(page, 'active_test_user_output') == 'hello\n'
    # They are kept in the browser, encrypted, as the code
    wait_for_draft(page, 'args')
    assert 'hello' not in stored_values(page) and 'first' not in stored_values(page)
    page.reload()
    assert (editor_code(page, 'active_test_input'), editor_code(page, 'args')) == ('hello\n',
        "first\nit's\n")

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
    keeps for the next visit, which selects it again """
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
    expect(problem_page.locator('.test_cases .mine')).to_have_attribute('aria-selected', 'true')
    assert editor_code(problem_page, 'active_test_input') == '5 6\n'

def test_deleting_test_cases_of_the_student(problem_page: Page):
    """ The − button deletes the selected test case of the student, after asking only if any of
    its parts or its description has text: dismissing the question keeps it """
    questions, answers = [], [False, True, False, False]
    def answer(dialog):
        questions.append(dialog.message)
        if answers.pop(0):
            dialog.accept()
        else:
            dialog.dismiss()
    problem_page.on('dialog', answer)
    tabs = problem_page.locator('.test_cases [role="tab"]')
    remove = problem_page.locator('#delete_test')
    problem_page.click('#add_test')
    set_editor_code(problem_page, ' \n', 'active_test_input')
    remove.click()
    expect(tabs).to_have_count(2)
    assert not questions
    problem_page.click('#add_test')
    set_editor_code(problem_page, '5 6\n', 'active_test_input')
    remove.click()
    expect(tabs).to_have_count(3)
    assert questions == ['Do you want to delete the test case 3? Its description, arguments, '
        'input, expected output, and expected error will be lost.']
    remove.click()
    expect(tabs).to_have_count(2)
    assert len(questions) == 2
    # Only an expected error is data too: dismissing the question keeps it
    problem_page.click('#add_test')
    set_editor_code(problem_page, 'oops\n', 'active_test_expected_error')
    remove.click()
    expect(tabs).to_have_count(3)
    assert len(questions) == 3
    # And so is only a description
    problem_page.click('#add_test')
    problem_page.fill('#test_description_field', 'Nothing yet')
    remove.click()
    expect(tabs).to_have_count(4)
    assert len(questions) == 4

def test_descriptions_of_test_cases(page: Page, professor, course_repo, backend):
    """ The description of a test case of the problem is a text before its parts, also in a
    hidden one, and nothing without one; the ones of the student are a field, which a run saves,
    and the backend never gets (#212) """
    course_repo.commit({ 'intro/sum/vygoj.json': json.dumps({ 'tests': { '002': {
        'hidden': True, 'description': 'Large <b>numbers</b>' } } }) })
    log_in(page, professor)
    page.goto('/problem/CI0112/sum')
    editor_code(page)
    row = page.locator('.test_editors > .test_description')
    field = page.locator('#test_description_field')
    expect(row).to_be_hidden()
    tabs = page.locator('.test_cases [role="tab"]')
    tabs.nth(1).click()
    expect(row).to_be_visible()
    expect(row.locator('label')).to_have_text('Test case 2:')
    expect(row.locator('.text')).to_have_text('Large <b>numbers</b>')
    expect(field).to_be_hidden()
    page.click('#add_test')
    expect(row.locator('label')).to_have_text('Test case 3:')
    expect(row.locator('.text')).to_be_hidden()
    expect(field).to_be_visible()
    expect(field).to_have_value('')
    expect(field).to_have_attribute('placeholder', 'Describe what it checks')
    field.fill('  Sums   to eleven ')
    set_editor_code(page, '5 6\n', 'active_test_input')
    set_editor_code(page, '11\n', 'active_test_expected_output')
    set_editor_code(page, CODE)
    tabs.nth(0).click()
    expect(row).to_be_hidden()
    run(page)
    assert backend.submissions[0]['solution']['tests'] == [{ 'stdin': '5 6\n', 'stdout': '11\n' }]
    page.reload()
    editor_code(page)
    expect(page.locator('.test_cases .mine')).to_have_count(1)
    page.locator('.test_cases .mine').click()
    expect(field).to_have_value('Sums to eleven')

def test_expected_output_of_the_student_in_the_diff(problem_page: Page, backend):
    """ After a run, the diff takes the place of the expected output, and the student edits the
    one of their test case in its side, but not the ones of the problem """
    assert backend
    problem_page.click('#add_test')
    set_editor_code(problem_page, '5 6\n', 'active_test_input')
    set_editor_code(problem_page, '11\n', 'active_test_expected_output')
    set_editor_code(problem_page, CODE)
    run(problem_page)
    expect(problem_page.locator('#output_diff_wrapper')).to_be_visible()
    expected = '#output_diff .original .view-lines'
    problem_page.click(expected)
    problem_page.keyboard.press('End')
    problem_page.keyboard.type('2')
    assert editor_code(problem_page, 'active_test_expected_output') == '112'
    problem_page.locator('.test_cases [role="tab"]').first.click()
    problem_page.click(expected)
    problem_page.keyboard.type('9')
    assert editor_code(problem_page, 'active_test_expected_output') == '3\n'
    assert problem_page.evaluate(
        'document.getElementById("output_diff").editor.getOriginalEditor().getValue()') == '3'

# Result of a test case whose output differs from the expected one far from their start, which the
# backend sends from the line 897 of both (BoundedOutput.window() of the backend)
WINDOW = { 'status': vyg.Status.WRONG.value, 'message': 'Wrong stdout', 'stdout_line': 897,
    'stdout': '(truncated)\n897\n898\n899\n-1\n901\n(truncated)',
    'expected_stdout': '(truncated)\n897\n898\n899\n900\n901\n(truncated)' }

def diff_side(page: Page, diff: str, side: str) -> tuple:
    """ Return the text of a side of a diff (original or modified), and the numbers of its lines
    as its lineNumbers option gives them (Monaco draws only the ones in view) """
    return page.evaluate('''([diff, side]) => {
        const { editor } = document.getElementById(diff);
        const sideEditor = side === 'original' ? editor.getOriginalEditor()
          : editor.getModifiedEditor();
        const { lineNumbers } = sideEditor.getRawOptions();
        const lines = [...Array(sideEditor.getModel().getLineCount()).keys()].map((index) => (
          typeof lineNumbers === 'function' ? lineNumbers(index + 1) : `${index + 1}`));
        return [sideEditor.getValue(), lines];
      }''', [diff, side])

def test_outputs_around_their_first_difference(problem_page: Page, backend):
    """ An output that the backend sent around its first difference with the expected one shows
    the same part of the expected output in the left side of the diff, read only also in a test
    case of the student, and both sides number their lines from where the part starts, without a
    number for the mark of the part cut before it """
    backend.answer = lambda submission: { 'status': vyg.Status.WRONG.value,
        'results': [WINDOW, { 'status': vyg.Status.PASSED.value }, WINDOW] }
    problem_page.click('#add_test')
    set_editor_code(problem_page, '900\n', 'active_test_expected_output')
    set_editor_code(problem_page, CODE)
    run(problem_page)
    numbers = ['', '897', '898', '899', '900', '901', '902']
    for tab in (2, 0):
        problem_page.locator('.test_cases [role="tab"]').nth(tab).click()
        expect(problem_page.locator('#output_diff_wrapper')).to_be_visible()
        assert diff_side(problem_page, 'output_diff', 'original') == [WINDOW['expected_stdout'],
            numbers]
        assert diff_side(problem_page, 'output_diff', 'modified') == [WINDOW['stdout'], numbers]
        expect(problem_page.locator('#output_diff')).not_to_have_attribute('original-editable', '')
    # The student edits their expected output whole in its own editor, with the diff off
    problem_page.locator('.test_cases [role="tab"]').nth(2).click()
    assert editor_code(problem_page, 'active_test_expected_output') == '900\n'
    expect(problem_page.locator('#output_diff .modified .line-numbers', has_text='897')
        ).to_be_visible()
    # An output shown from its start, as the one of the hidden test case, is numbered from 1
    problem_page.locator('.test_cases [role="tab"]').nth(1).click()
    assert diff_side(problem_page, 'output_diff', 'modified')[1] == ['1']

def test_outputs_that_passed_in_both_sides(problem_page: Page, backend):
    """ A test case of the problem that passed shows the output of the user in both sides of the
    diff, since they are equal, and not the expected one that the page has, which may be an
    excerpt cut elsewhere """
    backend.answer = lambda submission: { 'status': vyg.Status.PASSED.value,
        'results': [{ 'status': vyg.Status.PASSED.value, 'stdout': '3 (truncated)' }] * 2 }
    set_editor_code(problem_page, CODE)
    run(problem_page)
    expect(problem_page.locator('#output_diff_wrapper')).to_be_visible()
    assert diff_side(problem_page, 'output_diff', 'original')[0] == '3 (truncated)'
    assert editor_code(problem_page, 'active_test_expected_output') == '3\n'

def background(page: Page, selector: str) -> str:
    """ Return the background color of the code of the Monaco editor of the selector """
    return page.evaluate('selector => getComputedStyle(document.querySelector('
        '`${selector} .monaco-editor-background`)).backgroundColor', selector)

def margin_background(page: Page, selector: str) -> str:
    """ Return the background color of the margin, with the line numbers, of the Monaco editor
    of the selector """
    return page.evaluate('selector => getComputedStyle(document.querySelector('
        '`${selector} .margin`)).backgroundColor', selector)

def test_read_only_parts_of_test_cases_are_gray(problem_page: Page, backend):
    """ The parts of the test cases that cannot be edited have the background of read-only
    fields, and the ones that the student edits, of their own test cases, the one of the code
    editor. In the diffs, the right side is read only, and the left one is editable only in the
    test cases of the student. The margin of every editor, with the line numbers, is grayer
    than both """
    assert backend
    white = background(problem_page, '#code_editor')
    gray = background(problem_page, '#active_test_expected_output')
    assert gray not in (white, 'rgba(0, 0, 0, 0)')
    parts = ('#args', '#active_test_input', '#active_test_expected_output',
        '#active_test_expected_error')
    outputs = ('#active_test_user_output', '#active_test_user_error')
    assert [background(problem_page, part) for part in parts + outputs] == [gray] * 6
    margin = margin_background(problem_page, '#code_editor')
    assert margin not in (gray, white, 'rgba(0, 0, 0, 0)')
    assert [margin_background(problem_page, part) for part in parts + outputs] == [margin] * 6
    problem_page.click('#add_test')
    assert [background(problem_page, part) for part in parts + outputs] == [white] * 4 + [gray] * 2
    assert [margin_background(problem_page, part) for part in parts + outputs] == [margin] * 6
    set_editor_code(problem_page, CODE)
    run(problem_page)
    diffs = ('#output_diff .original', '#output_diff .modified', '#error_diff .original',
        '#error_diff .modified')
    assert [background(problem_page, diff) for diff in diffs] == [white, gray] * 2
    assert [margin_background(problem_page, diff) for diff in diffs] == [margin] * 4
    problem_page.locator('.test_cases [role="tab"]').first.click()
    assert [background(problem_page, diff) for diff in diffs] == [gray] * 4
    assert [background(problem_page, part) for part in parts] == [gray] * 4

def test_context_menu_of_the_editors(problem_page: Page):
    """ The context menu of an editor has the background of the theme of Monaco: in a shadow
    DOM, the colors of the theme did not reach it, and only its texts showed, over the code """
    problem_page.click('#active_test_input .view-lines', button='right')
    menu = problem_page.locator('.context-view.monaco-menu-container .monaco-scrollable-element')
    expect(menu).to_be_visible()
    assert menu.evaluate('menu => getComputedStyle(menu).backgroundColor') not in (
        'rgba(0, 0, 0, 0)', 'transparent')
    expect(menu.get_by_text('Copy')).to_be_visible()

def test_expected_error_of_the_student(problem_page: Page, backend):
    """ The student writes the expected error of a test case of theirs, which runs send. After a
    run, the diff of the errors takes its place, and the student edits it in its side, but not
    the ones of the problem """
    problem_page.click('.test_toolbar [data-part="expected_error"]')
    problem_page.click('#add_test')
    set_editor_code(problem_page, 'x\n', 'active_test_input')
    set_editor_code(problem_page, 'Invalid input\n', 'active_test_expected_error')
    set_editor_code(problem_page, CODE)
    run(problem_page)
    assert backend.submissions[0]['solution']['tests'] == [{ 'stdin': 'x\n',
        'stderr': 'Invalid input\n' }]
    expect(problem_page.locator('#error_diff_wrapper')).to_be_visible()
    expected = '#error_diff .original .view-lines'
    problem_page.click(expected)
    problem_page.keyboard.press('End')
    problem_page.keyboard.type('!')
    assert editor_code(problem_page, 'active_test_expected_error') == 'Invalid input!'
    problem_page.locator('.test_cases [role="tab"]').first.click()
    problem_page.click(expected)
    problem_page.keyboard.type('9')
    assert editor_code(problem_page, 'active_test_expected_error') == ''
    assert problem_page.evaluate(
        'document.getElementById("error_diff").editor.getOriginalEditor().getValue()') == ''

def test_typing_a_test_case_of_the_student(problem_page: Page, backend):
    """ The student types the input and the expected output of a test case of theirs, and runs
    it. Firefox sends a change event from the text area of an editor that loses the focus after
    the user typed in it, which reaches the tab control of the test cases, but does not select
    another test case. Chrome does not send it, so the test does """
    problem_page.click('#add_test')
    for editor, text in (('active_test_input', '5 6'), ('active_test_expected_output', '11')):
        problem_page.click(f'#{editor} .view-lines')
        problem_page.keyboard.type(text)
        problem_page.locator(f'#{editor} textarea').dispatch_event('change')
    set_editor_code(problem_page, CODE)
    run(problem_page)
    assert backend.submissions[0]['solution']['tests'] == [{ 'stdin': '5 6', 'stdout': '11' }]
    expect(problem_page.locator('#test_verdict')).to_contain_text('Test case 3 verdict: passed')
    expect(problem_page.locator('#diagnostics_wrapper')).to_be_hidden()

def test_test_cases_of_the_student_that_only_run(problem_page: Page, backend):
    """ A test case of the student without an expected output nor error only runs: its tab is
    light blue, not green as a passed one, and its verdict tells to write them, also after the
    student writes one, until the next run compares them """
    problem_page.click('#add_test')
    set_editor_code(problem_page, '5 6\n', 'active_test_input')
    set_editor_code(problem_page, CODE)
    run(problem_page)
    assert backend.submissions[0]['solution']['tests'] == [{ 'stdin': '5 6\n' }]
    tab = problem_page.locator('.test_cases .mine')
    verdict = problem_page.locator('#test_verdict')
    only_ran = ('Test case 3 ran without comparing its outputs: write its expected output or error '
        'to compare them')
    expect(tab).to_have_attribute('data-status', 'ran')
    expect(verdict).to_contain_text(only_ran)
    set_editor_code(problem_page, '11\n', 'active_test_expected_output')
    problem_page.locator('.test_cases [role="tab"]').first.click()
    tab.click()
    expect(tab).to_have_attribute('data-status', 'ran')
    expect(verdict).to_contain_text(only_ran)
    age_runs()
    run(problem_page)
    expect(tab).to_have_attribute('data-status', 'passed')
    expect(verdict).to_contain_text('Test case 3 verdict: passed')

def test_failed_test_cases_of_the_student_that_only_run(problem_page: Page, backend):
    """ A test case of the student without an expected output nor error fails as the others when
    the solution fails, e.g. with an exit code that is not 0 """
    backend.answer = lambda submission: { 'status': vyg.Status.RUNTIME_ERROR.value, 'results': [
        { 'status': 'passed', 'wall_time': 0.1 }, { 'status': 'passed', 'wall_time': 0.1 },
        { 'status': vyg.Status.RUNTIME_ERROR.value, 'message': 'Exit code 1', 'exit_code': 1,
        'wall_time': 0.1 }] }
    problem_page.click('#add_test')
    set_editor_code(problem_page, '5 6\n', 'active_test_input')
    set_editor_code(problem_page, CODE)
    run(problem_page)
    expect(problem_page.locator('.test_cases .mine')).to_have_attribute('data-status', 'failed')
    expect(problem_page.locator('#test_verdict')).to_contain_text(
        'Test case 3 verdict: runtime_error: Exit code 1')

def test_most_test_cases_of_the_student(problem_page: Page, backend):
    """ The student adds up to MAX_SOLUTION_TESTS test cases, besides the ones of the problem """
    assert backend
    add = problem_page.locator('#add_test')
    for _ in range(32):
        add.click()
    expect(problem_page.locator('.test_cases [role="tab"]')).to_have_count(34)
    expect(add).to_be_disabled()

def test_problem_that_compares_no_test_cases_of_the_student(page: Page, professor, course_repo,
        backend):
    """ In a problem with a max_solution_tests of 0, the student adds test cases whose arguments
    and input they write, but whose expected output and error are read only, also in the left
    side of the diffs after a run, which only runs them and tells that it does not compare them """
    course_repo.commit({ 'intro/sum/vygoj.json': json.dumps({ 'max_solution_tests': 0 }) })
    log_in(page, professor)
    page.goto('/problem/CI0112/sum')
    editor_code(page)
    page.click('#add_test')
    for part in ('#args', '#active_test_input'):
        expect(page.locator(part)).not_to_have_attribute('readonly', '')
    for part in ('#active_test_expected_output', '#active_test_expected_error'):
        expect(page.locator(part)).to_have_attribute('readonly', '')
    set_editor_code(page, '5 6\n', 'active_test_input')
    set_editor_code(page, CODE)
    run(page)
    assert backend.submissions[0]['solution']['tests'] == [{ 'stdin': '5 6\n' }]
    expect(page.locator('.test_cases .mine')).to_have_attribute('data-status', 'ran')
    expect(page.locator('#test_verdict')).to_contain_text(
        'Test case 3 ran: this problem does not compare the outputs of your test cases')
    for diff in ('#output_diff', '#error_diff'):
        expect(page.locator(diff)).not_to_have_attribute('original-editable', '')
    expect(page.locator('#add_test')).to_be_enabled()

def test_required_test_cases_of_the_student(page: Page, professor, course_repo, backend):
    """ A problem that requires test cases of the student tells it, takes up to its most, and
    its score and grade count the ones of the student: sum has 3 points, and requires 2 test
    cases of 1 point, of which one passes and one fails, so they earn 1 point, and the
    diagnostics tell the failed one """
    course_repo.commit({ 'intro/sum/vygoj.json': json.dumps({ 'min_solution_tests': 2,
        'max_solution_tests': 2, 'tests': { '002': { 'hidden': True, 'points': 2 } } }) })
    backend.answer = lambda submission: { 'status': 'wrong', 'points': 3, 'results': [
        { 'status': status, 'wall_time': 0.1 } for status in ('passed', 'passed', 'passed',
        'wrong')] }
    log_in(page, professor)
    page.goto('/problem/CI0112/sum')
    editor_code(page)
    expect(page.locator('.test_cases .required_tests')).to_contain_text(
        'Write at least 2 test cases of yours')
    missing = page.locator('.test_cases .missing_tests button')
    expect(missing).to_have_text(['3', '4'])
    add = page.locator('#add_test')
    for test_input in ('5 6\n', '1 1\n'):
        add.click()
        set_editor_code(page, test_input, 'active_test_input')
        set_editor_code(page, '11\n', 'active_test_expected_output')
    expect(add).to_be_disabled()
    expect(missing).to_have_count(0)
    expect(page.locator('.test_cases .missing_tests')).to_be_hidden()
    set_editor_code(page, CODE)
    run(page)
    assert len(backend.submissions[0]['solution']['tests']) == 2
    expect(page.locator('#solution_test_credit')).to_have_text('1')
    expect(page.locator('#user_points')).to_have_text('4')
    expect(page.locator('#total_points')).to_have_text('5')
    expect(page.locator('#grade')).to_have_text('80%')
    expect(page.locator('#grade')).to_have_attribute('data-grade-level', 'passed')
    diagnostics = page.locator('#diagnostics')
    expect(diagnostics).to_contain_text('Test cases of yours that failed: 1. Your solution must '
        'pass them, and each one takes off 1 points')
    expect(diagnostics).not_to_contain_text('missing')

def test_missing_test_cases_of_the_student(page: Page, professor, course_repo, backend):
    """ A problem that requires test cases of the student shows a button after the tabs for each
    one that is missing, which adds it. After a run, the diagnostics tell how many are missing,
    the verdict of a test case of the student that does not count tells why, and the grade
    next to the Run button, which the page shows again after a reload, counts them: sum has 3
    points, and requires 2 test cases of 1 point, and the one of the student repeats the input of
    the test case 1, so the run earns 3 of 5 points """
    course_repo.commit({ 'intro/sum/vygoj.json': json.dumps({ 'min_solution_tests': 2,
        'tests': { '002': { 'hidden': True, 'points': 2 } } }) })
    backend.answer = lambda submission: { **support.passed_result(submission), 'points': 3 }
    log_in(page, professor)
    page.goto('/problem/CI0112/sum')
    editor_code(page)
    grade = page.locator('#grade')
    expect(grade).to_be_hidden()
    missing = page.locator('.test_cases .missing_tests button')
    missing.first.click()
    mine = page.locator('.test_cases [role="tab"].mine')
    expect(mine).to_have_text(['3'])
    expect(mine).to_have_attribute('aria-selected', 'true')
    expect(mine).to_be_focused()
    expect(missing).to_have_text(['4'])
    set_editor_code(page, '1 2 \n\n', 'active_test_input')
    set_editor_code(page, '3\n', 'active_test_expected_output')
    set_editor_code(page, CODE)
    run(page)
    expect(grade).to_have_text('60%')
    diagnostics = page.locator('#diagnostics')
    expect(diagnostics).to_contain_text(
        'Required test cases of yours that are missing: 2 of 2')
    expect(diagnostics).to_contain_text('Test cases of yours that do not count: 1')
    expect(page.locator('#test_verdict')).to_contain_text(
        'It does not count for the required test cases: it repeats the input of test case 1')
    page.reload()
    editor_code(page)
    expect(grade).to_have_text('60%')
    expect(grade).to_have_attribute('data-grade-level', 'borderline')
    expect(missing).to_have_text(['4'])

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

def save(page: Page):
    """ Press Save and wait for the button to be enabled again, after the answer """
    expect(page.locator('#save_button')).to_be_enabled()
    page.click('#save_button')
    expect(page.locator('#save_status')).not_to_have_text('Saving')
    expect(page.locator('#save_button')).to_be_enabled()

def test_save(problem_page: Page, backend):
    """ Save stores the code as a version of the slider without running it: the judge gets
    nothing, and the diagnostics stay. Saving it again tells that nothing changed, and Ctrl+S
    saves too, instead of the dialog of the browser """
    set_editor_code(problem_page, '// saved\n')
    save(problem_page)
    expect(problem_page.locator('#save_status')).to_have_text('Saved')
    expect(problem_page.locator('.version_slider')).to_be_visible()
    expect(problem_page.locator('#version')).to_have_attribute('max', '1')
    expect(problem_page.locator('#diagnostics_wrapper')).to_be_hidden()
    save(problem_page)
    expect(problem_page.locator('#save_status')).to_have_text('No changes to save')
    set_editor_code(problem_page, '// typed\n')
    problem_page.locator('#code_editor').click()
    problem_page.keyboard.press('ControlOrMeta+s')
    expect(problem_page.locator('#version')).to_have_attribute('max', '2')
    expect(problem_page.locator('#save_status')).to_have_text('Saved')
    assert not backend.submissions

def test_save_needs_code(problem_page: Page):
    """ Save is disabled while the editor is empty """
    set_editor_code(problem_page, '  \n')
    expect(problem_page.locator('#save_button')).to_be_disabled()
    set_editor_code(problem_page, CODE)
    expect(problem_page.locator('#save_button')).to_be_enabled()

@pytest.mark.browser_errors
def test_failed_saves_say_why(problem_page: Page, monkeypatch, page_errors: list):
    """ A save that the server could not do says why next to the button, and Save works again """
    monkeypatch.setitem(conftest.app.config, 'DATA_FOLDER_MIN_FREE', 2 ** 62)
    set_editor_code(problem_page, CODE)
    save(problem_page)
    status = problem_page.locator('#save_status')
    expect(status).to_contain_text('Not saved: The server has no space to save your code now')
    expect(status).to_have_attribute('data-status', 'error')
    expect(problem_page.locator('.version_slider')).to_be_hidden()
    assert page_errors, 'problem.js logs the failure in the console'

def other_computer(new_context, cdn_cache, user) -> Page:
    """ Return the page of the problem sum in another browser, with a storage of its own, as in
    another computer, where the user logged in """
    page = new_context().new_page()
    page.context.route(CDN_PATTERN, cdn_cache.handle)
    log_in(page, user)
    page.goto('/problem/CI0112/sum')
    editor_code(page)
    return page

def test_latest_version_of_another_computer(problem_page: Page, professor, new_context,
        cdn_cache):
    """ A student saves at home, saves a change in the lab, and reloads the page at home: it
    shows the version of the lab, newer than the code of the browser at home, and tells it. Undo
    brings back the code of the browser, also after another reload """
    set_editor_code(problem_page, '// home\n')
    save(problem_page)
    lab = other_computer(new_context, cdn_cache, professor)
    wait_for_code(lab, '// home\n')
    set_editor_code(lab, '// lab\n')
    save(lab)
    problem_page.reload()
    wait_for_code(problem_page, '// lab\n')
    expect(problem_page.locator('#save_status')).to_contain_text('Loaded your latest version')
    problem_page.reload()
    wait_for_code(problem_page, '// lab\n')
    expect(problem_page.locator('#save_status')).to_have_text('')
    problem_page.locator('#code_editor').click()
    problem_page.keyboard.press('ControlOrMeta+z')
    wait_for_code(problem_page, '// home\n')

def test_code_typed_after_the_latest_version_stays(problem_page: Page, professor, new_context,
        cdn_cache):
    """ The code that the student typed in a browser after their last save in this browser, or
    after a save in another computer, stays after a reload: it is newer """
    set_editor_code(problem_page, '// saved\n')
    save(problem_page)
    set_editor_code(problem_page, '// typed after the save\n')
    wait_for_draft(problem_page, 'files:C')
    problem_page.reload()
    wait_for_code(problem_page, '// typed after the save\n')
    lab = other_computer(new_context, cdn_cache, professor)
    wait_for_code(lab, '// saved\n')
    set_editor_code(lab, '// lab\n')
    save(lab)
    set_editor_code(problem_page, '// typed after the lab\n')
    problem_page.wait_for_timeout(500)
    problem_page.reload()
    wait_for_code(problem_page, '// typed after the lab\n')
    expect(problem_page.locator('#version')).to_have_attribute('max', '2')

def test_unsaved_changes_are_marked(problem_page: Page):
    """ The Save button is marked while the code or the test cases of the student differ from the
    last version in their student repo, or from the initial code without versions """
    button = problem_page.locator('#save_button')
    expect(button).to_have_attribute('data-unsaved', 'false')
    set_editor_code(problem_page, CODE)
    expect(button).to_have_attribute('data-unsaved', 'true')
    expect(button).to_have_attribute('aria-label', 'Save my unsaved changes without running them')
    save(problem_page)
    expect(button).to_have_attribute('data-unsaved', 'false')
    problem_page.click('#add_test')
    expect(button).to_have_attribute('data-unsaved', 'true')
    save(problem_page)
    expect(button).to_have_attribute('data-unsaved', 'false')
    problem_page.reload()
    editor_code(problem_page)
    expect(button).to_have_attribute('data-unsaved', 'false')

def test_links_ask_before_leaving_unsaved_changes(problem_page: Page):
    """ A link of the site asks before leaving unsaved changes: Stay stays, Leave without saving
    leaves them in this browser, and Save and leave saves them first. Without unsaved changes,
    links leave at once """
    dialog = problem_page.locator('#unsaved_dialog')
    link = problem_page.locator('.breadcrumbs a').nth(1)
    set_editor_code(problem_page, '// unsaved\n')
    expect(problem_page.locator('#save_button')).to_have_attribute('data-unsaved', 'true')
    link.click()
    expect(dialog).to_be_visible()
    dialog.get_by_role('button', name='Stay').click()
    expect(dialog).to_be_hidden()
    assert problem_page.url.endswith('/problem/CI0112/sum')
    link.click()
    dialog.get_by_role('button', name='Leave without saving').click()
    problem_page.wait_for_url('**/course/CI0112')
    problem_page.go_back()
    wait_for_code(problem_page, '// unsaved\n')
    expect(problem_page.locator('#save_button')).to_have_attribute('data-unsaved', 'true')
    link.click()
    dialog.get_by_role('button', name='Save and leave').click()
    problem_page.wait_for_url('**/course/CI0112')
    versions = problem_page.request.get('/problem/CI0112/sum/versions?language=C').json()
    assert len(versions) == 1
    problem_page.go_back()
    wait_for_code(problem_page, '// unsaved\n')
    expect(problem_page.locator('#save_button')).to_have_attribute('data-unsaved', 'false')
    link.click()
    problem_page.wait_for_url('**/course/CI0112')

def test_reload_asks_before_leaving_unsaved_changes(problem_page: Page):
    """ Reloading or closing the page with unsaved changes gets the question of the browser """
    problem_page.locator('#code_editor').click()
    problem_page.keyboard.type('// typed')
    expect(problem_page.locator('#save_button')).to_have_attribute('data-unsaved', 'true')
    dialogs = []
    problem_page.on('dialog', lambda dialog: (dialogs.append(dialog.type), dialog.accept()))
    problem_page.close(run_before_unload=True)
    problem_page.wait_for_event('close')
    assert dialogs == ['beforeunload']

def test_mermaid_diagrams_of_the_statement(page: Page, professor, course_repo):
    """ The Mermaid diagrams of a statement are drawn, and a wrong one keeps its source """
    course_repo.commit({ 'intro/picture/problem.html': '<h1>Picture</h1>'
        '<pre class="mermaid">graph LR\n  A --&gt; B</pre>'
        '<pre class="mermaid">graph wrong {</pre>' })
    log_in(page, professor)
    page.goto('/problem/CI0112/picture')
    diagrams = page.locator('.statement pre.mermaid')
    expect(diagrams.first.locator('svg')).to_be_visible()
    expect(diagrams.last).to_have_text('graph wrong {')

@pytest.mark.browser_errors
def test_mermaid_diagrams_cannot_run_scripts(page: Page, professor, course_repo):
    """ The labels of Mermaid diagrams never run scripts: securityLevel strict sanitizes their
    HTML with DOMPurify. Chrome reports the handler that DOMPurify parses in its inert document as
    a violation of the CSP, and the image left without handler is not found """
    dialogs = []
    page.on('dialog', lambda dialog: (dialogs.append(dialog.message), dialog.dismiss()))
    course_repo.commit({ 'intro/picture/problem.html': '<h1>Picture</h1><pre class="mermaid">'
        'graph LR\n  A["&lt;img src=x onerror=alert(1)&gt;"] --&gt; B["&lt;script&gt;alert(2)'
        '&lt;/script&gt;"]</pre>' })
    log_in(page, professor)
    page.goto('/problem/CI0112/picture')
    expect(page.locator('.statement pre.mermaid svg')).to_be_visible()
    expect(page.locator('.statement [onerror], .statement svg script')).to_have_count(0)
    assert not dialogs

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
    expect(image).to_have_attribute('src',
        f'/problem/CI0112/picture/files/img/a.png?commit={course_repo.head()}')
    expect(page.locator('.statement a[href="#content_intro"]')).not_to_have_attribute('target',
        '_blank')

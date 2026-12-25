""" Problems: the problem page and the problem that the browser gets, the files of problem folders
written by professors, and the runs of solutions, with a fake backend: what the backend receives,
the answers, limits of runs, failures of the backend, the test cases of users, the versions of
the student repo, and the keys of the language server. Grades are in test_grades.py, which uses
the helpers of runs of this module. See "Code runs", "Problem configuration", "Problem
statements", and "Student repos" in design/readme.adoc """
import datetime
import json
import re
import shutil
import subprocess

import itsdangerous
import pytest
import requests
import urllib3

import conftest
import support
import vyg
import backends
from courses.course_section import NO_SECTION_CODE, Enrollment
from db import db
from content.material_cache import MaterialCache
from runs import Run
from users import Progress

app = conftest.app
SOLUTION = { 'solution.c': '#include <stdio.h>\nint main() { return 0; }\n' }

def run(client, problem: str = 'sum', language: str = 'C', files: dict = None, **fields):
    """ Send a run of the solution to the problem of the sample course """
    return client.post_json(f'/problem/CI0112/{problem}', { 'action': 'run',
        'language': language, 'files': SOLUTION if files is None else files, **fields })

def fetch(client, problem: str = 'sum') -> dict:
    """ Return the problem that the browser gets """
    response = client.post_json(f'/problem/CI0112/{problem}', { 'action': 'fetch_problem' })
    assert response.status_code == 200, response.text
    return response.get_json()

def age_runs(seconds: int = 10):
    """ Make the runs of the database older, so the next run is not too soon """
    with app.app_context():
        db.session.execute(db.update(Run).values(started=Run.started
            - datetime.timedelta(seconds=seconds)))
        db.session.commit()

def runs() -> list:
    """ Return the runs of the database, detached from its session """
    with app.app_context():
        rows = db.session.scalars(db.select(Run).order_by(Run.id)).all()
        db.session.expunge_all()
        return rows

@pytest.fixture(name='teaching')
def fixture_teaching(client, professor, course_repo):
    """ The professor of the sample course, logged in """
    assert course_repo
    client.login(professor)
    return client

@pytest.fixture(name='studying')
def fixture_studying(client, student, course_repo):
    """ A student enrolled in a section of the sample course, logged in """
    assert course_repo
    support.enroll(app, student, support.add_section(app, year=2026, term='II', number=2))
    client.login(student)
    return client

# Problem page -------------------------------------------------------------------------------------

def test_problem_page(teaching):
    """ The problem page has its statement and the timeout of the runs of the browser """
    response = teaching.get('/problem/CI0112/sum')
    assert response.status_code == 200
    assert 'Write the sum of two numbers.' in response.text
    # The longest wait for a backend in a language of the problem, 5 + 30 + 30 seconds, plus 10
    assert 'data-run-timeout="85' in response.text or 'data-run-timeout=85' in response.text
    # The limits of the solutions, which the page checks before a run
    for name, value in (('files', 32), ('file-size', 16384), ('size', 2**20), ('tests', 32)):
        assert (f'data-max-solution-{name}="{value}"' in response.text
            or f'data-max-solution-{name}={value}' in response.text)
    assert teaching.get('/problem/CI0112/missing').status_code == 404
    assert teaching.get('/problem/CI0112/intro').status_code == 404

def test_problem_of_the_browser_hides_the_hidden_tests(teaching):
    """ Hidden test cases are sent without their input and output, and languages without initial
    code get the default code """
    problem = fetch(teaching)
    assert problem['tests'][0]['stdin'] == '1 2\n' and problem['tests'][0]['stdout'] == '3\n'
    assert problem['tests'][1] == { 'hidden': True, 'points': 2 }
    assert '42' not in json.dumps(problem) and '20 22' not in json.dumps(problem)
    assert problem['languages'] == ['C']
    assert problem['initial_code_for'] == { 'C': { 'solution.c': '// Sum two numbers\n' } }
    assert 'never served' not in json.dumps(problem)
    echo = fetch(teaching, 'echo')
    assert echo['languages'] == ['C', 'Python'] and echo['initial_code_for']['Python'] == {
        'solution.py': '' } and list(echo['initial_code_for']['C']) == ['solution.c']

def test_initial_code_of_several_files(teaching, course_repo):
    """ The initial folder has the files of the solutions of each language, the main file first
    and the others by name. The other files and subfolders are skipped with a warning for the
    professor, and the hidden ones without it """
    course_repo.commit({ 'intro/sum/initial/tree.h': '// tree\n',
        'intro/sum/initial/a_tree.c': '// a tree\n', 'intro/sum/initial/app.py': '# app\n',
        'intro/sum/initial/game.py': '# game\n', 'intro/sum/initial/readme.adoc': 'Read',
        'intro/sum/initial/src/util.c': '// util\n', 'intro/sum/initial/.gitkeep': '' })
    problem = fetch(teaching)
    # The problem supports the languages of its initial code
    assert problem['languages'] == ['C', 'Python']
    assert list(problem['initial_code_for']['C'].items()) == [('solution.c',
        '// Sum two numbers\n'), ('a_tree.c', '// a tree\n'), ('tree.h', '// tree\n')]
    assert list(problem['initial_code_for']['Python']) == ['app.py', 'game.py']
    page = teaching.get('/problem/CI0112/sum').text
    assert 'Students do not get readme.adoc of the initial code' in page
    assert 'Students do not get src of the initial code' in page
    assert '.gitkeep' not in page and 'several files that may be the main one' in page
    # Without solution.py, the main file is the only one that writes the entry point of Python
    course_repo.commit({ 'intro/sum/initial/game.py': 'if __name__ == "__main__":\n  pass\n' })
    assert list(fetch(teaching)['initial_code_for']['Python']) == ['game.py', 'app.py']
    assert 'several files' not in teaching.get('/problem/CI0112/sum').text

@pytest.mark.parametrize('case', [
    # The file of the default name is the main one
    ({ 'solution.c': '', 'a.c': 'int main() {}' }, ['solution.c', 'a.c'], False),
    # The only file of the extension of the language, before its headers
    ({ 'a.h': '', 'tree.c': '' }, ['tree.c', 'a.h'], False),
    # A language without a file of its extension gets the default main file
    ({ 'tree.h': '// tree' }, ['solution.c', 'tree.h'], False),
    # The only one that writes the entry point of the program
    ({ 'a.c': '', 'b.c': 'int  main (void) {}' }, ['b.c', 'a.c'], False),
    # Several, or none of them, write it: the first by name, with a warning
    ({ 'b.c': 'int main() {}', 'a.c': 'int main() {}' }, ['a.c', 'b.c'], True),
    ({ 'b.c': '', 'a.c': '' }, ['a.c', 'b.c'], True),
])
def test_main_file_of_the_initial_code(teaching, course_repo, case):
    """ The main file of the initial code is the one of the default name, or else the only one
    with the extension of the language, or else the only one that writes the entry point of the
    program, or else the first by name, with a warning. The case has the files, their order, and
    whether the professor gets the warning """
    files, order, warned = case
    removed = () if 'solution.c' in files else ('intro/sum/initial/solution.c',)
    course_repo.commit({ f'intro/sum/initial/{name}': code for name, code in files.items() },
        removed)
    assert list(fetch(teaching)['initial_code_for']['C']) == order
    page = teaching.get('/problem/CI0112/sum').text
    assert ('several files that may be the main one' in page) == warned

def test_initial_code_of_the_configuration_file(teaching, course_repo):
    """ The configuration file may have the initial code instead of the folder, with the format
    of the folder, and a value of another format is ignored with a warning """
    course_repo.commit({ 'intro/sum/vygoj.json': json.dumps({ 'initial_code_for': { 'c': {
        'list.h': '// list\n', 'main.c': '// main\n' } } }) })
    assert fetch(teaching)['initial_code_for'] == { 'C': { 'main.c': '// main\n',
        'list.h': '// list\n' } }
    for value in ({ 'C': '// old format' }, { 'C': { 'main.py': '' } }, { 'C': { 'a.c': 1 } },
            { 'C': { '../a.c': '' } }, ['C']):
        course_repo.commit({ 'intro/sum/vygoj.json': json.dumps({ 'initial_code_for': value }) })
        assert fetch(teaching)['initial_code_for'] == { 'C': { 'solution.c':
            '// Sum two numbers\n' } }, value
        assert 'ignored the field initial_code_for' in teaching.get('/problem/CI0112/sum').text
    # A language that VygOJ does not have is ignored with a warning, and the others are used
    course_repo.commit({ 'intro/sum/vygoj.json': json.dumps({ 'initial_code_for': {
        'Rust': { 'main.rs': '' }, 'py': { 'main.py': '# main\n' } } }) })
    assert fetch(teaching)['initial_code_for'] == { 'Python': { 'main.py': '# main\n' } }
    assert 'ignored the languages Rust' in teaching.get('/problem/CI0112/sum').text

def test_statements_are_sanitized(teaching):
    """ Statements lose scripts, handlers, and frames, their ids get a prefix, and their images
    are served from the folder of the problem """
    problem = fetch(teaching, 'picture')
    statement = problem['statement']
    assert '<script' not in statement and 'onclick' not in statement and 'iframe' not in statement
    # With the version of the course, which its files take
    assert re.search(r'src="/problem/CI0112/picture/files/img/a\.png\?commit=[0-9a-f]{40}"',
        statement)
    assert 'id="content_intro"' in statement and 'href="#content_intro"' in statement
    page = teaching.get('/problem/CI0112/picture').text
    assert 'alert(' not in page

def test_warnings_only_for_the_professor(client, professor, admin, course_repo):
    """ The professor who owns the repo sees what the judge skipped of the configuration file of a
    problem; nobody else does """
    course_repo.commit({ 'intro/sum/vygoj.json': json.dumps({ 'max_duration': 'long',
        'languages': ['rust'] }) })
    client.login(professor)
    page = client.get('/problem/CI0112/sum').text
    assert 'ignored the field max_duration' in page and 'rust' in page
    client.login(admin)
    page = client.get('/problem/CI0112/sum').text
    assert 'ignored the field max_duration' not in page

def test_problem_folder_out_of_the_repo(teaching, course_repo):
    """ A folder of a problem out of its repo is not read, and the fields of the catalog that its
    configuration file would check are checked too """
    catalog = json.loads(support.SAMPLE_FILES['vygoj.json'])
    catalog['progra1']['contents'][0]['contents'].append({ 'type': 'problem', 'name': 'escape',
        'folder': '../../../../..', 'min_solution_tests': 'two' })
    course_repo.commit({ 'vygoj.json': json.dumps(catalog) })
    response = teaching.get('/problem/CI0112/escape')
    assert response.status_code == 200
    problem = fetch(teaching, 'escape')
    assert problem.get('tests') is None and 'min_solution_tests' not in problem

def test_problems_that_git_cannot_read(teaching, monkeypatch):
    """ A problem whose files git cannot read (e.g. it takes too long) answers 503, without the
    details of git, and is not kept: the next request loads it """
    # The course is loaded, but not its problems
    assert teaching.get('/course/CI0112').status_code == 200
    support.check_unreadable_files(teaching, '/problem/CI0112/sum', monkeypatch)

def test_symbolic_links_are_not_read(teaching, course_repo, tmp_path):
    """ Symbolic links committed to a repo are never followed, also to files of the repo: a
    statement, test case, or initial code that is a link is skipped with a warning for the
    professor """
    secret = tmp_path / 'secret.md'
    secret.write_text('# The secret of the server')
    course_repo.commit({}, removed=('intro/echo/problem.md', 'intro/sum/initial/solution.c'),
        links={ 'intro/echo/a.md': str(secret), 'intro/sum/tests/input003.txt': str(secret),
        'intro/sum/tests/output003.txt': '../../echo/a.md',
        'intro/sum/initial/solution.c': '../solutions/solution.c' })
    page = teaching.get('/problem/CI0112/echo').text
    assert 'secret of the server' not in page and 'a.md is a symbolic link' in page
    page = teaching.get('/problem/CI0112/sum').text
    for file in ('tests/input003.txt', 'tests/output003.txt', 'initial/solution.c'):
        assert f'{file} is a symbolic link' in page, file
    problem = fetch(teaching)
    # The test case 002 is hidden, so the page does not get its files
    assert [test.get('stdin', '') for test in problem['tests']] == ['1 2\n', '', '']
    assert 'professor' not in json.dumps(problem)

def test_test_case_without_output_file(teaching, course_repo):
    """ A test case without its output file is skipped, with a warning for the professor, and
    the problem still works (#180). Its settings are not reported as unknown """
    course_repo.commit({ 'intro/sum/tests/input003.txt': '5 5\n',
        'intro/sum/vygoj.json': json.dumps({ 'tests': { '003': { 'points': 5 } } }) })
    page = teaching.get('/problem/CI0112/sum')
    assert page.status_code == 200
    assert 'tests/input003.txt has no output file' in page.text
    assert 'ignored the test case 003' not in page.text
    assert len(fetch(teaching)['tests']) == 2

def test_files_that_are_not_utf8(teaching, course_repo):
    """ A test case or statement that is not UTF-8 does not break the problem page: its invalid
    characters are replaced, with a warning for the professor (#180) """
    course_repo.commit({ 'intro/sum/tests/input001.txt': 'Canción\n'.encode('latin-1'),
        'intro/echo/problem.md': '# Echo\n\nCanción\n'.encode('latin-1') })
    page = teaching.get('/problem/CI0112/sum')
    assert page.status_code == 200 and 'tests/input001.txt is not in UTF-8' in page.text
    assert fetch(teaching)['tests'][0]['stdin'] == 'Canci\ufffdn\n'
    page = teaching.get('/problem/CI0112/echo')
    assert page.status_code == 200 and 'problem.md is not in UTF-8' in page.text

def test_line_endings_of_files(teaching, course_repo):
    """ Files written with Windows line endings are read with \\n """
    course_repo.commit({ 'intro/sum/tests/output001.txt': '3\r\n' })
    assert fetch(teaching)['tests'][0]['stdout'] == '3\n'

ASCIIDOCTOR = shutil.which('asciidoctor')

@pytest.mark.skipif(not ASCIIDOCTOR, reason='asciidoctor is not installed')
def test_asciidoc_statements_include_files_of_their_folder(teaching, course_repo, tmp_path):
    """ An Asciidoc statement includes files of its problem folder, e.g. a test case, read from
    the repo, but never files out of the folder, nor through symbolic links """
    secret = tmp_path / 'secret.txt'
    secret.write_text('The secret of the server')
    course_repo.commit({ 'intro/echo/problem.adoc': '= Echo\n\n----\ninclude::tests/input000.txt[]'
        '\n----\n\ninclude::../sum/problem.md[]\n\ninclude::link.txt[]\n',
        'intro/echo/tests/input000.txt': 'Included text\n' },
        removed=('intro/echo/problem.md',), links={ 'intro/echo/link.txt': str(secret) })
    statement = fetch(teaching, 'echo')['statement']
    assert 'Included text' in statement
    assert 'Write the sum' not in statement and 'secret of the server' not in statement

@pytest.mark.skipif(not ASCIIDOCTOR, reason='asciidoctor is not installed')
def test_statements_in_asciidoc(teaching, course_repo):
    """ Asciidoc statements are converted to HTML. One that Asciidoctor cannot convert, e.g. not
    UTF-8, leaves the problem without statement, with a warning for the professor that has no
    path of the server (#180) """
    course_repo.commit({ 'intro/echo/problem.adoc': '= Echo\n\nWrite *what* you read.\n' },
        removed=('intro/echo/problem.md',))
    assert 'Write <strong>what</strong> you read.' in fetch(teaching, 'echo')['statement']
    course_repo.commit({ 'intro/echo/problem.adoc': '= Eco\n\nCanción\n'.encode('latin-1') })
    page = teaching.get('/problem/CI0112/echo')
    assert page.status_code == 200 and 'problem.adoc could not be converted' in page.text
    assert course_repo.path not in page.text and 'invalid byte' not in page.text

@pytest.mark.skipif(not ASCIIDOCTOR, reason='asciidoctor is not installed')
def test_mermaid_diagrams_in_asciidoc(teaching, course_repo):
    """ The [mermaid] blocks of Asciidoc statements keep their source, escaped and without
    callouts, in a listing with the mermaid role, which the problem page draws """
    course_repo.commit({ 'intro/echo/problem.adoc': '= Echo\n\n.Design\n[mermaid]\n----\n'
        'include::img/design.mmd[]\n----\n\n[mermaid]\n....\ngraph LR\n  b --> c <1>\n....\n',
        'intro/echo/img/design.mmd': 'graph LR\n  a --> b\n' },
        removed=('intro/echo/problem.md',))
    statement = fetch(teaching, 'echo')['statement']
    assert statement.count('<div class="listingblock mermaid">') == 2
    assert '<div class="title">Design</div>' in statement
    assert '<pre>graph LR\n  a --&gt; b</pre>' in statement
    assert '<pre>graph LR\n  b --&gt; c &lt;1&gt;</pre>' in statement

@pytest.mark.parametrize('stop, warning', [
    (support.stop_asciidoctor(subprocess.TimeoutExpired('asciidoctor', 30)),
        'asciidoctor takes more than 30 seconds for it'),
    (support.stop_asciidoctor(stderr=support.MEMORY_ERRORS),
        'asciidoctor needs more than 1073741824 bytes of memory for it'),
    (support.stop_asciidoctor(FileNotFoundError('asciidoctor')),
        'problem.adoc could not be converted')])
def test_statements_that_take_too_long(teaching, course_repo, monkeypatch, stop, warning):
    """ A statement that Asciidoctor does not convert in time or with its memory, or an
    Asciidoctor that is missing, leaves the problem without statement, with a warning for the
    professor that tells why (#180) """
    course_repo.commit({ 'intro/echo/problem.adoc': '= Echo\n' },
        removed=('intro/echo/problem.md',))
    monkeypatch.setattr('content.document.run_bounded', stop)
    page = teaching.get('/problem/CI0112/echo')
    assert page.status_code == 200 and warning in page.text

def test_problem_with_an_invalid_name(teaching, course_repo):
    """ A problem whose name cannot be a ref of git shows a warning to its professor, and nobody
    runs it """
    catalog = json.loads(support.SAMPLE_FILES['vygoj.json'])
    catalog['progra1']['contents'][0]['contents'].append({ 'type': 'problem', 'name': 'dos.puntos',
        'folder': 'sum' })
    course_repo.commit({ 'vygoj.json': json.dumps(catalog) })
    assert 'so nobody can run the problem' in teaching.get('/problem/CI0112/dos.puntos').text
    response = run(teaching, 'dos.puntos')
    assert response.status_code == 400 and 'name is not valid' in response.get_json()['error']

# Runs ---------------------------------------------------------------------------------------------

def test_run(teaching, backend, course_repo, log_events, data_folder):
    """ A run sends the backend the fields of the problem that judge it, with the effective
    limits, every test case, the solution, and its context; answers the result as it came;
    stores the grade, the solution in the student repo, and the code in the log """
    response = run(teaching)
    assert response.status_code == 200
    assert response.get_json() == support.passed_result(backend.submissions[0])
    submission = backend.submissions[0]
    problem = submission['problem']
    assert set(problem) <= { 'allow_indeterminism', 'languages', 'max_threads', 'min_threads',
        'must_contain', 'name', 'tools', 'min_duration', 'max_duration', 'max_total_duration',
        'max_output_size', 'tests' }
    assert (problem['max_duration'], problem['max_total_duration'], problem['max_output_size']) == (
        2, 30, 16 * 1024)
    assert [test.get('stdin') for test in problem['tests']] == ['1 2\n', '20 22\n']
    assert problem['tests'][1]['hidden'] is True and problem['tests'][1]['points'] == 2
    # The problem has test cases, so the solution has only its code without test cases of the user
    assert submission['solution'] == { 'language': 'C', 'files': SOLUTION }
    context = submission['context']
    event = log_events('run_new')[0]
    assert context == { 'run_guid': event['guid'], 'user': 'prof', 'role': 'P',
        'address': '127.0.0.1', 'course': 'CI0112', 'section_code': NO_SECTION_CODE,
        'material': 'sum', 'type': 'problem', 'course_commit': course_repo.head(),
        'problem_commit': course_repo.head() }
    assert backend.requests[0]['uri'] == 'http://backend.invalid:9090/run'
    assert backend.requests[0]['timeout'] == (5, 60) and backend.requests[0]['stream']
    assert event['section_code'] == NO_SECTION_CODE
    data = event['data']
    assert (data['language'], data['problem_folder'], data['status'], data['passed']) == ('C',
        'prof/courses/intro/sum', 'passed', 2)
    assert data['student_commit'] and data['src'][0]['name'] == 'solution.c'
    code = data_folder / 'log' / f'log-{event["time"][:4]}{event["time"][5:7]}-code.txt'
    assert SOLUTION['solution.c'] in code.read_text()
    with app.app_context():
        assert db.session.scalar(db.select(Progress.grade)) == 100
    assert runs()[0].finished and runs()[0].result

def test_run_of_a_student(studying, backend, log_events):
    """ A student saves the solution in the branch of their section """
    assert run(studying).status_code == 200
    assert backend.submissions[0]['context']['role'] == 'S'
    assert log_events('run_new')[0]['section_code'] == '2026b00002'
    versions = studying.get('/problem/CI0112/sum/versions?language=C').get_json()
    assert len(versions) == 1
    files = studying.get(f'/problem/CI0112/sum/versions/{versions[0][0]}?language=C')
    assert files.get_json() == SOLUTION
    assert 'immutable' in files.headers['Cache-Control']

def test_runs_without_test_cases(teaching, backend):
    """ A problem without test cases sends the input and arguments of the student in the
    solution, which the backend runs without comparing outputs, and is not graded. A problem with
    test cases does not send them """
    assert run(teaching, 'echo', stdin='hello', args="'one' 'two'").status_code == 200
    submission = backend.submissions[0]
    assert submission['problem']['tests'] == []
    assert (submission['solution']['stdin'], submission['solution']['args']) == ('hello',
        "'one' 'two'")
    assert support.count(app, Progress) == 0
    age_runs()
    assert run(teaching, stdin='hello', args='one').status_code == 200
    assert {'stdin', 'args'}.isdisjoint(backend.submissions[1]['solution'])

def test_repeated_submission(teaching, backend, log_events):
    """ The same code is answered with the result of the last run, without running it, also
    right after it """
    first = run(teaching)
    second = run(teaching)
    assert second.status_code == 200 and second.get_json() == first.get_json()
    assert len(backend.submissions) == 1
    assert [(event['event'], event['section_code']) for event in log_events('run_new',
        'run_repeated')] == [('run_new', NO_SECTION_CODE), ('run_repeated', NO_SECTION_CODE)]
    age_runs()
    run(teaching, files={ 'solution.c': 'int main() { return 1; }' })
    age_runs()
    run(teaching)
    assert len(backend.submissions) == 3

def test_repeated_submission_in_another_section(client, student, backend, course_repo,
        log_events):
    """ The same code as the last run of the problem in another section of the user, e.g. one
    that they took before, runs again, so it is graded and saved in their new section (#95) """
    assert course_repo
    first, second = support.add_section(app, number=1), support.add_section(app, number=2)
    support.enroll(app, student, first)
    client.login(student)
    assert run(client).status_code == 200
    with app.app_context():
        db.session.execute(db.update(Enrollment).values(section_id=second))
        db.session.commit()
    age_runs()
    assert run(client).status_code == 200
    assert len(backend.submissions) == 2
    assert [event['section_code'] for event in log_events('run_new')] == ['2026b00001',
        '2026b00002']
    assert len(client.get('/problem/CI0112/sum/versions?language=C').get_json()) == 1
    with app.app_context():
        assert sorted(db.session.scalars(db.select(Progress.section_code))) == ['2026b00001',
            '2026b00002']

def test_repeated_submission_after_a_change_of_the_problem(teaching, backend, course_repo):
    """ A result is not reused after the professor changes the test cases of the problem """
    run(teaching)
    course_repo.commit({ 'intro/sum/tests/output001.txt': '4\n' })
    age_runs()
    run(teaching)
    assert len(backend.submissions) == 2

def test_runs_too_soon(teaching, backend, log_events):
    """ A run 5 seconds after the last one is rejected with Retry-After, and logged in English """
    run(teaching)
    response = run(teaching, files={ 'solution.c': 'int main() { return 1; }' })
    assert response.status_code == 429
    assert 1 <= int(response.headers['Retry-After']) <= 5
    assert 'before running again' in response.get_json()['error']
    rejected = log_events('run_rejected')[0]
    assert rejected['data']['reason'].startswith('Wait')
    assert rejected['section_code'] == NO_SECTION_CODE
    assert len(backend.submissions) == 1

def test_one_run_at_a_time(teaching, professor, backend):
    """ A run is rejected while the previous one has not finished, unless that one is stale """
    with app.app_context():
        db.session.add(Run(user_id=professor.id, course='CI0112', section_code=NO_SECTION_CODE,
            problem='echo', code_hash='x',
            started=datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=30)))
        db.session.commit()
    response = run(teaching)
    assert response.status_code == 429 and 'not finished' in response.get_json()['error']
    age_runs(200)
    assert run(teaching).status_code == 200
    assert len(backend.submissions) == 1

def test_runs_per_hour(teaching, professor, backend):
    """ A user runs up to 120 times per hour """
    now = datetime.datetime.now(datetime.timezone.utc)
    with app.app_context():
        db.session.add_all(Run(user_id=professor.id, course='CI0112',
            section_code=NO_SECTION_CODE, problem='echo', code_hash=str(number),
            started=now - datetime.timedelta(minutes=59, seconds=-number), finished=now)
            for number in range(app.config['MAX_RUNS_PER_HOUR']))
        db.session.commit()
    response = run(teaching)
    assert response.status_code == 429 and 'runs in an hour' in response.get_json()['error']
    assert not backend.submissions

def add_runs(user_id: int, *times: tuple):
    """ Add runs of the user to the database, each one (seconds since it started, seconds that it
    took, or None if it is running) """
    now = datetime.datetime.now(datetime.timezone.utc)
    with app.app_context():
        db.session.add_all(Run(user_id=user_id, course='CI0112', section_code=NO_SECTION_CODE,
            problem='echo', code_hash='x', started=now - datetime.timedelta(seconds=ago),
            finished=None if took is None else now - datetime.timedelta(seconds=ago - took))
            for ago, took in times)
        db.session.commit()

def test_busy_judge(teaching, student, backend, monkeypatch, log_events):
    """ A run that finds every slot of the backends taken (the capacity that they tell in their
    status) waits, and it is logged in English. Stale runs do not count, and without the status of
    the backends the load does not limit the runs """
    add_runs(student.id, *[(30, None)] * backend.slots)
    response = run(teaching)
    assert response.status_code == 429 and response.headers['Retry-After'] == '5'
    assert 'The judge is busy' in response.get_json()['error']
    assert log_events('run_rejected')[0]['data']['reason'] == ('The judge is busy running the '
        'solutions of other users. Try again in 5 seconds.')
    assert not backend.submissions
    with monkeypatch.context() as patch:
        patch.setattr(backends, '_known_slots', {})
        patch.setattr(backend, 'slots', 'many')
        assert run(teaching).status_code == 200
    age_runs(200)
    response = run(teaching, files={ 'solution.c': 'int main() { return 1; }' })
    assert response.status_code == 200 and len(backend.submissions) == 2

def test_fair_share(teaching, professor, student, make_user, backend):
    """ While the runs in progress take half the capacity, a user whose runs of the last 10
    minutes took more than their share waits until their oldest runs leave the window: the
    capacity of 2 runs for 600 s, shared by 4 users, gives 300 s each """
    backend.slots = 2
    add_runs(student.id, (60, None))
    add_runs(make_user('bob').id, (300, 10))
    add_runs(make_user('cy').id, (100, 10))
    add_runs(professor.id, (500, 200), (250, 150))
    response = run(teaching)
    assert response.status_code == 429 and 'your share' in response.get_json()['error']
    # The first run leaves the window in 100 seconds, and the other one is within the share
    assert 99 <= int(response.headers['Retry-After']) <= 101
    assert 'Try again in 2 minutes' in response.get_json()['error']
    with app.app_context():
        db.session.execute(db.update(Run).filter_by(user_id=student.id).values(
            finished=db.func.now()))
        db.session.commit()
    assert run(teaching).status_code == 200

def test_busy_backends(teaching, backend, monkeypatch, log_events):
    """ A run goes to another backend when one has all its slots taken. If all of them have,
    the user waits, and the run is logged as failed with the reason """
    uris = ['http://backend1.invalid:9090', 'http://backend2.invalid:9090']
    monkeypatch.setitem(app.config, 'BACKENDS', uris)
    backend.busy = { uris[0] }
    assert run(teaching).status_code == 200
    assert backend.requests[-1]['uri'] == f'{uris[1]}/run' and len(backend.submissions) == 1
    backend.busy = set(uris)
    age_runs()
    response = run(teaching, files={ 'solution.c': 'int main() { return 1; }' })
    assert response.status_code == 429 and response.headers['Retry-After'] == '5'
    assert 'The judge is busy' in response.get_json()['error']
    assert [request['uri'] for request in backend.requests[-2:]] in (
        [f'{uri}/run' for uri in uris], [f'{uri}/run' for uri in reversed(uris)])
    assert log_events('run_failed')[0]['data']['reason'].startswith('The judge is busy')
    assert runs()[-1].finished and len(backend.submissions) == 1

def test_backends_down(teaching, backend, monkeypatch, log_events):
    """ A run that cannot reach a backend goes to another one, and for a minute the worker tries
    that backend last. A run that reached no backend fails, and one that found the others busy
    waits. A backend that answers a run is asked for its status again (#196) """
    uris = ['http://backend1.invalid:9090', 'http://backend2.invalid:9090']
    monkeypatch.setitem(app.config, 'BACKENDS', uris)
    backend.down = { uris[0] }
    assert run(teaching).status_code == 200
    # The first backend refused its status, so the run went to the second one first
    assert [request['uri'] for request in backend.requests] == [f'{uris[1]}/run']
    other_code = { 'solution.c': 'int main() { return 1; }' }
    backend.busy = { uris[1] }
    age_runs()
    response = run(teaching, files=other_code)
    assert response.status_code == 429 and 'The judge is busy' in response.get_json()['error']
    assert [request['uri'] for request in backend.requests[1:]] == [f'{uri}/run' for uri in
        reversed(uris)]
    backend.busy = set()
    backend.down = set(uris)
    age_runs()
    response = run(teaching, files=other_code)
    assert response.status_code == 502 and '.invalid' not in response.text
    assert len(backend.requests) == 5 and log_events('run_failed')[-1]['data'].get('reason') is None
    backend.down = set()
    age_runs()
    assert run(teaching, files=other_code).status_code == 200
    assert backends.Backends.known_slots(backend.requests[-1]['uri'].removesuffix('/run')) is None
    assert len(backend.submissions) == 2

def test_runs_that_reached_a_backend_are_not_sent_again(teaching, backend, monkeypatch):
    """ A run whose connection broke after it reached a backend may be running there, and could
    break the next one, so it fails instead of going to another backend (#196) """
    monkeypatch.setitem(app.config, 'BACKENDS', ['http://backend1.invalid:9090',
        'http://backend2.invalid:9090'])
    def answer(_):
        raise requests.ConnectionError(urllib3.exceptions.ProtocolError('Connection aborted.'))
    backend.answer = answer
    assert run(teaching).status_code == 502 and len(backend.requests) == 1

@pytest.mark.parametrize('error, status', [
    (requests.exceptions.ConnectionError('http://10.0.0.5:9090 refused'), 502),
    (requests.exceptions.ReadTimeout('http://10.0.0.5:9090 timed out'), 502),
    ('not json', 500), ('[]', 500), ('{"results": "x"}', 200),
    ('{"results": ' + '[' * 64 + ']' * 64 + '}', 500)])
def test_backend_failures(teaching, backend, log_events, error, status):
    """ A backend that is down or answers something invalid gets a generic error without its
    address, the run is logged as failed and finished, and its result is not reused """
    def answer(_):
        if isinstance(error, Exception):
            raise error
        return error
    backend.answer = answer
    response = run(teaching)
    assert response.status_code == status
    if status != 200:
        assert '10.0.0.5' not in response.text and 'Traceback' not in response.text
        assert log_events('run_failed')[0]['data']['problem_folder'] == 'prof/courses/intro/sum'
        assert runs()[0].finished and runs()[0].result is None
        backend.answer = support.passed_result
        age_runs()
        assert run(teaching).status_code == 200

def test_failures_before_the_backend_finish_the_run(teaching, backend, monkeypatch, log_events):
    """ An unexpected error while the run is kept (student repo, code of the log) ends the run
    and logs it as failed, with what was kept, so the user can run again 5 seconds later (#181) """
    def fail(*_):
        raise RuntimeError('unexpected')
    with monkeypatch.context() as patch:
        patch.setattr('problems.problem_controller.append_code', fail)
        response = run(teaching)
    assert response.status_code == 500 and 'unexpected' not in response.text
    assert runs()[0].finished and not backend.submissions
    event = log_events('run_failed')[0]
    assert event['section_code'] == NO_SECTION_CODE
    assert event['data']['student_commit'] and 'src' not in event['data']
    age_runs()
    assert run(teaching).status_code == 200 and backend.submissions

def test_failures_of_the_database_finish_the_run(teaching, backend, monkeypatch, log_events):
    """ An error of the database after the backend answered, which leaves its transaction failed,
    still ends the run and logs it as failed """
    def fail(*_):
        db.session.execute(db.text('SELECT 1 / 0'))
    with monkeypatch.context() as patch:
        patch.setattr('problems.problem_controller.Progress.store', fail)
        assert run(teaching).status_code == 500
    assert backend.submissions and runs()[0].finished and runs()[0].result is None
    assert log_events('run_failed')
    age_runs()
    assert run(teaching).status_code == 200

@pytest.mark.parametrize('status', [500, 502, 504])
def test_backend_error_status(teaching, monkeypatch, status):
    """ A backend that answers an HTTP error is not available. 503 is a busy backend, see
    test_busy_backends """
    monkeypatch.setattr('problems.problem_controller.requests.post',
        lambda *_, **__: support.fake_response(status))
    assert run(teaching).status_code == 502

@pytest.mark.parametrize('answer, reason', [
    ((400, 'Test case arguments exceed 16384 bytes\n'), 'Test case arguments exceed 16384 bytes'),
    ((400, 'x' * 1000), 'x' * 256),
    ((413, '<h1>Request Entity Too Large</h1>'), 'the run is larger than the judge accepts'),
])
def test_backend_rejections(teaching, backend, log_events, answer, reason):
    """ A backend that rejects a run, e.g. with smaller limits than the frontend, tells why, and
    the run is logged as failed """
    backend.answer = lambda _: answer
    response = run(teaching)
    assert response.status_code == 502
    assert response.get_json()['error'] == f'the judge rejected the run: {reason}'
    assert log_events('run_failed') and runs()[0].finished and runs()[0].result is None

def test_results_larger_than_any_valid_one(teaching, backend, monkeypatch):
    """ The answer of a backend is read up to the largest valid result, so a broken backend
    cannot exhaust the memory of the frontend """
    monkeypatch.setitem(app.config, 'MAX_RESULT_SIZE', 1000)
    backend.answer = lambda _: json.dumps({ 'message': 'x' * (2**20 + 6001) })
    assert run(teaching).status_code == 502
    assert runs()[0].finished and runs()[0].result is None

def test_problems_without_languages(teaching, course_repo, backend):
    """ A problem whose course and folder name no languages has the languages that VygOJ runs,
    and the runs in each of them are saved """
    catalog = json.loads(support.SAMPLE_FILES['vygoj.json'])
    del catalog['progra1']['languages']
    course_repo.commit({ 'vygoj.json': json.dumps(catalog) })
    languages = fetch(teaching, 'echo')['languages']
    assert set(languages) <= set(vyg.SOLUTION_EXTENSIONS)
    for language in languages:
        extension = vyg.EXTENSION_LANGUAGES[language]
        for code in ('// first', '// second'):
            age_runs()
            response = run(teaching, 'echo', language, { f'main.{extension}': code })
            assert response.status_code == 200, (language, response.text)
    assert backend.submissions

# Invalid runs -------------------------------------------------------------------------------------

@pytest.mark.parametrize('body', [None, 'not json', [], { 'action': 'delete' },
    { 'action': 'run', 'language': 1 }, { 'action': 'run', 'language': 'C', 'stdin': 5 },
    { 'action': 'run', 'language': 'C', 'args': ['a'] },
    { 'action': 'run', 'language': 'C', 'files': SOLUTION,
        'tests': json.loads('[' * 64 + ']' * 64) }])
def test_invalid_messages(teaching, backend, body):
    """ Messages that are not valid JSON objects with a known action are rejected, as the ones
    nested more than vyg.MAX_JSON_DEPTH levels """
    data = json.dumps(body) if body is not None else ''
    response = teaching.post('/problem/CI0112/sum', data=data, content_type='application/json')
    assert response.status_code == 400 and response.get_json()['error'] == 'invalid message'
    assert not backend.submissions

@pytest.mark.parametrize('fields, error', [
    ({ 'language': 'Java' }, 'language not enabled'),
    ({ 'language': 'Brainfuck' }, 'language not enabled'),
    ({ 'files': {} }, 'Missing source code'),
    ({ 'files': ['solution.c'] }, 'Missing source code'),
    ({ 'files': { 'solution.py': 'x' } }, 'Invalid file name'),
    ({ 'files': { '../solution.c': 'x' } }, 'Invalid file name'),
    ({ 'files': { '-o.c': 'x' } }, 'Invalid file name'),
    ({ 'files': { 'solution.c': 'x', 'other.java': 'x' } }, 'Invalid file name'),
    ({ 'files': { 'solution.c': 1 } }, 'Invalid source code'),
    ({ 'files': { 'solution.c': 'x', 'Solution.C': 'x' } }, 'Invalid file name'),
    ({ 'files': { 'a.c': 'x', 'A.h': 'x', 'a.h': 'x' } }, 'Two files have the same name'),
    ({ 'files': { f'f{n}.c': 'x' for n in range(33) } }, 'at most 32 files'),
    ({ 'files': { 'solution.c': 'x' * (16 * 1024 + 1) } }, 'solution.c exceeds 16384 bytes'),
    ({ 'files': { 'solution.c': '\ud800' } }, 'Invalid source code'),
    ({ 'args': 'x' * (16 * 1024 + 1) }, 'The input and the arguments exceed 16384 bytes each'),
    ({ 'stdin': 'ñ' * (8 * 1024 + 1) }, 'The input and the arguments exceed 16384 bytes each'),
    ({ 'stdin': '\udfff' }, 'Invalid input or arguments'),
    ({ 'args': "'a" }, 'Invalid arguments'),
    ({ 'tests': [{ 'stdin': 'x' * (16 * 1024 + 1) }] },
        'A test case of the student exceeds 16384 bytes'),
    ({ 'tests': [{ 'stdout': '\ud800' }] }, 'Invalid test cases of the student'),
    ({ 'tests': [{}] * 33 }, 'The student has more than 32 test cases'),
    ({ 'tests': 'all' }, 'Invalid test cases of the student'),
    ({ 'tests': [{ 'args': 'a\\' }] }, 'Invalid arguments in a test case of the student'),
    ({ 'tests': [{ 'stdin': 'x' * 16 * 1024, 'stdout': 'x' * 16 * 1024 }] * 32 },
        'The solution and its test cases exceed 1048576 bytes'),
])
def test_invalid_runs(teaching, backend, fields, error):
    """ Runs that the backend would reject are answered with the reason, without running """
    response = teaching.post_json('/problem/CI0112/sum', { 'action': 'run', 'language': 'C',
        'files': SOLUTION, **fields })
    assert response.status_code == 400 and error in response.get_json()['error']
    assert not backend.submissions and not runs()

def test_visitors_cannot_run(client, backend, course_repo):
    """ Only logged users run code, also when a robot posts the run """
    assert course_repo
    response = run(client)
    assert response.status_code == 401 and not backend.submissions

def test_suspended_users_cannot_run(teaching, professor, backend):
    """ A user suspended after logging in cannot run code """
    with app.app_context():
        db.session.execute(db.text("UPDATE users SET status = 'suspended' WHERE id = :id"),
            { 'id': professor.id })
        db.session.commit()
    assert run(teaching).status_code == 401 and not backend.submissions

# Sizes of problems and runs -----------------------------------------------------------------------

def test_large_test_cases_are_cut_in_the_page(teaching, backend, course_repo):
    """ The page gets the files of the visible test cases cut to MAX_EXCERPT_SIZE bytes, ending
    with (end of excerpt), and the backend gets them whole """
    stdin = 'ñ' * 10_000 + '\n'
    course_repo.commit({ 'intro/sum/tests/input001.txt': stdin })
    test = fetch(teaching)['tests'][0]
    assert test['stdin'] == 'ñ' * 8 * 1024 + '\n(end of excerpt)' and test['stdout'] == '3\n'
    run(teaching)
    assert backend.submissions[0]['problem']['tests'][0]['stdin'] == stdin

def test_runs_travel_in_utf8(teaching, backend):
    """ The texts of a run travel to the backend as they are in UTF-8, without escapes, so runs
    with characters beyond ASCII fit in the body that the backend accepts """
    run(teaching, tests=[{ 'stdin': 'ñandú ' * 100 }])
    body = backend.requests[0]['body']
    assert body.count('ñandú'.encode()) == 100 and b'\\u00f1' not in body

def test_outputs_of_many_visible_test_cases(teaching, backend):
    """ The outputs of the visible test cases, stdout and stderr, and of the compiler share
    MAX_RESULT_SIZE, so each one is shorter when there are many: the problem has one visible test
    case, and the user adds 32 """
    run(teaching)
    assert backend.submissions[0]['problem']['max_output_size'] == 16 * 1024
    age_runs()
    run(teaching, tests=[{ 'stdin': str(number) } for number in range(32)])
    assert backend.submissions[1]['problem']['max_output_size'] == 2**20 // 67

@pytest.mark.parametrize('case', [
    ({ 'intro/sum/tests/args001.txt': 'x' * (16 * 1024 + 1) }, {},
        'The arguments of the test case 1 have more than 16384 bytes'),
    ({ 'intro/sum/vygoj.json': json.dumps({ 'tests': { '001': { 'args': 'ñ' * 8193 } } }) }, {},
        'The arguments of the test case 1 have more than 16384 bytes'),
    ({ 'intro/sum/initial/tree.h': '//' + 'x' * 16 * 1024 }, {},
        'The file tree.h of the initial code of C has more than 16384 bytes'),
    ({ 'intro/sum/vygoj.json': json.dumps({ 'initial_code_for': { 'C': { 'solution.c':
        'x' * 20 } } }) }, { 'MAX_INITIAL_CODE_SIZE': 10 },
        'The initial code has more than 10 bytes'),
    ({ 'intro/sum/initial/extra.c': 'x' * 20 }, { 'MAX_INITIAL_CODE_SIZE': 30 },
        'The initial code has more than 30 bytes'),
    ({ f'intro/sum/initial/tree{number}.h': '' for number in range(32) }, {},
        'The initial code of C has more than 32 files'),
    ({ f'intro/sum/initial/note{number}.txt': '' for number in range(256) }, {},
        'The initial folder has more than 256 files'),
    ({ 'intro/sum/vygoj.json': json.dumps({ 'tests': [{ 'stdin': str(number) }
        for number in range(65)] }) }, {}, 'The problem has more than 64 test cases'),
    ({ f'intro/sum/tests/{kind}{number:03}.txt': '' for number in range(3, 66)
        for kind in ('input', 'output') }, {}, 'The problem has more than 64 test cases'),
    ({}, { 'MAX_PROBLEM_SIZE': 10 }, 'The test cases have more than 10 bytes together'),
])
def test_problems_beyond_the_limits_do_not_run(teaching, backend, course_repo, monkeypatch, case):
    """ A problem whose test cases or initial code exceed the sizes that the backends accept
    loads, with a warning for its professor, but nobody can run it. The case has the files changed
    in the problem, the settings of config.py, and the warning """
    files, settings, warning = case
    for name, value in settings.items():
        monkeypatch.setitem(app.config, name, value)
    if files:
        course_repo.commit(files)
    page = teaching.get('/problem/CI0112/sum')
    assert page.status_code == 200 and warning in page.text
    response = run(teaching)
    assert response.status_code == 400
    assert 'exceed the limits of the judge' in response.get_json()['error']
    assert not backend.submissions

def test_large_test_cases_get_a_warning(teaching, backend, monkeypatch):
    """ A test case larger than TEST_SIZE_WARNING gets a warning for its professor, and runs """
    monkeypatch.setitem(app.config, 'TEST_SIZE_WARNING', 6)
    page = teaching.get('/problem/CI0112/sum').text
    assert 'The test case 2 has more than 6 bytes' in page and 'The test case 1 ' not in page
    assert run(teaching).status_code == 200 and len(backend.submissions) == 1

def test_statements_larger_than_the_limit(teaching, course_repo, monkeypatch):
    """ A statement larger than MAX_STATEMENT_SIZE is not loaded, with a warning, and the next
    one is shown """
    monkeypatch.setitem(app.config, 'MAX_STATEMENT_SIZE', 100)
    course_repo.commit({ 'intro/sum/problem.html': '<p>' + 'x' * 200 + '</p>' })
    page = teaching.get('/problem/CI0112/sum').text
    assert 'problem.html is larger than 100 bytes, so it was ignored' in page
    assert 'Write the sum of two numbers.' in page

def loaded_problems() -> dict:
    """ Return the problems that the cache of loaded problems has, as {name: loaded copy} """
    return { problem.name: loaded for problem, (loaded, _) in MaterialCache.loaded.items() }

def test_loaded_problems_are_copies_in_a_cache(teaching):
    """ The course keeps its problems as its configuration file gives them, and the requests get
    the loaded copy of the cache of the worker """
    assert teaching.get('/problem/CI0112/sum').status_code == 200
    loaded = loaded_problems()['sum']
    problem = next(problem for problem in MaterialCache.loaded if problem.name == 'sum')
    assert loaded.folder_loaded and len(loaded.tests) == 2 and loaded.statement
    assert not problem.folder_loaded and not problem.tests and not problem.statement
    assert loaded.get_course() is problem.get_course()
    assert teaching.get('/problem/CI0112/sum').status_code == 200
    assert loaded_problems()['sum'] is loaded

def test_problems_dropped_from_the_cache_are_loaded_again(teaching, backend, monkeypatch):
    """ A worker keeps the loaded problems up to MAX_LOADED_MATERIALS_SIZE bytes: the least
    recently used ones are dropped, and loaded again from their folders when they are used """
    monkeypatch.setitem(app.config, 'MAX_LOADED_MATERIALS_SIZE', 1)
    assert teaching.get('/problem/CI0112/sum').status_code == 200
    first = loaded_problems()['sum']
    assert teaching.get('/problem/CI0112/echo').status_code == 200
    assert list(loaded_problems()) == ['echo']
    assert run(teaching).status_code == 200
    assert len(backend.submissions[0]['problem']['tests']) == 2
    assert list(loaded_problems()) == ['sum'] and loaded_problems()['sum'] is not first

# Test cases of the users --------------------------------------------------------------------------

def test_tests_of_users(teaching, backend):
    """ The test cases of a user travel in the solution, with their arguments, input, and expected
    output and error only, without empty fields: the backend runs them after the ones of the
    problem, without points. They are kept in the student repo for the next runs """
    tests = [{ 'args': '', 'stdin': '7 8', 'stdout': '15\n', 'points': 5 }, { 'stdin': 'only run' },
        { 'stdin': 'x', 'stderr': 'Invalid input\n' }]
    assert run(teaching, tests=tests).status_code == 200
    submission = backend.submissions[0]
    assert len(submission['problem']['tests']) == 2
    assert submission['solution']['tests'] == [{ 'stdin': '7 8', 'stdout': '15\n' },
        { 'stdin': 'only run' }, { 'stdin': 'x', 'stderr': 'Invalid input\n' }]
    stored = teaching.get('/problem/CI0112/sum/tests')
    assert stored.get_json() == [{ 'args': '', 'stdin': '7 8', 'stdout': '15\n', 'stderr': '' },
        { 'args': '', 'stdin': 'only run', 'stdout': '', 'stderr': '' },
        { 'args': '', 'stdin': 'x', 'stdout': '', 'stderr': 'Invalid input\n' }]
    assert stored.headers['Cache-Control'] == 'no-store'
    age_runs()
    run(teaching, files={ 'solution.c': 'int main() { return 1; }' })
    assert len(teaching.get('/problem/CI0112/sum/tests').get_json()) == 3
    age_runs()
    run(teaching, tests=[])
    assert teaching.get('/problem/CI0112/sum/tests').get_json() == []

def test_users_add_test_cases_to_the_ones_of_the_problem(teaching, backend, course_repo):
    """ A user adds up to MAX_SOLUTION_TESTS test cases, also to a problem with the most test
    cases (MAX_PROBLEM_TESTS) """
    course_repo.commit({ f'intro/sum/tests/{kind}{number:03}.txt': '1\n'
        for number in range(3, 65) for kind in ('input', 'output') })
    tests = [{ 'stdin': str(number) } for number in range(32)]
    assert run(teaching, tests=tests).status_code == 200
    submission = backend.submissions[0]
    assert (len(submission['problem']['tests']), len(submission['solution']['tests'])) == (64, 32)
    assert len(support.passed_result(submission)['results']) == 96

def test_most_test_cases_of_users(teaching, backend, course_repo):
    """ A problem takes up to its max_solution_tests test cases of each user, and its professor
    is told when it takes more than MAX_SOLUTION_TESTS, or requires more than it takes """
    course_repo.commit({ 'intro/sum/vygoj.json': json.dumps({ 'max_solution_tests': 2 }) })
    response = run(teaching, tests=[{ 'stdin': str(number) } for number in range(3)])
    assert response.status_code == 400 and 'at most 2 test cases' in response.get_json()['error']
    assert fetch(teaching)['max_solution_tests'] == 2
    assert run(teaching, tests=[{ 'stdin': '1' }, { 'stdin': '2' }]).status_code == 200
    assert len(backend.submissions) == 1
    limit = app.config['MAX_SOLUTION_TESTS']
    course_repo.commit({ 'intro/sum/vygoj.json': json.dumps({ 'max_solution_tests': limit + 1,
        'min_solution_tests': limit + 1 }) })
    page = teaching.get('/problem/CI0112/sum').text
    assert 'max_solution_tests is more than' in page and 'min_solution_tests is more than' in page
    assert (fetch(teaching)['max_solution_tests'], fetch(teaching)['min_solution_tests']) == (limit,
        limit)

def test_problem_that_compares_no_test_cases_of_users(teaching, backend, course_repo):
    """ A problem with a max_solution_tests of 0 compares no test cases of the users: they run up to
    MAX_SOLUTION_TESTS inputs, a run with an expected output or error is rejected, and the stored
    ones are answered without them, so the next run saves them without them too """
    tests = [{ 'stdin': '7 8', 'stdout': '15\n' }, { 'stdin': 'x', 'stderr': 'Invalid input\n' }]
    assert run(teaching, tests=tests).status_code == 200
    course_repo.commit({ 'intro/sum/vygoj.json': json.dumps({ 'max_solution_tests': 0,
        'min_solution_tests': 2 }) })
    problem = fetch(teaching)
    assert problem['max_solution_tests'] == 0 and 'min_solution_tests' not in problem
    assert teaching.get('/problem/CI0112/sum/tests').get_json() == [
        { 'args': '', 'stdin': '7 8', 'stdout': '', 'stderr': '' },
        { 'args': '', 'stdin': 'x', 'stdout': '', 'stderr': '' }]
    age_runs()
    response = run(teaching, tests=tests)
    assert response.status_code == 400
    assert 'does not compare the outputs' in response.get_json()['error']
    assert len(backend.submissions) == 1
    inputs = [{ 'stdin': str(number) } for number in range(app.config['MAX_SOLUTION_TESTS'])]
    assert run(teaching, tests=inputs).status_code == 200
    assert backend.submissions[1]['solution']['tests'] == inputs
    # Without max_solution_tests, the page gets the limit of the judge
    course_repo.commit({ 'intro/sum/vygoj.json': '{}' })
    assert fetch(teaching)['max_solution_tests'] == app.config['MAX_SOLUTION_TESTS']

# Versions -----------------------------------------------------------------------------------------

def test_versions(teaching, backend):
    """ Each run with new code is a version, with its files in the order of its tabs """
    assert backend
    run(teaching, files={ 'main.c': 'int main() {}', 'tree.h': '// tree', 'a.c': '// a' })
    age_runs()
    run(teaching, files={ 'main.c': 'int main() { return 0; }' })
    age_runs()
    run(teaching, files={ 'main.c': 'int main() { return 0; }' }, stdin='other input')
    versions = teaching.get('/problem/CI0112/sum/versions?language=C').get_json()
    assert len(versions) == 2 and versions[0][1] <= versions[1][1]
    first = teaching.get(f'/problem/CI0112/sum/versions/{versions[0][0]}?language=C')
    assert list(first.get_json()) == ['main.c', 'tree.h', 'a.c']
    last = teaching.get(f'/problem/CI0112/sum/versions/{versions[1][0]}?language=C')
    assert last.get_json() == { 'main.c': 'int main() { return 0; }' }
    assert teaching.get('/problem/CI0112/echo/versions?language=Python').get_json() == []

@pytest.mark.parametrize('url, status', [('/versions', 400), ('/versions?language=Java', 400),
    ('/versions/HEAD?language=C', 404), ('/versions/' + '0' * 40 + '?language=C', 404),
    ('/versions/--help?language=C', 404), ('/versions/abc?language=C', 404)])
def test_invalid_versions(teaching, url, status):
    """ Versions need a language of the problem and a commit of the repo of the user """
    assert teaching.get(f'/problem/CI0112/sum{url}').status_code == status

def test_versions_of_other_users(client, professor, student, backend, course_repo):
    """ A user never reads the versions of another user """
    assert backend and course_repo
    client.login(professor)
    run(client)
    commit = client.get('/problem/CI0112/sum/versions?language=C').get_json()[0][0]
    client.login(student)
    support.enroll(app, student, support.add_section(app))
    assert client.get(f'/problem/CI0112/sum/versions/{commit}?language=C').status_code == 404
    assert client.get('/problem/CI0112/sum/versions?language=C').get_json() == []
    client.logout()
    assert client.get('/problem/CI0112/sum/versions?language=C').status_code == 401
    assert client.get('/problem/CI0112/sum/tests').status_code == 401

# Language server ----------------------------------------------------------------------------------

def test_language_server_key(teaching, monkeypatch):
    """ Users who may open a problem get the address of their language server and a key signed
    for them and the language; without language servers they get nothing """
    response = teaching.post_json('/problem/CI0112/sum', { 'action': 'lang_server',
        'language': 'C' })
    answer = response.get_json()
    assert answer['url'] == 'ws://langserv.invalid:7070'
    keys = itsdangerous.URLSafeTimedSerializer(app.config['LANG_SERVER_SECRET'], salt='langserv')
    assert keys.loads(answer['key'], max_age=60) == { 'user': 'prof', 'language': 'C' }
    response = teaching.post_json('/problem/CI0112/sum', { 'action': 'lang_server',
        'language': 'Java' })
    assert response.status_code == 400
    monkeypatch.setitem(app.config, 'LANG_SERVERS', [])
    assert teaching.post_json('/problem/CI0112/sum', { 'action': 'lang_server',
        'language': 'C' }).get_json() == {}

def test_backend_status(client, monkeypatch):
    """ The status of the backend is relayed, and a stopped backend is reported without its
    address """
    def get(*_, **__):
        raise requests.exceptions.ConnectionError('http://10.0.0.5:9090 refused')
    monkeypatch.setattr('backends.requests.get', get)
    response = client.get('/status')
    assert response.status_code == 504 and '10.0.0.5' not in response.text

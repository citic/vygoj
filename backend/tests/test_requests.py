""" Requests to the endpoints of the backend, and the run log. /run must reject a malformed or too
large submission with a 4xx status, never with a 500, and log it. These tests need no Docker,
except the one that logs a judged run. Large inputs are made in memory, not stored in files """
import contextlib
import json

import pytest
import vyg

import main
import run_log
from language import LANGUAGES
from run_slots import RunSlots
from settings import config
from submission import LIMITS, Submission

# Limits of the runs: the ones of config/defaults.py, since the tests do not read
# config/config.py (conftest.py)
MAX_PROBLEM_TESTS = config['MAX_PROBLEM_TESTS']
MAX_PROBLEM_SIZE = config['MAX_PROBLEM_SIZE']
MAX_SOLUTION_FILES = config['MAX_SOLUTION_FILES']
MAX_SOLUTION_FILE_SIZE = config['MAX_SOLUTION_FILE_SIZE']
MAX_SOLUTION_SIZE = config['MAX_SOLUTION_SIZE']
MAX_SOLUTION_TESTS = config['MAX_SOLUTION_TESTS']

def test_status(client):
    """ /status tells that the backend is online, its version, its running jobs, the runs that it
    judges at the same time, the load of its computer, and the limits of the runs of its config.py,
    which the frontend compares with its own """
    response = client.get('/status')
    assert response.status_code == 200
    status = response.get_json()
    assert status['status'] == 'online' and status['jobs'] == 0
    assert status['slots'] == RunSlots.count
    assert {'version', 'commit'} <= set(status)
    assert 0 < status['cpu_busy'] < status['cpu_total']
    assert 0 < status['memory_used'] < status['memory_total']
    assert status['limits'] == {name: config[name] for name in LIMITS} == {
        'MAX_PROBLEM_TESTS': 64, 'MAX_PROBLEM_SIZE': 16 * 2**20, 'MAX_SOLUTION_FILES': 32,
        'MAX_SOLUTION_FILE_SIZE': 16 * 2**10, 'MAX_SOLUTION_SIZE': 2**20,
        'MAX_SOLUTION_TESTS': 32, 'MAX_SHOWN_OUTPUT_SIZE': 16 * 2**10, 'MAX_RUN_DURATION': 10,
        'MAX_TOTAL_DURATION': 60}

@pytest.mark.parametrize('case', [
    ({'MAX_PROBLEM_TESTS': 2}, {'tests': [{}] * 3}, 'Problem has more than 2 test cases'),
    ({'MAX_PROBLEM_SIZE': 10}, {'tests': [{'stdin': 'x' * 11}]},
        'Test cases of the problem exceed 10 bytes'),
    ({'MAX_SOLUTION_FILE_SIZE': 10}, {'tests': [{'args': 'x' * 11}]},
        'Test case arguments exceed 10 bytes'),
    ({'MAX_SOLUTION_FILE_SIZE': 10}, {'files': {'solution.c': 'x' * 11}},
        'solution.c exceeds 10 bytes'),
    ({'MAX_SOLUTION_FILES': 1}, {'files': {'solution.c': '', 'tree.h': ''}},
        'A solution has at most 1 files'),
    ({'MAX_SOLUTION_SIZE': 10}, {'files': {'solution.c': 'x' * 6, 'tree.h': 'x' * 5}},
        'Source code exceeds 10 bytes'),
    ({'MAX_SOLUTION_TESTS': 1}, {'student': {'tests': [{}] * 2}},
        'The student has more than 1 test cases'),
], ids=['problem tests', 'problem size', 'arguments', 'file size', 'files', 'solution size',
    'student tests'])
def test_run_rejects_beyond_the_limits_of_config(post, submission, monkeypatch, case:tuple):
    """ The sizes of config.py bound the runs, with the reason of the rejection. Each case has
    the settings, the fields of the run (files, test cases of the problem, and the other fields
    of the solution), and the reason """
    settings, fields, reason = case
    for name, value in settings.items():
        monkeypatch.setitem(config, name, value)
    response = post(submission(fields.get('files', ''), tests=fields.get('tests'),
        student=fields.get('student')))
    assert (response.status_code, response.text) == (400, f'{reason}\n')

def test_busy_backend(client, submission, post, log_events):
    """ A valid submission that finds every slot taken, e.g. by the runs of other workers, is
    rejected at once with 503 and logged as run_busy, without running it. /status counts the runs
    of every worker """
    with contextlib.ExitStack() as stack:
        assert all(stack.enter_context(RunSlots.take()) for _ in range(RunSlots.count))
        assert client.get('/status').get_json()['jobs'] == RunSlots.count
        response = post(submission('int main() {}', context={'run_guid': 'g1', 'user': 'ann'}))
    assert response.status_code == 503 and 'slots' in response.text
    assert [(event['event'], event['guid'], event['user'], event['data']) for event in log_events()
        ] == [('run_busy', 'g1', 'ann', {'slots': RunSlots.count})]
    assert client.get('/status').get_json()['jobs'] == 0

def test_run_accepts_only_post(client):
    """ /run is not available with GET """
    assert client.get('/run').status_code == 405

def test_run_accepts_only_json(client):
    """ /run rejects a body that is not declared as JSON """
    response = client.post('/run', data='{}', content_type='text/plain')
    assert response.status_code == 415

def test_run_rejects_large_requests(client):
    """ A body larger than MAX_REQUEST_BYTES is rejected before it is read """
    body = b'{"x": "' + b'x' * main.app.config['MAX_CONTENT_LENGTH'] + b'"}'
    response = client.post('/run', data=body, content_type='application/json')
    assert response.status_code == 413

@pytest.mark.parametrize('body', [
    b'', b'{', b'\xff\xfe{}', b'null', b'[1]', b'"text"', b'{"problem": {}}',
    b'{"solution": {}}', b'{"problem": [], "solution": {}}', b'{"problem": {}, "solution": "x"}',
    b'[' * 100_000 + b']' * 100_000,
    b'{"problem": {}, "solution": {"files": ' + b'[' * 63 + b']' * 63 + b'}}',
], ids=['empty', 'unfinished', 'not UTF-8', 'null', 'array', 'text', 'no solution',
    'no problem', 'problem array', 'solution text', 'deep nesting', 'nested in an object'])
def test_run_rejects_malformed_json(client, body:bytes):
    """ /run rejects a body that is not a JSON object with problem and solution objects """
    response = client.post('/run', data=body, content_type='application/json')
    assert response.status_code == 400

def files_of(count:int, size:int = 0) -> dict:
    """ Return the files of a C solution: the main one and count - 1 headers, each one of size
    bytes """
    names = ['solution.c'] + [f'file{index}.h' for index in range(1, count)]
    return {name: 'x' * size for name in names}

# Each invalid submission: an id, a function that spoils the body of a valid one, and the reason
# of the rejection that the backend answers. The body is a submission() of a C solution
INVALID = [
    ('language not text', lambda body: body['solution'].update(language=['C']),
        'Invalid language'),
    ('language unknown', lambda body: body['solution'].update(language='Cobol'),
        'Not supported language by backend: Cobol'),
    ('language injected', lambda body: body['solution'].update(language='C; ls'),
        'Not supported language by backend: C; ls'),
    ('language long', lambda body: body['solution'].update(language='C' * 1000),
        'Not supported language by backend: ' + 'C' * 64),
    ('files not object', lambda body: body['solution'].update(files=['solution.c']),
        'Missing source code'),
    ('files empty', lambda body: body['solution'].update(files={}), 'Missing source code'),
    ('main of other language', lambda body: body['solution'].update(files={'solution.cpp': ''}),
        'Invalid file name for C: solution.cpp'),
    ('file in folder', lambda body: body['solution'].update(files={'../solution.c': ''}),
        'Invalid file name'),
    ('file is option', lambda body: body['solution'].update(files={'-o.c': ''}),
        'Invalid file name'),
    ('file with space', lambda body: body['solution'].update(files={'a b.c': ''}),
        'Invalid file name'),
    ('file hidden', lambda body: body['solution'].update(files={'.solution.c': ''}),
        'Invalid file name'),
    ('file uppercase extension', lambda body: body['solution'].update(files={'solution.C': ''}),
        'Invalid file name'),
    ('file not ASCII', lambda body: body['solution'].update(files={'solución.c': ''}),
        'Invalid file name'),
    ('file long', lambda body: body['solution'].update(files={'x' * 65 + '.c': ''}),
        'Invalid file name'),
    ('file of other language', lambda body: body['solution']['files'].update({'tree.cpp': ''}),
        'Invalid file name for C: tree.cpp'),
    ('code not text', lambda body: body['solution'].update(files={'solution.c': 5}),
        'Invalid source code'),
    ('same names', lambda body: body['solution']['files'].update({'Solution.c': ''}),
        'Two files have the same name'),
    ('too many files', lambda body: body['solution'].update(
        files=files_of(MAX_SOLUTION_FILES + 1)),
        f'A solution has at most {MAX_SOLUTION_FILES} files'),
    ('file too large', lambda body: body['solution'].update(
        files={'solution.c': 'x' * (MAX_SOLUTION_FILE_SIZE + 1)}),
        f'solution.c exceeds {MAX_SOLUTION_FILE_SIZE} bytes'),
    ('file too large in UTF-8', lambda body: body['solution'].update(
        files={'solution.c': 'ñ' * (MAX_SOLUTION_FILE_SIZE // 2 + 1)}),
        f'solution.c exceeds {MAX_SOLUTION_FILE_SIZE} bytes'),
    ('Alecci of two files', lambda body: body['solution'].update(language='Alecci',
        files={'solution.ale': '', 'other.ale': ''}), 'Invalid file name for Alecci: other.ale'),
    ('languages not list', lambda body: body['problem'].update(languages=5),
        'Malformed problem or solution'),
    ('must_contain not texts', lambda body: body['problem'].update(must_contain=[1]),
        'Invalid problem must_contain'),
    ('tools not text', lambda body: body['problem'].update(tools=['asan']),
        'Invalid problem tools'),
    ('tests not list', lambda body: body['problem'].update(tests=5),
        'Malformed problem or solution'),
    ('test not object', lambda body: body['problem'].update(tests=['stdin']),
        'Malformed problem or solution'),
    ('too many tests', lambda body: body['problem'].update(
        tests=[{}] * (MAX_PROBLEM_TESTS + 1)),
        f'Problem has more than {MAX_PROBLEM_TESTS} test cases'),
    ('stdin not text', lambda body: body['problem']['tests'][0].update(stdin=5),
        'Invalid test case'),
    ('stdout null', lambda body: body['problem']['tests'][0].update(stdout=None),
        'Invalid test case'),
    ('test text with a lone surrogate', lambda body: body['problem']['tests'][0].update(
        stdin='\ud800'), 'Invalid test case'),
    ('must_contain with a lone surrogate', lambda body: body['problem'].update(
        must_contain=['\udfff']), 'Invalid problem must_contain'),
    ('code with a lone surrogate', lambda body: body['solution'].update(
        files={'solution.c': '\ud800'}), 'Invalid source code'),
    ('tests too large', lambda body: body['problem']['tests'][0].update(
        stdin='x' * (MAX_PROBLEM_SIZE + 1)),
        f'Test cases of the problem exceed {MAX_PROBLEM_SIZE} bytes'),
    ('tests too large in UTF-8', lambda body: body['problem'].update(tests=[
        {'stdout': 'ñ' * (MAX_PROBLEM_SIZE // 4 + 1)}] * 2),
        f'Test cases of the problem exceed {MAX_PROBLEM_SIZE} bytes'),
    ('args too long', lambda body: body['problem']['tests'][0].update(
        args='x' * (MAX_SOLUTION_FILE_SIZE + 1)),
        f'Test case arguments exceed {MAX_SOLUTION_FILE_SIZE} bytes'),
    ('args too long in UTF-8', lambda body: body['problem']['tests'][0].update(
        args='ñ' * (MAX_SOLUTION_FILE_SIZE // 2 + 1)),
        f'Test case arguments exceed {MAX_SOLUTION_FILE_SIZE} bytes'),
    ('args unbalanced', lambda body: body['problem']['tests'][0].update(args='"a b'),
        'Invalid test case arguments'),
    ('points not number', lambda body: body['problem']['tests'][0].update(points='10'),
        'Test case points must be a number'),
    ('points boolean', lambda body: body['problem']['tests'][0].update(points=True),
        'Test case points must be a number'),
    ('points NaN', lambda body: body['problem']['tests'][0].update(points=float('nan')),
        'Test case points must be a number'),
    ('points infinite', lambda body: body['problem']['tests'][0].update(points=float('inf')),
        'Test case points must be a number'),
    ('points too many', lambda body: body['problem']['tests'][0].update(
        points=vyg.MAX_POINTS + 1), 'Test case points must be a number'),
    ('points too negative', lambda body: body['problem']['tests'][0].update(
        points=-vyg.MAX_POINTS - 1), 'Test case points must be a number'),
    ('custom not boolean', lambda body: body['problem']['tests'][0].update(custom='yes'),
        'Invalid test case'),
    ('input not text', lambda body: body['solution'].update(stdin=['x']),
        'Invalid input or arguments'),
    ('input too large', lambda body: body['solution'].update(
        stdin='ñ' * (MAX_SOLUTION_FILE_SIZE // 2 + 1)),
        f'The input and the arguments exceed {MAX_SOLUTION_FILE_SIZE} bytes each'),
    ('input args unbalanced', lambda body: body['solution'].update(args='a\\'),
        'Invalid arguments'),
    ('student tests not list', lambda body: body['solution'].update(tests={'stdin': ''}),
        'Invalid test cases of the student'),
    ('student test not object', lambda body: body['solution'].update(tests=['stdin']),
        'Invalid test cases of the student'),
    ('student test not text', lambda body: body['solution'].update(tests=[{'stdout': 5}]),
        'Invalid test cases of the student'),
    ('student test with a lone surrogate', lambda body: body['solution'].update(
        tests=[{'args': '\ud800'}]), 'Invalid test cases of the student'),
    ('too many student tests', lambda body: body['solution'].update(
        tests=[{}] * (MAX_SOLUTION_TESTS + 1)),
        f'The student has more than {MAX_SOLUTION_TESTS} test cases'),
    ('student test too large', lambda body: body['solution'].update(
        tests=[{'stdin': 'ñ' * (MAX_SOLUTION_FILE_SIZE // 2 + 1)}]),
        f'A test case of the student exceeds {MAX_SOLUTION_FILE_SIZE} bytes'),
    ('student test stderr too large', lambda body: body['solution'].update(
        tests=[{'stderr': 'x' * (MAX_SOLUTION_FILE_SIZE + 1)}]),
        f'A test case of the student exceeds {MAX_SOLUTION_FILE_SIZE} bytes'),
    ('student test stderr not text', lambda body: body['solution'].update(
        tests=[{'stderr': ['x']}]), 'Invalid test cases of the student'),
    ('student test args unbalanced', lambda body: body['solution'].update(
        tests=[{'args': "'a b"}]), 'Invalid arguments in a test case of the student'),
    ('solution too large', lambda body: body['solution'].update(
        files=files_of(MAX_SOLUTION_FILES, MAX_SOLUTION_FILE_SIZE), args='x',
        tests=[{'stdin': 'x' * MAX_SOLUTION_FILE_SIZE}] * MAX_SOLUTION_TESTS),
        f'The solution and its test cases exceed {MAX_SOLUTION_SIZE} bytes'),
    ('context not object', lambda body: body.update(context=['user']), 'context must be'),
    ('context too many fields', lambda body: body.update(
        context={f'field{index}': index for index in range(33)}), 'context must be'),
    ('context long name', lambda body: body.update(context={'x' * 65: 1}), 'context must be'),
    ('context long text', lambda body: body.update(context={'user': 'x' * 257}),
        'context must be'),
    ('context nested', lambda body: body.update(context={'user': {'name': 'x'}}),
        'context must be'),
]

@pytest.mark.parametrize('spoil, reason', [(spoil, reason) for _, spoil, reason in INVALID],
    ids=[name for name, _, _ in INVALID])
def test_run_rejects_invalid_submissions(post, submission, log_events, spoil, reason:str):
    """ /run rejects with 400 and the reason a submission that is malformed or exceeds a limit,
    and logs it as run_invalid. Python writes NaN and Infinity in JSON, as the json module of the
    backend reads them """
    body = submission('int main(void) {}')
    spoil(body)
    response = post(body)
    assert response.status_code == 400
    # Plain text, which the frontend shows
    assert response.mimetype == 'text/plain' and response.text.startswith(reason)
    events = log_events()
    assert [event['event'] for event in events] == ['run_invalid']
    assert events[0]['data']['reason'].startswith(reason)

def test_run_cuts_the_language_in_its_reason(post, submission, log_events):
    """ The reason of a rejected language has its first 64 characters only """
    body = submission('int main(void) {}')
    body['solution']['language'] = 'C' * 1000
    assert post(body).status_code == 400
    assert log_events()[0]['data']['reason'] == 'Not supported language by backend: ' + 'C' * 64

def valid_submission(language:str = 'C', files:dict = None, **test) -> Submission:
    """ Return the Submission with the files and a test case of the given fields, which raises
    InvalidSubmission if it is not valid """
    files = files or {LANGUAGES[language].source_file: ''}
    return Submission({'languages': [language], 'tests': [test]},
        {'language': language, 'files': files}, config)

@pytest.mark.parametrize('language, files, test', [
    ('C', {'solution.c': 'x' * MAX_SOLUTION_FILE_SIZE}, {}),
    ('C', {'solution.c': 'ñ' * (MAX_SOLUTION_FILE_SIZE // 2)}, {}),
    ('C', files_of(MAX_SOLUTION_FILES, MAX_SOLUTION_FILE_SIZE), {}),
    ('C', None, {'stdin': 'x' * MAX_PROBLEM_SIZE}),
    ('C', None, {'args': 'x' * MAX_SOLUTION_FILE_SIZE}),
    ('C', None, {'args': 'ñ' * (MAX_SOLUTION_FILE_SIZE // 2)}),
    ('C', None, {'stdout': 'x' * (MAX_PROBLEM_SIZE - 1) + '\n'}),
    ('C', None, {'stderr': '\n ' + 'ñ' * (MAX_PROBLEM_SIZE // 2 - 2) + ' \n'}),
    ('C', None, {'points': vyg.MAX_POINTS}),
    ('C', None, {'points': -vyg.MAX_POINTS}),
    ('C', {'tree-1_A.c': '', 'tree.h': '', 'list.c': ''}, {}),
    ('C++', {'solution.cpp': '', 'tree.hpp': '', 'tree.cpp': ''}, {}),
    ('Java', {'Tree.java': '', 'Node.java': ''}, {}),
    ('Python', {'main.py': '', 'py_compile.py': ''}, {}),
    ('Alecci', {'tree.ale': ''}, {}),
], ids=['file at limit', 'UTF-8 file at limit', 'files at limit', 'stdin at limit',
    'args at limit', 'UTF-8 args at limit', 'stdout at limit', 'stderr at limit', 'most points',
    'least points', 'C files', 'C++ files', 'Java files', 'Python files', 'Alecci file'])
def test_run_accepts_submissions_at_the_limits(language:str, files:dict, test:dict):
    """ A submission that reaches a limit, or names its files, is accepted """
    valid_submission(language, files, **test)

def test_run_accepts_the_most_test_cases():
    """ A problem may have MAX_PROBLEM_TESTS test cases, and a solution MAX_SOLUTION_TESTS """
    job = Submission({'languages': ['C'], 'tests': [{}] * MAX_PROBLEM_TESTS},
        {'language': 'C', 'files': {'solution.c': ''}, 'tests': [{}] * MAX_SOLUTION_TESTS},
        config)
    assert len(job.problem.tests) == MAX_PROBLEM_TESTS + MAX_SOLUTION_TESTS

def test_run_accepts_a_problem_and_a_solution_at_their_limits():
    """ The test cases of the problem have a budget of bytes, and the solution with the test cases
    of the student has another one: both may reach their limits """
    files = files_of(MAX_SOLUTION_FILES, MAX_SOLUTION_FILE_SIZE)
    tests = [{'stdin': 'x' * MAX_SOLUTION_FILE_SIZE}] * MAX_SOLUTION_TESTS
    assert MAX_SOLUTION_FILE_SIZE * (len(files) + len(tests)) == MAX_SOLUTION_SIZE
    problem_tests = [{'stdin': 'x' * MAX_PROBLEM_SIZE}]
    Submission({'languages': ['C'], 'tests': problem_tests},
        {'language': 'C', 'files': files, 'tests': tests}, config)

# Fields of the test cases that the backend runs, compared by the tests below
RUN_FIELDS = ('args', 'stdin', 'stdout', 'stderr', 'points', 'hidden', 'custom')

def test_tests_of_the_student_follow_the_ones_of_the_problem():
    """ The test cases of the student run after the ones of the problem, with their arguments,
    input, and expected output and error only: they give no points and are visible. Only the ones
    without an expected output nor error are custom, whose outputs are not compared. The input and
    arguments of the solution are ignored in a problem with test cases """
    job = Submission({'languages': ['C'], 'tests': [{'stdout': 'a', 'points': 2,
        'hidden': True}]}, {'language': 'C', 'files': {'solution.c': ''}, 'stdin': 'free',
        'tests': [{'args': 'x', 'stdin': 'b', 'stdout': 'c', 'stderr': 'e', 'points': 5,
        'hidden': True, 'custom': True}, {'stdin': 'd'}, {'stderr': 'f'}]}, config)
    assert [tuple(getattr(test, field) for field in RUN_FIELDS) for test in job.problem.tests] == [
        ('', '', 'a', '', 2, True, False), ('x', 'b', 'c', 'e', 0, False, False),
        ('', 'd', '', '', 0, False, True), ('', '', '', 'f', 0, False, False)]

def test_problem_without_tests_runs_the_input_of_the_solution():
    """ A problem without test cases runs a custom one with the input and arguments of the
    solution, followed by the test cases of the student """
    job = Submission({'languages': ['C']}, {'language': 'C', 'files': {'solution.c': ''},
        'stdin': 'in', 'args': 'a b', 'tests': [{'stdout': 'c'}]}, config)
    assert [tuple(getattr(test, field) for field in RUN_FIELDS) for test in job.problem.tests] == [
        ('a b', 'in', '', '', 0, False, True), ('', '', 'c', '', 0, False, False)]

def test_rejected_submission_logs_its_context(post, submission, log_events):
    """ The context of a rejected submission fills the columns of the log, and its other fields
    are kept in the data """
    body = submission({'solution.cob': ''}, language='Cobol', context={'run_guid': 'abc123',
        'user': 'ana', 'role': 'S', 'course': 'ci0117', 'material': 'sum', 'course_commit': 'f00'})
    assert post(body).status_code == 400
    [event] = log_events()
    assert (event['guid'], event['event'], event['user'], event['role'], event['course'],
        event['material']) == ('abc123', 'run_invalid', 'ana', 'S', 'ci0117', 'sum')
    assert event['data'] == {'reason': 'Not supported language by backend: Cobol',
        'context': {'course_commit': 'f00'}}

def test_judged_run_is_logged(judge, log_events):
    """ A judged submission is logged as run with its verdict and resources, without outputs, and
    its files are appended to the code file of the month """
    files = {'solution.c': '#include <stdio.h>\nint main(void) { puts("ok"); }\n',
        'unused.h': '// Not included\n'}
    result = judge(files, tests=[{'stdout': 'ok'}, {'stdout': 'no'}], context={'user': 'ana'})
    assert result.status == vyg.Status.WRONG
    [event] = log_events()
    assert (event['event'], event['user']) == ('run', 'ana')
    data = event['data']
    assert (data['language'], data['status'], data['passed']) == ('C', 'wrong', 1)
    assert [test['status'] for test in data['tests']] == ['passed', 'wrong']
    assert 'stdout' not in json.dumps(data)
    assert run_log.run_log().read_code(event['time'], data['src']) == files

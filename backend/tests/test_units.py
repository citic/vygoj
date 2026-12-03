""" Unit tests of execution.py and run_log.py that need no Docker: limits, outputs, arguments,
statistics, verdicts, and the handling of errors. The steps that run commands get a fake
_run_in_container or a fake container, which answer what a real one would """
# Unit tests check the private steps of Execution, which submissions reach only through containers
# pylint: disable=protected-access
import json
import math
import time
import unittest.mock

import docker
import pytest
import vyg

import cpu_meter
import execution
from execution import Execution, InvalidSubmission
import main
import run_log

def new_execution(language:str = 'C', tests:list = None, **problem) -> Execution:
    """ Return the Execution of an empty solution in the language, with the given test cases (one
    by default) and fields of the problem """
    files = {execution.LANGUAGE_DEFAULTS[language].source_file: ''}
    return Execution({'languages': [language], 'tests': tests or [{}], **problem},
        {'language': language, 'files': files})

def fake_commands(job:Execution, *outputs:tuple) -> unittest.mock.Mock:
    """ Replace the _run_in_container of the job with a fake that answers each command with the
    next (stdout, stderr, exit_code) of outputs, and return the fake to inspect its calls """
    fake = unittest.mock.Mock(side_effect=list(outputs))
    job._run_in_container = fake
    return fake

def test_every_language_of_vyg_runs():
    """ Every language of VygOJ (vyg.LANGUAGE_EXTENSIONS), which the frontend offers in the problems
    without languages, runs in the backend, with the extensions of its files (#182) """
    assert set(vyg.LANGUAGE_EXTENSIONS.values()) == set(execution.LANGUAGE_DEFAULTS)
    assert set(vyg.SOLUTION_EXTENSIONS) == set(execution.LANGUAGE_DEFAULTS)
    for language, default in execution.LANGUAGE_DEFAULTS.items():
        assert default.source_file.endswith(f'.{vyg.EXTENSION_LANGUAGES[language]}'), language

@pytest.mark.parametrize('value, expected', [
    (5, 5), (2.5, 2.5), (-1, 0), (11, 10), (True, 7), ('5', 7), (None, 7), ([5], 7),
    (math.nan, 7), (math.inf, 7), (-math.inf, 7), (10**400, 7), (-10**400, 7),
])
def test_bounded_number(value, expected):
    """ A number is clamped to the range, and anything else that is not a finite number, as JSON
    may carry, gets the default """
    assert execution.bounded_number(value, 7, 0, 10) == expected

def test_append_bounded():
    """ The buffer of an output keeps its first limit bytes, and from the rest only its first byte
    that is not white space """
    buffer = bytearray()
    for chunk in (b'12345678', None, b'ab', b' \n', b'\t xyz', b'more'):
        execution.append_bounded(buffer, chunk, 10)
    assert buffer == b'12345678abx'

@pytest.mark.parametrize('chunks, expected', [
    ([b'1234567890'], b'1234567890'),
    ([b'1234567890 \n', b'\n'], b'1234567890'),
    ([b'12345678901'], b'12345678901'),
    ([b'1234567890', b'', b'  y'], b'1234567890y'),
])
def test_append_bounded_beyond_the_limit(chunks:list, expected:bytes):
    """ Beyond its limit, the buffer keeps only the first byte that is not white space, so an
    output that goes on is longer than the expected output, and white space at its end is
    ignored """
    buffer = bytearray()
    for chunk in chunks:
        execution.append_bounded(buffer, chunk, 10)
    assert buffer == expected

def test_outputs_are_kept_beyond_the_expected_ones():
    """ A test case keeps its outputs up to the bytes of the expected ones and MAX_OUTPUT_BYTES
    more, so an expected output larger than MAX_OUTPUT_BYTES is compared complete. Other commands
    keep MAX_OUTPUT_BYTES """
    job = new_execution(tests=[{'stdout': 'ñ' * 10, 'stderr': 'x' * 5}])
    fake = fake_commands(job, ('ñ' * 10, 'x' * 5, 0))
    job._copy_files = lambda files: None
    job._kill_student_processes = lambda: None
    job._fetch_stats = lambda test_result, elapsed: None
    job._run_test_case(0, job.problem.tests[0])
    assert fake.call_args.args[4] == (20 + execution.MAX_OUTPUT_BYTES,
        5 + execution.MAX_OUTPUT_BYTES)
    assert job.result.results[0].status == vyg.Status.PASSED

@pytest.mark.parametrize('text, expected', [
    ('', 0), ('abc', 3), ('ñandú', 7), ('🦆', 4), ('\ud800', None), ('a\udfffb', None),
    (5, None), (None, None), (['a'], None),
])
def test_utf8_size(text, expected):
    """ Limits count bytes of UTF-8. A lone surrogate, which JSON may carry, or a value that is
    not a text, has no size """
    assert vyg.utf8_size(text) == expected

def test_solution_files_error_bounds_the_files_together():
    """ The files of a solution have up to max_bytes together, in UTF-8. With the defaults, the
    most files of the most bytes each fit """
    files = {'solution.c': 'ñ' * 3, 'tree.h': 'x' * 4}
    assert vyg.solution_files_error(files, 'C', max_bytes=10) == ''
    assert vyg.solution_files_error(files, 'C', max_bytes=9) == 'Source code exceeds 9 bytes'
    assert vyg.solution_files_error(files, 'C', max_file_bytes=5) == 'solution.c exceeds 5 bytes'
    assert vyg.MAX_SOLUTION_FILES * vyg.MAX_SOLUTION_FILE_BYTES <= vyg.MAX_SOLUTION_BYTES

def test_to_json_keeps_unicode_only_when_asked():
    """ By default JSON escapes the characters beyond ASCII, so it carries any text. With
    ensure_ascii=False they go as they are, shorter """
    data = {'stdout': 'ñ\n🦆'}
    assert vyg.to_json(data) == '{"stdout":"\\u00f1\\n\\ud83e\\udd86"}'
    assert vyg.to_json(data, ensure_ascii=False) == '{"stdout":"ñ\\n🦆"}'
    assert json.loads(vyg.to_json(data, ensure_ascii=False)) == data

@pytest.mark.parametrize('text, limit, expected', [
    ('abc', 3, 'abc'), ('abcd', 3, 'abc'), ('', 0, ''), ('a', 0, ''), ('ñandú', 2, 'ñ'),
    ('ñandú', 1, ''), ('🦆x', 3, ''),
])
def test_truncate_output(text:str, limit:int, expected:str):
    """ An output longer than the limit in bytes of UTF-8 is cut, without halves of characters,
    and marked as truncated """
    mark = execution.TRUNCATED_MARK if len(text.encode('utf-8')) > limit else ''
    assert execution.truncate_output(text, limit) == expected + mark

def test_decode_output():
    """ Programs may write invalid UTF-8, which is replaced, and surrounding spaces are removed """
    assert execution.decode_output(bytearray(b'\n\xff ok \xc3\n')) == '\ufffd ok \ufffd'

@pytest.mark.parametrize('args, expected', [
    ('', []), ('a b', ['a', 'b']), ('"a b" c', ['a b', 'c']), ("'a \"b' c", ['a "b', 'c']),
    ('$(id) `id` $HOME * ~ ; | &&', ['$(id)', '`id`', '$HOME', '*', '~', ';', '|', '&&']),
    ('a\\ b', ['a b']), ('ñandú 🦆', ['ñandú', '🦆']),
])
def test_build_args(args:str, expected:list):
    """ Arguments are split as a shell would, but nothing is expanded or run """
    assert Execution._build_args(vyg.TestCase({'args': args})) == expected

@pytest.mark.parametrize('args', ['"a', "'a", 'a\\'])
def test_build_args_rejects_unbalanced_quotes(args:str):
    """ Arguments that a shell could not split make the submission invalid """
    with pytest.raises(InvalidSubmission):
        Execution._build_args(vyg.TestCase({'args': args}))

@pytest.mark.parametrize('field, value, expected', [
    ('maxDuration', None, execution.DEFAULT_DURATION),
    ('maxDuration', 0, execution.DEFAULT_DURATION),
    ('maxDuration', 1.5, 1.5),
    ('maxDuration', 10**6, execution.MAX_DURATION),
    ('maxDuration', 1e-20, execution.MIN_DURATION),
    ('maxDuration', -3, execution.MIN_DURATION),
    ('maxDuration', math.nan, execution.DEFAULT_DURATION),
    ('maxDuration', math.inf, execution.DEFAULT_DURATION),
    ('maxDuration', '5', execution.DEFAULT_DURATION),
    ('maxDuration', True, execution.DEFAULT_DURATION),
])
def test_wall_time_limit(field:str, value, expected:float):
    """ The time limit of a test case is clamped to the range of the backend, and a missing or
    invalid one gets the default """
    problem = {field: value} if value is not None else {}
    job = new_execution(**problem)
    assert job._wall_time_limit(job.problem.tests[0]) == expected

def test_wall_time_limit_of_test_case():
    """ A test case may have its own time limit, which overrides the one of the problem """
    job = new_execution(tests=[{'maxDuration': 3}, {}], maxDuration=1)
    assert [job._wall_time_limit(test) for test in job.problem.tests] == [3, 1]

@pytest.mark.parametrize('value, expected', [
    (None, execution.DEFAULT_TOTAL_DURATION), (0, execution.DEFAULT_TOTAL_DURATION), (45, 45),
    (10**6, execution.MAX_TOTAL_DURATION), (-1, execution.MIN_DURATION),
    (math.nan, execution.DEFAULT_TOTAL_DURATION),
])
def test_total_limit(value, expected:float):
    """ The time limit of the submission is clamped to the range of the backend """
    job = new_execution(**({'maxTotalDuration': value} if value is not None else {}))
    assert job._total_limit() == expected

@pytest.mark.parametrize('value, expected', [
    (None, 0), (1000, 1000), (-5, 0), (10**9, execution.MAX_SHOWN_OUTPUT_BYTES), (math.inf, 0),
    (2.7, 2),
])
def test_output_limit(value, expected:int):
    """ The bytes of the outputs sent back are clamped to MAX_SHOWN_OUTPUT_BYTES. The frontend
    always sends them, and 0 sends no output """
    job = new_execution(**({'maxOutputSize': value} if value is not None else {}))
    assert job.output_limit == expected

# Statistics written by /usr/bin/time -v, with the lines that the backend reads
TIME_OUTPUT = '''\tCommand being timed: "timeout -k 1 2.000000000 ./solution"
\tUser time (seconds): 1.50
\tSystem time (seconds): 0.25
\tPercent of CPU this job got: 97%
\tElapsed (wall clock) time (h:mm:ss or m:ss): {elapsed}
\tMaximum resident set size (kbytes): 2048
\tExit status: 0
'''

# Statistics of CPU of the cgroup of a container, with the microseconds that it has used
CPU_STAT = 'usage_usec {usage}\nuser_usec 1000\nsystem_usec 500\nnr_periods 0\n'

@pytest.mark.parametrize('elapsed, seconds', [('0:01.80', 1.8), ('2:03.50', 123.5),
    ('1:02:03', 3723.0)])
def test_fetch_stats(elapsed:str, seconds:float):
    """ The wall time and the memory in bytes of a test case are read from the statistics of
    /usr/bin/time -v, and its CPU time from the cgroup of the container, since the last read """
    job = new_execution()
    job.cpu.usage = 1_000_000
    fake_commands(job, (CPU_STAT.format(usage=2_750_000), TIME_OUTPUT.format(elapsed=elapsed), 0))
    result = vyg.TestCaseResult({})
    job._fetch_stats(result, 4000.0)
    assert (result.wallTime, result.cpuTime, result.memory) == (seconds, 1.75, 2048 * 1024)
    assert job.cpu.usage == 2_750_000

def test_fetch_stats_wall_time_is_at_most_the_measured_one():
    """ A solution may write a longer wall time in the file of /usr/bin/time, but it is never
    longer than the time that the backend measured for its command """
    job = new_execution()
    fake_commands(job, ('', TIME_OUTPUT.format(elapsed='0:05.00'), 0))
    result = vyg.TestCaseResult({})
    job._fetch_stats(result, 0.3141)
    assert result.wallTime == 0.31

@pytest.mark.parametrize('cpu_stat, before, cpu_time, after', [
    ('', 1_000_000, 0, None),
    (CPU_STAT.format(usage=3_000_000), None, 0, 3_000_000),
    ('usage_usec x\n', 1_000_000, 0, None),
], ids=['no cgroup', 'no baseline', 'malformed'])
def test_fetch_stats_without_cgroup(cpu_stat:str, before:int, cpu_time:float, after:int):
    """ Without the statistics of the cgroup before and after a test case, its CPU time is 0 """
    job = new_execution()
    job.cpu.usage = before
    fake_commands(job, (cpu_stat, TIME_OUTPUT.format(elapsed='0:01.00'), 0))
    result = vyg.TestCaseResult({})
    job._fetch_stats(result, 2.0)
    assert (result.cpuTime, job.cpu.usage) == (cpu_time, after)

def test_fetch_stats_without_file():
    """ A solution may remove the file of statistics of /usr/bin/time, so its wall time and
    memory are 0, but its CPU time comes from the cgroup """
    job = new_execution()
    job.cpu.usage = 0
    fake_commands(job, (CPU_STAT.format(usage=250_000),
        'cat: vyg_time.txt: No such file or directory', 1))
    result = vyg.TestCaseResult({})
    job._fetch_stats(result, 1.0)
    assert (result.wallTime, result.cpuTime, result.memory) == (0, 0.25, 0)

@pytest.mark.parametrize('before, after, overhead, seconds', [
    (1_000_000, 1_500_000, 25_000, 0.475), (1_000_000, 1_010_000, 25_000, 0.0),
    (None, 1_500_000, 0, 0.0), (1_000_000, None, 0, 0.0),
], ids=['overhead subtracted', 'less than the overhead', 'no first read', 'no second read'])
def test_cpu_meter(before:int, after:int, overhead:int, seconds:float):
    """ The CPU time of a test case is what the container used since the last read, without the
    CPU of the commands around it, and 0 without the statistics of the cgroup """
    meter = cpu_meter.CpuMeter()
    meter.read(CPU_STAT.format(usage=before) if before is not None else '')
    meter.overhead = overhead
    assert meter.test_case_seconds(CPU_STAT.format(usage=after) if after is not None else '') == (
        seconds)
    assert meter.usage == after

def test_calibrate_cpu():
    """ The CPU of the commands around a test case is measured running an empty program as one """
    job = new_execution()
    commands = fake_commands(job, (CPU_STAT.format(usage=1_000_000), '', 0), ('', '', 0),
        (CPU_STAT.format(usage=1_025_000), '', 0))
    job._kill_student_processes = lambda: None
    job._calibrate_cpu()
    assert (job.cpu.overhead, job.cpu.usage) == (25_000, 1_025_000)
    assert commands.call_args_list[1].args[0] == ['true']

def test_calibrate_cpu_without_cgroup():
    """ Without the statistics of the cgroup, nothing is calibrated, and CPU times are 0 """
    job = new_execution()
    commands = fake_commands(job, ('', 'cat: /sys/fs/cgroup/cpu.stat: No such file', 1))
    job._calibrate_cpu()
    assert (job.cpu.overhead, job.cpu.usage, commands.call_count) == (0, None, 1)

def test_alecci_status_lines():
    """ The status lines of alecci are removed from its output, and its messages kept """
    output = ('Compiling with thread sanitizer support\nsolution.ale: deadlock warning: x\n'
        'Compilation successful! Executable created: solution\n')
    assert execution.ALECCI_STATUS.sub('', output) == 'solution.ale: deadlock warning: x\n'

@pytest.mark.parametrize('exit_code, wall_time, expected', [
    (0, 5.0, False), (1, 5.0, False), (execution.TIMEOUT_EXIT_CODE, 0.5, True),
    (execution.KILLED_EXIT_CODE, 2.0, True), (execution.KILLED_EXIT_CODE, 0.5, False),
])
def test_timed_out(exit_code:int, wall_time:float, expected:bool):
    """ A solution timed out if timeout stopped it; a SIGKILL before the limit is a crash, e.g. out
    of memory """
    result = vyg.TestCaseResult({'exitCode': exit_code, 'wallTime': wall_time})
    assert Execution._timed_out(result, 2.0) == expected

@pytest.mark.parametrize('wall_time, status, message', [
    (0.1, vyg.Status.TIMEOUT, 'Execution faster than expected'),
    (0.7, vyg.Status.PASSED, ''),
    (1.2, vyg.Status.TIMEOUT, 'Execution slower than expected'),
])
def test_check_time_range(wall_time:float, status:vyg.Status, message:str):
    """ A test case that passed must last between minDuration and maxDuration """
    job = new_execution(minDuration=0.5, maxDuration=1)
    result = vyg.TestCaseResult({'wallTime': wall_time})
    job._check_time_range(job.problem.tests[0], result)
    assert (result.status, result.message, job.result.status) == (status, message, status)

def test_bound_outputs_of_hidden_test_case():
    """ A hidden test case sends no output, and hides the numbers that the solution chooses """
    job = new_execution(maxOutputSize=100)
    result = vyg.TestCaseResult({'stdout': 'secret', 'stderr': 'secret', 'exitCode': 42,
        'threadCount': 3, 'memory': 100, 'wallTime': 1.5, 'cpuTime': 1.0,
        'message': 'Invalid amount of secondary threads (-17)'})
    job._bound_outputs(vyg.TestCase({'hidden': True}), result)
    assert (result.stdout, result.stderr, result.exitCode, result.threadCount, result.memory,
        result.wallTime, result.cpuTime) == ('', '', 1, 0, 0, 0, 0)
    assert result.message == 'Invalid amount of secondary threads (N)'

def test_bound_outputs_of_visible_test_case():
    """ A visible test case sends its outputs cut to maxOutputSize """
    job = new_execution(maxOutputSize=4)
    result = vyg.TestCaseResult({'stdout': 'abcdefg', 'stderr': 'abc', 'exitCode': 42})
    job._bound_outputs(vyg.TestCase({}), result)
    assert (result.stdout, result.stderr, result.exitCode) == (
        'abcd' + execution.TRUNCATED_MARK, 'abc', 42)

def test_hidden_test_cases_run_last():
    """ Hidden test cases run after the visible ones, and their results are sent in the order of
    the test cases, with the ones that did not run as pending """
    job = new_execution(tests=[{'hidden': True}, {}, {'hidden': True}, {}])
    assert job._test_order() == [1, 3, 0, 2]
    job.result.results = [vyg.TestCaseResult({'message': 'first'}),
        vyg.TestCaseResult({'message': 'second'})]
    job._sort_results()
    assert [(result.status, result.message) for result in job.result.results] == [
        (vyg.Status.PENDING, 'Not run'), (vyg.Status.PASSED, 'first'),
        (vyg.Status.PENDING, 'Not run'), (vyg.Status.PASSED, 'second')]

def slow_kill(*_, **__) -> tuple:
    """ A fake compiler that the kernel kills after a while, which lasts longer than 0.01 s """
    time.sleep(0.05)
    return '', '', execution.KILLED_EXIT_CODE

@pytest.mark.parametrize('outputs, time_left, message', [
    ([('', '', execution.TIMEOUT_EXIT_CODE)], math.inf, 'Compilation took more than 2 seconds'),
    ([slow_kill], 0.01, 'Compilation took more than 0.0'),
    ([('', '', execution.KILLED_EXIT_CODE)], math.inf,
        'The compiler was stopped, e.g. out of memory'),
    ([('', 'error: expected ;', 1)], math.inf, 'Compilation failed'),
    ([('', '', 0), ('', '', 1)], math.inf, 'Compilation failed'),
], ids=['timeout', 'killed at the limit', 'killed before', 'error', 'no executable'])
def test_compile_failures(outputs:list, time_left:float, message:str):
    """ A compilation that fails, lasts too long, is killed, or creates no executable stops the
    submission with a compiler error. A SIGKILL before the time limit is not of timeout. The time
    left of the submission bounds the time of the compiler """
    job = new_execution()
    answers = iter(outputs)
    def run_in_container(*_, **__) -> tuple:
        """ Answer the next output, or run the next fake command """
        output = next(answers)
        return output() if callable(output) else output
    job._run_in_container = run_in_container
    job.deadline = time.monotonic() + time_left
    with pytest.raises(execution.FailedSolution):
        job._compile()
    assert job.result.status == vyg.Status.COMPILER_ERROR
    assert job.result.message.startswith(message)

@pytest.mark.parametrize('language, stdout, stderr, output', [
    ('C', '', 'solution.c:1: warning: x', 'solution.c:1: warning: x'),
    ('C', 'first', 'second', 'first\nsecond'),
    ('Alecci', 'Compilation successful! Executable created: solution',
        'solution.ale: deadlock warning: x', 'solution.ale: deadlock warning: x'),
    ('Alecci', 'Compiling with thread sanitizer support\n'
        'Compilation successful! Executable created: solution', '', ''),
], ids=['standard error', 'both outputs', 'alecci warning', 'alecci status'])
def test_compiler_output(language:str, stdout:str, stderr:str, output:str):
    """ The compiler output has the lines of its standard output and then the ones of its standard
    error, without the status lines of alecci (TODO: remove them when alecci has a quiet mode) """
    job = new_execution(language, maxOutputSize=1000)
    fake_commands(job, (stdout, stderr, 0), ('', '', 0))
    job._compile()
    assert job.result.compileOutput == output

@pytest.mark.parametrize('stdin, min_threads, count, status', [
    ('4\n', 'stdin', 4, vyg.Status.PASSED),
    ('4\n', 'stdin', 3, vyg.Status.RUNTIME_ERROR),
    ('0004', 'stdin', 4, vyg.Status.PASSED),
    ('9' * 40, 'stdin', 2, vyg.Status.RUNTIME_ERROR),
    ('٣', 'stdin', 1, vyg.Status.PASSED),
    ('x', 'stdin', 0, vyg.Status.RUNTIME_ERROR),
    ('', 2, 2, vyg.Status.PASSED),
    ('', 2, 1, vyg.Status.RUNTIME_ERROR),
], ids=['stdin', 'stdin fewer', 'leading zeros', 'huge number', 'not ASCII digit',
    'not a number', 'problem', 'problem fewer'])
def test_thread_count_proof(stdin:str, min_threads, count:int, status:vyg.Status):
    """ gdb reports a New Thread line for each thread created, and their count must reach the
    minimum of the problem, or the first number of the input of the test case. Numbers out of
    ASCII digits or too large are not trusted: the default minimum is 1, and the maximum
    MAX_THREADS """
    job = new_execution(tests=[{'stdin': stdin}], minThreads=min_threads)
    gdb_output = ''.join(f'[New Thread 0x{index:x} (LWP {index})]\n' for index in range(count))
    fake_commands(job, (gdb_output, '', 0), (CPU_STAT.format(usage=1), '', 0))
    job._kill_student_processes = lambda: None
    result = vyg.TestCaseResult({})
    job._run_thread_count_proof(0, 'input001.txt', result)
    assert (result.threadCount, result.status) == (count, status)

def failing_execute(monkeypatch, error:Exception, expire:bool) -> tuple:
    """ Run a submission whose compilation raises the error, in a fake container, after the
    watchdog killed the container if expire. Return its result and the fake container """
    container = unittest.mock.MagicMock()
    def compile_fails(job:Execution):
        if expire:
            job._expire_deadline()
        raise error
    monkeypatch.setattr(Execution, '_create_container',
        lambda job: setattr(job, 'container', container))
    monkeypatch.setattr(Execution, '_copy_files', lambda job, files: None)
    monkeypatch.setattr(Execution, '_compile', compile_fails)
    return vyg.ExecutionResult(json.loads(new_execution().execute())), container

def test_internal_error_hides_details(monkeypatch):
    """ An unexpected error is answered with a generic message, without its details (e.g. paths of
    the host), and the container is removed """
    result, container = failing_execute(monkeypatch,
        docker.errors.APIError('/var/lib/docker/secret failed'), expire=False)
    assert (result.status, result.message) == (vyg.Status.INTERNAL_ERROR,
        'Internal error while running the solution')
    assert 'secret' not in vyg.to_json(result)
    container.remove.assert_called_once_with(force=True)

def test_watchdog_stops_submission(monkeypatch):
    """ When the watchdog kills the container of a submission that lasts too long, the error of
    its running command becomes a timeout """
    result, container = failing_execute(monkeypatch,
        docker.errors.APIError('container killed'), expire=True)
    assert (result.status, result.message) == (vyg.Status.TIMEOUT,
        'Submission exceeded the total time limit')
    container.kill.assert_called_once_with()
    container.remove.assert_called_once_with(force=True)

@pytest.mark.parametrize('context, expected', [
    (None, {}), ({}, {}), ({'user': 'ana', 'points': 3.5, 'admin': False, 'note': None},
        {'user': 'ana', 'points': 3.5, 'admin': False, 'note': None}),
    ({f'f{index}': index for index in range(32)}, {f'f{index}': index for index in range(32)}),
    ([], None), ('ana', None), ({'user': ['ana']}, None), ({'x' * 65: 1}, None),
    ({'user': 'x' * 257}, None), ({f'f{index}': index for index in range(33)}, None),
])
def test_parse_context(context, expected):
    """ The context of a submission is an object of up to 32 fields of short texts, numbers,
    booleans, or null; a missing one is empty, and anything else is invalid (None) """
    assert run_log.parse_context(context) == expected

@pytest.mark.parametrize('body, valid', [
    (b'{"problem": {}, "solution": {}}', True),
    (b'{"problem": {}, "solution": {}, "context": 5}', True),
    (b'{"problem": null, "solution": {}}', False), (b'[]', False), (b'{', False),
    (b'\xff', False), (b'[' * 100_000, False),
])
def test_parse_submission(body:bytes, valid:bool):
    """ A submission is a JSON object with problem and solution objects. The context is checked
    by parse_context() """
    assert bool(main.parse_submission(body)) == valid

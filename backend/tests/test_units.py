""" Unit tests of the classes of the backend and run_log.py that need no Docker: limits, outputs,
arguments, commands, statistics, verdicts, and the handling of errors. The steps that run commands
get a container with fake commands, or a fake client of Docker, which answer what a real one
would """
# Unit tests check the private steps of the classes, which submissions reach only through containers
# pylint: disable=protected-access
import collections
import concurrent.futures
import contextlib
import json
import math
import os
import time
import unittest.mock

import docker
import gunicorn.app.base
import pytest
import vyg

import cpu_meter
import gunicorn_conf
import machine_load
import main
import run_log
import run_slots
import settings
from bounded_output import MAX_OUTPUT_BYTES, TRUNCATED_LINE, TRUNCATED_MARK, BoundedOutput
from container import KILLED_EXIT_CODE, TIMEOUT_EXIT_CODE, Container
from deadline import DEADLINE_GRACE
from errors import FailedSolution, InvalidSubmission
from execution import Execution
from language import ALECCI_STATUS, LANGUAGES
from run_slots import RunSlots
from settings import config
from submission import (DEFAULT_DURATION, DEFAULT_TOTAL_DURATION, LIMITS, MIN_DURATION,
    Submission, limits_error)
from testcase_meter import TestCaseMeter
from testcase_runner import TestCaseRunner

# Limits of the runs: the ones of config/defaults.py, since the tests do not read
# config/config.py (conftest.py)
MAX_SHOWN_OUTPUT_SIZE = config['MAX_SHOWN_OUTPUT_SIZE']
MAX_RUN_DURATION = config['MAX_RUN_DURATION']
MAX_TOTAL_DURATION = config['MAX_TOTAL_DURATION']

def new_submission(language:str = 'C', tests:list = None, **problem) -> Submission:
    """ Return the Submission of an empty solution in the language, with the given test cases (one
    by default) and fields of the problem """
    files = {LANGUAGES[language].source_file: ''}
    return Submission({'languages': [language], 'tests': tests or [{}], **problem},
        {'language': language, 'files': files}, config)

def new_execution(language:str = 'C', tests:list = None, **problem) -> Execution:
    """ Return the Execution of new_submission() """
    return Execution(new_submission(language, tests, **problem))

def fake_commands(container:Container, *outputs:tuple) -> unittest.mock.Mock:
    """ Replace the commands of the container, which is not created, with fakes: run() answers each
    command with the next (stdout, stderr, exit_code) of outputs, and the others do nothing. Return
    the fake run() to inspect its calls """
    fake = unittest.mock.Mock(side_effect=list(outputs))
    container.run = fake
    container.copy_files = container.kill_processes = lambda *_: None
    return fake

def test_every_language_of_vyg_runs():
    """ Every language of VygOJ (vyg.LANGUAGE_EXTENSIONS), which the frontend offers in the problems
    without languages, runs in the backend, with the extensions of its files (#182) """
    assert set(vyg.LANGUAGE_EXTENSIONS.values()) == set(LANGUAGES)
    assert set(vyg.SOLUTION_EXTENSIONS) == set(LANGUAGES)
    for language, default in LANGUAGES.items():
        assert default.source_file.endswith(f'.{vyg.EXTENSION_LANGUAGES[language]}'), language

@pytest.mark.parametrize('value, expected', [
    (5, 5), (2.5, 2.5), (-1, 0), (11, 10), (True, 7), ('5', 7), (None, 7), ([5], 7),
    (math.nan, 7), (math.inf, 7), (-math.inf, 7), (10**400, 7), (-10**400, 7),
])
def test_bounded_number(value, expected):
    """ A number is clamped to the range, and anything else that is not a finite number, as JSON
    may carry, gets the default """
    assert Submission.bounded_number(value, 7, 0, 10) == expected

def test_bounded_output():
    """ An output keeps its first limit bytes, and from the rest only its first byte that is not
    white space """
    output = BoundedOutput(10)
    for chunk in (b'12345678', None, b'ab', b' \n', b'\t xyz', b'more'):
        output.append(chunk)
    assert output.data == b'12345678abx'

@pytest.mark.parametrize('chunks, expected', [
    ([b'1234567890'], b'1234567890'),
    ([b'1234567890 \n', b'\n'], b'1234567890'),
    ([b'12345678901'], b'12345678901'),
    ([b'1234567890', b'', b'  y'], b'1234567890y'),
])
def test_bounded_output_beyond_the_limit(chunks:list, expected:bytes):
    """ Beyond its limit, an output keeps only the first byte that is not white space, so an
    output that goes on is longer than the expected output, and white space at its end is
    ignored """
    output = BoundedOutput(10)
    for chunk in chunks:
        output.append(chunk)
    assert output.data == expected

def test_outputs_are_kept_beyond_the_expected_ones():
    """ A test case keeps its outputs up to the bytes of the expected ones and MAX_OUTPUT_BYTES
    more, so an expected output larger than MAX_OUTPUT_BYTES is compared complete. Other commands
    keep MAX_OUTPUT_BYTES """
    job = new_execution(tests=[{'stdout': 'ñ' * 10, 'stderr': 'x' * 5}])
    fake = fake_commands(job.container, ('ñ' * 10, 'x' * 5, 0))
    job.meter.measure = lambda test_result, elapsed: None
    result = job.runner.run(0, job.submission.problem.tests[0])
    assert fake.call_args.args[4] == (20 + MAX_OUTPUT_BYTES, 5 + MAX_OUTPUT_BYTES)
    assert result.status == vyg.Status.PASSED

@pytest.mark.parametrize('text, expected', [
    ('', 0), ('abc', 3), ('ñandú', 7), ('🦆', 4), ('\ud800', None), ('a\udfffb', None),
    (5, None), (None, None), (['a'], None),
])
def test_utf8_size(text, expected):
    """ Limits count bytes of UTF-8. A lone surrogate, which JSON may carry, or a value that is
    not a text, has no size """
    assert vyg.utf8_size(text) == expected

def test_solution_files_error_bounds_the_files_together():
    """ The files of a solution have up to max_bytes together, in UTF-8. With the defaults of
    config/defaults.py, the most files of the most bytes each fit """
    files = {'solution.c': 'ñ' * 3, 'tree.h': 'x' * 4}
    assert vyg.solution_files_error(files, 'C', 2, 6, 10) == ''
    assert vyg.solution_files_error(files, 'C', 2, 6, 9) == 'Source code exceeds 9 bytes'
    assert vyg.solution_files_error(files, 'C', 2, 5, 10) == 'solution.c exceeds 5 bytes'
    assert vyg.solution_files_error(files, 'C', 1, 6, 10) == 'A solution has at most 1 files'
    assert (config['MAX_SOLUTION_FILES'] * config['MAX_SOLUTION_FILE_SIZE']
        <= config['MAX_SOLUTION_SIZE'])

@pytest.mark.parametrize('files, expected', [
    ({'solution.c': 'x' * 2**20, 'tree.h': ''}, ''),
    ({'tree.h': ''}, 'Invalid file name for C: tree.h'),
    ({'solution.c': '', '../tree.h': ''}, 'Invalid file name for C: ../tree.h'),
    ({'solution.c': '', 'Tree.h': '', 'tree.h': ''}, 'Two files have the same name'),
])
def test_solution_names_error(files, expected):
    """ The names of the files of a solution are checked whatever their sizes, e.g. for the code
    of the log, which was checked with the limits of its time: the main file first, extensions of
    the language, and names that are safe files of a folder """
    assert vyg.solution_names_error(files, 'C') == expected

@pytest.mark.parametrize('name, language', [
    ('solution.c', 'C'), ('tree.h', 'C'), ('Map.hpp', 'C++'), ('main.cc', ''),
    ('Tree.java', 'Java'), ('game.py', 'Python'), ('philosophers.ale', 'Alecci'),
    ('readme.adoc', ''), ('Makefile', ''), ('src/tree.c', ''), ('../tree.c', ''),
    ('.tree.c', ''), ('árbol.c', ''), ('tree.C', ''), (5, ''), (None, ''),
])
def test_solution_file_language(name, language:str):
    """ The language of a file of a solution comes from its extension, which the solutions of
    only one language have, and its name has no folders nor other characters """
    assert vyg.solution_file_language(name) == language

@pytest.mark.parametrize('text', [
    '5', '"text"', 'null', '[]', '{}', '[' * 64 + ']' * 64, '{"a":' * 63 + '[]' + '}' * 63,
    '[' + '{"a": [1, "x"]}, ' * 1000 + '[]]', b'{"ok": [true]}',
])
def test_from_json_takes_values_up_to_the_most_levels(text):
    """ Values of JSON, in texts or bytes, with up to MAX_JSON_DEPTH levels of arrays and
    objects, whatever their length """
    assert vyg.MAX_JSON_DEPTH == 64
    assert vyg.from_json(text) == json.loads(text)

@pytest.mark.parametrize('text', [
    '[' * 65 + ']' * 65, '{"a":' * 64 + '[]' + '}' * 64, '[1, [2, ' + '[' * 63 + ']' * 65,
    '[' * 100_000 + ']' * 100_000, '{"a":' * 100_000 + '1' + '}' * 100_000, '{"a": ', b'\xff',
])
def test_from_json_rejects_values_nested_too_deep(text):
    """ Values nested more than MAX_JSON_DEPTH levels are rejected as invalid JSON, in every
    version of Python: 3.15 parses any depth, and the older ones raise RecursionError """
    with pytest.raises(ValueError):
        vyg.from_json(text)
    with pytest.raises(ValueError):
        vyg.from_json('[[[]]]', max_depth=2)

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
    mark = TRUNCATED_MARK if len(text.encode('utf-8')) > limit else ''
    assert BoundedOutput.truncate(text, limit) == expected + mark

# Lines with the numbers 1 to 39, of 2 bytes up to 9 and 3 bytes from 10: line 30 starts at byte 78
NUMBERS = '\n'.join(str(number) for number in range(1, 40))

@pytest.mark.parametrize('output, expected, limit', [
    (NUMBERS, NUMBERS, 20),
    (NUMBERS.replace('\n30\n', '\nX\n'), NUMBERS, 200),
    (NUMBERS.replace('\n4\n', '\nX\n'), NUMBERS, 20),
    (NUMBERS.replace('\n30\n', '\nX\n'), NUMBERS, 0),
    ('ab' * 30, 'a', 20),
])
def test_no_window(output:str, expected:str, limit:int):
    """ Outputs are shown from their start when they are equal, fit in the limit, or differ in
    the first half of the limit """
    assert BoundedOutput.window(output, expected, limit) is None

def test_window_of_the_first_difference():
    """ Far from the start, both outputs are shown from 3 lines before their first difference,
    after a mark of the part cut before, with the number of the line where they start """
    output = NUMBERS.replace('\n30\n', '\nX\n')
    assert BoundedOutput.window(output, NUMBERS, 20) == (27,
        f'{TRUNCATED_LINE}\n27\n28\n29\nX\n31\n32\n33\n{TRUNCATED_MARK}',
        f'{TRUNCATED_LINE}\n27\n28\n29\n30\n31\n32\n33{TRUNCATED_MARK}')
    # White space around the outputs is not compared, nor shown
    assert BoundedOutput.window(f' \n{output}\n', f'{NUMBERS}\n\n', 20)[0] == 27

def test_window_of_a_long_line():
    """ In a long line, the window starts half the limit before the difference, at a whole
    character """
    assert BoundedOutput.window('a' * 100 + 'b', 'a' * 100 + 'c', 20) == (1,
        f'{TRUNCATED_LINE}\n{"a" * 10}b', f'{TRUNCATED_LINE}\n{"a" * 10}c')
    # The difference is at byte 121, and the byte 112 continues the ñ that starts at 111
    assert BoundedOutput.window('a' + 'ñ' * 60 + 'x', 'a' + 'ñ' * 60, 18) == (1,
        f'{TRUNCATED_LINE}\n{"ñ" * 5}x', f'{TRUNCATED_LINE}\n{"ñ" * 5}')
    # A difference in the second byte of a character starts with it
    assert BoundedOutput.window('a' * 100 + 'ñ', 'a' * 100 + 'ó', 20) == (1,
        f'{TRUNCATED_LINE}\n{"a" * 9}ñ', f'{TRUNCATED_LINE}\n{"a" * 9}ó')

def test_bounded_output_text():
    """ Programs may write invalid UTF-8, which is replaced, and surrounding spaces are removed """
    output = BoundedOutput()
    output.append(b'\n\xff ok \xc3\n')
    assert output.text() == '\ufffd ok \ufffd'

@pytest.mark.parametrize('args, expected', [
    ('', []), ('a b', ['a', 'b']), ('"a b" c', ['a b', 'c']), ("'a \"b' c", ['a "b', 'c']),
    ('$(id) `id` $HOME * ~ ; | &&', ['$(id)', '`id`', '$HOME', '*', '~', ';', '|', '&&']),
    ('a\\ b', ['a b']), ('ñandú 🦆', ['ñandú', '🦆']),
])
def test_split_args(args:str, expected:list):
    """ Arguments are split as a shell would, but nothing is expanded or run """
    assert Submission.split_args(vyg.TestCase({'args': args})) == expected

@pytest.mark.parametrize('args', ['"a', "'a", 'a\\'])
def test_split_args_rejects_unbalanced_quotes(args:str):
    """ Arguments that a shell could not split make the submission invalid """
    with pytest.raises(InvalidSubmission):
        Submission.split_args(vyg.TestCase({'args': args}))

@pytest.mark.parametrize('field, value, expected', [
    ('max_duration', None, DEFAULT_DURATION),
    ('max_duration', 0, DEFAULT_DURATION),
    ('max_duration', 1.5, 1.5),
    ('max_duration', 10**6, MAX_RUN_DURATION),
    ('max_duration', 1e-20, MIN_DURATION),
    ('max_duration', -3, MIN_DURATION),
    ('max_duration', math.nan, DEFAULT_DURATION),
    ('max_duration', math.inf, DEFAULT_DURATION),
    ('max_duration', '5', DEFAULT_DURATION),
    ('max_duration', True, DEFAULT_DURATION),
])
def test_wall_time_limit(field:str, value, expected:float):
    """ The time limit of a test case is clamped to the range of the backend, and a missing or
    invalid one gets the default """
    problem = {field: value} if value is not None else {}
    submission = new_submission(**problem)
    assert submission.wall_time_limit(submission.problem.tests[0]) == expected

def test_wall_time_limit_of_test_case():
    """ A test case may have its own time limit, which overrides the one of the problem """
    submission = new_submission(tests=[{'max_duration': 3}, {}], max_duration=1)
    assert [submission.wall_time_limit(test) for test in submission.problem.tests] == [3, 1]

@pytest.mark.parametrize('value, expected', [
    (None, DEFAULT_TOTAL_DURATION), (0, DEFAULT_TOTAL_DURATION), (45, 45),
    (10**6, MAX_TOTAL_DURATION), (-1, MIN_DURATION),
    (math.nan, DEFAULT_TOTAL_DURATION),
])
def test_total_limit(value, expected:float):
    """ The time limit of the submission is clamped to the range of the backend """
    submission = new_submission(**({'max_total_duration': value} if value is not None else {}))
    assert submission.total_limit() == expected

@pytest.mark.parametrize('value, expected', [
    (None, 0), (1000, 1000), (-5, 0), (10**9, MAX_SHOWN_OUTPUT_SIZE), (math.inf, 0),
    (2.7, 2),
])
def test_output_limit(value, expected:int):
    """ The bytes of the outputs sent back are clamped to MAX_SHOWN_OUTPUT_SIZE. The frontend
    always sends them, and 0 sends no output """
    submission = new_submission(**({'max_output_size': value} if value is not None else {}))
    assert submission.output_limit == expected

def test_time_limits_of_config(monkeypatch):
    """ The time limits of config.py bound the ones of the problem, and the defaults too """
    monkeypatch.setitem(config, 'MAX_RUN_DURATION', 1.5)
    monkeypatch.setitem(config, 'MAX_TOTAL_DURATION', 20)
    submission = new_submission(tests=[{'max_duration': 5, 'min_duration': 4}, {}])
    assert [submission.wall_time_limit(test) for test in submission.problem.tests] == [1.5, 1.5]
    assert submission.min_duration(submission.problem.tests[0]) == 1.5
    assert submission.total_limit() == 20
    assert new_submission(max_total_duration=45).total_limit() == 20

@pytest.mark.parametrize('settings_, error', [
    ({}, ''),
    ({'MAX_RUN_DURATION': 0.5, 'MAX_SOLUTION_TESTS': 10**6}, ''),
    ({'MAX_PROBLEM_TESTS': 0}, 'MAX_PROBLEM_TESTS must be an integer greater than 0'),
    ({'MAX_PROBLEM_SIZE': -1}, 'MAX_PROBLEM_SIZE must be an integer greater than 0'),
    ({'MAX_SOLUTION_FILES': True}, 'MAX_SOLUTION_FILES must be an integer greater than 0'),
    ({'MAX_SOLUTION_SIZE': 1.5}, 'MAX_SOLUTION_SIZE must be an integer greater than 0'),
    ({'MAX_SHOWN_OUTPUT_SIZE': '16 KiB'},
        'MAX_SHOWN_OUTPUT_SIZE must be an integer greater than 0'),
    ({'MAX_RUN_DURATION': 0}, 'MAX_RUN_DURATION must be a number greater than 0'),
    ({'MAX_RUN_DURATION': 1e-12}, 'MAX_RUN_DURATION must be a number greater than 0'),
    ({'MAX_TOTAL_DURATION': math.inf}, 'MAX_TOTAL_DURATION must be a number greater than 0'),
    ({'MAX_TOTAL_DURATION': math.nan}, 'MAX_TOTAL_DURATION must be a number greater than 0'),
    ({'MAX_TOTAL_DURATION': '60'}, 'MAX_TOTAL_DURATION must be a number greater than 0'),
    ({'MAX_TOTAL_DURATION': None}, 'MAX_TOTAL_DURATION must be a number greater than 0'),
])
def test_limits_error(settings_:dict, error:str):
    """ The limits of config.py are sizes and counts, integers greater than 0, and seconds,
    numbers greater than 0 (MIN_DURATION at least, so `timeout` gets a limit) """
    assert limits_error({**{name: config[name] for name in LIMITS}, **settings_}) == error

def test_settings_of_the_server(tmp_path, monkeypatch):
    """ The settings of config.py of the server replace the defaults, and the backend does not
    start if a limit is not valid """
    path = tmp_path / 'config.py'
    path.write_text('MAX_PROBLEM_TESTS = 100\nMAX_RUN_DURATION = 4.5\n', encoding='utf-8')
    monkeypatch.setenv('VYGOJ_CONFIG', str(path))
    loaded = settings.load_config()
    assert (loaded['MAX_PROBLEM_TESTS'], loaded['MAX_RUN_DURATION']) == (100, 4.5)
    assert loaded['MAX_PROBLEM_SIZE'] == config['MAX_PROBLEM_SIZE']
    path.write_text('MAX_SOLUTION_FILES = 0\n', encoding='utf-8')
    with pytest.raises(RuntimeError, match=f'MAX_SOLUTION_FILES must be .* in {path}'):
        settings.load_config()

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
def test_measure(elapsed:str, seconds:float):
    """ The wall time and the memory in bytes of a test case are read from the statistics of
    /usr/bin/time -v, and its CPU time from the cgroup of the container, since the last read """
    meter = TestCaseMeter(Container())
    meter.cpu.usage = 1_000_000
    fake_commands(meter.container, (CPU_STAT.format(usage=2_750_000),
        TIME_OUTPUT.format(elapsed=elapsed), 0))
    result = vyg.TestCaseResult({})
    meter.measure(result, 4000.0)
    assert (result.wall_time, result.cpu_time, result.memory) == (seconds, 1.75, 2048 * 1024)
    assert meter.cpu.usage == 2_750_000

def test_measure_wall_time_is_at_most_the_measured_one():
    """ A solution may write a longer wall time in the file of /usr/bin/time, but it is never
    longer than the time that the backend measured for its command """
    meter = TestCaseMeter(Container())
    fake_commands(meter.container, ('', TIME_OUTPUT.format(elapsed='0:05.00'), 0))
    result = vyg.TestCaseResult({})
    meter.measure(result, 0.3141)
    assert result.wall_time == 0.31

@pytest.mark.parametrize('cpu_stat, before, cpu_time, after', [
    ('', 1_000_000, 0, None),
    (CPU_STAT.format(usage=3_000_000), None, 0, 3_000_000),
    ('usage_usec x\n', 1_000_000, 0, None),
], ids=['no cgroup', 'no baseline', 'malformed'])
def test_measure_without_cgroup(cpu_stat:str, before:int, cpu_time:float, after:int):
    """ Without the statistics of the cgroup before and after a test case, its CPU time is 0 """
    meter = TestCaseMeter(Container())
    meter.cpu.usage = before
    fake_commands(meter.container, (cpu_stat, TIME_OUTPUT.format(elapsed='0:01.00'), 0))
    result = vyg.TestCaseResult({})
    meter.measure(result, 2.0)
    assert (result.cpu_time, meter.cpu.usage) == (cpu_time, after)

def test_measure_without_file():
    """ A solution may remove the file of statistics of /usr/bin/time, so its wall time and
    memory are 0, but its CPU time comes from the cgroup """
    meter = TestCaseMeter(Container())
    meter.cpu.usage = 0
    fake_commands(meter.container, (CPU_STAT.format(usage=250_000),
        'cat: vyg_time.txt: No such file or directory', 1))
    result = vyg.TestCaseResult({})
    meter.measure(result, 1.0)
    assert (result.wall_time, result.cpu_time, result.memory) == (0, 0.25, 0)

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
    meter = TestCaseMeter(Container())
    commands = fake_commands(meter.container, (CPU_STAT.format(usage=1_000_000), '', 0),
        ('', '', 0), (CPU_STAT.format(usage=1_025_000), '', 0))
    meter.calibrate()
    assert (meter.cpu.overhead, meter.cpu.usage) == (25_000, 1_025_000)
    assert commands.call_args_list[1].args[0] == ['true']

def test_calibrate_cpu_without_cgroup():
    """ Without the statistics of the cgroup, nothing is calibrated, and CPU times are 0 """
    meter = TestCaseMeter(Container())
    commands = fake_commands(meter.container, ('', 'cat: /sys/fs/cgroup/cpu.stat: No such file', 1))
    meter.calibrate()
    assert (meter.cpu.overhead, meter.cpu.usage, commands.call_count) == (0, None, 1)

def test_alecci_status_lines():
    """ The status lines of alecci are removed from its output, and its messages kept """
    output = ('Compiling with thread sanitizer support\nsolution.ale: deadlock warning: x\n'
        'Compilation successful! Executable created: solution\n')
    assert ALECCI_STATUS.sub('', output) == 'solution.ale: deadlock warning: x\n'

@pytest.mark.parametrize('language, files, tools, command', [
    ('C', ['tree.c', 'tree.h', 'list.c'], ['lint', 'asan', 'memcheck'],
        'gcc -g -Wall -Wextra -std=gnu17 -pthread -fsanitize=address -fmessage-length=80 '
        'tree.c list.c -o tree -lm'),
    ('Alecci', ['solution.ale'], ['ubsan'], 'alecci --no-tsan solution.ale -o solution'),
    ('Alecci', ['solution.ale'], ['tsan'], 'alecci solution.ale -o solution'),
], ids=['C files and sanitizer', 'Alecci without tools', 'Alecci with tsan'])
def test_compile_command(language:str, files:list, tools:list, command:str):
    """ The compiler gets the options of the sanitizers that the problem asks for and it supports,
    then the sources without the headers, and then the suffix with the stem of the main file """
    flags = LANGUAGES[language].for_main_file(files[0])
    assert flags.compile_command(files, flags.supported_tools(tools)) == command.split()

@pytest.mark.parametrize('language, main_file, tools, command', [
    ('C', 'solution.c', ['lint', 'helgrind', 'memcheck'],
        'valgrind -q -s --sigill-diagnostics=yes --tool=helgrind ./solution a b'),
    ('Python', 'main.py', ['memcheck', 'asan', 'lint'],
        'python3 -W ignore::SyntaxWarning main.py a b'),
], ids=['C with valgrind', 'Python without valgrind'])
def test_run_argv(language:str, main_file:str, tools:list, command:str):
    """ The solution runs with the arguments of the test case after the first tool of the problem
    that runs it, e.g. valgrind, which only works on native executables """
    flags = LANGUAGES[language].for_main_file(main_file)
    assert flags.run_argv(['a', 'b'], flags.supported_tools(tools)) == command.split()

@pytest.mark.parametrize('exit_code, wall_time, expected', [
    (0, 5.0, False), (1, 5.0, False), (TIMEOUT_EXIT_CODE, 0.5, True),
    (KILLED_EXIT_CODE, 2.0, True), (KILLED_EXIT_CODE, 0.5, False),
])
def test_timed_out(exit_code:int, wall_time:float, expected:bool):
    """ A solution timed out if timeout stopped it; a SIGKILL before the limit is a crash, e.g. out
    of memory """
    result = vyg.TestCaseResult({'exit_code': exit_code, 'wall_time': wall_time})
    assert TestCaseRunner._timed_out(result, 2.0) == expected

@pytest.mark.parametrize('wall_time, status, message', [
    (0.1, vyg.Status.TIMEOUT, 'Execution faster than expected'),
    (0.7, vyg.Status.PASSED, ''),
    (1.2, vyg.Status.TIMEOUT, 'Execution slower than expected'),
])
def test_check_time_range(wall_time:float, status:vyg.Status, message:str):
    """ A test case that passed must last between min_duration and max_duration """
    job = new_execution(min_duration=0.5, max_duration=1)
    result = vyg.TestCaseResult({'wall_time': wall_time})
    job.runner._check_time_range(job.submission.problem.tests[0], result)
    assert (result.status, result.message) == (status, message)

def test_add_result():
    """ The result of the submission adds up the points and counts of the test cases that ran, and
    takes the status of the last one that failed in the order they ran """
    job = new_execution(tests=[{'points': 1}, {'points': 2}, {'points': 4}, {'points': 8}])
    statuses = [vyg.Status.WRONG, vyg.Status.PASSED, vyg.Status.TIMEOUT, vyg.Status.PASSED]
    for test, status, wall_time in zip(job.submission.problem.tests, statuses, [1, 3, 2, 0]):
        job._add_result(test, vyg.TestCaseResult({'status': status, 'wall_time': wall_time}))
    result = job.result
    assert (result.status, result.points, result.total_points, result.passed_test_count,
        result.max_wall_time, len(result.results)) == (vyg.Status.TIMEOUT, 10, 15, 2, 3, 4)

def test_bound_outputs_of_hidden_test_case():
    """ A hidden test case sends no output, and hides the numbers that the solution chooses """
    job = new_execution(max_output_size=100)
    result = vyg.TestCaseResult({'stdout': 'secret', 'stderr': 'secret', 'exit_code': 42,
        'thread_count': 3, 'memory': 100, 'wall_time': 1.5, 'cpu_time': 1.0,
        'message': 'Invalid amount of secondary threads (-17)'})
    job.runner._bound_outputs(vyg.TestCase({'hidden': True}), result)
    assert (result.stdout, result.stderr, result.exit_code, result.thread_count, result.memory,
        result.wall_time, result.cpu_time) == ('', '', 1, 0, 0, 0, 0)
    assert result.message == 'Invalid amount of secondary threads (N)'

def test_bound_outputs_of_visible_test_case():
    """ A visible test case sends its outputs cut to max_output_size """
    job = new_execution(max_output_size=4)
    result = vyg.TestCaseResult({'stdout': 'abcdefg', 'stderr': 'abc', 'exit_code': 42})
    job.runner._bound_outputs(vyg.TestCase({}), result)
    assert (result.stdout, result.stderr, result.exit_code) == (
        'abcd' + TRUNCATED_MARK, 'abc', 42)

@pytest.mark.parametrize('test, problem, windows', [
    ({'stdout': NUMBERS, 'stderr': NUMBERS}, {}, (27, 27)),
    ({'stdout': NUMBERS}, {}, (27, 0)),
    ({'stdout': NUMBERS, 'stderr': NUMBERS}, {'allow_indeterminism': 'lines'}, (0, 0)),
    ({'stdout': NUMBERS, 'custom': True}, {}, (0, 0)),
])
def test_bound_outputs_around_their_first_difference(test:dict, problem:dict, windows:tuple):
    """ The outputs that were compared are shown around their first difference with the expected
    ones, with them. An expected stderr that is empty is not compared, nor outputs whose lines may
    come in any order, nor the ones of test cases without expected outputs """
    job = new_execution(max_output_size=20, **problem)
    output = NUMBERS.replace('\n30\n', '\nX\n')
    result = vyg.TestCaseResult({'stdout': output, 'stderr': output})
    job.runner._bound_outputs(vyg.TestCase(test), result)
    assert (result.stdout_line, result.stderr_line) == windows
    for line, shown, expected in ((result.stdout_line, result.stdout, result.expected_stdout),
            (result.stderr_line, result.stderr, result.expected_stderr)):
        assert shown.startswith(TRUNCATED_LINE if line else '1\n2\n')
        assert expected.startswith(TRUNCATED_LINE) == bool(line)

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
    return '', '', KILLED_EXIT_CODE

@pytest.mark.parametrize('outputs, time_left, message', [
    ([('', '', TIMEOUT_EXIT_CODE)], math.inf, 'Compilation took more than 2 seconds'),
    ([slow_kill], 0.01, 'Compilation took more than 0.0'),
    ([('', '', KILLED_EXIT_CODE)], math.inf,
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
    job.container.run = run_in_container
    job.deadline.moment = time.monotonic() + time_left
    with pytest.raises(FailedSolution):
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
    job = new_execution(language, max_output_size=1000)
    fake_commands(job.container, (stdout, stderr, 0), ('', '', 0))
    job._compile()
    assert job.result.compile_output == output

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
def test_count_threads(stdin:str, min_threads, count:int, status:vyg.Status):
    """ gdb reports a New Thread line for each thread created, and their count must reach the
    minimum of the problem, or the first number of the input of the test case. Numbers out of
    ASCII digits or too large are not trusted: the default minimum is 1, and the maximum
    MAX_THREADS """
    job = new_execution(tests=[{'stdin': stdin}], min_threads=min_threads)
    gdb_output = ''.join(f'[New Thread 0x{index:x} (LWP {index})]\n' for index in range(count))
    fake_commands(job.container, (gdb_output, '', 0), (CPU_STAT.format(usage=1), '', 0))
    result = vyg.TestCaseResult({})
    job.runner._count_threads(job.submission.problem.tests[0], 'input001.txt', result)
    assert (result.thread_count, result.status) == (count, status)

def failing_execute(monkeypatch, error:Exception, expire:bool) -> tuple:
    """ Run a submission whose compilation raises the error, with a fake client of Docker, after the
    watchdog killed the container if expire. Return its result and the fake container of Docker """
    client = unittest.mock.MagicMock()
    def compile_fails(job:Execution):
        if expire:
            job.deadline._expire(job.container.kill)
        raise error
    monkeypatch.setattr('container.docker_client', client)
    monkeypatch.setattr(Execution, '_compile', compile_fails)
    return (vyg.ExecutionResult(json.loads(new_execution().execute())),
        client.containers.run.return_value)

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
def test_parse_body(body:bytes, valid:bool):
    """ The body of a /run request is a JSON object with problem and solution objects. The context
    is checked by parse_context() """
    assert bool(main.parse_body(body)) == valid

# Times of the processors as psutil tells them in Linux: user includes guest, and nice guest_nice
LinuxTimes = collections.namedtuple('LinuxTimes', ('user', 'nice', 'system', 'idle', 'iowait',
    'irq', 'softirq', 'steal', 'guest', 'guest_nice'))

def test_machine_load_in_linux(monkeypatch):
    """ The time of the virtual machines is counted once, and the one waiting for a disk is idle """
    monkeypatch.setattr(machine_load.psutil, 'cpu_times',
        lambda: LinuxTimes(100, 20, 30, 700, 100, 5, 5, 40, 60, 10))
    load = machine_load.machine_load()
    assert (load['cpu_busy'], load['cpu_total']) == (200, 1000)

@pytest.mark.parametrize('error', [PermissionError('/proc/stat'), RuntimeError('no MemTotal')])
def test_machine_load_that_cannot_be_read(monkeypatch, caplog, error:Exception):
    """ A system that does not tell its load is logged, and the status lacks it """
    monkeypatch.setattr(machine_load.psutil, 'virtual_memory',
        unittest.mock.Mock(side_effect=error))
    assert not machine_load.machine_load()
    assert 'could not be read' in caplog.text

def test_slots_of_runs(monkeypatch):
    """ Each run takes a slot of its own, also in other threads, until every slot is taken; a slot
    is free again when its run ends """
    monkeypatch.setattr(RunSlots, 'count', 3)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as thread:
        def take_in_thread() -> bool:
            """ Take a slot in another thread, and release it """
            def take() -> bool:
                with RunSlots.take() as taken:
                    return taken
            return thread.submit(take).result()
        with contextlib.ExitStack() as stack:
            assert [stack.enter_context(RunSlots.take()) for _ in range(2)] == [True, True]
            assert RunSlots.taken() == 2 and take_in_thread()
            assert stack.enter_context(RunSlots.take())
            assert RunSlots.taken() == 3 and not take_in_thread()
        assert RunSlots.taken() == 0 and take_in_thread()

@pytest.mark.parametrize('value, runs', [
    (None, run_slots.DEFAULT_RUNS), ('16', 16), (' 4\n', 4), ('1', 1), ('1024', 1024),
    ('0', None), ('1025', None), ('-1', None), ('', None), ('eight', None), ('2.5', None),
    ('\u0663', None), ('9' * 5000, None),
])
def test_runs_from_environment(monkeypatch, value:str, runs:int):
    """ VYGOJ_RUNS sets the number of slots, an integer from 1 to MAX_RUNS; the backend does not
    start with another value """
    if value is None:
        monkeypatch.delenv('VYGOJ_RUNS', raising=False)
    else:
        monkeypatch.setenv('VYGOJ_RUNS', value)
    if runs is None:
        with pytest.raises(SystemExit) as stop:
            run_slots.runs_from_environment()
        assert stop.value.code == run_slots.INVALID_RUNS_STATUS
    else:
        assert run_slots.runs_from_environment() == runs

def test_gunicorn_waits_for_the_runs(log_events, monkeypatch):
    """ A stop of gunicorn waits for the runs in progress: their total time, the watchdog that
    kills their container, and 10 seconds more, which gunicorn tells when it starts. The run log
    gets the start event when gunicorn listens, with the limits and the slots of runs, and the
    stop event when it stops in order, only after a start """
    assert gunicorn_conf.graceful_timeout == math.ceil(MAX_TOTAL_DURATION) + DEADLINE_GRACE + 10
    server = unittest.mock.Mock()
    gunicorn_conf.on_starting(server)
    server.log.info.assert_called_once_with('A stop waits up to %s seconds for the runs in '
        'progress', gunicorn_conf.graceful_timeout)
    monkeypatch.setitem(gunicorn_conf.STATE, 'started', False)
    monkeypatch.setenv('VYGOJ_VERSION', '0.4.0')
    monkeypatch.setenv('VYGOJ_RUNS', '3')
    monkeypatch.delenv('VYGOJ_COMMIT', raising=False)
    gunicorn_conf.on_exit(server)
    assert not log_events()
    gunicorn_conf.when_ready(server)
    gunicorn_conf.on_exit(server)
    start, stop = log_events()
    assert (start['event'], start['frontend'], stop['event']) == ('start', '', 'stop')
    assert start['data'] == {'version': '0.4.0', 'commit': '', 'runs': 3,
        'limits': {name: config[name] for name in LIMITS}}
    assert stop['data']['version'] == '0.4.0' and isinstance(stop['data']['uptime'], int)

class GunicornConfig(gunicorn.app.base.Application):
    """ The settings that gunicorn reads from gunicorn_conf.py, without the command line nor the
    app, as make server and make service pass it """

    def load_config(self):
        """ Read the settings of gunicorn_conf.py, as gunicorn does with --config """
        self.load_config_from_file(os.path.join(settings.APP_PATH, 'src', 'gunicorn_conf.py'))

    def init(self, parser, opts, args):
        """ The command line is not read """

    def load(self):
        """ The app is not loaded """

def test_gunicorn_reads_its_settings():
    """ gunicorn accepts gunicorn_conf.py: it reads as settings the names of the module that are
    settings of gunicorn, which would stop it with an invalid value """
    settings_ = GunicornConfig().cfg
    assert settings_.graceful_timeout == gunicorn_conf.graceful_timeout
    assert all(getattr(settings_, hook).__name__ == hook
        for hook in ('on_starting', 'when_ready', 'on_exit'))

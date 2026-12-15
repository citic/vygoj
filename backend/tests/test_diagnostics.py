""" The verdicts and messages that the backend gives, with real solutions run in containers: output
comparison, time limits, linter, sanitizers, valgrind, thread counts, test cases written by the
user, hidden test cases, points, and truncated outputs. Each status of vyg.Status appears at least
once. Solutions are short programs, mostly in C, which compiles fast """
import re
import textwrap

import pytest
import vyg

from bounded_output import TRUNCATED_LINE, TRUNCATED_MARK
from execution import Execution

def c_program(body:str, includes:str = 'stdio.h') -> str:
    """ Return a C program with the given body of main and the given headers """
    headers = ''.join(f'#include <{header}>\n' for header in includes.split())
    return f'{headers}\nint main(int argc, char* argv[]) {{\n{textwrap.indent(body, "  ")}\n}}\n'

def python_program(code:str) -> str:
    """ Return a Python program without the indentation of the code of the test """
    return textwrap.dedent(code).lstrip()

# Prints "ok" on the standard output, and the first argument on the standard error
OK_AND_STDERR = c_program('puts("ok");\nfprintf(stderr, "%s\\n", argv[1]);\nreturn 0;')

@pytest.mark.parametrize('args, expected', [('warning', vyg.Status.PASSED),
    ('other', vyg.Status.WRONG)])
def test_expected_stderr(judge, args:str, expected:vyg.Status):
    """ A test case that expects a standard error compares it """
    result = judge(OK_AND_STDERR, tests=[{'args': args, 'stdout': 'ok', 'stderr': 'warning'}])
    assert result.status == expected
    assert result.results[0].message == ('' if expected == vyg.Status.PASSED else 'Wrong stderr')

@pytest.mark.parametrize('must_contain, expected, message', [
    ('pthread_create', vyg.Status.WRONG, 'Missing pthread_create in solution'),
    (['puts', 'return', 'stderr'], vyg.Status.PASSED, ''),
    (['puts', 'fork'], vyg.Status.WRONG, 'Missing fork in solution'),
])
def test_must_contain(judge, must_contain, expected:vyg.Status, message:str):
    """ must_contain is a text or a list of texts that the code must have """
    result = judge(OK_AND_STDERR, tests=[{'args': 'x', 'stdout': 'ok', 'stderr': 'x'}],
        must_contain=must_contain)
    assert (result.status, result.message) == (expected, message)

@pytest.mark.parametrize('indeterminism, expected', [('lines', vyg.Status.PASSED),
    ('none', vyg.Status.WRONG)])
def test_indeterminism_of_lines(judge, indeterminism:str, expected:vyg.Status):
    """ allow_indeterminism lines accepts the lines of the output in any order """
    result = judge(c_program('puts("second");\nputs("first");'),
        tests=[{'stdout': 'first\nsecond\n'}], allow_indeterminism=indeterminism)
    assert result.status == expected

def test_language_not_allowed(judge):
    """ A solution in a language that the problem does not allow is not compiled """
    result = judge(c_program('return 0;'), languages=['Java', 'Python'])
    assert (result.status, result.message, result.results) == (vyg.Status.COMPILER_ERROR,
        'Not allowed language for problem: C', [])

def test_total_time_limit(judge):
    """ Test cases do not start after max_total_duration, and the one that runs at that time is cut.
    The ones that did not run are pending """
    sleeper = c_program('sleep(10);\nreturn 0;', 'unistd.h')
    result = judge(sleeper, tests=[{}, {}, {}], max_duration=20, max_total_duration=3)
    assert (result.status, result.message) == (vyg.Status.TIMEOUT,
        'Total time limit exceeded (3 s): 2 test cases not run')
    assert [(test.status, test.message) for test in result.results] == [
        (vyg.Status.TIMEOUT, 'Total time limit exceeded'), (vyg.Status.PENDING, 'Not run'),
        (vyg.Status.PENDING, 'Not run')]

def test_faster_than_expected(judge):
    """ A test case that passed in less than min_duration fails """
    result = judge(c_program('return 0;'), min_duration=0.5)
    assert (result.status, result.results[0].message) == (vyg.Status.TIMEOUT,
        'Execution faster than expected')

def test_slow_enough(judge):
    """ A test case that lasts between min_duration and max_duration passes, and its wall time is
    measured """
    result = judge(c_program('usleep(300000);\nreturn 0;', 'unistd.h'), min_duration=0.2,
        max_duration=2)
    assert result.status == vyg.Status.PASSED
    assert 0.2 <= result.results[0].wall_time < 1.5

def test_solution_that_ignores_sigterm(judge):
    """ A solution that ignores the SIGTERM of timeout is killed and timed out """
    code = c_program('signal(SIGTERM, SIG_IGN);\nfor (volatile int forever = 1; forever; ) {\n}',
        'signal.h')
    result = judge(code, max_duration=1)
    assert (result.status, result.results[0].message) == (vyg.Status.TIMEOUT,
        'Time limit exceeded')

# Code that cpplint accepts, and code with errors of style
LINTED = '// Copyright 2026 VygOJ\n\n#include <stdio.h>\n\nint main(void) {\n  puts("ok");\n}\n'
UNLINTED = '#include <stdio.h>\nint main(void){puts("ok");}\n'

def test_linter_rejects_style_errors(judge):
    """ cpplint rejects a C solution with errors of style, even if its test cases pass """
    result = judge(UNLINTED, tests=[{'stdout': 'ok'}], tools='lint')
    assert (result.status, result.message) == (vyg.Status.COMPILER_ERROR,
        'Linter found errors in the code')
    assert 'legal/copyright' in result.compile_output
    assert result.results[0].status == vyg.Status.PASSED

def test_linter_accepts_clean_code(judge):
    """ A C solution that cpplint accepts is judged by its test cases """
    result = judge(LINTED, tests=[{'stdout': 'ok'}], tools='lint')
    assert (result.status, result.compile_output) == (vyg.Status.PASSED, '')

# Programs with a defect that a tool of the problem finds, and what it reports
HEAP_OVERFLOW = c_program('int* numbers = malloc(4 * sizeof(int));\nnumbers[4] = 1;\n'
    'free(numbers);\nputs("ok");\nreturn 0;', 'stdio.h stdlib.h')
SIGNED_OVERFLOW = c_program('int value = INT_MAX;\nvalue += argc;\nputs("ok");\nreturn 0;',
    'limits.h stdio.h')
LEAK = c_program('char* leaked = malloc(100);\nleaked[0] = 1;\nputs("ok");\nreturn 0;',
    'stdio.h stdlib.h')
DATA_RACE = '''#include <pthread.h>
#include <stdio.h>

long counter = 0;

void* increment(void* data) {
  (void)data;
  for (int index = 0; index < 100000; ++index) {
    ++counter;
  }
  return NULL;
}

int main(void) {
  pthread_t threads[2];
  for (int index = 0; index < 2; ++index) {
    pthread_create(&threads[index], NULL, increment, NULL);
  }
  for (int index = 0; index < 2; ++index) {
    pthread_join(threads[index], NULL);
  }
  puts("ok");
  return 0;
}
'''

@pytest.mark.parametrize('tool, code, message, report', [
    ('asan', HEAP_OVERFLOW, 'Exit code 1', 'AddressSanitizer: heap-buffer-overflow'),
    ('ubsan', SIGNED_OVERFLOW, 'Unexpected standard error output', 'signed integer overflow'),
    ('tsan', DATA_RACE, 'Exit code 66', 'ThreadSanitizer: data race'),
    ('memcheck', LEAK, 'Unexpected standard error output', 'definitely lost'),
    ('helgrind', DATA_RACE, 'Unexpected standard error output', 'Possible data race'),
])
def test_tools_find_defects(judge, tool:str, code:str, message:str, report:str):
    """ A sanitizer or a tool of valgrind that finds a defect makes the test case a runtime error,
    and its report is in the standard error """
    result = judge(code, tests=[{'stdout': 'ok'}], tools=tool)
    test = result.results[0]
    assert (result.status, test.status, test.message) == (vyg.Status.RUNTIME_ERROR,
        vyg.Status.RUNTIME_ERROR, message)
    assert report in test.stderr

# A correct program with a secondary thread
THREAD = c_program('pthread_t thread;\npthread_create(&thread, NULL, run, NULL);\n'
    'pthread_join(thread, NULL);\nputs("ok");\nreturn 0;', 'pthread.h stdio.h').replace(
    'int main', 'void* run(void* data) {\n  return data;\n}\n\nint main')

@pytest.mark.parametrize('tool', ['asan', 'ubsan', 'tsan', 'memcheck', 'helgrind'])
def test_tools_accept_correct_programs(judge, tool:str):
    """ A correct program passes with every tool. valgrind writes its summary of 0 errors on the
    standard error, which is not a failure """
    result = judge(THREAD, tests=[{'stdout': 'ok'}], tools=tool)
    assert result.status == vyg.Status.PASSED

@pytest.mark.parametrize('language, code', [
    ('Python', 'print("ok")\n'),
    ('Java', 'public class Solution {\n  public static void main(String[] args) {\n'
        '    System.out.println("ok");\n  }\n}\n'),
])
def test_tools_ignored_by_languages_not_native(judge, language:str, code:str):
    """ Sanitizers, valgrind, and the linter do not apply to Python and Java """
    result = judge(code, language, tests=[{'stdout': 'ok'}], tools='asan tsan memcheck lint')
    assert (result.status, result.compile_output) == (vyg.Status.PASSED, '')

# Programs that create the number of secondary threads of their input in each language
THREADS_OF_INPUT = {
    'C': c_program('int count = 0;\nif (scanf("%d", &count) != 1) return 1;\n'
        'pthread_t* threads = calloc(count, sizeof(pthread_t));\n'
        'for (int index = 0; index < count; ++index) {\n'
        '  pthread_create(&threads[index], NULL, run, NULL);\n}\n'
        'for (int index = 0; index < count; ++index) {\n'
        '  pthread_join(threads[index], NULL);\n}\nfree(threads);\nputs("ok");\nreturn 0;',
        'pthread.h stdio.h stdlib.h').replace('int main',
        'void* run(void* data) {\n  return data;\n}\n\nint main'),
    'Python': python_program('''
        import threading

        threads = [threading.Thread(target=lambda: None) for _ in range(int(input()))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        print("ok")
        '''),
    'Alecci': python_program('''
        procedure work(thread_number as int)
          mutable unused as int := thread_number
        end procedure

        procedure main(argc, argv)
          mutable count as int := 0
          scan `{count}`
          mutable threads := create_threads(count, work)
          join_threads(threads)
          print `ok`
        end procedure
        '''),
}

@pytest.mark.parametrize('language', THREADS_OF_INPUT)
def test_thread_count(judge, language:str):
    """ gdb counts the secondary threads of each test case, which must be at least the first number
    of the input with min_threads stdin, and at most max_threads """
    tests = [{'stdin': '3', 'stdout': 'ok'}, {'stdin': '5', 'stdout': 'ok', 'max_threads': 4}]
    result = judge(THREADS_OF_INPUT[language], language, tests, min_threads='stdin')
    assert [(test.status, test.thread_count, test.message) for test in result.results] == [
        (vyg.Status.PASSED, 3, ''),
        (vyg.Status.RUNTIME_ERROR, 5, 'Invalid amount of secondary threads (5)')]

def test_thread_count_is_not_checked_in_java(judge):
    """ The JVM creates threads of its own, so the threads of Java solutions are not counted """
    code = ('public class Solution {\n  public static void main(String[] args) {\n'
        '    System.out.println("ok");\n  }\n}\n')
    result = judge(code, 'Java', tests=[{'stdout': 'ok'}], min_threads=3)
    assert (result.status, result.results[0].thread_count) == (vyg.Status.PASSED, 0)

def test_python_warnings_at_run_time(judge):
    """ Python solutions run without the warnings of the compiler, which the compiler output shows
    once, but the warnings of the running program are written on the standard error, which the
    test case does not expect """
    code = python_program('''
        import warnings

        print(5 is 5)
        warnings.warn('careful')
        ''')
    result = judge(code, 'Python', tests=[{'stdout': 'True'}])
    test = result.results[0]
    assert 'SyntaxWarning' in result.compile_output
    assert (result.status, test.message) == (vyg.Status.RUNTIME_ERROR,
        'Unexpected standard error output')
    assert 'UserWarning: careful' in test.stderr and 'SyntaxWarning' not in test.stderr

def test_custom_test_cases_are_not_compared(judge):
    """ The outputs of a custom test case, e.g. one with the input and arguments of the solution in
    a problem without test cases, are shown, not compared, and its standard error is not a
    failure """
    result = judge(OK_AND_STDERR, tests=[], student={'args': 'debug'})
    test = result.results[0]
    assert (result.status, test.stdout, test.stderr) == (vyg.Status.PASSED, 'ok', 'debug')
    result = judge(OK_AND_STDERR, tests=[{'args': 'debug', 'stdout': 'other', 'custom': True}])
    test = result.results[0]
    assert (result.status, test.stdout, test.stderr) == (vyg.Status.PASSED, 'ok', 'debug')

def test_test_cases_of_the_student(judge):
    """ The test cases of the student run after the ones of the problem and give no points. Their
    outputs are compared only if they have an expected one """
    tests = [{'args': 'b', 'stdout': 'b', 'points': 5}, {'args': 'c'}, {'args': 'd', 'stdout': 'e'}]
    result = judge(c_program('puts(argv[1]);'), tests=[{'args': 'a', 'stdout': 'a', 'points': 1}],
        student={'tests': tests})
    assert [(test.status, test.stdout) for test in result.results] == [(vyg.Status.PASSED, 'a'),
        (vyg.Status.PASSED, 'b'), (vyg.Status.PASSED, 'c'), (vyg.Status.WRONG, 'd')]
    assert (result.status, result.passed_test_count, result.points, result.total_points) == (
        vyg.Status.WRONG, 3, 1, 1)

def test_expected_stderr_of_the_student(judge):
    """ The test cases of the student compare their expected standard error as the ones of the
    problem. One with only an expected error is compared too, with an empty expected output, and
    one with only an expected output fails if the solution writes on the standard error """
    tests = [{'args': 'warning', 'stdout': 'ok', 'stderr': 'warning'},
        {'args': 'other', 'stdout': 'ok', 'stderr': 'warning'}, {'args': 'x', 'stderr': 'x'},
        {'args': 'debug', 'stdout': 'ok'}]
    result = judge(OK_AND_STDERR, tests=[{'args': 'a', 'stdout': 'ok', 'stderr': 'a'}],
        student={'tests': tests})
    assert [(test.status, test.message) for test in result.results[1:]] == [
        (vyg.Status.PASSED, ''), (vyg.Status.WRONG, 'Wrong stderr'),
        (vyg.Status.WRONG, 'Wrong stdout'),
        (vyg.Status.RUNTIME_ERROR, 'Unexpected standard error output')]

def test_custom_test_case_that_crashes(judge):
    """ A test case written by the user still fails if its solution crashes """
    result = judge(c_program('return 2;'), tests=[{'custom': True}])
    assert (result.status, result.results[0].message) == (vyg.Status.RUNTIME_ERROR,
        'Exit code 2')

# Appends its input to a file and prints the file, then exits with the number of its input
APPEND_INPUT = python_program('''
    import sys

    with open('seen.txt', 'a', encoding='utf-8') as file:
        file.write(input() + '\\n')
    with open('seen.txt', encoding='utf-8') as file:
        print(file.read())
    sys.exit(int(sys.argv[1]))
    ''')

def test_hidden_test_cases(judge):
    """ Hidden test cases run after the visible ones, so these cannot show what a hidden one
    read; their outputs are not sent, and their numbers are hidden. Results keep the order of
    the test cases """
    tests = [{'args': '42', 'stdin': 'secret', 'stdout': 'public\nsecret', 'hidden': True},
        {'args': '0', 'stdin': 'public', 'stdout': 'public'}]
    result = judge(APPEND_INPUT, 'Python', tests)
    hidden, visible = result.results
    assert (visible.status, visible.stdout) == (vyg.Status.PASSED, 'public')
    assert (hidden.status, hidden.message, hidden.exit_code, hidden.stdout, hidden.memory,
        hidden.wall_time) == (vyg.Status.RUNTIME_ERROR, 'Exit code N', 1, '', 0, 0)
    assert 'secret' not in vyg.to_json(result) and '42' not in vyg.to_json(result)

def test_points(judge):
    """ The points of the test cases that passed are added up """
    tests = [{'stdout': 'ok', 'points': 1}, {'stdout': 'no', 'points': 2},
        {'stdout': 'ok', 'points': 4}, {'stdout': 'ok', 'points': -0.5}]
    result = judge(c_program('puts("ok");'), tests=tests)
    assert (result.status, result.passed_test_count, result.points, result.total_points) == (
        vyg.Status.WRONG, 3, 4.5, 6.5)

def test_outputs_are_truncated(judge):
    """ The outputs of a test case and of the compiler are cut to max_output_size """
    code = c_program('for (int index = 0; index < 1000; ++index) {\n  putchar(\'x\');\n}\n'
        'int unused1, unused2, unused3, unused4;\nreturn 0;')
    result = judge(code, tests=[{'stdout': 'x' * 1000}], max_output_size=100)
    assert result.status == vyg.Status.PASSED
    assert result.results[0].stdout == 'x' * 100 + TRUNCATED_MARK
    assert len(result.compile_output) <= 100 + len(TRUNCATED_MARK)
    assert result.compile_output.endswith(TRUNCATED_MARK)

def test_outputs_around_their_first_difference(judge):
    """ A long output that differs from the expected one far from its start is shown around
    the difference, with the expected output, from the same line """
    code = c_program('for (int number = 1; number <= 1000; ++number) {\n'
        '  printf("%d\\n", number == 900 ? -1 : number);\n}\nreturn 0;')
    expected = ''.join(f'{number}\n' for number in range(1, 1001))
    result = judge(code, tests=[{'stdout': expected}], max_output_size=100)
    test_result = result.results[0]
    assert (test_result.status, test_result.message, test_result.stdout_line) == (
        vyg.Status.WRONG, 'Wrong stdout', 897)
    assert test_result.stdout.startswith(f'{TRUNCATED_LINE}\n897\n898\n899\n-1\n901\n')
    assert test_result.expected_stdout.startswith(f'{TRUNCATED_LINE}\n897\n898\n899\n900\n')
    assert test_result.stdout.endswith(TRUNCATED_MARK)

def test_resources_are_measured(judge):
    """ Each test case reports its wall time, CPU time, and maximum memory """
    code = c_program('char* block = malloc(64 << 20);\nmemset(block, 1, 64 << 20);\n'
        'for (volatile long index = 0; index < 300000000; ++index) {\n}\n'
        'return block[argc] - 1;', 'stdlib.h string.h')
    test = judge(code, max_duration=10).results[0]
    assert test.status == vyg.Status.PASSED
    assert test.memory >= 64 << 20
    assert 0.05 < test.cpu_time <= test.wall_time + 0.05

def test_internal_error(judge, monkeypatch):
    """ An unexpected error answers a generic message without its details, and the container is
    removed (the judge fixture checks it) """
    def fail(_):
        raise RuntimeError('/var/lib/vygoj/secret')
    monkeypatch.setattr(Execution, '_compile', fail)
    result = judge(c_program('return 0;'))
    assert (result.status, result.message) == (vyg.Status.INTERNAL_ERROR,
        'Internal error while running the solution')
    assert 'secret' not in vyg.to_json(result)

def test_alecci_status_lines_are_removed(judge):
    """ The status lines of alecci are removed from its output, also when it writes warnings """
    code = python_program('''
        procedure main(argc, argv)
          shared mutable available := semaphore(1)
          wait(available)
          print `ok`
        end procedure
        ''')
    result = judge(code, 'Alecci', tests=[{'stdout': 'ok'}])
    assert 'deadlock warning' in result.compile_output
    assert not re.search('Compiling with|Compilation successful', result.compile_output)

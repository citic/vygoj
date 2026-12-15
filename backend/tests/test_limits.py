""" Submissions that reach the limits of the backend, made in memory when the tests run: the largest
file and solution, input, expected output, and number of test cases, outputs larger than the
backend keeps, and the connections with Docker. The limits of the request itself are checked in
test_requests.py """
import gc
import os

import pytest
import vyg

from bounded_output import MAX_OUTPUT_BYTES, TRUNCATED_MARK
from settings import config

# Limits of the runs: the ones of config/defaults.py, since the tests do not read
# config/config.py (conftest.py)
MAX_PROBLEM_TESTS = config['MAX_PROBLEM_TESTS']
MAX_PROBLEM_SIZE = config['MAX_PROBLEM_SIZE']
MAX_SOLUTION_FILES = config['MAX_SOLUTION_FILES']
MAX_SOLUTION_FILE_SIZE = config['MAX_SOLUTION_FILE_SIZE']
MAX_SOLUTION_TESTS = config['MAX_SOLUTION_TESTS']
MAX_SHOWN_OUTPUT_SIZE = config['MAX_SHOWN_OUTPUT_SIZE']
MAX_TOTAL_DURATION = config['MAX_TOTAL_DURATION']

# Bytes of the test cases of a problem (MAX_PROBLEM_SIZE of the config.py of the frontend)
PROBLEM_BYTES = MAX_PROBLEM_SIZE

def test_largest_code(judge):
    """ A file of almost MAX_SOLUTION_FILE_SIZE is copied, compiled, and run """
    count = 2_700
    numbers = ','.join(str(index) for index in range(count))
    code = (f'#include <stdio.h>\n\nstatic const int numbers[] = {{{numbers}}};\n\n'
        'int main(void) {\n  long sum = 0;\n'
        f'  for (int index = 0; index < {count}; ++index) {{\n    sum += numbers[index];\n  }}\n'
        '  printf("%ld\\n", sum);\n  return 0;\n}\n')
    assert MAX_SOLUTION_FILE_SIZE - 4 * 1024 < len(code) <= MAX_SOLUTION_FILE_SIZE
    result = judge(code, tests=[{'stdout': str(count * (count - 1) // 2)}])
    assert result.status == vyg.Status.PASSED

def test_largest_solution(judge):
    """ A solution of MAX_SOLUTION_FILES files of almost MAX_SOLUTION_FILE_SIZE each is copied,
    compiled, and run """
    header = '// ' + 'x' * 76 + '\n'
    headers = {f'file{index}.h': header * (MAX_SOLUTION_FILE_SIZE // len(header))
        for index in range(1, MAX_SOLUTION_FILES)}
    code = (''.join(f'#include "{name}"\n' for name in headers)
        + '#include <stdio.h>\n\nint main(void) {\n  puts("ok");\n}\n')
    result = judge({'solution.c': code, **headers}, tests=[{'stdout': 'ok'}])
    assert result.status == vyg.Status.PASSED

def test_largest_input(judge):
    """ The input of a test case of the most bytes of the test cases of a problem reaches the
    solution complete """
    code = ('#include <stdio.h>\n\nint main(void) {\n  long count = 0;\n'
        '  while (getchar() != EOF) {\n    ++count;\n  }\n  printf("%ld\\n", count);\n}\n')
    # 'ñandú\n' has 8 bytes, and the expected output, the count of bytes of the input, the last 8
    stdin = 'ñandú\n' * (PROBLEM_BYTES // 8 - 1)
    size = len(stdin.encode('utf-8'))
    assert size + len(str(size)) == PROBLEM_BYTES
    result = judge(code, tests=[{'stdin': stdin, 'stdout': str(size)}])
    assert result.status == vyg.Status.PASSED

def test_most_test_cases(judge):
    """ A problem with MAX_PROBLEM_TESTS test cases and a solution with MAX_SOLUTION_TESTS run all
    of them, and only the ones of the problem give points """
    code = '#include <stdio.h>\n\nint main(int argc, char* argv[]) {\n  puts(argv[1]);\n}\n'
    tests = [{'args': str(index), 'stdout': str(index), 'points': 1}
        for index in range(MAX_PROBLEM_TESTS)]
    own_tests = [{'args': str(index), 'stdout': str(index)} for index in range(
        MAX_SOLUTION_TESTS)]
    result = judge(code, tests=tests, student={'tests': own_tests},
        max_total_duration=MAX_TOTAL_DURATION)
    count = MAX_PROBLEM_TESTS + MAX_SOLUTION_TESTS
    assert (result.status, result.passed_test_count, len(result.results), result.points) == (
        vyg.Status.PASSED, count, count, MAX_PROBLEM_TESTS)

def open_descriptors() -> int:
    """ Return the count of files and sockets open by this process """
    return len(os.listdir('/dev/fd'))

def test_connections_with_docker_are_closed(judge):
    """ Each command run in the container closes its connection with Docker when it ends, without
    waiting for the garbage collector, so a submission of many test cases does not exhaust the
    files that a worker may open. The Docker client keeps a few connections open to reuse them,
    so a first submission fills its pool before counting """
    code = '#include <stdio.h>\n\nint main(void) {\n  puts("ok");\n}\n'
    judge(code, tests=[{'stdout': 'ok'}] * 3)
    gc.collect()
    gc.disable()
    try:
        before = open_descriptors()
        result = judge(code, tests=[{'stdout': 'ok'}] * 30)
        after = open_descriptors()
    finally:
        gc.enable()
    assert result.status == vyg.Status.PASSED
    assert after - before < 5

# Writes the given MiB of x to its standard output, or forever if none is given
FLOOD = '''#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int main(int argc, char* argv[]) {
  static char block[1 << 20];
  memset(block, 'x', sizeof block);
  for (long mib = 0; argc < 2 || mib < atol(argv[1]); ++mib) {
    fwrite(block, 1, sizeof block, stdout);
  }
  return 0;
}
'''

@pytest.mark.parametrize('args, max_duration, status', [
    ('100', 10, vyg.Status.WRONG), ('', 1, vyg.Status.TIMEOUT)])
def test_output_flood(judge, args:str, max_duration:float, status:vyg.Status):
    """ The backend keeps the first MAX_OUTPUT_BYTES of an output without expected output, and
    sends the first max_output_size bytes, whatever the solution writes, in a while or until its
    time limit """
    result = judge(FLOOD, tests=[{'args': args}], max_output_size=100, max_duration=max_duration)
    assert result.status == status
    assert result.results[0].stdout == 'x' * 100 + TRUNCATED_MARK

def test_invalid_utf8_output(judge):
    """ An output that is not valid UTF-8 is replaced and sent as valid JSON """
    code = ('#include <stdio.h>\n\nint main(void) {\n  fputs("ok\\xff\\xc3", stdout);\n'
        '  return 0;\n}\n')
    result = judge(code, tests=[{'stdout': 'ok'}])
    assert (result.status, result.results[0].stdout) == (vyg.Status.WRONG, 'ok\ufffd\ufffd')

# Prints n times the letter a and then the text of its second argument
PRINT_AS = ('#include <stdio.h>\n#include <stdlib.h>\n\nint main(int argc, char* argv[]) {\n'
    '  for (long index = atol(argv[1]); index > 0; --index) {\n    putchar(\'a\');\n  }\n'
    '  fputs(argc > 2 ? argv[2] : "", stdout);\n  return 0;\n}\n')

def test_largest_expected_output(judge):
    """ An expected output of the most bytes of the test cases of a problem is compared complete:
    the backend keeps the bytes of the expected output and MAX_OUTPUT_BYTES more. The new line that
    the solution writes after it is ignored, as any white space at the end of an output """
    size = PROBLEM_BYTES - 64
    result = judge(PRINT_AS, tests=[{'args': f"{size} '\n'", 'stdout': 'a' * size + '\n'}])
    assert result.status == vyg.Status.PASSED

@pytest.mark.parametrize('rest', ['wrong', "' \n x'"])
def test_output_longer_than_kept(judge, rest:str):
    """ A solution that writes the expected output, then MAX_OUTPUT_BYTES more, and then more, is
    wrong, though the backend keeps only the bytes of the expected output and MAX_OUTPUT_BYTES, and
    its output is shown truncated """
    size = 1000
    result = judge(PRINT_AS, tests=[{'args': f'{size + MAX_OUTPUT_BYTES} {rest}',
        'stdout': 'a' * size}], max_output_size=MAX_SHOWN_OUTPUT_SIZE)
    assert (result.status, result.results[0].message) == (vyg.Status.WRONG, 'Wrong stdout')
    assert result.results[0].stdout == ('a' * MAX_SHOWN_OUTPUT_SIZE
        + TRUNCATED_MARK)

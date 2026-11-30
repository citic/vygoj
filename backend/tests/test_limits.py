""" Submissions that reach the limits of the backend, made in memory when the tests run: the largest
code, input, and number of test cases, outputs larger than the backend keeps, and the connections
with Docker. The limits of the request itself are checked in test_requests.py """
import gc
import os

import pytest
import vyg

import execution

def test_largest_code(judge):
    """ A solution of almost MAX_SOLUTION_BYTES is copied, compiled, and run """
    count = 44_000
    numbers = ','.join(str(index) for index in range(count))
    code = (f'#include <stdio.h>\n\nstatic const int numbers[] = {{{numbers}}};\n\n'
        'int main(void) {\n  long sum = 0;\n'
        f'  for (int index = 0; index < {count}; ++index) {{\n    sum += numbers[index];\n  }}\n'
        '  printf("%ld\\n", sum);\n  return 0;\n}\n')
    assert vyg.MAX_SOLUTION_BYTES - 16 * 1024 < len(code) <= vyg.MAX_SOLUTION_BYTES
    result = judge(code, tests=[{'stdout': str(count * (count - 1) // 2)}])
    assert result.status == vyg.Status.PASSED

def test_largest_input(judge):
    """ The input of a test case of MAX_TEST_INPUT_BYTES reaches the solution complete """
    code = ('#include <stdio.h>\n\nint main(void) {\n  long count = 0;\n'
        '  while (getchar() != EOF) {\n    ++count;\n  }\n  printf("%ld\\n", count);\n}\n')
    stdin = ('ñandú\n' * (execution.MAX_TEST_INPUT_BYTES // 8))[:execution.MAX_TEST_INPUT_BYTES]
    size = len(stdin.encode('utf-8'))
    result = judge(code, tests=[{'stdin': stdin, 'stdout': str(size)}])
    assert result.status == vyg.Status.PASSED

def test_most_test_cases(judge):
    """ A problem with MAX_TESTS test cases runs all of them """
    code = '#include <stdio.h>\n\nint main(int argc, char* argv[]) {\n  puts(argv[1]);\n}\n'
    tests = [{'args': str(index), 'stdout': str(index), 'points': 1}
        for index in range(execution.MAX_TESTS)]
    result = judge(code, tests=tests, maxTotalDuration=execution.MAX_TOTAL_DURATION)
    assert (result.status, result.passedTestCount, result.points) == (vyg.Status.PASSED,
        execution.MAX_TESTS, execution.MAX_TESTS)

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
    """ The backend keeps the first MAX_OUTPUT_BYTES of an output and sends the first maxOutputSize
    bytes, whatever the solution writes, in a while or until its time limit """
    result = judge(FLOOD, tests=[{'args': args}], maxOutputSize=100, maxDuration=max_duration)
    assert result.status == status
    assert result.results[0].stdout == 'x' * 100 + execution.TRUNCATED_MARK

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
    """ An expected output of MAX_OUTPUT_BYTES is compared complete. The new line that the solution
    writes after it, beyond the bytes that the backend keeps, is ignored, as any white space at the
    end of an output """
    size = execution.MAX_OUTPUT_BYTES
    result = judge(PRINT_AS, tests=[{'args': f"{size} '\n'", 'stdout': 'a' * size + '\n'}])
    assert result.status == vyg.Status.PASSED

@pytest.mark.parametrize('rest', ['wrong', "' \n x'"])
def test_output_longer_than_kept(judge, rest:str):
    """ A solution that writes the expected output of MAX_OUTPUT_BYTES and then more is wrong,
    though the backend keeps only MAX_OUTPUT_BYTES, and its output is shown truncated """
    size = execution.MAX_OUTPUT_BYTES
    result = judge(PRINT_AS, tests=[{'args': f'{size} {rest}', 'stdout': 'a' * size}],
        maxOutputSize=size)
    assert (result.status, result.results[0].message) == (vyg.Status.WRONG, 'Wrong stdout')
    assert result.results[0].stdout == 'a' * size + execution.TRUNCATED_MARK

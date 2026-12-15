""" Runs the test cases of a submission in its container, and judges each one """
import logging
import re
import time
import vyg

from bounded_output import MAX_OUTPUT_BYTES, BoundedOutput
from container import KILLED_EXIT_CODE, TIMEOUT_EXIT_CODE, Container
from deadline import Deadline
from submission import THREAD_PROOF_EXTRA, Submission
from testcase_meter import TIME_PREFIX, TestCaseMeter

logger = logging.getLogger(__name__)

# Runs "$@" without its standard output and error, as the solution that gdb runs to count its
# threads: on the output of gdb, which it would inherit, it could forge lines of new threads
DISCARD_OUTPUT_SCRIPT = 'exec "$@" > /dev/null 2> /dev/null'

class TestCaseRunner:
    """ Runs each test case of a submission in its container, where the solution was compiled, and
        judges it: its outputs, exit code, time, and extra proofs, e.g. the number of threads """
    # Not a test class of pytest, despite its name
    __test__ = False

    def __init__(self, submission:Submission, container:Container, deadline:Deadline,
            meter:TestCaseMeter):
        """ A runner of the test cases of the submission in the container, within its deadline,
            measured by the meter """
        self.submission = submission
        self.container = container
        self.deadline = deadline
        self.meter = meter

    def run(self, index0:int, test_case:vyg.TestCase) -> vyg.TestCaseResult:
        """ Run the test case at index0 of the problem, and return its result """
        input_file = TestCaseRunner._input_file(index0)
        self.container.copy_files({ input_file: test_case.stdin })
        wall_time_limit = self.submission.wall_time_limit(test_case)
        # The last test case before the deadline may have less time than its limit
        run_limit = self.deadline.time_left(wall_time_limit)
        # Prepare run command: /usr/bin/time -v -o vyg_time.txt timeout 2 ./solution < input.txt
        cmd = self.submission.language.run_argv(Submission.split_args(test_case),
                self.submission.tools)
        # The outputs are kept up to the size of the expected ones, and MAX_OUTPUT_BYTES more
        limits = tuple(vyg.utf8_size(text) + MAX_OUTPUT_BYTES
                for text in (test_case.stdout, test_case.stderr))
        test_result = vyg.TestCaseResult({})
        start = time.monotonic()
        test_result.stdout, test_result.stderr, test_result.exit_code = (
                self.container.run(cmd, run_limit, input_file, TIME_PREFIX, limits))
        elapsed = time.monotonic() - start
        # Background processes must not interfere with the statistics or the next test cases
        self.container.kill_processes()
        self.meter.measure(test_result, elapsed)
        # Compare standard output and error against expected ones in test case. The outputs of a
        # test case written by the user are not compared, they are only shown
        if not test_case.custom:
            self._compare_output('stdout', test_case.stdout, test_result)
            self._compare_output('stderr', test_case.stderr, test_result)
        if TestCaseRunner._timed_out(test_result, run_limit):
            # The solution was killed by timeout
            test_result.status = vyg.Status.TIMEOUT
            test_result.message = ('Time limit exceeded' if run_limit >= wall_time_limit
                    else 'Total time limit exceeded')
        elif (test_result.exit_code != 0 or not test_case.custom and not test_case.stderr.strip()
                and test_result.stderr and 'ERROR SUMMARY: 0 errors' not in test_result.stderr):
            # If the exit code is not 0, or the solution wrote to stderr when the test case did not
            # expect it (e.g. a sanitizer report), mark the test case as failed. An expected
            # stderr was already compared by _compare_output(), and the stderr of a test case
            # written by the user is only shown
            test_result.status = vyg.Status.RUNTIME_ERROR
            test_result.message = (f'Exit code {test_result.exit_code}' if test_result.exit_code
                    else 'Unexpected standard error output')
        # Check solution is in time range
        self._check_time_range(test_case, test_result)
        # If there further proofs, execute them. Each test case is checked on its own, so later
        # test cases also report their threads after a failed one
        # TODO(jhc): count the threads of Java solutions, e.g. with jstack
        if (test_result.status == vyg.Status.PASSED and self.submission.problem.has_proofs()
                and self.submission.language.count_threads):
            self._count_threads(test_case, input_file, test_result)
        # Without outputs that are too large or hidden
        self._bound_outputs(test_case, test_result)
        logger.debug('Test case %d: %s', index0 + 1, test_result.status)
        return test_result

    @staticmethod
    def _input_file(index0:int) -> str:
        """ Name of the file with the stdin of the test case at index0 """
        return f'input{index0 + 1:03}.txt'

    @staticmethod
    def _timed_out(test_result:vyg.TestCaseResult, wall_time_limit:float) -> bool:
        """ True if `timeout` stopped the solution. A SIGKILL before the limit is a crash, e.g:
            out of memory """
        return (test_result.exit_code == TIMEOUT_EXIT_CODE or
                test_result.exit_code == KILLED_EXIT_CODE and
                test_result.wall_time >= wall_time_limit)

    def _compare_output(self, output_type:str, expected_output:str,
                test_result:vyg.TestCaseResult):
        """ Compare student stdout or stderr considering if indeterminism is allowed """
        assert hasattr(test_result, output_type)
        expected_output = expected_output.strip()
        student_output = getattr(test_result, output_type).strip()
        # Do not consider stderr mismatch if expected stderr is empty (it can be used for debug)
        must_match = output_type == 'stdout' or expected_output != ''
        if self.submission.problem.allow_indeterminism == 'lines':
            # sorted() returns a new list, list.sort() returns None and any output would match
            student_output = sorted(student_output.split('\n'))
            expected_output = sorted(expected_output.split('\n'))
        if must_match and student_output != expected_output:
            test_result.status = vyg.Status.WRONG
            test_result.message = f'Wrong {output_type}'

    def _check_time_range(self, test_case:vyg.TestCase, test_result:vyg.TestCaseResult):
        """ Check if the test case run within the time range allowed by the problem """
        if test_result.status != vyg.Status.PASSED:
            return
        # Each test case is judged by its own duration, not by the longest one of the run
        duration = test_result.wall_time # or test_result.cpu_time
        assert duration >= 0.0
        min_duration = self.submission.min_duration(test_case)
        max_duration = self.submission.wall_time_limit(test_case)
        if min_duration and duration < min_duration:
            test_result.status = vyg.Status.TIMEOUT
            test_result.message = vyg.append(test_result.message,
                    'Execution faster than expected')
        if max_duration and duration > max_duration:
            test_result.status = vyg.Status.TIMEOUT
            test_result.message = vyg.append(test_result.message,
                    'Execution slower than expected')

    def _count_threads(self, test_case:vyg.TestCase, input_file:str,
            test_result:vyg.TestCaseResult):
        """ Checks that user solution created the required count of threads in the test case, whose
            input is in input_file, and stores the count in its result """
        # To get the number of created threads, we use GDB: -q quiet, -batch exits after running
        # the -ex commands. We count output lines that report New Thread events. The solution
        # inherits the stdin of gdb, a fixed file name, not user data. `run < file` would replace
        # the arguments given with --args, e.g. the script of Python and those of the test case.
        # bash discards the outputs of the solution and runs it in its place (gdb follows the
        # exec), so only gdb writes on the output; the image keeps gdb execute-only, so the
        # solution cannot reach that output through /proc either
        cmd = (['gdb', '-q', '-batch', '-ex=run', '--args', 'bash', '-c', DISCARD_OUTPUT_SCRIPT,
                'bash'] + self.submission.language.run_argv(Submission.split_args(test_case)))
        # gdb runs the solution slower than the test case
        proof_limit = self.deadline.time_left(self.submission.wall_time_limit(test_case)
                + THREAD_PROOF_EXTRA)
        stdout, _, _ = self.container.run(cmd, proof_limit, input_file)
        self.container.kill_processes()
        # The CPU of gdb and its run of the solution is not of the next test case
        self.meter.skip()
        test_result.thread_count = sum('New Thread' in line for line in stdout.splitlines())
        min_threads, max_threads = self.submission.thread_range(test_case)
        # If user did not create the asked amount of threads
        if not min_threads <= test_result.thread_count <= max_threads:
            # Mark the test case failed. The proof runs only on passed test cases, which have no
            # message yet
            test_result.status = vyg.Status.RUNTIME_ERROR
            test_result.message = (
                    f'Invalid amount of secondary threads ({test_result.thread_count})')

    def _bound_outputs(self, test_case:vyg.TestCase, test_result:vyg.TestCaseResult):
        """ Remove the outputs of a hidden test case, students must not see what its input made
            their program write. Cut the outputs of a visible test case to output_limit: from
            their start, or around their first difference with the expected ones (_window()) """
        if test_case.hidden:
            test_result.stdout = test_result.stderr = ''
            # The solution chooses its exit code, its threads, its memory, and its times, so they
            # could tell what it read too. Only whether the exit code was 0 is kept; the status
            # tells a timeout
            test_result.exit_code = 1 if test_result.exit_code else 0
            test_result.thread_count = test_result.memory = 0
            test_result.wall_time = test_result.cpu_time = 0.0
            test_result.message = re.sub(r'-?\d+', 'N', test_result.message)
        else:
            for output_type in ('stdout', 'stderr'):
                self._window(output_type, test_case, test_result)

    def _window(self, output_type:str, test_case:vyg.TestCase, test_result:vyg.TestCaseResult):
        """ Cut the stdout or stderr of the result of a visible test case to output_limit. When
            it was compared and its first difference with the expected one is far from their start,
            keep the part around it, with the same part of the expected output, which the page
            may not have (see BoundedOutput.window()). Outputs whose order of lines is free have no
            first difference, and are cut from their start """
        output_limit = self.submission.output_limit
        output = getattr(test_result, output_type)
        expected = getattr(test_case, output_type)
        compared = not test_case.custom and (output_type == 'stdout' or expected.strip())
        window = (BoundedOutput.window(output, expected, output_limit) if compared
                and self.submission.problem.allow_indeterminism != 'lines' else None)
        if window:
            line, output, expected = window
            setattr(test_result, f'{output_type}_line', line)
            setattr(test_result, f'expected_{output_type}', expected)
            setattr(test_result, output_type, output)
        else:
            setattr(test_result, output_type, BoundedOutput.truncate(output, output_limit))

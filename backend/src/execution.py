""" Compile and run a student's solution against the test cases of a problem in a container """
import logging
import time
import vyg

from bounded_output import BoundedOutput
from container import KILLED_EXIT_CODE, TIMEOUT_EXIT_CODE, Container
from deadline import Deadline
from errors import FailedSolution
from submission import Submission
from testcase_meter import STATS_TIMEOUT, TestCaseMeter
from testcase_runner import TestCaseRunner

logger = logging.getLogger(__name__)

# Seconds to run the linter in the container
LINT_TIMEOUT = 2 # seconds

class Execution:
    """ Runs a submission, the solution of a student against the test cases of a problem, in a
        disposable container: static checks, compilation, linting, and the test cases, within the
        total time of the submission. The ExecutionResult has a verdict and a brief, and the
        verdict, outputs, and proofs of each test case """

    def __init__(self, submission:Submission):
        """ An execution of the submission, which Submission already checked """
        self.submission = submission
        # Docker container to compile and run the test cases
        self.container = Container()
        # The end of the total time of the submission, which starts in execute()
        self.deadline = Deadline(submission.total_limit())
        # The statistics of each test case
        self.meter = TestCaseMeter(self.container)
        # Runs and judges each test case
        self.runner = TestCaseRunner(submission, self.container, self.deadline, self.meter)
        # The execution result of each test case and a brief to be returned to frontend
        self.result = vyg.ExecutionResult({})

    def execute(self) -> str:
        """ Execute the solution against all test cases. Return the result as a JSON string """
        self.deadline.start()
        try:
            # TODO(jhc): log the run in database
            # Run static analysis checks before compiling and run the test cases
            self._check_static_analysis()
            # Do not create a container for a language that the problem does not allow
            self._check_language()
            # Do not run code directly on the OS, isolate student code into a Docker container. The
            # container is killed and removed when the block ends, even on errors, so they do not
            # pile up on the host. The watchdog of the deadline stops first, and while the block
            # runs, it kills the container if the submission lasts too long
            with self.container, self.deadline.watch(self.container.kill):
                self._run_solution()
        except FailedSolution:
            # Student's code does not solve the problem, report to frontend
            pass
        except Exception: # pylint: disable=broad-exception-caught
            # Errors are logged with details, but users receive only a generic message, because
            # details may reveal host paths or configuration
            # TODO(jhc): Communicate errors to admins, professors, or students
            if self.deadline.expired:
                self.result.status = vyg.Status.TIMEOUT
                self.result.message = vyg.append(self.result.message,
                        'Submission exceeded the total time limit', '\n')
            else:
                logger.exception('Error running a submission')
                self.result.status = vyg.Status.INTERNAL_ERROR
                self.result.message = vyg.append(self.result.message,
                        'Internal error while running the solution', '\n')
        self._sort_results()
        # Execution finished, send the result to frontend. UTF-8 carries its texts as they are,
        # shorter: decoded outputs, and messages with texts of the problem that Submission checked
        return vyg.to_json(self.result, ensure_ascii=False)

    def _run_solution(self):
        """ Compile, lint, and run the solution against the test cases in the container """
        # Copy the files of the student solution to the container. The input of each test case is
        # copied just before it runs, so the solution cannot read the inputs of the following ones
        self.container.copy_files(self.submission.solution.files)
        # If the solution is in a language that should be compiled, compile it
        self._compile()
        # The linter runs before the test cases, which could leave files that it reads, e.g. a
        # hidden one to tell what it read in the messages of the linter
        linted = self._lint()
        # The CPU time of each test case is what the container used while it ran
        self.meter.calibrate()
        # Run all test cases. TODO(jhc): test in parallel to finish sooner
        tests = self.submission.problem.tests
        order = self._test_order()
        for position, index0 in enumerate(order):
            self.deadline.check(self.result, len(order) - position)
            self._add_result(tests[index0], self.runner.run(index0, tests[index0]))
        # A solution that the linter rejected fails, whatever its test cases did
        if not linted:
            self.result.status = vyg.Status.COMPILER_ERROR
        # TODO(jhc): self.build_message() for the entire execution result

    def _test_order(self) -> list:
        """ Return the indexes of the test cases in the order they run: hidden test cases run after
            the visible ones, so nothing that a hidden one read, e.g. its input saved in a file,
            reaches the outputs that the student sees """
        tests = self.submission.problem.tests
        return sorted(range(len(tests)), key=lambda index0: bool(tests[index0].hidden))

    def _add_result(self, test_case:vyg.TestCase, test_result:vyg.TestCaseResult):
        """ Append the result of a test case that ran to the result of the submission. A failed
            test case fails the submission: the last one in the order they ran gives its status """
        if test_result.status != vyg.Status.PASSED:
            self.result.status = test_result.status
        # If this test case lasted longer than the longest known, even if it failed. Hidden test
        # cases have no times anymore
        self.result.max_wall_time = max(self.result.max_wall_time, test_result.wall_time)
        self.result.results.append(test_result)
        self.result.total_points += test_case.points
        if test_result.status == vyg.Status.PASSED:
            self.result.passed_test_count += 1
            self.result.points += test_case.points

    def _sort_results(self):
        """ Put the results of the test cases, appended in the order they ran, in the order of the
            test cases, which the frontend expects. If some test case ran, the ones that did not,
            because the total time was over, are pending """
        results = dict(zip(self._test_order(), self.result.results))
        if results:
            self.result.results = [results.get(index0,
                    vyg.TestCaseResult({ 'status': vyg.Status.PENDING, 'message': 'Not run' }))
                    for index0 in range(len(self.submission.problem.tests))]

    def _check_static_analysis(self):
        """ If professor asked to do static analysis, eg: check some words are in code"""
        tokens = self.submission.problem.must_contain
        if not tokens:
            return
        code = '\n'.join(self.submission.solution.files.values())
        # A single text is one token, not a list of characters
        for token in [tokens] if isinstance(tokens, str) else tokens:
            if not token in code:
                # The token is missing, launch an exception to stop the execution
                raise FailedSolution(self.result, vyg.Status.WRONG, f'Missing {token} in solution')

    def _check_language(self):
        """ Stop if the language of the solution is not allowed by the problem """
        language = self.submission.solution.language
        if language not in self.submission.problem.languages:
            message = f'Not allowed language for problem: {language}'
            raise FailedSolution(self.result, vyg.Status.COMPILER_ERROR, message)

    def _compile(self):
        """ Compile the solution if its language is compiled, e.g: C, C++, Java, or check its
            syntax if it is interpreted, e.g: Python """
        language = self.submission.language
        file_names = self.submission.file_names
        cmd = language.compile_command(file_names, self.submission.tools)
        # Each source file has the time of a solution of one file, e.g. g++ takes half a second for
        # each file that includes <iostream>, within the time of the whole submission
        timeout = self.deadline.time_left(language.compile_timeout
                * len(language.sources(file_names)))
        # Run the compilation command, if it fails, report to frontend
        start = time.monotonic()
        stdout, stderr, exit_code = self.container.run(cmd, timeout)
        elapsed = time.monotonic() - start
        # Each output is stripped, so its last line would continue in the first one of the other,
        # e.g. the status line of alecci in its warnings, and the status lines would remain
        output = vyg.append(stdout, stderr, '\n')
        if language.status_lines:
            output = language.status_lines.sub('', output)
        self.result.compile_output = BoundedOutput.truncate(output, self.submission.output_limit)
        # Several files of a solution take longer to compile, and a compiler that ran out of time
        # or memory writes nothing, so the student is told why. A SIGKILL before the time limit
        # is not of `timeout`, but of the kernel, e.g. out of memory, as in a test case
        if (exit_code == TIMEOUT_EXIT_CODE
                or (exit_code == KILLED_EXIT_CODE and elapsed >= timeout)):
            raise FailedSolution(self.result, vyg.Status.COMPILER_ERROR,
                f'Compilation took more than {timeout:.3g} seconds')
        if exit_code == KILLED_EXIT_CODE:
            raise FailedSolution(self.result, vyg.Status.COMPILER_ERROR,
                'The compiler was stopped, e.g. out of memory')
        if exit_code != 0 or not self._compiled_file_exists():
            # Student code produced compiling errors. They are in compile_output, the client shows
            # it after the message
            raise FailedSolution(self.result, vyg.Status.COMPILER_ERROR, 'Compilation failed')
        # TODO(jhc): Create a snapshot (commit/image) of the container in order to restore it
        # after running the student solution against each test case. Disabled until efficiency
        # could be measured
        # self.container.docker_container.commit(repository='vyg', tag='after_compile', message='')

    def _compiled_file_exists(self) -> bool:
        """ True if the compiler created the file of the language, or if it creates none """
        compiled_file = self.submission.language.compiled_file
        if not compiled_file:
            return True
        # The file name is fixed by the backend, not by users
        _, _, exit_code = self.container.run(['test', '-f', compiled_file], STATS_TIMEOUT)
        return exit_code == 0

    def _lint(self) -> bool:
        """ Run the linter if the problem asks for it, e.g: cpplint.py. Return False if it found
            errors in the code """
        linting_options = self.submission.language.linting_options
        # Languages without a linting filter have no linter yet
        if 'lint' not in self.submission.tools or not linting_options:
            return True
        cmd = ['cpplint', f'--filter={linting_options}', *self.submission.file_names]
        stdout, stderr, exit_code = self.container.run(cmd, LINT_TIMEOUT)
        if exit_code == 0:
            return True
        # Linter found errors, report them
        self.result.compile_output = BoundedOutput.truncate(vyg.append(self.result.compile_output,
                vyg.append(stdout, stderr, '\n'), '\n'), self.submission.output_limit)
        self.result.status = vyg.Status.COMPILER_ERROR
        self.result.message = vyg.append(self.result.message, 'Linter found errors in the code')
        return False

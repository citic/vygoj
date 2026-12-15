""" A submission received from the frontend: the problem and the solution of a student, checked, and
the limits of their run clamped to the ranges of the backend """
import math
import sys
import vyg

from errors import InvalidSubmission
from language import LANGUAGES, Language

# The frontend sends the effective time limits in the problem (max_duration of each test case, and
# max_total_duration), chosen by its administrator and professors. The backend clamps them to its
# ranges, from MIN_DURATION to MAX_RUN_DURATION and MAX_TOTAL_DURATION of its config.py
# MIN_DURATION is the smallest max_duration: a limit near 0 s, but never 0, because `timeout 0` does
# not limit the command. min_duration may be 0
MIN_DURATION = 1e-9 # seconds
# Limits used when the problem does not send them, lowered to the ranges. Compact JSON omits zeros,
# and vyg.Problem reads a missing limit as 0, so a limit of 0 is a missing one
DEFAULT_DURATION = 2 # seconds
DEFAULT_TOTAL_DURATION = 30 # seconds
# Seconds that the gdb run that counts the threads may last beyond the limit of the test case
THREAD_PROOF_EXTRA = 2 # seconds

# Settings of config.py with the limits of the runs, explained in config/defaults.py, which /status
# reports: sizes in bytes of UTF-8 and counts, integers greater than 0, and seconds, numbers greater
# than 0. The data received from the frontend is untrusted: the test cases of a problem, and their
# arguments, inputs, and expected outputs together, whose arguments have the bytes of a file of a
# solution, and the solution, which vyg.solution_error() checks with its test cases
SIZE_LIMITS = ('MAX_PROBLEM_TESTS', 'MAX_PROBLEM_SIZE', 'MAX_SOLUTION_FILES',
    'MAX_SOLUTION_FILE_SIZE', 'MAX_SOLUTION_SIZE', 'MAX_SOLUTION_TESTS', 'MAX_SHOWN_OUTPUT_SIZE')
TIME_LIMITS = ('MAX_RUN_DURATION', 'MAX_TOTAL_DURATION')
LIMITS = SIZE_LIMITS + TIME_LIMITS

def limits_error(config:dict) -> str:
    """ Return why a limit of the runs in the configuration is not valid, or an empty text if all
        of them are valid """
    for name in SIZE_LIMITS:
        value = config.get(name)
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            return f'{name} must be an integer greater than 0'
    for name in TIME_LIMITS:
        if Submission.bounded_number(config.get(name), 0, 0, math.inf) < MIN_DURATION:
            return f'{name} must be a number greater than 0'
    return ''

class Submission:
    """ The problem and the solution that the frontend sends to run. The problem has the test cases
        of the professor, the limits, and the extra proofs, e.g. a minimum number of threads. The
        solution has the files, and the test cases or the input of the student. Both are
        untrusted: the constructor checks their types and sizes """

    def __init__(self, problem_json:dict, solution_json:dict, limits:dict):
        """ Parse and check the problem and the solution with the limits of config.py (LIMITS).
            Raise InvalidSubmission if they are malformed or exceed a limit """
        # The limits of the runs of the backend
        self.limits = limits
        try:
            # The problem to be solved, sent by VygOJ frontend
            self.problem = vyg.Problem(problem_json, None)
            # The solution submitted by user, sent by VygOJ frontend as a message
            self.solution = vyg.Message(solution_json)
        except (ValueError, TypeError, AttributeError) as error:
            # Invalid JSON types in the fields, e.g. test cases that are not a list
            raise InvalidSubmission('Malformed problem or solution') from error
        # The name of the programming language of the solution, C if it is omitted
        self.solution.language = self.solution.language or 'C'
        self._validate()
        self.problem.tests = self._tests_to_run()
        # How to compile, run, and lint the solution, with the stem of its main file
        self.language:Language = LANGUAGES[self.solution.language].for_main_file(
                self.file_names[0])
        # Extra tools asked by the problem that the language supports, e.g: ['asan', 'lint']
        self.tools = self.language.supported_tools(self.problem.tools.split())
        # Bytes of the outputs sent back for each visible test case. The frontend omits 0
        self.output_limit = int(Submission.bounded_number(self.problem.max_output_size, 0, 0,
                limits['MAX_SHOWN_OUTPUT_SIZE']))

    @property
    def file_names(self) -> list:
        """ The names of the files of the solution, the main one first, e.g. solution.c, tree.c """
        return list(self.solution.files)

    def total_limit(self) -> float:
        """ Return the seconds for the whole submission """
        high = self.limits['MAX_TOTAL_DURATION']
        return Submission.bounded_number(self.problem.max_total_duration or None,
                min(DEFAULT_TOTAL_DURATION, high), MIN_DURATION, high)

    def wall_time_limit(self, test_case:vyg.TestCase) -> float:
        """ Return the seconds that the solution may run the test case """
        high = self.limits['MAX_RUN_DURATION']
        return Submission.bounded_number(
                test_case.max_duration or self.problem.max_duration or None,
                min(DEFAULT_DURATION, high), MIN_DURATION, high)

    def min_duration(self, test_case:vyg.TestCase) -> float:
        """ Return the seconds that the solution must at least run the test case, or 0 """
        return Submission.bounded_number(test_case.min_duration or self.problem.min_duration, 0.0,
                0.0, self.limits['MAX_RUN_DURATION'])

    def thread_range(self, test_case:vyg.TestCase) -> tuple:
        """ Return the minimum and the maximum number of threads that the solution must create in
            the test case. The minimum may be the first number of its input ('stdin') """
        min_threads = test_case.min_threads or self.problem.min_threads
        if min_threads == 'stdin':
            min_threads = Submission._threads_in_input(test_case.stdin)
        return (Submission.bounded_number(min_threads, 1, 0, vyg.MAX_THREADS),
                Submission.bounded_number(test_case.max_threads or self.problem.max_threads,
                    vyg.MAX_THREADS, 0, vyg.MAX_THREADS))

    @staticmethod
    def _threads_in_input(stdin:str):
        """ Return the number of threads that the first word of the input asks for, or None if it is
            not a number """
        words = stdin.split(maxsplit=1)
        # Only digits 0-9, without the leading zeros, which int() counts in its limit too
        number = (words[0].lstrip('0') or '0' if words and words[0].isascii()
                and words[0].isdecimal() else '')
        # A number with more digits than MAX_THREADS asks for more threads than allowed, and int()
        # raises ValueError for thousands of digits
        return (vyg.MAX_THREADS if len(number) > len(str(vyg.MAX_THREADS))
                else int(number) if number else None)

    @staticmethod
    def bounded_number(value, default:float, low:float, high:float) -> float:
        """ Return value clamped to [low, high], or default if value is not a finite number """
        # Comparing with the largest float also rejects NaN, infinities, and integers too large for
        # a float, e.g. 10**400, for which math.isfinite() raises OverflowError
        if (isinstance(value, bool) or not isinstance(value, (int, float))
                or not abs(value) <= sys.float_info.max):
            return default
        return min(max(value, low), high)

    @staticmethod
    def split_args(test_case:vyg.TestCase) -> list:
        """ Split the command line arguments of the test case (vyg.split_args()). Raise
            InvalidSubmission if they cannot be split, e.g: unbalanced quotes """
        args = vyg.split_args(test_case.args)
        if args is None:
            raise InvalidSubmission('Invalid test case arguments')
        return args

    def _validate(self):
        """ Check types and sizes of the untrusted data used to run the solution """
        language = self.solution.language
        # A language that is not a text (e.g. a list) cannot be looked up in a dictionary
        if not isinstance(language, str):
            raise InvalidSubmission('Invalid language')
        if language not in LANGUAGES:
            raise InvalidSubmission(f'Not supported language by backend: {language[:64]}')
        limits = self.limits
        error = vyg.solution_error(self.solution, limits['MAX_SOLUTION_FILES'],
                limits['MAX_SOLUTION_FILE_SIZE'], limits['MAX_SOLUTION_SIZE'],
                limits['MAX_SOLUTION_TESTS'])
        if error:
            raise InvalidSubmission(error)
        if not isinstance(self.problem.languages, list):
            raise InvalidSubmission('Invalid problem languages')
        if not Submission._is_list_of_texts(self.problem.must_contain):
            raise InvalidSubmission('Invalid problem must_contain')
        if not isinstance(self.problem.tools, str):
            raise InvalidSubmission('Invalid problem tools')
        if len(self.problem.tests) > limits['MAX_PROBLEM_TESTS']:
            raise InvalidSubmission(
                f'Problem has more than {limits["MAX_PROBLEM_TESTS"]} test cases')
        size = sum(Submission._validate_test_case(test, limits['MAX_SOLUTION_FILE_SIZE'])
                for test in self.problem.tests)
        if size > limits['MAX_PROBLEM_SIZE']:
            raise InvalidSubmission(
                f'Test cases of the problem exceed {limits["MAX_PROBLEM_SIZE"]} bytes')

    def _tests_to_run(self) -> list:
        """ Return the test cases of the problem, or else one with the input and arguments of the
            solution, followed by the ones of the student, which give no points, and whose outputs
            are compared only if they have an expected output or standard error: then both are
            compared as in the ones of the problem, e.g. an empty expected output with only an
            expected error. _validate() checked them """
        free_input = vyg.TestCase({'stdin': self.solution.stdin, 'args': self.solution.args,
                'custom': True})
        return (self.problem.tests or [free_input]) + [vyg.TestCase({**{field: test.get(field, '')
                for field in vyg.SOLUTION_TEST_FIELDS},
                'custom': not (test.get('stdout') or test.get('stderr'))})
                for test in self.solution.tests or []]

    @staticmethod
    def _is_list_of_texts(value) -> bool:
        """ True if value is a text, or a list of texts. Texts arrive as they are in JSON, so their
            types must be checked, and that UTF-8 can carry them: the result may repeat them """
        texts = [value] if isinstance(value, str) else value
        return isinstance(texts, list) and all(vyg.utf8_size(text) is not None for text in texts)

    @staticmethod
    def _validate_test_case(test:vyg.TestCase, max_args:int) -> int:
        """ Check types and sizes of the fields of a test case, whose arguments have up to max_args
            bytes. Return its bytes in UTF-8: its arguments, input, and expected outputs """
        sizes = [vyg.utf8_size(text) for text in (test.args, test.stdin, test.stdout, test.stderr)]
        if None in sizes:
            raise InvalidSubmission('Invalid test case')
        if sizes[0] > max_args:
            raise InvalidSubmission(f'Test case arguments exceed {max_args} bytes')
        # Raises InvalidSubmission if the arguments cannot be split, e.g: unbalanced quotes
        Submission.split_args(test)
        if Submission.bounded_number(test.points, None, -math.inf, math.inf) is None or (
                abs(test.points) > vyg.MAX_POINTS):
            raise InvalidSubmission(f'Test case points must be a number from -{vyg.MAX_POINTS} to '
                f'{vyg.MAX_POINTS}')
        if not isinstance(test.custom, bool):
            raise InvalidSubmission('Invalid test case')
        return sum(sizes)

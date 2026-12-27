""" Limits of the code runs. The administrator of the judge sets them in config.py (their defaults
and explanation are in config/defaults.py): each constraint has an absolute range (ABS_MIN_*,
ABS_MAX_*) and a default (DEF_*). Professors may choose a value in a problem or a test case; it is
clamped to the range, and missing, 0, or negative means the default. The backend receives the
effective values in the problem, so it only receives a problem and a solution
"""
import sys

from flask import current_app as app

import vyg
from settings import SettingsError

# Fields of problems bounded by the limits, and the name of their range in config.py. The default
# of a field is DEF_ with MIN or MAX (its prefix) and the range, e.g: DEF_MAX_RUN_DURATION
CONSTRAINED_FIELDS = {
    'min_duration': 'RUN_DURATION',
    'max_duration': 'RUN_DURATION',
    'max_total_duration': 'TOTAL_DURATION',
    'max_output_size': 'OUTPUT_SIZE',
}
# Fields that a test case may set for itself. Missing or 0 means the effective value of the problem
TEST_FIELDS = ('min_duration', 'max_duration')
# Settings of config.py with sizes of problems, solutions, and results, in bytes of UTF-8 or counts,
# the bytes of memory of the materials that each worker keeps loaded, and the bytes of each image,
# video, or audio of a course repo that the frontend serves
SIZE_SETTINGS = ('MAX_PROBLEM_TESTS', 'MAX_PROBLEM_SIZE', 'TEST_SIZE_WARNING', 'MAX_STATEMENT_SIZE',
    'MAX_INITIAL_CODE_SIZE', 'MAX_EXCERPT_SIZE', 'MAX_PAGE_TESTS_SIZE', 'MAX_SOLUTION_FILES',
    'MAX_SOLUTION_FILE_SIZE', 'MAX_SOLUTION_SIZE', 'MAX_SOLUTION_TESTS', 'MAX_RESULT_SIZE',
    'MAX_LOADED_MATERIALS_SIZE', 'MAX_MEDIA_FILE_SIZE')
# Bytes that JSON may take for each byte of a text: a control character, e.g. \u0000
JSON_ESCAPE_BYTES = 6

# Seconds to connect to a backend
BACKEND_CONNECT_TIMEOUT = 5
# Seconds to wait for the status of a backend, once connected. It answers at once (the backend
# always keeps a thread free for it)
BACKEND_STATUS_TIMEOUT = 5
# Seconds that a backend may answer after the max_total_duration of the submission. It stops the
# last test case in a few seconds (backend/design/readme.adoc), its watchdog kills the container
# DEADLINE_GRACE seconds after the deadline (20 s, backend/src/deadline.py), and it removes the
# container. Only a Docker that does not answer takes longer: the frontend stops waiting, and the
# backend keeps the slot of the run until Docker answers
BACKEND_GRACE = 30
# Extra seconds that the browser waits for the frontend, beyond the frontend waiting the backend
CLIENT_GRACE = 10


class Limits:
    """ Effective limits of the runs, from config.py and the values chosen by professors """

    @staticmethod
    def setting(name: str):
        """ Return the value of the setting of config.py, or of config/defaults.py """
        return app.config[name]

    @staticmethod
    def settings() -> dict:
        """ Return the limits of config.py by their names: the absolute range and the default of
        each field of problems that they bound, and the sizes """
        ranges = [f'ABS_{side}_{range_name}'
            for range_name in dict.fromkeys(CONSTRAINED_FIELDS.values()) for side in ('MIN', 'MAX')]
        defaults = [Limits.default_name(field) for field in CONSTRAINED_FIELDS]
        return { name: Limits.setting(name) for name in [*ranges, *defaults, *SIZE_SETTINGS] }

    @staticmethod
    def check_config(config: dict):
        """ Raise SettingsError if a limit in config.py is not valid, so the server does not start
        with limits that would fail every run """
        for range_name in set(CONSTRAINED_FIELDS.values()):
            low = config[f'ABS_MIN_{range_name}']
            high = config[f'ABS_MAX_{range_name}']
            if not Limits.is_number(low) or not Limits.is_number(high) or not 0 <= low <= high:
                raise SettingsError(f'ABS_MIN_{range_name} and ABS_MAX_{range_name} in config.py '
                    'must be numbers with 0 <= min <= max')
        for field in CONSTRAINED_FIELDS:
            name = Limits.default_name(field)
            default = config[name]
            values = default.values() if isinstance(default, dict) else [default]
            if not all(Limits.is_number(value) and value >= 0 for value in values):
                raise SettingsError(f'{name} in config.py must be a number >= 0, or a dictionary '
                    'with a number >= 0 for each language')
        # Every run has a total time, which the timeouts of the frontend follow
        default_total = config['DEF_MAX_TOTAL_DURATION']
        if config['ABS_MAX_TOTAL_DURATION'] <= 0 or not all(value > 0 for value in (
                default_total.values() if isinstance(default_total, dict) else [default_total])):
            raise SettingsError('ABS_MAX_TOTAL_DURATION and DEF_MAX_TOTAL_DURATION in config.py '
                'must be greater than 0')
        for name in SIZE_SETTINGS:
            if isinstance(config[name], bool) or not isinstance(config[name], int) or (
                    config[name] <= 0):
                raise SettingsError(f'{name} in config.py must be an integer greater than 0')

    @staticmethod
    def is_number(value) -> bool:
        """ True if value is a finite number. Values of course repos may have any JSON type """
        # Comparing with the largest float also rejects NaN, infinities, and integers too large for
        # a float, e.g. 10**400, for which math.isfinite() raises OverflowError
        return (not isinstance(value, bool) and isinstance(value, (int, float))
            and abs(value) <= sys.float_info.max)

    @staticmethod
    def default_name(field: str) -> str:
        """ Return the name of the setting with the default of the field, e.g: DEF_MAX_RUN_DURATION
        for max_duration """
        return f'DEF_{field[:3].upper()}_{CONSTRAINED_FIELDS[field]}'

    @staticmethod
    def bound(field: str, value, default):
        """ Return the value chosen by a professor for the field, or default if it is missing, 0,
        negative, or not a number, clamped to the absolute range of the field """
        if not Limits.is_number(value) or value <= 0:
            value = default
        range_name = CONSTRAINED_FIELDS[field]
        low = Limits.setting(f'ABS_MIN_{range_name}')
        high = Limits.setting(f'ABS_MAX_{range_name}')
        return min(max(value, low), high)

    @staticmethod
    def default(field: str, language: str):
        """ Return the default of the field for the programming language """
        default = Limits.setting(Limits.default_name(field))
        if isinstance(default, dict):
            # A language without an entry gets the absolute bound of the side of the field
            side = 'MIN' if field.startswith('min') else 'MAX'
            return default.get(language, Limits.setting(f'ABS_{side}_{CONSTRAINED_FIELDS[field]}'))
        return default

    @staticmethod
    def effective_problem(problem: vyg.Problem, language: str) -> dict:
        """ Return the effective value of each constrained field of the problem for a solution in
        the language. Fields whose value is 0 are not included, as in to_dict() """
        limits = { field: Limits.bound(field, getattr(problem, field, 0),
            Limits.default(field, language)) for field in CONSTRAINED_FIELDS }
        # The output limit is a count of bytes
        limits['max_output_size'] = int(limits['max_output_size'])
        return { field: value for field, value in limits.items() if value }

    @staticmethod
    def effective_test(test: vyg.TestCase, problem_limits: dict) -> dict:
        """ Return the test case as a dictionary with its effective time range: its own values, or
        the ones of the problem """
        test_dict = vyg.to_dict(test)
        for field in TEST_FIELDS:
            value = Limits.bound(field, test_dict.get(field), problem_limits.get(field, 0))
            if value:
                test_dict[field] = value
            else:
                test_dict.pop(field, None)
        return test_dict

    @staticmethod
    def backend_timeout(problem_dict: dict) -> tuple:
        """ Return the (connect, read) timeouts in seconds to wait for the backend to judge the
        problem with its effective limits """
        return (BACKEND_CONNECT_TIMEOUT, problem_dict['max_total_duration'] + BACKEND_GRACE)

    @staticmethod
    def backend_search() -> float:
        """ Return the longest time in seconds that the frontend takes to find the backend that
        judges a run, before it starts: the status of every backend of BACKENDS, asked at the same
        time, only when there is no recent sample of them (BackendSample.current()), and the
        connection of the run to each one, which goes on to the next backend if it fails. Backends
        that answer take far less """
        return (BACKEND_CONNECT_TIMEOUT + BACKEND_STATUS_TIMEOUT
            + len(app.config['BACKENDS']) * BACKEND_CONNECT_TIMEOUT)

    @staticmethod
    def backend_wait(total_duration: float) -> float:
        """ Return the longest time in seconds that the frontend waits for a run whose
        max_total_duration is total_duration, from finding its backend to its answer """
        return Limits.backend_search() + total_duration + BACKEND_GRACE

    @staticmethod
    def max_backend_wait() -> float:
        """ Return the longest time in seconds that the frontend waits for any run """
        return Limits.backend_wait(Limits.setting('ABS_MAX_TOTAL_DURATION'))

    @staticmethod
    def max_result_json() -> int:
        """ Return the bytes of the largest ExecutionResult in JSON that a backend may answer: its
        outputs have MAX_RESULT_SIZE bytes together, which JSON takes JSON_ESCAPE_BYTES each at
        most, and its other fields fit in 1 MiB """
        return JSON_ESCAPE_BYTES * Limits.setting('MAX_RESULT_SIZE') + 2**20

    @staticmethod
    def shown_output_size(problem_dict: dict, solution_tests: list) -> int:
        """ Return the bytes of each output that the backend sends for the problem returned by
        backend_problem() and a solution of which the backend makes the given test cases, which
        are visible ({stdout, stderr}, or {} for the input of a run): its max_output_size, cut so
        that the outputs of all the visible test cases, stdout and stderr, the one of the
        compiler, and the parts of the expected outputs that the backend may send with them fit in
        MAX_RESULT_SIZE together. The backend sends the part of an expected output around its
        first difference when it is beyond half the size (see BoundedOutput.window() of the
        backend), so only the expected outputs of at least half the size may need it. Fewer bytes
        make more of them long enough, until the size does not change """
        tests = [test for test in problem_dict.get('tests', ()) if not test.get('hidden')]
        tests += solution_tests
        outputs = 2 * len(tests) + 1
        # Outputs whose lines may come in any order have no first difference
        expected = [] if problem_dict.get('allow_indeterminism') == 'lines' else [
            len(test.get(field, '').strip().encode('utf-8', errors='replace'))
            for test in tests for field in ('stdout', 'stderr')]
        limit, total = problem_dict.get('max_output_size', 0), Limits.setting('MAX_RESULT_SIZE')
        size = min(limit, total // outputs)
        while True:
            windows = sum(0 < bytes_ >= size // 2 for bytes_ in expected)
            smaller = min(limit, total // (outputs + windows))
            if smaller == size:
                return size
            size = smaller

    @staticmethod
    def client_run_timeout(problem: vyg.Problem) -> float:
        """ Return the seconds that the browser waits for the answer of a run of the problem. It is
        longer than the frontend waits for the backend in any language of the problem, so the
        frontend always answers first """
        total = max((Limits.effective_problem(problem, language)['max_total_duration']
            for language in problem.languages), default=Limits.setting('ABS_MAX_TOTAL_DURATION'))
        return Limits.backend_wait(total) + CLIENT_GRACE

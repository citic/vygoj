""" Limits of the runs (limits.py): the ranges and defaults of config.py, the effective limits of
problems and their test cases, the size of the outputs that the backend sends, and the timeouts """
import math

import pytest

import conftest
import vyg
from limits import Limits
from settings import SettingsError

@pytest.fixture(name='context', autouse=True)
def fixture_context():
    """ Every test runs in a request context of the frontend, as the functions in the server """
    with conftest.app.test_request_context(base_url='https://localhost'):
        yield

@pytest.mark.parametrize('value, expected', [(1, True), (1.5, True), (0, True), (-3, True),
    (True, False), (None, False), ('2', False), (math.nan, False), (math.inf, False),
    (-math.inf, False), (10**400, False), ([1], False)])
def test_limits_is_number(value, expected):
    """ Values of course repos may have any JSON type: only finite numbers are numbers """
    assert Limits.is_number(value) is expected

def test_limits_bound_clamps_to_the_range():
    """ Values of professors are clamped to the absolute range, and missing, 0, negative, or not
    numbers take the default """
    assert Limits.bound('max_duration', 3, 2) == 3
    assert Limits.bound('max_duration', 1000, 2) == 10
    assert Limits.bound('max_duration', -5, 2) == 2
    assert Limits.bound('max_duration', 0, 2) == 2
    assert Limits.bound('max_duration', None, 2) == 2
    assert Limits.bound('max_duration', 'a lot', 2) == 2
    assert Limits.bound('max_duration', math.nan, 2) == 2
    assert Limits.bound('max_output_size', 10**9, 1024) == 16 * 1024

def test_limits_defaults_per_language():
    """ A default of a dictionary has a value for each language, and the others get the absolute
    bound of their side """
    assert Limits.default('max_duration', 'C') == 2
    assert Limits.default('max_duration', 'Python') == 6
    assert Limits.default('max_duration', 'Brainfuck') == 10
    assert Limits.default('max_total_duration', 'C') == 30

def test_limits_of_a_problem_and_its_test_cases():
    """ The effective limits of a problem replace the values of the professor, and test cases
    keep their own times within the range """
    problem = vyg.Problem({ 'type': 'problem', 'name': 'sum', 'max_duration': 100,
        'max_output_size': 512.7, 'min_duration': 0 }, None)
    limits = Limits.effective_problem(problem, 'C')
    assert limits == { 'max_duration': 10, 'max_total_duration': 30, 'max_output_size': 512 }
    test = vyg.TestCase({ 'stdin': '1', 'max_duration': 0.5, 'min_duration': -1 })
    assert Limits.effective_test(test, limits)['max_duration'] == 0.5
    assert 'min_duration' not in Limits.effective_test(test, limits)
    assert Limits.effective_test(vyg.TestCase({}), limits)['max_duration'] == 10

def test_shown_output_size():
    """ The outputs of the visible test cases, stdout and stderr, and the one of the compiler fit
    in MAX_RESULT_SIZE together, and hidden test cases send no outputs """
    many = { 'max_output_size': 16 * 1024, 'tests': [{}] * 131 + [{ 'hidden': True }] * 5 }
    assert Limits.shown_output_size(many, []) == 2**20 // 263 == 3986
    assert Limits.shown_output_size({ **many, 'tests': [{}] * 99 }, [{}] * 32) == 3986
    assert Limits.shown_output_size({ **many, 'tests': [{}] * 3 }, []) == 16 * 1024
    assert Limits.shown_output_size({ 'tests': [{}] }, [{}]) == 0

def test_shown_output_size_with_expected_parts():
    """ The expected outputs of at least half the shown size may send their part around their
    first difference, which takes from the size of the outputs, also the ones of the user, until
    no other expected output reaches half the size. Short ones and the ones whose lines may come in
    any order do not """
    def problem(*sizes, **fields):
        return { 'max_output_size': 16 * 1024,
            'tests': [{ 'stdout': 'x' * size } for size in sizes], **fields }
    assert Limits.shown_output_size(problem(*[100] * 40), []) == 2**20 // 81 == 12945
    assert Limits.shown_output_size(problem(*[10_000] * 40), []) == 2**20 // 121 == 8665
    assert Limits.shown_output_size(problem(*[10_000] * 40, allow_indeterminism='lines'),
        []) == 12945
    assert Limits.shown_output_size(problem(*[0] * 39), [{ 'stderr': 'x' * 10_000 }]) == (
        2**20 // 82)
    # With 12945 bytes, only the 7000 bytes reach the half; with 10382, the 5500 too
    assert Limits.shown_output_size(problem(*[7000] * 20, *[5500] * 20), []) == 8665
    assert Limits.shown_output_size(problem(*[7000] * 20, *[4000] * 20), []) == 2**20 // 101
    # Each output of a result can be a control character, which JSON writes in 6 bytes
    assert Limits.max_result_json() == 7 * 2**20

def test_limits_timeouts(monkeypatch):
    """ The browser waits longer than the frontend waits for the backend in any language of the
    problem, which waits longer than the backend takes, after finding the backend: 10 seconds at
    most to ask all of them for their status, and 5 to connect to each one. A problem always has a
    total time, also when its professor wrote a negative one """
    assert Limits.backend_timeout({ 'max_total_duration': 30 }) == (5, 60)
    assert Limits.max_backend_wait() == 15 + 60 + 30
    problem = vyg.Problem({ 'languages': ['C', 'Python'], 'max_total_duration': -1 }, None)
    assert Limits.effective_problem(problem, 'C')['max_total_duration'] == 30
    assert Limits.client_run_timeout(problem) == 15 + 30 + 30 + 10
    monkeypatch.setitem(conftest.app.config, 'DEF_MAX_TOTAL_DURATION', { 'C': 10, 'Python': 40 })
    assert Limits.client_run_timeout(problem) == 15 + 40 + 30 + 10
    problem.max_total_duration = 50
    assert Limits.client_run_timeout(problem) == 15 + 50 + 30 + 10
    assert Limits.client_run_timeout(vyg.Problem({}, None)) == Limits.max_backend_wait() + 10
    monkeypatch.setitem(conftest.app.config, 'BACKENDS', ['http://b1.invalid', 'http://b2.invalid'])
    assert Limits.client_run_timeout(problem) == 20 + 50 + 30 + 10

@pytest.mark.parametrize('changes', [
    { 'ABS_MIN_RUN_DURATION': 5, 'ABS_MAX_RUN_DURATION': 1 },
    { 'ABS_MIN_OUTPUT_SIZE': -1 },
    { 'ABS_MAX_TOTAL_DURATION': 0, 'DEF_MAX_TOTAL_DURATION': 0 },
    { 'DEF_MAX_RUN_DURATION': '2' },
    { 'DEF_MAX_RUN_DURATION': { 'C': 2, 'Java': None } },
    { 'DEF_MAX_RUN_DURATION': { 'C': -1 } },
    { 'DEF_MAX_TOTAL_DURATION': 0 },
    { 'DEF_MAX_TOTAL_DURATION': { 'C': 10, 'Java': 0 } },
    { 'ABS_MAX_OUTPUT_SIZE': math.inf },
    { 'MAX_SOLUTION_SIZE': 0 },
    { 'MAX_PROBLEM_TESTS': True },
    { 'MAX_EXCERPT_SIZE': 1.5 },
    { 'MAX_RESULT_SIZE': '1 MiB' },
])
def test_limits_check_config_rejects_invalid_limits(changes):
    """ The server does not start with limits that would fail every run """
    with pytest.raises(SettingsError):
        Limits.check_config({ **conftest.app.config, **changes })

def test_limits_check_config_accepts_the_defaults():
    """ The limits of config/defaults.py are valid """
    Limits.check_config(conftest.app.config)
